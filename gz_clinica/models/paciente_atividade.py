# -*- coding: utf-8 -*-
"""Paciente ativo, em risco e inativo (upgrade clínico, decisões D3, Q2, D19).

Fato gravado, classificação calculada
-------------------------------------
* **Fato** — a primeira consulta e a última consulta médica e odontológica
  ficam gravadas no paciente (`compute` gravado com `sudo`, sem rotina). O
  recálculo é disparado pelas próprias consultas (`consulta_ids.estado`,
  `.data_hora`, `.is_odontologica`): finalizar, remarcar ou lançar uma
  consulta retroativa já corrige as datas, inclusive na migração.
* **Classificação** — ativo, em risco, inativo ou nunca atendido sai das
  datas e das janelas da EMPRESA ATIVA na hora da leitura. Não é gravada:
  classificação gravada que depende de "hoje" envelhece sem um cron.
  O `search=` traduz a situação num domínio de data, então a régua do
  WhatsApp e as listas filtram "inativos" sem rotina noturna.

Desempenho
----------
O cálculo das datas faz UM `_read_group` para o lote de pacientes
(`paciente_id in lote`, `estado = 'finalizada'`, agrupado por paciente e
área), servido pelo índice `(paciente_id, company_id, data_hora DESC)
WHERE estado = 'finalizada'`. Nunca varre as consultas do paciente uma a
uma, nem as de todos os pacientes.

Regras de leitura
-----------------
* "Em risco depois de N meses" = a última consulta (data LOCAL da filial)
  é anterior a "hoje − N meses". O relatório SQL usa a mesma conta, com o
  fuso de cada filial (`relatorio_paciente.py`).
* A situação do paciente é a MELHOR das duas áreas: quem não volta ao
  médico mas está em tratamento odontológico ainda frequenta a clínica.
* Paciente ativo (atendido na janela) ≠ associado ativo (vínculo do
  convênio, `tem_convenio_ativo`).
"""
from datetime import datetime, time

import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .gz_selecoes import SITUACAO_PACIENTE

#: Ordem de "melhor" situação entre as duas áreas.
_ORDEM_SITUACAO = {"ativo": 0, "em_risco": 1, "inativo": 2}

#: Grupos que veem a faixa-resumo e a próxima consulta (a equipe da clínica).
GRUPOS_FAIXA = ("gz_clinica.group_recepcao,gz_clinica.group_enfermagem,"
                "gz_clinica.group_medico,gz_clinica.group_dentista,"
                "gz_clinica.group_gestor,base.group_system")


def _classificar(ultima, limite_risco, limite_inativo):
    """Situação de UMA área a partir da última consulta (UTC ingênuo)."""
    if not ultima:
        return False
    if ultima >= limite_risco:
        return "ativo"
    if ultima >= limite_inativo:
        return "em_risco"
    return "inativo"


