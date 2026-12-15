# -*- coding: utf-8 -*-
"""Golden-corpus runner of the engine (decision §5 T5, ENG §7.2).

For every case of ``tests/corpus/**/*.json``: ``motor.sugerir(...)`` and
``Esperado.confere`` per line, reported per case.  Fails on:

* any line whose suggestion does not satisfy its label (action, target, and
  band/display not above the ceilings);
* any **false green** (green where the label's ceiling is not green, or a
  green with the wrong action/target) — the target is zero;
* any green in a case tagged ``nunca_verde`` / ``tv*_neg``;
* non-determinism (same input twice, or permuted input order);
* a change against the frozen baseline of the current ``VERSAO_MOTOR``
  (``tests/corpus/baseline_<versao>.json``): an engine change that alters a
  suggestion must bump ``VERSAO_MOTOR`` and freeze a new baseline.

Regenerating the baseline (outside the server, no database)::

    /opt/odoo19/venv/bin/python -c "
    import sys; sys.path.insert(0, '/opt/odoo19/src')
    import odoo.addons; odoo.addons.__path__.append('/home/claude/suite')
    from odoo.addons.gz_conciliacao.tests import test_corpus
    print(test_corpus.salvar_baseline())"

(Importing the tests package pulls the other test modules; run it from an
environment where ``odoo`` is importable.)
"""
import json
import logging
import os
import random
import time
from collections import Counter

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao import motor
from odoo.addons.gz_conciliacao.motor import tipos as t

_logger = logging.getLogger(__name__)

PASTA_CORPUS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus")


def caminho_baseline(versao=None):
    return os.path.join(PASTA_CORPUS, "baseline_%s.json" % (versao or motor.VERSAO_MOTOR))


