# -*- coding: utf-8 -*-
"""CNPJ no histórico do PIX, e a linha que ninguém decidiu.

Dois acréscimos vindos da comparação com o mercado (Xero/JAX, Conta
Azul, Omie), em 29/08/2026.

**O sinal de documento.** Os cinco sinais existentes são heurísticos:
comparam nome por semelhança de texto, data por proximidade, valor por
tolerância. Este é determinístico — ou o CNPJ é o mesmo, ou não é.

E é o que mais importa neste fluxo, que paga por PIX e DDA: o histórico
de um PIX vem genérico ("PIX ENVIADO", "PIX QRS"), sem número de nota,
que é o pior caso para o sinal de referência. Mas quase sempre traz o
CNPJ do beneficiário.

**A linha esquecida.** O bloco `extrato` lista tudo que não foi
conciliado — inclusive o que chegou ontem, e que é normal estar ali.
Numa importação semanal, as quarenta linhas novas afogam as três que
estão paradas desde março. São essas três que importam: enquanto
existirem, o saldo contábil não bate com o do banco e ninguém sabe por
quê.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sinal_documento")
class TestSinalDocumento(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]
        cls.empresa = cls.env.company
        # VAT FORMATADO, que é como o l10n_br grava — e foi exatamente o
        # `LIKE` contra VAT formatado que fez o teto de pedidos de
        # código nunca se aplicar. Mesmo erro, outro lugar.
        cls.fornecedor = cls.env["res.partner"].create({
            "name": "Posto Combustível (teste)",
            "vat": "12.345.678/0001-95",
        })
        cls.filial = cls.env["res.partner"].create({
            "name": "Posto Combustível Filial (teste)",
            "vat": "12.345.678/0002-76",
        })
        cls.diario = cls.env["account.journal"].search([
            ("type", "=", "bank"),
            ("company_id", "=", cls.empresa.id),
        ], limit=1)

    def setUp(self):
        super().setUp()
        if not self.diario:
            self.skipTest("Base sem diário de banco.")

    def _linha(self, historico, valor=-500.0):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.diario.id,
            "payment_ref": historico,
            "amount": valor,
            "date": fields.Date.context_today(self),
        })

    def _fatura_linha(self, parceiro):
        """Uma linha de título a pagar daquele parceiro."""
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": parceiro.id,
            "invoice_date": fields.Date.context_today(self),
            "company_id": self.empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Combustível", "quantity": 1, "price_unit": 500.0,
            })],
        })
        if "l10n_latam_document_number" in fatura._fields:
            fatura.l10n_latam_document_number = "%09d" % fatura.id
        fatura.action_post()
        return fatura.line_ids.filtered(
            lambda l: l.account_id.account_type == "liability_payable")[:1]

    def _sinal(self, historico, parceiro=None):
        ferramenta = self.Tool.search([("name", "=", "conciliar_sugerir")],
                                      limit=1)
        if not ferramenta:
            self.skipTest("Ferramenta conciliar_sugerir não registrada.")
        aml = self._fatura_linha(parceiro or self.fornecedor)
        return ferramenta._gz_sinal_documento(aml, self._linha(historico))

    # ══════════════════════════════════════════════════════════════════
    def test_cnpj_formatado_no_historico(self):
        """O caso mais comum: o banco escreve com pontuação."""
        self.assertEqual(
            self._sinal("PIX ENVIADO POSTO XYZ 12.345.678/0001-95"), 1.0)

    def test_cnpj_sem_pontuacao(self):
        """E o outro caso comum: o banco escreve só os dígitos.

        Comparar texto com texto falharia aqui — é por isso que a
        comparação é por dígitos dos dois lados.
        """
        self.assertEqual(
            self._sinal("PIX 12345678000195 COMBUSTIVEL"), 1.0)

    def test_cnpj_de_outra_filial_pontua_menos(self):
        """Mesma raiz, filial diferente: sinal forte, não certeza.

        O grupo é o mesmo e o pagamento pode ter saído de outra unidade
        — mas afirmar identidade seria errado.
        """
        nota = self._sinal("PIX 12345678000276 COMBUSTIVEL",
                           parceiro=self.fornecedor)
        self.assertEqual(nota, 0.7)

    def test_cnpj_de_terceiro_nao_pontua(self):
        self.assertEqual(
            self._sinal("PIX ENVIADO 98.765.432/0001-10"), 0.0)

    def test_historico_sem_documento_nao_pontua(self):
        """O caso que o sinal NÃO resolve, e é bom deixar explícito.

        PIX sem CNPJ no histórico existe, e aí valem os outros cinco
        sinais. Este devolve zero em vez de chutar.
        """
        self.assertEqual(self._sinal("PIX ENVIADO"), 0.0)

    def test_parceiro_sem_vat_nao_pontua(self):
        sem_vat = self.env["res.partner"].create({"name": "Sem CNPJ (teste)"})
        self.assertEqual(
            self._sinal("PIX 12345678000195", parceiro=sem_vat), 0.0)

    def test_pesos_somam_um(self):
        """A confiança é de 0 a 100, e só é se os pesos somarem 1,0.

        Acrescentar um sinal sem tirar peso dos outros inflaria a
        pontuação de todo candidato — e o limiar que alguém escolheu
        antes passaria a significar outra coisa, em silêncio.
        """
        ferramenta = self.Tool.search([("name", "=", "conciliar_sugerir")],
                                      limit=1)
        if not ferramenta:
            self.skipTest("Ferramenta não registrada.")
        self.assertAlmostEqual(
            sum(ferramenta._GZ_PESOS.values()), 1.0, places=6)

    def test_todo_sinal_tem_rotulo(self):
        """Sinal sem rótulo apareceria como chave crua na explicação."""
        ferramenta = self.Tool.search([("name", "=", "conciliar_sugerir")],
                                      limit=1)
        if not ferramenta:
            self.skipTest("Ferramenta não registrada.")
        self.assertEqual(
            set(ferramenta._GZ_PESOS), set(ferramenta._GZ_ROTULO_SINAL))


@tagged("post_install", "-at_install", "gz_extrato_esquecido")
class TestExtratoEsquecido(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Pendencias = cls.env["gz.pendencias.financeiro"]
        cls.empresa = cls.env.company
        cls.diario = cls.env["account.journal"].search([
            ("type", "=", "bank"),
            ("company_id", "=", cls.empresa.id),
        ], limit=1)

    def setUp(self):
        super().setUp()
        if not self.diario:
            self.skipTest("Base sem diário de banco.")

    def _linha(self, dias_atras, historico="Movimento (teste)"):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.diario.id,
            "payment_ref": historico,
            "amount": -100.0,
            "date": fields.Date.context_today(self) - timedelta(
                days=dias_atras),
        })

    def _bloco(self):
        return self.Pendencias._gz_extrato_esquecido(
            [self.empresa.id], fields.Date.context_today(self))

    # ══════════════════════════════════════════════════════════════════
    def test_linha_parada_ha_muito_tempo_aparece(self):
        linha = self._linha(45, "PIX ESQUECIDO (teste)")
        bloco = self._bloco()
        self.assertTrue(bloco, "A linha parada há 45 dias não apareceu.")
        self.assertIn(
            linha.id, [i.get("res_id") for i in bloco["itens"]],
            "A linha esquecida precisa estar entre os itens.")

    def test_linha_recente_nao_aparece(self):
        """Linha de ontem é fluxo normal, não pendência.

        Acusá-la faria a lista disparar sempre — e verificação que
        dispara sempre vira ruído, que é o que faz o operador ignorar
        também as que importam.
        """
        self._linha(2, "PIX DE ONTEM (teste)")
        bloco = self._bloco()
        historicos = [i.get("titulo") for i in (bloco or {}).get("itens", [])]
        self.assertNotIn("PIX DE ONTEM (teste)", historicos)

    def test_linha_adiada_de_proposito_nao_aparece(self):
        """Quem decidiu adiar já tem dono e prazo.

        Cobrá-la de novo seria ruído — e é a distinção que separa "não
        decidiu" de "decidiu esperar".
        """
        linha = self._linha(45, "PIX ADIADO (teste)")
        self.env["mail.activity"].create({
            "res_model_id": self.env["ir.model"]._get_id(
                "account.bank.statement.line"),
            "res_id": linha.id,
            "activity_type_id": self.env.ref(
                "mail.mail_activity_data_todo").id,
            "summary": "Conciliação: identificar lançamento",
            "user_id": self.env.uid,
        })
        bloco = self._bloco()
        ids = [i.get("res_id") for i in (bloco or {}).get("itens", [])]
        self.assertNotIn(
            linha.id, ids,
            "Linha com atividade aberta foi adiada de propósito e não "
            "deveria ser cobrada de novo.")

    def test_sem_linha_parada_o_bloco_some(self):
        """Bloco vazio não aparece — lista curta é o que a torna lida."""
        self._linha(2)
        bloco = self._bloco()
        if bloco:
            self.assertTrue(bloco["itens"])

    def test_detalhe_diz_ha_quantos_dias(self):
        """O número de dias é o que faz o operador priorizar."""
        self._linha(60, "PIX MUITO ANTIGO (teste)")
        bloco = self._bloco()
        item = next(i for i in bloco["itens"]
                    if i["titulo"] == "PIX MUITO ANTIGO (teste)")
        self.assertIn("60", item["detalhe"])
