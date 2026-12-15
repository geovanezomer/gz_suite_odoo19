# -*- coding: utf-8 -*-
"""FW2 (22/10/2026): o código da assinatura pelos DOIS canais, sem travar.

Decisões do dono: o MESMO código SEMPRE pelo e-mail e pelo WhatsApp; o e-mail sai PRIMEIRO e na
hora (servidor de e-mail com espera curta; falhou, volta para a fila); depois o WhatsApp, com espera
curta e disjuntor; o aviso da tela diz o que aconteceu; o assunto do e-mail não leva o código; a
evidência registra o resultado de cada canal, com celular e e-mail mascarados; o código que chegou
só pelo e-mail não confirma o celular. Contra a base (entrega-2210a): o canal seguia as caixas das
Configurações (só o e-mail no padrão), o e-mail ia pelo `force_send` sem resultado, o assunto tinha
o código, o aviso era "Enviamos um código de 6 dígitos por e-mail" e a autenticação prévia só
aceitava o WhatsApp.
"""
import base64
import re
from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_configuracoes import REQ, _param, _pedido
from .test_m1_autenticacao_previa import CasoPrevia, _texto_pdf

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
CANAL = "odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal"
TEMPO_ESGOTADO = requests.exceptions.ReadTimeout("Read timed out. (read timeout=3)")
AVISO_DONO = ("O servidor de WhatsApp está indisponível ou sobrecarregado no momento, mas o código "
              "também foi enviado para o seu e-mail a•••@example.com. Acesse seu e-mail e "
              "prossiga.")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fw2")
