"""
Generación del PDF del memorándum a partir de la copia guardada (snapshot).
No depende de Django: recibe todo por parámetros.

Formato por defecto: hoja carta con UNA copia. (El formato 'oficio' con dos copias por
hoja sigue disponible en esta función, pero el sistema ya no lo ofrece.)
Cada copia lleva su propio QR y el código de verificación.

Firma:
  firma_tipo 'manuscrita'  -> deja un espacio en blanco para firmar a mano.
  firma_tipo 'electronica' -> sello de firma (si `firma` viene) o «pendiente de firma».
"""
import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm, inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Frame, Image, KeepInFrame, Paragraph, Spacer, Table, TableStyle

PAGINAS = {
    'carta':  (8.5 * inch, 11 * inch),
    'oficio': (8.5 * inch, 14 * inch),
}


# ── Utilidades de texto ───────────────────────────────────────────
def _md(texto):
    """Escapa el texto y convierte **negrita**. Evita que el usuario inyecte marcado."""
    t = escape(texto or '')
    t = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t, flags=re.S)
    return t.replace('\n', '<br/>')


def _espaciado(texto):
    """'POLICÍA BOLIVIANA' -> 'P O L I C Í A   B O L I V I A N A'"""
    nb = '\u00a0'      # espacios duros: un <Paragraph> colapsa los espacios normales repetidos
    return (nb * 3).join(nb.join(palabra) for palabra in texto.split())


def _estilos():
    base = dict(fontName='Helvetica', fontSize=10, leading=13.5)
    return {
        'enc':    ParagraphStyle('enc', fontName='Helvetica-BoldOblique', fontSize=6.5, leading=8, alignment=TA_CENTER),
        'titulo': ParagraphStyle('titulo', fontName='Helvetica', fontSize=15, leading=18, alignment=TA_CENTER),
        'bloque': ParagraphStyle('bloque', **base),
        'bloque_b': ParagraphStyle('bloque_b', fontName='Helvetica-Bold', fontSize=10, leading=13.5),
        'ref':    ParagraphStyle('ref', fontName='Helvetica-Bold', fontSize=10, leading=13.5, alignment=TA_RIGHT,
                                 spaceBefore=4, spaceAfter=4),
        'saludo': ParagraphStyle('saludo', spaceAfter=5, **base),
        'cuerpo': ParagraphStyle('cuerpo', alignment=TA_JUSTIFY, firstLineIndent=1.4 * cm, spaceAfter=6, **base),
        'lema':   ParagraphStyle('lema', fontName='Helvetica-BoldOblique', fontSize=9, leading=11,
                                 alignment=TA_CENTER, spaceBefore=4),
        'nombre': ParagraphStyle('nombre', fontName='Helvetica-Oblique', fontSize=9.5, leading=12, alignment=TA_CENTER),
        'cargo':  ParagraphStyle('cargo', fontName='Helvetica-Bold', fontSize=9.5, leading=12, alignment=TA_CENTER),
        'sello':  ParagraphStyle('sello', fontName='Helvetica', fontSize=6.8, leading=8.6, alignment=TA_CENTER,
                                 textColor=colors.Color(0.2, 0.2, 0.2)),
        'pendiente': ParagraphStyle('pendiente', fontName='Helvetica-Oblique', fontSize=7.5, leading=10,
                                    alignment=TA_CENTER, textColor=colors.Color(0.55, 0.35, 0.0)),
        'pie':    ParagraphStyle('pie', fontName='Helvetica', fontSize=8, leading=10, alignment=TA_LEFT),
    }


