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


def permitido(clave: str) -> bool:
    """Registra un intento y responde si sigue dentro del límite (5 por 10 min por clave)."""
    ahora = monotonic()
    with _lock:
        q = _intentos[clave]
        while q and ahora - q[0] > VENTANA_SEGUNDOS:
            q.popleft()
        if len(q) >= MAX_INTENTOS:
            return False
        q.append(ahora)
        # Limpieza ocasional para que el dict no crezca sin tope.
        if len(_intentos) > 10_000:
            for k in [k for k, v in _intentos.items() if not v]:
                del _intentos[k]
        return True


def reset() -> None:
    """Vacía el contador (solo para tests)."""
    with _lock:
        _intentos.clear()