class ResPartnerAtividade(models.Model):
    _inherit = "res.partner"

    # ── Fatos gravados (declarados na onda 0; cálculo da T8) ────────────
    gz_primeira_consulta_em = fields.Datetime(
        string="Primeira consulta em", readonly=True, copy=False,
        compute="_compute_gz_datas_consulta", store=True,
        compute_sudo=True,
        help="Data da primeira consulta finalizada do paciente, em "
             "qualquer filial e área.")
    gz_ultima_consulta_medica_em = fields.Datetime(
        string="Última consulta médica em", readonly=True, copy=False,
        compute="_compute_gz_datas_consulta", store=True,
        compute_sudo=True,
        help="Data da última consulta MÉDICA finalizada. Base da situação "
             "do paciente na área médica.")
    gz_ultima_consulta_odonto_em = fields.Datetime(
        string="Última consulta odontológica em", readonly=True, copy=False,
        compute="_compute_gz_datas_consulta", store=True,
        compute_sudo=True,
        help="Data da última consulta ODONTOLÓGICA finalizada. Base da "
             "situação do paciente na odontologia.")

    # ── Classificação calculada na leitura (não gravada) ────────────────
    gz_situacao_paciente = fields.Selection(
        SITUACAO_PACIENTE, string="Situação do paciente",
        compute="_compute_gz_situacao",
        search="_search_gz_situacao_paciente",
        help="Ativo, em risco ou inativo pela última consulta finalizada "
             "e pelas janelas da empresa ativa (Configurações > Pacientes "
             "ativos). Vale a melhor das duas áreas, médica e "
             "odontológica. \"Nunca atendido\" = paciente sem consulta "
             "finalizada. Não confundir com associado ativo, que é o "
             "vínculo do convênio.")
    gz_situacao_medica = fields.Selection(
        SITUACAO_PACIENTE, string="Situação na área médica",
        compute="_compute_gz_situacao",
        help="Situação pela última consulta MÉDICA e pelas janelas "
             "médicas da empresa ativa.")
    gz_situacao_odonto = fields.Selection(
        SITUACAO_PACIENTE, string="Situação na odontologia",
        compute="_compute_gz_situacao",
        help="Situação pela última consulta ODONTOLÓGICA e pelas janelas "
             "de odontologia da empresa ativa.")
    gz_proxima_consulta_em = fields.Datetime(
        string="Próxima consulta", compute="_compute_gz_proxima_consulta",
        compute_sudo=True, groups=GRUPOS_FAIXA,
        help="Primeira consulta AGENDADA de hoje em diante, em qualquer "
             "filial — o mesmo conjunto do botão Agendamentos. Mostra só a "
             "data: nada clínico.")

    @api.depends("consulta_ids.estado", "consulta_ids.data_hora",
                 "consulta_ids.is_odontologica")
    def _compute_gz_datas_consulta(self):
        """Primeira e últimas consultas finalizadas, num `_read_group` só.

        Roda com `sudo` (`compute_sudo`): o paciente é do grupo, e a
        consulta de qualquer uma das cinco filiais conta.
        """
        ids = [pid for pid in self._origin.ids if pid]
        datas = {}
        if ids:
            grupos = self.env["gz.clinica.consulta"].with_context(
                active_test=False)._read_group(
                [("paciente_id", "in", ids), ("estado", "=", "finalizada")],
                ["paciente_id", "is_odontologica"],
                ["data_hora:min", "data_hora:max"])
            for paciente, odonto, primeira, ultima in grupos:
                dado = datas.setdefault(paciente.id, {})
                dado["primeira"] = min(
                    filter(None, (dado.get("primeira"), primeira)))
                dado["odonto" if odonto else "medica"] = ultima
        for rec in self:
            dado = datas.get(rec._origin.id, {})
            rec.gz_primeira_consulta_em = dado.get("primeira", False)
            rec.gz_ultima_consulta_medica_em = dado.get("medica", False)
            rec.gz_ultima_consulta_odonto_em = dado.get("odonto", False)

    @api.depends("is_paciente", "gz_ultima_consulta_medica_em",
                 "gz_ultima_consulta_odonto_em")
    @api.depends_context("company")
    def _compute_gz_situacao(self):
        limites = self.env.company._gz_limites_situacao_paciente()
        for rec in self:
            medica = _classificar(rec.gz_ultima_consulta_medica_em,
                                  *limites["medica"])
            odonto = _classificar(rec.gz_ultima_consulta_odonto_em,
                                  *limites["odonto"])
            nunca = "nunca" if rec.is_paciente else False
            rec.gz_situacao_medica = medica or nunca
            rec.gz_situacao_odonto = odonto or nunca
            rec.gz_situacao_paciente = min(
                filter(None, (medica, odonto)), key=_ORDEM_SITUACAO.get,
                default=nunca)

    def _search_gz_situacao_paciente(self, operator, value):
        """A situação como domínio de DATA (janelas da empresa ativa).

        Espelha `_compute_gz_situacao`: a melhor das duas áreas. `=` chega
        aqui como `in`; `!=`/`not in` o Odoo resolve negando este domínio.
        """
        if operator != "in":
            return NotImplemented
        limites = self.env.company._gz_limites_situacao_paciente()
        med, odo = "gz_ultima_consulta_medica_em", "gz_ultima_consulta_odonto_em"
        (med_risco, med_inativo) = limites["medica"]
        (odo_risco, odo_inativo) = limites["odonto"]

        def antes(campo, limite):   # sem data, ou data anterior ao limite
            return Domain(campo, "=", False) | Domain(campo, "<", limite)

        sem_datas = Domain(med, "=", False) & Domain(odo, "=", False)
        ativo = Domain(med, ">=", med_risco) | Domain(odo, ">=", odo_risco)
        em_risco = (antes(med, med_risco) & antes(odo, odo_risco)
                    & (Domain(med, ">=", med_inativo)
                       | Domain(odo, ">=", odo_inativo)))
        inativo = (antes(med, med_inativo) & antes(odo, odo_inativo)
                   & ~sem_datas)
        por_valor = {
            "ativo": ativo, "em_risco": em_risco, "inativo": inativo,
            "nunca": sem_datas & Domain("is_paciente", "=", True),
            False: sem_datas & Domain("is_paciente", "=", False),
        }
        return Domain.OR(por_valor[v] for v in value if v in por_valor)

    def _compute_gz_proxima_consulta(self):
        """A primeira agendada de hoje em diante (mesmo domínio do botão
        Agendamentos, `_gz_dominio_agendamentos`), num `_read_group`."""
        reais = self.browse([pid for pid in self._origin.ids if pid])
        proximas = {}
        if reais:
            proximas = {
                paciente.id: inicio
                for paciente, inicio in self.env[
                    "gz.clinica.consulta"]._read_group(
                    reais._gz_dominio_agendamentos(), ["paciente_id"],
                    ["data_hora:min"])}
        for rec in self:
            rec.gz_proxima_consulta_em = proximas.get(rec._origin.id, False)


