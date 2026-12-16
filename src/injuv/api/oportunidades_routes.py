"""Oportunidades de voluntariado: listado público, gestión por organizaciones y postulación."""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, UploadFile, status
from sqlalchemy import Text, and_, cast, delete, func, or_, select, update

from injuv.api.deps import CurrentUser, DbSession, MemberOrganization, OptionalUser, OwnOrganization, es_admin_organizacion, require_voluntario
from injuv.db.models import (
    AcademiaDocumento,
    Asistencia,
    ForoMensaje,
    Notificacion,
    Oportunidad,
    Organizacion,
    Postulacion,
    ReporteResena,
    Usuario,
)
from injuv.db.session import new_session
from injuv.schemas.oportunidades import AsistenciaDiaBody, CorreoMasivoBody, EncargadosBody, EstadoOportunidadBody, FechasBody, OportunidadBody, PostularBody
from injuv.security.rbac import is_admin, normalize_role
from injuv.services import files, mailer, notificaciones, serializers
from injuv.services.catalogo import ESTADO_DECLINADA, ESTADOS_OPORTUNIDAD_ABIERTOS, rechazo_participacion

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/oportunidades", tags=["Oportunidades"])

_FIELD_MAP = {"region": "region_opor", "ciudad": "ciudad_opor", "comuna": "comuna_opor"}

INTERVALO_MANTENIMIENTO = 600  # segundos: cada 10 minutos


def barrido_mantenimiento() -> None:
    """M4: mantenimiento periódico (cierra convocatorias vencidas y emite certificados
    pendientes). Lo corre una tarea al arrancar la app cada `INTERVALO_MANTENIMIENTO`;
    ningún GET escribe en la BD."""
    db = new_session()
    try:
        cerrar_convocatorias_vencidas(db)
        emitir_certificados_de_terminados(db)
    finally:
        db.close()


def _count_subquery():
    # Los encargados (tutores) no cuentan como postulantes: sus postulaciones van aparte.
    return (
        select(Postulacion.oportunidad_id, func.count(Postulacion.id).label("n"))
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .where(~Oportunidad.encargados_ids.contains(func.jsonb_build_array(Postulacion.usuario_id)))
        .group_by(Postulacion.oportunidad_id)
        .subquery()
    )


def _motivo_cierre(op: Oportunidad, total: int) -> str | None:
    """Por qué una convocatoria ya no debería recibir postulaciones (None si puede seguir abierta)."""
    if op.fecha_limite_postulacion and op.fecha_limite_postulacion < date.today():
        return "La fecha límite de postulación ya pasó"
    if op.meta_postulantes and total >= op.meta_postulantes:
        return "Se alcanzó la meta de postulaciones"
    return None


def cerrar_convocatorias_vencidas(db: DbSession) -> None:
    """Cierra las convocatorias abiertas cuya fecha límite pasó o que alcanzaron su meta de postulantes."""
    counts = _count_subquery()
    ids = db.scalars(
        select(Oportunidad.id)
        .outerjoin(counts, counts.c.oportunidad_id == Oportunidad.id)
        .where(
            Oportunidad.estado.in_(ESTADOS_OPORTUNIDAD_ABIERTOS),
            or_(
                Oportunidad.fecha_limite_postulacion < date.today(),
                and_(Oportunidad.meta_postulantes > 0, func.coalesce(counts.c.n, 0) >= Oportunidad.meta_postulantes),
            ),
        )
    ).all()
    if ids:
        db.execute(update(Oportunidad).where(Oportunidad.id.in_(ids)).values(estado="cerrada"))
        db.commit()


def _dias_presentes(db: DbSession, op: Oportunidad, p: Postulacion) -> int:
    """Días en que el postulante quedó presente, dentro del período del voluntariado."""
    stmt = select(func.count(Asistencia.fecha)).where(
        Asistencia.postulacion_id == p.id, Asistencia.presente.is_(True)
    )
    if op.fecha_inicio_voluntariado:
        stmt = stmt.where(Asistencia.fecha >= op.fecha_inicio_voluntariado)
    if op.fecha_fin_voluntariado:
        stmt = stmt.where(Asistencia.fecha <= op.fecha_fin_voluntariado)
    return int(db.scalar(stmt) or 0)


def _dias_con_lista(db: DbSession, op: Oportunidad) -> set[date]:
    """Fechas dentro del período del voluntariado en las que se pasó lista de asistencia."""
    stmt = (
        select(Asistencia.fecha)
        .join(Postulacion, Postulacion.id == Asistencia.postulacion_id)
        .where(Postulacion.oportunidad_id == op.id)
    )
    if op.fecha_inicio_voluntariado:
        stmt = stmt.where(Asistencia.fecha >= op.fecha_inicio_voluntariado)
    if op.fecha_fin_voluntariado:
        stmt = stmt.where(Asistencia.fecha <= op.fecha_fin_voluntariado)
    return set(db.scalars(stmt.distinct()).all())


