# -*- coding: utf-8 -*-
"""Engine layers L0..L8 end to end through ``motor.sugerir`` (no database, no mock).

Mandatory tests of the board decision §5 T5: D-1 (partial bill never green),
ambiguity (2 equal bills → Atenção), reservation (2 lines × 1 bill → one
reserves or both disputed), rule × open bill → guard; plus determinism,
D-6 defence and the precision guards documented in ``motor/camadas.py``.

The small factories at the top (:func:`cfg`, :func:`linha`, :func:`cand`)
are reused by the other ``test_motor_*`` modules.
"""
import datetime
import random

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao import motor
from odoo.addons.gz_conciliacao.motor import tipos as t

HOJE = datetime.date(2026, 9, 30)
D = datetime.date

CONTAS = {"tarifa": 5101, "juros_pagos": 5102, "juros_recebidos": 4102,
          "desconto_concedido": 5103, "desconto_obtido": 4103, "arredondamento": 5199}

DENTALMIX = dict(partner_id=101, partner_nome="DENTALMIX DISTRIBUIDORA LTDA", partner_vat="13579246000101")
TECNODENT = dict(partner_id=109, partner_nome="TECNODENT EQUIPAMENTOS", partner_vat="81357924000141")
ESTERIMED = dict(partner_id=110, partner_nome="ESTERIMED ESTERILIZACAO", partner_vat="92468135000102")
BETAMAQ = dict(partner_id=112, partner_nome="BETAMAQ INDUSTRIA METALURGICA", partner_vat="20394857000140")
CNPJ_DENTALMIX = "13.579.246/0001-01"
CNPJ_TECNODENT = "81.357.924/0001-41"
CNPJ_BETAMAQ = "20.394.857/0001-40"
CNPJ_FOR = "40.512.877/0001-86"


def cfg(**kw):
    base = dict(company_id=1, hoje=HOJE, contas_diferenca=CONTAS, conta_transferencia_id=1190,
                documentos_empresa=("40512877000186",))
    base.update(kw)
    return t.ConfigEmpresa(**base)


def linha(lid=1, valor=-150000, texto="PIX ENVIADO", data=D(2026, 9, 15), **kw):
    base = dict(id=lid, company_id=1, journal_id=10, data=data, valor=valor, texto=texto)
    base.update(kw)
    return t.LinhaExtrato(**base)


def cand(aml, residual, venc=D(2026, 9, 15), parceiro=None, **kw):
    base = dict(aml_id=aml, move_id=aml * 10, company_id=1, account_id=2101 if residual < 0 else 1101,
                tipo="titulo", residual=residual, data=venc, vencimento=venc,
                account_type="liability_payable" if residual < 0 else "asset_receivable",
                nome_move=("BILL/2026/%05d" if residual < 0 else "INV/2026/%05d") % aml)
    base.update(parceiro or {})
    base.update(kw)
    return t.Candidato(**base)


def sugerir(linhas, candidatos=(), regras=(), padroes=(), pares=(), config=None, contraparte=(),
            reservas=()):
    return motor.sugerir(linhas, candidatos, regras, padroes, pares, config or cfg(),
                         linhas_contraparte=contraparte, reservas=reservas)


def uma(*args, **kwargs):
    saida = sugerir(*args, **kwargs)
    assert len(saida) == 1, saida
    return saida[0]


