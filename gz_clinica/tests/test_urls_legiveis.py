# -*- coding: utf-8 -*-
"""URLs legíveis (26/09/2026).

Sem `path`, o Odoo 19 põe o nome TÉCNICO do modelo na URL
(/odoo/contacts/3/gz.clinica.exame/5). Com `path`, fica
/odoo/contacts/3/paciente-exames/5 — e o F5 acha a ação pelo caminho.
"""
from odoo.tests import tagged

from .comum import GzClinicaTestCase

MODULOS = ("gz_clinica", "gz_rh_clts_pjs", "gz_mcp", "gz_financeiro_br",
           "gz_sign", "gz_contratos", "gz_contratos_clinica", "whatsapp_mkt",
           "gz_fechamento", "gz_emissao_notas_focus", "gz_emissao_rapida",
           "gz_automation", "gz_addons", "gz_perfil_acesso",
           "gz_clinica_recepcao", "gz_clinica_whatsapp")


@tagged("post_install", "-at_install", "gz_urls")
class TestUrlsLegiveis(GzClinicaTestCase):

    def test_botoes_do_paciente_tem_caminho_e_filtro(self):
        paciente = self._gz_paciente("Paciente URL")
        for metodo, caminho in (
                ("action_ver_consultas_paciente", "paciente-consultas"),
                ("action_ver_agendamentos", "paciente-agendamentos"),
                ("action_ver_exames", "paciente-exames"),
                ("action_ver_prescricoes", "paciente-prescricoes")):
            acao = getattr(paciente, metodo)()
            self.assertEqual(acao.get("path"), caminho, metodo)
            self.assertIn(("paciente_id", "in" if metodo ==
                           "action_ver_agendamentos" else "=",
                           [paciente.id] if metodo ==
                           "action_ver_agendamentos" else paciente.id),
                          acao["domain"], metodo)

    def test_toda_acao_de_menu_da_suite_tem_caminho(self):
        dados = self.env["ir.model.data"].sudo().search([
            ("model", "=", "ir.actions.act_window"),
            ("module", "in", MODULOS)])
        sem = self.env["ir.actions.act_window"].sudo().browse(
            dados.mapped("res_id")).exists().filtered(lambda a: not a.path)
        self.assertFalse(
            sem, "Ações sem `path` (a URL mostraria o nome técnico): %s"
            % ", ".join(sem.mapped("name")))
