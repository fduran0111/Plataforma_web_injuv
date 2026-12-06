"""Registro, inicio de sesión y perfil de la sesión actual (JWT)."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from fastapi import Request, APIRouter, HTTPException, status
from sqlalchemy import func, select

from injuv.api.deps import CurrentUser, DbSession, organizacion_de_usuario
from injuv.db.models import Organizacion, Usuario
from injuv.schemas.auth import ChangePasswordBody, LoginBody, RegisterBody
from injuv.security.jwt_tokens import create_access_token
from injuv.security.passwords import hash_password, needs_rehash, verify_password
from injuv.security.rbac import normalize_role
from injuv.services import serializers

router = APIRouter(prefix="/auth", tags=["Auth"])


def session_payload(db: DbSession, user: Usuario) -> dict[str, Any]:
    org, rol_org = organizacion_de_usuario(db, user)
    data = serializers.usuario(user)
    data["organizacion"] = {"id": org.id, "nombre": org.nombre, "rol": rol_org} if org else None
    return data


def _token_response(db: DbSession, user: Usuario) -> dict[str, Any]:
    token = create_access_token(user_id=user.id, email=user.email or "", role=normalize_role(user.rol))
    return {"access_token": token, "token_type": "bearer", "user": session_payload(db, user)}


# M9: límite de intentos en memoria por IP+correo (proceso único; Render corre un worker)
_intentos: dict[tuple[str, str], list[float]] = {}


def _ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _limite(request: Request, clave: str, maximo: int, ventana: int) -> list[float]:
    key = (_ip(request), clave)
    ahora = time.time()
    lista = [x for x in _intentos.get(key, []) if ahora - x < ventana]
    _intentos[key] = lista
    if len(lista) >= maximo:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Demasiados intentos. Espera unos minutos y vuelve a intentarlo.",
        )
    return lista


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterBody, db: DbSession, request: Request) -> dict[str, Any]:
    intentos = _limite(request, "registro", 5, 3600)
    intentos.append(time.time())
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
def login(body: LoginBody, db: DbSession, request: Request) -> dict[str, Any]:
    intentos = _limite(request, body.email.lower(), 8, 600)
    user = db.scalar(select(Usuario).where(func.lower(Usuario.email) == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        intentos.append(time.time())
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email o contraseña incorrectos")
    intentos.clear()  # un ingreso correcto limpia los fallos de ese correo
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
    user.password_changed_at = datetime.now()  # invalida sesiones anteriores al cambio
    db.commit()
    db.refresh(user)
    return _token_response(db, user)  # esta sesión sigue viva con un token nuevo
