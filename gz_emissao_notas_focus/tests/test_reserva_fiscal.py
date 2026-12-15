# -*- coding: utf-8 -*-
"""FIX-1 (pacote 0811p, P0): a ref e a DPS reservadas sobrevivem ao rollback da emissão.

Trazido do 20 (`gz_emissao_notas` BUG-FIN-01/07, `tests/test_l5_reserva.py`), adaptado ao 19.

`gz_emitir_nota` trava a fatura (`_gz_travar_fiscal`, `FOR UPDATE`) e só depois reservava a ref e
a DPS, copiando-as para a linha da fatura por um cursor separado. O UPDATE desse cursor esperava a
própria trava, desistia em 3 s e "a emissão seguia". No timeout da Focus o rollback apagava as
duas, e a nova tentativa mandava OUTRA ref e OUTRA DPS: a Focus aceitava como documento novo —
duas NFS-e para um atendimento.

Na emissão rápida (sem trava), com a fatura já gravada (a rotina de pendentes), o commit do cursor
separado na linha da fatura fazia a transação principal, de foto mais antiga, cair em
`SerializationFailure` ao gravar a fatura depois (teste no `gz_emissao_rapida`,
`test_reserva_fiscal_rapida.py`).

Falhavam no código de 6baf1a3: (1) as duas tentativas mandavam refs e DPS diferentes, e cada uma
levava > 6 s; (2) a 2ª tentativa que a Focus já conhecia virava "colisão"; (3) a falha da
reserva era engolida e a Focus era chamada mesmo assim.

A fatura precisa estar GRAVADA (commit) para o cursor separado enxergá-la, como na produção: estes
testes usam cursores próprios e apagam o que criaram no fim.
"""
import time
from contextlib import contextmanager
from unittest.mock import patch

import psycopg2

from odoo import SUPERUSER_ID, api
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

LOGGER_MOVE = "odoo.addons.gz_emissao_notas_focus.models.account_move"


class _FocusFalsa:
    """A Focus RECEBE o pedido; com `timeout`, a resposta se perde."""

    def __init__(self, timeout=True):
        self.timeout = timeout
        self.enviados = []

    def emit_nfse(self, ref, payload):
        self.enviados.append((ref, payload["dps"]))
        if self.timeout:
            raise UserError("Erro de comunicação com Focus NFe: Read timed out (a Focus recebeu)")
        return {"status": "processando_autorizacao"}

    def consult_nfse(self, ref):
        return {"status": "processando_autorizacao"}


class ReservaFiscalMixin:
    """Fatura gravada + transações de verdade. Sem herdar de TestCase: a emissão rápida importa
    este mixin sem que o carregador de testes rode estas classes duas vezes."""

    def _gravar_fatura(self):
        """Fatura lançada e GRAVADA, e a foto das sequências para desfazer no fim."""
        with self.registry.cursor() as cr:
            cr.execute("SELECT id, number_next FROM ir_sequence")
            seqs = dict(cr.fetchall())
            env = api.Environment(cr, SUPERUSER_ID, {})
            parceiro = env["res.partner"].create({"name": "Tomador reserva fiscal"})
            move = env["account.move"].create({"move_type": "out_invoice",
                                               "partner_id": parceiro.id})
            env.flush_all()
            cr.execute("UPDATE account_move SET state = 'posted' WHERE id = %s", (move.id,))
            ids = (move.id, parceiro.id)
        self.addCleanup(self._apagar, ids, seqs)
        return ids[0]

    def _apagar(self, ids, seqs):
        move_id, parceiro_id = ids
        with self.registry.cursor() as cr:
            cr.execute("SELECT to_regclass('gz_fiscal_reserva')")
            if cr.fetchone()[0]:
                cr.execute("DELETE FROM gz_fiscal_reserva WHERE move_id = %s", (move_id,))
            cr.execute("DELETE FROM ir_attachment WHERE res_model = 'account.move' AND res_id = %s",
                       (move_id,))
            cr.execute("DELETE FROM mail_message WHERE model = 'account.move' AND res_id = %s",
                       (move_id,))
            cr.execute("DELETE FROM account_move_line WHERE move_id = %s", (move_id,))
            cr.execute("DELETE FROM account_move WHERE id = %s", (move_id,))
            cr.execute("DELETE FROM res_partner WHERE id = %s", (parceiro_id,))
            cr.execute("SELECT id FROM ir_sequence")
            for (seq_id,) in cr.fetchall():
                if seq_id not in seqs:
                    cr.execute("DELETE FROM ir_sequence WHERE id = %s", (seq_id,))
            for seq_id, numero in seqs.items():
                cr.execute("UPDATE ir_sequence SET number_next = %s WHERE id = %s "
                           "AND number_next != %s", (numero, seq_id, numero))

    @contextmanager
    def _fronteira(self, focus):
        """Só a fronteira com a Focus é simulada; ref e DPS saem do código real."""
        Move = type(self.env["account.move"])
        Empresa = type(self.env["res.company"])

        def payload(move):
            return {"dps": move._get_dps_identificacao()}
        with patch.object(Move, "_prepare_nfse_payload", payload), \
                patch.object(Move, "_anexar_payload_enviado", lambda s, r, p: None), \
                patch.object(Move, "action_fiscal_consult", lambda s: None), \
                patch.object(Empresa, "_get_fiscal_api_client", lambda s: focus):
            yield

    def _tentativa(self, chamar):
        """Uma transação de verdade: chama, e no erro faz rollback (como o RPC e a rotina)."""
        cr = self.registry.cursor()
        inicio = time.monotonic()
        try:
            env = api.Environment(cr, SUPERUSER_ID, {})
            try:
                chamar(env)
                env.flush_all()
                cr.commit()
                erro = None
            except (UserError, psycopg2.Error) as e:
                cr.rollback()
                erro = e
        finally:
            cr.close()
        return erro, time.monotonic() - inicio



