"""Registro, inicio de sesión y perfil de la sesión actual (JWT)."""
from __future__ import annotations

import hashlib
import os
import secrets
from datetime import datetime, timedelta
from html import escape
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import func, select

from injuv.api.deps import CurrentUser, DbSession, organizacion_de_usuario
from injuv.db.models import Organizacion, TokenRestablecimiento, Usuario
from injuv.schemas.auth import ChangePasswordBody, LoginBody, RecuperarBody, RegisterBody, RestablecerBody
from injuv.security.jwt_tokens import create_access_token
from injuv.security.passwords import hash_password, needs_rehash, verify_password
from injuv.security.rbac import normalize_role
from injuv.services import mailer, rate_limit, serializers

router = APIRouter(prefix="/auth", tags=["Auth"])

DEMASIADOS_INTENTOS = "Demasiados intentos. Espera unos minutos e inténtalo de nuevo"


def _ip(request: Request) -> str:
    # Solo Render garantiza que su proxy agrega la IP al final de la cadena.
    if os.getenv("RENDER") == "true":
        cadenas = request.headers.getlist("x-forwarded-for")
        if cadenas and (ip := cadenas[-1].rsplit(",", 1)[-1].strip()):
            return ip
    return request.client.host if request.client else "?"


def _limitar(request: Request, correo: str) -> None:
    ip = _ip(request)
    if not rate_limit.permitido(f"ip:{ip}") or not rate_limit.permitido(f"correo:{correo.lower()}"):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, DEMASIADOS_INTENTOS)


def _frontend_url() -> str:
    return (os.getenv("FRONTEND_URL") or "http://localhost:3000").rstrip("/")


def session_payload(db: DbSession, user: Usuario) -> dict[str, Any]:
    org, rol_org = organizacion_de_usuario(db, user)
    data = serializers.usuario(user)
    data["organizacion"] = {"id": org.id, "nombre": org.nombre, "rol": rol_org} if org else None
    return data


def _token_response(db: DbSession, user: Usuario) -> dict[str, Any]:
    token = create_access_token(user_id=user.id, email=user.email or "", role=normalize_role(user.rol))
    return {"access_token": token, "token_type": "bearer", "user": session_payload(db, user)}


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterBody, db: DbSession, request: Request) -> dict[str, Any]:
    if not rate_limit.permitido(f"registro:{_ip(request)}", maximo=60, ventana=3600):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, DEMASIADOS_INTENTOS)
    email = body.email.lower()
    if db.scalar(select(Usuario.id).where(func.lower(Usuario.email) == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "El email ya está registrado")
    if db.scalar(select(Usuario.id).where(Usuario.rut == body.rut)):
        raise HTTPException(status.HTTP_409_CONFLICT, "El RUT ya está registrado")
    user = Usuario(
        nombre=body.nombre,
        apellido=body.apellido,
        email=email,
        rut=body.rut,
        fecha_nacimiento=body.fecha_nacimiento,
        password_hash=hash_password(body.password),
        rol="user",
        hora_voluntariado=0,
        certificado_voluntariado=[],
        certificado_personales=[],
        habilidades=[],
        created_at=datetime.now(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _token_response(db, user)


@router.post("/login")
def login(body: LoginBody, request: Request, db: DbSession) -> dict[str, Any]:
    correo = body.email.lower()
    if not rate_limit.permitido(f"login:{correo}:ip:{_ip(request)}", maximo=8) or not rate_limit.permitido(
        f"login:{correo}:total", maximo=20, ventana=3600
    ):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, DEMASIADOS_INTENTOS)
    user = db.scalar(select(Usuario).where(func.lower(Usuario.email) == correo))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email o contraseña incorrectos")
    rate_limit.limpiar_login(correo)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
        db.commit()
    return _token_response(db, user)


@router.get("/me")
def me(user: CurrentUser, db: DbSession) -> dict[str, Any]:
    return session_payload(db, user)


@router.put("/password")
def change_password(body: ChangePasswordBody, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    if not verify_password(body.password_actual, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La contraseña actual no es correcta")
    user.password_hash = hash_password(body.password_nueva)
    user.password_changed_at = datetime.now()
    db.commit()
    # Token nuevo para no cerrar la sesión actual: los demás JWT quedan revocados por la marca.
    return {
        "message": "Contraseña actualizada",
        "access_token": create_access_token(user_id=user.id, email=user.email or "", role=normalize_role(user.rol)),
        "token_type": "bearer",
    }


MENSAJE_RECUPERAR = "Si el correo está registrado, te enviamos un enlace para restablecer tu contraseña"


@router.post("/recuperar")
def recuperar(body: RecuperarBody, request: Request, db: DbSession) -> dict[str, str]:
    """Genera un enlace de restablecimiento de un solo uso (30 min). Misma respuesta
    exista o no el correo, para no revelar qué cuentas existen."""
    _limitar(request, body.email)
    user = db.scalar(select(Usuario).where(func.lower(Usuario.email) == body.email.lower()))
    if user and user.email:
        token = secrets.token_urlsafe(32)
        db.add(TokenRestablecimiento(
            usuario_id=user.id,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expira_en=datetime.now() + timedelta(minutes=30),
        ))
        db.commit()
        enlace = f"{_frontend_url()}/restablecer?token={token}"
        mailer.send_email(
            user.email,
            "Restablece tu contraseña",
            "Restablece tu contraseña",
            f"<p>Hola <strong>{escape((user.nombre or '') or 'voluntario/a')}</strong>,</p>"
            f"<p>Recibimos una solicitud para restablecer la contraseña de tu cuenta. "
            f"El enlace es de un solo uso y vence en 30 minutos:</p>"
            f'<p><a href="{escape(enlace)}">{escape(enlace)}</a></p>'
            f"<p>Si no fuiste tú, puedes ignorar este correo: tu contraseña no cambia.</p>",
        )
    return {"message": MENSAJE_RECUPERAR}


@router.post("/restablecer")
def restablecer(body: RestablecerBody, request: Request, db: DbSession) -> dict[str, Any]:
    _limitar(request, body.token[:40])
    fila = db.scalar(
        select(TokenRestablecimiento).where(TokenRestablecimiento.token_hash == hashlib.sha256(body.token.encode()).hexdigest())
    )
    if not fila or fila.usado_en is not None or fila.expira_en < datetime.now():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El enlace no es válido o ya venció. Pide uno nuevo.")
    user = db.get(Usuario, fila.usuario_id)
    if not user:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El enlace no es válido o ya venció. Pide uno nuevo.")
    fila.usado_en = datetime.now()
    user.password_hash = hash_password(body.password_nueva)
    user.password_changed_at = datetime.now()
    db.commit()
    return {"message": "Contraseña actualizada. Ya puedes iniciar sesión con la nueva."}
