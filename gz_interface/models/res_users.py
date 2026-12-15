# -*- coding: utf-8 -*-
"""Preferências de tamanho de tela, por usuário, no banco.

**Por que não `localStorage`.** O módulo de origem guardava as
preferências no navegador. Funciona até alguém trocar de máquina, usar
outro navegador ou limpar o cache — e aí a tela volta ao padrão sem
explicação, no meio do trabalho.

Numa clínica com cinco unidades e gente que atende em mais de uma, isso
acontece toda semana.

Guardar no `res.users` resolve: a preferência acompanha a pessoa, não o
computador. E como são quatro inteiros por usuário, o custo é
irrelevante.
"""
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    # Todos em PIXELS, e todos com padrão zero — que significa "como o
    # Odoo faz". O módulo não muda nada até alguém arrastar uma alça.
    gz_chatter_extra = fields.Integer(
        string="Largura extra do chatter",
        default=0,
        help="Pixels somados à largura padrão do chatter. Zero é o "
             "comportamento normal do Odoo.")
    gz_form_extra = fields.Integer(
        string="Altura extra do formulário", default=0)
    gz_row_padding = fields.Integer(
        string="Espaçamento das linhas de lista", default=-1,
        help="-1 significa 'não definido' — o zero é um valor válido "
             "(linhas compactas ao máximo), então não serve de sentinela.")
    # TEXTO com JSON, e não inteiro: a altura é POR MODELO E CAMPO.
    # "Itens de diário" numa fatura de 127 linhas quer altura diferente
    # de "Linhas do pedido" numa venda de três, e um valor único
    # tornaria o recurso inútil justamente onde ele serve.
    #
    # Um modelo com uma linha por combinação seria peso sem retorno:
    # são quatro ou cinco entradas por usuário na prática.
    gz_x2many_alturas = fields.Text(
        string="Alturas das listas embutidas", default="{}",
        help="JSON com a altura escolhida para cada lista embutida, "
             "por modelo e campo.")

    # PREFERÊNCIA DE POSIÇÃO, não de tamanho — mas mora aqui pelo mesmo
    # motivo: acompanha a pessoa, não o computador.
    #
    # Nasce LIGADO. O Odoo escolhe sozinho entre chatter ao lado ou
    # embaixo conforme a largura, e a escolha muda quando a janela muda
    # — ver o painel saltar para baixo no meio do trabalho é
    # desnorteante. Quem preferir o comportamento nativo desmarca em
    # Preferências.
    gz_chatter_direita = fields.Boolean(
        string="Chatter sempre à direita",
        default=True,
        help="Mantém o painel de mensagens fixo à direita do "
             "formulário, em telas médias e maiores. Desmarcado, o Odoo "
             "decide sozinho conforme a largura disponível.\n\n"
             "Recarregue a página depois de alterar.")

    @property
    def SELF_READABLE_FIELDS(self):
        """O usuário lê as PRÓPRIAS preferências sem ser administrador.

        Sem isto, a tela de um usuário comum não conseguiria carregar o
        que ele mesmo salvou — o Odoo restringe leitura de `res.users` a
        uma lista branca.
        """
        return super().SELF_READABLE_FIELDS + [
            "gz_chatter_extra", "gz_form_extra",
            "gz_row_padding", "gz_x2many_alturas",
            "gz_chatter_direita",
        ]

    @property
    def SELF_WRITEABLE_FIELDS(self):
        """E grava, que é o ponto: arrastar a alça salva."""
        return super().SELF_WRITEABLE_FIELDS + [
            "gz_chatter_extra", "gz_form_extra",
            "gz_row_padding", "gz_x2many_alturas",
            "gz_chatter_direita",
        ]
