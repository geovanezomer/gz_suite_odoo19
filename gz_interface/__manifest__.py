# -*- coding: utf-8 -*-
{
    'name': 'GZ Interface — telas que cabem no trabalho',
    'version': '19.0.1.2.0',
    'category': 'Productivity',
    'summary': 'Chatter fixo à direita e redimensionável. Altura do '
               'formulário, das linhas de lista e das listas embutidas '
               'ajustável por arrasto. Cabeçalho longo quebra em vez de '
               'truncar. Preferência por usuário, guardada no banco.',

    'author': 'GZ Consultoria',
    'maintainer': 'GZ Consultoria',
    'company': 'Convsul',
    'website': 'https://convsul.com',

    # LGPL-3 PORQUE É DERIVADO.
    #
    # Este módulo parte do `resizable_form_tax_wrap`, de Core Coddings,
    # publicado sob LGPL-3. Trabalho derivado de LGPL permanece LGPL —
    # não há como relicenciar como proprietário, e fingir o contrário
    # criaria um problema jurídico para a Convsul, não para o autor
    # original.
    #
    # Na prática isso não limita nada aqui: as obrigações da licença se
    # ativam na DISTRIBUIÇÃO, e este módulo roda internamente. Modificar
    # à vontade é permitido; publicar exigiria manter o código aberto.
    'license': 'LGPL-3',

    'description': """
GZ Interface
============

Quatro coisas que o Odoo não deixa ajustar, cada uma com uma alça de
arrasto que lembra o que você escolheu.

Nasceu de um problema concreto: uma nota fiscal de material com 123
itens gera 127 linhas na fatura, e a tela padrão mostra 15 por vez.
Conferir a classificação exigia rolar sete telas.

1. Chatter redimensionável
--------------------------
Quando o Odoo põe o chatter ao lado do formulário, uma alça na borda
esquerda permite alargá-lo ou estreitá-lo. O formulário ocupa o espaço
liberado.

2. Altura do formulário
-----------------------
Uma alça na base permite esticar o formulário, para as listas embutidas
mostrarem mais linhas de uma vez.

3. Altura das linhas e cabeçalho que quebra
-------------------------------------------
Cabeçalhos longos — "Fornecedores - Operações com Partes Não
Relacionadas" — quebram em várias linhas em vez de virar reticências.

Uma alça no canto do cabeçalho ajusta a altura das linhas: compactando,
cabem 40 linhas onde cabiam 15.

4. Altura de listas embutidas
-----------------------------
Uma faixa na base das listas one2many/many2many ajusta a altura de
"Itens de diário", "Linhas do pedido" e afins.

Onde a preferência é guardada
-----------------------------
No BANCO, por usuário — não no navegador.

O módulo de origem usava `localStorage`, o que funciona até alguém
trocar de máquina, usar outro navegador ou limpar o cache. Numa clínica
com cinco unidades e gente que atende em mais de uma, a preferência
sumia sem explicação.

Origem
------
Derivado de `resizable_form_tax_wrap`, de Core Coddings (LGPL-3), com
persistência no banco, textos em português e ajustes de comportamento.
Agradecimento ao autor original.
""",

    'depends': ['mail', 'web'],

    'data': [
        'views/res_users_views.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'gz_interface/static/src/js/gz_preferencias.js',
            'gz_interface/static/src/js/chatter_resizer.js',
            'gz_interface/static/src/js/form_height_resizer.js',
            'gz_interface/static/src/js/list_row_resizer.js',
            'gz_interface/static/src/js/x2many_box_resizer.js',
            'gz_interface/static/src/js/gz_chatter_direita.js',
            'gz_interface/static/src/scss/chatter_resizer.scss',
            'gz_interface/static/src/scss/form_height_resizer.scss',
            'gz_interface/static/src/scss/list_row_resizer.scss',
            'gz_interface/static/src/scss/x2many_box_resizer.scss',
            'gz_interface/static/src/scss/gz_chatter_direita.scss',
        ],
    },

    'installable': True,
    'application': False,
    'auto_install': False,
}
