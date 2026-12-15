# -*- coding: utf-8 -*-
"""Cooperativa: o que cobrou na conta de luz × a receita lançada dela (FIN-7, Q6).

**O buraco.** A mensalidade — a maior receita — chega como crédito no
extrato e é lançada à mão como receita da cooperativa. A remessa por UC e
competência já está no gz_clinica (`gz.clinica.uc.competencia`), mas
ninguém comparava "cobrado na conta de luz" × "o que entrou": repasse a
menor (inadimplência na conta de luz, desconto da cooperativa, UC
esquecida) passava sem ninguém ver.

**De onde vem cada lado** (nada é digitado aqui, nada é lançado):

* **Cobrado** — `gz.clinica.uc.competencia.valor`, uma linha por UC e
  competência (a remessa importada, idempotente por UC/competência), no mês
  da competência ("AAAA-MM", e também "MM/AAAA"). A unidade é a "Filial que
  atende" da cooperativa (`res.partner.convenio_company_id`).
* **Receita lançada** — linhas CONFIRMADAS de conta de receita
  (`income`/`income_other`) cujo parceiro é a cooperativa: o mesmo cadastro
  (parceiro comercial) ou o mesmo CNPJ (o financeiro costuma ter o cadastro
  vindo do extrato). Só na unidade dela — "a receita pertence à unidade da
  cooperativa, qualquer que seja a conta que recebeu" —, ou em todas, se a
  cooperativa não tem filial definida. Fatura com NFS-e e receita sem nota
  entram igual: as duas são linha de receita com o parceiro.

**Como ler.** O mês do cobrado é o da COMPETÊNCIA; o da receita é a data do
lançamento — o repasse costuma cair no mês seguinte. A diferença de um mês
sozinho mostra o atraso; a diferença ACUMULADA da cooperativa (a linha do
grupo, somando os meses) mostra o que não veio.

Visão SQL (`_table_query`, padrão do `account_invoice_report` do Odoo 19 e
do `relatorio_atendimento` do gz_clinica): não há tabela nem VIEW no banco.
Visão SQL não herda regra da origem — as regras de empresa estão em
`security/cooperativa_conferencia_rules.xml`.
"""
from odoo import fields, models
from odoo.tools import SQL

TIPOS = [("cobrado", "Cobrado na conta de luz"),
         ("recebido", "Receita lançada")]


