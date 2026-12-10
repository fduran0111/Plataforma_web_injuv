"""Lote 2: token fresco al cambiar contraseña, admin INJUV sin gestión de
voluntariados, límite de intentos y certificados emitidos por tutores.
BD SQLite en memoria, mismo patrón que test_lote1."""
import time
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import auth_routes, oportunidades_routes, postulaciones_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Asistencia, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.security.passwords import hash_password
from injuv.services import files, rate_limit


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


SECRETO = "solo-en-memoria-para-pruebas-locales"
VIEJA = "vieja12345"


class Lote2Test(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        hoy = date.today()
        # 1: dueña; 2: tutor (encargado); 3: integrante no tutor; 4: voluntaria; 9: admin INJUV.
        self.db.add_all([
            Usuario(id=1, rol="organizacion", nombre="Dueña", email="d@o.cl", password_hash=hash_password(VIEJA),
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=2, rol="organizacion", nombre="Tutor", email="t@o.cl", organizacion_afiliada=1,
                    organizacion_rol="miembro", certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=3, rol="organizacion", nombre="Miembro", email="m@o.cl", organizacion_afiliada=1,
                    organizacion_rol="miembro", certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=4, rol="user", nombre="Vol", email="v@v.cl", password_hash=hash_password(VIEJA),
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=9, rol="admin", nombre="Admin", email="a@injuv.cl", password_hash=hash_password(VIEJA),
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
        ])
        self.db.add(Organizacion(
            id=1, nombre="Org", id_usuario_org=1, email_contacto="org@o.cl", descripcion="Descripción",
            telefono_contacto="123", redes_sociales=["@org"], documentos_legales=[], certificacion=[],
        ))
        self.db.add(Oportunidad(
            id=1, organizacion_id=1, titulo="Terminada", descripcion="Actividad",
            estado="cerrada", encargados_ids=[2], ubicaciones=[], preguntas=[],
            horas_voluntariado=40,
            fecha_inicio_voluntariado=hoy - timedelta(days=10),
            fecha_fin_voluntariado=hoy - timedelta(days=1),
        ))
        self.db.add(Postulacion(
            id=1, usuario_id=4, oportunidad_id=1, estado="Seleccionado", estado_confirmacion="Confirmado",
            horas_voluntariado=40,
        ))
        self.db.commit()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(files, "STORAGE_DIR", self.tmp))
        self.enterContext(patch.object(files, "r2_activo", return_value=False))
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": SECRETO}))
        rate_limit.reset()
        self.addCleanup(rate_limit.reset)
        self.auth = {i: {"Authorization": "Bearer " + create_access_token(user_id=i, email="", role="user")}
                     for i in (1, 2, 3, 4, 9)}
        app = FastAPI()
        for r in (auth_routes, oportunidades_routes, postulaciones_routes):
            app.include_router(r.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def _login(self, email, password):
        return self.client.post("/auth/login", json={"email": email, "password": password})

    # 1) Cambiar contraseña devuelve token nuevo; la sesión actual sigue, las viejas no.
    def test_password_devuelve_token_nuevo(self):
        viejo = jwt.encode(
            {"sub": "4", "email": "v@v.cl", "role": "user",
             "iat": int(time.time()) - 120, "exp": int(time.time()) + 3600},
            SECRETO, algorithm="HS256",
        )
        r = self.client.put(
            "/auth/password",
            json={"password_actual": VIEJA, "password_nueva": "nueva12345"},
            headers={"Authorization": f"Bearer {viejo}"},
        )
        assert r.status_code == 200, r.text
        nuevo = r.json()["access_token"]
        assert nuevo
        # El token viejo (emitido antes del cambio) queda invalidado…
        r2 = self.client.get("/auth/me", headers={"Authorization": f"Bearer {viejo}"})
        assert r2.status_code == 401
        # …y el nuevo funciona.
        r3 = self.client.get("/auth/me", headers={"Authorization": f"Bearer {nuevo}"})
        assert r3.status_code == 200, r3.text
        # Login con la contraseña nueva.
        assert self._login("v@v.cl", "nueva12345").status_code == 200
        assert self._login("v@v.cl", VIEJA).status_code == 401

    # 2) El admin INJUV no gestiona asistencias ni correo masivo.
    def test_admin_no_gestiona_asistencias_ni_correo(self):
        r = self.client.put(
            "/oportunidades/1/asistencias",
            json={"fecha": date.today().isoformat(), "registros": []},
            headers=self.auth[9],
        )
        assert r.status_code == 403
        r = self.client.post(
            "/oportunidades/1/correo-masivo",
            json={"asunto": "Hola", "mensaje": "Texto", "filtro_estado": "todos"},
            headers=self.auth[9],
        )
        assert r.status_code == 403
        # La dueña sí puede guardar la lista (aunque hoy esté fuera del período terminado,
        # así que se verifica con una fecha dentro del período).
        op = self.db.get(Oportunidad, 1)
        r = self.client.put(
            "/oportunidades/1/asistencias",
            json={"fecha": op.fecha_inicio_voluntariado.isoformat(), "registros": [{"postulacion_id": 1, "presente": True}]},
            headers=self.auth[1],
        )
        assert r.status_code == 200, r.text

    def test_limite_login_y_limpieza(self):
        with patch.object(rate_limit, "monotonic", return_value=100) as reloj:
            for _ in range(3):
                assert self._login("V@v.cl", "mala").status_code == 401
            assert self._login("v@v.cl", VIEJA).status_code == 200
            for _ in range(8):
                assert self._login("V@v.cl", "mala").status_code == 401
            assert self._login("v@v.cl", VIEJA).status_code == 429
            reloj.return_value += 600
            assert self._login("v@v.cl", VIEJA).status_code == 200

    def test_limite_registro_por_ip_en_una_hora(self):
        body = {"nombre": "Nuevo", "apellido": "Cuenta", "email": "n@n.cl", "rut": "18.834.321-K",
                "fecha_nacimiento": "2000-01-01", "password": "nueva12345"}
        def registro(ip):
            return self.client.post("/auth/register", json=body, headers={"X-Forwarded-For": f"{ip}, proxy"}).status_code

        with patch.object(rate_limit, "monotonic", return_value=100) as reloj:
            assert registro("192.0.2.1") == 201
            for _ in range(4):
                assert registro("192.0.2.1") == 409
            reloj.return_value += 3599
            assert registro("192.0.2.1") == 429
            assert registro("192.0.2.2") == 409
            reloj.return_value += 1
            assert registro("192.0.2.1") == 409

    # 4) El tutor emite certificados; el integrante no tutor no.
    def test_tutor_genera_certificado(self):
        r = self.client.post("/postulaciones/1/certificado/generar", headers=self.auth[2])
        assert r.status_code == 200, r.text
        assert r.json()["tiene_certificado"] is True

    def test_integrante_no_tutor_no_genera(self):
        r = self.client.post("/postulaciones/1/certificado/generar", headers=self.auth[3])
        assert r.status_code == 403

    def test_admin_no_genera_ni_borra(self):
        assert self.client.post("/postulaciones/1/certificado/generar", headers=self.auth[9]).status_code == 403
        assert self.client.delete("/postulaciones/1/certificado", headers=self.auth[9]).status_code == 403

    def test_tutor_cambia_estado_y_elimina_certificado(self):
        r = self.client.patch("/postulaciones/1/estado", json={"estado": "En lista de espera"}, headers=self.auth[2])
        assert r.status_code == 200, r.text
        self.client.post("/postulaciones/1/certificado/generar", headers=self.auth[2])
        r = self.client.delete("/postulaciones/1/certificado", headers=self.auth[2])
        assert r.status_code == 200, r.text
        assert r.json()["tiene_certificado"] is False
        # El integrante que no es tutor sigue sin poder.
        assert self.client.patch("/postulaciones/1/estado", json={"estado": "Seleccionado"}, headers=self.auth[3]).status_code == 403

    # 5) días asistidos / días con lista en la respuesta de postulantes.
    def test_dias_asistidos_en_postulantes(self):
        op = self.db.get(Oportunidad, 1)
        self.db.add_all([
            Asistencia(postulacion_id=1, fecha=op.fecha_inicio_voluntariado, presente=True),
            Asistencia(postulacion_id=1, fecha=op.fecha_fin_voluntariado, presente=False),
        ])
        self.db.commit()
        r = self.client.get("/oportunidades/1/postulaciones", headers=self.auth[2])
        assert r.status_code == 200, r.text
        p = r.json()[0]
        assert p["dias_asistidos"] == 1
        assert p["dias_con_lista"] == 2