class TestFw2CodigoAssinatura(TransactionCase):

    def setUp(self):
        super().setUp()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_whatsapp.modo_envio", "normal")
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "0")
        _param(self.env, "link_email", "True")
        _param(self.env, "link_whatsapp", False)
        _param(self.env, "codigo_exigir", "True")
        # As caixas antigas das Configurações não mandam mais: o código vai pelos dois.
        _param(self.env, "codigo_email", False)
        _param(self.env, "codigo_whatsapp", False)
        self.ordem, self.emails = [], []
        self.provedor = MagicMock()

        def whatsapp(destino, texto):
            self.ordem.append("whatsapp")
            return {"provider_message_id": "x"}
        self.provedor.send_text.side_effect = whatsapp
        self.email_ok = {"ok": True, "fila": False, "erro": ""}

        def despachar(canal, mail):
            self.ordem.append("email")
            self.emails.append({"assunto": mail.subject, "corpo": str(mail.body_html),
                                "para": mail.email_to})
            return dict(self.email_ok)
        for trava in (patch(REQ + "._gz_whatsapp_configurado", return_value=True),
                      patch(PROVEDOR, return_value=self.provedor),
                      patch(CANAL + "._gz_email_despachar", side_effect=despachar,
                            autospec=True)):
            trava.start()
            self.addCleanup(trava.stop)

    def _pedido(self, *pessoas):
        pessoas = pessoas or ({"nome": "Ana", "email": "ana@example.com",
                               "telefone": "48999990077"},)
        pedido = _pedido(self.env, list(pessoas))
        pedido.action_enviar()
        self.ordem.clear()
        self.emails.clear()
        self.provedor.send_text.reset_mock()
        return pedido

    def _codigo_do_whatsapp(self):
        texto = self.provedor.send_text.call_args.args[1]
        return re.search(r"(?<!\d)(\d{6})(?!\d)", texto).group(1)

    def test_mesmo_codigo_pelos_dois_canais_email_primeiro(self):
        signatario = self._pedido().signatario_ids
        enviado, aviso = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.assertEqual(self.ordem, ["email", "whatsapp"], "o e-mail sai primeiro")
        codigo = self._codigo_do_whatsapp()
        [email] = self.emails
        self.assertIn(codigo, email["corpo"], "o MESMO código no e-mail")
        self.assertEqual(email["assunto"], "Seu código de acesso Convsul")
        self.assertFalse(any(c.isdigit() for c in email["assunto"]), "o assunto sem o código")
        self.assertIn("Não compartilhe", email["corpo"])
        self.assertIn("minutos", email["corpo"])
        self.assertTrue(aviso.startswith("Enviamos o código para o seu WhatsApp ****0077 e para o "
                                         "seu e-mail a•••@example.com."), aviso)
        self.assertEqual(signatario.codigo_canais,
                         "WhatsApp +55 (48) 99999-0077: aceito pelo provedor; e-mail ana@example.com: "
                         "aceito pelo servidor de e-mail")
        self.assertTrue(signatario.gz_conferir_codigo(codigo)[0])
        self.assertEqual(signatario.confirmado_canais, signatario.codigo_canais)
        # 27/10/2026 (dono): na evidência do contrato, inteiros. Obra 0811 (Q12): o mesmo código
        # pelos dois canais — a prova diz que foi enviado aos dois e digitado, não "identidade
        # confirmada" por cada um.
        self.assertEqual(signatario.gz_texto_confirmacao(),
                         "Código enviado ao WhatsApp %s e ao e-mail %s (aceito pelos provedores) "
                         "e digitado pelo signatário"
                         % (signatario.gz_fone_legivel(signatario.confirmado_telefone),
                            signatario.confirmado_email))
        self.assertNotIn("****", signatario.gz_texto_confirmacao())

    def test_evolution_fora_aviso_do_dono_e_o_email_leva_o_codigo(self):
        signatario = self._pedido().signatario_ids
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        enviado, aviso = signatario.gz_enviar_codigo()
        self.assertTrue(enviado, "o código chegou pelo e-mail: a pessoa segue")
        self.assertTrue(aviso.startswith(AVISO_DONO), aviso)
        self.assertIn("WhatsApp +55 (48) 99999-0077: NÃO aceito (WhatsApp indisponível)",
                      signatario.codigo_canais)
        codigo = "".join(c for c in self.emails[0]["corpo"] if c.isdigit())
        codigo = [codigo[i:i + 6] for i in range(len(codigo) - 5)]
        certo = next(c for c in codigo if signatario.sudo()._gz_hash_codigo(c)
                     == signatario.sudo().codigo_hash)
        self.assertTrue(signatario.gz_conferir_codigo(certo)[0])
        self.assertFalse(signatario.confirmado_telefone, "o celular NÃO conta como confirmado")
        self.assertEqual(signatario.confirmado_email, "ana@example.com")
        self.assertEqual(signatario.codigo_confirmado, "e-mail")
        self.assertIn("NÃO aceito", signatario.confirmado_canais)

    def test_disjuntor_evita_a_segunda_tentativa(self):
        pedido = self._pedido({"nome": "Ana", "email": "ana@example.com", "telefone": "48999990077"},
                              {"nome": "Bia", "email": "bia@example.com", "telefone": "48999990088"})
        ana, bia = pedido.signatario_ids
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        ana.gz_enviar_codigo()
        enviado, aviso = bia.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.assertEqual(self.provedor.send_text.call_count, 1, "a 2ª nem foi ao provedor")
        self.assertIn("indisponível ou sobrecarregado", aviso)
        self.assertEqual(self.ordem.count("email"), 2)

    def test_email_falhou_so_o_whatsapp(self):
        signatario = self._pedido().signatario_ids
        self.email_ok = {"ok": False, "fila": True, "erro": "530 recusado"}
        enviado, aviso = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.assertTrue(aviso.startswith("Enviamos o código só para o seu WhatsApp ****0077: não "
                                         "conseguimos enviar para o seu e-mail a•••@example.com "
                                         "agora."), aviso)
        self.assertIn("e-mail ana@example.com: NÃO aceito na hora (ficou na fila)",
                      signatario.codigo_canais)
        self.assertFalse(signatario.codigo_enviado_email)
        self.assertEqual(signatario.codigo_enviado_telefone, "48999990077")

    def test_os_dois_falharam(self):
        signatario = self._pedido().signatario_ids
        self.email_ok = {"ok": False, "fila": True, "erro": "sem servidor"}
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        envios_antes = signatario.codigo_envios
        enviado, aviso = signatario.gz_enviar_codigo()
        self.assertFalse(enviado)
        self.assertIn("o WhatsApp e o e-mail falharam", aviso)
        self.assertIn("Tentar de novo", aviso)
        self.assertEqual(signatario.codigo_envios, envios_antes, "não gasta o teto")
        self.assertFalse(signatario.codigo_enviado_em, "e o \"Tentar de novo\" vale na hora")
        self.assertEqual(signatario.gz_conferir_codigo("123456"),
                         (False, "Peça o código antes de assinar."))
        self.assertFalse(self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"), ("res_id", "=", signatario.id),
            ("subject", "=", "Seu código de acesso Convsul")]),
            "o e-mail do código que não vale sai da fila")

    def test_sem_whatsapp_configurado_so_o_email(self):
        signatario = self._pedido().signatario_ids
        with patch(REQ + "._gz_whatsapp_configurado", return_value=False):
            enviado, aviso = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.provedor.send_text.assert_not_called()
        self.assertIn("a•••@example.com", aviso)

    def test_template_sem_o_codigo_no_assunto(self):
        modelo = self.env.ref("gz_sign.mail_template_gz_sign_codigo")
        self.assertNotIn("gz_sign_codigo", modelo.subject)
        self.assertIn("Seu código de acesso Convsul", modelo.subject)


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fw2")
class TestFw2EmailNaHora(TransactionCase):
    """O envio imediato pelo servidor de e-mail, com a espera curta e a fila de reserva."""

    def _mail(self):
        return self.env["mail.mail"].sudo().create({
            "subject": "Seu código de acesso Convsul", "body_html": "<p>123456</p>",
            "email_to": "ana@example.com", "auto_delete": True})

    def test_falhou_volta_para_a_fila(self):
        mail = self._mail()

        def recusa(mails, **_kw):
            mails.write({"state": "exception", "failure_reason": "530 recusado"})
        with patch("odoo.addons.base.models.ir_mail_server.IrMail_Server._disable_send",
                   return_value=False), \
                patch("odoo.addons.mail.models.mail_mail.MailMail.send", autospec=True,
                      side_effect=recusa):
            resultado = self.env["gz.sign.codigo.canal"]._gz_email_despachar(mail)
        self.assertEqual((resultado["ok"], resultado["fila"]), (False, True))
        self.assertIn("530", resultado["erro"])
        self.assertEqual(mail.state, "outgoing", "a rotina da fila tenta de novo")

    def test_aceito_pelo_servidor(self):
        mail = self._mail()
        with patch("odoo.addons.base.models.ir_mail_server.IrMail_Server._disable_send",
                   return_value=False), \
                patch("odoo.addons.mail.models.mail_mail.MailMail.send", autospec=True,
                      side_effect=lambda mails, **_kw: mails.unlink()):
            resultado = self.env["gz.sign.codigo.canal"]._gz_email_despachar(mail)
        self.assertTrue(resultado["ok"])

    def test_espera_curta_na_conexao_smtp(self):
        from odoo.addons.base.models import ir_mail_server
        with patch.object(ir_mail_server.IrMail_Server, "_disable_send", return_value=False), \
                patch.object(ir_mail_server.smtplib, "SMTP") as smtp:
            self.env["ir.mail_server"].with_context(gz_smtp_timeout=8)._connect__(
                host="smtp.invalid", port=25, encryption="none")
        self.assertEqual(smtp.call_args.kwargs["timeout"], 8)
        self.assertEqual(ir_mail_server.SMTP_TIMEOUT, 60, "volta ao padrão depois")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fw2")
