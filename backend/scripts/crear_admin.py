"""
Script para crear un usuario admin en la base de datos.

Requiere variables de entorno (nunca credenciales fijas en el código):
  DATABASE_URI   -> cadena de conexión PostgreSQL
  ADMIN_EMAIL    -> correo del admin (opcional, por defecto admin@injuv.cl)
  ADMIN_PASSWORD -> contraseña del admin (OBLIGATORIA)
"""
import os

from werkzeug.security import generate_password_hash
import psycopg2
import sys

DATABASE_URI = os.environ.get('DATABASE_URI')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD')

if not DATABASE_URI:
    sys.exit('Define DATABASE_URI con la cadena de conexión PostgreSQL.')
if not ADMIN_PASSWORD or len(ADMIN_PASSWORD) < 8:
    sys.exit('Define ADMIN_PASSWORD con una contraseña de al menos 8 caracteres.')

# Parsear la URI para psycopg2
from urllib.parse import urlparse
_parsed = urlparse(DATABASE_URI)
DB_CONFIG = {
    'host': _parsed.hostname or 'localhost',
    'port': _parsed.port or 5432,
    'database': _parsed.path.lstrip('/'),
    'user': _parsed.username or 'postgres',
    'password': _parsed.password or '',
}

def crear_admin():
    """Crea un usuario admin si no existe"""
    try:
        # Conexión a la base de datos
        conn = psycopg2.connect(**DB_CONFIG)
        cursor = conn.cursor()

        # Datos del admin
        email = os.environ.get('ADMIN_EMAIL', 'admin@injuv.cl')
        password = ADMIN_PASSWORD
        nombre = 'Admin'
        apellido = 'Sistema'
        rol = 'admin'

        # Verificar si el usuario ya existe
        cursor.execute("SELECT id FROM usuarios WHERE email = %s", (email,))
        existe = cursor.fetchone()

        if existe:
            print(f"El usuario {email} ya existe. Actualizando contraseña...")

            # Generar hash de la contraseña
            password_hash = generate_password_hash(password)

            # Actualizar contraseña y rol
            cursor.execute("""
                UPDATE usuarios
                SET password_hash = %s, rol = %s
                WHERE email = %s
            """, (password_hash, rol, email))

            print(f"Usuario {email} actualizado exitosamente.")
        else:
            print(f"Creando nuevo usuario admin...")

            # Generar hash de la contraseña
            password_hash = generate_password_hash(password)

            # Insertar nuevo usuario
            cursor.execute("""
                INSERT INTO usuarios (nombre, apellido, email, password_hash, rol, created_at)
                VALUES (%s, %s, %s, %s, %s, NOW())
            """, (nombre, apellido, email, password_hash, rol))

            print(f"Usuario admin creado exitosamente.")

        conn.commit()
        cursor.close()
        conn.close()

        print(f"\n=== CREDENCIALES DE ADMIN ===")
        print(f"Email: {email}")
        print(f"Contraseña: {password}")
        print(f"============================\n")

    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    crear_admin()
