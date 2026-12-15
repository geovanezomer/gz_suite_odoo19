# -*- coding: utf-8 -*-
"""Pure tests of motor/normalizar.py and motor/tipos.py (no database)."""
import datetime
import json

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import VERSAO_MOTOR
from odoo.addons.gz_conciliacao.motor import normalizar as n
from odoo.addons.gz_conciliacao.motor import tipos as t

# Valid documents (check digits computed): numeric CNPJs, the RFB example of
# the alphanumeric CNPJ, CPFs.
CNPJ_A = "11222333000181"
CNPJ_B = "86533346000170"
CNPJ_C = "12345678000195"
CNPJ_C_FILIAL = "12345678000276"
CNPJ_CAIXA = "00360305000104"
CNPJ_ALFA = "12ABC34501DE35"
CPF_A = "52998224725"
CPF_B = "11144477735"

D, P, T = n.TIPO_CHAVE_DOCUMENTO, n.TIPO_CHAVE_PARCEIRO, n.TIPO_CHAVE_TEXTO

#: (história do extrato, documentos esperados, chave_padrao esperada, contraparte esperada)
CASOS_BR = [
    # PIX / TED com nome e documento, caixa e espaços variando
    ("PIX ENVIADO 11.222.333/0001-81 POSTO SAO JOSE", (CNPJ_A,), (D, CNPJ_A), "POSTO SAO JOSE"),
    ("pix enviado   11222333000181   posto são josé", (CNPJ_A,), (D, CNPJ_A), "POSTO SAO JOSE"),
    ("Pix Enviado Posto Sao Jose 11.222.333/0001-81", (CNPJ_A,), (D, CNPJ_A), "POSTO SAO JOSE"),
    ("PIX ENVIADO FULANO DE TAL", (), (T, "FULANO TAL"), "FULANO DE TAL"),
    ("PIX  ENVIADO  FULANO   DE TAL ", (), (T, "FULANO TAL"), "FULANO DE TAL"),
    ("pix enviado fulano de tal", (), (T, "FULANO TAL"), "FULANO DE TAL"),
    ("Ted Recebida 86533346000170", (CNPJ_B,), (D, CNPJ_B), None),
    ("TED RECEBIDA 86.533.346/0001-70 ORTHOPHYSIO SERVICOS", (CNPJ_B,), (D, CNPJ_B), "ORTHOPHYSIO SERVICOS"),
    ("TED ENVIADA 12.345.678/0001-95 DENTAL SUL", (CNPJ_C,), (D, CNPJ_C), "DENTAL SUL"),
    ("TED86533346000170", (CNPJ_B,), (D, CNPJ_B), None),
    ("PIX RECEBIDO 529.982.247-25 MARIA DA SILVA", (CPF_A,), (D, CPF_A), "MARIA DA SILVA"),
    ("PIX REC 52998224725 MARIA DA SILVA", (CPF_A,), (D, CPF_A), "MARIA DA SILVA"),
    ("PIX RECEBIDO ***.982.247-** MARIA DA SILVA", (), (T, "MARIA SILVA"), "MARIA DA SILVA"),
    ("PIX ENV 111.444.777-35 JOAO PEREIRA", (CPF_B,), (D, CPF_B), "JOAO PEREIRA"),
    ("PIX QRS ORTHOPHYSIO", (), (T, "ORTHOPHYSIO"), "ORTHOPHYSIO"),
    ("SISPAG FORNECEDORES TED ORTHOPHYSIO", (), (T, "ORTHOPHYSIO"), "ORTHOPHYSIO"),
    ("PIX ENVIADO 12.ABC.345/01DE-35 NOVA EMPRESA", (CNPJ_ALFA,), (D, CNPJ_ALFA), "NOVA EMPRESA"),
    ("PIX ENVIADO 12ABC34501DE35", (CNPJ_ALFA,), (D, CNPJ_ALFA), None),
    # documentos inválidos são recusados
    ("PIX ENVIADO 11.222.333/0001-82 POSTO SAO JOSE", (), (T, "POSTO SAO JOSE"), "POSTO SAO JOSE"),
    ("TED RECEBIDA 86533346000171", (), None, None),
    ("PIX ENVIADO 529.982.247-26 MARIA", (), (T, "MARIA"), "MARIA"),
    ("PIX ENVIADO 000.000.000-00", (), None, None),
    ("PIX ENVIADO 11111111111111", (), None, None),
    # genéricos: nada a aprender
    ("PIX ENVIADO", (), None, None),
    ("PIX RECEBIDO", (), None, None),
    ("TED RECEBIDA", (), None, None),
    ("TRANSF ENVIADA", (), None, None),
    ("PAGAMENTO DE BOLETO", (), None, None),
    ("DOC", (), None, None),
    ("PIX ENVIADO JOAO", (), None, "JOAO"),          # 1 token com 4 letras: genérico
    # sem prefixo
    ("POSTO SAO JOSE", (), (T, "POSTO SAO JOSE"), "POSTO SAO JOSE"),
    ("TARIFA PACOTE SERVICOS", (), (T, "TARIFA PACOTE SERVICOS"), "TARIFA PACOTE SERVICOS"),
    ("Tarifa Pacote Serviços", (), (T, "TARIFA PACOTE SERVICOS"), "TARIFA PACOTE SERVICOS"),
    ("TARIFA PIX", (), (T, "TARIFA"), "TARIFA"),
    ("TARIFA", (), (T, "TARIFA"), "TARIFA"),
    ("IOF", (), None, "IOF"),                          # 1 token com 3 letras: genérico
    # boletos e débitos automáticos
    ("PAGAMENTO DE BOLETO ENEL DISTRIBUICAO", (), (T, "ENEL DISTRIBUICAO"), "ENEL DISTRIBUICAO"),
    ("PAG BOLETO CELESC DISTRIBUICAO SA", (), (T, "CELESC DISTRIBUICAO"), "CELESC DISTRIBUICAO"),
    ("PAGTO TITULO UNIMED CRICIUMA", (), (T, "UNIMED CRICIUMA"), "UNIMED CRICIUMA"),
    ("DEB AUTOMATICO CELESC", (), (T, "CELESC"), "CELESC"),
    ("DEB AUTOM VIVO FIXO", (), (T, "VIVO FIXO"), "VIVO FIXO"),
    ("DEBITO AUTOMATICO SAMAE", (), (T, "SAMAE"), "SAMAE"),   # 1 token com 5 letras: válido
    ("PAGAMENTO DE BOLETO 34191.79001 01043.510047 91020.150008 1 96610000010000 ENEL DISTRIBUICAO",
     (), (T, "ENEL DISTRIBUICAO"), "ENEL DISTRIBUICAO"),
    ("PAG BOLETO ENEL", (), None, "ENEL"),             # 1 token com 4 letras: genérico
    # datas e números variáveis não entram na chave
    ("05/09 PIX ENVIADO POSTO SAO JOSE", (), (T, "POSTO SAO JOSE"), "POSTO SAO JOSE"),
    ("PIX ENVIADO POSTO SAO JOSE 18/07", (), (T, "POSTO SAO JOSE"), "POSTO SAO JOSE"),
    ("COMPRA CARTAO POSTO SAO JOSE 45,3L", (), (T, "POSTO SAO JOSE"), "POSTO SAO JOSE"),
    ("TED RECEBIDA CAIXA ECONOMICA 00.360.305/0001-04", (CNPJ_CAIXA,), (D, CNPJ_CAIXA), "CAIXA ECONOMICA"),
    ("PIX ENVIADO NF 1234 DENTAL SUL", (), (T, "DENTAL SUL"), "DENTAL SUL"),
]


