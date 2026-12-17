# -*- coding: utf-8 -*-
# Suítes do servidor MCP + da importação fiscal, consolidadas na
# etapa 4. O __init__ foi reconstruído a partir dos dois módulos:
# a cópia direta sobrescreveu o arquivo e teria deixado 16 suítes
# fora da execução — sem erro, apenas sem cobertura.
from . import test_ai_provider
from . import test_ai_tool
from . import test_ai_session
from . import test_ai_bot_channel
from . import test_mail_message
from . import test_utils
from . import test_bot_conversation
from . import test_ai_consent
from . import test_ai_model
from . import test_ai_resource
from . import test_ai_tool_access
from . import test_ai_tool_log
from . import test_bot_message
from . import test_res_config_settings
from . import test_ai_dashboard
from . import test_contrato_mcp
from . import test_titulo_baixar
from . import test_conciliacao
from . import test_aplicar_nfe
from . import test_governanca
from . import test_memoria_conciliacao
from . import test_conta_memoria
from . import test_ferramentas_novas
from . import test_fusao_mcp

# Habilitado depois de a consolidação fechar. O arquivo existia no
# gz_importacao_mcp_notas e NUNCA foi declarado lá — 18 KB de teste
# sobre importação de NF-e que jamais rodou. Foi mantido fora durante a
# consolidação para não misturar falhas pré-existentes com falhas da
# fusão; agora entra, e o que ele acusar é dívida antiga vindo à tona.
from . import test_nfe_recebida

# Núcleo ORM revisado: projeção de campos, paginação com envelope, modo
# estrito e model_schema. São as primitivas de que todas as ferramentas
# de lote dependem — um defeito aqui não vira erro, vira número errado.
from . import test_nucleo_orm

# Cursor de sincronização das notas recebidas. Fixa a regressão do
# X-Max-Version: o cabeçalho descreve a coleção, não a página, e movê-lo
# para o cursor descartava todo o histórico anterior à primeira página.
from . import test_cursor_sincronizacao

# Escrita em lote em duas fases (Sprint 2). A propriedade central que
# esta suíte fixa: a chamada sem token NÃO grava. Se isso cair, o resto
# do mecanismo é decoração.
from . import test_lote

# Contabilidade: relatórios, lançamento de partida dobrada e datas de
# bloqueio. A propriedade central está em
# test_lancamento_desbalanceado_e_recusado — o Odoo também recusa, mas
# falando da linha que sobrou; a diferença exata é o que se precisa ver.
from . import test_contabil

# Rotinas do dia a dia. Todas wrapper sobre recurso nativo: guia usa
# in_receipt, adiantamento usa account.payment sem conciliar, analítica
# usa analytic_distribution. O que os testes protegem é a ESCOLHA do
# recurso nativo — é aí que se erra.
from . import test_rotinas

# Cheque pré-datado. A propriedade central é bom_para obrigatório: sem
# ela o valor entra no caixa hoje e a projeção mostra dinheiro que ainda
# não existe — sem erro, sem aviso.
from . import test_cheques

# Lançar a contrapartida a partir da linha do extrato. A propriedade
# central: NÃO cria account.move — reclassifica a transitória que já
# existe. É o que faz a partida dobrada fechar por construção.
from . import test_extrato_lancar

# As ações de conciliação que faltavam, comparadas com Xero e
# QuickBooks: transferir, adiar, lote e virar regra. Mais a janela de
# data, que deixou de ser simétrica.
from . import test_extrato_fluxo
from . import test_configuracao_pendente
from . import test_configuracao_pendente_mesma_saida
from . import test_catalogo_conferencia
from . import test_destinatario_cnpj
from . import test_lote_recebidas
from . import test_import_wizard
from . import test_triagem_fechamento
from . import test_memoria_reforco
from . import test_sync_focus_integridade
from . import test_codigo_servico
from . import test_ciencia_parcelas
from . import test_conta_lote
from . import test_carga_memoria
from . import test_estado_lancamento

# Auditoria 29/08/2026 — o sentido do lançamento de encargos (F1) e a
# transação do endpoint MCP (C4). O segundo é HttpCase de propósito: o
# defeito só existe no caminho completo da request, e nenhum
# TransactionCase o alcançava.
from . import test_encargos_sentido
from . import test_endpoint_transacao

# Auditoria 29/08/2026, parte B — rate limit em tabela, compartilhado
# entre workers (A5).
from . import test_rate_limit

# Auditoria 29/08/2026, F2/D1 — a baixa pelo assistente nativo, com o
# encargo como write-off no mesmo lançamento.
from . import test_baixa_nativa
from . import test_memoria_classificacao
from . import test_nfe_parcela
from . import test_adivinhar_parceiro
from . import test_arbitro
from . import test_regras_sanidade
from . import test_esteira
from . import test_nfse_retencao
from . import test_esteira_fornecedor
from . import test_limiar_confianca
from . import test_conta_padrao_nfse
from . import test_ferramentas_p1
from . import test_guarda_fiscal
from . import test_fiscal_2209
from . import test_consentimento_operacao
from . import test_opcoes_config
from . import test_acessos
from . import test_fitid
from . import test_fatura_extrato
from . import test_relatorio_multiempresa
from . import test_correcoes_conciliacao
from . import test_prova_defeitos_conciliacao
from . import test_transferencia_mensagem
# FW1 (22/10/2026): resposta automática do bot pelo WhatsApp no modo restrito.
from . import test_fw1_restrito
# FIX-2 (0811p A2): ferramenta do MCP só pela porta do MCP.
from . import test_seguranca_rpc
from . import test_limpeza_log_0612
# RT27 E3 (F2): nota_conferir_tributos com a base do dono.
from . import test_rt27_conferir_tributos
from . import test_rt27_e12_mcp
