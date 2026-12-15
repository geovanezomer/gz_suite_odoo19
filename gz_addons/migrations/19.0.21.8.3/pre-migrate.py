# -*- coding: utf-8 -*-
"""Limpa do banco a referência ao campo `gz_ocultar_suporte`.

O QUE ACONTECEU (09/09/2026)
============================
A 21.8.0 removeu o campo `gz_ocultar_suporte`: no Odoo 19,
documentação e suporte são o MESMO item de menu (`support`, rotulado
"Help"), e eu havia criado duas opções para uma coisa só.

Remover o campo do Python e do arquivo XML não bastou. A view gravada
no banco — criada quando o módulo estava na 21.7.0 — continuava
declarando o campo, e **toda view que herda `res.config.settings` é
validada em conjunto**. Resultado: a tela de configuração inteira
passou a abortar o upgrade.

O ciclo era fechado: o `-u` só regrava a view DEPOIS de validar a
tela, e a validação falhava por causa da própria view antiga. Cada
tentativa abortava antes de corrigir o que a faria funcionar.

O sintoma enganava: o erro apontou para o arquivo do `gz_mcp`, depois
para o do `gz_addons` — nenhum dos dois com defeito no disco. Eram só
os que estavam sendo carregados quando a cadeia era validada.

`pre-migrate` é essencial aqui: precisa rodar ANTES de o Odoo tocar
nas views deste upgrade. Em `post` seria tarde.

A LIÇÃO
=======
Remover campo usado em view exige limpar o registro do banco na mesma
entrega. É primo do caso das migrações duplicadas do `gz_clinica`: o
`tar` não apaga do disco, e o `-u` não apaga do banco.
"""
import logging

_logger = logging.getLogger(__name__)

CAMPO = "gz_ocultar_suporte"


def migrate(cr, version):
    if not version:
        return
    # As views que citam o campo são apagadas; o `-u` as recria em
    # seguida a partir do XML atual, que já não o tem. Apagar é seguro
    # porque toda view deste módulo nasce de arquivo — nenhuma foi
    # feita a mão pelo operador.
    cr.execute("""
        SELECT id FROM ir_ui_view
         WHERE model = 'res.config.settings'
           AND arch_db::text LIKE %s
    """, ("%" + CAMPO + "%",))
    ids = [r[0] for r in cr.fetchall()]
    apagadas = len(ids)

    if ids:
        # O `ir_model_data` sai JUNTO. Apagar só a view deixaria o
        # xmlid apontando para registro inexistente, e o `-u` seguinte
        # ou falha ou cria um segundo registro para o mesmo xmlid —
        # dois, e ninguém sabe qual a tela usa.
        cr.execute("""
            DELETE FROM ir_model_data
             WHERE model = 'ir.ui.view' AND res_id IN %s
        """, (tuple(ids),))
        cr.execute("DELETE FROM ir_ui_view WHERE id IN %s", (tuple(ids),))

    # A definição do campo também sai: `ir_model_fields` guarda a
    # coluna de um campo que o Python não declara mais, e ela
    # reaparece em domínios e filtros salvos.
    cr.execute("""
        DELETE FROM ir_model_fields
         WHERE name = %s AND model = 'res.config.settings'
    """, (CAMPO,))

    if apagadas:
        _logger.info(
            "GZ ADDONS: %s view(s) de configuração citando '%s' "
            "removida(s) — o campo saiu na 21.8.0 e o registro antigo "
            "derrubava a tela inteira. O -u as recria sem ele.",
            apagadas, CAMPO)
