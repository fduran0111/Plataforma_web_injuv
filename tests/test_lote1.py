"""Lote 1: postulación única, retiro definitivo, cupo, foro de solo lectura,
certificados según asistencia y horas contables. BD SQLite en memoria."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from injuv.api import foros_routes, oportunidades_routes, organizaciones_routes, postulaciones_routes
from injuv.db import get_db
from injuv.db.base import Base
from injuv.db.models import Asistencia, Notificacion, Oportunidad, Organizacion, Postulacion, Usuario
from injuv.security.jwt_tokens import create_access_token
from injuv.services import certificado as certificado_service
from injuv.services import files, mailer


@compiles(JSONB, "sqlite")
def _json_sqlite(element, compiler, **kwargs):
    return "JSON"


class Lote1Test(TestCase):
    def setUp(self):
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine)
        self.addCleanup(self.db.close)
        hoy = date.today()
        # 1: dueña de la organización; 2: integrante encargado (tutor); 3-5: voluntarios.
        self.db.add_all([
            Usuario(id=1, rol="organizacion", nombre="Dueña", email="d@o.cl",
                    certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            Usuario(id=2, rol="organizacion", nombre="Tutor", email="t@o.cl", organizacion_afiliada=1,
                    organizacion_rol="miembro", certificado_voluntariado=[], certificado_personales=[], habilidades=[]),
            *[Usuario(id=i, rol="user", nombre=f"Vol{i}", email=f"v{i}@v.cl",
                      certificado_voluntariado=[], certificado_personales=[], habilidades=[])
              for i in (3, 4, 5)],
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
                     for i in range(1, 6)}
        app = FastAPI()
        for r in (organizaciones_routes, oportunidades_routes, foros_routes, postulaciones_routes):
            app.include_router(r.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = self.enterContext(TestClient(app))

    def _postulacion(self, usuario: int, oportunidad: int, estado: str, confirmacion: str | None = None, **kw) -> Postulacion:
        p = Postulacion(usuario_id=usuario, oportunidad_id=oportunidad, estado=estado,
                        estado_confirmacion=confirmacion, **kw)
        self.db.add(p)
        self.db.commit()
        return p

    def test_put_organizacion_parcial_no_borra_los_demas_campos(self):
        with patch.object(organizaciones_routes, "_detalle", return_value={}):
            r = self.client.put("/organizaciones/mia", json={"nombre": "Org Nueva"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 200)
        org = self.db.get(Organizacion, 1)
        self.assertEqual(org.nombre, "Org Nueva")
        self.assertEqual(org.descripcion, "Descripción")
        self.assertEqual(org.telefono_contacto, "123")
        self.assertEqual(org.email_contacto, "org@o.cl")
        self.assertEqual(org.redes_sociales, ["@org"])

    def test_voluntario_solo_lee_el_foro_en_cualquier_canal(self):
        self._postulacion(3, 1, "Seleccionado", "Confirmado")
        for canal in ("anuncios", "chat"):
            r = self.client.post("/oportunidades/1/foro", json={"canal": canal, "texto": "hola"},
                                 headers=self.auth[3])
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()["detail"], "Solo el equipo del voluntariado puede publicar")
            self.assertEqual(
                self.client.get(f"/oportunidades/1/foro?canal={canal}", headers=self.auth[3]).status_code, 200)
        # El tutor (encargado integrante de la ONG) sí publica en ambos canales.
        for canal in ("anuncios", "chat"):
            r = self.client.post("/oportunidades/1/foro", json={"canal": canal, "texto": "aviso"},
                                 headers=self.auth[2])
            self.assertEqual(r.status_code, 201, canal)

    def test_postular_dos_veces_deja_una_sola_postulacion(self):
        r1 = self.client.post("/oportunidades/2/postular", json={}, headers=self.auth[3])
        self.assertEqual(r1.status_code, 201)
        r2 = self.client.post("/oportunidades/2/postular", json={}, headers=self.auth[3])
        self.assertEqual(r2.status_code, 409)
        total = self.db.scalar(
            select(func.count(Postulacion.id)).where(Postulacion.usuario_id == 3, Postulacion.oportunidad_id == 2))
        self.assertEqual(total, 1)

    def test_quien_se_retiro_no_puede_volver_a_postular(self):
        self._postulacion(3, 2, "Declinada por usuario")
        r = self.client.post("/oportunidades/2/postular", json={}, headers=self.auth[3])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "Ya te retiraste de este voluntariado y no puedes volver a postular")
        p = self.db.scalar(select(Postulacion).where(Postulacion.usuario_id == 3, Postulacion.oportunidad_id == 2))
        self.assertEqual(p.estado, "Declinada por usuario")  # no se reactiva
        # Tampoco quien fue seleccionado y respondió "No confirmado".
        p.estado, p.estado_confirmacion = "Seleccionado", "No confirmado"
        self.db.commit()
        r = self.client.post("/oportunidades/2/postular", json={}, headers=self.auth[3])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"], "Ya te retiraste de este voluntariado y no puedes volver a postular")

    def test_seleccionar_sobre_el_cupo_responde_400(self):
        self._postulacion(4, 1, "Seleccionado", "Confirmado")
        pendiente = self._postulacion(3, 1, "Pendiente de revisión", "Pendiente")
        r = self.client.patch(f"/postulaciones/{pendiente.id}/estado",
                              json={"estado": "Seleccionado"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["detail"], "Se alcanzó el cupo máximo de este voluntariado")
        self.assertEqual(self.db.get(Postulacion, pendiente.id).estado, "Pendiente de revisión")
        # Sin cupo (nulo) no hay límite.
        otra = self._postulacion(5, 2, "Pendiente de revisión", "Pendiente")
        r = self.client.patch(f"/postulaciones/{otra.id}/estado",
                              json={"estado": "Seleccionado"}, headers=self.auth[1])
        self.assertEqual(r.status_code, 200)

    def _notificaciones_asistencia(self) -> list[Notificacion]:
        return list(self.db.scalars(select(Notificacion).where(Notificacion.tipo == "certificado_asistencia")))

    def test_certificado_con_asistencia_completa_aun_sin_horas(self):
        p = self._postulacion(3, 3, "Seleccionado", "Confirmado")
        for dias in (2, 3):
            self.db.add(Asistencia(postulacion_id=p.id, fecha=date.today() - timedelta(days=dias), presente=True))
        self.db.commit()
        emitidos = oportunidades_routes.emitir_certificados_pendientes(self.db, self.db.get(Oportunidad, 3))
        self.assertEqual(emitidos, 1)
        self.assertTrue(self.db.get(Postulacion, p.id).tiene_certificado)
        self.assertTrue((self.tmp / "certificados_voluntarios" / p.ruta_certificado_pdf).is_file())
        self.assertEqual(self._notificaciones_asistencia(), [])

    def test_lista_sin_presencia_no_emite_aunque_cumpla_horas(self):
        p = self._postulacion(4, 3, "Seleccionado", "Confirmado", horas_voluntariado=40)
        otro = self._postulacion(3, 3, "Pendiente de revisión")
        inicio = self.db.get(Oportunidad, 3).fecha_inicio_voluntariado
        self.db.add_all([
            Asistencia(postulacion_id=p.id, fecha=inicio, presente=True),
            Asistencia(postulacion_id=p.id, fecha=inicio + timedelta(days=1), presente=False),
            Asistencia(postulacion_id=otro.id, fecha=inicio + timedelta(days=2), presente=True),
        ])
        self.db.commit()
        op = self.db.get(Oportunidad, 3)
        self.assertEqual(oportunidades_routes.emitir_certificados_pendientes(self.db, op), 0)
        self.assertFalse(self.db.get(Postulacion, p.id).tiene_certificado)
        notifs = self._notificaciones_asistencia()
        self.assertEqual({n.usuario_id for n in notifs}, {1, 2})  # dueña + encargado
        for dias in (1, 2):
            self.assertIn((inicio + timedelta(days=dias)).strftime("%d-%m-%Y"), notifs[0].texto)
        # Segunda pasada: no repite la notificación.
        self.assertEqual(oportunidades_routes.emitir_certificados_pendientes(self.db, op), 0)
        self.assertEqual(len(self._notificaciones_asistencia()), len(notifs))

    def test_sin_listas_del_periodo_no_emite_y_notifica_una_sola_vez(self):
        p = self._postulacion(4, 3, "Seleccionado", "Confirmado", horas_voluntariado=40)
        op = self.db.get(Oportunidad, 3)
        self.db.add(Asistencia(postulacion_id=p.id, fecha=op.fecha_inicio_voluntariado - timedelta(days=1), presente=True))
        self.db.commit()
        self.assertEqual(oportunidades_routes.emitir_certificados_pendientes(self.db, op), 0)
        notifs = self._notificaciones_asistencia()
        self.assertEqual({n.usuario_id for n in notifs}, {1, 2})
        self.assertIn("sin listas de asistencia", notifs[0].texto)
        self.assertEqual(oportunidades_routes.emitir_certificados_pendientes(self.db, op), 0)
        self.assertEqual(len(self._notificaciones_asistencia()), len(notifs))

    def test_certificado_sin_horas_en_postulacion_usa_las_del_voluntariado(self):
        p = Postulacion(horas_voluntariado=None)
        op = Oportunidad(titulo="X", horas_voluntariado=40)
        u = Usuario(nombre="Ana", apellido="Uno")
        self.assertEqual(certificado_service._detalle_certificado(p, op, None, u, None)["horas"], 40)
        p.horas_voluntariado = 12
        self.assertEqual(certificado_service._detalle_certificado(p, op, None, u, None)["horas"], 12)

    def test_pasar_lista_solo_en_el_periodo_y_nunca_en_futuro(self):
        # M17: op 3 corre de hoy-10 a hoy-1. Solo el staff que gestiona escribe (tutor = usuario 2).
        p = self._postulacion(3, 3, "Seleccionado", "Confirmado")
        hoy = date.today()
        url = "/oportunidades/3/asistencias"
        regs = {"registros": [{"postulacion_id": p.id, "presente": True}]}
        r = self.client.put(url, json={"fecha": (hoy + timedelta(days=1)).isoformat(), **regs}, headers=self.auth[2])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["detail"], "No puedes pasar lista de un día futuro")
        for fuera in (hoy - timedelta(days=11), hoy):
            r = self.client.put(url, json={"fecha": fuera.isoformat(), **regs}, headers=self.auth[2])
            self.assertEqual(r.status_code, 400, fuera)
            self.assertEqual(r.json()["detail"], "La fecha está fuera del período del voluntariado")
        r = self.client.put(url, json={"fecha": (hoy - timedelta(days=2)).isoformat(), **regs}, headers=self.auth[2])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["registrados"], 1)

    def test_horas_totales_solo_cuentan_seleccionados_sin_rechazo(self):
        p1 = self._postulacion(3, 1, "Seleccionado", "Confirmado", horas_voluntariado=10)
        self._postulacion(3, 2, "Seleccionado", "No confirmado", horas_voluntariado=5)
        self._postulacion(3, 3, "Pendiente de revisión", "Pendiente", horas_voluntariado=3)
        r = self.client.patch(f"/postulaciones/{p1.id}/asistencia",
                              json={"horas_voluntariado": 10}, headers=self.auth[1])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.db.get(Usuario, 3).hora_voluntariado, 10)

    def test_eliminar_voluntariado_con_certificados_u_horas_da_409(self):
        # M8: con certificado emitido o seleccionado con horas no se borra nada.
        for op_id, kw in ((1, {"tiene_certificado": True}), (2, {"estado": "Seleccionado", "horas_voluntariado": 4})):
            estado = kw.pop("estado", "Pendiente de revisión")
            p = self._postulacion(3, op_id, estado, "Confirmado", **kw)
            r = self.client.delete(f"/oportunidades/{op_id}", headers=self.auth[1])
            self.assertEqual(r.status_code, 409, op_id)
            self.assertEqual(
                r.json()["detail"], "Este voluntariado ya tiene participantes certificados; ciérralo en lugar de eliminarlo"
            )
            self.assertIsNotNone(self.db.get(Postulacion, p.id))
            self.assertIsNotNone(self.db.get(Oportunidad, op_id))
            self.db.delete(p)
            self.db.commit()
        # Sin esos datos el borrado completo sigue igual.
        p = self._postulacion(4, 2, "Pendiente de revisión", "Pendiente")
        r = self.client.delete("/oportunidades/2", headers=self.auth[1])
        self.assertEqual(r.status_code, 204)
        self.assertIsNone(self.db.get(Postulacion, p.id))
        self.assertIsNone(self.db.get(Oportunidad, 2))

    def test_admin_elimina_voluntariado_exige_motivo_y_avisa_al_admin_org(self):
        # Cuando borra el INJUV (no el admin de la organización) el motivo es obligatorio
        # y llega por correo y aviso en la plataforma al administrador de la organización.
        self.db.add(Usuario(id=9, rol="admin", nombre="Admin", email="a@injuv.cl",
                            certificado_voluntariado=[], certificado_personales=[], habilidades=[]))
        self.db.commit()
        auth = {"Authorization": "Bearer " + create_access_token(user_id=9, email="", role="admin")}
        r = self.client.delete("/oportunidades/1", headers=auth)
        self.assertEqual(r.status_code, 400)
        self.assertIsNotNone(self.db.get(Oportunidad, 1))
        with patch.object(mailer, "notify_voluntariado_eliminado") as aviso:
            r = self.client.delete("/oportunidades/1?motivo=spam", headers=auth)
        self.assertEqual(r.status_code, 204, r.text)
        aviso.assert_called_once_with("d@o.cl", "Dueña", "Con cupo", "spam")
        n = self.db.scalar(select(Notificacion).where(Notificacion.usuario_id == 1))
        self.assertIsNotNone(n)
        self.assertIn("spam", n.texto)

    def test_admin_org_elimina_sin_motivo_ni_correo(self):
        with patch.object(mailer, "notify_voluntariado_eliminado") as aviso:
            r = self.client.delete("/oportunidades/2", headers=self.auth[1])
        self.assertEqual(r.status_code, 204, r.text)
        aviso.assert_not_called()
