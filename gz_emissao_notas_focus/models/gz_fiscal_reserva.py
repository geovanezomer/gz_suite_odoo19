# -*- coding: utf-8 -*-
"""Reserva da referência Focus e da DPS de cada fatura, fora da linha da fatura.

FIX-1 do pacote 0811p (12/11/2026), trazido do 20 (`gz_emissao_notas` BUG-FIN-01/07).

**O defeito que isto fecha.** A ref e a DPS reservadas eram copiadas para a própria linha de
`account_move` por um cursor separado. Mas `gz_emitir_nota` trava essa linha
(`_gz_travar_fiscal`, `FOR UPDATE`) antes de reservar: o UPDATE do cursor separado esperava 3 s,
desistia e a emissão seguia. No timeout da Focus o rollback apagava a ref e a DPS, e a nova
tentativa mandava OUTRA ref e OUTRA DPS para a mesma fatura — duas NFS-e para um serviço.
Quando a linha não estava travada (rotina da emissão rápida), o commit do cursor separado fazia
a transação principal (REPEATABLE READ, foto mais antiga) cair em `SerializationFailure` ao
gravar a fatura depois.

Aqui a reserva mora numa tabela própria, sem chave estrangeira para `account_move` (a checagem
de FK pediria `FOR KEY SHARE` na linha travada e esperaria do mesmo jeito; e a fatura recém-criada
na transação principal ainda não existe para o cursor separado). A transação principal só LÊ
esta tabela, nunca grava: nada aqui colide com ela.
"""
from odoo import fields, models


class GzFiscalReserva(models.Model):
    _name = "gz.fiscal.reserva"
    _description = "Reserva de referência e DPS da emissão"
    _log_access = False

    move_id = fields.Integer(string="Fatura (id)", required=True, readonly=True)
    ref = fields.Char(string="Referência Focus", readonly=True)
    dps_serie = fields.Integer(string="Série da DPS", readonly=True)
    dps_numero = fields.Integer(string="Número da DPS", readonly=True)
    criado_em = fields.Datetime(string="Reservado em", readonly=True)

    _move_uniq = models.Constraint("UNIQUE(move_id)", "Uma reserva por fatura.")

    def _gz_ler(self, move_id):
        """(ref, serie, numero) já reservados para a fatura, pela transação corrente."""
        self.env.cr.execute(
            "SELECT ref, dps_serie, dps_numero FROM gz_fiscal_reserva WHERE move_id = %s",
            (move_id,))
        linha = self.env.cr.fetchone()
        return linha or (None, None, None)
