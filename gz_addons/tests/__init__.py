# -*- coding: utf-8 -*-
from . import test_consulta_cnpj
from . import test_cadastro_pf
from . import test_rh_documentos
from . import test_fusao_rh
from . import test_duplicados
from . import test_padroes
from . import test_fluxo_documentos_rh
from . import test_debranding_email

# 30/08/2026 — a aba que escondia um campo obrigatório.
from . import test_aba_representante

# 31/08/2026 — personificação de usuário.
from . import test_impersonate
from . import test_gz_identidade
from . import test_opcoes_eventos
from . import test_layout_convsul
# FJ1 (20/10/2026, pacote 2010c): a ficha do contato abre para quem não é do RH (F2-M1/OBS-i1-1):
# `gz_profissionais_nomes` com `compute_sudo`, o one2many cru só para o RH.
from . import test_fj1_profissional_sem_rh
from . import test_pendencias_pj
from . import test_limpeza_log_0612
