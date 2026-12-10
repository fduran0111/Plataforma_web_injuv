"""Genera el certificado estándar de participación (formato INJUV, una página horizontal).

Diseño sobrio alineado con la identidad del Gobierno de Chile: tipografía Bitstream Vera
(incluida en reportlab) y banda tricolor.
"""
from __future__ import annotations

import textwrap
from datetime import datetime
from io import BytesIO
from pathlib import Path

from injuv.config import PROJECT_ROOT
from injuv.db.models import Oportunidad, Organizacion, Postulacion, Usuario

LOGO_PATH = PROJECT_ROOT / "frontend-react" / "public" / "logo-injuv.png"

MESES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def _fecha(dt: datetime | None) -> str:
    return f"{dt.day} de {MESES[dt.month - 1]} de {dt.year}" if dt else ""


def _fecha_rango(op: Oportunidad) -> str:
    if op.fecha_inicio_voluntariado and op.fecha_fin_voluntariado:
        if op.fecha_inicio_voluntariado == op.fecha_fin_voluntariado:
            return f"el día {_fecha(op.fecha_inicio_voluntariado)}"
        return f"entre el {_fecha(op.fecha_inicio_voluntariado)} y el {_fecha(op.fecha_fin_voluntariado)}"
    return ""


def _rut_formateado(rut: str | None) -> str:
    d = "".join(c for c in (rut or "") if c.isdigit() or c.lower() == "k").upper()
    if len(d) < 2:
        return rut or ""
    cuerpo, dv = d[:-1], d[-1]
    return f"{int(cuerpo):,}-{dv}".replace(",", ".")



def _nombre(voluntario: Usuario) -> str:
    return f"{(voluntario.nombre or '').strip()} {(voluntario.apellido or '').strip()}".strip() or "Voluntario/a"


def _detalle_certificado(p: Postulacion, op: Oportunidad, org: Organizacion | None, voluntario: Usuario, emitido_en: datetime | None) -> dict:
    emitido = emitido_en or datetime.now()
    return {
        "nombre": _nombre(voluntario),
        "rut": _rut_formateado(voluntario.rut),
        "titulo": (op.titulo or "").strip(),
        "organizacion": org.nombre if org else "",
        "fechas": _fecha_rango(op),
        # Horas de la postulación si existen; si no, las del voluntariado.
        "horas": p.horas_voluntariado or op.horas_voluntariado,
        "emitido": emitido,
    }


def _fonts() -> tuple[str, str, str]:
    """Bitstream Vera embebida en reportlab (equivalente libre a Verdana, la alternativa
    oficial del Manual de Normas Gráficas cuando gobCL no está disponible)."""
    import reportlab
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
    for nombre, archivo in (("Vera", "Vera.ttf"), ("VeraBd", "VeraBd.ttf"), ("VeraIt", "VeraIt.ttf")):
        try:
            pdfmetrics.getFont(nombre)
        except Exception:
            pdfmetrics.registerFont(TTFont(nombre, str(fonts_dir / archivo)))
    return "Vera", "VeraBd", "VeraIt"


def _lineas_centrado(c, cx: float, y: float, texto: str, font: str, size: float, color, ancho: int) -> float:
    """Escribe `texto` centrado partiendo en líneas de ~`ancho` caracteres."""
    c.setFont(font, size)
    c.setFillColor(color)
    for linea in textwrap.wrap(texto, ancho):
        c.drawCentredString(cx, y, linea)
        y -= size * 1.45
    return y


