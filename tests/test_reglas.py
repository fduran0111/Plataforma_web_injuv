"""Reglas de postulación, certificaciones y término del voluntariado, con una BD en memoria."""
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import organizaciones_routes, postulaciones_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.services import files
from injuv.services.catalogo import voluntariado_terminado


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class ReglasTest(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add_all([Usuario(id=i, rol=rol, certificado_voluntariado=[], certificado_personales=[], habilidades=[])
                         for i, rol in enumerate(("organizacion", "organizacion", "user"), 1)])
        self.db.add_all([Organizacion(id=i, nombre=f"Organización {i}", id_usuario_org=i, documentos_legales=[],
                                      redes_sociales=[], certificacion=[{"nombre": "Sello", "archivo": f"cert_org_{i}.pdf"}])
                         for i in (1, 2)])
        self.db.add(Oportunidad(id=1, organizacion_id=1, titulo="Actividad", descripcion="Actividad"))
        self.db.add(Postulacion(id=1, usuario_id=3, oportunidad_id=1, estado="No seleccionado"))
        self.db.commit()
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(files, "STORAGE_DIR", self.tmp))
        self.enterContext(patch.object(files, "r2_activo", return_value=False))
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {i: {"Authorization": "Bearer " + create_access_token(user_id=i, email="", role="user")}
                     for i in range(1, 4)}
        app = FastAPI()
        app.include_router(postulaciones_routes.router)
        app.include_router(organizaciones_routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def test_un_no_seleccionado_no_puede_declinar_para_volver_a_postular(self):
        r = self.client.put("/postulaciones/1/declinar", headers=self.auth[3])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.db.get(Postulacion, 1).estado, "No seleccionado")

    def test_una_organizacion_no_borra_certificaciones_ajenas(self):
        ajeno = files.folder_path(organizaciones_routes.CERT_FOLDER) / "cert_org_2.pdf"
        ajeno.write_bytes(b"%PDF")
        r = self.client.delete("/organizaciones/mia/certificaciones/cert_org_2.pdf", headers=self.auth[1])
        self.assertEqual(r.status_code, 404)
        self.assertTrue(ajeno.is_file())
        propio = ajeno.with_name("cert_org_1.pdf")
        propio.write_bytes(b"%PDF")
        # El detalle de la organización usa operadores JSONB que SQLite no tiene.
        with patch.object(organizaciones_routes, "_detalle", return_value={}):
            r = self.client.delete("/organizaciones/mia/certificaciones/cert_org_1.pdf", headers=self.auth[1])
        self.assertEqual(r.status_code, 200)
        self.assertFalse(propio.exists())

    def test_sin_fecha_de_termino_el_voluntariado_no_ha_terminado(self):
        hoy = date.today()
        self.assertFalse(voluntariado_terminado(SimpleNamespace(fecha_fin_voluntariado=None, estado="cerrada")))
        self.assertFalse(voluntariado_terminado(SimpleNamespace(fecha_fin_voluntariado=hoy + timedelta(days=1), estado="cerrada")))
        self.assertTrue(voluntariado_terminado(SimpleNamespace(fecha_fin_voluntariado=hoy, estado="activa")))

    def test_descarga_privada_de_r2_se_entrega_por_bloques(self):
        cuerpo = MagicMock()
        cuerpo.iter_chunks.return_value = iter([b"ab", b"cd"])
        cliente = MagicMock()
        cliente.get_object.return_value = {"Body": cuerpo, "ContentLength": 4}
        cliente.get_object.return_value["Body"].read.side_effect = AssertionError("no debe leerse completo")
        with patch.object(files, "r2_activo", return_value=True), patch.object(files, "_cliente", return_value=cliente), \
                patch.object(files, "url_publica", return_value=None), patch.object(files, "_bucket", return_value="b"):
            app = FastAPI()
            app.get("/x")(lambda: files.send("repositorio_academia", "video.mp4", "video.mp4"))
            r = TestClient(app).get("/x")
        self.assertEqual((r.status_code, r.content, r.headers["content-length"]), (200, b"abcd", "4"))
        cuerpo.close.assert_called_once()

    def test_subida_respeta_el_limite_y_guarda_el_contenido(self):
        app = FastAPI()

        @app.post("/x")
        async def subir(archivo: files.UploadFile):
            return await files.save_upload(archivo, "pruebas", "p", {".pdf"}, 1)

        cliente = TestClient(app)
        r = cliente.post("/x", files={"archivo": ("a.pdf", BytesIO(b"%PDF-ok"), "application/pdf")})
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.tmp / "pruebas" / r.json()[0]).read_bytes(), b"%PDF-ok")
        grande = cliente.post("/x", files={"archivo": ("a.pdf", BytesIO(b"x" * (files.MB + 1)), "application/pdf")})
        self.assertEqual(grande.status_code, 400)
        self.assertEqual(cliente.post("/x", files={"archivo": ("a.pdf", BytesIO(b""), "application/pdf")}).status_code, 400)
