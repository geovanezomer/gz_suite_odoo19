# -*- coding: utf-8 -*-
from . import test_focus_client
from . import test_integridade_fiscal

# Payload da NFS-e nacional. A superfície de CONTEÚDO — 21 ramos
# montando 27 chaves que vão para a Receita. A máquina de estados já
# estava coberta; isto é o que determina se a nota sai certa.
from . import test_payload_nfse

# Processamento da nota autorizada. A invariante: o estado fiscal reflete
# a administração mesmo que nenhum arquivo baixe — dizer "pendente"
# porque um PDF falhou leva alguém a reemitir.
from . import test_nota_autorizada

# IBS e CBS. O que decide o valor é a CLASSIFICAÇÃO, não a alíquota:
# 200029 (saúde humana) tem 60% de redução, e usar 000001 no lugar
# informa imposto 2,5 vezes maior — sem gerar rejeição.
from . import test_ibs_cbs

# Reemissão após recusa, NIF do exterior e gatilho da Focus. A
# propriedade mais delicada: o estado local pode dizer `error` por
# timeout nosso enquanto a prefeitura autorizou — reemitir aí cria duas
# notas para a mesma prestação.
from . import test_reemissao
from . import test_ref_duplicada
from . import test_resiliencia_focus

# Registro do aviso da Focus pela API (/v2/hooks), 26/09/2026.
from . import test_gatilho_focus
from . import test_reforma_nbs
from . import test_retencoes_regime
from . import test_chatter_autorizada
from . import test_envio_cancelamento_amigaveis
# FIN-8 (avaliação de 11/11/2026): a NFS-e ao receber reconfere o pagamento.
from . import test_nfse_ao_receber
# FIX-1 (pacote 0811p): ref e DPS reservadas fora da fatura sobrevivem ao timeout da Focus.
from . import test_reserva_fiscal
from . import test_pendencias_fiscais
from . import test_limpeza_log_0612
from . import test_pedir_cancelamento_nfse
# RT27 (Reforma Tributária 2027, grupo A): função pura, competência, valores fiscais, Lei 12.741,
# pendências, segurança e retenções por data.
from . import test_rt27_calculo
from . import test_rt27_e1_arredondamento
from . import test_rt27_e2_competencia
from . import test_rt27_t40_regressao
from . import test_rt27_e3_valores
from . import test_rt27_e4_descricao
from . import test_rt27_e5_pendencias
from . import test_rt27_e6_download
from . import test_rt27_e6_seguranca
from . import test_rt27_e7_retencoes
# RT27 grupo B (E8–E12): o botão da reforma e o que só age com ele ligado.
from . import test_rt27_e8_botao
from . import test_rt27_e9_regime
from . import test_rt27_e10_embutido
from . import test_rt27_t62_estorno_prova
from . import test_rt27_e11_conferencia
from . import test_rt27_fase1
