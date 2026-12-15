# -*- coding: utf-8 -*-
"""Contatos a fazer — uma lista só, com o motivo (upgrade clínico, D5, Q3).

`gz.clinica.contato.pendente` junta, numa visão SQL (`_table_query`, sem
VIEW no banco), quem a recepção precisa procurar hoje:

=============  ==============================================================
Motivo         De onde vem
=============  ==============================================================
confirmacao    consulta AGENDADA para amanhã (data local da filial) sem
               resposta à confirmação (`gz_confirmada` vazio ou "aguardando")
desmarcou      consulta ainda AGENDADA, de hoje em diante, em que o paciente
               avisou que não vem (`gz_confirmada = 'desmarcou'`)
retorno        consulta finalizada com retorno previsto já vencido e não
               agendado (`gz_retorno_pendente`)
falta          falta nos últimos 30 dias, sem remarcação ativa
               (`gz_remarcada_de_id`) e sem nenhuma consulta depois dela
orcamento      plano de tratamento apresentado e dentro da validade
tratamento     plano aprovado ou em execução, com procedimento por fazer e
               nenhuma consulta de hoje em diante que sirva ao tratamento
               (do profissional do plano ou sessão de procedimento):
               `plano.tratamento._gz_sql_consulta_do_tratamento`, a MESMA
               regra do filtro "Aprovados sem consulta futura" do REL-15
em_risco /     pela última consulta finalizada do paciente: as datas
inativo        gravadas no paciente (T8, "fato gravado") classificadas pelas
               janelas da filial dessa consulta
               (`res.company._gz_limites_situacao_paciente()`) — a mesma
               conta de `res.partner.gz_situacao_paciente`; sem consulta
               futura
aniversario    aniversário de hoje até daqui a 6 dias (sem filial: o
               aniversário é do paciente, não de uma unidade)
=============  ==============================================================

Regras do SQL
-------------
* `id` = `origem_id * 16 + índice do motivo em MOTIVOS_CONTATO` — estável
  entre leituras e sem colisão entre motivos (o mesmo registro de origem
  pode aparecer em dois motivos com ids diferentes).
* Esconde quem foi procurado NO MESMO MOTIVO há menos de
  `gz_contato_intervalo_dias` (da filial da linha; da empresa ativa no
  aniversário) — `gz.clinica.contato.registro`. O último contato mais
  antigo que isso aparece em `ultimo_contato_em`.
* Datas e janelas saem do Python, por filial (`_gz_fuso`,
  `_gz_limites_situacao_paciente`), numa tabela `VALUES` com uma linha por
  empresa: o SQL não recalcula fuso nem janela.
* Desempenho: TODO ramo tem janela de data servida por índice — data da
  consulta, os parciais declarados aqui (retorno, plano, aniversário e
  última consulta do paciente) e `(paciente_id, motivo, data)` do
  registro. Cada janela vai também como CONSTANTE (a mais larga entre as
  filiais) para o planejador estimá-la. Nenhum ramo varre a tabela
  inteira; "inativo" vale até 24 meses depois de virar inativo (contato
  frio sai da lista). Medido com 400 mil consultas e 60 mil pacientes.
* Visão SQL não herda regra de acesso: a regra global de empresa (com o
  aniversário sem filial) está em `security/contatos_rules.xml`.

O ENVIO (WhatsApp na linha e campanha em lote) é da ponte
`gz_clinica_whatsapp`; aqui ficam a lista, o "Contatado" e a configuração.
"""
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from .gz_selecoes import MOTIVOS_CONTATO

TIPOS_CONTATO = [("operacional", "Operacional"),
                 ("relacionamento", "Relacionamento")]
CANAIS_CONTATO = [("whatsapp", "WhatsApp"), ("telefone", "Telefone"),
                  ("balcao", "Balcão")]

#: Índice de cada motivo no `id` da linha (`origem_id * 16 + índice`).
INDICE_MOTIVO = {codigo: i for i, (codigo, _rotulo) in enumerate(MOTIVOS_CONTATO)}

#: Modelos que podem ser a origem de uma linha (o clique abre o registro).
ORIGENS = ("gz.clinica.consulta", "gz.clinica.plano.tratamento",
           "res.partner")

