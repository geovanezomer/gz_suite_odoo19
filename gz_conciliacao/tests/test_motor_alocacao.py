# -*- coding: utf-8 -*-
"""Reservation between lines (§3.5): fits, strict winner, tie, external reservations."""
import datetime

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_conciliacao.motor import alocacao as al

D = datetime.date(2026, 9, 15)


def aresta(linha_id, camada="L2_documento", forca=2, consumo=1000, capacidade=1000, recurso=("aml", 1), dias=0):
    return al.Aresta(recurso, linha_id, consumo, capacidade, al.chave(camada, forca, dias, D, linha_id), D, -consumo)


@tagged('post_install', '-at_install', 'gzc', 'gzc_motor')
class TestMotorAlocacao(BaseCase):

    def test_chave(self):
        self.assertEqual(al.chave("L2_documento", 3, 4, D, 9), (2, -3, 4, "2026-09-15", 9))

    def test_cabe_todos_mantem(self):
        r = al.alocar([aresta(1, consumo=300, capacidade=500), aresta(2, consumo=200, capacidade=500)])
        self.assertEqual({k: v.tipo for k, v in r.estados.items()}, {1: al.MANTEM, 2: al.MANTEM})

    def test_camada_menor_reserva(self):
        r = al.alocar([aresta(1, "L8_valor", 0), aresta(2, "L2_documento", 2)])
        self.assertEqual(r.estados[2].tipo, al.MANTEM)
        self.assertEqual((r.estados[1].tipo, r.estados[1].rival_linha_id), (al.PERDE, 2))

    def test_forca_maior_reserva_na_mesma_camada(self):
        r = al.alocar([aresta(1, forca=2), aresta(2, forca=4)])
        self.assertEqual((r.estados[1].tipo, r.estados[2].tipo), (al.PERDE, al.MANTEM))

    def test_empate_disputa_mesmo_com_datas_diferentes(self):
        r = al.alocar([aresta(1, dias=0), aresta(2, dias=9), aresta(3, "L8_valor", 0)])
        self.assertEqual({k: v.tipo for k, v in r.estados.items()},
                         {1: al.DISPUTA, 2: al.DISPUTA, 3: al.DISPUTA})

    def test_disputa_prevalece_sobre_perda(self):
        arestas = [aresta(1, recurso=("aml", 1)), aresta(2, recurso=("aml", 1)),
                   aresta(1, "L2_documento", 2, recurso=("aml", 2)), aresta(3, "L1_transferencia", 2, recurso=("aml", 2))]
        r = al.alocar(arestas)
        self.assertEqual(r.estados[1].tipo, al.DISPUTA)

    def test_reservas_externas(self):
        forte = (1, 77, ("L2_documento", -2, 0, "2026-09-10", 77))
        fraca = (1, 78, ("L8_valor", 0, 0, "2026-09-10", 78))
        r = al.alocar([aresta(1, "L4_parceiro", 1)], [forte])
        self.assertEqual(r.estados[1].tipo, al.PERDE)
        r = al.alocar([aresta(1)], [fraca])
        self.assertEqual((r.estados[1].tipo, r.externas_vencidas), (al.MANTEM, (78,)))
        r = al.alocar([aresta(1, "L8_valor", 0)], [fraca])
        self.assertEqual(r.estados[1].tipo, al.DISPUTA)
        # external partial that fits next to ours: both keep
        r = al.alocar([aresta(1, consumo=300, capacidade=500)], [fraca + (200,)])
        self.assertEqual(r.estados[1].tipo, al.MANTEM)
        # reservation of a line that is in the batch is ignored (the batch recomputes it)
        r = al.alocar([aresta(1, "L8_valor", 0)], [(1, 1, ("L1_transferencia", -9, 0, "x", 1))])
        self.assertEqual(r.estados[1].tipo, al.MANTEM)

    def test_deterministico(self):
        arestas = [aresta(i, "L8_valor" if i % 2 else "L2_documento", i % 3, recurso=("aml", i % 4))
                   for i in range(1, 30)]
        self.assertEqual(al.alocar(arestas), al.alocar(list(reversed(arestas))))
