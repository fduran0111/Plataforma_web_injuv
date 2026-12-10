"""Estadísticas del panel de administración: los rankings usan el año pedido."""
from datetime import datetime
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import admin_routes, organizaciones_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Notificacion, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.services import mailer


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class EstadisticasTest(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = self.enterContext(Session(engine))
        self.db.add(Usuario(id=1, rol="admin", nombre="Admin", email="a@injuv.cl",
                            certificado_voluntariado=[], certificado_personales=[], habilidades=[]))
        self.db.add(Usuario(id=2, rol="organizacion", nombre="Dueña", email="d@o.cl", region="Biobío",
                            created_at=datetime(2026, 2, 1),
                            certificado_voluntariado=[], certificado_personales=[], habilidades=[]))
        # Dos organizaciones distintas con el mismo nombre; la 1 es de la usuaria 2.
        regiones = {1: "Valparaíso", 2: "Biobío"}
        for i in (1, 2):
            self.db.add(Organizacion(id=i, nombre="Igual", region=regiones[i], id_usuario_org=2 if i == 1 else None,
                                     redes_sociales=[], documentos_legales=[], certificacion=[]))
        for i, (org, anio, area) in enumerate([(1, 2026, "Comunidad"), (1, 2026, "Comunidad"),
                                               (2, 2026, "Educación"), (2, 2025, "Salud")], 1):
            self.db.add(Oportunidad(id=i, organizacion_id=org, titulo=f"Op {i}", descripcion="x", region_opor=regiones[org],
                                    tipo_de_voluntariado=area, created_at=datetime(anio, 3, 1)))
        for anio, estado in ((2026, "Seleccionado"), (2026, "Pre-seleccionado"), (2025, "Seleccionado")):
            self.db.add(Postulacion(usuario_id=1, oportunidad_id=1, estado=estado, created_at=datetime(anio, 5, 1)))
        self.db.commit()
        self.enterContext(patch.dict("os.environ", {"JWT_SECRET": "solo-en-memoria-para-pruebas-locales"}))
        self.auth = {"Authorization": "Bearer " + create_access_token(user_id=1, email="", role="admin")}
        self.auth_org = {"Authorization": "Bearer " + create_access_token(user_id=2, email="", role="organizacion")}
        app = FastAPI()
        app.include_router(admin_routes.router)
        app.include_router(organizaciones_routes.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def _stats(self, anio):
        r = self.client.get(f"/admin/estadisticas?anio={anio}", headers=self.auth)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_rankings_solo_cuentan_el_anio_pedido(self):
        d = self._stats(2026)
        self.assertEqual(d["oportunidades_por_area"],
                         [{"label": "Comunidad", "cantidad": 2}, {"label": "Educación", "cantidad": 1}])
        self.assertEqual(sorted(e["label"] for e in d["postulaciones_por_estado"]), ["Pre-seleccionado", "Seleccionado"])
        # Cada ranking suma lo mismo que su serie mensual: esa es la base de los porcentajes.
        self.assertEqual(sum(a["cantidad"] for a in d["oportunidades_por_area"]),
                         sum(m["cantidad"] for m in d["oportunidades_por_mes"]))
        self.assertEqual(sum(e["cantidad"] for e in d["postulaciones_por_estado"]),
                         sum(m["cantidad"] for m in d["postulaciones_por_mes"]))
        self.assertEqual(self._stats(2025)["oportunidades_por_area"], [{"label": "Salud", "cantidad": 1}])

    def test_borrar_organizacion_exige_motivo_y_avisa_por_correo(self):
        r = self.client.delete("/admin/organizaciones/1", headers=self.auth)
        self.assertEqual(r.status_code, 400)
        self.assertIsNotNone(self.db.get(Organizacion, 1))
        with patch.object(mailer, "notify_organizacion_eliminada") as aviso:
            r = self.client.delete("/admin/organizaciones/1?motivo=organizacion duplicada", headers=self.auth)
        self.assertEqual(r.status_code, 204, r.text)
        aviso.assert_called_once_with("d@o.cl", "Dueña", "Igual", "organizacion duplicada")
        self.assertIsNone(self.db.get(Organizacion, 1))
        # El admin de la organización queda como voluntario y con aviso en la plataforma.
        self.assertEqual(self.db.get(Usuario, 2).rol, "user")
        n = self.db.scalar(select(Notificacion).where(Notificacion.usuario_id == 2))
        self.assertIsNotNone(n)
        self.assertIn("duplicada", n.texto)

    def test_excel_trae_las_cifras_del_panel(self):
        self.db.get(Organizacion, 2).nombre = "=1+1"
        self.db.commit()
        self.assertEqual(self.client.get("/admin/estadisticas/exportar").status_code, 401)
        r = self.client.get("/admin/estadisticas/exportar?anio=2026", headers=self.auth)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("estadisticas_injuv_2026_", r.headers["Content-Disposition"])
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ["Resumen", "Actividad 2026", "Distribución 2026"])
        filas = {h: [[c.value for c in f] for f in wb[h].iter_rows()] for h in wb.sheetnames}
        self.assertIn(["Voluntariados", 4, "Con convocatoria abierta", 0, 0], filas["Resumen"])
        self.assertIn(["Marzo", 0, 3, 0], filas["Actividad 2026"])
        self.assertIn(["Total", 1, 3, 2], filas["Actividad 2026"])
        self.assertIn(["Comunidad", 2, 2 / 3], filas["Distribución 2026"])
        # Un nombre que parece fórmula se guarda como texto.
        celda = next(c for f in wb["Distribución 2026"].iter_rows() for c in f if c.value == "=1+1")
        self.assertEqual(celda.data_type, "s")

    def _hojas(self, respuesta):
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        wb = load_workbook(BytesIO(respuesta.content))
        return {h: [[c.value for c in f] for f in wb[h].iter_rows()] for h in wb.sheetnames}

    def test_filtro_por_region(self):
        r = self.client.get("/admin/estadisticas?anio=2026&region=Biobío", headers=self.auth).json()
        self.assertEqual(r["filtros"], {"region": "Biobío", "organizacion": None})
        self.assertEqual(r["oportunidades_por_area"], [{"label": "Educación", "cantidad": 1}])
        # Las postulaciones del año son todas de un voluntariado de Valparaíso.
        self.assertEqual(r["postulaciones_por_estado"], [])
        self.assertEqual(sum(m["cantidad"] for m in r["usuarios_por_mes"]), 1)
        # Los totales acumulados no dependen del filtro.
        self.assertEqual(r["resumen"]["oportunidades"], 4)

    def test_filtro_por_organizacion(self):
        r = self.client.get("/admin/estadisticas?anio=2026&organizacion_id=1", headers=self.auth).json()
        self.assertEqual(r["filtros"]["organizacion"], "Igual")
        self.assertEqual(r["oportunidades_por_area"], [{"label": "Comunidad", "cantidad": 2}])
        self.assertEqual(r["oportunidades_por_organizacion"], [{"label": "Igual", "cantidad": 2}])
        self.assertEqual(sum(m["cantidad"] for m in r["postulaciones_por_mes"]), 2)
        self.assertIsNone(r["usuarios_por_mes"])
        self.assertEqual(self.client.get("/admin/estadisticas?organizacion_id=99", headers=self.auth).status_code, 404)
        hojas = self._hojas(self.client.get("/admin/estadisticas/exportar?anio=2026&organizacion_id=1", headers=self.auth))
        self.assertIn(["Mes", "Voluntariados creados", "Postulaciones"], hojas["Actividad 2026"])
        self.assertIn("Organización: Igual", hojas["Actividad 2026"][1][0])

    def test_excel_de_organizaciones(self):
        self.assertEqual(self.client.get("/admin/organizaciones/exportar", headers=self.auth_org).status_code, 403)
        filas = self._hojas(self.client.get("/admin/organizaciones/exportar", headers=self.auth))["Organizaciones"]
        self.assertEqual([f[0] for f in filas[4:]], [1, 2])
        uno = filas[4]
        self.assertEqual((uno[5], uno[9], uno[10], uno[11]), ("Valparaíso", "Dueña", "d@o.cl", 2))
        filas = self._hojas(self.client.get("/admin/organizaciones/exportar?region=Biobío", headers=self.auth))["Organizaciones"]
        self.assertEqual([f[0] for f in filas[4:]], [2])
        self.assertIn("Región: Biobío", filas[1][0])

    def test_reporte_de_impacto_solo_para_la_organizacion(self):
        p = self.db.query(Postulacion).filter_by(estado="Pre-seleccionado").one()
        p.oportunidad_id = 3  # de la otra organización: no debe aparecer
        seleccionada = self.db.query(Postulacion).filter_by(estado="Seleccionado").first()
        seleccionada.horas_voluntariado, seleccionada.calificacion_org, seleccionada.tiene_certificado = 12, 4, True
        self.db.commit()
        # El admin INJUV no administra una organización: no accede a los postulantes.
        self.assertEqual(self.client.get("/organizaciones/mia/reporte-impacto", headers=self.auth).status_code, 404)
        hojas = self._hojas(self.client.get("/organizaciones/mia/reporte-impacto", headers=self.auth_org))
        resumen = {f[0]: f[1] for f in hojas["Resumen"]}
        self.assertEqual(resumen["Postulaciones recibidas"], 2)
        self.assertEqual(resumen["Horas de voluntariado registradas"], 12)
        self.assertEqual(resumen["Certificados emitidos"], 1)
        detalle = hojas["Detalle"][4:]
        self.assertEqual({f[0] for f in detalle}, {"Op 1"})
        self.assertEqual({f[2] for f in detalle}, {"Seleccionado"})
        self.assertIn(["Op 1", "Admin", "Seleccionado", None, None, 12, 4, "Sí"], [f[:8] for f in detalle])

    def test_anios_solo_los_que_tienen_registros(self):
        anios = self._stats(2026)["anios"]
        self.assertEqual(anios, sorted(anios, reverse=True))
        self.assertEqual(anios[0], datetime.now().year)  # el año actual siempre está
        self.assertEqual(set(anios), {datetime.now().year, 2025})  # solo años con registros

    def test_filtro_por_mes(self):
        r = self.client.get("/admin/estadisticas?anio=2026&mes=3", headers=self.auth).json()
        self.assertEqual(r["mes"], 3)
        # Con mes, las series van por día: marzo tiene 31 y los voluntariados se crearon el 1.
        self.assertEqual(len(r["oportunidades_por_mes"]), 31)
        self.assertEqual(r["oportunidades_por_mes"][0], {"label": "1", "cantidad": 3})
        self.assertEqual(sum(a["cantidad"] for a in r["oportunidades_por_area"]), 3)
        # Las postulaciones son de mayo: no entran en marzo.
        self.assertEqual(r["postulaciones_por_estado"], [])
        self.assertEqual(len(self._stats_mes(2026, 2)["oportunidades_por_mes"]), 28)
        self.assertEqual(self.client.get("/admin/estadisticas?mes=13", headers=self.auth).status_code, 422)
        respuesta = self.client.get("/admin/estadisticas/exportar?anio=2026&mes=3", headers=self.auth)
        self.assertIn("estadisticas_injuv_2026_03_", respuesta.headers["Content-Disposition"])
        hojas = self._hojas(respuesta)
        self.assertEqual(list(hojas), ["Resumen", "Actividad Marzo 2026", "Distribución Marzo 2026"])
        actividad = hojas["Actividad Marzo 2026"]
        self.assertIn(["1 de marzo", 0, 3, 0], actividad)
        self.assertEqual(actividad[-1], ["Total", 0, 3, 0])

    def _stats_mes(self, anio, mes):
        return self.client.get(f"/admin/estadisticas?anio={anio}&mes={mes}", headers=self.auth).json()

    def test_reporte_de_impacto_por_mes(self):
        url = "/organizaciones/mia/reporte-impacto"
        mayo = self._hojas(self.client.get(f"{url}?anio=2026&mes=5", headers=self.auth_org))
        self.assertEqual({f[0]: f[1] for f in mayo["Resumen"]}["Postulaciones recibidas"], 2)
        self.assertIn("Postulaciones recibidas en mayo de 2026", mayo["Resumen"][1][0])
        junio = self._hojas(self.client.get(f"{url}?anio=2026&mes=6", headers=self.auth_org))
        self.assertEqual({f[0]: f[1] for f in junio["Resumen"]}["Postulaciones recibidas"], 0)
        self.assertEqual(self.client.get(f"{url}?mes=5", headers=self.auth_org).status_code, 422)

    def test_organizaciones_homonimas_no_se_suman(self):
        self.assertEqual(self._stats(2026)["oportunidades_por_organizacion"],
                         [{"label": "Igual", "cantidad": 2}, {"label": "Igual", "cantidad": 1}])
