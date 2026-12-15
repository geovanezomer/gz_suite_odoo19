# -*- coding: utf-8 -*-
"""Assistente "Escolher horário": remarcar e agendar retorno (A5, 12/10/2026).

O assistente abria em "agora" e pedia data e hora digitadas no escuro, mais
"Origem" e "Motivo" em texto obrigatório (parecer_ux A13): a recepção
chutava um horário, levava o erro de conflito ou de agenda e tentava outro.

Agora ele lista as próximas vagas por dia, com a hora local da filial do
profissional, e a recepcionista só escolhe. As vagas vêm da GRADE ÚNICA
(`gz_horarios_disponiveis`, a mesma do portal, do app, da extensão e do
MCP): o assistente não calcula agenda, apresenta. Campos: profissional,
serviço, "Quem pediu" e um detalhe opcional. Sem vaga, diz por quê e
oferece o encaixe com motivo — a única data digitada que sobrou.

"Agendar retorno" (`action_gz_agendar_retorno`) abre o mesmo assistente no
modo retorno: tipo "Retorno", o profissional da consulta e as vagas a
partir da semana da data prevista.

A regra mora no MODELO: remarcar é `gz_remarcar` e marcar o retorno é
`gz_agendar_retorno`. Depois de confirmar, o assistente abre a consulta
que o modelo devolveu — a NOVA, quando a origem é falta ou cancelada (D15).

Contrato de quem cria o assistente por código (MCP `mcp_agenda.py`,
extensão `gz_clinica_recepcao/controllers/api.py`): `consulta_id`,
`data_hora_nova`, `motivo`, `manter_profissional` e `action_reagendar()`
continuam valendo — sem vagas na lista, o horário informado é o usado.
"""
from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import clean_context

from ..models.consulta_reagendamento import QUEM_PEDIU_REMARCACAO
from ..models.gz_selecoes import TIPOS_AGENDAMENTO

#: Dias varridos a partir de "Vagas a partir de" (o mesmo padrão de
#: `gz_proximos_horarios`).
DIAS_JANELA = 14

#: A varredura para no fim do dia em que a lista chega a este número: mais
#: que isso não ajuda a decidir, e a recepção muda a data para ver adiante.
LIMITE_VAGAS = 24

DIAS_SEMANA = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


