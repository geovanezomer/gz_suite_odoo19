# -*- coding: utf-8 -*-
"""Leva as preferências para o `session_info`.

**Por que aqui e não por RPC.** As alças de arrasto precisam saber o
tamanho inicial no momento em que o formulário monta. Buscar do banco a
cada tela aberta seria uma chamada de rede por formulário — e o usuário
veria a tela pular do padrão para o tamanho salvo, meio segundo depois.

Pendurando no `session_info`, os valores chegam junto com o
carregamento da página e estão disponíveis antes do primeiro render.
"""
from odoo import models


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        info = super().session_info()
        usuario = self.env.user
        info.update({
            "gz_chatter_extra": usuario.gz_chatter_extra or 0,
            "gz_form_extra": usuario.gz_form_extra or 0,
            # -1 é "nunca definido". Zero é valor VÁLIDO — linhas no
            # máximo de compactação —, então não serve de sentinela.
            "gz_row_padding": (usuario.gz_row_padding
                               if usuario.gz_row_padding is not False
                               else -1),
            "gz_x2many_alturas": usuario.gz_x2many_alturas or "{}",
            # Posição do chatter: lida pelo `gz_chatter_direita.js` no
            # momento em que o formulário é COMPILADO — antes de
            # qualquer render. Uma chamada RPC aqui seria tarde demais.
            "gz_chatter_direita": bool(usuario.gz_chatter_direita),
        })
        return info
