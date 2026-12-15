# -*- coding: utf-8 -*-
"""Aplicar uma conta a todas as linhas da fatura, de uma vez.

**O problema.** Uma nota de material elétrico gerou 127 linhas — 123
itens e 4 duplicatas. Todos os itens vão para a MESMA conta: material
de manutenção é material de manutenção, tenha 3 ou 300 itens.

Trocar a conta linha a linha nessa nota é inviável, e o operador acaba
aceitando o que veio — que numa versão anterior era "Outras Despesas
Financeiras", porque a busca da conta transitória casou com o nome
errado.

**Por que um assistente e não uma configuração.** A conta certa depende
da NOTA, não do fornecedor nem do produto: a mesma loja de material
vende o que vira manutenção predial numa nota e imobilizado noutra. Um
padrão fixo erraria metade das vezes; o assistente deixa a decisão onde
ela é tomada, com a nota na frente.

**Não substitui o padrão do Odoo.** A conta do produto e a da categoria
continuam valendo — isto só sobrescreve quando alguém pede.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_gz_conta_todas_linhas(self):
        """Abre o assistente de aplicação em massa."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_(
                "A fatura já está lançada. Mudar conta agora exige "
                "estorno — e o Odoo recusaria a alteração."))
        linhas = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")
        if not linhas:
            raise UserError(_("Esta fatura não tem itens para classificar."))
        # NÃO cria o registro aqui. `account_id` é obrigatório, e criar
        # antes de o operador escolher levanta "Valor obrigatório
        # ausente para o campo Conta contábil" — antes mesmo de a
        # janela abrir.
        #
        # Abrir a ação com `context` e deixar o Odoo criar o transiente
        # ao salvar é o padrão: os defaults preenchem a tela, e a
        # obrigatoriedade só é cobrada quando o operador confirma.
        return {
            "type": "ir.actions.act_window",
            "name": _("Aplicar conta a todos os itens"),
            "res_model": "gz.conta.lote.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_move_id": self.id,
            },
        }


class GzContaLoteWizard(models.TransientModel):
    _name = "gz.conta.lote.wizard"
    _description = "Aplicar conta contábil a todos os itens da fatura"

    move_id = fields.Many2one(
        "account.move", string="Fatura", required=True, ondelete="cascade")
    company_id = fields.Many2one(
        related="move_id.company_id", string="Empresa", readonly=True)
    account_id = fields.Many2one(
        "account.account", string="Conta contábil", required=True,
        # DOMÍNIO DE EMPRESA. Sem ele, numa base com cinco empresas o
        # seletor oferecia conta de qualquer uma delas, e o erro só
        # aparecia ao gravar — depois de o operador ter escolhido.
        #
        # `company_ids` e não `company_id`: no Odoo 19 a conta contábil é
        # compartilhável entre empresas e o campo é Many2many.
        domain="[('company_ids', 'in', company_id)]")
    # COMPUTADO e não default: campo `readonly` não recebe valor do
    # contexto, e o número apareceria zerado. Computar a partir do
    # `move_id` é a fonte certa — e reflete a fatura mesmo se ela
    # mudar enquanto a janela está aberta.
    quantidade_linhas = fields.Integer(
        string="Itens que serão alterados",
        compute="_compute_quantidade_linhas")

    @api.depends("move_id")
    def _compute_quantidade_linhas(self):
        for wizard in self:
            wizard.quantidade_linhas = len(
                wizard.move_id.invoice_line_ids.filtered(
                    lambda l: l.display_type == "product"))

    @api.model
    def default_get(self, fields_list):
        """Sugere a conta que a MAIORIA das linhas já tem.

        Numa nota em que 120 de 123 itens vieram para a mesma conta, a
        intenção provável é uniformizar nas outras três — não recomeçar
        do zero. Sugerir a majoritária poupa o trabalho de procurá-la.
        """
        valores = super().default_get(fields_list)
        # O contexto é a fonte: o registro ainda NÃO existe quando o
        # default roda — a ação abre o formulário vazio e o Odoo só cria
        # o transiente ao salvar.
        move_id = self.env.context.get("default_move_id") or valores.get(
            "move_id")
        if not move_id or "account_id" not in fields_list:
            return valores
        move = self.env["account.move"].browse(move_id).exists()
        if not move:
            return valores
        contagem = {}
        for linha in move.invoice_line_ids:
            if linha.display_type != "product" or not linha.account_id:
                continue
            contagem[linha.account_id.id] = contagem.get(
                linha.account_id.id, 0) + 1
        if contagem:
            valores["account_id"] = max(contagem, key=contagem.get)
        return valores

    def action_aplicar(self):
        """Grava a conta em todas as linhas de PRODUTO.

        `display_type == 'product'` e não `not display_type`: no Odoo
        17+ a linha de produto tem display_type 'product' — truthy. O
        filtro errado descartaria todas as linhas e o botão pareceria
        não fazer nada. Já aconteceu neste portfólio.

        Contrapartida (fornecedor) e impostos ficam de fora por desenho:
        mudá-los quebraria a partida dobrada, e são poucas linhas — o
        operador ajusta à mão quando precisa.
        """
        self.ensure_one()
        move = self.move_id
        if move.state != "draft":
            raise UserError(_(
                "A fatura foi lançada enquanto este assistente estava "
                "aberto. Estorne antes de reclassificar."))

        linhas = move.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")
        if not linhas:
            raise UserError(_("Nenhum item para alterar."))

        linhas.account_id = self.account_id
        move.message_post(body=_(
            "%(n)s item(ns) reclassificados para <b>%(conta)s</b> pelo "
            "assistente de conta em massa."
        ) % {"n": len(linhas), "conta": self.account_id.display_name})
        _logger.info(
            "GZ conta em lote: %s linhas da fatura %s -> %s",
            len(linhas), move.id, self.account_id.code or self.account_id.id)
        return {"type": "ir.actions.act_window_close"}
