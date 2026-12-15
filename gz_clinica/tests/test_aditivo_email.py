# -*- coding: utf-8 -*-
"""Obra 0811 (N1b): o e-mail saiu do termo aditivo (Q6) e o aditivo antigo que ainda o traz é
aplicado sem ele, com nota e atividade (CD-5).

Vermelhos contra o código de antes da obra: o aditivo assinado gravava o e-mail digitado no
"Editar" no cadastro (BUG-03: daí em diante todo código do CPF ia para ele), e o "Não tem e-mail"
apagava o e-mail do cadastro. Guarda: o aditivo só de e-mail não falha a assinatura (antes nem
existia o caso), e o e-mail igual ao do cadastro não gera tarefa.

Rodar: --test-tags /gz_clinica:TestAditivoEmail
"""
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase

EMAIL = "marina.n1b@gmail.com"
RESUMO = "Chame para o Atualizar contato"


@tagged("post_install", "-at_install", "gz_n1b")
class TestAditivoEmail(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.unidade = cls.env["res.company"].create({"name": "Unidade Aditivo (N1b)"})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Aditivo (N1b)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Aditivo (N1b)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "trocas_max": 20, "trocas_periodo_meses": 12})
        cls.gestor = new_test_user(
            cls.env, login="gestor_aditivo_n1b", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Marina Aditivo N1b", phone="48999990000",
                                         email=EMAIL, street="Rua Velha, 10")
        self.vinculo = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-N1B-AD", "data_adesao": self.hoje - relativedelta(months=3)})

    def _aplicar(self, dados, evidencia, responsaveis=None):
        """O efeito do aditivo, com os responsáveis da unidade trocados por `responsaveis` (o
        gancho `res.company._gz_contato_responsaveis`, que a adesão estende)."""
        with patch.object(type(self.env["res.company"]), "_gz_contato_responsaveis",
                          autospec=True, return_value=responsaveis or self.gestor) as gancho:
            self.vinculo.gz_aplicar_aditivo(dados, evidencia=evidencia)
        return gancho

    def _tarefas(self):
        return self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.titular.id),
            ("summary", "=", RESUMO)])

    def _notas(self):
        return " ".join(self.titular.message_ids.mapped("body"))

    def test_aditivo_aplica_o_nome_e_nao_o_email(self):
        outro = new_test_user(self.env, login="resp_aditivo_n1b", groups="base.group_user")
        gancho = self._aplicar({
            "titular": {"name": "Marina Aditivo N1b Souza", "email": "intruso.n1b@example.com"},
            "rotulos": ["nome", "e-mail"]}, "TADIT/N1B-1", responsaveis=outro)
        self.assertEqual(gancho.call_args.args[0], self.unidade, "a unidade do convênio")
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.name, "Marina Aditivo N1b Souza")
        self.assertEqual(self.titular.email, EMAIL, "Q6: o e-mail não é do aditivo")
        tarefa = self._tarefas()
        self.assertEqual(len(tarefa), 1, "CD-5: a tarefa para chamar ao Atualizar contato")
        self.assertEqual(tarefa.user_id, outro, "os responsáveis da unidade (o gancho)")
        self.assertIn("intruso.n1b@example.com", tarefa.note)
        self.assertIn("E-mail do aditivo não aplicado", self._notas())
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", self.vinculo.id), ("tipo", "=", "aditivo")])
        self.assertEqual(evento.motivo,
                         "TADIT/N1B-1 — nome; e-mail não aplicado (só pelo Atualizar contato)")

    def test_nao_tem_email_nao_apaga_o_email_do_cadastro(self):
        self._aplicar({"titular": {"email": False}, "rotulos": ["e-mail"]}, "TADIT/N1B-2")
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.email, EMAIL)
        self.assertEqual(len(self._tarefas()), 1)
        self.assertIn("pedia tirar o e-mail", self._tarefas().note)

    def test_aditivo_so_de_email_igual_ao_cadastro_nao_falha_nem_avisa(self):
        """Guarda: o aditivo antigo cujo e-mail já é o do cadastro é assinado sem erro (antes:
        "O aditivo não muda nada no cadastro" falharia o efeito) e sem tarefa."""
        self._aplicar({"titular": {"email": EMAIL.upper()}, "rotulos": ["e-mail"]}, "TADIT/N1B-3")
        self.assertFalse(self._tarefas())

    def test_uma_tarefa_por_responsavel_da_unidade(self):
        dois = self.gestor | new_test_user(self.env, login="resp2_aditivo_n1b",
                                           groups="base.group_user")
        self._aplicar({"titular": {"email": "outro.n1b@example.com"}}, "TADIT/N1B-4",
                      responsaveis=dois)
        self.assertEqual(self._tarefas().user_id, dois)