# Janelas de cada motivo. Cada uma é também o que mantém o SQL dentro do
# índice: sem limite de data, o ramo varreria o histórico inteiro.
FALTA_JANELA_DIAS = 30          # falta mais antiga que isto sai da lista
RETORNO_JANELA_DIAS = 180       # retorno vencido há mais que isto sai
ORCAMENTO_JANELA_DIAS = 180     # plano apresentado há mais que isto sai
TRATAMENTO_JANELA_DIAS = 365    # plano aprovado há mais que isto sai
DESMARCOU_HORIZONTE_DIAS = 366  # "avisou que não vem" até um ano à frente
INATIVO_JANELA_MESES = 24       # inativo há mais que isto: contato frio
ANIVERSARIO_DIAS = 7            # hoje e os próximos seis dias

#: Mês × 100 + dia do nascimento — a MESMA expressão no índice e na busca
#: (o PostgreSQL só usa o índice de expressão se o texto casar).
EXPR_ANIVERSARIO = ("((EXTRACT(MONTH FROM data_nascimento) * 100 "
                    "+ EXTRACT(DAY FROM data_nascimento))::integer)")

#: Data da última consulta finalizada do paciente (fato gravado, T8) — a
#: MESMA expressão no índice e na busca.
EXPR_ULTIMA_CONSULTA = ("GREATEST(gz_ultima_consulta_medica_em, "
                        "gz_ultima_consulta_odonto_em)")

#: Colunas da tabela de empresas (`VALUES`), com o tipo de cada uma.
COLUNAS_EMPRESA = (
    ("company_id", "integer"), ("fuso", "varchar"), ("hoje", "date"),
    ("hoje_ini", "timestamp"), ("amanha_ini", "timestamp"),
    ("depois_ini", "timestamp"), ("falta_desde", "timestamp"),
    ("desmarcou_ate", "timestamp"), ("retorno_desde", "date"),
    ("orcamento_desde", "date"), ("tratamento_desde", "date"),
    ("lim_med_risco", "timestamp"), ("lim_med_inat", "timestamp"),
    ("lim_odo_risco", "timestamp"), ("lim_odo_inat", "timestamp"),
    ("ate_risco", "timestamp"), ("inat_desde", "timestamp"),
    ("oculta_desde", "timestamp"),
)

# Consulta "em aberto" (ainda vai acontecer ou está acontecendo).
_ESTADOS_ENCERRADOS = "('finalizada', 'cancelada', 'falta')"

#: As mesmas colunas, nenhuma linha (registro ainda carregando).
SQL_VAZIO = SQL("""
    SELECT NULL::integer AS id, NULL::varchar AS motivo,
           NULL::varchar AS tipo_contato, NULL::integer AS paciente_id,
           NULL::integer AS company_id, NULL::integer AS profissional_id,
           NULL::varchar AS referencia, NULL::date AS data_referencia,
           NULL::numeric AS valor, NULL::integer AS currency_id,
           NULL::varchar AS origem_model, NULL::integer AS origem_id,
           NULL::timestamp AS ultimo_contato_em
     WHERE FALSE
""")


def _sem_consulta_futura(coluna_paciente):
    """Predicado: o paciente não tem consulta em aberto de hoje em diante
    (índice parcial das consultas em aberto, `_gz_contato_aberta_idx`: o
    predicado é o MESMO texto do índice). `e.hoje_ini` é o início do dia
    local da filial da linha."""
    return SQL(
        """NOT EXISTS (
               SELECT 1 FROM gz_clinica_consulta f
                WHERE f.paciente_id = %s
                  AND f.data_hora >= e.hoje_ini
                  AND f.estado NOT IN """ + _ESTADOS_ENCERRADOS + ")",
        SQL.identifier(*coluna_paciente.split(".")))


