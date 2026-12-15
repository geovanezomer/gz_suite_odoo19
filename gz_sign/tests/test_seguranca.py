# -*- coding: utf-8 -*-
"""Veracidade da assinatura — código, verificação, certificado (23/09/2026).

Rodar: --test-tags gz_sign_seguranca
"""
import base64
import datetime
from unittest.mock import patch

from odoo.tests import HttpCase, TransactionCase, tagged

CAMINHO = "odoo.addons.gz_sign.models.gz_sign_seguranca.secrets.randbelow"


def _pedido(env, **extra):
    vals = {"documento": base64.b64encode(b"%PDF-1.4 teste"),
            "documento_nome": "t.pdf", "assunto": "Teste",
            "signatario_ids": [(0, 0, {"nome": "Ana",
                                        "email": "ana@teste.com"})]}
    vals.update(extra)
    return env["gz.sign.request"].create(vals)


@tagged("post_install", "-at_install", "gz_sign_seguranca")
class TestCodigoConfirmacao(TransactionCase):

    def test_codigo_errado_recusado_certo_aceito(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        with patch(CAMINHO, return_value=123456):
            enviado, _msg = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        ok, erro = signatario.gz_conferir_codigo("000000")
        self.assertFalse(ok)
        self.assertIn("incorreto", erro)
        ok, _erro = signatario.gz_conferir_codigo("123456")
        self.assertTrue(ok)
        self.assertTrue(signatario.codigo_confirmado)

    def test_reenvio_respeita_o_intervalo(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        signatario.gz_enviar_codigo()
        enviado, msg = signatario.gz_enviar_codigo()
        self.assertFalse(enviado)
        self.assertIn("Aguarde", msg)

    def test_whatsapp_indisponivel_sem_configuracao(self):
        icp = self.env["ir.config_parameter"].sudo()
        for chave in ("wl.evolution_url", "wl.evolution_key",
                      "wl.evolution_instance"):
            icp.set_param(chave, "")
        icp.set_param("wl.provider_type", "evolution")
        self.assertFalse(_pedido(self.env).gz_whatsapp_disponivel)

    def test_signatario_sem_canal_e_avisado_no_envio(self):
        """Só telefone, WhatsApp desligado: nenhum canal alcança o
        signatário — nem o link, nem o código. O envio avisa na hora."""
        from odoo.exceptions import UserError
        pedido = _pedido(self.env, signatario_ids=[
            (0, 0, {"nome": "Sem Email", "telefone": "48999990000"})])
        with self.assertRaisesRegex(UserError, "Não há como entregar"):
            pedido.action_enviar()
        self.assertEqual(pedido.state, "rascunho")

    def test_envio_gera_codigo_publico_de_verificacao(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        self.assertGreaterEqual(len(pedido.codigo_verificacao), 8)
        self.assertIn("/gz/verificar/", pedido.gz_url_verificacao())


@tagged("post_install", "-at_install", "gz_sign_seguranca")
class TestTelefoneDaAssinatura(TransactionCase):
    """06/10/2026 — o PDF assinado diz para QUAL telefone foi o código.

    Antes, a trilha guardava só o canal ("WhatsApp"), deduzido da
    configuração NA HORA DO ACERTO: o número não aparecia, e trocar o
    telefone do signatário depois do envio não deixava rastro."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = self.env["ir.config_parameter"].sudo()
        for chave in ("codigo_email", "codigo_whatsapp"):
            icp.set_param("gz_sign." + chave, "True")
        classe = type(self.env["gz.sign.request"])
        for nome in ("_gz_whatsapp_configurado", "_gz_whatsapp_enviar"):
            remendo = patch.object(classe, nome, lambda *a, **k: True)
            remendo.start()
            self.addCleanup(remendo.stop)

    def _assinante(self):
        pedido = _pedido(self.env, signatario_ids=[(0, 0, {
            "nome": "Ana", "email": "ana@teste.com",
            "telefone": "48999529503"})])
        pedido.action_enviar()
        return pedido.signatario_ids

    def test_telefone_que_recebeu_o_codigo_vai_para_a_trilha(self):
        signatario = self._assinante()
        with patch(CAMINHO, return_value=123456):
            signatario.gz_enviar_codigo()
        # Trocado DEPOIS do envio: vale o número que recebeu o código.
        signatario.telefone = "11988887777"
        ok, _erro = signatario.gz_conferir_codigo("123456")
        self.assertTrue(ok)
        self.assertEqual(signatario.confirmado_telefone, "48999529503")
        self.assertEqual(signatario.confirmado_email, "ana@teste.com")
        texto = signatario.gz_texto_confirmacao()
        # 27/10/2026 (dono): no contrato e nas assinaturas, sem máscara — o número que RECEBEU o
        # código (não o trocado depois) e o e-mail, inteiros
        self.assertIn("+55 (48) 99952-9503", texto)
        self.assertIn("ana@teste.com", texto)
        self.assertNotIn("****9503", texto)
        self.assertNotIn("98888", texto)
        self.assertIn("+55 (48) 99952-9503", signatario._gz_contexto_notas())

    def test_whatsapp_que_falhou_nao_entra_como_destino(self):
        signatario = self._assinante()
        classe = type(self.env["gz.sign.request"])
        with patch.object(classe, "_gz_whatsapp_enviar",
                          lambda *a, **k: False), \
                patch(CAMINHO, return_value=654321):
            enviado, _msg = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)               # o e-mail saiu
        signatario.gz_conferir_codigo("654321")
        self.assertFalse(signatario.confirmado_telefone)
        self.assertEqual(signatario.codigo_confirmado, "e-mail")

    def test_formato_do_telefone(self):
        fone = self.env["gz.sign.signer"].gz_fone_legivel
        self.assertEqual(fone("(48) 99952-9503"), "+55 (48) 99952-9503")
        self.assertEqual(fone("+55 48 3333-4444"), "+55 (48) 3333-4444")
        self.assertEqual(fone("123"), "123")


@tagged("post_install", "-at_install", "gz_sign_seguranca")
class TestCertificado(TransactionCase):

    def _pfx(self, senha):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID
        chave = rsa.generate_private_key(public_exponent=65537,
                                         key_size=2048)
        # FE2 (19/10/2026, E1-5): só vale e-CNPJ do CNPJ do cadastro — nome comum "NOME:CNPJ".
        nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,
                                             "EMPRESA TESTE:11222333000181")])
        agora = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(nome)
                .issuer_name(nome).public_key(chave.public_key())
                .serial_number(1).not_valid_before(agora)
                .not_valid_after(agora + datetime.timedelta(days=90))
                .sign(chave, hashes.SHA256()))
        return pkcs12.serialize_key_and_certificates(
            b"t", chave, cert, None,
            serialization.BestAvailableEncryption(senha))

    def test_senha_certa_valida_senha_errada_nao(self):
        empresa = self.env.company
        empresa.sudo().vat = "11.222.333/0001-81"
        empresa.sudo().write({
            "gz_cert_arquivo": base64.b64encode(self._pfx(b"certa")),
            "gz_cert_senha": "certa"})
        empresa.action_gz_validar_certificado()
        self.assertEqual(empresa.sudo().gz_cert_estado, "valido")
        self.assertIn("EMPRESA TESTE", empresa.sudo().gz_cert_titular)
        empresa.sudo().gz_cert_senha = "errada"
        empresa.action_gz_validar_certificado()
        self.assertEqual(empresa.sudo().gz_cert_estado, "invalido")


@tagged("post_install", "-at_install", "gz_sign_seguranca")
class TestPortalSeguranca(HttpCase):

    def test_assinar_sem_codigo_pede_o_codigo_e_nao_assina(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        token = signatario._gz_gerar_token()
        resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                 data={"aceite": "Ana", "conferido": "1", "percorrido": "1"})
        self.assertIn("Código de confirmação", resposta.text)
        signatario.invalidate_recordset()
        self.assertNotEqual(signatario.state, "assinado")

    def test_verificacao_publica(self):
        pedido = _pedido(self.env)
        pedido.action_enviar()
        resposta = self.url_open("/gz/verificar/%s"
                                 % pedido.codigo_verificacao)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(pedido.name, resposta.text)
        self.assertEqual(self.url_open(
            "/gz/verificar/codigo-que-nao-existe").status_code, 404)
        arquivo = self.url_open(
            "/gz/verificar/%s/arquivo" % pedido.codigo_verificacao,
            files={"arquivo": ("t.pdf", b"%PDF-1.4 teste",
                               "application/pdf")})
        self.assertIn("original", arquivo.text)
