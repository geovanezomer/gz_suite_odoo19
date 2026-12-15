# -*- coding: utf-8 -*-
#
# Ordem de import: motor antes do canal. O arquivo de canal faz
# _inherit sobre a mesma classe e sobrescreve pontos de extensão; se
# carregasse primeiro, o método sobrescrito seria o do canal e o super()
# não encontraria a implementação base.

# ── Régua de cobrança ────────────────────────────────────────────────
from . import cobranca_account_move
from . import cobranca_followup_line
from . import cobranca_res_partner
from . import cobranca_followup_line_whatsapp
from . import cobranca_res_partner_whatsapp

# ── Automação de CRM ─────────────────────────────────────────────────
from . import gz_crm_automation
from . import gz_crm_automation_log
from . import crm_lead
from . import gz_crm_automation_whatsapp

# ── Alertas internos ─────────────────────────────────────────────────
# gz_alerta PRIMEIRO: ele define o modelo gz.alerta. Os outros dois
# fazem _inherit sobre ele — carregados antes, o Odoo aborta a
# instalação inteira com "Model 'gz.alerta' does not exist in registry".
#
# Esta é a ordem do módulo original (gz_alertas_financeiros); eu a
# inverti ao montar este __init__ agrupando por assunto, e a instalação
# em base limpa derrubou. Ordem de import não é organização estética.
from . import gz_alerta
from . import gz_alerta_fontes
from . import gz_alerta_whatsapp

# ── Motor de réguas sobre eventos ────────────────────────────────────
# Vocabulário e execução; os domínios registram suas fontes por herança
# de gz.evento.fonte, sem que este módulo os conheça.
from . import gz_regua

# ── Escalonamento de alerta ──────────────────────────────────────────
# DEPOIS de gz_alerta: faz _inherit sobre o modelo definido lá.
from . import gz_alerta_escalonamento
