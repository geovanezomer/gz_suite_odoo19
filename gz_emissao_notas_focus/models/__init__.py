# -*- coding: utf-8 -*-
from . import res_city
from . import res_company
# RT27 grupo B: o botão da reforma na empresa (E8).
from . import reforma_empresa
# B2 (0811r): o que falta para emitir nota, no ponto do gz_base.
from . import gz_pendencias_fiscais
from . import fiscal_service_profile
from . import product_template
from . import gz_fiscal_reserva
from . import account_move
# RT27 grupo B: regime, embutido e conferência do XML (E9–E11).
from . import account_move_reforma
# RT27 E11: conferência com o XML autorizado.
from . import account_move_conferencia
from . import account_move_send
from . import res_config_settings
from . import focus_nfe_client
from . import danfse
from . import account_move_download

# Classificação tributária IBS/CBS. Dado copiado da OCA (fato
# público: código oficial e alíquota legal), não o código — instalar o
# l10n_br_fiscal traria o _inherits em account.move.
# NIF do exterior. O campo NÃO existia e o `getattr` do bloco de
# exterior devolvia vazio para sempre — a nota declarava ausência de
# NIF tendo o número no cadastro.
from . import res_partner
from . import gz_classificacao_tributaria
from . import nfse_ao_receber
from . import account_tax
