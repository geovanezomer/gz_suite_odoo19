# -*- coding: utf-8 -*-
"""Agenda na tela: cor por tipo, hachurado, feriados e título (tarefa T1b).

Tudo aqui serve à visão calendar de `gz.clinica.consulta`
(`views/consulta_views.xml`) e usa só recursos nativos do calendário do
Odoo 19 — nenhuma tela nova:

* **cor fixa por tipo de agendamento** — `gz_cor_agenda`, inteiro
  calculado e NÃO gravado. A visão faz de um inteiro uma cor estável
  (`web/.../calendar/utils.js`, `getColor`); seleção ou texto pegariam a
  cor pela ordem de chegada e o "Retorno" mudaria de cor de uma semana
  para outra. Com `<field name="tipo_visita" filters="1"/>`, a legenda do
  painel lateral herda a cor do evento (`calendar_model.js`,
  `makeFilterDynamic`);
* **hachurado = agendada sem confirmação; riscado = falta** —
  `is_hatched`/`is_striked`, os nomes que o modelo JS lê do registro
  (`calendar_model.js`, `normalizeRecord`), no mesmo padrão de
  `hr_holidays/models/hr_leave.py`;
* **feriados e recessos sombreados** — `get_unusual_days`, chamado pelo
  calendário quando a visão tem `show_unusual_days="1"`, lendo
  `gz.clinica.fechamento` pela mesma função que a agenda usa;
* **título "Paciente · Tipo"** — só com a chave de contexto
  `gz_agenda_titulo` (posta nas ações em que o calendário é a primeira
  visão). Fora dela, o rótulo global da consulta não muda.
"""
from datetime import timedelta

from odoo import api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo

# Índice da paleta do Odoo (o mesmo do seletor de cor do kanban):
# 1 vermelho, 2 laranja, 4 azul-claro, 7 verde-azulado, 10 verde,
# 11 violeta. Fixo por tipo: a recepção aprende a cor uma vez.
# Valores de TIPOS_AGENDAMENTO (gz_selecoes.py); tipo sem cor aqui sai
# cinza (0) — `test_cor_fixa_por_tipo` acusa.
COR_POR_TIPO = {
    "consulta": 4,
    "retorno": 10,
    "urgencia": 1,
    "encaixe": 2,
    "teleatendimento": 11,
    "sessao": 7,
}

# Teto do intervalo pedido pelo calendário (a escala "ano" pede 366
# dias; nenhuma escala pede mais). Protege a RPC pública de um intervalo
# absurdo vindo de fora.
DIAS_MAXIMOS = 400


class ConsultaAgendaVisual(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_cor_agenda = fields.Integer(
        string="Cor na agenda",
        compute="_compute_gz_agenda_visual",
        help="Cor do evento na agenda, fixa por tipo de agendamento "
             "(consulta, retorno, urgência, encaixe, teleatendimento, "
             "sessão). Calculada; não é gravada.")
    is_hatched = fields.Boolean(
        string="Hachurado na agenda",
        compute="_compute_gz_agenda_visual",
        help="Agendada e ainda sem a confirmação do paciente: aparece "
             "hachurada na agenda, para a recepção saber quem confirmar.")
    is_striked = fields.Boolean(
        string="Riscado na agenda",
        compute="_compute_gz_agenda_visual",
        help="Falta: aparece riscada na agenda. O horário continua "
             "visível para a recepção remarcar.")

    @api.depends("tipo_visita", "estado", "gz_confirmada")
    def _compute_gz_agenda_visual(self):
        for rec in self:
            rec.gz_cor_agenda = COR_POR_TIPO.get(rec.tipo_visita, 0)
            rec.is_hatched = (rec.estado == "agendada"
                              and rec.gz_confirmada != "confirmada")
            rec.is_striked = rec.estado == "falta"

    @api.depends("paciente_id", "tipo_visita")
    @api.depends_context("gz_agenda_titulo")
    def _compute_display_name(self):
        """Na agenda, "Paciente · Tipo"; fora dela, o rótulo de sempre.

        A data e a hora já estão na grade do calendário, e o código não
        diz nada a quem olha a semana. Fica atrás de uma chave de contexto
        para não mudar o rótulo que o resto do sistema usa (listas,
        campos de ligação, chatter, MCP).
        """
        if not self.env.context.get("gz_agenda_titulo"):
            super()._compute_display_name()
            return
        for rec in self:
            rec.display_name = gz_rotulo(
                rec, ["paciente_id", "tipo_visita"], sep=" · ")

    @api.model
    def get_unusual_days(self, date_from, date_to=None):
        """Dias em que a clínica não atende, para o calendário sombrear.

        Chamado pela visão com `show_unusual_days="1"`
        (`calendar_model.js`, `fetchUnusualDays`) com o início e o fim do
        intervalo LOCAL em texto UTC ("AAAA-MM-DD HH:MM:SS"); devolve
        `{"AAAA-MM-DD": bool}`, um item por dia local — mesmo formato de
        `resource.calendar._get_unusual_days`.

        * Datas no fuso da filial (`res.company._gz_fuso`), não no do
          navegador: o fim da semana chega como "domingo 02:59:59" UTC e é
          sábado na clínica.
        * Fechamento GERAL apenas (`gz_dias_fechados` sem profissional):
          o parcial não fecha a clínica — a mesma regra da grade de
          horários.
        * Várias filiais selecionadas (`env.companies`, que o cliente web
          monta com o seletor de empresas): sombreia o dia em que TODAS
          estão fechadas. O sombreado diz "ninguém atende"; o feriado
          municipal de uma unidade não pode apagar o dia das outras na
          tela de quem vê a rede.
        """
        self.check_access("read")
        inicio = self._gz_local(date_from)
        if not inicio:
            return {}
        inicio = inicio.date()
        fim = self._gz_local(date_to).date() if date_to else inicio
        if fim < inicio or (fim - inicio).days > DIAS_MAXIMOS:
            return {}

        Fechamento = self.env["gz.clinica.fechamento"]
        fechados = None
        for empresa in self.env.companies:
            dias = Fechamento.gz_dias_fechados(inicio, fim, company=empresa)
            fechados = dias if fechados is None else fechados & dias
        fechados = fechados or set()

        return {
            fields.Date.to_string(inicio + timedelta(days=n)):
                (inicio + timedelta(days=n)) in fechados
            for n in range((fim - inicio).days + 1)
        }
