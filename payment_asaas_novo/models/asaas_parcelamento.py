# -*- coding: utf-8 -*-
"""Repasse das taxas do parcelamento ao comprador (29/09/2026).

O Asaas não tem um campo de "juros de parcelamento" na cobrança: a loja
calcula e envia o total já com o acréscimo (é o que o plugin oficial do
Asaas faz). As faixas de taxa ficam EDITÁVEIS no provedor — cada conta
tem as suas, e o Asaas muda as taxas de tempos em tempos.

O cálculo garante à loja o valor do pedido INTEIRO: com taxa p e fixo f,
o total é (valor + f) / (1 - p), arredondado para CIMA no centavo — a
taxa incide sobre o total, e cobrar valor + p·valor deixaria a loja
recebendo menos do que vendeu.

O acréscimo vira uma linha "Juros de parcelamento" no pedido: segue para
a fatura e para a nota (decisão de 29/09/2026).
"""
import math

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

#: Taxas do Asaas no print de 29/09/2026 (cartão, "receba em 32 dias").
FAIXAS_PADRAO = [(1, 1, 1.99), (2, 6, 2.49), (7, 12, 2.99), (13, 21, 3.29)]
FIXO_PADRAO = 0.49


class AsaasFaixaTaxa(models.Model):
    _name = "payment.asaas.faixa.taxa"
    _description = "Faixa de taxa do cartão no Asaas"
    _order = "provider_id, parcelas_de"

    provider_id = fields.Many2one("payment.provider", required=True, ondelete="cascade", index=True)
    parcelas_de = fields.Integer("De (parcelas)", required=True, default=1)
    parcelas_ate = fields.Integer("Até (parcelas)", required=True, default=1)
    percentual = fields.Float("Taxa (%)", digits=(6, 2), required=True)
    fixo = fields.Float("Fixo por cobrança (R$)", digits=(6, 2), default=FIXO_PADRAO)

    @api.constrains("parcelas_de", "parcelas_ate", "percentual")
    def _check_faixa(self):
        for faixa in self:
            if not 1 <= faixa.parcelas_de <= faixa.parcelas_ate <= 21:
                raise ValidationError(_("Faixa de parcelas inválida: de 1 a 21, e 'de' até 'até'."))
            if not 0 <= faixa.percentual < 100:
                raise ValidationError(_("A taxa precisa estar entre 0 e 100%."))


