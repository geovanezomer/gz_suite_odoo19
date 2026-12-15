# -*- coding: utf-8 -*-
"""Indicadores de atendimento — visão SQL, uma linha por consulta (T10).

Taxas como média de 100/0, com NULL fora do universo (decisão D7): o
`AVG` do SQL ignora a linha vazia, e por isso a falta de uma consulta
futura ou cancelada não entra no denominador. Um inteiro gravado na
consulta não serviria — o Odoo grava 0 para vazio
(`odoo/orm/fields_numeric.py`, `Integer.convert_to_column`), e a média
mentiria.

Padrão do Odoo 19 (`account/report/account_invoice_report.py`):
`_auto = False`, `_table_query` como propriedade que devolve `SQL` (o ORM
a injeta como subconsulta no FROM; não há VIEW no banco, nem `init()`) e
`_depends`, para o ORM gravar o que está pendente antes de consultar.

**Visão SQL não herda regra da tabela de origem.** As regras deste
modelo ficam em `security/relatorios_rules.xml`: global por empresa,
médico/dentista só o próprio, gestor tudo.

Datas: `data_hora` sai como está (UTC); o cliente agrupa por dia e mês no
fuso do usuário. Dia da semana e hora cheia, que o cliente não sabe
agrupar, vêm calculados no fuso da FILIAL (`res.company._gz_fuso`:
parceiro da empresa ou America/Sao_Paulo).
"""
from odoo import fields, models
from odoo.tools import SQL

from .consulta_avaliacao import LIMITE_NEUTRO, LIMITE_PROMOTOR
from .gz_selecoes import (
    CANAIS, MOTIVOS_CANCELAMENTO, QUEM_CANCELOU, TIPOS_AGENDAMENTO,
)
from .res_company import FUSO_PADRAO

#: Dia da semana ISO (`EXTRACT(ISODOW ...)`): 1 = segunda ... 7 = domingo.
DIAS_SEMANA = [("1", "Segunda"), ("2", "Terça"), ("3", "Quarta"),
               ("4", "Quinta"), ("5", "Sexta"), ("6", "Sábado"),
               ("7", "Domingo")]


