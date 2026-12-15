# -*- coding: utf-8 -*-
"""Schema and coverage validator of the golden corpus (T0.1), no database.

Loads every ``tests/corpus/**/*.json`` through ``CasoCorpus.from_dict`` (the
contract in ``motor/tipos.py``) and checks the label consistency rules of the
board decision §3.4 that do not depend on the engine.  The engine runner
(precision/recall per ``VERSAO_MOTOR``) is a separate test (T1/T5).

Tag vocabulary used for coverage (see ``tests/corpus/README.md``):

* layer codes (``tipos.CAMADAS``): layer(s) the case exercises;
* ``tvN_<condição>_pos|neg``: truth-table row N of §3.4; ``_neg`` cases may not
  have any green label, ``_pos`` cases have at least one;
* ``pol_<regra>_pos|neg|isento``: display policy (Pronto); ``_neg`` cases have
  no ``pronto`` label, ``_pos``/``_isento`` have at least one;
* ``nunca_verde``: no line of the case may be labelled green;
* ``eng_*``, ``d1``..``d9``: mandatory scenarios (ENG §7.2, red list).
"""
import json
import os

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import tipos as t

PASTA_CORPUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")
PASTA_SINTETICOS = os.path.join(PASTA_CORPUS, "sinteticos")
MIN_SINTETICOS = 120

TABELA_VERDADE = (
    "tv1_camada_pos", "tv1_camada_neg",
    "tv2_valor_pos", "tv2_valor_neg",
    "tv3_unica_pos", "tv3_unica_neg", "tv3_disputa_pos", "tv3_disputa_neg",
    "tv4_vencimento_pos", "tv4_vencimento_neg",
    "tv5_pos", "tv5_moeda_neg", "tv5_periodo_neg",
    "tv6_contra_pos",
    "tv6_raiz_filial_pos", "tv6_raiz_filial_neg",
    "tv6_parceiro_linha_pos", "tv6_parceiro_linha_neg",
    "tv6_mediana_pos", "tv6_mediana_neg",
)
POLITICA = ("pol_teto_pos", "pol_teto_neg", "pol_disjuntor_neg", "pol_intercompany_neg",
            "pol_exigir_parceiro_isento")
CENARIOS_ENG = (
    "eng_pix_cnpj", "eng_dois_titulos_fornecedores_diferentes", "eng_mesmo_fornecedor_notas_iguais",
    "eng_parcial", "eng_tarifa_013", "eng_juros", "eng_1n", "eng_n1",
    "eng_transferencia_duas_pontas", "eng_transferencia_uma_ponta", "eng_intercompany",
    "eng_pix_generico", "eng_titulo_outra_empresa", "eng_rascunho", "eng_fitid_duplicado",
    "eng_raiz_filial",
)
DEFEITOS = ("d1", "d2", "d6", "d9")
OUTROS = ("nunca_verde", "ambiguo", "reserva", "disputado", "guarda", "aguardando_par",
          "documento_faltando", "categorias_habituais", "pix_so_nome", "padrao_parceiro",
          "raiz_grupo", "l0_duplicata", "l0_moeda", "l0_periodo", "l0_conciliada", "l0_adiada")

#: §3.4: band -> displays it may produce.
EXIBICOES_DA_FAIXA = {
    t.FAIXA_VERDE: {t.EXIBICAO_PRONTO, t.EXIBICAO_CONFIRA},
    t.FAIXA_AZUL: {t.EXIBICAO_CONFIRA},
    t.FAIXA_LARANJA: {t.EXIBICAO_ATENCAO},
    t.FAIXA_NENHUMA: {t.EXIBICAO_SEM},
}


def arquivos_corpus(pasta=PASTA_CORPUS):
    for raiz, _dirs, nomes in sorted(os.walk(pasta)):
        for nome in sorted(nomes):
            # baseline_<VERSAO_MOTOR>.json is the engine's frozen output (T5), not a case.
            if nome.endswith(".json") and not nome.startswith("baseline_"):
                yield os.path.join(raiz, nome)


def carregar(caminho):
    """``[(dict, CasoCorpus)]`` of one file (one case or a list of cases)."""
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    if isinstance(dados, dict):
        dados = [dados]
    return [(d, t.CasoCorpus.from_dict(d)) for d in dados]


def carregar_todos(pasta=PASTA_CORPUS):
    casos = []
    for caminho in arquivos_corpus(pasta):
        for bruto, caso in carregar(caminho):
            casos.append((os.path.relpath(caminho, PASTA_CORPUS), bruto, caso))
    return casos


