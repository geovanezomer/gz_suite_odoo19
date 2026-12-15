# -*- coding: utf-8 -*-
{
    "name": "GZ RH — CLTs e PJs",
    "version": "19.0.36.14.1",
    "category": "Human Resources",
    "summary": "Ponto, repasse PJ, ASO, férias, vacinas, ocorrências e dashboard",
    "description": """
RH brasileiro para clínica de porte médio — ciclo laboral completo.
    """,
    "author": "Geovane Zomer",
    "maintainer": "Geovane Zomer",
    "license": "LGPL-3",
    # gz_automation: é o motor de comunicação da suíte. O RH
    # contribui a fonte de evento "rh.repasse_sem_nota" (cobrança da
    # nota do PJ) e a régua se configura lá, junto com as demais.
    "depends": ["hr", "gz_addons", "gz_automation"],
    "data": [
        "security/ir.model.access.csv",
        "security/gz_rh_rules.xml",
        "views/hr_employee_views.xml",
        "views/gz_ocorrencia_views.xml",
        "views/gz_ponto_views.xml",
        "views/gz_importar_ponto_views.xml",
        "views/gz_aso_views.xml",
        "views/gz_ferias_views.xml",
        "views/gz_vacina_views.xml",
        "views/gz_folha_views.xml",
        "views/gz_rh_conta_config_views.xml",
        "views/gz_dashboard_views.xml",
        "report/gz_report_ponto.xml",
        "data/gz_repasse_cron.xml",
        "views/gz_rh_painel_views.xml",
        "data/gz_ponto_cron.xml",
        "data/gz_rh_alerta_eventos.xml",
        "data/gz_folha_sequence.xml",
        "views/gz_pj_valor_views.xml",
        "views/gz_repasse_views.xml",
        "wizards/gz_rh_relatorio_views.xml",
        "wizards/gz_ponto_config_views.xml",
        "wizards/gz_pj_diferenca_views.xml",
        "views/gz_holerite_views.xml",
        "views/gz_rh_menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
