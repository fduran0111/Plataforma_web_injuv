"""Ciclo de vida de una postulación: acciones del voluntario y de la organización."""
from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select

from injuv.api.deps import CurrentUser, DbSession, es_admin_organizacion, require_voluntario
from injuv.api.oportunidades_routes import _exigir_no_admin, ensure_can_manage, ensure_can_view
from injuv.db.models import Oportunidad, Organizacion, Postulacion, ReporteResena, Usuario
from injuv.schemas.postulaciones import (
    AsistenciaBody,
    ConfirmacionBody,
    CorreoPostulanteBody,
    EnviarCertificadoBody,
    EstadoPostulacionBody,
    ResenaOrgBody,
    ResenaUsuarioBody,
    ReporteResenaBody,
    VisibilidadBody,
)
from injuv.security.rbac import is_admin
from injuv.services import certificado as certificado_service
from injuv.services import files, mailer, notificaciones, serializers
from injuv.services.catalogo import ESTADO_DECLINADA, rechazo_participacion, voluntariado_terminado

router = APIRouter(prefix="/postulaciones", tags=["Postulaciones"])

CERT_FOLDER = "certificados_voluntarios"


def _get(db: DbSession, postulacion_id: int) -> tuple[Postulacion, Oportunidad]:
    p = db.get(Postulacion, postulacion_id)
    op = db.get(Oportunidad, p.oportunidad_id) if p else None
    if not p or not op:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Postulación no encontrada")
    return p, op


def _own(db: DbSession, postulacion_id: int, user: Usuario) -> tuple[Postulacion, Oportunidad]:
    if user.rol != "user":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Tu cuenta pertenece a una organización: su historial de voluntariado es de solo lectura",
        )
    p, op = _get(db, postulacion_id)
    if p.usuario_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Esta postulación no es tuya")
    return p, op


def _managed(
    db: DbSession, postulacion_id: int, user: Usuario, solo_admin_org: bool = False
) -> tuple[Postulacion, Oportunidad, Organizacion | None]:
    """Gestión de una postulación: administrador de la organización o tutor encargado
    (`solo_admin_org` deja la acción solo para el administrador)."""
    p, op = _get(db, postulacion_id)
    return p, op, ensure_can_manage(db, op, user, solo_admin_org=solo_admin_org, incluir_admin=False)


def _touch_and_return(db: DbSession, p: Postulacion) -> dict[str, Any]:
    p.updated_at = datetime.now()
    db.commit()
    return serializers.postulacion_con_ciclo(p, db.get(Oportunidad, p.oportunidad_id))


def _exigir_fin_de_ciclo(p: Postulacion, op: Oportunidad, accion: str) -> None:
    """Certificado y evaluaciones solo con el voluntariado terminado y un seleccionado que participa."""
    if p.estado != "Seleccionado" or rechazo_participacion(p):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Solo se puede {accion} de postulantes seleccionados que participaron")
    if not voluntariado_terminado(op):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Podrás {accion} cuando termine el voluntariado")


# ---------- Voluntario ----------


