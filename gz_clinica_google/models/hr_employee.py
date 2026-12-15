# -*- coding: utf-8 -*-
"""Ficha do profissional: Google conectado e filial do usuário (tarefa T7).

* `gz_google_conectado` — o usuário do profissional autorizou o Google no
  próprio Calendário (`res.users.is_google_calendar_synced()`,
  `google_calendar/models/res_users.py:159`). O OAuth é por usuário
  (`controllers/main.py:38-43`).
* `gz_google_empresa_ok` — o usuário tem a filial do profissional. O
  envio ao Google roda depois do commit com o usuário do profissional e a
  filial da consulta (`google_sync.py:28-50`); sem a filial no usuário o
  envio falha em silêncio (`environments.py:266-271`), e a cópia não
  chega ao Google.

Não armazenados: nada a espelhar no `hr.employee.public` (o que exige o
espelho é campo pré-carregável, `hr/models/hr_employee.py:1169`).
"""
from odoo import api, fields, models


class HrEmployeeGoogle(models.Model):
    _inherit = "hr.employee"

    gz_google_conectado = fields.Boolean(
        string="Google Agenda conectado", compute="_compute_gz_google",
        help="O usuário deste profissional conectou o Google Agenda no "
             "próprio Calendário do Odoo. A cópia das consultas vai ao "
             "Google como \"Ocupado\": sem paciente, sem participantes e "
             "sem Meet.")
    gz_google_empresa_ok = fields.Boolean(
        string="Usuário com acesso à filial", compute="_compute_gz_google",
        help="O usuário deste profissional tem acesso à filial dele. Sem "
             "isso, a cópia das consultas não consegue ir ao Google.")

    @api.depends("user_id", "company_id")
    def _compute_gz_google(self):
        for funcionario in self:
            usuario = funcionario.user_id.sudo()
            funcionario.gz_google_conectado = bool(
                usuario and usuario.is_google_calendar_synced())
            funcionario.gz_google_empresa_ok = (
                not usuario or not funcionario.company_id
                or funcionario.company_id in usuario.company_ids)