def generar_certificado(p: Postulacion, op: Oportunidad, org: Organizacion | None, voluntario: Usuario) -> bytes:
    """PDF de una página (A4 horizontal), formato institucional."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    regular, bold, italic = _fonts()
    d = _detalle_certificado(p, op, org, voluntario, None)

    w, h = landscape(A4)  # 842 x 595
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle("Certificado de participación en voluntariado")
    c.setAuthor(d["organizacion"] or "Plataforma Nacional de Voluntariado")

    azul = HexColor("#1d4ed8")
    rojo = HexColor("#dc2626")
    tinta = HexColor("#0f1b2d")
    gris = HexColor("#5b6b82")

    # Banda tricolor superior (identidad gob.cl / INJUV)
    c.setFillColor(azul)
    c.rect(0, h - 8, w, 8, stroke=0, fill=1)
    c.setFillColor(rojo)
    c.rect(0, h - 11, w, 3, stroke=0, fill=1)

    mx = 56  # margen lateral
    cx = w / 2

    # Encabezado: logo izquierda, identificación legal derecha
    y_top = h - 48
    if LOGO_PATH.is_file():
        try:
            logo = ImageReader(str(LOGO_PATH))
            iw, ih = logo.getSize()
            altura = 46
            c.drawImage(logo, mx, y_top - altura, height=altura, width=altura * iw / ih, mask="auto")
        except Exception:
            pass
    c.setFillColor(tinta)
    c.setFont(bold, 11)
    c.drawRightString(w - mx, y_top - 14, "Plataforma Nacional de Voluntariado")
    c.setFillColor(gris)
    c.setFont(regular, 8.5)
    c.drawRightString(w - mx, y_top - 29, "Instituto Nacional de la Juventud")

    # Regla + fecha de emisión
    y_regla = y_top - 52
    c.setStrokeColor(HexColor("#d5dbe4"))
    c.setLineWidth(0.7)
    c.line(mx, y_regla, w - mx, y_regla)
    c.setFillColor(gris)
    c.setFont(regular, 8.5)
    c.drawRightString(w - mx, y_regla - 13, f"Emitido el {_fecha(d['emitido'])}")

    y = y_regla - 52

    # Título
    c.setFillColor(tinta)
    c.setFont(bold, 25)
    c.drawCentredString(cx, y, "Certificado de participación en voluntariado")
    emisor = f"{d['organizacion']} certifica que" if d["organizacion"] else "Se deja constancia de que"
    y = _lineas_centrado(c, cx, y - 47, emisor, regular, 13, tinta, 77) - 19

    # Nombre del titular: el texto más grande del documento
    c.setFillColor(tinta)
    c.setFont(bold, 27)
    nombre = d["nombre"]
    size = 27
    while c.stringWidth(nombre, bold, size) > w - 2 * mx - 20 and size > 16:
        size -= 1
    c.setFont(bold, size)
    c.drawCentredString(cx, y, nombre)
    y -= 20
    if d["rut"]:
        c.setFillColor(gris)
        c.setFont(regular, 11)
        c.drawCentredString(cx, y, f"RUT {d['rut']}")
        y -= 30
    else:
        y -= 12

    # Cuerpo: programa, organización ejecutora, fechas y horas
    partes = [f"participó como voluntario/a en «{d['titulo']}»"]
    if d["fechas"]:
        partes.append(d["fechas"])
    if d["horas"]:
        partes.append(f"con un total de {d['horas']:g} horas de voluntariado")
    cuerpo = ", ".join(partes) + "."
    y = _lineas_centrado(c, cx, y, cuerpo, regular, 12, tinta, 95)

    c.line(mx, 104, w - mx, 104)

    c.setFillColor(gris)
    c.setFont(italic, 7.5)
    c.drawRightString(w - mx, 30, "Documento emitido electrónicamente por la Plataforma Nacional de Voluntariado INJUV")

    c.showPage()
    c.save()
    return buf.getvalue()


def estampar_sobre_plantilla(plantilla_pdf: bytes, p: Postulacion, op: Oportunidad, org: Organizacion | None, voluntario: Usuario) -> bytes:
    """Estampa los datos del voluntario sobre la primera página de la plantilla PDF de la organización.

    La plantilla debe ser una hoja horizontal con la zona central libre:
    el texto se dibuja centrado entre el 38% y el 72% del alto de la página.
    """
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import HexColor
    from reportlab.pdfgen import canvas

    regular, bold, _ = _fonts()

    escritor = PdfWriter(clone_from=BytesIO(plantilla_pdf))
    if not escritor.pages:
        raise ValueError("La plantilla no tiene páginas")
    pagina = escritor.pages[0]
    w = float(pagina.mediabox.width)
    h = float(pagina.mediabox.height)

    azul = HexColor("#1d4ed8")
    tinta = HexColor("#0f1b2d")
    gris = HexColor("#5b6b82")

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h))
    d = _detalle_certificado(p, op, org, voluntario, None)
    cx = w / 2
    y = h * 0.62

    c.setFillColor(tinta)
    c.setFont(bold, min(24, max(14, w / 42)))
    c.drawCentredString(cx, y, d["nombre"].upper())
    y -= h * 0.045
    if d["rut"]:
        c.setFillColor(gris)
        c.setFont(regular, 11)
        c.drawCentredString(cx, y, f"RUT {d['rut']}")
        y -= h * 0.045

    c.setFillColor(tinta)
    c.setFont(regular, 12)
    c.drawCentredString(cx, y, "participó en el voluntariado")
    y -= h * 0.04

    titulo = d["titulo"]
    c.setFillColor(azul)
    c.setFont(bold, 15)
    if len(titulo) > 70:
        corte = titulo.rfind(" ", 0, 70)
        c.drawCentredString(cx, y, f'"{titulo[:corte]}"')
        y -= h * 0.035
        c.drawCentredString(cx, y, f'"{titulo[corte:].strip()}"')
    else:
        c.drawCentredString(cx, y, f'"{titulo}"')
    y -= h * 0.045

    detalles: list[str] = []
    rango = _fecha_rango(op)
    if rango:
        detalles.append(rango)
    horas = p.horas_voluntariado or op.horas_voluntariado
    if horas:
        detalles.append(f"con un total de {horas:g} horas")
    texto = ", ".join(detalles).capitalize()
    if texto:
        c.setFillColor(tinta)
        c.setFont(regular, 11)
        if len(texto) > 90:
            corte = texto.rfind(" ", 0, 90)
            c.drawCentredString(cx, y, f"{texto[:corte]},")
            y -= h * 0.032
            c.drawCentredString(cx, y, texto[corte:].strip().rstrip(".") + ".")
        else:
            c.drawCentredString(cx, y, texto + ".")

    c.showPage()
    c.save()

    superposicion = PdfReader(BytesIO(buf.getvalue())).pages[0]
    pagina.merge_page(superposicion)

    salida = BytesIO()
    escritor.write(salida)
    return salida.getvalue()


def png_primera_pagina(pdf_bytes: bytes, escala: float = 1.6) -> bytes:
    """Rasteriza la primera página del PDF a PNG (para miniaturas en la web)."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_bytes)
    try:
        if not len(doc):
            raise ValueError("El PDF no tiene páginas")
        bitmap = doc[0].render(scale=escala)
        img = bitmap.to_pil()
        salida = BytesIO()
        img.save(salida, format="PNG", optimize=True)
        return salida.getvalue()
    finally:
        doc.close()