class ReagendarWizard(models.TransientModel):
    _name = "gz.clinica.reagendar.wizard"
    _description = "Escolher horário (remarcar ou agendar retorno)"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True,
        readonly=True,
        help="Consulta a remarcar; no retorno, a consulta de origem.")
    modo = fields.Selection(
        [("remarcar", "Remarcar"), ("retorno", "Agendar retorno")],
        string="O que fazer", required=True, default="remarcar",
        help="Remarcar a consulta ou marcar o retorno dela.")
    consulta_estado = fields.Selection(
        related="consulta_id.estado", string="Situação da consulta",
        help="Falta e cancelada não mudam: a remarcação cria consulta nova.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", readonly=True,
        help="Paciente da consulta.")
    data_hora_atual = fields.Datetime(
        "Data/Hora Atual", readonly=True, help="Horário marcado hoje.")
    atual_texto = fields.Char(
        "Horário atual", compute="_compute_atual_texto",
        help="Horário marcado hoje, na hora local da filial.")
    retorno_previsto = fields.Date(
        related="consulta_id.gz_retorno_previsto",
        string="Retorno previsto para",
        help="Data que o profissional indicou para o retorno.")

    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional",
        domain=[("is_profissional_saude", "=", True)],
        help="Quem atende no horário escolhido. Trocar mostra as vagas "
             "dele.")
    tipo_consulta_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Serviço",
        help="O que será feito: define a duração da vaga e vai para a "
             "consulta.")
    tipo_visita = fields.Selection(
        TIPOS_AGENDAMENTO, string="Tipo",
        help="Tipo de agendamento. No retorno, \"Retorno\"; no encaixe, "
             "a consulta passa a \"Encaixe\".")
    motivo_tipo = fields.Selection(
        QUEM_PEDIU_REMARCACAO, string="Quem pediu", required=True,
        default="paciente",
        help="Remarcação pedida pelo PACIENTE e imposta pela CLÍNICA ou "
             "pelo PROFISSIONAL exigem respostas diferentes: a primeira é "
             "perfil de falta, as outras são problema de escala.")
    motivo = fields.Char(
        "Detalhe",
        help="Opcional: o que aconteceu. Fica no histórico da consulta.")
    manter_profissional = fields.Boolean(
        "Manter o profissional da consulta",
        help="Para quem cria o assistente por código (MCP, extensão): "
             "ignora o profissional informado e mantém o da consulta.")

    data_inicio = fields.Date(
        "Vagas a partir de",
        help="Primeiro dia da lista de vagas (nunca antes de hoje). Mude "
             "para ver outras datas.")
    vaga_ids = fields.One2many(
        "gz.clinica.reagendar.vaga", "wizard_id", string="Vagas",
        help="Próximas vagas do profissional, por dia, na hora local da "
             "filial. Ligue \"Escolher\" no horário desejado.")
    tem_vagas = fields.Boolean(
        compute="_compute_tem_vagas", string="Tem vagas",
        help="Há vaga na lista.")
    sem_vaga_texto = fields.Char(
        "Sem vaga", readonly=True,
        help="Por que não há vaga no período.")
    vagas_chave = fields.Char(
        "Lista montada para",
        help="Profissional, serviço e data da lista atual: evita varrer a "
             "agenda de novo quando nada disso mudou.")
    horario_escolhido = fields.Char(
        "Horário escolhido", compute="_compute_horario_escolhido",
        help="O horário que será gravado, na hora local da filial.")

    encaixe = fields.Boolean(
        "Encaixar fora da agenda",
        help="Marcar num horário que não está na lista (fora da agenda do "
             "profissional), com o motivo. Ausência e conflito continuam "
             "bloqueando.")
    encaixe_motivo = fields.Char(
        "Motivo do encaixe",
        help="Obrigatório no encaixe: fica registrado na consulta.")
    data_hora_nova = fields.Datetime(
        "Data e hora do encaixe",
        help="Horário do encaixe, digitado. Na escolha pela lista é "
             "preenchido sozinho.")

    # ── Padrões ─────────────────────────────────────────────────────────
    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        contexto = self.env.context
        consulta_id = (vals.get("consulta_id")
                       or contexto.get("default_consulta_id")
                       or (contexto.get("active_model") == "gz.clinica.consulta"
                           and contexto.get("active_id")))
        consulta = self.env["gz.clinica.consulta"].browse(
            consulta_id or []).exists()
        if not consulta:
            return vals
        modo = vals.get("modo") or contexto.get("default_modo") or "remarcar"
        profissional = consulta.profissional_id
        if modo == "retorno":
            servico = self.env["gz.clinica.consulta"]._gz_servico_padrao(
                profissional)
            tipo = "retorno"
        else:
            servico = consulta.tipo_consulta_id
            tipo = consulta.tipo_visita
        padroes = {
            "consulta_id": consulta.id,
            "paciente_id": consulta.paciente_id.id,
            "data_hora_atual": consulta.data_hora,
            "profissional_id": profissional.id,
            "tipo_consulta_id": servico.id,
            "tipo_visita": tipo,
            "data_inicio": self._gz_primeiro_dia(consulta, modo),
        }
        for nome, valor in padroes.items():
            if nome in fields_list and not vals.get(nome):
                vals[nome] = valor
        return vals

    @api.model
    def _gz_primeiro_dia(self, consulta, modo):
        """Hoje da filial do profissional; no retorno, a segunda-feira da
        semana da data prevista (nunca antes de hoje)."""
        empresa = (consulta.profissional_id.company_id or consulta.company_id
                   or self.env.company)
        hoje = empresa._gz_hoje()
        previsto = consulta.gz_retorno_previsto
        if modo != "retorno" or not previsto:
            return hoje
        return max(hoje, previsto - timedelta(days=previsto.weekday()))

    # ── Computes ────────────────────────────────────────────────────────
    def _gz_empresa(self):
        """Filial cujo relógio vale: a do profissional (a da grade), depois
        a da consulta, depois a ativa."""
        self.ensure_one()
        return (self.profissional_id.company_id
                or self.consulta_id.company_id or self.env.company)

    def _gz_texto_local(self, quando, empresa):
        local = self.env["gz.clinica.consulta"]._gz_local(
            quando, company=empresa)
        return self.env._(
            "%(dia)s, %(data)s às %(hora)s",
            dia=DIAS_SEMANA[local.weekday()], data=local.strftime("%d/%m/%Y"),
            hora=local.strftime("%H:%M"))

    @api.depends("consulta_id")
    def _compute_atual_texto(self):
        for wiz in self:
            consulta = wiz.consulta_id
            wiz.atual_texto = consulta.data_hora and wiz._gz_texto_local(
                consulta.data_hora, consulta.company_id or wiz._gz_empresa())

    @api.depends("vaga_ids")
    def _compute_tem_vagas(self):
        for wiz in self:
            wiz.tem_vagas = bool(wiz.vaga_ids)

    @api.depends("data_hora_nova", "profissional_id", "consulta_id")
    def _compute_horario_escolhido(self):
        for wiz in self:
            wiz.horario_escolhido = wiz.data_hora_nova and self.env._(
                "%(quando)s (horário da unidade)",
                quando=wiz._gz_texto_local(wiz.data_hora_nova,
                                           wiz._gz_empresa()))

    # ── Lista de vagas ──────────────────────────────────────────────────
    @api.onchange("profissional_id", "tipo_consulta_id", "data_inicio")
    def _onchange_gz_vagas(self):
        """Refaz a lista ao trocar profissional, serviço ou data.

        Onchange, e não compute: a lista é ajuda de TELA. Quem cria o
        assistente por código (MCP, extensão) informa o horário e não paga
        a varredura de duas semanas de agenda.

        Na abertura, os três campos chegam juntos e o Odoo chamaria este
        método uma vez por campo: `vagas_chave` faz a varredura acontecer
        uma vez só.
        """
        self._gz_servico_da_area()
        chave = "%s|%s|%s|%s|%s" % (
            self.modo, self.consulta_id.id, self.profissional_id.id,
            self.tipo_consulta_id.id, self.data_inicio)
        if self.vagas_chave == chave:
            return
        self.vagas_chave = chave
        linhas, aviso = self._gz_vagas()
        self.vaga_ids = [Command.clear()] + [
            Command.create(linha) for linha in linhas]
        self.sem_vaga_texto = aviso
        if not self.encaixe:
            self.data_hora_nova = False

    def _gz_servico_da_area(self):
        """Profissional da outra área (médico × dentista): o serviço passa
        ao padrão dele — a mesma regra da tela da consulta."""
        if not self.profissional_id:
            return
        padrao = self.env["gz.clinica.consulta"]._gz_servico_padrao(
            self.profissional_id)
        if padrao and (not self.tipo_consulta_id
                       or self.tipo_consulta_id.tipo != padrao.tipo):
            self.tipo_consulta_id = padrao

    def _gz_vagas(self):
        """(linhas, aviso): vagas da grade única, dia a dia.

        Cada dia é `gz_horarios_disponiveis` — a mesma chamada do portal —
        com o serviço (duração) e, na remarcação, a sala e a duração da
        própria consulta, que continuam as mesmas depois de remarcar.
        """
        self.ensure_one()
        profissional = self.profissional_id
        if not profissional:
            return [], False
        Consulta = self.env["gz.clinica.consulta"]
        hoje = self._gz_empresa()._gz_hoje()
        inicio = max(self.data_inicio or hoje, hoje)
        duracao, sala_id = self._gz_duracao_e_sala()
        linhas, total = [], 0
        for deslocamento in range(DIAS_JANELA):
            dia = inicio + timedelta(days=deslocamento)
            vagas = Consulta.gz_horarios_disponiveis(
                profissional.id, dia, duracao_minutos=duracao,
                consultorio_id=sala_id,
                tipo_consulta_id=self.tipo_consulta_id.id or None)
            rotulo = "%s, %s" % (DIAS_SEMANA[dia.weekday()],
                                 dia.strftime("%d/%m"))
            for posicao, vaga in enumerate(vagas):
                linhas.append({
                    "dia": dia,
                    "dia_rotulo": rotulo,
                    "primeira_do_dia": posicao == 0,
                    "hora_local": vaga["hora_local"],
                    "inicio": vaga["inicio"],
                    "fim": vaga["fim"],
                    "consultorio_id": vaga["consultorio_id"] or False,
                })
            total += len(vagas)
            if total >= LIMITE_VAGAS:
                break
        if linhas:
            return linhas, False
        return [], self._gz_texto_sem_vaga(
            profissional, inicio, inicio + timedelta(days=DIAS_JANELA - 1))

    def _gz_duracao_e_sala(self):
        """Na remarcação com o mesmo serviço, a vaga tem de caber a
        consulta como ela é (duração ajustada à mão inclusive) e na sala
        dela. Serviço trocado ou retorno: a duração vem do serviço e a sala,
        da faixa do profissional."""
        consulta = self.consulta_id
        if self.modo != "remarcar" or not consulta:
            return None, None
        duracao = None
        if self.tipo_consulta_id == consulta.tipo_consulta_id:
            duracao = consulta.duracao_minutos or None
        return duracao, consulta.consultorio_id.id or None

    def _gz_texto_sem_vaga(self, profissional, de, ate):
        """Por que a lista veio vazia, nas palavras da grade
        (`_gz_motivo_sem_vaga`): o mesmo texto que o portal e o MCP dão."""
        Consulta = self.env["gz.clinica.consulta"]
        # `sudo`: a faixa é configuração da agenda, e a recepção não lê o
        # modelo (mesma razão de `_check_disponibilidade_profissional`).
        dias_que_atende = set(self.env[
            "gz.clinica.profissional.disponibilidade"].sudo().search([
                ("profissional_id", "=", profissional.id)]).mapped(
                    "dia_semana"))
        motivos = []
        if not dias_que_atende:
            motivos.append(self.env._(
                "%s não tem horário de atendimento cadastrado.",
                profissional.name))
        dia = de
        while dias_que_atende and dia <= ate:
            if str(dia.weekday()) in dias_que_atende:
                motivo = (Consulta._gz_motivo_sem_vaga(profissional, dia)
                          or self.env._("Agenda cheia."))
                if motivo not in motivos:
                    motivos.append(motivo)
            dia += timedelta(days=1)
        cabecalho = self.env._(
            "Sem vaga para %(profissional)s de %(de)s a %(ate)s.",
            profissional=profissional.name, de=de.strftime("%d/%m"),
            ate=ate.strftime("%d/%m"))
        return " ".join([cabecalho] + motivos[:3])

    # ── Escolha ─────────────────────────────────────────────────────────
    @api.onchange("vaga_ids")
    def _onchange_gz_vaga_escolhida(self):
        """Uma vaga só: ligar uma desliga a anterior, e o horário escolhido
        acompanha."""
        escolhidas = self.vaga_ids.filtered("escolhida")
        if len(escolhidas) > 1:
            nova = (escolhidas.filtered(
                lambda vaga: vaga.inicio != self.data_hora_nova)[-1:]
                or escolhidas[-1:])
            for vaga in escolhidas - nova:
                vaga.escolhida = False
            escolhidas = nova
        if escolhidas:
            self.encaixe = False
            self.data_hora_nova = escolhidas.inicio
        elif not self.encaixe:
            self.data_hora_nova = False

    @api.onchange("encaixe")
    def _onchange_gz_encaixe(self):
        """Encaixe é digitado: a vaga da lista sai."""
        if self.encaixe:
            for vaga in self.vaga_ids.filtered("escolhida"):
                vaga.escolhida = False
            self.data_hora_nova = False
        elif not self.vaga_ids.filtered("escolhida"):
            self.data_hora_nova = False

    def _gz_horario_confirmado(self):
        """(data_hora, sala, motivo do encaixe) do que vai ser gravado."""
        self.ensure_one()
        if self.encaixe:
            if not self.data_hora_nova:
                raise UserError(self.env._(
                    "Informe a data e a hora do encaixe."))
            motivo = (self.encaixe_motivo or "").strip()
            if not motivo:
                raise UserError(self.env._(
                    "Informe o motivo do encaixe: ele fica registrado na "
                    "consulta."))
            return self.data_hora_nova, False, motivo
        escolhida = self.vaga_ids.filtered("escolhida")[:1]
        if escolhida:
            return escolhida.inicio, escolhida.consultorio_id.id, None
        if self.data_hora_nova and not self.vaga_ids:
            # Criado por código (MCP, extensão): o horário veio informado.
            return self.data_hora_nova, False, None
        raise UserError(self.env._(
            "Escolha um horário na lista de vagas ou marque «Encaixar fora "
            "da agenda»."))

    def _gz_profissional_novo(self):
        """Id do profissional trocado, ou None (mantém o da consulta)."""
        if (self.manter_profissional or not self.profissional_id
                or self.profissional_id == self.consulta_id.profissional_id):
            return None
        return self.profissional_id.id

    def action_reagendar(self):
        """Grava pelo modelo e abre a consulta que ele devolveu.

        Remarcar é `gz_remarcar` (estados permitidos, contador, "Quem
        pediu", chatter da consulta e do paciente; falta e cancelada viram
        consulta nova). Retorno é `gz_agendar_retorno`. O assistente não
        repete regra nenhuma: o app e o portal chamam as mesmas.

        O contexto vai limpo de `default_*`: os padrões do assistente não
        podem vazar para a consulta criada nem para o chatter.
        """
        self.ensure_one()
        quando, sala_id, encaixe_motivo = self._gz_horario_confirmado()
        consulta = self.consulta_id.with_context(
            clean_context(self.env.context))
        servico_id = self.tipo_consulta_id.id or None
        if self.modo == "retorno":
            resultado = consulta.gz_agendar_retorno(
                quando, profissional_id=self.profissional_id.id or None,
                tipo_consulta_id=servico_id, consultorio_id=sala_id or None,
                encaixe_motivo=encaixe_motivo)
        else:
            resultado = consulta.gz_remarcar(
                quando,
                motivo_tipo=self.motivo_tipo or "paciente",
                observacao=(self.motivo or "").strip(),
                profissional_id=self._gz_profissional_novo(),
                tipo_consulta_id=servico_id,
                encaixe_motivo=encaixe_motivo,
            )
        return self._gz_acao_depois(resultado)

    def _gz_acao_depois(self, consulta):
        """Abre a consulta agendada. Se é a mesma de cuja tela o assistente
        foi aberto (agendada remarcada no lugar), só fecha: a tela
        recarrega e mostra o horário novo."""
        contexto = self.env.context
        if (consulta == self.consulta_id
                and contexto.get("active_model") == consulta._name
                and contexto.get("active_id") == consulta.id):
            return {"type": "ir.actions.act_window_close"}
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.clinica.consulta",
            "res_id": consulta.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }


