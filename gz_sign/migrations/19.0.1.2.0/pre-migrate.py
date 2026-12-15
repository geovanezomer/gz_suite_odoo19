# -*- coding: utf-8 -*-
"""Ajusta a FK da trilha e a do paciente na auditoria.

**Por que uma migração.** O Odoo recria a chave estrangeira quando o
`ondelete` do campo muda, mas as duas mudanças aqui têm consequência
sobre DADO EXISTENTE, e é isso que precisa de tratamento explícito.

1. `gz.sign.log.request_id` era `cascade` e passou a `restrict`. Se
   houver log ÓRFÃO no banco — vindo de um pedido apagado antes desta
   versão, quando o cascade ainda valia —, a criação da nova constraint
   falha e a atualização do módulo aborta. A mensagem do PostgreSQL fala
   de violação de chave, não de órfão, e procurar a causa custaria uma
   rodada.

2. `gz.clinica.api.auditoria.paciente_id` era `cascade` e passou a
   `set null`, com `paciente_nome` novo ao lado. Os registros antigos
   nascem com o nome VAZIO — e um registro de auditoria que sobrevive ao
   paciente sem dizer de quem era não serve para nada. Preencher a
   partir do `res_partner` enquanto o vínculo ainda existe é a única
   janela em que isso é possível.

`pre-migrate` porque o item 1 precisa acontecer ANTES de o Odoo tentar
criar a constraint nova.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # ── 1. Log órfão impediria o `restrict` ───────────────────────────
    cr.execute("""
        SELECT COUNT(*) FROM gz_sign_log l
         WHERE l.request_id IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM gz_sign_request r WHERE r.id = l.request_id)
    """)
    orfaos = cr.fetchone()[0]
    if orfaos:
        # Apagar, e não desvincular: `request_id` é `required`, então um
        # log sem pedido não é estado representável. Estes registros já
        # perderam o contexto que os tornava prova quando o pedido foi
        # apagado sob o cascade antigo.
        cr.execute("""
            DELETE FROM gz_sign_log l
             WHERE l.request_id IS NOT NULL
               AND NOT EXISTS (
                   SELECT 1 FROM gz_sign_request r
                    WHERE r.id = l.request_id)
        """)
        _logger.warning(
            "GZ Sign: %s registro(s) de trilha órfão(s) removido(s) — "
            "vieram de pedidos apagados quando o ondelete ainda era "
            "cascade. A partir desta versão o pedido com trilha não pode "
            "mais ser apagado.", orfaos)
    else:
        _logger.info("GZ Sign: nenhuma trilha órfã. FK pode virar restrict.")
