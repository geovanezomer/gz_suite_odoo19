# -*- coding: utf-8 -*-
"""A conta do arquivo tem que ser a do diário.

O bug: informar o diário no wizard DESLIGAVA a validação. Foi possível
importar o extrato de Içara no banco de outra empresa — o dinheiro de
uma aparecia na conta da outra, o saldo das duas ficava errado, e
nenhum aviso.

Escolher o diário é dizer "sei qual é". Não é autorização para ignorar
o que o arquivo declara.

E a comparação era `digitos in numero` — SUBSTRING. A conta "8764"
casaria com "130008764" de outra empresa. Agora é sufixo, com mínimo
de cinco dígitos.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_conta_confere \\
         -u gz_financeiro_br --stop-after-init
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_conta_confere")
class TestContaConfere(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "ai.tool" not in cls.env:
            return
        cls.Ferramenta = cls.env["ai.tool"].sudo()

    def _journal(self, numero, nome="Banco Teste"):
        banco = self.env["res.partner.bank"].create({
            "acc_number": numero,
            "partner_id": self.env.company.partner_id.id,
        })
        return self.env["account.journal"].create({
            "name": nome, "code": nome[:5].upper().replace(" ", ""),
            "type": "bank", "company_id": self.env.company.id,
            "bank_account_id": banco.id,
        })

    def test_conta_do_santander_casa_com_a_do_diario(self):
        """ACCTID vem agência+conta grudadas: 2494 + 130008764."""
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        j = self._journal("13000876-4", "Santander ICA")
        self.assertTrue(self.Ferramenta._gz_conta_bate(
            {"conta": "2494130008764"}, j))

    def test_conta_de_outra_empresa_e_recusada(self):
        """O bug real: extrato de Içara no banco de Forquilhinha."""
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        j = self._journal("77005096-8", "Santander FOR")  # nº fictício: o real já existe na base
        self.assertFalse(self.Ferramenta._gz_conta_bate(
            {"conta": "2494130008764"}, j))

    def test_substring_nao_basta(self):
        """"8764" é sufixo de "130008764" mas tem menos de 5 dígitos
        distintivos — e conta curta demais não identifica nada."""
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        j = self._journal("8764", "Banco Curto")
        self.assertFalse(self.Ferramenta._gz_conta_bate(
            {"conta": "2494130008764"}, j))

    def test_diario_sem_conta_cadastrada_e_indefinido(self):
        """Não dá para afirmar nem negar — devolve None, e o wizard
        avisa em vez de bloquear."""
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        j = self.env["account.journal"].create({
            "name": "Sem conta", "code": "SEMC", "type": "bank",
            "company_id": self.env.company.id,
        })
        self.assertIsNone(self.Ferramenta._gz_conta_bate(
            {"conta": "2494130008764"}, j))

    def test_diario_informado_ainda_e_conferido(self):
        """O bug: informar o diário desligava a validação."""
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado")
        j = self._journal("77005096-8", "Santander OUTRA")
        r = self.Ferramenta._gz_buscar_diario_banco(
            {"conta": "2494130008764"}, journal_id=j.id)
        self.assertFalse(
            r["encontrado"],
            "informar o diário não pode desligar a conferência de conta")
        self.assertIn("empresa", r["motivo"].lower())