def _avisar_certificado_no_emitido(
    db: DbSession, op: Oportunidad, org: Organizacion | None, p: Postulacion, voluntario: Usuario, detalle: str
) -> None:
    """Avisa una sola vez a encargados y administradores de la ONG (la marca queda en la postulación)."""
    if p.aviso_certificado_asistencia:
        return
    p.aviso_certificado_asistencia = datetime.now()
    destinatarios = set(op.encargados_ids or [])
    if org:
        if org.id_usuario_org:
            destinatarios.add(org.id_usuario_org)
        destinatarios |= set(
            db.scalars(
                select(Usuario.id).where(
                    Usuario.organizacion_afiliada == org.id, Usuario.organizacion_rol == "admin"
                )
            )
        )
    destinatarios.discard(voluntario.id)
    notificaciones.notificar_varios(
        db,
        destinatarios,
        "certificado_asistencia",
        "Certificado pendiente por asistencia",
        f"{serializers.nombre_completo(voluntario)}: {detalle} en «{op.titulo}»",
        f"/organizacion/oportunidades/{op.id}",
    )


def emitir_certificados_pendientes(db: DbSession, op: Oportunidad) -> int:
    """Emite por asistencia completa a las listas del período, no por horas declaradas."""
    from injuv.services import certificado as certificado_service
    from injuv.services.catalogo import voluntariado_terminado

    if not voluntariado_terminado(op):
        return 0
    org = db.get(Organizacion, op.organizacion_id)
    plantilla = files.leer_bytes("plantillas_certificado", org.certificado_plantilla) if org else None
    emitidos = 0
    pendientes = [
        p
        for p in db.scalars(
            select(Postulacion).where(
                Postulacion.oportunidad_id == op.id,
                Postulacion.estado == "Seleccionado",
            )
        )
        if not rechazo_participacion(p) and not p.tiene_certificado
    ]
    if not pendientes:
        return 0
    dias_lista = _dias_con_lista(db, op)
    for p in pendientes:
        voluntario = db.get(Usuario, p.usuario_id)
        if not voluntario:
            continue
        presentes = db.scalars(select(Asistencia.fecha).where(
            Asistencia.postulacion_id == p.id, Asistencia.presente.is_(True)
        ))
        faltantes = sorted(dias_lista.difference(presentes))
        if not dias_lista or faltantes:
            detalle = (
                "sin asistencia registrada los días " + ", ".join(d.strftime("%d-%m-%Y") for d in faltantes)
                if faltantes else "sin listas de asistencia"
            )
            _avisar_certificado_no_emitido(db, op, org, p, voluntario, detalle)
            continue
        if plantilla:
            pdf = certificado_service.estampar_sobre_plantilla(plantilla, p, op, org, voluntario)
        else:
            pdf = certificado_service.generar_certificado(p, op, org, voluntario)
        name = files.nombre_certificado(p.id, datetime.now())
        files.guardar_bytes("certificados_voluntarios", name, pdf, "application/pdf")
        files.delete("certificados_voluntarios", p.ruta_certificado_pdf)
        p.ruta_certificado_pdf = name
        p.tiene_certificado = True
        emitidos += 1
        notificaciones.notificar(
            db,
            p.usuario_id,
            "certificado",
            "Tu certificado está listo",
            f"Ya puedes descargar tu certificado de «{op.titulo}» desde tu perfil.",
            "/perfil/voluntariados",
        )
    db.commit()
    return emitidos


def emitir_certificados_de_terminados(db: DbSession) -> None:
    """Emite los certificados pendientes de todos los voluntariados que ya terminaron."""
    ops = db.scalars(
        select(Oportunidad).where(
            Oportunidad.fecha_fin_voluntariado <= date.today(),
            select(Postulacion.id)
            .where(
                Postulacion.oportunidad_id == Oportunidad.id,
                Postulacion.estado == "Seleccionado",
                func.coalesce(Postulacion.tiene_certificado, False) == False,  # noqa: E712
                or_(
                    Postulacion.estado_confirmacion.is_(None),
                    Postulacion.estado_confirmacion != "No confirmado",
                ),
            )
            .exists(),
        )
    ).all()
    for op in ops:
        emitir_certificados_pendientes(db, op)


def get_oportunidad_or_404(db: DbSession, oportunidad_id: int) -> Oportunidad:
    op = db.get(Oportunidad, oportunidad_id)
    if not op:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Oportunidad no encontrada")
    return op


def ensure_can_manage(
    db: DbSession, op: Oportunidad, user: Usuario, solo_admin_org: bool = False, incluir_admin: bool = True
) -> Organizacion | None:
    """Admin INJUV (salvo `incluir_admin=False`, p. ej. gestión de postulantes que es privada), administrador
    de la organización ("super tutor") o, salvo `solo_admin_org`, un integrante encargado del voluntariado
    ("tutor": asistencia, horas, reseñas y correo a sus voluntarios)."""
    org = db.get(Organizacion, op.organizacion_id)
    if (incluir_admin and is_admin(user.rol)) or es_admin_organizacion(user, org):
        return org
    if org and not solo_admin_org and user.organizacion_afiliada == org.id and user.id in (op.encargados_ids or []):
        return org
    raise HTTPException(
        status.HTTP_403_FORBIDDEN,
        "Solo el administrador de la organización puede hacer esto"
        if solo_admin_org
        else "Solo los tutores de este voluntariado o el administrador de la organización pueden hacer esto",
    )


