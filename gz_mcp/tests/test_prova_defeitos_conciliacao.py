# -*- coding: utf-8 -*-
"""T0.2 — Prova do vermelho: defeitos D-1..D-8 da conciliação atual.

Cada teste afirma o comportamento CORRETO e, portanto, FALHA contra o
código atual de `gz_mcp` / `gz_financeiro_br`. Eles são a régua do
módulo novo (`gz_conciliacao`): os equivalentes lá têm de passar.

Não entram na suíte padrão (`-standard`). Rodar:

    --test-tags gzc_prova

Regras seguidas:
* sem mock da fonte que contém a regra (D-1 passa pelo árbitro real);
* `patch` só para OBSERVAR chamadas (D-8), sempre delegando ao original;
* cada teste monta seus próprios dados (3 empresas com plano genérico).
"""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

DIA = date(2031, 5, 15)
TIPOS_TITULO = ("asset_receivable", "liability_payable")


class _CenarioConciliacao(TransactionCase):
    """Três empresas (A = atual, B, C), banco com transitória em cada uma."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for modelo in ("account.bank.statement.line", "account.move",
                       "account.move.line", "account.account",
                       "account.journal", "res.partner", "account.payment",
                       "gz.conciliacao.memoria", "gz.conta.memoria",
                       "gz.conciliacao.decisao"):
            cls._liberar(modelo, allow_create=True, allow_update=True,
                         allow_unlink=True)
        cls.env.user.gz_alcada_maxima = 0

        cls.emp_a = cls.env.company
        cls.emp_a.gz_alcada_padrao = 0
        cls.emp_b = cls._empresa("GZC Prova B")
        cls.emp_c = cls._empresa("GZC Prova C")
        cls.env.user.company_ids |= cls.emp_b | cls.emp_c

        cls.banco_a = cls._banco(cls.emp_a)
        cls.banco_b = cls._banco(cls.emp_b)
        cls.banco_c = cls._banco(cls.emp_c)

        # Parceiro compartilhado (company_id vazio), como na Convsul.
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Zeta Ortodontia Prova", "company_id": False})

        cls.Ferramenta = cls.env["ai.tool"].sudo()

    # ── montagem ───────────────────────────────────────────────────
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
    def _empresa(cls, nome):
        empresa = cls.env["res.company"].create({
            "name": nome, "currency_id": cls.env.company.currency_id.id,
            "country_id": cls.env.company.country_id.id})
        cls.env.user.company_ids |= empresa
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=empresa, install_demo=False)
        return empresa

    @classmethod
    def _banco(cls, empresa):
        banco = cls.env["account.journal"].search([
            ("type", "=", "bank"), ("company_id", "=", empresa.id)],
            limit=1)
        assert banco and banco.suspense_account_id, (
            "setup: empresa %s sem banco com transitória" % empresa.name)
        banco.suspense_account_id.reconcile = True
        return banco

    def _conta(self, empresa, tipo):
        conta = self.env["account.account"].with_company(empresa).search([
            ("account_type", "=", tipo),
            ("company_ids", "in", empresa.id)], limit=1)
        self.assertTrue(conta, "setup: %s sem conta %s" % (empresa.name, tipo))
        return conta

    def _diario_geral(self, empresa):
        return self.env["account.journal"].search([
            ("type", "=", "general"), ("company_id", "=", empresa.id)],
            limit=1)

    def _titulo(self, empresa, valor, parceiro=None, data=DIA,
                tipo="asset_receivable"):
        """Título em aberto (lançamento postado) — devolve a linha."""
        parceiro = parceiro or self.parceiro
        conta_titulo = self._conta(empresa, tipo)
        receber = tipo == "asset_receivable"
        contra = self._conta(empresa, "income" if receber else "expense")
        move = self.env["account.move"].with_company(empresa).create({
            "move_type": "entry", "date": data, "ref": "Título prova",
            "company_id": empresa.id,
            "journal_id": self._diario_geral(empresa).id,
            "line_ids": [
                (0, 0, {"account_id": conta_titulo.id,
                        "partner_id": parceiro.id,
                        "name": "Título prova",
                        "date_maturity": data,
                        "debit": valor if receber else 0.0,
                        "credit": 0.0 if receber else valor}),
                (0, 0, {"account_id": contra.id, "name": "Contrapartida",
                        "debit": 0.0 if receber else valor,
                        "credit": valor if receber else 0.0}),
            ]})
        move.action_post()
        return move.line_ids.filtered(lambda l: l.account_id == conta_titulo)

    def _linha(self, empresa, valor, ref, parceiro=None, data=DIA):
        banco = {self.emp_a: self.banco_a, self.emp_b: self.banco_b,
                 self.emp_c: self.banco_c}[empresa]
        vals = {"journal_id": banco.id, "date": data,
                "payment_ref": ref, "amount": valor}
        if parceiro:
            vals["partner_id"] = parceiro.id
        return self.env["account.bank.statement.line"].with_company(
            empresa).create(vals)

    def _verde_titulo(self, linha, titulo):
        """Sugestão verde de título como a fila a grava."""
        linha.gz_calcular_sugestao()
        if (linha.gz_sugestao_acao != "titulo"
                or linha.gz_sugestao_move_line_id != titulo):
            linha.sudo().write({"gz_sugestao_acao": "titulo",
                                "gz_sugestao_confianca": 95,
                                "gz_sugestao_move_line_id": titulo.id})
        self.assertEqual(linha.gz_sugestao_faixa, "verde",
                         "setup: a linha precisa estar verde")


@tagged("-standard", "gzc_prova", "post_install", "-at_install")
class TestProvaDefeitosConciliacao(_CenarioConciliacao):

    # ── D-1 ────────────────────────────────────────────────────────
    def test_d1_titulo_parcial_nao_vira_verde(self):
        """Banco 300 × título 1.000: pagamento parcial, nunca verde."""
        titulo = self._titulo(self.emp_a, 1000.0)
        linha = self._linha(self.emp_a, 300.0, "DEPOSITO DIVERSO PROVA")

        # Pontuação real do sugeridor (0-100) para o título parcial.
        candidatos = self.Ferramenta._gz_candidatos_pontuados(linha)
        do_titulo = [c for c in candidatos if c["aml"] == titulo]
        self.assertTrue(do_titulo, "setup: o título parcial é candidato")
        pontuacao = do_titulo[0]["pontuacao"]

        # Caminho real da fila: gz_calcular_sugestao → árbitro (sem mock).
        linha.gz_calcular_sugestao()
        self.assertEqual(linha.gz_sugestao_move_line_id, titulo,
                         "setup: o árbitro escolheu o título parcial")
        self.assertLess(
            linha.gz_sugestao_confianca, 90,
            "D-1: título parcial (pontuação real %s/100) virou confiança "
            "%s/faixa %s no árbitro" % (pontuacao,
                                        linha.gz_sugestao_confianca,
                                        linha.gz_sugestao_faixa))
        self.assertNotEqual(linha.gz_sugestao_faixa, "verde")

    # ── D-2 ────────────────────────────────────────────────────────
    def test_d2_banco_menor_que_titulo_com_conta_de_tarifa(self):
        """Banco 100,00 × título 100,13 com conta de tarifa configurada."""
        tarifa = self.env["account.account"].with_company(self.emp_a).create({
            "code": "3.99.31.02", "name": "Tarifas bancárias prova",
            "account_type": "expense",
            "company_ids": [(6, 0, [self.emp_a.id])]})
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_mcp.conta_tarifa_bancaria.%s" % self.emp_a.id, str(tarifa.id))
        titulo = self._titulo(self.emp_a, 100.13)
        linha = self._linha(self.emp_a, 100.00, "PIX RECEBIDO ZETA ORTO",
                            parceiro=self.parceiro)

        try:
            self.env["ai.tool"]._gz_conciliar_aplicar({
                "statement_line_id": linha.id, "move_line_id": titulo.id})
        except UserError as exc:
            self.fail("D-2: aplicar com diferença de -0,13 falhou "
                      "(diferença lançada no mesmo lado): %s"
                      % str(exc).splitlines()[0][:300])

        move = linha.move_id
        self.assertEqual(move.state, "posted")
        self.assertAlmostEqual(sum(move.line_ids.mapped("debit")),
                               sum(move.line_ids.mapped("credit")), 2,
                               "D-2: move do extrato desbalanceado")
        titulo.invalidate_recordset()
        self.assertTrue(titulo.reconciled, "D-2: título não quitado")
        dif = move.line_ids.filtered(lambda l: l.account_id == tarifa)
        self.assertAlmostEqual(dif.debit, 0.13, 2,
                               "D-2: tarifa deve ser débito de 0,13")

    # ── D-3 ────────────────────────────────────────────────────────
    def _linha_classificada_hoje(self):
        hoje = date.today()
        despesa = self._conta(self.emp_a, "expense")
        linha = self._linha(self.emp_a, -50.0, "TARIFA PACOTE SERVICOS PROVA",
                            data=hoje)
        self.Ferramenta._gz_reclassificar(
            linha, self.Ferramenta._gz_linha_suspensa(linha),
            [{"account_id": despesa.id, "valor": 50.0}], None)
        self.assertTrue(linha.is_reconciled, "setup: linha classificada")
        return linha, despesa

    def test_d3_cron_reforcar_idempotente_memoria_conciliacao(self):
        linha, despesa = self._linha_classificada_hoje()
        Memoria = self.env["gz.conciliacao.memoria"]
        assinatura = Memoria._gz_assinatura(linha.payment_ref)
        dominio = [("assinatura", "=", assinatura),
                   ("company_id", "=", self.emp_a.id),
                   ("account_id", "=", despesa.id)]
        Cron = self.env["gz.conta.memoria"]

        def ocorrencias():
            Memoria.invalidate_model(["ocorrencias"])
            return sum(Memoria.search(dominio).mapped("ocorrencias"))

        # T18: a correção escolhida para D-3 é o cron NÃO reforçar mais a
        # memória de conciliação (o aprendizado foi para o gz_conciliacao,
        # idempotente). A prova: rodar o cron 2x sobre a MESMA linha não
        # muda a contagem. Contra o código antigo: 0 -> 1 -> 2 (vermelho).
        n0 = ocorrencias()
        Cron.gz_cron_reforcar()
        n1 = ocorrencias()
        Cron.gz_cron_reforcar()
        n2 = ocorrencias()
        self.assertEqual(
            (n1, n2), (n0, n0),
            "D-3: rodar gz_cron_reforcar 2x sobre a MESMA linha mudou "
            "ocorrencias de %s para %s e %s" % (n0, n1, n2))

    def test_d3_cron_reforcar_idempotente_memoria_conta(self):
        hoje = date.today()
        receita = self._conta(self.emp_a, "income")
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": self.parceiro.id,
            "invoice_date": hoje, "date": hoje,
            "company_id": self.emp_a.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Servico odontologico prova", "quantity": 1,
                "price_unit": 250.0, "account_id": receita.id,
                "tax_ids": [(5, 0, 0)]})]})
        fatura.action_post()
        Memoria = self.env["gz.conta.memoria"]
        dominio = [("partner_id", "=", self.parceiro.id),
                   ("company_id", "=", self.emp_a.id),
                   ("account_id", "=", receita.id)]

        Memoria.gz_cron_reforcar()
        n1 = {m.id: m.ocorrencias for m in Memoria.search(dominio)}
        self.assertTrue(n1, "setup: o reforço aprendeu a fatura")

        Memoria.gz_cron_reforcar()
        n2 = {m.id: m.ocorrencias for m in Memoria.search(dominio)}
        self.assertEqual(
            n2, n1,
            "D-3: rodar gz_cron_reforcar 2x sobre a MESMA fatura mudou "
            "ocorrencias de %s para %s" % (n1, n2))

    # ── D-4 ────────────────────────────────────────────────────────
    def test_d4_aprender_conta_linha_sem_parceiro_na_empresa_da_linha(self):
        """Linha sem parceiro em B, usuário com empresa atual A."""
        fornecedor = self.env["res.partner"].create(
            {"name": "Delta Suprimentos Odonto", "company_id": False})
        despesa_b = self._conta(self.emp_b, "expense")
        linha = self._linha(self.emp_b, -200.0,
                            "PIX ENVIADO DELTA SUPRIMENTOS ODONTO")
        self.assertFalse(linha.partner_id)
        # Precondição: o adivinhador (dict) reconhece o parceiro do texto.
        # O adivinhador recebe o dict da transação OFX e devolve o id.
        self.assertEqual(
            self.Ferramenta._gz_adivinhar_parceiro(
                {"descricao": linha.payment_ref,
                 "contraparte": linha.payment_ref}), fornecedor.id,
            "setup: o parceiro é reconhecível pelo histórico")

        Ferramenta = self.env["ai.tool"].with_context(
            allowed_company_ids=[self.emp_a.id, self.emp_b.id]).sudo()
        self.assertEqual(Ferramenta.env.company, self.emp_a)
        Ferramenta._gz_aprender_conta(
            linha, [{"account_id": despesa_b.id, "valor": 200.0}])

        aprendidas = self.env["gz.conta.memoria"].sudo().search(
            [("partner_id", "=", fornecedor.id)])
        self.assertTrue(
            aprendidas.filtered(lambda m: m.company_id == self.emp_b),
            "D-4: nada aprendido na empresa B (aprendidas: %s)" % [
                (m.company_id.name, m.account_id.code) for m in aprendidas])
        self.assertFalse(
            aprendidas.filtered(lambda m: m.company_id != self.emp_b),
            "D-4: aprendizado gravado na empresa errada")

    def test_d4_aprender_conta_grava_na_empresa_da_linha(self):
        """Linha COM parceiro em B, usuário com empresa atual A."""
        fornecedor = self.env["res.partner"].create(
            {"name": "Omega Insumos Prova", "company_id": False})
        despesa_b = self._conta(self.emp_b, "expense")
        linha = self._linha(self.emp_b, -210.0, "PIX ENVIADO OMEGA INSUMOS",
                            parceiro=fornecedor)

        Ferramenta = self.env["ai.tool"].with_context(
            allowed_company_ids=[self.emp_a.id, self.emp_b.id]).sudo()
        self.assertEqual(Ferramenta.env.company, self.emp_a)
        Ferramenta._gz_aprender_conta(
            linha, [{"account_id": despesa_b.id, "valor": 210.0}])

        aprendidas = self.env["gz.conta.memoria"].sudo().search(
            [("partner_id", "=", fornecedor.id)])
        self.assertTrue(aprendidas, "setup: com parceiro, aprende")
        self.assertEqual(
            set(aprendidas.mapped("company_id").mapped("name")),
            {self.emp_b.name},
            "D-4: aprendizado da linha de B gravado em %s"
            % sorted(set(aprendidas.mapped("company_id.name"))))

    # ── D-5 ────────────────────────────────────────────────────────
    def test_d5_casar_titulo_nao_ensina_conta_receber_pagar(self):
        titulo = self._titulo(self.emp_a, 500.0)
        linha = self._linha(self.emp_a, 500.0, "PIX RECEBIDO ZETA ORTODONTIA",
                            parceiro=self.parceiro)
        resposta = self.env["ai.tool"]._gz_conciliar_aplicar({
            "statement_line_id": linha.id, "move_line_id": titulo.id})
        self.assertTrue(resposta.get("sucesso"), "setup: conciliou")

        erradas = self.env["gz.conciliacao.memoria"].sudo().search([
            ("account_id.account_type", "in", TIPOS_TITULO)])
        self.assertFalse(
            erradas,
            "D-5: memória de classificação aponta para conta de título: %s"
            % [(m.assinatura, m.account_id.code, m.account_id.account_type)
               for m in erradas])

    # ── D-6 ────────────────────────────────────────────────────────
    def test_d6_titulo_de_outra_empresa_nao_e_candidato(self):
        """Título idêntico só na empresa C; linha na empresa A."""
        titulo_c = self._titulo(self.emp_c, 777.77)
        linha = self._linha(self.emp_a, 777.77, "PIX RECEBIDO ZETA PROVA",
                            parceiro=self.parceiro)

        Ferramenta = self.env["ai.tool"].with_context(
            allowed_company_ids=[self.emp_a.id]).sudo()
        candidatos = Ferramenta._gz_candidatos_pontuados(linha)
        de_fora = [c["aml"] for c in candidatos
                   if c["aml"].company_id != linha.company_id]
        self.assertFalse(
            de_fora,
            "D-6: candidato de outra empresa para linha de %s: %s" % (
                linha.company_id.name,
                [(a.company_id.name, a.move_id.name) for a in de_fora]))

        linha.gz_calcular_sugestao()  # caminho da fila (sudo)
        self.assertNotEqual(
            linha.gz_sugestao_move_line_id, titulo_c,
            "D-6: a fila sugeriu o título da empresa C (%s%%)"
            % linha.gz_sugestao_confianca)

    # ── D-7 ────────────────────────────────────────────────────────
    def test_d7_aceite_pela_ui_grava_decisao(self):
        titulo = self._titulo(self.emp_a, 321.0)
        linha = self._linha(self.emp_a, 321.0, "PIX RECEBIDO ZETA UI",
                            parceiro=self.parceiro)
        self._verde_titulo(linha, titulo)
        Decisao = self.env["gz.conciliacao.decisao"].sudo()
        antes = Decisao.search_count([("statement_line_id", "=", linha.id)])

        self.assertIs(linha.action_gz_aceitar_sugestao(), True,
                      "setup: o aceite verde aplicou")
        self.assertTrue(linha.is_reconciled, "setup: linha conciliada")

        depois = Decisao.search_count([("statement_line_id", "=", linha.id)])
        self.assertEqual(
            depois - antes, 1,
            "D-7: aceite verde pela UI gravou %s gz.conciliacao.decisao "
            "(esperado 1)" % (depois - antes))

    # ── D-8 ────────────────────────────────────────────────────────
    def test_d8_aplicar_nao_muda_state_do_move_do_extrato(self):
        titulo = self._titulo(self.emp_a, 432.0)
        linha = self._linha(self.emp_a, 432.0, "PIX RECEBIDO ZETA STATE",
                            parceiro=self.parceiro)
        self._verde_titulo(linha, titulo)
        move = linha.move_id
        self.assertEqual(move.state, "posted")

        Move = type(self.env["account.move"])
        original = Move.button_draft
        estados = []

        def observar(registros):
            # Só observa: registra e delega ao original.
            if move in registros:
                estados.append("draft")
            return original(registros)

        with patch.object(Move, "button_draft", observar):
            self.assertIs(linha.action_gz_aceitar_sugestao(), True,
                          "setup: o aceite verde aplicou")

        self.assertTrue(linha.is_reconciled, "setup: linha conciliada")
        self.assertEqual(move.state, "posted")
        self.assertFalse(
            estados,
            "D-8: aplicar levou o move do extrato %s para draft %s vez(es) "
            "(button_draft/action_post)" % (move.name, len(estados)))
