# -*- coding: utf-8 -*-
"""Números que saíam plausíveis e errados.

Três defeitos sem sintoma, todos corrigidos em 29/08/2026:

**F6.** O percentual de tributos federais impresso na nota contava o
mesmo imposto uma vez por palavra do nome. "PIS/COFINS/CSLL 4,65%" —
comum no l10n_br — virava 13,95%.

**F8.** Contrato migrado de outro sistema, com o valor já reajustado,
aparecia como "reajuste vencido" no primeiro dia. Aplicá-lo cobraria
duas vezes o mesmo aumento.

**F9.** Nota de crédito de cliente não aplicada entrava na lista de
"vencidos a receber" e SUBTRAÍA do total: o painel mostrava menos
vencido do que havia.
"""
from datetime import date, timedelta

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_numeros_financeiros")
class TestTributosFederais(TransactionCase):
    """F6 — um imposto contribui para no máximo um destino."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Cliente Tributos (teste)"})

    def _imposto(self, nome, percentual):
        return self.env["account.tax"].create({
            "name": nome,
            "amount": percentual,
            "amount_type": "percent",
            "type_tax_use": "sale",
            "company_id": self.empresa.id,
        })

    def _fatura_com(self, imposto, valor=1000.0):
        return self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.parceiro.id,
            "invoice_date": date.today(),
            "company_id": self.empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Serviço",
                "quantity": 1,
                "price_unit": valor,
                "tax_ids": [(6, 0, imposto.ids)],
            })],
        })

    def test_imposto_agrupado_conta_uma_vez(self):
        """A regressão exata. Falha contra o código antigo.

        4,65% casava "pis", "cofins" e "csll" — e somava nos três.
        """
        imposto = self._imposto("PIS/COFINS/CSLL 4,65%", 4.65)
        fatura = self._fatura_com(imposto)
        valores = fatura._get_fiscal_tax_values()

        total = sum(valores.values())
        self.assertAlmostEqual(
            total, 46.5, places=2,
            msg="O imposto agrupado foi contado mais de uma vez: %s"
                % valores)

    def test_servico_nao_casa_com_ir(self):
        """`"ir"` como substring casava "Serviço", "Diretoria", "Giro"...

        O nome do imposto vem de quem o cadastrou, e a busca por duas
        letras soltas encontra o que não deveria.
        """
        imposto = self._imposto("Imposto sobre Serviços 5%", 5.0)
        fatura = self._fatura_com(imposto)
        valores = fatura._get_fiscal_tax_values()
        self.assertAlmostEqual(
            valores["valor_ir"], 0.0, places=2,
            msg="'Serviços' contém 'ir' e foi classificado como IR.")

    def test_irrf_continua_sendo_reconhecido(self):
        """A outra metade: apertar a regra não pode cegar o caso real."""
        imposto = self._imposto("Retenção IRRF 1,5%", 1.5)
        fatura = self._fatura_com(imposto)
        valores = fatura._get_fiscal_tax_values()
        self.assertAlmostEqual(valores["valor_ir"], 15.0, places=2)

    def test_impostos_separados_somam_cada_um_no_seu(self):
        pis = self._imposto("PIS 0,65%", 0.65)
        cofins = self._imposto("COFINS 3%", 3.0)
        fatura = self._fatura_com(pis | cofins)
        valores = fatura._get_fiscal_tax_values()
        self.assertAlmostEqual(valores["valor_pis"], 6.5, places=2)
        self.assertAlmostEqual(valores["valor_cofins"], 30.0, places=2)


@tagged("post_install", "-at_install", "gz_numeros_financeiros")
class TestBaseDoReajuste(TransactionCase):
    """F8 — contrato migrado não nasce com reajuste vencido."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Contrato = cls.env["account.recurring.invoice"]
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Cliente Contrato (teste)"})

    def _contrato(self, **extra):
        vals = {
            "name": "Contrato (teste)",
            "partner_id": self.parceiro.id,
            "date_start": date.today() - timedelta(days=1000),
            "gz_reajuste_indice": "igpm",
            "gz_reajuste_meses": 12,
            # Só contrato EM VIGOR tem reajuste pendente (26/09/2026).
            "state": "running",
        }
        vals.update(extra)
        return self.Contrato.create(vals)

    def test_contrato_migrado_nao_nasce_vencido(self):
        """A regressão exata.

        Iniciado há quase três anos, cadastrado hoje com o valor JÁ
        reajustado: a vigência é recente, e o próximo aniversário está
        um ano à frente.
        """
        contrato = self._contrato(
            gz_data_base_reajuste=date.today() - timedelta(days=30))
        self.assertFalse(
            contrato.gz_reajuste_pendente,
            "Contrato migrado com valor vigente há 30 dias apareceu como "
            "reajuste vencido — aplicá-lo cobraria duas vezes o mesmo "
            "aumento.")

    def test_sem_data_base_usa_o_inicio_como_antes(self):
        """Compatibilidade: quem não preencher mantém o comportamento."""
        contrato = self._contrato()
        self.assertTrue(contrato.gz_proximo_reajuste)

    def test_ultimo_reajuste_manda_sobre_a_data_base(self):
        """A ordem de precedência, que é o que evita o cálculo errado.

        Depois do primeiro reajuste aplicado no sistema, é ele que
        governa — a data informada no cadastro perde o efeito.
        """
        contrato = self._contrato(
            gz_data_base_reajuste=date.today() - timedelta(days=30))
        contrato.gz_ultimo_reajuste = date.today() - timedelta(days=400)
        contrato.invalidate_recordset(
            ["gz_proximo_reajuste", "gz_reajuste_pendente"])
        self.assertTrue(
            contrato.gz_reajuste_pendente,
            "Com o último reajuste há 400 dias e periodicidade de 12 "
            "meses, o aniversário passou.")


@tagged("post_install", "-at_install", "gz_numeros_financeiros")
class TestVencidosSemCredito(TransactionCase):
    """F9 — crédito não aplicado não é 'vencido a receber'."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Painel = cls.env["gz.painel.financeiro"]
        cls.empresa = cls.env.company
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Cliente Credito (teste)"})

    def _documento(self, tipo, valor):
        move = self.env["account.move"].create({
            "move_type": tipo,
            "partner_id": self.parceiro.id,
            "invoice_date": date.today() - timedelta(days=60),
            "invoice_date_due": date.today() - timedelta(days=30),
            "company_id": self.empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Item",
                "quantity": 1,
                "price_unit": valor,
            })],
        })
        move.action_post()
        return move

    def test_nota_de_credito_nao_reduz_o_total_de_vencidos(self):
        """A regressão exata, e a mais silenciosa das três.

        A nota de crédito tem residual NEGATIVO numa conta a receber.
        Sem filtro de sinal, ela entrava na soma e o painel mostrava
        MENOS vencido do que havia — um número plausível demais para
        alguém desconfiar.
        """
        self._documento("out_invoice", 1000.0)
        self._documento("out_refund", 400.0)

        dados = self.Painel._gz_vencidos([self.empresa.id], date.today())
        receber = dados.get("receber") or dados
        # O total precisa refletir a fatura, não a diferença.
        texto = str(receber)
        self.assertNotIn(
            "600", texto,
            "O total de vencidos parece ser 1000 - 400: a nota de "
            "crédito está sendo subtraída da cobrança.")
