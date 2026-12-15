# -*- coding: utf-8 -*-
# Ausências do profissional — exceções à disponibilidade semanal.
#
# A disponibilidade (gz.clinica.profissional.disponibilidade) é uma
# regra RECORRENTE: "atende toda segunda das 8h às 12h". Ela não sabe
# dizer "mas na segunda 15/09 ele está de férias".
#
# Este modelo cobre justamente isso: um intervalo de datas em que o
# profissional NÃO atende, independentemente da agenda semanal dele.
#
# Casos cobertos:
#   - Férias (vários dias, dia inteiro)
#   - Feriado / congresso (dia inteiro)
#   - Ausência pontual ("dia 20 ele só atende de tarde")
#
# Ausência SEMPRE bloqueia, inclusive encaixe. Motivo: encaixe existe
# pra flexibilizar horário de um profissional que ESTÁ na clínica.
# Se ele está de férias, não há flexibilidade possível — marcar
# encaixe geraria um agendamento que ninguém pode atender.

from datetime import datetime, time, timedelta

import pytz
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


def _fatias_locais(inicio_dt, fim_dt, fuso):
    """Intervalo UTC → [(data local, hora inicial, hora final), ...], uma
    fatia por dia LOCAL que o intervalo toca (horas decimais; 24.0 quando
    a fatia vai até a meia-noite).

    A ausência é cadastrada no relógio da clínica: "dia 15, das 8h às
    12h". Comparar a data UTC com ela errava a noite inteira — 22h de
    segunda em São Paulo já é terça em UTC (upgrade clínico, T1a).
    """
    inicio = pytz.UTC.localize(fields.Datetime.to_datetime(inicio_dt)) \
        .astimezone(fuso)
    fim = pytz.UTC.localize(fields.Datetime.to_datetime(fim_dt)) \
        .astimezone(fuso)
    if fim < inicio:
        fim = inicio
    fatias = []
    dia = inicio.date()
    while True:
        h_ini = (inicio.hour + inicio.minute / 60.0
                 if dia == inicio.date() else 0.0)
        if dia == fim.date():
            h_fim = fim.hour + fim.minute / 60.0
        else:
            h_fim = 24.0
        # Intervalo que termina exatamente à meia-noite não toca o dia
        # seguinte (a fatia vazia não entra, salvo intervalo pontual).
        if h_fim > h_ini or not fatias:
            fatias.append((dia, h_ini, h_fim))
        if dia >= fim.date():
            break
        dia += timedelta(days=1)
    return fatias