class PaymentProviderParcelamento(models.Model):
    _inherit = "payment.provider"

    asaas_repassar_taxas = fields.Boolean(
        "Repassar as taxas do parcelamento ao comprador",
        help="Ligado: a partir do 'Sem juros até', o comprador paga a taxa do Asaas, e o "
             "acréscimo entra no pedido, na fatura e na nota como 'Juros de parcelamento'.")
    asaas_sem_juros_ate = fields.Integer(
        "Sem juros até (parcelas)", default=1,
        help="Até esta quantidade de parcelas, a loja absorve a taxa (o comprador paga o "
             "valor do pedido). 1 = só à vista sem acréscimo.")
    asaas_faixa_taxa_ids = fields.One2many("payment.asaas.faixa.taxa", "provider_id",
                                           string="Taxas do cartão por faixa de parcelas")
    asaas_produto_juros_id = fields.Many2one(
        "product.product", "Produto dos juros",
        help="A linha do acréscimo no pedido usa este produto (conta de receita e impostos). "
             "Em branco, é criado na primeira cobrança com juros.")

    @api.model_create_multi
    def create(self, vals_list):
        provedores = super().create(vals_list)
        provedores.filtered(lambda p: p.code == "asaas_novo")._asaas_faixas_padrao()
        return provedores

    def _asaas_faixas_padrao(self):
        """Semeia as faixas do print de 29/09/2026 onde não houver nenhuma."""
        Faixa = self.env["payment.asaas.faixa.taxa"].sudo()
        for provedor in self.filtered(lambda p: not p.asaas_faixa_taxa_ids):
            Faixa.create([{"provider_id": provedor.id, "parcelas_de": de, "parcelas_ate": ate,
                           "percentual": pct, "fixo": FIXO_PADRAO} for de, ate, pct in FAIXAS_PADRAO])

    def _asaas_produto_juros(self):
        """O produto da linha de juros — criado NA PRIMEIRA VEZ QUE É USADO.

        Não vem de arquivo de dados (01/10/2026): na atualização, o Odoo
        carrega os módulos na ordem das dependências, e este não depende da
        loja (website_sale). Criado durante a carga, o produto nascia sem a
        coluna OBRIGATÓRIA `publish_date` da loja — que ainda não estava na
        memória — e o banco recusava ("null value in column publish_date").
        Aqui, em uso, o Odoo já está completo."""
        self.ensure_one()
        if self.asaas_produto_juros_id:
            return self.asaas_produto_juros_id
        Parametro = self.env["ir.config_parameter"].sudo()
        produto = self.env["product.product"].sudo().browse(
            int(Parametro.get_param("payment_asaas_novo.produto_juros_id") or 0)).exists()
        if not produto:
            produto = self.env["product.product"].sudo().create({
                "name": _("Juros de parcelamento"), "type": "service", "sale_ok": True,
                "purchase_ok": False, "list_price": 0.0, "taxes_id": [(5, 0, 0)]})
            Parametro.set_param("payment_asaas_novo.produto_juros_id", produto.id)
        self.sudo().asaas_produto_juros_id = produto
        return produto

    def _asaas_faixa(self, parcelas):
        self.ensure_one()
        return self.asaas_faixa_taxa_ids.filtered(
            lambda f: f.parcelas_de <= parcelas <= f.parcelas_ate)[:1]

    def _asaas_parcelamento_total(self, valor, parcelas):
        """(total, acréscimo) para pagar `valor` em `parcelas` no cartão."""
        self.ensure_one()
        valor = round(float(valor or 0.0), 2)
        if (not self.asaas_repassar_taxas or parcelas <= max(self.asaas_sem_juros_ate or 1, 1)
                or valor <= 0):
            return valor, 0.0
        faixa = self._asaas_faixa(parcelas)
        if not faixa:
            return valor, 0.0
        bruto = (valor + faixa.fixo) / (1 - faixa.percentual / 100.0)
        total = math.ceil(round(bruto * 100, 6)) / 100.0
        return total, round(total - valor, 2)

    def _asaas_opcoes_parcelamento(self, valor):
        """As opções do seletor: [{parcelas, total, parcela, juros}]."""
        self.ensure_one()
        opcoes = []
        for n in range(1, max(self.asaas_max_installments or 1, 1) + 1):
            total, acrescimo = self._asaas_parcelamento_total(valor, n)
            opcoes.append({"parcelas": n, "total": total, "parcela": round(total / n, 2),
                           "juros": acrescimo > 0})
        return opcoes

    @staticmethod
    def _asaas_moeda(valor):
        texto = "{:,.2f}".format(valor or 0.0).replace(",", "X").replace(".", ",").replace("X", ".")
        return "R$ " + texto


class PaymentTransactionParcelamento(models.Model):
    _inherit = "payment.transaction"

    def _asaas_aplicar_juros_parcelamento(self, parcelas):
        """Recalcula NO SERVIDOR (o navegador só diz quantas parcelas) e
        acerta a linha de juros no pedido e o valor da transação.

        Sem pedido em aberto (pagamento de fatura já lançada, por exemplo),
        não há onde pôr a linha: cobra o valor original."""
        self.ensure_one()
        provedor = self.provider_id
        maximo = max(provedor.asaas_max_installments or 1, 1)
        if not 1 <= parcelas <= maximo:
            raise ValidationError(_("Parcelamento inválido: de 1 a %s vezes.") % maximo)
        pedidos = self.sudo().sale_order_ids.filtered(lambda o: o.state in ("draft", "sent"))
        if not pedidos:
            return
        if not provedor.asaas_repassar_taxas and not pedidos.order_line.filtered(
                lambda l: l.product_id == provedor.asaas_produto_juros_id):
            return                               # repasse desligado e nada a limpar
        produto = provedor._asaas_produto_juros()
        pedido = pedidos[:1]
        antigas = pedido.order_line.filtered(lambda l: l.product_id == produto)
        if antigas:
            antigas.unlink()                     # o comprador trocou de opção
        base = sum(pedidos.mapped("amount_total"))
        _total, acrescimo = provedor._asaas_parcelamento_total(base, parcelas)
        if acrescimo > 0:
            linha = self.env["sale.order.line"].sudo().create({
                "order_id": pedido.id, "product_id": produto.id, "product_uom_qty": 1,
                "name": _("Juros de parcelamento (%sx no cartão)") % parcelas,
                "price_unit": acrescimo})
            # Imposto não incluso no preço inflaria o total além do calculado:
            # ajusta o preço para a linha somar exatamente o acréscimo.
            if linha.price_total and abs(linha.price_total - acrescimo) > 0.004:
                linha.price_unit = round(acrescimo * acrescimo / linha.price_total, 2)
        self.sudo().amount = sum(pedidos.mapped("amount_total"))
