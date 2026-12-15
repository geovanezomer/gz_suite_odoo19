# -*- coding: utf-8 -*-
"""FIN-2 (avaliação de 11/11/2026): o recebimento corrigido e lançado de novo volta ao livro com o
mesmo pagamento (o lançamento antigo fica estornado). A restrição `unique(payment_id)` dá lugar ao
índice único parcial `_payment_vivo_unico` (só o lançamento NÃO estornado). O Odoo 19 não apaga
sozinho a restrição que saiu do modelo — daí esta migração, idempotente."""


def migrate(cr, version):
    cr.execute("ALTER TABLE gz_caixa_movimento DROP CONSTRAINT IF EXISTS gz_caixa_movimento_payment_unico")
    cr.execute("DELETE FROM ir_model_constraint WHERE name = 'gz_caixa_movimento_payment_unico'")
