# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .ir_http import MAXIMO_MINUTOS, MINIMO_MINUTOS, PADRAO_MINUTOS, PARAMETRO


class ResConfigSettingsRecepcao(models.TransientModel):
    _inherit = "res.config.settings"

    gz_rc_ligada = fields.Boolean(related="company_id.gz_rc_ligada", readonly=False)
    gz_rc_dica_conferir = fields.Text(related="company_id.gz_rc_dica_conferir", readonly=False)
    gz_rc_dica_esperando = fields.Text(related="company_id.gz_rc_dica_esperando", readonly=False)
    gz_rc_dica_ligar = fields.Text(related="company_id.gz_rc_dica_ligar", readonly=False)
    gz_rc_dica_resolvidos = fields.Text(related="company_id.gz_rc_dica_resolvidos", readonly=False)
    gz_rc_dica_conferencia = fields.Text(related="company_id.gz_rc_dica_conferencia",
                                         readonly=False)
    gz_rc_dica_relatorio = fields.Text(related="company_id.gz_rc_dica_relatorio", readonly=False)
    gz_rc_dica_contrato = fields.Text(related="company_id.gz_rc_dica_contrato", readonly=False)
    gz_rc_dica_auditoria = fields.Text(related="company_id.gz_rc_dica_auditoria",
                                         readonly=False)
    gz_rc_whatsapp_texto = fields.Text(related="company_id.gz_rc_whatsapp_texto", readonly=False)
    gz_rc_links_desligados = fields.Boolean(related="company_id.gz_rc_links_desligados",
                                            readonly=False)
    gz_rc_inatividade_minutos = fields.Integer(
        "Fechar a sessão depois de (minutos sem uso)", config_parameter=PARAMETRO,
        default=PADRAO_MINUTOS,
        help="Vale só para quem tem a Gestão de Contratos (as cinco unidades). Entre %d e %d "
             "minutos." % (MINIMO_MINUTOS, MAXIMO_MINUTOS))

    @api.constrains("gz_rc_inatividade_minutos")
    def _check_gz_rc_inatividade(self):
        for config in self:
            if not MINIMO_MINUTOS <= config.gz_rc_inatividade_minutos <= MAXIMO_MINUTOS:
                raise ValidationError(self.env._(
                    "O tempo sem uso da Gestão de Contratos vai de %(a)s a %(b)s minutos.",
                    a=MINIMO_MINUTOS, b=MAXIMO_MINUTOS))
