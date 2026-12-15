import logging
import re
from datetime import timedelta
from odoo import models, fields, api

_logger = logging.getLogger(__name__)


class WlLead(models.Model):
    _name = 'wl.lead'
    _description = 'Lead — Membro do Grupo WhatsApp'
    _order = 'joined_at desc'
    _inherit = ['mail.thread']

    # ── Identificação ──────────────────────────────────────────────────────
    name      = fields.Char(string='Nome', default='Desconhecido')
    phone     = fields.Char(string='Telefone', required=True, index=True)
    group_id  = fields.Many2one('wl.group', string='Grupo',
                                 ondelete='set null', index=True)

    # ── Rastreamento ───────────────────────────────────────────────────────
    state = fields.Selection([
        ('active',  '🟢 Ativo'),
        ('exited',  '🔴 Saiu'),
        ('removed', '⛔ Removido'),
        ('blocked', '🚫 Bloqueado'),
    ], default='active', string='Status', tracking=True)

    joined_at   = fields.Datetime(string='Entrou em')
    exited_at   = fields.Datetime(string='Saiu em')
    last_inbound_at = fields.Datetime(
        string='Última mensagem recebida dele',
        help='Atualizado sempre que esse telefone manda uma mensagem '
             '(grupo ou direta). Usado para saber se ainda está dentro '
             'da janela de 24h da Meta Cloud API para texto livre.',
    )
    entry_count = fields.Integer(
        string='Tentativas de entrada',
        default=1,
        help='Número de vezes que o lead clicou no link.',
    )

    # ── UTM / origem ───────────────────────────────────────────────────────
    utm_source   = fields.Char(string='UTM Source')
    utm_medium   = fields.Char(string='UTM Medium')
    utm_campaign = fields.Char(string='UTM Campaign')
    referrer     = fields.Char(string='Referrer')

    # ── CRM (Fase 2) ───────────────────────────────────────────────────────
    partner_id = fields.Many2one('res.partner', string='Contato CRM')
    crm_lead_id = fields.Many2one(
        'crm.lead', string='Oportunidade CRM', ondelete='set null', index=True,
    )
    # crm_lead_id = fields.Many2one('crm.lead')  # Fase 2

    # ── Normalização/validação de telefone (reutilizado por listas de
    #    destinatários, campanhas e qualquer parte que receba número
    #    digitado por humano) ───────────────────────────────────────────
    @api.model
    def normalize_phone(self, phone):
        """Normaliza telefone para comparação consistente com WhatsApp.

        Regra usada:
        - Remove caracteres não numéricos
        - Remove prefixo internacional 00
        - Para números brasileiros sem DDI (10/11 dígitos), prefixa 55
        """
        digits = re.sub(r'\D+', '', (phone or ''))
        if not digits:
            return False

        if digits.startswith('00') and len(digits) > 2:
            digits = digits[2:]

        if len(digits) in (10, 11):
            digits = f'55{digits}'

        return digits

    @api.model
    def is_probable_whatsapp_phone(self, phone):
        """Valida formato esperado de número WhatsApp para evitar
        confundir com outros identificadores (ex: LID de grupo)."""
        normalized = self.normalize_phone(phone)
        if not normalized:
            return False
        if normalized.startswith('55') and len(normalized) in (12, 13):
            return True
        return 10 <= len(normalized) <= 15

    @api.model
    def touch_inbound(self, phone):
        """Registra que este telefone acabou de mandar uma mensagem —
        atualiza (ou cria) o wl.lead correspondente. Chamado pelo
        webhook em toda mensagem recebida, grupo ou direta."""
        normalized = self.normalize_phone(phone)
        if not normalized:
            return False
        now = fields.Datetime.now()
        lead = self.search([('phone', '=', normalized)], limit=1)
        if lead:
            lead.write({'last_inbound_at': now})
        else:
            lead = self.create({
                'name': normalized,
                'phone': normalized,
                'last_inbound_at': now,
            })
        return lead

    @api.model
    def is_within_24h_window(self, phone):
        """Verifica se ainda estamos dentro da janela de 24h da Meta
        Cloud API para mensagem de texto livre (a partir da última
        mensagem recebida DELE). Sempre True para números sem nenhum
        registro — assume-se que o primeiro contato pode ser texto
        livre (é a própria empresa iniciando; a regra de 24h só some
        depois de já ter havido uma troca)."""
        normalized = self.normalize_phone(phone)
        if not normalized:
            return True
        lead = self.search([('phone', '=', normalized)], limit=1)
        if not lead or not lead.last_inbound_at:
            return True
        return (fields.Datetime.now() - lead.last_inbound_at) < timedelta(hours=24)

    # ── Ações ──────────────────────────────────────────────────────────────
    def action_mark_exited(self):
        self.write({'state': 'exited', 'exited_at': fields.Datetime.now()})
        for rec in self:
            if rec.group_id:
                rec.group_id._recompute_state()

    def action_mark_removed(self):
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_mark_removed", self.env.uid)
        self.write({'state': 'removed', 'exited_at': fields.Datetime.now()})

    def action_create_partner(self):
        """Cria ou vincula contato no CRM."""
        self.ensure_one()
        if self.partner_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'res.partner',
                'res_id': self.partner_id.id,
                'view_mode': 'form',
            }
        partner = self.env['res.partner'].search([
            ('phone', '=', self.phone)
        ], limit=1)
        if not partner:
            partner = self.env['res.partner'].create({
                'name':  self.name,
                'phone': self.phone,
            })
        self.write({'partner_id': partner.id})
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'res.partner',
            'res_id': partner.id,
            'view_mode': 'form',
        }

    # ── Exportação ─────────────────────────────────────────────────────────
    @api.model
    def export_phones_for_group(self, group_id):
        """Retorna lista de telefones ativos de um grupo."""
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "export_phones_for_group", self.env.uid)
        leads = self.search([
            ('group_id', '=', group_id),
            ('state', '=', 'active'),
        ])
        return [l.phone for l in leads]
