# -*- coding: utf-8 -*-
"""Obra 0811 · REL, O5 (ENG-REL §3.4; CD-V3 Q7): a Auditoria é "quem fez o quê, e quando" na UNIDADE
da sessão — Aprovou, Devolveu, Editou, Encerrou e Enviou ao convênio —, por ação e período, só os atos
de negócio (nada de acesso nem IP), e o "Exportar" em PDF com a mesma lista."""
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao

AUD = AREA + "/auditoria"


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestAuditoria0811(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()
        cls.recep1 = cls.recep[cls.u1.id]
        cls.pedido = cls.dados[cls.u1.id]["conferir"]
        Log = cls.env["gz.recepcao.log"].with_user(cls.recep1)
        Log._gz_registrar("aprovou", empresa=cls.u1, pedido=cls.pedido)
        Log._gz_registrar("devolveu", empresa=cls.u1, pedido=cls.pedido)
        Log._gz_registrar("ligou", empresa=cls.u1, pedido=cls.pedido, campo="M2:declinou")
        Log._gz_registrar("ligou", empresa=cls.u1, pedido=cls.pedido, campo="nao_atendeu")
        Log._gz_registrar("confirmou_envio", empresa=cls.u1,
                          campo="Relatório de exclusão · 02/11 a 08/11 · 3 exclusões · por declaração")
        # atos de ACESSO não entram; outra unidade não entra
        Log._gz_registrar("viu_foto", empresa=cls.u1, pedido=cls.pedido)
        Log._gz_registrar("viu_telefone", empresa=cls.u1, pedido=cls.pedido)
        cls.env["gz.recepcao.log"].with_user(cls.recep[cls.u2.id])._gz_registrar(
            "aprovou", empresa=cls.u2, pedido=cls.dados[cls.u2.id]["conferir"])

    def setUp(self):
        super().setUp()
        self._entrar(self.recep1)

    def test_quem_fez_o_que_na_unidade(self):
        html = self.url_open(AUD).text
        self.assertIn("Quem fez o quê, e quando. Somente leitura.", html)
        for rotulo in ("Aprovou", "Devolveu", "Encerrou", "Enviou ao convênio"):
            self.assertIn(rotulo, html)
        self.assertIn(self.pedido.name, html)
        self.assertIn("Rosana Recepção ALF", html)
        self.assertNotIn("Rosana Recepção BRV", html)
        self.assertNotIn("Viu uma foto", html)
        self.assertNotIn("Viu o telefone", html)
        self.assertIn("Relatório de exclusão · 02/11 a 08/11 · 3 exclusões", html)
        # os cartões ≤ 640 px: cada célula diz o seu rótulo (UI-16/BF-17)
        self.assertIn('data-rotulo="Quando"', html)
        # só o "declinou" da ligação é encerramento (V6, conselho V5 L4: a Ação é texto com o ponto no tom)
        self.assertEqual(html.count("gz-aud-perigo"), 1)
        # o chip mostra a contagem; "Todas" = 4 (sem o "não atendeu" nem os acessos)
        dados = self.env["gz.recepcao.consulta"].sudo()._gz_auditoria(
            self.u1, "todas", self.u1._gz_hoje(), self.u1._gz_hoje())
        self.assertEqual(dados["contagem"]["todas"], 4)
        self.assertEqual(dados["contagem"]["encerrou"], 1)

    def test_filtro_por_acao_e_periodo_padrao(self):
        html = self.url_open(AUD + "?acao=aprovou").text
        self.assertIn('value="aprovou" checked', html)
        self.assertNotIn("Devolveu</span>", html.split("<tbody>")[-1])
        # o padrão é Mês (CD-8)
        self.assertIn('value="30" checked', self.url_open(AUD).text)
        # a ação forjada vira "Todas"
        self.assertIn('value="todas" checked', self.url_open(AUD + "?acao=<x>").text)

    def test_exportar_a_mesma_lista(self):
        html = self.url_open(AUD).text
        resposta = self.url_open(AUD + "/pdf", data={
            "csrf_token": self._csrf(html), "acao": "encerrou", "periodo": "30"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Auditoria: quem fez o quê", resposta.text)
        self.assertIn("Ação: Encerrou", resposta.text)
        self.assertIn(self.pedido.name, resposta.text)
        self.assertNotIn("Aprovou</td>", resposta.text)
        self.assertEqual(self.env["gz.recepcao.log"].sudo().search_count(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "imprimiu_auditoria")]), 1)
        # o teto por hora do "Exportar" (parecer teste 17): 429, nada sai
        from ..controllers import area
        with patch.dict(area.TETOS, {"imprimiu_auditoria": 1}):
            resposta = self.url_open(AUD + "/pdf", data={
                "csrf_token": self._csrf(html), "acao": "todas", "periodo": "30"})
        self.assertEqual(resposta.status_code, 429)
        self.assertNotIn("Auditoria: quem fez o quê", resposta.text)