class GzClinicaCooperativaConferencia(models.Model):
    _name = "gz.clinica.cooperativa.conferencia"
    _description = "Cooperativa: cobrado × receita lançada"
    _auto = False
    _order = "mes desc, cooperativa_id, tipo, id"
    _rec_name = "referencia"

    tipo = fields.Selection(
        TIPOS, string="Lado", readonly=True,
        help="Cobrado: o que a cooperativa descontou na conta de luz (a "
             "remessa). Receita lançada: o que o financeiro lançou como "
             "receita dela.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", readonly=True,
        help="A filial que atende a cooperativa (cadastro do convênio). "
             "Vazio: a cooperativa não tem filial definida, e a receita de "
             "todas as unidades entra.")
    empresa_lancamento_id = fields.Many2one(
        "res.company", string="Empresa do lançamento", readonly=True,
        help="Onde a receita foi lançada. Vazio no lado cobrado.")
    cooperativa_id = fields.Many2one(
        "res.partner", string="Cooperativa", readonly=True,
        help="A cooperativa de energia (o convênio das UCs).")
    mes = fields.Date(
        string="Mês", readonly=True,
        help="Cobrado: o mês da competência. Receita: o mês do lançamento.")
    uc_id = fields.Many2one(
        "gz.clinica.uc", string="UC", readonly=True,
        help="A unidade consumidora cobrada (lado cobrado).")
    move_line_id = fields.Many2one(
        "account.move.line", string="Linha contábil", readonly=True,
        help="A linha de receita (lado receita).")
    move_id = fields.Many2one(
        "account.move", string="Lançamento", readonly=True,
        help="A fatura ou o lançamento da receita (lado receita).")
    referencia = fields.Char(
        string="Referência", readonly=True,
        help="UC e competência (cobrado) ou lançamento e descrição (receita).")
    currency_id = fields.Many2one("res.currency", readonly=True,
                                  help="Moeda da unidade.")
    valor_cobrado = fields.Monetary(
        string="Cobrado", readonly=True, aggregator="sum",
        help="Valor descontado na conta de energia nesta competência.")
    valor_recebido = fields.Monetary(
        string="Receita lançada", readonly=True, aggregator="sum",
        help="Receita confirmada com a cooperativa como parceiro.")
    diferenca = fields.Monetary(
        string="Diferença", readonly=True, aggregator="sum",
        help="Cobrado − receita lançada. Positiva: cobrado na conta de luz "
             "e ainda não lançado como receita. Some os meses (linha do "
             "grupo da cooperativa): o repasse costuma cair no mês seguinte "
             "ao da competência.")

    _depends = {
        "gz.clinica.uc.competencia": ["uc_id", "competencia", "valor"],
        "gz.clinica.uc": ["cooperativa_id"],
        "res.partner": ["convenio_company_id", "commercial_partner_id", "vat"],
        "account.move.line": ["parent_state", "account_id", "partner_id",
                              "company_id", "date", "balance", "move_id",
                              "name"],
        "account.account": ["account_type"],
        "res.company": ["currency_id"],
    }

    @property
    def _table_query(self):
        return SQL("""
            WITH coop AS (
                SELECT c.id,
                       c.convenio_company_id AS unidade_id,
                       c.commercial_partner_id AS comercial_id,
                       NULLIF(regexp_replace(COALESCE(c.vat, ''), '\\D', '', 'g'),
                              '') AS cnpj
                  FROM res_partner c
                 WHERE c.id IN (SELECT DISTINCT cooperativa_id FROM gz_clinica_uc)
            ), moeda AS (
                SELECT currency_id FROM res_company ORDER BY id LIMIT 1
            )
            SELECT comp.id * 2 AS id,
                   'cobrado' AS tipo,
                   coop.unidade_id AS company_id,
                   NULL::integer AS empresa_lancamento_id,
                   coop.id AS cooperativa_id,
                   CASE
                     WHEN comp.competencia ~ '^\\d{4}-\\d{1,2}'
                       THEN to_date(substring(comp.competencia
                                              FROM '^\\d{4}-\\d{1,2}'), 'YYYY-MM')
                     WHEN comp.competencia ~ '^\\d{1,2}/\\d{4}$'
                       THEN to_date(comp.competencia, 'MM/YYYY')
                   END AS mes,
                   comp.uc_id AS uc_id,
                   NULL::integer AS move_line_id,
                   NULL::integer AS move_id,
                   uc.numero || ' · ' || comp.competencia AS referencia,
                   COALESCE(rc.currency_id, (SELECT currency_id FROM moeda))
                       AS currency_id,
                   COALESCE(comp.valor, 0) AS valor_cobrado,
                   0.0 AS valor_recebido,
                   COALESCE(comp.valor, 0) AS diferenca
              FROM gz_clinica_uc_competencia comp
              JOIN gz_clinica_uc uc ON uc.id = comp.uc_id
              JOIN coop ON coop.id = uc.cooperativa_id
              LEFT JOIN res_company rc ON rc.id = coop.unidade_id
            UNION ALL
            SELECT aml.id * 2 + 1 AS id,
                   'recebido' AS tipo,
                   dona.unidade_id AS company_id,
                   aml.company_id AS empresa_lancamento_id,
                   dona.id AS cooperativa_id,
                   date_trunc('month', aml.date)::date AS mes,
                   NULL::integer AS uc_id,
                   aml.id AS move_line_id,
                   aml.move_id AS move_id,
                   COALESCE(am.name, '') || ' · ' || COALESCE(aml.name, '')
                       AS referencia,
                   rc.currency_id AS currency_id,
                   0.0 AS valor_cobrado,
                   -aml.balance AS valor_recebido,
                   aml.balance AS diferenca
              FROM account_move_line aml
              JOIN account_move am ON am.id = aml.move_id
              JOIN account_account conta ON conta.id = aml.account_id
              JOIN res_partner p ON p.id = aml.partner_id
              JOIN res_partner pc ON pc.id = p.commercial_partner_id
              JOIN res_company rc ON rc.id = aml.company_id
              JOIN LATERAL (
                    -- o mesmo cadastro primeiro; o mesmo CNPJ depois. Uma
                    -- cooperativa só por linha: duas com o mesmo CNPJ não
                    -- contariam a mesma receita duas vezes.
                    SELECT coop.id, coop.unidade_id
                      FROM coop
                     WHERE coop.comercial_id = pc.id
                        OR (coop.cnpj IS NOT NULL AND coop.cnpj =
                            regexp_replace(COALESCE(pc.vat, ''), '\\D', '', 'g'))
                     ORDER BY (coop.comercial_id = pc.id) DESC, coop.id
                     LIMIT 1
                   ) dona ON TRUE
             WHERE aml.parent_state = 'posted'
               AND conta.account_type IN ('income', 'income_other')
               AND (dona.unidade_id IS NULL OR aml.company_id = dona.unidade_id)
        """)

    def action_abrir_documento(self):
        """O documento da linha: o lançamento (receita) ou a UC (cobrado)."""
        self.ensure_one()
        if self.move_id:
            return {"type": "ir.actions.act_window", "res_model": "account.move",
                    "res_id": self.move_id.id, "view_mode": "form",
                    "views": [[False, "form"]], "target": "current"}
        if self.uc_id:
            return {"type": "ir.actions.act_window", "res_model": "gz.clinica.uc",
                    "res_id": self.uc_id.id, "view_mode": "form",
                    "views": [[False, "form"]], "target": "current"}
        return False
