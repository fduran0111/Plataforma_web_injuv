"""Foros por voluntariado: anuncios del tutor y chat con los voluntarios seleccionados."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from injuv.api.deps import CurrentUser, DbSession, es_admin_organizacion
from injuv.api.oportunidades_routes import get_oportunidad_or_404
from injuv.db.models import ForoMensaje, Notificacion, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.rbac import is_admin
from injuv.services import notificaciones
from injuv.services.catalogo import rechazo_participacion

router = APIRouter(tags=["Foros"])

Canal = Literal["anuncios", "chat"]


class MensajeBody(BaseModel):
    canal: Canal = "chat"
    texto: str = Field(min_length=1, max_length=2000)


class FijarBody(BaseModel):
    fijado: bool = True


def _es_staff(op: Oportunidad, org: Organizacion | None, user: Usuario) -> bool:
    """Admin INJUV, administrador de la organización o tutor (integrante encargado) del voluntariado."""
    if is_admin(user.rol) or es_admin_organizacion(user, org):
        return True
    return bool(org and user.organizacion_afiliada == org.id and user.id in (op.encargados_ids or []))


def _participa(db: DbSession, op: Oportunidad, user: Usuario) -> bool:
    p = db.scalar(select(Postulacion).where(Postulacion.oportunidad_id == op.id, Postulacion.usuario_id == user.id))
    return bool(p and p.estado == "Seleccionado" and not rechazo_participacion(p))


def _acceso(db: DbSession, op: Oportunidad, user: Usuario) -> tuple[Organizacion | None, bool]:
    org = db.get(Organizacion, op.organizacion_id)
    staff = _es_staff(op, org, user)
    if not staff and not _participa(db, op, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No participas en este voluntariado")
    return org, staff


def _mensaje(m: ForoMensaje, autor: Usuario | None, op: Oportunidad, org: Organizacion | None) -> dict[str, Any]:
    return {
        "id": m.id,
        "canal": m.canal,
        "autor_id": m.autor_id,
        "autor_nombre": " ".join(x for x in ((autor.nombre or "").strip(), (autor.apellido or "").strip()) if x)
        if autor
        else "Cuenta eliminada",
        "es_tutor": bool(autor and _es_staff(op, org, autor)),
        "texto": m.texto,
        "fijado": bool(m.fijado),
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


@router.get("/foros")
def mis_foros(db: DbSession, user: CurrentUser) -> list[dict[str, Any]]:
    """Voluntariados con foro para el usuario: los que tutorea/administra o en los que fue seleccionado."""
    ops: dict[int, Oportunidad] = {}
    org_propia = db.scalar(select(Organizacion).where(Organizacion.id_usuario_org == user.id))
    if org_propia:
        ops |= {o.id: o for o in db.scalars(select(Oportunidad).where(Oportunidad.organizacion_id == org_propia.id))}
    if user.organizacion_afiliada:
        ops |= {
            o.id: o
            for o in db.scalars(
                select(Oportunidad).where(
                    Oportunidad.organizacion_id == user.organizacion_afiliada,
                    Oportunidad.encargados_ids.contains([user.id]),
                )
            )
        }
    for p, o in db.execute(
        select(Postulacion, Oportunidad)
        .join(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .where(Postulacion.usuario_id == user.id, Postulacion.estado == "Seleccionado")
    ).all():
        if not rechazo_participacion(p):
            ops[o.id] = o
    # Anuncios sin leer por voluntariado: notificaciones "anuncio_foro" pendientes
    # cuyo enlace apunta a la oportunidad (se marcan leídas al abrir el foro).
    no_leidos: dict[str, int] = {
        enlace: n
        for enlace, n in db.execute(
            select(Notificacion.enlace, func.count(Notificacion.id))
            .where(
                Notificacion.usuario_id == user.id,
                Notificacion.leida.is_(False),
                Notificacion.tipo == "anuncio_foro",
            )
            .group_by(Notificacion.enlace)
        ).all()
        if enlace
    }
    resultado = []
    for o in ops.values():
        org = db.get(Organizacion, o.organizacion_id)
        ultimo = db.scalar(
            select(ForoMensaje).where(ForoMensaje.oportunidad_id == o.id).order_by(ForoMensaje.created_at.desc()).limit(1)
        )
        resultado.append(
            {
                "oportunidad_id": o.id,
                "titulo": o.titulo or "",
                "organizacion_nombre": (org.nombre if org else "") or "",
                "es_tutor": _es_staff(o, org, user),
                "ultimo_mensaje": ultimo.texto if ultimo else None,
                "ultima_fecha": ultimo.created_at.isoformat() if ultimo and ultimo.created_at else None,
                "no_leidos": no_leidos.get(f"/oportunidades/{o.id}", 0),
            }
        )
    resultado.sort(key=lambda f: f["ultima_fecha"] or "", reverse=True)
    return resultado


@router.get("/oportunidades/{oportunidad_id}/foro")
def listar_mensajes(oportunidad_id: int, db: DbSession, user: CurrentUser, canal: Canal = "chat") -> list[dict[str, Any]]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org, _ = _acceso(db, op, user)
    # Abrir el foro marca como leídas las notificaciones de anuncios de este voluntariado.
    db.execute(
        update(Notificacion)
        .where(
            Notificacion.usuario_id == user.id,
            Notificacion.leida.is_(False),
            Notificacion.tipo == "anuncio_foro",
            Notificacion.enlace == f"/oportunidades/{op.id}",
        )
        .values(leida=True)
    )
    db.commit()
    rows = db.execute(
        select(ForoMensaje, Usuario)
        .outerjoin(Usuario, Usuario.id == ForoMensaje.autor_id)
        .where(ForoMensaje.oportunidad_id == op.id, ForoMensaje.canal == canal)
        .order_by(ForoMensaje.created_at.desc(), ForoMensaje.id.desc())
        .limit(300)
    ).all()
    return [_mensaje(m, autor, op, org) for m, autor in reversed(rows)]


@router.post("/oportunidades/{oportunidad_id}/foro", status_code=status.HTTP_201_CREATED)
def publicar(oportunidad_id: int, body: MensajeBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    op = get_oportunidad_or_404(db, oportunidad_id)
    org, staff = _acceso(db, op, user)
    # Foro de solo lectura para voluntarios: publica únicamente el equipo del voluntariado.
    if not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el equipo del voluntariado puede publicar")
    m = ForoMensaje(oportunidad_id=op.id, canal=body.canal, autor_id=user.id, texto=body.texto.strip(), created_at=datetime.now())
    db.add(m)
    if body.canal == "anuncios":
        postulantes = db.scalars(
            select(Postulacion).where(Postulacion.oportunidad_id == op.id, Postulacion.estado == "Seleccionado")
        ).all()
        notificaciones.notificar_varios(
            db,
            (p.usuario_id for p in postulantes if p.usuario_id != user.id and not rechazo_participacion(p)),
            "anuncio_foro",
            f"Anuncio en «{op.titulo}»",
            body.texto.strip()[:200],
            f"/oportunidades/{op.id}",
        )
    db.commit()
    return _mensaje(m, user, op, org)


@router.patch("/oportunidades/{oportunidad_id}/foro/{mensaje_id}")
def fijar_mensaje(
    oportunidad_id: int, mensaje_id: int, body: FijarBody, db: DbSession, user: CurrentUser
) -> dict[str, Any]:
    """Fija/desfija un mensaje del foro (solo staff). Un solo fijado por canal:
    al fijar uno nuevo se desfijan los anteriores."""
    op = get_oportunidad_or_404(db, oportunidad_id)
    org, staff = _acceso(db, op, user)
    if not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el equipo del voluntariado puede fijar mensajes")
    m = db.scalar(
        select(ForoMensaje).where(ForoMensaje.id == mensaje_id, ForoMensaje.oportunidad_id == op.id)
    )
    if not m:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mensaje no encontrado")
    if body.fijado:
        db.execute(
            update(ForoMensaje)
            .where(ForoMensaje.oportunidad_id == op.id, ForoMensaje.canal == m.canal)
            .values(fijado=False)
        )
    m.fijado = body.fijado
    db.commit()
    autor = db.get(Usuario, m.autor_id) if m.autor_id else None
    return _mensaje(m, autor, op, org)
