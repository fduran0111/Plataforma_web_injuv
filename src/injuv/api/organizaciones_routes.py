"""Organizaciones: directorio público, gestión de la propia organización y solicitudes de alta."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import and_, extract, func, or_, select

from injuv.api.deps import CurrentUser, DbSession, MemberOrganization, OwnOrganization
from injuv.db.models import Oportunidad, Organizacion, Postulacion, ReporteResena, SolicitudOrganizacion, Usuario
from injuv.schemas.perfiles import MiembroBody, MiembroRolBody, OrganizacionBody, SolicitudOrganizacionBody
from injuv.services import files, mailer, notificaciones, reportes_excel, serializers
from injuv.services.certificado import MESES, generar_certificado
from injuv.services.catalogo import ESTADO_DECLINADA, limpiar_rut, rechazo_participacion, voluntariado_terminado

router = APIRouter(prefix="/organizaciones", tags=["Organizaciones"])

LOGO_FOLDER = "logos_organizaciones"
BANNER_FOLDER = "banners_organizaciones"
CERT_FOLDER = "certificaciones_organizaciones"


def _get_org(db: DbSession, org_id: int) -> Organizacion:
    org = db.get(Organizacion, org_id)
    if not org:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organización no encontrada")
    return org


def _detalle(db: DbSession, org: Organizacion) -> dict[str, Any]:
    n = db.scalar(select(func.count(Oportunidad.id)).where(Oportunidad.organizacion_id == org.id)) or 0
    data = serializers.organizacion(org, n)
    stats = db.execute(
        select(func.count(Postulacion.id), func.avg(Postulacion.calificacion_usuario_org))
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .where(
            Oportunidad.organizacion_id == org.id,
            ~Oportunidad.encargados_ids.contains(func.jsonb_build_array(Postulacion.usuario_id)),
        )
    ).one()
    data["total_postulaciones"] = stats[0] or 0
    data["calificacion_promedio"] = round(float(stats[1]), 1) if stats[1] is not None else None
    data["certificacion"] = [
        {"nombre": c.get("nombre") or c.get("archivo"), "archivo": c.get("archivo"), "subido_en": c.get("subido_en")}
        for c in data["certificacion"]
        if isinstance(c, dict) and c.get("archivo")
    ]
    return data


def _resenas(db: DbSession, org_id: int, solo_publicas: bool) -> list[dict[str, Any]]:
    stmt = (
        select(Postulacion, Oportunidad.titulo, Usuario)
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .outerjoin(Usuario, Usuario.id == Postulacion.usuario_id)
        .where(
            Oportunidad.organizacion_id == org_id,
            or_(
                and_(Postulacion.resena_usuario.is_not(None), Postulacion.resena_usuario != ""),
                Postulacion.calificacion_usuario_org.is_not(None),
            ),
        )
        .order_by(Postulacion.updated_at.desc().nullslast())
    )
    if solo_publicas:
        stmt = stmt.where(Postulacion.resena_usuario_publica.is_not(False))
    rows = db.execute(stmt).all()
    reportadas: set[int] = set()
    if not solo_publicas and rows:
        reportadas = set(
            db.scalars(
                select(ReporteResena.postulacion_id).where(
                    ReporteResena.postulacion_id.in_([p.id for p, _, _ in rows]), ReporteResena.estado == "pendiente"
                )
            ).all()
        )
    return [
        {
            "postulacion_id": p.id,
            "oportunidad_id": p.oportunidad_id,
            "oportunidad_titulo": titulo,
            "usuario_nombre": serializers.nombre_completo(u),
            "resena": p.resena_usuario or "",
            "calificacion": float(p.calificacion_usuario_org) if p.calificacion_usuario_org is not None else None,
            "es_publica": p.resena_usuario_publica is not False,
            "fecha": p.updated_at or p.created_at,
            **({"reporte_pendiente": p.id in reportadas} if not solo_publicas else {}),
        }
        for p, titulo, u in rows
    ]


# ---------- Público ----------


@router.get("")
def listar(
    db: DbSession,
    response: Response,
    q: str | None = None,
    region: str | None = None,
    limite: int = Query(200, ge=1, le=200),
    desde: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    counts = (
        select(Oportunidad.organizacion_id, func.count(Oportunidad.id).label("n"))
        .group_by(Oportunidad.organizacion_id)
        .subquery()
    )
    stmt = (
        select(Organizacion, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.organizacion_id == Organizacion.id)
        .order_by(Organizacion.nombre)
    )
    if q:
        stmt = stmt.where(or_(Organizacion.nombre.ilike(f"%{q}%"), Organizacion.area_trabajo.ilike(f"%{q}%")))
    if region:
        stmt = stmt.where(Organizacion.region.ilike(f"%{region}%"))
    response.headers["X-Total-Count"] = str(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())))
    stmt = stmt.order_by(Organizacion.id).limit(limite).offset(desde)
    return [serializers.organizacion(o, n) for o, n in db.execute(stmt).all()]


@router.get("/mia")
def mi_organizacion(db: DbSession, org: MemberOrganization) -> dict[str, Any]:
    return _detalle(db, org)


@router.get("/solicitudes/mia")
def mis_solicitudes(db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """Solicitudes del usuario, la más reciente primero (la pendiente y el historial)."""
    rows = db.scalars(
        select(SolicitudOrganizacion)
        .where(SolicitudOrganizacion.id_usuario_org == user.id)
        .order_by(SolicitudOrganizacion.created_at.desc())
    )
    return [serializers.solicitud(s, user, None) for s in rows]


@router.get("/mia/resenas")
def mis_resenas(db: DbSession, org: OwnOrganization) -> list[dict[str, Any]]:
    return _resenas(db, org.id, solo_publicas=False)


@router.get("/mia/reportes-resena")
def mis_reportes_resena(db: DbSession, org: OwnOrganization) -> list[dict[str, Any]]:
    """Historial de los reportes que la organización hizo y ya fueron resueltos (últimos 10)."""
    rows = db.execute(
        select(ReporteResena, Postulacion, Oportunidad.titulo, Usuario)
        .join(Postulacion, ReporteResena.postulacion_id == Postulacion.id)
        .join(Oportunidad, Postulacion.oportunidad_id == Oportunidad.id)
        .outerjoin(Usuario, Postulacion.usuario_id == Usuario.id)
        .where(Oportunidad.organizacion_id == org.id, ReporteResena.estado.in_(("resuelto", "descartado")))
        .order_by(ReporteResena.resuelto_at.desc())
        .limit(10)
    ).all()
    return [
        {
            "id": rep.id,
            "estado": rep.estado,
            "motivo": rep.motivo,
            "detalle": rep.detalle,
            "resuelto_at": rep.resuelto_at.isoformat() if rep.resuelto_at else None,
            "voluntario_nombre": serializers.nombre_completo(u),
            "oportunidad_titulo": titulo,
        }
        for rep, _p, titulo, u in rows
    ]


@router.get("/mia/reporte-impacto")
def reporte_impacto(
    db: DbSession,
    org: OwnOrganization,
    anio: int | None = Query(None, ge=2000, le=2100),
    mes: int | None = Query(None, ge=1, le=12),
) -> Response:
    """Excel con las postulaciones de los voluntariados de la organización: todo el historial o solo las
    recibidas en un mes (`anio` + `mes`). Solo sus administradores."""
    if (anio is None) != (mes is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Indica el año y el mes juntos")
    stmt = (
        select(Postulacion, Oportunidad, Usuario)
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .outerjoin(Usuario, Usuario.id == Postulacion.usuario_id)
        .where(Oportunidad.organizacion_id == org.id)
        .order_by(Oportunidad.titulo, Oportunidad.id, Postulacion.created_at)
    )
    if mes:
        stmt = stmt.where(
            extract("year", Postulacion.created_at) == anio, extract("month", Postulacion.created_at) == mes
        )
    filas = [tuple(f) for f in db.execute(stmt).all()]
    periodo = f"{MESES[mes - 1]} de {anio}" if mes else None
    sufijo = f"{anio}_{mes:02d}" if mes else f"{datetime.now():%Y%m%d}"
    return Response(
        reportes_excel.generar_excel_impacto(org, filas, periodo),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="reporte_impacto_{sufijo}.xlsx"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{org_id}")
def detalle(org_id: int, db: DbSession) -> dict[str, Any]:
    data = _detalle(db, _get_org(db, org_id))
    for key in ("rut", "id_usuario_org"):
        data.pop(key, None)
    return data


@router.get("/{org_id}/logo")
def logo(org_id: int, db: DbSession) -> FileResponse:
    org = db.get(Organizacion, org_id)
    return files.send(LOGO_FOLDER, org.logo_filename if org else None)


@router.get("/{org_id}/banner")
def banner(org_id: int, db: DbSession) -> FileResponse:
    org = db.get(Organizacion, org_id)
    return files.send(BANNER_FOLDER, org.banner_filename if org else None)


@router.get("/{org_id}/resenas")
def resenas_publicas(org_id: int, db: DbSession) -> list[dict[str, Any]]:
    _get_org(db, org_id)
    return _resenas(db, org_id, solo_publicas=True)


@router.get("/{org_id}/certificaciones/{archivo}")
def descargar_certificacion(org_id: int, archivo: str, db: DbSession) -> FileResponse:
    org = _get_org(db, org_id)
    cert = next((c for c in (org.certificacion or []) if isinstance(c, dict) and c.get("archivo") == archivo), None)
    if not cert:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Certificación no encontrada")
    return files.send(CERT_FOLDER, archivo, cert.get("nombre") or archivo)


# ---------- Organización propia ----------


@router.put("/mia")
def actualizar(body: OrganizacionBody, db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    if body.email_contacto:
        otra = db.scalar(
            select(Organizacion.id).where(Organizacion.email_contacto == body.email_contacto, Organizacion.id != org.id)
        )
        if otra:
            raise HTTPException(status.HTTP_409_CONFLICT, "Ese correo ya lo usa otra organización")
    # exclude_unset: campos no enviados no se sobrescriben con null (igual que PUT /usuarios/me).
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(org, field, value)
    db.commit()
    return _detalle(db, org)


@router.post("/mia/logo")
async def subir_logo(db: DbSession, org: OwnOrganization, imagen: UploadFile = File(...)) -> dict[str, Any]:
    name, _, _ = await files.save_upload(imagen, LOGO_FOLDER, f"org_{org.id}", files.IMAGE_EXTS, 5)
    files.delete(LOGO_FOLDER, org.logo_filename)
    org.logo_filename = name
    db.commit()
    return _detalle(db, org)


@router.delete("/mia/logo")
def eliminar_logo(db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    files.delete(LOGO_FOLDER, org.logo_filename)
    org.logo_filename = None
    db.commit()
    return _detalle(db, org)


@router.post("/mia/banner")
async def subir_banner(db: DbSession, org: OwnOrganization, imagen: UploadFile = File(...)) -> dict[str, Any]:
    name, _, _ = await files.save_upload(imagen, BANNER_FOLDER, f"banner_org_{org.id}", files.IMAGE_EXTS, 8)
    files.delete(BANNER_FOLDER, org.banner_filename)
    org.banner_filename = name
    db.commit()
    return _detalle(db, org)


@router.delete("/mia/banner")
def eliminar_banner(db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    files.delete(BANNER_FOLDER, org.banner_filename)
    org.banner_filename = None
    db.commit()
    return _detalle(db, org)


@router.post("/mia/certificaciones")
async def subir_certificacion(
    db: DbSession,
    org: OwnOrganization,
    nombre: str = Form(..., min_length=2, max_length=150),
    archivo: UploadFile = File(...),
) -> dict[str, Any]:
    name, _, _ = await files.save_upload(archivo, CERT_FOLDER, f"cert_org_{org.id}", {".pdf", ".jpg", ".jpeg", ".png"}, 10)
    actuales = [c for c in (org.certificacion or []) if isinstance(c, dict)]
    org.certificacion = actuales + [
        {"nombre": nombre.strip(), "archivo": name, "subido_en": datetime.now().isoformat(timespec="seconds")}
    ]
    db.commit()
    return _detalle(db, org)


@router.delete("/mia/certificaciones/{archivo}")
def eliminar_certificacion(archivo: str, db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    actuales = org.certificacion or []
    restantes = [c for c in actuales if not (isinstance(c, dict) and c.get("archivo") == archivo)]
    if len(restantes) == len(actuales):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Certificación no encontrada")
    files.delete(CERT_FOLDER, archivo)
    org.certificacion = restantes
    db.commit()
    return _detalle(db, org)


# ---------- Plantilla de certificado propia ----------

PLANTILLA_FOLDER = "plantillas_certificado"


@router.post("/mia/plantilla-certificado")
async def subir_plantilla_certificado(db: DbSession, org: OwnOrganization, archivo: UploadFile = File(...)) -> dict[str, Any]:
    """PDF de fondo que se usa al emitir certificados: la plataforma estampa los datos encima."""
    name, _, _ = await files.save_upload(archivo, PLANTILLA_FOLDER, f"org_{org.id}", {".pdf"}, 10)
    files.delete(PLANTILLA_FOLDER, org.certificado_plantilla)
    org.certificado_plantilla = name
    db.commit()
    return _detalle(db, org)


@router.get("/mia/plantilla-certificado")
def descargar_plantilla_certificado(org: OwnOrganization) -> FileResponse:
    return files.send(PLANTILLA_FOLDER, org.certificado_plantilla, "plantilla_certificado.pdf")


@router.get("/mia/plantilla-certificado/estandar", response_class=Response)
def descargar_estandar(org: OwnOrganization) -> Response:
    pdf = generar_certificado(
        Postulacion(horas_voluntariado=8),
        Oportunidad(titulo="Voluntariado de ejemplo"),
        org,
        Usuario(nombre="MUESTRA", apellido="(sin validez)"),
    )
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": 'attachment; filename="plantilla_estandar_injuv.pdf"',
        "Cache-Control": "private, no-store",
    })


def _pdf_vista_previa(plantilla: bytes | None, org: Organizacion) -> bytes:
    """La plantilla con datos de ejemplo estampados, para que la organización vea el resultado."""
    if not plantilla:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No hay plantilla subida")
    from types import SimpleNamespace

    from injuv.services import certificado as certificado_service

    hoy = datetime.now()
    p = SimpleNamespace(id=0, horas_voluntariado=40)
    op = SimpleNamespace(
        titulo="Voluntariado de ejemplo",
        fecha_inicio_voluntariado=hoy,
        fecha_fin_voluntariado=hoy,
        horas_voluntariado=40,
    )
    voluntario = SimpleNamespace(nombre="Nombre", apellido="Apellido", rut="12345678-9")
    return certificado_service.estampar_sobre_plantilla(plantilla, p, op, org, voluntario)


@router.get("/mia/plantilla-certificado/vista-previa")
def vista_previa_plantilla_certificado(db: DbSession, org: OwnOrganization) -> Response:
    pdf = _pdf_vista_previa(files.leer_bytes(PLANTILLA_FOLDER, org.certificado_plantilla), org)
    return Response(content=pdf, media_type="application/pdf")


@router.get("/mia/plantilla-certificado/vista-previa.png")
def vista_previa_plantilla_png(db: DbSession, org: OwnOrganization) -> Response:
    """La misma vista previa como imagen, para mostrarla en la web sin el visor de PDF."""
    from injuv.services import certificado as certificado_service

    pdf = _pdf_vista_previa(files.leer_bytes(PLANTILLA_FOLDER, org.certificado_plantilla), org)
    return Response(content=certificado_service.png_primera_pagina(pdf), media_type="image/png")


@router.delete("/mia/plantilla-certificado")
def eliminar_plantilla_certificado(db: DbSession, org: OwnOrganization) -> dict[str, Any]:
    files.delete(PLANTILLA_FOLDER, org.certificado_plantilla)
    org.certificado_plantilla = None
    db.commit()
    return _detalle(db, org)


# ---------- Solicitudes de alta ----------


@router.post("/solicitudes", status_code=status.HTTP_201_CREATED)
def crear_solicitud(
    body: SolicitudOrganizacionBody, db: DbSession, user: CurrentUser, background: BackgroundTasks
) -> dict[str, Any]:
    if db.scalar(select(Organizacion.id).where(Organizacion.id_usuario_org == user.id)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ya administras una organización")
    pendiente = db.scalar(
        select(SolicitudOrganizacion.id).where(
            SolicitudOrganizacion.id_usuario_org == user.id, SolicitudOrganizacion.estado == "pendiente"
        )
    )
    if pendiente:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ya tienes una solicitud pendiente de revisión")
    rut = limpiar_rut(body.rut)
    if rut and (
        db.scalar(select(Organizacion.id).where(Organizacion.rut == rut))
        or db.scalar(
            select(SolicitudOrganizacion.id).where(
                SolicitudOrganizacion.rut == rut, SolicitudOrganizacion.estado.in_(("pendiente", "aprobada"))
            )
        )
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe una organización o solicitud con ese RUT")
    now = datetime.now()
    s = SolicitudOrganizacion(
        nombre=body.nombre.strip(),
        rut=rut,
        email_contacto=user.email,
        fecha_creacion=body.fecha_creacion,
        region=body.region,
        ciudad=body.ciudad,
        comuna=body.comuna,
        descripcion=body.descripcion.strip(),
        sitio_web=str(body.sitio_web) if body.sitio_web else None,
        redes_sociales=[r.strip() for r in body.redes_sociales if r.strip()],
        id_usuario_org=user.id,
        estado="pendiente",
        created_at=now,
        updated_at=now,
    )
    db.add(s)
    # El equipo INJUV se entera en la plataforma; el solicitante recibe la confirmación por correo.
    notificaciones.notificar_varios(
        db,
        db.scalars(select(Usuario.id).where(Usuario.rol == "admin")),
        "solicitud_organizacion",
        "Nueva solicitud de organización",
        f"«{s.nombre}» pidió registrarse en la plataforma.",
        "/admin/solicitudes",
    )
    db.commit()
    background.add_task(mailer.notify_solicitud_recibida, user.email, user.nombre or "", s.nombre)
    return serializers.solicitud(s, user, None)


# ---------- Equipo: miembros de la organización (solo su administrador) ----------


def _miembro(u: Usuario) -> dict[str, Any]:
    return {
        "id": u.id,
        "nombre": serializers.nombre_completo(u),
        "email": u.email or "",
        "tiene_foto": bool(u.foto_perfil),
        "foto_version": u.foto_perfil,
        "rol": u.organizacion_rol if u.organizacion_rol in ("admin", "miembro") else "miembro",
    }


@router.get("/mia/miembros")
def listar_miembros(db: DbSession, org: OwnOrganization, user: CurrentUser) -> dict[str, Any]:
    admin = db.get(Usuario, org.id_usuario_org) if org.id_usuario_org else None
    miembros = db.scalars(select(Usuario).where(Usuario.organizacion_afiliada == org.id).order_by(Usuario.nombre))
    return {
        "admin": {**_miembro(admin), "rol": "admin"} if admin else None,
        "miembros": [_miembro(u) for u in miembros],
        "soy_duena": org.id_usuario_org == user.id,
    }


@router.post("/mia/miembros", status_code=status.HTTP_201_CREATED)
def agregar_miembro(
    body: MiembroBody, db: DbSession, org: OwnOrganization, background: BackgroundTasks
) -> dict[str, Any]:
    u = db.scalar(select(Usuario).where(func.lower(Usuario.email) == body.email.lower()))
    if not u:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No hay una cuenta registrada con ese correo")
    if u.id == org.id_usuario_org:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Esa cuenta ya es la administradora de la organización")
    if u.organizacion_afiliada == org.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esa cuenta ya es miembro de la organización")
    if u.organizacion_afiliada or db.scalar(select(Organizacion.id).where(Organizacion.id_usuario_org == u.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Esa cuenta ya pertenece a otra organización")
    # Postulaciones activas: en proceso o seleccionada, en voluntariados que no han terminado.
    activas = [
        p
        for p, op in db.execute(
            select(Postulacion, Oportunidad)
            .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
            .where(Postulacion.usuario_id == u.id, Postulacion.estado.not_in(("No seleccionado", ESTADO_DECLINADA)))
        ).all()
        if not rechazo_participacion(p) and not voluntariado_terminado(op)
    ]
    if activas:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Esta persona tiene postulaciones activas como voluntaria y no puede unirse al equipo hasta que terminen",
        )
    u.organizacion_afiliada = org.id
    u.organizacion_rol = "miembro"
    if u.rol != "admin":
        u.rol = "organizacion"
    notificaciones.notificar(
        db,
        u.id,
        "miembro_agregado",
        "Te agregaron a una organización",
        f"«{org.nombre}» te sumó como miembro. Tu historial de voluntariado y certificados "
        "anteriores siguen disponibles en tu perfil, en modo lectura.",
        "/organizacion",
    )
    background.add_task(
        mailer.send_email,
        u.email,
        f"Te agregaron a «{org.nombre}» en INJUV",
        "Nueva organización",
        f"<p>La organización <strong>{org.nombre}</strong> te agregó como miembro en la plataforma INJUV.</p>"
        "<p>Tu historial de voluntariado y certificados anteriores siguen disponibles en tu perfil.</p>",
        de=mailer.remitente(org),
    )
    db.commit()
    return _miembro(u)


@router.patch("/mia/miembros/{user_id}")
def cambiar_rol_miembro(user_id: int, body: MiembroRolBody, db: DbSession, org: OwnOrganization, user: CurrentUser) -> dict[str, Any]:
    """Promueve un miembro a co-administrador o lo devuelve a tutor. Solo la dueña (id_usuario_org)."""
    if org.id_usuario_org != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo la administradora principal puede designar administradores")
    u = db.get(Usuario, user_id)
    if not u or u.organizacion_afiliada != org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ese usuario no es miembro de la organización")
    u.organizacion_rol = body.rol
    db.commit()
    return _miembro(u)


@router.delete("/mia/miembros/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def quitar_miembro(user_id: int, db: DbSession, org: OwnOrganization) -> None:
    u = db.get(Usuario, user_id)
    if not u or u.organizacion_afiliada != org.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ese usuario no es miembro de la organización")
    u.organizacion_afiliada = None
    u.organizacion_rol = "miembro"
    if u.rol == "organizacion":
        u.rol = "user"
    db.commit()


@router.get("/mia/integrantes")
def listar_integrantes(db: DbSession, org: MemberOrganization) -> list[dict[str, Any]]:
    """Administrador y miembros con datos de contacto, para elegir al encargado de un voluntariado."""
    admin = db.get(Usuario, org.id_usuario_org) if org.id_usuario_org else None
    miembros = list(db.scalars(select(Usuario).where(Usuario.organizacion_afiliada == org.id).order_by(Usuario.nombre)))
    return [
        {
            "id": u.id,
            "nombre": (u.nombre or "").strip(),
            "apellido": (u.apellido or "").strip(),
            "email": u.email or "",
            "telefono": u.telefono or "",
            "rol": "admin" if u is admin or u.organizacion_rol == "admin" else "miembro",
        }
        for u in ([admin] if admin else []) + miembros
    ]
