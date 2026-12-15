# -*- coding: utf-8 -*-
# Copyright (C) NexGen Solutions
from odoo import api, fields, models

class AccessManagementGroup(models.Model):
    _name = 'access.management.group'
    _description = 'Access Management Custom Group'
    _order = 'name'
    
    name = fields.Char(string='Group Name', required=True)
    user_ids = fields.Many2many(
        'res.users',
        'access_management_group_res_users_rel',
        'access_management_group_id', 'res_users_id',
        string='Users', domain=[('share', '=', False)])
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
