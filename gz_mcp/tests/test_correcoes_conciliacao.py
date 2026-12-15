# -*- coding: utf-8 -*-
"""Motor de conciliação, OFX e ferramentas MCP — grupo B (09/10/2026).

Cada teste falha contra o código anterior a esta entrega.

Rodar: --test-tags gz_conciliacao_correcoes
"""
import base64
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.models.ofx_parser import _dec, parse_ofx
from ._ponte import pular_se_ponte

DIA = date(2030, 3, 10)

OFX = """OFXHEADER:100
DATA:OFXSGML
CHARSET:1252

<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL
<BANKACCTFROM><BANKID>033<ACCTID>123456789</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20300301<DTEND>20300331
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20300310<TRNAMT>-1.234,56
<FITID>A1<MEMO>PAGTO {memo}</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>10,00<DTASOF>20300331</LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""


class _Base(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for modelo in ("account.bank.statement.line", "account.move",
                       "account.move.line", "account.account",
                       "account.journal", "res.partner",
                       "gz.extrato.importado", "ir.attachment"):
            cls._liberar(modelo, allow_create=True, allow_update=True,
                         allow_unlink=True)
        cls.env.user.gz_alcada_maxima = 0
        cls.Ferramenta = cls.env["ai.tool"].sudo()
        cls.banco = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.env.company.id)],
            limit=1)
        # Na produção a transitória (1.01.01.02.00) é conciliável.
        if cls.banco.suspense_account_id:
            cls.banco.suspense_account_id.reconcile = True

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

    def _linha(self, valor, ref="TESTE 2030", journal=None):
        journal = journal or self.banco
        if not journal or not journal.suspense_account_id:
            self.skipTest("Base sem diário bancário com transitória.")
        return self.env["account.bank.statement.line"].create({
            "journal_id": journal.id, "date": DIA,
            "payment_ref": ref, "amount": valor})


@tagged("post_install", "-at_install", "gz_conciliacao_correcoes")
class TestCorrecoesB(_Base):

    # ── B14 ─────────────────────────────────────────────────────────
    def test_b14_virgula_decimal_nao_vira_zero(self):
        self.assertEqual(_dec("1.234,56"), Decimal("1234.56"))
        self.assertEqual(_dec("-1.234,56"), Decimal("-1234.56"))
        self.assertEqual(_dec("1234,56"), Decimal("1234.56"))
        self.assertEqual(_dec("1,234.56"), Decimal("1234.56"))
        self.assertEqual(_dec("-12.50"), Decimal("-12.50"))
        self.assertEqual(_dec("1.234.567"), Decimal("1234567"))

    def test_b14_arquivo_cp1252_e_lido_como_cp1252(self):
        conteudo = OFX.format(memo="CLINICA – BOLETO").encode("cp1252")
        extrato = parse_ofx(conteudo)
        transacao = extrato["transacoes"][0]
        self.assertAlmostEqual(transacao["valor"], -1234.56, 2)
        self.assertIn("–", transacao.get("memo") or transacao.get(
            "descricao") or str(transacao))

    # ── B17 ─────────────────────────────────────────────────────────
    def test_b17_memoria_por_ncm_nao_colide_com_o_nivel_geral(self):
        Memoria = self.env["gz.conta.memoria"]
        parceiro = self.env["res.partner"].create({"name": "Fornecedor NCM"})
        conta = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        Memoria.gz_registrar(parceiro, conta, descricao=None, valor=10.0,
                             ncm="9018.49.12")
        registros = Memoria.search([("partner_id", "=", parceiro.id)])
        self.assertEqual(len(registros), 2, "geral + NCM, sem colisão")
        self.assertEqual(sorted(registros.mapped("ncm"), key=str),
                         sorted([False, "90184912"], key=str))
        # Reforçar o geral não pode reforçar o de código de serviço.
        Memoria.gz_registrar(parceiro, conta, valor=10.0,
                             codigo_servico="04.01")
        Memoria.gz_registrar(parceiro, conta, valor=10.0)
        geral = Memoria.search([("partner_id", "=", parceiro.id),
                                ("ncm", "=", False),
                                ("codigo_servico", "=", False)])
        self.assertEqual(geral.ocorrencias, 3)
        servico = Memoria.search([("partner_id", "=", parceiro.id),
                                  ("codigo_servico", "=", "04.01")])
        self.assertEqual(servico.ocorrencias, 1)

    # ── B19 ─────────────────────────────────────────────────────────
    def _verde(self, linha, conta):
        linha.sudo().write({"gz_sugestao_acao": "conta",
                            "gz_sugestao_confianca": 95})
        self.assertEqual(linha.gz_sugestao_faixa, "verde")

    def test_b19_aceitar_verdes_aplica_so_o_que_foi_planejado(self):
        pular_se_ponte(self)
        ferramenta = self._ferramenta("aceitar_verdes")
        conta = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        planejada = self._linha(-10.0, "VERDE PLANEJADA")
        self._verde(planejada, conta)
        Linha = type(self.env["account.bank.statement.line"])
        outras_verdes = self.env["account.bank.statement.line"].search([
            ("is_reconciled", "=", False), ("gz_sugestao_faixa", "=", "verde"),
            ("gz_sugestao_acao", "in", ["titulo", "conta"])])
        plano = ferramenta.execute({})
        self.assertIn(planejada.id, outras_verdes.ids)
        nova = self._linha(-20.0, "VERDE DEPOIS DO PLANO")
        self._verde(nova, conta)
        recebidas = []
        with patch.object(Linha, "action_gz_aceitar_todas_verdes",
                          lambda s: recebidas.append(s.ids) or {}):
            ferramenta.execute({"token": plano["token"]})
        self.assertTrue(recebidas)
        self.assertNotIn(nova.id, recebidas[0],
                         "linha que ninguém viu no plano não entra")
        self.assertIn(planejada.id, recebidas[0])

    def test_b19_aceitar_verdes_recusa_token_falso(self):
        ferramenta = self._ferramenta("aceitar_verdes")
        conta = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        self._verde(self._linha(-10.0, "VERDE"), conta)
        with self.assertRaises(UserError):
            ferramenta.execute({"token": "token-inventado"})

    def test_b19_importacao_desfazer_so_com_o_token(self):
        pular_se_ponte(self)
        if not self.banco:
            self.skipTest("Base sem diário bancário.")
        ferramenta = self._ferramenta("importacao_desfazer")
        importacao = self.env["gz.extrato.importado"].create({
            "nome_arquivo": "teste.ofx", "journal_id": self.banco.id})
        plano = ferramenta.execute({"importacao_id": importacao.id})
        resposta = ferramenta.execute({"token": plano["token"]})
        self.assertTrue(resposta["sucesso"])

    def test_b19_revisar_le_arquivo_base64_e_conteudo(self):
        texto = OFX.format(memo="X")
        self.assertEqual(self.Ferramenta._gz_extrair_ofx(
            {"conteudo": texto}), texto)
        codificado = base64.b64encode(texto.encode()).decode()
        self.assertEqual(self.Ferramenta._gz_extrair_ofx(
            {"arquivo_base64": codificado}), texto.encode())

    def test_b19_conciliar_aplicar_repassa_confirmar_parceiro(self):
        pular_se_ponte(self)
        ferramenta = self._ferramenta("conciliar_aplicar")
        recebido = {}

        class Parar(Exception):
            pass

        def validar(s, linha, titulos, contas, parcial=False,
                    confirmar_parceiro=False):
            recebido["confirmar_parceiro"] = confirmar_parceiro
            raise Parar()

        Tool = type(self.env["ai.tool"])
        with patch.object(Tool, "_gz_resolver_conciliacao",
                          lambda s, l, a: (None, None, None)), \
                patch.object(Tool, "_gz_validar_conciliacao", validar):
            with self.assertRaises(Parar):
                ferramenta._gz_conciliar_aplicar({
                    "statement_line_id": 1, "move_line_id": 2,
                    "confirmar_parceiro": True})
        self.assertTrue(recebido["confirmar_parceiro"])

    # ── B20 ─────────────────────────────────────────────────────────
    def test_b20_transferencia_usa_a_conta_de_transito_e_casa_a_outra_perna(self):
        empresa = self.env.company
        transito = empresa.transfer_account_id
        if not transito:
            self.skipTest("Empresa sem conta de transferência entre bancos.")
        transito.reconcile = True
        destino = self.env["account.journal"].create({
            "name": "Destino 2030", "code": "DT30", "type": "bank",
            "company_id": empresa.id})
        ferramenta = self._ferramenta("extrato_transferir")
        # A outra perna já chegou no destino e foi lançada no trânsito.
        outra = self._linha(500.0, "TED RECEBIDA", journal=destino)
        Ferramenta = self.Ferramenta
        Ferramenta._gz_reclassificar(
            outra, Ferramenta._gz_linha_suspensa(outra),
            [{"account_id": transito.id, "conta": "", "valor": 500.0}], None)
        linha = self._linha(-500.0, "TED ENVIADA")
        plano = ferramenta.execute({"statement_line_id": linha.id,
                                    "journal_destino_id": destino.id})
        self.assertIn(transito.code, plano["conta_de_transito"])
        resposta = ferramenta.execute({"token": plano["token"]})
        contas = linha.move_id.line_ids.mapped("account_id")
        self.assertIn(transito, contas)
        self.assertNotIn(destino.default_account_id, contas,
                         "o banco de destino não é contado duas vezes")
        self.assertEqual(resposta["casada_com"], outra.move_id.name)

    # ── B21 ─────────────────────────────────────────────────────────
    def test_b21_lancar_nao_cria_lancamento_novo(self):
        ferramenta = self._ferramenta("extrato_lancar")
        conta = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        linha = self._linha(-80.0, "TARIFA 2030")
        antes = self.env["account.move"].search_count([])
        plano = ferramenta.execute({"statement_line_id": linha.id,
                                    "conta": conta.code})
        ferramenta.execute({"token": plano["token"]})
        self.assertEqual(self.env["account.move"].search_count([]), antes)
        self.assertIn(conta, linha.move_id.line_ids.mapped("account_id"))
        linha.invalidate_recordset(["is_reconciled"])
        self.assertTrue(linha.is_reconciled)
        # E o Reverter devolve a linha à fila.
        linha.action_gz_reverter()
        linha.invalidate_recordset(["is_reconciled"])
        self.assertFalse(linha.is_reconciled)
        self.assertIn(linha.journal_id.suspense_account_id,
                      linha.move_id.line_ids.mapped("account_id"))

    # ── B22 ─────────────────────────────────────────────────────────
    def test_b22_referencia_sem_acento(self):
        aml = NS(move_id=NS(ref="Clínica São José"),
                 partner_id=NS(name="Clínica São José Ltda"))
        linha = NS(payment_ref="PIX ENVIADO CLINICA SAO JOSE")
        self.assertEqual(self.Ferramenta._gz_sinal_referencia(aml, linha), 1.0)
        aml = NS(move_id=NS(ref=""), partner_id=NS(name="Clínica São José"))
        self.assertEqual(self.Ferramenta._gz_sinal_referencia(aml, linha), 0.6)

    # ── B23 ─────────────────────────────────────────────────────────
    def test_b23_padroes_fixos_sugerem_a_conta_certa_com_o_peso_certo(self):
        from odoo.addons.gz_mcp.models.gz_arbitro import PESO
        Conta = self.env["account.account"]
        rendimento = Conta.create({"code": "3.99.30.01",
                                   "name": "Receitas Financeiras 2030",
                                   "account_type": "income_other"})
        emitidos = Conta.create({"code": "2.99.30.01",
                                 "name": "Cheques Emitidos a Pagar 2030",
                                 "account_type": "liability_current"})
        compensar = Conta.create({"code": "1.99.30.01",
                                  "name": "Cheques a Compensar",
                                  "account_type": "asset_current"})
        casos = [("Rendimento Liquido De Contamax 7000", 0.04, rendimento),
                 ("Cheque Emitido/debitado 000123", -21300.0, emitidos),
                 ("Devolucao de cheque 000777", 500.0, compensar)]
        for ref, valor, esperada in casos:
            achados = self.Ferramenta._gz_fonte_padrao_fixo(
                self._linha(valor, ref))
            self.assertTrue(achados, ref)
            self.assertEqual(achados[0]["peso"], PESO["regra"] - 5, ref)
            conta = Conta.browse(achados[0]["account_id"])
            self.assertEqual(conta.account_type, esperada.account_type, ref)

    # ── B24 ─────────────────────────────────────────────────────────
    def test_b24_conta_de_encargos_por_empresa(self):
        Param = self.env["ir.config_parameter"].sudo()
        matriz = self.env.company
        filial = self.env["res.company"].create({"name": "Filial Encargos"})
        so_matriz = self.env["account.account"].create({
            "code": "3.99.24.01", "name": "Juros só da matriz",
            "account_type": "income_other",
            "company_ids": [(6, 0, [matriz.id])]})
        da_filial = self.env["account.account"].with_company(filial).create({
            "code": "3.99.24.02", "name": "Juros da filial",
            "account_type": "income_other",
            "company_ids": [(6, 0, [filial.id])]})
        chave = "gz_mcp.conta_juros_recebidos"
        Param.set_param(chave, str(so_matriz.id))
        conta, _motivo = self.Ferramenta._gz_conta_configurada(chave, matriz)
        self.assertEqual(conta, so_matriz)
        conta, motivo = self.Ferramenta._gz_conta_configurada(chave, filial)
        self.assertFalse(conta, "a conta da matriz não serve à filial")
        self.assertIn("company_id=%s" % filial.id, motivo)
        Param.set_param("%s.%s" % (chave, filial.id), str(da_filial.id))
        conta, _motivo = self.Ferramenta._gz_conta_configurada(chave, filial)
        self.assertEqual(conta, da_filial)
