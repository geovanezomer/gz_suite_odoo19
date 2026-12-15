# -*- coding: utf-8 -*-
# ORDEM IMPORTA. `gz_notificacao` define o modelo; `gz_eventos` o
# consome e faz `_inherit` de prescrição, atestado e exame. Import de
# `_inherit` antes de quem define derruba a INSTALAÇÃO — é o erro que o
# verificador `--ordem` procura, e ele passa por aqui.
from . import gz_notificacao
from . import gz_eventos
from . import res_users
# DEPOIS de `res_users`: faz `_inherit` e sobrescreve
# `gz_portal_contexto`.
from . import contato_unidade
