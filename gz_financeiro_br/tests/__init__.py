# -*- coding: utf-8 -*-
from . import test_pagamento_bloco
from . import test_dashboard
from . import test_fluxo_recorrente
from . import test_painel
from . import test_cards_painel
from . import test_fusao_financeiro
from . import test_contrato
from . import test_recorrente_robustez

# Impedimentos da limpeza. A proteção contra apagar lançamento com nota
# autorizada NUNCA funcionou: nome de campo errado no getattr, e o
# default False fazia a comparação nunca bater.
from . import test_limpar_impedimentos
from . import test_comissao_produto

# Auditoria 29/08/2026 — contagem de duplicatas (F4) e a conta com
# movimento que nunca teve extrato (F5).
from . import test_pendencias_contagem

# Auditoria 29/08/2026, parte D — tributos contados em dobro (F6), base
# do reajuste em contrato migrado (F8) e crédito não aplicado somando
# como vencido (F9).
from . import test_numeros_financeiros

# Auditoria 29/08/2026 — dinheiro em trânsito na projeção (F3). O PIX
# não conciliado sumia das duas pernas: da carteira e do saldo.
from . import test_fluxo_transito

# 29/08/2026 — vindos da comparação com Xero/JAX, Conta Azul e Omie:
# sinal de CNPJ/CPF no histórico (determinístico, ao contrário dos
# outros cinco) e o bloco da linha de extrato que ninguém decidiu.
from . import test_sinal_documento
from . import test_fitid
from . import test_fatura_extrato
from . import test_import_encoding
from . import test_fila
from . import test_conta_confere
from . import test_dre_ifrs18
from . import test_relatorio_gerencial
from . import test_balanco_novo
from . import test_caminho_degraus
from . import test_painel_periodo
from . import test_caminho_correcoes
from . import test_conciliacao_correcoes
from . import test_transferencias_correcoes
from . import test_caminho_v2
from . import test_prova_transferencia
from . import test_transferencia_grupo_d9
from . import test_pendencias_configuracao
from . import test_limpeza_log_0612
