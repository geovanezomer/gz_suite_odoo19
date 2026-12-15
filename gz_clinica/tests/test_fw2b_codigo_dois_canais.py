# -*- coding: utf-8 -*-
"""FW2b (22/10/2026): o código do ACEITE do contrato e o código de ACESSO do app também pelos dois
canais.

Decisão do dono: "o código da assinatura tem SEMPRE que ser enviado por e-mail também" — o mesmo
código pelo e-mail do cadastro (primeiro, na hora) e pelo WhatsApp (espera curta, disjuntor), o aviso
para a recepção, a evidência de cada canal (mascarada) e teto. Contra a `fw2`: o aceite ia só pelo
WhatsApp e recusava quando ele falhava; o acesso mandava o WhatsApp (15 s) e só depois o e-mail.
"""
import re
from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase

TEMPO_ESGOTADO = requests.exceptions.ReadTimeout("Read timed out. (read timeout=3)")
ASSUNTO = "Seu código de acesso Convsul"


class _Base(GzClinicaTestCase):

    def setUp(self):
        super().setUp()
        # Obra 2811 (F3.1): o aceite por código está congelado (o servidor recusa). Estes testes
        # cobrem o código congelado até a remoção: descongelam.
        self.startPatcher(patch("odoo.addons.gz_clinica.models.aceite_contrato.ACEITE_POR_CODIGO_CONGELADO", False))
        ICP = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_whatsapp.modo_envio", "normal"), ("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0"), ("wl.provider_type", "evolution"),
                             ("wl.evolution_url", "http://evolution.invalid"),
                             ("wl.evolution_key", "chave"), ("wl.evolution_instance", "convsul")):
            ICP.set_param(chave, valor)

    def _emails(self, para):
        return self.env["mail.mail"].sudo().search([("email_to", "=", para),
                                                    ("subject", "=", ASSUNTO)], order="id")

    @staticmethod
    def _codigo(texto):
        return re.search(r"(?<!\d)(\d{6})(?!\d)", texto).group(1)