def ensure_can_view(db: DbSession, op: Oportunidad, user: Usuario) -> Organizacion | None:
    """Lectura de postulantes, fichas y documentos personales: administrador de la organización o un
    integrante encargado (tutor) de ese voluntariado. El admin INJUV no accede (privacidad)."""
    org = db.get(Organizacion, op.organizacion_id)
    if es_admin_organizacion(user, org):
        return org
    if org and user.organizacion_afiliada == org.id:
        return org
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No tienes permisos sobre esta oportunidad")


def ensure_can_view_member(db: DbSession, op: Oportunidad, user: Usuario) -> Organizacion | None:
    """Lectura del voluntariado para todo integrante de la organización (modo lectura); excluye al admin
    INJUV, que solo conoce los contadores."""
    org = db.get(Organizacion, op.organizacion_id)
    if org and (es_admin_organizacion(user, org) or user.organizacion_afiliada == org.id):
        return org
    raise HTTPException(status.HTTP_403_FORBIDDEN, "No tienes permisos sobre esta oportunidad")


def _encargados_validos(db: DbSession, org: Organizacion | None, ids: list[int]) -> list[int]:
    """Solo integrantes de la organización (administrador o miembros), sin repetir."""
    unicos = list(dict.fromkeys(ids))
    if org is None:
        return unicos
    validos = {org.id_usuario_org} if org.id_usuario_org else set()
    validos |= set(db.scalars(select(Usuario.id).where(Usuario.organizacion_afiliada == org.id)))
    if any(i not in validos for i in unicos):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Los encargados deben ser integrantes de la organización")
    return unicos


def _serialize(db: DbSession, op: Oportunidad, con_telefono: bool = True) -> dict[str, Any]:
    org = db.get(Organizacion, op.organizacion_id)
    n = db.scalar(
        select(func.count(Postulacion.id)).where(
            Postulacion.oportunidad_id == op.id,
            Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
        )
    ) or 0
    return serializers.oportunidad(op, org, n, con_telefono)


def _puede_ver_telefono(user: Usuario | None, org: Organizacion | None) -> bool:
    """El teléfono del encargado lo ve solo el equipo: INJUV o integrantes de la organización."""
    if not user:
        return False
    return is_admin(user.rol) or bool(
        org and (es_admin_organizacion(user, org) or user.organizacion_afiliada == org.id)
    )


def _apply_body(op: Oportunidad, body: OportunidadBody) -> None:
    for field, value in body.model_dump(exclude={"ubicaciones", "preguntas"}).items():
        setattr(op, _FIELD_MAP.get(field, field), value)
    op.preguntas = [q.model_dump() for q in body.preguntas]
    if body.ubicaciones:
        # La primera ubicación es la principal: queda también en los campos clásicos
        # para que filtros, la app móvil y datos antiguos sigan funcionando.
        op.ubicaciones = [u.model_dump() for u in body.ubicaciones]
        principal = op.ubicaciones[0]
        op.region_opor, op.ciudad_opor, op.comuna_opor = principal["region"], principal["ciudad"], principal["comuna"]
    else:
        op.ubicaciones = [
            {"region": op.region_opor, "ciudad": op.ciudad_opor, "comuna": op.comuna_opor}
        ] if op.region_opor else []


@router.get("")
def listar(
    db: DbSession,
    estado: str | None = Query(None, description="activa | abierta | cerrada | todas"),
    region: str | None = None,
    area: str | None = None,
    q: str | None = None,
    organizacion_id: int | None = None,
    limit: int = Query(200, ge=1, le=500),
) -> list[dict[str, Any]]:
    counts = _count_subquery()
    stmt = (
        select(Oportunidad, Organizacion, func.coalesce(counts.c.n, 0))
        .outerjoin(Organizacion, Organizacion.id == Oportunidad.organizacion_id)
        .outerjoin(counts, counts.c.oportunidad_id == Oportunidad.id)
        .order_by(Oportunidad.created_at.desc().nullslast(), Oportunidad.id.desc())
        .limit(limit)
    )
    if estado and estado != "todas":
        stmt = stmt.where(Oportunidad.estado == estado)
    elif not estado:
        stmt = stmt.where(Oportunidad.estado.in_(ESTADOS_OPORTUNIDAD_ABIERTOS))
    if region:
        stmt = stmt.where(
            or_(
                Oportunidad.region_opor.ilike(f"%{region}%"),
                Organizacion.region.ilike(f"%{region}%"),
                cast(Oportunidad.ubicaciones, Text).ilike(f"%{region}%"),
            )
        )
    if area:
        stmt = stmt.where(Oportunidad.tipo_de_voluntariado.ilike(f"%{area}%"))
    if q:
        stmt = stmt.where(or_(Oportunidad.titulo.ilike(f"%{q}%"), Oportunidad.descripcion.ilike(f"%{q}%")))
    if organizacion_id:
        stmt = stmt.where(Oportunidad.organizacion_id == organizacion_id)
    return [serializers.oportunidad(op, org, n) for op, org, n in db.execute(stmt).all()]


