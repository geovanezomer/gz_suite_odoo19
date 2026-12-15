# -*- coding: utf-8 -*-
"""Datas dos orçamentos antigos e primeiro retrato da ocupação (R3).

Até a versão 83 o plano de tratamento não guardava QUANDO foi apresentado
nem quando o paciente decidiu: as colunas `data_apresentacao` e
`data_decisao` nascem vazias na 84, e o relatório "Orçamentos e
tratamentos" (REL-15), que filtra o período pela apresentação, esconderia
todo o histórico. `_gz_preencher_datas_do_historico` (plano_tratamento.py)
tira as datas do histórico do estado (tracking) e só preenche o que está
vazio — rodar de novo não muda nada.

O retrato diário da agenda (`gz.clinica.ocupacao.dia`, REL-14) é feito
pela rotina diária; sem esta chamada o relatório "Agenda e ocupação"
ficaria vazio até a primeira madrugada depois do upgrade.
`_cron_gz_ocupacao_retratar` é a MESMA rotina (janela [hoje − 7, hoje + 30]
de cada filial, idempotente, savepoint por filial).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    apresentacoes, decisoes = env[
        "gz.clinica.plano.tratamento"]._gz_preencher_datas_do_historico()
    retratados = env["gz.clinica.ocupacao.dia"]._cron_gz_ocupacao_retratar()
    _logger.info(
        "post-80 (R3): datas de apresentação preenchidas em %s plano(s), de "
        "decisão em %s; ocupação retratada para %s profissional(is).",
        apresentacoes, decisoes, retratados)
