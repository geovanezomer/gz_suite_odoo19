# -*- coding: utf-8 -*-
"""Situação dos pacientes — visão SQL paciente × empresa × área (T8, D3).

Uma linha por paciente, filial e área (médica ou odontológica), só com
consultas FINALIZADAS, e a situação calculada pelas janelas DA FILIAL
(`res.company`), não por uma janela global: "ativo na unidade" se responde
aqui; "ativo no grupo" é o `res.partner.gz_situacao_paciente`.

* `id` = `min(consulta.id)` do grupo — estável entre leituras, ao
  contrário de `row_number()`.
* "Hoje" é a data LOCAL de cada filial (fuso do parceiro da empresa;
  America/Sao_Paulo quando vazio), e a última consulta também é comparada
  pela data local — a mesma conta de
  `res.company._gz_limites_situacao_paciente()`: "em risco depois de N
  meses" = data local da última < hoje − N meses.
* O "agora" entra como parâmetro (`fields.Datetime.now()`), não como
  `now()` do PostgreSQL: o partner e o relatório leem o mesmo relógio.
* `_table_query` (sem VIEW no banco, sem `init()`); `_depends` faz o ORM
  gravar o que está pendente antes de consultar.
* Visão SQL não herda regra da tabela de origem: a regra global de
  empresa está em `security/paciente_rules.xml`.
"""
from odoo import fields, models
from odoo.tools import SQL

from .res_company import FUSO_PADRAO

AREAS = [("medica", "Médica"), ("odonto", "Odontológica")]
SITUACOES = [("ativo", "Ativo"), ("em_risco", "Em risco"),
             ("inativo", "Inativo")]


class GzClinicaRelatorioPaciente(models.Model):
    _name = "gz.clinica.relatorio.paciente"
    _description = "Situação dos pacientes"
    _auto = False
    _rec_name = "paciente_id"
    _order = "ultima_em desc"

    _depends = {
        "gz.clinica.consulta": [
            "paciente_id", "company_id", "is_odontologica", "estado",
            "data_hora", "profissional_id"],
        "res.partner": ["gz_convenio_id", "tem_convenio_ativo", "tz"],
        "res.company": [
            "partner_id", "gz_paciente_risco_meses",
            "gz_paciente_inativo_meses", "gz_paciente_risco_meses_odonto",
            "gz_paciente_inativo_meses_odonto"],
    }

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", readonly=True,
        help="O paciente desta linha.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", readonly=True,
        help="Filial onde o paciente foi atendido.")
    area = fields.Selection(
        AREAS, string="Área", readonly=True,
        help="Médica ou odontológica: cada área tem a sua janela.")
    primeira_em = fields.Datetime(
        string="Primeira consulta", readonly=True,
        help="Primeira consulta finalizada nesta filial e área.")
    ultima_em = fields.Datetime(
        string="Última consulta", readonly=True,
        help="Última consulta finalizada nesta filial e área.")
    qtd_atendimentos = fields.Integer(
        string="Atendimentos", readonly=True,
        help="Consultas finalizadas nesta filial e área.")
    profissional_ultimo_id = fields.Many2one(
        "hr.employee", string="Último profissional", readonly=True,
        help="Quem atendeu a última consulta.")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", readonly=True,
        help="Convênio do paciente. Vazio = particular.")
    associado_ativo = fields.Boolean(
        string="Associado ativo", readonly=True,
        help="Tem vínculo ativo com o convênio — diferente de paciente "
             "ativo, que é ter sido atendido na janela.")
    dias_desde_ultima = fields.Integer(
        string="Dias desde a última", readonly=True, aggregator="avg",
        help="Dias entre a última consulta e hoje.")
    situacao = fields.Selection(
        SITUACOES, string="Situação", readonly=True,
        help="Ativo, em risco ou inativo, pelas janelas da filial.")

    @property
    def _table_query(self):
        return SQL(
            """
            WITH grupo AS (
                SELECT min(c.id) AS id,
                       c.paciente_id,
                       c.company_id,
                       CASE WHEN c.is_odontologica THEN 'odonto'
                            ELSE 'medica' END AS area,
                       min(c.data_hora) AS primeira_em,
                       max(c.data_hora) AS ultima_em,
                       count(*) AS qtd_atendimentos,
                       (array_agg(c.profissional_id
                                  ORDER BY c.data_hora DESC, c.id DESC))[1]
                           AS profissional_ultimo_id
                  FROM gz_clinica_consulta c
                 WHERE c.estado = 'finalizada'
                   AND c.paciente_id IS NOT NULL
                 GROUP BY c.paciente_id, c.company_id,
                          CASE WHEN c.is_odontologica THEN 'odonto'
                               ELSE 'medica' END
            ), datas AS (
                SELECT g.*,
                       p.gz_convenio_id AS convenio_id,
                       COALESCE(p.tem_convenio_ativo, FALSE)
                           AS associado_ativo,
                       ((%(agora)s::timestamp AT TIME ZONE 'UTC')
                            AT TIME ZONE f.fuso)::date AS hoje,
                       ((g.ultima_em AT TIME ZONE 'UTC')
                            AT TIME ZONE f.fuso)::date AS ultima_local,
                       CASE g.area
                            WHEN 'odonto' THEN COALESCE(
                                co.gz_paciente_risco_meses_odonto, 3)
                            ELSE COALESCE(co.gz_paciente_risco_meses, 6)
                       END AS risco_meses,
                       CASE g.area
                            WHEN 'odonto' THEN COALESCE(
                                co.gz_paciente_inativo_meses_odonto, 6)
                            ELSE COALESCE(co.gz_paciente_inativo_meses, 12)
                       END AS inativo_meses
                  FROM grupo g
                  JOIN res_partner p ON p.id = g.paciente_id
                  JOIN res_company co ON co.id = g.company_id
                  LEFT JOIN res_partner cp ON cp.id = co.partner_id
                 CROSS JOIN LATERAL (
                       SELECT COALESCE(NULLIF(cp.tz, ''), %(fuso)s) AS fuso
                 ) f
            )
            SELECT d.id, d.paciente_id, d.company_id, d.area,
                   d.primeira_em, d.ultima_em, d.qtd_atendimentos,
                   d.profissional_ultimo_id, d.convenio_id,
                   d.associado_ativo,
                   (d.hoje - d.ultima_local) AS dias_desde_ultima,
                   CASE
                       WHEN d.ultima_local >= (d.hoje - make_interval(
                                months => d.risco_meses))::date
                           THEN 'ativo'
                       WHEN d.ultima_local >= (d.hoje - make_interval(
                                months => d.inativo_meses))::date
                           THEN 'em_risco'
                       ELSE 'inativo'
                   END AS situacao
              FROM datas d
            """,
            agora=fields.Datetime.now(), fuso=FUSO_PADRAO)
