# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "GZ | Automações",
    "version": "19.0.4.16.0",
    "category": "Productivity",
    "summary": "Régua de cobrança, automação de CRM e alertas internos, "
               "por e-mail e WhatsApp",
    "description": """
GZ | Automações
===============

Consolida seis módulos que faziam a mesma coisa por caminhos separados:
reagir a um evento e avisar alguém.

    gz_cobranca_br + gz_cobranca_whatsapp
    gz_crm_automation + gz_crm_automation_whatsapp
    gz_alertas_financeiros + gz_alertas_whatsapp

Os três domínios
----------------

**Régua de cobrança** — níveis de follow-up sobre títulos vencidos, com
bloqueio por disputa e isolamento por empresa no cron.

**Automação de CRM** — regras que reagem a mudanças no lead: mensagem,
etiqueta, atividade, com log auditável e retry limitado.

**Alertas internos** — eventos financeiros e fiscais que precisam de
atenção humana, entregues aos destinatários cadastrados.

Por que um módulo só
--------------------

Os três `*_whatsapp` eram módulos-ponte com ``auto_install=True``: o
padrão do Odoo para acoplar dois módulos que não se conhecem. O padrão é
correto quando as pontas podem existir separadas — não era o caso aqui.
Na prática, os seis sempre foram instalados juntos, e a indireção só
acrescentava manifestos, pontos de extensão declarados para ninguém mais
implementar, e três lugares a mais para procurar quando algo falhava.

O que NÃO mudou
---------------

Os canais continuam em arquivos próprios (``*_whatsapp.py``). A fusão é
de módulo, não de arquivo: separar o motor da automação do canal de
entrega é a divisão que faz sentido ler, e é a que permitiria
acrescentar um canal novo sem tocar no motor.

Os modelos mantêm os nomes: ``gz.crm.automation``, ``gz.alerta``,
``gz.alerta.evento``, ``gz.alerta.destinatario``. Renomear modelo é
migração de tabela e chave estrangeira, com ganho cosmético.
""",
    "author": "GZ Consultoria",
    "website": "https://gzx.com.br",
    "license": "AGPL-3",
    "depends": [
        "gz_base",
        "account",
        "crm",
        "mail",
        # Régua de cobrança: followup.line vem daqui.
        "base_accounting_kit",
        # Canal WhatsApp — dependência declarada, não mais auto_install.
        "whatsapp_mkt",
    ],
    "data": [
        # Segurança primeiro: ACL antes de qualquer view que exponha o
        # modelo, senão o menu abre em branco para quem não é admin.
        "security/ir.model.access.csv",
        "security/gz_company_rules.xml",
        "security/gz_crm_automation_rules.xml",
        "security/gz_alertas_rules.xml",
        # Dados: eventos antes dos crons que os consomem.
        "data/gz_alerta_eventos.xml",
        "data/gz_alerta_atividade_data.xml",
        "data/gz_alerta_cron.xml",
        "data/gz_cobranca_cron.xml",
        "data/crm_cron_data.xml",
        "data/gz_regua_cron.xml",
        # Views, e o menu por último — ele referencia as ações.
        "views/account_move_views.xml",
        "views/followup_views.xml",
        "views/gz_alerta_views.xml",
        "views/gz_regua_views.xml",
        "views/gz_crm_automation_views.xml",
        "views/gz_crm_automation_log_views.xml",
        "views/crm_lead_views.xml",
        "wizards/gz_crm_automation_test_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