@tagged("post_install", "-at_install", "gz_up_fw2b")
class TestFw2bAceite(_Base):

    def _titular(self, email="ana.titular@gmail.com"):
        convenio = self.env["res.partner"].create({
            "name": "Coop (aceite FW2b)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano aceite FW2b", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        # obra 0811 (ENG-CONTATO-8): o código vai ao celular do CADASTRO
        paciente = self._gz_paciente("Titular aceite FW2b", phone="48999990077")
        paciente.email = email
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-FW2B"})

    def _enviar(self, vinculo, resposta):
        enviados = []

        def ponte(registro, telefone, texto):
            enviados.append(texto)
            return dict(resposta) if isinstance(resposta, dict) else resposta
        with patch.object(type(vinculo), "_gz_enviar_codigo_aceite", ponte):
            aviso = vinculo.gz_enviar_codigo_aceite()
        return aviso, enviados

    def test_mesmo_codigo_pelos_dois_canais_e_o_aviso(self):
        vinculo = self._titular()
        aviso, enviados = self._enviar(vinculo, {"status": "sent"})
        self.assertEqual(aviso, "Código enviado ao WhatsApp +55 (48) 99999-0077 e ao e-mail "
                                "ana.titular@gmail.com.")  # equipe: inteiros (27/10/2026)
        [email] = self._emails("ana.titular@gmail.com")
        self.assertIn(self._codigo(enviados[0]), str(email.body_html), "o MESMO código")
        self.assertIn("Não compartilhe", str(email.body_html))
        self.assertIn("WhatsApp +55 (48) 99999-0077: aceito pelo provedor", vinculo.aceite_codigo_canais)
        vinculo.gz_confirmar_codigo_aceite(self._codigo(enviados[0]))
        # obra 0811: Q12 (os dois canais → "codigo") e CD-2 (o destino só o administrador lê)
        self.assertEqual(vinculo.aceite_metodo, "codigo")
        self.assertIn("e-mail ana.titular@gmail.com: aceito pelo servidor de e-mail",
                      vinculo.sudo().aceite_evidencia_contato)
        self.assertNotIn("ana.titular", vinculo.aceite_evidencia, "contato fora da prova legível")

    def test_whatsapp_indisponivel_o_email_leva_e_o_aceite_e_por_email(self):
        vinculo = self._titular()
        aviso, enviados = self._enviar(vinculo, {"status": "failed", "indisponivel": True,
                                                 "error": "WhatsApp indisponível agora"})
        self.assertIn("indisponível ou sobrecarregado", aviso)
        self.assertIn("ana.titular@gmail.com", aviso)
        vinculo.gz_confirmar_codigo_aceite(self._codigo(enviados[0]))
        self.assertEqual(vinculo.aceite_metodo, "email", "o celular não foi provado")
        self.assertIn("NÃO aceito (WhatsApp indisponível)",
                      vinculo.sudo().aceite_evidencia_contato)

    def test_ponte_que_recusa_nao_derruba(self):
        """A ponte antiga recusava (UserError) quando o WhatsApp falhava; o e-mail leva o código."""
        vinculo = self._titular()

        def recusa(registro, telefone, texto):
            raise UserError("O código não foi enviado: o provedor recusou o envio.")
        with patch.object(type(vinculo), "_gz_enviar_codigo_aceite", recusa):
            aviso = vinculo.gz_enviar_codigo_aceite()
        self.assertIn("ana.titular@gmail.com", aviso)
        self.assertTrue(self._emails("ana.titular@gmail.com"))

    def test_os_dois_falharam(self):
        vinculo = self._titular(email=False)
        with self.assertRaisesRegex(UserError, "falharam"):
            self._enviar(vinculo, {"status": "failed", "indisponivel": True})
        with self.assertRaisesRegex(UserError, "Nenhum código"):
            vinculo.gz_confirmar_codigo_aceite("123456")

    def test_duplo_clique_um_codigo_so_e_teto_do_dia(self):
        vinculo = self._titular()
        primeiro, enviados = self._enviar(vinculo, {"status": "sent"})
        segundo, mais = self._enviar(vinculo, {"status": "sent"})
        self.assertEqual(segundo, primeiro)
        self.assertFalse(mais, "o segundo clique não mandou outro código")
        self.assertEqual(len(self._emails("ana.titular@gmail.com")), 1)
        vinculo.sudo().aceite_codigo_envios = 5
        vinculo.sudo().aceite_codigo_enviado_em = False
        with self.assertRaisesRegex(UserError, "Limite de códigos do aceite"):
            self._enviar(vinculo, {"status": "sent"})

    def test_email_de_alguem_da_equipe_nao_recebe(self):
        self.env["res.users"].create({"name": "Recepção FW2b", "login": "rec.fw2b@gmail.com",
                                      "email": "rec.fw2b@gmail.com"})
        vinculo = self._titular(email="rec.fw2b@gmail.com")
        aviso, _enviados = self._enviar(vinculo, {"status": "sent"})
        self.assertFalse(self._emails("rec.fw2b@gmail.com"))
        self.assertIn("+55 (48) 99999-0077", aviso)

    def test_assistente_mostra_o_aviso(self):
        vinculo = self._titular()
        assistente = self.env["gz.clinica.aceite.wizard"].create({
            "vinculo_id": vinculo.id, "metodo": "whatsapp"})
        with patch.object(type(vinculo), "_gz_enviar_codigo_aceite",
                          lambda *a, **k: {"status": "sent"}):
            assistente.action_enviar_codigo()
        self.assertTrue(assistente.codigo_enviado)
        self.assertIn("ana.titular@gmail.com", assistente.aviso_codigo)
        # obra 2811 (F3.1): o assistente não mostra mais o código (o aviso fica no modelo)
        self.assertNotIn("aviso_codigo", self.env.ref("gz_clinica.view_gz_aceite_wizard").arch)


@tagged("post_install", "-at_install", "gz_up_fw2b")
class TestFw2bAcesso(_Base):

    def _acesso(self, email="paulo.app@gmail.com", token="x"):
        if "wl.rate.limiter" not in self.env:
            self.skipTest("sem o Whats MKT")
        paciente = self.env["res.partner"].create({"name": "Paciente FW2b", "email": email,
                                                   "phone": "+55 48 99999-0066"})
        return self.env["gz.clinica.paciente.acesso"].sudo().create({
            "paciente_id": paciente.id, "token": token * 64, "codigo": "123456",
            "validade": "2099-01-01 00:00:00"})

    def _post(self, falha=None):
        resposta = MagicMock(status_code=201, content=b"{}")
        resposta.json.return_value = {"key": {"id": "X"}}
        return patch("requests.post", side_effect=falha, return_value=resposta)

    def test_email_primeiro_e_o_whatsapp_com_espera_curta(self):
        acesso = self._acesso()
        with self._post() as postar:
            resultado = acesso._gz_enviar_codigo("5548999990066", "123456")
        self.assertEqual(resultado["situacao"], "ambos")
        [email] = self._emails("paulo.app@gmail.com")
        self.assertIn("123456", str(email.body_html))
        self.assertNotIn("123456", email.subject)
        self.assertEqual(postar.call_args.kwargs["timeout"], (2, 3))
        self.assertIn("WhatsApp +55 (48) 99999-0066: aceito pelo provedor", acesso.codigo_canais)

    def test_evolution_fora_disjuntor_e_o_email_leva(self):
        primeiro = self._acesso()
        segundo = self._acesso(email="outro.app@gmail.com", token="y")
        with self._post(falha=TEMPO_ESGOTADO) as postar:
            r1 = primeiro._gz_enviar_codigo("5548999990066", "123456")
            r2 = segundo._gz_enviar_codigo("5548999990067", "654321")
        self.assertEqual(postar.call_count, 1, "a 2ª nem foi à Evolution")
        self.assertEqual((r1["situacao"], r2["situacao"]), ("so_email", "so_email"))
        self.assertIn("NÃO aceito (WhatsApp indisponível)", segundo.codigo_canais)
        self.assertTrue(segundo.codigo, "o código vale: chegou pelo e-mail")

    def test_os_dois_falharam_o_email_fica_na_fila(self):
        acesso = self._acesso(email="sem.saida@gmail.com")
        with self._post(falha=TEMPO_ESGOTADO), patch(
                "odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal"
                "._gz_email_despachar", return_value={"ok": False, "fila": True, "erro": "fora"}):
            resultado = acesso._gz_enviar_codigo("5548999990066", "123456")
        self.assertEqual(resultado["situacao"], "nenhum")
        # fw2b.2: o código continua valendo e o e-mail FICA na fila (sai quando o SMTP voltar)
        [email] = self._emails("sem.saida@gmail.com")
        self.assertEqual(email.state, "outgoing")
        self.assertIn("123456", str(email.body_html))
        self.assertEqual(acesso.codigo, "123456")
        self.assertIn("NÃO aceito", acesso.codigo_canais)
