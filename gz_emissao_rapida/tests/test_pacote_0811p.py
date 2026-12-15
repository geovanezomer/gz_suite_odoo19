# -*- coding: utf-8 -*-
"""Pacote 0811p (A1, correções que a suíte do 20 já fez), na emissão rápida.

FIX-1: a rotina de pendentes emite com a fatura já GRAVADA. O cursor separado gravava a ref na
linha da fatura e fazia commit; a transação principal, de foto mais antiga, caía em
`SerializationFailure` ao gravar a mesma fatura depois (no 20: BUG-FIN-07).

FIX-4: cancelar atendimento com a NFS-e "em emissão" desfazia o pagamento PRIMEIRO e só depois
esbarrava na trava da fatura (`button_draft` recusa `pending`); a rota pública captura o
`UserError` e a transação comitava a metade: pagamento cancelado, fatura em aberto, atendimento
ativo (no 20: BUG-01).

FIX-5: a soma das formas era conferida em `_registrar_pagamento`, DEPOIS de a fatura ser lançada;
a recusa deixava a fatura lançada órfã e o novo envio (chave nova) criava outra (no 20: BUG-02).
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_emissao_notas_focus.tests.test_reserva_fiscal import (
    LOGGER_MOVE, ReservaFiscalMixin, _FocusFalsa)

from .common import GzEmissaoCommon

LOGGER_REGISTRO = "odoo.addons.gz_emissao_rapida.models.gz_emissao_registro"
LOGGER_CANCELAMENTO = "odoo.addons.gz_emissao_rapida.models.gz_emissao_cancelamento"


@tagged("post_install", "-at_install", "gz_emissao_0811p")
class TestReservaFiscalNaRotina(ReservaFiscalMixin, TransactionCase):

    def test_emissao_rapida_com_fatura_gravada_nao_cai_em_serializacao(self):
        move_id = self._gravar_fatura()
        focus = _FocusFalsa(timeout=False)

        def emitir(env):
            move = env["account.move"].browse(move_id)
            move.state          # a foto da transação é tirada aqui, como na rotina (busca antes)
            env["gz.emissao.registro"].new({})._emitir_nota(move)
        with self._fronteira(focus), mute_logger("odoo.sql_db", LOGGER_MOVE):
            erro, _tempo = self._tentativa(emitir)
        self.assertIsNone(erro, "a emissão rápida caiu com erro de banco: %r" % (erro,))
        with self.registry.cursor() as cr:
            cr.execute("SELECT l10n_br_fiscal_state, l10n_br_fiscal_ref FROM account_move "
                       "WHERE id = %s", (move_id,))
            estado, ref = cr.fetchone()
        self.assertEqual(estado, "pending")
        self.assertEqual(ref, focus.enviados[0][0])


@tagged("post_install", "-at_install", "gz_emissao_0811p")
class TestCancelarComNotaEmEmissao(GzEmissaoCommon):
    """FIX-4: a recusa vem ANTES de mexer, e o que começou a ser desfeito volta inteiro."""

    def _atendimento_com_nota_em_emissao(self):
        registro = self._atendimento()
        registro.move_id.sudo().l10n_br_fiscal_state = "pending"
        return registro

    def test_nfse_em_emissao_recusa_sem_desfazer_o_pagamento(self):
        registro = self._atendimento_com_nota_em_emissao()
        pagamento = registro.pagamento_ids.payment_id
        estado_antes = pagamento.state
        with mute_logger(LOGGER_CANCELAMENTO), \
                self.assertRaisesRegex(UserError, "ainda está em emissão"):
            registro.gz_cancelar("Paciente desistiu antes do atendimento")
        self.assertEqual(pagamento.state, estado_antes,
                         "o pagamento foi desfeito com a NFS-e em emissão")
        self.assertEqual(registro.move_id.state, "posted")
        self.assertFalse(registro.cancelado)

    def test_backoffice_tambem_recusa_com_nfse_em_emissao(self):
        """`ignorar_prazo` atravessa só a trava do dia, não a da nota em emissão."""
        registro = self._atendimento_com_nota_em_emissao()
        pagamento = registro.pagamento_ids.payment_id
        estado_antes = pagamento.state
        with mute_logger(LOGGER_CANCELAMENTO), \
                self.assertRaisesRegex(UserError, "ainda está em emissão"):
            registro.gz_cancelar("Cancelado pelo financeiro no backoffice",
                                 ignorar_prazo=True)
        self.assertEqual(pagamento.state, estado_antes)

    def test_tela_nao_oferece_cancelar_com_nfse_em_emissao(self):
        registro = self._atendimento_com_nota_em_emissao()
        pode, motivo = registro.gz_pode_cancelar()
        self.assertFalse(pode)
        self.assertIn("em emissão", motivo)

    def test_recusa_no_meio_volta_o_pagamento(self):
        """Qualquer recusa depois do primeiro pagamento desfeito volta TUDO (savepoint)."""
        registro = self._atendimento()
        pagamento = registro.pagamento_ids.payment_id
        estado_antes = pagamento.state
        Move = type(self.env["account.move"])

        def recusa(_self):
            raise UserError("recusa simulada da fatura")
        with patch.object(Move, "button_cancel", recusa), mute_logger(LOGGER_CANCELAMENTO), \
                self.assertRaisesRegex(UserError, "recusa simulada"):
            registro.gz_cancelar("Valor digitado errado pelo operador")
        self.assertEqual(pagamento.state, estado_antes,
                         "a recusa da fatura deixou o pagamento cancelado: atendimento pela metade")
        self.assertFalse(registro.cancelado)


@tagged("post_install", "-at_install", "gz_emissao_0811p")
class TestFormasAntesDaFatura(GzEmissaoCommon):
    """FIX-5: forma recusada não deixa fatura lançada; o envio corrigido não cria a segunda."""

    def _faturas_do_paciente(self):
        return self.env["account.move"].search([
            ("partner_id.vat", "=", self.parceiro.vat),
            ("move_type", "=", "out_invoice")])

    def test_soma_que_nao_fecha_nao_cria_fatura(self):
        antes = self._faturas_do_paciente()
        with mute_logger(LOGGER_REGISTRO), self.assertRaisesRegex(UserError, "não fecha"):
            self._atendimento(valor=100.0, formas=[{"forma": "dinheiro", "valor": 60.0}],
                              dados_extra={"chave": "fix5-soma"})
        self.assertEqual(self._faturas_do_paciente() - antes, self.env["account.move"],
                         "a recusa da forma deixou fatura lançada órfã")
        registro = self.env["gz.emissao.registro"]._gz_do_envio(self.link, "fix5-soma")
        self.assertEqual(registro.situacao, "erro")
        self.assertFalse(registro.move_id)

    def test_falha_no_pagamento_desfaz_a_fatura(self):
        antes = self._faturas_do_paciente()
        Registrador = type(self.env["account.payment.register"])

        def falha(_self, *a, **k):
            raise UserError("diário recusou o pagamento (simulado)")
        with patch.object(Registrador, "_create_payments", falha), mute_logger(LOGGER_REGISTRO), \
                self.assertRaisesRegex(UserError, "simulado"):
            self._atendimento(dados_extra={"chave": "fix5-pagto"})
        self.assertEqual(self._faturas_do_paciente() - antes, self.env["account.move"],
                         "a falha no pagamento deixou fatura lançada órfã")
        registro = self.env["gz.emissao.registro"]._gz_do_envio(self.link, "fix5-pagto")
        self.assertEqual(registro.situacao, "erro")

    def test_envio_corrigido_cria_uma_fatura_so(self):
        # assertRaisesRegex, não assertRaises: o assertRaises do Odoo desfaz tudo num savepoint
        # e esconderia a fatura órfã — a rota pública não desfaz (comita a recusa).
        antes = self._faturas_do_paciente()
        with mute_logger(LOGGER_REGISTRO), self.assertRaisesRegex(UserError, "não fecha"):
            self._atendimento(valor=100.0, formas=[{"forma": "dinheiro", "valor": 60.0}],
                              dados_extra={"chave": "fix5-a"})
        registro = self._atendimento(valor=100.0, dados_extra={"chave": "fix5-b"})
        self.assertEqual(self._faturas_do_paciente() - antes, registro.move_id,
                         "o envio corrigido deixou duas faturas para um atendimento")
        self.assertIn(registro.move_id.payment_state, ("paid", "in_payment"))
