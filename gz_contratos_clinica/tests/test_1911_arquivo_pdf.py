# -*- coding: utf-8 -*-
"""19/11 (dono): o arquivo por e-mail vira o backup dos PDFs dos termos.

"Qualquer PDF gerado eu gostaria de um backup no e-mail" — com as regras do dono:
* assinado: SÓ depois de aprovado (como já era);
* cancelado: vai também, com o PDF gerado e marcado "CANCELADO — sem assinatura";
* tipos: adesão, inclusão, aditivo, exclusão e cancelamento — inclusive os do sistema antigo (FR14,
  do `gz_portal_recepcao`, que não têm efeito: assinado = concluído). Cada tipo diz se arquiva
  ("Arquivar por e-mail" no tipo), em vez de uma lista fixa aqui;
* a primeira execução depois da atualização pega TODO o histórico (a data de corte volta a 2000).

Vermelho contra 0811y (8178459): o campo do tipo não existia, o cancelado e o termo sem efeito nunca
entravam, e o corte de 24/10 deixava o histórico de fora."""
import base64
import importlib.util
import os
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_pagina_multiunidade import _Cenario

GLOBAL = "gz_termos.arquivo_email"
CORTE = "gz_termos.arquivo_email_corte"
PDF_GERADO = b"%PDF-1.4\n% termo gerado, nao assinado\n%%EOF\n"


