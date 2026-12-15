# -*- coding: utf-8 -*-
"""Testes do motor antigo que mudam por desenho quando uma ponte do gz_conciliacao
está instalada (decisão V22, V-A): pulam com motivo explícito; removidos na V-B."""

PONTE = 'gz_conciliacao_financeiro_br'
MOTIVO = ("motor antigo desligado pela ponte %s (V-A); remover na V-B")


def ponte_instalada(env, modulo=PONTE):
    """True quando o módulo-ponte está instalado no banco do teste."""
    return env['ir.module.module']._get(modulo).state == 'installed'


def pular_se_ponte(testcase, modulo=PONTE):
    """``skipTest`` no teste corrente quando ``modulo`` está instalado."""
    if ponte_instalada(testcase.env, modulo):
        testcase.skipTest(MOTIVO % modulo)
