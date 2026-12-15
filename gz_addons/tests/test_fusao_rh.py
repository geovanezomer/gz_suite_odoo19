# -*- coding: utf-8 -*-
"""Integridade da absorção do gz_rh_documentos pelo gz_addons.

Última etapa da consolidação. A menor das cinco, mas com uma
característica própria: o módulo absorvido ESTENDIA o absorvedor. O
``ir_attachment_rh`` chama ``super()._gz_modelos_documentaveis()``, cuja
implementação base vive no ``ir_attachment_documento`` do mesmo módulo.

Isso torna a ordem de import decisiva de um jeito que as etapas
anteriores não tinham: invertida, o super() não encontra a base e
``hr.employee`` deixa de ser modelo documentável — sem erro, apenas com
a constraint recusando todo anexo de funcionário.
"""
import os
import pathlib

from odoo.exceptions import ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

MODULO_EXTINTO = "gz_rh_documentos"


@tagged("post_install", "-at_install", "gz_fusao_rh")
class TestFusaoRh(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = pathlib.Path(get_module_path("gz_addons"))

    # ── O motor de documentos aceita funcionário ──────────────────────

    def test_hr_employee_e_documentavel(self):
        """A extensão precisa ter sido aplicada sobre a base.

        Se ir_attachment_rh carregar ANTES de ir_attachment_documento,
        o super() não encontra a implementação e esta lista volta a ter
        só res.partner — a constraint então recusa todo anexo de
        funcionário, e o sintoma aparece só na hora de anexar.
        """
        modelos = self.env["ir.attachment"]._gz_modelos_documentaveis()
        self.assertIn("res.partner", modelos)
        self.assertIn("hr.employee", modelos)

    def _tipo_identificacao(self):
        """O tipo "documento de identificação", garantidamente ativo.

        Os testes referenciavam gz_addons.tipo_doc_rh_identificacao
        direto. Isso quebrou na primeira base com uso real: alguém
        DESATIVOU o tipo no gzcon — operação legítima, se a clínica
        decidiu não exigir mais RG/CNH.

        O teste verifica o MECANISMO de pendência, não a política de
        quais documentos a clínica exige. Reativar no escopo do teste
        mantém as duas coisas separadas: a base decide o que exigir, o
        teste verifica se a exigência funciona.

        active volta ao original no rollback do teste.
        """
        # env.ref e NÃO self._tipo_identificacao(): a substituição em
        # massa que criou este helper trocou também a chamada aqui
        # dentro, e ele passou a invocar a si mesmo —
        # RecursionError em seis testes que antes passavam.
        tipo = self.env.ref("gz_addons.tipo_doc_rh_identificacao")
        # active E obrigatorio: a pendência só aparece se as duas
        # estiverem ligadas. No gzcon o tipo estava desativado, e
        # reativar sozinho não bastava — `obrigatorio` não tem default
        # no modelo, então pode estar falso em base com uso real.
        #
        # Garantir os dois no escopo do teste mantém a separação: a base
        # decide o que exigir, o teste verifica se a exigência funciona.
        tipo.write({"active": True, "obrigatorio": True,
                    "aplica_a_funcionario": True})
        return tipo

    def test_ordem_de_import_preserva_a_base(self):
        init = (self.raiz / "models" / "__init__.py").read_text(
            encoding="utf-8")
        ordem = [l.split("import ")[1].strip() for l in init.split("\n")
                 if l.startswith("from . import ")]
        self.assertIn("ir_attachment_documento", ordem)
        self.assertIn("ir_attachment_rh", ordem)
        self.assertGreater(
            ordem.index("ir_attachment_rh"),
            ordem.index("ir_attachment_documento"),
            "a extensão de RH é importada antes da base do motor")

    def test_anexo_em_funcionario_aceito(self):
        """Ponta a ponta: o que a constraint recusaria se a ordem
        estivesse errada."""
        tipo = self._tipo_identificacao()
        emp = self.env["hr.employee"].create(
            {"name": "Fusão RH", "gz_cpf": "529.982.247-25"})
        anexo = self.env["ir.attachment"].create({
            "name": "rg.pdf", "type": "binary", "datas": b"dGVzdGU=",
            "res_model": "hr.employee", "res_id": emp.id,
            "gz_tipo_documento_id": tipo.id,
        })
        self.assertTrue(anexo.gz_documento_rh)

    def test_modelo_nao_documentavel_continua_recusado(self):
        """A lista é fechada de propósito: acrescentar hr.employee não
        pode ter aberto para qualquer modelo."""
        tipo = self._tipo_identificacao()
        with self.assertRaises(ValidationError):
            self.env["ir.attachment"].create({
                "name": "x.pdf", "type": "binary", "datas": b"dGVzdGU=",
                "res_model": "res.company", "res_id": self.env.company.id,
                "gz_tipo_documento_id": tipo.id,
            })

    # ── Dados migrados de módulo ──────────────────────────────────────

    def test_xmlids_de_rh_resolvem_no_modulo_novo(self):
        for xmlid in ("gz_addons.contract_type_clt",
                      "gz_addons.contract_type_pj",
                      "gz_addons.tipo_doc_rh_identificacao",
                      "gz_addons.tipo_doc_rh_exame_admissional",
                      "gz_addons.tipo_doc_rh_reservista"):
            self.assertTrue(
                self.env.ref(xmlid, raise_if_not_found=False),
                "xmlid não migrado: %s" % xmlid)

    def test_campos_de_rh_no_funcionario(self):
        campos = self.env["hr.employee"]._fields
        for campo in ("gz_cpf", "gz_titulo_eleitor", "gz_vinculo",
                      "gz_data_admissao", "gz_documentos_faltando"):
            self.assertIn(campo, campos, "campo %s sumiu" % campo)

    def test_cron_de_rh_ativo(self):
        cron = self.env.ref("gz_addons.cron_gz_avisar_documentos_rh",
                            raise_if_not_found=False)
        self.assertTrue(cron, "o cron de aviso de vencimento sumiu")
        self.assertTrue(cron.active)

    def test_catalogo_unico_de_tipos(self):
        """Contatos e funcionários compartilham gz.tipo.documento — a
        razão de os campos de aplicabilidade viverem no gz_addons."""
        Tipos = self.env["gz.tipo.documento"]
        self.assertTrue(Tipos.search([("aplica_a_funcionario", "=", True)]))
        self.assertTrue(Tipos.search([("aplica_a_pessoa_fisica", "=", True)]))

    # ── Nada sobrou ───────────────────────────────────────────────────

    def test_modulo_antigo_desinstalado(self):
        instalado = self.env["ir.module.module"].search([
            ("name", "=", MODULO_EXTINTO), ("state", "=", "installed")])
        self.assertFalse(instalado)

    def test_sem_xmlid_orfao(self):
        orfaos = self.env["ir.model.data"].search(
            [("module", "=", MODULO_EXTINTO)])
        self.assertFalse(orfaos, "%s xmlid(s) órfão(s)" % len(orfaos))

    # ── Fecho da consolidação ─────────────────────────────────────────

    def test_nenhum_modulo_extinto_da_consolidacao_sobreviveu(self):
        """Fecho das cinco etapas: os dez módulos que deixaram de
        existir não podem estar instalados nem referenciados."""
        extintos = [
            "whatsapp_launch_manager",
            "gz_cobranca_br", "gz_cobranca_whatsapp",
            "gz_crm_automation", "gz_crm_automation_whatsapp",
            "gz_alertas_financeiros", "gz_alertas_whatsapp",
            "gz_fluxo_projetado", "gz_painel_financeiro",
            "odoo_mcp_manager", "gz_importacao_mcp_notas", "gz_mcp_gestao",
            MODULO_EXTINTO,
        ]
        instalados = self.env["ir.module.module"].search([
            ("name", "in", extintos), ("state", "=", "installed")])
        self.assertFalse(
            instalados, "ainda instalados: %s" % instalados.mapped("name"))

    # Módulos de FUNÇÕES, sem modelo Odoo: importados diretamente por
    # quem os usa, como os parsers do gz_mcp. Declará-los no __init__
    # não faria diferença — e o teste reprovava comportamento correto.
    UTILITARIOS = {"gz_cnpj_api", "gz_dias_uteis"}

    def test_todo_arquivo_de_modelo_declarado(self):
        pasta = self.raiz / "models"
        arquivos = {f[:-3] for f in os.listdir(pasta)
                    if f.endswith(".py") and f != "__init__.py"}
        arquivos -= self.UTILITARIOS
        declarados = {l.split()[-1]
                      for l in (pasta / "__init__.py").read_text(
                          encoding="utf-8").split("\n")
                      if l.startswith("from . import ")}
        self.assertFalse(
            arquivos - declarados,
            "modelos não declarados: %s" % (arquivos - declarados))
