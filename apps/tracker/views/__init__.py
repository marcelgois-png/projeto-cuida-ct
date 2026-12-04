"""Views do módulo Requisições, divididas por tela.

Este pacote reexporta as views usadas em urls.py, que continua usando `views.<nome>`.
"""

from .publico import (
    home_consulta_req,
    HubModuloView,
    public_dashboard_panel,
    public_requisicoes_table,
    PublicDashboardView,
    PublicRequisicaoDetailView,
)

from .painel_controle import (
    public_control_panel_content,
    public_control_panel_shell,
    PublicControlPanelView,
)

from .requisicoes import (
    api_autocomplete_solicitantes,
    cadastro_lote_upload,
    indicar_processo,
    internal_requisicoes_panel,
    internal_requisicoes_table,
    InternalCadastroView,
    InternalListaView,
    InternalRequisicaoDetailView,
    modelo_cadastro_lote,
    requisicao_delete,
    RequisicaoCreateView,
    RequisicaoUpdateView,
)

from .decisoes import (
    internal_bulk_decide_process,
    internal_bulk_decisions,
    internal_bulk_decisions_preview,
    internal_cancel_encaminhamento,
    internal_decision_forward_preview,
    internal_decisoes_panel,
    internal_decisoes_table,
    InternalDecisoesView,
    InternalEncaminhamentosView,
)

from .priorizacao import (
    internal_priorizacao_panel,
    internal_priorizacao_table,
    InternalPriorizacaoView,
    InternalVisitasView,
    priorizacao_bulk_assign_empresa,
    update_requisicao_gut,
)

from .api import (
    api_internal_cadastros,
    api_internal_importacoes,
    api_internal_regras_prioridade,
    api_internal_requisicao_detail,
    api_internal_requisicoes,
    api_public_indicadores,
    api_public_requisicao_detail,
    api_public_requisicoes,
)

from .gestao_listas import (
    empresa_crud,
    empresa_delete,
    gut_parametro_crud,
    gut_parametro_delete,
    InternalGestaoListasView,
    predio_crud,
    predio_delete,
    setor_crud,
    setor_delete,
    solicitante_crud,
    solicitante_delete,
    status_sipac_bulk,
    status_sipac_crud,
    status_sipac_delete,
    taxonomia_crud,
    taxonomia_delete,
    tipo_ambiente_crud,
    tipo_ambiente_delete,
    tipo_ambiente_toggle,
)

from .orcamento import (
    internal_orcamento_panel,
    InternalOrcamentoView,
    nota_empenho_crud,
    nota_empenho_delete,
    nota_empenho_reforco,
    nota_empenho_reforco_delete,
    requisicao_orcamento_nota_update,
    requisicoes_orcamento_nota_bulk_update,
)
