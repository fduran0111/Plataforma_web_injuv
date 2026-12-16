"""
Guardado y lectura de archivos subidos (fotos, logos, noticias, portada, certificados, documentos).

Dos modos, según las variables de entorno:
- **Cloudflare R2** (producción): si están `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`
  y `R2_BUCKET`. Las imágenes públicas van a `R2_PUBLIC_BUCKET` y se sirven desde el CDN
  (`R2_PUBLIC_URL`); los documentos privados quedan en `R2_BUCKET` y solo se entregan a través
  de la API, que valida permisos.
- **Disco local** (desarrollo): carpeta `storage/`, como siempre.

En R2 la clave de cada objeto es `carpeta/archivo` (las mismas carpetas que `storage/`), así la
base de datos sigue guardando solo el nombre del archivo y no cambia nada al migrar.
"""
from __future__ import annotations

import logging
import mimetypes
import os
import secrets
import shutil
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse

from injuv.config import STORAGE_DIR

logger = logging.getLogger(__name__)

FOTO_PERFIL_FOLDER = "perfiles_usuarios"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".odt", ".ods", ".odp"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".wmv", ".flv", ".webm", ".mkv", ".m4v"}
MB = 1024 * 1024

# Firmas binarias por extensión: el contenido real debe calzar con lo que declara el nombre (B9).
_empieza = lambda sig: (lambda h: h.startswith(sig))  # noqa: E731
_contiene_ftyp = lambda h: b"ftyp" in h[4:12]  # noqa: E731
_FIRMAS: dict[str, list] = {
    ".png": [_empieza(b"\x89PNG")],
    ".jpg": [_empieza(b"\xff\xd8\xff")],
    ".jpeg": [_empieza(b"\xff\xd8\xff")],
    ".gif": [_empieza(b"GIF8")],
    ".webp": [lambda h: h.startswith(b"RIFF") and h[8:12] == b"WEBP"],
    ".pdf": [_empieza(b"%PDF")],
    ".doc": [_empieza(b"\xd0\xcf\x11\xe0")],
    ".xls": [_empieza(b"\xd0\xcf\x11\xe0")],
    ".ppt": [_empieza(b"\xd0\xcf\x11\xe0")],
    ".docx": [_empieza(b"PK\x03\x04")],
    ".xlsx": [_empieza(b"PK\x03\x04")],
    ".pptx": [_empieza(b"PK\x03\x04")],
    ".odt": [_empieza(b"PK\x03\x04")],
    ".ods": [_empieza(b"PK\x03\x04")],
    ".odp": [_empieza(b"PK\x03\x04")],
    ".mp4": [_contiene_ftyp],
    ".m4v": [_contiene_ftyp],
    ".mov": [_contiene_ftyp],
    ".webm": [_empieza(b"\x1a\x45\xdf\xa3")],
    ".mkv": [_empieza(b"\x1a\x45\xdf\xa3")],
    ".avi": [_empieza(b"RIFF")],
    ".wmv": [_empieza(b"\x30\x26\xb2\x75")],
    ".flv": [_empieza(b"FLV")],
}

# Imágenes que cualquiera puede ver: se sirven desde el CDN de Cloudflare sin pasar por la API.
PUBLIC_FOLDERS = {
    FOTO_PERFIL_FOLDER,
    "logos_organizaciones",
    "banners_organizaciones",
    "imagenes_noticias",
    "portada_fotos",
    "imagenes_oportunidades",
}

# Los nombres llevan fecha y un token aleatorio: nunca se reutilizan, se pueden cachear "para siempre".
_CACHE_PUBLICO = "public, max-age=31536000, immutable"


# ---------- Configuración de R2 ----------


def _env(nombre: str) -> str:
    return os.getenv(nombre, "").strip()


