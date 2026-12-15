# -*- coding: utf-8 -*-
from . import account_report_html
from . import gz_menus_br
from . import gz_pagamento_bloco
from . import account_payment_transferencia
from . import account_move_limpar
from . import gz_pendencias
from . import import_bank_statement

# ── Fluxo de caixa (absorvido do gz_fluxo_projetado, etapa 3) ────────
from . import fluxo_account_account
from . import fluxo_projetado_report
from . import fluxo_direto_report
from . import ir_module_module

# ── Painel financeiro (absorvido do gz_painel_financeiro, etapa 3) ───
from . import gz_painel_financeiro
from . import painel_ir_ui_menu

# ── Faturamento recorrente (absorvido do gz_faturamento_recorrente) ──
# Estende account.recurring.invoice, do base_accounting_kit, e define
# gz.contrato.reajuste no mesmo arquivo.
from . import account_recurring_invoice
from . import commission_make_invoice
# ANTES de account_bank_statement_line: a linha tem Many2one
# para gz.extrato.importado, e comodel inexistente aborta a
# carga — foi o que aconteceu com gz.nfe.recebida.
from . import gz_extrato_importado
from . import account_bank_statement_line_cron
# Campos do extrato e a fatura nascida dele.
#
# Vivem AQUI e não no gz_mcp porque o gz_mcp depende deste módulo:
# declarar o inverso seria ciclo, e o Odoo descarta os dois em
# silêncio. Estando aqui, o gz_mcp os enxerga por herança.
from . import account_bank_statement_line
from . import account_move_extrato
from . import gz_dre_ifrs18
from . import gz_relatorio_gerencial
from . import gz_caminho_visao
from . import gz_indicadores
from . import gz_matriz_sinistralidade
from . import gz_painel_dre
from . import gz_rotulos
from . import account_move_transferencia
# B2 (0811r): o que falta configurar no financeiro, no ponto do gz_base.
from . import gz_pendencias_configuracao
