from . import test_gz_sign

# Auditoria 29/08/2026 — IP não forjável na trilha (A1) e download
# protegido (M3). HttpCase porque os dois defeitos vivem no controller.
from . import test_trilha_ip

# Auditoria 29/08/2026, parte A — imutabilidade da trilha (A2), race no
# fechamento (M1) e o prazo do link que expirava um dia antes (M2).
from . import test_trilha_imutavel
from . import test_prazo_do_link
from . import test_envio_email
from . import test_seguranca
from . import test_auditoria_sign
from . import test_configuracoes
from . import test_ordem_cofre
from . import test_experiencia
from . import test_documentos_pdf
from . import test_selo_matriz
from . import test_entrega_origem
# A18 (15/10/2026): páginas com token no endereço saem com Referrer-Policy: no-referrer.
from . import test_referer
# AC3 (onda a4, 16/10/2026): varredura de RPC com `sudo` e token fora do log de requisição.
from . import test_rpc_privado
from . import test_log_tokens
# FE1 (19/10/2026, entrega 1910a): cada empresa sela com o próprio certificado.
from . import test_e1_selo_por_empresa
# FE2 (19/10/2026, entrega 1910a): correções das auditorias da e1.
from . import test_e2_auditorias
# FE3 (19/10/2026, entrega 1910a): reauditoria da e2 — a origem do pedido e a situação do certificado.
from . import test_e3_origem
# FE3b (19/10/2026, entrega 1910a): as travas de create conferem o registro criado (E3-1).
from . import test_e3b_defaults
# FM1 (21/10/2026, pacote 2110a): assinatura com a autenticação prévia (código do início do atendimento).
from . import test_m1_autenticacao_previa
# FM1b (21/10/2026, pacote 2110a): a hora do comprovante no fuso da empresa, com o fuso escrito.
from . import test_m1b_hora_local
# FM1c (21/10/2026, pacote 2110a; achado M2P-B2): o link de quem assinou baixa o documento só por um prazo.
from . import test_m1c_link_documento
# FN2 (21/10/2026, pacote 2110b): a prévia do link do documento — página neutra com título, sem trilha.
from . import test_n2_previa_documento
# FN6 (21/10/2026, pacote 2110b): o gancho da origem num savepoint; concorrência sobe para o retry.
from . import test_n6_isolamento
# FW1 (22/10/2026): a assinatura no modo restrito do WhatsApp.
from . import test_fw1_restrito
# FW2 (22/10/2026): o código pelos dois canais (e-mail na hora, WhatsApp com disjuntor).
from . import test_fw2_codigo_canais
# Obra 0811 (N2a): o contato do signatário (troca, bloqueio da origem, sem mensagens) e a prova honesta (Q12).
from . import test_contato_signatario
# Pacote 0811n, grupo C (11/11/2026): UIX-04/05 na página de assinatura.
from . import test_lote_c_1111
# 20/11/2026: carimbo do tempo com o FreeTSA como primeira opção.
from . import test_2011_carimbo_freetsa
# Obra 2811, frente D2: constantes e modo desenvolvedor nas Definições da Assinatura.
from . import test_2811_s_d2
from . import test_limpeza_log_0612
