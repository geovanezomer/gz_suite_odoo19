# -*- coding: utf-8 -*-
"""FJ1 (20/10/2026, pacote 2010c): a ficha do contato abre para quem não é do RH.

**O defeito (F2-M1 / OBS-i1-1, `auditoria_funcional_1710b.md`).** O ``gz_profissionais_nomes``
("de quem é este CNPJ") está na ficha de TODO contato (``base.view_partner_form``). Era um compute
não armazenado que lia, COMO O USUÁRIO, o one2many ``gz_profissional_ids`` para ``hr.employee``
pelo ``gz_pj_partner_id`` — que é ``groups="hr.group_hr_user"``. Sem "Funcionários: Oficial",
ninguém abria a ficha de um contato existente: "Access Error — Failed to read field
res.partner.gz_profissional_ids".

**A correção (no dono do campo, sem ampliar acesso).** ``compute_sudo=True`` só no TEXTO (o nome
do profissional da PJ, que já aparece nas telas de comissão); o one2many cru passa a ser
``groups="hr.group_hr_user"`` como o seu inverso — o modelo de RH continua fechado.

Rodar: --test-tags gz_up_fj1
"""
from lxml import etree

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "gz_up_fj1")
class TestFJ1ProfissionalSemRH(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        empresa = cls.env.company

        def usuario(login, grupos):
            return new_test_user(cls.env, login=login, name=login.replace("_", " ").title(),
                                 groups=grupos, company_id=empresa.id,
                                 company_ids=[(6, 0, empresa.ids)])
        # Sem RH: o interno puro e quem edita contatos (a recepção da clínica tem este).
        cls.interno = usuario("fj1_interno_sem_rh", "base.group_user")
        cls.contatos = usuario("fj1_contatos_sem_rh",
                               "base.group_user,base.group_partner_manager")
        cls.rh = usuario("fj1_rh", "base.group_user,hr.group_hr_user")
        cls.pj = cls.env["res.partner"].create({"name": "Vitalis Participações FJ1 Ltda",
                                                "is_company": True})
        cls.emp = cls.env["hr.employee"].create({
            "name": "Dra. Renner FJ1", "company_id": empresa.id,
            "gz_pj_partner_id": cls.pj.id})

    def test_quem_nao_e_do_rh_le_o_nome_do_profissional_da_pj(self):
        """A regressão exata (falha contra a 19.0.22.1.1: AccessError)."""
        for usuario in (self.interno, self.contatos):
            with self.subTest(usuario=usuario.login):
                pj = self.pj.with_user(usuario)
                [valores] = pj.web_read({"gz_profissionais_nomes": {}})
                self.assertEqual(valores["gz_profissionais_nomes"], "Dra. Renner FJ1")

    def test_o_campo_continua_na_ficha_e_a_ficha_abre(self):
        """Como o navegador: o ``arch`` da ficha (do usuário) tem o campo, e o ``web_read`` dele
        e de ``vat`` (a âncora) não dá AccessError."""
        for usuario in (self.interno, self.contatos):
            with self.subTest(usuario=usuario.login):
                pj = self.pj.with_user(usuario)
                arch = etree.fromstring(pj.get_views([(False, "form")])["views"]["form"]["arch"])
                self.assertTrue(arch.xpath("//field[@name='gz_profissionais_nomes']"))
                self.assertFalse(arch.xpath("//field[@name='gz_profissional_ids']"),
                                 "o one2many cru não vai à ficha de quem não é do RH")
                pj.web_read({"gz_profissionais_nomes": {}, "vat": {}, "name": {}})

    def test_editar_o_contato_sem_rh_nao_esbarra_no_campo(self):
        """O onchange da ficha (o "Ativo" da linha, o "Duplicar") recalcula o campo: sem RH, sem
        erro."""
        pj = self.pj.with_user(self.contatos)
        resultado = pj.onchange({"comment": "<p>conferido</p>"}, ["comment"],
                                {"comment": {}, "gz_profissionais_nomes": {}})
        self.assertIsInstance(resultado, dict)

    def test_o_modelo_de_rh_continua_fechado(self):
        """Só o texto passa: o one2many e o funcionário seguem do RH."""
        pj = self.pj.with_user(self.interno)
        self.assertNotIn("gz_profissional_ids", pj.fields_get())
        with self.assertRaises(AccessError):
            pj.read(["gz_profissional_ids"])
        with self.assertRaises(AccessError):
            self.emp.with_user(self.interno).read(["gz_pj_partner_id"])
        # O RH continua vendo os funcionários da PJ.
        self.assertEqual(self.pj.with_user(self.rh).gz_profissional_ids, self.emp)
