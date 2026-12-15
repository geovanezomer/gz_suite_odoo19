# -*- coding: utf-8 -*-
"""Obra 0512 (Q46) — a tarefa do termo ligado a um vínculo do convênio ("Assinatura vencida",
"Contrato assinado: efeito pendente") vai pela REGRA ÚNICA da unidade do vínculo
(`res.company._gz_contato_responsaveis`), não a quem criou o termo nem ao administrador fixo.
Sem vínculo (ou convênio sem unidade): o padrão do `gz_contratos`.

Vermelho no 87edc77: o termo criado pela recepção ia para a recepção (`create_uid`), e a tarefa
"Assinatura vencida" também.
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_0512_contratos", "gz_contratos_clinica")
class TestO512ResponsavelDoTermo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        cls.unidade = cls.env["res.company"].create({"name": "Unidade 0512 Q46"})
        grupos = ("base.group_user,gz_clinica.group_recepcao,gz_sign.group_gz_sign_user,"
                  "gz_contratos.group_gz_contrato_user")
        cls.recep = new_test_user(cls.env, login="q46_recep", name="Rita Recepção", groups=grupos,
                                  company_id=cls.unidade.id,
                                  company_ids=[(6, 0, cls.unidade.ids)])
        cls.gestor = new_test_user(cls.env, login="q46_gestor", name="Gil Gestor",
                                   groups="base.group_user,gz_clinica.group_gestor",
                                   company_id=cls.unidade.id,
                                   company_ids=[(6, 0, cls.unidade.ids)])
        rep = cls.env["res.partner"].create(
            {"name": "Representante 0512", "email": "rep.0512@convsul.test"})
        for empresa in (cls.env.company, cls.unidade):
            empresa.write({"gz_contratos_representante_id": rep.id,
                           "gz_contratos_representante_cargo": "Sócio"})
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo 0512", "codigo": "T0512Q", "ordem": "sequencial"})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo 0512",
                                                       "tipo_id": cls.tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": modelo.id, "corpo": "<p>Contratante {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        cls.tipo.modelo_id = modelo
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa 0512 Q46", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano 0512 Q46", "convenio_id": cls.coop.id, "vigencia_inicio": "2020-01-01",
            "permanencia_meses": 12, "dependentes_max": 5, "trocas_max": 5,
            "trocas_periodo_meses": 12})
        titular = cls.env["res.partner"].create({
            "name": "Titular 0512 Q46", "is_paciente": True, "vat": "390.533.447-05",
            "email": "titular.q46@example.com", "data_nascimento": NASCIMENTO_ADULTO})
        cls.vinculo = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": cls.coop.id,
            "numero_identificacao": "UC-0512-Q46"})

    def _termo(self, vinculo=None):
        """O termo criado por um usuário INTERNO e ativo (a recepção): no código antigo, ele
        recebia a tarefa (`create_uid`)."""
        vals = {"tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
            "papel": "contratante", "nome": "Maria 0512", "documento": CPF,
            "email": "maria.0512@t.com"})]}
        if vinculo:
            vals["vinculo_id"] = vinculo.id
        return self.env["gz.contrato"].with_user(self.recep).sudo().create(vals)

    def test_termo_do_vinculo_vai_a_regra_unica_da_unidade(self):
        termo = self._termo(self.vinculo)
        self.assertEqual(termo.create_uid, self.recep, "premissa: a recepção criou o termo")
        esperado = self.unidade._gz_contato_responsaveis()
        self.assertIn(self.gestor, esperado, "premissa: o gestor da unidade está na regra única")
        responsavel = termo._gz_responsavel_atividade()
        self.assertEqual(len(responsavel), 1, "os chamadores usam UM usuário (.id)")
        self.assertEqual(responsavel, esperado[:1])
        self.assertNotEqual(responsavel, self.recep)

    def test_assinatura_vencida_vai_ao_gestor(self):
        termo = self._termo(self.vinculo)
        termo.with_company(self.unidade).action_criar_pedido_assinatura()
        pedido = termo.request_id
        pedido.action_enviar()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(pedido.state, "vencido")
        atividade = termo.activity_ids.filtered(lambda a: a.summary == "Assinatura vencida")
        self.assertEqual(len(atividade), 1)
        self.assertEqual(atividade.user_id, self.unidade._gz_contato_responsaveis()[:1])
        self.assertNotEqual(atividade.user_id, self.recep)

    def test_sem_vinculo_ou_sem_unidade_fica_o_padrao(self):
        # sem vínculo: o padrão do gz_contratos (quem criou, interno e ativo)
        self.assertEqual(self._termo()._gz_responsavel_atividade(), self.recep)
        # convênio sem unidade: idem
        self.coop.convenio_company_id = False
        self.assertEqual(self._termo(self.vinculo)._gz_responsavel_atividade(), self.recep)

    # ── Correção 1 da obra 0512 (REV-Q58): uma tarefa para CADA responsável ──────────────────
    def test_q58_assinatura_vencida_uma_tarefa_por_gestor(self):
        """Dois gestores na unidade: a "Assinatura vencida" nasce para os DOIS (a regra única
        devolve os dois), como as tarefas do núcleo. Vermelho no HEAD 11d2e42: uma tarefa só, para
        o primeiro da lista (`_gz_contato_responsaveis()[:1]`)."""
        outro = new_test_user(self.env, login="q58_gestor2", name="Gina Gestora",
                              groups="base.group_user,gz_clinica.group_gestor",
                              company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        esperado = self.unidade._gz_contato_responsaveis()
        self.assertEqual(esperado, self.gestor | outro, "premissa: os dois na regra única")
        termo = self._termo(self.vinculo)
        self.assertEqual(termo._gz_responsaveis_atividade(), esperado)
        self.assertEqual(termo._gz_responsavel_atividade(), esperado[:1],
                         "quem precisa de UM usuário continua com o primeiro da mesma regra")
        termo.with_company(self.unidade).action_criar_pedido_assinatura()
        pedido = termo.request_id
        pedido.action_enviar()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        atividades = termo.activity_ids.filtered(lambda a: a.summary == "Assinatura vencida")
        self.assertEqual(atividades.user_id, esperado)
        self.assertEqual(len(atividades), 2, "uma por responsável")

    def test_q58_efeito_pendente_uma_tarefa_por_gestor(self):
        """O efeito que falha depois de assinado: "Contrato assinado: efeito pendente" para CADA
        gestor da unidade."""
        outro = new_test_user(self.env, login="q58_gestor3", name="Gui Gestor",
                              groups="base.group_user,gz_clinica.group_gestor",
                              company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        termo = self._termo(self.vinculo)
        self.tipo.efeito = "aditivo"
        termo._gz_interno().write({"estado": "assinado", "efeito_estado": "pendente"})

        def falha(_self):
            raise UserError("efeito de teste (q58)")
        with patch.object(type(self.env["gz.contrato"]), "_gz_efeito_aditivo", falha), \
                mute_logger("odoo.addons.gz_contratos.models.contrato"):
            termo._gz_aplicar_efeito()
        self.assertEqual(termo.efeito_estado, "falhou")
        atividades = termo.activity_ids.filtered(
            lambda a: a.summary == "Contrato assinado: efeito pendente")
        self.assertEqual(atividades.user_id, self.gestor | outro)
        self.assertEqual(len(atividades), 2)
