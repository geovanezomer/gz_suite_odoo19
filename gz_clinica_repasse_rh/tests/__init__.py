# -*- coding: utf-8 -*-
from . import test_repasse_rh
# Integrador da onda 2: conferência da NF do PJ com a produção da clínica.
from . import test_integracao_onda2
# Correções de dinheiro da auditoria final (A-01, A-02, A-14).
from . import test_repasse_correcoes_rh
# Onda a5 (AC8, reauditoria 16/10/2026): "Trazer produção" por RPC.
from . import test_rpc_privado
# FH3 (20/10/2026, pacote 2010a): `gz_producao_clinica` é a sentinela do servidor (H2-B3).
from . import test_fh3_producao_sentinela
from . import test_pj_valor_especialidade
