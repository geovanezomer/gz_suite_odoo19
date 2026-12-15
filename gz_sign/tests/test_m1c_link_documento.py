# -*- coding: utf-8 -*-
"""FM1c (21/10/2026, pacote 2110a; achado M2P-B2 da segurança): o link de quem assinou baixa o
documento só por um prazo.

Depois de assinado, `/gz/sign/<token>/documento` (e a página `/gz/sign/<token>`) serviam o termo
SEM prazo — e o link vai pelo WhatsApp, encaminhável. Agora valem por "Prazo para baixar o documento
assinado" (Configurações da Assinatura; padrão 30 dias contados da assinatura); vencido, página
neutra "este link venceu; peça uma nova cópia à unidade", sem nada do documento. A verificação
pública pelo código (`/gz/verificar`) não muda.

Vermelhos contra a base. Rodar: --test-tags gz_up_fm1
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from .test_m1_autenticacao_previa import NAVEGADOR, CasoPrevia

VENCEU = "Este link venceu"


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestLinkDoDocumentoAssinado(HttpCase, CasoPrevia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.documento_assinado_dias", False)     # o padrão: 30

    def _assinado_ha(self, dias):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        signatario._gz_registrar_assinatura(aceite="Ana Autoatendimento", ip="10.9.9.9")
        self.assertEqual(pedido.state, "assinado")
        signatario.sudo().data_assinatura = fields.Datetime.now() - timedelta(days=dias)
        token = signatario.sudo()._gz_gerar_token()
        self.env.flush_all()
        return pedido, token

    def _abrir(self, caminho):
        return self.url_open(caminho, headers={"User-Agent": NAVEGADOR})

    def test_31_dias_recusado_sem_revelar_o_documento(self):
        pedido, token = self._assinado_ha(31)
        for caminho in ("/gz/sign/%s/documento" % token, "/gz/sign/%s" % token):
            with self.subTest(caminho=caminho):
                resposta = self._abrir(caminho)
                self.assertEqual(resposta.status_code, 410)
                self.assertNotIn("application/pdf", resposta.headers.get("Content-Type", ""))
                self.assertIn(VENCEU, resposta.text)
                self.assertIn("nova cópia", resposta.text)
                for segredo in (pedido.name, pedido.assunto, pedido.documento_nome,
                                "Ana Autoatendimento", "Baixar o documento"):
                    self.assertNotIn(segredo, resposta.text)
        self.assertFalse(pedido.log_ids.filtered(lambda l: l.acao == "baixado"),
                         "nada foi servido")

    def test_29_dias_serve(self):
        pedido, token = self._assinado_ha(29)
        resposta = self._abrir("/gz/sign/%s/documento" % token)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("application/pdf", resposta.headers.get("Content-Type", ""))
        self.assertTrue(resposta.content.startswith(b"%PDF"))
        pagina = self._abrir("/gz/sign/%s" % token)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("Baixar o documento assinado", pagina.text)

    def test_prazo_configuravel(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_sign.documento_assinado_dias", "60")
        _pedido, token = self._assinado_ha(31)
        self.assertEqual(self._abrir("/gz/sign/%s/documento" % token).status_code, 200)
        self.env["ir.config_parameter"].sudo().set_param("gz_sign.documento_assinado_dias", "10")
        self.env.flush_all()
        self.assertEqual(self._abrir("/gz/sign/%s/documento" % token).status_code, 410)

    def test_verificacao_publica_intacta(self):
        pedido, _token = self._assinado_ha(400)
        resposta = self._abrir("/gz/verificar/%s" % pedido.codigo_verificacao)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(pedido.name, resposta.text)
        self.assertIn("Documento autêntico", resposta.text)
