# -*- coding: utf-8 -*-
"""20/11/2026 (dono): o FreeTSA como primeira opção do carimbo do tempo, na aba Certificado Digital.

"vamos implementar o FREETSA e a configurar o módulo, para que na aba certificado digital da
empresa, ele fique como primeira opcao".

* a empresa nasce com o FreeTSA; quem tinha endereço próprio passa a "Outro servidor" (migração);
* "Testar carimbo do tempo" confere a resposta de verdade — a de `dados/` é uma resposta REAL do
  FreeTSA, gravada em 20/11/2026 para o pedido fixo deste teste: concedida, do nosso hash e do
  nosso número único, com a assinatura ECDSA P-384 conferida contra o certificado que veio junto;
* o selo chama o carimbador; se ele falhar duas vezes, sela sem o carimbo e deixa a nota; o
  disjuntor poupa as assinaturas seguintes; o instante e a autoridade vão para o pedido e para a
  página pública de verificação; ninguém os grava à mão;
* em teste automatizado, nenhum servidor de fora é chamado.

Vermelho contra 0811z4 (755b87d): `gz_tsa_servico`, o teste, as tentativas, o disjuntor e os campos
do carimbo no pedido não existiam; a empresa nova nascia sem carimbo.

Rodar: --test-tags gz_up_carimbo
"""
import base64
import datetime
import hashlib
import importlib.util
import os
from unittest.mock import patch

import requests

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import file_open

from odoo.addons.gz_sign.models import gz_sign_carimbo as carimbo

from .test_e1_selo_por_empresa import (gz_cnpj_teste, gz_pdf_teste, gz_pfx_teste,
                                       gz_pyhanko_no_servidor)

#: O pedido fixo da resposta gravada (o mesmo hash e o mesmo número único).
DIGEST_GRAVADO = hashlib.sha256(b"gz_sign: teste do carimbo do tempo").digest()
NONCE_GRAVADO = 0x1F2E3D4C5B6A7988


def _resposta_gravada():
    with file_open("gz_sign/tests/dados/freetsa_resposta_20nov2026.tsr", "rb") as arquivo:
        return arquivo.read()


class _Resposta:
    def __init__(self, conteudo, status=200):
        self.content, self.status_code = conteudo, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError("%s" % self.status_code)


def _tsa_local():
    """Carimbador do pyHanko com uma TSA de teste (chave RSA, uso "Time Stamping")."""
    from asn1crypto import keys, x509 as asn1_x509
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    from pyhanko.sign import timestamps
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # o Dummy é só RSA
    nome = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Carimbo Teste"),
                      x509.NameAttribute(NameOID.COMMON_NAME, "tsa.teste")])
    agora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora - datetime.timedelta(days=1))
            .not_valid_after(agora + datetime.timedelta(days=365))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.TIME_STAMPING]),
                           critical=True)
            .sign(chave, hashes.SHA256()))
    return timestamps.DummyTimeStamper(
        tsa_cert=asn1_x509.Certificate.load(cert.public_bytes(serialization.Encoding.DER)),
        tsa_key=keys.PrivateKeyInfo.load(chave.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption())))


