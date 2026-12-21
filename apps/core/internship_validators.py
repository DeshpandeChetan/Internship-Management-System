from django.core.exceptions import ValidationError


def validate_internship_pdf(document):
    """Validate new uploads without invalidating previously stored documents."""
    if not document or getattr(document, '_committed', False):
        return
    if not document.name.lower().endswith('.pdf'):
        raise ValidationError('Only PDF files are allowed.')
    position = document.tell()
    try:
        document.seek(0)
        if document.read(5) != b'%PDF-':
            raise ValidationError('Upload a valid PDF file.')
    finally:
        document.seek(position)
