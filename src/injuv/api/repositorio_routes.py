"""Biblioteca pública moderada y Academia privada por voluntariado."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import func, or_, select

from injuv.api.deps import AdminUser, CurrentUser, DbSession, MemberOrganization, OptionalUser, OwnOrganization, es_admin_organizacion
from injuv.db.models import AcademiaDocumento, BibliotecaDocumento, BibliotecaTematica, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.rbac import is_admin
from injuv.services import files, mailer, notificaciones, serializers
from injuv.services.catalogo import CATEGORIAS_ACADEMIA

router = APIRouter(tags=["Repositorio"])

Seccion = Literal["biblioteca", "academia"]
FOLDERS = {"biblioteca": "repositorio_biblioteca", "academia": "repositorio_academia"}
BIBLIOTECA_MB, ACADEMIA_MB = 25, 500


def _academia_con_org(db: DbSession, docs_stmt) -> list[dict[str, Any]]:
    rows = db.execute(docs_stmt.add_columns(Organizacion.nombre, Oportunidad.titulo).outerjoin(
        Organizacion, Organizacion.id == AcademiaDocumento.organizacion_id
    ).outerjoin(
        Oportunidad, Oportunidad.id == AcademiaDocumento.oportunidad_id
    )).all()
    return [
        serializers.documento(d, "academia", {
            "organizacion_nombre": org or "INJUV",
            "oportunidad_titulo": titulo,
        })
        for d, org, titulo in rows
    ]


def _categoria(valor: str | None, requerida: bool) -> str | None:
    cat = (valor or "").strip().lower() or None
    if cat and cat not in CATEGORIAS_ACADEMIA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Categoría inválida")
    if requerida and not cat:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Selecciona una categoría")
    return cat


# ---------- Público ----------


@router.get("/biblioteca/tematicas")
def tematicas(db: DbSession) -> list[dict[str, Any]]:
    return [{"id": t.id, "nombre": t.nombre} for t in db.scalars(select(BibliotecaTematica).order_by(BibliotecaTematica.nombre))]


@router.get("/biblioteca/documentos")
def biblioteca(
    db: DbSession,
    response: Response,
    tematica_id: int | None = None,
    q: str | None = None,
    limite: int = Query(200, ge=1, le=200),
    desde: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    stmt = (
        select(BibliotecaDocumento, BibliotecaTematica.nombre)
        .outerjoin(BibliotecaTematica, BibliotecaTematica.id == BibliotecaDocumento.tematica_id)
        .where(BibliotecaDocumento.estado == "aprobado")
        .order_by(BibliotecaDocumento.created_at.desc())
    )
    if tematica_id:
        stmt = stmt.where(BibliotecaDocumento.tematica_id == tematica_id)
    if q:
        stmt = stmt.where(BibliotecaDocumento.nombre_archivo.ilike(f"%{q}%"))
    response.headers["X-Total-Count"] = str(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())))
    stmt = stmt.order_by(BibliotecaDocumento.id.desc()).limit(limite).offset(desde)
    return [serializers.documento(d, "biblioteca", {"tematica_nombre": t}) for d, t in db.execute(stmt).all()]


@router.get("/academia/documentos")
def academia(
    db: DbSession,
    user: CurrentUser,
    categoria: str | None = None,
    oportunidad_id: int | None = None,
    limite: int = Query(200, ge=1, le=200),
    desde: int = Query(0, ge=0),
) -> list[dict[str, Any]]:
    tutoria_ids = [op_id for op_id, encargados in db.execute(
        select(Oportunidad.id, Oportunidad.encargados_ids)
    ) if user.id in (encargados or [])]
    stmt = select(AcademiaDocumento).where(
        or_(
            AcademiaDocumento.oportunidad_id.in_(_selecciones(user.id)),
            AcademiaDocumento.oportunidad_id.in_(tutoria_ids),
        )
    ).order_by(AcademiaDocumento.created_at.desc())
    if oportunidad_id is not None:
        stmt = stmt.where(AcademiaDocumento.oportunidad_id == oportunidad_id)
    if categoria:
        stmt = stmt.where(AcademiaDocumento.categoria == categoria)
    return _academia_con_org(db, stmt.order_by(AcademiaDocumento.id.desc()).limit(limite).offset(desde))


def _selecciones(usuario_id: int):
    return select(Postulacion.oportunidad_id).where(
        Postulacion.usuario_id == usuario_id, Postulacion.estado == "Seleccionado",
        Postulacion.estado_confirmacion.is_distinct_from("No confirmado"),
    )


@router.get("/repositorio/{seccion}/{doc_id}/descargar")
def descargar(seccion: Seccion, doc_id: int, db: DbSession, user: OptionalUser) -> Response:
    doc = db.get(BibliotecaDocumento if seccion == "biblioteca" else AcademiaDocumento, doc_id)
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    if isinstance(doc, AcademiaDocumento) or doc.estado != "aprobado":
        op = db.get(Oportunidad, doc.oportunidad_id) if isinstance(doc, AcademiaDocumento) and doc.oportunidad_id else None
        gestor = user and (
            is_admin(user.rol)
            or (doc.organizacion_id and es_admin_organizacion(user, db.get(Organizacion, doc.organizacion_id)))
            # Los tutores del voluntariado descargan el material de su propio voluntariado.
            or (op and user.organizacion_afiliada == op.organizacion_id and user.id in (op.encargados_ids or []))
        )
        if not gestor and not (
            user and isinstance(doc, AcademiaDocumento) and doc.oportunidad_id
            and db.scalar(_selecciones(user.id).where(Postulacion.oportunidad_id == doc.oportunidad_id))
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    response = files.send(FOLDERS[seccion], doc.archivo_filename, doc.nombre_archivo)
    response.headers["Cache-Control"] = "private, no-store"
    return response


# ---------- Administración ----------


@router.get("/admin/repositorio")
def admin_listar(db: DbSession, _: AdminUser) -> dict[str, Any]:
    return {
        "voluntariados": [{"id": i, "titulo": t} for i, t in db.execute(
            select(Oportunidad.id, Oportunidad.titulo).order_by(Oportunidad.titulo)
        )],
        "biblioteca": [serializers.documento(d, "biblioteca", {"tematica_nombre": t, "organizacion_nombre": org}) for d, t, org in db.execute(
            select(BibliotecaDocumento, BibliotecaTematica.nombre, Organizacion.nombre)
            .outerjoin(Organizacion, Organizacion.id == BibliotecaDocumento.organizacion_id)
            .outerjoin(BibliotecaTematica, BibliotecaTematica.id == BibliotecaDocumento.tematica_id)
            .order_by(BibliotecaDocumento.created_at.desc())
        )],
        "academia": _academia_con_org(db, select(AcademiaDocumento).order_by(AcademiaDocumento.created_at.desc())),
    }


@router.post("/admin/repositorio/{seccion}", status_code=status.HTTP_201_CREATED)
async def admin_subir(
    seccion: Seccion,
    db: DbSession,
    _: AdminUser,
    archivo: UploadFile = File(...),
    nombre_archivo: str = Form("", max_length=255),
    descripcion: str = Form("", max_length=500),
    autor: str = Form("", max_length=150),
    tematica_id: int | None = Form(None),
    categoria: str | None = Form(None),
    oportunidad_id: int | None = Form(None),
) -> dict[str, Any]:
    if seccion == "academia":
        # El material de Academia lo publica la organización del voluntariado; INJUV solo lo lista.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El equipo INJUV no puede subir material a la Academia")
    op = None
    cat = _categoria(categoria, False) if op else None
    allowed = files.DOC_EXTS | files.VIDEO_EXTS if seccion == "academia" else files.DOC_EXTS
    max_mb = ACADEMIA_MB if seccion == "academia" else BIBLIOTECA_MB
    name, mime, size = await files.save_upload(archivo, FOLDERS[seccion], seccion, allowed, max_mb)
    common = dict(
        nombre_archivo=(nombre_archivo.strip() or archivo.filename or "Documento")[:255],
        archivo_filename=name,
        archivo_mime=mime,
        archivo_tamano_bytes=size,
        autor=autor.strip() or None,
        descripcion=descripcion.strip() or None,
        fecha_edicion=datetime.now(),
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )
    if seccion == "biblioteca":
        doc: BibliotecaDocumento | AcademiaDocumento = BibliotecaDocumento(estado="aprobado", tematica_id=tematica_id, **common)
    else:
        doc = AcademiaDocumento(oportunidad_id=op.id, organizacion_id=op.organizacion_id, estado="aprobado", categoria=cat, **common)
    db.add(doc)
    db.commit()
    return serializers.documento(doc, seccion)


@router.delete("/admin/repositorio/{seccion}/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_eliminar(seccion: Seccion, doc_id: int, db: DbSession, _: AdminUser) -> None:
    if seccion == "academia":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "El equipo INJUV no puede borrar material de la Academia")
    doc = db.get(BibliotecaDocumento if seccion == "biblioteca" else AcademiaDocumento, doc_id)
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    files.delete(FOLDERS[seccion], doc.archivo_filename)
    db.delete(doc)
    db.commit()


@router.patch("/admin/biblioteca/{doc_id}/estado")
def admin_estado(
    doc_id: int, db: DbSession, background: BackgroundTasks, _: AdminUser,
    estado: Literal["pendiente", "aprobado", "rechazado"] = Form(...),
    motivo_rechazo: str = Form("", max_length=500),
    tematica_id: int | None = Form(None),
) -> dict[str, Any]:
    doc = db.get(BibliotecaDocumento, doc_id)
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    motivo = motivo_rechazo.strip()
    if estado == "rechazado" and not motivo:
        raise HTTPException(422, "Indica el motivo del rechazo")
    doc.motivo_rechazo = motivo if estado == "rechazado" else None
    doc.estado = estado
    if tematica_id is not None:
        doc.tematica_id = tematica_id or None
    if estado in ("aprobado", "rechazado") and doc.organizacion_id:
        org = db.get(Organizacion, doc.organizacion_id)
        admin_ids = set(db.scalars(
            select(Usuario.id).where(Usuario.organizacion_afiliada == doc.organizacion_id, Usuario.organizacion_rol == "admin")
        ))
        if org and org.id_usuario_org:
            admin_ids.add(org.id_usuario_org)
        aprobado = estado == "aprobado"
        titulo = "Material aprobado en Biblioteca" if aprobado else "Material rechazado en Biblioteca"
        texto = (
            f"«{doc.nombre_archivo}» ya está publicado para el público."
            if aprobado
            else f"«{doc.nombre_archivo}» no fue publicado. Motivo: {motivo}"
        )
        notificaciones.notificar_varios(db, admin_ids, "biblioteca_revision", titulo, texto, "/organizacion/biblioteca")
        for u in db.scalars(select(Usuario).where(Usuario.id.in_(admin_ids))):
            background.add_task(
                mailer.notify_revision_biblioteca, u.email, u.nombre or (org.nombre if org else ""), doc.nombre_archivo, aprobado, motivo or None
            )
    db.commit()
    return serializers.documento(doc, "biblioteca")


# ---------- Academia de la organización ----------


@router.get("/organizaciones/mia/academia/actividades")
def actividades_propias(db: DbSession, org: MemberOrganization, user: CurrentUser) -> list[dict[str, Any]]:
    rows = db.execute(
        select(Oportunidad.id, Oportunidad.titulo, Oportunidad.encargados_ids)
        .where(Oportunidad.organizacion_id == org.id).order_by(Oportunidad.titulo)
    ).all()
    if not es_admin_organizacion(user, org):
        rows = [r for r in rows if user.id in (r.encargados_ids or [])]
    return [{"id": i, "titulo": t} for i, t, _ in rows]


@router.get("/organizaciones/mia/academia")
def org_listar(db: DbSession, org: MemberOrganization, user: CurrentUser) -> list[dict[str, Any]]:
    docs = db.scalars(
        select(AcademiaDocumento).where(AcademiaDocumento.organizacion_id == org.id).order_by(AcademiaDocumento.created_at.desc())
    )
    if es_admin_organizacion(user, org):
        return [serializers.documento(d, "academia") for d in docs]
    tutorias = {op.id for op in db.scalars(select(Oportunidad).where(Oportunidad.organizacion_id == org.id)) if user.id in (op.encargados_ids or [])}
    return [serializers.documento(d, "academia") for d in docs if d.oportunidad_id in tutorias]


def _org_doc(db: DbSession, org: Organizacion, doc_id: int) -> AcademiaDocumento:
    doc = db.scalar(select(AcademiaDocumento).where(AcademiaDocumento.id == doc_id, AcademiaDocumento.organizacion_id == org.id))
    if not doc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Documento no encontrado")
    return doc


@router.post("/organizaciones/mia/academia", status_code=status.HTTP_201_CREATED)
async def org_subir(
    db: DbSession,
    org: MemberOrganization,
    user: CurrentUser,
    archivo: UploadFile = File(...),
    nombre_archivo: str = Form(..., min_length=2, max_length=255),
    descripcion: str = Form(..., min_length=5, max_length=500),
    categoria: str = Form(...),
    oportunidad_id: int = Form(...),
    fecha_creacion: date | None = Form(None),
) -> dict[str, Any]:
    cat = _categoria(categoria, True)
    op = _actividad_propia(db, org, oportunidad_id)
    if not es_admin_organizacion(user, org) and user.id not in (op.encargados_ids or []):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo los tutores de ese voluntariado pueden subir material")
    name, mime, size = await files.save_upload(
        archivo, FOLDERS["academia"], "academia", files.DOC_EXTS | files.VIDEO_EXTS, ACADEMIA_MB
    )
    now = datetime.now()
    doc = AcademiaDocumento(
        organizacion_id=org.id,
        oportunidad_id=oportunidad_id,
        estado="aprobado",
        categoria=cat,
        nombre_archivo=nombre_archivo.strip(),
        archivo_filename=name,
        archivo_mime=mime,
        archivo_tamano_bytes=size,
        autor=org.nombre,
        descripcion=descripcion.strip(),
        fecha_edicion=datetime.combine(fecha_creacion, datetime.min.time()) if fecha_creacion else now,
        created_at=now,
        updated_at=now,
    )
    db.add(doc)
    db.commit()
    return serializers.documento(doc, "academia")


def _puede_gestionar_academia(db: DbSession, org: Organizacion, user: Usuario, oportunidad_id: int | None) -> bool:
    if es_admin_organizacion(user, org):
        return True
    op = db.get(Oportunidad, oportunidad_id) if oportunidad_id else None
    return bool(op) and user.id in (op.encargados_ids or [])


@router.put("/organizaciones/mia/academia/{doc_id}")
async def org_editar(
    doc_id: int,
    db: DbSession,
    org: MemberOrganization,
    user: CurrentUser,
    nombre_archivo: str = Form(..., min_length=2, max_length=255),
    descripcion: str = Form(..., min_length=5, max_length=500),
    categoria: str = Form(...),
    oportunidad_id: int = Form(...),
    archivo: UploadFile | None = File(None),
) -> dict[str, Any]:
    doc = _org_doc(db, org, doc_id)
    if not (_puede_gestionar_academia(db, org, user, doc.oportunidad_id) and _puede_gestionar_academia(db, org, user, oportunidad_id)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo los tutores de ese voluntariado pueden editar el material")
    _actividad_propia(db, org, oportunidad_id)
    doc.oportunidad_id = oportunidad_id
    doc.nombre_archivo, doc.descripcion = nombre_archivo.strip(), descripcion.strip()
    doc.categoria = _categoria(categoria, True)
    if archivo and archivo.filename:
        name, mime, size = await files.save_upload(
            archivo, FOLDERS["academia"], "academia", files.DOC_EXTS | files.VIDEO_EXTS, ACADEMIA_MB
        )
        files.delete(FOLDERS["academia"], doc.archivo_filename)
        doc.archivo_filename, doc.archivo_mime, doc.archivo_tamano_bytes = name, mime, size
    doc.estado = "aprobado"
    db.commit()
    return serializers.documento(doc, "academia")


@router.delete("/organizaciones/mia/academia/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def org_eliminar(doc_id: int, db: DbSession, org: MemberOrganization, user: CurrentUser) -> None:
    doc = _org_doc(db, org, doc_id)
    if not _puede_gestionar_academia(db, org, user, doc.oportunidad_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo los tutores de ese voluntariado pueden eliminar el material")
    files.delete(FOLDERS["academia"], doc.archivo_filename)
    db.delete(doc)
    db.commit()


def _actividad_propia(db: DbSession, org: Organizacion, oportunidad_id: int) -> Oportunidad:
    op = db.get(Oportunidad, oportunidad_id)
    if not op or op.organizacion_id != org.id:
        raise HTTPException(404, "Voluntariado no encontrado en tu organización")
    return op


@router.get("/organizaciones/mia/biblioteca")
def mis_aportes(db: DbSession, org: OwnOrganization) -> list[dict[str, Any]]:
    return [serializers.documento(d, "biblioteca") for d in db.scalars(
        select(BibliotecaDocumento).where(BibliotecaDocumento.organizacion_id == org.id)
        .order_by(BibliotecaDocumento.created_at.desc())
    )]


@router.post("/organizaciones/mia/biblioteca", status_code=201)
async def proponer_documento(db: DbSession, org: OwnOrganization, archivo: UploadFile = File(...),
                             nombre_archivo: str = Form(..., min_length=2, max_length=255),
                             descripcion: str = Form("", max_length=500),
                             tematica_id: int | None = Form(None)) -> dict[str, Any]:
    name, mime, size = await files.save_upload(archivo, FOLDERS["biblioteca"], "biblioteca", files.DOC_EXTS, BIBLIOTECA_MB)
    doc = BibliotecaDocumento(organizacion_id=org.id, autor=org.nombre, estado="pendiente",
                              tematica_id=tematica_id,
                              nombre_archivo=nombre_archivo.strip(), descripcion=descripcion.strip(),
                              archivo_filename=name, archivo_mime=mime, archivo_tamano_bytes=size)
    db.add(doc)
    db.commit()
    return serializers.documento(doc, "biblioteca")
