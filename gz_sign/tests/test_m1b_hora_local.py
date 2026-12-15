# -*- coding: utf-8 -*-
"""FM1b (21/10/2026, pacote 2110a): a hora do comprovante no fuso da empresa, com o fuso escrito.

Coordenador: "'Assinado em' em UTC sem avisar é defeito (num comprovante jurídico, hora 3 h à frente
confunde e pode ser contestada)". O comprovante do PDF, a verificação pública, o e-mail de
conclusão e o relatório do Cofre imprimiam `data_assinatura`/`data_conclusao` com `strftime` — a
hora UTC gravada no banco. Agora: no fuso da empresa do pedido (padrão America/Sao_Paulo), com a
indicação ("21/10/2026 08:41:12 (horário de Brasília, UTC-3)"); o valor gravado continua em UTC.

Vermelhos contra a base. Rodar: --test-tags gz_up_fm1
"""
import base64
from datetime import datetime

import pytz

from odoo.tests import HttpCase, tagged

from .test_m1_autenticacao_previa import CasoPrevia, _texto_pdf

INSTANTE = datetime(2026, 10, 21, 11, 41, 12)       # UTC, como o banco guarda


def _brasilia(momento, segundos=True):
    """O texto esperado, calculado à parte (sem o código sob teste)."""
    local = pytz.utc.localize(momento).astimezone(pytz.timezone("America/Sao_Paulo"))
    return "%s (horário de Brasília, UTC-3)" % local.strftime(
        "%d/%m/%Y %H:%M:%S" if segundos else "%d/%m/%Y %H:%M")


class CasoHora(CasoPrevia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)

    def _assinado(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        signatario._gz_registrar_assinatura(aceite="Ana Autoatendimento", ip="10.9.9.9")
        self.assertEqual(pedido.state, "assinado")
        return pedido, signatario


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestHoraDoComprovante(CasoHora):

    def test_formato_e_fuso(self):
        pedido = self._pedido_previo(enviar=False)
        self.assertEqual(pedido.gz_hora_local(INSTANTE),
                         "21/10/2026 08:41:12 (horário de Brasília, UTC-3)")
        self.assertEqual(pedido.gz_hora_local(INSTANTE, segundos=False),
                         "21/10/2026 08:41 (horário de Brasília, UTC-3)")
        self.assertEqual(pedido.gz_hora_local("2026-10-21 11:41:12"),
                         "21/10/2026 08:41:12 (horário de Brasília, UTC-3)")
        self.assertEqual(pedido.gz_hora_local(False), "")
        # O fuso é o da empresa DO PEDIDO; sem fuso no contato da empresa, o padrão da clínica.
        outra = self.env["res.company"].create({"name": "Unidade em Kolkata (M1b)"})
        outra.partner_id.tz = "Asia/Kolkata"
        pedido.company_id = outra
        self.assertEqual(pedido.gz_hora_local(INSTANTE),
                         "21/10/2026 17:11:12 (Asia/Kolkata, UTC+5:30)")
        outra.partner_id.tz = False
        self.assertEqual(pedido.gz_hora_local(INSTANTE),
                         "21/10/2026 08:41:12 (horário de Brasília, UTC-3)")

    def test_pdf_do_caminho_de_sempre_no_fuso_da_empresa(self):
        pedido, signatario = self._assinado()
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("Assinado em %s" % _brasilia(signatario.data_assinatura), texto)
        self.assertIn("(horário de Brasília, UTC-3)", texto)
        self.assertNotIn(signatario.data_assinatura.strftime("%d/%m/%Y %H:%M"), texto,
                         "a hora UTC gravada não aparece como se fosse a local")

    def test_pdf_da_autenticacao_previa_com_o_fuso(self):
        pedido = self._pedido_previo()
        self._assinar_previa(pedido)
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        signatario = pedido.signatario_ids.sudo()
        self.assertIn("ao WhatsApp +55 (48) 99952-9503 em %s"
                      % _brasilia(signatario.autenticacao_previa_em), texto)
        self.assertIn("Assinado na mesma sessão em %s" % _brasilia(signatario.data_assinatura),
                      texto)

    def test_email_de_conclusao_no_fuso_da_empresa(self):
        pedido, signatario = self._assinado()
        copia = self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.request"), ("res_id", "=", pedido.id),
            ("attachment_ids", "!=", False)], limit=1)
        self.assertTrue(copia)
        corpo = str(copia.body_html)
        self.assertIn(_brasilia(signatario.data_assinatura, segundos=False), corpo)
        self.assertNotIn("(UTC)", corpo)

    def test_relatorio_do_cofre_no_fuso_da_empresa(self):
        pedido, _signatario = self._assinado()
        relatorio = self.env["gz.sign.cofre.relatorio"].create({
            "data_inicio": pedido.data_conclusao.date(), "data_fim": pedido.data_conclusao.date()})
        self.assertIn(pedido, relatorio._gz_documentos())
        html, _tipo = self.env["ir.actions.report"]._render_qweb_html(
            "gz_sign.action_report_gz_sign_cofre", relatorio.ids)
        self.assertIn(_brasilia(pedido.data_conclusao, segundos=False), html.decode())

    def test_prazo_vencido_diz_o_dia_local(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        # Fim do dia 30/08 em Brasília = 31/08 02:59:59 UTC.
        signatario.sudo().token_expira = datetime(2026, 8, 31, 2, 59, 59)
        pode, motivo = signatario._gz_link_valido()
        self.assertFalse(pode)
        self.assertIn("terminou em 30/08/2026", motivo)


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestHoraDaVerificacaoPublica(HttpCase, CasoHora):

    def test_verificacao_publica_no_fuso_da_empresa(self):
        pedido, signatario = self._assinado()
        self.env.flush_all()
        resposta = self.url_open("/gz/verificar/%s" % pedido.codigo_verificacao)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(_brasilia(signatario.data_assinatura), resposta.text)
        self.assertNotIn("(UTC)", resposta.text)
