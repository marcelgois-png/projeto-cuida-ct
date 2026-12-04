import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


class BaseTemplateStaticAssetsTests(SimpleTestCase):
    """Garante que todo arquivo estático referenciado em base.html existe.

    Em produção o htmx deixou de carregar (404) porque o caminho apontava para
    um arquivo interno do pacote django-htmx que foi removido em versão nova.
    Sem htmx, nenhum filtro das telas funciona.
    """

    def test_static_references_in_base_template_exist(self):
        base = Path(settings.BASE_DIR, "templates", "base.html").read_text(encoding="utf-8")
        paths = re.findall(r"""{%\s*static\s+['"]([^'"]+)['"]\s*%}""", base)
        self.assertIn("vendor/htmx/htmx.min.js", paths)
        missing = [path for path in paths if finders.find(path) is None]
        self.assertEqual(missing, [])
