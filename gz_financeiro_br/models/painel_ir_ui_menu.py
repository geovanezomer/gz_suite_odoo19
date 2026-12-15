# -*- coding: utf-8 -*-
"""Aplicação do painel no menu, chamada a cada atualização.

Por que aqui e não só no post_init_hook
---------------------------------------
``post_init_hook`` roda uma vez, na instalação. Se falhar, não há segunda
chance — e foi o que aconteceu: o hook não reapontou o menu nativo, o
item próprio ficou desativado, e o resultado foram dois caminhos para
telas diferentes.

Um método chamado por ``<function>`` no data file roda em todo ``-u``, o
que torna a correção idempotente: rodar de novo conserta. Mesmo padrão do
gz_menus_hook.xml do gz_financeiro_br.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

# Candidatos ao "Painel" de Faturamento, na ordem em que apareceram nas
# versões do Odoo.
CANDIDATOS = (
    "account.menu_board_journal_1",
    "account.menu_finance_dashboard",
    "account.open_account_journal_dashboard_kanban",
)


class IrUiMenu(models.Model):
    _inherit = "ir.ui.menu"

    @api.model
    def _gz_limpar_menu_diarios(self):
        """Remove o menu 'Painel de Diários' que existiu brevemente.

        Ele foi criado para dar acesso ao painel nativo e se mostrou
        redundante: Configuração → Diários | Contas leva à mesma tela.

        Sem esta limpeza o item continuaria no banco, apontando para
        uma ação que o módulo não declara mais — e menu que abre nada é
        pior que menu ausente, porque o operador tenta.
        """
        menu = self.env.ref(
            "gz_financeiro_br.menu_gz_painel_diarios",
            raise_if_not_found=False)
        if menu:
            menu.unlink()
            _logger.info("GZ painel: menu 'Painel de Diários' removido.")

    @api.model
    def _gz_aplicar_painel(self):
        """Faz o menu nativo abrir a Visão Financeira."""
        self._gz_limpar_menu_diarios()

        acao = self.env.ref(
            "gz_financeiro_br.action_gz_painel", raise_if_not_found=False)
        if not acao:
            return True

        proprio = self.env.ref(
            "gz_financeiro_br.menu_gz_painel", raise_if_not_found=False)
        referencia = "ir.actions.client,%s" % acao.id

        for xmlid in CANDIDATOS:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not menu or menu._name != "ir.ui.menu":
                continue
            # Sem preservar a ação nativa.
            #
            # O painel de diários continua alcançável por Configuração →
            # Diários | Contas, que é o caminho que a equipe já usa. Um
            # segundo menu para a mesma tela seria duplicidade.
            try:
                menu.write({
                    "name": "Visão Financeira",
                    "action": referencia,
                    "sequence": 0,
                })
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ painel: não foi possível reapontar %s (%s). "
                    "Reativando o item próprio para que a tela continue "
                    "alcançável.", xmlid, exc)
                if proprio:
                    proprio.active = True
                return True

            # Só depois da escrita: desativar antes deixaria o painel novo
            # escondido e o antigo intacto, que foi o defeito da primeira
            # versão.
            if proprio and proprio.active:
                proprio.active = False
            _logger.info(
                "GZ painel: %s aponta para a Visão Financeira.", xmlid)
            return True

        # Nenhum nativo encontrado: o item próprio é o único caminho, e
        # precisa estar ativo.
        if proprio and not proprio.active:
            proprio.active = True
            _logger.info(
                "GZ painel: nenhum painel nativo encontrado — item próprio "
                "reativado.")
        return True