class GzClinicaRelatorioAtendimento(models.Model):
    _name = "gz.clinica.relatorio.atendimento"
    _description = "Indicadores de atendimento"
    _auto = False
    _order = "data_hora desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", readonly=True,
        help="A consulta desta linha.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", readonly=True,
        help="Filial da consulta.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", readonly=True,
        help="Quem atende a consulta.")
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade", readonly=True,
        help="Especialidade congelada no agendamento. Nas consultas sem esse "
             "registro (anteriores ao upgrade de 12/10/2026), a especialidade "
             "atual do profissional.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", readonly=True,
        help="Quem foi (ou seria) atendido.")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", readonly=True,
        help="Convênio da consulta. Vazio = particular.")
    tipo_visita = fields.Selection(
        TIPOS_AGENDAMENTO, string="Tipo de agendamento", readonly=True,
        help="Como a consulta foi marcada.")
    gz_canal = fields.Selection(
        CANAIS, string="Origem", readonly=True,
        help="Por onde a consulta foi marcada. Vazio = anterior a "
             "12/10/2026 (não informado).")
    tipo_consulta_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Serviço", readonly=True,
        help="O que foi (ou seria) feito.")
    data_hora = fields.Datetime(
        string="Data e hora", readonly=True,
        help="Horário marcado da consulta.")
    estado = fields.Selection(
        selection="_selecao_estado", string="Situação", readonly=True,
        help="Etapa em que a consulta está.")
    cancelamento_motivo = fields.Selection(
        MOTIVOS_CANCELAMENTO, string="Motivo do cancelamento",
        readonly=True, help="Por que a consulta foi cancelada.")
    cancelamento_quem = fields.Selection(
        QUEM_CANCELOU, string="Quem cancelou", readonly=True,
        help="De quem partiu o cancelamento.")
    dia_semana = fields.Selection(
        DIAS_SEMANA, string="Dia da semana", readonly=True,
        help="Dia da semana do horário marcado, no fuso da filial.")
    hora_local = fields.Integer(
        string="Hora", readonly=True, aggregator=False,
        help="Hora cheia do horário marcado, no fuso da filial.")
    falta_pct = fields.Float(
        string="Taxa de faltas %", readonly=True, aggregator="avg",
        help="Faltas ÷ (finalizadas + faltas). 100 na falta, 0 na "
             "finalizada; vazio nas demais, que não entram na conta.")
    cancelamento_pct = fields.Float(
        string="Taxa de cancelamento %", readonly=True, aggregator="avg",
        help="Canceladas ÷ (canceladas + finalizadas + faltas). Agendado "
             "por engano e consultas ainda agendadas não entram na conta.")
    nps = fields.Float(
        string="NPS", readonly=True, aggregator="avg",
        help="% de promotores − % de detratores: +100 no promotor, 0 no "
             "neutro, −100 no detrator; vazio sem avaliação.")
    nota = fields.Float(
        string="Nota média", readonly=True, aggregator="avg",
        help="Nota de 0 a 10 dada pelo paciente; vazia sem resposta.")
    avaliado = fields.Boolean(
        string="Avaliada", readonly=True,
        help="O paciente respondeu à pesquisa de satisfação.")
    nps_faixa = fields.Selection(
        selection="_selecao_faixa", string="Faixa de satisfação",
        readonly=True,
        help="9–10 promotor, 7–8 neutro, 0–6 detrator; vazia sem avaliação.")
    nps_tratado = fields.Boolean(
        string="Retorno feito", readonly=True,
        help="Alguém já falou com o paciente sobre a avaliação. Detrator "
             "sem retorno é reclamação que ninguém respondeu.")
    espera_min = fields.Float(
        string="Espera média (min)", readonly=True, aggregator="avg",
        help="Minutos entre o check-in e a chamada; vazio sem os dois.")
    primeira_vez = fields.Boolean(
        string="Primeira vez", readonly=True,
        help="Consulta finalizada que é a primeira finalizada do paciente "
             "na rede (paciente novo). As demais finalizadas são de "
             "pacientes recorrentes.")

    _depends = {
        "gz.clinica.consulta": [
            "company_id", "profissional_id", "gz_especialidade_id",
            "paciente_id", "convenio_id", "tipo_visita", "gz_canal",
            "tipo_consulta_id", "data_hora", "estado",
            "gz_cancelamento_motivo", "gz_cancelamento_quem", "gz_nps",
            "gz_nps_em", "gz_nps_faixa", "gz_nps_tratado", "hora_checkin",
            "hora_chamada",
        ],
        "hr.employee": ["especialidade_id"],
        "res.company": ["partner_id"],
        "res.partner": ["tz"],
    }

    @property
    def _table_query(self):
        return SQL(
            """
            SELECT c.id AS id,
                   c.id AS consulta_id,
                   c.company_id,
                   c.profissional_id,
                   COALESCE(c.gz_especialidade_id, emp.especialidade_id)
                       AS especialidade_id,
                   c.paciente_id,
                   c.convenio_id,
                   c.tipo_visita,
                   c.gz_canal,
                   c.tipo_consulta_id,
                   c.data_hora,
                   c.estado,
                   c.gz_cancelamento_motivo AS cancelamento_motivo,
                   c.gz_cancelamento_quem AS cancelamento_quem,
                   EXTRACT(ISODOW FROM loc.dt)::integer::varchar AS dia_semana,
                   EXTRACT(HOUR FROM loc.dt)::integer AS hora_local,
                   (CASE c.estado WHEN 'falta' THEN 100
                                  WHEN 'finalizada' THEN 0
                    END)::double precision AS falta_pct,
                   (CASE WHEN c.estado = 'cancelada'
                              AND c.gz_cancelamento_motivo
                                  IS DISTINCT FROM 'erro_agendamento'
                             THEN 100
                         WHEN c.estado IN ('finalizada', 'falta') THEN 0
                    END)::double precision AS cancelamento_pct,
                   (CASE WHEN c.gz_nps_em IS NULL THEN NULL
                         WHEN c.gz_nps >= %(promotor)s THEN 100
                         WHEN c.gz_nps >= %(neutro)s THEN 0
                         ELSE -100
                    END)::double precision AS nps,
                   CASE WHEN c.gz_nps_em IS NOT NULL
                        THEN c.gz_nps::double precision
                   END AS nota,
                   c.gz_nps_em IS NOT NULL AS avaliado,
                   c.gz_nps_faixa AS nps_faixa,
                   COALESCE(c.gz_nps_tratado, FALSE) AS nps_tratado,
                   (CASE WHEN c.hora_checkin IS NOT NULL
                              AND c.hora_chamada >= c.hora_checkin
                         THEN EXTRACT(EPOCH FROM (c.hora_chamada
                                                  - c.hora_checkin)) / 60
                    END)::double precision AS espera_min,
                   COALESCE(prim.consulta_id = c.id, FALSE) AS primeira_vez
              FROM gz_clinica_consulta c
              LEFT JOIN hr_employee emp ON emp.id = c.profissional_id
              LEFT JOIN res_company co ON co.id = c.company_id
              LEFT JOIN res_partner co_p ON co_p.id = co.partner_id
             CROSS JOIN LATERAL (
                   SELECT (c.data_hora AT TIME ZONE 'UTC')
                          AT TIME ZONE COALESCE(NULLIF(co_p.tz, ''), %(fuso)s)
                          AS dt
             ) loc
              LEFT JOIN (
                   SELECT DISTINCT ON (pc.paciente_id)
                          pc.paciente_id, pc.id AS consulta_id
                     FROM gz_clinica_consulta pc
                    WHERE pc.estado = 'finalizada'
                    ORDER BY pc.paciente_id, pc.data_hora, pc.id
             ) prim ON prim.paciente_id = c.paciente_id
            """,
            promotor=LIMITE_PROMOTOR, neutro=LIMITE_NEUTRO,
            fuso=FUSO_PADRAO,
        )

    def _selecao_estado(self):
        """Os estados da consulta, sem copiar a lista."""
        return self.env["gz.clinica.consulta"]._fields["estado"].selection

    def _selecao_faixa(self):
        """As faixas do NPS da consulta, sem copiar a lista."""
        return self.env["gz.clinica.consulta"]._fields["gz_nps_faixa"].selection

    def action_gz_abrir_consulta(self):
        """O botão da linha abre a CONSULTA, não a linha do relatório.

        É lá que se marca "Retorno feito" no detrator e se vê o histórico.
        A regra de acesso da consulta continua valendo: o médico abre só
        as próprias.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.clinica.consulta",
            "res_id": self.consulta_id.id,
            "view_mode": "form",
            "target": "current",
        }
