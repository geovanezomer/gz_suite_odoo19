# -*- coding: utf-8 -*-
"""Explicit rules: compilation, matching and the allocation of the amount (§3.3 L3)."""
from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import regras as rg
from odoo.addons.gz_conciliacao.motor import tipos as t

from .test_motor_camadas import linha, uma


def regra(**kw):
    base = dict(id=1, company_id=1, nome="R", match_label="contains", match_label_param="TARIFA",
                linhas=(t.RegraLinha(account_id=5101),))
    base.update(kw)
    return t.RegraCompilada(**base)


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorRegras(BaseCase):

    def test_compilar_dict_do_odoo(self):
        r = rg.compilar({
            "id": 7, "company_id": (1, "FOR"), "name": "Energia", "sequence": 3, "trigger": "auto_reconcile",
            "gzc_destino": "pronto", "gzc_sentido": "saida", "match_journal_ids": [11, 10],
            "match_amount": "between", "match_amount_min": 0.01, "match_amount_max": 50.0,
            "match_label": "contains", "match_label_param": "ALUMIAR", "match_partner_ids": [(105, "X")],
            "gzc_documento": "57.924.681/0001-00", "mapped_partner_id": False, "gzc_usa_imposto": False,
            "write_date": "2026-09-01 10:00:00",
            "line_ids": [{"account_id": (5201, "Energia"), "amount_type": "percentage", "amount_string": "70",
                          "partner_id": 105, "analytic_distribution": {"3": 100.0}, "label": "Luz"},
                         {"account_id": 5202, "amount_type": "percentage", "amount_string": "100"},
                         {"account_id": False}],
        })
        self.assertEqual((r.id, r.company_id, r.sequence, r.trigger, r.destino, r.sentido),
                         (7, 1, 3, "auto_reconcile", "pronto", "saida"))
        self.assertEqual(r.journal_ids, (10, 11))
        self.assertEqual((r.match_amount_min, r.match_amount_max), (1, 5000))
        self.assertEqual(r.partner_ids, (105,))
        self.assertEqual(r.documento, "57924681000100")
        self.assertIsNone(r.mapped_partner_id)
        self.assertEqual([x.account_id for x in r.linhas], [5201, 5202])
        self.assertEqual(r.linhas[0].analytic, (("3", 100.0),))
        self.assertEqual(rg.compilar(r.to_dict()), r)

    def test_ordenar_ignora_imposto_e_outra_empresa(self):
        regras = [regra(id=3, sequence=5), regra(id=1, sequence=5), regra(id=2, sequence=1),
                  regra(id=4, usa_imposto=True), regra(id=5, company_id=2)]
        self.assertEqual([r.id for r in rg.ordenar(regras, 1)], [2, 1, 3])

    def test_criterios(self):
        ln = linha(valor=-4590, texto="TARIFA PACOTE SERVICOS SET/26", journal_id=10)
        self.assertTrue(rg.casa(regra(), ln))
        self.assertFalse(rg.casa(regra(journal_ids=(11,)), ln))
        self.assertFalse(rg.casa(regra(sentido="entrada"), ln))
        self.assertTrue(rg.casa(regra(sentido="saida"), ln))
        self.assertTrue(rg.casa(regra(match_amount="lower", match_amount_max=4590), ln))
        self.assertFalse(rg.casa(regra(match_amount="lower", match_amount_max=4589), ln))
        self.assertTrue(rg.casa(regra(match_amount="greater", match_amount_min=4590), ln))
        self.assertFalse(rg.casa(regra(match_amount="between", match_amount_min=1, match_amount_max=100), ln))
        self.assertFalse(rg.casa(regra(partner_ids=(5,)), ln))
        self.assertTrue(rg.casa(regra(partner_ids=(5,)), ln, partner_id=5))
        self.assertFalse(rg.casa(regra(usa_imposto=True), ln))

    def test_rotulo_sem_caixa_acento_e_pontuacao(self):
        ln = linha(valor=-4590, texto="Tarifa Pacote Serviços", texto_bruto="SET/26")
        self.assertTrue(rg.casa(regra(match_label_param="pacote servicos"), ln))
        self.assertTrue(rg.casa(regra(match_label_param="SET 26"), ln), "details are part of the text")
        self.assertFalse(rg.casa(regra(match_label="not_contains", match_label_param="pacote"), ln))
        self.assertTrue(rg.casa(regra(match_label="not_contains", match_label_param="ESTORNO"), ln))

    def test_regex(self):
        ln = linha(valor=-320000, texto="PIX ENVIADO ALUGUEL SALA 204")
        self.assertTrue(rg.casa(regra(match_label="match_regex", match_label_param=r"aluguel sala \d+"), ln))
        self.assertFalse(rg.casa(regra(match_label="match_regex", match_label_param="(invalid"), ln))
        self.assertFalse(rg.casa(regra(match_label="match_regex", match_label_param="A" * 501), ln),
                         "patterns above 500 chars are ignored")
        self.assertFalse(rg.regex_valida("(x"))

    def test_documento(self):
        ln = linha(valor=-18744, texto="DEB AUTOMATICO 68.135.792/0001-45")
        self.assertTrue(rg.casa(regra(match_label=None, documento="68135792000145"), ln))
        self.assertFalse(rg.casa(regra(match_label=None, documento="57924681000100"), ln))

    def test_regra_sem_criterio_nao_casa_tudo(self):
        self.assertFalse(rg.casa(regra(match_label=None), linha()))
        self.assertTrue(rg.casa(regra(match_label=None, trigger="auto_reconcile"), linha()))

    def test_rateio(self):
        ln = linha(valor=-40000, texto="CONDOMINIO")
        linhas = (t.RegraLinha(account_id=1, amount_type="percentage", amount_string="70"),
                  t.RegraLinha(account_id=2, amount_type="percentage", amount_string="100"))
        self.assertEqual([(r.account_id, r.valor) for r in rg.rateio(regra(linhas=linhas), ln)],
                         [(1, -28000), (2, -12000)])
        linhas = (t.RegraLinha(account_id=1, amount_type="fixed", amount_string="100,50"),
                  t.RegraLinha(account_id=2, amount_type="percentage_st_line", amount_string="10"),
                  t.RegraLinha(account_id=3))
        self.assertEqual([(r.account_id, r.valor) for r in rg.rateio(regra(linhas=linhas), ln)],
                         [(1, -10050), (2, -4000), (3, -25950)])

    def test_rateio_regex(self):
        ln = linha(valor=50000, texto="CREDITO BRT: 3358,07 C: X", texto_bruto="")
        linhas = (t.RegraLinha(account_id=1, amount_type="regex", amount_string=r"BRT: ([\d.,]+)"),
                  t.RegraLinha(account_id=2))
        partes = rg.rateio(regra(linhas=linhas), linha(valor=500000, texto=ln.texto))
        self.assertEqual([(r.account_id, r.valor) for r in partes], [(1, 335807), (2, 164193)])
        linhas = (t.RegraLinha(account_id=1, amount_type="regex", amount_string=r"\s0*(\d+?)(\d{2})(?=\s)"),
                  t.RegraLinha(account_id=2))
        partes = rg.rateio(regra(linhas=linhas), linha(valor=10000, texto="01870912 0009065 00115"))
        self.assertEqual(partes[0].valor, 9065)

    def test_rateio_que_nao_fecha(self):
        ln = linha(valor=-1000)
        maior = (t.RegraLinha(account_id=1, amount_type="fixed", amount_string="50"), t.RegraLinha(account_id=2))
        self.assertIsNone(rg.rateio(regra(linhas=maior), ln))
        sem_valor = (t.RegraLinha(account_id=1, amount_type="regex", amount_string=r"X(\d+)"),
                     t.RegraLinha(account_id=2))
        self.assertIsNone(rg.rateio(regra(linhas=sem_valor), ln))
        self.assertIsNone(rg.rateio(regra(linhas=()), ln))

    def test_rateio_que_nao_fecha_passa_para_a_proxima_regra(self):
        ruim = regra(id=1, sequence=1, linhas=(t.RegraLinha(account_id=1, amount_type="fixed", amount_string="999"),
                                               t.RegraLinha(account_id=2)))
        boa = regra(id=2, sequence=2, destino="pronto", linhas=(t.RegraLinha(account_id=3),))
        s = uma([linha(valor=-1000, texto="TARIFA PIX")], regras=[ruim, boa])
        self.assertEqual((s.regra_id, s.alvo.rateio[0].account_id), (2, 3))

    def test_mapeamento(self):
        mapa = regra(linhas=(), mapped_partner_id=120)
        self.assertTrue(rg.so_mapeamento(mapa))
        self.assertFalse(rg.so_mapeamento(regra()))
        self.assertEqual(rg.parceiro_resultante(regra(linhas=(t.RegraLinha(account_id=1, partner_id=9),)),
                                                linha(partner_id=3)), 9)
        self.assertEqual(rg.parceiro_resultante(regra(), linha(partner_id=3)), 3)

    def test_destino_e_trigger_definem_a_faixa(self):
        ln = linha(valor=-4590, texto="TARIFA PACOTE")
        self.assertEqual(uma([ln], regras=[regra(destino="pronto")]).faixa, t.FAIXA_VERDE)
        self.assertEqual(uma([ln], regras=[regra(destino="sugerir")]).faixa, t.FAIXA_AZUL)
        self.assertEqual(uma([ln], regras=[regra(trigger="auto_reconcile")]).faixa, t.FAIXA_VERDE)
        s = uma([ln], regras=[regra(destino="pronto")])
        self.assertEqual((s.origem, s.regra_id, s.exibicao), ("regra", 1, t.EXIBICAO_PRONTO))
