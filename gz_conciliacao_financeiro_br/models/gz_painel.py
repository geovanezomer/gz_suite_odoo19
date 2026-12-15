# -*- coding: utf-8 -*-
from odoo import _, models

from ._redirecionar import XMLID_CONCILIAR

#: Lines that are the operator's work: to reconcile, or waiting for the intercompany pair.
ESTADOS_FILA = ('pendente', 'aguardando_par')


class GzPainelFinanceiro(models.AbstractModel):
    _inherit = 'gz.painel.financeiro'

    def _gz_a_conciliar(self, empresas):
        """Dashboard counter = the new workspace's queue (``gzc_estado``)."""
        return self.env['account.bank.statement.line'].sudo().search_count([
            ('company_id', 'in', empresas),
            ('gzc_estado', 'in', ESTADOS_FILA),
        ])


class GzPendenciasFinanceiro(models.AbstractModel):
    _inherit = 'gz.pendencias.financeiro'

    def _gz_extrato_pendente(self, empresas, hoje, limite=10):
        """Same block as gz_financeiro_br, read from ``gzc_estado``, opening the new workspace."""
        Linha = self.env['account.bank.statement.line'].sudo()
        dominio = [('company_id', 'in', empresas), ('gzc_estado', 'in', ESTADOS_FILA)]
        total = Linha.search_count(dominio)
        if not total:
            return None
        registros = Linha.search(dominio, order='date, id', limit=limite)
        return {
            'codigo': 'extrato',
            'titulo': _("Linhas de extrato a conciliar"),
            'explicacao': _(
                "Importadas do banco e ainda sem contrapartida. Enquanto "
                "houver linha aqui, o saldo contábil não bate com o do "
                "banco."),
            'quantidade': total,
            'acao': XMLID_CONCILIAR,
            'itens': [self._gz_item(
                linha, linha.date or hoje, hoje,
                titulo=(linha.payment_ref or _("(sem histórico)"))[:60],
                detalhe=linha.journal_id.name or "",
                valor=abs(float(linha.amount or 0)),
            ) for linha in registros],
        }

    def _gz_extrato_esquecido(self, empresas, hoje, limite=10):
        bloco = super()._gz_extrato_esquecido(empresas, hoje, limite=limite)
        if bloco:
            bloco['acao'] = XMLID_CONCILIAR
        return bloco
