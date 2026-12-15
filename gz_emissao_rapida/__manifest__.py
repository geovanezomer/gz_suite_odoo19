# -*- coding: utf-8 -*-
{
    "name": "GZ Emissão Rápida de NFS-e",
    "version": "19.0.3.15.0",
    "category": "Accounting/Localizations",
    "summary": "Tela pública para emissão de NFS-e por link, com cobrança no ato",
    "description": """
GZ Emissão Rápida de NFS-e
==========================

Para operação de balcão: muitas notas por dia, valores pequenos, cliente
eventual. Cadastrar parceiro antes de cada nota inviabiliza o atendimento.

A tela é pública, acessada por **link único e revogável** por operador.
O CNPJ não serve de senha — ele está em toda nota fiscal que a empresa já
emitiu, e quem tivesse a URL poderia gerar documento fiscal em nome da
empresa, com ISS a recolher e prazo de cancelamento.

Cada link:

* pertence a **uma empresa** — o operador da filial A não emite pela B;
* pode ser desativado individualmente;
* registra quem emitiu cada nota.

Fluxo
-----
Preenche tomador, descreve o serviço, informa valor e forma de pagamento.
O sistema cria o parceiro se novo, cria a fatura, posta, registra o
pagamento no diário configurado para aquela forma, e dispara a NFS-e.

**O recibo sai sempre**, independente de a nota ter sido autorizada — é
comprovante de pagamento, não documento fiscal. Se a administração
demorar ou rejeitar, o cliente já foi embora com o recibo e recebe a nota
por e-mail depois.
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "maintainer": "Geovane Zomer",
    "depends": [
        "account",
        "gz_emissao_notas_focus",
        # Os menus ficam dentro de "Notas Fiscais", criado lá. Concentrar
        # os documentos fiscais num lugar só evita procurar em dois.
        "gz_financeiro_br",
        # UX-7 (pacote B3): os tokens do visual teal (gz_base/static/src/css/tokens_convsul.css).
        # Já instalado em toda base (auto_install, só depende de 'base').
        "gz_base",
    ],
    "data": [
        'security/gz_emissao_rules.xml',
        "security/ir.model.access.csv",
        "security/gz_company_rules.xml",
        "views/gz_emissao_link_views.xml",
        "views/gz_emissao_templates.xml",
        # DEPOIS do templates: o recibo em página usa o mesmo módulo de
        # estilos e o t-call exige que os ids já estejam registrados.
        "views/gz_emissao_recibo.xml",
        "views/gz_emissao_dia.xml",
        "wizard/gz_emissao_cancelar_wizard_views.xml",
        "views/gz_emissao_registro_views.xml",
        "data/gz_emissao_cron.xml",
        "views/gz_emissao_menus.xml",
        "data/gz_menus_hook.xml",
    ],
    # SEM assets no bundle. E é correção de um defeito real.
    #
    # O CSS e o JS já são carregados pelo <link> e pelo <script> do próprio
    # template — o bundle era redundante e cobrava caro por isso:
    # web.assets_frontend entra em TODAS as páginas do site, e a linha
    #
    #     html, body { height: 100%; overflow: hidden; }
    #
    # travava a rolagem do site institucional inteiro no desktop.
    #
    # No celular funcionava, o que atrasou a descoberta: o media query de
    # 900px devolve overflow auto, e só o desktop sofria.
    #
    # A regra faz sentido NA TELA DE BALCÃO — o operador atende de pé e
    # rolar para achar um campo custa tempo. Fora dela, não.
    "license": "LGPL-3",
    "installable": True,
    "application": False,
}