@tagged("post_install", "-at_install", "gz_up_fr7")
class TestArquivoPdfBackup(TransactionCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)
        cls.icp = cls.env["ir.config_parameter"].sudo()
        cls.icp.set_param(CORTE, fields.Datetime.to_string(
            fields.Datetime.now() - timedelta(days=30)))
        cls.icp.set_param(GLOBAL, "gestaocontratos@convsul.test")
        cls.emp_a.email = "unidade.a@convsul.test"
        cls.Contrato = cls.env["gz.contrato"]

    def _pendentes(self):
        return self.Contrato._gz_arquivo_pendentes()

    def _novo(self, xmlid, **vals):
        termo = self.Contrato.create(dict({
            "tipo_id": self.env.ref(xmlid).id, "company_id": self.emp_a.id,
            "vinculo_id": self.t_a.vinculo_id.id}, **vals))
        return termo

    def _cancelado(self, xmlid="gz_contratos_clinica.tipo_termo_inclusao", pdf=True):
        termo = self._novo(xmlid)
        valores = {"estado": "cancelado"}
        if pdf:
            valores.update({"pdf": base64.b64encode(PDF_GERADO), "pdf_nome": "gerado.pdf"})
        termo.with_context(gz_contrato_interno=True).sudo().write(valores)
        return termo

    # ── os tipos ─────────────────────────────────────────────────────────
    def test_os_cinco_tipos_da_clinica_arquivam_por_padrao(self):
        for evento in ("adesao", "inclusao", "exclusao", "cancelamento", "aditivo"):
            with self.subTest(evento=evento):
                tipo = self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)
                self.assertTrue(tipo.gz_arquivo_email)

    def test_tipo_desmarcado_nao_arquiva(self):
        self.assertIn(self.t_a, self._pendentes())
        self.env.ref("gz_contratos_clinica.tipo_termo_adesao").gz_arquivo_email = False
        self.assertNotIn(self.t_a, self._pendentes())

    def test_marcacao_padrao_uma_vez_so(self):
        """O -u não religa o tipo que o dono desmarcou."""
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao")
        tipo.gz_arquivo_email = False
        self.env["gz.contrato.tipo"]._gz_arquivo_marcar_padrao(
            ["gz_contratos_clinica.tipo_termo_adesao"], "clinica")
        self.assertFalse(tipo.gz_arquivo_email)

    # ── o termo sem efeito (sistema antigo): assinado = concluído ────────
    def test_tipo_sem_efeito_assinado_entra(self):
        tipo = self.env["gz.contrato.tipo"].create({
            "name": "Termo de exclusão (sem efeito, teste)", "codigo": "TXT19",
            "efeito": "nenhum", "gz_arquivo_email": True})
        termo = self.Contrato.create({"tipo_id": tipo.id, "company_id": self.emp_a.id,
                                      "vinculo_id": self.t_a.vinculo_id.id})
        termo.with_context(gz_contrato_interno=True).sudo().write({
            "estado": "assinado", "data_assinatura": fields.Datetime.now(),
            "pdf": base64.b64encode(PDF_GERADO), "pdf_nome": "x.pdf"})
        self.assertEqual(termo.efeito_estado, "nao_aplica")
        self.assertIn(termo, self._pendentes())
        self.assertEqual(termo._gz_termos_pagina_info()[termo.id]["situacao"], "aprovado")

    # ── o cancelado ───────────────────────────────────────────────────────
    def test_cancelado_com_pdf_vai_marcado(self):
        termo = self._cancelado()
        self.assertIn(termo, self._pendentes())
        self.Contrato.sudo()._gz_arquivo_enviar()
        email = self.env["mail.mail"].sudo().search([("subject", "like", termo.name)])
        self.assertEqual(len(email), 1)
        self.assertTrue(email.subject.startswith("Termo CANCELADO (sem assinatura) — "))
        self.assertEqual(email.email_to, "gestaocontratos@convsul.test")
        self.assertIn("Cancelado — sem assinatura", str(email.body_html))
        self.assertEqual(base64.b64decode(email.attachment_ids.datas), PDF_GERADO)
        self.assertTrue(termo.gz_arquivo_email_em)
        self.assertEqual(self.Contrato.sudo()._gz_arquivo_enviar(), 0)   # uma vez só

    def test_cancelado_sem_pdf_nao_vai(self):
        self.assertNotIn(self._cancelado(pdf=False), self._pendentes())

    def test_cancelado_de_tipo_que_nao_arquiva_nao_vai(self):
        self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").gz_arquivo_email = False
        self.assertNotIn(self._cancelado(), self._pendentes())

    def test_assinado_ainda_nao_aprovado_continua_fora(self):
        self.t_b.sudo().with_context(gz_contrato_interno=True).write({"efeito_estado": "pendente"})
        self.assertNotIn(self.t_b, self._pendentes())

    # ── o histórico: TODO, desde o 1º termo, de todas as unidades ─────────
    def _migrar(self, versao_dir):
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "migrations", versao_dir, "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_mig_" + versao_dir.replace(".", "_"),
                                                      caminho)
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        self.env.flush_all()
        mig.migrate(self.env.cr, "19.0.2.26.0")
        self.env.registry.clear_cache("stable")
        self.env.invalidate_all()

    def test_atualizacao_reenvia_todo_o_historico_de_todas_as_unidades(self):
        """19/11 (dono): "sai todo o histórico, DESDE O INÍCIO. NÃO SÓ OS QUE NÃO FORAM ENVIADOS
        … que valha para todas as empresas" — o e-mail novo recebe o backup inteiro."""
        self.icp.set_param(CORTE, fields.Datetime.to_string(fields.Datetime.now()))
        todos = self.t_a | self.t_a_nasceu_b | self.t_b | self.t_todas_c
        todos.sudo().write({"gz_arquivo_email_em": fields.Datetime.now()})   # já enviados
        self.assertFalse(todos & self._pendentes())
        self._migrar("19.0.2.27.0")
        self.assertEqual(self.icp.get_param(CORTE), "2000-01-01 00:00:00")
        self.assertFalse(any(todos.mapped("gz_arquivo_email_em")))
        self.assertEqual(todos & self._pendentes(), todos)
        self.assertEqual(len(set(todos.mapped("company_id"))), 3)          # três unidades

    def test_teto_por_execucao_comporta_o_historico(self):
        from odoo.addons.gz_contratos_clinica.models import arquivo_email
        self.assertGreaterEqual(arquivo_email.TETO_POR_EXECUCAO, 1000)

    # ── o histórico ───────────────────────────────────────────────────────
    def test_atualizacao_reabre_o_historico(self):
        self.icp.set_param(CORTE, fields.Datetime.to_string(fields.Datetime.now()))
        self.assertNotIn(self.t_a, self._pendentes())          # assinado ontem: antes do corte
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "migrations", "19.0.2.26.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_mig_19_0_2_26_0", caminho)
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        self.env.flush_all()                     # no -u não há nada pendente do ORM
        mig.migrate(self.env.cr, "19.0.2.25.0")
        self.env.registry.clear_cache("stable")  # o -u sobe um registry novo; aqui, o cache do
        self.env.invalidate_all()                # get_param ("stable") e o dos registros
        self.assertEqual(self.icp.get_param(CORTE), "2000-01-01 00:00:00")
        self.assertIn(self.t_a, self._pendentes())
