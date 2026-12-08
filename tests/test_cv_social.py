import re
from datetime import date, timedelta
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import usuarios_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class CVSocialTest(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.db.add_all([
            Usuario(id=1, nombre="Ana", apellido="Pérez", email="ana@example.org", rol="user",
                    habilidades=[{"nombre": "Escucha", "porcentaje": 80}], hora_voluntariado=99,
                    certificado_voluntariado=[], certificado_personales=[]),
            Organizacion(id=1, nombre="Org Solidaria", redes_sociales=[], documentos_legales=[], certificacion=[]),
        ])
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {"Authorization": "Bearer " + create_access_token(user_id=1, email="ana@example.org", role="user")}
        app = FastAPI()
        app.include_router(usuarios_routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def test_descarga_privada_con_dos_participaciones(self):
        hoy = date.today()
        for i in (1, 2):
            self.db.add_all([
                Oportunidad(id=i, titulo=f"Actividad {i}", descripcion="Encuentro", organizacion_id=1,
                            fecha_inicio_voluntariado=hoy - timedelta(days=7),
                            fecha_fin_voluntariado=hoy + timedelta(days=1 if i == 1 else -1)),
                Postulacion(usuario_id=1, oportunidad_id=i, estado="Seleccionado", tiene_certificado=i == 1,
                            asistencia_actividad="Sí" if i == 2 else "No", horas_voluntariado=3*i,
                            asistencia_capacitacion="Sí" if i == 2 else "No aplica",
                            calificacion_org=3+i, resena_org_publica=i == 2,
                            resena_org_sobre_voluntario="Contenido privado" if i == 1 else "Escucha & diálogo. " * 320),
            ])
        self.db.add(Postulacion(usuario_id=2, oportunidad_id=1, calificacion_org=1, tiene_certificado=True,
                                horas_voluntariado=100, resena_org_publica=True, resena_org_sobre_voluntario="Ajena"))
        self.db.commit()
        ruta = "/usuarios/me/cv-social"
        self.assertEqual(self.client.get(ruta).status_code, 401)
        r = self.client.get(ruta, headers=self.auth)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment; filename*=UTF-8''cv_social_Ana_P%C3%A9rez.pdf", r.headers["Content-Disposition"])
        self.assertTrue(r.content.startswith(b"%PDF"))
        pages = PdfReader(BytesIO(r.content)).pages
        self.assertEqual(len(pages), 1)  # La reseña extensa ocupa como máximo tres líneas.
        texto = "\n".join(p.extract_text() for p in pages)
        self.assertRegex(texto, r"9\s*horas de voluntariado")
        self.assertRegex(texto, r"2\s*oportunidades realizadas")
        self.assertNotRegex(texto.casefold(), r"habilidad|capacitaci")
        for esperado in ("Ana Pérez", "Actividad 1", "Actividad 2", "Org Solidaria",
                         "4,5", "promedio de 2 evaluaciones",
                         "Reseñas recibidas", "PORTAFOLIO DE VOLUNTARIADO",
                         "«Escucha & diálogo.", "…»", "pág. 1/1"):
            self.assertIn(esperado, texto)
        self.assertNotIn("Contenido privado", texto)
        self.assertNotIn("Ajena", texto)

    def test_sin_finalizadas_se_usan_las_horas_del_perfil(self):
        self.db.add(Oportunidad(id=1, titulo="Postulación pendiente", descripcion="Encuentro", organizacion_id=1))
        self.db.add(Postulacion(usuario_id=1, oportunidad_id=1, horas_voluntariado=20, asistencia_actividad="No"))
        self.db.commit()
        pdf = self.client.get("/usuarios/me/cv-social", headers=self.auth)
        texto = PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
        self.assertRegex(texto, r"99\s*horas de voluntariado")
        self.assertIn("Sin evaluaciones aún", texto)
        self.assertNotIn("Oportunidades realizadas", texto)
        self.assertNotIn("Postulación pendiente", texto)

    def test_historial_paginado_y_datos_personales(self):
        u = self.db.get(Usuario, 1)
        u.fecha_nacimiento = date(2000, 1, 1)
        u.rut = "12345678K"
        u.sexo = "No publicar"
        u.acerca_de = "\n".join(f"Biografía línea {i}" for i in range(1, 10))
        u.foto_perfil = "privada.jpg"
        for i in range(1, 31):
            dia = date(2020, 1, i)
            self.db.add_all([
                Oportunidad(id=i, titulo=f"Turno {i:02}", descripcion="Jornada", organizacion_id=1,
                            fecha_inicio_voluntariado=dia, fecha_fin_voluntariado=dia),
                Postulacion(usuario_id=1, oportunidad_id=i, tiene_certificado=True, horas_voluntariado=4),
            ])
        self.db.commit()
        with patch("injuv.services.files.leer_bytes", side_effect=AssertionError("No se debe leer la foto")):
            pdf = self.client.get("/usuarios/me/cv-social", headers=self.auth)
        paginas = [pag.extract_text() for pag in PdfReader(BytesIO(pdf.content)).pages]
        self.assertGreater(len(paginas), 1)
        self.assertIn("RUT 12.345.678-K", paginas[0])
        self.assertIn(f"{date.today().year - 2000} años", paginas[0])
        self.assertIn("Biografía línea 6", paginas[0])
        self.assertNotIn("Biografía línea 7", paginas[0])
        self.assertNotIn("No publicar", paginas[0])
        for i, texto in enumerate(paginas, 1):
            self.assertEqual(texto.count("Firma INJUV"), int(i == len(paginas)))
            self.assertIn(f"pág. {i}/{len(paginas)}", texto)
            self.assertIn("Código 1-", texto)
            if i > 1:
                self.assertIn("CV Social — Ana Pérez", texto)
                self.assertNotIn("Ana Pérez\nRUT", texto)
        turnos = re.findall(r"Turno \d{2}", "\n".join(paginas))
        self.assertEqual(turnos, [f"Turno {i:02}" for i in range(30, 0, -1)])
