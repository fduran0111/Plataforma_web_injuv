"""Límite de intentos en memoria para endpoints sensibles (login, recuperar y
restablecer contraseña). Es por instancia del proceso: si el backend corre en
varias réplicas, cada una lleva su propio contador (en Render hay una sola).
Sin dependencias nuevas a propósito."""
from __future__ import annotations

from collections import defaultdict, deque
from threading import Lock
from time import monotonic

MAX_INTENTOS = 5
VENTANA_SEGUNDOS = 600  # 10 minutos

_intentos: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def permitido(clave: str, maximo: int = MAX_INTENTOS, ventana: int = VENTANA_SEGUNDOS) -> bool:
    """Reserva un intento en la ventana móvil de esta clave."""
    ahora = monotonic()
    with _lock:
        q = _intentos[clave]
        while q and ahora - q[0] >= ventana:
            q.popleft()
        if len(q) >= maximo:
            return False
        q.append(ahora)
        # Limpieza ocasional para que el dict no crezca sin tope.
        if len(_intentos) > 10_000:
            for k in [k for k, v in _intentos.items() if not v or ahora - v[-1] >= 3600]:
                del _intentos[k]
        return True


def limpiar_login(correo: str) -> None:
    """Un acceso correcto limpia los fallos del correo, sin afectar a otras cuentas."""
    prefijo = f"login:{correo}:"
    with _lock:
        for clave in [k for k in _intentos if k.startswith(prefijo)]:
            del _intentos[clave]


def reset() -> None:
    """Vacía el contador (solo para tests)."""
    with _lock:
        _intentos.clear()
