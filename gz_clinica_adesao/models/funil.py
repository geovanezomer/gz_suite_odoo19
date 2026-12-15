# -*- coding: utf-8 -*-
"""O funil do autoatendimento: onde a pessoa desiste.

Uma linha por solicitação e por ETAPA que ela alcançou: iniciou (informou
o CPF ou abriu o link), confirmou (código ou link), enviou, concluiu
(assinou). Gráfico e tabela mostram a queda de uma etapa para a outra —
e é aí que se otimiza.
"""
from odoo import fields, models, tools

ETAPAS = [("1", "1. Iniciou"), ("2", "2. Confirmou o código ou abriu o link"),
          ("3", "3. Enviou os dependentes"), ("4", "4. Assinou o termo"),
          ("5", "5. Aprovado pela equipe")]


class GzClinicaAdesaoFunil(models.Model):
    _name = "gz.clinica.adesao.funil"
    _description = "Funil do autoatendimento"
    _auto = False
    _order = "data desc, etapa"

    data = fields.Date("Data", readonly=True)
    etapa = fields.Selection(ETAPAS, readonly=True)
    company_id = fields.Many2one("res.company", "Unidade", readonly=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True)
    pelo_link = fields.Boolean("Pelo link pessoal", readonly=True)
    quantidade = fields.Integer("Pessoas", readonly=True, aggregator="sum")

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                SELECT row_number() OVER () AS id, e.* FROM (
                    SELECT a.create_date::date AS data, '1'::varchar AS etapa,
                           a.company_id, a.convenio_id, (a.convite_id IS NOT NULL) AS pelo_link,
                           1 AS quantidade
                      FROM gz_clinica_adesao a
                    UNION ALL
                    SELECT a.create_date::date, '2', a.company_id, a.convenio_id,
                           (a.convite_id IS NOT NULL), 1
                      FROM gz_clinica_adesao a WHERE a.identificada_em IS NOT NULL
                    UNION ALL
                    SELECT a.create_date::date, '3', a.company_id, a.convenio_id,
                           (a.convite_id IS NOT NULL), 1
                      FROM gz_clinica_adesao a WHERE a.enviada_em IS NOT NULL
                    UNION ALL
                    SELECT a.create_date::date, '4', a.company_id, a.convenio_id,
                           (a.convite_id IS NOT NULL), 1
                      FROM gz_clinica_adesao a JOIN gz_contrato c ON c.id = a.contrato_id
                     WHERE c.estado = 'assinado'
                    UNION ALL
                    SELECT a.create_date::date, '5', a.company_id, a.convenio_id,
                           (a.convite_id IS NOT NULL), 1
                      FROM gz_clinica_adesao a WHERE a.estado = 'concluida'
                ) e
            )""" % self._table)