@tagged("post_install", "-at_install", "gz_sign", "gz_up_carimbo")
class TestCarimboConfiguracao(TransactionCase):

    def setUp(self):
        super().setUp()
        carimbo._gz_tsa_zerar_estado()
        self.empresa = self.env["res.company"].create({"name": "Carimbo Conf"})

    def test_empresa_nova_nasce_com_o_freetsa(self):
        self.assertEqual(self.empresa.gz_tsa_servico, "freetsa")
        self.assertEqual(self.empresa._gz_tsa_endereco(), "https://freetsa.org/tsr")
        opcoes = self.env["res.company"]._fields["gz_tsa_servico"].selection
        self.assertEqual(opcoes[0][0], "freetsa", "o FreeTSA é a PRIMEIRA opção da lista")

    def test_outro_servidor_exige_endereco_http(self):
        with self.assertRaisesRegex(ValidationError, "endereço completo"):
            self.empresa.write({"gz_tsa_servico": "outro", "gz_tsa_url": ""})
        with self.assertRaisesRegex(ValidationError, "endereço completo"):
            self.empresa.write({"gz_tsa_servico": "outro", "gz_tsa_url": "ftp://act.exemplo"})
        self.empresa.write({"gz_tsa_servico": "outro",
                            "gz_tsa_url": " https://act.exemplo.com.br/tsa "})
        self.assertEqual(self.empresa._gz_tsa_endereco(), "https://act.exemplo.com.br/tsa")

    def test_sem_carimbo(self):
        self.empresa.gz_tsa_servico = "nenhum"
        self.assertEqual(self.empresa._gz_tsa_endereco(), "")
        with self.assertRaisesRegex(UserError, "sem carimbo do tempo"):
            self.empresa.action_gz_testar_carimbo()

    def test_migracao_mantem_o_endereco_proprio(self):
        propria = self.env["res.company"].create({"name": "Carimbo Própria"})
        # o estado logo depois do -u: a coluna nova com o padrão, o endereço antigo preenchido
        self.env.cr.execute("UPDATE res_company SET gz_tsa_servico = 'freetsa', gz_tsa_url = %s "
                            "WHERE id = %s", ("https://act.exemplo.com.br/tsa", propria.id))
        self.env.cr.execute("UPDATE res_company SET gz_tsa_url = '  ' WHERE id = %s",
                            (self.empresa.id,))
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations",
                               "19.0.6.24.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_sign_mig_19_0_6_24_0", caminho)
        migracao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migracao)
        self.env.flush_all()
        migracao.migrate(self.env.cr, "19.0.6.23.0")
        self.env.invalidate_all()
        self.assertEqual(propria.gz_tsa_servico, "outro")
        self.assertEqual(propria._gz_tsa_endereco(), "https://act.exemplo.com.br/tsa")
        self.assertEqual(self.empresa.gz_tsa_servico, "freetsa")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_carimbo")
class TestCarimboTestar(TransactionCase):
    """"Testar carimbo do tempo" — sem rede: o `requests.post` devolve a resposta gravada."""

    def setUp(self):
        super().setUp()
        carimbo._gz_tsa_zerar_estado()
        self.empresa = self.env["res.company"].create({"name": "Carimbo Teste"})
        self.patch(carimbo, "TSA_INTERVALO_S", 0)
        self.patch(type(self.empresa), "_gz_tsa_pedido_de_teste",
                   lambda empresa: (DIGEST_GRAVADO, NONCE_GRAVADO))

    def _testar(self, conteudo=None, erro=None):
        def post(url, data=None, timeout=None, headers=None):
            self.chamadas.append((url, headers, timeout))
            if erro:
                raise erro
            return _Resposta(conteudo)
        self.chamadas = []
        with patch.object(carimbo.requests, "post", post):
            self.empresa.action_gz_testar_carimbo()
        return self.empresa.gz_tsa_mensagem

    def test_resposta_real_do_freetsa_confere(self):
        mensagem = self._testar(_resposta_gravada())
        self.assertEqual(self.chamadas, [("https://freetsa.org/tsr",
                                          {"Content-Type": "application/timestamp-query"}, 8)])
        self.assertTrue(mensagem.startswith("Funcionou em "), mensagem)
        # 17:56:26 UTC = 14:56:26 em Brasília; o certificado da TSA vence em 02/02/2040 19:44 UTC
        self.assertIn("carimbo de Free TSA (www.freetsa.org) com o horário 20/11/2026 14:56:26",
                      mensagem)
        self.assertIn("válido até 02/02/2040", mensagem)

    def test_carimbo_de_outro_pedido_e_recusado(self):
        self.patch(type(self.empresa), "_gz_tsa_pedido_de_teste",
                   lambda empresa: (DIGEST_GRAVADO, NONCE_GRAVADO + 1))
        self.assertIn("é de outro pedido", self._testar(_resposta_gravada()))

    def test_carimbo_de_outro_documento_e_recusado(self):
        self.patch(type(self.empresa), "_gz_tsa_pedido_de_teste",
                   lambda empresa: (hashlib.sha256(b"outro").digest(), NONCE_GRAVADO))
        self.assertIn("é de outro documento", self._testar(_resposta_gravada()))

    def test_assinatura_adulterada_e_recusada(self):
        from asn1crypto import core, tsp
        resposta = tsp.TimeStampResp.load(_resposta_gravada())
        assinante = resposta["time_stamp_token"]["content"]["signer_infos"][0]
        assinatura = bytearray(assinante["signature"].native)
        assinatura[-1] ^= 0x01
        assinante["signature"] = core.OctetString(bytes(assinatura))
        mensagem = self._testar(resposta.dump(force=True))
        self.assertTrue(mensagem.startswith("Falhou em "), mensagem)
        self.assertIn("assinatura do carimbo não confere", mensagem)

    def test_recusa_do_servidor(self):
        from asn1crypto import tsp
        # a recusa da RFC 3161: SEQUENCE { PKIStatusInfo } — sem o carimbo
        situacao = tsp.PKIStatusInfo({"status": "rejection",
                                      "status_string": ["bad request"]}).dump()
        recusa = b"\x30" + bytes([len(situacao)]) + situacao
        self.assertIn("recusou o pedido (bad request)", self._testar(recusa))

    def test_servidor_fora_do_ar(self):
        mensagem = self._testar(erro=requests.ConnectionError("sem rota"))
        self.assertIn("não respondeu (ConnectionError)", mensagem)

    def test_lixo_nao_e_carimbo(self):
        self.assertIn("não é um carimbo do tempo", self._testar(b"<html>erro</html>"))

    def test_so_o_administrador_testa(self):
        usuario = new_test_user(self.env, login="carimbo_gestor",
                                groups="base.group_user,base.group_erp_manager",
                                company_ids=[(6, 0, [self.empresa.id])],
                                company_id=self.empresa.id)
        with self.assertRaises(AccessError):
            self.empresa.with_user(usuario).action_gz_testar_carimbo()