def r2_activo() -> bool:
    return all(_env(k) for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"))


@lru_cache(maxsize=1)
def _cliente() -> Any:
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=f"https://{_env('R2_ACCOUNT_ID')}.r2.cloudflarestorage.com",
        aws_access_key_id=_env("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=_env("R2_SECRET_ACCESS_KEY"),
        region_name="auto",
        config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
    )


def _es_publica(folder: str) -> bool:
    return folder in PUBLIC_FOLDERS and bool(_env("R2_PUBLIC_BUCKET")) and bool(_env("R2_PUBLIC_URL"))


def _bucket(folder: str) -> str:
    return _env("R2_PUBLIC_BUCKET") if _es_publica(folder) else _env("R2_BUCKET")


def _key(folder: str, filename: str) -> str:
    # Acepta nombres legados con ruta ("carpeta/archivo" o rutas absolutas): solo vale el nombre.
    return f"{folder}/{Path(filename).name}"


def _mime(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def url_publica(folder: str, filename: str) -> str | None:
    """URL del CDN para una imagen pública (solo en modo R2)."""
    if not (r2_activo() and _es_publica(folder)):
        return None
    return f"{_env('R2_PUBLIC_URL').rstrip('/')}/{quote(_key(folder, filename))}"


# ---------- Disco local ----------


def folder_path(folder: str) -> Path:
    path = STORAGE_DIR / folder
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve(folder: str, filename: str | None) -> Path | None:
    """Ruta absoluta de un archivo en disco local; acepta rutas legadas absolutas o `carpeta/archivo`."""
    if not filename:
        return None
    raw = Path(filename)
    if raw.is_absolute() and raw.is_file():
        return raw
    candidate = STORAGE_DIR / folder / raw.name
    return candidate if candidate.is_file() else None


# ---------- API común ----------


def guardar_bytes(folder: str, name: str, data: bytes, content_type: str | None = None) -> None:
    """Guarda `data` como `folder/name` en R2 o en disco."""
    if r2_activo():
        extra = {"CacheControl": _CACHE_PUBLICO} if _es_publica(folder) else {}
        _cliente().put_object(
            Bucket=_bucket(folder),
            Key=_key(folder, name),
            Body=data,
            ContentType=content_type or _mime(name),
            **extra,
        )
    else:
        (folder_path(folder) / name).write_bytes(data)


def _guardar_archivo(folder: str, name: str, origen: BinaryIO, content_type: str | None = None) -> None:
    """Como `guardar_bytes`, pero copia por bloques desde un archivo abierto."""
    if r2_activo():
        extra = {"ContentType": content_type or _mime(name)}
        if _es_publica(folder):
            extra["CacheControl"] = _CACHE_PUBLICO
        _cliente().upload_fileobj(origen, _bucket(folder), _key(folder, name), ExtraArgs=extra)
    else:
        with (folder_path(folder) / name).open("wb") as destino:
            shutil.copyfileobj(origen, destino)


def leer_bytes(folder: str, filename: str | None) -> bytes | None:
    """Contenido de un archivo guardado, o None si no existe."""
    if not filename:
        return None
    if r2_activo():
        try:
            return _cliente().get_object(Bucket=_bucket(folder), Key=_key(folder, filename))["Body"].read()
        except Exception:  # noqa: BLE001 — NoSuchKey u otro error de R2: se trata como "no existe"
            return None
    path = resolve(folder, filename)
    return path.read_bytes() if path else None


async def save_upload(
    file: UploadFile,
    folder: str,
    prefix: str,
    allowed: set[str],
    max_mb: int,
) -> tuple[str, str | None, int]:
    """Valida y guarda el archivo; devuelve (nombre_guardado, mime, tamaño_bytes)."""
    ext = Path(file.filename or "").suffix.lower()
    if ext not in allowed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Tipo de archivo no permitido. Permitidos: {', '.join(sorted(allowed))}",
        )
    max_bytes = max_mb * MB
    # El archivo ya está en un temporal de Starlette (en disco si es grande): se mide y se copia
    # por bloques, sin cargarlo completo en memoria.
    origen = file.file
    origen.seek(0, os.SEEK_END)
    size = origen.tell()
    origen.seek(0)
    if size > max_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"El archivo supera el máximo de {max_mb} MB")
    if not size:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El archivo está vacío")
    cabecera = origen.read(16)
    origen.seek(0)
    firmas = _FIRMAS.get(ext)
    if firmas and not any(f(cabecera) for f in firmas):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "El contenido del archivo no coincide con su extensión",
        )
    name = f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(4)}{ext}"
    await run_in_threadpool(_guardar_archivo, folder, name, origen, file.content_type)
    return name, file.content_type, size


def nombre_certificado(postulacion_id: int, cuando: datetime) -> str:
    """Nombre único: con solo la hora, dos emisiones en el mismo segundo compartían archivo
    y la segunda borraba el PDF que acababa de guardar."""
    return f"certificado_{postulacion_id}_{cuando:%Y%m%d_%H%M%S}_{secrets.token_hex(4)}.pdf"


def delete(folder: str, filename: str | None) -> None:
    if not filename:
        return
    if r2_activo():
        try:
            _cliente().delete_object(Bucket=_bucket(folder), Key=_key(folder, filename))
        except Exception:  # noqa: BLE001 — borrar un archivo que ya no está no debe romper la acción
            pass
        return
    path = resolve(folder, filename)
    if path:
        path.unlink(missing_ok=True)


def _bloques(cuerpo: Any):
    """Entrega el objeto de R2 por bloques de 1 MB y cierra la conexión al terminar."""
    try:
        yield from cuerpo.iter_chunks(MB)
    finally:
        cuerpo.close()


def send(folder: str, filename: str | None, download_name: str | None = None) -> Response:
    """
    Respuesta HTTP con el archivo.
    - Imagen pública en R2: redirección al CDN (el navegador la descarga directo de Cloudflare).
    - Privado en R2: la API lo lee y lo entrega (los permisos ya se validaron en la ruta).
    - Disco local: FileResponse.
    """
    if not filename:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Archivo no encontrado")

    if r2_activo():
        cdn = url_publica(folder, filename)
        if cdn:
            return RedirectResponse(cdn, status_code=status.HTTP_307_TEMPORARY_REDIRECT, headers={"Cache-Control": "public, max-age=86400"})
        try:
            objeto = _cliente().get_object(Bucket=_bucket(folder), Key=_key(folder, filename))
        except Exception as exc:  # noqa: BLE001
            # Solo NoSuchKey es "no existe"; un corte de red o de credenciales no debe parecer archivo borrado.
            if getattr(exc, "response", {}).get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Archivo no encontrado") from None
            logger.exception("Fallo al leer %s/%s desde R2", folder, filename)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "No se pudo obtener el archivo en este momento. Inténtalo de nuevo."
            ) from None
        headers = {"Cache-Control": "private, no-store", "Content-Length": str(objeto["ContentLength"])}
        if download_name:
            headers["Content-Disposition"] = f"attachment; filename*=utf-8''{quote(download_name)}"
        return StreamingResponse(_bloques(objeto["Body"]), media_type=_mime(download_name or filename), headers=headers)

    path = resolve(folder, filename)
    if not path:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Archivo no encontrado")
    headers = {"Cache-Control": "public, max-age=86400"} if folder in PUBLIC_FOLDERS else None
    if download_name:
        return FileResponse(path, filename=download_name, headers=headers)
    return FileResponse(path, headers=headers)
