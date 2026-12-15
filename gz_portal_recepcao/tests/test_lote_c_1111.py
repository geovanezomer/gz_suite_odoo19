# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo C (avaliação da suíte de 11/11/2026), na Gestão de Contratos.

- PRD-6 (Q12): a sessão fecha com 120 min sem uso por padrão (era 30). O parâmetro é gravado
  `noupdate`: a migração troca o 30 de fábrica por 120 e não mexe em valor que alguém escolheu.
- PRD-4: "Gestão de Contratos: cancelamentos pedidos" sai de "Relacionamento" para "Pendências do
  gestor" (mesmas permissões).
"""
from odoo.tests import TransactionCase, tagged

PARAMETRO = "gz_portal_recepcao.inatividade_minutos"


@tagged("post_install", "-at_install", "gz_portal_recepcao", "gz_lote_c_1111")
class TestLoteC1111Recepcao(TransactionCase):

    def test_prd6_padrao_de_120_minutos(self):
        from odoo.addons.gz_portal_recepcao.models import ir_http
        self.assertEqual(ir_http.PADRAO_MINUTOS, 120)
        self.env["ir.config_parameter"].sudo().search([("key", "=", PARAMETRO)]).unlink()
        self.assertEqual(ir_http.minutos_de_inatividade(self.env), 120, "sem parâmetro: 120")
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO, "abc")
        self.assertEqual(ir_http.minutos_de_inatividade(self.env), 120, "inválido: 120")

    def test_prd6_migracao_troca_so_o_30_de_fabrica(self):
        from odoo.addons.gz_portal_recepcao.models import ir_http
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param(PARAMETRO, "30")
        ir_http.trocar_padrao_antigo(self.env)
        self.assertEqual(icp.get_param(PARAMETRO), "120")
        icp.set_param(PARAMETRO, "45")
        ir_http.trocar_padrao_antigo(self.env)
        self.assertEqual(icp.get_param(PARAMETRO), "45", "valor escolhido: fica")

    def test_prd4_cancelamentos_pedidos_em_pendencias_do_gestor(self):
        menu = self.env.ref("gz_portal_recepcao.menu_gz_recepcao_desistencia")
        self.assertEqual(menu.parent_id, self.env.ref("gz_clinica.menu_pendencias_gestor"))
        self.assertEqual(set(menu.group_ids.mapped(lambda g: g.get_external_id()[g.id])),
                         {"gz_clinica.group_gestor", "base.group_system"}, "permissões iguais")
