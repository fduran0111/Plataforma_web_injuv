"""Panel de administración: usuarios, roles, organizaciones, solicitudes, reseñas y estadísticas."""
from __future__ import annotations

import csv
import html
import io
from calendar import monthrange
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import extract, func, or_, select
from sqlalchemy.orm import aliased

from injuv.api.deps import AdminUser, DbSession
from injuv.db.models import (
    AcademiaDocumento,
    BibliotecaDocumento,
    Noticia,
    Oportunidad,
    Organizacion,
    PortadaConfig,
    Postulacion,
    ReporteResena,
    SolicitudOrganizacion,
    Usuario,
)
from injuv.services import mailer, notificaciones, reportes_excel, serializers
from injuv.services.cuentas import eliminar_organizacion, eliminar_usuario

router = APIRouter(prefix="/admin", tags=["Admin"])

MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


class RolBody(BaseModel):
    rol: Literal["user", "organizacion", "admin"]
    organizacion_id: int | None = None


class RevisionBody(BaseModel):
    estado: Literal["aprobada", "rechazada"]
    comentario: str | None = Field(default=None, max_length=2000)


def resumen_estadisticas(db: DbSession) -> dict[str, int]:
    def count(model, *where) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0

    return {
        "usuarios": count(Usuario),
        "voluntarios": count(Usuario, func.coalesce(Usuario.rol, "user") == "user"),
        "organizaciones": count(Organizacion),
        "oportunidades": count(Oportunidad),
        "oportunidades_abiertas": count(Oportunidad, Oportunidad.estado.in_(("activa", "abierta"))),
        "oportunidades_cerradas": count(Oportunidad, Oportunidad.estado == "cerrada"),
        "postulaciones": count(Postulacion),
        "seleccionados": count(Postulacion, Postulacion.estado == "Seleccionado"),
        # Solo horas de postulaciones "Seleccionado" sin rechazo de participación.
        "horas_voluntariado": int(db.scalar(
            select(func.coalesce(func.sum(Postulacion.horas_voluntariado), 0)).where(
                Postulacion.estado == "Seleccionado",
                or_(
                    Postulacion.estado_confirmacion.is_(None),
                    Postulacion.estado_confirmacion != "No confirmado",
                ),
            )
        ) or 0),
        "noticias": count(Noticia, Noticia.estado == "activa"),
        "documentos_biblioteca": count(BibliotecaDocumento),
        "documentos_academia": count(AcademiaDocumento),
        "biblioteca_pendientes": count(BibliotecaDocumento, BibliotecaDocumento.estado == "pendiente"),
        "solicitudes_pendientes": count(SolicitudOrganizacion, SolicitudOrganizacion.estado == "pendiente"),
    }


def _periodo(column, anio: int, mes: int | None) -> list:
    return [extract("year", column) == anio, *([extract("month", column) == mes] if mes else [])]


def _serie(db: DbSession, column, anio: int, mes: int | None, *where) -> list[dict[str, Any]]:
    """Cantidad por mes del año o, si se pide un mes, por día de ese mes."""
    unidad = extract("day" if mes else "month", column)
    rows = {
        int(k): int(n)
        for k, n in db.execute(
            select(unidad, func.count()).where(*_periodo(column, anio, mes), *where).group_by(unidad)
        ).all()
    }
    if mes:
        return [{"label": str(d), "cantidad": rows.get(d, 0)} for d in range(1, monthrange(anio, mes)[1] + 1)]
    return [{"label": MESES[m - 1], "cantidad": rows.get(m, 0)} for m in range(1, 13)]


