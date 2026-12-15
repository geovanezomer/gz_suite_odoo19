# -*- coding: utf-8 -*-
from . import test_emissao_rapida
from . import test_controller_publico
from . import test_recibo
from . import test_cancelamento
from . import test_dividido_dia_envio
from . import test_valor_digitado
# FW1 (22/10/2026): a entrega do documento no modo restrito do WhatsApp.
from . import test_fw1_restrito
# Pacote 0811n (avaliação de 11/11/2026): chave por envio, retentativa, reais, rótulos.
from . import test_pacote_0811n
# FIX-1/4/5 (pacote 0811p): reserva fiscal na rotina; cancelar com NFS-e em emissão; formas antes da fatura.
from . import test_pacote_0811p
