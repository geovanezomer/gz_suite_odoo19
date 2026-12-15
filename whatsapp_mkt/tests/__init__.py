from . import test_wl_lead
from . import test_wl_consent
from . import test_wl_campaign
from . import test_wl_sequence
from . import test_wl_group_pool
from . import test_nome_modulo
from . import test_wl_compliance

# Teto por hora. Fixa a regressão do contador em memória: dict de módulo
# com threading.Lock não atravessa workers, e com 4 processos o teto de
# 200/h autorizava 800.
from . import test_wl_rate_limiter

# Auditoria 29/08/2026, parte B — o webhook passou a recusar por padrão
# (A7) e parou de despejar conteúdo de mensagem no log.
from . import test_webhook_portao
from . import test_send_text_safe
from . import test_opcoes_config
from . import test_variaveis
from . import test_finalidade

# Onda a4 (AC6, auditoria 16/10/2026, achado 7): wl.consent só do gestor e métodos internos fora
# do RPC.
from . import test_rpc_privado
# Onda c1 (FC3, 17/10/2026): aviso de conexão da Evolution para quem depende do WhatsApp.
from . import test_c1_conexao
# FW1 (22/10/2026): modo restrito do WhatsApp (só o código e os envios manuais).
from . import test_fw1_modo_envio
# FW2 (22/10/2026): o disjuntor e a espera curta do código de validação.
from . import test_fw2_disjuntor
# Pacote 0811n, grupo B (11/11/2026): ENG-09 (Meta sem segredo) e BUG-04 (o avulso não espera o lote).
from . import test_lote_b_1111
# Pacote 0811p, grupo A4 (12/11/2026): LID da Evolution, concorrência no webhook, envio indefinido e a
# resposta ao "PARAR" pela porta segura (WPP-1..4).
from . import test_lote_a4_1211
from . import test_limpeza_log_0612