@router.get("/estadisticas")
def estadisticas(
    db: DbSession,
    _: AdminUser,
    anio: int | None = None,
    mes: int | None = Query(None, ge=1, le=12),
    region: str | None = None,
    organizacion_id: int | None = None,
) -> dict[str, Any]:
    """`resumen` son totales acumulados sin filtros. El resto cuenta registros creados en `anio`
    (o solo en `mes`, y entonces las series van por día), acotados a la región y la organización pedidas."""
    anio = anio or datetime.now().year
    region = (region or "").strip() or None
    org = db.get(Organizacion, organizacion_id) if organizacion_id else None
    if organizacion_id and not org:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organización no encontrada")
    # Un voluntariado pertenece a la región de su ubicación principal.
    filtro_op = [Oportunidad.region_opor == region] if region else []
    if org:
        filtro_op.append(Oportunidad.organizacion_id == org.id)
    filtro_post = [Postulacion.oportunidad_id.in_(select(Oportunidad.id).where(*filtro_op))] if filtro_op else []
    op_del_anio = [*_periodo(Oportunidad.created_at, anio, mes), *filtro_op]
    area = func.coalesce(func.nullif(Oportunidad.tipo_de_voluntariado, ""), "Sin área")
    por_area = db.execute(
        select(area, func.count()).where(*op_del_anio).group_by(area).order_by(func.count().desc())
    ).all()
    estado_post = func.coalesce(Postulacion.estado, "Sin estado")
    por_estado_post = db.execute(
        select(estado_post, func.count())
        .where(*_periodo(Postulacion.created_at, anio, mes), *filtro_post)
        .group_by(estado_post)
        .order_by(func.count().desc())
    ).all()
    # Por id: dos organizaciones con el mismo nombre no se suman entre sí.
    top_orgs = db.execute(
        select(Organizacion.nombre, func.count(Oportunidad.id))
        .join(Oportunidad, Oportunidad.organizacion_id == Organizacion.id)
        .where(*op_del_anio)
        .group_by(Organizacion.id, Organizacion.nombre)
        .order_by(func.count(Oportunidad.id).desc(), Organizacion.id)
        .limit(8)
    ).all()
    # Años navegables: el actual y los que tienen algún registro en las tres series mensuales.
    con_registro = set()
    for col in (Usuario.created_at, Oportunidad.created_at, Postulacion.created_at):
        con_registro |= {
            int(y) for y, in db.execute(select(extract("year", col)).where(col.is_not(None)).distinct())
        }
    anios = sorted(con_registro | {anio}, reverse=True)
    return {
        "resumen": resumen_estadisticas(db),
        "anio": anio,
        "anios": anios,
        "mes": mes,
        "filtros": {"region": region, "organizacion": org.nombre if org else None},
        # Un usuario no pertenece a una organización: con ese filtro la serie no aplica.
        # Con `mes`, las tres series son por día aunque mantengan el nombre.
        "usuarios_por_mes": None if org else _serie(
            db, Usuario.created_at, anio, mes, *([Usuario.region == region] if region else [])
        ),
        "oportunidades_por_mes": _serie(db, Oportunidad.created_at, anio, mes, *filtro_op),
        "postulaciones_por_mes": _serie(db, Postulacion.created_at, anio, mes, *filtro_post),
        "oportunidades_por_area": [{"label": a, "cantidad": n} for a, n in por_area],
        "postulaciones_por_estado": [{"label": e, "cantidad": n} for e, n in por_estado_post],
        "oportunidades_por_organizacion": [{"label": o or "Sin nombre", "cantidad": n} for o, n in top_orgs],
    }


@router.get("/estadisticas/exportar")
def exportar_estadisticas(
    db: DbSession,
    admin: AdminUser,
    anio: int | None = None,
    mes: int | None = Query(None, ge=1, le=12),
    region: str | None = None,
    organizacion_id: int | None = None,
) -> Response:
    """Excel con las mismas cifras del panel para el período y los filtros pedidos."""
    datos = estadisticas(db, admin, anio, mes, region, organizacion_id)
    periodo = f"{datos['anio']}_{mes:02d}" if mes else str(datos["anio"])
    return _excel(reportes_excel.generar_excel(datos), f"estadisticas_injuv_{periodo}")


