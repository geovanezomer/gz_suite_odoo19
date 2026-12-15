# -*- coding: utf-8 -*-
"""FR7 (24/10/2026): o arquivo diário dos termos assinados por e-mail.

Pedido do dono: "todo contrato aprovado seja enviado automaticamente por um cronjob DIÁRIO para um
e-mail pré-cadastrado, com o anexo em PDF … Nome do titular, UC, Nome dos dependentes, Convênio, Data
da assinatura, Link para verificação da assinatura, PDF do contrato anexado."

Todos falham em `entrega-2310b` (o campo, a rotina e o parâmetro não existiam)."""
import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_pagina_multiunidade import _Cenario
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

GLOBAL = "gz_termos.arquivo_email"
CORTE = "gz_termos.arquivo_email_corte"


@tagged("post_install", "-at_install", "gz_up_fr7")
class TestFr7ArquivoEmail(TransactionCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)
        cls.icp = cls.env["ir.config_parameter"].sudo()
        cls.icp.set_param(CORTE, fields.Datetime.to_string(
            fields.Datetime.now() - timedelta(days=30)))
        cls.icp.set_param(GLOBAL, "")
        cls.emp_a.write({"email": "unidade.a@convsul.test", "gz_contratos_email_arquivo":
                         "arquivo.a@convsul.test"})
        cls.emp_b.email = "unidade.b@convsul.test"
        # Dependentes no termo de inclusão da A.
        Parceiro = cls.env["res.partner"]
        v_a = cls.t_a.vinculo_id
        cls.deps = cls.env["gz.clinica.paciente.convenio"]
        for nome in ("Davi Dependente FR7", "Duda Dependente FR7"):
            cls.deps |= cls.env["gz.clinica.paciente.convenio"].create({
                "paciente_id": Parceiro.create({"name": nome, "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO}).id,
                "convenio_id": v_a.convenio_id.id, "tipo_titularidade": "dependente",
                "titular_id": v_a.paciente_id.id, "numero_identificacao": "UC-PAR2-A"})
        cls.t_a_nasceu_b.with_context(gz_contrato_interno=True).sudo().write(
            {"dependente_vinculo_ids": [(6, 0, cls.deps.ids)]})

    def _emails(self, termo):
        return self.env["mail.mail"].sudo().search([("subject", "like", termo.name)])

    def _enviar(self, **kw):
        return self.env["gz.contrato"].sudo()._gz_arquivo_enviar(**kw)

    def test_assinado_e_aprovado_entra_com_os_seis_itens(self):
        self._enviar()
        email = self._emails(self.t_a)
        self.assertEqual(len(email), 1)
        self.assertEqual(email.subject, "Contrato assinado — %s — Alice Unidade A" % self.t_a.name)
        self.assertEqual(email.email_to, "arquivo.a@convsul.test")
        self.assertIn("unidade.a@convsul.test", email.email_from)
        corpo = str(email.body_html)
        for trecho in ("Alice Unidade A", "UC-PAR2-A", "Cooperativa A (PAR2)",
                       "Arquivo interno da Convsul Unidade A (PAR2)"):
            self.assertIn(trecho, corpo)
        quando = fields.Datetime.context_timestamp(
            self.t_a.with_context(tz="America/Sao_Paulo"), self.t_a.data_assinatura)
        self.assertIn(quando.strftime("%d/%m/%Y %H:%M"), corpo)
        self.assertIn("Dependentes:</strong> —", corpo)
        self.assertNotIn("CPF", corpo)
        self.assertTrue(self.t_a.gz_arquivo_email_em)

    def test_link_de_verificacao_e_o_do_gz_sign(self):
        self._enviar()
        corpo = str(self._emails(self.t_a).body_html)
        pedido = self.t_a.request_id
        self.assertIn("%s/gz/verificar/%s" % (pedido.get_base_url(), pedido.codigo_verificacao),
                      corpo)

    def test_dependentes_listados(self):
        self._enviar()
        corpo = str(self._emails(self.t_a_nasceu_b).body_html)
        self.assertIn("<li>Davi Dependente FR7</li>", corpo)
        self.assertIn("<li>Duda Dependente FR7</li>", corpo)

    def test_anexo_e_o_pdf_assinado(self):
        self._enviar()
        email = self._emails(self.t_a)
        self.assertEqual(len(email.attachment_ids), 1)
        self.assertEqual(base64.b64decode(email.attachment_ids.datas), self.pdfs[self.t_a.id])
        self.assertEqual(email.attachment_ids.mimetype, "application/pdf")

    def test_nao_aprovado_nao_entra(self):
        # balcão: efeito que falhou não é vigente
        self.t_b.sudo().with_context(gz_contrato_interno=True).write({"efeito_estado": "falhou"})
        # autoatendimento: pedido não aprovado (o gancho da página diz a situação)
        original = type(self.env["gz.contrato"])._gz_termos_pagina_info

        def info(contratos):
            res = original(contratos)
            if self.t_c.id in res:
                res[self.t_c.id] = {"pedido": "AUT/1", "situacao": "conferencia"}
            return res
        self.emp_b.gz_contratos_email_arquivo = "b@convsul.test"
        self.emp_c.gz_contratos_email_arquivo = "c@convsul.test"
        with patch.object(type(self.env["gz.contrato"]), "_gz_termos_pagina_info", info):
            self._enviar()
        self.assertFalse(self._emails(self.t_b))
        self.assertFalse(self._emails(self.t_c))
        self.assertFalse(self.t_b.gz_arquivo_email_em)
        self.assertTrue(self._emails(self.t_todas_c))

    def test_nao_assinado_nao_entra(self):
        termo = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": self.emp_a.id, "vinculo_id": self.t_a.vinculo_id.id})
        self.assertNotIn(termo, self.env["gz.contrato"]._gz_arquivo_pendentes())

    def test_idempotente(self):
        primeira = self._enviar()
        self.assertGreater(primeira, 0)
        self.assertEqual(self._enviar(), 0)
        self.assertEqual(len(self._emails(self.t_a)), 1)

    def test_corte_de_data(self):
        self.icp.set_param(CORTE, fields.Datetime.to_string(
            fields.Datetime.now() - timedelta(days=2, hours=12)))
        pendentes = self.env["gz.contrato"]._gz_arquivo_pendentes()
        self.assertIn(self.t_a, pendentes)            # 1 dia atrás
        self.assertIn(self.t_a_nasceu_b, pendentes)   # 2 dias
        self.assertNotIn(self.t_b, pendentes)         # 3 dias: antes da instalação
        self.assertNotIn(self.t_todas_c, pendentes)

    def test_corte_gravado_uma_vez(self):
        self.icp.set_param(CORTE, "2026-10-01 00:00:00")
        self.env["gz.contrato"]._gz_arquivo_gravar_corte()
        self.assertEqual(self.icp.get_param(CORTE), "2026-10-01 00:00:00")
        self.icp.set_param(CORTE, False)
        self.env["gz.contrato"]._gz_arquivo_gravar_corte()
        self.assertTrue(self.icp.get_param(CORTE))
        self.assertTrue(self.env.ref("gz_contratos_clinica.cron_gz_contratos_arquivo_email").active)

    def test_email_da_unidade_ou_global(self):
        self.icp.set_param(GLOBAL, "geral@convsul.test")
        self._enviar()
        self.assertEqual(self._emails(self.t_a).email_to, "arquivo.a@convsul.test")
        email_b = self._emails(self.t_b)
        self.assertEqual(email_b.email_to, "geral@convsul.test")
        self.assertIn("unidade.b@convsul.test", email_b.email_from)

    def test_sem_email_nao_envia_e_avisa(self):
        with self.assertLogs("odoo.addons.gz_contratos_clinica.models.arquivo_email",
                             level="WARNING") as log:
            self._enviar()
        self.assertFalse(self._emails(self.t_b))
        self.assertFalse(self.t_b.gz_arquivo_email_em)
        self.assertEqual(len(log.records), 1)
        self.assertIn("Convsul Unidade B (PAR2)", log.output[0])

    def test_teto_por_execucao(self):
        self.icp.set_param(GLOBAL, "geral@convsul.test")
        self.assertEqual(self._enviar(limite=2), 2)
        self.assertGreater(self._enviar(limite=300), 0)

    def test_campo_so_do_servidor_e_botao_so_admin(self):
        gestor = new_test_user(self.env, "gestor_fr7",
                               groups="base.group_user,gz_contratos.group_gz_contrato_manager")
        with self.assertRaises(AccessError):
            self.t_a.with_user(gestor).write({"gz_arquivo_email_em": fields.Datetime.now()})
        with self.assertRaises(AccessError):
            self.env["gz.contrato"].with_user(gestor)._gz_arquivo_enviar()
        with self.assertRaises(AccessError):
            self.env["res.config.settings"].with_user(gestor).new({}) \
                .action_gz_contratos_arquivo_enviar()
        self.icp.set_param(GLOBAL, "geral@convsul.test")
        config = self.env["res.config.settings"].create({})
        self.assertGreater(config.gz_contratos_arquivo_pendentes, 0)
        config.action_gz_contratos_arquivo_enviar()
        self.assertEqual(self.env["res.config.settings"].create({}).gz_contratos_arquivo_pendentes, 0)

    def test_r7_i1_email_da_unidade_so_admin(self):
        """R7-I1: interno e portal não leem o e-mail de arquivo da unidade; a rotina (sudo) e o
        botão do administrador continuam."""
        interno = new_test_user(self.env, "interno_r7b", groups="base.group_user",
                                company_ids=[(6, 0, [self.emp_a.id])], company_id=self.emp_a.id)
        portal = new_test_user(self.env, "portal_r7b", groups="base.group_portal",
                               company_ids=[(6, 0, [self.emp_a.id])], company_id=self.emp_a.id)
        for usuario in (interno, portal):
            empresa = self.emp_a.with_user(usuario)
            with self.assertRaises(AccessError):
                empresa.read(["gz_contratos_email_arquivo"])
            self.assertNotIn("gz_contratos_email_arquivo",
                             empresa.fields_get(["gz_contratos_email_arquivo"]))
        # as Definições são só do administrador (ACL do `base`): quem não é admin nem abre
        with self.assertRaises(AccessError):
            self.env["res.config.settings"].with_user(interno).get_views([(False, "form")])
        vista = self.env["res.config.settings"].get_views([(False, "form")])
        self.assertIn('name="gz_contratos_email_arquivo"', vista["views"]["form"]["arch"])
        # a rotina e o botão do administrador
        self.env["gz.contrato"]._cron_gz_arquivo_email()
        self.assertEqual(self._emails(self.t_a).email_to, "arquivo.a@convsul.test")
        config = self.env["res.config.settings"].create({"gz_contratos_email_arquivo": "novo@convsul.test"})
        config.execute()
        self.assertEqual(self.env.company.sudo().gz_contratos_email_arquivo, "novo@convsul.test")
        self.icp.set_param(GLOBAL, "geral@convsul.test")
        self.env["res.config.settings"].create({}).action_gz_contratos_arquivo_enviar()
        self.assertTrue(self._emails(self.t_b))
