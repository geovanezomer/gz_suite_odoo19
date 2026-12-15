# -*- coding: utf-8 -*-
"""Remove o parâmetro `ocultar_suporte`, que ficou sem uso.

AUDITORIA PRÉ-VPS (07/09/2026): a versão 21.7.0 criou duas opções —
"Ocultar Documentação" e "Ocultar Suporte" — supondo que fossem itens
distintos do menu do usuário. No Odoo 19 são o MESMO item (`support`,
rotulado "Help"), conferido no fonte.

O parâmetro órfão não quebra nada, mas confunde quem for procurar a
configuração depois: uma chave em `ir.config_parameter` que nenhum
código lê é uma pista falsa.

Só a base local chegou a ter a 21.7.0; o VPS pula direto para a
21.8.0 e nunca cria a chave. A migração existe para o local não ficar
com o resto.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        DELETE FROM ir_config_parameter
         WHERE key = 'gz_addons.ocultar_suporte'
    """)
    if cr.rowcount:
        _logger.info(
            "gz_addons: parâmetro `ocultar_suporte` removido — no "
            "Odoo 19 documentação e suporte são o mesmo item de menu.")
