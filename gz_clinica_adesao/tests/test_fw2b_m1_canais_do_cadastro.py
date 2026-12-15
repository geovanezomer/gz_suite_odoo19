# -*- coding: utf-8 -*-
"""FW2b (22/10/2026), FW2-M1 da auditoria de segurança da FW2 (conselho: opção a).

CPF que JÁ tem cadastro: o código vai SÓ aos canais DO CADASTRO (o WhatsApp do celular cadastrado e
o e-mail cadastrado, se houver), nunca a um e-mail digitado na hora. Contra a `fw2`: com o cadastro
SEM e-mail, o código ia ao WhatsApp do titular E ao e-mail digitado — quem só sabia o CPF digitava o
próprio e-mail, lia o código nele e assinava a inclusão no nome do titular, com a prova dizendo
"WhatsApp e e-mail" e o celular do titular "confirmado".
"""
import re

from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import contato_de_teste

from .test_fw2_codigo_canais import TEMPO_ESGOTADO, _Fw2
from .test_m2_funil_curto import DEP

CPF_TITULAR = "529.982.247-25"
ATACANTE = "quem.so.sabe.o.cpf@gmail.com"
SEM_ENVIO = ("Não conseguimos enviar o código agora. Procure a recepção da sua unidade ou tente "
             "mais tarde.")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw2b")
class TestFw2bCanaisDoCadastro(_Fw2, HttpCase):

    def _adesao_por_cpf(self):
        return self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", "52998224725")],
                                                           order="id desc", limit=1)

    def _para(self, email):
        return self.env["mail.mail"].sudo().search([("email_to", "=", email),
                                                    ("subject", "=", "Seu código de acesso Convsul")])

    def test_ataque_cpf_com_cadastro_sem_email(self):
        """O ataque da auditoria: o e-mail digitado não recebe o código; só o WhatsApp do
        cadastro, e a prova diz só ele."""
        contato_de_teste(self.titular, email=False)
        r = self._identificar(CPF_TITULAR)
        self.assertTrue(r["encontrado"])
        c = self._rpc("/adesao/api/celular", email=ATACANTE)
        self.assertTrue(c["ok"], c)
        adesao = self._adesao_por_cpf()
        self.assertFalse(self._para(ATACANTE), "o e-mail digitado NÃO recebe o código")
        self.assertFalse(self._emails(adesao))
        self.assertEqual(c["situacao"], "so_whatsapp")
        self.assertNotIn("q•••", c["aviso"])
        self.assertNotIn("e-mail", adesao.codigo_canais)
        self.assertFalse(adesao.email_codigo)
        self.assertEqual(self.enviados[-1][0][-4:], "7766", "o celular DO CADASTRO")
        self.assertEqual(adesao.t_email, ATACANTE, "continua o e-mail do pedido (conferido)")
        self.assertIn("NÃO foi para ele", adesao.alertas)
        self.assertFalse(self.titular.email, "o digitado não entra no cadastro antes da aprovação")
        # quem tem o celular do cadastro segue, e a prova diz só o WhatsApp
        codigo = self._codigo_do_whatsapp()
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=codigo)["ok"])
        enviado = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertTrue(enviado["ok"], enviado)
        adesao.invalidate_recordset()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        self.assertTrue(self._assinar()["ok"])
        signatario = adesao.contrato_id.request_id.signatario_ids.filtered(
            lambda s: s.state == "assinado").sudo()
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp")
        self.assertFalse(signatario.autenticacao_previa_email)
        self.assertNotIn("e-mail", signatario.autenticacao_previa_canais or "")

    def test_cadastro_sem_email_e_whatsapp_fora_procure_a_recepcao(self):
        contato_de_teste(self.titular, email=False)
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar(CPF_TITULAR)
        c = self._rpc("/adesao/api/celular", email=ATACANTE)
        self.assertFalse(c["ok"])
        self.assertEqual(c["erro"], SEM_ENVIO)
        self.assertFalse(self._para(ATACANTE))
        self.assertFalse(self._adesao_por_cpf().codigo_hash, "o código não vale")

    def test_cadastro_com_email_e_whatsapp_fora_vai_so_ao_email_do_cadastro(self):
        contato_de_teste(self.titular, email="marina.cadastro@hotmail.com")
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar(CPF_TITULAR)
        c = self._rpc("/adesao/api/celular", email=ATACANTE)
        self.assertTrue(c["ok"], c)
        self.assertEqual(c["situacao"], "so_email")
        self.assertTrue(self._para("marina.cadastro@hotmail.com"))
        self.assertFalse(self._para(ATACANTE))

    def test_troca_de_celular_o_codigo_so_vai_ao_celular_informado(self):
        """'Não tenho mais esse número': o celular informado prova só o próprio número (o termo
        espera a equipe confirmar a troca); nenhum e-mail recebe o código — nem o digitado, nem o
        do cadastro (a prova não diz que um canal do cadastro foi usado)."""
        contato_de_teste(self.titular, email="marina.cadastro@hotmail.com")
        self._identificar(CPF_TITULAR)
        c = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=ATACANTE)
        self.assertTrue(c["ok"], c)
        self.assertEqual(c["situacao"], "so_whatsapp")
        self.assertFalse(self._para(ATACANTE))
        self.assertFalse(self._para("marina.cadastro@hotmail.com"))
        self.assertEqual(self.enviados[-1][0][-4:], "4567")
        self.assertTrue(self._adesao_por_cpf().troca_celular)

    def test_cpf_novo_continua_celular_e_email_digitados(self):
        self._identificar()
        c = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email="maria.fw2@gmail.com")
        self.assertEqual(c["situacao"], "ambos")
        self.assertTrue(self._para("maria.fw2@gmail.com"))

    def _codigo_do_whatsapp(self):
        return re.search(r"(?<!\d)(\d{6})(?!\d)", self.enviados[-1][1]).group(1)
