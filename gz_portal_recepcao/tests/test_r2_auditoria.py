# -*- coding: utf-8 -*-
"""Os achados da auditoria funcional do pr1 (R1 + P1) corrigidos na FR2:

* **R-1**: o assistente "Dar acesso à Gestão de Contratos" com a unidade FORA do seletor de empresas
  do administrador dava "Access Error" genérico em inglês. Agora conclui (as unidades marcadas
  valem); a unidade que o administrador não tem é dita em português.
* **R-2**: "Para conferir" mostrava o texto gravado "a pessoa vai enviar depois — use Pedir
  documento" com as fotos já recebidas. Os avisos da área vêm do ESTADO do pedido.

Vermelhos contra `pr1`: o assistente recusa (AccessError) e a etiqueta velha aparece."""
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged

from .comum import AREA, CenarioRecepcao

TEXTO_VELHO = ("Documentos pendentes: a pessoa vai enviar depois. Use \"Pedir documento\" para "
               "mandar o link pelo WhatsApp.")


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2Auditoria(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()
        cls.admin = new_test_user(
            cls.env, login="rc_admin_r2", groups="base.group_user,base.group_system",
            company_id=cls.u2.id, company_ids=[(6, 0, cls.unidades.ids)])

    # ── R-1 ────────────────────────────────────────────────────────────
    def test_assistente_com_a_unidade_fora_do_seletor(self):
        Assistente = self.env["gz.recepcao.dar.acesso"].with_user(self.admin).with_context(
            allowed_company_ids=[self.u2.id])          # só a BRV no seletor
        Assistente.create({"modo": "novo", "nome": "Rita Só ALF", "email": "rita.alf@exemplo.com",
                           "unidade_ids": [(6, 0, self.u1.ids)]}).action_aplicar()
        rita = self.env["res.users"].search([("login", "=", "rita.alf@exemplo.com")])
        self.assertTrue(rita._gz_rc_eh_recepcao())
        self.assertEqual(rita.company_ids, self.u1)
        # usuário portal que já existe, e tirar o acesso, também fora do seletor
        portal = new_test_user(self.env, login="rc_portal_r2", groups="base.group_portal",
                               company_id=self.u3.id, company_ids=[(6, 0, self.u3.ids)])
        Assistente.create({"modo": "existente", "usuario_id": portal.id,
                           "unidade_ids": [(6, 0, self.u3.ids)]}).action_aplicar()
        self.assertTrue(portal._gz_rc_eh_recepcao())
        Assistente.create({"acao": "tirar", "usuario_id": portal.id}).action_aplicar()
        self.assertFalse(portal._gz_rc_eh_recepcao())

    def test_assistente_explica_em_portugues_a_unidade_que_o_admin_nao_tem(self):
        outra = self.env["res.company"].create({"name": "Unidade Sem o Admin"})
        Assistente = self.env["gz.recepcao.dar.acesso"].with_user(self.admin)
        with self.assertRaisesRegex(UserError, "Você não tem acesso à unidade Unidade Sem o Admin"):
            Assistente.create({"modo": "novo", "nome": "Rosa Fora", "email": "rosa.fora@exemplo.com",
                               "unidade_ids": [(6, 0, outra.ids)]}).action_aplicar()

    # ── R-2 ────────────────────────────────────────────────────────────
    def test_etiqueta_pelo_estado_e_nao_pelo_texto_gravado(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"].sudo()
        pedido.write({"alertas": TEXTO_VELHO, "documentos_pendentes": False})
        self._entrar(self.recep[self.u1.id])
        lista = self.url_open(AREA + "?aba=conferir").text  # obra 0811 (D-V1)
        ficha = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        for html in (lista, ficha):
            self.assertNotIn("vai enviar depois", html)
        # FR15: a lista "Para conferir" tem também o assinado SEM fotos (pedido "documentos"), com
        # o "Faltam documentos" DELE; o pedido com as fotos não ganha esse aviso (a ficha é dele)
        self.assertNotIn("Faltam documentos", ficha)
        sem_fotos = self.dados[self.u1.id]["documentos"].sudo()
        self.assertIn(sem_fotos.name, lista)
        # o estado muda → o aviso aparece; volta → some
        pedido.write({"t_sem_email_motivo": "Idosa, não usa e-mail"})
        self.assertIn("Sem e-mail: Idosa, não usa e-mail", self.url_open(AREA + "?aba=conferir").text)
        consulta = self.env["gz.recepcao.consulta"]
        pedido.write({"foto_documento": False})
        self.assertTrue(any(a.startswith("Faltam documentos") for a in consulta._gz_alertas(pedido)))
        pedido.write({"termo_alerta": "recusado"})
        self.assertIn("O titular recusou o termo", consulta._gz_alertas(pedido))

    def test_aviso_da_uc_de_outro_titular_pelo_estado(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"].sudo()
        vinculo = self.dados[self.u1.id]["vinculo"]
        pedido.write({"t_uc": "".join(c for c in vinculo.numero_identificacao if c.isdigit())})
        vinculo.numero_identificacao = pedido.t_uc
        self.assertTrue(any("já é usada por outro titular" in a
                            for a in self.env["gz.recepcao.consulta"]._gz_alertas(pedido)))
