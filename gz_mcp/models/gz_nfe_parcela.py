# -*- coding: utf-8 -*-
"""Parcelas das notas recebidas, gravadas e indexadas.

POR QUE EXISTE
==============
O boleto que sai do banco é de UMA parcela, não da nota inteira. A
SUPRIMIX provou: R$ 518,64 no extrato, R$ 1.555,94 na nota — e a nota
tinha três duplicatas de R$ 518,64, 518,65 e 518,65. A DENTAL BRASIL
tinha quatro boletos pagos e dezessete notas na base, e nenhum casou,
porque a busca comparava com o total.

Até aqui as duplicatas eram lidas do XML NA HORA, uma nota por vez — o
`_gz_duplicatas()` que alimenta o cronograma da ficha. Serve para
mostrar; não serve para PROCURAR. Varrer 902 XMLs a cada linha de
extrato é inviável.

Gravadas aqui, com índice em valor e vencimento, a pergunta "que
parcela vale R$ 518,64?" responde em milissegundos.

QUANDO É POPULADO
=================
No mesmo compute que calcula o cronograma (`_compute_gz_parcelas`),
que já roda quando o XML chega. E num `post_init` para as notas que já
têm XML.

Sem `store=True` em One2many não há como indexar — por isso é modelo
próprio, e não campo computado na nota.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class GzNfeParcela(models.Model):
    _name = "gz.nfe.parcela"
    _description = "Parcela (duplicata) de nota recebida"
    _order = "vencimento, numero"
    _rec_name = "display_name"

    nfe_id = fields.Many2one(
        "gz.nfe.recebida", string="Nota", required=True,
        ondelete="cascade", index=True)
    numero = fields.Char(string="Parcela", help="nDup do XML: 001, 002…")
    vencimento = fields.Date(string="Vencimento", index=True)
    valor = fields.Float(string="Valor", digits="Product Price", index=True)

    # Herdados da nota, armazenados para a busca não precisar de join.
    company_id = fields.Many2one(
        related="nfe_id.company_id", store=True, index=True)
    emitente_cnpj = fields.Char(
        related="nfe_id.emitente_cnpj", store=True, index=True)
    emitente_nome = fields.Char(related="nfe_id.emitente_nome", store=True)
    estado_lancamento = fields.Selection(
        related="nfe_id.estado_lancamento", store=True, index=True)

    # Quando a nota é lançada, cada parcela vira um título. Guardar o
    # vínculo permite ir da linha do extrato à parcela e da parcela ao
    # título — e saber quais parcelas já foram pagas.
    move_line_id = fields.Many2one(
        "account.move.line", string="Título gerado", readonly=True,
        index=True,
        help="A linha de contas a pagar que esta parcela virou quando a "
             "nota foi lançada. Vazio enquanto a nota estiver pendente.")

    display_name = fields.Char(compute="_compute_display_name")

    @api.depends("nfe_id.numero", "numero", "valor", "vencimento")
    def _compute_display_name(self):
        for p in self:
            p.display_name = "NF %s · parcela %s · R$ %.2f · %s" % (
                p.nfe_id.numero or "?", p.numero or "?",
                p.valor or 0.0, p.vencimento or "sem data")

    # ------------------------------------------------------------------
    @api.model
    def gz_candidatas(self, valor, company, tolerancia=0.50, cnpj=None,
                      data=None, janela_dias=120):
        """Parcelas pendentes que casam com um valor.

        `tolerancia` em reais: R$ 0,50 cobre arredondamento de
        duplicata. `cnpj` filtra pelo emitente quando o histórico do
        extrato trouxe um. `data` e `janela_dias` descartam parcela cujo
        vencimento esteja longe demais do pagamento — boleto de abril
        pago em setembro é possível, mas raro, e só entra se nada mais
        casar.
        """
        dominio = [
            ("company_id", "=", company.id),
            ("estado_lancamento", "=", "pendente"),
            ("move_line_id", "=", False),
            ("valor", ">=", abs(valor) - tolerancia),
            ("valor", "<=", abs(valor) + tolerancia),
        ]
        if cnpj:
            dominio.append(("emitente_cnpj", "=", cnpj))
        candidatas = self.search(dominio, order="vencimento")
        # Coincidência EXATA vence a tolerância (26/09/2026): a tolerância
        # cobre arredondamento do banco; três parcelas de 518,64/518,65
        # entravam todas, e o extrato de 518,64 não achava a sua.
        exatas = candidatas.filtered(
            lambda p: abs((p.valor or 0.0) - valor) < 0.005)
        if exatas:
            candidatas = exatas
        if data and janela_dias and candidatas:
            perto = candidatas.filtered(
                lambda p: p.vencimento
                and abs((p.vencimento - data).days) <= janela_dias)
            if perto:
                candidatas = perto
        return candidatas
