"""Views do módulo Processos, divididas por tela.

Este pacote reexporta as views usadas em urls.py, que continua usando `views.<nome>`.
"""

from .processos import (
    processo_delete,
    ProcessoCadastroView,
    ProcessoDetalheView,
    ProcessoEdicaoView,
    processos_bulk_delete,
    ProcessosCadastroPainelView,
    ProcessosListaView,
)

from .painel import (
    PainelProcessosView,
)

from .publico import (
    ProcessoPublicoDetalheView,
    public_consulta_processos,
    public_lista_processos,
    public_processos_metrics,
)

from .priorizacao import (
    priorizacao_az_update,
    PriorizacaoAZView,
)

from .orcamento import (
    orcamento_add,
    orcamento_ajuste_add,
    orcamento_ajuste_delete,
    orcamento_delete,
    orcamento_edit,
    orcamento_ia_extrair,
    orcamento_item_add,
    orcamento_item_delete,
    orcamento_item_edit,
    orcamento_itens,
)

from .empenhos import (
    EmpenhoProcessosView,
    processo_nota_empenho_crud,
    processo_nota_empenho_delete,
    processo_nota_empenho_reforco,
    processo_nota_empenho_reforco_delete,
)

from .importacao import (
    diagnosticar_planilha,
    importar_processos,
    modelo_planilha_processos,
)
