# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Cooperativa: cobrado × repassado",
    "version": "19.0.1.0.0",
    "category": "Accounting/Reporting",
    "summary": "Relatório somente leitura: o que a cooperativa cobrou na conta de luz × a receita lançada dela, por unidade e mês",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "maintainer": "Geovane Zomer",
    "depends": ["gz_clinica", "account"],
    "description": """
Cooperativa: cobrado × receita lançada
======================================

Somente leitura, no menu Relatórios do Financeiro. Por unidade, cooperativa
e mês: o que a cooperativa descontou na conta de luz (as competências das
UCs, vindas da remessa importada na clínica) × a receita confirmada com a
cooperativa como parceiro (mesmo cadastro ou mesmo CNPJ) na filial que a
atende — e a diferença, com cada linha levando à UC ou ao lançamento.

Nada é lançado e nada é enviado à cooperativa: a comunicação com ela
continua manual.
""",
    "data": [
        "security/ir.model.access.csv",
        "security/cooperativa_conferencia_rules.xml",
        "views/cooperativa_conferencia_views.xml",
    ],
    "license": "LGPL-3",
    "installable": True,
    "auto_install": True,
    "application": False,
}
