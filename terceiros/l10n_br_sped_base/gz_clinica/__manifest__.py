# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Gestão de Clínica Médica e Odontológica",
    "version": "19.0.1.0.0",
    "category": "Healthcare",
    "summary": "Gestão completa de clínica: recepção, triagem, consultório, odontologia",
    "description": """
GZ Clínica
==========
Módulo de gestão para clínicas médicas e odontológicas, 100% em português
do Brasil. Cobre o fluxo completo de atendimento ambulatorial:

* Cadastro de pacientes (integrado a Contatos) com prontuário completo
* Cadastro de profissionais (médicos, dentistas) com controle de frequência
* Agendamento e check-in de consultas
* Triagem (sinais vitais) separada do atendimento médico
* Painel de chamada de senha (tela pública, sem login)
* Prontuário SOAP (Subjetivo/Objetivo/Avaliação/Plano)
* Prescrições e solicitação de exames
* Convênios e integração com Faturamento nativo do Odoo
* Relatórios de atendimento e frequência de profissionais

Sem módulos de internação/UTI — foco em atendimento ambulatorial.
    """,
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": [
        "base",
        "mail",
        "contacts",
        "account",
        "calendar",
    ],
    "data": [
        # Security
        "security/security.xml",
        "security/ir.model.access.csv",

        # Data
        "data/sequencia_data.xml",
        "data/especialidade_data.xml",
        "data/gz.clinica.cid10.csv",

        # Views
        "views/paciente_views.xml",
        "views/profissional_views.xml",
        "views/consultorio_views.xml",
        "views/especialidade_views.xml",
        "views/convenio_views.xml",
        "views/cid10_views.xml",
        "views/tipo_consulta_views.xml",
        "views/triagem_views.xml",
        "views/consulta_views.xml",
        "views/fila_views.xml",
        "views/prescricao_views.xml",
        "views/exame_views.xml",
        "views/frequencia_views.xml",
        "views/menus.xml",
        "views/painel_chamada_templates.xml",

        # Wizards
        "wizard/checkin_wizard_views.xml",
        "wizard/chamar_proximo_wizard_views.xml",

        # Reports
        "report/receita_medica_report.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "gz_clinica/static/src/css/painel_chamada.css",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
