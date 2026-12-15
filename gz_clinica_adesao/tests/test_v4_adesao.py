# -*- coding: utf-8 -*-
"""Lote V4-ADESAO (conselho V3, aprovado pelo dono em 09/11 19:04) — a parte do `gz_clinica_adesao`
que não está no `test_0811_rfam.py` (o PRD-1, "Registrar para o gestor" sem responsável, está lá):

* ENG-05: o vendedor do CRM muda o telefone/e-mail de uma oportunidade ligada a um titular — a
  oportunidade guarda o número dela e o cadastro não muda (antes: a trava do núcleo recusava o
  `write` do lead, `crm.lead._inverse_phone` → `res.partner.write`). O contato → lead segue como no
  Odoo, e o contato que não é titular continua recebendo o telefone do lead.
* ENG-04: a regra do O7 num lugar só — `_gz_contato_da_correcao(..., simular=True)` é a prévia da
  área: as mesmas recusas, o mesmo resultado, e nada gravado (o aviso do celular compartilhado só
  vai aos alertas quando a correção grava).

Vermelho no 9bc29f6: ENG-05 → UserError da trava ("Atualizar contato"); ENG-04 → TypeError
(`simular` não existia).
"""
import re

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_contato_adesao import ANTIGO, NOVO, _Contato
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


@tagged("post_install", "-at_install", "gz_v4_adesao", "gz_clinica_adesao")
class TestV4Adesao(_Contato, GzClinicaTestCase):

    # ── ENG-05 ─────────────────────────────────────────────────────────
    def _vendedor(self):
        return new_test_user(self.env, login="vendedor_v4",
                             groups="base.group_user,sales_team.group_sale_salesman")

    def test_eng05_oportunidade_de_titular_guarda_o_numero_dela(self):
        self.assertTrue(self.titular.gz_contato_protegido)
        vendedor = self._vendedor()
        lead = self.env["crm.lead"].create({
            "name": "Oportunidade V4", "type": "opportunity", "partner_id": self.titular.id,
            "user_id": vendedor.id})
        # contato → lead: como no Odoo (o vendedor escolhe o contato e o telefone vem)
        self.assertEqual(_digitos(lead.phone)[-11:], ANTIGO)
        lead.with_user(vendedor).write({"phone": "+55 48 98877-6655",
                                        "email_from": "vendedor.v4@gmail.com"})
        self.assertEqual(_digitos(lead.phone)[-11:], NOVO, "a oportunidade guarda o número dela")
        self.assertEqual(lead.email_from, "vendedor.v4@gmail.com")
        self.titular.invalidate_recordset(["phone", "email"])
        self.assertEqual(_digitos(self.titular.phone)[-11:], ANTIGO, "o cadastro não muda")
        self.assertFalse(self.titular.email)
        # a faixa "o contato será atualizado" do formulário não promete o que não acontece
        self.assertFalse(lead.partner_phone_update)
        self.assertFalse(lead.partner_email_update)
        # nasce já com outro número, ligada ao titular: também grava
        outra = self.env["crm.lead"].with_user(vendedor).create({
            "name": "Oportunidade V4 (2)", "type": "opportunity",
            "partner_id": self.titular.id, "phone": "+55 48 98877-6655",
            "user_id": vendedor.id})
        self.assertEqual(_digitos(outra.phone)[-11:], NOVO)
        self.assertEqual(_digitos(self.titular.phone)[-11:], ANTIGO)

    def test_eng05_contato_que_nao_e_titular_segue_o_odoo(self):
        avulso = self.env["res.partner"].create({"name": "Avulso V4",
                                                 "phone": "+55 48 99111-0000"})
        self.assertFalse(avulso.gz_contato_protegido)
        vendedor = self._vendedor()
        lead = self.env["crm.lead"].create({
            "name": "Oportunidade avulsa V4", "type": "opportunity", "partner_id": avulso.id,
            "user_id": vendedor.id})
        lead.with_user(vendedor).write({"phone": "+55 48 99111-2222"})
        self.assertEqual(_digitos(avulso.phone)[-11:], "48991112222",
                         "fora do titular, o CRM do Odoo copia o telefone ao contato")

    # ── ENG-04 ─────────────────────────────────────────────────────────
    def test_eng04_previa_e_gravacao_pela_mesma_regra(self):
        cadastro = self._pedido(tipo="cadastro")
        self.env["res.partner"].create({"name": "Ana Clara Souza", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "phone": "+55 48 99666-4321"})
        # a prévia (simular): o mesmo resultado, e nada nos alertas do pedido
        previa = cadastro._gz_contato_da_correcao(None, "(48) 99666-4321", self.admin,
                                                  simular=True)
        self.assertEqual(previa, {"celular": "48996664321"})
        self.assertNotIn("Ana", cadastro.alertas or "", "a prévia não deixa o aviso")
        # o formato da área: celular em branco e `vals_titular` None = nada muda
        self.assertEqual(cadastro._gz_contato_da_correcao(None, "  ", self.admin, simular=True),
                         {})
        self.assertEqual(cadastro._gz_contato_da_correcao(None, ANTIGO, self.admin,
                                                          simular=True), {})
        # as mesmas recusas
        equipe = new_test_user(self.env, login="v4_equipe_o7", groups="base.group_user")
        equipe.partner_id.phone = "+55 48 99555-1234"
        with self.assertRaisesRegex(UserError, "equipe"):
            cadastro._gz_contato_da_correcao(None, "48995551234", self.admin, simular=True)
        with self.assertRaisesRegex(UserError, "e-mail é de um usuário do sistema"):
            cadastro._gz_contato_da_correcao({"t_email": equipe.login}, None, self.admin,
                                             simular=True)
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            self._pedido()._gz_contato_da_correcao(None, NOVO, self.admin, simular=True)
        self.assertNotIn("Ana", cadastro.alertas or "")
        # a gravação (sem simular): o mesmo resultado, e o aviso vai à conferência
        self.assertEqual(cadastro._gz_contato_da_correcao({}, "48996664321", self.admin), previa)
        self.assertIn("Ana", cadastro.alertas or "")