class ReagendarVaga(models.TransientModel):
    """Uma vaga da lista do assistente (linha de tela, sem regra)."""

    _name = "gz.clinica.reagendar.vaga"
    _description = "Vaga oferecida no assistente Escolher horário"
    _order = "inicio"

    wizard_id = fields.Many2one(
        "gz.clinica.reagendar.wizard", string="Assistente", required=True,
        ondelete="cascade", help="Assistente que ofereceu a vaga.")
    dia = fields.Date(
        "Data", help="Dia da vaga, na data local da filial.")
    dia_rotulo = fields.Char(
        "Dia", help="Dia da semana e data, para a lista.")
    primeira_do_dia = fields.Boolean(
        "Primeira do dia", help="Primeira vaga do dia na lista (destaque).")
    hora_local = fields.Char(
        "Horário", help="Hora da vaga no relógio da filial.")
    inicio = fields.Datetime(
        "Início", required=True, help="Início da vaga (gravado em UTC).")
    fim = fields.Datetime(
        "Fim", help="Fim da vaga, pela duração do serviço.")
    consultorio_id = fields.Many2one(
        "gz.clinica.consultorio", string="Consultório",
        help="Sala conferida pela grade para esta vaga.")
    escolhida = fields.Boolean(
        "Escolher", help="Ligue no horário desejado: uma vaga só.")