@tagged("post_install", "-at_install", "gz_sign", "gz_up_carimbo")
class TestCarimboNoSelo(TransactionCase):
    """O selo com o carimbo do tempo (precisa do pyHanko; sem ele, PULA dizendo por quê)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_whatsapp.modo_envio", "normal")
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        cnpj = gz_cnpj_teste("64888999", "0001")
        cls.empresa = cls.env["res.company"].create({
            "name": "Carimbo Selo", "vat": cnpj, "phone": "(48) 3431-0099",
            "email": "carimbo.selo@example.com"})
        pfx, _titular = gz_pfx_teste("CONVSUL CARIMBO", cnpj, "senha-carimbo")
        cls.empresa.write({"gz_cert_arquivo": base64.b64encode(pfx),
                           "gz_cert_senha": "senha-carimbo"})
        cls.empresa.action_gz_validar_certificado()

    def setUp(self):
        super().setUp()
        if not gz_pyhanko_no_servidor():
            self.skipTest("pyHanko não está instalado no servidor de teste: sem ele não há selo "
                          "nem carimbo (a configuração e o teste do carimbo são cobertos acima).")
        carimbo._gz_tsa_zerar_estado()
        self.patch(carimbo, "TSA_INTERVALO_S", 0)
        self.patch(carimbo, "TSA_ESPERA_REPETIR_S", 0)
        self.chamadas = []
        self.falhar = 0          # quantas chamadas ao carimbador falham antes de funcionar
        self.tsa = _tsa_local()
        teste = self

        def carimbador(empresa, endereco):
            teste.chamadas.append(endereco)
            if len(teste.chamadas) <= teste.falhar:
                raise ConnectionError("servidor de carimbo fora do ar (teste)")
            return teste.tsa
        self.patch(type(self.empresa), "_gz_tsa_carimbador", carimbador)
        self.patch(type(self.empresa), "_gz_tsa_rede_permitida", lambda empresa: True)

    def _assinar(self, nome="Titular Carimbo"):
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Termo do carimbo")),
            "documento_nome": "termo.pdf", "assunto": "Termo carimbo",
            "company_id": self.empresa.id,
            "signatario_ids": [(0, 0, {"nome": nome, "email": "titular.carimbo@example.com"})]})
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite=nome)
        self.assertEqual(pedido.state, "assinado")
        return pedido

    def _notas(self, pedido):
        return " | ".join(pedido.message_ids.mapped(lambda m: str(m.body or "")))

    def _carimbo_no_pdf(self, pedido):
        return carimbo.gz_sign_carimbo_do_pdf(base64.b64decode(pedido.documento_assinado))

    def test_selo_sai_com_o_carimbo_do_freetsa(self):
        antes = datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(seconds=5)
        pedido = self._assinar()
        self.assertEqual(self.chamadas, ["https://freetsa.org/tsr"])
        self.assertTrue(pedido.selado)
        momento, autoridade = self._carimbo_no_pdf(pedido)
        self.assertTrue(momento and momento >= antes, "o carimbo está DENTRO do PDF selado")
        self.assertEqual(autoridade, "Carimbo Teste (tsa.teste)")
        self.assertEqual(pedido.carimbo_tempo_em, momento.replace(microsecond=0))
        self.assertEqual(pedido.carimbo_tempo_servidor, "Carimbo Teste (tsa.teste)")
        self.assertNotIn("sem carimbo", self._notas(pedido))
        self.assertEqual(pedido.documento_assinado_hash, hashlib.sha256(
            base64.b64decode(pedido.documento_assinado)).hexdigest())

    def test_segunda_tentativa_carimba(self):
        self.falhar = 1
        pedido = self._assinar()
        self.assertEqual(len(self.chamadas), 2)
        self.assertTrue(pedido.carimbo_tempo_em)
        self.assertNotIn("sem carimbo", self._notas(pedido))

    def test_servidor_fora_sela_sem_carimbo_com_nota_e_disjuntor(self):
        self.falhar = 99
        pedido = self._assinar()
        self.assertEqual(len(self.chamadas), 2, "duas tentativas, não mais")
        self.assertTrue(pedido.selado, "sem carimbo, o selo da empresa sai assim mesmo")
        self.assertFalse(pedido.carimbo_tempo_em)
        self.assertEqual(self._carimbo_no_pdf(pedido), (False, ""))
        self.assertIn("Selado sem carimbo do tempo: o servidor FreeTSA (freetsa.org) não "
                      "respondeu (2 tentativas)", self._notas(pedido))
        # disjuntor aberto: a assinatura seguinte não espera pelo servidor fora do ar
        outro = self._assinar("Outro Titular")
        self.assertEqual(len(self.chamadas), 2, "o servidor não foi chamado de novo")
        self.assertTrue(outro.selado)
        self.assertIn("falhou nos últimos minutos e não foi chamado de novo agora",
                      self._notas(outro))

    def test_sem_carimbo_configurado(self):
        self.empresa.gz_tsa_servico = "nenhum"
        pedido = self._assinar()
        self.assertEqual(self.chamadas, [])
        self.assertTrue(pedido.selado)
        self.assertFalse(pedido.carimbo_tempo_em)
        self.assertNotIn("sem carimbo", self._notas(pedido))

    def test_em_teste_nenhum_servidor_de_fora_e_chamado(self):
        self.patch(type(self.empresa), "_gz_tsa_rede_permitida",
                   carimbo.ResCompanyCarimbo._gz_tsa_rede_permitida)
        pedido = self._assinar()
        self.assertEqual(self.chamadas, [])
        self.assertTrue(pedido.selado)

    def test_carimbo_do_pedido_nao_se_grava_a_mao(self):
        pedido = self._assinar()
        with self.assertRaisesRegex(UserError, "só são gravados"):
            pedido.with_user(self.env.ref("base.user_admin")).write(
                {"carimbo_tempo_em": "2020-01-01 00:00:00"})


@tagged("post_install", "-at_install", "gz_sign", "gz_up_carimbo")
class TestCarimboNaVerificacao(HttpCase):
    """A página pública mostra o carimbo do tempo do documento (sem precisar do pyHanko)."""

    def test_pagina_publica_mostra_o_carimbo(self):
        empresa = self.env["res.company"].create({"name": "Carimbo Página"})
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Termo da página")),
            "documento_nome": "termo.pdf", "assunto": "Termo página", "company_id": empresa.id,
            "signatario_ids": [(0, 0, {"nome": "Titular Página",
                                       "email": "titular.pagina@example.com"})]})
        pedido.sudo().write({"codigo_verificacao": "CARIMBO2011PAG",
                             "carimbo_tempo_em": "2026-11-20 17:56:26",
                             "carimbo_tempo_servidor": "Free TSA (www.freetsa.org)"})
        html = self.url_open("/gz/verificar/CARIMBO2011PAG").text
        self.assertIn("Carimbo do tempo", html)
        self.assertIn("20/11/2026 14:56:26", html)
        self.assertIn("atestado por Free TSA (www.freetsa.org)", html)
        pedido.sudo().write({"carimbo_tempo_em": False, "carimbo_tempo_servidor": False})
        self.assertNotIn("atestado por", self.url_open("/gz/verificar/CARIMBO2011PAG").text)
