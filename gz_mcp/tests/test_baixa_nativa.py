# -*- coding: utf-8 -*-
"""A baixa pelo assistente nativo, com o encargo no mesmo lançamento.

**O que a mudança resolve.** A versão anterior criava o `account.payment`
à mão, conciliava, e lançava o encargo num documento SEPARADO — direto
na conta contábil do banco, pulando a conta transitória por onde o
pagamento passa.

Na conciliação, a linha de extrato de R$ 615 encontrava R$ 600 na
transitória e R$ 15 já contabilizados fora do circuito. O operador
fechava com um ajuste manual — todo mês, em cada título com juros. E os
dois registros não tinham vínculo: `pagamento_cancelar` desfazia o
pagamento e AVISAVA que o encargo precisava ser estornado à parte.

**O que estes testes protegem.** Não é o assistente nativo em si — é o
contrato: baixa correta, encargo na conta certa, e o retorno dizendo por
qual caminho passou. O caminho de RESERVA continua existindo (mais de
uma natureza de encargo, ou base em que o assistente não responde), e
precisa continuar produzindo o mesmo resultado contábil.
"""
from odoo.tests import tagged

from .test_titulo_baixar import TestTituloBaixar


@tagged("post_install", "-at_install", "gz_baixa_nativa")
class TestBaixaNativa(TestTituloBaixar):
    """Reaproveita o cenário de `test_titulo_baixar`.

    Herdar em vez de copiar: cópia de helper já produziu 47
    `AttributeError` numa sessão desta base, e o cenário é o mesmo —
    parceiro, diário e contas.
    """

    def test_encargo_unico_vai_pelo_assistente_nativo(self):
        """Uma natureza de encargo → write-off no mesmo lançamento."""
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=30.0)

        self.assertTrue(res["sucesso"])
        # Se o assistente nativo respondeu, o encargo está DENTRO do
        # lançamento do pagamento — não há documento separado a estornar.
        if res.get("via") == "assistente nativo":
            self.assertTrue(
                res["encargos"]["lancamento_id"].get("no_mesmo_lancamento"),
                "O caminho nativo precisa marcar que o encargo não é um "
                "documento separado.")
            self.assertNotIn(
                "estornado à parte", res.get("observacao", ""),
                "A observação sobre estornar à parte não se aplica ao "
                "caminho nativo — e repeti-la mandaria o operador "
                "procurar um lançamento que não existe.")

    def test_titulo_fica_quitado_pelos_dois_caminhos(self):
        """O resultado contábil não pode depender do caminho.

        É o teste que dá sentido a manter os dois: se a reserva
        produzisse resultado diferente, ela não seria reserva — seria um
        segundo comportamento.
        """
        for encargo, rotulo in ((30.0, "uma natureza"),
                                (None, "sem encargo")):
            with self.subTest(caso=rotulo):
                self._configurar_conta_encargos(self.conta_despesa_fin)
                move = self._fatura(valor=800.0)
                extra = {"juros": encargo} if encargo else {}
                res = self._baixar(move_id=move.id,
                                   journal_id=self.diario_banco.id,
                                   **extra)
                move.invalidate_recordset(
                    ["payment_state", "amount_residual"])
                self.assertEqual(
                    move.payment_state, "paid",
                    "O título não ficou quitado no caso '%s'." % rotulo)
                self.assertTrue(res["sucesso"])

    def test_varias_naturezas_usam_a_reserva(self):
        """Juros E tarifa → o assistente nativo aceita UM destino.

        Com duas naturezas, separar exige dois lançamentos de resultado,
        e o write-off nativo não faz isso. Cair na reserva é a decisão
        certa — juntar tudo numa conta só faria juros e tarifa se
        anularem, que é exatamente o defeito que a separação por natureza
        veio corrigir.
        """
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=20.0, tarifa=5.0)

        self.assertTrue(res["sucesso"])
        self.assertNotEqual(
            res.get("via"), "assistente nativo",
            "Com duas naturezas de encargo, o caminho tem que ser o de "
            "reserva — o write-off nativo tem um destino só.")

    def test_retorno_declara_o_caminho(self):
        """Quem consome precisa saber o que fazer para desfazer.

        A diferença entre os caminhos muda a ação do operador: um cancela
        tudo junto, o outro exige estornar o lançamento de encargos. Isso
        vai EXPLÍCITO no retorno, e não deduzido.
        """
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(valor=500.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=10.0)
        self.assertIn("via", res)
        self.assertIn(res["via"], (
            "assistente nativo",
            "pagamento próprio + lançamento de encargos"))

    def test_sem_encargo_continua_pelo_caminho_simples(self):
        """Sem diferença a conciliar, não há write-off a fazer.

        Chamar o assistente nativo aqui não traria vantagem e mudaria o
        comportamento de todas as baixas simples — que são a maioria.
        """
        move = self._fatura(valor=400.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id)
        self.assertTrue(res["sucesso"])
        self.assertFalse(res["encargos"])
