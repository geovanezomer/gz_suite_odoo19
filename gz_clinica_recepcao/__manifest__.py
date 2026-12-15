# Copyright (C) 2025 GZ Consultoria
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
{
    "name": "GZ Clínica — API para Recepção (Extensão Chrome)",
    "version": "19.0.3.10.0",
    "category": "Healthcare",
    "summary": (
        "Endpoints REST para a extensão Chrome de recepção. Expõe leitura "
        "do prontuário e ações de agendamento (agendar/reagendar/cancelar) "
        "num contrato estável e enxuto, pelas regras únicas do modelo "
        "(grade, gz_remarcar, gz_cancelar) — desacoplando a extensão dos "
        "detalhes internos dos outros módulos gz_clinica."
    ),
    "description": """
GZ Clínica — API para Recepção
==============================

Módulo-ponte entre a extensão Chrome da recepção e o Odoo. Todo o
acesso da extensão passa por aqui: endpoints agregados que devolvem em
uma requisição tudo que o painel lateral precisa para uma conversa
(paciente + próximas consultas + tarefas abertas + plano de tratamento).

Escopo de permissões
--------------------
A extensão herda a sessão do usuário Odoo logado no navegador. Portanto
as ACLs do próprio grupo do usuário (ex: gz_clinica.group_recepcao) já
governam o que ele pode fazer. Este módulo adiciona um grupo específico
"Recepção Extensão" que:

- LÊ tudo relevante da clínica (paciente, consulta, plano, atestado…)
- ESCREVE apenas em gz.clinica.consulta e mail.activity
- NÃO acessa contabilidade, vendas, CRM, RH etc — via menus e ACL

Endpoints
---------
Contrato 1.1.0 (histórico no CHANGELOG e no cabeçalho de
controllers/api.py)::

    GET  /recepcao/api/version              # sanity check (versão do contrato)
    POST /recepcao/api/lookup_partner       # {phone} → partner_id | null
    POST /recepcao/api/search_partners      # nome, telefone ou CPF (dígitos)
    POST /recepcao/api/partner_dashboard    # {partner_id} → dashboard agregado
    POST /recepcao/api/form_options         # listas dos formulários
    POST /recepcao/api/update_partner       # cadastro e opt-in do WhatsApp
    POST /recepcao/api/free_slots           # grade única da clínica (fuso da
                                            # empresa do profissional)
    POST /recepcao/api/schedule_consulta    # nova consulta (origem WhatsApp)
    POST /recepcao/api/reschedule_consulta  # regra única do modelo
                                            # (gz_remarcar); devolve a agendada
    POST /recepcao/api/cancel_consulta      # porta única gz_cancelar
                                            # (canal whatsapp, código do motivo)
    POST /recepcao/api/cancel_reasons       # os motivos que cancel_consulta aceita
    POST /recepcao/api/checkin_consulta     # check-in
    POST /recepcao/api/create_activity      # tarefa no paciente
    POST /recepcao/api/list_templates       # templates de WhatsApp
    POST /recepcao/api/send_template        # dispara via gz_clinica_whatsapp
    POST /recepcao/api/message_status       # situação do envio

Templates
---------
Modelo simples gz.recepcao.template — texto com placeholders
({primeiro_nome}, {data}, {hora}, {profissional}), categoria e
palavras-chave para ranqueamento contextual. Enviar dispara via
gz_clinica_whatsapp (mesmo pipeline dos lembretes automáticos:
opt-out, teto por hora, retry).
""",
    "author": "GZ Consultoria",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": [
        "gz_clinica",
        "gz_clinica_whatsapp",
        "mail",
        # whatsapp_mkt: o controlador da API usa wl.lead.normalize_phone
        # em env["wl.lead"], sem guarda — cinco pontos. Chegava por
        # transitividade via gz_clinica_whatsapp: dependência
        # ACIDENTAL. Remover o WhatsApp da clínica quebraria a recepção
        # por um motivo sem relação aparente com ela.
        "whatsapp_mkt",
    ],
    "data": [
        "security/gz_clinica_recepcao_groups.xml",
        "security/ir.model.access.csv",
        "security/gz_company_rules.xml",
        "views/gz_recepcao_template_views.xml",
        "views/res_users_views.xml",
        "data/gz_recepcao_template_data.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
