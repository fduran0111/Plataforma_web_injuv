"""Reportes en Excel: estadísticas del panel, listado de organizaciones e impacto de una organización."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from injuv.db.models import Organizacion
from injuv.services import serializers
from injuv.services.catalogo import rechazo_participacion
from injuv.services.certificado import MESES, _fecha, _rut_formateado

_TINTA = "0F1B2D"
_GRIS = "5B6B82"
_AZUL = "2563EB"  # Azul INJUV de los encabezados de tabla.
_LINEA = "000000"
_TOTAL_FONDO = "FEF3E2"  # Naranja muy suave de la fila de total.
_ENCABEZADO = PatternFill("solid", fgColor=_AZUL)
_TOTAL = PatternFill("solid", fgColor=_TOTAL_FONDO)
_BLANCO = Font(bold=True, color="FFFFFF")
_LADO = Side(style="thin", color=_LINEA)
_BORDE = Border(top=_LADO, bottom=_LADO, left=_LADO, right=_LADO)
_BORDE_TOTAL = _BORDE
_NUMERO = (int, float, Decimal)


def _celda(celda, valor) -> None:
    """Texto literal (un nombre que empieza con «=» no se ejecuta como fórmula) y formato según el tipo."""
    celda.value = valor
    if isinstance(valor, str):
        celda.data_type = "s"
    elif isinstance(valor, float):  # Los `float` son siempre proporciones.
        celda.number_format = "0%"
    elif isinstance(valor, Decimal):
        celda.number_format = "0.0"
    elif isinstance(valor, int):
        celda.number_format = "#,##0"
    elif isinstance(valor, date):
        celda.number_format = "DD-MM-YYYY"
    if isinstance(valor, _NUMERO):
        celda.alignment = Alignment(horizontal="right")


def _tabla(ws, fila: int, columnas: list[str], filas: list[list[Any]], total: list[Any] | None = None) -> int:
    """Escribe una tabla desde `fila` y devuelve la primera fila libre.

    Encabezado azul con texto blanco, todas las celdas con borde fino sobre fondo
    blanco y la fila de `total` destacada en naranja suave.
    """
    for col, titulo in enumerate(columnas, 1):
        numerica = any(isinstance(f[col - 1], _NUMERO) for f in filas if col <= len(f))
        c = ws.cell(fila, col, titulo)
        c.font = _BLANCO
        c.fill = _ENCABEZADO
        c.border = _BORDE
        c.alignment = Alignment(horizontal="right" if numerica else "left", vertical="center")
    ws.row_dimensions[fila].height = 22
    for datos in filas:
        fila += 1
        for col, valor in enumerate(datos, 1):
            c = ws.cell(fila, col)
            _celda(c, valor)
            c.border = _BORDE
        for col in range(len(datos) + 1, len(columnas) + 1):  # Borde también en las celdas vacías de la fila.
            ws.cell(fila, col).border = _BORDE
    if total:
        fila += 1
        for col, valor in enumerate(total, 1):
            c = ws.cell(fila, col)
            _celda(c, valor)
            c.font = Font(bold=True, color=_TINTA)
            c.fill = _TOTAL
            c.border = _BORDE_TOTAL
        for col in range(len(total) + 1, len(columnas) + 1):  # El relleno cubre las celdas vacías del total.
            c = ws.cell(fila, col)
            c.fill = _TOTAL
            c.border = _BORDE_TOTAL
    return fila + 1


def _titulo(ws, fila: int, texto: str, nota: str, ncols: int = 5) -> int:
    """Banda azul con el nombre del reporte y la nota en blanco."""
    banda = PatternFill("solid", fgColor=_AZUL)
    ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=ncols)
    ws.merge_cells(start_row=fila + 1, start_column=1, end_row=fila + 1, end_column=ncols)
    for f in (fila, fila + 1):
        for col in range(1, ncols + 1):
            ws.cell(f, col).fill = banda
    c = ws.cell(fila, 1, texto)
    c.font = Font(bold=True, size=15, color="FFFFFF")
    c.alignment = Alignment(vertical="center")
    n = ws.cell(fila + 1, 1, nota)
    n.font = Font(size=10, color="FFFFFF")
    n.alignment = Alignment(vertical="center")
    ws.row_dimensions[fila].height = 28
    ws.row_dimensions[fila + 1].height = 18
    return fila + 3


def _listado(ws, titulo: str, nota: str, columnas: list[str], filas: list[list[Any]], anchos: list[int]) -> None:
    """Hoja de una sola tabla larga: encabezado fijo y filtros de Excel en cada columna."""
    fila = _titulo(ws, 1, titulo, nota, ncols=len(columnas))
    fin = _tabla(ws, fila, columnas, filas)
    ws.freeze_panes = ws.cell(fila + 1, 1)
    ws.auto_filter.ref = f"A{fila}:{get_column_letter(len(columnas))}{max(fila, fin - 1)}"
    _anchos(ws, anchos)


def _anchos(ws, anchos: list[int]) -> None:
    for col, ancho in enumerate(anchos, 1):
        ws.column_dimensions[get_column_letter(col)].width = ancho


def _guardar(wb: Workbook) -> bytes:
    for ws in wb:
        ws.sheet_view.showGridLines = False
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _parte(parte: int, total: int) -> float | None:
    return parte / total if total else None


def _hoy() -> str:
    return f"Generado el {_fecha(datetime.now())}"


def generar_excel(datos: dict[str, Any]) -> bytes:
    """`datos` es la respuesta de GET /admin/estadisticas."""
    r, anio, mes = datos["resumen"], datos["anio"], datos.get("mes")
    # Nombre del período: «2026» o «diciembre de 2026». Con mes, la actividad va por día.
    periodo = f"{MESES[mes - 1]} de {anio}" if mes else str(anio)
    hoja = f"{MESES[mes - 1].capitalize()} {anio}" if mes else str(anio)
    filtros = datos.get("filtros") or {}
    alcance = " · ".join(filter(None, (
        f"Región: {filtros['region']}" if filtros.get("region") else "",
        f"Organización: {filtros['organizacion']}" if filtros.get("organizacion") else "",
    ))) or "Todas las regiones y organizaciones"
    wb = Workbook()

    ws = wb.active
    ws.title = "Resumen"
    fila = _titulo(
        ws, 1, "Plataforma Nacional de Voluntariado INJUV",
        f"Totales acumulados de toda la plataforma, sin filtros · {_hoy()}",
    )
    _tabla(ws, fila, ["Indicador", "Total", "De los cuales", "Cantidad", "% del total"], [
        ["Usuarios registrados", r["usuarios"], "Voluntarios", r["voluntarios"], _parte(r["voluntarios"], r["usuarios"])],
        ["Organizaciones", r["organizaciones"]],
        ["Voluntariados", r["oportunidades"], "Con convocatoria abierta", r["oportunidades_abiertas"],
         _parte(r["oportunidades_abiertas"], r["oportunidades"])],
        ["Postulaciones", r["postulaciones"], "Seleccionadas", r["seleccionados"],
         _parte(r["seleccionados"], r["postulaciones"])],
        ["Horas de voluntariado", r["horas_voluntariado"]],
        ["Noticias publicadas", r["noticias"]],
        ["Documentos en Biblioteca", r["documentos_biblioteca"], "Por revisar", r["biblioteca_pendientes"],
         _parte(r["biblioteca_pendientes"], r["documentos_biblioteca"])],
        ["Documentos en Academia", r["documentos_academia"]],
        ["Solicitudes de organización pendientes", r["solicitudes_pendientes"]],
    ])
    _anchos(ws, [42, 24, 28, 24, 24])

    # Los usuarios no pertenecen a una organización: con ese filtro la columna no aplica.
    series = [(titulo, datos[clave]) for titulo, clave in (
        ("Nuevos usuarios", "usuarios_por_mes"),
        ("Voluntariados creados", "oportunidades_por_mes"),
        ("Postulaciones", "postulaciones_por_mes"),
    ) if datos[clave] is not None]
    ws = wb.create_sheet(f"Actividad {hoja}")
    ws.sheet_properties.tabColor = _AZUL
    fila = _titulo(
        ws, 1, f"Actividad {'diaria de' if mes else 'mensual'} {periodo}",
        f"Registros creados cada {'día' if mes else 'mes'} de {periodo} · {alcance}",
        ncols=1 + len(series),
    )
    _tabla(
        ws, fila, ["Día" if mes else "Mes", *(t for t, _ in series)],
        [[f"{i + 1} de {MESES[mes - 1]}" if mes else MESES[i].capitalize(), *(s[i]["cantidad"] for _, s in series)]
         for i in range(len(series[0][1]))],
        ["Total", *(sum(m["cantidad"] for m in s) for _, s in series)],
    )
    ws.freeze_panes = ws.cell(fila + 1, 2)
    _anchos(ws, [42, 24, 24, 24])

    ws = wb.create_sheet(f"Distribución {hoja}")
    ws.sheet_properties.tabColor = "FF0000"
    total_ops = sum(m["cantidad"] for m in datos["oportunidades_por_mes"])
    total_post = sum(m["cantidad"] for m in datos["postulaciones_por_mes"])
    fila = _titulo(ws, 1, f"Distribución {periodo}",
                   f"Cada porcentaje es la parte del total de registros creados en {periodo} · {alcance}",
                   ncols=3)
    for nombre, cantidad, serie, base, con_total in (
        ("Área del voluntariado", "Voluntariados", datos["oportunidades_por_area"], total_ops, True),
        ("Estado de la postulación", "Postulaciones", datos["postulaciones_por_estado"], total_post, True),
        # Solo las organizaciones con más voluntariados: no suman el total, así que no lleva fila de total.
        ("Organizaciones más activas", "Voluntariados", datos["oportunidades_por_organizacion"], total_ops, False),
    ):
        filas = [[d["label"], d["cantidad"], _parte(d["cantidad"], base)] for d in serie] or [["Sin registros", 0]]
        fila = _tabla(ws, fila, [nombre, cantidad, "% del total"], filas,
                      ["Total", base, 1.0] if con_total and base else None) + 1
    _anchos(ws, [42, 24, 24])
    return _guardar(wb)


def generar_excel_organizaciones(filas: list[tuple[Organizacion, int, Any]], region: str | None) -> bytes:
    """`filas`: (organización, voluntariados creados, usuario administrador o None)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Organizaciones"
    _listado(
        ws, "Organizaciones registradas",
        f"{len(filas)} organizaciones · {f'Región: {region}' if region else 'Todas las regiones'} · {_hoy()}",
        ["ID", "Nombre", "RUT", "Correo de contacto", "Teléfono", "Región", "Provincia", "Comuna", "Área de trabajo",
         "Administrador", "Correo del administrador", "Voluntariados creados", "Fecha de creación", "Descripción"],
        [[
            o.id, o.nombre or "", _rut_formateado(o.rut), o.email_contacto or "", o.telefono_contacto or "",
            o.region or "", o.ciudad or "", o.comuna or "", o.area_trabajo or "",
            serializers.nombre_completo(admin) if admin else "Sin administrador", (admin.email or "") if admin else "",
            n, o.fecha_creacion, o.descripcion or "",
        ] for o, n, admin in filas],
        [8, 36, 16, 32, 18, 26, 20, 20, 24, 30, 32, 22, 18, 60],
    )
    return _guardar(wb)


