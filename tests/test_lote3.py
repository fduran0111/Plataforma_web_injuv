"""Lote 3: cuentas de organización no actúan como voluntarias, afiliación con
postulaciones activas, integrante en solo lectura y privacidad del admin INJUV.
BD SQLite en memoria."""
from datetime import date, timedelta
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

from injuv.api import foros_routes, oportunidades_routes, organizaciones_routes, postulaciones_routes, usuarios_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Notificacion, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.services import files


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


DETALLE_ORG = "Las cuentas de organización no pueden postular a voluntariados"


class Lote3Test(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        hoy = date.today()
        # 1: dueña; 2: integrante encargado (tutor); 3-5: voluntarios; 6: integrante sin tutoría; 7: admin INJUV.
        self.db.add_all([
            Usuario(id=1, rol="organizacion", nombre="Dueña", email="d@o.cl",
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=2, rol="organizacion", nombre="Tutor", email="t@o.cl", organizacion_afiliada=1,
                    organizacion_rol="miembro", certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            *[Usuario(id=i, rol="user", nombre=f"Vol{i}", email=f"v{i}@v.cl",
                      certificado_voluntariado=[], certificado_personales=[], habilidades=[])
              for i in (3, 4, 5)],
            Usuario(id=6, rol="organizacion", nombre="Miembro", email="m@o.cl", organizacion_afiliada=1,
                    organizacion_rol="miembro", certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=7, rol="admin", nombre="Admin", email="a@injuv.cl",
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
        ])
        self.db.add(Organizacion(
            id=1, nombre="Org", id_usuario_org=1, email_contacto="org@o.cl", descripcion="Descripción",
            telefono_contacto="123", redes_sociales=["@org"], documentos_legales=[], certificacion=[],
        ))
        self.db.add_all([
            Oportunidad(id=1, organizacion_id=1, titulo="Con cupo", descripcion="Actividad",
                        estado="activa", cupo_maximo=1, encargados_ids=[2], ubicaciones=[], preguntas=[]),
            Oportunidad(id=2, organizacion_id=1, titulo="Abierta", descripcion="Actividad",
                        estado="activa", encargados_ids=[2], ubicaciones=[], preguntas=[]),
            Oportunidad(id=3, organizacion_id=1, titulo="Terminada", descripcion="Actividad",
                        estado="cerrada", encargados_ids=[2], ubicaciones=[], preguntas=[],
                        horas_voluntariado=40,
                        fecha_inicio_voluntariado=hoy - timedelta(days=10),
                        fecha_fin_voluntariado=hoy - timedelta(days=1)),
        ])
        self.db.commit()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(files, "STORAGE_DIR", self.tmp))
        self.enterContext(patch.object(files, "r2_activo", return_value=False))
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {i: {"Authorization": "Bearer " + create_access_token(user_id=i, email="", role="user")}
                     for i in range(1, 8)}
        app = FastAPI()
        for r in (organizaciones_routes, oportunidades_routes, foros_routes, postulaciones_routes, usuarios_routes):
            app.include_router(r.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def _postulacion(self, usuario: int, oportunidad: int, estado: str, confirmacion: str | None = None, **kw) -> Postulacion:
        p = Postulacion(usuario_id=usuario, oportunidad_id=oportunidad, estado=estado,
                        estado_confirmacion=confirmacion, **kw)
        self.db.add(p)
        self.db.commit()
        return p

    # ---------- es_voluntario ----------

    def test_cuenta_organizacion_no_puede_postular(self):
        for uid in (1, 2, 6):  # dueña, tutor afiliado e integrante sin tutoría
            r = self.client.post("/oportunidades/2/postular", json={}, headers=self.auth[uid])
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()["detail"], DETALLE_ORG)

    def test_afiliado_no_puede_declinar_confirmar_ni_evaluar(self):
        # Historial de cuando era voluntaria: la cuenta afiliada no puede seguir actuando sobre él.
        p = self._postulacion(2, 3, "Seleccionado", "Confirmado")
        for url, body in (
            (f"/postulaciones/{p.id}/declinar", None),
            (f"/postulaciones/{p.id}/confirmacion", {"estado_confirmacion": "No confirmado"}),
            (f"/postulaciones/{p.id}/resena-usuario", {"resena": "Buena experiencia", "calificacion": 5, "es_publica": True}),
        ):
            r = self.client.put(url, json=body or {}, headers=self.auth[2])
            self.assertEqual(r.status_code, 403, url)
            self.assertEqual(r.json()["detail"], DETALLE_ORG)

    def test_historial_legible_para_cuenta_organizacion(self):
        self._postulacion(2, 3, "Seleccionado", "Confirmado", tiene_certificado=True)
        r = self.client.get("/usuarios/me/postulaciones", headers=self.auth[2])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()), 1)

    # ---------- C1: afiliar miembro ----------

    def test_afiliar_con_postulacion_activa_da_409(self):
        self._postulacion(4, 2, "Pendiente de revisión")
        r = self.client.post("/organizaciones/mia/miembros", json={"email": "v4@v.cl"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(
            r.json()["detail"],
            "Esta persona tiene postulaciones activas como voluntaria y no puede unirse al equipo hasta que terminen",
        )

    def test_afiliar_seleccionado_en_voluntariado_terminado_funciona(self):
        self._postulacion(4, 3, "Seleccionado", "Confirmado")
        r = self.client.post("/organizaciones/mia/miembros", json={"email": "v4@v.cl"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 201)
        u = self.db.get(Usuario, 4)
        self.assertEqual(u.organizacion_afiliada, 1)
        self.assertEqual(u.organizacion_rol, "miembro")
        self.assertEqual(u.rol, "organizacion")
        n = self.db.scalar(select(Notificacion).where(Notificacion.usuario_id == 4, Notificacion.tipo == "miembro_agregado"))
        self.assertIsNotNone(n)

    def test_afiliar_sin_postulaciones_funciona(self):
        r = self.client.post("/organizaciones/mia/miembros", json={"email": "v5@v.cl"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 201)
        self.assertIsNotNone(
            self.db.scalar(select(Notificacion).where(Notificacion.usuario_id == 5, Notificacion.tipo == "miembro_agregado")))

    # ---------- A9: integrante en solo lectura ----------

    def test_integrante_no_tutor_ve_pero_no_gestiona(self):
        p = self._postulacion(3, 2, "Pendiente de revisión")
        # Lectura del voluntariado y sus postulantes.
        r = self.client.get("/oportunidades/2/postulaciones", headers=self.auth[6])
        self.assertEqual(r.status_code, 200)
        # Cambiar estado requiere administradora de la organización.
        r = self.client.patch(f"/postulaciones/{p.id}/estado", json={"estado": "Seleccionado"}, headers=self.auth[6])
        self.assertEqual(r.status_code, 403)

    def test_mias_devuelve_todas_con_puede_gestionar(self):
        # `listar` cuenta postulantes con @> de Postgres, que SQLite no entiende:
        # se simula su salida para probar solo el campo puede_gestionar.
        base = [{"id": i, "encargados_ids": [2]} for i in (1, 2, 3)]
        fake = lambda *a, **k: [dict(x) for x in base]  # noqa: E731
        with patch.object(oportunidades_routes, "listar", side_effect=fake):
            r = self.client.get("/oportunidades/mias", headers=self.auth[6])
        self.assertEqual(r.status_code, 200)
        lista = {op["id"]: op for op in r.json()}
        self.assertEqual(set(lista), {1, 2, 3})
        self.assertFalse(any(op["puede_gestionar"] for op in lista.values()))
        # La tutora gestiona donde es encargada y la dueña, todas (mismo listado completo).
        with patch.object(oportunidades_routes, "listar", side_effect=fake):
            por_tutor = {op["id"]: op["puede_gestionar"] for op in self.client.get("/oportunidades/mias", headers=self.auth[2]).json()}
            por_duena = {op["id"]: op["puede_gestionar"] for op in self.client.get("/oportunidades/mias", headers=self.auth[1]).json()}
        self.assertEqual(por_tutor, {1: True, 2: True, 3: True})
        self.assertEqual(por_duena, {1: True, 2: True, 3: True})

    # ---------- A10: privacidad del admin INJUV ----------

    def test_admin_injuv_no_ve_datos_de_postulantes(self):
        p = self._postulacion(3, 2, "Pendiente de revisión")
        for url in (
            "/oportunidades/2/postulaciones",
            f"/postulaciones/{p.id}/ficha",
            f"/postulaciones/{p.id}/certificado-personal/antecedentes",
            f"/postulaciones/{p.id}",
            f"/postulaciones/{p.id}/certificado",
        ):
            r = self.client.get(url, headers=self.auth[7])
            self.assertEqual(r.status_code, 403, url)
            self.assertEqual(r.json()["detail"], "El equipo INJUV solo ve la cantidad de postulantes de cada voluntariado")

    def test_admin_injuv_sigue_pudiendo_publicar_en_el_foro(self):
        r = self.client.post("/oportunidades/2/foro", json={"canal": "chat", "texto": "hola"}, headers=self.auth[7])
        self.assertEqual(r.status_code, 201)

    def test_admin_dueno_de_la_organizacion_si_gestiona_sus_postulantes(self):
        # El INJUV publicando con su propia organización: ahí el admin actúa como admin de esa org.
        self.db.add(Organizacion(
            id=9, nombre="INJUV", id_usuario_org=7, email_contacto="injuv@o.cl", descripcion="x",
            redes_sociales=[], documentos_legales=[], certificacion=[],
        ))
        self.db.add(Oportunidad(id=9, organizacion_id=9, titulo="Propia", descripcion="x",
                                estado="activa", encargados_ids=[], ubicaciones=[], preguntas=[]))
        self.db.commit()
        p = self._postulacion(3, 9, "Pendiente de revisión")
        r = self.client.get("/oportunidades/9/postulaciones", headers=self.auth[7])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()), 1)
        r = self.client.get(f"/postulaciones/{p.id}", headers=self.auth[7])
        self.assertEqual(r.status_code, 200, r.text)