# ── QR ────────────────────────────────────────────────────────────
def _dibujar_qr(c, url, x, y, lado):
    w = QrCodeWidget(url, barLevel='M')
    x1, y1, x2, y2 = w.getBounds()
    d = Drawing(lado, lado, transform=[lado / (x2 - x1), 0, 0, lado / (y2 - y1), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, x, y)


# ── Contenido de una copia ────────────────────────────────────────
def _historia(snap, ancho, escudo_path, firma=None, firma_imagen=None):
    st = _estilos()
    s = []

    # Encabezado: escudo + líneas institucionales (arriba a la izquierda)
    filas = []
    if escudo_path:
        filas.append([Image(escudo_path, width=1.1 * cm, height=1.13 * cm)])
    lineas = snap.get('encabezado', [])
    for i, linea in enumerate(lineas):
        texto = _espaciado(linea) if i < 2 else linea
        filas.append([Paragraph(_md(texto), st['enc'])])
    if filas:
        t = Table(filas, colWidths=[8.6 * cm], hAlign='LEFT')
        t.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                               ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
                               ('ALIGN', (0, 0), (-1, -1), 'CENTER')]))
        s.append(t)
    s.append(Spacer(1, 4))

    s.append(Paragraph('<u>' + _espaciado('MEMORANDUM') + '</u>', st['titulo']))
    s.append(Spacer(1, 6))

    # Bloque de dos columnas (origen a la izquierda, destinatario a la derecha)
    d = snap['destinatario']
    filas = [
        ['', Paragraph(_md(d['tratamiento']), st['bloque'])],
        [Paragraph(_md(snap.get('seccion', '')), st['bloque']),
         Paragraph(_md(f"{d['grado']} {d['nombre']}"), st['bloque'])],
        [Paragraph(f"Nº {_md(snap['numero'])}", st['bloque']),
         Paragraph(_md(d.get('cargo', '')), st['bloque_b'])],
        [Paragraph(f"{_md(snap.get('ciudad', ''))}, {_md(snap['fecha_texto'])}", st['bloque']),
         Paragraph('<u>Presente</u>. -', st['bloque'])],
    ]
    mitad = ancho / 2
    t = Table(filas, colWidths=[mitad, mitad], hAlign='LEFT')
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (1, 0), (1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 1), ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ('LINEAFTER', (0, 1), (0, 3), 0.8, colors.black),
        ('LINEBELOW', (0, 3), (-1, 3), 0.8, colors.black),
    ]))
    s.append(t)

    s.append(Paragraph(f"REF.: {_md(snap['referencia'])}", st['ref']))
    s.append(Paragraph(_md(snap['saludo']), st['saludo']))
    for p in snap['parrafos']:
        s.append(Paragraph(_md(p), st['cuerpo']))

    s.append(Paragraph(f"“{_md(snap['lema'])}”", st['lema']))
    if snap.get('firma_tipo') == 'electronica':
        if firma:                                       # imagen de la firma + sello de firma electrónica
            if firma_imagen:
                ancho_px, alto_px = ImageReader(BytesIO(firma_imagen)).getSize()
                escala = min(5.5 * cm / ancho_px, 1.9 * cm / alto_px)
                s.append(Spacer(1, 0.2 * cm))
                s.append(Image(BytesIO(firma_imagen), width=ancho_px * escala, height=alto_px * escala, mask='auto'))
            sello = Table([
                [Paragraph('<b>FIRMADO ELECTRÓNICAMENTE</b>', st['sello'])],
                [Paragraph(_md(firma['fecha_texto']), st['sello'])],
                [Paragraph(f"Sello de firma: {_md(firma['sello'])}", st['sello'])],
            ], colWidths=[6.0 * cm])
            sello.setStyle(TableStyle([
                ('BOX', (0, 0), (-1, -1), 0.6, colors.Color(0.45, 0.45, 0.45)),
                ('TOPPADDING', (0, 0), (-1, -1), 1.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
            ]))
            s.append(Spacer(1, 0.3 * cm))
            s.append(sello)
            s.append(Spacer(1, 0.2 * cm))
        else:
            s.append(Spacer(1, 0.5 * cm))
            s.append(Paragraph('(pendiente de firma electrónica)', st['pendiente']))
            s.append(Spacer(1, 0.5 * cm))
    else:
        s.append(Spacer(1, 1.9 * cm))                   # espacio en blanco para firmar a mano
    f = snap['firmante']
    if f.get('nombre'):
        s.append(Paragraph(_md(f['nombre']), st['nombre']))
    for linea in (f.get('cargo') or '').split('\n'):
        if linea.strip():
            s.append(Paragraph(_md(linea.strip()), st['cargo']))

    pie = [snap.get('iniciales', '')]
    if snap.get('cc_arch'):
        pie.append('Cc. Arch.')
    pie = [x for x in pie if x]
    if pie:
        s.append(Spacer(1, 6))
        s.append(Paragraph('<br/>'.join(_md(x) for x in pie), st['pie']))
    return s


def _dibujar_copia(c, snap, x, y, w, h, codigo, sello, url, escudo_path, marca, firma, firma_imagen=None):
    franja = 2.1 * cm            # zona inferior reservada al QR y al texto de verificación
    historia = _historia(snap, w, escudo_path, firma, firma_imagen)
    kif = KeepInFrame(w, h - franja, historia, mode='shrink', hAlign='LEFT', vAlign='TOP')
    marco = Frame(x, y + franja, w, h - franja, leftPadding=0, rightPadding=0,
                  topPadding=0, bottomPadding=0, showBoundary=0)
    marco.addFromList([kif], c)

    # QR + texto de verificación
    lado = 1.9 * cm
    _dibujar_qr(c, url, x + w - lado, y + 0.1 * cm, lado)
    c.setStrokeColor(colors.Color(0.6, 0.6, 0.6))
    c.setLineWidth(0.4)
    c.line(x, y + franja - 0.1 * cm, x + w, y + franja - 0.1 * cm)
    c.setFillColor(colors.Color(0.25, 0.25, 0.25))
    c.setFont('Helvetica-Bold', 6.8)
    c.drawString(x, y + 1.45 * cm, 'DOCUMENTO CON VERIFICACIÓN DIGITAL')
    c.setFont('Helvetica', 6.8)
    c.drawString(x, y + 1.05 * cm, f'Código: {codigo}     Sello: {sello}')
    c.drawString(x, y + 0.65 * cm, 'Escanee el código QR o ingrese a:')
    c.drawString(x, y + 0.27 * cm, url_corta(url))
    c.setFillColor(colors.black)

    if marca:
        c.saveState()
        c.setFillColor(colors.red if marca == 'ANULADO' else colors.Color(0.9, 0.5, 0.0))
        c.setFillAlpha(0.18)
        c.setFont('Helvetica-Bold', 70 if marca == 'ANULADO' else 58)
        c.translate(x + w / 2, y + h / 2)
        c.rotate(30)
        c.drawCentredString(0, 0, marca)
        c.restoreState()


def url_corta(url):
    return re.sub(r'^https?://', '', url)


# ── API ───────────────────────────────────────────────────────────
def generar_pdf(snap, codigo, sello, url, formato='carta', marca=None, firma=None, firma_imagen=None,
                escudo_path=None, titulo=None):
    """
    Devuelve los bytes del PDF. `snap` es DocumentoOficial.contenido (con 'numero').
    marca: texto de marca de agua ('ANULADO', 'SIN FIRMAR') o None.
    firma: {'fecha_texto': ..., 'sello': ...} cuando el documento ya tiene firma electrónica.
    firma_imagen: bytes PNG de la firma (opcional); se estampa solo si hay `firma`.
    """
    formato = formato if formato in PAGINAS else 'carta'
    pw, ph = PAGINAS[formato]
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(pw, ph))
    c.setTitle(titulo or f"Memorándum {snap['numero']}")
    c.setAuthor('Policía Boliviana')
    c.setSubject(f'Código de verificación {codigo}')

    if formato == 'oficio':
        ml, mr = 2.0 * cm, 1.8 * cm
        w = pw - ml - mr
        mitad = ph / 2
        # copia superior e inferior
        _dibujar_copia(c, snap, ml, mitad + 0.4 * cm, w, mitad - 0.4 * cm - 0.8 * cm,
                       codigo, sello, url, escudo_path, marca, firma, firma_imagen)
        _dibujar_copia(c, snap, ml, 1.0 * cm, w, mitad - 1.0 * cm - 0.4 * cm,
                       codigo, sello, url, escudo_path, marca, firma, firma_imagen)
        c.setDash(3, 3)
        c.setStrokeColor(colors.Color(0.7, 0.7, 0.7))
        c.line(0.8 * cm, mitad, pw - 0.8 * cm, mitad)       # línea de corte
        c.setDash()
    else:
        ml = mr = 2.5 * cm
        _dibujar_copia(c, snap, ml, 1.5 * cm, pw - ml - mr, ph - 3.0 * cm,
                       codigo, sello, url, escudo_path, marca, firma, firma_imagen)
    c.showPage()
    c.save()
    return buf.getvalue()
