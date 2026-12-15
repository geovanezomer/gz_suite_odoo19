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
import hashlib
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class AiConsent(models.Model):
    """Consent request raised when a tool marked require_user_consent is invoked."""

    _name = 'ai.consent'
    _description = 'AI Tool Consent'
    _order = 'create_date desc'

    name = fields.Char(compute='_compute_name', store=True)
    tool_id = fields.Many2one(
        'ai.tool', string='Tool', required=True, ondelete='cascade'
    )
    user_id = fields.Many2one(
        'res.users',
        string='Requested By',
        required=True,
        default=lambda self: self.env.user,
    )
    state = fields.Selection([
        ('pending', 'Pending'),
        ('granted', 'Granted'),
        ('denied', 'Denied'),
        # Consumido pela execução que ele autorizou. Antes o registro
        # voltava a "pending" e o histórico se perdia — não havia como
        # saber o que tinha sido aprovado e executado.
        ('used', 'Utilizado'),
    ], default='pending', required=True)
    # O QUE foi aprovado (22/09/2026). Sem isto, "concedido" liberava a
    # PRÓXIMA chamada da ferramenta, com quaisquer argumentos: aprovar a
    # edição do lançamento 5163 liberava editar qualquer outro.
    fingerprint = fields.Char(
        string='Impressão da operação', index=True, readonly=True,
        help="'plano:<token>' nas ferramentas de duas fases; hash dos "
             "argumentos nas demais. O consentimento só vale para esta "
             "impressão.")
    plano_token = fields.Char(string='Plano', index=True, readonly=True)
    used_at = fields.Datetime(string='Utilizado em', readonly=True)
    request_payload = fields.Text(string='Request Details (JSON)')
    response_metadata = fields.Text(string='Response Metadata')

    @api.depends('tool_id', 'user_id')
    def _compute_name(self) -> None:
        """Compute a human-readable name combining the tool and requesting user."""
        for rec in self:
            rec.name = _('Consent for %s (%s)') % (rec.tool_id.name, rec.user_id.name)

    def _check_approver_group(self) -> None:
        """
        Raise an AccessError if the current user is not a Consent Approver.

        This guard is called before every state transition so that only
        authorised users can grant or deny consent requests.
        """
        if not self.env.user.has_group('gz_mcp.group_mcp_consent_approver'):
            raise AccessError(
                _("Only users in the 'Consent Approver' group can grant or deny consent requests.")
            )

    def action_grant(self) -> None:
        """Grant this consent request, allowing the AI tool to proceed."""
        self._check_approver_group()
        self.filtered(lambda c: c.state == 'pending').write(
            {'state': 'granted'})

    # ------------------------------------------------------------------
    # Consentimento POR OPERAÇÃO (22/09/2026)
    # ------------------------------------------------------------------
    @api.model
    def _gz_impressao(self, arguments):
        """Hash estável dos argumentos: mesma chamada, mesma impressão."""
        base = {k: v for k, v in (arguments or {}).items() if k != 'token'}
        texto = json.dumps(base, sort_keys=True, default=str)
        return hashlib.sha256(texto.encode('utf-8')).hexdigest()

    @api.model
    def _gz_payload(self, arguments, token):
        """O que o aprovador lê: o resumo do plano, ou os argumentos."""
        dados = {'argumentos': arguments}
        if token and 'gz.mcp.plano' in self.env:
            plano = self.env['gz.mcp.plano'].sudo().search(
                [('token', '=', token)], limit=1)
            if plano:
                dados = {'plano': plano.resumo, 'operacao': plano.operacao,
                         'registros': plano.quantidade,
                         'empresa': plano.company_id.display_name}
        return json.dumps(dados, indent=2, ensure_ascii=False, default=str)

    @api.model
    def gz_exigir(self, tool, user, arguments):
        """Barra a execução sem consentimento PARA ESTA OPERAÇÃO.

        Três regras, cada uma corrigindo um defeito do desenho herdado:

        * **Planejar é livre.** Ferramenta de duas fases (tem `token` no
          esquema) chamada sem token só planeja e não grava. Exigir
          aprovação ali fazia cada operação custar duas — uma para
          planejar, outra para aplicar — sem proteger nada.
        * **Aplicar exige aprovação presa ao plano.** O aprovador vê o
          resumo do plano, e o consentimento só vale para aquele token.
          Uma aprovação, uma operação.
        * **Uma fase: presa aos argumentos.** O consentimento vale para
          a chamada exatamente como foi pedida. Argumento diferente é
          pedido novo — inclusive depois de uma negativa, que antes
          bloqueava a ferramenta para sempre.
        """
        arguments = arguments or {}
        try:
            props = (json.loads(tool.input_schema or '{}') or {}).get(
                'properties') or {}
        except ValueError:
            props = {}
        token = arguments.get('token')
        if 'token' in props and not token:
            return
        chave = ('plano:%s' % token) if token else \
            self._gz_impressao(arguments)
        Consent = self.sudo()
        pedido = Consent.search([
            ('tool_id', '=', tool.id), ('user_id', '=', user.id),
            ('fingerprint', '=', chave),
            ('state', 'in', ('pending', 'granted', 'denied')),
        ], order='id desc', limit=1)
        if not pedido:
            Consent.create({
                'tool_id': tool.id, 'user_id': user.id, 'state': 'pending',
                'fingerprint': chave, 'plano_token': token or False,
                'request_payload': self._gz_payload(arguments, token),
            })
            raise UserError(_(
                "A ferramenta '%s' exige aprovação para esta operação. O "
                "pedido foi criado em MCP Gateway > Consentimentos; depois "
                "de aprovado, repita a MESMA chamada.") % tool.name)
        if pedido.state == 'pending':
            raise UserError(_(
                "A aprovação desta operação de '%s' ainda está pendente. "
                "Aprove em MCP Gateway > Consentimentos e repita a mesma "
                "chamada.") % tool.name)
        if pedido.state == 'denied':
            raise UserError(_(
                "Esta operação de '%s' foi negada pelo aprovador. Uma "
                "operação diferente abre pedido novo.") % tool.name)
        pedido.write({'state': 'used', 'used_at': fields.Datetime.now()})

    def action_deny(self) -> None:
        """Deny this consent request, blocking the AI tool from executing."""
        self._check_approver_group()
        self.filtered(lambda c: c.state == 'pending').write(
            {'state': 'denied'})