def generar_excel_impacto(org: Organizacion, filas: list[tuple[Any, Any, Any]], periodo: str | None = None) -> bytes:
    """`filas`: (postulación, voluntariado, usuario o None) de los voluntariados de la organización;
    `periodo` nombra el mes al que se acotaron, si se acotaron."""
    alcance = f"Postulaciones recibidas en {periodo}" if periodo else "Todo el historial"
    participan = [p for p, _, _ in filas if p.estado == "Seleccionado" and not rechazo_participacion(p)]
    notas = [Decimal(p.calificacion_org) for p, _, _ in filas if p.calificacion_org is not None]
    wb = Workbook()

    ws = wb.active
    ws.title = "Resumen"
    fila = _titulo(ws, 1, f"Reporte de impacto · {org.nombre or 'Organización'}", f"{alcance} · {_hoy()}", ncols=2)
    _tabla(ws, fila, ["Indicador", "Total"], [
        ["Voluntariados con postulaciones", len({op.id for _, op, _ in filas})],
        ["Postulaciones recibidas", len(filas)],
        ["Voluntarios seleccionados que participan", len(participan)],
        ["Horas de voluntariado registradas", sum(p.horas_voluntariado or 0 for p in participan)],
        ["Certificados emitidos", sum(1 for p, _, _ in filas if p.tiene_certificado)],
        ["Calificación promedio a voluntarios (1 a 5)", sum(notas) / len(notas) if notas else "Sin evaluaciones"],
    ])
    ws.cell(fila + 8, 1, "Las horas cuentan solo a seleccionados que no declinaron su participación.").font = Font(color=_GRIS)
    _anchos(ws, [48, 24])

    ws = wb.create_sheet("Detalle")
    _listado(
        ws, "Postulaciones por voluntariado", f"{len(filas)} postulaciones · {alcance} · {_hoy()}",
        ["Voluntariado", "Voluntario", "Estado", "Asistencia a capacitación", "Asistencia a actividad",
         "Horas", "Calificación", "Certificado", "Fecha de postulación"],
        [[
            op.titulo or "", serializers.nombre_completo(u) if u else "Cuenta eliminada", p.estado or "",
            p.asistencia_capacitacion or "", p.asistencia_actividad or "", p.horas_voluntariado or 0,
            Decimal(p.calificacion_org) if p.calificacion_org is not None else None,
            "Sí" if p.tiene_certificado else "No", p.created_at.date() if p.created_at else None,
        ] for p, op, u in filas],
        [40, 32, 24, 26, 24, 10, 14, 14, 22],
    )
    return _guardar(wb)
