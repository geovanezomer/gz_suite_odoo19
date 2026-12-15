# -*- coding: utf-8 -*-
"""Reposicionamento dos menus deste módulo.

O problema
----------
"Listar Notas de Entrada" e "Sincronizar NF-e Recebidas" são criadas aqui,
mas posicionadas no menu Notas Fiscais pelo mapa ``REPARENTAR`` do
``gz_financeiro_br``.

Atualizar este módulo sozinho recria os menus no pai original —
Fornecedores —, e o hook do outro módulo não roda. Os itens somem do lugar
certo, e a correção era sempre "atualize o gz_financeiro_br também".
Aconteceu três vezes numa única sessão.

Por que não declarar a dependência
----------------------------------
``gz_financeiro_br`` depende de ``gz_emissao_notas_focus``, e este módulo
também. Declarar a dependência inversa criaria um caminho onde a ordem de
instalação passa a importar, e o ganho seria só chamar um método.

O caminho escolhido: chamar o método do outro módulo **se ele existir**.
Sem ele, os menus ficam onde nasceram — que é o comportamento correto
quando o módulo que os reorganiza não está presente.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class IrUiMenu(models.Model):
    _inherit = "ir.ui.menu"

    @api.model
    def gz_reaplicar_menus_notas(self):
        """Repõe os menus deste módulo no lugar certo.

        Chamado por ``<function>`` a cada atualização. Idempotente: o
        método do gz_financeiro_br reaplica o mapa inteiro, e rodar duas
        vezes tem o mesmo efeito de rodar uma.
        """
        if not hasattr(self, "gz_aplicar_nomes_br"):
            _logger.info(
                "GZ menus: gz_financeiro_br não está instalado — os menus "
                "de notas ficam onde foram criados.")
            return True
        try:
            self.gz_aplicar_nomes_br()
        except Exception as exc:  # noqa: BLE001
            # Menu fora do lugar é incômodo; carga que falha é parada de
            # produção. A troca é fácil de fazer.
            _logger.warning(
                "GZ menus: falha ao reaplicar o posicionamento (%s). Os "
                "menus podem estar no pai original.", exc)
        return True