def padrao_parceiro(chave, partner_id, n_pos=5, **kw):
    base = dict(id=1, company_id=1, sentido="saida", tipo="parceiro", tipo_chave="texto", chave=chave,
                n_pos=n_pos, predominancia=1.0, destino_partner_id=partner_id)
    base.update(kw)
    return t.PadraoInfo(**base)


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorCamadas(BaseCase):

    # -- contract ----------------------------------------------------------
    def test_reexport_e_assinatura(self):
        import inspect
        self.assertIs(motor.sugerir, motor.camadas.sugerir)
        nomes = list(inspect.signature(motor.sugerir).parameters)
        self.assertEqual(nomes, ["linhas", "candidatos", "regras", "padroes", "pares", "config",
                                 "linhas_contraparte", "reservas"])

    def test_uma_sugestao_por_linha_ordenada(self):
        linhas = [linha(9), linha(3, valor=-1000), linha(5, valor=2000, texto="PIX RECEBIDO")]
        saida = sugerir(linhas)
        self.assertEqual([s.linha_id for s in saida], [3, 5, 9])
        self.assertTrue(all(s.versao_motor == motor.VERSAO_MOTOR for s in saida))

    def test_linha_de_outra_empresa_recusada(self):
        with self.assertRaises(ValueError):
            sugerir([linha(company_id=2)])

    # -- mandatory: D-1 -------------------------------------------------------
    def test_d1_titulo_parcial_nunca_verde(self):
        """D-1 with the real engine: a partial payment is never green, whatever the evidence."""
        titulo = cand(5801, -100000, parceiro=TECNODENT, ref="NF77")
        variantes = {
            "nome": linha(valor=-35000, texto="PIX ENVIADO TECNODENT EQUIPAMENTOS"),
            "cnpj": linha(valor=-35000, texto="PIX ENVIADO %s TECNODENT" % CNPJ_TECNODENT),
            "cnpj_e_nf": linha(valor=-35000, texto="PIX ENVIADO %s NF77" % CNPJ_TECNODENT),
            "parceiro_na_linha": linha(valor=-35000, texto="PIX ENVIADO", partner_id=109),
        }
        padroes = [padrao_parceiro("TECNODENT EQUIPAMENTOS", 109, n_pos=30)]
        for nome, ln in variantes.items():
            with self.subTest(variante=nome):
                s = uma([ln], [titulo], padroes=padroes)
                self.assertNotEqual(s.faixa, t.FAIXA_VERDE)
                self.assertNotEqual(s.exibicao, t.EXIBICAO_PRONTO)
                self.assertEqual(s.camada, t.CAMADA_L6)
                self.assertEqual(s.diferenca.modo, "parcial")
                self.assertEqual(dict(s.alvo.valores), {5801: 35000})

    def test_d1_controle_residual_exato_e_verde(self):
        s = uma([linha(valor=-35000, texto="PIX ENVIADO %s" % CNPJ_TECNODENT)],
                [cand(5802, -35000, parceiro=TECNODENT)])
        self.assertEqual((s.faixa, s.exibicao, s.camada), (t.FAIXA_VERDE, t.EXIBICAO_PRONTO, t.CAMADA_L2))

    # -- mandatory: ambiguity -------------------------------------------------
    def test_ambiguidade_dois_titulos_iguais(self):
        s = uma([linha(texto="PIX ENVIADO %s DENTALMIX" % CNPJ_DENTALMIX)],
                [cand(5111, -150000, D(2026, 9, 10), DENTALMIX), cand(5113, -150000, D(2026, 9, 20), DENTALMIX)])
        self.assertEqual((s.faixa, s.exibicao, s.acao), (t.FAIXA_LARANJA, t.EXIBICAO_ATENCAO, t.ACAO_CASAR))
        self.assertIsNone(s.alvo, "ambiguous: no pre-selection")
        self.assertEqual(sorted(a.alvo.aml_ids[0] for a in s.alternativas), [5111, 5113])
        for alt in s.alternativas:
            self.assertNotEqual(alt.exibicao, t.EXIBICAO_PRONTO)
            self.assertNotEqual(alt.faixa, t.FAIXA_VERDE)

    def test_ambiguidade_so_valor(self):
        s = uma([linha(valor=-21000)], [cand(1, -21000, parceiro=TECNODENT), cand(2, -21000, parceiro=ESTERIMED)])
        self.assertEqual((s.faixa, s.camada), (t.FAIXA_LARANJA, t.CAMADA_L8))
        self.assertIsNone(s.alvo)

    # -- mandatory: reservation -------------------------------------------------
    def test_reserva_forcas_diferentes_uma_reserva(self):
        forte = linha(1, texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        fraca = linha(2, data=D(2026, 9, 14))
        saida = {s.linha_id: s for s in sugerir([forte, fraca], [cand(5701, -150000, parceiro=DENTALMIX)])}
        self.assertEqual(saida[1].alvo.aml_ids, (5701,))
        self.assertEqual(saida[1].faixa, t.FAIXA_VERDE)
        self.assertEqual(saida[2].acao, t.ACAO_NENHUMA)
        self.assertTrue(any("reserved" in b for b in saida[2].bloqueios), saida[2].bloqueios)
        reservas = [s for s in saida.values() if s.alvo and 5701 in s.alvo.aml_ids]
        self.assertEqual(len(reservas), 1)

    def test_reserva_empate_ambas_disputadas(self):
        a = linha(1, texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        b = linha(2, data=D(2026, 9, 16), texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        saida = sugerir([a, b], [cand(5701, -150000, parceiro=DENTALMIX)])
        for s in saida:
            self.assertEqual((s.faixa, s.exibicao), (t.FAIXA_LARANJA, t.EXIBICAO_ATENCAO))
            self.assertIsNone(s.alvo)
            self.assertTrue(any(e.codigo == "disputado" for e in s.evidencias))
        self.assertIn("16/09", saida[0].motivos[-1])
        self.assertIn("15/09", saida[1].motivos[-1])

    def test_reserva_parciais_que_cabem(self):
        a = linha(1, valor=-30000, texto="PIX ENVIADO %s" % CNPJ_TECNODENT)
        b = linha(2, valor=-10000, texto="PIX ENVIADO %s" % CNPJ_TECNODENT, data=D(2026, 9, 16))
        saida = sugerir([a, b], [cand(5702, -50000, parceiro=TECNODENT)])
        self.assertEqual([s.alvo.aml_ids for s in saida], [(5702,), (5702,)])
        self.assertTrue(all(s.faixa == t.FAIXA_AZUL for s in saida))

    def test_reserva_perdedor_reavaliado_cai_para_outro(self):
        a = linha(1, texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        b = linha(2, texto="PIX ENVIADO DENTALMIX DISTRIBUIDORA", data=D(2026, 9, 16))
        saida = sugerir([a, b], [cand(5701, -150000, parceiro=DENTALMIX),
                                 cand(5703, -150050, D(2026, 9, 18), DENTALMIX)])
        self.assertEqual(saida[0].alvo.aml_ids, (5701,))
        self.assertEqual(saida[1].alvo.aml_ids, (5703,))
        self.assertEqual(saida[1].camada, t.CAMADA_L6)

    def test_reserva_externa_mais_forte_tira_o_titulo(self):
        ext = (5701, 77, ("L2_documento", -4, 0, "2026-09-10", 77))
        s = uma([linha(1, texto="PIX ENVIADO DENTALMIX DISTRIBUIDORA")],
                [cand(5701, -150000, parceiro=DENTALMIX)], reservas=[ext])
        self.assertEqual(s.acao, t.ACAO_NENHUMA)

    def test_reserva_externa_mais_fraca_perde_e_e_avisada(self):
        ext = (5701, 77, ("L8_valor", 0, 0, "2026-09-10", 77))
        ln = linha(1, texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        sug, externas = motor.sugerir_detalhado([ln], [cand(5701, -150000, parceiro=DENTALMIX)], (), (), (),
                                                cfg(), reservas=[ext])
        self.assertEqual(sug[0].alvo.aml_ids, (5701,))
        self.assertEqual(externas, (77,))

    def test_reserva_externa_empatada_disputa(self):
        ext = (5701, 77, ("L8_valor", 0, 0, "2026-09-10", 77))
        s = uma([linha(1)], [cand(5701, -150000, parceiro=DENTALMIX)], reservas=[ext])
        self.assertEqual(s.faixa, t.FAIXA_LARANJA)

    # -- mandatory: rule × open bill (guard) -------------------------------------
    def test_regra_com_titulo_aberto_vira_guarda(self):
        regra = t.RegraCompilada(id=4, company_id=1, nome="Aluguel", destino="pronto", sentido="saida",
                                 match_label="contains", match_label_param="ALUGUEL",
                                 linhas=(t.RegraLinha(account_id=5203, partner_id=111),))
        titulo = cand(5118, -320000, D(2026, 9, 10), dict(partner_id=111, partner_nome="IMOBILIARIA SOLARIS",
                                                          partner_vat="10293847000165"))
        s = uma([linha(valor=-320000, texto="PIX ENVIADO ALUGUEL SALA 204")], [titulo], regras=[regra])
        self.assertEqual((s.faixa, s.exibicao, s.acao), (t.FAIXA_LARANJA, t.EXIBICAO_ATENCAO, t.ACAO_LANCAR))
        self.assertIsNone(s.alvo)
        self.assertEqual(sorted(a.acao for a in s.alternativas), [t.ACAO_CASAR, t.ACAO_LANCAR])
        # without the open bill the rule decides (green Ready)
        s = uma([linha(valor=-320000, texto="PIX ENVIADO ALUGUEL SALA 204")], [], regras=[regra])
        self.assertEqual((s.faixa, s.exibicao), (t.FAIXA_VERDE, t.EXIBICAO_PRONTO))

    # -- L0 -------------------------------------------------------------------
    def test_l0(self):
        titulo = cand(5001, -150000, parceiro=DENTALMIX)
        txt = "PIX ENVIADO %s" % CNPJ_DENTALMIX
        casos = {
            "conciliada": (dict(conciliada=True), t.ACAO_NENHUMA, t.FAIXA_NENHUMA),
            "adiada": (dict(adiada_ate=D(2026, 10, 5)), t.ACAO_NENHUMA, t.FAIXA_NENHUMA),
            "moeda": (dict(moeda_estrangeira=True), t.ACAO_NENHUMA, t.FAIXA_LARANJA),
            "periodo": (dict(periodo_bloqueado=True), t.ACAO_NENHUMA, t.FAIXA_LARANJA),
            "duplicata": (dict(possivel_duplicata=True, duplicata_de=D(2026, 9, 14)), t.ACAO_CASAR,
                          t.FAIXA_LARANJA),
        }
        for nome, (extra, acao, faixa) in casos.items():
            with self.subTest(l0=nome):
                s = uma([linha(texto=txt, **extra)], [titulo])
                self.assertEqual((s.acao, s.faixa, s.camada), (acao, faixa, t.CAMADA_L0))
                self.assertIsNone(s.alvo)
        s = uma([linha(texto=txt, possivel_duplicata=True, duplicata_de=D(2026, 9, 14))], [titulo])
        self.assertEqual(s.alternativas[0].alvo.aml_ids, (5001,))
        self.assertIn("14/09", " ".join(s.motivos))

    # -- D-6 defence ----------------------------------------------------------------
    def test_d6_candidato_de_outra_empresa_ignorado(self):
        txt = "PIX ENVIADO %s" % CNPJ_DENTALMIX
        s = uma([linha(texto=txt)], [cand(1, -150000, parceiro=DENTALMIX, company_id=3)])
        self.assertEqual(s.acao, t.ACAO_NENHUMA)
        s = uma([linha(texto=txt)], [cand(1, -150000, parceiro=DENTALMIX),
                                     cand(2, -150000, parceiro=DENTALMIX, company_id=3)])
        self.assertEqual((s.faixa, s.alvo.aml_ids), (t.FAIXA_VERDE, (1,)))

    def test_d6_contraparte_de_outra_empresa_nao_e_transferencia(self):
        cp = linha(2, valor=150000, journal_id=20, company_id=2, texto="TRANSFERENCIA RECEBIDA")
        s = uma([linha(texto="TRANSFERENCIA ENVIADA")], contraparte=[cp])
        self.assertEqual(s.acao, t.ACAO_NENHUMA)

    # -- precision guards (T5 decisions) ---------------------------------------------
    def test_l1_nao_casa_pix_de_terceiro_com_saida_coincidente(self):
        """A client's PIX that coincides with an outgoing PIX in another bank is not a transfer."""
        entrada = linha(1, valor=50000, journal_id=11, texto="PIX RECEBIDO %s BETAMAQ" % CNPJ_BETAMAQ)
        saida = linha(2, valor=-50000, journal_id=10, texto="PIX ENVIADO")
        s = uma([entrada], [cand(5403, 50000, parceiro=BETAMAQ)], contraparte=[saida])
        self.assertEqual((s.acao, s.camada, s.alvo.aml_ids), (t.ACAO_CASAR, t.CAMADA_L2, (5403,)))
        # named third party on the other end: not a transfer either
        entrada = linha(1, valor=50000, journal_id=11, texto="PIX RECEBIDO")
        saida = linha(2, valor=-50000, journal_id=10, texto="PIX ENVIADO TECNODENT EQUIPAMENTOS")
        s = uma([entrada], [cand(7, -1000, parceiro=TECNODENT)], contraparte=[saida])
        self.assertNotEqual(s.acao, t.ACAO_TRANSFERIR)

    def test_cnpj_proprio_nao_tira_titulo_de_valor_exato(self):
        rec = cand(9, 35000, parceiro=BETAMAQ)
        s = uma([linha(valor=35000, texto="PIX RECEBIDO %s" % CNPJ_FOR)], [rec])
        self.assertEqual((s.acao, s.camada), (t.ACAO_CASAR, t.CAMADA_L8))
        s = uma([linha(valor=35000, texto="PIX RECEBIDO %s" % CNPJ_FOR)], [])
        self.assertEqual((s.acao, s.faixa), (t.ACAO_TRANSFERIR, t.FAIXA_AZUL), "waiting for the other end")

    def test_ref_sem_digito_nao_e_numero_de_documento(self):
        c = cand(1, -78000, parceiro=TECNODENT, ref="PAGAMENTO")
        s = uma([linha(valor=-78000, texto="PAGAMENTO FORNECEDOR")], [c])
        self.assertNotEqual(s.camada, t.CAMADA_L2)
        self.assertNotEqual(s.faixa, t.FAIXA_VERDE)

    def test_nome_e_padrao_divergentes_nao_identificam(self):
        p = padrao_parceiro("ESTERIMED ESTERILIZACAO", 109, n_pos=10)
        s = uma([linha(valor=-33000, texto="PIX ENVIADO ESTERIMED ESTERILIZACAO")],
                [cand(1, -33000, parceiro=ESTERIMED), cand(2, -33000, parceiro=TECNODENT)], padroes=[p])
        self.assertEqual(s.faixa, t.FAIXA_LARANJA)  # nobody identified → L8 with 2 → ambiguous

    # -- other layers ------------------------------------------------------------------
    def test_l1_transferencia_duas_pontas_e_isenta_de_parceiro(self):
        cp = linha(2, valor=250000, journal_id=11, texto="TRANSFERENCIA RECEBIDA")
        s = uma([linha(valor=-250000, texto="TRANSFERENCIA ENVIADA")], contraparte=[cp])
        self.assertEqual((s.acao, s.faixa, s.exibicao), (t.ACAO_TRANSFERIR, t.FAIXA_VERDE, t.EXIBICAO_PRONTO))
        self.assertEqual((s.alvo.journal_destino_id, s.alvo.linha_par_id), (11, 2))

    def test_l1_duas_linhas_disputando_a_mesma_ponta(self):
        cp = linha(3, valor=70000, journal_id=11, texto="TRANSFERENCIA RECEBIDA")
        a = linha(1, valor=-70000, texto="TRANSFERENCIA ENVIADA")
        b = linha(2, valor=-70000, journal_id=12, texto="TRANSFERENCIA ENVIADA")
        saida = sugerir([a, b], contraparte=[cp])
        self.assertTrue(all(s.faixa == t.FAIXA_LARANJA for s in saida), [s.faixa for s in saida])

    def test_l1_intercompany_nunca_pronto(self):
        par = t.ParEmpresa(company_id=1, company_par_id=3, account_id=1304, partner_id=903,
                           documento="40512877000348")
        cp = linha(2, valor=10000, journal_id=30, company_id=3, texto="PIX RECEBIDO")
        s = uma([linha(valor=-10000, texto="PIX ENVIADO 40.512.877/0003-48 CONVSUL IMB")],
                pares=[par], contraparte=[cp])
        self.assertEqual((s.acao, s.faixa, s.exibicao), (t.ACAO_INTERCOMPANY, t.FAIXA_VERDE, t.EXIBICAO_CONFIRA))
        self.assertIn("Involves another company", s.bloqueios)

    def test_l3_mapeamento_reexecuta_l2(self):
        regra = t.RegraCompilada(id=9, company_id=1, match_label="contains", match_label_param="J P MARQUES",
                                 mapped_partner_id=120)
        c = cand(5105, 35000, parceiro=dict(partner_id=120, partner_nome="JOAO PEREIRA MARQUES",
                                            partner_vat="12345678909"))
        s = uma([linha(valor=35000, texto="PIX RECEBIDO J P MARQUES")], [c], regras=[regra])
        self.assertEqual((s.camada, s.faixa, s.alvo.aml_ids), (t.CAMADA_L2, t.FAIXA_VERDE, (5105,)))

    def test_l3_mapeamento_nao_aprovado_tem_teto_azul(self):
        """Audit N-1 (V29): the same mapping, not approved by a Manager → blue, never green."""
        regra = t.RegraCompilada(id=9, company_id=1, match_label="contains", match_label_param="J P MARQUES",
                                 mapped_partner_id=120, aprovada=False)
        c = cand(5105, 35000, parceiro=dict(partner_id=120, partner_nome="JOAO PEREIRA MARQUES",
                                            partner_vat="12345678909"))
        s = uma([linha(valor=35000, texto="PIX RECEBIDO J P MARQUES")], [c], regras=[regra])
        self.assertEqual((s.camada, s.faixa, s.exibicao, s.alvo.aml_ids),
                         (t.CAMADA_L2, t.FAIXA_AZUL, t.EXIBICAO_CONFIRA, (5105,)))
        # A tax ID in the text identifies by itself (first L2 pass): still green.
        s = uma([linha(valor=35000, texto="PIX RECEBIDO 123.456.789-09 J P MARQUES")], [c],
                regras=[regra])
        self.assertEqual(s.faixa, t.FAIXA_VERDE)
        self.assertTrue(t.RegraCompilada(id=1, company_id=1).aprovada, "default: approved")

    def test_l4_padrao_valido_libera_verde_e_nome_so_azul(self):
        titulos = [cand(1, -48000, D(2026, 9, 14), dict(partner_id=102, partner_nome="ORTHOPHYSIO SERVICOS MEDICOS",
                                                       partner_vat="24681357000140")),
                   cand(2, -48000, D(2026, 9, 14), TECNODENT)]
        ln = linha(valor=-48000, texto="PIX ENVIADO ORTHOPHYSIO")
        self.assertEqual(uma([ln], titulos).faixa, t.FAIXA_AZUL)
        s = uma([ln], titulos, padroes=[padrao_parceiro("ORTHOPHYSIO", 102, n_pos=3)])
        self.assertEqual((s.camada, s.faixa, s.exibicao), (t.CAMADA_L4, t.FAIXA_VERDE, t.EXIBICAO_PRONTO))
        self.assertEqual(s.padrao_id, 1)
        s = uma([ln], titulos, padroes=[padrao_parceiro("ORTHOPHYSIO", 102, n_pos=6, mediana_valor=15000)])
        self.assertEqual(s.faixa, t.FAIXA_AZUL, "amount > 3× the median is evidence against")

    def test_l7_classificacao_nunca_verde(self):
        p = t.PadraoInfo(id=11, company_id=1, sentido="saida", tipo="classificacao", tipo_chave="texto",
                         chave="ALUMIAR ENERGIA", n_pos=500, predominancia=1.0, destino_account_id=5201)
        s = uma([linha(valor=-28790, texto="DEB AUTOMATICO ALUMIAR ENERGIA UC 778812")], padroes=[p])
        self.assertEqual((s.acao, s.faixa, s.camada), (t.ACAO_LANCAR, t.FAIXA_AZUL, t.CAMADA_L7))
        self.assertEqual(s.alvo.rateio[0].account_id, 5201)
        self.assertEqual(s.alvo.rateio[0].valor, -28790)

    def test_nada_categorias_habituais_sem_preselecao(self):
        s = uma([linha(valor=-23450, texto="COMPRA CARTAO MERCADO BOM PRECO")],
                config=cfg(categorias_saida=(5301, 5201, 5203, 5999)))
        self.assertEqual((s.acao, s.faixa, s.exibicao), (t.ACAO_NENHUMA, t.FAIXA_NENHUMA, t.EXIBICAO_SEM))
        self.assertIsNone(s.alvo)
        self.assertEqual([a.alvo.rateio[0].account_id for a in s.alternativas], [5301, 5201, 5203])

    # -- determinism -------------------------------------------------------------------
    def _cenario_misto(self):
        linhas = [linha(1, texto="PIX ENVIADO %s" % CNPJ_DENTALMIX),
                  linha(2, data=D(2026, 9, 16), texto="PIX ENVIADO %s" % CNPJ_DENTALMIX),
                  linha(3, valor=50000, texto="TED RECEBIDA %s" % CNPJ_BETAMAQ),
                  linha(4, valor=-21000), linha(5, valor=-21000, data=D(2026, 9, 17)),
                  linha(6, valor=-40000, texto="TRANSFERENCIA ENVIADA")]
        cands = [cand(5701, -150000, parceiro=DENTALMIX), cand(5301, 30000, D(2026, 9, 1), BETAMAQ),
                 cand(5302, 20000, D(2026, 9, 5), BETAMAQ), cand(5303, 45000, D(2026, 9, 10), BETAMAQ),
                 cand(5601, -21000, parceiro=TECNODENT), cand(6001, -40000, tipo="transito", account_id=1190)]
        return linhas, cands

    def test_determinismo_mesma_entrada_mesma_saida(self):
        linhas, cands = self._cenario_misto()
        a = [s.to_dict() for s in sugerir(linhas, cands)]
        b = [s.to_dict() for s in sugerir(linhas, cands)]
        self.assertEqual(a, b)

    def test_determinismo_ordem_de_entrada_nao_importa(self):
        linhas, cands = self._cenario_misto()
        base = [s.to_dict() for s in sugerir(linhas, cands)]
        for seed in range(8):
            rnd = random.Random(seed)
            with self.subTest(seed=seed):
                outra = sugerir(rnd.sample(linhas, len(linhas)), rnd.sample(cands, len(cands)))
                self.assertEqual([s.to_dict() for s in outra], base)

    # -- fingerprint and output hygiene ----------------------------------------------------
    def test_impressao_muda_com_residual_e_nao_com_hoje(self):
        ln = linha(texto="PIX ENVIADO %s" % CNPJ_DENTALMIX)
        a = uma([ln], [cand(5701, -150000, parceiro=DENTALMIX)])
        b = uma([ln], [cand(5701, -150000, parceiro=DENTALMIX)], config=cfg(hoje=D(2026, 10, 1)))
        self.assertEqual(a.impressao, b.impressao)
        self.assertEqual(len(a.impressao), 40)
        c = uma([linha(valor=-140000, texto=ln.texto)], [cand(5701, -150000, parceiro=DENTALMIX)])
        self.assertNotEqual(a.impressao, c.impressao)
        d = uma([ln], [cand(5701, -150000, parceiro=DENTALMIX)], config=cfg(tol_valor=1))
        self.assertNotEqual(a.impressao, d.impressao)

    def test_nenhum_numero_de_confianca_exposto(self):
        linhas, cands = self._cenario_misto()
        proibidas = {"confianca", "score", "pontuacao", "pontos", "probabilidade", "forca_total"}

        def varrer(obj, caminho="sugestao"):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    self.assertNotIn(k, proibidas, caminho)
                    varrer(v, caminho + "." + k)
            elif isinstance(obj, (list, tuple)):
                for v in obj:
                    varrer(v, caminho)
            else:
                self.assertNotIsInstance(obj, float, "%s: no float/score in a suggestion" % caminho)

        for s in sugerir(linhas, cands):
            varrer(s.to_dict())
            self.assertLessEqual(len(s.motivos), t.MAX_MOTIVOS)
            self.assertLessEqual(sum(1 for m in s.motivos if m.startswith("But: ")), 1)
