# -*- coding: utf-8 -*-
from . import test_repasse
from . import test_repasse_acesso
from . import test_repasse_integracao
from . import test_painel_repasse
# Correções de dinheiro da auditoria final (A-01, A-02).
from . import test_repasse_correcoes
# FH3 (20/10/2026, pacote 2010a): `gz_repasse_item_criando` é a sentinela do servidor (H2-M2).
from . import test_fh3_repasse_sentinela
