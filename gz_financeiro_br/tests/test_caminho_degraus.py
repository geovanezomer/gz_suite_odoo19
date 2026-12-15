# -*- coding: utf-8 -*-
"""Caminho do Dinheiro: a ordem de decisão do degrau (01/10/2026).

1. produto do catálogo; 2. conta; 3. conciliação; 4. "não classificado".
A transferência entre empresas nunca se concilia dentro de uma só, e caía
inteira em "não classificado" — embora as linhas tragam o produto [TRF].
"""
from collections import defaultdict
from datetime import date
from types import SimpleNamespace as NS

from odoo.tests import TransactionCase, tagged


class _Conta(NS):
    def with_company(self, _empresa):
        return self

    def __hash__(self):
        return id(self)


def _linha(ident, conta, categoria=None):
    produto = NS(categ_id=categoria or False, name=categoria.name if categoria else "")
    return NS(id=ident, account_id=conta, product_id=produto,
              matched_debit_ids=frozenset(), matched_credit_ids=frozenset())


@tagged("post_install", "-at_install", "gz_caminho")
class TestDegrausRegras(TransactionCase):
    """As regras, com linhas simuladas: não dependem dos dados da base."""

    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]
        self.transf = _Conta(code="1.01.01.12.00", display_name="1.01.01.12.00 Transf.",
                             gz_sigla_gerencial=False)
        self.fornec = _Conta(code="2.01.01.03.01", display_name="2.01.01.03.01 Fornec.",
                             gz_sigla_gerencial=False)
        self.outra = _Conta(code="1.01.09.99.99", display_name="1.01.09.99.99 Outra",
                            gz_sigla_gerencial=False)
        self.ctx = {"liq": set(), "passagem": {self.transf, self.fornec, self.outra},
                    "pago_maior": set(), "resultado": set(), "cache": {},
                    "mapa": [("1.01.01.12.00", "TRF")], "em_aberto": {self.fornec},
                    "empresa": None}

    def _rodar(self, linha, valor):
        degraus, sub, ids = defaultdict(float), defaultdict(lambda: defaultdict(float)), defaultdict(list)
        self.Motor._seguir(linha, valor, self.ctx, degraus, sub, ids, 0, set())
        return degraus

    def test_produto_trf_decide_antes_da_conciliacao(self):
        trf = NS(id=9001, name="[TRF] Transferências")
        degraus = self._rodar(_linha(1, self.outra, trf), -5000.0)
        self.assertEqual(degraus["TRF"], -5000.0)
        self.assertFalse(degraus.get("NC"))

    def test_sem_produto_a_conta_decide(self):
        degraus = self._rodar(_linha(2, self.transf), 1200.0)
        self.assertEqual(degraus["TRF"], 1200.0)

    def test_fornecedor_sem_conciliacao_vai_para_sem_documento(self):
        degraus = self._rodar(_linha(3, self.fornec), -800.0)
        self.assertEqual(degraus["ABERTO"], -800.0)
        self.assertFalse(degraus.get("NC"), "não é mais 'não classificado'")

    def test_fornecedor_dentro_de_documento_vai_para_sem_documento(self):
        degraus, sub, ids = defaultdict(float), defaultdict(lambda: defaultdict(float)), defaultdict(list)
        self.Motor._acumular(_linha(6, self.fornec), -450.0, self.ctx, degraus, sub, ids)
        self.assertEqual(degraus["ABERTO"], -450.0)

    def test_passagem_sem_conciliacao_vai_para_conc(self):
        """A1/A12 (09/10/2026): conta de passagem sem conciliação passou
        pelo banco e espera o registro — degrau CONC, não NC."""
        degraus = self._rodar(_linha(4, self.outra), 70.0)
        self.assertEqual(degraus["CONC"], 70.0)
        self.assertFalse(degraus.get("NC"))

    def test_sem_categoria_fora_da_passagem_continua_nao_classificado(self):
        solta = _Conta(code="1.09.09.99.99", display_name="1.09.09.99.99 Solta",
                       gz_sigla_gerencial=False)
        degraus = self._rodar(_linha(7, solta), 70.0)
        self.assertEqual(degraus["NC"], 70.0, "o alarme continua existindo")

    def test_a8_mutuo_por_sinal_entradas_e_saidas(self):
        """A8 (09/10/2026): devolução de mútuo não é "mútuo recebido"."""
        mut = _Conta(code="1.01.02.03.92", display_name="1.01.02.03.92 Mútuo",
                     gz_sigla_gerencial="MUT")
        degraus, sub, ids = defaultdict(float), defaultdict(lambda: defaultdict(float)), defaultdict(list)
        self.Motor._acumular(_linha(9, mut), 100.0, self.ctx, degraus, sub, ids)
        self.Motor._acumular(_linha(10, mut), -40.0, self.ctx, degraus, sub, ids)
        self.assertEqual(dict(sub["MUT"]), {"entradas": 100.0, "saídas": -40.0})

    def test_ciclo_de_conciliacao_nao_some(self):
        """A9 (09/10/2026): linha já vista era um `return` mudo e o valor
        desaparecia do relatório."""
        linha = _linha(8, self.outra)
        degraus, sub, ids = defaultdict(float), defaultdict(lambda: defaultdict(float)), defaultdict(list)
        self.ctx.update(refs=defaultdict(lambda: defaultdict(float)), docs={},
                        pagamento=None, documento=None)
        self.Motor._seguir(linha, 55.0, self.ctx, degraus, sub, ids, 1, {8})
        self.assertEqual(degraus["NC"], 55.0)
        self.assertTrue(any("ciclo" in k for k in sub["NC"]))

    def test_produto_vence_a_conta(self):
        mut = NS(id=9002, name="[MUT] Mútuo")
        degraus = self._rodar(_linha(5, self.transf, mut), 300.0)
        self.assertEqual(degraus["MUT"], 300.0)
        self.assertFalse(degraus.get("TRF"))