class _Linha:
    """Duck-typed line for chave_padrao (any object with texto/texto_bruto/partner_id)."""

    def __init__(self, texto, texto_bruto="", partner_id=None):
        self.texto, self.texto_bruto, self.partner_id = texto, texto_bruto, partner_id


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestNormalizar(BaseCase):

    # -- corpus of real-looking BR histories ---------------------------------

    def test_casos_br_quantidade(self):
        self.assertGreaterEqual(len(CASOS_BR), 40)

    def test_casos_br_documentos(self):
        for texto, docs, _chave, _nome in CASOS_BR:
            with self.subTest(texto=texto):
                self.assertEqual(n.extrair_documentos(texto), docs)

    def test_casos_br_chave_padrao(self):
        for texto, _docs, chave, _nome in CASOS_BR:
            with self.subTest(texto=texto):
                self.assertEqual(n.chave_padrao(_Linha(texto)), chave)

    def test_casos_br_contraparte(self):
        for texto, _docs, _chave, nome in CASOS_BR:
            with self.subTest(texto=texto):
                self.assertEqual(n.contraparte(texto), nome)

    def test_casos_br_linha_extrato_igual_duck_typing(self):
        """LinhaExtrato derives the same key as the free function."""
        for i, (texto, docs, chave, _nome) in enumerate(CASOS_BR, start=1):
            with self.subTest(texto=texto):
                linha = t.LinhaExtrato(id=i, company_id=1, journal_id=1,
                                       data=datetime.date(2026, 9, 1), valor=-100, texto=texto)
                self.assertEqual(linha.documentos, docs)
                self.assertEqual(n.chave_padrao(linha), chave)

    # -- normalization --------------------------------------------------------

    def test_normalizar_acento_caixa_espacos(self):
        self.assertEqual(n.normalizar("  Clínica   São José\tLtda. "), "CLINICA SAO JOSE LTDA")
        self.assertEqual(n.normalizar("Pagto-Boleto/Ação"), "PAGTO BOLETO ACAO")
        self.assertEqual(n.normalizar(None), "")
        self.assertEqual(n.normalizar("ÇÃÕÉÜ"), "CAOEU")

    def test_tokens_stop_list_e_tamanho(self):
        self.assertEqual(n.tokens("PIX ENVIADO DE SA ME POSTO 123 AB12"), ("POSTO",))
        self.assertEqual(n.tokens("POSTO SAO JOSE POSTO"), ("POSTO", "SAO", "JOSE"))

    def test_stop_list_contem_lista_da_decisao(self):
        decisao = set("""PIX ENVIADO RECEBIDO REC ENV TED DOC TEF TRANSF TRANSFERENCIA PAG PAGTO
            PAGAMENTO BOLETO TIT TITULO DEB CRED AUT AUTOMATICO DEBITO CREDITO COMPRA CARTAO SAQUE
            DEP DEPOSITO LTDA EIRELI MEI SA ME EPP CIA DA DE DO DOS DAS E""".split())
        self.assertEqual(set(n.STOP_TOKENS_DECISAO), decisao)
        self.assertTrue(decisao <= n.STOP_TOKENS)

    def test_tarifa_nao_e_stop_word_nem_prefixo(self):
        self.assertNotIn("TARIFA", n.STOP_TOKENS)
        self.assertNotIn(("TARIFA",), n.PREFIXOS_BANCARIOS)
        self.assertEqual(n.chave_texto("TARIFA PIX"), "TARIFA")

    def test_chave_texto_regras(self):
        self.assertIsNone(n.chave_texto("PIX ENVIADO"))
        self.assertEqual(n.chave_texto("POSTO SAO JOSE"), "POSTO SAO JOSE")
        self.assertIsNone(n.chave_texto("PIX ENVIADO JOSE"))          # 1 token, 4 letras
        self.assertEqual(n.chave_texto("PIX ENVIADO JOSEF"), "JOSEF")   # 1 token, 5 letras
        self.assertEqual(n.chave_texto("A B C POSTO SAO JOSE CENTRO SUL"), "POSTO SAO JOSE CENTRO")
        self.assertEqual(n.chave_texto(("ABC", "DEF")), "ABC DEF")

    def test_texto_bruto_entra_na_chave(self):
        """Decision §3.1: keys read payment_ref + transaction_details/narration."""
        analise = n.analisar("PIX ENVIADO", {"name": "POSTO SAO JOSE", "memo": "11.222.333/0001-81"})
        self.assertEqual(analise.documentos, (CNPJ_A,))
        self.assertEqual(analise.chave_texto, "POSTO SAO JOSE")
        self.assertEqual(n.chave_padrao(_Linha("PIX ENVIADO", "POSTO SAO JOSE")), (T, "POSTO SAO JOSE"))

    def test_texto_de_detalhes_deterministico(self):
        self.assertEqual(n.texto_de_detalhes({"b": "Y", "a": ["X", None, 3]}), "X 3 Y")
        self.assertEqual(n.texto_de_detalhes(False), "")

    # -- documents ------------------------------------------------------------

    def test_cnpj_dv(self):
        for doc in (CNPJ_A, CNPJ_B, CNPJ_C, CNPJ_C_FILIAL, CNPJ_CAIXA, "11.222.333/0001-81"):
            with self.subTest(doc=doc):
                self.assertTrue(n.cnpj_valido(doc))
        for doc in ("11222333000182", "11222333000191", "00000000000000", "1122233300018", "ABCDEFGHIJKLMN"):
            with self.subTest(doc=doc):
                self.assertFalse(n.cnpj_valido(doc))

    def test_cnpj_alfanumerico(self):
        self.assertTrue(n.cnpj_valido("12.ABC.345/01DE-35"))
        self.assertFalse(n.cnpj_valido("12ABC34501DE36"))
        self.assertEqual(n.raiz_cnpj("12.ABC.345/01DE-35"), "12ABC345")
        self.assertEqual(n.filial_cnpj("12.ABC.345/01DE-35"), "01DE")
        # a 14-char word ending in digits is not taken for a CNPJ
        self.assertEqual(n.extrair_documentos("PAGAMENTOSABC12 TRANSFERENCI12"), ())

    def test_cpf_dv(self):
        for doc in (CPF_A, CPF_B, "529.982.247-25"):
            with self.subTest(doc=doc):
                self.assertTrue(n.cpf_valido(doc))
        for doc in ("52998224726", "11111111111", "5299822472", "123.456.789-00"):
            with self.subTest(doc=doc):
                self.assertFalse(n.cpf_valido(doc))

    def test_raiz_e_filial(self):
        self.assertEqual(n.raiz_cnpj(CNPJ_C), "12345678")
        self.assertEqual(n.raiz_cnpj(CNPJ_C_FILIAL), "12345678")
        self.assertEqual(n.filial_cnpj(CNPJ_C), "0001")
        self.assertEqual(n.filial_cnpj(CNPJ_C_FILIAL), "0002")
        self.assertIsNone(n.raiz_cnpj("12345678000196"))
        self.assertIsNone(n.raiz_cnpj(CPF_A))

    def test_varios_documentos_ordem_do_texto(self):
        texto = "TED %s REMETENTE %s" % (CNPJ_C, "529.982.247-25")
        self.assertEqual(n.extrair_documentos(texto), (CNPJ_C, CPF_A))
        self.assertEqual(n.extrair_cnpjs(texto), (CNPJ_C,))
        self.assertEqual(n.extrair_cpfs(texto), (CPF_A,))
        self.assertEqual(n.extrair_documentos("%s %s" % (CNPJ_A, CNPJ_A)), (CNPJ_A,))

    def test_cnpj_nao_vira_cpf(self):
        """The 11-digit windows of a CNPJ are never read as CPFs."""
        self.assertEqual(n.extrair_documentos(CNPJ_B), (CNPJ_B,))

    def test_documento_dentro_de_codigo_de_barras_ignorado(self):
        barras = "8" * 30 + CNPJ_A    # 44 digits, the last 14 form a valid CNPJ
        self.assertEqual(len(barras), 44)
        self.assertEqual(n.extrair_documentos("PAG BOLETO " + barras), ())

    def test_chave_ignora_documento_da_propria_empresa(self):
        linha = _Linha("TED ENVIADA %s PARA %s" % (CNPJ_CAIXA, CNPJ_C))
        self.assertEqual(n.chave_padrao(linha), (D, CNPJ_CAIXA))
        self.assertEqual(n.chave_padrao(linha, documentos_ignorados=["00.360.305/0001-04"]), (D, CNPJ_C))

    def test_limpar_documento(self):
        self.assertEqual(n.limpar_documento("12.345.678/0001-95"), CNPJ_C)
        self.assertEqual(n.limpar_documento("12.abc.345/01de-35"), CNPJ_ALFA)
        self.assertEqual(n.limpar_documento(None), "")

    # -- key priority ---------------------------------------------------------

    def test_prioridade_documento_parceiro_texto(self):
        self.assertEqual(n.chave_padrao(_Linha("PIX ENVIADO %s POSTO SAO JOSE" % CNPJ_A, partner_id=7)),
                         (D, CNPJ_A))
        self.assertEqual(n.chave_padrao(_Linha("PIX ENVIADO POSTO SAO JOSE", partner_id=7)),
                         (P, "partner:7"))
        self.assertEqual(n.chave_padrao(_Linha("PIX ENVIADO", partner_id=7)), (P, "partner:7"))
        self.assertEqual(n.chave_padrao(_Linha("PIX ENVIADO POSTO SAO JOSE")), (T, "POSTO SAO JOSE"))
        self.assertIsNone(n.chave_padrao(_Linha("PIX ENVIADO")))

    # -- prefix / counterparty / numbers -------------------------------------

    def test_remover_prefixo(self):
        self.assertEqual(n.remover_prefixo("PIX ENVIADO POSTO X"), ("PIX ENVIADO", "POSTO X"))
        self.assertEqual(n.remover_prefixo("TED RECEBIDA DE FULANO"), ("TED RECEBIDA", "FULANO"))
        self.assertEqual(n.remover_prefixo("POSTO X"), (None, "POSTO X"))
        self.assertEqual(n.remover_prefixo("DOCES DA MARIA"), (None, "DOCES DA MARIA"))
        self.assertEqual(n.remover_prefixo("SISPAG FORNECEDORES TED ACME"), ("SISPAG TED", "ACME"))

    def test_tokens_nome_parceiro(self):
        self.assertEqual(n.tokens_nome("ORTHOPHYSIO SERVICOS MEDICOS E FISIOTERAPIA LTDA"), ("ORTHOPHYSIO",))
        self.assertEqual(n.tokens_nome("Clínica Saúde Ltda"), ())
        self.assertEqual(n.tokens_nome("Posto São José Ltda"), ("POSTO", "SAO", "JOSE"))

    def test_numeros_documento(self):
        self.assertEqual(n.numeros_documento("PAGTO NF 001234 ACME"), (("nf", "1234"),))
        self.assertEqual(n.numeros_documento("NF-e nº 77"), (("nf", "77"),))
        self.assertEqual(n.numeros_documento("NFS-e 5501 e NF 12"), (("nf", "5501"), ("nf", "12")))
        self.assertEqual(n.numeros_documento("NOTA FISCAL 998"), (("nf", "998"),))
        linha = "34191.79001 01043.510047 91020.150008 1 96610000010000"
        self.assertEqual(n.numeros_documento("PAG BOLETO " + linha),
                         (("boleto", "34191790010104351004791020150008196610000010000"),))
        self.assertEqual(n.numeros_documento("PIX ENVIADO POSTO"), ())


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestTipos(BaseCase):

    def _linha(self, **kw):
        vals = dict(id=1, company_id=1, journal_id=10, data=datetime.date(2026, 9, 5),
                    valor=-118125, texto="PIX ENVIADO 11.222.333/0001-81 TRUXTON")
        vals.update(kw)
        return t.LinhaExtrato(**vals)

    def test_versao_motor(self):
        self.assertEqual(VERSAO_MOTOR, "2.0.2")
        self.assertEqual(t.Sugestao(linha_id=1, acao="nenhuma", faixa="nenhuma", exibicao="sem",
                                    camada="nada").versao_motor, VERSAO_MOTOR)

    def test_vocabulario_fixo(self):
        self.assertEqual(t.FAIXAS, ("nenhuma", "laranja", "azul", "verde"))
        self.assertEqual(t.EXIBICOES, ("sem", "atencao", "confira", "pronto"))
        self.assertEqual(t.ACOES, ("casar", "lancar", "transferir", "intercompany", "nenhuma"))
        self.assertEqual(len(t.EVIDENCIAS), 20)
        self.assertEqual(t.CAMADAS[:3], ("L0_prefiltro", "L1_transferencia", "L2_documento"))
        self.assertEqual(t.ordem_camada("L8_valor"), 8)
        self.assertNotIn("rascunho", t.TIPOS_CANDIDATO)
        self.assertTrue(t.faixa_ate("azul", "verde"))
        self.assertFalse(t.faixa_ate("verde", "azul"))
        self.assertTrue(t.exibicao_ate("atencao", "confira"))
        self.assertFalse(t.exibicao_ate("pronto", "confira"))

    def test_linha_derivados(self):
        linha = self._linha()
        self.assertEqual(linha.documentos, (CNPJ_A,))
        self.assertEqual(linha.chave_texto, "TRUXTON")
        self.assertEqual(linha.sentido, "saida")
        self.assertEqual(self._linha(valor=10).sentido, "entrada")
        self.assertNotIn("documentos", linha.to_dict())

    def test_imutavel_e_comparavel(self):
        linha = self._linha()
        with self.assertRaises(AttributeError):
            linha.valor = 1
        self.assertEqual(linha, self._linha())
        self.assertEqual(hash(linha), hash(self._linha()))
        self.assertFalse(hasattr(linha, "__dict__"))   # slots

    def test_centavos_inteiros_obrigatorios(self):
        with self.assertRaises(ValueError):
            self._linha(valor=1181.25)
        with self.assertRaises(ValueError):
            self._linha(valor=True)
        with self.assertRaises(ValueError):
            self._linha(valor=0)
        with self.assertRaises(ValueError):
            t.Candidato(aml_id=1, move_id=1, company_id=1, account_id=1, tipo="titulo",
                        residual=10.0, data=datetime.date(2026, 1, 1))

    def test_datas_sao_date(self):
        with self.assertRaises(ValueError):
            self._linha(data=datetime.datetime(2026, 9, 5, 10, 0))
        with self.assertRaises(ValueError):
            self._linha(data="2026-09-05")

    def test_dominios_validados(self):
        with self.assertRaises(ValueError):
            t.Candidato(aml_id=1, move_id=1, company_id=1, account_id=1, tipo="rascunho",
                        residual=10, data=datetime.date(2026, 1, 1))
        with self.assertRaises(ValueError):
            t.Evidencia(codigo="inventado", forca="forte")
        with self.assertRaises(ValueError):
            t.Sugestao(linha_id=1, acao="classificar", faixa="verde", exibicao="pronto", camada="L3_regra")
        with self.assertRaises(ValueError):
            t.ConfigEmpresa(company_id=1, hoje=datetime.date(2026, 1, 1), contas_diferenca={"multa": 5})

    def test_sugestao_alternativas_limitadas(self):
        alt = t.Sugestao(linha_id=1, acao="casar", faixa="laranja", exibicao="atencao", camada="L8_valor")
        with self.assertRaises(ValueError):
            t.Sugestao(linha_id=1, acao="casar", faixa="laranja", exibicao="atencao",
                       camada="L8_valor", alternativas=[alt] * 5)
        aninhada = t.Sugestao(linha_id=1, acao="casar", faixa="laranja", exibicao="atencao",
                              camada="L8_valor", alternativas=[alt])
        with self.assertRaises(ValueError):
            t.Sugestao(linha_id=1, acao="casar", faixa="laranja", exibicao="atencao",
                       camada="L8_valor", alternativas=[aninhada])

    def test_candidato_vat_raiz_filial(self):
        c = t.Candidato(aml_id=5, move_id=3, company_id=1, account_id=7, tipo="titulo",
                        residual=-118125, data=datetime.date(2026, 9, 1),
                        partner_vat="12.345.678/0002-76")
        self.assertEqual(c.partner_vat, CNPJ_C_FILIAL)
        self.assertEqual(c.partner_raiz, "12345678")
        self.assertEqual(c.partner_filial, "0002")

    def test_par_empresa_raiz(self):
        par = t.ParEmpresa(company_id=1, company_par_id=2, account_id=9, documento="12.345.678/0002-76")
        self.assertEqual(par.documento, CNPJ_C_FILIAL)
        self.assertEqual(par.raiz, "12345678")

    def _ida_e_volta(self, obj):
        texto = json.dumps(obj.to_dict(), sort_keys=True)
        volta = type(obj).from_dict(json.loads(texto))
        self.assertEqual(volta, obj)
        self.assertEqual(json.dumps(volta.to_dict(), sort_keys=True), texto)

    def test_json_ida_e_volta_todos_os_tipos(self):
        hoje = datetime.date(2026, 10, 1)
        rateio = t.Rateio(account_id=77, valor=-118125, partner_id=9, analytic={"12": 100.0}, rotulo="X")
        alvo = t.Alvo(aml_ids=(101, 102), valores={102: 98000}, rateio=(rateio,), partner_id=9)
        evid = t.Evidencia(codigo="cnpj_igual", forca="forte", texto="CNPJ = fornecedor", dado={"doc": CNPJ_A})
        dif = t.Diferenca(valor=-13, modo="baixar", natureza="tarifa", account_id=501, material=False)
        alt = t.Sugestao(linha_id=1, acao="casar", faixa="azul", exibicao="confira", camada="L8_valor")
        objetos = [
            self._linha(texto_bruto="memo", partner_id=3, fitid="F1", adiada_ate=hoje,
                        possivel_duplicata=True, duplicata_de=hoje, linha_par_id=8),
            t.Candidato(aml_id=5, move_id=3, company_id=1, account_id=7, tipo="titulo", residual=-118125,
                        data=hoje, vencimento=hoje, partner_id=9, partner_vat=CNPJ_A, nome_move="BILL/1"),
            evid, rateio, alvo, dif,
            t.Sugestao(linha_id=1, acao="casar", faixa="verde", exibicao="pronto", camada="L2_documento",
                       alvo=alvo, valor=-118125, diferenca=dif, motivos=("a", "b"), evidencias=(evid,),
                       alternativas=(alt,), bloqueios=("acima",), origem="regra", regra_id=4,
                       impressao="ab12"),
            t.ConfigEmpresa(company_id=1, hoje=hoje, contas_diferenca={"tarifa": 9, "juros_pagos": 10},
                            documentos_empresa=(CNPJ_CAIXA,), categorias_saida=(1, 2)),
            t.RegraCompilada(id=4, company_id=1, nome="Tarifa", journal_ids=(10,), match_label="contains",
                             match_label_param="TARIFA", match_amount="between", match_amount_min=100,
                             match_amount_max=5000, linhas=(t.RegraLinha(account_id=55),)),
            t.PadraoInfo(id=1, company_id=1, sentido="saida", tipo="classificacao", tipo_chave="texto",
                         chave="POSTO SAO JOSE", destino_account_id=60, n_pos=6, predominancia=1.0,
                         ultimo_negativo_em=hoje, mediana_valor=20000),
            t.ParEmpresa(company_id=1, company_par_id=2, account_id=9, partner_id=4, documento=CNPJ_C),
        ]
        for obj in objetos:
            with self.subTest(tipo=type(obj).__name__):
                self._ida_e_volta(obj)

    def test_from_dict_recusa_chave_desconhecida_e_faltante(self):
        dados = self._linha().to_dict()
        with self.assertRaises(ValueError):
            t.LinhaExtrato.from_dict(dict(dados, documentos=["x"]))   # derivado não entra
        dados.pop("data")
        with self.assertRaises(ValueError):
            t.LinhaExtrato.from_dict(dados)

    def test_caso_corpus(self):
        caso = {
            "id": "pix_cnpj_titulo_unico",
            "descricao": "PIX com CNPJ e um título do mesmo valor",
            "config": {"company_id": 1, "hoje": "2026-10-01"},
            "linhas": [{"id": 1, "company_id": 1, "journal_id": 10, "data": "2026-09-05",
                        "valor": -118125, "texto": "PIX ENVIADO 11.222.333/0001-81 TRUXTON"}],
            "candidatos": [{"aml_id": 5, "move_id": 3, "company_id": 1, "account_id": 7, "tipo": "titulo",
                            "residual": -118125, "data": "2026-09-01", "partner_vat": CNPJ_A}],
            "esperado": {"1": {"acao": "casar", "faixa_maxima": "verde", "exibicao_maxima": "pronto",
                               "alvo": {"aml_ids": [5]}}},
            "tags": ["l2"],
        }
        obj = t.CasoCorpus.from_dict(caso)
        self._ida_e_volta(obj)
        esperado = obj.esperado_de(1)
        boa = t.Sugestao(linha_id=1, acao="casar", faixa="verde", exibicao="pronto", camada="L2_documento",
                         alvo=t.Alvo(aml_ids=(5,)))
        self.assertEqual(esperado.confere(boa), (True, ""))
        errada = t.Sugestao(linha_id=1, acao="casar", faixa="verde", exibicao="pronto",
                            camada="L8_valor", alvo=t.Alvo(aml_ids=(6,)))
        self.assertFalse(esperado.confere(errada)[0])
        teto = t.Esperado(acao="casar", faixa_maxima="azul", exibicao_maxima="confira")
        self.assertFalse(teto.confere(boa)[0])
        for ruim in (dict(caso, extra=1),
                     dict(caso, esperado={"9": caso["esperado"]["1"]}),
                     dict(caso, linhas=caso["linhas"] * 2),
                     dict(caso, config={"company_id": 1})):
            with self.subTest(ruim=sorted(ruim)):
                with self.assertRaises(ValueError):
                    t.CasoCorpus.from_dict(ruim)
