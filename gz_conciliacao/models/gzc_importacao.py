# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class GzcImportacao(models.Model):
    """One imported bank file (OFX/CSV): audit trail of the import (decisao_admin §2.2, D9).

    Written by ``services/importador.py`` (T7). Never deleted: undoing an
    import sets ``estado='desfeita'``; the unique index on
    ``(journal_id, sha256)`` only covers live imports, so a file can be
    imported again after its import was undone.
    """
    _name = 'gzc.importacao'
    _description = 'Bank statement file import'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'
    _check_company_auto = True
    _rec_name = 'nome_arquivo'

    journal_id = fields.Many2one(
        'account.journal', string='Journal', required=True, check_company=True,
        domain="[('type', 'in', ('bank', 'cash', 'credit'))]", index=True)
    company_id = fields.Many2one(
        'res.company', string='Company', related='journal_id.company_id',
        store=True, precompute=True, index=True, required=True)
    currency_id = fields.Many2one(
        'res.currency', string='Currency', compute='_compute_currency_id')
    statement_id = fields.Many2one(
        'account.bank.statement', string='Statement', ondelete='set null',
        check_company=True, index='btree_not_null')
    attachment_id = fields.Many2one('ir.attachment', string='File', ondelete='set null')
    nome_arquivo = fields.Char(string='File name', required=True)
    sha256 = fields.Char(string='SHA-256', size=64, required=True, copy=False)
    formato = fields.Selection(
        [('ofx', 'OFX'), ('csv', 'CSV'), ('legado', 'Legacy')],
        string='Format', required=True)
    data_inicio = fields.Date(string='From')
    data_fim = fields.Date(string='To')
    saldo_inicial_arquivo = fields.Monetary(string='Opening balance (file)',
                                            currency_field='currency_id')
    saldo_final_arquivo = fields.Monetary(string='Closing balance (file)',
                                          currency_field='currency_id')
    n_arquivo = fields.Integer(string='Transactions in file')
    n_novas = fields.Integer(string='Imported')
    n_dup_fitid = fields.Integer(string='Duplicates (FITID)')
    n_dup_chave = fields.Integer(string='Duplicates (date + amount)')
    n_forcadas = fields.Integer(string='Imported anyway')
    forcadas_json = fields.Json(string='Forced transactions', copy=False)
    n_ignoradas = fields.Integer(
        string='Rows skipped with errors',
        help="CSV rows with errors the user explicitly chose to skip at import time.")
    avisos_json = fields.Json(string='Warnings', copy=False)
    user_id = fields.Many2one('res.users', string='Imported by', required=True,
                              default=lambda self: self.env.user)
    estado = fields.Selection(
        [('importada', 'Imported'), ('desfeita', 'Undone')],
        string='Status', required=True, default='importada', tracking=True)
    linha_ids = fields.One2many(
        'account.bank.statement.line', 'gzc_importacao_id', string='Statement lines')
    n_linhas = fields.Integer(string='Lines', compute='_compute_n_linhas')

    _sha256_unico = models.UniqueIndex(
        "(journal_id, sha256) WHERE estado = 'importada'",
        "This file was already imported into this journal. Undo the previous import "
        "first if you really need to import it again.",
    )
    _company_create_idx = models.Index("(company_id, create_date)")

    @api.depends('journal_id.currency_id', 'company_id.currency_id')
    def _compute_currency_id(self):
        for imp in self:
            imp.currency_id = imp.journal_id.currency_id or imp.company_id.currency_id

    @api.depends('linha_ids')
    def _compute_n_linhas(self):
        dados = dict(self.env['account.bank.statement.line']._read_group(
            [('gzc_importacao_id', 'in', self.ids)], ['gzc_importacao_id'], ['__count']))
        for imp in self:
            imp.n_linhas = dados.get(imp, 0)

    @api.model
    def _cron_gzc_limpar_temporarios(self, limite=1000):
        """Daily job: delete expired preview files (T7, decisao_admin §2.4).

        A preview stores the uploaded file as an ``ir.attachment`` with
        ``res_model='gzc.importacao'`` and ``res_id=0`` (the import token).
        Importing links it to the import record; what is still unlinked
        after the token validity is garbage.
        """
        from odoo.addons.gz_conciliacao.services import importador
        limite_data = fields.Datetime.now() - importador.VALIDADE_TOKEN
        Anexo = self.env['ir.attachment'].sudo()
        dominio = [('res_model', '=', self._name), ('res_id', 'in', [0, False]),
                   ('name', '=like', importador.PREFIXO_TEMPORARIO + '%'),
                   ('create_date', '<', limite_data)]
        apagar = Anexo.search(dominio, limit=limite)
        n = len(apagar)
        apagar.unlink()
        return n

    @api.ondelete(at_uninstall=False)
    def _unlink_nunca(self):
        raise UserError(self.env._(
            "Imports are an audit trail and cannot be deleted. "
            "Use 'Undo import' to remove the imported lines instead."))
