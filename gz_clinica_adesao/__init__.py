from odoo.addons.gz_sign import log_tokens

from . import controllers
from . import models

# Token fora do log de requisição (achado 6, 16/10/2026): os links pessoais do autoatendimento
# (controllers/main.py). `/adesao/r/<id>/<token>` (retomar/acompanhar), `/adesao/k/<token>`
# (convite) e `/adesao/documentos/<id>/<token>` — 3 segmentos para cobrir também o bilhete
# `/adesao/documentos/agora/<id>/<vence>.<hmac>` da tela final.
log_tokens.registrar("/adesao/r/", 2)
log_tokens.registrar("/adesao/k/", 1)
log_tokens.registrar("/adesao/documentos/", 3)
# Obra 0811 (N2b; re-revisão, Importante 2): o link da cópia de um termo (`/adesao/copia/<token>`)
# abre o PDF da família por 30 dias — o token não vai ao log.
log_tokens.registrar("/adesao/copia/", 1)
