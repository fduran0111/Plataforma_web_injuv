"""
Script opcional para comprobar conectividad a PostgreSQL.
Ejecutar con DATABASE_URI definida, ej.:
  DATABASE_URI=postgresql://usuario:clave@localhost/INJUV python conexion_pgadmin.py
"""
import os
from urllib.parse import urlparse

import psycopg2

uri = os.environ.get("DATABASE_URI")
if not uri:
    raise SystemExit("Define DATABASE_URI con la cadena de conexión PostgreSQL.")

_p = urlparse(uri)
connection = None
try:
    connection = psycopg2.connect(
        host=_p.hostname or "localhost",
        port=_p.port or 5432,
        user=_p.username or "postgres",
        password=_p.password or "",
        database=_p.path.lstrip("/") or "INJUV",
    )
    print("Conexión exitosa")
    connection.cursor().execute("SELECT 1")
except Exception as ex:
    print(ex)
finally:
    if connection is not None:
        connection.close()
        print("Conexión cerrada")
