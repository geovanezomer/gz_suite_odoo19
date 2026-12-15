from odoo.addons.gz_sign import log_tokens

from . import controllers
from . import models

# Token fora do log de requisição (achado 6, 16/10/2026): a página de termos da unidade
# (`/gz/termos/<token>`, controllers/termos_publico.py). `sair` e `painel` (e `painel/pdf/<id>`)
# vivem na sessão aberta pelo token e não levam credencial no caminho.
log_tokens.registrar("/gz/termos/", 1, exceto=("sair", "painel"))

# Obra 0811 (N2a): o link da troca de contato (`/contato/confirmar/<token>`, gz_clinica,
# controllers/contato_publico.py) leva a credencial no caminho — 1 segmento. O núcleo não depende
# do gz_sign; a ponte registra o prefixo.
log_tokens.registrar("/contato/confirmar/", 1)
