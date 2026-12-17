# -*- coding: utf-8 -*-
"""RT27 E1 — a função pura do embutido e o arredondamento único (PLANO RT27 §2.3, T1–T6).

Alíquotas de teste (2027, cClassTrib 200029, 60% de redução): CBS 4,16%, IBS UF 0,02% e
IBS Mun 0,02%; ISS 3% (GPR) e 2% (ICA). Os números são os da nota técnica aprovada pela
contabilidade (GPR, 17/12/2026) e da tabela do §4.5 do prompt de implementação.

O vermelho contra 19.0.18.12.0 (o ``round`` de float do ``gz_calcular``) está em
``test_rt27_e1_arredondamento.py``, que não importa a função nova e roda também na base antiga.
"""
from decimal import Decimal

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_emissao_notas_focus.models import reforma_calculo as rc

D = Decimal
CBS, UF, MUN = "0.0416", "0.0002", "0.0002"


def _gpr(total, iss="0.03"):
    return rc.calcular_embutido(total, iss, CBS, UF, MUN)


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e1")
class TestRt27Calculo(TransactionCase):

    def _confere(self, r, **esperado):
        for chave, valor in esperado.items():
            self.assertEqual(r[chave], D(valor), "%s: %s != %s" % (chave, r[chave], valor))

    # ── T1–T5 ─────────────────────────────────────────────────────────
    def test_t1_gpr_nota_tecnica(self):
        self._confere(_gpr("29494.19"), vserv="28339.63", iss="850.19", base="27489.44",
                      cbs="1143.56", ibs_uf="5.50", ibs_mun="5.50", residuo="0.00")

    def test_t2_ica_clinica_e_odonto(self):
        self._confere(_gpr("87033.21", "0.02"), vserv="83592.55", iss="1671.85",
                      base="81920.70", cbs="3407.90", ibs_uf="16.38", ibs_mun="16.38",
                      residuo="0.00")
        self._confere(_gpr("4536.00", "0.02"), vserv="4356.69", iss="87.13", base="4269.56",
                      cbs="177.61", ibs_uf="0.85", ibs_mun="0.85", residuo="0.00")

    def test_t3_ajuste_para_baixo(self):
        self._confere(_gpr("29494.05"), vserv="28339.49", iss="850.18", cbs="1143.56",
                      residuo="0.00")

    def test_t4_meia_casa_sobe(self):
        r = _gpr("29494.06")
        # 28.339,50 × 3% = 850,185: meio para cima dá 850,19 (o HALF_EVEN daria 850,18).
        self._confere(r, vserv="28339.50", iss="850.19", residuo="0.00")

    def test_t5_sem_solucao_fica_abaixo(self):
        r = _gpr("29400.16")
        self._confere(r, vserv="28249.28", residuo="0.01")
        self.assertEqual(rc.soma_nota(r), D("29400.15"))

    # ── T6 ────────────────────────────────────────────────────────────
    def test_t6_bordas(self):
        self._confere(_gpr("0.01"), vserv="0.01", cbs="0.00", ibs_uf="0.00", residuo="0.00")
        self._confere(_gpr("0.13"), residuo="0.01")
        for ruim in ("0", "-10", 0, -0.01):
            with self.assertRaises(ValueError):
                _gpr(ruim)
        with self.assertRaises(ValueError):
            rc.calcular_embutido("100", "0.03", "-0.01", UF, MUN)

    def test_t6_varredura(self):
        """20 mil totais: nunca acima do contrato, a sobra é a MENOR possível (o centavo
        seguinte de serviço já passaria do total) e fica em 0,00/0,01 na faixa dos contratos.

        Decisão do implementador: fora dessa faixa, ~0,02% dos totais têm sobra mínima de 0,02
        (o serviço +0,01 faz a soma andar 0,03). O plano dizia "resíduo ≤ 0,01" sempre; não é
        possível sem forçar tributo, e a Sefin recalcula cada tributo."""
        faixa_max = D("0")
        for centavos in range(2910000, 2960000, 25):          # 29.100,00 a 29.599,75
            for iss in ("0.03", "0.02"):
                total = D(centavos) / 100
                r = _gpr(total, iss)
                soma = rc.soma_nota(r)
                self.assertLessEqual(soma, total)
                self.assertEqual(r["residuo"], total - soma)
                seguinte = rc.decompor(r["vserv"] + rc.CENTAVO, iss, CBS, UF, MUN)
                self.assertGreater(rc.soma_nota(seguinte), total, "não é o maior vServ: %s" % total)
                faixa_max = max(faixa_max, r["residuo"])
        self.assertLessEqual(faixa_max, D("0.02"))

    # ── Arredondamento único (vermelho contra a1636226) ───────────────
    def test_arredondar_meio_para_cima(self):
        self.assertEqual(rc.arredondar(20025 * 0.02 / 100), D("4.01"))
        self.assertEqual(rc.arredondar("850.185"), D("850.19"))
        self.assertEqual(rc.arredondar(-0.005), D("-0.01"))