class GzClinicaContatoPendente(models.Model):
    _name = "gz.clinica.contato.pendente"
    _description = "Contato a fazer"
    _auto = False
    _rec_name = "paciente_id"
    _order = "data_referencia, id"

    # O ORM grava o que está pendente nestes campos antes de ler a visão.
    _depends = {
        "gz.clinica.consulta": [
            "paciente_id", "company_id", "profissional_id", "name",
            "data_hora", "estado", "gz_confirmada", "gz_retorno_previsto",
            "gz_retorno_pendente", "gz_remarcada_de_id", "tipo_visita"],
        "gz.clinica.plano.tratamento": [
            "paciente_id", "company_id", "profissional_id", "name", "data",
            "validade", "estado", "data_decisao", "valor_final",
            "valor_pendente", "currency_id"],
        "gz.clinica.plano.tratamento.linha": ["plano_id", "executado"],
        "gz.clinica.contato.registro": ["paciente_id", "motivo", "data"],
        "res.partner": [
            "is_paciente", "active", "falecido", "data_nascimento",
            "gz_ultima_consulta_medica_em", "gz_ultima_consulta_odonto_em",
            "tz"],
        "res.company": [
            "partner_id", "gz_contato_intervalo_dias",
            "gz_paciente_risco_meses", "gz_paciente_inativo_meses",
            "gz_paciente_risco_meses_odonto",
            "gz_paciente_inativo_meses_odonto"],
    }

    motivo = fields.Selection(
        MOTIVOS_CONTATO, string="Motivo", readonly=True,
        help="Por que o paciente precisa ser procurado.")
    tipo_contato = fields.Selection(
        TIPOS_CONTATO, string="Tipo de contato", readonly=True,
        help="Operacional (confirmação, falta, retorno, orçamento, "
             "tratamento) ou de relacionamento (em risco, inativo, "
             "aniversário). Relacionamento só sai com aceite de marketing.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", readonly=True,
        help="Quem deve ser procurado.")
    telefone = fields.Char(
        related="paciente_id.phone", string="Telefone",
        help="Telefone do cadastro do paciente. Sem ele, não há botão de "
             "WhatsApp: ligue ou fale no balcão.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", readonly=True,
        help="Filial de origem do motivo. Vazia no aniversário, que é do "
             "paciente e não de uma filial.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", readonly=True,
        help="Profissional ligado ao motivo, quando houver.")
    referencia = fields.Char(
        string="Referência", readonly=True,
        help="Código do registro de origem (consulta, plano...). Em "
             "\"em risco\" e \"inativo\", a última consulta.")
    data_referencia = fields.Date(
        string="Data de referência", readonly=True,
        help="Data que deu origem ao motivo: a consulta, o retorno "
             "previsto, a validade do orçamento, o aniversário.")
    valor = fields.Monetary(
        string="Valor", readonly=True, currency_field="currency_id",
        help="Valor em jogo, quando houver (orçamento em aberto, "
             "tratamento por fazer).")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda", readonly=True,
        help="Moeda do valor.")
    origem_model = fields.Char(
        string="Modelo de origem", readonly=True,
        help="Modelo técnico do registro que originou o motivo.")
    origem_id = fields.Integer(
        string="Registro de origem", readonly=True, aggregator=False,
        help="Identificador do registro que originou o motivo.")
    ultimo_contato_em = fields.Datetime(
        string="Último contato", readonly=True,
        help="Quando o paciente foi procurado pela última vez neste motivo. "
             "Quem foi procurado há menos dias que o intervalo configurado "
             "não aparece.")

    # ── Parâmetros (Python é a fonte de fuso e de janela) ───────────────
    def _gz_contatos_empresas(self, agora):
        """Uma linha por empresa (dict com as `COLUNAS_EMPRESA`) com as
        datas e janelas daquela filial."""
        linhas = []
        for empresa in self.env["res.company"].sudo().search([]):
            fuso = empresa._gz_fuso()
            hoje = pytz.UTC.localize(agora).astimezone(fuso).date()

            def inicio(dia, fuso=fuso):
                return fuso.localize(datetime.combine(dia, time.min)) \
                    .astimezone(pytz.UTC).replace(tzinfo=None)

            limites = empresa._gz_limites_situacao_paciente()
            med_risco, med_inat = limites["medica"]
            odo_risco, odo_inat = limites["odonto"]
            inativo_max = max(empresa.gz_paciente_inativo_meses,
                              empresa.gz_paciente_inativo_meses_odonto)
            linhas.append({
                "company_id": empresa.id, "fuso": fuso.zone, "hoje": hoje,
                "hoje_ini": inicio(hoje),
                "amanha_ini": inicio(hoje + timedelta(days=1)),
                "depois_ini": inicio(hoje + timedelta(days=2)),
                "falta_desde": inicio(
                    hoje - timedelta(days=FALTA_JANELA_DIAS)),
                "desmarcou_ate": inicio(
                    hoje + timedelta(days=DESMARCOU_HORIZONTE_DIAS)),
                "retorno_desde": hoje - timedelta(days=RETORNO_JANELA_DIAS),
                "orcamento_desde": hoje - timedelta(
                    days=ORCAMENTO_JANELA_DIAS),
                "tratamento_desde": hoje - timedelta(
                    days=TRATAMENTO_JANELA_DIAS),
                "lim_med_risco": med_risco, "lim_med_inat": med_inat,
                "lim_odo_risco": odo_risco, "lim_odo_inat": odo_inat,
                "ate_risco": max(med_risco, odo_risco),
                "inat_desde": inicio(hoje - relativedelta(
                    months=inativo_max + INATIVO_JANELA_MESES)),
                "oculta_desde": agora - timedelta(
                    days=empresa.gz_contato_intervalo_dias),
            })
        return linhas

    def _gz_contatos_aniversarios(self, agora):
        """`[(mês × 100 + dia, data do aniversário)]` de hoje (empresa ativa)
        aos próximos seis dias. Quem nasceu em 29/02 faz aniversário em
        28/02 nos anos não bissextos."""
        fuso = self.env.company._gz_fuso()
        hoje = pytz.UTC.localize(agora).astimezone(fuso).date()
        dias = []
        for n in range(ANIVERSARIO_DIAS):
            dia = hoje + timedelta(days=n)
            dias.append((dia.month * 100 + dia.day, dia))
            if (dia.month, dia.day) == (2, 28) and \
                    (dia + timedelta(days=1)).month == 3:
                dias.append((229, dia))
        return dias

    # ── A consulta ─────────────────────────────────────────────────────
    @property
    def _table_query(self):
        # Durante a carga dos módulos, `Registry.check_tables_exist` avalia
        # `_table_query` de TODO modelo só para saber se é visão — e a
        # carga ainda pode estar no meio (colunas de módulos seguintes por
        # criar). Ali não se lê o banco: vale a visão tipada e vazia.
        if not self.pool.ready:
            return SQL_VAZIO
        agora = fields.Datetime.now()
        empresas = self._gz_contatos_empresas(agora)
        linha_vazia = "(" + ", ".join(
            "%%s::%s" % tipo for _nome, tipo in COLUNAS_EMPRESA) + ")"
        valores_empresa = SQL(", ").join(
            SQL(linha_vazia, *(linha[nome] for nome, _tipo in COLUNAS_EMPRESA))
            for linha in empresas)
        aniversarios = self._gz_contatos_aniversarios(agora)
        valores_aniversario = SQL(", ").join(
            SQL("(%s::integer, %s::date)", mmdd, dia)
            for mmdd, dia in aniversarios)
        intervalo_padrao = self.env.company.gz_contato_intervalo_dias
        idx = INDICE_MOTIVO

        # Limites CONSTANTES (o mais largo entre as filiais), repetidos ao
        # lado do limite exato de cada filial: com eles o planejador estima
        # a janela e usa o índice de data — com só a coluna da tabela de
        # empresas ele não sabe o valor e varre pelo estado.
        def menor(coluna):
            return min(linha[coluna] for linha in empresas)

        def maior(coluna):
            return max(linha[coluna] for linha in empresas)

        def local(coluna):
            return SQL("((%s AT TIME ZONE 'UTC') AT TIME ZONE e.fuso)::date",
                       SQL.identifier(*coluna.split(".")))

        ramos = [
            # 0 — confirmar a consulta de amanhã
            SQL("""
            SELECT c.id * 16 + %(i)s AS id, %(m)s::varchar AS motivo,
                   'operacional'::varchar AS tipo_contato,
                   c.paciente_id, c.company_id, c.profissional_id,
                   c.name::varchar AS referencia, %(dia)s AS data_referencia,
                   NULL::numeric AS valor, NULL::integer AS currency_id,
                   'gz.clinica.consulta'::varchar AS origem_model,
                   c.id AS origem_id
              FROM emp e
              JOIN gz_clinica_consulta c
                ON c.company_id = e.company_id
               AND c.data_hora >= e.amanha_ini AND c.data_hora < e.depois_ini
             WHERE c.estado = 'agendada'
               AND c.data_hora >= %(desde)s AND c.data_hora < %(ate)s
               AND (c.gz_confirmada IS NULL OR c.gz_confirmada = 'aguardando')
            """, i=idx["confirmacao"], m="confirmacao",
                dia=local("c.data_hora"), desde=menor("amanha_ini"),
                ate=maior("depois_ini")),
            # 1 — avisou que não vem e a consulta continua agendada
            SQL("""
            SELECT c.id * 16 + %(i)s, %(m)s::varchar, 'operacional'::varchar,
                   c.paciente_id, c.company_id, c.profissional_id,
                   c.name::varchar, %(dia)s, NULL::numeric, NULL::integer,
                   'gz.clinica.consulta'::varchar, c.id
              FROM emp e
              JOIN gz_clinica_consulta c
                ON c.company_id = e.company_id
               AND c.data_hora >= e.hoje_ini AND c.data_hora < e.desmarcou_ate
             WHERE c.estado = 'agendada' AND c.gz_confirmada = 'desmarcou'
               AND c.data_hora >= %(desde)s AND c.data_hora < %(ate)s
            """, i=idx["desmarcou"], m="desmarcou", dia=local("c.data_hora"),
                desde=menor("hoje_ini"), ate=maior("desmarcou_ate")),
            # 2 — retorno previsto vencido e não agendado
            SQL("""
            SELECT c.id * 16 + %(i)s, %(m)s::varchar, 'operacional'::varchar,
                   c.paciente_id, c.company_id, c.profissional_id,
                   c.name::varchar, c.gz_retorno_previsto, NULL::numeric,
                   NULL::integer, 'gz.clinica.consulta'::varchar, c.id
              FROM emp e
              JOIN gz_clinica_consulta c
                ON c.company_id = e.company_id
               AND c.gz_retorno_previsto >= e.retorno_desde
               AND c.gz_retorno_previsto < e.hoje
             WHERE c.gz_retorno_pendente
               AND c.estado = 'finalizada'
            """, i=idx["retorno"], m="retorno"),
            # 3 — faltou e não remarcou (nem veio depois). Só a falta mais
            # recente do paciente aparece: a seguinte "esconde" a anterior.
            SQL("""
            SELECT c.id * 16 + %(i)s, %(m)s::varchar, 'operacional'::varchar,
                   c.paciente_id, c.company_id, c.profissional_id,
                   c.name::varchar, %(dia)s, NULL::numeric, NULL::integer,
                   'gz.clinica.consulta'::varchar, c.id
              FROM emp e
              JOIN gz_clinica_consulta c
                ON c.company_id = e.company_id
               AND c.data_hora >= e.falta_desde
             WHERE c.estado = 'falta'
               AND c.data_hora >= %(desde)s
               AND NOT EXISTS (
                   SELECT 1 FROM gz_clinica_consulta r
                    WHERE r.gz_remarcada_de_id = c.id
                      AND r.estado <> 'cancelada')
               AND NOT EXISTS (
                   SELECT 1 FROM gz_clinica_consulta d
                    WHERE d.paciente_id = c.paciente_id
                      AND d.id <> c.id
                      AND d.data_hora > c.data_hora
                      AND d.estado <> 'cancelada')
            """, i=idx["falta"], m="falta", dia=local("c.data_hora"),
                desde=menor("falta_desde")),
            # 4 — orçamento apresentado e dentro da validade
            SQL("""
            SELECT p.id * 16 + %(i)s, %(m)s::varchar, 'operacional'::varchar,
                   p.paciente_id, p.company_id, p.profissional_id,
                   p.name::varchar, COALESCE(p.validade, p.data),
                   p.valor_final::numeric, p.currency_id,
                   'gz.clinica.plano.tratamento'::varchar, p.id
              FROM emp e
              JOIN gz_clinica_plano_tratamento p
                ON p.company_id = e.company_id
               AND p.data >= e.orcamento_desde
             WHERE p.estado = 'apresentado'
               AND (p.validade IS NULL OR p.validade >= e.hoje)
            """, i=idx["orcamento"], m="orcamento"),
            # 5 — tratamento aprovado, com o que fazer e sem consulta futura
            SQL("""
            SELECT p.id * 16 + %(i)s, %(m)s::varchar, 'operacional'::varchar,
                   p.paciente_id, p.company_id, p.profissional_id,
                   p.name::varchar, COALESCE(%(decisao)s, p.data),
                   p.valor_pendente::numeric, p.currency_id,
                   'gz.clinica.plano.tratamento'::varchar, p.id
              FROM emp e
              JOIN gz_clinica_plano_tratamento p
                ON p.company_id = e.company_id
               AND p.data >= e.tratamento_desde
             WHERE p.estado IN ('aprovado', 'em_execucao')
               AND EXISTS (
                   SELECT 1 FROM gz_clinica_plano_tratamento_linha l
                    WHERE l.plano_id = p.id AND l.executado IS NOT TRUE)
               AND NOT %(com_consulta)s
            """, i=idx["tratamento"], m="tratamento",
                decisao=local("p.data_decisao"),
                # Fonte única com o REL-15 ("Aprovados sem consulta
                # futura"): consulta que SERVE ao tratamento — do
                # profissional do plano ou sessão (integrador da onda 2).
                com_consulta=self.env[
                    "gz.clinica.plano.tratamento"
                ]._gz_sql_consulta_do_tratamento("p", SQL("e.hoje_ini"))),
            # 6/7 — em risco e inativo: duas linhas do mesmo cálculo
            # (`situacao`, abaixo), cada uma com o motivo CONSTANTE — o filtro
            # por outro motivo descarta o ramo sem calcular nada.
            SQL("""
            SELECT s.paciente_id * 16 + %(i)s, %(m)s::varchar,
                   'relacionamento'::varchar, s.paciente_id, s.company_id,
                   s.profissional_id, s.referencia::varchar, s.dia,
                   NULL::numeric, NULL::integer, 'res.partner'::varchar,
                   s.paciente_id
              FROM situacao s
             WHERE s.situacao = %(m)s
            """, i=idx["em_risco"], m="em_risco"),
            SQL("""
            SELECT s.paciente_id * 16 + %(i)s, %(m)s::varchar,
                   'relacionamento'::varchar, s.paciente_id, s.company_id,
                   s.profissional_id, s.referencia::varchar, s.dia,
                   NULL::numeric, NULL::integer, 'res.partner'::varchar,
                   s.paciente_id
              FROM situacao s
             WHERE s.situacao = %(m)s
            """, i=idx["inativo"], m="inativo"),
            # 8 — aniversariantes de hoje aos próximos seis dias
            SQL("""
            SELECT pa.id * 16 + %(i)s, %(m)s::varchar,
                   'relacionamento'::varchar, pa.id, NULL::integer,
                   NULL::integer, NULL::varchar, a.dia, NULL::numeric,
                   NULL::integer, 'res.partner'::varchar, pa.id
              FROM (VALUES %(aniversarios)s) AS a(mmdd, dia)
              JOIN res_partner pa ON %(expr)s = a.mmdd
             WHERE pa.is_paciente AND pa.data_nascimento IS NOT NULL
               AND %(expr)s = ANY(%(mmdds)s)
               AND pa.active AND pa.falecido IS NOT TRUE
            """, i=idx["aniversario"], m="aniversario",
                aniversarios=valores_aniversario,
                expr=SQL(EXPR_ANIVERSARIO.replace(
                    "data_nascimento", "pa.data_nascimento")),
                mmdds=[mmdd for mmdd, _dia in aniversarios]),
        ]
        # Em risco / inativo. Parte do PACIENTE (fato gravado, T8): a
        # última consulta finalizada é a maior das duas datas dele (índice
        # de expressão), dentro da janela mais larga entre as filiais e fora
        # de "ativo" pela janela mais larga. A consulta dessa data dá a
        # filial (junção pela data, com índice), e a classificação usa as
        # janelas DESSA filial: melhor das duas áreas, a mesma conta de
        # `res.partner.gz_situacao_paciente`. Empate de horário: vale o
        # maior id, como na ordem das consultas.
        situacao = SQL(
            """
            SELECT x.paciente_id, x.company_id, x.profissional_id,
                   x.referencia, %(dia)s AS dia,
                   CASE
                       WHEN x.med >= e.lim_med_risco OR x.odo >= e.lim_odo_risco
                           THEN 'ativo'
                       WHEN x.med >= e.lim_med_inat OR x.odo >= e.lim_odo_inat
                           THEN 'em_risco'
                       ELSE 'inativo'
                   END AS situacao
              FROM (
                SELECT DISTINCT ON (pa.id) pa.id AS paciente_id,
                       c.company_id, c.profissional_id, c.name AS referencia,
                       c.data_hora, pa.gz_ultima_consulta_medica_em AS med,
                       pa.gz_ultima_consulta_odonto_em AS odo
                  FROM res_partner pa
                  JOIN gz_clinica_consulta c
                    ON c.paciente_id = pa.id
                   AND c.estado = 'finalizada'
                   AND c.data_hora = %(ultima)s
                   AND c.data_hora >= %(desde)s AND c.data_hora < %(ate)s
                 WHERE pa.is_paciente
                   AND %(ultima)s >= %(desde)s AND %(ultima)s < %(ate)s
                   AND (pa.gz_ultima_consulta_medica_em IS NULL
                        OR pa.gz_ultima_consulta_medica_em < %(med_risco)s)
                   AND (pa.gz_ultima_consulta_odonto_em IS NULL
                        OR pa.gz_ultima_consulta_odonto_em < %(odo_risco)s)
                   AND pa.active AND pa.falecido IS NOT TRUE
                 ORDER BY pa.id, c.id DESC
              ) x
              JOIN emp e ON e.company_id = x.company_id
             WHERE x.data_hora >= e.inat_desde AND x.data_hora < e.ate_risco
               AND %(sem_futura)s
            """,
            dia=local("x.data_hora"),
            ultima=SQL(EXPR_ULTIMA_CONSULTA.replace(
                "gz_ultima", "pa.gz_ultima")),
            desde=menor("inat_desde"), ate=maior("ate_risco"),
            med_risco=maior("lim_med_risco"),
            odo_risco=maior("lim_odo_risco"),
            sem_futura=_sem_consulta_futura("x.paciente_id"))
        return SQL(
            """
            WITH emp (%(colunas)s) AS (VALUES %(empresas)s),
            situacao AS MATERIALIZED (%(situacao)s),
            base AS (%(ramos)s)
            SELECT b.id, b.motivo, b.tipo_contato, b.paciente_id,
                   b.company_id, b.profissional_id, b.referencia,
                   b.data_referencia, b.valor, b.currency_id,
                   b.origem_model, b.origem_id,
                   ult.data AS ultimo_contato_em
              FROM base b
              LEFT JOIN emp e ON e.company_id = b.company_id
              LEFT JOIN LATERAL (
                   SELECT max(r.data) AS data
                     FROM gz_clinica_contato_registro r
                    WHERE r.paciente_id = b.paciente_id
                      AND r.motivo = b.motivo) ult ON TRUE
             WHERE ult.data IS NULL
                OR ult.data < COALESCE(e.oculta_desde, %(oculta_padrao)s)
            """,
            colunas=SQL(", ".join(nome for nome, _tipo in COLUNAS_EMPRESA)),
            empresas=valores_empresa,
            situacao=situacao,
            ramos=SQL(" UNION ALL ").join(ramos),
            oculta_padrao=agora - timedelta(days=intervalo_padrao))

    # ── Ações da lista ──────────────────────────────────────────────────
    def action_gz_abrir_origem(self):
        """Clique na linha: abre a consulta, o plano ou o paciente."""
        self.ensure_one()
        if self.origem_model not in ORIGENS or not self.origem_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "res_model": self.origem_model,
            "res_id": self.origem_id,
            "views": [(False, "form")],
            "view_mode": "form",
            "target": "current",
        }

    def action_gz_marcar_contatado(self):
        """Botão "Marcar como contatado" (telefone ou balcão): grava o
        contato e o paciente sai deste motivo pelo intervalo configurado."""
        canal = self.env.context.get("gz_contato_canal") or "telefone"
        self._gz_registrar_contato(canal)
        return True

    def _gz_registrar_contato(self, canal, observacao=False):
        """Um `gz.clinica.contato.registro` por paciente × motivo da seleção.

        A filial é a da linha; no aniversário (sem filial), a empresa ativa.
        Usado pelo "Contatado" e pelo envio de WhatsApp da ponte.
        """
        if canal not in dict(CANAIS_CONTATO):
            raise UserError(self.env._(
                "Canal de contato desconhecido: %(canal)s.", canal=canal))
        vistos, valores = set(), []
        for contato in self.exists():
            chave = (contato.paciente_id.id, contato.motivo)
            if not contato.paciente_id or chave in vistos:
                continue
            vistos.add(chave)
            valores.append({
                "paciente_id": contato.paciente_id.id,
                "motivo": contato.motivo,
                "canal": canal,
                "company_id": (contato.company_id or self.env.company).id,
                "observacao": observacao or False,
            })
        return self.env["gz.clinica.contato.registro"].create(valores)