@router.get("/mias")
def listar_de_mi_organizacion(db: DbSession, org: MemberOrganization, user: CurrentUser) -> list[dict[str, Any]]:
    """Todos los voluntariados de la organización; `puede_gestionar` indica si la cuenta puede operar
    (administradora de la organización o tutora de ese voluntariado)."""
    lista = listar(db, estado="todas", organizacion_id=org.id, limit=500)
    telefonos = dict(
        db.execute(
            select(Oportunidad.id, Oportunidad.responsable_telefono).where(Oportunidad.organizacion_id == org.id)
        ).all()
    )
    admin_org = es_admin_organizacion(user, org)
    for item in lista:
        item["puede_gestionar"] = admin_org or user.id in (item.get("encargados_ids") or [])
        item["responsable_telefono"] = telefonos.get(item["id"]) or ""
    return lista


@router.get("/tutorias")
def listar_mis_tutorias(db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """Voluntariados de su organización donde la cuenta es tutora (encargada), para la web y la app."""
    counts = _count_subquery()
    stmt = (
        select(Oportunidad, Organizacion, func.coalesce(counts.c.n, 0))
        .join(Organizacion, Organizacion.id == Oportunidad.organizacion_id)
        .outerjoin(counts, counts.c.oportunidad_id == Oportunidad.id)
        .where(
            Oportunidad.encargados_ids.contains([user.id]),
            or_(Organizacion.id_usuario_org == user.id, Oportunidad.organizacion_id == user.organizacion_afiliada),
        )
        .order_by(Oportunidad.created_at.desc())
    )
    return [serializers.oportunidad(op, org, n, con_telefono=True) for op, org, n in db.execute(stmt).all()]


@router.get("/{oportunidad_id}")
def obtener(oportunidad_id: int, db: DbSession, user: OptionalUser) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    data = _serialize(db, op, _puede_ver_telefono(user, db.get(Organizacion, op.organizacion_id)))
    data["mi_postulacion"] = None
    if user:
        p = db.scalar(
            select(Postulacion).where(Postulacion.oportunidad_id == op.id, Postulacion.usuario_id == user.id)
        )
        if p:
            data["mi_postulacion"] = {"id": p.id, "estado": p.estado, "estado_confirmacion": p.estado_confirmacion}
    return data


_CAMPOS_FECHA = {
    "fecha_limite_postulacion": "Cierre de postulaciones",
    "fecha_inicio_voluntariado": "Inicio del voluntariado",
    "fecha_fin_voluntariado": "Término del voluntariado",
}


def _no_en_el_pasado(valores: dict[str, date | None]) -> None:
    hoy = date.today()
    for campo, valor in valores.items():
        if valor and valor < hoy:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{_CAMPOS_FECHA[campo]}: la fecha no puede quedar en el pasado")


@router.post("", status_code=status.HTTP_201_CREATED)
def crear(body: OportunidadBody, db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    _no_en_el_pasado({c: getattr(body, c) for c in _CAMPOS_FECHA})
    op = Oportunidad(organizacion_id=org.id, estado="activa", created_at=datetime.now())
    _apply_body(op, body)
    op.encargados_ids = _encargados_validos(db, org, body.encargados_ids)
    db.add(op)
    db.flush()
    notificaciones.notificar_varios(
        db,
        set(op.encargados_ids) - {org.id_usuario_org},
        "encargado_asignado",
        "Te asignaron un voluntariado",
        f"«{op.titulo}» quedó a tu cargo",
        f"/organizacion/oportunidades/{op.id}",
    )
    db.commit()
    db.refresh(op)
    return _serialize(db, op)


@router.put("/{oportunidad_id}")
def actualizar(
    oportunidad_id: int, body: OportunidadBody, db: DbSession, user: CurrentUser, background: BackgroundTasks
) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org = ensure_can_manage(db, op, user, solo_admin_org=True)
    cambios = _cambios_de_fecha(op, {c: getattr(body, c) for c in _CAMPOS_FECHA})
    _no_en_el_pasado({c: nuevo for c, (_, nuevo) in cambios.items()})
    anteriores = set(op.encargados_ids or [])
    encargados = _encargados_validos(db, org, body.encargados_ids)
    _apply_body(op, body)
    op.encargados_ids = encargados
    notificaciones.notificar_varios(
        db,
        set(encargados) - anteriores - {user.id},
        "encargado_asignado",
        "Te asignaron un voluntariado",
        f"«{op.titulo}» quedó a tu cargo",
        f"/organizacion/oportunidades/{op.id}",
    )
    db.commit()
    _avisar_cambio_fechas(db, op, cambios, None, background)
    return _serialize(db, op)


def _cambios_de_fecha(op: Oportunidad, nuevas: dict[str, date | None]) -> dict[str, tuple[date | None, date | None]]:
    return {c: (getattr(op, c), v) for c, v in nuevas.items() if getattr(op, c) != v}


def _avisar_cambio_fechas(
    db: DbSession,
    op: Oportunidad,
    cambios: dict[str, tuple[date | None, date | None]],
    motivo: str | None,
    background: BackgroundTasks,
) -> None:
    """Avisa por correo a quienes siguen en proceso (no a no seleccionados ni a quienes se retiraron)."""
    if not cambios:
        return
    detalle = [(_CAMPOS_FECHA[c], antes, despues) for c, (antes, despues) in cambios.items()]
    rows = db.execute(
        select(Usuario.email, Usuario.nombre)
        .join(Postulacion, Postulacion.usuario_id == Usuario.id)
        .where(
            Postulacion.oportunidad_id == op.id,
            Postulacion.estado.not_in(("No seleccionado", ESTADO_DECLINADA)),
            Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
        )
    ).all()
    de = mailer.remitente(db.get(Organizacion, op.organizacion_id))
    for email, nombre in rows:
        background.add_task(mailer.notify_cambio_fechas, email, nombre or "", op.titulo, detalle, motivo, de)


@router.patch("/{oportunidad_id}/fechas")
def cambiar_fechas(
    oportunidad_id: int, body: FechasBody, db: DbSession, user: CurrentUser, background: BackgroundTasks
) -> dict[str, Any]:
    """Modificar o aplazar el cierre de postulaciones y el período del voluntariado."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_manage(db, op, user, solo_admin_org=True)
    cambios = _cambios_de_fecha(op, {c: getattr(body, c) for c in _CAMPOS_FECHA})
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No cambiaste ninguna fecha")
    _no_en_el_pasado({c: nuevo for c, (_, nuevo) in cambios.items()})
    for campo, (_, nuevo) in cambios.items():
        setattr(op, campo, nuevo)
    db.commit()
    _avisar_cambio_fechas(db, op, cambios, body.motivo, background)
    return _serialize(db, op)


@router.patch("/{oportunidad_id}/estado")
def cambiar_estado(
    oportunidad_id: int,
    body: EstadoOportunidadBody,
    db: DbSession,
    user: CurrentUser,
    background: BackgroundTasks,
) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org = ensure_can_manage(db, op, user, solo_admin_org=True)
    if body.estado != "cerrada":
        total = db.scalar(
            select(func.count(Postulacion.id)).where(
                Postulacion.oportunidad_id == op.id,
                Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
            )
        ) or 0
        if motivo := _motivo_cierre(op, total):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"No se puede reabrir: {motivo.lower()}. Edita la fecha límite o la meta primero.",
            )
    de = mailer.remitente(org)
    anterior, op.estado = op.estado, body.estado
    db.commit()
    if body.estado == "cerrada" and anterior != "cerrada":
        rows = db.execute(
            select(Usuario.email, Usuario.nombre)
            .join(Postulacion, Postulacion.usuario_id == Usuario.id)
            .where(
                Postulacion.oportunidad_id == op.id,
                Postulacion.estado != "No seleccionado",
                Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
            )
        ).all()
        for email, nombre in rows:
            background.add_task(mailer.notify_oportunidad_cerrada, email, nombre or "", op.titulo, de)
        emitir_certificados_pendientes(db, op)
    return _serialize(db, op)


@router.delete("/{oportunidad_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar(
    oportunidad_id: int, db: DbSession, user: CurrentUser, background: BackgroundTasks, motivo: str | None = None
) -> None:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org = ensure_can_manage(db, op, user, solo_admin_org=True)
    # Cuando elimina el INJUV (no el admin de la organización), el motivo es obligatorio
    # y se envía por correo al administrador de la organización.
    motivo_limpio = (motivo or "").strip()
    if is_admin(user.rol) and not motivo_limpio:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Indica el motivo de la eliminación")
    postulaciones = db.scalars(select(Postulacion).where(Postulacion.oportunidad_id == op.id)).all()
    # M8: un voluntariado con certificados emitidos u horas registradas no se puede borrar.
    if any(
        p.tiene_certificado
        or p.ruta_certificado_pdf
        or (p.estado == "Seleccionado" and (p.horas_voluntariado or 0) > 0)
        for p in postulaciones
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Este voluntariado ya tiene participantes certificados; ciérralo en lugar de eliminarlo",
        )
    pids = [p.id for p in postulaciones]
    # M8: todo lo asociado se borra en la misma transacción (los archivos, con errores solo logueados).
    if pids:
        db.execute(delete(Asistencia).where(Asistencia.postulacion_id.in_(pids)))
        db.execute(delete(ReporteResena).where(ReporteResena.postulacion_id.in_(pids)))
    db.execute(delete(ForoMensaje).where(ForoMensaje.oportunidad_id == op.id))
    db.execute(
        delete(Notificacion).where(
            or_(
                Notificacion.enlace == f"/organizacion/oportunidades/{op.id}",
                Notificacion.enlace.like(f"%/oportunidades/{op.id}/%"),
                Notificacion.enlace.like(f"%/oportunidades/{op.id}?%"),
            )
        )
    )
    for doc in db.scalars(select(AcademiaDocumento).where(AcademiaDocumento.oportunidad_id == op.id)):
        files.delete("repositorio_academia", doc.archivo_filename)
        db.delete(doc)
    for p in postulaciones:
        files.delete("certificados_voluntarios", p.ruta_certificado_pdf)
        db.delete(p)
    db.flush()  # la BD exige borrar las postulaciones antes que el voluntariado (clave foránea)
    files.delete(IMAGEN_FOLDER, op.imagen_filename)
    if is_admin(user.rol) and org and org.id_usuario_org:
        admin_org = db.get(Usuario, org.id_usuario_org)
        if admin_org and admin_org.id != user.id:
            nombre = f"{admin_org.nombre or ''} {admin_org.apellido or ''}".strip()
            notificaciones.notificar(
                db,
                admin_org.id,
                "voluntariado_eliminado",
                "El INJUV eliminó un voluntariado",
                f"«{op.titulo}» fue eliminado junto con sus postulaciones. Motivo: {motivo_limpio}",
                "/organizacion/oportunidades",
            )
            background.add_task(
                mailer.notify_voluntariado_eliminado, admin_org.email, nombre, op.titulo, motivo_limpio
            )
    db.delete(op)
    db.commit()


def _exigir_no_admin(db: DbSession, op: Oportunidad, user: Usuario) -> None:
    """Privacidad de los postulantes: el equipo INJUV solo ve la cantidad por voluntariado,
    no sus datos personales. La excepción es el voluntariado de la organización que el propio
    admin INJUV administra (p. ej. el INJUV publicando como organización): ahí actúa como
    administrador de esa organización, no como auditor de la plataforma."""
    if is_admin(user.rol):
        org = db.get(Organizacion, op.organizacion_id)
        if not es_admin_organizacion(user, org):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "El equipo INJUV solo ve la cantidad de postulantes de cada voluntariado",
            )


@router.get("/{oportunidad_id}/postulaciones")
def postulantes(oportunidad_id: int, db: DbSession, user: CurrentUser, estado: str | None = None) -> list[dict[str, Any]]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    _exigir_no_admin(db, op, user)
    ensure_can_view(db, op, user)
    stmt = (
        select(Postulacion, Usuario)
        .outerjoin(Usuario, Usuario.id == Postulacion.usuario_id)
        .where(Postulacion.oportunidad_id == op.id)
        .order_by(Postulacion.created_at.desc().nullslast())
    )
    if estado:
        stmt = stmt.where(Postulacion.estado == estado)
    dias_lista = len(_dias_con_lista(db, op))
    return [
        {
            **serializers.postulacion_para_org(p, u, op),
            "dias_asistidos": _dias_presentes(db, op, p),
            "dias_con_lista": dias_lista,
        }
        for p, u in db.execute(stmt).all()
    ]


@router.get("/{oportunidad_id}/asistencias")
def asistencias_dia(oportunidad_id: int, fecha: date, db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """Asistencia registrada en una fecha concreta (historial diario del voluntariado)."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_view_member(db, op, user)
    rows = db.scalars(
        select(Asistencia)
        .join(Postulacion, Postulacion.id == Asistencia.postulacion_id)
        .where(Postulacion.oportunidad_id == op.id, Asistencia.fecha == fecha)
    ).all()
    return [{"postulacion_id": r.postulacion_id, "presente": r.presente} for r in rows]


@router.put("/{oportunidad_id}/asistencias")
def guardar_asistencias_dia(oportunidad_id: int, body: AsistenciaDiaBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    """Guarda la lista de un día: upsert por postulante y el flag de actividad sigue el 100% de asistencia."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_manage(db, op, user, incluir_admin=False)
    # M17: solo días del período del voluntariado y nunca un día futuro.
    if body.fecha > date.today():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes pasar lista de un día futuro")
    if (op.fecha_inicio_voluntariado and body.fecha < op.fecha_inicio_voluntariado) or (
        op.fecha_fin_voluntariado and body.fecha > op.fecha_fin_voluntariado
    ):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La fecha está fuera del período del voluntariado")
    validos = {
        p.id: p
        for p in db.scalars(
            select(Postulacion).where(
                Postulacion.oportunidad_id == op.id,
                Postulacion.estado == "Seleccionado",
            )
        ).all()
        if not rechazo_participacion(p)
    }
    guardados = 0
    for reg in body.registros:
        p = validos.get(reg.postulacion_id)
        if p is None:
            continue
        row = db.get(Asistencia, (p.id, body.fecha))
        if row is None:
            db.add(Asistencia(postulacion_id=p.id, fecha=body.fecha, presente=reg.presente, registrado_por=user.id, updated_at=datetime.now()))
        else:
            row.presente = reg.presente
            row.registrado_por = user.id
            row.updated_at = datetime.now()
        guardados += 1
    for p in validos.values():
        registros = db.scalars(select(Asistencia).where(Asistencia.postulacion_id == p.id)).all()
        p.asistencia_actividad = ("SI" if all(r.presente for r in registros) else "No") if registros else None
    db.commit()
    return {"fecha": body.fecha.isoformat(), "registrados": guardados}


@router.get("/{oportunidad_id}/asistencias/resumen")
def resumen_asistencias(oportunidad_id: int, db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """P3: totales por voluntario — días en que apareció en una lista y días presente."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_view(db, op, user)
    rows = db.execute(
        select(
            Asistencia.postulacion_id,
            func.count().label("dias_lista"),
            func.count().filter(Asistencia.presente).label("dias_presente"),
        )
        .join(Postulacion, Postulacion.id == Asistencia.postulacion_id)
        .where(Postulacion.oportunidad_id == op.id)
        .group_by(Asistencia.postulacion_id)
    ).all()
    return [
        {"postulacion_id": pid, "dias_lista": dias, "dias_presente": presentes}
        for pid, dias, presentes in rows
    ]


def _validar_respuestas(op: Oportunidad, respuestas: dict[str, str]) -> dict[str, str]:
    """Respuestas limpias y validadas contra las preguntas de la convocatoria (lanza 400 si faltan o son inválidas)."""
    preguntas = {q.get("id"): q for q in (op.preguntas or []) if isinstance(q, dict) and q.get("id")}
    limpias: dict[str, str] = {}
    for pid, q in preguntas.items():
        resp = (respuestas.get(pid) or "").strip()[:1000]
        if not resp:
            if q.get("obligatoria", True):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f'Falta responder la pregunta: "{q.get("texto", "")}"')
            continue
        tipo = q.get("tipo")
        if tipo == "si_no" and resp not in ("Sí", "No"):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f'La respuesta a "{q.get("texto", "")}" debe ser Sí o No')
        if tipo == "alternativas":
            opciones = q.get("opciones") or []
            # Selección múltiple: varias alternativas separadas por salto de línea (una sola también vale).
            elegidas = list(dict.fromkeys(x.strip() for x in resp.split("\n") if x.strip())) if q.get("multiple") else [resp]
            if not elegidas or any(x not in opciones for x in elegidas):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f'La respuesta a "{q.get("texto", "")}" no es una de las alternativas')
            resp = "\n".join(elegidas)
        limpias[pid] = resp
    return limpias


