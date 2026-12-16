"""Operaciones de cuentas que afectan varias tablas."""
from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from injuv.db.models import (
    AcademiaDocumento,
    Asistencia,
    ReporteResena,
    BibliotecaDocumento,
    Noticia,
    Notificacion,
    Oportunidad,
    Organizacion,
    Postulacion,
    SolicitudOrganizacion,
    TokenRestablecimiento,
    Usuario,
)
from injuv.services import files


def eliminar_organizacion(db: Session, org: Organizacion) -> None:
    """Elimina la organización con sus oportunidades, postulaciones y documentos de Academia."""
    op_ids = list(db.scalars(select(Oportunidad.id).where(Oportunidad.organizacion_id == org.id)))
    if op_ids:
        for p in db.scalars(select(Postulacion).where(Postulacion.oportunidad_id.in_(op_ids))):
            db.execute(delete(Asistencia).where(Asistencia.postulacion_id == p.id))
            db.execute(delete(ReporteResena).where(ReporteResena.postulacion_id == p.id))
            files.delete("certificados_voluntarios", p.ruta_certificado_pdf)
            db.delete(p)
        db.flush()  # la BD exige borrar primero las postulaciones, luego los voluntariados y al final la organización
        for op in db.scalars(select(Oportunidad).where(Oportunidad.id.in_(op_ids))):
            db.execute(delete(Notificacion).where(Notificacion.enlace.like(f"%/oportunidades/{op.id}")))
            files.delete("imagenes_oportunidades", op.imagen_filename)
            db.delete(op)
    for doc in db.scalars(select(AcademiaDocumento).where(AcademiaDocumento.organizacion_id == org.id)):
        files.delete("repositorio_academia", doc.archivo_filename)
        db.delete(doc)
    # Conserva los aportes a Biblioteca, su autoría y su estado de revisión.
    db.execute(update(BibliotecaDocumento).where(BibliotecaDocumento.organizacion_id == org.id)
               .values(organizacion_id=None))
    for miembro in db.scalars(select(Usuario).where(Usuario.organizacion_afiliada == org.id)):
        miembro.organizacion_afiliada = None
        miembro.organizacion_rol = "miembro"
        if miembro.rol == "organizacion":
            miembro.rol = "user"
    files.delete("logos_organizaciones", org.logo_filename)
    files.delete("banners_organizaciones", org.banner_filename)
    db.flush()
    db.delete(org)


def eliminar_usuario(db: Session, user: Usuario) -> None:
    """Elimina la cuenta, su organización (si administra una), postulaciones y archivos."""
    org = db.scalar(select(Organizacion).where(Organizacion.id_usuario_org == user.id))
    if org:
        eliminar_organizacion(db, org)
    for p in db.scalars(select(Postulacion).where(Postulacion.usuario_id == user.id)):
        db.execute(delete(Asistencia).where(Asistencia.postulacion_id == p.id))
        db.execute(delete(ReporteResena).where(ReporteResena.postulacion_id == p.id))
        files.delete("certificados_voluntarios", p.ruta_certificado_pdf)
        db.delete(p)
    # Quita al usuario de los equipos de tutores de cualquier voluntariado.
    for op in db.scalars(select(Oportunidad).where(Oportunidad.encargados_ids.contains([user.id]))):
        op.encargados_ids = [x for x in (op.encargados_ids or []) if x != user.id]
    for s in db.scalars(select(SolicitudOrganizacion).where(SolicitudOrganizacion.id_usuario_org == user.id)):
        db.delete(s)
    db.execute(delete(Notificacion).where(Notificacion.usuario_id == user.id))
    # Sin FK en tokens_restablecimiento (Neon): se limpian a mano como el resto.
    db.execute(delete(TokenRestablecimiento).where(TokenRestablecimiento.usuario_id == user.id))
    for s in db.scalars(select(SolicitudOrganizacion).where(SolicitudOrganizacion.revisado_por_admin_id == user.id)):
        s.revisado_por_admin_id = None
    for n in db.scalars(select(Noticia).where(Noticia.autor_id == user.id)):
        n.autor_id = None
    files.delete("perfiles_usuarios", user.foto_perfil)
    for c in user.certificado_personales or []:
        if isinstance(c, dict):
            files.delete("certificados_personales", c.get("archivo"))
    db.flush()
    db.delete(user)
    db.commit()
