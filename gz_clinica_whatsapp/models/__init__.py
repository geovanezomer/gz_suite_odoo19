# -*- coding: utf-8 -*-
from . import gz_whatsapp_rule
from . import gz_whatsapp_message
from . import consulta
from . import res_partner
from . import res_config_settings
from . import wl_sequence
from . import aceite_whatsapp
from . import comunicado_whatsapp
from . import gz_rotulos
# Upgrade clínico (onda 0, 12/10/2026): envio dos contatos a fazer (R2).
# DEPOIS dos demais: usa o modelo de contatos do gz_clinica.
from . import contato_whatsapp
# Obra 0811 (N2a): a fila da clínica segue o celular novo na troca do contato (`_gz_contato_trocado`).
from . import contato_fila
