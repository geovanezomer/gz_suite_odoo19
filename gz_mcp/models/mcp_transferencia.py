# -*- coding: utf-8 -*-
"""Transferência de dinheiro entre contas e entre estabelecimentos.

**Diferente do `extrato_transferir`**, que classifica uma linha de
extrato que JÁ aconteceu. Estas ferramentas REGISTRAM a transferência —
o dinheiro sai de um saldo e entra em outro no momento da chamada.

Duas operações, e a distinção não é de conveniência:

* **interna** — entre banco e caixa da MESMA empresa. É trânsito: o
  Odoo cria duas pernas emparelhadas e as reconcilia;

* **grupo** — entre estabelecimentos que compartilham a raiz do CNPJ.
  Mesmo patrimônio mudando de conta. Duas pernas independentes, uma em
  cada empresa, que se anulam na consolidação.

**Não há terceira operação.** Dinheiro entre pessoas jurídicas de
raízes diferentes é MÚTUO: constitui direito e obrigação no balanço,
exige contrato e tem IOF. Oferecê-lo aqui faria alguém constituir um
empréstimo sem contrato achando que movia dinheiro entre gavetas.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolTransferencia(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    @gz_mcp_tool("transferencia_simular")
    def _gz_transferencia_simular(self, params):
        """Mostra o que aconteceria, sem gravar.

        Saldo dos dois lados antes e depois, e o alerta quando a origem
        fica negativa. Ler antes de mover é barato; estornar
        transferência postada exige lançamento de correção.
        """
        empresa = self._gz_company()
        valor = float(params.get("valor") or 0)
        if valor <= 0:
            raise UserError(_("Informe um valor maior que zero."))

        Wizard = self.env["gz.transferencia"]
        modo = params.get("modo") or "interna"

        vals = {
            "modo": modo,
            "valor": valor,
            "company_id": empresa.id,
            "journal_origem_id": int(params["journal_origem_id"]),
        }
        if params.get("data"):
            vals["data"] = params["data"]
        if params.get("observacao"):
            vals["observacao"] = params["observacao"]
        if modo == "grupo":
            if not params.get("empresa_destino_id"):
                raise UserError(_(
                    "No modo grupo, informe empresa_destino_id."))
            vals["empresa_destino_id"] = int(params["empresa_destino_id"])
        else:
            if not params.get("journal_destino_id"):
                raise UserError(_(
                    "No modo interno, informe journal_destino_id."))
            vals["journal_destino_id"] = int(params["journal_destino_id"])

        wizard = Wizard.new(vals)
        # A validação roda no ensaio: melhor saber que a raiz do CNPJ
        # não bate ANTES de o operador confirmar.
        wizard._check_transferencia()

        resultado = {
            "sucesso": True,
            "simulacao": True,
            "modo": modo,
            "valor": valor,
            "origem": wizard.journal_origem_id.display_name,
            "saldo_origem_antes": float(wizard.saldo_origem or 0),
            "saldo_origem_depois": float(wizard.saldo_origem_depois or 0),
            "empresa_origem": empresa.name,
        }
        if modo == "grupo":
            resultado["empresa_destino"] = (
                wizard.empresa_destino_id.name)
            resultado["conta_de_transito"] = "1.01.01.12.00 " + _(
                "Transferência de liquidez")
            resultado["observacao_contabil"] = _(
                "As duas pernas se anulam na consolidação. O fechamento "
                "verifica se a conta zerou.")
        else:
            resultado["destino"] = wizard.journal_destino_id.display_name
            resultado["saldo_destino_antes"] = float(
                wizard.saldo_destino or 0)

        if wizard.alerta:
            resultado["alerta"] = wizard.alerta
            resultado["gravidade"] = wizard.gravidade_alerta
        resultado["mensagem"] = _(
            "ENSAIO — nada foi gravado. Repita com transferencia_executar "
            "para efetivar.")
        return resultado

    # ------------------------------------------------------------------
    @gz_mcp_tool("transferencia_executar")
    def _gz_transferencia_executar(self, params):
        """Registra a transferência. Os lançamentos nascem POSTADOS.

        Modo interna: o saldo muda no momento da chamada. Modo grupo
        (T15/D-9): as pernas ficam na conta de transferências internas de
        cada empresa e o banco só muda quando a linha do extrato é
        conciliada. Rascunho deixaria a conferência para depois.
        """
        empresa = self._gz_company()
        valor = float(params.get("valor") or 0)
        if valor <= 0:
            raise UserError(_("Informe um valor maior que zero."))

        modo = params.get("modo") or "interna"
        vals = {
            "modo": modo,
            "valor": valor,
            "company_id": empresa.id,
            "journal_origem_id": int(params["journal_origem_id"]),
        }
        if params.get("data"):
            vals["data"] = params["data"]
        if params.get("observacao"):
            vals["observacao"] = params["observacao"]
        if modo == "grupo":
            vals["empresa_destino_id"] = int(
                params.get("empresa_destino_id") or 0)
        else:
            vals["journal_destino_id"] = int(
                params.get("journal_destino_id") or 0)

        wizard = self.env["gz.transferencia"].create(vals)
        acao = wizard.action_transferir()

        # Devolve os IDs para quem chamou poder conferir na tela.
        ids = []
        dominio = (acao or {}).get("domain") or []
        for termo in dominio:
            if isinstance(termo, (list, tuple)) and termo[0] == "id":
                ids = list(termo[2] or [])

        resultado = {
            "sucesso": True,
            "modo": modo,
            "valor": valor,
            "empresa_origem": empresa.name,
            "origem": wizard.journal_origem_id.display_name,
            "registros": ids,
            "modelo": (acao or {}).get("res_model"),
        }
        if modo == "grupo":
            resultado["empresa_destino"] = wizard.empresa_destino_id.name
            # T15/D-9: as pernas de grupo não lançam mais no banco — cada
            # empresa fica com um item aberto na sua conta de transferências
            # internas, e o banco só muda quando a linha do extrato o concilia.
            resultado["mensagem"] = _(
                "Transferência registrada e POSTADA. As pernas foram "
                "registradas na conta de transferências internas de "
                "%(de)s e de %(para)s (e se anulam na conta de trânsito); "
                "o saldo dos bancos só muda quando as linhas do extrato "
                "forem conciliadas com elas."
            ) % {"de": empresa.name,
                 "para": wizard.empresa_destino_id.name}
        else:
            resultado["destino"] = wizard.journal_destino_id.display_name
            resultado["mensagem"] = _(
                "Transferência registrada e postada, com as duas pernas "
                "reconciliadas na conta de trânsito.")
        return resultado

    # ------------------------------------------------------------------
    @gz_mcp_tool("transferencia_conferir")
    def _gz_transferencia_conferir(self, params):
        """A conta de trânsito entre estabelecimentos está zerada?

        Saldo diferente de zero significa que uma das pernas não foi
        lançada — dinheiro que saiu de uma empresa e não entrou em
        nenhuma, ou o contrário.

        Consolidada por natureza: olhar uma empresa só mostraria um
        saldo aberto que é normal, porque a contrapartida está na outra.
        """
        # Sem filtro de empresa e sem `with_company`: a conferência é
        # CONSOLIDADA, e o código por empresa não importa aqui — o que
        # importa é a conta, que é a mesma nas cinco.
        Conta = self.env["account.account"].sudo()
        conta = Conta.search(
            [("name", "=", "Transferência de liquidez")], limit=1)
        if not conta:
            raise UserError(_(
                "A conta 1.01.01.12.00 (Transferência de liquidez) não "
                "existe nesta base."))

        Item = self.env["account.move.line"].sudo()
        dominio = [("account_id", "=", conta.id),
                   ("parent_state", "=", "posted")]
        if params.get("desde"):
            dominio.append(("date", ">=", params["desde"]))
        if params.get("ate"):
            dominio.append(("date", "<=", params["ate"]))

        itens = Item.search(dominio)
        saldo = sum(itens.mapped("balance"))

        por_empresa = {}
        for item in itens:
            nome = item.company_id.name
            por_empresa[nome] = por_empresa.get(nome, 0.0) + item.balance

        descasado = abs(saldo) > 0.01
        return {
            "sucesso": True,
            "saldo_consolidado": round(saldo, 2),
            "casado": not descasado,
            "lancamentos": len(itens),
            "por_empresa": {k: round(v, 2) for k, v in por_empresa.items()},
            "mensagem": _(
                "As transferências estão casadas: a conta de trânsito "
                "zerou.") if not descasado else _(
                "DESCASADO em %s. Uma das pernas não foi lançada — "
                "confira as empresas com saldo diferente de zero."
            ) % round(saldo, 2),
        }
