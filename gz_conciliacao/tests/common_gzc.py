# -*- coding: utf-8 -*-
"""Shared fixture: five independent companies (as in Convsul: FOR, MFU, IMB, ICA, GPR).

Reusable by later tasks (T6, T7, T8, T9 ...): ``cls.empresas`` (A..E),
``cls.dados[sigla]`` (accounting data of each company), ``cls.criar_linha()``
and ``cls.conciliar_linha()``.
"""
from odoo import Command
from odoo.tests import new_test_user

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

SIGLAS = ('A', 'B', 'C', 'D', 'E')


class GzcCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dados = {'A': cls.company_data}
        for sigla in SIGLAS[1:]:
            cls.dados[sigla] = cls.setup_other_company(name=f'GZC {sigla}')
        cls.empresas = {sigla: cls.dados[sigla]['company'] for sigla in SIGLAS}
        cls.todas_empresas = cls.env['res.company'].browse(
            [c.id for c in cls.empresas.values()])

    @classmethod
    def get_default_groups(cls):
        # The test environment user (accountman) is also a reconciliation Manager.
        return super().get_default_groups() | cls.quick_ref('gz_conciliacao.group_gzc_gestor')

    # ------------------------------------------------------------------ users
    @classmethod
    def criar_usuario(cls, login, grupos, siglas=('A',)):
        empresas = [cls.empresas[s].id for s in siglas]
        return new_test_user(
            cls.env, login=login, groups=grupos,
            company_id=empresas[0], company_ids=[Command.set(empresas)],
        )

    # -------------------------------------------------------- statement lines
    @classmethod
    def criar_linha(cls, sigla='A', valor=100.0, data='2026-09-10', texto='PIX RECEBIDO', **vals):
        journal = cls.dados[sigla]['default_journal_bank']
        return cls.env['account.bank.statement.line'].sudo().create({
            'journal_id': journal.id,
            'date': data,
            'payment_ref': texto,
            'amount': valor,
            **vals,
        }).sudo(False)

    @classmethod
    def conciliar_linha(cls, linha, conta=None):
        """Reconcile a line the core way: the suspense line becomes a counterpart
        on ``conta`` in a single ``write`` with ``skip_readonly_check``."""
        linha = linha.sudo()
        _liquidez, suspensa, _outras = linha._seek_for_lines()
        sigla = next(s for s, c in cls.empresas.items() if c == linha.company_id)
        conta = conta or cls.dados[sigla]['default_account_revenue']
        linha.move_id.with_context(skip_readonly_check=True).write({
            'line_ids': [Command.update(suspensa.id, {'account_id': conta.id})],
        })
        return linha.sudo(False)
