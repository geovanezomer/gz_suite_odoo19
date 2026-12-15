# -*- coding: utf-8 -*-
"""Marca que distingue um PERFIL de um grupo qualquer.

## Por que um booleano e não um modelo novo

A tentação era criar `gz.perfil.acesso` com um many2many para
`res.groups` — parece mais arrumado. É a mesma escolha que o
`access_management_ai` fez, com o modelo `access.role`.

O problema é que aí existem duas respostas para "o que este usuário
pode fazer": a do Odoo (`res.users.all_group_ids`) e a do modelo
paralelo. E elas divergem no dia em que alguém mexe pela tela nativa
de usuários — que continua existindo, porque o ajuste fino mora lá.

Perfil aqui **é** um `res.groups`. O `implied_ids` nativo faz o
acúmulo, o `all_group_ids` computa a união, e o ACL consulta o mesmo
lugar de sempre. O booleano só serve para a tela de configuração saber
quais dos ~400 grupos da base são perfis.

## Por que perfil não pode ter `privilege_id`

Grupos sob um mesmo privilégio renderizam como seleção EXCLUSIVA na
aba de Permissões do usuário (é o que `_get_view_group_hierarchy`
monta em `res_groups.py` do Odoo 19). Marcar "Comercial" apagaria
"RH".

Perfil sem privilégio aparece como caixa independente — que é
exatamente o acúmulo pedido: Comercial + RH são duas caixas marcadas.
A constraint abaixo impede que alguém desfaça isso sem querer pela
tela.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResGroups(models.Model):
    _inherit = "res.groups"

    gz_e_perfil = fields.Boolean(
        string="É um perfil de acesso",
        default=False,
        help="Marcado, o grupo aparece em Definições → Usuários e "
             "Empresas → Perfis de acesso. Perfil é um pacote de "
             "outros grupos: quem o recebe herda tudo que ele inclui.")

    @api.constrains("gz_e_perfil", "privilege_id")
    def _check_perfil_sem_privilegio(self):
        """Perfil com privilégio deixa de ser acumulável.

        Sem esta guarda o defeito é silencioso: o perfil continua
        existindo, continua concedendo, e só some da tela ao marcar
        outro do mesmo privilégio. Ninguém liga uma coisa à outra.
        """
        for grupo in self:
            if grupo.gz_e_perfil and grupo.privilege_id:
                raise ValidationError(_(
                    "O perfil '%(nome)s' não pode ter privilégio "
                    "(%(priv)s). Grupos do mesmo privilégio são "
                    "mutuamente exclusivos na tela de usuário, e o "
                    "perfil precisa ser acumulável com os outros.",
                    nome=grupo.name, priv=grupo.privilege_id.name))
