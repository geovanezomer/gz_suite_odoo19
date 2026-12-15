# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): a área da recepção no modo restrito do WhatsApp.

O "Reenviar" da recepcionista é envio MANUAL: a mensagem nasce na fila marcada como manual e sai
também no modo restrito. O "Esperando" não promete lembrete automático, e a mensagem automática
retida aparece discreta, com o caminho do Reenviar. Contra o código anterior, o reenvio não tinha
marca nenhuma (no restrito ficaria retido) e a tela prometia o próximo lembrete.
"""
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1Area(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "restrito")
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self._entrar(self.recep1)

    def test_reenviar_e_manual_no_restrito(self):
        pedido = self.d1["documentos"]
        resposta = self._ato(AREA + "/pedido/%d/reenviar" % pedido.id, {}, AREA + "?aba=esperando")
        self.assertIn("aviso=reenviado", resposta.headers["Location"])
        novo = pedido.envio_ids.filtered(
            lambda e: e.momento == "documentos_faltam" and ":reenvio:" in (e.chave or ""))
        self.assertTrue(novo.manual, "o Reenviar da recepcionista é envio manual")
        self.assertIn(novo.estado, ("pendente", "limitado", "enviado"), "não foi retido")

    def test_esperando_nao_promete_lembrete_e_mostra_a_retida(self):
        # FR15: o assinado sem foto está no "Para conferir" (o lembrete vai na linha dele)
        pedido = self.d1["documentos"]
        html = self.url_open(AREA + "?aba=conferir").text
        self.assertNotIn("Próximo lembrete automático", html)
        self.assertIn("Sem lembretes automáticos (WhatsApp restrito)", html)
        pedido.sudo()._gz_avisar("documentos_faltam", chave="documentos_faltam:fw1")
        html = self.url_open(AREA + "?aba=conferir").text
        self.assertIn("Mensagem automática não enviada (WhatsApp restrito). Use Reenviar se "
                      "precisar.", html)