class TestFw2AutenticacaoPreviaPorEmail(CasoPrevia):
    """O código do início que chegou SÓ pelo e-mail (WhatsApp fora do ar): assina, e a evidência
    diz que o celular não foi confirmado."""

    def _evidencia_email(self, de, **extra):
        return dict({
            "metodo": "codigo_email", "email_mascarado": "a•••@example.com",
            "canais": "WhatsApp ****9503: NÃO aceito (WhatsApp indisponível); e-mail "
                      "a•••@example.com: aceito pelo servidor de e-mail",
            "autenticado_em": fields.Datetime.now() - timedelta(minutes=3),
            "ip": "10.1.2.3", "user_agent": "Mozilla/5.0", "sessao_ref": "b" * 40,
            "origem": de}, **extra)

    def test_assina_com_o_codigo_so_no_email(self):
        origem = self._origem(email="ana.fw2@example.com")
        pedido = self._pedido_previo(origem=origem)
        evidencia = self._evidencia_email(origem, email_mascarado="a•••@example.com")
        self.assertTrue(pedido.sudo()._gz_assinar_por_autenticacao_previa(
            pedido.signatario_ids, evidencia))
        signatario = pedido.signatario_ids.sudo()
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_email")
        self.assertEqual(signatario.autenticacao_previa_email, "a•••@example.com")
        self.assertFalse(signatario.autenticacao_previa_destino)
        self.assertIn("NÃO aceito", signatario.autenticacao_previa_canais)
        self.assertEqual(signatario.codigo_confirmado, "e-mail, no início do atendimento")
        self.assertIn("o celular não foi confirmado", signatario.gz_texto_confirmacao())
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        # 27/10/2026 (dono): sem máscara — o e-mail CONFERIDO (o da origem, não o do cadastro do
        # signatário) e o celular do signatário (mesmos 4 dígitos) na linha do WhatsApp que falhou
        self.assertIn("Envio do código: WhatsApp +55 (48) 99952-9503: NÃO aceito", texto)
        self.assertIn("ao e-mail ana.fw2@example.com", texto)
        self.assertNotIn("ana.m1@example.com: aceito", texto)
        self.assertNotIn("a***@example.com", texto)
        self.assertNotIn("\x7f", texto)

    def test_email_de_outro_recusado(self):
        origem = self._origem(email="ana.fw2@example.com")
        pedido = self._pedido_previo(origem=origem)
        with self.assertRaisesRegex(UserError, "e-mail"):
            pedido.sudo()._gz_assinar_por_autenticacao_previa(
                pedido.signatario_ids, self._evidencia_email(origem,
                                                             email_mascarado="z•••@example.com"))
        with self.assertRaisesRegex(UserError, "e-mail"):
            pedido.sudo()._gz_assinar_por_autenticacao_previa(
                pedido.signatario_ids, self._evidencia_email(origem, email_mascarado=""))
        self._nada_assinado(pedido)

    def test_os_dois_canais_conferem_o_celular_tambem(self):
        origem = self._origem(email="ana.fw2@example.com")
        pedido = self._pedido_previo(origem=origem)
        evidencia = self._evidencia_email(origem, metodo="codigo_whatsapp_email",
                                          destino_mascarado="****0000")
        with self.assertRaisesRegex(UserError, "celular"):
            pedido.sudo()._gz_assinar_por_autenticacao_previa(pedido.signatario_ids, evidencia)
        evidencia["destino_mascarado"] = "****9503"
        self.assertTrue(pedido.sudo()._gz_assinar_por_autenticacao_previa(
            pedido.signatario_ids, evidencia))
        self.assertIn("ao WhatsApp +55 (48) 99952-9503 e ao e-mail ana.fw2@example.com",
                      pedido.signatario_ids.sudo().gz_texto_confirmacao())