def _excel(contenido: bytes, nombre: str) -> Response:
    return Response(
        contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}_{datetime.now():%Y%m%d}.xlsx"',
            "Cache-Control": "private, no-store",
        },
    )


# ---------- Usuarios ----------


@router.get("/usuarios")
def usuarios(
    db: DbSession,
    _: AdminUser,
    response: Response,
    q: str | None = None,
    rol: Literal["user", "organizacion", "admin"] | None = None,
    limite: int = Query(200, ge=1, le=200),
    desde: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    stmt = select(Usuario).order_by(Usuario.created_at.desc().nullslast(), Usuario.id.desc())
    if q and q.strip():
        texto = f"%{q.strip()}%"
        rut = q.replace(".", "").replace("-", "").strip()
        stmt = stmt.where(or_(
            (func.coalesce(Usuario.nombre, "") + " " + func.coalesce(Usuario.apellido, "")).ilike(texto),
            Usuario.email.ilike(texto),
            *([Usuario.rut.ilike(f"%{rut}%")] if rut else []),
        ))
    if rol:
        # Igual que `normalize_role`: todo lo que no es organización ni admin cuenta como voluntario.
        rol_real = func.lower(func.trim(func.coalesce(Usuario.rol, "user")))
        stmt = stmt.where(rol_real == rol if rol != "user" else rol_real.not_in(("organizacion", "admin")))
    response.headers["X-Total-Count"] = str(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())))
    todas = db.execute(select(Organizacion.id, Organizacion.nombre, Organizacion.id_usuario_org)).all()
    duenos = {o.id_usuario_org: o for o in todas if o.id_usuario_org}
    por_id = {o.id: o for o in todas}
    result = []
    for u in db.scalars(stmt.limit(limite).offset(desde)):
        data = serializers.usuario(u)
        org, rol_org = duenos.get(u.id), "admin"
        if not org and u.organizacion_afiliada:
            org = por_id.get(u.organizacion_afiliada)
            rol_org = u.organizacion_rol if u.organizacion_rol in ("admin", "miembro") else "miembro"
        data["organizacion"] = {"id": org.id, "nombre": org.nombre, "rol": rol_org} if org else None
        result.append(data)
    return result


@router.get("/usuarios/exportar")
def exportar_usuarios(db: DbSession, _: AdminUser) -> StreamingResponse:
    def celda(v: object) -> object:
        # B4: las celdas que empiezan con =, +, - o @ se escapan para que Excel no
        # las interprete como fórmulas (inyección de fórmulas al exportar).
        return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["ID", "Nombre", "Apellido", "Email", "RUT", "Rol", "Teléfono", "Región", "Comuna", "Horas", "Registro"])
    for u in db.scalars(select(Usuario).order_by(Usuario.id)):
        writer.writerow([celda(v) for v in [
            u.id, u.nombre or "", u.apellido or "", u.email or "", u.rut or "", u.rol or "user",
            u.telefono or "", u.region or "", u.comuna or "", u.hora_voluntariado or 0,
            u.created_at.strftime("%Y-%m-%d") if u.created_at else "",
        ]])
    content = "\ufeff" + buffer.getvalue()
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="usuarios_{datetime.now():%Y%m%d}.csv"'},
    )