@tagged("post_install", "-at_install", "gz_reserva_fiscal")
class TestReservaFiscalSobreviveAoRollback(ReservaFiscalMixin, TransactionCase):

    def test_retentativa_apos_timeout_reusa_a_ref_e_a_dps(self):
        move_id = self._gravar_fatura()
        focus = _FocusFalsa(timeout=True)
        with self._fronteira(focus), mute_logger(LOGGER_MOVE):
            tempos = []
            for _n in (1, 2):
                erro, tempo = self._tentativa(
                    lambda env: env["account.move"].browse(move_id).gz_emitir_nota())
                self.assertIsInstance(erro, UserError)
                tempos.append(tempo)
        self.assertEqual(len(focus.enviados), 2)
        (ref1, dps1), (ref2, dps2) = focus.enviados
        self.assertEqual(ref1, ref2, "a 2ª tentativa mandou OUTRA ref: duas NFS-e para um serviço")
        self.assertEqual(dps1, dps2, "a 2ª tentativa mandou OUTRA DPS")
        # Sem esperar a própria trava (antes: 2 × 3 s por tentativa).
        self.assertLess(max(tempos), 2.5, tempos)

    def test_retentativa_que_a_focus_conhece_adota_e_fica_pendente(self):
        """2ª tentativa: a Focus responde "ref já utilizada" — é DESTA fatura (veio da reserva),
        então adota em vez de tratar como colisão de outra fatura."""
        move_id = self._gravar_fatura()
        focus = _FocusFalsa(timeout=True)
        with self._fronteira(focus), mute_logger(LOGGER_MOVE):
            self._tentativa(lambda env: env["account.move"].browse(move_id).gz_emitir_nota())
            focus.timeout = False
            focus.emit_nfse = lambda ref, payload: {"status": "ref_ja_utilizada"}
            erro, _tempo = self._tentativa(
                lambda env: env["account.move"].browse(move_id).gz_emitir_nota())
        self.assertIsNone(erro, "a retentativa desta fatura foi tratada como colisão: %r" % (erro,))
        with self.registry.cursor() as cr:
            cr.execute("SELECT l10n_br_fiscal_state FROM account_move WHERE id = %s", (move_id,))
            self.assertEqual(cr.fetchone()[0], "pending")

    def test_sem_reserva_gravada_a_focus_nao_e_chamada(self):
        """Decisão do dono (no 20, 31/10): se a ref não pôde ser reservada, recusa ANTES do envio."""
        move_id = self._gravar_fatura()
        focus = _FocusFalsa(timeout=False)
        Move = type(self.env["account.move"])
        original = Move._gz_lock_curto

        def falha(cr):
            original(cr)
            cr.execute("SELECT 1 FROM gz_fiscal_reserva_inexistente")   # erro de banco no cursor separado
        with self._fronteira(focus), patch.object(Move, "_gz_lock_curto", staticmethod(falha)), \
                mute_logger("odoo.sql_db", LOGGER_MOVE):
            erro, _tempo = self._tentativa(
                lambda env: env["account.move"].browse(move_id).gz_emitir_nota())
        self.assertIsInstance(erro, UserError)
        self.assertIn("Tente de novo em instantes", str(erro))
        self.assertEqual(focus.enviados, [], "a Focus foi chamada sem a reserva gravada")
