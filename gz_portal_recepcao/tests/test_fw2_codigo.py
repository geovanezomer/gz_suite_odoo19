# -*- coding: utf-8 -*-
"""FW2 (22/10/2026): o código por e-mail e WhatsApp na Gestão de Contratos.

Decisão do dono: o código confirmado que chegou SÓ por e-mail (o WhatsApp não aceitou o envio) não
confirma o celular — a conferência mostra um selo discreto "Celular não confirmado (código chegou
só por e-mail)". E a recepcionista vê o mesmo aviso que a pessoa quando um código novo sai (o
"Último código" no pedido que espera o associado e na tela de acompanhar a assinatura). Contra a
base (entrega-2210a): não havia selo nem aviso.
"""
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao

SELO = "Celular não confirmado (código chegou só por e-mail)"
AVISO = ("O WhatsApp está indisponível ou sobrecarregado: o código foi só para o e-mail "
         "m•••@gmail.com. O celular não fica confirmado.")


@tagged("post_install", "-at_install", "gz_up_fw2")
class TestFw2Area(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self._entrar(self.recep1)

    def test_selo_celular_nao_confirmado_na_conferencia(self):
        pedido = self.d1["conferir"]
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertNotIn(SELO, html, "sem o selo quando o celular foi confirmado")
        pedido.sudo().write({"celular_nao_confirmado": True})
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn(SELO, html)
        self.assertIn('data-gz-selo-celular="1"', html)
        ficha = self.env["gz.recepcao.consulta"].sudo()._gz_ficha(pedido)
        self.assertEqual(ficha["celular_selo"], SELO)

    def test_ultimo_codigo_para_a_recepcionista(self):
        # FR15: o "Último código" é do que ainda espera a assinatura (o assinado sem foto está no
        # "Para conferir"): o termo recusado espera a assinatura de novo
        pedido = self.d1["reassinatura"]
        pedido.sudo().write({"codigo_aviso_equipe": AVISO})
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("Último código: " + AVISO, html)
        self.assertNotIn("maria", html.split("Último código:")[1][:200], "o e-mail mascarado")
        # a tela "Link enviado" (acompanhar a assinatura) de um pedido que ainda não assinou
        esperando = self.d1["crm"]
        esperando.sudo().write({"codigo_aviso_equipe": AVISO})
        situacao = self.url_open(AREA + "/contrato/%d/situacao" % esperando.id).json()
        self.assertEqual(situacao.get("codigo"), AVISO)
        tela = self.url_open(AREA + "/contrato/%d" % esperando.id).text
        self.assertIn('data-gz-codigo-aviso="1"', tela)
        self.assertIn(AVISO, tela)