def _encargados_detalle(db: DbSession, op: Oportunidad, org: Organizacion | None) -> list[dict[str, Any]]:
    ids = [x for x in (op.encargados_ids or []) if isinstance(x, int)]
    por_id = {u.id: u for u in db.scalars(select(Usuario).where(Usuario.id.in_(ids)))} if ids else {}
    return [
        {
            "id": u.id,
            "nombre": (u.nombre or "").strip(),
            "apellido": (u.apellido or "").strip(),
            "email": u.email or "",
            "miembro": bool(org and (u.id == org.id_usuario_org or u.organizacion_afiliada == org.id)),
        }
        for u in (por_id[i] for i in ids if i in por_id)
    ]


@router.get("/{oportunidad_id}/encargados")
def listar_encargados(oportunidad_id: int, db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """Encargados con nombre y correo; `miembro` indica si pertenecen a la organización o son externos."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    return _encargados_detalle(db, op, ensure_can_view_member(db, op, user))


@router.put("/{oportunidad_id}/encargados")
def actualizar_encargados(
    oportunidad_id: int, body: EncargadosBody, db: DbSession, user: CurrentUser
) -> list[dict[str, Any]]:
    """Solo cambia los encargados (lo usa la app móvil; la web los envía junto al formulario completo).
    Solo el administrador de la organización asigna tutores, y deben ser integrantes."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    org = ensure_can_manage(db, op, user, solo_admin_org=True)
    anteriores = set(op.encargados_ids or [])
    op.encargados_ids = _encargados_validos(db, org, body.encargados_ids)
    notificaciones.notificar_varios(
        db,
        set(op.encargados_ids) - anteriores - {user.id},
        "encargado_asignado",
        "Te asignaron un voluntariado",
        f"«{op.titulo}» quedó a tu cargo",
        f"/organizacion/oportunidades/{op.id}",
    )
    db.commit()
    return _encargados_detalle(db, op, org)


@router.post("/{oportunidad_id}/postular", status_code=status.HTTP_201_CREATED)
def postular(
    oportunidad_id: int, db: DbSession, user: CurrentUser, background: BackgroundTasks, body: PostularBody | None = None
) -> dict[str, Any]:
    # SELECT ... FOR UPDATE: bloquea la fila del voluntariado para que dos postulaciones
    # simultáneas del mismo usuario no puedan crear duplicados.
    op = db.scalar(select(Oportunidad).where(Oportunidad.id == oportunidad_id).with_for_update())
    if not op:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Oportunidad no encontrada")
    require_voluntario(db, user)
    if normalize_role(user.rol) != "user":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo las cuentas de voluntario pueden postular")
    existente = db.scalar(
        select(Postulacion).where(Postulacion.oportunidad_id == op.id, Postulacion.usuario_id == user.id)
    )
    if existente:
        # Retirarse es definitivo: quien declinó o no confirmó no vuelve a postular.
        if rechazo_participacion(existente):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Ya te retiraste de este voluntariado y no puedes volver a postular",
            )
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya postulaste a esta oportunidad")
    total = db.scalar(
        select(func.count(Postulacion.id)).where(
            Postulacion.oportunidad_id == op.id,
            Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
        )
    ) or 0
    if op.estado in ESTADOS_OPORTUNIDAD_ABIERTOS and (motivo := _motivo_cierre(op, total)):
        op.estado = "cerrada"
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, motivo)
    if op.estado not in ESTADOS_OPORTUNIDAD_ABIERTOS:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La oportunidad no está recibiendo postulaciones")
    now = datetime.now()
    p = Postulacion(
        usuario_id=user.id,
        oportunidad_id=op.id,
        estado="Pendiente de revisión",
        estado_confirmacion="Pendiente",
        asistencia_capacitacion="No aplica",
        asistencia_actividad="No aplica",
        tiene_certificado=False,
        resena_org_publica=False,
        horas_voluntariado=0,
        respuestas=_validar_respuestas(op, (body.respuestas if body else {}) or {}),
        created_at=now,
        updated_at=now,
    )
    db.add(p)
    # Esta postulación completa la meta: la convocatoria se cierra en el mismo momento
    if op.meta_postulantes and total + 1 >= op.meta_postulantes:
        op.estado = "cerrada"
    db.commit()
    org = db.get(Organizacion, op.organizacion_id)
    admin_ids = {org.id_usuario_org} if org and org.id_usuario_org else set()
    if org:
        admin_ids |= set(
            db.scalars(
                select(Usuario.id).where(
                    Usuario.organizacion_afiliada == org.id, Usuario.organizacion_rol == "admin"
                )
            )
        )
    for admin_id in admin_ids:
        notificaciones.notificar(
            db,
            admin_id,
            "nueva_postulacion",
            "Nueva postulación",
            f"{(user.nombre or 'Un voluntario').strip()} postuló a «{op.titulo}»",
            f"/organizacion/oportunidades/{op.id}",
        )
    notificaciones.notificar(
        db,
        user.id,
        "postulacion_enviada",
        "Postulación enviada",
        f"Tu postulación a «{op.titulo}» fue recibida por {(org.nombre if org else 'la organización') or 'la organización'}",
        "/perfil",
    )
    db.commit()
    background.add_task(
        mailer.notify_postulacion_creada,
        user.email,
        user.nombre or "",
        op.titulo,
        (org.nombre if org else "") or "",
        mailer.remitente(org),
    )
    return {"id": p.id, "estado": p.estado}


