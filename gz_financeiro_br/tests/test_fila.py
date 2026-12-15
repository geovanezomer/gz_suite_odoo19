# -*- coding: utf-8 -*-
"""A fila de conciliação: sugestão gravada, aceitar, reverter, adiar.

O que fixar:

  * a FAIXA deriva da confiança e da ação — é ela que decide se o botão
    é verde, amarelo ou cinza;
  * ACEITAR só age no verde; amarelo e cinza abrem o wizard;
  * ACEITAR TODAS pula nota e transferência mesmo em verde — mexem em
    outros registros;
  * REVERTER devolve à fila e não apaga fatura;
  * ADIAR tira da fila e a linha volta na data.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_fila \\
         -u gz_financeiro_br --stop-after-init
"""
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged
from ._ponte import pular_se_ponte


@tagged("post_install", "-at_install", "gz_fila")
class TestFila(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        J = cls.env["account.journal"]
        cls.banco = J.search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1) or J.create({"name": "Banco Fila", "code": "TFIL",
                                  "type": "bank", "company_id": cls.company.id})
        cls.conta = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        cls.Linha = cls.env["account.bank.statement.line"]

    def _linha(self, valor=-10.0, ref="TARIFA TESTE"):
        return self.Linha.create({
            "journal_id": self.banco.id, "date": "2026-09-01",
            "payment_ref": ref, "amount": valor,
        })

    # ── Faixa ─────────────────────────────────────────────────────────

    def test_faixa_deriva_da_confianca(self):
        l = self._linha()
        casos = [("conta", 95, "verde"), ("conta", 90, "verde"),
                 ("conta", 89, "amarelo"), ("conta", 60, "amarelo"),
                 ("conta", 59, "cinza"), ("nenhuma", 100, "cinza")]
        for acao, conf, esperado in casos:
            with self.subTest(acao=acao, conf=conf):
                l.sudo().write({"gz_sugestao_acao": acao,
                                "gz_sugestao_confianca": conf})
                self.assertEqual(l.gz_sugestao_faixa, esperado)

    # ── Gravação da sugestão ──────────────────────────────────────────

    def test_calcular_grava_o_que_o_arbitro_devolve(self):
        pular_se_ponte(self)
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        l = self._linha()
        resposta = {"acao": "conta", "confianca": 85,
                    "razao": "Regra X", "account_id": self.conta.id}
        with patch.object(type(self.env["ai.tool"]), "_gz_arbitrar",
                          return_value=resposta):
            l.gz_calcular_sugestao()
        self.assertEqual(l.gz_sugestao_acao, "conta")
        self.assertEqual(l.gz_sugestao_confianca, 85)
        self.assertEqual(l.gz_sugestao_account_id, self.conta)
        self.assertEqual(l.gz_sugestao_faixa, "amarelo")
        self.assertTrue(l.gz_sugestao_em)

    def test_arbitro_que_quebra_nao_derruba_a_importacao(self):
        """A linha entra mesmo se a sugestão falhar. Sugestão é
        conveniência; a linha é o dado."""
        pular_se_ponte(self)
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        l = self._linha()
        with patch.object(type(self.env["ai.tool"]), "_gz_arbitrar",
                          side_effect=ValueError("boom")):
            l.gz_calcular_sugestao()
        self.assertEqual(l.gz_sugestao_acao, "nenhuma")
        self.assertEqual(l.gz_sugestao_faixa, "cinza")

    # ── Aceitar ───────────────────────────────────────────────────────

    def test_amarelo_abre_wizard_em_vez_de_aplicar(self):
        """Confiança média é para CONFERIR, não para aceitar cego."""
        l = self._linha()
        l.sudo().write({"gz_sugestao_acao": "conta", "gz_sugestao_confianca": 70,
                        "gz_sugestao_account_id": self.conta.id})
        r = l.action_gz_aceitar_sugestao()
        self.assertIsInstance(r, dict)
        self.assertEqual(r.get("res_model"), "gz.conciliar.wizard")
        self.assertFalse(l.is_reconciled)

    def test_verde_com_nota_abre_wizard(self):
        """Lançar nota mexe em outro registro — merece o wizard mesmo
        em verde."""
        l = self._linha()
        l.sudo().write({"gz_sugestao_acao": "lancar_nota",
                        "gz_sugestao_confianca": 95})
        r = l.action_gz_aceitar_sugestao()
        self.assertEqual(r.get("res_model"), "gz.conciliar.wizard")

    def test_aceitar_todas_pula_nota_e_transferencia(self):
        pular_se_ponte(self)
        a = self._linha(-1.0, "A")
        b = self._linha(-2.0, "B")
        a.sudo().write({"gz_sugestao_acao": "lancar_nota",
                        "gz_sugestao_confianca": 95})
        b.sudo().write({"gz_sugestao_acao": "transferencia",
                        "gz_sugestao_confianca": 95})
        r = (a | b).action_gz_aceitar_todas_verdes()
        self.assertEqual(r["params"]["type"], "success")
        self.assertIn("0 conciliada", r["params"]["message"])

    # ── Adiar ─────────────────────────────────────────────────────────

    def test_adiar_tira_da_fila_e_volta_na_data(self):
        l = self._linha()
        amanha = fields.Date.add(fields.Date.context_today(l), days=1)
        l.sudo().write({"gz_adiada_ate": amanha, "gz_adiada_motivo": "teste"})
        self.assertEqual(l.gz_situacao, "adiada")
        ontem = fields.Date.add(fields.Date.context_today(l), days=-1)
        l.sudo().write({"gz_adiada_ate": ontem})
        self.assertEqual(l.gz_situacao, "pendente")

    def test_wizard_de_adiar_exige_motivo(self):
        from odoo.exceptions import UserError
        l = self._linha()
        w = self.env["gz.adiar.linha.wizard"].create(
            {"line_id": l.id, "motivo": "x"})
        with self.assertRaises(UserError):
            w.action_adiar()

    # ── Find & Match ──────────────────────────────────────────────────

    def test_varios_soma_corrente_e_tolerancia(self):
        """A tela diz o quanto falta a cada marcação. Fecha em R$ 0,50."""
        Wiz = self.env["gz.conciliar.wizard"]
        l = self._linha(300.0, "PIX CLIENTE")
        w = Wiz.create({"line_id": l.id})
        self.assertEqual(w.varios_falta, 300.0)
        self.assertFalse(w.varios_fecha)

    def test_conciliar_varios_recusa_soma_errada(self):
        from odoo.exceptions import UserError
        Wiz = self.env["gz.conciliar.wizard"]
        l = self._linha(300.0, "PIX CLIENTE")
        w = Wiz.create({"line_id": l.id})
        with self.assertRaises(UserError) as ctx:
            w.action_conciliar_varios()
        self.assertIn("Marque", str(ctx.exception))

    # ── Adiantamento ──────────────────────────────────────────────────

    def test_adiantamento_exige_parceiro(self):
        from odoo.exceptions import UserError
        Wiz = self.env["gz.conciliar.wizard"]
        l = self._linha(-500.0, "PIX FORNECEDOR")
        w = Wiz.create({"line_id": l.id})
        with self.assertRaises(UserError):
            w.action_adiantamento()

    # ── Reverter ──────────────────────────────────────────────────────

    def test_reverter_linha_nao_conciliada_nao_faz_nada(self):
        l = self._linha()
        self.assertFalse(l.action_gz_reverter())


