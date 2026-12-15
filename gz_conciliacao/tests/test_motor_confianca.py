# -*- coding: utf-8 -*-
"""Truth table of the band and the display (decision §3.4): one test per row.

Each green requirement is tested twice: on the pure table
(:mod:`motor.confianca`) and end to end through ``motor.sugerir`` with the
smallest scenario that breaks only that requirement.
"""
import datetime

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import confianca as conf
from odoo.addons.gz_conciliacao.motor import tipos as t

from .test_motor_camadas import (CNPJ_DENTALMIX, D, DENTALMIX, cand, cfg, linha, padrao_parceiro,
                                 uma)

VERDE = conf.Criterios(camada_verde=True)
TXT = "PIX ENVIADO %s" % CNPJ_DENTALMIX


def _troca(**kw):
    dados = {f: getattr(VERDE, f) for f in VERDE.__dataclass_fields__}
    dados.update(kw)
    return conf.Criterios(**dados)


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorConfianca(BaseCase):

    def test_todos_os_criterios_verde(self):
        self.assertEqual(conf.faixa_motor(VERDE), t.FAIXA_VERDE)
        self.assertEqual(conf.criterios_verde(VERDE), [])
        s = uma([linha(texto=TXT)], [cand(1, -150000, parceiro=DENTALMIX)])
        self.assertEqual(s.faixa, t.FAIXA_VERDE)

    # -- row 1: layer ---------------------------------------------------------
    def test_linha1_camada(self):
        self.assertEqual(conf.faixa_motor(_troca(camada_verde=False)), t.FAIXA_AZUL)
        # L8 (only the amount) can never be green
        s = uma([linha()], [cand(1, -150000, parceiro=DENTALMIX)])
        self.assertEqual((s.camada, s.faixa), (t.CAMADA_L8, t.FAIXA_AZUL))

    # -- row 2: exact amount, no difference -------------------------------------
    def test_linha2_valor(self):
        self.assertEqual(conf.faixa_motor(_troca(valor_exato=False)), t.FAIXA_AZUL)
        s = uma([linha(valor=-149990, texto=TXT)], [cand(1, -150000, parceiro=DENTALMIX)])
        self.assertEqual((s.camada, s.faixa), (t.CAMADA_L6, t.FAIXA_AZUL))

    def test_linha2_tolerancia_v7a(self):
        com = cfg(tol_valor=5)
        s = uma([linha(valor=-150003, texto=TXT)], [cand(1, -150000, parceiro=DENTALMIX)], config=com)
        self.assertEqual(s.faixa, t.FAIXA_VERDE)
        self.assertEqual((s.diferenca.natureza, s.diferenca.modo, s.diferenca.account_id),
                         ("arredondamento", "baixar", 5199))
        contas = {k: v for k, v in com.contas_diferenca if k != "arredondamento"}
        s = uma([linha(valor=-150003, texto=TXT)], [cand(1, -150000, parceiro=DENTALMIX)],
                config=cfg(tol_valor=5, contas_diferenca=contas))
        self.assertEqual(s.faixa, t.FAIXA_AZUL)

    # -- row 3: unique and not disputed -------------------------------------------
    def test_linha3_unica(self):
        self.assertEqual(conf.faixa_motor(_troca(unica=False)), t.FAIXA_AZUL)
        self.assertEqual(conf.faixa_motor(_troca(ambiguo=True)), t.FAIXA_LARANJA)

    def test_linha3_disputa(self):
        self.assertEqual(conf.faixa_motor(_troca(nao_disputada=False)), t.FAIXA_LARANJA)
        self.assertEqual(conf.faixa_motor(_troca(disputado=True)), t.FAIXA_LARANJA)

    # -- row 4: due date -------------------------------------------------------------
    def test_linha4_vencimento(self):
        self.assertEqual(conf.faixa_motor(_troca(vencimento_ok=False)), t.FAIXA_AZUL)
        ok = uma([linha(texto=TXT)], [cand(1, -150000, D(2026, 9, 5), DENTALMIX)])
        fora = uma([linha(texto=TXT)], [cand(1, -150000, D(2026, 9, 4), DENTALMIX)])
        self.assertEqual((ok.faixa, fora.faixa), (t.FAIXA_VERDE, t.FAIXA_AZUL))
        self.assertTrue(any(e.codigo == "vencimento_distante" for e in fora.evidencias))

    # -- row 5: currency and period ------------------------------------------------------
    def test_linha5_moeda_e_periodo(self):
        self.assertEqual(conf.faixa_motor(_troca(moeda_ok=False)), t.FAIXA_LARANJA)
        self.assertEqual(conf.faixa_motor(_troca(periodo_ok=False)), t.FAIXA_LARANJA)
        for extra in (dict(moeda_estrangeira=True), dict(periodo_bloqueado=True)):
            with self.subTest(extra=extra):
                s = uma([linha(texto=TXT, **extra)], [cand(1, -150000, parceiro=DENTALMIX)])
                self.assertNotEqual(s.faixa, t.FAIXA_VERDE)
                self.assertEqual(s.acao, t.ACAO_NENHUMA)
                self.assertTrue(s.bloqueios)

    # -- row 6: evidence against -------------------------------------------------------------
    def test_linha6_contra(self):
        self.assertEqual(conf.faixa_motor(_troca(sem_contra=False)), t.FAIXA_AZUL)

    def test_linha6_raiz_filial(self):
        matriz = dict(partner_id=107, partner_nome="REDEFARMA DISTRIBUIDORA", partner_vat="79246813000116")
        p = padrao_parceiro("79246813000205", 107, tipo_chave="documento", n_pos=6)
        s = uma([linha(valor=-54000, texto="PIX ENVIADO 79.246.813/0002-05")],
                [cand(1, -54000, parceiro=matriz)], padroes=[p])
        self.assertEqual((s.camada, s.faixa), (t.CAMADA_L4, t.FAIXA_AZUL))
        self.assertTrue(any(e.codigo == "raiz_cnpj" and e.forca == t.FORCA_CONTRA for e in s.evidencias))

    def test_linha6_parceiro_da_linha(self):
        s = uma([linha(texto=TXT, partner_id=113)], [cand(1, -150000, parceiro=DENTALMIX)])
        self.assertEqual((s.camada, s.faixa), (t.CAMADA_L2, t.FAIXA_AZUL))

    def test_linha6_mediana(self):
        orto = dict(partner_id=102, partner_nome="ORTHOPHYSIO", partner_vat="24681357000140")
        base = dict(chave="ORTHOPHYSIO", partner_id=102, n_pos=6)
        acima = padrao_parceiro(mediana_valor=15000, **base)
        dentro = padrao_parceiro(mediana_valor=16000, **base)
        ln = linha(valor=-48000, texto="PIX ENVIADO ORTHOPHYSIO")
        self.assertEqual(uma([ln], [cand(1, -48000, parceiro=orto)], padroes=[acima]).faixa, t.FAIXA_AZUL)
        self.assertEqual(uma([ln], [cand(1, -48000, parceiro=orto)], padroes=[dentro]).faixa, t.FAIXA_VERDE)

    def test_tem_contra_so_codigos_da_tabela(self):
        ev = lambda c, f: t.Evidencia(codigo=c, forca=f)  # noqa: E731
        self.assertTrue(conf.tem_contra([ev("raiz_cnpj", "contra")]))
        self.assertTrue(conf.tem_contra([ev("parceiro_na_linha", "contra")]))
        self.assertTrue(conf.tem_contra([ev("historico_valor", "contra")]))
        self.assertFalse(conf.tem_contra([ev("parceiro_na_linha", "forte")]))
        self.assertFalse(conf.tem_contra([ev("vencimento_distante", "contra")]))  # row 4, not 6

    # -- orange and none -----------------------------------------------------------------
    def test_laranja(self):
        for gatilho in ("duplicata", "ambiguo", "disputado", "guarda", "bloqueio_l0"):
            with self.subTest(gatilho=gatilho):
                self.assertEqual(conf.faixa_motor(_troca(**{gatilho: True})), t.FAIXA_LARANJA)
        self.assertEqual(conf.faixa_motor(conf.Criterios(tem_proposta=False, documento_faltando=True)),
                         t.FAIXA_LARANJA)

    def test_nenhuma(self):
        self.assertEqual(conf.faixa_motor(conf.Criterios(tem_proposta=False)), t.FAIXA_NENHUMA)

    def test_documento_faltando(self):
        s = uma([linha(valor=-88000, texto="PIX ENVIADO 46.813.579/0001-02")],
                config=cfg(documentos_com_historico=("46813579000102",)))
        self.assertEqual((s.acao, s.faixa, s.exibicao), (t.ACAO_NENHUMA, t.FAIXA_LARANJA, t.EXIBICAO_ATENCAO))
        s = uma([linha(valor=-88000, texto="PIX ENVIADO 46.813.579/0001-02")])
        self.assertEqual(s.faixa, t.FAIXA_NENHUMA)

    # -- display ---------------------------------------------------------------------------
    def test_exibicao_pronto(self):
        self.assertEqual(conf.exibicao(t.FAIXA_VERDE, conf.Politica(valor=-500000)), (t.EXIBICAO_PRONTO, ()))

    def test_exibicao_verde_fora_da_politica(self):
        casos = {
            "teto": (conf.Politica(valor=-500001), conf.BLOQUEIO_TETO % "R$ 5.000,00"),
            "parceiro": (conf.Politica(parceiro_resolvido=False), conf.BLOQUEIO_PARCEIRO),
            "intercompany": (conf.Politica(intercompany=True), conf.BLOQUEIO_INTERCOMPANY),
            "disjuntor": (conf.Politica(disjuntor_ativo=True), conf.BLOQUEIO_DISJUNTOR),
        }
        for nome, (pol, texto) in casos.items():
            with self.subTest(regra=nome):
                self.assertEqual(conf.exibicao(t.FAIXA_VERDE, pol), (t.EXIBICAO_CONFIRA, (texto,)))

    def test_exibicao_isencao_de_parceiro(self):
        pol = conf.Politica(parceiro_resolvido=False, isento_parceiro=True)
        self.assertEqual(conf.exibicao(t.FAIXA_VERDE, pol)[0], t.EXIBICAO_PRONTO)
        pol = conf.Politica(parceiro_resolvido=False, exigir_parceiro=False)
        self.assertEqual(conf.exibicao(t.FAIXA_VERDE, pol)[0], t.EXIBICAO_PRONTO)

    def test_exibicao_das_outras_faixas(self):
        self.assertEqual(conf.exibicao(t.FAIXA_AZUL)[0], t.EXIBICAO_CONFIRA)
        self.assertEqual(conf.exibicao(t.FAIXA_LARANJA)[0], t.EXIBICAO_ATENCAO)
        self.assertEqual(conf.exibicao(t.FAIXA_NENHUMA)[0], t.EXIBICAO_SEM)

    def test_exibicao_ponta_a_ponta(self):
        c = [cand(1, -600000, parceiro=DENTALMIX)]
        s = uma([linha(valor=-600000, texto=TXT)], c)
        self.assertEqual((s.faixa, s.exibicao), (t.FAIXA_VERDE, t.EXIBICAO_CONFIRA))
        self.assertIn("R$ 5.000,00", s.bloqueios[0])
        s = uma([linha(valor=-600000, texto=TXT)], c, config=cfg(teto_pronto=1000000))
        self.assertEqual(s.exibicao, t.EXIBICAO_PRONTO)
        s = uma([linha(valor=-600000, texto=TXT)], c, config=cfg(teto_pronto=1000000, disjuntor_ativo=True))
        self.assertEqual(s.exibicao, t.EXIBICAO_CONFIRA)
        # an L8 match on an item without a partner is never Ready, even if it were green
        pag = cand(2, -1000, tipo="pagamento", account_id=1102, account_type="asset_current")
        s = uma([linha(valor=-1000)], [pag])
        self.assertNotEqual(s.exibicao, t.EXIBICAO_PRONTO)

    # -- reasons ------------------------------------------------------------------------------
    def test_motivos_ate_3_mais_1_mas(self):
        ev = lambda c, f, x: t.Evidencia(codigo=c, forca=f, texto=x)  # noqa: E731
        evid = [ev("vencimento_proximo", "media", "m1"), ev("cnpj_igual", "forte", "f1"),
                ev("unico", "fraca", "x"), ev("valor_exato", "forte", "f2"),
                ev("vencimento_distante", "contra", "c1"), ev("nome_no_texto", "media", "m2"),
                ev("raiz_cnpj", "contra", "c2")]
        self.assertEqual(conf.motivos(evid), ("f1", "f2", "m1", "But: c1"))
        self.assertEqual(conf.motivos(evid, mas="alt"), ("f1", "f2", "m1", "But: alt"))
        self.assertEqual(conf.motivos([ev("unico", "fraca", "x")]), ())

    def test_formatos(self):
        self.assertEqual(conf.fmt_valor(-123456789), "R$ 1.234.567,89")
        self.assertEqual(conf.fmt_valor(5), "R$ 0,05")
        self.assertEqual(conf.fmt_data(datetime.date(2026, 9, 5)), "05/09")
