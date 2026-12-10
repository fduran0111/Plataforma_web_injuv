"""Lote 4: recuperar/restablecer contraseña, revocación de sesiones al cambiarla,
límite de intentos, certificado solo al correo del voluntario y cambio de correo
con contraseña. BD SQLite en memoria."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import auth_routes, oportunidades_routes, organizaciones_routes, postulaciones_routes, usuarios_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Oportunidad, Organizacion, Postulacion, TokenRestablecimiento, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.security.passwords import hash_password
from injuv.services import files, mailer, rate_limit


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class Lote4Test(TestCase):
    def setUp(self):
        rate_limit.reset()
        self.addCleanup(rate_limit.reset)
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add_all([
            Usuario(id=1, rol="organizacion", nombre="Dueña", email="d@o.cl", password_hash=hash_password("clave1234"),
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=2, rol="user", nombre="Vol", email="v@v.cl", password_hash=hash_password("clave1234"),
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
        ])
        self.db.add(Organizacion(
            id=1, nombre="Org", id_usuario_org=1, email_contacto="org@o.cl", descripcion="Descripción",
            telefono_contacto="123", redes_sociales=["@org"], documentos_legales=[], certificacion=[],
        ))
        self.db.add(Oportunidad(id=1, organizacion_id=1, titulo="Voluntariado", descripcion="Actividad",
                                estado="activa", encargados_ids=[], ubicaciones=[], preguntas=[]))
        self.db.commit()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(files, "STORAGE_DIR", self.tmp))
        self.enterContext(patch.object(files, "r2_activo", return_value=False))
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {i: {"Authorization": "Bearer " + create_access_token(user_id=i, email="", role="user")}
                     for i in (1, 2)}
        app = FastAPI()
        for r in (auth_routes, usuarios_routes, oportunidades_routes, organizaciones_routes, postulaciones_routes):
            app.include_router(r.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    # ---------- A3: recuperar / restablecer ----------

    def test_recuperar_misma_respuesta_y_token_hasheado(self):
        envios = []
        with patch.object(mailer, "send_email", side_effect=lambda to, *a, **k: envios.append(to) or True):
            r1 = self.client.post("/auth/recuperar", json={"email": "v@v.cl"})
            r2 = self.client.post("/auth/recuperar", json={"email": "nadie@x.cl"})
        for r in (r1, r2):
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["message"], auth_routes.MENSAJE_RECUPERAR)
        self.assertEqual(envios, ["v@v.cl"])
        fila = self.db.scalar(select(TokenRestablecimiento))
        self.assertIsNotNone(fila)
        self.assertEqual(len(fila.token_hash), 64)  # sha256, nunca el token en claro
        self.assertIsNone(fila.usado_en)

    def _token_de_recuperar(self) -> str:
        capturado = {}
        def fake(to, subject, titulo, cuerpo, **kw):
            capturado["link"] = cuerpo.split('href="')[1].split('"')[0]
            return True
        with patch.object(mailer, "send_email", side_effect=fake):
            self.client.post("/auth/recuperar", json={"email": "v@v.cl"})
        return capturado["link"].split("token=")[1]

    def test_restablecer_token_valido_y_de_un_solo_uso(self):
        token = self._token_de_recuperar()
        r = self.client.post("/auth/restablecer", json={"token": token, "password_nueva": "nueva1234"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.db.get(Usuario, 2).password_changed_at)
        # Reutilizar → 400; y ya se puede iniciar sesión con la nueva.
        r = self.client.post("/auth/restablecer", json={"token": token, "password_nueva": "nueva1234"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/auth/login", json={"email": "v@v.cl", "password": "nueva1234"})
        self.assertEqual(r.status_code, 200)

    def test_restablecer_invalido_y_vencido(self):
        r = self.client.post("/auth/restablecer", json={"token": "inventado", "password_nueva": "nueva1234"})
        self.assertEqual(r.status_code, 400)
        token = self._token_de_recuperar()
        fila = self.db.scalar(select(TokenRestablecimiento))
        fila.expira_en = datetime.now() - timedelta(minutes=1)
        self.db.commit()
        r = self.client.post("/auth/restablecer", json={"token": token, "password_nueva": "nueva1234"})
        self.assertEqual(r.status_code, 400)

    # ---------- M10: sesiones al cambiar contraseña ----------

    def test_cambiar_password_revoca_el_token_anterior(self):
        # `iat` tiene resolución de segundos: el token "viejo" se emite una hora atrás
        # para que la comparación sea determinista.
        viejo = {"Authorization": "Bearer " + create_access_token(
            user_id=2, email="", role="user", iat=datetime.now(timezone.utc) - timedelta(hours=1),
        )}
        r = self.client.put("/auth/password", json={"password_actual": "clave1234", "password_nueva": "nueva1234"}, headers=viejo)
        self.assertEqual(r.status_code, 200)
        nuevo = r.json()["access_token"]
        # El token viejo queda revocado; el nuevo sigue sirviendo.
        self.assertEqual(self.client.get("/auth/me", headers=viejo).status_code, 401)
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": f"Bearer {nuevo}"}).status_code, 200)

    def test_token_jwt_anterior_a_password_changed_at_da_401(self):
        u = self.db.get(Usuario, 2)
        u.password_changed_at = datetime.now() + timedelta(hours=1)
        self.db.commit()
        self.assertEqual(self.client.get("/auth/me", headers=self.auth[2]).status_code, 401)
        u.password_changed_at = datetime.now() - timedelta(hours=1)
        self.db.commit()
        self.assertEqual(self.client.get("/auth/me", headers=self.auth[2]).status_code, 200)

    # ---------- M9: límite de intentos ----------

    def test_recuperacion_conserva_su_limite_de_cinco_intentos(self):
        for _ in range(5):
            r = self.client.post("/auth/recuperar", json={"email": "inexistente@example.org"})
            self.assertEqual(r.status_code, 200)
        r = self.client.post("/auth/recuperar", json={"email": "inexistente@example.org"})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["detail"], "Demasiados intentos. Espera unos minutos e inténtalo de nuevo")

    # ---------- M13: certificado solo al correo del voluntario ----------

    def test_enviar_certificado_ignora_otro_destinatario(self):
        p = Postulacion(usuario_id=2, oportunidad_id=1, estado="Seleccionado", estado_confirmacion="Confirmado",
                        tiene_certificado=True, ruta_certificado_pdf="x.pdf")
        self.db.add(p)
        self.db.commit()
        envios = []
        with patch.object(mailer, "is_configured", return_value=True), \
             patch.object(files, "leer_bytes", return_value=b"pdf"), \
             patch.object(mailer, "send_email", side_effect=lambda to, *a, **k: envios.append(to) or True):
            r = self.client.post(f"/postulaciones/{p.id}/enviar-certificado", json={"email": "otro@x.cl"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(envios, ["v@v.cl"])

    # ---------- Solicitud de organización: aviso al INJUV y correo de confirmación ----------

    def test_crear_solicitud_avisa_al_injuv_y_confirma_por_correo(self):
        self.db.add(Usuario(id=3, rol="admin", nombre="Admin", email="a@injuv.cl",
                            certificado_voluntariado=[], certificado_personales=[], habilidades=[]))
        self.db.commit()
        envios = []
        cuerpo = {"nombre": "Fundación Nueva", "rut": "65.555.555-5", "fecha_creacion": "2020-01-15",
                  "region": "Metropolitana", "ciudad": "Santiago", "comuna": "Providencia",
                  "descripcion": "Trabajamos con jóvenes de la comuna en actividades comunitarias.",
                  "redes_sociales": []}
        with patch.object(mailer, "notify_solicitud_recibida", side_effect=lambda email, *a, **k: envios.append(email) or True):
            r = self.client.post("/organizaciones/solicitudes", json=cuerpo, headers=self.auth[2])
        self.assertEqual(r.status_code, 201)
        self.assertEqual(envios, ["v@v.cl"])
        from injuv.db.models import Notificacion
        avisos = self.db.scalars(select(Notificacion).where(Notificacion.tipo == "solicitud_organizacion")).all()
        self.assertEqual({n.usuario_id for n in avisos}, {3})  # solo administradores del INJUV
        self.assertIn("Fundación Nueva", avisos[0].texto)

    # ---------- Cambio de correo exige contraseña ----------

    def test_cambio_de_correo_pide_password_actual(self):
        base = {"nombre": "Vol", "apellido": "Dos", "telefono": None, "region": None, "ciudad": None,
                "comuna": None, "sexo": None, "fecha_nacimiento": None, "acerca_de": None, "habilidades": []}
        r = self.client.put("/usuarios/me", json={**base, "email": "otro@v.cl"}, headers=self.auth[2])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["detail"], "Debes ingresar tu contraseña actual para cambiar el correo")
        r = self.client.put("/usuarios/me", json={**base, "email": "otro@v.cl", "password_actual": "mala"}, headers=self.auth[2])
        self.assertEqual(r.status_code, 400)
        r = self.client.put("/usuarios/me", json={**base, "email": "otro@v.cl", "password_actual": "clave1234"}, headers=self.auth[2])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.get(Usuario, 2).email, "otro@v.cl")
        # Sin cambio de correo no se exige contraseña.
        r = self.client.put("/usuarios/me", json={**base, "email": "otro@v.cl"}, headers=self.auth[2])
        self.assertEqual(r.status_code, 200)
        # Tampoco si solo cambian mayúsculas o espacios (mismo correo normalizado).
        r = self.client.put("/usuarios/me", json={**base, "email": "  OTRO@V.CL  "}, headers=self.auth[2])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.get(Usuario, 2).email, "otro@v.cl")

    # ---------- M11: sitio_web de la organización ----------

    def test_sitio_web_se_normaliza_o_rechaza(self):
        base = {"nombre": "Org"}
        # _detalle usa @> de Postgres; se parcha como en test_lote1.
        with patch.object(organizaciones_routes, "_detalle", return_value={}):
            # Vacío o null se acepta.
            for vacio in (None, ""):
                r = self.client.put("/organizaciones/mia", json={**base, "sitio_web": vacio}, headers=self.auth[1])
                self.assertEqual(r.status_code, 200)
            # Sin esquema se normaliza anteponiendo https://.
            r = self.client.put("/organizaciones/mia", json={**base, "sitio_web": "www.org.cl"}, headers=self.auth[1])
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.db.get(Organizacion, 1).sitio_web, "https://www.org.cl")
            r = self.client.put("/organizaciones/mia", json={**base, "sitio_web": "http://org.cl"}, headers=self.auth[1])
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.db.get(Organizacion, 1).sitio_web, "http://org.cl")
            # Esquemas no-http(s) se rechazan.
            for mala in ("javascript:alert(1)", "data:text/html,x", "ftp://x.cl"):
                r = self.client.put("/organizaciones/mia", json={**base, "sitio_web": mala}, headers=self.auth[1])
                self.assertEqual(r.status_code, 422, mala)
