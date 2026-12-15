# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — comissão do profissional",
    "version": "19.0.1.2.0",
    "category": "Accounting",
    "summary": "Liga o atendimento da clínica à comissão da OCA: o "
               "agente é o profissional que atendeu, não o cliente da "
               "fatura.",

    "author": "GZ Consultoria",
    "company": "Convsul",
    "website": "https://convsul.com",
    "license": "LGPL-3",

    "description": """
GZ Clínica — comissão
=====================

Por que um módulo PRÓPRIO
--------------------------
A ponte precisa conhecer os dois lados: ``gz.clinica.consulta``, de onde
vem o profissional, e a comissão da OCA, para onde vai o agente.

Pô-la no ``gz_financeiro_br`` obrigaria o financeiro a depender do
``gz_clinica`` — e **nenhum módulo financeiro depende da clínica hoje**.
Essa separação não é acidente: é ela que permite instalar o financeiro
numa empresa que não é clínica, e foi confirmada por fecho transitivo na
revisão de arquitetura.

Pô-la no ``gz_clinica`` teria o problema espelhado: a clínica passaria a
depender de comissão, que ela não usa para mais nada.

Módulo-ponte resolve os dois, e é o padrão que o
``gz_clinica_automation`` já estabeleceu neste portfólio.

O que ele faz
-------------
Sobrescreve ``_compute_agent_ids`` — o gancho OFICIAL da OCA, que
levanta ``NotImplementedError`` na classe base justamente para ser
implementado — para que a comissão siga o profissional do atendimento.

Sem isto, **nenhuma linha de comissão nascia**: a OCA herda o agente do
CLIENTE da fatura, e o paciente nunca tem agente cadastrado. O compute
devolvia vazio para toda linha, sempre, sem erro nenhum, e os quatro
módulos de comissão pareciam instalados e funcionando.

O que ele NÃO decide
--------------------
Percentual e forma de apuração continuam no cadastro
(``commission.item`` do ``sale_commission_oca_product_criteria``).

Três regras de negócio precisam de validação antes da primeira
liquidação — estão no cabeçalho de ``models/gz_comissao_clinica.py``,
marcadas como REGRA DE NEGÓCIO A VALIDAR.
""",

    "depends": [
        "gz_clinica",
        "account_commission_oca",
    ],

    "data": [
        "views/hr_employee_views.xml",
    ],
    "installable": True,
    "application": False,
    # `auto_install` False de propósito: o módulo muda COMO a comissão é
    # atribuída, e isso precisa ser decisão de quem administra o repasse
    # — não algo que aparece sozinho porque duas dependências
    # coincidiram numa base.
    "auto_install": False,
}
