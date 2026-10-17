"""
Código de verificación, hash del contenido y sello (HMAC) de cada documento.

- codigo : identificador público, aleatorio e impredecible (va en el QR).
- hash   : SHA-256 del contenido exacto que se imprimió (detecta alteraciones en la BD).
- sello  : HMAC(clave_secreta, codigo|hash). Quien modifique la BD sin la clave
           no puede recalcular un sello válido.
"""
import hashlib
import hmac
import json
import secrets
from datetime import timezone as dt_timezone

from django.conf import settings

# Sin 0/O, 1/I/L para que se pueda teclear sin confusión si el QR no se puede leer.
ALFABETO = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'


def generar_codigo():
    c = ''.join(secrets.choice(ALFABETO) for _ in range(12))
    return f'{c[:4]}-{c[4:8]}-{c[8:]}'


def normalizar_codigo(texto):
    """'abcd efgh-jkmn' -> 'ABCD-EFGH-JKMN'. Devuelve None si no tiene 12 caracteres."""
    c = ''.join(ch for ch in (texto or '').upper() if ch.isalnum())
    if len(c) != 12:
        return None
    return f'{c[:4]}-{c[4:8]}-{c[8:]}'


def hash_contenido(contenido):
    canon = json.dumps(contenido, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(canon.encode('utf-8')).hexdigest()


def _clave():
    clave = getattr(settings, 'DOCUMENTOS_SELLO_KEY', None) or settings.SECRET_KEY
    return clave.encode('utf-8')


def calcular_sello(codigo, hash_hex):
    msg = f'{codigo}|{hash_hex}'.encode('utf-8')
    return hmac.new(_clave(), msg, hashlib.sha256).hexdigest()[:16].upper()


def sello_valido(codigo, hash_hex, sello):
    return hmac.compare_digest(calcular_sello(codigo, hash_hex), sello or '')


def sha256_bytes(datos):
    return hashlib.sha256(bytes(datos)).hexdigest() if datos else ''


def calcular_sello_firma(codigo, hash_hex, usuario_id, fecha, png_sha=''):
    """
    Sello de la firma electrónica: une el documento (codigo + hash), la identidad de quien
    firmó, el instante de la firma y —si lleva— la imagen de la firma. Cambiar cualquiera lo invalida.
    """
    instante = fecha.astimezone(dt_timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    texto = f'firma|{codigo}|{hash_hex}|{usuario_id}|{instante}'
    if png_sha:
        texto += f'|{png_sha}'
    msg = texto.encode('utf-8')
    return hmac.new(_clave(), msg, hashlib.sha256).hexdigest()[:16].upper()


def firma_valida(codigo, hash_hex, usuario_id, fecha, sello, png_sha=''):
    if not (usuario_id and fecha and sello):
        return False
    return hmac.compare_digest(calcular_sello_firma(codigo, hash_hex, usuario_id, fecha, png_sha), sello)