@router.patch("/usuarios/{user_id}/rol")
def cambiar_rol(user_id: int, body: RolBody, db: DbSession, admin: AdminUser) -> dict[str, Any]:
    u = db.get(Usuario, user_id)
    if not u:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    if u.id == admin.id and body.rol != "admin":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes quitarte el rol de administrador")
    actual = db.scalar(select(Organizacion).where(Organizacion.id_usuario_org == u.id))
    if body.rol == "organizacion":
        if body.organizacion_id:
            org = db.get(Organizacion, body.organizacion_id)
            if not org:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Organización no encontrada")
            if actual and actual.id != org.id:
                actual.id_usuario_org = None
            if org.id_usuario_org and org.id_usuario_org != u.id:
                anterior = db.get(Usuario, org.id_usuario_org)
                if anterior and anterior.rol == "organizacion":
                    anterior.rol = "user"
            org.id_usuario_org = u.id
            u.organizacion_afiliada = None
            u.organizacion_rol = "miembro"
        elif not actual and not u.organizacion_afiliada:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Asigna una organización al usuario")
    elif body.rol == "user" and actual:
        actual.id_usuario_org = None
    if body.rol != "organizacion":
        u.organizacion_afiliada = None
        u.organizacion_rol = "miembro"
    u.rol = body.rol
    db.commit()
    org = db.scalar(select(Organizacion).where(Organizacion.id_usuario_org == u.id))
    data = serializers.usuario(u)
    data["organizacion"] = {"id": org.id, "nombre": org.nombre} if org else None
    return data