@tagged("post_install", "-at_install", "gz_fila")
class TestMelhoriasPesquisa(TransactionCase):
    """As quatro melhorias vindas da comparação com OCA e Enterprise."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Wiz = cls.env["gz.conciliar.wizard"]
        J = cls.env["account.journal"]
        cls.banco = J.search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1)

    def _linha(self, valor=-10.0, ref="TESTE COMBINACAO"):
        """Mesma ordem de parâmetros da outra classe deste arquivo.

        Antes era `_linha(self, valor)` aqui e
        `_linha(self, ref, valor)` lá — dois `_linha` com assinaturas
        trocadas no mesmo arquivo. Escrever um teste novo olhando a
        classe errada dá TypeError, e foi o que aconteceu.
        """
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": "2026-09-01",
            "payment_ref": ref, "amount": valor,
        })

    def test_combinacao_que_nao_fecha_orienta(self):
        """Quando não há combinação, a mensagem diz O QUE FAZER.

        Duas saídas possíveis, e as duas orientam em vez de dar erro
        genérico: sem candidato nenhum, pede o parceiro; com candidatos
        que não somam, sugere pagamento parcial ou título de outro
        parceiro.

        O teste aceita as duas porque depende do que existe na base —
        e a primeira versão falhou justamente por presumir base vazia.
        """
        from odoo.exceptions import UserError
        w = self.Wiz.create({"line_id": self._linha(4200.0).id})
        with self.assertRaises(UserError) as ctx:
            w.action_sugerir_combinacao()
        msg = str(ctx.exception).lower()
        self.assertTrue(
            "mesmo parceiro" in msg or "nenhuma combina" in msg,
            "a mensagem tem que orientar, não só recusar: %s" % msg)

    def test_validacao_aceita_confirmar_parceiro(self):
        """A restrição de parceiro tem SAÍDA por confirmação.

        O módulo OCA bloqueia sempre. Aqui há confirmação porque nesta
        base existe o caso legítimo: cinco empresas do grupo pagam uma
        pela outra. Bloquear sem alternativa faria o operador lançar à
        mão — que é pior.

        O que se garante aqui é o contrato: o parâmetro existe e a
        assinatura o aceita. A recusa em si depende de título real com
        parceiro divergente, e é caminho de integração.
        """
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        metodo = self.env["ai.tool"].sudo()._gz_validar_conciliacao
        self.assertIn("confirmar_parceiro", metodo.__code__.co_varnames)
        self.assertIn("confirmar_parceiro", self.Wiz._fields)

    def test_fatura_rascunho_vence_nota_sem_fatura(self):
        """A ordem que importa: rascunho antes de "lançar a nota".

        Sem isso, o cron criaria a fatura provisória e a conciliação
        mandaria lançar a nota DE NOVO — fatura duplicada para o mesmo
        documento fiscal.
        """
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        from odoo.addons.gz_mcp.models.gz_arbitro import PESO
        self.assertGreater(
            PESO["fatura_rascunho"], PESO["parcela"],
            "fatura em rascunho tem que vencer parcela de nota")
        self.assertLess(
            PESO["fatura_rascunho"], PESO["titulo"],
            "título postado ainda é melhor: concilia com um clique")

    def test_confirmar_fatura_nao_vai_em_lote(self):
        """"Aceitar todas as verdes" pula as que abrem tela.

        Conferência é o ponto em que o humano entra na esteira; fazer
        em lote seria postar nota sem olhar imposto nem vencimento.
        """
        pular_se_ponte(self)
        l = self._linha(-500.0)
        l.sudo().write({"gz_sugestao_acao": "confirmar_fatura",
                        "gz_sugestao_confianca": 96})
        r = l.action_gz_aceitar_todas_verdes()
        self.assertIn("0 conciliada", r["params"]["message"])


@tagged("post_install", "-at_install", "gz_cash_coding")
class TestCashCoding(TransactionCase):
    """A grade de classificação em massa.

    Duas regras que precisam ficar fixas:

      * linha com DOCUMENTO não entra na grade — classificar como
        despesa algo que já tem fatura cria lançamento em dobro;
      * uma falha no meio não desfaz as outras — o operador preencheu
        trinta, e perder vinte e nove por causa de uma é o que faz
        alguém voltar para a planilha.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.banco = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1)
        cls.conta = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)

    def _linha(self, valor=-10.0, ref="TARIFA"):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": "2026-09-01",
            "payment_ref": ref, "amount": valor,
        })

    def test_preenche_da_sugestao_sem_sobrescrever(self):
        """Traz o que o arbitrador sugeriu, mas respeita o que o
        operador já digitou."""
        l = self._linha()
        l.sudo().write({"gz_sugestao_account_id": self.conta.id})
        l.action_gz_cc_preencher_da_sugestao()
        self.assertEqual(l.gz_cc_account_id, self.conta)

        outra = self.env["account.account"].search(
            [("account_type", "=", "expense"),
             ("id", "!=", self.conta.id)], limit=1)
        if outra:
            l.gz_cc_account_id = outra.id
            l.action_gz_cc_preencher_da_sugestao()
            self.assertEqual(l.gz_cc_account_id, outra,
                             "não pode sobrescrever escolha do operador")

    def test_lancar_sem_classificar_orienta(self):
        from odoo.exceptions import UserError
        l = self._linha()
        with self.assertRaises(UserError) as ctx:
            l.action_gz_cc_lancar()
        self.assertIn("Classificar em", str(ctx.exception))

    def test_campos_sao_intencao_nao_resultado(self):
        """Preencher o campo NÃO lança nada — é rascunho até o botão."""
        l = self._linha()
        l.gz_cc_account_id = self.conta.id
        self.assertFalse(l.is_reconciled,
                         "preencher a grade não pode conciliar sozinho")


