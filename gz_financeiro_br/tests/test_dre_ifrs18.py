# -*- coding: utf-8 -*-
"""DRE IFRS 18 — cobertura, residual e ordem de impressão (21/09/2026)."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_financeiro_br")
class TestDreIfrs18(TransactionCase):

    def setUp(self):
        super().setUp()
        self.raiz = self.env.ref("gz_financeiro_br.gz_dre_ifrs18_raiz")
        self.Report = self.env["account.financial.report"]

    def _no(self, xmlid):
        return self.env.ref("gz_financeiro_br.gz_dre_ifrs18_" + xmlid)

    def _conta(self, codigo, tipo="expense"):
        return self.env["account.account"].create({
            "code": codigo, "name": "Teste %s" % codigo,
            "account_type": tipo})

    def test_toda_conta_de_resultado_em_um_no_so(self):
        """Nenhuma conta some, nenhuma conta conta duas vezes."""
        self.raiz._gz_sincronizar_prefixos()
        folhas = self.raiz._gz_arvore().filtered("gz_prefixos")
        vistas = {}
        for no in folhas:
            for c in no.account_ids:
                self.assertNotIn(
                    c.id, vistas,
                    "%s em dois nós: %s e %s" % (c.code, vistas.get(c.id),
                                                 no.name))
                vistas[c.id] = no.name
        resultado = self.env["account.account"].search(
            [("code", "=like", "3%")])
        self.assertEqual(set(vistas), set(resultado.ids))

    def test_nada_cai_no_nao_classificado_hoje(self):
        self.raiz._gz_sincronizar_prefixos()
        self.assertFalse(self._no("nao_classificado").account_ids,
                         "Plano atual tem de estar 100% classificado")

    def test_conta_nova_de_despesa_entra_sozinha_no_residual(self):
        """Conta criada hoje aparece no DRE de hoje, sem editar nada."""
        c = self._conta("3.01.01.07.01.99")
        self.raiz._gz_sincronizar_prefixos()
        self.assertIn(c, self._no("demais_op").account_ids)

    def test_conta_fora_de_qualquer_grupo_vira_alarme(self):
        """Nunca some: cai no controle e pesa no resultado."""
        c = self._conta("3.05.01.01")
        self.raiz._gz_sincronizar_prefixos()
        self.assertIn(c, self._no("nao_classificado").account_ids)

    def test_iss_e_deducao_nao_despesa(self):
        self.raiz._gz_sincronizar_prefixos()
        codigos = self._no("deducoes").account_ids.mapped("code")
        self.assertIn("3.01.01.01.02.06", codigos, "ISS")
        self.assertIn("3.01.01.01.02.09", codigos, "DAS do Simples")

    def test_rendimento_e_investimento_e_tarifa_e_operacional(self):
        """As duas reclassificações que o IFRS 18 exige."""
        self.raiz._gz_sincronizar_prefixos()
        self.assertIn("3.01.01.09.02.01",
                      self._no("investimento").account_ids.mapped("code"))
        op = self._no("outros_op").account_ids.mapped("code")
        self.assertIn("3.01.01.09.03.01", op, "tarifa bancária")
        self.assertIn("3.01.01.09.01.21", op, "maquininha")

    def test_subtotais_abaixo_dos_componentes(self):
        ordem = self.raiz._get_children_by_order()
        self.assertEqual(ordem[-1], self.raiz, "Resultado líquido por último")
        self.assertEqual(ordem[0], self._no("receita_bruta"),
                         "Receita bruta abre o DRE")
        self.assertLess(list(ordem).index(self._no("lucro_bruto")),
                        list(ordem).index(self._no("operacional")))

    def test_sinal_uniforme_em_todos_os_nos(self):
        """O DRE antigo misturava sinais entre níveis."""
        self.assertEqual(set(self.raiz._gz_arvore().mapped("sign")), {"-1"})

    def test_menu_do_dre_abre_a_arvore_nova(self):
        acao = self.env.ref(
            "base_accounting_kit.action_profit_and_loss_report")
        self.assertIn(str(self.raiz.id), str(acao.context))

    def test_arvore_antiga_nao_e_afetada(self):
        """Sem a flag na raiz, a ordem original se mantém."""
        antiga = self.env.ref(
            "base_accounting_kit.account_financial_report_profitandloss0")
        self.assertEqual(antiga._get_children_by_order()[0], antiga)
