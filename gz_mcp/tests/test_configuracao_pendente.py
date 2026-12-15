# -*- coding: utf-8 -*-
"""A ferramenta que responde "o que falta para operar?".

**Por que estes testes existem.** A versão anterior filtrava
`gz.clinica.procedimento` por `company_id` — campo que o modelo não tem,
porque procedimento é catálogo compartilhado. A ferramenta inteira
morria com `Invalid field`, e ninguém percebeu: não havia um único teste
que a executasse. O defeito só apareceu numa implantação real, na hora
em que ela seria útil.

A lição virou regra: ferramenta de diagnóstico precisa de teste que a
RODE, não só que confira o schema. Um `Invalid field` não é sutil — é
imediato, e qualquer chamada o pega.
"""
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged("post_install", "-at_install", "gz_config_pendente")
class TestConfiguracaoPendente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Tool = cls.env["ai.tool"]

    def _rodar(self, params=None):
        tool = self.Tool.search(
            [("name", "=", "configuracao_pendente")], limit=1)
        self.assertTrue(tool, "ferramenta não registrada")
        return tool.gz_configuracao_pendente(params or {})

    # ── O defeito que motivou tudo ────────────────────────────────────

    def test_a_ferramenta_roda_sem_estourar(self):
        """O teste que faltava — e que teria pego o `Invalid field`."""
        res = self._rodar({"company_id": self.company.id})
        self.assertIn("pendencias", res)
        self.assertIn("resumo", res)

    def test_procedimento_nao_e_filtrado_por_empresa(self):
        """Procedimento é catálogo compartilhado: não tem `company_id`.

        Se alguém reintroduzir o filtro, este teste falha com o mesmo
        `Invalid field` que a produção deu.
        """
        if "gz.clinica.procedimento" not in self.env:
            self.skipTest("gz_clinica ausente")
        self.assertNotIn(
            "company_id",
            self.env["gz.clinica.procedimento"]._fields,
            "se o modelo ganhou company_id, a verificação pode voltar "
            "a filtrar — mas conscientemente")
        self._rodar({"company_id": self.company.id})

    # ── A separação que faz a saída ser lida ──────────────────────────

    def test_separa_o_que_impede_do_que_atrapalha(self):
        res = self._rodar({"company_id": self.company.id})
        self.assertIn("impedem", res)
        self.assertIn("atrapalham", res)
        self.assertEqual(
            len(res["impedem"]) + len(res["atrapalham"]), res["total"])
        for p in res["impedem"]:
            self.assertEqual(p["gravidade"], "impede")

    def test_toda_pendencia_diz_onde_resolver(self):
        """Diagnóstico sem endereço é reclamação."""
        res = self._rodar({"company_id": self.company.id})
        for p in res["pendencias"]:
            self.assertTrue(p["onde"], "pendência sem 'onde': %s" % p)
            self.assertTrue(p["o_que"])

    # ── As verificações novas ─────────────────────────────────────────

    def test_aponta_falta_de_token_da_focus(self):
        """Quatro das cinco empresas não emitiam e nada dizia isso."""
        if "l10n_br_fiscal_api_token" not in self.env["res.company"]._fields:
            self.skipTest("gz_emissao_notas_focus ausente")
        self.company.sudo().l10n_br_fiscal_api_token = False
        res = self._rodar({"company_id": self.company.id})
        achou = [p for p in res["impedem"]
                 if "Focus" in p["o_que"] and "token" in p["o_que"].lower()]
        self.assertTrue(achou, "a falta do token precisa IMPEDIR")

    def test_token_presente_nao_gera_pendencia(self):
        if "l10n_br_fiscal_api_token" not in self.env["res.company"]._fields:
            self.skipTest("gz_emissao_notas_focus ausente")
        self.company.sudo().l10n_br_fiscal_api_token = "token-de-teste"
        res = self._rodar({"company_id": self.company.id})
        achou = [p for p in res["pendencias"]
                 if "Sem token da Focus" in p["o_que"]]
        self.assertFalse(achou)

    def test_aviso_da_focus_nao_registrado_aponta_onde_clicar(self):
        """26/09/2026: o critério é o aviso REGISTRADO, não o token."""
        if "l10n_br_focus_gatilho_id" not in self.env["res.company"]._fields:
            self.skipTest("gz_emissao_notas_focus sem o registro do aviso")
        self.company.sudo().write({"l10n_br_fiscal_api_token": "token-de-teste",
                                   "l10n_br_focus_webhook_token": "algum",
                                   "l10n_br_focus_gatilho_id": False})
        res = self._rodar({"company_id": self.company.id})
        achou = [p for p in res["atrapalham"]
                 if "Aviso da Focus não registrado" in p["o_que"]]
        self.assertTrue(achou, "token sem registro ainda é aviso que não chega")
        self.assertIn("Registrar aviso na Focus", achou[0]["onde"])

    def test_aviso_registrado_nao_gera_pendencia(self):
        if "l10n_br_focus_gatilho_id" not in self.env["res.company"]._fields:
            self.skipTest("gz_emissao_notas_focus sem o registro do aviso")
        self.company.sudo().write({"l10n_br_fiscal_api_token": "token-de-teste",
                                   "l10n_br_focus_gatilho_id": "123"})
        res = self._rodar({"company_id": self.company.id})
        self.assertFalse([p for p in res["pendencias"]
                          if "Aviso da Focus" in p["o_que"]])

    def test_aponta_diario_apontando_para_conta_arquivada(self):
        """O caso real: diário de venda apontava para conta arquivada.

        Veio do template genérico do Odoo (receita de REVENDA DE
        MERCADORIAS), e a conta foi arquivada ao enxugar o plano. A
        primeira fatura falharia sem dizer o porquê.
        """
        diario = self.env["account.journal"].search([
            ("company_id", "=", self.company.id),
            ("type", "=", "sale")], limit=1)
        if not diario or not diario.default_account_id:
            self.skipTest("sem diário de venda com conta padrão")
        conta = diario.default_account_id
        conta.sudo().active = False
        try:
            res = self._rodar({"company_id": self.company.id})
            achou = [p for p in res["impedem"]
                     if "arquivada" in p["o_que"]]
            self.assertTrue(achou, "conta arquivada precisa aparecer")
        finally:
            conta.sudo().active = True

    def test_aponta_diario_sem_conta_padrao(self):
        """26/09/2026: a correção antiga das contas arquivadas ESVAZIOU a
        conta dos diários; a ferramenta só olhava conta arquivada, e o
        diário vazio passou — toda linha sem conta era recusada."""
        diario = self.env["account.journal"].create({
            "name": "Compras sem conta (teste)", "code": "CSCT",
            "type": "purchase", "company_id": self.company.id})
        # O Odoo preenche a conta padrão ao criar: esvazia, como estava
        # na produção.
        diario.default_account_id = False
        res = self._rodar({"company_id": self.company.id})
        textos = " ".join(p["o_que"] for p in res["pendencias"])
        self.assertIn("Compras sem conta (teste) sem conta padrão", textos)

    def test_aponta_categoria_com_conta_arquivada(self):
        conta = self.env["account.account"].create({
            "name": "Receita arquivada (teste)", "code": "9.99.99.01",
            "account_type": "income", "company_ids": [(6, 0, [self.company.id])]})
        categoria = self.env["product.category"].with_company(
            self.company).create({"name": "Categoria morta (teste)",
                                  "property_account_income_categ_id": conta.id})
        conta.active = False
        res = self._rodar({"company_id": self.company.id})
        textos = " ".join(p["o_que"] for p in res["pendencias"])
        self.assertIn(categoria.complete_name, textos)
        self.assertIn("arquivada", textos)

    def test_aponta_imposto_sem_conta_de_recolhimento(self):
        """Imposto que calcula e não sabe onde lançar."""
        grupo = self.env["account.tax.group"].sudo().create({
            "name": "Grupo Teste Pendencia",
            "company_id": self.company.id})
        self.env["account.tax"].sudo().create({
            "name": "Imposto Teste Sem Conta",
            "amount": 5.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": self.company.id,
            "tax_group_id": grupo.id})
        res = self._rodar({"company_id": self.company.id})
        achou = [p for p in res["pendencias"]
                 if "conta de recolhimento" in p["o_que"]]
        self.assertTrue(achou)

    def test_aponta_ausencia_de_produto_de_servico(self):
        """Sem produto não há linha de fatura, e sem linha não há nota."""
        self.env["product.template"].sudo().search([
            ("type", "=", "service")]).write({"sale_ok": False})
        res = self._rodar({"company_id": self.company.id})
        achou = [p for p in res["impedem"]
                 if "produto de serviço" in p["o_que"]]
        self.assertTrue(achou)

    # ── Consolidado ───────────────────────────────────────────────────

    def test_consolidado_traz_a_quebra_por_empresa(self):
        """A pergunta de implantação é sobre o GRUPO, não sobre uma."""
        res = self._rodar({"consolidado": True})
        self.assertTrue(res.get("consolidado"))
        self.assertIn("por_empresa", res)
        self.assertIn("prontas_para_operar", res)
        self.assertEqual(len(res["por_empresa"]), res["empresas"])

    def test_consolidado_soma_o_que_impede(self):
        res = self._rodar({"consolidado": True})
        soma = sum(r["impedem_operar"] for r in res["por_empresa"])
        self.assertEqual(soma, res["impedem_operar"])

    def test_subconjunto_de_empresas(self):
        res = self._rodar({"company_ids": [self.company.id]})
        self.assertEqual(res["empresas"], 1)