@tagged("post_install", "-at_install", "gz_automatch")
class TestAutoMatchRate(TransactionCase):
    """Como a linha foi resolvida — o numerador do indicador.

    A distinção entre AJUSTADA e MANUAL é o que dá valor ao número:
    ajuste diz que a sugestão existe mas erra; manual diz que ela não
    existe. São problemas diferentes, com correções diferentes.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.banco = cls.env["account.journal"].search(
            [("type", "=", "bank"),
             ("company_id", "=", cls.env.company.id)], limit=1)

    def _linha(self, valor=-10.0):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": "2026-09-01",
            "payment_ref": "TESTE RESOLUCAO", "amount": valor,
        })

    def test_marca_guarda_a_confianca_do_momento(self):
        """O score de hoje some quando alguém recalcula. O histórico
        precisa do que estava lá na hora."""
        l = self._linha()
        l.sudo().write({"gz_sugestao_confianca": 96,
                        "gz_sugestao_acao": "conta"})
        l._gz_marcar_resolucao("aceita")
        self.assertEqual(l.gz_resolucao, "aceita")
        self.assertEqual(l.gz_resolucao_confianca, 96)
        self.assertTrue(l.gz_resolucao_em)

        # Recalcular muda o score atual, não o histórico.
        l.sudo().gz_sugestao_confianca = 40
        self.assertEqual(l.gz_resolucao_confianca, 96)

    def test_nao_remarca_o_que_ja_foi_marcado(self):
        """Reverter e refazer não pode recontar — inflaria o indicador
        justamente nos casos em que alguém errou."""
        l = self._linha()
        l._gz_marcar_resolucao("aceita")
        l._gz_marcar_resolucao("manual")
        self.assertEqual(l.gz_resolucao, "aceita")

    def test_as_cinco_categorias_existem(self):
        """Duas categorias (automático/manual) seriam simples demais:
        perderiam a diferença entre 'a sugestão erra' e 'não há
        sugestão'."""
        campo = self.env["account.bank.statement.line"]._fields[
            "gz_resolucao"]
        chaves = {k for k, _ in campo.selection}
        self.assertEqual(
            chaves,
            {"aceita", "lote", "ajustada", "manual", "regra_lote"})