class GzClinicaContatoRegistro(models.Model):
    _name = "gz.clinica.contato.registro"
    _description = "Contato feito com o paciente"
    _rec_name = "paciente_id"
    _order = "data desc, id desc"

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", index=True, required=True,
        help="Quem foi procurado.")
    motivo = fields.Selection(
        MOTIVOS_CONTATO, string="Motivo", required=True,
        help="Motivo do contato. O mesmo paciente não volta à lista neste "
             "motivo antes do intervalo configurado.")
    canal = fields.Selection(
        CANAIS_CONTATO, string="Canal", required=True, default="telefone",
        help="Como o contato foi feito: WhatsApp, telefone ou balcão.")
    data = fields.Datetime(
        string="Data", default=fields.Datetime.now, required=True,
        help="Quando o contato foi feito.")
    user_id = fields.Many2one(
        "res.users", string="Quem contatou",
        default=lambda self: self.env.user,
        help="Usuário que registrou o contato.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", required=True,
        default=lambda self: self.env.company,
        help="Filial que fez o contato.")
    observacao = fields.Char(
        string="Observação",
        help="O que o paciente respondeu, se for útil para o próximo "
             "contato.")

    # "Último contato do paciente neste motivo" — lido a cada linha da lista.
    _gz_paciente_motivo_data_idx = models.Index(
        "(paciente_id, motivo, data DESC)")


