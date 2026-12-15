# -*- coding: utf-8 -*-
"""2611c (dono, 03/11/2026): o lead do SITE que virou contrato, e com quantos dependentes.

* o pedido liga ao formulário do site pelo telefone (os 8 últimos dígitos, em qualquer formato) ou
  pelo e-mail, até 30 dias antes — o arquivado também; nada é fundido nem apagado;
* sem telefone nem e-mail, no pedido concluído: pelo nome de UM dependente aprovado; dois leads com
  o nome: não liga, a carga lista como ambíguo;
* o lead do site (e o do autoatendimento) mostram contrato concluído, os dependentes que o pedido
  INCLUIU (o que já estava na família não conta) e 1 titular por família;
* o usuário do CRM sem acesso ao autoatendimento vê os números, nunca o pedido;
* "Ganho" do lead do site só com o parâmetro ligado (as conversões do Meta);
* a carga retroativa é idempotente e lista o lead do site em Ganho sem pedido concluído.

Vermelhos contra `19.0.5.31.0`: os campos (`gz_lead_site_id`, `gz_contrato_concluido`, …) e a
carga não existiam — o lead do site nunca soube do pedido."""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, contato_de_teste

from .test_conferencia import _Cenario


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_2611c")
class Test2611cCrmSite(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.site_medium = cls.env.ref("utm.utm_medium_website")
        cls.comercial = new_test_user(
            cls.env, login="crm2611c_comercial", groups="base.group_user,sales_team.group_sale_manager",
            company_id=cls.emp_a.id, company_ids=[(6, 0, (cls.emp_a | cls.emp_b).ids)])

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        self.Lead = self.env["crm.lead"].with_context(active_test=False)

    def _site(self, nome, fone="", email="", dias=0):
        lead = self.env["crm.lead"].create({
            "name": "Contado do Site - INCLUIR DEPENDENTE", "contact_name": nome, "phone": fone,
            "email_from": email, "medium_id": self.site_medium.id, "type": "opportunity",
            "company_id": self.emp_a.id})          # o site nasce numa empresa só (FOR)
        if dias:
            self.env.cr.execute("UPDATE crm_lead SET create_date = create_date - %s WHERE id = %s",
                                (timedelta(days=dias), lead.id))
            lead.invalidate_recordset(["create_date"])
        return lead

    def _concluir(self, pedido):
        pedido.with_user(self.sec_a).action_aprovar()
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")

    # ── a ligação ──────────────────────────────────────────────────────
    def test_liga_pelo_telefone_em_outro_formato_e_ignora_o_antigo(self):
        antigo = self._site("Marina A", fone="48999010001", dias=40)
        lead = self._site("Marina A", fone="(48) 99901-0001", dias=3)
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Site Lima"],
                              termo="assinado")
        self.assertEqual(pedido.gz_lead_site_id, lead, "o mais recente dentro de 30 dias")
        self.assertEqual(pedido.gz_lead_site_como, "telefone")
        self.assertFalse(antigo.gz_adesoes_site_ids)
        self.assertNotEqual(pedido.lead_id, lead, "o lead do autoatendimento é outro")
        self.assertTrue(lead.exists() and pedido.lead_id.exists(), "nada fundido nem apagado")

    def test_liga_o_lead_arquivado_pelo_email(self):
        contato_de_teste(self.titular_b, email="marina.b@exemplo.com.br")
        lead = self._site("Marina B", email="Marina.B@exemplo.com.br ", dias=5)
        lead.action_archive()
        pedido = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Bia Site Lima"],
                              termo="assinado")
        self.assertEqual(pedido.gz_lead_site_id, lead)
        self.assertEqual(pedido.gz_lead_site_como, "email")

    def test_resultado_no_lead_do_site_e_um_por_familia(self):
        lead = self._site("Marina A", fone="+55 48 99901-0001", dias=1)
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a,
                              ["Ana Um Lima", "Ana Dois Lima"], termo="assinado")
        self.assertFalse(lead.gz_contrato_concluido)
        self._concluir(pedido)
        lead.invalidate_recordset()
        self.assertTrue(lead.gz_origem_site and not lead.gz_autoatendimento)
        self.assertTrue(lead.gz_contrato_concluido and lead.gz_com_dependente)
        self.assertEqual(lead.gz_dependentes_aprovados, 2)
        self.assertEqual(lead.gz_titulares_com_dep, 1)
        self.assertEqual(lead.gz_unidade_id, self.emp_a, "a unidade do pedido, não a do lead")
        auto = pedido.lead_id
        self.assertTrue(auto.gz_autoatendimento and not auto.gz_origem_site,
                        "o lead do autoatendimento não entra na contagem do site")
        self.assertEqual(auto.gz_dependentes_aprovados, 2)
        # o segundo pedido do mesmo titular: os dependentes somam, o titular não
        segundo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Tres Lima"],
                               termo="assinado")
        self._concluir(segundo)
        (auto | segundo.lead_id).invalidate_recordset()
        self.assertEqual(segundo.lead_id.gz_dependentes_aprovados, 1)
        self.assertEqual(segundo.lead_id.gz_titulares_com_dep, 0, "a família já contou")
        self.assertEqual(auto.gz_titulares_com_dep, 1)
        # "Fechamentos Comercial": um registro por titular com dependente
        filtro = self.env.ref("gz_clinica_adesao.filtro_crm_fechamentos_comercial")
        achados = self.Lead.search(eval(filtro.domain))
        self.assertEqual(achados, auto, "o titular aparece uma vez, no lead do autoatendimento")

    def test_ja_na_familia_nao_conta(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Antiga Lima"],
                              termo="assinado")
        linha = pedido.sudo().dependente_ids
        # a linha resolvida como "já está na família": aponta para um vínculo que o pedido não criou
        pedido.sudo().write({"vinculo_ids": [(5, 0, 0)]})
        linha.situacao = "incluido"
        pedido.sudo().write({"estado": "concluida"})
        pedido.lead_id.invalidate_recordset()
        self.assertTrue(pedido.lead_id.gz_contrato_concluido)
        self.assertEqual(pedido.lead_id.gz_dependentes_aprovados, 0)
        self.assertFalse(pedido.lead_id.gz_com_dependente)

    def test_pelo_nome_do_dependente_e_ambiguo_nao_liga(self):
        filha = self._site("Ána  Dependente lima", fone="48 98888-7777", dias=2)
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Dependente Lima"],
                              termo="assinado")
        self.assertFalse(pedido.gz_lead_site_id, "telefone de outra pessoa: ainda não")
        self._concluir(pedido)
        self.assertEqual(pedido.gz_lead_site_id, filha)
        self.assertEqual(pedido.gz_lead_site_como, "dependente")
        # dois leads com o mesmo nome: não liga, a carga lista
        self._site("Bia Gemea Lima", fone="48 97777-1111")
        self._site("BIA GEMEA LIMA", fone="48 97777-2222")
        outro = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Bia Gêmea Lima"],
                             termo="assinado")
        outro.sudo().write({"estado": "concluida"})
        outro.sudo().dependente_ids.situacao = "incluido"
        self.assertFalse(outro.gz_lead_site_id)
        relatorio = self.env["gz.clinica.adesao"]._gz_crm_site_carga()
        self.assertIn("Ambíguos (não ligados): 1", relatorio)
        self.assertIn(outro.name, relatorio)
        self.assertFalse(outro.gz_lead_site_id)

    # ── acesso ─────────────────────────────────────────────────────────
    def test_comercial_ve_os_numeros_e_nao_o_pedido(self):
        lead = self._site("Marina A", fone="48999010001")
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Acesso Lima"],
                              termo="assinado")
        self._concluir(pedido)
        visto = lead.with_user(self.comercial)
        visto.invalidate_recordset()
        self.assertEqual(visto.gz_dependentes_aprovados, 1)
        self.assertEqual(visto.gz_pedidos_count, 1)
        self.assertEqual(self.env["crm.lead"].with_user(self.comercial).search_count(
            [("gz_origem_site", "=", True), ("gz_com_dependente", "=", True)]), 1)
        with self.assertRaises(AccessError):
            self.env["gz.clinica.adesao"].with_user(self.comercial).browse(pedido.id).read(["cpf"])
        with self.assertRaises(AccessError):
            visto.gz_adesoes_site_ids.read(["cpf"])
        with self.assertRaises(AccessError, msg="o botão por RPC não abre o pedido"):
            visto.action_gz_pedidos_autoatendimento()
        # a recepção da unidade abre pelo botão
        acao = lead.with_user(self.recep_a).action_gz_pedidos_autoatendimento()
        self.assertEqual(acao["res_id"], pedido.id)

    # ── estágio ────────────────────────────────────────────────────────
    def test_ganho_so_com_o_parametro(self):
        Param = self.env["ir.config_parameter"].sudo()
        lead = self._site("Marina A", fone="48999010001")
        inicio = lead.stage_id
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Ganho Lima"],
                              termo="assinado")
        self._concluir(pedido)
        self.assertEqual(lead.stage_id, inicio, "desligado: o lead do site fica onde está")
        Param.set_param("gz_clinica_adesao.crm_site_ganho", "True")
        lead2 = self._site("Marina B", fone="+55 48 99902-0002")
        pedido2 = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Bia Ganho Lima"],
                               termo="assinado")
        pedido2.sudo().write({"estado": "concluida"})
        self.assertTrue(lead2.stage_id.is_won)

    # ── carga ──────────────────────────────────────────────────────────
    def test_carga_retroativa_idempotente_e_lista_o_ganho_sem_pedido(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Carga Lima"],
                              termo="assinado")
        # o pedido já existia antes do módulo: sem ligação
        lead = self._site("Marina A", fone="48999010001", dias=2)
        self.env.cr.execute("UPDATE gz_clinica_adesao SET create_date = %s WHERE id = %s",
                            (fields.Datetime.now(), pedido.id))
        pedido.invalidate_recordset()
        self.assertFalse(pedido.gz_lead_site_id)
        ganho = self._site("Diego Ganho Sem Pedido", fone="48 90000-1111")
        ganho.stage_id = pedido._gz_crm_estagio("aprovada")
        Adesao = self.env["gz.clinica.adesao"]
        primeiro = Adesao._gz_crm_site_carga(excluir_ids=[])
        self.assertIn("Por telefone: 1", primeiro)
        self.assertIn("lead %s" % lead.id, primeiro)
        self.assertIn("Leads do site em Ganho sem pedido concluído (não corrigidos): 1", primeiro)
        self.assertIn("Diego Ganho Sem Pedido", primeiro)
        self.assertEqual(pedido.gz_lead_site_id, lead)
        self.assertTrue(ganho.stage_id.is_won, "listado, não corrigido")
        segundo = Adesao._gz_crm_site_carga()
        self.assertIn("Por telefone: 0", segundo, "idempotente: nada a ligar de novo")
        self.assertEqual(pedido.gz_lead_site_id, lead)