@tagged("post_install", "-at_install", "gz_caminho")
class TestCaminhoSetembro(TransactionCase):
    """Aceitação com os dados REAIS de setembro/2026 (cópia da produção).
    Se os dados de setembro forem alterados depois, os testes se pulam."""

    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]

    def _valor(self, rel, chave):
        return next((l["grupo"] for l in rel["linhas"] if l["chave"] == chave), 0.0)

    def test_for_fecha_e_nao_sobra_nao_classificado(self):
        rel = self.Motor.gz_caminho([1], date(2026, 9, 1), date(2026, 9, 30))
        if abs(rel["conferencias"]["saldo_final_real"] - 33932.68) > 0.005:
            self.skipTest("dados de setembro da FOR mudaram desde a auditoria")
        self.assertTrue(rel["conferencias"]["fecha"], "o saldo continua fechando")
        self.assertAlmostEqual(rel["conferencias"]["saldo_final_calculado"], 33932.68, places=2)
        self.assertLess(abs(self._valor(rel, "NC")), 1.0)
        # As linhas da 1.01.01.12.00 trazem [TRF]: o que era "não classificado"
        # vai para TRF. Na FOR é ENTRADA: as cooperativas pagaram na conta
        # da matriz valores da MFU e da IMB.
        self.assertAlmostEqual(self._valor(rel, "TRF"), -11800.00 + 232302.26, delta=1.0)
        # Sem as OUTRAS PARCELAS da mesma dívida na base do rateio, o
        # pagamento de cada parcela vai inteiro para a natureza da nota:
        # INV = -349.696,54 + 130.125,58 (as compensações que sumiram), e
        # sobra em "sem documento" só o pagamento à BEL FIORE.
        self.assertAlmostEqual(self._valor(rel, "INV"), -219570.96, delta=1.0)
        self.assertAlmostEqual(self._valor(rel, "ABERTO"), -6882.40, delta=1.0)
        rotulos = [p["rotulo"] for p in rel["do_resultado_ao_caixa"]]
        self.assertTrue(any("sem documento conciliado" in r for r in rotulos),
                        "fornecedores em aberto aparecem na ponte competência x caixa")

    def test_gpr_dre_inalterada_e_caminho_fecha(self):
        dre = self.Motor.gz_dre([9], date(2026, 9, 1), date(2026, 9, 30))
        receita = self._valor(dre, "REC")
        if abs(receita - 39314.19) > 0.005:
            self.skipTest("dados de setembro da GPR mudaram desde a auditoria")
        self.assertAlmostEqual(self._valor(dre, "=RP"), 26385.94, places=2)
        rel = self.Motor.gz_caminho([9], date(2026, 9, 1), date(2026, 9, 30))
        self.assertTrue(rel["conferencias"]["fecha"])


