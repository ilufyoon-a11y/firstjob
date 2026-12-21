"""Generación del PDF de actividad (diseño pastel)."""
from datetime import datetime
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import ajustes
from ajustes import DIAS_ES
from utilidades import formatear_duracion, sanitizar_texto_pdf

# --- Paleta pastel ---
CREMA = colors.HexColor("#FAF6FC")
MAUVE = colors.HexColor("#B4A9D2")
MAUVE_OSCURO = colors.HexColor("#6C5B7B")
TEXTO_PDF = colors.HexColor("#4A3F5C")
PALETA_PERSONAS = [
    colors.HexColor("#F6EAF3"),  # rosa pastel
    colors.HexColor("#E4D6E9"),  # lila claro
    colors.HexColor("#D7CEDB"),  # gris lavanda
    colors.HexColor("#EFDAF6"),  # orquídea claro
]


# --- Piezas del diseño ---

def _color_persona(clave, claves_ordenadas):
    return PALETA_PERSONAS[claves_ordenadas.index(clave) % len(PALETA_PERSONAS)]


def _pill(col1, col2, color_fondo, color_texto, negrita=False, ancho1=3.3, ancho2=2.2):
    """Fila redondeada con un texto a la izquierda y otro a la derecha."""
    fuente = "Helvetica-Bold" if negrita else "Helvetica"
    t = Table([[col1, col2]], colWidths=[ancho1 * inch, ancho2 * inch])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), color_fondo),
        ("ROUNDEDCORNERS", [10, 10, 10, 10]),
        ("TEXTCOLOR", (0, 0), (-1, -1), color_texto),
        ("FONTNAME", (0, 0), (-1, -1), fuente),
        ("FONTSIZE", (0, 0), (-1, -1), 10.5),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
        ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("RIGHTPADDING", (1, 0), (1, 0), 14),
    ]))
    return t


def _encabezado_dia(texto):
    t = Table([[texto]], colWidths=[5.5 * inch])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), MAUVE_OSCURO),
        ("ROUNDEDCORNERS", [10, 10, 10, 10]),
        ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10.5),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
    ]))
    return t


def _fondo_y_pie(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(CREMA)
    canvas.rect(0, 0, letter[0], letter[1], fill=1, stroke=0)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MAUVE)
    generado = datetime.now(ajustes.zona()).strftime("%d/%m/%Y %H:%M")
    canvas.drawString(0.75 * inch, 0.45 * inch, f"Generado el {generado}")
    canvas.drawRightString(letter[0] - 0.75 * inch, 0.45 * inch, f"Página {doc.page}")
    canvas.restoreState()


# --- PDF ---

def generar_pdf_general(filas) -> bytes:
    """`filas`: [(fecha, nombre, username, total_segundos)]. Devuelve el PDF en bytes."""
    por_dia = {}      # fecha -> [(clave, etiqueta, segundos)]
    totales = {}      # clave -> segundos del periodo
    etiquetas = {}    # clave -> texto a mostrar
    for fecha, nombre, username, total_segundos in filas:
        nombre = sanitizar_texto_pdf(nombre)
        etiqueta = f"@{sanitizar_texto_pdf(username)}" if username else nombre
        clave = username.lower() if username else nombre
        por_dia.setdefault(fecha, []).append((clave, etiqueta, int(total_segundos)))
        totales[clave] = totales.get(clave, 0) + int(total_segundos)
        etiquetas[clave] = etiqueta

    claves_ordenadas = sorted(totales)

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter,
        topMargin=0.9 * inch, bottomMargin=0.9 * inch,
        leftMargin=0.75 * inch, rightMargin=0.75 * inch,
    )
    estilos = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle("Titulo", parent=estilos["Title"], fontName="Times-Bold",
                                   textColor=MAUVE_OSCURO, fontSize=28, spaceAfter=0, alignment=TA_LEFT)
    estilo_seccion = ParagraphStyle("Seccion", parent=estilos["Normal"], fontName="Helvetica-Bold",
                                    textColor=MAUVE_OSCURO, fontSize=12, spaceBefore=6, spaceAfter=10)

    elementos = [Paragraph("Reporte de Actividad", estilo_titulo)]

    # Resumen del periodo
    elementos.append(Paragraph("RESUMEN DEL PERIODO", estilo_seccion))
    for clave, seg in sorted(totales.items(), key=lambda x: x[1], reverse=True):
        color = _color_persona(clave, claves_ordenadas)
        elementos.append(_pill(etiquetas[clave], formatear_duracion(seg), color, TEXTO_PDF, negrita=True))
        elementos.append(Spacer(1, 6))

    elementos.append(Spacer(1, 6))
    elementos.append(_pill("Total general", formatear_duracion(sum(totales.values())),
                           MAUVE, colors.white, negrita=True))
    elementos.append(Spacer(1, 28))

    # Detalle por día
    elementos.append(Paragraph("DETALLE POR DÍA", estilo_seccion))
    for fecha, personas in por_dia.items():
        elementos.append(_encabezado_dia(f"{DIAS_ES[fecha.weekday()]} {fecha.strftime('%d/%m/%Y')}"))
        elementos.append(Spacer(1, 5))

        total_dia = 0
        for clave, etiqueta, seg in personas:
            color = _color_persona(clave, claves_ordenadas)
            elementos.append(_pill(etiqueta, formatear_duracion(seg), color, TEXTO_PDF))
            elementos.append(Spacer(1, 4))
            total_dia += seg

        elementos.append(_pill("Total del día", formatear_duracion(total_dia), CREMA, MAUVE_OSCURO, negrita=True))
        elementos.append(Spacer(1, 18))

    doc.build(elementos, onFirstPage=_fondo_y_pie, onLaterPages=_fondo_y_pie)
    return buffer.getvalue()