def _enviar_correo_masivo(destinatarios, asunto: str, mensaje: str, titulo: str, org_nombre: str, de) -> None:
    """A7: envío masivo en segundo plano; un correo que falla solo queda en el log."""
    for email, nombre in destinatarios:
        try:
            mailer.send_mensaje_masivo(email, nombre or "", asunto, mensaje, titulo, org_nombre, de)
        except Exception:  # noqa: BLE001
            logger.exception("Falló el correo masivo a %s", email)


@router.post("/{oportunidad_id}/correo-masivo")
def correo_masivo(
    oportunidad_id: int, body: CorreoMasivoBody, db: DbSession, user: CurrentUser, background: BackgroundTasks
) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org = ensure_can_manage(db, op, user, incluir_admin=False)
    if not mailer.is_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El correo saliente no está configurado en el servidor")
    stmt = (
        select(Usuario.email, Usuario.nombre)
        .join(Postulacion, Postulacion.usuario_id == Usuario.id)
        .where(
            Postulacion.oportunidad_id == op.id,
            Postulacion.usuario_id.not_in(op.encargados_ids or [-1]),
        )
    )
    if body.filtro_estado != "todos":
        stmt = stmt.where(Postulacion.estado == body.filtro_estado)
    if not is_admin(user.rol) and not es_admin_organizacion(user, org):
        # Un tutor solo escribe a los voluntarios que participan en su voluntariado.
        stmt = stmt.where(Postulacion.estado == "Seleccionado", Postulacion.estado_confirmacion != "No confirmado")
    destinatarios = db.execute(stmt).all()
    if not destinatarios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No hay postulantes para ese filtro")
    background.add_task(
        _enviar_correo_masivo,
        destinatarios,
        body.asunto,
        body.mensaje,
        op.titulo,
        (org.nombre if org else "") or "INJUV",
        mailer.remitente(org),
    )
    return {"total": len(destinatarios)}


