# -*- coding: utf-8 -*-
"""Rotinas do dia a dia: agrupamento, guia, adiantamento e analítica.

Todas as ferramentas testadas aqui são **wrapper sobre recurso nativo do
Odoo** — nenhum modelo novo. O que os testes protegem é a decisão de
qual recurso nativo usar, porque é aí que se erra:

* **guia de imposto** → `in_receipt`, não `in_invoice` nem lançamento de
  diário. `in_invoice` obrigaria a fingir que existe nota do
  fornecedor; lançamento de diário tiraria a guia do contas a pagar,
  que é justamente onde ela precisa aparecer.
* **adiantamento** → `account.payment` sem fatura vinculada. O Odoo
  trata assim desde sempre; criar um modelo "adiantamento" seria
  reimplementar o que já existe, e pior, em paralelo.
* **analítica** → `analytic_distribution`, com as chaves em TEXTO. Int
  não casa e a distribuição some sem erro.

Rodar com:
    odoo -d gzcon --test-enable -u gz_mcp --test-tags gz_rotinas \\
         --stop-after-init
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


class _BaseRotinas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        for modelo in ("account.move", "account.move.line", "account.account",
                       "account.journal", "account.payment", "res.partner"):
            cls._liberar(modelo, allow_create=True, allow_update=True)
        cls.env.user.gz_alcada_maxima = 0
        cls.env.user.gz_alcada_registros = 0

    @classmethod
    def _liberar(cls, model_name, **extras):
        if model_name not in cls.env:
            return
        model_id = cls.env["ir.model"]._get_id(model_name)
        vals = dict({"allow_read": True}, **extras)
        regra = cls.env["ai.tool.access"].with_context(
            active_test=False).search([("model_id", "=", model_id)], limit=1)
        if regra:
            regra.write(dict(vals, active=True))
        else:
            cls.env["ai.tool.access"].create(dict(vals, model_id=model_id))

    @classmethod
    def _ferramenta(cls, nome):
        tool = cls.env["ai.tool"].with_context(active_test=False).search(
            [("name", "=", nome)], limit=1)
        if tool:
            tool.active = True
            return tool
        return cls.env["ai.tool"].create({
            "name": nome, "description": nome, "implementation": "builtin"})

    @classmethod
    def _conta(cls, tipo, sufixo):
        Conta = cls.env["account.account"]
        conta = Conta.search([("account_type", "=", tipo)], limit=1)
        return conta or Conta.create({
            "code": "8888%s" % sufixo, "name": "GZ Rotina %s" % sufixo,
            "account_type": tipo})


@tagged("post_install", "-at_install", "gz_rotinas")
class TestAgruparRegistros(_BaseRotinas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ferramenta = cls._ferramenta("agrupar_registros")

    def test_agrupa_e_soma(self):
        r = self.ferramenta.execute({
            "model": "account.move.line",
            "groupby": ["account_id"],
            "aggregates": ["balance:sum", "__count"],
            "limit": 5,
        })
        self.assertIn("linhas", r)
        self.assertIn("agrupado_por", r)
        self.assertIn("api", r, "O retorno deve dizer qual API foi usada.")

    def test_api_usada_e_declarada(self):
        """A API mudou entre versões; saber qual respondeu evita
        depurar às cegas quando o resultado surpreender."""
        r = self.ferramenta.execute({
            "model": "account.move.line", "groupby": ["journal_id"]})
        self.assertIn(r["api"],
                      ("formatted_read_group", "_read_group", "read_group"))

    def test_sem_groupby_e_recusado_apontando_a_alternativa(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"model": "account.move.line",
                                     "groupby": []})
        self.assertIn("count_only", str(ctx.exception))

    def test_agregado_sem_funcao_ensina_o_formato(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "model": "account.move.line", "groupby": ["journal_id"],
                "aggregates": ["balance"]})
        self.assertIn("campo:funcao", str(ctx.exception))

    def test_funcao_desconhecida_lista_as_validas(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "model": "account.move.line", "groupby": ["journal_id"],
                "aggregates": ["balance:mediana"]})
        self.assertIn("sum", str(ctx.exception))

    def test_campo_de_agrupamento_inexistente_e_recusado(self):
        with self.assertRaises(UserError):
            self.ferramenta.execute({
                "model": "account.move.line",
                "groupby": ["campo_que_nao_existe"]})

    def test_granularidade_em_data_e_aceita(self):
        """`date:month` é sintaxe válida e não pode ser barrada pela
        validação de campo."""
        r = self.ferramenta.execute({
            "model": "account.move.line", "groupby": ["date:month"],
            "aggregates": ["balance:sum"], "limit": 12})
        self.assertIn("linhas", r)

    def test_many2one_vem_legivel(self):
        """Tupla (id, nome) e recordset viram o mesmo formato — o
        assistente não precisa saber qual versão do Odoo respondeu."""
        r = self.ferramenta.execute({
            "model": "account.move.line", "groupby": ["journal_id"],
            "limit": 3})
        for linha in r["linhas"]:
            valor = linha.get("journal_id")
            if valor:
                self.assertIn("id", valor)
                self.assertIn("nome", valor)


@tagged("post_install", "-at_install", "gz_rotinas")
class TestGuiaImposto(_BaseRotinas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ferramenta = cls._ferramenta("guia_lancar")
        cls.despesa = cls._conta("expense", "10")

    def _guia(self, **extra):
        vals = {
            "valor": 1250.00,
            "vencimento": "2026-09-20",
            "conta": self.despesa.code,
            "descricao": "DAS competência 08/2026",
        }
        vals.update(extra)
        return self.ferramenta.execute(vals)

    def test_guia_vira_recibo_de_compra(self):
        """`in_receipt` é o tipo nativo para despesa sem documento
        fiscal do fornecedor — que é o que uma guia é."""
        r = self._guia()
        move = self.env["account.move"].browse(r["move_id"])
        self.assertEqual(move.move_type, "in_receipt")

    def test_guia_entra_no_contas_a_pagar_com_vencimento(self):
        """Sem vencimento a guia não aparece no fluxo projetado nem no
        alerta de vencidos — que é a razão de lançá-la."""
        r = self._guia()
        move = self.env["account.move"].browse(r["move_id"])
        self.assertEqual(str(move.invoice_date_due), "2026-09-20")

    def test_sem_vencimento_e_recusado(self):
        with self.assertRaises(UserError) as ctx:
            self._guia(vencimento=None)
        self.assertIn("fluxo de caixa", str(ctx.exception))

    def test_sem_conta_recusa_explicando_por_que(self):
        """Agrupar todos os tributos numa conta só embaralha a apuração."""
        with self.assertRaises(UserError) as ctx:
            self._guia(conta=None)
        self.assertIn("conta própria", str(ctx.exception))

    def test_orgao_e_criado_na_primeira_vez(self):
        """Cadastro faltando não pode fazer o operador desistir da rotina."""
        r = self._guia(orgao="Prefeitura de Morro da Fumaça")
        self.assertIn("Morro", r["parceiro"])

    def test_nasce_em_rascunho(self):
        self.assertEqual(self._guia()["estado"], "draft")

    def test_auto_post_posta(self):
        self.assertEqual(self._guia(auto_post=True)["estado"], "posted")

    def test_guia_nao_leva_imposto_sobre_imposto(self):
        r = self._guia()
        move = self.env["account.move"].browse(r["move_id"])
        self.assertFalse(move.invoice_line_ids.mapped("tax_ids"))



@tagged("post_install", "-at_install", "gz_rotinas")
class TestAdiantamento(_BaseRotinas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registrar = cls._ferramenta("adiantamento_registrar")
        cls.abater = cls._ferramenta("adiantamento_abater")
        cls.fornecedor = cls.env["res.partner"].create(
            {"name": "Fornecedor Adiantamento", "supplier_rank": 1})
        cls.outro = cls.env["res.partner"].create(
            {"name": "Outro Fornecedor", "supplier_rank": 1})

    _proximo_documento = 95000

    def _fatura_de(self, parceiro, valor, postar=True):
        """Fatura de fornecedor, com número de documento quando exigido.

        Nesta base o `l10n_latam_invoice_document` recusa postar fatura
        de compra sem `l10n_latam_document_number`.
        """
        Move = self.env["account.move"]
        vals = {
            "move_type": "in_invoice",
            "partner_id": parceiro.id,
            "invoice_date": fields.Date.context_today(Move),
            "invoice_line_ids": [(0, 0, {
                "name": "Serviço", "quantity": 1, "price_unit": valor})],
        }
        if "l10n_latam_document_number" in Move._fields:
            type(self)._proximo_documento += 1
            vals["l10n_latam_document_number"] = str(
                self._proximo_documento)
        fatura = Move.create(vals)
        if postar:
            fatura.action_post()
        return fatura

    def test_adiantamento_usa_payment_nativo(self):
        """Não há modelo próprio: o Odoo já trata adiantamento como
        pagamento sem fatura vinculada."""
        r = self.registrar.execute({
            "partner_id": self.fornecedor.id, "valor": 500.0})
        pagamento = self.env["account.payment"].browse(r["payment_id"])
        self.assertEqual(pagamento.payment_type, "outbound")
        self.assertEqual(pagamento.partner_type, "supplier")

    def test_sem_fornecedor_e_recusado(self):
        """Adiantamento sem parceiro vira saída de caixa sem
        contrapartida — não pode ser abatido depois."""
        with self.assertRaises(UserError) as ctx:
            self.registrar.execute({"valor": 500.0})
        self.assertIn("abatido", str(ctx.exception))

    def test_sem_valor_e_recusado(self):
        with self.assertRaises(UserError):
            self.registrar.execute({"partner_id": self.fornecedor.id})

    def test_abater_entre_parceiros_diferentes_e_recusado(self):
        """Esconderia um crédito que continua devido."""
        r = self.registrar.execute({
            "partner_id": self.fornecedor.id, "valor": 300.0})
        fatura = self._fatura_de(self.outro, 300.0, postar=True)
        with self.assertRaises(UserError) as ctx:
            self.abater.execute({"payment_id": r["payment_id"],
                                 "move_id": fatura.id})
        self.assertIn("parceiros diferentes", str(ctx.exception))

    def test_abater_fatura_em_rascunho_e_recusado(self):
        r = self.registrar.execute({
            "partner_id": self.fornecedor.id, "valor": 300.0})
        fatura = self._fatura_de(self.fornecedor, 300.0, postar=False)
        with self.assertRaises(UserError) as ctx:
            self.abater.execute({"payment_id": r["payment_id"],
                                 "move_id": fatura.id})
        self.assertIn("postada", str(ctx.exception))


@tagged("post_install", "-at_install", "gz_rotinas")
class TestAnaliticaAplicar(_BaseRotinas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ferramenta = cls._ferramenta("analitica_aplicar")
        cls.plano = cls.env["account.analytic.plan"].search([], limit=1) or \
            cls.env["account.analytic.plan"].create({"name": "GZ Plano"})
        cls.cc1 = cls.env["account.analytic.account"].create(
            {"name": "Centro A", "plan_id": cls.plano.id})
        cls.cc2 = cls.env["account.analytic.account"].create(
            {"name": "Centro B", "plan_id": cls.plano.id})
        cls.fornecedor = cls.env["res.partner"].create(
            {"name": "Fornecedor Analitica", "supplier_rank": 1})

    _proximo_documento = 90000

    def _fatura(self):
        """Fatura de fornecedor postada.

        `l10n_latam_document_number` é obrigatório nesta base: o
        `l10n_latam_invoice_document` recusa postar fatura de compra sem
        número de documento — "Defina o número do documento nas
        seguintes faturas". Faz sentido, porque nota de entrada TEM
        número, mas os testes precisam informá-lo.
        """
        Move = self.env["account.move"]
        vals = {
            "move_type": "in_invoice",
            "partner_id": self.fornecedor.id,
            "invoice_date": fields.Date.context_today(Move),
            "invoice_line_ids": [(0, 0, {
                "name": "Aluguel", "quantity": 1, "price_unit": 2000.0})],
        }
        if "l10n_latam_document_number" in Move._fields:
            type(self)._proximo_documento += 1
            vals["l10n_latam_document_number"] = str(
                self._proximo_documento)
        move = Move.create(vals)
        move.action_post()
        return move

    def test_distribuicao_que_nao_soma_cem_e_recusada(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "move_id": self._fatura().id,
                "distribuicao": {str(self.cc1.id): 60}})
        self.assertIn("Nada foi gravado", str(ctx.exception))

    def test_aplica_distribuicao_nas_linhas(self):
        move = self._fatura()
        r = self.ferramenta.execute({
            "move_id": move.id,
            "distribuicao": {str(self.cc1.id): 100}})
        self.assertGreater(r["afetadas"], 0)
        linha = move.line_ids.filtered(
            lambda l: l.display_type == "product")[:1]
        self.assertTrue(linha.analytic_distribution)

    def test_por_padrao_preserva_o_que_ja_tem(self):
        """Sobrescrever centro de custo sem pedir apaga uma decisão que
        alguém tomou."""
        move = self._fatura()
        self.ferramenta.execute({
            "move_id": move.id, "distribuicao": {str(self.cc1.id): 100}})
        r = self.ferramenta.execute({
            "move_id": move.id, "distribuicao": {str(self.cc2.id): 100}})
        self.assertEqual(r["afetadas"], 0)
        self.assertIn("preservad", r["aviso"])

    def test_sobrescreve_quando_pedido(self):
        move = self._fatura()
        self.ferramenta.execute({
            "move_id": move.id, "distribuicao": {str(self.cc1.id): 100}})
        r = self.ferramenta.execute({
            "move_id": move.id,
            "distribuicao": {str(self.cc2.id): 100},
            "somente_sem_distribuicao": False})
        self.assertGreater(r["afetadas"], 0)
        self.assertTrue(r["sobrescreveu_existentes"])

    def test_chaves_viram_texto(self):
        """O campo é JSON e o Odoo espera a chave como string. Int não
        casa, e a distribuição some sem erro."""
        move = self._fatura()
        self.ferramenta.execute({
            "move_id": move.id, "distribuicao": {self.cc1.id: 100}})
        linha = move.line_ids.filtered(
            lambda l: l.analytic_distribution)[:1]
        self.assertTrue(linha)
        self.assertTrue(all(isinstance(k, str)
                            for k in linha.analytic_distribution))

    def test_sem_lancamento_e_recusado(self):
        with self.assertRaises(UserError):
            self.ferramenta.execute({"distribuicao": {str(self.cc1.id): 100}})
