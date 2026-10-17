"""
Procesamiento de la imagen de firma que sube el administrador. No depende de Django.

Se acepta una foto o escaneo (PNG/JPG/WEBP) de la firma sobre papel claro y se deja lista
para imprimir: fondo claro transparente, recortada al trazo y de tamaño acotado.
"""
from io import BytesIO

from PIL import Image, UnidentifiedImageError

MAX_BYTES = 3 * 1024 * 1024          # tamaño máximo del archivo subido
MAX_PIXELES = 20_000_000             # evita imágenes comprimidas que consumen demasiada memoria
MAX_LADO = (700, 260)                # tamaño máximo (ancho, alto) tras normalizar
FORMATOS = {'PNG', 'JPEG', 'WEBP'}
UMBRAL_BLANCO = 235                  # por encima de este brillo, el pixel se considera fondo


def normalizar_firma(datos):
    """Devuelve los bytes de un PNG con transparencia. Lanza ValueError con un mensaje legible."""
    if len(datos) > MAX_BYTES:
        raise ValueError('El archivo es demasiado grande (máximo 3 MB).')
    try:
        img = Image.open(BytesIO(datos))
        formato = img.format
        if img.width * img.height > MAX_PIXELES:
            raise ValueError('La imagen tiene demasiados píxeles; reduzca sus dimensiones e inténtelo de nuevo.')
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError('El archivo no es una imagen válida.')
    if formato not in FORMATOS:
        raise ValueError('Formato no admitido. Use PNG, JPG o WEBP.')

    if img.mode in ('RGBA', 'LA') or 'transparency' in img.info:
        img = img.convert('RGBA')                       # ya trae transparencia: se respeta
    else:
        img = img.convert('RGB')
        gris = img.convert('L')
        # el fondo claro pasa a transparente y el trazo conserva su color
        alpha = gris.point(lambda v: 0 if v >= UMBRAL_BLANCO else min(255, (UMBRAL_BLANCO - v) * 3))
        img = img.convert('RGBA')
        img.putalpha(alpha)

    caja = img.getchannel('A').point(lambda v: 255 if v > 20 else 0).getbbox()
    if not caja:
        raise ValueError('La imagen parece estar en blanco: no se distingue ningún trazo.')
    img = img.crop(caja)
    img.thumbnail(MAX_LADO, Image.LANCZOS)

    salida = BytesIO()
    img.save(salida, format='PNG', optimize=True)
    return salida.getvalue()
