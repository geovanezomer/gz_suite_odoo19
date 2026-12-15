# -*- coding: utf-8 -*-
"""Retrato diário da ocupação da agenda (upgrade clínico, REL-14, R3).

Disponibilidade não sai de SQL sem duplicar a regra da agenda (decisão
D8): o retrato é gravado por rotina diária, um registro por profissional e
dia, com

* **minutos disponíveis** = `gz_capacidade_minutos` (T1a): faixas da
  semana − ausências − dias fechados da filial. É a MESMA função do painel;
  agenda que não existe (feriado, férias) não conta como agenda vazia;
* **minutos agendados** = consultas do dia que não foram canceladas (a
  falta ocupou a agenda: o horário estava tomado);
* **realizados** (finalizadas), **falta** e **encaixes** (quantidade);
* **ocupação** = agendados ÷ disponíveis, em %. Agrupada, é a MÉDIA dos
  dias (`aggregator="avg"`), e o dia SEM minutos disponíveis fica com a
  ocupação vazia (NULL): o `AVG` do banco o ignora. Com 0 gravado, um
  encaixe num sábado sem grade puxaria a média da semana para baixo (é a
  mesma razão da D7 nos relatórios SQL).

Janela e congelamento: a rotina refaz [hoje − 7, hoje + 30] no fuso da
filial do profissional. O que ficou mais de 7 dias para trás não muda mais
— nem que alguém mexa depois na grade, na ausência ou na consulta daquele
dia. O histórico começa no primeiro dia em que a rotina rodou.

Um dia sem minutos disponíveis e sem consulta não tem retrato (não há
agenda a medir); se o dia PERDEU a agenda depois de retratado (ausência
lançada depois), o retrato dele sai.
"""
import logging
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

from .consulta_horarios import PASSO_PADRAO
from .relatorio_atendimento import DIAS_SEMANA

_logger = logging.getLogger(__name__)

#: Dias para trás que a rotina ainda corrige; antes disso o retrato congela.
DIAS_PASSADOS = 7
#: Dias à frente retratados (agenda já marcada).
DIAS_FUTUROS = 30
#: Teto do laço por empresa (cinco filiais nesta base).
MAX_EMPRESAS = 100
#: Estados que NÃO ocupam a agenda do dia. A falta ocupa: o horário estava
#: tomado e ninguém mais pôde usá-lo.
ESTADOS_FORA_DA_AGENDA = ("cancelada",)
#: Campos que a rotina grava (os demais são calculados a partir deles).
CAMPOS_DO_RETRATO = (
    "company_id", "profissional_id", "data", "minutos_disponiveis",
    "minutos_agendados", "minutos_realizados", "minutos_falta", "encaixes",
    "ocupacao_pct")


