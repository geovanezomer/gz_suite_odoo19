# -*- coding: utf-8 -*-
"""20/11/2026 (dono): os fechamentos no CRM por origem, e nenhum lead sem origem.

* "Fechamentos Comercial" (o favorito de 03/11) passa a se chamar "Fechamentos Geral" e abre
  agrupado por unidade E origem;
* novo favorito "Fechamentos Comercial": o mesmo, SEM os contratos assinados em papel
  (`gz_assinado_papel`: algum termo dos pedidos concluídos do lead assinado à mão), também por
  unidade e origem; a recepção que assinou no celular continua (separada pela origem);
* "nunca mais um lead vá para Nenhum": o lead do autoatendimento que nasce sem origem recebe
  "Comercial" (a recepção continua trocando para "Recepção"; a origem de anúncio, quando vem, fica);
  na atualização, os leads do autoatendimento que estão sem origem também viram "Comercial".

Vermelho contra 0811z2 (76bdea4): o campo, a origem do módulo, os favoritos e a migração não
existiam — o lead nascia sem origem."""
import importlib.util
import os

from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_conferencia import _Cenario


@tagged("post_install", "-at_install", "gz_adesao_up")
class Test2011CrmOrigemPapel(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        self.Lead = self.env["crm.lead"].with_context(active_test=False)
        self.comercial = self.env.ref("gz_clinica_adesao.utm_origem_comercial")

    def _concluir(self, pedido):
        pedido.with_user(self.sec_a).action_aprovar()
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")

    def _filtro(self, xmlid):
        filtro = self.env.ref(xmlid)
        return filtro, self.Lead.search(safe_eval(filtro.domain))

    # ── a origem ───────────────────────────────────────────────────────
    def test_lead_novo_do_autoatendimento_nasce_comercial(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Origem Lima"],
                              termo="assinado")
        self.assertTrue(pedido.lead_id)
        self.assertEqual(pedido.lead_id.source_id, self.comercial)
        self.assertEqual(self.comercial.name, "Comercial")

    def test_origem_que_ja_veio_nao_e_trocada(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Anuncio Lima"],
                              termo="assinado")
        ig = self.env["utm.source"].create({"name": "ig-2011"})
        pedido.lead_id.source_id = ig
        self._concluir(pedido)                      # o lead é reescrito (estágio, contato)
        self.assertEqual(pedido.lead_id.source_id, ig)

    def test_origem_comercial_reaproveita_a_que_o_dono_criou(self):
        """O dono criou "Comercial" à mão em 19/11: o módulo usa ESSA, não cria outra."""
        self.assertEqual(self.env["utm.source"].search_count([("name", "=", "Comercial")]), 1)

    # ── papel ──────────────────────────────────────────────────────────
    def test_assinado_em_papel_sai_do_comercial_e_fica_no_geral(self):
        papel = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Papel Lima"],
                             termo="assinado")
        papel.contrato_id.sudo().with_context(gz_contrato_interno=True).write(
            {"assinatura_meio": "papel"})
        celular = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Bia Celular Lima"],
                               termo="assinado")
        self._concluir(papel)
        celular.sudo().action_aprovar()              # a unidade B não tem secretária no cenário
        (papel.lead_id | celular.lead_id).invalidate_recordset()
        self.assertTrue(papel.lead_id.gz_assinado_papel)
        self.assertFalse(celular.lead_id.gz_assinado_papel)
        geral, achados_geral = self._filtro("gz_clinica_adesao.filtro_crm_fechamentos_comercial")
        comercial, achados_com = self._filtro(
            "gz_clinica_adesao.filtro_crm_fechamentos_comercial_sem_papel")
        self.assertEqual(geral.name, "Fechamentos Geral")
        self.assertEqual(comercial.name, "Fechamentos Comercial")
        self.assertIn(papel.lead_id, achados_geral)
        self.assertIn(celular.lead_id, achados_geral)
        self.assertNotIn(papel.lead_id, achados_com)
        self.assertIn(celular.lead_id, achados_com)
        for filtro in (geral, comercial):
            with self.subTest(filtro=filtro.name):
                self.assertEqual(safe_eval(filtro.context)["group_by"],
                                 ["gz_unidade_id", "source_id"])

    # ── a atualização ──────────────────────────────────────────────────
    def test_atualizacao_marca_comercial_e_renomeia_o_favorito(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Antiga Lima"],
                              termo="assinado")
        site = self.env["crm.lead"].create({
            "name": "Contado do Site", "type": "opportunity",
            "medium_id": self.env.ref("utm.utm_medium_website").id})
        self.env.flush_all()
        self.env.cr.execute("UPDATE crm_lead SET source_id = NULL WHERE id IN %s",
                            [(pedido.lead_id.id, site.id)])
        geral = self.env.ref("gz_clinica_adesao.filtro_crm_fechamentos_comercial")
        geral.write({"name": "Fechamentos Comercial", "context": "{'group_by': ['gz_unidade_id']}"})
        self.env.flush_all()
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "migrations", "19.0.5.43.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_mig_19_0_5_43_0", caminho)
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        mig.migrate(self.env.cr, "19.0.5.42.0")
        self.env.invalidate_all()
        self.assertEqual(pedido.lead_id.source_id, self.comercial)
        self.assertFalse(site.source_id, "o lead do formulário do site não é do autoatendimento")
        self.assertEqual(geral.name, "Fechamentos Geral")
        self.assertEqual(safe_eval(geral.context)["group_by"], ["gz_unidade_id", "source_id"])
