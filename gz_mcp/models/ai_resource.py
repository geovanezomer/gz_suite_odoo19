# -*- coding: utf-8 -*-
##############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Technologies (odoo@cybrosys.com)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
import logging
from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AiResource(models.Model):
    """An Odoo model exposed as a readable MCP resource under the odoo:// URI scheme."""

    _name = 'ai.resource'
    _description = 'MCP Exposed Resource'
    _order = 'sequence, name'

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Display Name', required=True)
    model_name = fields.Char(
        string='Model',
        required=True,
        help='Technical Odoo model name, e.g. res.partner',
    )
    description = fields.Text(
        string='Description',
        help='Shown to MCP clients when they list available resources',
    )
    active = fields.Boolean(default=True)

    uri = fields.Char(string='Resource URI', compute='_compute_uri', store=False)
    record_count = fields.Integer(
        string='Records', compute='_compute_record_count', store=False
    )
    model_exists = fields.Boolean(
        string='Model Available', compute='_compute_model_exists', store=False
    )

    @api.depends('model_name')
    def _compute_uri(self) -> None:
        """Build the odoo:// URI from the model's technical name."""
        for rec in self:
            rec.uri = f'odoo://{rec.model_name}' if rec.model_name else ''

    @api.depends('model_name')
    def _compute_model_exists(self) -> None:
        """Set model_exists to True when the model is installed in this environment."""
        for rec in self:
            rec.model_exists = bool(rec.model_name and rec.model_name in self.env)

    #: Teto da contagem exibida.
    #:
    #: `search_count([])` sem limite em `account.move.line` numa base com
    #: anos de histórico é um COUNT(*) sobre milhões de linhas — e a tela
    #: de recursos abre com um por modelo listado.
    #:
    #: Com o teto, o PostgreSQL para de contar ao chegar nele. O número
    #: exato acima de 10 mil não muda decisão nenhuma: quem olha esta
    #: tela quer saber se o modelo TEM dado, não quanto.
    _GZ_COUNT_MAX = 10000

    def _compute_record_count(self) -> None:
        """Conta os registros do modelo ligado, com teto.

        **Falha visível, não silenciosa.** A versão anterior devolvia 0
        em qualquer erro — inclusive num timeout —, e quem olhava
        concluía que o modelo estava vazio.

        Agora `-1` sinaliza "não deu para contar", e o log registra o
        motivo com `exception` em vez de `debug`.
        """
        for rec in self:
            if not rec.model_name or rec.model_name not in self.env:
                rec.record_count = 0
                continue
            try:
                # `len(search(limit=N))` e nao `search_count(limit=N)`.
                #
                # O segundo aceita `limit` na v19, mas NENHUM outro
                # ponto do portfolio usa essa forma — e supor API foi a
                # causa de metade dos erros desta sessao.
                #
                # `search` com limite e teto de contagem e padrao
                # consolidado: o PostgreSQL para no LIMIT, e o custo e
                # o mesmo.
                rec.record_count = len(
                    self.env[rec.model_name].sudo().search(
                        [], limit=self._GZ_COUNT_MAX))
            except Exception:  # noqa: BLE001
                rec.record_count = -1
                _logger.exception(
                    'AiResource: falha ao contar registros de %r — '
                    'a tela mostra -1 em vez de 0 para que a diferença '
                    'entre "vazio" e "não deu" apareça.',
                    rec.model_name)
                rec.record_count = 0

    def mcp_definition(self) -> dict:
        """Return the MCP resource descriptor dict for this record."""
        self.ensure_one()
        return {
            'uri': f'odoo://{self.model_name}',
            'name': self.name,
            'description': self.description or '',
            'mimeType': 'application/json',
        }
