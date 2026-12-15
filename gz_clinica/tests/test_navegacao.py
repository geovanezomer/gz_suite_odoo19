# -*- coding: utf-8 -*-
"""Navegação por departamento (26/09/2026). Rodar: --test-tags gz_navegacao

Usa o mecanismo REAL do Odoo (_visible_menu_ids) e exige a cadeia inteira
até a raiz: submenu visível com pai invisível é o defeito que existia —
a enfermagem não via a triagem."""
from odoo.tests import TransactionCase, tagged

from ..wizard.perfil_acesso_wizard import PERFIS

ESPERADO = {
    "recepcao": (["menu_recepcao_agendar", "menu_recepcao_pacientes",
                  "menu_sala_espera"],
                 ["menu_triagem_aguardando", "menu_consultorio_meus_atendimentos"]),
    "enfermagem": (["menu_triagem_aguardando", "menu_sala_espera"],
                   ["menu_recepcao_agendar", "menu_consultorio_meus_atendimentos"]),
    "medico": (["menu_consultorio_meus_atendimentos", "menu_consultorio_pacientes",
                "menu_consultorio_catalogo_exames", "menu_sala_espera"],
               ["menu_odonto_meus_atendimentos", "menu_recepcao_agendar"]),
    "dentista": (["menu_odonto_meus_atendimentos", "menu_odonto_planos",
                  "menu_odonto_catalogo_exames", "menu_sala_espera"],
                 ["menu_consultorio_meus_atendimentos", "menu_recepcao_agendar"]),
}


@tagged("post_install", "-at_install", "gz_navegacao")
class TestNavegacao(TransactionCase):

    def _usuario(self, perfil):
        usuario = self.env["res.users"].create({
            "name": "Nav %s" % perfil, "login": "nav_%s_t" % perfil,
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        self.env["gz.clinica.perfil.acesso.wizard"].create({
            "user_id": usuario.id, "perfil": perfil}).action_aplicar()
        return usuario

    def _ve(self, usuario, xmlid):
        visiveis = self.env["ir.ui.menu"].with_user(usuario)._visible_menu_ids()
        menu = self.env.ref("gz_clinica.%s" % xmlid)
        while menu:
            if menu.id not in visiveis:
                return False
            menu = menu.parent_id
        return True

    def test_cada_perfil_ve_o_seu_departamento_ate_a_raiz(self):
        for perfil, (ve, nao_ve) in ESPERADO.items():
            usuario = self._usuario(perfil)
            for xmlid in ve:
                self.assertTrue(self._ve(usuario, xmlid),
                                "%s deveria ver %s" % (perfil, xmlid))
            for xmlid in nao_ve:
                self.assertFalse(self._ve(usuario, xmlid),
                                 "%s não deveria ver %s" % (perfil, xmlid))

    def test_cada_perfil_ganha_a_tela_inicial(self):
        for perfil, dados in PERFIS.items():
            usuario = self._usuario(perfil)
            # action_id é ir.actions.actions; a ação é act_window: o que
            # importa é ser a MESMA ação (mesmo id).
            self.assertEqual(usuario.action_id.id,
                             self.env.ref(dados["inicio"][0]).id,
                             "Tela inicial errada para %s" % perfil)

    def test_configuracoes_em_secoes(self):
        config = self.env.ref("gz_clinica.menu_configuracoes")
        secoes = config.child_id.mapped("name")
        for nome in ("Agenda e equipe", "Convênios", "Clínico",
                     "Relacionamento", "Comunicação", "Equipamentos",
                     "Acessos"):
            self.assertIn(nome, secoes)