@router.delete("/usuarios/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_usuario(user_id: int, db: DbSession, admin: AdminUser) -> None:
    u = db.get(Usuario, user_id)
    if not u:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Usuario no encontrado")
    if u.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No puedes eliminar tu propia cuenta desde aquí")
    eliminar_usuario(db, u)


# ---------- Organizaciones y oportunidades ----------


def _organizaciones_con_admin(db: DbSession, region: str | None = None) -> list[tuple[Organizacion, int, Usuario | None]]:
    counts = (
        select(Oportunidad.organizacion_id, func.count(Oportunidad.id).label("n"))
        .group_by(Oportunidad.organizacion_id)
        .subquery()
    )
    stmt = (
        select(Organizacion, func.coalesce(counts.c.n, 0), Usuario)
        .outerjoin(counts, counts.c.organizacion_id == Organizacion.id)
        .outerjoin(Usuario, Usuario.id == Organizacion.id_usuario_org)
        .order_by(Organizacion.nombre)
    )
    if region:
        stmt = stmt.where(Organizacion.region == region)
    return [tuple(row) for row in db.execute(stmt).all()]


@router.get("/organizaciones/exportar")
def exportar_organizaciones(db: DbSession, _: AdminUser, region: str | None = None) -> Response:
    region = (region or "").strip() or None
    return _excel(
        reportes_excel.generar_excel_organizaciones(_organizaciones_con_admin(db, region), region),
        "organizaciones_injuv",
    )


@router.get("/organizaciones")
def organizaciones(db: DbSession, _: AdminUser) -> list[dict[str, Any]]:
    result = []
    for org, n, admin in _organizaciones_con_admin(db):
        data = serializers.organizacion(org, n)
        data["admin_nombre"] = serializers.nombre_completo(admin) if admin else None
        data["admin_email"] = admin.email if admin else None
        result.append(data)
    return result


@router.delete("/organizaciones/{org_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_organizacion(
    org_id: int, db: DbSession, _: AdminUser, background: BackgroundTasks, motivo: str | None = None
) -> None:
    org = db.get(Organizacion, org_id)
    if not org:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organización no encontrada")
    motivo_limpio = (motivo or "").strip()
    if not motivo_limpio:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Indica el motivo de la eliminación")
    admin = db.get(Usuario, org.id_usuario_org) if org.id_usuario_org else None
    if admin:
        nombre = f"{admin.nombre or ''} {admin.apellido or ''}".strip()
        background.add_task(mailer.notify_organizacion_eliminada, admin.email, nombre, org.nombre, motivo_limpio)
        notificaciones.notificar(
            db,
            admin.id,
            "organizacion_eliminada",
            "El INJUV eliminó tu organización",
            f"«{org.nombre}» fue eliminada de la plataforma. Motivo: {motivo_limpio}",
            "/perfil",
        )
        if admin.rol == "organizacion":
            admin.rol = "user"
    eliminar_organizacion(db, org)
    db.commit()


# ---------- Solicitudes de organización ----------


@router.get("/solicitudes")
def solicitudes(db: DbSession, _: AdminUser, estado: str | None = None) -> list[dict[str, Any]]:
    stmt = select(SolicitudOrganizacion).order_by(SolicitudOrganizacion.created_at.desc())
    if estado:
        stmt = stmt.where(SolicitudOrganizacion.estado == estado)
    lista = db.scalars(stmt).all()
    ids = {i for s in lista for i in (s.id_usuario_org, s.revisado_por_admin_id) if i}
    personas = {u.id: u for u in db.scalars(select(Usuario).where(Usuario.id.in_(ids)))} if ids else {}
    return [serializers.solicitud(s, personas.get(s.id_usuario_org), personas.get(s.revisado_por_admin_id)) for s in lista]


@router.patch("/solicitudes/{solicitud_id}")
def revisar_solicitud(
    solicitud_id: int, body: RevisionBody, db: DbSession, admin: AdminUser, background: BackgroundTasks
) -> dict[str, Any]:
    s = db.get(SolicitudOrganizacion, solicitud_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Solicitud no encontrada")
    if s.estado != "pendiente":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"La solicitud ya fue {s.estado}")
    solicitante = db.get(Usuario, s.id_usuario_org)
    if not solicitante:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "El usuario solicitante ya no existe")
    if body.estado == "aprobada":
        if s.rut and db.scalar(select(Organizacion.id).where(Organizacion.rut == s.rut)):
            raise HTTPException(status.HTTP_409_CONFLICT, "Ya existe una organización con ese RUT")
        if db.scalar(select(Organizacion.id).where(Organizacion.id_usuario_org == solicitante.id)):
            raise HTTPException(status.HTTP_409_CONFLICT, "El usuario ya administra una organización")
        db.add(
            Organizacion(
                nombre=s.nombre,
                rut=s.rut,
                email_contacto=s.email_contacto or solicitante.email,
                fecha_creacion=s.fecha_creacion,
                region=s.region,
                ciudad=s.ciudad,
                comuna=s.comuna,
                descripcion=s.descripcion,
                sitio_web=s.sitio_web,
                redes_sociales=s.redes_sociales or [],
                certificacion=[],
                documentos_legales=[],
                id_usuario_org=solicitante.id,
                created_at=datetime.now(),
            )
        )
        if solicitante.rol != "admin":
            solicitante.rol = "organizacion"
    s.estado = body.estado
    s.comentario_revision = body.comentario
    s.revisado_por_admin_id = admin.id
    s.reviewed_at = datetime.now()
    # M14: el solicitante se entera por notificación in-app y por correo (con el comentario).
    aprobada = body.estado == "aprobada"
    comentario = (body.comentario or "").strip()
    titulo = "Solicitud de organización aprobada" if aprobada else "Solicitud de organización rechazada"
    texto = f"Tu solicitud para «{s.nombre}» fue {body.estado}." + (f" Comentario del equipo: {comentario}" if comentario else "")
    notificaciones.notificar(db, solicitante.id, "solicitud_organizacion", titulo, texto, "/perfil/solicitud-organizacion")
    db.commit()
    background.add_task(
        mailer.send_email,
        solicitante.email,
        titulo,
        titulo,
        f"<p>Hola <strong>{html.escape(solicitante.nombre or '')}</strong>,</p>"
        f"<p>Tu solicitud para registrar <strong>«{html.escape(s.nombre)}»</strong> en la plataforma fue "
        f"<strong>{body.estado}</strong>.</p>"
        + (f"<p><strong>Comentario del equipo:</strong> {html.escape(comentario)}</p>" if comentario else "")
        + ("<p>Ya puedes ingresar y publicar tus voluntariados.</p>" if aprobada else ""),
        "#1a7f4b" if aprobada else "#c0392b",
    )
    return serializers.solicitud(s, solicitante, admin)


# ---------- Reseñas ----------


