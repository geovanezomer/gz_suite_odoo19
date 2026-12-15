from . import gz_telefone
# Gestão de documentos do contato: tipificação, validade e contadores.
# Estes três arquivos existiam no repositório mas não eram importados
# aqui, então o Odoo nunca criou os modelos nem os campos. Ativados na
# 19.0.6.0.0.
from . import gz_tipo_documento
from . import ir_attachment_documento
from . import res_partner_documentos
from . import account_move
from . import event_event
from . import gz_event_config
from . import res_company
# Espelha os parâmetros de debranding em res.company, para os templates
# de e-mail poderem lê-los — eles não têm env nem request no contexto.
from . import res_company_debranding
from . import res_config_settings
from . import res_partner
# Enxugamento do formulário de PF, tipo de identificação CPF/CNPJ e
# lookup de CEP. Separados de res_partner.py de propósito: cada um
# resolve um problema distinto e tem docstring própria explicando o
# porquê. Ver o cabeçalho de res_partner_form.py.
from . import res_partner_form
from . import res_partner_identificacao
from . import res_partner_cep
from . import res_partner_cnpj
from . import sale_order
from . import selection_message
from . import website

# ── Documentação e vínculo de RH (absorvido do gz_rh_documentos) ─────
#
# ir_attachment_rh estende o motor de documentos deste módulo para
# aceitar hr.employee. Vem DEPOIS de ir_attachment_documento, que define
# _gz_modelos_documentaveis — o super() precisa da implementação base.
from . import ir_attachment_rh
from . import hr_employee

# DEPOIS de hr_employee: o One2many aponta para `gz_pj_partner_id`,
# que nasce lá. Antes, o campo inverso não existiria ainda.
from . import res_partner_profissional

# ── Detecção de contatos duplicados ──────────────────────────────────
#
# Ativada depois da consolidação. O motor (res_partner_duplicados, 351
# linhas) existia completo e lia toda a configuração de
# ir.config_parameter, mas os oito campos de res.config.settings que a
# tela de Configurações referencia nunca haviam sido criados — sem eles
# a view quebraria ao abrir, então nada era declarado no manifest e a
# funcionalidade ficava inerte, sem gerar erro.
#
# res_config_settings_duplicados é a ponte que faltava.
from . import res_partner_duplicados
from . import res_config_settings_duplicados


# ── Arquivos NÃO declarados, e o motivo ──────────────────────────────
#
# Existem neste diretório e não são importados aqui. Levantado pela
# varredura de consolidação; verificado que TAMBÉM não eram declarados
# no módulo original — não é regressão da fusão.
#
#   gz_cnpj_api              utilitário, importado direto por quem usa (3 pontos)
#   gz_dias_uteis            utilitário, importado direto (12 pontos)
#
# Ambos são módulos de funções, sem modelo Odoo — o comportamento está
# correto assim.
# Personificação: assumir a sessão de outro usuário para ver o
# sistema pelos olhos dele. Trilha imutável em `gz.impersonate.log`.
from . import gz_impersonate
from . import gz_identidade
from . import gz_layout_email
# B2 (0811r): profissional PJ sem empresa, no ponto "O que falta configurar" do gz_base.
from . import gz_pendencias_pj
