# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "GZ | Automações da Clínica",
    "version": "19.0.5.0.0",
    "category": "Productivity",
    "summary": "Interpretação das respostas do paciente (confirmação e nota)",
    "description": """
GZ | Automações da Clínica
==========================

Ponte entre o motor de réguas (gz_automation) e a clínica.

Q7 (decisão do dono, 11/11/2026): a clínica tem UM motor de mensagens, a
fila do ``gz_clinica_whatsapp`` (lembrete D-1, confirmação H-2 com botões,
aviso de cancelamento, falta, pós-atendimento, recall). As fontes de evento
da clínica para as réguas do gz_automation saíram, e a migração 19.0.5.0.0
arquivou as réguas que havia, com a nota no nome. O gz_automation segue
para RH e cobrança.

O que continua aqui
-------------------

A interpretação da resposta do paciente pelo WhatsApp
(``gz_registrar_confirmacao``, ``gz_registrar_nps``) e a nota de satisfação
na ficha da consulta.
""",
    "author": "GZ Consultoria",
    "website": "https://gzx.com.br",
    "license": "AGPL-3",
    "depends": ["gz_clinica", "gz_automation"],
    "data": [
        "views/gz_clinica_consulta_views.xml",
    ],
    "installable": True,
    "application": False,
    # auto_install: presentes os dois lados, esta ponte é sempre
    # desejável — é o padrão do Odoo para módulo que só existe para
    # ligar dois outros.
    "auto_install": True,
}
