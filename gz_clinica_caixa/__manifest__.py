# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Caixa da Recepção",
    "version": "19.0.1.6.1",
    "category": "Healthcare",
    "summary": "Um livro caixa para a recepção: entradas, saídas e saldo, com "
               "abertura e fechamento do dia, foto do comprovante e prestação de "
               "contas. O financeiro confere e contabiliza. Opcional.",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    "depends": ["gz_clinica", "account", "mail"],
    "data": [
        "security/grupos.xml",
        "security/ir.model.access.csv",
        "data/categorias.xml",
        "report/caixa_report.xml",
        "views/caixa_views.xml",
        # Upgrade clínico (onda 0, 12/10/2026): relatórios do caixa (T10),
        # DEPOIS de caixa_views.xml (usa as ações de lá).
        "views/caixa_relatorios_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            # UX-7 (pacote B3): os tokens do visual teal vêm da fonte única do gz_base (só o claro)
            "gz_base/static/src/css/tokens_convsul.css",
            "gz_clinica_caixa/static/src/scss/caixa.scss",
            "gz_clinica_caixa/static/src/xml/caixa.xml",
            "gz_clinica_caixa/static/src/js/caixa.js",
        ],
        # Tour da janela (UIX-01/UIX-06, pacote 0811n): roda pelo tests/test_caixa_tela.py.
        "web.assets_tests": [
            "gz_clinica_caixa/static/tests/tours/*.js",
        ],
    },
    "installable": True,
    "application": False,
}