@router.get("/resenas")
def resenas(db: DbSession, _: AdminUser) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Postulacion, Oportunidad.titulo, Organizacion.id, Organizacion.nombre, Usuario)
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .outerjoin(Organizacion, Organizacion.id == Oportunidad.organizacion_id)
        .outerjoin(Usuario, Usuario.id == Postulacion.usuario_id)
        .where((Postulacion.resena_usuario.is_not(None)) | (Postulacion.resena_org_sobre_voluntario.is_not(None)))
        .order_by(Postulacion.updated_at.desc().nullslast())
    ).all()
    items = [
        {
            **serializers.postulacion_base(p),
            "oportunidad_titulo": titulo,
            "organizacion_id": org_id,
            "organizacion_nombre": org or "",
            "usuario_nombre": serializers.nombre_completo(u),
            "usuario_email": (u.email if u else "") or "",
        }
        for p, titulo, org_id, org, u in rows
    ]
    reportes_por_postulacion = _reportes_pendientes(db, [p.id for p, *_ in rows])
    for item, (p, *_) in zip(items, rows):
        item["reportes"] = reportes_por_postulacion.get(p.id, [])
    return items


def _reportes_pendientes(db: DbSession, postulacion_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    if not postulacion_ids:
        return {}
    rows = (
        db.execute(
            select(ReporteResena, Usuario)
            .outerjoin(Usuario, Usuario.id == ReporteResena.reportado_por)
            .where(ReporteResena.postulacion_id.in_(postulacion_ids), ReporteResena.estado == "pendiente")
            .order_by(ReporteResena.created_at.desc())
        )
        .all()
    )
    agrupado: dict[int, list[dict[str, Any]]] = {}
    for rep, u in rows:
        agrupado.setdefault(rep.postulacion_id, []).append(
            {
                "id": rep.id,
                "motivo": rep.motivo,
                "detalle": rep.detalle,
                "reportado_por_nombre": serializers.nombre_completo(u) if u else "",
                "created_at": rep.created_at.isoformat() if rep.created_at else None,
            }
        )
    return agrupado


def _cerrar_reportes(db: DbSession, p: Postulacion, estado: str, texto: str, motivo: str | None = None) -> None:
    """Marca los reportes pendientes de la reseña y avisa a quienes reportaron."""
    pendientes = db.scalars(
        select(ReporteResena).where(ReporteResena.postulacion_id == p.id, ReporteResena.estado == "pendiente")
    ).all()
    if not pendientes:
        return
    op = db.get(Oportunidad, p.oportunidad_id)
    titulo = op.titulo if op else ""
    ahora = datetime.now()
    for rep in pendientes:
        rep.estado = estado
        rep.resuelto_at = ahora
    destinatarios: set[int] = {rep.reportado_por for rep in pendientes}
    admins: list[Usuario] = []
    if op:
        org = db.get(Organizacion, op.organizacion_id)
        if org:
            dueno = db.get(Usuario, org.id_usuario_org) if org.id_usuario_org else None
            miembros_admin = db.scalars(
                select(Usuario).where(
                    Usuario.organizacion_afiliada == org.id, Usuario.organizacion_rol == "admin"
                )
            ).all()
            admins = ([dueno] if dueno else []) + [m for m in miembros_admin if not dueno or m.id != dueno.id]
            destinatarios |= {a.id for a in admins}
    mensaje = texto.format(titulo=titulo)
    motivo_txt = (motivo or "").strip()
    if motivo_txt:
        mensaje += f" Motivo: {motivo_txt}"
    notificaciones.notificar_varios(
        db,
        sorted(destinatarios),
        "reporte_resena",
        "Revisamos tu reporte",
        mensaje,
        "/organizacion/resenas",
    )
    resena = (p.resena_usuario or "").strip()
    extracto = f"<p>Reseña: «{html.escape(resena[:280])}{'…' if len(resena) > 280 else ''}»</p>" if resena else ""
    resultado = "resuelto (reseña eliminada)" if estado == "resuelto" else "descartado (la reseña se mantiene)"
    motivo_html = f"<p><strong>Motivo:</strong> {html.escape(motivo_txt)}</p>" if motivo_txt else ""
    for a in admins:
        mailer.send_email(
            a.email,
            f"Tu reporte de reseña fue {resultado}",
            "Revisamos tu reporte de reseña",
            f"<p>Hola <strong>{html.escape(serializers.nombre_completo(a))}</strong>,</p>"
            f"<p>{html.escape(mensaje)}</p>{extracto}{motivo_html}"
            "<p>Puedes ver el detalle en tu panel, en la sección Reseñas.</p>",
        )


@router.delete("/resenas/{postulacion_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_resena(postulacion_id: int, tipo: Literal["voluntario", "organizacion"], db: DbSession, _: AdminUser) -> None:
    p = db.get(Postulacion, postulacion_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Esa reseña no existe")
    ts = p.updated_at
    if tipo == "voluntario":
        p.resena_usuario = None
        p.calificacion_usuario_org = None
        p.resena_usuario_publica = None
        cfg = db.get(PortadaConfig, 1)
        if cfg and cfg.resenas_ids and postulacion_id in cfg.resenas_ids:
            cfg.resenas_ids = [i for i in cfg.resenas_ids if i != postulacion_id]
        _cerrar_reportes(db, p, "resuelto", "Eliminamos la reseña reportada en «{titulo}». Gracias por avisarnos.")
    else:
        p.resena_org_sobre_voluntario = None
        p.calificacion_org = None
        p.resena_org_publica = None
    p.updated_at = ts
    db.commit()


@router.get("/resenas/reportes-cerrados")
def reportes_cerrados(db: DbSession, _: AdminUser) -> list[dict[str, Any]]:
    """Historial de reportes de reseñas ya resueltos (borrados) o descartados, del más reciente al más antiguo."""
    Rep = aliased(Usuario)
    Vol = aliased(Usuario)
    rows = db.execute(
        select(ReporteResena, Postulacion, Oportunidad, Organizacion, Rep, Vol)
        .join(Postulacion, ReporteResena.postulacion_id == Postulacion.id)
        .join(Oportunidad, Postulacion.oportunidad_id == Oportunidad.id)
        .join(Organizacion, Oportunidad.organizacion_id == Organizacion.id)
        .outerjoin(Rep, ReporteResena.reportado_por == Rep.id)
        .join(Vol, Postulacion.usuario_id == Vol.id)
        .where(ReporteResena.estado.in_(("resuelto", "descartado")))
        .order_by(ReporteResena.resuelto_at.desc())
        .limit(100)
    ).all()
    return [
        {
            "id": rep.id,
            "estado": rep.estado,
            "motivo": rep.motivo,
            "detalle": rep.detalle,
            "created_at": rep.created_at.isoformat() if rep.created_at else None,
            "resuelto_at": rep.resuelto_at.isoformat() if rep.resuelto_at else None,
            "reportado_por_nombre": serializers.nombre_completo(rep_u) if rep_u else "",
            "voluntario_nombre": serializers.nombre_completo(vol),
            "organizacion_nombre": org.nombre,
            "oportunidad_titulo": op.titulo,
        }
        for rep, _p, op, org, rep_u, vol in rows
    ]


class DescartarBody(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)


@router.post("/resenas/{postulacion_id}/descartar-reporte", status_code=status.HTTP_204_NO_CONTENT)
def descartar_reporte(postulacion_id: int, body: DescartarBody, db: DbSession, _: AdminUser) -> None:
    p = db.get(Postulacion, postulacion_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Esa reseña no existe")
    pendiente = db.scalar(
        select(func.count(ReporteResena.id)).where(ReporteResena.postulacion_id == postulacion_id, ReporteResena.estado == "pendiente")
    )
    if not pendiente:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No hay reportes pendientes para esta reseña")
    _cerrar_reportes(
        db,
        p,
        "descartado",
        "La reseña en «{titulo}» no infringe las normas y se mantiene publicada.",
        motivo=body.motivo.strip(),
    )
    db.commit()
