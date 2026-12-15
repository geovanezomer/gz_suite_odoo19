# -*- coding: utf-8 -*-
#
# Ordem de import: infraestrutura antes de domínio.
#
# Os modelos de ferramenta (ai_tool, ai_tool_access) e de sessão são a
# base sobre a qual as ferramentas de domínio se registram. Invertido, o
# _inherit das ferramentas fiscais não encontraria a classe base.
#
# Consolidação da etapa 4: odoo_mcp_manager + gz_importacao_mcp_notas +
# gz_mcp_gestao.

# ── Infraestrutura do servidor MCP ───────────────────────────────────
from . import ai_provider
from . import ai_dashboard
from . import ai_model
from . import ai_tool_log
from . import ai_consent
from . import ai_tool
from . import ai_tool_access
from . import ai_resource
from . import ai_session
from . import mail_message
from . import bot_message
from . import bot_conversation
from . import ai_bot_channel
from . import res_config_settings

# ── Ferramentas e memória (importação fiscal) ────────────────────────
#
# ORDEM OBRIGATÓRIA. `ai_tool_core` primeiro: ele define o registro
# `_GZ_BUILTIN_TOOLS` e o decorador `gz_mcp_tool`, que todos os arquivos
# abaixo importam. `mcp_orm` e `gz_areas` vêm logo em seguida — foram
# extraídos do próprio `ai_tool_core` quando ele passou de 1.100 linhas
# acumulando dispatch, núcleo ORM e allow-list.
#
# `mcp_orm` DEPOIS de `ai_tool_core` não é estética: o Odoo monta o MRO
# na ordem inversa de registro, então a classe de `mcp_orm` fica à frente
# da do core. É isso que faz `_builtin_search_records` daqui sobrescrever
# a do upstream, enquanto o `super(AiTool, ...)` do dispatch — que
# referencia a classe do core explicitamente — continua caindo no
# upstream, e não nesta.
from . import ai_tool_core
from . import mcp_orm
from . import gz_areas
from . import mcp_fiscal
from . import gz_conciliacao_memoria
from . import gz_conciliacao_decisao
# gz_codigo_servico cobre NCM (tipo='produto') e código de serviço
# (tipo='servico') num modelo só. O predecessor gz_ncm_conta.py
# nunca esteve neste __init__, nunca carregou, e definia
# _gz_sugerir_conta_linha com outra assinatura — colisão latente.
# Apagado em 06/09/2026 junto com a view e o teste órfãos.
from . import gz_codigo_servico
from . import gz_conta_memoria
from . import gz_carga_memoria
from . import gz_analitica_memoria
from . import gz_analitica_ponte
from . import conciliacao_revisao
from . import mcp_banco
from . import mcp_titulos
from . import account_move_nfe
from . import account_move_conta_lote
from . import res_company_nfe
from . import gz_titularidade
from . import gz_nfe_recebida
# DEPOIS de gz_nfe_recebida: tem `related` para campos dela.
from . import gz_nfe_parcela
from . import gz_alcada
from . import gz_anomalia
from . import gz_triagem
from . import gz_fechamento_nfe
from . import gz_alerta_fiscal
from . import mcp_emissao
from . import mcp_gestao
from . import mcp_acerto
from . import ir_ui_menu

# ── Ferramentas de cobrança e contratos ──────────────────────────────
from . import mcp_cobranca_contratos

# ── Escrita em lote (Sprint 2) ───────────────────────────────────────
# `gz_mcp_plano` antes de `mcp_lote`: a ferramenta resgata o modelo de
# plano por `self.env["gz.mcp.plano"]`, mas o modelo precisa existir no
# registry antes de qualquer chamada.
from . import gz_mcp_plano
from . import mcp_lote

# ── Contabilidade: relatórios, lançamento e datas de bloqueio ────────
# As três peças que faltavam para o assistente ler o resultado do que
# lança, e para "feche o mês" ser uma frase executável.
from . import mcp_relatorios
from . import mcp_lancamento

# Rotinas do dia a dia. Tudo wrapper sobre recurso nativo do Odoo:
# guia de imposto usa `in_receipt`, adiantamento usa `account.payment`
# sem conciliar, analítica usa `analytic_distribution`. Nenhum modelo
# novo — a mecânica já existia, faltava a porta.
from . import mcp_rotinas
from . import mcp_cheques
from . import mcp_extrato_lancar
from . import mcp_extrato_fluxo

# Configuração e carga inicial. As 66 ferramentas existentes movem
# DADO; nenhuma configura o sistema — e configurar é o trabalho de
# carga inicial.
from . import mcp_configuracao
from . import mcp_catalogo
from . import mcp_conferencia_fiscal
from . import mcp_transferencia

# Contador de rate limit em tabela. O `bot_auth._rate_store` era um dict
# de módulo, e com `workers = 2` no VPS o teto valia o dobro — mesmo
# defeito que o limitador do WhatsApp já teve.
from . import gz_rate_limit
# DEPOIS de mcp_banco e gz_codigo_servico: o árbitro chama
# `_gz_conciliar_sugerir`, `_gz_regra_configurada` e
# `_gz_sugerir_conta_linha`, definidos neles.
from . import gz_arbitro
# DEPOIS de gz_nfe_recebida: faz _inherit dela.
from . import gz_nfe_fornecedor_cron
# DEPOIS de mcp_banco e gz_arbitro: usa _gz_bloco_empresas e as
# ferramentas de conciliação definidas neles.
from . import mcp_conciliacao_nova

# Esteira de fornecedor (confiança, nota cancelada, vencimento, rastreio).
# Por último: estende res.partner, account.move, gz.nfe.recebida e
# ai.tool — todos já definidos acima.
from . import gz_esteira_fornecedor
from . import gz_rh_tools
from . import gz_limiar_confianca
from . import gz_conta_padrao_nfse
from . import gz_nfe_anexos_fatura
from . import gz_nfe_melhorias
# Ferramentas da folha CLT. `gz.folha` vive no gz_rh_clts_pjs;
# a guarda `if "gz.folha" in self.env` cobre a ausencia dele.
# mcp_folha removido (26/09/2026): ferramentas escritas para os modelos
# gz.folha / gz.folha.rubrica, que nao existem. A folha real (gz.rh.folha)
# tem as ferramentas do gz_rh_tools.
from . import mcp_holerite
from . import mcp_move_ciclo
# Conciliação linha contra linha (account.move.line × account.move.line).
# Por último, como os demais: estende `ai.tool` e importa `gz_mcp_tool`
# do `ai_tool_core`, que precisa já ter sido carregado.
from . import mcp_conciliacao_linhas
from . import mcp_relatorio_gerencial
from . import mcp_linhas_categorizar
from . import mcp_fatura_reclassificar
from . import mcp_acessos
from . import gz_rotulos
