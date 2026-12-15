from . import log_tokens
from . import models
from . import controllers

# Token fora do log de requisição (achado 6, 16/10/2026): os caminhos com credencial deste módulo.
# `/gz/sign/<token>` (e `/documento`, `/assinar`, `/recusar` depois dele); o Cofre
# (`/gz/sign/cofre/zip/<id>`, com login) não tem token. `/gz/verificar/<código>` abre a
# verificação pública do documento assinado.
log_tokens.registrar("/gz/sign/", 1, exceto=("cofre",))
log_tokens.registrar("/gz/verificar/", 1)
