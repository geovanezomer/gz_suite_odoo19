# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Repasse ao profissional",
    "version": "19.0.1.3.0",
    "category": "Healthcare",
    "summary": "Regras de repasse por profissional e procedimento, com "
               "vigência, e linhas congeladas por procedimento executado — "
               "no executado ou no recebido.",
    "description": """
GZ Clínica — Repasse ao profissional
====================================
Quanto cabe a cada profissional pelo que executou na clínica.

* **Regra com vigência** por profissional, geral ou por procedimento: valor
  fixo por item ou percentual sobre o cobrado (antes do voucher) ou sobre a
  tabela. Sem regra, nenhum repasse.
* **Linha congelada** por procedimento executado: o valor não muda quando a
  regra muda depois. O que muda depois de apurado vira linha de ajuste.
* **Momento** por empresa (padrão: executado), com sobrescrita opcional no
  profissional (recebido = fatura paga).

A apuração e o pagamento são do RH (``gz.repasse``), pela ponte
``gz_clinica_repasse_rh``. Substitui o ``gz_clinica_comissao`` (OCA).
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": ["gz_clinica"],
    "data": [
        "security/repasse_security.xml",
        "security/ir.model.access.csv",
        "data/repasse_cron.xml",
        "views/repasse_regra_views.xml",
        "views/repasse_linha_views.xml",
        "views/hr_employee_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
