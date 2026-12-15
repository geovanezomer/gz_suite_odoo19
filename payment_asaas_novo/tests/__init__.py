# -*- coding: utf-8 -*-
from . import test_divergencia_caixa
from . import test_idempotencia
from . import test_split

# Auditoria 29/08/2026 — o portão do webhook (C5). O `test_idempotencia`
# ao lado cobre o que acontece DEPOIS de autenticar; faltava o antes.
from . import test_webhook_autenticacao
from . import test_rodada_2209
from . import test_cliente_por_conta
from . import test_parcelamento_juros
