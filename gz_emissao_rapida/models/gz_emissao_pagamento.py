# -*- coding: utf-8 -*-
"""As formas de pagamento de um atendimento.

Existe porque pagar R$ 80 no cartão e R$ 20 em dinheiro é rotina de
recepção de clínica, não exceção. Enquanto a tela aceitava uma forma só,
o operador tinha duas saídas ruins: emitir duas notas para o mesmo
atendimento, ou declarar tudo numa forma e deixar o fechamento de caixa
mentir — a gaveta com R$ 20 a mais e o cartão com R$ 20 a menos, sem
nada no sistema explicando.

O caminho contábil não precisou de regra nova. Cada forma vira um
``account.payment`` no SEU diário, e o diário é que decide a conta:

    Fatura        D Contas a Receber        100,00
                  C Receita                 100,00

    Dinheiro      D Caixa                    20,00
                  C Contas a Receber         20,00

    Cartão        D Recebimentos pendentes   80,00
                  C Contas a Receber         80,00

Os três pagamentos conciliam contra a MESMA fatura, que fecha quando a
soma bate. O dinheiro entra no caixa na hora porque o método do diário
de caixa aponta para a própria conta de caixa; o cartão fica em
"Recebimentos pendentes" porque a adquirente ainda não repassou — e é
contra esse saldo que o OFX vai conciliar quando o repasse cair.

Ou seja: a divisão produz a contabilidade certa sozinha, desde que os
diários estejam certos. Nenhum ramo especial no código.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

FORMAS = [
    ("dinheiro", "Dinheiro"),
    ("cartao", "Cartão"),
    ("pix", "PIX"),
]


class GzEmissaoPagamento(models.Model):
    _name = "gz.emissao.pagamento"
    _description = "Forma de pagamento do atendimento"
    _order = "registro_id, id"

    registro_id = fields.Many2one(
        "gz.emissao.registro", string="Atendimento",
        required=True, ondelete="cascade", index=True)
    forma = fields.Selection(FORMAS, string="Forma", required=True)
    valor = fields.Monetary(string="Valor", required=True)

    payment_id = fields.Many2one(
        "account.payment", string="Pagamento", readonly=True,
        ondelete="set null",
        help="O lançamento gerado por esta forma. Fica gravado para que "
             "o cancelamento saiba exatamente o que desfazer.")

    company_id = fields.Many2one(
        related="registro_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="registro_id.currency_id")

    @api.depends("forma", "valor", "currency_id")
    def _compute_display_name(self):
        """"Pix — R$ 25,00" em vez do nome técnico (26/09/2026 — pego pelo
        teste-guarda de nomes de exibição)."""
        from odoo.tools import format_amount
        rotulos = dict(self._fields["forma"]._description_selection(self.env))
        for rec in self:
            forma = rotulos.get(rec.forma, rec.forma or "Pagamento")
            valor = (format_amount(self.env, rec.valor, rec.currency_id)
                     if rec.currency_id else "%.2f" % (rec.valor or 0.0))
            rec.display_name = "%s — %s" % (forma, valor)

    @api.constrains("valor")
    def _check_valor(self):
        for linha in self:
            if linha.valor <= 0:
                raise ValidationError(_(
                    "Cada forma de pagamento precisa de valor maior que "
                    "zero. Para retirar uma forma, remova a linha."))

    def name_get(self):
        rotulos = dict(FORMAS)
        return [(l.id, "%s — R$ %.2f" % (rotulos.get(l.forma, l.forma),
                                         l.valor)) for l in self]
