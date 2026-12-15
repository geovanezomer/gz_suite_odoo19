# -*- coding: utf-8 -*-
# Copyright (C) NexGen Solutions
from odoo import api, fields, models, _
from odoo.exceptions import UserError
import datetime

class AccessRequest(models.Model):
    _name = 'access.request'
    _description = 'Access Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc'

    name = fields.Char(string='Reference', required=True, copy=False, readonly=True, default=lambda self: _('New'))
    user_id = fields.Many2one('res.users', string='Requested By', required=True, default=lambda self: self.env.user, tracking=True, domain=[('share', '=', False)])
    role_id = fields.Many2one('access.role', string='Requested Role', tracking=True)
    profile_id = fields.Many2one('access.management', string='Requested Profile', tracking=True)
    
    request_reason = fields.Text(string='Reason for Request', required=True, tracking=True)
    date_from = fields.Date(string='Requested From', default=fields.Date.context_today)
    date_to = fields.Date(string='Requested Until')
    
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('expired', 'Expired'),
        ('revoked', 'Revoked')
    ], string='Status', default='draft', tracking=True, required=True)
    
    approver_id = fields.Many2one('res.users', string='Approved/Rejected By', tracking=True, domain=[('share', '=', False)])
    rejection_reason = fields.Text(string='Rejection Reason', tracking=True)

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        from odoo.exceptions import ValidationError
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_to < rec.date_from:
                raise ValidationError("Invalid validity period: 'Requested Until' date must be greater than or equal to 'Requested From' date.")

    @api.constrains('role_id', 'profile_id')
    def _check_role_or_profile(self):
        from odoo.exceptions import ValidationError
        for rec in self:
            if not rec.role_id and not rec.profile_id:
                raise ValidationError("You must select either a Requested Role or a Requested Profile.")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('access.request') or _('New')
        return super().create(vals_list)

    def action_submit(self):
        for req in self:
            req.state = 'submitted'
            # Create activity for admin and send emails
            users = self.env.ref('access_management_ai.group_access_manager').user_ids
            
            # 1. Notify Requester
            req.message_post(body=_("Your access request has been submitted successfully."))
            requester_template = self.env.ref('access_management_ai.mail_template_access_submitted_requester', raise_if_not_found=False)
            if requester_template:
                requester_template.send_mail(req.id, force_send=True)
                
            # 2. Notify Approvers and create activities
            approver_template = self.env.ref('access_management_ai.mail_template_access_submitted_approver', raise_if_not_found=False)
            for user in users:
                req.activity_schedule(
                    'mail.mail_activity_data_todo',
                    user_id=user.id,
                    note=f"Review access request {req.name} from {req.user_id.name}"
                )
                if approver_template and user.email_formatted:
                    approver_template.with_context(approver_email=user.email_formatted).send_mail(req.id, force_send=True)
        return True

    def action_approve(self):
        for req in self:
            req.state = 'approved'
            req.approver_id = self.env.user.id
            
            # Grant access
            if req.role_id:
                self.env['access.role.line'].create({
                    'role_id': req.role_id.id,
                    'user_id': req.user_id.id,
                    'date_from': req.date_from,
                    'date_to': req.date_to,
                    'audit_reason': f"Approved Request: {req.name}"
                })
            if req.profile_id:
                req.profile_id.write({
                    'user_ids': [(4, req.user_id.id)],
                    'audit_reason': f"Approved Request: {req.name}"
                })
            
            # Notify user
            req.message_post(body=_("Your access request has been approved."))
            template = self.env.ref('access_management_ai.mail_template_access_approved', raise_if_not_found=False)
            if template:
                template.send_mail(req.id, force_send=True)
                
            # Clear activities
            req.activity_unlink(['mail.mail_activity_data_todo'])
        return True

    def action_reject(self):
        return {
            'name': _('Reject Access Request'),
            'type': 'ir.actions.act_window',
            'res_model': 'access.request.reject',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_request_id': self.id}
        }

    def action_revoke(self):
        for req in self:
            req.state = 'revoked'
            
            # Revoke access
            if req.role_id:
                lines = self.env['access.role.line'].search([
                    ('role_id', '=', req.role_id.id),
                    ('user_id', '=', req.user_id.id)
                ])
                lines.with_context(audit_reason=f"Revoked via Request: {req.name}").unlink()
            if req.profile_id:
                req.profile_id.with_context(audit_reason=f"Revoked via Request: {req.name}").write({
                    'user_ids': [(3, req.user_id.id)]
                })
                
            # Notify user
            req.message_post(body=_("Your access has been revoked."))
            template = self.env.ref('access_management_ai.mail_template_access_revoked', raise_if_not_found=False)
            if template:
                template.send_mail(req.id, force_send=True)
        return True

    @api.model
    def _cron_check_expiring_access(self):
        today = fields.Date.context_today(self)
        
        # 1. Reminders: Find active requests that expire in exactly 2 days, 1 day, or today
        two_days = today + datetime.timedelta(days=2)
        one_day = today + datetime.timedelta(days=1)
        
        reminders = self.search([
            ('state', '=', 'approved'), 
            ('date_to', 'in', [two_days, one_day, today])
        ])
        
        reminder_template = self.env.ref('access_management_ai.mail_template_access_reminder', raise_if_not_found=False)
        for req in reminders:
            days_left = (req.date_to - today).days
            if days_left == 0:
                msg = _("Your access will expire today.")
            elif days_left == 1:
                msg = _("Your access will expire in 1 day.")
            else:
                msg = _("Your access will expire in 2 days.")
                
            req.message_post(body=msg)
            if reminder_template:
                reminder_template.send_mail(req.id, force_send=True)
                
        # 2. Expirations: Find active requests that have expired yesterday or earlier
        expired = self.search([('state', '=', 'approved'), ('date_to', '<', today)])
        for req in expired:
            req.state = 'expired'
            if req.role_id:
                lines = self.env['access.role.line'].search([
                    ('role_id', '=', req.role_id.id),
                    ('user_id', '=', req.user_id.id)
                ])
                lines.with_context(audit_reason=f"Expired Request: {req.name}").unlink()
            if req.profile_id:
                req.profile_id.with_context(audit_reason=f"Expired Request: {req.name}").write({
                    'user_ids': [(3, req.user_id.id)]
                })
            req.message_post(body=_("Your access has expired."))
            expired_template = self.env.ref('access_management_ai.mail_template_access_expired', raise_if_not_found=False)
            if expired_template:
                expired_template.send_mail(req.id, force_send=True)

class AccessRequestReject(models.TransientModel):
    _name = 'access.request.reject'
    _description = 'Access Request Reject Wizard'

    request_id = fields.Many2one('access.request', required=True)
    reason = fields.Text('Rejection Reason', required=True)

    def action_reject(self):
        self.request_id.state = 'rejected'
        self.request_id.approver_id = self.env.user.id
        self.request_id.rejection_reason = self.reason
        
        # Notify user
        self.request_id.message_post(body=_("Your access request was rejected. Reason: %s", self.reason))
        template = self.env.ref('access_management_ai.mail_template_access_rejected', raise_if_not_found=False)
        if template:
            template.send_mail(self.request_id.id, force_send=True)
            
        self.request_id.activity_unlink(['mail.mail_activity_data_todo'])