@router.put("/{postulacion_id}/declinar")
def declinar(postulacion_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    require_voluntario(db, user)
    p, _ = _own(db, postulacion_id, user)
    if p.estado == "No seleccionado":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La organización ya cerró esta postulación")
    p.estado = ESTADO_DECLINADA
    return _touch_and_return(db, p)


@router.put("/{postulacion_id}/confirmacion")
def confirmar_participacion(postulacion_id: int, body: ConfirmacionBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    require_voluntario(db, user)
    p, _ = _own(db, postulacion_id, user)
    if p.estado != "Seleccionado":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Solo puedes confirmar si fuiste seleccionado")
    p.estado_confirmacion = body.estado_confirmacion
    return _touch_and_return(db, p)


@router.put("/{postulacion_id}/resena-usuario")
def resena_usuario(postulacion_id: int, body: ResenaUsuarioBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    require_voluntario(db, user)
    p, op = _own(db, postulacion_id, user)
    _exigir_fin_de_ciclo(p, op, "evaluar el voluntariado")
    p.resena_usuario = body.resena.strip()
    p.calificacion_usuario_org = round(body.calificacion, 1)
    p.resena_usuario_publica = body.es_publica
    return _touch_and_return(db, p)


@router.get("/{postulacion_id}/certificado")
def descargar_certificado(postulacion_id: int, db: DbSession, user: CurrentUser) -> FileResponse:
    p, op = _get(db, postulacion_id)
    if p.usuario_id != user.id:
        _exigir_no_admin(db, op, user)
        ensure_can_view(db, op, user)
    return files.send(CERT_FOLDER, p.ruta_certificado_pdf, f"certificado_voluntariado_{p.id}.pdf")


# ---------- Organización ----------


@router.get("/{postulacion_id}/ficha")
def ficha_postulante(postulacion_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    """Datos y certificados personales del postulante, para la organización dueña."""
    p, op = _get(db, postulacion_id)
    _exigir_no_admin(db, op, user)
    ensure_can_view(db, op, user)
    return serializers.ficha_postulante(db.get(Usuario, p.usuario_id))


@router.get("/{postulacion_id}/certificado-personal/{tipo}")
def certificado_personal_postulante(postulacion_id: int, tipo: str, db: DbSession, user: CurrentUser) -> FileResponse:
    """La organización descarga el certificado de antecedentes o inhabilidades del postulante."""
    if tipo not in ("antecedentes", "inhabilidades"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tipo de certificado no válido")
    p, op = _get(db, postulacion_id)
    _exigir_no_admin(db, op, user)
    ensure_can_view(db, op, user)
    u = db.get(Usuario, p.usuario_id)
    cert = next(
        (c for c in (u.certificado_personales or []) if isinstance(c, dict) and c.get("tipo") == tipo),
        None,
    ) if u else None
    return files.send("certificados_personales", cert.get("archivo") if cert else None, f"{tipo}_postulante_{p.id}.pdf")


@router.patch("/{postulacion_id}/estado")
def cambiar_estado(
    postulacion_id: int,
    body: EstadoPostulacionBody,
    db: DbSession,
    user: CurrentUser,
) -> dict[str, Any]:
    p, op, org = _managed(db, postulacion_id, user)
    if p.estado == ESTADO_DECLINADA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El voluntario declinó esta postulación")
    if body.estado == "Seleccionado" and p.estado != "Seleccionado" and op.cupo_maximo:
        seleccionados = db.scalar(
            select(func.count(Postulacion.id)).where(
                Postulacion.oportunidad_id == op.id,
                Postulacion.estado == "Seleccionado",
                or_(
                    Postulacion.estado_confirmacion.is_(None),
                    Postulacion.estado_confirmacion != "No confirmado",
                ),
            )
        ) or 0
        if seleccionados >= op.cupo_maximo:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Se alcanzó el cupo máximo de este voluntariado")
    de = mailer.remitente(org)
    anterior = p.estado
    p.estado = body.estado
    if body.estado == "No seleccionado":
        p.motivo_no_seleccion = body.motivo_no_seleccion
        p.motivo_no_seleccion_otro = body.motivo_no_seleccion_otro
    data = _touch_and_return(db, p)
    if anterior != body.estado:
        u = db.get(Usuario, p.usuario_id)
        if u:
            notificaciones.notificar(
                db,
                u.id,
                "estado_postulacion",
                "Cambió el estado de tu postulación",
                f"«{op.titulo}»: de «{anterior or '—'}» a «{body.estado}»",
                "/perfil",
            )
            db.commit()
            motivo = body.motivo_no_seleccion_otro or body.motivo_no_seleccion
            # B1: el envío es sincrónico para informar si el correo de aviso salió de verdad.
            data["correo_enviado"] = mailer.notify_cambio_estado(u.email, u.nombre or "", op.titulo, body.estado, motivo, de)
    return data


@router.patch("/{postulacion_id}/asistencia")
def asistencia(postulacion_id: int, body: AsistenciaBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    p, _, _ = _managed(db, postulacion_id, user)
    if p.estado == "No seleccionado":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "No se puede registrar asistencia ni horas de un postulante no seleccionado",
        )
    if rechazo_participacion(p):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "El postulante rechazó el voluntariado: no se puede registrar asistencia ni horas",
        )
    if body.asistencia_capacitacion is not None:
        p.asistencia_capacitacion = body.asistencia_capacitacion
    if body.asistencia_actividad is not None:
        p.asistencia_actividad = body.asistencia_actividad
    if body.horas_voluntariado is not None:
        p.horas_voluntariado = body.horas_voluntariado
        db.flush()
        total = db.scalar(
            select(func.coalesce(func.sum(Postulacion.horas_voluntariado), 0)).where(
                Postulacion.usuario_id == p.usuario_id,
                Postulacion.estado == "Seleccionado",
                or_(
                    Postulacion.estado_confirmacion.is_(None),
                    Postulacion.estado_confirmacion != "No confirmado",
                ),
            )
        )
        u = db.get(Usuario, p.usuario_id)
        if u:
            u.hora_voluntariado = int(total or 0)
    return _touch_and_return(db, p)


@router.put("/{postulacion_id}/resena-org")
def resena_org(postulacion_id: int, body: ResenaOrgBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    p, op, _ = _managed(db, postulacion_id, user)
    _exigir_fin_de_ciclo(p, op, "evaluar al voluntario")
    # B8: solo la primera evaluación avisa al voluntario; una edición posterior no repite el aviso.
    ya_evaluado = p.resena_org_sobre_voluntario is not None or p.calificacion_org is not None
    p.resena_org_sobre_voluntario = (body.resena or "").strip() or None
    p.calificacion_org = round(body.calificacion, 1) if body.calificacion is not None else None
    p.resena_org_publica = body.es_publica
    if not ya_evaluado:
        notificaciones.notificar(
            db,
            p.usuario_id,
            "pendiente_calificar",
            "Tu voluntariado terminó",
            f"La organización ya te evaluó en «{op.titulo}». Cuéntanos cómo fue tu experiencia",
            "/perfil",
        )
    return _touch_and_return(db, p)


@router.patch("/{postulacion_id}/visibilidad-resena")
def visibilidad_resena_usuario(postulacion_id: int, body: VisibilidadBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    """Solo el equipo INJUV decide si la reseña del voluntario es pública."""
    if not is_admin(user.rol):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el equipo INJUV puede cambiar la visibilidad de una reseña")
    p, _ = _get(db, postulacion_id)
    p.resena_usuario_publica = body.es_publica
    return _touch_and_return(db, p)


@router.post("/{postulacion_id}/reportar-resena", status_code=status.HTTP_201_CREATED)
def reportar_resena(postulacion_id: int, body: ReporteResenaBody, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    """La organización reporta una reseña del voluntario por contenido indebido; la revisa el equipo INJUV."""
    p, op = _get(db, postulacion_id)
    org = ensure_can_view(db, op, user)
    if not p.resena_usuario:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Esta reseña no tiene comentario")
    detalle = (body.detalle or "").strip() or None
    if body.motivo == "otro" and not detalle:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cuéntanos el motivo del reporte")
    pendiente = db.scalar(
        select(func.count(ReporteResena.id)).where(ReporteResena.postulacion_id == postulacion_id, ReporteResena.estado == "pendiente")
    )
    if pendiente:
        raise HTTPException(status.HTTP_409_CONFLICT, "Esta reseña ya fue reportada y está en revisión")
    db.add(ReporteResena(postulacion_id=postulacion_id, reportado_por=user.id, motivo=body.motivo, detalle=detalle))
    notificaciones.notificar_varios(
        db,
        db.scalars(select(Usuario.id).where(Usuario.rol == "admin")).all(),
        "reporte_resena",
        "Reseña reportada",
        f"{org.nombre if org else 'Una organización'} reportó una reseña en «{op.titulo}»",
        "/admin/resenas",
    )
    db.commit()
    return {"reporte_pendiente": True}


@router.post("/{postulacion_id}/certificado")
async def subir_certificado(
    postulacion_id: int,
    db: DbSession,
    user: CurrentUser,
    certificado: UploadFile = File(...),
) -> dict[str, Any]:
    p, op, _ = _managed(db, postulacion_id, user)
    _exigir_fin_de_ciclo(p, op, "subir el certificado")
    name, _, _ = await files.save_upload(certificado, CERT_FOLDER, f"certificado_{p.id}", {".pdf"}, 10)
    files.delete(CERT_FOLDER, p.ruta_certificado_pdf)
    p.ruta_certificado_pdf = name
    p.tiene_certificado = True
    return _touch_and_return(db, p)


@router.post("/{postulacion_id}/certificado/generar")
def generar_certificado(postulacion_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    """Emite el certificado estándar INJUV con los datos de la postulación (sin subir un PDF a mano)."""
    p, op, org = _managed(db, postulacion_id, user)
    _exigir_fin_de_ciclo(p, op, "emitir el certificado")
    voluntario = db.get(Usuario, p.usuario_id)
    plantilla = files.leer_bytes("plantillas_certificado", org.certificado_plantilla) if org else None
    if plantilla:
        pdf = certificado_service.estampar_sobre_plantilla(plantilla, p, op, org, voluntario)
    else:
        pdf = certificado_service.generar_certificado(p, op, org, voluntario)
    name = f"certificado_{p.id}_{datetime.now():%Y%m%d_%H%M%S}.pdf"
    files.guardar_bytes(CERT_FOLDER, name, pdf, "application/pdf")
    files.delete(CERT_FOLDER, p.ruta_certificado_pdf)
    p.ruta_certificado_pdf = name
    p.tiene_certificado = True
    return _touch_and_return(db, p)


@router.delete("/{postulacion_id}/certificado")
def eliminar_certificado(postulacion_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    p, _, _ = _managed(db, postulacion_id, user)
    files.delete(CERT_FOLDER, p.ruta_certificado_pdf)
    p.ruta_certificado_pdf = None
    p.tiene_certificado = False
    return _touch_and_return(db, p)


@router.post("/{postulacion_id}/enviar-certificado")
def enviar_certificado(
    postulacion_id: int, body: EnviarCertificadoBody, db: DbSession, user: CurrentUser, background: BackgroundTasks
) -> dict[str, str]:
    p, op, org = _managed(db, postulacion_id, user)
    pdf = files.leer_bytes(CERT_FOLDER, p.ruta_certificado_pdf)
    if pdf is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No hay certificado subido para esta postulación")
    u = db.get(Usuario, p.usuario_id)
    # Solo al correo registrado del voluntario: un destinatario distinto en el body se ignora.
    destino = u.email if u else None
    if not mailer.is_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El correo saliente no está configurado en el servidor")
    # A7: el envío va en segundo plano; la ruta responde de inmediato.
    background.add_task(
        mailer.send_email,
        destino,
        f"Certificado de voluntariado - {op.titulo}",
        "Certificado de voluntariado",
        f"<p>Hola <strong>{escape((u.nombre if u else '') or 'voluntario/a')}</strong>,</p>"
        f"<p>Adjuntamos tu certificado de participación en <strong>{escape(op.titulo)}</strong> "
        f"({escape((org.nombre if org else '') or 'INJUV')}). ¡Gracias por tu compromiso!</p>",
        attachment=("certificado_voluntariado.pdf", pdf, "application/pdf"),
        de=mailer.remitente(org),
    )
    return {"message": f"El certificado se está enviando a {destino}"}


@router.post("/{postulacion_id}/correo")
def correo_postulante(postulacion_id: int, body: CorreoPostulanteBody, db: DbSession, user: CurrentUser) -> dict[str, str]:
    """Escribe al postulante desde la plataforma (misma regla que el correo masivo)."""
    p, op, org = _managed(db, postulacion_id, user)
    if not is_admin(user.rol) and not es_admin_organizacion(user, org):
        # Un tutor solo escribe a los voluntarios que participan en su voluntariado.
        if p.estado != "Seleccionado" or p.estado_confirmacion == "No confirmado":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo puedes escribir a voluntarios seleccionados")
    u = db.get(Usuario, p.usuario_id)
    if not u or not u.email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El postulante no tiene correo registrado")
    if not mailer.is_configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "El correo saliente no está configurado en el servidor")
    org_nombre = (org.nombre if org else "") or "INJUV"
    if not mailer.send_mensaje_masivo(u.email, u.nombre or "", body.asunto, body.mensaje, op.titulo, org_nombre, mailer.remitente(org)):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "No se pudo enviar el correo")
    return {"message": f"Correo enviado a {u.email}"}


@router.get("/{postulacion_id}")
def detalle(postulacion_id: int, db: DbSession, user: CurrentUser) -> dict[str, Any]:
    p, op = _get(db, postulacion_id)
    if p.usuario_id != user.id:
        _exigir_no_admin(db, op, user)
        ensure_can_view(db, op, user)
    return serializers.postulacion_para_usuario(p, op, db.get(Organizacion, op.organizacion_id))
