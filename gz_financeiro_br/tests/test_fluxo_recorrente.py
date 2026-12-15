# -*- coding: utf-8 -*-
"""Receita contratada dentro da projeção de caixa.

O furo que estes testes travam: a projeção enxergava só títulos já
lançados. Num negócio de contratos recorrentes, a parte mais previsível
do caixa — as parcelas contratadas dos próximos 60 dias — ficava fora
da curva, e o ponto mínimo era calculado sem ela.

O risco simétrico também está coberto: contar a mesma receita duas
vezes (contrato projetado + fatura já gerada dele) inflaria a projeção,
que é o erro mais perigoso dos dois.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fluxo_recorrente")
class TestFluxoRecorrente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Report = cls.env["gz.fluxo.projetado.report"]
        cls.Contrato = cls.env.get("account.recurring.invoice")
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.fim = cls.hoje + timedelta(days=60)
        cls.empresas = [cls.env.company.id]
        if cls.Contrato is None:
            return
        cls.cliente = cls.env["res.partner"].create({"name": "Contratante"})
        cls.produto = cls.env["product.product"].create({
            "name": "Mensalidade Fluxo", "type": "service",
            "list_price": 300.0})

    def _contrato(self, nome, date_next=None, **extra):
        vals = {
            "name": nome,
            "partner_id": self.cliente.id,
            "move_type": "out_invoice",
            "date_start": self.hoje,
            "date_next": date_next or self.hoje + timedelta(days=5),
            "interval_type": "months",
            "interval_number": 1,
            "state": "running",
            "line_ids": [(0, 0, {
                "product_id": self.produto.id, "name": "Mensal",
                "quantity": 1, "price_unit": 300.0})],
        }
        vals.update(extra)
        return self.Contrato.create(vals)

    def _skip_sem_kit(self):
        if self.Contrato is None:
            self.skipTest("base_accounting_kit não instalado")

    # ── O coletor ─────────────────────────────────────────────────────

    def test_parcelas_do_horizonte_entram(self):
        """Contrato mensal com próxima geração em 5 dias: num horizonte
        de 60 dias cabem 2 parcelas (dia 5 e dia ~35)."""
        self._skip_sem_kit()
        self._contrato("FLX-A")
        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        minhas = [o for o in ocorr if "FLX-A" in o["documento"]]
        self.assertEqual(len(minhas), 2)
        self.assertTrue(all(o["tipo"] == "entrada" for o in minhas))
        self.assertTrue(all(o["valor_aberto"] == 300.0 for o in minhas))

    def test_date_end_corta_a_projecao(self):
        self._skip_sem_kit()
        self._contrato("FLX-FIM", date_end=self.hoje + timedelta(days=20))
        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        minhas = [o for o in ocorr if "FLX-FIM" in o["documento"]]
        self.assertEqual(len(minhas), 1,
                         "a parcela após o término do contrato foi projetada")

    def test_nao_duplica_com_fatura_ja_gerada(self):
        """date_next é a próxima data AINDA NÃO GERADA — a projeção
        começa nela. A fatura do ciclo anterior entra pela view SQL como
        título; se a mesma parcela viesse pelos dois caminhos, a
        projeção inflaria."""
        self._skip_sem_kit()
        contrato = self._contrato("FLX-DUP")
        contrato._generate_due() if contrato.date_next <= self.hoje else None
        # força um cenário com fatura gerada e date_next avançado
        contrato.date_next = self.hoje
        moves = contrato._generate_due()
        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        minhas = [o for o in ocorr if "FLX-DUP" in o["documento"]]
        datas_fatura = set(moves.mapped("invoice_date"))
        datas_projetadas = {o["data_vencimento"] for o in minhas}
        self.assertFalse(
            datas_fatura & datas_projetadas,
            "a mesma parcela apareceu como fatura E como projeção")

    def test_suspenso_sem_prazo_fica_fora_e_aparece_na_prontidao(self):
        """Exclusão da projeção sem visibilidade seria o mesmo defeito
        do título sem vencimento — o número parece completo e não está."""
        self._skip_sem_kit()
        contrato = self._contrato("FLX-SUSP")
        if "gz_suspenso" not in contrato._fields:
            self.skipTest("campos de suspensão indisponíveis")
        contrato.write({"gz_suspenso": True,
                        "gz_suspenso_motivo": "Obra parada"})

        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        self.assertFalse(
            [o for o in ocorr if "FLX-SUSP" in o["documento"]],
            "contrato suspenso sem prazo não pode projetar receita")

        prontidao = self.Report._gz_prontidao(
            self.empresas, self.hoje, self.fim)
        codigos = [i["codigo"] for i in prontidao["itens"]]
        self.assertIn("contrato_suspenso_sem_prazo", codigos)

    def test_suspenso_com_prazo_pula_so_a_janela(self):
        self._skip_sem_kit()
        contrato = self._contrato("FLX-JANELA")
        if "gz_suspenso" not in contrato._fields:
            self.skipTest("campos de suspensão indisponíveis")
        # suspensão cobre a primeira parcela (dia 5), libera a segunda
        contrato.write({"gz_suspenso": True,
                        "gz_suspenso_motivo": "Férias coletivas",
                        "gz_suspenso_ate": self.hoje + timedelta(days=10)})
        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        minhas = [o for o in ocorr if "FLX-JANELA" in o["documento"]]
        self.assertEqual(len(minhas), 1,
                         "só a parcela fora da janela de suspensão projeta")

    def test_contrato_de_despesa_projeta_saida(self):
        self._skip_sem_kit()
        self._contrato("FLX-ALUGUEL", move_type="in_invoice")
        ocorr = self.Report._gz_ocorrencias_recorrentes(
            self.hoje, self.fim, self.empresas)
        minhas = [o for o in ocorr if "FLX-ALUGUEL" in o["documento"]]
        self.assertTrue(minhas)
        self.assertTrue(all(o["tipo"] == "saida" for o in minhas))

    # ── A integração no dashboard ─────────────────────────────────────

    def test_dashboard_soma_recorrentes_nos_kpis(self):
        self._skip_sem_kit()
        self._contrato("FLX-KPI")
        dados = self.Report.get_dashboard_data(dias=60)
        self.assertGreaterEqual(
            dados["kpis"]["recorrente_entradas"], 600.0,
            "as duas parcelas contratadas deveriam estar no KPI")
        self.assertGreaterEqual(
            dados["kpis"]["entradas"],
            dados["kpis"]["recorrente_entradas"],
            "o total de entradas contém a parte contratada")

    def test_dashboard_sem_kit_continua_de_pe(self):
        """A degradação: sem contratos (ou sem o kit), tudo segue
        funcionando com os títulos — o campo do KPI existe e é zero."""
        dados = self.Report.get_dashboard_data(dias=30)
        self.assertIn("recorrente_entradas", dados["kpis"])
        self.assertIn("recorrente_saidas", dados["kpis"])