class ProfissionalAusencia(models.Model):
    _name = "gz.clinica.profissional.ausencia"
    _description = "Ausência do Profissional"
    _order = "data_inicio desc"

    profissional_id = fields.Many2one(
        "hr.employee",
        string="Profissional",
        required=True,
        ondelete="cascade",
        domain=[("is_profissional_saude", "=", True)],
        index=True, help="Profissional que não estará disponível.")
    motivo = fields.Selection(
        [
            ("ferias", "Férias"),
            ("feriado", "Feriado"),
            ("congresso", "Congresso / Capacitação"),
            ("licenca", "Licença"),
            ("pontual", "Ausência pontual"),
            ("outro", "Outro"),
        ],
        string="Motivo",
        required=True,
        default="pontual", help="Por que o profissional estará ausente. Aparece na nota das consultas a remarcar.")
    observacao = fields.Char("Observação", help="Detalhe livre da ausência.")

    dia_inteiro = fields.Boolean(
        "Dia inteiro",
        default=True,
        help=(
            "Desmarque para bloquear apenas uma faixa de horário "
            "(ex: 'dia 20 ele não atende de manhã')."
        ),
    )
    data_inicio = fields.Date("De", required=True, index=True, help="Primeiro dia da ausência (horário local da clínica).")
    data_fim = fields.Date(
        "Até",
        required=True,
        index=True,
        help="Inclusive — o último dia também fica bloqueado.",
    )
    hora_inicio = fields.Float(
        "Hora de início",
        help="Só usado quando 'Dia inteiro' está desmarcado.",
    )
    hora_fim = fields.Float(
        "Hora de fim",
        help="Só usado quando 'Dia inteiro' está desmarcado.",
    )

    company_id = fields.Many2one(
        "res.company",
        string="Filial",
        default=lambda self: self.env.company,
        help="Filial do profissional. Preenchida com a dele quando não "
             "informada; a ausência bloqueia a agenda em qualquer filial.",
    )

    @api.constrains("data_inicio", "data_fim")
    def _check_datas(self):
        for rec in self:
            if rec.data_fim < rec.data_inicio:
                raise ValidationError(_(
                    "A data final não pode ser anterior à data inicial."
                ))

    @api.constrains("dia_inteiro", "hora_inicio", "hora_fim")
    def _check_horas(self):
        for rec in self:
            if rec.dia_inteiro:
                continue
            if rec.hora_fim <= rec.hora_inicio:
                raise ValidationError(_(
                    "A hora final deve ser maior que a hora inicial."
                ))
            if not (0 <= rec.hora_inicio < 24) or not (0 < rec.hora_fim <= 24):
                raise ValidationError(_(
                    "Horários devem estar entre 0 e 24."
                ))

    # name_get foi removido no Odoo 17; o substituto é o compute de
    # display_name. O método antigo não levantava erro — simplesmente
    # nunca era chamado, e a ausência aparecia só na tela: o registro
    # exibia o fallback genérico em vez de "Férias: 10/03 a 20/03".
    # Falha silenciosa, encontrada por varredura e não por uso.
    @api.depends("motivo", "data_inicio", "data_fim")
    def _compute_display_name(self):
        rotulos = dict(self._fields["motivo"].selection)
        for rec in self:
            if not rec.data_inicio or not rec.data_fim:
                rec.display_name = rotulos.get(rec.motivo, rec.motivo) or ""
                continue
            texto = f"{rotulos.get(rec.motivo, rec.motivo)}: "
            if rec.data_inicio == rec.data_fim:
                texto += rec.data_inicio.strftime("%d/%m/%Y")
            else:
                texto += (
                    f"{rec.data_inicio.strftime('%d/%m')} a "
                    f"{rec.data_fim.strftime('%d/%m/%Y')}"
                )
            rec.display_name = texto

    # ────────────────────────────────────────────────────────────────
    # AGENDA JÁ MARCADA DENTRO DA AUSÊNCIA (22/09/2026)
    #
    # A ausência só impedia marcações NOVAS. Quem já estava marcado
    # continuava marcado: recebia o lembrete, saía de casa e o médico
    # não estava. A recepção descobria na hora, sem lista de quem avisar.
    # Agora a ausência mostra essas consultas, e cada uma recebe nota.
    consulta_afetada_ids = fields.Many2many(
        "gz.clinica.consulta", string="Consultas a remarcar",
        relation="gz_ausencia_consulta_afetada_rel",
        column1="ausencia_id", column2="consulta_id",
        compute="_compute_consultas_afetadas", help="Consultas já marcadas dentro da ausência. Continuam marcadas até alguém remarcar ou cancelar.")
    consulta_afetada_count = fields.Integer(
        compute="_compute_consultas_afetadas", help="Quantas consultas precisam ser remarcadas.")

    #: Estados em que o paciente ainda vai (ou já está a caminho).
    _ESTADOS_A_REMARCAR = ("agendada", "sala_espera", "aguardando_triagem")

    def _gz_cobre(self, consulta):
        """Esta ausência cobre o horário da consulta? A MESMA regra de
        `conflita_com` (`_gz_cobre_intervalo`)."""
        self.ensure_one()
        if not consulta.data_hora:
            return False
        return self._gz_cobre_intervalo(
            consulta.data_hora,
            consulta.data_hora + timedelta(
                minutes=consulta.duracao_minutos or 30))

    def _gz_fuso_da_ausencia(self, profissional=None):
        """Fuso da filial do profissional (a ausência é dele; a consulta
        dele mora na filial dele — decisao_admin §3.4)."""
        profissional = (profissional or self[:1].profissional_id).sudo()
        return (profissional.company_id or self.env.company)._gz_fuso()

    def _gz_cobre_intervalo(self, inicio_dt, fim_dt, fuso=None):
        """Esta ausência cobre algum instante do intervalo UTC?

        Data e faixa em horário LOCAL da filial: dia inteiro cobre
        qualquer fatia num dia do período; a parcial, só se a faixa local
        da fatia cruzar a faixa da ausência NAQUELE dia.
        """
        self.ensure_one()
        fuso = fuso or self._gz_fuso_da_ausencia()
        for dia, h_ini, h_fim in _fatias_locais(inicio_dt, fim_dt, fuso):
            if not (self.data_inicio <= dia <= self.data_fim):
                continue
            if self.dia_inteiro:
                return True
            # Sobreposição de intervalos: A começa antes de B terminar
            # E B começa antes de A terminar. Intervalo pontual (consulta
            # sem duração) vale se cair dentro da faixa.
            if h_ini == h_fim:
                if self.hora_inicio <= h_ini < self.hora_fim:
                    return True
            elif h_ini < self.hora_fim and self.hora_inicio < h_fim:
                return True
        return False

    @api.depends("profissional_id", "data_inicio", "data_fim",
                 "dia_inteiro", "hora_inicio", "hora_fim")
    def _compute_consultas_afetadas(self):
        """UMA busca para o conjunto, distribuída em memória.

        Regra `test_compute_nao_consulta_por_registro` (gz_padroes): a
        primeira versão buscava por ausência, dentro do laço.
        """
        Consulta = self.env["gz.clinica.consulta"]
        validas = self.filtered(
            lambda a: a.profissional_id and a.data_inicio and a.data_fim)
        candidatas = Consulta.browse()
        if validas:
            # Janela UTC folgada em um dia para cada lado: o filtro exato
            # é o `_gz_cobre`, em horário local.
            candidatas = Consulta.search([
                ("profissional_id", "in", validas.profissional_id.ids),
                ("estado", "in", self._ESTADOS_A_REMARCAR),
                ("data_hora", ">=", datetime.combine(
                    min(validas.mapped("data_inicio")) - timedelta(days=1),
                    time.min)),
                ("data_hora", "<=", datetime.combine(
                    max(validas.mapped("data_fim")) + timedelta(days=1),
                    time.max)),
            ])
        for aus in self:
            afetadas = candidatas.filtered(
                lambda c: aus in validas
                and c.profissional_id == aus.profissional_id
                and aus._gz_cobre(c))
            aus.consulta_afetada_ids = afetadas
            aus.consulta_afetada_count = len(afetadas)

    def _gz_reverter_faltas_automaticas(self):
        """Ausência registrada DEPOIS: a falta que a rotina marcou vira
        cancelamento pela clínica. Só as automáticas — a falta que a
        recepção marcou à mão é decisão dela e fica."""
        Consulta = self.env["gz.clinica.consulta"].sudo()
        for aus in self.filtered(
                lambda a: a.profissional_id and a.data_inicio and a.data_fim):
            faltas = Consulta.search([
                ("profissional_id", "=", aus.profissional_id.id),
                ("estado", "=", "falta"), ("gz_falta_automatica", "=", True),
                ("data_hora", ">=", datetime.combine(
                    aus.data_inicio - timedelta(days=1), time.min)),
                ("data_hora", "<=", datetime.combine(
                    aus.data_fim + timedelta(days=1), time.max)),
            ]).filtered(aus._gz_cobre)
            faltas._gz_cancelar_pela_clinica(
                _("%s ausente (falta do paciente revertida)")
                % aus.profissional_id.name)

    def write(self, vals):
        resultado = super().write(vals)
        # Ampliar a ausência (o dentista também faltou no dia seguinte)
        # reverte as faltas automáticas do novo período.
        if {"data_inicio", "data_fim", "dia_inteiro", "hora_inicio",
                "hora_fim", "profissional_id"} & set(vals):
            self._gz_reverter_faltas_automaticas()
        return resultado

    @api.model_create_multi
    def create(self, vals_list):
        # Filial da ausência = a do profissional, quando não informada
        # (T1a). O padrão era a empresa ATIVA de quem lança: a recepção da
        # matriz registrava a ausência do dentista da filial na matriz, e a
        # filial dele não a via na lista.
        for vals in vals_list:
            if not vals.get("company_id") and vals.get("profissional_id"):
                empresa = self.env["hr.employee"].sudo().browse(
                    int(vals["profissional_id"])).exists().company_id
                if empresa:
                    vals["company_id"] = empresa.id
        registros = super().create(vals_list)
        registros._gz_reverter_faltas_automaticas()
        for aus in registros:
            for consulta in aus.consulta_afetada_ids:
                consulta.message_post(body=Markup(_(
                    "<b>Remarcar:</b> %(prof)s estará ausente (%(motivo)s). "
                    "A consulta continua marcada até alguém remarcar ou "
                    "cancelar — avise o paciente."
                )) % {"prof": aus.profissional_id.name,
                     "motivo": dict(aus._fields["motivo"].selection).get(
                         aus.motivo, aus.motivo) or ""},
                    message_type="comment", subtype_xmlid="mail.mt_note")
        return registros

    def action_ver_consultas_afetadas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consultas a remarcar"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("id", "in", self.consulta_afetada_ids.ids)],
            "context": {"create": False},
        }

    # API consumida pela validação de consulta
    # ────────────────────────────────────────────────────────────────
    @api.private
    @api.model
    def conflita_com(self, profissional, inicio_dt, fim_dt):
        """Retorna a ausência que conflita com o intervalo, ou vazio.

        `inicio_dt`/`fim_dt` são datetimes NAIVE em UTC (padrão do Odoo).
        A ausência é cadastrada em horário LOCAL da clínica — quem
        preenche "não atende das 8h às 12h" fala do relógio da recepção.
        A comparação é na data e na hora LOCAIS da filial do profissional
        (T1a): comparava a data UTC, e a consulta das 22h escapava da
        ausência do dia (ou caía na do dia seguinte). E no fuso da FILIAL,
        não no do usuário.

        Ausência de dia inteiro tem precedência na resposta: é a que
        explica melhor ("férias") quando as duas existem.

        Busca com `sudo()` depois de montado o domínio: a ausência bloqueia
        qualquer marcação, de quem quer que esteja logado (a regra de
        empresa esconderia a ausência lançada em outra filial). Devolve no
        ambiente de quem chamou; quem for LER os campos usa `sudo()`.
        """
        if not profissional or not inicio_dt or not fim_dt:
            return self.browse()

        fuso = self._gz_fuso_da_ausencia(profissional)
        fatias = _fatias_locais(inicio_dt, fim_dt, fuso)
        candidatas = self.sudo().search([
            ("profissional_id", "=", profissional.id),
            ("data_inicio", "<=", fatias[-1][0]),
            ("data_fim", ">=", fatias[0][0]),
        ])
        if not candidatas:
            return self.browse()

        cobrem = candidatas.filtered(
            lambda a: a._gz_cobre_intervalo(inicio_dt, fim_dt, fuso))
        if not cobrem:
            return self.browse()
        primeira = (cobrem.filtered("dia_inteiro") or cobrem)[:1]
        return primeira.with_env(self.env)