IMAGEN_FOLDER = "imagenes_oportunidades"


@router.get("/{oportunidad_id}/imagen")
def imagen_oportunidad(oportunidad_id: int, db: DbSession):
    """Imagen de la convocatoria (pública)."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    return files.send(IMAGEN_FOLDER, op.imagen_filename)


@router.put("/{oportunidad_id}/imagen")
async def subir_imagen(
    oportunidad_id: int, db: DbSession, user: CurrentUser, imagen: UploadFile = File(...)
) -> dict[str, Any]:
    """Banner opcional de la convocatoria: lo sube el encargado, el administrador de la org o INJUV."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_manage(db, op, user, solo_admin_org=True)
    name, _, _ = await files.save_upload(imagen, IMAGEN_FOLDER, f"op_{op.id}", files.IMAGE_EXTS, 5)
    files.delete(IMAGEN_FOLDER, op.imagen_filename)
    op.imagen_filename = name
    db.commit()
    return {"tiene_imagen": True}


@router.delete("/{oportunidad_id}/imagen")
def quitar_imagen(oportunidad_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    ensure_can_manage(db, op, user, solo_admin_org=True)
    files.delete(IMAGEN_FOLDER, op.imagen_filename)
    op.imagen_filename = None
    db.commit()
    return {"tiene_imagen": False}