@tagged('post_install', '-at_install', 'gzc', 'gzc_corpus')
class TestCorpusEsquema(BaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.casos = carregar_todos()
        cls.sinteticos = [c for c in cls.casos if c[0].startswith("sinteticos" + os.sep)]

    def _tags(self):
        return {tag for _a, _b, caso in self.casos for tag in caso.tags}

    # -- loading and identity ------------------------------------------------
    def test_carrega_e_conta(self):
        self.assertTrue(os.path.isdir(PASTA_SINTETICOS), "corpus folder missing")
        self.assertGreaterEqual(len(self.sinteticos), MIN_SINTETICOS,
                                "golden corpus needs at least %d synthetic cases" % MIN_SINTETICOS)

    def test_ids_unicos(self):
        vistos = {}
        for arquivo, _b, caso in self.casos:
            self.assertNotIn(caso.id, vistos, "duplicated case id %s (%s and %s)" % (
                caso.id, vistos.get(caso.id), arquivo))
            vistos[caso.id] = arquivo

    def test_ida_e_volta(self):
        for _a, _b, caso in self.casos:
            with self.subTest(caso=caso.id):
                self.assertEqual(t.CasoCorpus.from_dict(json.loads(json.dumps(caso.to_dict()))), caso)

    def test_documentado(self):
        camadas = set(t.CAMADAS)
        for _a, _b, caso in self.casos:
            with self.subTest(caso=caso.id):
                self.assertTrue(caso.descricao.strip(), "every case explains its label")
        for _a, _b, caso in self.sinteticos:
            with self.subTest(caso=caso.id):
                self.assertTrue(camadas & set(caso.tags), "every synthetic case names the layer(s) it exercises")

    # -- references ------------------------------------------------------------
    def test_esperado_cobre_todas_as_linhas(self):
        for _a, bruto, caso in self.sinteticos:
            with self.subTest(caso=caso.id):
                self.assertEqual({str(linha.id) for linha in caso.linhas}, set(bruto["esperado"]))

    def test_referencias_do_gabarito_existem(self):
        for _a, _b, caso in self.casos:
            linhas = {linha.id: linha for linha in caso.linhas}
            contraparte = {linha.id: linha for linha in caso.linhas_contraparte}
            candidatos = {c.aml_id: c for c in caso.candidatos}
            pares_ativos = {(p.company_id, p.company_par_id) for p in caso.pares if p.ativo}
            for linha_id, esp in caso.esperado:
                with self.subTest(caso=caso.id, linha=linha_id):
                    linha = linhas[linha_id]
                    alvo = esp.alvo
                    if alvo is None:
                        continue
                    for aml_id in alvo.aml_ids or ():
                        self.assertIn(aml_id, candidatos, "aml %s not among candidates" % aml_id)
                        cand = candidatos[aml_id]
                        self.assertEqual(cand.company_id, linha.company_id,
                                         "target from another company (D-6)")
                        self.assertEqual(cand.residual > 0, linha.valor > 0,
                                         "target with incompatible sign (§3.2)")
                    if alvo.linha_par_id is not None:
                        self.assertIn(alvo.linha_par_id, set(contraparte) | (set(linhas) - {linha_id}))
                    for irma in alvo.linhas_irmas or ():
                        self.assertIn(irma, linhas)
                        self.assertNotEqual(irma, linha_id)
                    if alvo.company_destino_id is not None:
                        self.assertNotEqual(alvo.company_destino_id, linha.company_id)
                        self.assertIn((linha.company_id, alvo.company_destino_id), pares_ativos,
                                      "intercompany target without an active pair")
                    if alvo.journal_destino_id is not None:
                        self.assertNotEqual(alvo.journal_destino_id, linha.journal_id)
                    if alvo.account_id is not None:
                        self.assertEqual(esp.acao, t.ACAO_LANCAR)

    def test_config_da_empresa_da_linha(self):
        for _a, _b, caso in self.casos:
            with self.subTest(caso=caso.id):
                self.assertEqual({linha.company_id for linha in caso.linhas}, {caso.config.company_id})

    # -- label consistency (§3.4) ------------------------------------------------
    def test_faixa_e_exibicao_coerentes(self):
        for _a, _b, caso in self.casos:
            for linha_id, esp in caso.esperado:
                with self.subTest(caso=caso.id, linha=linha_id):
                    self.assertIn(esp.exibicao_maxima, EXIBICOES_DA_FAIXA[esp.faixa_maxima])
                    if esp.acao == t.ACAO_NENHUMA:
                        self.assertIn(esp.faixa_maxima, (t.FAIXA_NENHUMA, t.FAIXA_LARANJA))
                        self.assertFalse(esp.alvo and esp.alvo.aml_ids, "no action cannot have a target")
                    if esp.faixa_maxima == t.FAIXA_NENHUMA:
                        self.assertEqual(esp.acao, t.ACAO_NENHUMA)
                    if esp.faixa_maxima == t.FAIXA_VERDE:
                        self.assertIsNotNone(esp.alvo, "a green label must name its target")
                    if esp.acao == t.ACAO_INTERCOMPANY:
                        self.assertNotEqual(esp.exibicao_maxima, t.EXIBICAO_PRONTO,
                                            "intercompany is never Pronto (§3.4)")
                    linha = caso.linhas[[x.id for x in caso.linhas].index(linha_id)]
                    if linha.moeda_estrangeira or linha.periodo_bloqueado or linha.conciliada:
                        self.assertEqual(esp.acao, t.ACAO_NENHUMA)
                    if linha.possivel_duplicata:
                        self.assertEqual(esp.faixa_maxima, t.FAIXA_LARANJA)

    def test_regras_de_tag(self):
        for _a, _b, caso in self.casos:
            faixas = [e.faixa_maxima for _k, e in caso.esperado]
            exibicoes = [e.exibicao_maxima for _k, e in caso.esperado]
            tags = set(caso.tags)
            with self.subTest(caso=caso.id):
                if "nunca_verde" in tags or any(x.startswith("tv") and x.endswith("_neg") for x in tags):
                    self.assertNotIn(t.FAIXA_VERDE, faixas, "case tagged never-green has a green label")
                if any(x.startswith("tv") and x.endswith("_pos") for x in tags):
                    self.assertIn(t.FAIXA_VERDE, faixas, "positive truth-table case without a green label")
                if any(x.startswith("pol_") and x.endswith("_neg") for x in tags):
                    self.assertNotIn(t.EXIBICAO_PRONTO, exibicoes)
                if any(x.startswith("pol_") and x.endswith(("_pos", "_isento")) for x in tags):
                    self.assertIn(t.EXIBICAO_PRONTO, exibicoes)

    # -- coverage -----------------------------------------------------------------
    def test_cobertura_camadas(self):
        faltando = set(t.CAMADAS) - self._tags()
        self.assertFalse(faltando, "layers without a corpus case: %s" % sorted(faltando))

    def test_cobertura_tabela_verdade_e_politica(self):
        faltando = set(TABELA_VERDADE + POLITICA) - self._tags()
        self.assertFalse(faltando, "truth-table/policy rows without a case: %s" % sorted(faltando))

    def test_cobertura_cenarios_obrigatorios(self):
        faltando = set(CENARIOS_ENG + DEFEITOS + OUTROS) - self._tags()
        self.assertFalse(faltando, "mandatory scenarios without a case: %s" % sorted(faltando))

    def test_cobertura_acoes_e_faixas(self):
        acoes = {e.acao for _a, _b, c in self.casos for _k, e in c.esperado}
        faixas = {e.faixa_maxima for _a, _b, c in self.casos for _k, e in c.esperado}
        exibicoes = {e.exibicao_maxima for _a, _b, c in self.casos for _k, e in c.esperado}
        self.assertEqual(acoes, set(t.ACOES))
        self.assertEqual(faixas, set(t.FAIXAS))
        self.assertEqual(exibicoes, set(t.EXIBICOES))

    # -- the validator itself ------------------------------------------------------
    def test_validador_recusa_caso_invalido(self):
        """Guards the guard: broken cases must not load."""
        _a, bruto, _c = self.sinteticos[0]
        quebrados = []
        caso = json.loads(json.dumps(bruto))
        caso["campo_desconhecido"] = 1
        quebrados.append(caso)
        caso = json.loads(json.dumps(bruto))
        caso["esperado"]["999999"] = caso["esperado"][next(iter(caso["esperado"]))]
        quebrados.append(caso)
        caso = json.loads(json.dumps(bruto))
        caso["esperado"][next(iter(caso["esperado"]))]["faixa_maxima"] = "amarela"
        quebrados.append(caso)
        caso = json.loads(json.dumps(bruto))
        caso["linhas"][0]["valor"] = 10.5
        quebrados.append(caso)
        for quebrado in quebrados:
            with self.subTest(quebrado=sorted(quebrado)):
                with self.assertRaises(ValueError):
                    t.CasoCorpus.from_dict(quebrado)
