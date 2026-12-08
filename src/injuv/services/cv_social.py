"""CV personal descargable. Se compone en memoria y no se publica en almacenamiento."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from math import cos, pi, sin

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from injuv.db.models import Oportunidad, Organizacion, Postulacion, Usuario
from injuv.services.catalogo import puede_certificar_y_evaluar
from injuv.services.certificado import LOGO_PATH, _fecha, _fecha_rango, _fonts, _nombre, _rut_formateado

CELESTE = HexColor("#cdeaff")
AZUL = HexColor("#20577e")
SUAVE = HexColor("#eff7fd")
TINTA = HexColor("#0f1b2d")
GRIS = HexColor("#5b6b82")
ROJO = HexColor("#dc2626")
REGLA = HexColor("#d5dbe4")
MX = 56
W, H = A4
ANCHO = W - 2 * MX


def _estrellas(c, x, y, nota, radio):
    """Cinco estrellas vectoriales. La coordenada inicial es su borde izquierdo."""
    mitades = int((nota * 2).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    c.saveState()
    c.setFillColor(ROJO)
    c.setStrokeColor(ROJO)
    c.setLineWidth(0.7)
    for i in range(5):
        cx = x + radio + i * (2*radio + 2)
        puntos = []
        for j in range(10):
            angulo = pi / 2 + j * pi / 5
            r = radio if j % 2 == 0 else radio * 0.45
            puntos.append((cx + r*cos(angulo), y + r*sin(angulo)))
        for vertices, contorno in [(puntos, True), (puntos[:6], False)]:
            if not contorno and mitades != 2*i + 1:
                continue
            camino = c.beginPath()
            camino.moveTo(*vertices[0])
            for punto in vertices[1:]:
                camino.lineTo(*punto)
            camino.close()
            c.drawPath(camino, stroke=contorno, fill=not contorno or mitades >= 2*i + 2)
    c.restoreState()


def _lineas(texto, fuente, tam, ancho=ANCHO, limite=None, sufijo="…"):
    """Ajuste por ancho real, incluso para correos o palabras sin espacios."""
    lineas = []
    for parrafo in (texto or "").strip().splitlines():
        linea = ""
        for palabra in parrafo.split():
            candidata = f"{linea} {palabra}" if linea else palabra
            if stringWidth(candidata, fuente, tam) <= ancho:
                linea = candidata
                continue
            if linea:
                lineas.append(linea)
            if limite and len(lineas) >= limite:
                lineas.append(palabra)
                linea = ""
                break
            if stringWidth(palabra, fuente, tam) <= ancho:
                linea = palabra
                continue
            linea = ""
            for letra in palabra:
                if stringWidth(linea + letra, fuente, tam) > ancho:
                    lineas.append(linea)
                    linea = ""
                linea += letra
        if linea:
            lineas.append(linea)
        if limite and len(lineas) > limite:
            break
    if limite and len(lineas) > limite:
        lineas = lineas[:limite]
        fin = lineas[-1].rstrip()
        while stringWidth(fin + sufijo, fuente, tam) > ancho:
            fin = fin[:-1]
        lineas[-1] = fin + sufijo
    return lineas


def generar_cv_social(db: Session, usuario: Usuario) -> bytes:
    filas = db.execute(
        select(Postulacion, Oportunidad, Organizacion)
        .outerjoin(Oportunidad, Oportunidad.id == Postulacion.oportunidad_id)
        .outerjoin(Organizacion, Organizacion.id == Oportunidad.organizacion_id)
        .where(Postulacion.usuario_id == usuario.id)
        .order_by(Oportunidad.fecha_inicio_voluntariado.desc().nullslast(), Postulacion.id.desc())
    ).all()
    horas = [p.horas_voluntariado or 0 for p, op, _ in filas
             if p.tiene_certificado or puede_certificar_y_evaluar(p, op)]
    notas = [p.calificacion_org for p, _, _ in filas if p.calificacion_org is not None]
    historial = [(p, op, org) for p, op, org in filas if op is not None and (
        p.tiene_certificado or (p.asistencia_actividad or "").strip().casefold() in {"si", "sí", "presente"}
    )]
    regular, bold, italic = _fonts()
    buf = BytesIO()
    c = Canvas(buf, pagesize=A4)
    nombre = _nombre(usuario)
    c.setTitle("CV Social")
    c.setAuthor(nombre)
    emitido = datetime.now()
    codigo = f"{usuario.id}-{emitido:%Y%m%d%H%M%S}"

    def estilo(fuente, tam, color):
        c.setFont(fuente, tam)
        c.setFillColor(color)

    def regla(y):
        c.setStrokeColor(REGLA)
        c.setLineWidth(0.7)
        c.line(MX, y, W-MX, y)

    def bandas():
        c.setFillColor(CELESTE)
        c.rect(0, H-8, W, 8, stroke=0, fill=1)

    def cerrar_pagina():
        regla(58)
        # Formulario diferido: el total de páginas se conoce al terminar el historial.
        c.doForm(f"pie{c.getPageNumber()}")
        c.showPage()

    def continuar():
        cerrar_pagina()
        bandas()
        estilo(regular, 8.5, GRIS)
        y = H-45
        for linea in _lineas(f"CV Social — {nombre}", regular, 8.5):
            c.drawString(MX, y, linea)
            y -= 12
        return y - 19

    bandas()
    top = H-32
    if LOGO_PATH.is_file():
        logo = ImageReader(str(LOGO_PATH))
        iw, ih = logo.getSize()
        c.drawImage(logo, MX, top-32, width=32*iw/ih, height=32, mask="auto")
    estilo(bold, 11, TINTA)
    c.drawRightString(W-MX, top-10, "Plataforma Nacional de Voluntariado")
    estilo(regular, 8.5, GRIS)
    c.drawRightString(W-MX, top-25, f"Emitido el {_fecha(emitido)}")
    ancho_nombre = ANCHO * 0.68 - 24
    tam = 24
    while tam > 16 and stringWidth(nombre, bold, tam) > ancho_nombre:
        tam -= 1
    nacimiento = usuario.fecha_nacimiento
    edad = (emitido.year - nacimiento.year - ((emitido.month, emitido.day) < (nacimiento.month, nacimiento.day))
            if nacimiento else None)
    identidad = " · ".join(filter(None, (f"RUT {_rut_formateado(usuario.rut)}" if usuario.rut else "",
                                         f"{edad} años" if edad is not None else "")))
    ubicacion = ", ".join(filter(None, (usuario.comuna, usuario.region)))
    contacto = " · ".join(filter(None, (usuario.email, usuario.telefono, ubicacion)))
    lineas = [(linea, fuente, size) for valor, fuente, size in
              ((nombre, bold, tam), (identidad, regular, 9), (contacto, regular, 9))
              for linea in _lineas(valor, fuente, size, ancho_nombre)]
    inicio = top-44
    alto = max(101, 45 + sum(size*1.4 for _, _, size in lineas))
    c.setFillColor(CELESTE)
    c.rect(MX, inicio-alto, ANCHO, alto, stroke=0, fill=1)
    estilo(bold, 9, AZUL)
    c.drawString(MX+14, inicio-20, "PORTAFOLIO DE VOLUNTARIADO")
    y = inicio-30
    for linea, fuente, size in lineas:
        estilo(fuente, size, TINTA)
        c.drawString(MX+14, y-size, linea)
        y -= size*1.4
    total = sum(horas) if horas else (usuario.hora_voluntariado or 0)
    cx = W-MX-ANCHO*0.16
    estilo(bold, 29, AZUL)
    c.drawCentredString(cx, inicio-alto/2, str(total))
    estilo(regular, 9, AZUL)
    c.drawCentredString(cx, inicio-alto/2-16, "horas de voluntariado")
    y = inicio-alto-24
    estilo(bold, 11, AZUL)
    etiqueta = "oportunidad realizada" if len(historial) == 1 else "oportunidades realizadas"
    c.drawString(MX, y, f"{len(historial)} {etiqueta}")
    x_nota = MX + ANCHO/2
    if notas:
        promedio = sum(notas) / len(notas)
        nota = str(promedio.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)).replace(".", ",")
        ancho_estrellas = 68  # 5 diámetros de 12 pt y 4 espacios de 2 pt.
        _estrellas(c, x_nota, y+3, promedio, 6)
        estilo(bold, 12, AZUL)
        c.drawString(x_nota + ancho_estrellas + 8, y, nota)
        estilo(regular, 8.5, GRIS)
        etiqueta = "promedio de 1 evaluación" if len(notas) == 1 else f"promedio de {len(notas)} evaluaciones"
        c.drawString(x_nota + ancho_estrellas + 14 + stringWidth(nota, bold, 12), y, etiqueta)
    else:
        estilo(regular, 8.5, GRIS)
        c.drawString(x_nota, y, "Sin evaluaciones aún")
    regla(y-10)
    y -= 30
    if usuario.acerca_de and usuario.acerca_de.strip():
        estilo(regular, 10, TINTA)
        for linea in _lineas(usuario.acerca_de, regular, 10, limite=6):
            c.drawString(MX, y, linea)
            y -= 14
        y -= 8

    resenas = []
    for i, (p, op, org) in enumerate(historial):
        entidad = org.nombre if org and org.nombre else ""
        horas_fila = f" · {p.horas_voluntariado} h" if p.horas_voluntariado is not None else ""
        detalle = " · ".join(filter(None, (op.titulo if entidad else "", _fecha_rango(op))))
        filas_op = [("Oportunidades realizadas", bold, 12, AZUL)] if not i else []
        for texto, fuente, size, color in (((entidad or op.titulo) + horas_fila, bold, 10, TINTA),
                                            (detalle, regular, 9.5, GRIS)):
            filas_op.extend((linea, fuente, size, color) for linea in _lineas(texto, fuente, size))
        alto = sum(size+4 for _, _, size, _ in filas_op) + (12 if p.calificacion_org is not None else 0) + 7
        if y-alto < 65:
            y = continuar()
        for linea, fuente, size, color in filas_op:
            estilo(fuente, size, color)
            c.drawString(MX, y, linea)
            y -= size+4
        if p.calificacion_org is not None:
            _estrellas(c, MX, y+3, p.calificacion_org, 4)
            y -= 12
        y -= 7
        if p.resena_org_publica is not False and (p.resena_org_sobre_voluntario or "").strip():
            resenas.append((p, entidad or op.titulo))

    ancho_tarjeta = (ANCHO-12)/2
    for i in range(0, len(resenas), 2):
        tarjetas = []
        for p, entidad in resenas[i:i+2]:
            cita = _lineas(f"«{p.resena_org_sobre_voluntario.strip()}»", italic, 9.5,
                           ancho_tarjeta-22, limite=3, sufijo="…»")
            firma = _lineas(entidad, bold, 8.5, ancho_tarjeta-22)
            tarjetas.append((cita, firma, p.calificacion_org))
        alto = max(18 + 14*len(cita) + 12*len(firma) + (14 if nota is not None else 0)
                   for cita, firma, nota in tarjetas)
        if y-alto-30 < 65:
            y = continuar()
        if i == 0:
            estilo(bold, 12, AZUL)
            c.drawString(MX, y, "Reseñas recibidas")
            y -= 10
        for j, (cita, firma, nota) in enumerate(tarjetas):
            x = MX+j*(ancho_tarjeta+12)
            c.setFillColor(SUAVE)
            c.rect(x, y-alto, ancho_tarjeta, alto, fill=1, stroke=0)
            base = y-16
            estilo(italic, 9.5, TINTA)
            for linea in cita:
                c.drawString(x+11, base, linea)
                base -= 14
            estilo(bold, 8.5, AZUL)
            for linea in firma:
                c.drawString(x+11, base, linea)
                base -= 12
            if nota is not None:
                _estrellas(c, x+11, base+1, nota, 4)
        y -= alto+12

    # Reserva 48 pt en blanco para firmar a mano por encima de la línea.
    y_firma = 94
    if y < y_firma + 48:
        continuar()
    ancho_firma = 160
    derecha = W - MX
    c.setLineWidth(0.7)
    c.setStrokeColor(GRIS)
    c.line(derecha - ancho_firma, y_firma, derecha, y_firma)
    estilo(regular, 9, GRIS)
    c.drawCentredString(derecha - ancho_firma / 2, y_firma - 14, "Firma INJUV")

    paginas = c.getPageNumber()
    cerrar_pagina()
    for n in range(1, paginas + 1):
        c.beginForm(f"pie{n}")
        estilo(italic, 7.5, GRIS)
        c.drawRightString(W-MX, 42, "Documento emitido electrónicamente por la Plataforma Nacional")
        c.drawRightString(W-MX, 30, f"de Voluntariado INJUV · Código {codigo}   pág. {n}/{paginas}")
        c.endForm()
    c.save()
    return buf.getvalue()
