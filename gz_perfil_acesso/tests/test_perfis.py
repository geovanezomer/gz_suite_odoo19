# -*- coding: utf-8 -*-
"""Perfis de acesso e visibilidade da Clínica. Rodar: --test-tags gz_perfil_acesso"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

FUNCOES = ("group_recepcao", "group_enfermagem", "group_medico",
           "group_dentista", "group_gestor", "group_configuracao")


@tagged("post_install", "-at_install", "gz_perfil_acesso")
class TestPerfis(TransactionCase):

    def _usuario(self, *grupos):
        return self.env["res.users"].create({
            "name": "Perfil %s" % "-".join(grupos),
            "login": "perfil_%s_t" % "_".join(grupos),
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id] + [
                self.env.ref(g).id for g in grupos])]})

    def test_toda_funcao_da_clinica_ve_o_icone(self):
        """26/09/2026: o assistente da clínica dá só a função; sem isto a
        recepcionista não via nem o ícone da Clínica."""
        raiz = self.env.ref("gz_clinica.menu_clinica_root")
        for funcao in FUNCOES:
            usuario = self._usuario("gz_clinica.%s" % funcao)
            self.assertTrue(usuario.has_group("gz_perfil_acesso.group_ver_clinica"),
                            funcao)
            visiveis = self.env["ir.ui.menu"].with_user(
                usuario)._visible_menu_ids()
            self.assertIn(raiz.id, visiveis, funcao)

    def test_perfil_clinica_da_a_visibilidade(self):
        usuario = self._usuario("gz_perfil_acesso.perfil_clinica")
        self.assertTrue(usuario.has_group("gz_perfil_acesso.group_ver_clinica"))

    def test_sem_funcao_nao_ve_a_clinica(self):
        usuario = self._usuario()
        self.assertFalse(usuario.has_group("gz_perfil_acesso.group_ver_clinica"))

    def test_perfil_nao_pode_ter_privilegio(self):
        """Perfil com privilégio vira seleção exclusiva e deixa de acumular."""
        privilegio = self.env["res.groups.privilege"].search([], limit=1)
        if not privilegio:
            self.skipTest("Nenhum privilégio nesta base.")
        with self.assertRaises(ValidationError):
            self.env["res.groups"].create({
                "name": "Perfil com privilégio", "gz_e_perfil": True,
                "privilege_id": privilegio.id})

    # ── Perfil Marketing (03/10/2026) ─────────────────────────────────
    def _ve(self, usuario, *menus):
        visiveis = self.env["ir.ui.menu"].with_user(usuario)._visible_menu_ids()
        return {m: self.env.ref(m).id in visiveis for m in menus}

    def test_marketing_ve_so_crm_contratos_e_assinaturas(self):
        """O Willian (LW Marketing): CRM, Contratos e Assinaturas, e nada
        mais — o CRM exige o grupo de vendedor, mas o menu Vendas fica
        escondido."""
        usuario = self._usuario("gz_perfil_acesso.perfil_marketing")
        ve = self._ve(usuario, "crm.crm_menu_root", "gz_contratos.menu_gz_contratos_root",
                      "gz_sign.menu_gz_sign_root", "sale.sale_menu_root",
                      "gz_clinica.menu_clinica_root", "website.menu_website_configuration")
        self.assertTrue(ve["crm.crm_menu_root"])
        self.assertTrue(ve["gz_contratos.menu_gz_contratos_root"])
        self.assertTrue(ve["gz_sign.menu_gz_sign_root"])
        self.assertFalse(ve["sale.sale_menu_root"], "Vendas escondido, apesar do grupo de vendedor")
        self.assertFalse(ve["gz_clinica.menu_clinica_root"])
        self.assertFalse(ve["website.menu_website_configuration"])
        self.assertFalse(usuario.has_group("gz_contratos.group_gz_contrato_manager"),
                         "usa contratos, mas não mexe nos modelos")

    def test_comercial_e_administrador_de_vendas_continuam_vendo_vendas(self):
        comercial = self._usuario("gz_perfil_acesso.perfil_comercial")
        self.assertTrue(self._ve(comercial, "sale.sale_menu_root")["sale.sale_menu_root"])
        gestor = self._usuario("sales_team.group_sale_manager")
        self.assertTrue(self._ve(gestor, "sale.sale_menu_root")["sale.sale_menu_root"],
                        "Geovane e Nicolas (administradores de Vendas) não perdem o menu")
