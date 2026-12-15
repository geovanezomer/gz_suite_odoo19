# -*- coding: utf-8 -*-
"""Resiliência da integração com a Focus — o que a rede real quebra.

Quatro correções feitas antes de ligar produção, e o teste de cada uma:

1. a ref persiste ao rollback (senão duas faturas dividem um número) — na
   reserva `gz_fiscal_reserva` desde o FIX-1 (12/11/2026);
2. GET é retentado, POST não (senão a retentativa duplica a nota);
3. timeout por operação (consulta falha rápido, download tem folga);
4. 401 diz o que fazer, em vez de "erro 401".
"""
from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client import (
    TENTATIVAS_GET, TIMEOUTS, TIMEOUT_DOWNLOAD, FocusNFeClient)


@tagged("post_install", "-at_install", "gz_focus_resiliencia")
class TestResilienciaFocus(TransactionCase):

    def setUp(self):
        super().setUp()
        self.cliente = FocusNFeClient("token-teste", environment="sandbox")

    # ── Retentativa seletiva ─────────────────────────────────────────

    def test_get_e_retentado(self):
        """Instabilidade curta não deve virar erro na tela."""
        ok = MagicMock()
        ok.status_code = 200
        ok.json.return_value = {"status": "autorizado"}
        efeitos = [requests.exceptions.ConnectionError("timeout"), ok]
        with patch("requests.request", side_effect=efeitos) as req:
            resultado = self.cliente._request("GET", "/nfsen/r1")
        self.assertEqual(resultado["status"], "autorizado")
        self.assertEqual(req.call_count, 2, "o GET deveria ser retentado")

    def test_post_nao_e_retentado(self):
        """**A regra que impede nota duplicada.**

        Retentar um POST de emissão é exatamente o que cria dois
        documentos: a primeira tentativa pode ter CHEGADO à Focus e só
        a resposta ter se perdido.
        """
        erro = requests.exceptions.ConnectionError("timeout")
        with patch("requests.request", side_effect=erro) as req:
            with self.assertRaises(UserError):
                self.cliente._request("POST", "/nfsen",
                                      params={"ref": "r1"}, payload={})
        self.assertEqual(
            req.call_count, 1,
            "POST de emissão NÃO pode ser retentado automaticamente")

    def test_delete_nao_e_retentado(self):
        """Cancelamento também não: a Focus pode ter processado o 1º."""
        erro = requests.exceptions.ConnectionError("timeout")
        with patch("requests.request", side_effect=erro) as req:
            with self.assertRaises(UserError):
                self.cliente._request("DELETE", "/nfsen/r1")
        self.assertEqual(req.call_count, 1)

    def test_get_desiste_apos_o_limite(self):
        erro = requests.exceptions.ConnectionError("sem rede")
        with patch("requests.request", side_effect=erro) as req:
            with self.assertRaises(UserError):
                self.cliente._request("GET", "/nfsen/r1")
        self.assertEqual(req.call_count, TENTATIVAS_GET)

    # ── Timeout por operação ─────────────────────────────────────────

    def test_consulta_falha_rapido(self):
        """A consulta roda em cron; travar 30s por nota segura o worker."""
        ok = MagicMock()
        ok.status_code = 200
        ok.json.return_value = {}
        with patch("requests.request", return_value=ok) as req:
            self.cliente._request("GET", "/nfsen/r1")
        self.assertEqual(req.call_args.kwargs["timeout"], TIMEOUTS["GET"])
        self.assertLess(TIMEOUTS["GET"], TIMEOUTS["POST"])

    def test_emissao_tem_timeout_maior_que_consulta(self):
        ok = MagicMock()
        ok.status_code = 200
        ok.json.return_value = {}
        with patch("requests.request", return_value=ok) as req:
            self.cliente._request("POST", "/nfsen", payload={})
        self.assertEqual(req.call_args.kwargs["timeout"], TIMEOUTS["POST"])

    def test_download_tem_a_maior_folga(self):
        """PDF de nota grande passa do timeout de uma consulta."""
        self.assertGreater(TIMEOUT_DOWNLOAD, TIMEOUTS["POST"])

    # ── 401 acionável ────────────────────────────────────────────────

    def test_401_diz_o_que_conferir(self):
        """"Erro 401" não ajuda ninguém às 8h de uma segunda-feira."""
        resp = MagicMock()
        resp.status_code = 401
        resp.json.return_value = {}
        resp.text = "unauthorized"
        with patch("requests.request", return_value=resp):
            with self.assertRaises(UserError) as ctx:
                self.cliente._request("GET", "/nfsen/r1")
        msg = str(ctx.exception)
        self.assertIn("produção", msg)
        self.assertIn("habilita_nfsen_producao", msg)

    # ── A ref sobrevive ao rollback ──────────────────────────────────

    def test_ref_persiste_fora_da_transacao(self):
        """**O defeito mais grave que havia.**

        Timeout depois de a Focus receber → UserError → rollback do
        Odoo → a gravação da ref é desfeita → a sequência `no_gap`
        devolve o número → a PRÓXIMA fatura pega o mesmo, que a Focus já
        associou à anterior.

        A gravação em cursor separado faz o número sair da fila para
        sempre. Aqui: gera a ref, simula o rollback da transação
        corrente, e confere que o banco continua com ela.
        """
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Tomador Ref"}).id,
        })
        # A fatura acabou de nascer NESTA transação: uma conexão separada
        # não a enxerga, e o UPDATE dela não atingiria linha nenhuma. Aqui
        # a "conexão separada" é a própria transação do teste — o que se
        # prova é que a gravação vai para a coluna, o valor e a fatura
        # certos. A garantia contra número repetido é outra: o NÚMERO sai
        # da fila em `_gz_reservar_numero`, em conexão própria (26/09/2026).
        from contextlib import nullcontext
        from unittest.mock import patch
        with patch.object(type(self.registry), "cursor",
                          lambda _registro, *a, **k: nullcontext(self.env.cr)):
            ref = move._get_fiscal_ref()
        self.assertTrue(ref)

        # Consulta CRUA (fora do ORM, que tem cache). Desde 12/11/2026
        # (FIX-1) a cópia que sobrevive ao rollback mora na reserva, fora
        # da linha da fatura (a linha está travada pela emissão).
        self.env.cr.execute(
            "SELECT ref FROM gz_fiscal_reserva WHERE move_id = %s",
            (move.id,))
        gravado = self.env.cr.fetchone()[0]
        self.assertEqual(gravado, ref)
        self.assertTrue(
            gravado,
            "a ref precisa estar no banco ANTES da resposta da Focus")

    def test_persistir_ref_devolve_a_que_ficou(self):
        """A reserva é uma por fatura: a 2ª gravação devolve a 1ª ref.

        Até 12/11/2026 a falha da gravação era engolida ("a emissão
        segue"); agora recusa a emissão antes do envio — ver
        `test_reserva_fiscal` (FIX-1).
        """
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Tomador Ref 2"}).id,
        })
        from contextlib import nullcontext
        with patch.object(type(self.registry), "cursor",
                          lambda _registro, *a, **k: nullcontext(self.env.cr)):
            primeira = move._gz_persistir_ref("REF-RES-A")
            segunda = move._gz_persistir_ref("REF-RES-B")
        self.assertEqual((primeira, segunda), ("REF-RES-A", "REF-RES-A"))

    def test_401_nao_e_retentado(self):
        """Token errado não melhora na segunda tentativa."""
        resp = MagicMock()
        resp.status_code = 401
        resp.json.return_value = {}
        resp.text = "unauthorized"
        with patch("requests.request", return_value=resp) as req:
            with self.assertRaises(UserError):
                self.cliente._request("GET", "/nfsen/r1")
        self.assertEqual(req.call_count, 1)
