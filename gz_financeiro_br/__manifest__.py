# -*- coding: utf-8 -*-
{
    'name': 'GZ Financeiro BR',
    'version': '19.0.43.1.1',
    'category': 'Accounting/Localizations',
    'summary': 'Menus e views do financeiro no vocabulário brasileiro',
    'description': """
GZ Financeiro BR
================

Camada de apresentação sobre o financeiro do Odoo, sem alterar nada de
contabilidade, conciliação ou apuração.

O que faz
---------
* Renomeia e reordena os menus de Clientes, Fornecedores, Financeiro e
  Revisar para o vocabulário usado nos sistemas financeiros brasileiros.
* Renomeia via ``post_init_hook`` (ver hooks.py): um ``.po`` não alcança
  menus de outros módulos, e ``<menuitem name=>`` grava só no idioma base.
* Achata os agrupamentos intermediários (Transações, Fechamento, Gestão,
  Ações, Controle, Registros) — menus sem filhos e sem ação são ocultados
  automaticamente pelo Odoo.
* Acrescenta o relatório "Relatórios de Pagamentos", inexistente no padrão.
* Telas de **Posições Consolidadas**: Contas a Pagar, Contas a Receber e
  Vencidos tratando cada ``account.move.line`` de conta a pagar/receber
  como uma obrigação própria — a visão que as telas nativas não oferecem,
  já que lá o vencimento fica dentro da fatura. Mais a tela de conciliação
  bancária.
* Acrescenta o botão **Visualizar** nos wizards de relatório do
  base_accounting_kit, que só ofereciam Imprimir (PDF) e Exportar XLSX.
  Reaproveita o mesmo template e os mesmos dados, trocando apenas o
  report_type de qweb-pdf para qweb-html.

O que NÃO faz
-------------
Nenhuma alteração em lógica contábil, plano de contas, impostos ou
conciliação. É fachada, não motor.
""",
    'author': 'GZ Consultoria de Negócios & Investimentos',
    'maintainer': 'Geovane Zomer',
    'depends': [
        # Reposiciona os menus de comissão para dentro do Faturamento.
        'account_commission_oca',
        'account',
        # 'web': componentes OWL, absorvidos do gz_fluxo_projetado e do
        # gz_painel_financeiro na etapa 3 da consolidação.
        'web',
        'base_accounting_kit',
        'base_account_budget',
        # A tela Notas de Saída lê os campos l10n_br_fiscal_* da fatura,
        # definidos aqui. Dependência leve: o gz_emissao_notas_focus só
        # precisa de account, sale e base_address_extended.
        #
        # Até a 19.0.4.0.0 a dependência era do gz_importacao_mcp_notas,
        # porque a tela de ENTRADA (gz.nfe.recebida) era declarada neste
        # módulo. Por transitividade isso arrastava o odoo_mcp_manager e
        # suas dependências Python (pydantic, mcp, jinja2): uma camada de
        # apresentação de 341 linhas exigia a stack de IA inteira só para
        # renomear menus. A tela foi para o módulo dono do modelo e o menu
        # dela é reparentado por hooks.py quando ambos estão instalados.
        'gz_emissao_notas_focus',
        # O ponto "O que falta configurar" (res.company._gz_pendencias, B2 0811r). Já vinha
        # pelo gz_emissao_notas_focus; declarado por ser usado aqui.
        'gz_base',
        # NÃO depender do gz_mcp. É CIRCULAR: o gz_mcp depende deste
        # módulo (ver o manifesto dele, linha 47). Declarar o inverso faz
        # o Odoo descartar os DOIS em silêncio — "Some modules have
        # inconsistent states", sem dizer que a causa é o ciclo.
        #
        # Por isso o wizard de conciliação usa `hasattr` antes de chamar
        # os métodos do ai.tool, e a lista de extratos não referencia
        # campos definidos lá.
    ],
    'data': [
        'data/gz_dre_ifrs18.xml',
        'views/commission_menus.xml',
        'security/ir.model.access.csv',
        "security/gz_company_rules.xml",
        'views/gz_titulos_views.xml',
        'views/gz_extratos_views.xml',
        'views/gz_extrato_importado_views.xml',
        'views/gz_criar_regra_views.xml',
        'views/gz_cash_coding_views.xml',
        'data/gz_automatch_cron.xml',
        'data/gz_adiadas_cron.xml',
        'views/gz_automatch_views.xml',
        'views/gz_importar_ofx_views.xml',
        'views/gz_notas_fiscais_views.xml',
        'views/gz_pagamentos_views.xml',
        'views/gz_pagamento_bloco_views.xml',
        'views/gz_relatorios_tela.xml',
        'views/gz_pendencias_views.xml',
        'wizards/gz_regras_conciliacao_views.xml',
        'views/gz_limpar_views.xml',
        'views/gz_menus.xml',
        'views/gz_titulos_menus.xml',
        'views/gz_notas_fiscais_menus.xml',
        'views/gz_orcamento_views.xml',
        'views/account_payment_transferencia_views.xml',
        'wizards/gz_transferencia_views.xml',
        'data/gz_menus_hook.xml',
        # ── Absorvidos na etapa 3 da consolidação ────────────────────
        # Views ANTES dos hooks de menu: gz_menus_hook e
        # gz_painel_menu_hook referenciam ações que precisam existir.
        # fluxo_dashboard ANTES de fluxo_account_account: o segundo tem
        # um <menuitem> cujo parent (menu_gz_fluxo_em_account_root) é
        # definido no primeiro. Menu com pai ainda não carregado derruba
        # a instalação com ParseError — e a ordem alfabética, que eu
        # segui ao montar a lista, era justamente a inversa da correta.
        'views/fluxo_dashboard_views.xml',
        'views/fluxo_account_account_views.xml',
        'views/gz_painel_views.xml',
        'data/fluxo_traducoes.xml',
        'data/gz_painel_menu_hook.xml',
        # ── Faturamento recorrente (absorvido) ──────────────────────
        # views antes do cron e do wizard, que referenciam as ações.
        'views/gz_contrato_views.xml',
        'views/res_partner_ocultar_extratos.xml',
        'wizards/gz_contrato_wizards_views.xml',
        'data/gz_contrato_cron.xml',
        # Produto usado pela liquidacao de comissao. Precisa vir DEPOIS
        # das views, porque o wizard o referencia por default.
        'data/gz_comissao_produto.xml',
        'data/gz_relatorio_gerencial_data.xml',
        'views/gz_relatorio_gerencial_views.xml',
        'report/gz_caminho_resumo.xml',
        'data/gz_balanco_patrimonial.xml',
    ],
    # Mantido para a instalação; a atualização é coberta pelo <function>
    # em data/gz_menus_hook.xml, já que post_init_hook só roda no install.
    'post_init_hook': 'post_init_hook',
    'license': 'LGPL-3',
    'assets': {
        'web.assets_backend': [
            # SCSS base do sistema visual PRIMEIRO: os três painéis usam
            # as variáveis definidas aqui, e SCSS compila na ordem em que
            # é declarado. Invertido, as variáveis não existiriam ainda.
            'gz_financeiro_br/static/src/common/gz_fluxo_base.scss',
            # Fluxo de caixa projetado
            'gz_financeiro_br/static/src/dashboard/dashboard.scss',
            'gz_financeiro_br/static/src/dashboard/dashboard.js',
            'gz_financeiro_br/static/src/dashboard/dashboard.xml',
            # Fluxo de caixa método direto
            'gz_financeiro_br/static/src/direto/direto.scss',
            'gz_financeiro_br/static/src/direto/direto.js',
            'gz_financeiro_br/static/src/direto/direto.xml',
            # Painel financeiro
            'gz_financeiro_br/static/src/painel/painel.scss',
            'gz_financeiro_br/static/src/painel/painel.js',
            'gz_financeiro_br/static/src/painel/painel.xml',
            # Pendências (já era deste módulo)
            'gz_financeiro_br/static/src/pendencias/pendencias.js',
            'gz_financeiro_br/static/src/pendencias/pendencias.xml',
            'gz_financeiro_br/static/src/pendencias/pendencias.scss',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