@tagged("post_install", "-at_install", "gz_caminho")
class TestReferencias(TransactionCase):
    """Lista por pagamento e documento, com o valor (01/10/2026)."""

    def setUp(self):
        super().setUp()
        self.montar = self.env["gz.relatorio.gerencial"]._gz_montar_referencias

    def test_duas_quitacoes_da_mesma_nota_viram_parcelas(self):
        itens = [
            {"documento": "NF-e 22892", "documento_id": 7, "data": "2026-09-20",
             "pagamento": "BNK1/2", "valor": -4104.00},
            {"documento": "NF-e 22892", "documento_id": 7, "data": "2026-09-05",
             "pagamento": "BNK1/1", "valor": -4105.58},
            {"documento": "NF-e 31000", "documento_id": 8, "data": "2026-09-06",
             "pagamento": "BNK1/3", "valor": -100.00},
        ]
        linhas = self.montar(itens, -8309.58)
        textos = [l["texto"] for l in linhas]
        self.assertIn("NF-e 22892 · parcela 1 · R$ -4.105,58", textos, "pela data do pagamento")
        self.assertIn("NF-e 22892 · parcela 2 · R$ -4.104,00", textos)
        self.assertIn("NF-e 31000 · R$ -100,00", textos, "um pagamento só: sem 'parcela'")

    def test_soma_bate_ao_centavo(self):
        itens = [{"documento": "Doc %s" % i, "documento_id": i, "data": "", "pagamento": "",
                  "valor": 10.0 / 3} for i in range(3)]
        linhas = self.montar(itens, 10.0)
        self.assertEqual(round(sum(l["valor"] for l in linhas), 2), 10.00)
        self.assertEqual(sorted(l["valor"] for l in linhas), [3.33, 3.33, 3.34])

    def test_limite_agrupa_as_menores_e_mantem_a_soma(self):
        itens = [{"documento": "Doc %02d" % i, "documento_id": i, "data": "", "pagamento": "",
                  "valor": float(i + 1)} for i in range(35)]
        total = sum(i["valor"] for i in itens)
        linhas = self.montar(itens, total)
        self.assertEqual(len(linhas), 30)
        self.assertIn("outras referências", linhas[-1]["rotulo"])
        self.assertAlmostEqual(sum(l["valor"] for l in linhas), total, places=2)

    def test_setembro_for_cada_degrau_bate_com_a_lista(self):
        from datetime import date as _date
        rel = self.env["gz.relatorio.gerencial"].gz_caminho([1], _date(2026, 9, 1), _date(2026, 9, 30))
        if abs(rel["conferencias"]["saldo_final_real"] - 33932.68) > 0.005:
            self.skipTest("dados de setembro da FOR mudaram desde a auditoria")
        for linha in rel["linhas"]:
            if linha.get("referencias"):
                self.assertAlmostEqual(sum(r["valor"] for r in linha["referencias"]),
                                       linha["grupo"], places=2, msg=linha["chave"])
