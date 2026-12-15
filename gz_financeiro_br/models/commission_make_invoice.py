# -*- coding: utf-8 -*-
"""Default de produto no assistente de faturamento de comissão."""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class CommissionMakeInvoice(models.TransientModel):
    """O assistente do OCA pede um produto e não sugere nenhum.

    **O defeito.** `product_id` é `required=True` sem `default`. O
    diário tem default (primeiro de compra da empresa); o produto fica
    em branco. Na primeira liquidação, o operador recebe "campo
    obrigatório" e escolhe da lista o que parecer razoável — e o
    repasse ao médico vai para a conta de qualquer produto que ele
    tenha clicado.

    O erro é silencioso: a fatura é criada, o médico recebe, e só o
    balancete do mês seguinte mostra o repasse em "Material de
    Escritório".

    Aqui o produto padrão é o `product_comissao_medica`, que nasce
    apontando para Custo dos Serviços Prestados — repasse é custo
    direto, não despesa administrativa.
    """

    _inherit = "commission.make.invoice"

    @api.model
    def default_get(self, fields_list):
        valores = super().default_get(fields_list)
        if valores.get("product_id") or "product_id" not in fields_list:
            return valores
        # `ref` com raise_if_not_found=False: se alguém apagar o
        # produto, o assistente volta ao comportamento antigo (campo
        # vazio) em vez de quebrar.
        produto = self.env.ref(
            "gz_financeiro_br.product_comissao_medica",
            raise_if_not_found=False)
        if produto:
            # O data cria um product.template; o wizard quer a
            # product.product correspondente.
            variante = produto.product_variant_id
            if variante:
                valores["product_id"] = variante.id
        return valores
