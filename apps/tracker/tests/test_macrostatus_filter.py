from datetime import date

from django.test import TestCase

from apps.tracker.models import Requisicao, StatusRequisicao
from apps.tracker.services import control_panel_macrostatus_catalog, resolve_control_panel_macrostatus
from apps.tracker.views.base import _filter_by_macrostatus, _macrostatus_filter_catalog


class MacrostatusFilterTests(TestCase):
    """O filtro no banco deve dar o mesmo resultado da regra em Python."""

    def setUp(self):
        codigos = [
            ("02 ENVIADA", "ATIVA"),
            ("06 FINALIZADA", "INATIVA"),
            ("07 NÃO EXECUTADO", "INATIVA"),
            ("08 RETORNADA", "INATIVA"),
        ]
        status = [
            StatusRequisicao.objects.get_or_create(
                codigo=codigo, defaults={"nome": codigo, "mapeamento_situacao": situacao, "ordem": i}
            )[0]
            for i, (codigo, situacao) in enumerate(codigos)
        ]
        for numero, st in enumerate(status + [None], start=1):
            Requisicao.objects.create(
                codigo=f"{numero}/2026",
                numero=numero,
                ano=2026,
                assunto="Teste",
                data_cadastro=date(2026, 1, numero),
                status_sipac=st,
            )

    def _esperado(self, macrostatus):
        return {
            r.pk
            for r in Requisicao.objects.select_related("status_sipac")
            if resolve_control_panel_macrostatus(
                r.status_sipac.codigo if r.status_sipac else "", r.situacao_requisicao
            )
            == macrostatus
        }

    def test_filtro_igual_a_regra_em_python(self):
        for item in control_panel_macrostatus_catalog():
            with self.subTest(macrostatus=item["key"]):
                obtido = set(
                    _filter_by_macrostatus(Requisicao.objects.all(), item["key"]).values_list("pk", flat=True)
                )
                self.assertEqual(obtido, self._esperado(item["key"]))

    def test_catalogo_lista_so_macrostatus_presentes(self):
        presentes = {item["key"] for item in _macrostatus_filter_catalog(Requisicao.objects.all())}
        esperados = {item["key"] for item in control_panel_macrostatus_catalog() if self._esperado(item["key"])}
        self.assertEqual(presentes, esperados)
        self.assertIn("outros", presentes)