class ResCompanyAtividade(models.Model):
    _inherit = "res.company"

    gz_paciente_risco_meses = fields.Integer(
        string="Médico: em risco depois de (meses)", default=6,
        help="Paciente sem consulta médica há mais que isto passa a "
             "\"em risco\".")
    gz_paciente_inativo_meses = fields.Integer(
        string="Médico: inativo depois de (meses)", default=12,
        help="Paciente sem consulta médica há mais que isto passa a "
             "\"inativo\". Precisa ser maior que a janela de risco.")
    gz_paciente_risco_meses_odonto = fields.Integer(
        string="Odonto: em risco depois de (meses)", default=3,
        help="Paciente sem consulta odontológica há mais que isto passa a "
             "\"em risco\".")
    gz_paciente_inativo_meses_odonto = fields.Integer(
        string="Odonto: inativo depois de (meses)", default=6,
        help="Paciente sem consulta odontológica há mais que isto passa a "
             "\"inativo\". Precisa ser maior que a janela de risco.")

    @api.constrains("gz_paciente_risco_meses", "gz_paciente_inativo_meses",
                    "gz_paciente_risco_meses_odonto",
                    "gz_paciente_inativo_meses_odonto")
    def _check_gz_janelas_paciente(self):
        for empresa in self:
            areas = (
                (self.env._("médica"), empresa.gz_paciente_risco_meses,
                 empresa.gz_paciente_inativo_meses),
                (self.env._("odontológica"),
                 empresa.gz_paciente_risco_meses_odonto,
                 empresa.gz_paciente_inativo_meses_odonto),
            )
            for area, risco, inativo in areas:
                if not 0 < risco < inativo:
                    raise ValidationError(self.env._(
                        "Janelas de paciente da área %(area)s inválidas em "
                        "%(empresa)s: \"em risco\" (%(risco)s meses) precisa "
                        "ser maior que zero e menor que \"inativo\" "
                        "(%(inativo)s meses).",
                        area=area, empresa=empresa.name, risco=risco,
                        inativo=inativo))

    def _gz_limites_situacao_paciente(self):
        """`{"medica": (limite_risco, limite_inativo), "odonto": (...)}`.

        Cada limite é o INÍCIO do dia local "hoje − N meses" da filial,
        convertido para UTC ingênuo (o formato do `Datetime` gravado):
        `ultima >= limite` ⇔ a data local da última consulta não passou da
        janela. Mesma conta do relatório SQL (`relatorio_paciente.py`).
        Chamado num conjunto vazio, vale a empresa ativa.
        """
        empresa = self[:1] or self.env.company
        fuso = empresa._gz_fuso()
        hoje = pytz.UTC.localize(fields.Datetime.now()).astimezone(
            fuso).date()

        def limite(meses):
            dia = hoje - relativedelta(months=meses)
            return fuso.localize(datetime.combine(dia, time.min)).astimezone(
                pytz.UTC).replace(tzinfo=None)

        return {
            "medica": (limite(empresa.gz_paciente_risco_meses),
                       limite(empresa.gz_paciente_inativo_meses)),
            "odonto": (limite(empresa.gz_paciente_risco_meses_odonto),
                       limite(empresa.gz_paciente_inativo_meses_odonto)),
        }


class ResConfigSettingsAtividade(models.TransientModel):
    _inherit = "res.config.settings"

    gz_paciente_risco_meses = fields.Integer(
        related="company_id.gz_paciente_risco_meses", readonly=False)
    gz_paciente_inativo_meses = fields.Integer(
        related="company_id.gz_paciente_inativo_meses", readonly=False)
    gz_paciente_risco_meses_odonto = fields.Integer(
        related="company_id.gz_paciente_risco_meses_odonto", readonly=False)
    gz_paciente_inativo_meses_odonto = fields.Integer(
        related="company_id.gz_paciente_inativo_meses_odonto",
        readonly=False)
