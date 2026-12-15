# -*- coding: utf-8 -*-
"""Transferência interna: devolve ao ``account.payment`` o que o Odoo 19
tirou.

O que aconteceu no Odoo 19
--------------------------
O campo ``is_internal_transfer`` foi removido de ``account.payment``. O
que sobrou foi ``paired_internal_transfer_payment_id`` — o vínculo entre
as duas pernas — e a ação ``account.action_account_payments_transfer``,
que continua existindo e aponta para um campo que não existe mais.

Ou seja: a funcionalidade foi desmontada pela metade. Este arquivo remonta
a parte que falta.

Por que não bastava criar dois pagamentos
-----------------------------------------
Foi o que a primeira versão deste módulo fazia, e estava errada em dois
pontos que só apareceriam depois:

**Não reconciliava as duas pernas.** A conta de transferência ficaria com
saldo aberto crescendo a cada operação — e ninguém olha para ela até
alguém perguntar por que o balanço tem uma conta com R$ 300 mil parados.

**Não definia o método de pagamento.** O ``action_post`` pode recusar por
isso, e a mensagem do Odoo não diz o que fazer.

A técnica veio do estudo do ``zxs_internal_payment_transfer``, que resolve
os dois. O crédito é deles; aqui está adaptado ao português e ligado ao
wizard de facilitação.

A conta de transferência
------------------------
``company.transfer_account_id`` — nativa, configurável em Configurações.
É a conta de trânsito, e o fato de as duas pernas serem reconciliadas
nela é o que a mantém zerada: o dinheiro passa, não fica.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class AccountPayment(models.Model):
    _inherit = "account.payment"

    is_internal_transfer = fields.Boolean(
        string="Transferência interna", tracking=True,
        help="Movimento entre contas da própria empresa. Gera dois "
             "pagamentos vinculados, um em cada conta.")
    destination_journal_id = fields.Many2one(
        "account.journal", string="Conta de destino",
        domain="[('type', 'in', ('bank', 'cash')), "
               "('company_id', '=', company_id), ('id', '!=', journal_id)]",
        check_company=True, tracking=True,
        help="Para onde o dinheiro vai. Só contas de banco e caixa da "
             "mesma empresa.")

    # ------------------------------------------------------------------
    # Preenchimento
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, fields_list):
        valores = super().default_get(fields_list)
        if self.env.context.get("default_is_internal_transfer"):
            empresa = self.env.company
            valores.update({
                "is_internal_transfer": True,
                # O parceiro é a própria empresa: não há terceiro numa
                # transferência interna, e deixar em branco faria o Odoo
                # exigir um na hora de postar.
                "partner_id": empresa.partner_id.id,
                "partner_type": "customer",
                "payment_type": valores.get("payment_type") or "outbound",
            })
        return valores

    @api.onchange("is_internal_transfer", "destination_journal_id")
    def _onchange_transferencia_interna(self):
        for pagamento in self:
            if pagamento.is_internal_transfer:
                pagamento.partner_id = pagamento.company_id.partner_id
                if not pagamento.paired_internal_transfer_payment_id:
                    pagamento.payment_type = "outbound"
                pagamento._gz_metodo_padrao()
            elif pagamento.partner_id == pagamento.company_id.partner_id:
                # Desmarcar a transferência limpa o parceiro: manter a
                # própria empresa como parceiro num pagamento normal
                # produziria um recebimento de si mesmo.
                pagamento.partner_id = False

    @api.onchange("journal_id", "payment_type")
    def _onchange_metodo_do_diario(self):
        for pagamento in self:
            if pagamento.journal_id:
                pagamento._gz_metodo_padrao()

    def _gz_metodo_padrao(self):
        """Escolhe um método de pagamento válido para o diário.

        Sem isso o ``action_post`` recusa, e a mensagem do Odoo fala de
        método de pagamento sem dizer qual diário está faltando.
        """
        for pagamento in self:
            disponiveis = pagamento.journal_id._get_available_payment_method_lines(
                pagamento.payment_type)
            if pagamento.payment_method_line_id in disponiveis:
                continue
            pagamento.payment_method_line_id = disponiveis[:1]

    def _gz_metodo_para(self, journal, payment_type):
        """Método de pagamento do diário, preferindo o manual.

        O manual é o que serve para transferência: não há boleto nem
        cartão envolvido, é movimento entre contas próprias.
        """
        metodos = journal._get_available_payment_method_lines(payment_type)
        if not metodos:
            raise UserError(_(
                "A conta %(diario)s não tem método de pagamento "
                "configurado para %(tipo)s.\n\n"
                "Configure em Contabilidade → Configuração → Diários, na "
                "aba de Pagamentos."
            ) % {
                "diario": journal.display_name,
                "tipo": _("saída") if payment_type == "outbound"
                else _("entrada"),
            })
        manual = metodos.filtered(lambda m: m.code == "manual")[:1]
        return manual or metodos[0]

    # ------------------------------------------------------------------
    # Contabilidade
    # ------------------------------------------------------------------
    @api.depends("journal_id", "partner_id", "partner_type",
                 "is_internal_transfer", "destination_journal_id",
                 "company_id")
    def _compute_destination_account_id(self):
        """Transferência vai para a conta de trânsito, não para o parceiro.

        É o que permite reconciliar as duas pernas depois — as duas caem
        na mesma conta, com sinais opostos.
        """
        transferencias = self.filtered("is_internal_transfer")
        for pagamento in transferencias:
            pagamento.destination_account_id = (
                pagamento.company_id.transfer_account_id)
        outros = self - transferencias
        if outros:
            super(AccountPayment, outros)._compute_destination_account_id()

    @api.depends("partner_id", "company_id", "payment_type",
                 "destination_journal_id", "is_internal_transfer")
    def _compute_available_partner_bank_ids(self):
        super()._compute_available_partner_bank_ids()
        for pagamento in self.filtered(
                lambda p: p.is_internal_transfer and p.destination_journal_id):
            pagamento.available_partner_bank_ids = (
                pagamento.destination_journal_id.bank_account_id)

    def _get_aml_default_display_name_list(self):
        """Nomeia a linha contábil pelo que ela é.

        "Transferência para Banco Itaú" diz mais que o rótulo genérico do
        Odoo — e quem lê o extrato contábil meses depois precisa disso.
        """
        self.ensure_one()
        if not self.is_internal_transfer:
            return super()._get_aml_default_display_name_list()
        rotulo = (_("Transferência para %s") % self.journal_id.display_name
                  if self.payment_type == "inbound"
                  else _("Transferência de %s") % self.journal_id.display_name)
        if self.memo:
            return [("label", rotulo), ("sep", ": "), ("memo", self.memo)]
        return [("label", rotulo)]

    @api.model
    def _get_trigger_fields_to_synchronize(self):
        return super()._get_trigger_fields_to_synchronize() + (
            "is_internal_transfer", "destination_journal_id")

    # ------------------------------------------------------------------
    # Validação
    # ------------------------------------------------------------------
    @api.constrains("is_internal_transfer", "destination_journal_id",
                    "journal_id", "company_id")
    def _check_transferencia(self):
        for pagamento in self.filtered("is_internal_transfer"):
            if not pagamento.destination_journal_id:
                raise ValidationError(_(
                    "Informe a conta de destino da transferência."))
            if pagamento.destination_journal_id == pagamento.journal_id:
                raise ValidationError(_(
                    "A conta de origem e a de destino são a mesma "
                    "(%s).\n\nUma transferência precisa de dois lugares "
                    "diferentes."
                ) % pagamento.journal_id.display_name)
            if not pagamento.company_id.transfer_account_id:
                raise ValidationError(_(
                    "A empresa %s não tem conta de transferência interna "
                    "configurada.\n\n"
                    "Defina em Contabilidade → Configuração → Definições, "
                    "seção Contas Padrão. É a conta por onde o dinheiro "
                    "passa entre as duas pontas — e que fica zerada depois, "
                    "porque as duas pernas se conciliam nela."
                ) % pagamento.company_id.name)

    # ------------------------------------------------------------------
    # Postagem
    # ------------------------------------------------------------------
    def action_post(self):
        for pagamento in self.filtered(lambda p: not p.payment_method_line_id):
            pagamento.payment_method_line_id = pagamento._gz_metodo_para(
                pagamento.journal_id, pagamento.payment_type)

        transferencias = self.filtered(
            lambda p: p.is_internal_transfer
            and p.destination_journal_id
            and not p.paired_internal_transfer_payment_id)

        for pagamento in transferencias:
            if pagamento.amount <= 0:
                raise UserError(_(
                    "O valor da transferência precisa ser maior que zero."))
            if pagamento.payment_type != "outbound":
                # Só a perna de SAÍDA é confirmada por gente. A de entrada
                # nasce daqui — permitir confirmar a entrada criaria uma
                # saída, e o operador teria duas transferências no lugar
                # de uma.
                raise UserError(_(
                    "Confirme a transferência pela conta de ORIGEM.\n\n"
                    "A entrada em %s é criada automaticamente."
                ) % pagamento.destination_journal_id.display_name)

        resultado = super().action_post()
        transferencias._gz_criar_perna_oposta()
        # C25: confirmar de novo uma perna que voltou a rascunho confirma
        # a outra e reconcilia as duas no trânsito.
        if not self.env.context.get("gz_transferencia_propagando"):
            reabertas = (self - transferencias).filtered(
                "is_internal_transfer").mapped(
                    "paired_internal_transfer_payment_id").filtered(
                        lambda p: p.state == "draft") - self
            if reabertas:
                reabertas.with_context(
                    gz_transferencia_propagando=True).action_post()
                for pagamento in reabertas:
                    conta = pagamento.company_id.transfer_account_id
                    linhas = (pagamento.move_id.line_ids
                              + pagamento.paired_internal_transfer_payment_id
                              .move_id.line_ids).filtered(
                        lambda l: l.account_id == conta and not l.reconciled)
                    if len(linhas) >= 2:
                        linhas.reconcile()
        return resultado

    def _gz_criar_perna_oposta(self):
        """Cria e concilia a segunda perna.

        A conciliação é o ponto. Sem ela a conta de transferência acumula
        saldo a cada operação, e ninguém olha para ela até alguém
        perguntar por que o balanço tem uma conta com dinheiro parado que
        não existe.
        """
        for pagamento in self:
            conta_transito = pagamento.company_id.transfer_account_id
            if not conta_transito:
                raise UserError(_(
                    "A empresa %s não tem conta de transferência interna "
                    "configurada."
                ) % pagamento.company_id.name)

            oposto = self.create(pagamento._gz_vals_perna_oposta())
            oposto.action_post()
            pagamento.paired_internal_transfer_payment_id = oposto

            pagamento.message_post(body=_(
                "Entrada correspondente criada: %s"
            ) % oposto._get_html_link())
            oposto.message_post(body=_(
                "Criado a partir da saída: %s"
            ) % pagamento._get_html_link())

            if pagamento.move_id and oposto.move_id:
                linhas = (
                    pagamento.move_id.line_ids + oposto.move_id.line_ids
                ).filtered(
                    lambda l: l.account_id == conta_transito
                    and not l.reconciled)
                if len(linhas) >= 2:
                    linhas.reconcile()
                else:
                    _logger.warning(
                        "GZ transferência: não foi possível conciliar as "
                        "pernas de %s na conta %s — a conta pode ficar com "
                        "saldo aberto.",
                        pagamento.name, conta_transito.display_name)

    def _gz_vals_perna_oposta(self):
        self.ensure_one()
        tipo = "inbound" if self.payment_type == "outbound" else "outbound"
        journal = self.destination_journal_id
        return {
            "is_internal_transfer": True,
            "payment_type": tipo,
            "partner_type": self.partner_type,
            "partner_id": self.partner_id.id,
            "amount": self.amount,
            "date": self.date,
            "memo": self.memo,
            "journal_id": journal.id,
            "destination_journal_id": self.journal_id.id,
            "payment_method_line_id": self._gz_metodo_para(journal, tipo).id,
            "currency_id": self.currency_id.id,
            "paired_internal_transfer_payment_id": self.id,
        }

    # ------------------------------------------------------------------
    # Desfazer: as duas pernas juntas (C25, 09/10/2026)
    # ------------------------------------------------------------------
    # Cancelar ou voltar a rascunho uma perna deixava a outra paga: a
    # conta de trânsito ficava com saldo e o dinheiro aparecia "entrando"
    # sem ter saído. Agora a operação vale para o par — com guarda contra
    # recursão — e é recusada se alguma perna já foi casada com o extrato.
    def _gz_pernas_da_transferencia(self):
        if self.env.context.get("gz_transferencia_propagando"):
            return self
        return self | self.filtered("is_internal_transfer").mapped(
            "paired_internal_transfer_payment_id")

    @staticmethod
    def _gz_casada_com_extrato(pagamento):
        """A linha de liquidez (pendente) do pagamento já casou com uma
        linha de extrato? Pagamento lançado direto no banco não tem esse
        vínculo."""
        liquidez, _contra, _ajuste = pagamento._seek_for_lines()
        return any(
            (l.matched_debit_ids | l.matched_credit_ids).filtered(
                lambda p: (p.debit_move_id | p.credit_move_id).move_id
                .statement_line_id)
            for l in liquidez)

    def _gz_recusar_casadas(self, pernas, acao):
        casadas = pernas.filtered(
            lambda p: p.is_internal_transfer and self._gz_casada_com_extrato(p))
        if casadas:
            raise UserError(_(
                "Não é possível %(acao)s a transferência: %(p)s já está "
                "conciliado com o extrato. Desfaça a conciliação primeiro — "
                "senão uma ponta fica paga e a outra não.") % {
                    "acao": acao, "p": ", ".join(casadas.mapped("name"))})

    def action_draft(self):
        pernas = self._gz_pernas_da_transferencia()
        self._gz_recusar_casadas(pernas, _("voltar a rascunho"))
        alvo = pernas.filtered(lambda p: p.state != "draft") | self
        return super(AccountPayment, alvo.with_context(
            gz_transferencia_propagando=True)).action_draft()

    def action_cancel(self):
        pernas = self._gz_pernas_da_transferencia()
        self._gz_recusar_casadas(pernas, _("cancelar"))
        alvo = pernas.filtered(lambda p: p.state != "canceled") | self
        return super(AccountPayment, alvo.with_context(
            gz_transferencia_propagando=True)).action_cancel()

    def action_gz_ver_perna_oposta(self):
        self.ensure_one()
        if not self.paired_internal_transfer_payment_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": _("Outra ponta da transferência"),
            "res_model": "account.payment",
            "view_mode": "form",
            "res_id": self.paired_internal_transfer_payment_id.id,
        }