class ResCompanyContatos(models.Model):
    _inherit = "res.company"

    gz_contato_intervalo_dias = fields.Integer(
        string="Não repetir contato antes de (dias)", default=30,
        help="Paciente procurado num motivo some da lista de contatos a "
             "fazer desse motivo por este número de dias. Zero = não "
             "esconde: o paciente continua na lista logo depois de "
             "contatado.")

    @api.constrains("gz_contato_intervalo_dias")
    def _check_gz_contato_intervalo_dias(self):
        for empresa in self:
            if empresa.gz_contato_intervalo_dias < 0:
                raise ValidationError(self.env._(
                    "O intervalo dos contatos a fazer de %(empresa)s não pode "
                    "ser negativo.", empresa=empresa.name))


class ResConfigSettingsContatos(models.TransientModel):
    _inherit = "res.config.settings"

    gz_contato_intervalo_dias = fields.Integer(
        related="company_id.gz_contato_intervalo_dias", readonly=False)


# ── Índices que servem a lista (função dos contatos, não das origens) ────
class ConsultaContatosIndice(models.Model):
    _inherit = "gz.clinica.consulta"

    # Ramo "retorno": vencidos e não agendados, por filial e data.
    _gz_contato_retorno_idx = models.Index(
        "(company_id, gz_retorno_previsto) WHERE gz_retorno_pendente")
    # "Sem consulta futura" (tratamento, em risco, inativo): só as consultas
    # em aberto, uma fração da tabela — sondagem por paciente sem ler o
    # histórico dele.
    _gz_contato_aberta_idx = models.Index(
        "(paciente_id, data_hora) WHERE estado NOT IN "
        + _ESTADOS_ENCERRADOS)


class PlanoTratamentoContatosIndice(models.Model):
    _inherit = "gz.clinica.plano.tratamento"

    # Ramos "orçamento" e "tratamento": só os planos ainda em aberto.
    _gz_contato_plano_idx = models.Index(
        "(company_id, data) WHERE estado IN "
        "('apresentado', 'aprovado', 'em_execucao')")


class ResPartnerContatosIndice(models.Model):
    _inherit = "res.partner"

    # Ramo "aniversário": mês × dia do nascimento, só de pacientes.
    _gz_contato_aniversario_idx = models.Index(
        "(" + EXPR_ANIVERSARIO + ") WHERE is_paciente "
        "AND data_nascimento IS NOT NULL")
    # Ramos "em risco" e "inativo": a última consulta finalizada.
    _gz_contato_ultima_consulta_idx = models.Index(
        "((" + EXPR_ULTIMA_CONSULTA + ")) WHERE is_paciente")
