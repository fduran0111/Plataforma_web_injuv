"""Noticias: lectura pública y gestión por administradores."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from injuv.api.deps import AdminUser, DbSession
from injuv.db.models import Noticia, Usuario
from injuv.services import files, serializers
from injuv.services.catalogo import ESTADOS_NOTICIA

router = APIRouter(prefix="/noticias", tags=["Noticias"])

IMG_FOLDER = "imagenes_noticias"


def _get(db: DbSession, noticia_id: int) -> Noticia:
    n = db.get(Noticia, noticia_id)
    if not n:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Noticia no encontrada")
    return n


def _serialize(db: DbSession, n: Noticia) -> dict[str, Any]:
    return serializers.noticia(n, db.get(Usuario, n.autor_id) if n.autor_id else None)


def _validar_estado(estado: str, principal: bool | None) -> str:
    if estado not in ESTADOS_NOTICIA:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Estado inválido: {', '.join(ESTADOS_NOTICIA)}")
    if principal and estado != "activa":
        raise HTTPException(400, "Solo una noticia publicada puede ser principal")
    return estado


def _guardar(db: DbSession, n: Noticia, principal: bool | None) -> None:
    if principal:
        with db.no_autoflush:
            db.execute(update(Noticia).where(Noticia.principal.is_(True), Noticia.id != n.id).values(principal=False))
    if principal is not None or n.estado != "activa":
        n.principal = bool(principal)
    db.add(n)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "noticias_una_principal":
            raise HTTPException(409, "La noticia principal cambió. Actualiza y vuelve a intentarlo.") from exc
        raise


@router.get("")
def listar(db: DbSession, limit: int = 100) -> list[dict[str, Any]]:
    stmt = (
        select(Noticia, Usuario)
        .outerjoin(Usuario, Usuario.id == Noticia.autor_id)
        .where(Noticia.estado == "activa")
        .order_by(Noticia.principal.desc(), Noticia.fecha_publicacion.desc().nullslast(), Noticia.id.desc())
        .limit(limit)
    )
    return [serializers.noticia(n, u) for n, u in db.execute(stmt).all()]


@router.get("/admin")
def listar_todas(db: DbSession, _: AdminUser) -> list[dict[str, Any]]:
    stmt = (
        select(Noticia, Usuario)
        .outerjoin(Usuario, Usuario.id == Noticia.autor_id)
        .order_by(Noticia.created_at.desc().nullslast(), Noticia.id.desc())
    )
    return [serializers.noticia(n, u) for n, u in db.execute(stmt).all()]


@router.get("/imagen/{filename}")
def imagen(filename: str) -> FileResponse:
    return files.send(IMG_FOLDER, filename)


@router.get("/{noticia_id}")
def obtener(noticia_id: int, db: DbSession) -> dict[str, Any]:
    n = _get(db, noticia_id)
    if n.estado != "activa":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Noticia no encontrada")
    return _serialize(db, n)


@router.post("", status_code=status.HTTP_201_CREATED)
async def crear(
    db: DbSession,
    admin: AdminUser,
    titulo: str = Form(..., min_length=3, max_length=200),
    contenido: str = Form(..., min_length=10),
    resumen: str = Form("", max_length=500),
    estado: str = Form("activa"),
    imagen: UploadFile | None = File(None),
    principal: bool = Form(False),
    foco_x: int | None = Form(None, ge=0, le=100),
    foco_y: int | None = Form(None, ge=0, le=100),
) -> dict[str, Any]:
    now = datetime.now()
    estado_final = _validar_estado(estado, principal)
    n = Noticia(
        titulo=titulo.strip(),
        contenido=contenido.strip(),
        resumen=resumen.strip() or None,
        estado=estado_final,
        autor_id=admin.id,
        fecha_publicacion=now if estado_final == "activa" else None,
        created_at=now,
        updated_at=now,
    )
    if imagen and imagen.filename:
        n.imagen_noticia, _, _ = await files.save_upload(imagen, IMG_FOLDER, "noticia", files.IMAGE_EXTS, 5)
        n.foco_x, n.foco_y = foco_x, foco_y
    _guardar(db, n, principal)
    return _serialize(db, n)


@router.put("/{noticia_id}")
async def actualizar(
    noticia_id: int,
    db: DbSession,
    _: AdminUser,
    titulo: str = Form(..., min_length=3, max_length=200),
    contenido: str = Form(..., min_length=10),
    resumen: str = Form("", max_length=500),
    estado: str = Form("activa"),
    quitar_imagen: bool = Form(False),
    principal: bool | None = Form(None),
    foco_x: int | None = Form(None, ge=0, le=100),
    foco_y: int | None = Form(None, ge=0, le=100),
    foto_completa: bool = Form(False),
    imagen: UploadFile | None = File(None),
) -> dict[str, Any]:
    n = _get(db, noticia_id)
    n.titulo, n.contenido = titulo.strip(), contenido.strip()
    n.resumen = resumen.strip() or None
    estaba_activa = n.estado == "activa"
    n.estado = _validar_estado(estado, principal)
    if n.estado == "activa" and not estaba_activa:
        # B7: la fecha de publicación es la de activación, no la de creación del borrador.
        n.fecha_publicacion = datetime.now()
    anterior = n.imagen_noticia
    if imagen and imagen.filename:
        n.imagen_noticia, _, _ = await files.save_upload(imagen, IMG_FOLDER, "noticia", files.IMAGE_EXTS, 5)
    elif quitar_imagen:
        n.imagen_noticia = None
    if not n.imagen_noticia or foto_completa:
        n.foco_x = n.foco_y = None
    elif foco_x is not None or foco_y is not None or n.imagen_noticia != anterior:
        n.foco_x, n.foco_y = foco_x, foco_y
    _guardar(db, n, principal)
    if anterior and anterior != n.imagen_noticia:
        files.delete(IMG_FOLDER, anterior)
    return _serialize(db, n)


@router.delete("/{noticia_id}", status_code=status.HTTP_204_NO_CONTENT)
def eliminar(noticia_id: int, db: DbSession, _: AdminUser) -> None:
    n = _get(db, noticia_id)
    files.delete(IMG_FOLDER, n.imagen_noticia)
    db.delete(n)
    db.commit()
