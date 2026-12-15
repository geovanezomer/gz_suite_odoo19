# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): o termo da clínica assinado EM PAPEL (offline).

* o efeito da adesão em papel registra o aceite do vínculo pelo mecanismo que já existia
  (`gz_registrar_aceite("presencial", evidência, documento=papel)`);
* a página dos termos assinados (verificação) mostra "Assinado em papel (anexo)" no lugar do hash e
  do "Verificar", e o download entrega o papel anexado;
* o arquivo diário por e-mail (FR7) diz "Assinado em papel (anexo)" e anexa o papel no lugar do PDF
  selado; o termo sai da fila do envio; o PDF do convênio (`/gz/termo/<vínculo>/pdf`) é o papel.

Todos falham em `r7int` (o caminho em papel não existia)."""
import base64
import io
import re
from datetime import timedelta

from PIL import Image

from odoo import Command, fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_pagina_multiunidade import NAVEGADOR, _Cenario
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

CORTE = "gz_termos.arquivo_email_corte"


def _jpeg():
    saida = io.BytesIO()
    Image.new("RGB", (60, 80), (230, 228, 220)).save(saida, format="JPEG")
    return saida.getvalue()


@tagged("post_install", "-at_install", "gz_up_fr9")
class TestFR9TermoEmPapel(HttpCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param(CORTE, fields.Datetime.to_string(fields.Datetime.now() - timedelta(days=30)))
        icp.set_param("gz_termos.arquivo_email", "arquivo@convsul.test")
        Parceiro = cls.env["res.partner"]
        cls.titular = Parceiro.create({"name": "Pedro Papel Unidade A", "is_paciente": True,
                                       "data_nascimento": NASCIMENTO_ADULTO})
        cls.vinculo = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.titular.id, "convenio_id": cls.t_a.vinculo_id.convenio_id.id,
            "numero_identificacao": "UC-FR9-A"})
        cls.foto = _jpeg()
        cls.termo = cls.env["gz.contrato"].create({
            "tipo_id": cls.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": cls.emp_a.id, "vinculo_id": cls.vinculo.id})
        cls.termo.sudo()._gz_assinar_em_papel(cls.foto, "termo assinado.jpg")

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR

    def test_efeito_da_adesao_registra_o_aceite_presencial_com_o_papel(self):
        self.assertEqual(self.termo.estado, "assinado")
        self.assertEqual(self.termo.assinatura_meio, "papel")
        self.assertEqual(self.termo.efeito_estado, "executado", self.termo.efeito_mensagem)
        self.assertEqual(self.vinculo.aceite_estado, "aceito")
        self.assertEqual(self.vinculo.aceite_metodo, "presencial")
        self.assertEqual(base64.b64decode(self.vinculo.aceite_documento), self.foto)
        self.assertEqual(self.vinculo.aceite_documento_nome, self.termo.papel_nome)
        self.assertIn("impresso e assinado à mão", self.vinculo.aceite_evidencia)
        self.assertIn(self.termo.name, self.vinculo.aceite_evidencia)
        self.assertFalse(self.termo.envio_pendente)

    def test_pagina_dos_termos_mostra_papel_e_baixa_o_papel(self):
        link = self.env["gz.termo.link"].create({"name": "Recepção A — FR9",
                                                  "company_ids": [Command.set(self.emp_a.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        token = url.rsplit("/gz/termos/", 1)[1]
        self.assertEqual(self.url_open("/gz/termos/%s" % token, allow_redirects=False).status_code,
                         303)
        html = self.url_open("/gz/termos/painel").text
        self.assertIn("/gz/termos/painel/pdf/%d" % self.termo.id, html)
        linha = html[html.index("/gz/termos/painel/pdf/%d" % self.termo.id) - 4000:
                     html.index("/gz/termos/painel/pdf/%d" % self.termo.id)]
        linha = linha[linha.rindex("<tr"):]
        self.assertIn("Assinado em papel (anexo)", linha)
        self.assertNotIn("Verificar", linha)
        self.assertNotIn("data-gz-copiar", linha)
        baixado = self.url_open("/gz/termos/painel/pdf/%d" % self.termo.id, allow_redirects=False)
        self.assertEqual(baixado.status_code, 200)
        self.assertEqual(baixado.headers["Content-Type"], "image/jpeg")
        self.assertEqual(baixado.content, self.foto)
        # os eletrônicos continuam com hash e verificação
        self.assertRegex(html, r"/gz/verificar/%s" % re.escape(self.t_a.request_id.codigo_verificacao))

    def test_arquivo_diario_anexa_o_papel(self):
        self.env["gz.contrato"].sudo()._gz_arquivo_enviar()
        email = self.env["mail.mail"].sudo().search([("subject", "like", self.termo.name)])
        self.assertEqual(len(email), 1)
        corpo = str(email.body_html)
        self.assertIn("Assinado em papel (anexo)", corpo)
        self.assertNotIn("/gz/verificar/", corpo)
        self.assertEqual(len(email.attachment_ids), 1)
        self.assertEqual(email.attachment_ids.mimetype, "image/jpeg")
        self.assertEqual(base64.b64decode(email.attachment_ids.datas), self.foto)
        self.assertEqual(email.attachment_ids.name, self.termo.papel_nome)
        # o eletrônico continua com o PDF selado e o link
        eletronico = self.env["mail.mail"].sudo().search([("subject", "like", self.t_a.name)])
        self.assertIn("/gz/verificar/", str(eletronico.body_html))

    def test_pdf_do_convenio_e_o_papel(self):
        self.assertEqual(self.vinculo.gz_termo_contrato_id, self.termo)
        self.assertEqual(self.vinculo.gz_termo_situacao, "assinado")
        self.assertIn("Assinado em papel (anexo)", self.vinculo.gz_termo_detalhe)
        self.authenticate("admin", "admin")
        resposta = self.url_open("/gz/termo/%d/pdf" % self.vinculo.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Content-Type"], "image/jpeg")
        self.assertEqual(resposta.content, self.foto)