def carregar_casos(pasta=PASTA_CORPUS):
    """``[(arquivo_relativo, CasoCorpus)]`` sorted by file and case order."""
    casos = []
    for raiz, _dirs, nomes in sorted(os.walk(pasta)):
        for nome in sorted(nomes):
            if not nome.endswith(".json") or nome.startswith("baseline_"):
                continue
            caminho = os.path.join(raiz, nome)
            with open(caminho, encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            for bruto in dados if isinstance(dados, list) else [dados]:
                casos.append((os.path.relpath(caminho, pasta), t.CasoCorpus.from_dict(bruto)))
    return casos


def rodar(caso, embaralhar=None):
    """Run the engine on one case (optionally shuffling every input list)."""
    def ordem(seq):
        seq = list(seq)
        if embaralhar is not None:
            embaralhar.shuffle(seq)
        return seq
    return motor.sugerir(ordem(caso.linhas), ordem(caso.candidatos), ordem(caso.regras), ordem(caso.padroes),
                         ordem(caso.pares), caso.config, linhas_contraparte=ordem(caso.linhas_contraparte))


def retrato(sugestao):
    """What the baseline freezes for one line (stable, JSON-friendly)."""
    alvo = sugestao.alvo
    return {
        "acao": sugestao.acao,
        "faixa": sugestao.faixa,
        "exibicao": sugestao.exibicao,
        "camada": sugestao.camada,
        "aml_ids": sorted(alvo.aml_ids) if alvo else [],
        "linhas_irmas": sorted(alvo.linhas_irmas) if alvo else [],
        "contas": [r.account_id for r in alvo.rateio] if alvo else [],
        "journal_destino_id": alvo.journal_destino_id if alvo else None,
        "company_destino_id": alvo.company_destino_id if alvo else None,
        "linha_par_id": alvo.linha_par_id if alvo else None,
        "diferenca": sugestao.diferenca.modo if sugestao.diferenca else None,
        "alternativas": len(sugestao.alternativas),
    }


def executar_corpus(casos=None):
    """Run the whole corpus: ``(linhas, metricas)``.

    ``linhas``: one dict per labelled line with the verdict.
    """
    casos = carregar_casos() if casos is None else casos
    linhas = []
    tempo = 0.0
    for arquivo, caso in casos:
        inicio = time.perf_counter()
        sugestoes = {s.linha_id: s for s in rodar(caso)}
        tempo += time.perf_counter() - inicio
        nunca_verde = "nunca_verde" in caso.tags or any(
            x.startswith("tv") and x.endswith("_neg") for x in caso.tags)
        for linha_id, esperado in caso.esperado:
            s = sugestoes[linha_id]
            ok, motivo = esperado.confere(s)
            verde_falso = s.faixa == t.FAIXA_VERDE and (
                esperado.faixa_maxima != t.FAIXA_VERDE or not ok)
            linhas.append({
                "arquivo": arquivo, "caso": caso.id, "linha": linha_id, "ok": ok, "motivo": motivo,
                "verde_falso": verde_falso, "nunca_verde_violado": nunca_verde and s.faixa == t.FAIXA_VERDE,
                "sugestao": s, "esperado": esperado,
            })
    total = len(linhas)
    verdes = [x for x in linhas if x["sugestao"].faixa == t.FAIXA_VERDE]
    verdes_ok = [x for x in verdes if not x["verde_falso"]]
    rotulo_verde = [x for x in linhas if x["esperado"].faixa_maxima == t.FAIXA_VERDE]
    metricas = {
        "versao_motor": motor.VERSAO_MOTOR,
        "casos": len(casos),
        "linhas": total,
        "conferem": sum(1 for x in linhas if x["ok"]),
        "verdes": len(verdes),
        "verdes_falsos": sum(1 for x in linhas if x["verde_falso"]),
        "precisao_verde": round(len(verdes_ok) / len(verdes), 4) if verdes else None,
        "recall_verde": round(len(verdes_ok) / len(rotulo_verde), 4) if rotulo_verde else None,
        "por_exibicao": dict(sorted(Counter(x["sugestao"].exibicao for x in linhas).items())),
        "por_camada": dict(sorted(Counter(x["sugestao"].camada for x in linhas).items())),
        "ms_por_linha": round(1000.0 * tempo / total, 3) if total else 0.0,
    }
    return linhas, metricas


def baseline_atual(linhas):
    casos = {}
    for x in linhas:
        casos.setdefault(x["caso"], {})[str(x["linha"])] = retrato(x["sugestao"])
    return casos


def salvar_baseline(caminho=None):
    """Freeze the current results as the baseline of ``VERSAO_MOTOR``; returns the path."""
    linhas, metricas = executar_corpus()
    metricas = {k: v for k, v in metricas.items() if k != "ms_por_linha"}
    caminho = caminho or caminho_baseline()
    with open(caminho, "w", encoding="utf-8") as arquivo:
        json.dump({"versao_motor": motor.VERSAO_MOTOR, "resumo": metricas,
                   "casos": baseline_atual(linhas)}, arquivo, ensure_ascii=False, indent=1, sort_keys=True)
        arquivo.write("\n")
    return caminho


@tagged('post_install', '-at_install', 'gzc', 'gzc_corpus', 'gzc_motor')
class TestCorpus(BaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.casos = carregar_casos()
        cls.linhas, cls.metricas = executar_corpus(cls.casos)
        _logger.info("Corpus %(versao_motor)s: %(casos)d cases, %(linhas)d lines, %(conferem)d match, "
                     "%(verdes)d green, %(verdes_falsos)d false green, display %(por_exibicao)s, "
                     "%(ms_por_linha).3f ms/line", cls.metricas)

    def test_gabarito_por_caso(self):
        falhas = []
        for x in self.linhas:
            with self.subTest(caso=x["caso"], linha=x["linha"]):
                if not x["ok"]:
                    s = x["sugestao"]
                    falhas.append("%s/%s [%s]: %s (got %s %s %s %s)" % (
                        x["caso"], x["linha"], x["arquivo"], x["motivo"], s.acao, s.faixa, s.exibicao, s.camada))
                self.assertTrue(x["ok"], "%s line %s: %s" % (x["caso"], x["linha"], x["motivo"]))
        if falhas:
            _logger.warning("Corpus mismatches:\n%s", "\n".join(falhas))

    def test_zero_verde_falso(self):
        falsos = ["%s/%s" % (x["caso"], x["linha"]) for x in self.linhas if x["verde_falso"]]
        self.assertEqual(falsos, [], "false greens in the golden corpus")
        self.assertGreater(self.metricas["verdes"], 0, "a corpus without greens proves nothing")

    def test_nunca_verde(self):
        violados = ["%s/%s" % (x["caso"], x["linha"]) for x in self.linhas if x["nunca_verde_violado"]]
        self.assertEqual(violados, [])

    def test_determinismo_e_permutacao(self):
        for _arquivo, caso in self.casos:
            with self.subTest(caso=caso.id):
                base = [s.to_dict() for s in rodar(caso)]
                self.assertEqual([s.to_dict() for s in rodar(caso)], base)
                for semente in (1, 7):
                    self.assertEqual([s.to_dict() for s in rodar(caso, random.Random(semente))], base)

    def test_motivos_e_alternativas_limitados(self):
        for x in self.linhas:
            s = x["sugestao"]
            with self.subTest(caso=x["caso"], linha=x["linha"]):
                self.assertLessEqual(len(s.motivos), t.MAX_MOTIVOS)
                self.assertLessEqual(len(s.alternativas), t.MAX_ALTERNATIVAS)
                if s.faixa == t.FAIXA_LARANJA and s.acao != t.ACAO_NENHUMA:
                    self.assertIsNone(s.alvo, "Atenção never pre-selects")
                if s.exibicao != t.EXIBICAO_SEM:
                    self.assertTrue(s.motivos or s.bloqueios, "every shown suggestion explains itself")

    def test_baseline_da_versao(self):
        caminho = caminho_baseline()
        self.assertTrue(os.path.exists(caminho),
                        "No baseline for VERSAO_MOTOR %s: freeze one with salvar_baseline()" % motor.VERSAO_MOTOR)
        with open(caminho, encoding="utf-8") as arquivo:
            congelado = json.load(arquivo)
        self.assertEqual(congelado["versao_motor"], motor.VERSAO_MOTOR)
        atual = baseline_atual(self.linhas)
        mudou = []
        for caso_id, linhas in sorted(congelado["casos"].items()):
            for linha_id, antes in sorted(linhas.items()):
                agora = atual.get(caso_id, {}).get(linha_id)
                if agora is None:
                    mudou.append("%s/%s: case removed from the corpus" % (caso_id, linha_id))
                elif agora != antes:
                    diff = {k: (antes.get(k), agora.get(k)) for k in sorted(set(antes) | set(agora))
                            if antes.get(k) != agora.get(k)}
                    mudou.append("%s/%s: %s" % (caso_id, linha_id, diff))
        novos = sorted(set(atual) - set(congelado["casos"]))
        if novos:
            _logger.info("Corpus cases not in the %s baseline yet: %s", motor.VERSAO_MOTOR, ", ".join(novos))
        self.assertEqual(mudou, [], "Engine output changed for VERSAO_MOTOR %s: bump VERSAO_MOTOR and "
                                    "freeze a new baseline (salvar_baseline)." % motor.VERSAO_MOTOR)
