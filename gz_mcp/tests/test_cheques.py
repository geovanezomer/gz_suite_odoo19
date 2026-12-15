# -*- coding: utf-8 -*-
"""Cheque pré-datado: configuração, registro e fluxo de caixa.

**A propriedade que mais importa** está em
`test_bom_para_e_obrigatorio`. Cheque tratado como pagamento comum
entra no caixa na data de hoje, e a projeção passa a mostrar dinheiro
que ainda não existe. É o erro clássico do pré-datado, e ele não produz
mensagem nenhuma — só um número errado.

**O buraco que o fluxo tinha**, em `test_fluxo_enxerga_cheque`: o
cheque baixa o título (sai de `not_paid`) mas o dinheiro não está no
caixa (a transitória não é `asset_cash`). Caía exatamente entre as duas
pernas da projeção e ficava invisível.

Tudo aqui é wrapper sobre o PDC do `base_accounting_kit` — quando ele
não está instalado, os testes fazem skip em vez de falhar.
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "gz_cheques")
class TestCheques(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        for modelo in ("account.payment", "account.journal",
                       "account.account", "res.partner", "account.move"):
            cls._liberar(modelo, allow_create=True, allow_update=True)
        cls.configurar = cls._ferramenta("cheques_configurar")
        cls.registrar = cls._ferramenta("cheque_registrar")
        cls.fluxo = cls._ferramenta("fluxo_projetado")
        cls.cliente = cls.env["res.partner"].create(
            {"name": "Cliente Cheque", "customer_rank": 1})
        cls.env.user.gz_alcada_maxima = 0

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

    def _exige_pdc(self):
        if "effective_date" not in self.env["account.payment"]._fields:
            self.skipTest("base_accounting_kit sem suporte a PDC.")

    # ── Configuração ──────────────────────────────────────────────────

    def test_plano_nao_cria_nada(self):
        """Criar conta no plano de contas não se faz com clique cego."""
        antes = self.env["account.journal"].search_count(
            [("code", "=", "CHQ")])
        r = self.configurar.execute({"reutilizar_transitorias": True})
        self.assertTrue(r["plano"])
        self.assertTrue(r["nada_foi_gravado"])
        self.assertEqual(
            self.env["account.journal"].search_count([("code", "=", "CHQ")]),
            antes)

    def test_plano_explica_as_naturezas_opostas(self):
        """Juntar as duas contas compensaria os saldos e esconderia
        ambos — a explicação evita que alguém 'simplifique'."""
        r = self.configurar.execute({})
        self.assertIn("OPOSTA", r["observacao"])

    def test_aplicar_cria_o_diario(self):
        plano = self.configurar.execute({"reutilizar_transitorias": True})
        self.configurar.execute({"token": plano["token"]})
        self.assertTrue(self.env["account.journal"].search(
            [("code", "=", "CHQ"), ("company_id", "=", self.company.id)]))

    def test_configurar_e_idempotente(self):
        """Rodar duas vezes não pode duplicar diário nem conta."""
        for _i in range(2):
            plano = self.configurar.execute({"reutilizar_transitorias": True})
            self.configurar.execute({"token": plano["token"]})
        self.assertEqual(
            self.env["account.journal"].search_count([
                ("code", "=", "CHQ"),
                ("company_id", "=", self.company.id)]), 1)

    # ── Registro ──────────────────────────────────────────────────────

    def _configurar(self):
        plano = self.configurar.execute({"reutilizar_transitorias": True})
        self.configurar.execute({"token": plano["token"]})

    def test_bom_para_e_obrigatorio(self):
        """A propriedade central.

        Sem a data do 'bom para', o valor entra no caixa hoje e a
        projeção mostra dinheiro que ainda não existe — sem erro, sem
        aviso.
        """
        self._exige_pdc()
        self._configurar()
        with self.assertRaises(UserError) as ctx:
            self.registrar.execute({
                "sentido": "recebido", "partner_id": self.cliente.id,
                "valor": 1000.0})
        self.assertIn("caixa na data de HOJE", str(ctx.exception))

    def test_sentido_invalido_e_recusado(self):
        with self.assertRaises(UserError) as ctx:
            self.registrar.execute({
                "sentido": "qualquer", "partner_id": self.cliente.id,
                "valor": 100.0, "bom_para": "2026-12-01"})
        self.assertIn("recebido", str(ctx.exception))

    def test_sem_diario_orienta_a_configurar(self):
        """Erro que diz o próximo passo, não só o que faltou."""
        self.env["account.journal"].search([
            ("code", "=", "CHQ"),
            ("company_id", "=", self.company.id)]).unlink()
        with self.assertRaises(UserError) as ctx:
            self.registrar.execute({
                "sentido": "recebido", "partner_id": self.cliente.id,
                "valor": 100.0, "bom_para": "2026-12-01"})
        self.assertIn("cheques_configurar", str(ctx.exception))

    def test_cheque_recebido_grava_a_data_do_bom_para(self):
        self._exige_pdc()
        self._configurar()
        r = self.registrar.execute({
            "sentido": "recebido", "partner_id": self.cliente.id,
            "valor": 1500.0, "bom_para": "2026-12-20", "numero": "004321"})
        pagamento = self.env["account.payment"].browse(r["payment_id"])
        self.assertEqual(str(pagamento.effective_date), "2026-12-20")
        self.assertEqual(pagamento.payment_type, "inbound")

    def test_cheque_emitido_e_saida(self):
        self._exige_pdc()
        self._configurar()
        r = self.registrar.execute({
            "sentido": "emitido", "partner_id": self.cliente.id,
            "valor": 800.0, "bom_para": "2026-12-15"})
        pagamento = self.env["account.payment"].browse(r["payment_id"])
        self.assertEqual(pagamento.payment_type, "outbound")

    def test_numero_e_referencia_ficam_gravados(self):
        """Sem número, cheque devolvido não se identifica."""
        self._exige_pdc()
        self._configurar()
        r = self.registrar.execute({
            "sentido": "recebido", "partner_id": self.cliente.id,
            "valor": 500.0, "bom_para": "2026-12-10",
            "numero": "009988", "referencia": "Bradesco ag 1234"})
        pagamento = self.env["account.payment"].browse(r["payment_id"])
        if "check_number" in pagamento._fields:
            self.assertEqual(pagamento.check_number, "009988")
        if "cheque_reference" in pagamento._fields:
            self.assertIn("Bradesco", pagamento.cheque_reference)

    # ── Fluxo de caixa ────────────────────────────────────────────────

    def test_fluxo_enxerga_cheque(self):
        """O buraco que isto fecha.

        O cheque baixa o título (sai de not_paid) mas não está no caixa
        (a transitória não é asset_cash). Caía entre as duas pernas da
        projeção e ficava invisível.
        """
        self._exige_pdc()
        self._configurar()
        r = self.fluxo.execute({"semanas": 8})
        self.assertTrue(r.get("inclui_cheques_a_compensar"))
        # O texto passou a tratar todo dinheiro EM TRÂNSITO (cheque ou
        # não); o que se prova é que o cheque entra (26/09/2026).
        self.assertIn("cheque", r["observacao"].lower())

    def test_fluxo_posiciona_pelo_bom_para(self):
        """Posicionar pela data de registro colocaria o dinheiro na
        semana errada — que é o mesmo que não ter a informação."""
        self._exige_pdc()
        self._configurar()
        hoje = fields.Date.context_today(self.env["account.payment"])
        futuro = fields.Date.add(hoje, weeks=3)
        antes = self.fluxo.execute({"semanas": 8})["saldo_projetado"]
        self.registrar.execute({
            "sentido": "recebido", "partner_id": self.cliente.id,
            "valor": 5000.0, "bom_para": str(futuro)})
        depois = self.fluxo.execute({"semanas": 8})["saldo_projetado"]
        self.assertGreater(
            depois, antes,
            "Cheque recebido tem que aumentar o saldo projetado.")

    def test_cheque_fora_do_horizonte_nao_entra(self):
        self._exige_pdc()
        self._configurar()
        hoje = fields.Date.context_today(self.env["account.payment"])
        longe = fields.Date.add(hoje, weeks=40)
        antes = self.fluxo.execute({"semanas": 4})["saldo_projetado"]
        self.registrar.execute({
            "sentido": "recebido", "partner_id": self.cliente.id,
            "valor": 9000.0, "bom_para": str(longe)})
        depois = self.fluxo.execute({"semanas": 4})["saldo_projetado"]
        self.assertEqual(antes, depois)
