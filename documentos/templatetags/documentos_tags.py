from django import template

from documentos.models import DocumentoOficial

register = template.Library()


@register.simple_tag
def docs_por_firmar(user):
    """Cantidad de documentos con firma electrónica pendiente de ESTE usuario (0 si no es firmante)."""
    if not user.is_authenticated or not getattr(user, 'personal_id', None):
        return 0
    return DocumentoOficial.objects.filter(
        firma_tipo='electronica', fecha_firma__isnull=True, estado='vigente',
        contenido__firmante__personal_id=user.personal_id).count()
