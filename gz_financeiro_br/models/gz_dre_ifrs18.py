# -*- coding: utf-8 -*-
"""DRE no padrão IFRS 18 — árvore por PREFIXO de código de conta.

POR QUE ESTE ARQUIVO EXISTE (21/09/2026)
=======================================
O DRE do `base_accounting_kit` tinha a estrutura errada para o padrão
brasileiro e para o IFRS 18: ISS como despesa (é dedução da receita),
custo pendurado dentro de "Receita", sem resultado financeiro, sinais
trocados entre níveis e subtotais impressos ACIMA dos componentes.

O plano de contas estava certo — `3.01.01.01.02.06 (-) ISS` mora no
grupo de deduções. Quem errava era a árvore do relatório.

TRÊS EXTENSÕES DO `account.financial.report`
============================================
1. `gz_prefixos` — o nó escolhe contas pelo INÍCIO DO CÓDIGO, não por
   lista fixa de ids. Conta nova criada no plano entra sozinha no nó
   certo; lista fixa exigiria alguém lembrar de acrescentá-la, e o
   esquecimento some do DRE sem erro nenhum.

2. `gz_residual` — o nó fica com o que casa com seus prefixos e NÃO
   foi classificado em nenhum outro nó da árvore. É o que garante que
   nenhuma conta de resultado desaparece: "Demais despesas
   operacionais" recolhe toda despesa operacional sem grupo próprio, e
   o nó "Contas não classificadas" (prefixo "3") recolhe o que ninguém
   pegou. Zerado, confirma que tudo foi classificado; com valor, é
   alarme visível em vez de omissão silenciosa.

3. `gz_subtotal_abaixo` — imprime os componentes ANTES do subtotal,
   como se lê um DRE. O addon original imprime em pré-ordem (subtotal
   no topo). O recuo de cada linha é calculado pelo parentesco, não
   pela ordem, por isso inverter é seguro.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AccountFinancialReport(models.Model):
    _inherit = "account.financial.report"

    gz_prefixos = fields.Char(
        string="Prefixos de código",
        help="Códigos de conta separados por vírgula. O nó recebe toda "
             "conta cujo código COMEÇA por um deles — ex.: "
             "'3.01.01.01.02' pega todas as deduções da receita. Conta "
             "nova no plano entra sozinha, sem editar o relatório.")
    gz_residual = fields.Boolean(
        string="Residual",
        help="Recebe apenas as contas dos seus prefixos que nenhum "
             "outro nó desta árvore classificou. Garante que nenhuma "
             "conta de resultado some do relatório.")
    gz_subtotal_abaixo = fields.Boolean(
        string="Subtotais abaixo dos componentes",
        help="Marque na RAIZ: imprime componentes antes do subtotal, "
             "como se lê um DRE.")
    gz_categoria_ifrs18 = fields.Selection(
        [("operacional", "Operacional"),
         ("investimento", "Investimento"),
         ("financiamento", "Financiamento"),
         ("tributos", "Tributos sobre o lucro"),
         ("subtotal", "Subtotal"),
         ("controle", "Controle")],
        string="Categoria IFRS 18",
        help="Classificação do IFRS 18 (parágrafos 47 a 68). "
             "Informativa: o cálculo segue a árvore.")

    # ── ordem de impressão ──────────────────────────────────────────
    def _gz_raiz(self):
        no = self
        while no.parent_id:
            no = no.parent_id
        return no

    def _get_children_by_order(self):
        """Pós-ordem quando a raiz pede subtotais abaixo."""
        if len(self) != 1 or not self._gz_raiz().gz_subtotal_abaixo:
            return super()._get_children_by_order()
        res = self.browse()
        filhos = self.search([("parent_id", "=", self.id)],
                             order="sequence ASC")
        for filho in filhos:
            res += filho._get_children_by_order()
        return res + self

    # ── resolução das contas pelos prefixos ─────────────────────────
    def _gz_arvore(self):
        nos = self
        filhos = self.search([("parent_id", "in", self.ids)])
        return nos + (filhos._gz_arvore() if filhos else filhos)

    def _gz_prefixos_lista(self):
        return [p.strip() for p in (self.gz_prefixos or "").split(",")
                if p.strip()]

    def _gz_contas_dos_prefixos(self, prefixos):
        if not prefixos:
            return self.env["account.account"]
        dominio = ["|"] * (len(prefixos) - 1) + [
            ("code", "=like", p + "%") for p in prefixos]
        return self.env["account.account"].sudo().with_context(
            active_test=False).search(dominio)

    def _gz_sincronizar_prefixos(self):
        """Atualiza `account_ids` dos nós com prefixo, na árvore toda.

        Explícitos primeiro; residuais depois, do prefixo mais longo
        para o mais curto — o mais específico escolhe antes, e o
        "pega-tudo" de prefixo "3" fica por último.

        Só grava quando a lista mudou: no dia a dia não escreve nada.
        """
        for raiz in self:
            nos = raiz._gz_raiz()._gz_arvore().filtered("gz_prefixos")
            atribuidas = self.env["account.account"]
            explicitos = nos.filtered(lambda n: not n.gz_residual)
            residuais = nos.filtered("gz_residual").sorted(
                key=lambda n: -max(len(p) for p in n._gz_prefixos_lista()))

            novo = {}
            for no in explicitos:
                contas = self._gz_contas_dos_prefixos(
                    no._gz_prefixos_lista())
                novo[no] = contas
                atribuidas |= contas
            for no in residuais:
                contas = self._gz_contas_dos_prefixos(
                    no._gz_prefixos_lista()) - atribuidas
                novo[no] = contas
                atribuidas |= contas

            for no, contas in novo.items():
                if set(no.account_ids.ids) != set(contas.ids):
                    no.sudo().write({"account_ids": [(6, 0, contas.ids)]})
            # Árvores REFERENCIADAS (nó `account_report`) também: o
            # Balanço Novo traz o resultado da DRE IFRS 18, e uma conta
            # de resultado criada hoje precisa estar lá hoje — não só
            # depois que alguém abrir a DRE (21/09/2026).
            refs = raiz._gz_raiz()._gz_arvore().filtered(
                lambda n: n.type == "account_report" and n.account_report_id
            ).mapped("account_report_id")
            for ref in refs:
                if ref._gz_raiz() != raiz._gz_raiz():
                    ref._gz_sincronizar_prefixos()
        return True

    @api.model
    def gz_sincronizar_todos(self):
        """Chamado na instalação/atualização, pelo XML de dados."""
        raizes = self.search([("parent_id", "=", False),
                              ("gz_subtotal_abaixo", "=", True)])
        raizes._gz_sincronizar_prefixos()
        return True


class FinancialReportWizard(models.TransientModel):
    _inherit = "financial.report"

    def get_account_lines(self, data):
        """Sincroniza os prefixos imediatamente antes de calcular.

        É o que faz uma conta criada hoje aparecer no DRE de hoje, sem
        esperar atualização de módulo.
        """
        rid = data.get("account_report_id")
        if rid:
            rid = rid[0] if isinstance(rid, (list, tuple)) else rid
            self.env["account.financial.report"].browse(
                rid).exists()._gz_sincronizar_prefixos()
        return super().get_account_lines(data)
