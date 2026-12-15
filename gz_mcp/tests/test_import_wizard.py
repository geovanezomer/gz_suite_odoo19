# -*- coding: utf-8 -*-
"""O wizard de importação de XML.

**Tinha zero testes** — 507 linhas que leem XML de terceiro e gravam
fatura. Estes cobrem os pontos onde errar custa: o teto de tamanho, a
distinção entre arredondamento e divergência real, e a titularidade.
"""
import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.wizards.gz_nfe_import_wizard import (
    TAMANHO_MAXIMO_XML)


@tagged("post_install", "-at_install", "gz_import_wizard")
class TestImportWizard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Fornecedor Wizard"})

    def _fatura(self):
        return self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.parceiro.id,
        })

    def _wizard(self, conteudo=b"<xml/>"):
        return self.env["gz.nfe.import.wizard"].create({
            "move_id": self._fatura().id,
            "arquivo": base64.b64encode(conteudo),
            "arquivo_nome": "nota.xml",
        })

    # ── Teto de tamanho ──────────────────────────────────────────────

    def test_arquivo_grande_demais_e_recusado(self):
        """**O caso real não é XML gigante — é o arquivo errado.**

        Alguém arrasta o PDF do boleto ou um backup de 40 MB. Sem teto,
        o worker processa lixo até estourar com mensagem inútil.
        """
        grande = b"x" * (TAMANHO_MAXIMO_XML + 1)
        wizard = self._wizard(grande)
        with self.assertRaises(UserError) as ctx:
            wizard._ler_xml()
        msg = str(ctx.exception)
        self.assertIn("MB", msg)
        # A mensagem precisa dizer o que provavelmente aconteceu.
        self.assertIn("PDF", msg)

    def test_arquivo_no_limite_passa_do_teto(self):
        """O teto não pode barrar nota legítima.

        Chega ao parser (e falha lá, porque não é XML de verdade) — o
        que importa é NÃO ter parado no tamanho.
        """
        with self.assertRaises(UserError) as ctx:
            self._wizard(b"<x/>" * 1000)._ler_xml()
        self.assertNotIn("limite de", str(ctx.exception))

    def test_sem_arquivo_pede_o_arquivo(self):
        wizard = self.env["gz.nfe.import.wizard"].create(
            {"move_id": self._fatura().id})
        with self.assertRaises(UserError) as ctx:
            wizard._ler_xml()
        self.assertIn("Selecione", str(ctx.exception))

    # ── Divergência × arredondamento ─────────────────────────────────

    def _alertas_com_diferenca(self, total, diferenca):
        """Roda o trecho real do wizard, não uma conta minha.

        Testar `max(1.0, total*0.01)` num assert só provaria que sei
        multiplicar. O que precisa ser garantido é que o WIZARD
        distingue — então o teste chama o método que monta os alertas.
        """
        wizard = self._wizard()
        linhas = {'linhas': [], 'total': total, 'diferenca': diferenca}
        # `_alerta_de_diferenca` isola a decisão para poder ser testada
        # sem montar uma NF-e inteira.
        return wizard._alerta_de_diferenca(linhas)

    def test_centavos_sao_arredondamento(self):
        """Nota com muitos itens acumula centavos — é rotina."""
        alerta = self._alertas_com_diferenca(1000.0, 0.03)
        self.assertIn('absorvida', alerta)
        self.assertNotIn('DIVERGÊNCIA', alerta)

    def test_valor_alto_e_divergencia(self):
        """R$ 340 numa nota de mil não é arredondamento de item.

        É item que o parser não leu, desconto não aplicado, ou XML de
        outra nota — e o operador precisa saber ANTES de confirmar.
        """
        alerta = self._alertas_com_diferenca(1000.0, 340.0)
        self.assertIn('DIVERGÊNCIA', alerta)
        self.assertIn('confira se o XML é o certo', alerta)

    def test_nota_pequena_tem_piso_de_um_real(self):
        """1% de R$ 20 seria 20 centavos — apertado demais.

        O piso evita que nota pequena dispare alarme por arredondamento
        legítimo.
        """
        alerta = self._alertas_com_diferenca(20.0, 0.50)
        self.assertNotIn('DIVERGÊNCIA', alerta)

    def test_diferenca_negativa_tambem_alerta(self):
        """A soma dos itens pode passar do total da nota."""
        alerta = self._alertas_com_diferenca(1000.0, -340.0)
        self.assertIn('DIVERGÊNCIA', alerta)

    # ── Titularidade ─────────────────────────────────────────────────

    def test_wizard_usa_o_mixin_compartilhado(self):
        """A regra vive num lugar só — wizard e nota recebida.

        Se alguém reimplementar a validação aqui, este teste continua
        passando mas a intenção fica registrada: o método delega.
        """
        import inspect
        from odoo.addons.gz_mcp.wizards import gz_nfe_import_wizard
        fonte = inspect.getsource(
            gz_nfe_import_wizard.GzNfeImportWizard._validar_titularidade)
        self.assertIn("gz.titularidade.mixin", fonte,
                      "a validação precisa delegar ao mixin")


@tagged("post_install", "-at_install", "gz_conta_transitoria")
class TestContaTransitoria(TransactionCase):
    """Linha sem conta não pode impedir a fatura de nascer.

    **O erro que isto corrige.** O Odoo recusa gravar linha sem
    `account_id` — "Conta necessária ausente na linha contábil", no meio
    de uma nota de 123 itens. A importação inteira se perde, e o
    operador não tem onde classificar porque a fatura nem existe.

    Passou a acontecer quando o diário de compras ficou sem conta
    padrão, decisão deliberada para ninguém aceitar palpite errado
    pré-preenchido. A consequência não prevista foi tirar também a rede
    de segurança da gravação.

    Uma tentativa anterior BLOQUEOU a importação exigindo a conta no
    wizard — e estava errada: o wizard é prévia, a classificação
    acontece na fatura. Bloquear ali impede o dado de chegar onde a
    decisão é tomada.
    """

    def test_existe_conta_transitoria(self):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Forn Transitoria"}).id,
        })
        conta = move._gz_conta_a_classificar()
        self.assertTrue(
            conta,
            "sem conta de despesa na empresa, a importação volta a "
            "falhar — e aí o erro do Odoo é preferível a gravar num "
            "lugar arbitrário")
        self.assertIn(conta.account_type,
                      ("expense", "expense_direct_cost"))

    def test_conta_transitoria_e_da_empresa(self):
        """Conta de outra empresa faria o Odoo recusar a fatura."""
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Forn Transitoria 2"}).id,
        })
        conta = move._gz_conta_a_classificar()
        if conta:
            self.assertIn(move.company_id.id, conta.company_ids.ids)
