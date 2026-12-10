"""Pruebas de permisos con una BD en memoria y archivos temporales, sin .env."""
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

from injuv.api import repositorio_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Notificacion, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.services import files


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class RepositorioTest(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        self.db.add_all([Usuario(id=i, rol=rol, certificado_voluntariado=[], certificado_personales=[], habilidades=[])
                         for i, rol in enumerate(("organizacion", "admin", "user", "user"), 1)])
        self.db.add(Organizacion(id=1, nombre="Organización", id_usuario_org=1, documentos_legales=[],
                                 redes_sociales=[], certificacion=[]))
        self.db.add_all([Oportunidad(id=i, organizacion_id=i, titulo="Actividad", descripcion="Actividad")
                         for i in (1, 2)])
        self.db.add_all([Postulacion(id=i, usuario_id=i+2, oportunidad_id=i, estado="Seleccionado")
                         for i in (1, 2)])
        self.db.commit()
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(files, "STORAGE_DIR", Path(tmp)))
        self.enterContext(patch.object(files, "r2_activo", return_value=False))
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {i: {"Authorization": "Bearer " + create_access_token(user_id=i, email="", role="user")}
                     for i in range(1, 5)}
        app = FastAPI()
        app.include_router(repositorio_routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))
        self.archivo = {"archivo": ("guia.pdf", b"%PDF-material", "application/pdf")}

    def test_biblioteca_requiere_revision_incluso_para_descarga_directa(self):
        subido = self.client.post("/organizaciones/mia/biblioteca", data={"nombre_archivo": "Guía"},
                                  files=self.archivo, headers=self.auth[1])
        self.assertEqual(subido.status_code, 201)
        doc = subido.json()
        self.assertEqual(doc["estado"], "pendiente")
        ruta = f"/repositorio/biblioteca/{doc['id']}/descargar"
        revisar = f"/admin/biblioteca/{doc['id']}/estado"
        self.assertEqual(self.client.patch(revisar, data={"estado": "aprobado"}, headers=self.auth[1]).status_code, 403)
        self.assertEqual(self.client.patch(revisar, data={"estado": "rechazado", "motivo_rechazo": "  "}, headers=self.auth[2]).status_code, 422)
        for estado in ("pendiente", "rechazado", "aprobado"):
            motivo = "Falta citar la fuente" if estado == "rechazado" else ""
            self.assertEqual(self.client.patch(revisar, data={"estado": estado, "motivo_rechazo": motivo}, headers=self.auth[2]).status_code, 200)
            aporte = self.client.get("/organizaciones/mia/biblioteca", headers=self.auth[1]).json()[0]
            self.assertEqual(aporte["motivo_rechazo"], motivo or None)
            self.assertEqual(len(self.client.get("/biblioteca/documentos").json()), int(estado == "aprobado"))
            self.assertEqual(self.client.get(ruta).status_code, 200 if estado == "aprobado" else 404)
        notifs = [n for n in self.db.scalars(select(Notificacion).where(Notificacion.usuario_id == 1))
                  if n.tipo == "biblioteca_revision"]
        self.assertEqual(len(notifs), 2)
        self.assertIn("Falta citar la fuente", notifs[0].texto)

    def test_academia_solo_para_seleccion_vigente_de_la_misma_actividad(self):
        data = {"nombre_archivo": "Manual", "descripcion": "Manual de campo", "categoria": "guias_manuales"}
        def publicar(op):
            return self.client.post("/organizaciones/mia/academia", data={**data, "oportunidad_id": op},
                                    files=self.archivo, headers=self.auth[1])
        self.assertEqual(publicar(2).status_code, 404)
        respuesta = publicar(1)
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(self.client.patch(f"/admin/academia/{respuesta.json()['id']}/estado",
                                          data={"estado": "rechazado"}, headers=self.auth[2]).status_code, 404)
        ruta = f"/repositorio/academia/{respuesta.json()['id']}/descargar"
        lista = "/academia/documentos?oportunidad_id=1"
        self.assertEqual(self.client.get(lista).status_code, 401)
        self.assertEqual(self.client.get(ruta).status_code, 404)
        self.assertEqual(self.client.get(lista, headers=self.auth[4]).json(), [])
        self.assertEqual(self.client.get(ruta, headers=self.auth[4]).status_code, 404)
        p = self.db.get(Postulacion, 1)
        for estado, confirmacion, visible in (("Seleccionado", None, True), ("Seleccionado", "No confirmado", False),
                                              ("Pendiente de revisión", None, False), ("Declinada por usuario", None, False)):
            p.estado, p.estado_confirmacion = estado, confirmacion
            self.db.commit()
            self.assertEqual(len(self.client.get(lista, headers=self.auth[3]).json()), int(visible))
            self.assertEqual(self.client.get(ruta, headers=self.auth[3]).status_code, 200 if visible else 404)

    def test_academia_tutores_solo_de_sus_voluntariados(self):
        # Usuario 4: miembro y encargado de la actividad 1. Usuario 3: miembro sin tutorías.
        self.db.get(Oportunidad, 2).organizacion_id = 1
        self.db.get(Oportunidad, 1).encargados_ids = [4]
        for uid in (3, 4):
            u = self.db.get(Usuario, uid)
            u.organizacion_afiliada, u.organizacion_rol = 1, "miembro"
        self.db.commit()
        data = {"nombre_archivo": "Guía", "descripcion": "Guía de campo", "categoria": "guias_manuales"}
        def publicar(op, auth):
            return self.client.post("/organizaciones/mia/academia", data={**data, "oportunidad_id": op},
                                    files=self.archivo, headers=auth)
        actividades = "/organizaciones/mia/academia/actividades"
        self.assertEqual(self.client.get(actividades, headers=self.auth[4]).json(),
                         [{"id": 1, "titulo": "Actividad"}])
        self.assertEqual(self.client.get(actividades, headers=self.auth[3]).json(), [])
        self.assertEqual(publicar(2, self.auth[4]).status_code, 403)
        self.assertEqual(publicar(1, self.auth[3]).status_code, 403)
        doc = publicar(1, self.auth[4]).json()
        lista = "/academia/documentos?oportunidad_id=1"
        self.assertEqual(len(self.client.get(lista, headers=self.auth[4]).json()), 1)
        self.assertEqual(self.client.get("/academia/documentos?oportunidad_id=2", headers=self.auth[3]).json(), [])
        # Edición y eliminación solo sobre material de sus tutorías
        edicion = {"nombre_archivo": "Guía v2", "descripcion": "Versión corregida",
                   "categoria": "guias_manuales", "oportunidad_id": 2}
        self.assertEqual(self.client.put(f"/organizaciones/mia/academia/{doc['id']}", data=edicion,
                                         headers=self.auth[4]).status_code, 403)
        self.assertEqual(self.client.put(f"/organizaciones/mia/academia/{doc['id']}", data={**edicion, "oportunidad_id": 1},
                                         headers=self.auth[4]).status_code, 200)
        ajeno = self.client.post("/organizaciones/mia/academia", data={**data, "oportunidad_id": 2},
                                 files=self.archivo, headers=self.auth[1]).json()
        self.assertEqual(self.client.delete(f"/organizaciones/mia/academia/{ajeno['id']}", headers=self.auth[4]).status_code, 403)
        # El listado de la organización filtra por tutoría: solo el material de la actividad 1.
        lista_org = self.client.get("/organizaciones/mia/academia", headers=self.auth[4]).json()
        self.assertEqual([d["id"] for d in lista_org], [doc["id"]])
        self.assertEqual(self.client.get("/organizaciones/mia/academia", headers=self.auth[3]).json(), [])
        self.assertEqual(self.client.delete(f"/organizaciones/mia/academia/{doc['id']}", headers=self.auth[4]).status_code, 204)
