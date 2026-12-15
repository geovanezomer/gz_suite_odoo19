# -*- coding: utf-8 -*-
"""O código de ato da Gestão de Contratos (R2; lições FN5/FN7): cada formulário que grava leva um
código aleatório, gerado pelo servidor ao montar a página. O ato grava o código na MESMA transação,
depois de travar o pedido; o mesmo código de novo (duplo clique, a rede repetindo o POST, o "voltar"
do navegador) não refaz nada: a rota responde como se tivesse acabado de fazer.

Por que SQL com `ON CONFLICT DO NOTHING`, e não o ORM: o primeiro clique e o segundo chegam juntos.
O segundo espera a trava do pedido; quando o primeiro grava, o segundo — que começou ANTES, em
REPEATABLE READ — não vê a linha nova. O PostgreSQL recusa então o `INSERT … ON CONFLICT` com
"could not serialize" (a linha que conflita não é visível no instantâneo) e o Odoo repete a
requisição inteira (`service.model.retrying`); na repetição a linha existe e o ato não se refaz. Com
o ORM seria um `IntegrityError` (500).

O código vale por usuário; guardado 2 dias (só serve contra a repetição).
"""
import re
from datetime import timedelta

from odoo import api, fields, models

CODIGO = re.compile(r"[A-Za-z0-9_-]{16,64}")
GUARDA_DIAS = 2


class GzRecepcaoAto(models.Model):
    _name = "gz.recepcao.ato"
    _description = "Gestão de Contratos: código de ato (contra o duplo clique)"
    _order = "id desc"
    _log_access = False

    codigo = fields.Char(required=True, readonly=True)
    usuario_id = fields.Many2one("res.users", required=True, readonly=True, index=True,
                                 ondelete="cascade")
    pedido_id = fields.Many2one("gz.clinica.adesao", readonly=True, ondelete="cascade")
    ato = fields.Char(readonly=True)
    data = fields.Datetime(required=True, readonly=True, default=fields.Datetime.now)

    _codigo_unico = models.Constraint("UNIQUE(usuario_id, codigo)",
                                      "Código de ato repetido.")

    @api.model
    def _gz_valido(self, codigo):
        return isinstance(codigo, str) and bool(CODIGO.fullmatch(codigo))

    @api.model
    def _gz_marcar(self, codigo, ato, pedido=None):
        """True: o código é novo (o ato segue). False: já foi usado (o ato já foi feito)."""
        self.env.cr.execute(
            """INSERT INTO gz_recepcao_ato (codigo, usuario_id, pedido_id, ato, data)
               VALUES (%s, %s, %s, %s, (now() AT TIME ZONE 'UTC'))
               ON CONFLICT (usuario_id, codigo) DO NOTHING RETURNING id""",
            (codigo, self.env.uid, pedido.id if pedido else None, ato), log_exceptions=False)
        return bool(self.env.cr.fetchone())

    @api.model
    def _gz_expurgar(self):
        limite = fields.Datetime.now() - timedelta(days=GUARDA_DIAS)
        self.env.cr.execute("DELETE FROM gz_recepcao_ato WHERE data < %s", (limite,))
        return True