class GzClinicaOcupacaoDia(models.Model):
    _name = "gz.clinica.ocupacao.dia"
    _description = "Ocupação da agenda no dia"
    _order = "data desc, profissional_id"

    company_id = fields.Many2one(
        "res.company", string="Unidade", index=True, required=True,
        help="Filial do profissional no dia.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", index=True, required=True,
        ondelete="cascade",
        help="De quem é a agenda.")
    data = fields.Date(
        string="Data", index=True, required=True,
        help="Dia do retrato, no fuso da filial.")
    dia_semana = fields.Selection(
        DIAS_SEMANA, string="Dia da semana", compute="_compute_dia_semana",
        store=True,
        help="Dia da semana da data. Campo próprio porque o relatório só "
             "agrupa datas por dia, semana, mês, trimestre e ano.")
    minutos_disponiveis = fields.Integer(
        string="Minutos disponíveis",
        help="Faixas de atendimento do dia, menos ausências e fechamentos.")
    minutos_agendados = fields.Integer(
        string="Minutos agendados",
        help="Consultas marcadas no dia, exceto canceladas.")
    minutos_realizados = fields.Integer(
        string="Minutos realizados",
        help="Consultas finalizadas no dia.")
    minutos_falta = fields.Integer(
        string="Minutos de falta",
        help="Consultas com falta do paciente no dia.")
    encaixes = fields.Integer(
        string="Encaixes",
        help="Consultas marcadas como encaixe no dia.")
    ocupacao_pct = fields.Float(
        string="Ocupação média diária %", aggregator="avg",
        help="Minutos agendados ÷ minutos disponíveis, em %. Agrupado, é a "
             "MÉDIA dos dias — não a soma. Dia sem agenda fica vazio e não "
             "entra na média; encaixe pode passar de 100%.")
    horas_disponiveis = fields.Float(
        string="Horas disponíveis", compute="_compute_horas", store=True,
        digits=(16, 1),
        help="Minutos disponíveis em horas.")
    horas_agendadas = fields.Float(
        string="Horas agendadas", compute="_compute_horas", store=True,
        digits=(16, 1),
        help="Minutos agendados em horas.")
    horas_realizadas = fields.Float(
        string="Horas realizadas", compute="_compute_horas", store=True,
        digits=(16, 1),
        help="Minutos realizados em horas.")
    horas_falta = fields.Float(
        string="Horas de falta", compute="_compute_horas", store=True,
        digits=(16, 1),
        help="Minutos de falta em horas.")

    _profissional_dia_unico = models.UniqueIndex(
        "(profissional_id, data)",
        "Já existe o retrato deste profissional neste dia.")

    # ------------------------------------------------------------------
    # Campos calculados
    # ------------------------------------------------------------------
    @api.depends("data")
    def _compute_dia_semana(self):
        for rec in self:
            rec.dia_semana = str(rec.data.isoweekday()) if rec.data else False

    @api.depends("minutos_disponiveis", "minutos_agendados",
                 "minutos_realizados", "minutos_falta")
    def _compute_horas(self):
        for rec in self:
            rec.horas_disponiveis = rec.minutos_disponiveis / 60.0
            rec.horas_agendadas = rec.minutos_agendados / 60.0
            rec.horas_realizadas = rec.minutos_realizados / 60.0
            rec.horas_falta = rec.minutos_falta / 60.0

    # ------------------------------------------------------------------
    # Rotina diária
    # ------------------------------------------------------------------
    @api.model
    def _cron_gz_ocupacao_retratar(self, limite=500):
        """Refaz o retrato da janela [hoje − 7, hoje + 30] de cada filial.

        Laço por empresa (o "hoje" e o fuso são da filial), teto `limite`
        de PROFISSIONAIS por rodada (cada um leva os 38 dias da janela) e
        savepoint por filial e por profissional: um com problema não aborta
        os demais. Idempotente: rodar de novo atualiza os mesmos registros
        (`UniqueIndex` profissional × dia).

        :returns: quantos profissionais foram retratados.
        """
        feitos = 0
        empresas = self.env["res.company"].sudo().search(
            [], order="id", limit=MAX_EMPRESAS)
        profissionais = self.env["hr.employee"].sudo().search([
            ("company_id", "in", empresas.ids),
            ("is_profissional_saude", "=", True),
        ], order="company_id, id", limit=limite)
        if len(profissionais) >= limite:
            _logger.warning(
                "Ocupação: teto de %s profissionais por rodada atingido; "
                "os seguintes ficam sem retrato até o teto subir", limite)
        for empresa, profs in profissionais.grouped("company_id").items():
            try:
                with self.env.cr.savepoint():
                    feitos += self._gz_retratar(profs)
            except Exception:  # noqa: BLE001 — uma filial não derruba as demais
                _logger.exception(
                    "Ocupação: o retrato da filial %s falhou", empresa.id)
        return feitos

    @api.model
    def _gz_janela(self, empresa):
        """(primeiro, último) dia que a rotina ainda pode gravar, no fuso
        da filial. Antes do primeiro, o retrato está congelado."""
        hoje = empresa._gz_hoje()
        return (hoje - timedelta(days=DIAS_PASSADOS),
                hoje + timedelta(days=DIAS_FUTUROS))

    @api.model
    def _gz_retratar(self, profissionais):
        """Grava ou atualiza o retrato de cada profissional na janela da
        filial dele. Nunca toca dia anterior à janela (congelado).

        :param profissionais: recordset de hr.employee
        :returns: quantos profissionais foram gravados sem erro.
        """
        feitos = 0
        Consulta = self.env["gz.clinica.consulta"]
        profs = profissionais.sudo().exists()
        for empresa, profs_empresa in profs.grouped("company_id").items():
            if not empresa:
                continue
            de, ate = self._gz_janela(empresa)
            dias = [de + timedelta(days=n) for n in range((ate - de).days + 1)]
            capacidade = {
                dia: Consulta.gz_capacidade_minutos(profs_empresa, dia, dia)
                for dia in dias}
            agenda = self._gz_agenda(profs_empresa, de, ate, empresa)
            existentes = defaultdict(dict)
            for retrato in self.sudo().search([
                    ("profissional_id", "in", profs_empresa.ids),
                    ("data", ">=", de), ("data", "<=", ate)]):
                existentes[retrato.profissional_id.id][retrato.data] = retrato
            for prof in profs_empresa:
                try:
                    with self.env.cr.savepoint():
                        self._gz_gravar_profissional(
                            prof, empresa, dias, capacidade,
                            agenda.get(prof.id, {}),
                            existentes.get(prof.id, {}))
                    feitos += 1
                except Exception:  # noqa: BLE001 — um não derruba os demais
                    _logger.exception(
                        "Ocupação: o retrato do profissional %s falhou",
                        prof.id)
        return feitos

    @api.model
    def _gz_agenda(self, profissionais, de, ate, empresa):
        """Minutos e encaixes de cada profissional por dia LOCAL da filial.

        Uma busca para a janela inteira; os limites do dia vêm de
        `_gz_para_utc` e o dia de cada consulta de `_gz_local` (fonte única
        do fuso, T1a). A duração é a da consulta, com o mesmo padrão da
        agenda quando falta.

        :returns: ``{employee_id: {date: {"agendados", "realizados",
            "falta", "encaixes"}}}``
        """
        Consulta = self.env["gz.clinica.consulta"].sudo()
        inicio = Consulta._gz_para_utc(de, 0.0, company=empresa)
        fim = Consulta._gz_para_utc(ate + timedelta(days=1), 0.0,
                                    company=empresa)
        consultas = Consulta.search_fetch([
            ("profissional_id", "in", profissionais.ids),
            ("data_hora", ">=", inicio),
            ("data_hora", "<", fim),
            ("estado", "not in", ESTADOS_FORA_DA_AGENDA),
        ], ["profissional_id", "data_hora", "duracao_minutos", "estado",
            "is_encaixe"])
        agenda = defaultdict(lambda: defaultdict(lambda: {
            "agendados": 0, "realizados": 0, "falta": 0, "encaixes": 0}))
        for consulta in consultas:
            dia = consulta._gz_local(consulta.data_hora, company=empresa).date()
            minutos = consulta.duracao_minutos or PASSO_PADRAO
            conta = agenda[consulta.profissional_id.id][dia]
            conta["agendados"] += minutos
            if consulta.estado == "finalizada":
                conta["realizados"] += minutos
            elif consulta.estado == "falta":
                conta["falta"] += minutos
            if consulta.is_encaixe:
                conta["encaixes"] += 1
        return agenda

    def _gz_gravar_profissional(self, profissional, empresa, dias,
                                capacidade, agenda, existentes):
        """Cria, atualiza ou apaga os retratos de UM profissional.

        Só escreve o que mudou (rodar duas vezes não gera escrita nem
        registro novo). Depois, a ocupação dos dias sem minutos
        disponíveis vai a NULL — o ORM grava 0 em Float vazio
        (`fields_numeric.py`, `convert_to_column`), e 0 entraria na média.
        """
        Retrato = self.sudo()
        criar, apagar = [], Retrato.browse()
        for dia in dias:
            disponiveis = capacidade[dia].get(profissional.id, 0)
            minutos = agenda.get(dia)
            atual = existentes.get(dia)
            if not disponiveis and not minutos:
                apagar |= atual or Retrato.browse()
                continue
            valores = self._gz_valores_do_dia(
                empresa, profissional, dia, disponiveis, minutos or {})
            if not atual:
                criar.append(valores)
                continue
            mudou = {campo: valor for campo, valor in valores.items()
                     if self._gz_difere(atual, campo, valor)}
            if mudou:
                atual.write(mudou)
        if apagar:
            apagar.unlink()
        if criar:
            Retrato.create(criar)
        Retrato.flush_model(CAMPOS_DO_RETRATO)
        self.env.cr.execute(SQL(
            "UPDATE %s SET ocupacao_pct = NULL"
            " WHERE profissional_id = %s AND data BETWEEN %s AND %s"
            " AND minutos_disponiveis = 0 AND ocupacao_pct IS NOT NULL",
            SQL.identifier(self._table), profissional.id, dias[0], dias[-1]))
        Retrato.invalidate_model(["ocupacao_pct"])

    @api.model
    def _gz_valores_do_dia(self, empresa, profissional, dia, disponiveis,
                           minutos):
        agendados = minutos.get("agendados", 0)
        return {
            "company_id": empresa.id,
            "profissional_id": profissional.id,
            "data": dia,
            "minutos_disponiveis": disponiveis,
            "minutos_agendados": agendados,
            "minutos_realizados": minutos.get("realizados", 0),
            "minutos_falta": minutos.get("falta", 0),
            "encaixes": minutos.get("encaixes", 0),
            "ocupacao_pct": (round(agendados * 100.0 / disponiveis, 2)
                             if disponiveis else 0.0),
        }

    @staticmethod
    def _gz_difere(registro, campo, valor):
        atual = registro[campo]
        if isinstance(atual, models.BaseModel):
            atual = atual.id
        return atual != valor
