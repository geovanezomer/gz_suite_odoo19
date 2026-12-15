# -*- coding: utf-8 -*-
"""Ponto eletrônico: batidas, apuração e o número que vai para a folha.

TRÊS CAMADAS, E A DO MEIO É A QUE RESOLVE O DIA A DIA
=====================================================
**Batida** (`gz.ponto.batida`) — o registro cru: dia, hora, tipo. Vem
do relógio pela API ou é digitado.

**Dia apurado** (`gz.ponto.dia`) — as batidas de um dia viram horas
trabalhadas, comparadas com o esperado da jornada. Aqui nascem extra,
falta e saldo.

**Fechamento** (`gz.ponto.fechamento`) — o mês consolidado por
funcionário: total de extras por faixa, faltas, atrasos, banco de
horas. É o que a contabilidade recebe.

Sem a camada do meio, o ponto é uma lista de horários que ninguém
soma — e foi o que vi em quase toda clínica pequena.

O QUE ELE NÃO FAZ
=================
Não calcula valor. Extra de 50% ou 100% é percentual sobre a hora, e a
hora vem do salário, que a contabilidade já apura. Aqui saem as HORAS;
lá vira dinheiro.

ADICIONAL NOTURNO
=================
Das 22h às 5h, com hora reduzida de 52min30s — é a regra do art. 73 da
CLT, e ignorá-la é erro que aparece em reclamatória. Contado à parte
porque a hora noturna vale mais E dura menos.

POR QUE NÃO `hr_attendance`
============================
O módulo nativo do Odoo (hr_attendance) tem quiosque, extras e
tolerância desde o 17. A decisão de não usá-lo foi deliberada:
ele não separa extras por faixa (50%/100%), não calcula adicional
noturno, e não gera fechamento mensal para a contabilidade. O
custo é reimplementar batida e pareamento; o benefício é ter o
número que a folha brasileira precisa.
"""
import logging
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def _limpo_nome(nome):
    import re as _re
    txt = _re.sub(r"[^\w.-]", "_", (nome or "").strip())
    return txt[:50] or "funcionario"

# Art. 73 da CLT: das 22h às 5h, e a hora noturna tem 52min30s.
NOTURNO_INICIO = time(22, 0)
NOTURNO_FIM = time(5, 0)
FATOR_NOTURNO = 60.0 / 52.5      # 1,142857...

# Art. 59 caput da CLT: no máximo 2h extras por dia. O excesso é
# irregular, mas CONTINUA DEVIDO ao trabalhador — por isso o sistema
# alerta e não corta.
#
# CONFIGURÁVEL (07/09/2026), e a razão é boa: numa equipe que faz
# extra só quando é preciso, compensa em seguida e tem acordo
# assinado, o alerta em 2h dispara no caso conhecido — e alerta que
# grita no caso normal deixa de ser lido, perdendo a proteção por
# excesso em vez de por falta.
#
# O que a configuração NÃO faz: mudar a lei. Subir o limite silencia
# o aviso, não legaliza o excesso. Por isso o padrão é o legal e o
# texto da tela diz isso.
LIMITE_EXTRA_DIA = 2.0


def _gz_limite_extra(env):
    """Limite diário de alerta, em horas. 0 desliga o aviso.

    Delega ao leitor central (`gz.rh.config`) — antes lia o parâmetro
    aqui com o próprio fallback, e um segundo lugar com o mesmo
    padrão é um lugar a mais para divergir.
    """
    return env["gz.rh.config"].gz_get("gz_rh.limite_extra_dia")


class GzPontoBatida(models.Model):
    _name = "gz.ponto.batida"
    _description = "Batida de ponto"
    _order = "data desc, hora"
    _inherit = ["mail.thread"]

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True, index=True,
        tracking=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    data = fields.Date(string="Data", required=True, index=True,
                       tracking=True)
    hora = fields.Float(
        string="Hora", required=True, digits=(16, 4),
        tracking=True,
        help="Em decimal: 8,5 é 08:30. Quatro casas para não perder "
             "minuto na conversão (8:20 = 8,3333).")
    origem = fields.Selection(
        [("relogio", "Relógio"), ("manual", "Manual"),
         ("ajuste", "Ajuste"), ("pontoweb", "PontoWeb")],
        string="Origem", default="manual", required=True)

    externo_id = fields.Char(
        string="Id no PontoWeb", index=True, copy=False,
        help="Evita importar a mesma batida duas vezes.")
    observacao = fields.Char(string="Observação")
    tipo_batida = fields.Selection(
        [("E", "Entrada"), ("S", "Saída")],
        string="Tipo", default=False,
        help="Entrada ou saída. Usado pelo PontoWeb e essencial para "
             "parear turnos que cruzam a meia-noite — sem ele, 22h no "
             "dia D e 02h no dia D+1 ficam 'ímpares' nos dois dias.")
    dia_id = fields.Many2one("gz.ponto.dia", ondelete="cascade", index=True)

    # Unicidade SEM `externo_id`: com NULL o Postgres não aplica a
    # constraint, e batida manual duplicava. A idempotência da
    # importação é pelo `externo_id` no código, não pela constraint.
    _batida_unica = models.Constraint(
        "unique(employee_id, data, hora)",
        "Esta batida já existe para este funcionário.",
    )

    # ------------------------------------------------------------------
    # TRAVA DE FECHAMENTO
    # ------------------------------------------------------------------
    # Editar batida depois que o ponto fechou muda o número que a
    # contabilidade já recebeu — em silêncio, porque o `store=True`
    # recomputa sozinho. A trava impede.
    def _gz_bloquear_se_fechado(self):
        for b in self:
            if b.dia_id and b.dia_id.fechamento_id \
                    and b.dia_id.fechamento_id.state == "fechado":
                raise UserError(_(
                    "O ponto de %(f)s está fechado.\n\n"
                    "Reabra o fechamento antes de alterar batidas — "
                    "senão a contabilidade recebeu um número e o "
                    "sistema guarda outro."
                ) % {"f": b.dia_id.fechamento_id.display_name})

    def write(self, vals):
        self._gz_bloquear_se_fechado()
        # Ajuste de batida é ato de gestor — 07/09/2026.
        if ("hora" in vals or "data" in vals or "tipo_batida" in vals) \
                and not self.env.su \
                and not self.env.user.has_group("hr.group_hr_manager"):
            raise UserError(_(
                "Somente o gestor de RH pode alterar batidas."))
        # Editar batida vinda do relógio a transforma em Ajuste — a
        # origem não mente: deixou de ser o que o relógio disse.
        if "hora" in vals and "origem" not in vals:
            do_relogio = self.filtered(
                lambda b: b.origem in ("relogio", "pontoweb"))
            if do_relogio:
                # O externo_id sai da batida ajustada e fica na
                # observação. Se ficasse, o dedup da importação
                # pularia para sempre a correção que a Secullum
                # mandar com o MESMO Id — e "Secullum prevalece"
                # viraria letra morta.
                for b in do_relogio:
                    if b.externo_id:
                        obs = (b.observacao or "")
                        super(GzPontoBatida, b).write({
                            "observacao": ("%s [relógio:%s]" % (
                                obs, b.externo_id)).strip()[:200],
                            "externo_id": False,
                        })
                super(GzPontoBatida, do_relogio).write(
                    dict(vals, origem="ajuste"))
                restantes = self - do_relogio
                if restantes:
                    return super(GzPontoBatida, restantes).write(vals)
                return True
        return super().write(vals)

    def unlink(self):
        self._gz_bloquear_se_fechado()
        # AUDITORIA 07/09: create/write exigiam gestor, unlink não —
        # qualquer hr_user podia APAGAR batida do relógio. Apagar é a
        # adulteração mais silenciosa que existe: não deixa "Ajustado",
        # só some a hora. Sudo continua passando (a prevalência
        # Secullum usa sudo e é legítima).
        if not self.env.su and not self.env.user.has_group(
                "hr.group_hr_manager"):
            raise UserError(_(
                "Somente o gestor de RH pode excluir batidas."))
        return super().unlink()

    @api.model_create_multi
    def create(self, vals_list):
        """Bloqueia dia fechado e exige gestor para batida manual.

        Funcionário esquece o almoço, o RH completa — mas completar
        ponto é poder que precisa de dono: só hr_manager cria batida
        fora do relógio, e ela fica marcada como Manual para sempre.
        O espelho mostra o que veio do relógio e o que foi mão humana.
        """
        manuais = [v for v in vals_list
                   if v.get("origem", "manual") in ("manual", "ajuste")]
        if manuais and not self.env.su and not self.env.user.has_group(
                "hr.group_hr_manager"):
            raise UserError(_(
                "Somente o gestor de RH pode lançar batida "
                "manualmente."))
        recs = super().create(vals_list)
        recs._gz_bloquear_se_fechado()
        return recs


class GzPontoDia(models.Model):
    _name = "gz.ponto.dia"
    _description = "Dia apurado do ponto"
    _order = "data desc, employee_id"
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    data = fields.Date(string="Data", required=True, index=True)
    batida_ids = fields.One2many("gz.ponto.batida", "dia_id",
                                 string="Batidas")

    horas_previstas = fields.Float(
        string="Previsto", digits=(16, 2),
        compute="_compute_apuracao", store=True,
        help="O que a jornada do funcionário manda para este dia.")
    horas_trabalhadas = fields.Float(
        string="Trabalhado", digits=(16, 2),
        compute="_compute_apuracao", store=True)
    horas_noturnas = fields.Float(
        string="Noturnas", digits=(16, 2),
        compute="_compute_apuracao", store=True,
        help="Já com a hora reduzida do art. 73: 52min30s valem 1h.")
    saldo = fields.Float(
        string="Saldo", digits=(16, 2),
        compute="_compute_apuracao", store=True,
        help="Trabalhado menos previsto. Positivo é extra, negativo é "
             "falta ou atraso.")
    situacao = fields.Selection(
        [("ok", "Normal"), ("extra", "Hora extra"),
         ("falta", "Falta"), ("parcial", "Atraso ou saída antecipada"),
         ("impar", "Batidas ímpares"), ("folga", "Folga")],
        string="Situação", compute="_compute_apuracao", store=True)

    # ── Aprovação da hora extra (07/09/2026) ──────────────────────────
    # A leitura do hr_attendance nativo expôs a lacuna: lá a hora extra
    # nasce "to_approve" e alguém decide; aqui, qualquer saldo positivo
    # virava extra sozinho. Funcionário que fica além do horário por
    # conta própria gerava direito automático — e hora extra habitual
    # não autorizada é passivo trabalhista.
    #
    # Não copiei o modelo nativo (acoplado a hr.attendance e com cinco
    # métodos marcados TO REMOVE IN MASTER). Copiei o DESENHO, que é o
    # que vale: o dia carrega a decisão.
    gz_extra_aprovada = fields.Boolean(
        # SEM `tracking`: `gz.ponto.dia` não herda mail.thread, e o
        # parâmetro só gerava aviso no log — nenhuma trilha era
        # gravada. A auditoria de quem aprovou fica nos campos
        # `gz_extra_aprovada_por` e `_em`, que são explícitos e não
        # dependem de chatter.
        string="Extra aprovada", copy=False,
        help="Enquanto a exigência de aprovação estiver ligada nas "
             "configurações, só as horas extras aprovadas entram no "
             "fechamento e na folha.")
    gz_extra_aprovada_por = fields.Many2one(
        "res.users", string="Aprovada por", readonly=True, copy=False)
    gz_extra_aprovada_em = fields.Datetime(
        string="Aprovada em", readonly=True, copy=False)
    gz_extra_acima_limite = fields.Boolean(
        compute="_compute_gz_extra_acima_limite",
        string="Acima de 2h",
        help="Passou do limite de alerta configurado (padrão 2h, "
             "art. 59 caput da CLT). O excesso continua devido ao "
             "trabalhador; o aviso existe para que ele seja uma "
             "exceção consciente, não rotina.")

    @api.depends("saldo", "situacao")
    def _compute_gz_extra_acima_limite(self):
        limite = _gz_limite_extra(self.env)
        for d in self:
            d.gz_extra_acima_limite = bool(
                limite and d.situacao == "extra" and d.saldo > limite)

    def action_gz_aprovar_extra(self):
        """Aprova a hora extra do dia. Só gestor."""
        if not self.env.su and not self.env.user.has_group(
                "hr.group_hr_manager"):
            raise UserError(_(
                "Somente o gestor de RH aprova hora extra."))
        fechados = self.filtered(
            lambda d: d.fechamento_id.state == "fechado")
        if fechados:
            raise UserError(_(
                "Reabra o fechamento antes de aprovar: aprovar depois "
                "de fechado mudaria um número que já foi para a "
                "contabilidade."))
        self.write({
            "gz_extra_aprovada": True,
            "gz_extra_aprovada_por": self.env.user.id,
            "gz_extra_aprovada_em": fields.Datetime.now(),
        })
        return True

    def action_gz_recusar_extra(self):
        """Desfaz a aprovação — a extra deixa de contar."""
        if not self.env.su and not self.env.user.has_group(
                "hr.group_hr_manager"):
            raise UserError(_(
                "Somente o gestor de RH decide sobre hora extra."))
        self.write({"gz_extra_aprovada": False,
                    "gz_extra_aprovada_por": False,
                    "gz_extra_aprovada_em": False})
        return True

    # Vínculo com ocorrência: atestado, folga justificada.
    # O dia com atestado tem saldo zerado — não desconta, conforme a
    # regra dos primeiros 15 dias (CLT art. 473 / Lei 605).
    ocorrencia_id = fields.Many2one(
        "gz.rh.ocorrencia", string="Ocorrência vinculada",
        ondelete="set null",
        help="Atestado ou outra ocorrência que ABONA este dia. Com "
             "atestado vinculado, o saldo negativo zera — não é falta.")
    gz_ajustado_manual = fields.Boolean(
        compute="_compute_gz_ajustado_manual", store=True,
        string="Ajustado manualmente",
        help="Pelo menos uma batida deste dia foi lançada ou "
             "corrigida à mão pelo gestor.")

    @api.depends("batida_ids.origem")
    def _compute_gz_ajustado_manual(self):
        for d in self:
            d.gz_ajustado_manual = any(
                b.origem in ("manual", "ajuste") for b in d.batida_ids)

    abonado = fields.Boolean(
        compute="_compute_abonado", store=True, string="Abonado",
        help="Dia com ocorrência que abona (atestado, folga "
             "justificada). Não desconta na folha.")

    # Feriado/domingo: extra a 100%, não 50%.
    is_folga_feriado = fields.Boolean(
        compute="_compute_apuracao", store=True,
        string="Folga/feriado",
        help="Domingo ou feriado — extra nesse dia é 100%, não 50%.")

    fechamento_id = fields.Many2one(
        "gz.ponto.fechamento", ondelete="set null", index=True)
    display_name = fields.Char(compute="_compute_display_name")

    _dia_unico = models.Constraint(
        "unique(employee_id, data)",
        "Já existe apuração deste funcionário nesta data.",
    )

    # ------------------------------------------------------------------
    @api.depends("batida_ids.hora", "batida_ids.data", "data",
                 "employee_id", "ocorrencia_id", "abonado")
    def _compute_apuracao(self):
        for d in self:
            horas = sorted(d.batida_ids.mapped("hora"))
            previsto = d._gz_horas_previstas()
            d.horas_previstas = previsto

            # SEM BATIDA E SEM JORNADA = folga (sábado, domingo).
            # SEM BATIDA E COM JORNADA = falta do dia inteiro.
            # A versão anterior só criava dia para datas COM batida,
            # e a falta do dia inteiro era invisível.
            if not horas:
                d.horas_trabalhadas = 0.0
                d.horas_noturnas = 0.0
                # O abono PRECISA ser checado aqui: férias e atestado
                # são dias SEM batida — se o continue pular o check
                # (como pulava), o dia de férias sai com saldo -9h e
                # trinta dias de férias estouram o banco de horas.
                if not previsto:
                    d.saldo = 0.0
                    d.situacao = "folga"
                elif d.abonado:
                    d.saldo = 0.0
                    d.situacao = "ok"
                else:
                    d.saldo = round(-previsto, 2)
                    d.situacao = "falta"
                continue

            # BATIDAS ÍMPARES não são erro do sistema — é gente que
            # esqueceu de bater. Marcar como situação própria em vez de
            # somar errado é o que faz alguém corrigir; somar em
            # silêncio produziria número plausível e falso.
            if len(horas) % 2:
                d.horas_trabalhadas = 0.0
                d.horas_noturnas = 0.0
                d.saldo = 0.0
                d.situacao = "impar"
                continue

            trabalhado = noturno = 0.0
            for i in range(0, len(horas), 2):
                entrada, saida = horas[i], horas[i + 1]
                if saida <= entrada:
                    # Virada de meia-noite: saída no dia seguinte.
                    saida += 24.0
                trabalhado += saida - entrada
                noturno += d._gz_parcela_noturna(entrada, saida)

            d.horas_trabalhadas = round(trabalhado, 2)
            d.horas_noturnas = round(noturno * FATOR_NOTURNO, 2)
            d.saldo = round(trabalhado - previsto, 2)

            # Domingo ou feriado → extra a 100%.
            # NÃO usar `not previsto` como proxy: sábado com escala 6x1
            # tem previsto > 0 e não é folga; feriado pode ter jornada
            # em escala de plantão. A checagem é explícita.
            is_folga = d._gz_eh_domingo_ou_feriado()
            d.is_folga_feriado = is_folga

            # Abono: atestado vinculado zera o saldo negativo.
            if d.abonado and d.saldo < 0:
                d.saldo = 0.0

            if is_folga and trabalhado:
                d.situacao = "extra"       # trabalhou em dia de folga
            elif is_folga:
                d.situacao = "folga"
            elif not trabalhado and d.abonado:
                d.situacao = "ok"          # atestado = abonado
            elif not trabalhado:
                d.situacao = "falta"
            elif d.saldo > 0.02:
                d.situacao = "extra"
            elif d.saldo < -0.02:
                d.situacao = "parcial"
            else:
                d.situacao = "ok"

    def _gz_horas_previstas(self):
        """O que a jornada manda para este dia da semana.

        Usa o `resource_calendar_id` do funcionário, que é o campo
        NATIVO de horário de trabalho — e por isso 6x1, 12x36 e escala
        de sábado já funcionam sem código novo.

        ALMOÇO: desde o Odoo 17, `day_period='lunch'` aparece como
        linha do calendário. Somá-la faria 8h virarem 9h previstas e
        todo dia sairia como "parcial". Filtrada aqui.

        FERIADO: `resource.calendar.leaves` sem `resource_id` é feriado
        global. Sem isso, 7 de setembro sairia como falta.
        """
        self.ensure_one()
        cal = self.employee_id.resource_calendar_id
        if not cal or not self.data:
            return 0.0

        # Feriado global ou folga coletiva.
        if self._gz_tem_feriado(cal):
            return 0.0

        dia_semana = str(self.data.weekday())
        linhas = cal.attendance_ids.filtered(
            lambda a: a.dayofweek == dia_semana
            # Almoço é linha do calendário desde o 17.0 e NÃO é
            # jornada. day_period pode ser 'morning', 'afternoon' ou
            # 'lunch'; só as duas primeiras contam.
            and getattr(a, "day_period", "morning") != "lunch")
        return round(sum(l.hour_to - l.hour_from for l in linhas), 2)

    @api.model
    def _gz_parcela_noturna(self, entrada, saida):
        """Quantas horas do intervalo caem entre 22h e 5h."""
        total = 0.0
        # Duas janelas por causa da virada: 22–24 e 0–5 (e 24–29).
        for ini, fim in ((22.0, 24.0), (0.0, 5.0), (24.0, 29.0)):
            inicio = max(entrada, ini)
            termino = min(saida, fim)
            if termino > inicio:
                total += termino - inicio
        return total

    def _gz_eh_domingo_ou_feriado(self):
        """Domingo ou feriado nacional — extra a 100%."""
        self.ensure_one()
        if not self.data:
            return False
        if self.data.weekday() == 6:  # domingo
            return True
        cal = self.employee_id.resource_calendar_id
        if not cal:
            return False
        return self._gz_tem_feriado(cal)

    def _gz_limites_utc_do_dia(self):
        """Início e fim do dia LOCAL, em UTC ingênuo (como o banco grava).

        FIX-6 (0811p): o feriado é gravado em UTC — 07/09 digitado em
        Brasília vira 07/09 03:00 → 08/09 02:59:59. Comparado com o dia
        "ingênuo" (00:00–23:59:59 sem fuso), invadia as três primeiras horas
        do dia seguinte: a terça inteira saía com previsto zero e extra a
        100%. O fuso é o do funcionário (o `tz` do recurso, o mesmo que o
        Odoo usa para a jornada), depois o do calendário e o da empresa.
        Só o fuso — feriado por empresa fica para depois (decisão do dono,
        Q4 de 12/11)."""
        self.ensure_one()
        emp = self.employee_id
        nome = (emp.tz or emp.resource_calendar_id.tz
                or emp.company_id.partner_id.tz or "UTC")
        try:
            fuso = ZoneInfo(nome)
        except (ZoneInfoNotFoundError, ValueError):
            fuso = ZoneInfo("UTC")
        inicio = datetime.combine(self.data, time.min, fuso)
        fim = datetime.combine(self.data, time.max, fuso)
        return (inicio.astimezone(timezone.utc).replace(tzinfo=None),
                fim.astimezone(timezone.utc).replace(tzinfo=None))

    def _gz_tem_feriado(self, cal):
        """Há folga coletiva (sem recurso) no calendário dele ou em todos,
        cobrindo o dia local?"""
        inicio, fim = self._gz_limites_utc_do_dia()
        return bool(self.env["resource.calendar.leaves"].search_count([
            ("calendar_id", "in", (cal.id, False)),
            ("resource_id", "=", False),
            ("date_from", "<=", fim),
            ("date_to", ">=", inicio),
        ]))

    @api.model
    def _gz_recalcular_feriados_abertos(self):
        """Refaz a apuração gravada dos dias vizinhos a feriado — só os
        ABERTOS (sem fechamento ou com fechamento aberto). FIX-6 (0811p):
        chamada pela migração 19.0.36.12.0; fechamento fechado não muda
        (o número já foi para a folha). Devolve os dias recalculados."""
        datas = set()
        folgas = self.env["resource.calendar.leaves"].sudo().search(
            [("resource_id", "=", False)])
        for folga in folgas:
            if not folga.date_from or not folga.date_to:
                continue
            d = folga.date_from.date() - timedelta(days=1)
            while d <= folga.date_to.date() + timedelta(days=1):
                datas.add(d)
                d += timedelta(days=1)
        if not datas:
            return self.browse()
        dias = self.sudo().search([
            ("data", "in", sorted(datas)),
            "|", ("fechamento_id", "=", False),
            ("fechamento_id.state", "=", "aberto"),
        ])
        if dias:
            # `modified` marca a apuração do dia e, em cadeia, os totais do
            # fechamento (aberto) que dependem dela.
            dias.modified(["data"])
            self.env.flush_all()
        return dias

    @api.depends("ocorrencia_id", "ocorrencia_id.tipo")
    def _compute_abonado(self):
        """Dia com afastamento justificado não desconta do banco.

        Corrigido em 06/09/2026: só `atestado` abonava. Férias e
        suspensão entravam como FALTA — o dia inteiro virava saldo
        negativo e o banco de horas fechava o mês devendo horas que
        o funcionário não devia. Férias é o caso mais comum: 30 dias
        de saldo negativo por engano.

        Falta e atraso NÃO abonam de propósito: são exatamente o que
        deve descontar.
        """
        TIPOS_ABONO = ("atestado", "ferias", "suspensao", "afastamento")
        for d in self:
            d.abonado = bool(
                d.ocorrencia_id and d.ocorrencia_id.tipo in TIPOS_ABONO)

    @api.depends("employee_id", "data")
    def _compute_display_name(self):
        for d in self:
            d.display_name = "%s · %s" % (
                d.employee_id.name or "?",
                d.data.strftime("%d/%m/%Y") if d.data else "?")


class GzPontoFechamento(models.Model):
    _name = "gz.ponto.fechamento"
    _description = "Fechamento mensal do ponto"
    _order = "competencia desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True,
        domain="[('gz_vinculo', '=', 'clt')]", tracking=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    competencia = fields.Date(
        string="Competência", required=True, tracking=True,
        default=lambda s: fields.Date.today().replace(day=1))
    dia_ids = fields.One2many("gz.ponto.dia", "fechamento_id",
                              string="Dias")

    horas_previstas = fields.Float(
        string="Previsto", digits=(16, 2), compute="_compute_totais",
        store=True)
    horas_trabalhadas = fields.Float(
        string="Trabalhado", digits=(16, 2), compute="_compute_totais",
        store=True)
    horas_extras = fields.Float(
        string="Horas extras", digits=(16, 2), compute="_compute_totais",
        store=True, tracking=True)
    horas_faltantes = fields.Float(
        string="Faltas e atrasos", digits=(16, 2),
        compute="_compute_totais", store=True, tracking=True)
    horas_noturnas = fields.Float(
        string="Adicional noturno", digits=(16, 2),
        compute="_compute_totais", store=True)
    dias_falta = fields.Integer(
        string="Dias de falta", compute="_compute_totais", store=True)
    dias_impares = fields.Integer(
        string="Dias com batida ímpar", compute="_compute_totais",
        store=True,
        help="Alguém esqueceu de bater. Precisa de ajuste antes de "
             "fechar — dia ímpar não entra no total.")

    # EXTRAS POR FAIXA — CLT art. 59 §1º (50%) e Súmula 146 (100%).
    # Dia útil é 50%; domingo e feriado é 100%. Mandar um total só
    # esconde a diferença, e o funcionário perde adicional.
    gz_exige_aprovacao = fields.Boolean(
        compute="_compute_gz_exige_aprovacao",
        string="Exige aprovação de extra",
        help="Espelho da configuração, para a tela decidir o que "
             "mostrar. Non-stored: lê o parâmetro na hora, então "
             "mudar a configuração reflete sem recompute.")

    def _compute_gz_exige_aprovacao(self):
        exige = self.env["ir.config_parameter"].sudo().get_param(
            "gz_rh.exigir_aprovacao_extra") in ("True", "1", "true")
        for f in self:
            f.gz_exige_aprovacao = exige

    gz_extras_pendentes = fields.Float(
        string="Extras aguardando aprovação",
        compute="_compute_totais", store=True,
        help="Horas com saldo positivo que ainda não foram aprovadas "
             "e por isso NÃO entraram no total. Aparecem aqui para "
             "que ninguém as perca de vista.")
    gz_extras_acima_teto_mes = fields.Float(
        string="Extras acima do teto mensal",
        compute="_compute_totais", store=True,
        help="Quanto do total de extras passou do teto configurado "
             "para a competência. Habitualidade é o que a "
             "fiscalização olha — o dia isolado ela releva.")
    gz_teto_mes_estourado = fields.Boolean(
        compute="_compute_totais", store=True,
        string="Teto mensal estourado")
    gz_dias_acima_limite = fields.Integer(
        string="Dias acima de 2h extras",
        compute="_compute_totais", store=True,
        help="Art. 59 caput da CLT. O excesso continua devido ao "
             "trabalhador, mas é irregular e merece explicação.")
    horas_extras_50 = fields.Float(
        string="Extras 50%", digits=(16, 2), compute="_compute_totais",
        store=True, help="Extras em dia útil (CLT art. 59 §1º).")
    horas_extras_100 = fields.Float(
        string="Extras 100%", digits=(16, 2), compute="_compute_totais",
        store=True, help="Extras em domingo e feriado (Súmula 146).")

    saldo_banco = fields.Float(
        string="Saldo do banco de horas", digits=(16, 2),
        compute="_compute_totais", store=True,
        help="Extras menos faltas do MÊS.")

    # BANCO ACUMULADO — saldo que vem do mês anterior.
    # Art. 59 §5º: acordo individual permite banco com compensação
    # em até 6 meses. Aqui fica o saldo para saber quanto acumulou.
    saldo_anterior = fields.Float(
        string="Saldo anterior", digits=(16, 2),
        help="Horas do mês anterior. Preenchido pelo 'Apurar' a "
             "partir do fechamento precedente.")
    saldo_acumulado = fields.Float(
        string="Saldo acumulado", digits=(16, 2),
        compute="_compute_totais", store=True,
        help="Saldo anterior + saldo do mês.")

    state = fields.Selection(
        [("aberto", "Aberto"), ("fechado", "Fechado")],
        default="aberto", tracking=True, string="Situação")
    display_name = fields.Char(compute="_compute_display_name")

    _fechamento_unico = models.Constraint(
        "unique(employee_id, competencia)",
        "Já existe fechamento deste funcionário nesta competência.",
    )

    @api.depends("dia_ids.horas_trabalhadas", "dia_ids.saldo",
                 "dia_ids.situacao", "dia_ids.horas_noturnas",
                 "dia_ids.horas_previstas", "dia_ids.is_folga_feriado",
                 "dia_ids.abonado", "saldo_anterior",
                 # Sem isto, aprovar a extra não recomputaria o total:
                 # o gestor clicaria em Aprovar e o número não mudaria.
                 # É o mesmo defeito do badge de assinatura congelado,
                 # achado na auditoria de hoje cedo.
                 "dia_ids.gz_extra_aprovada")
    def _compute_totais(self):
        for f in self:
            dias = f.dia_ids
            f.horas_previstas = round(sum(dias.mapped("horas_previstas")), 2)
            f.horas_trabalhadas = round(
                sum(dias.mapped("horas_trabalhadas")), 2)
            f.horas_noturnas = round(sum(dias.mapped("horas_noturnas")), 2)
            # Extras e faltas SEPARADAS, não o saldo líquido.
            #
            # Extra se paga com adicional; falta se desconta sem. Somar
            # os dois antes esconde 10h extras que viraram 2h porque
            # houve 8h de falta — e o funcionário perde o adicional das
            # dez.
            Cfg = self.env["gz.rh.config"]
            # A exigência de aprovação é OPT-IN (07/09/2026). Ligar
            # por padrão zeraria as extras de todo fechamento aberto na
            # hora do upgrade — mudança silenciosa em número que vai
            # para a folha é exatamente o que não se faz. Quem liga é
            # o operador, em Configuração do Ponto, sabendo que a
            # partir dali alguém precisa aprovar.
            exige = self.env["ir.config_parameter"].sudo().get_param(
                "gz_rh.exigir_aprovacao_extra") in ("True", "1", "true")
            extras_50 = extras_100 = extras_pendentes = 0.0
            # ── Modo do limite diário (07/09/2026) ────────────────
            # "alerta": passa do limite, entra no total e o sistema
            #           avisa. É o padrão — nunca cortar hora devida.
            # "bloqueia": passa do limite, NÃO entra no total até
            #           alguém aprovar aquele dia. O limite ganha
            #           dente sem virar corte: a hora fica em
            #           "aguardando aprovação", visível, e o gestor
            #           decide. Nada é perdido, só não vai para a
            #           folha sozinho.
            modo = Cfg.gz_get("gz_rh.extra_acima_do_limite")
            limite_dia = Cfg.gz_get("gz_rh.limite_extra_dia")
            bloqueia = modo == "bloqueia" and limite_dia > 0

            for d in dias:
                if d.saldo > 0:
                    if bloqueia and d.saldo > limite_dia \
                            and not d.gz_extra_aprovada:
                        # Acima do limite e sem aprovação: a hora NÃO
                        # some — fica pendente e aparece no alerta.
                        extras_pendentes += d.saldo
                        continue
                    if exige and not d.gz_extra_aprovada:
                        # Não some ao total, mas não some do mapa: o
                        # gestor precisa VER o que está esperando
                        # decisão, senão a extra some sem ninguém
                        # perceber e o funcionário reclama depois.
                        extras_pendentes += d.saldo
                        continue
                    if d.is_folga_feriado:
                        extras_100 += d.saldo
                    else:
                        extras_50 += d.saldo
            f.gz_extras_pendentes = round(extras_pendentes, 2)
            limite = _gz_limite_extra(self.env)
            f.gz_dias_acima_limite = len(dias.filtered(
                lambda d: limite and d.saldo > limite
                and d.situacao == "extra")) if limite else 0
            f.horas_extras_50 = round(extras_50, 2)
            f.horas_extras_100 = round(extras_100, 2)
            f.horas_extras = round(extras_50 + extras_100, 2)

            # ── Teto MENSAL (07/09/2026) ──────────────────────────
            # O limite diário sozinho não vê habitualidade: quinze
            # dias com 1h50 de extra passam pelo teto de 2h todos os
            # dias e somam 27h no mês. É a soma que a fiscalização
            # olha, e é ela que vira adicional de risco em
            # reclamatória.
            teto_mes = Cfg.gz_get("gz_rh.limite_extra_mes")
            acima = (f.horas_extras - teto_mes) if teto_mes else 0.0
            f.gz_extras_acima_teto_mes = round(max(acima, 0.0), 2)
            f.gz_teto_mes_estourado = bool(
                teto_mes and f.horas_extras > teto_mes)
            # Faltas: dias abonados (atestado) NÃO contam como falta.
            f.horas_faltantes = round(
                abs(sum(d.saldo for d in dias
                        if d.saldo < 0 and not d.abonado)), 2)
            f.saldo_banco = round(f.horas_extras - f.horas_faltantes, 2)
            # AUDITORIA 07/09 (P1): o acumulado IGNORAVA os
            # movimentos do banco. Extra paga na folha gerava o
            # débito no razão, mas o acumulado somava anterior + mês
            # e o mês seguinte herdava o saldo cheio — as horas pagas
            # nunca saíam do banco. Agora: anterior + mês + razão.
            movs = 0.0
            if "gz.banco.horas.mov" in self.env and f.competencia:
                movs = sum(self.env["gz.banco.horas.mov"].sudo().search([
                    ("employee_id", "=", f.employee_id.id),
                    ("competencia", "=", f.competencia.replace(day=1)),
                ]).mapped("horas"))
            f.saldo_acumulado = round(
                (f.saldo_anterior or 0.0) + f.saldo_banco + movs, 2)
            f.dias_falta = len(dias.filtered(
                lambda d: d.situacao == "falta" and not d.abonado))
            f.dias_impares = len(
                dias.filtered(lambda d: d.situacao == "impar"))

    @api.depends("employee_id", "competencia")
    def _compute_display_name(self):
        for f in self:
            f.display_name = "%s · %s" % (
                f.employee_id.name or "?",
                f.competencia.strftime("%m/%Y") if f.competencia else "?")

    def _gz_importar_do_relogio(self, ini, fim):
        """Importa batidas e afastamentos deste funcionário no período.

        Chamado pelo Apurar. Isola a falha: sem conexão, ou sem banco
        configurado, a apuração segue com o que já está no sistema e
        o motivo fica no chatter — apurar não pode travar porque o
        Secullum caiu.
        """
        self.ensure_one()
        emp = self.employee_id
        cpf = getattr(emp, "gz_cpf", False)
        pis = getattr(emp, "gz_pis", False)
        if not (cpf or pis):
            aviso = _("%s sem CPF/PIS no cadastro — não dá para "
                      "pedir as batidas ao Secullum.") % emp.name
            self.message_post(body=aviso)
            return {"aviso": aviso}
        Param = self.env["ir.config_parameter"].sudo()
        ativo = Param.get_param("gz_rh.pontoweb_ativo") in (
            "True", "1", "true")
        banco = (Param.get_param(
            "gz_rh.pontoweb_banco_%s" % self.company_id.id)
            or Param.get_param("gz_rh.pontoweb_banco"))
        if not ativo or not banco:
            aviso = _("Conexão com o Secullum não configurada "
                      "(Configuração do Ponto). Apurado só com o que "
                      "já está no sistema.")
            self.message_post(body=aviso)
            return {"aviso": aviso}

        Cliente = self.env["gz.pontoweb.client"]
        Batida = self.env["gz.ponto.batida"].sudo()
        try:
            token = Cliente.gz_autenticar()
            registros = Cliente.gz_listar_batidas(
                token, banco, ini, fim, cpf=cpf, pis=pis)
        except Exception as exc:  # noqa: BLE001
            aviso = _("Secullum indisponível (%s). Apurado com o que "
                      "já havia importado.") % str(exc)[:120]
            self.message_post(body=aviso)
            return {"aviso": aviso}

        # Dedup pelo externo_id, como o import em lote.
        existentes = set()
        ids_ext = [str(r.get("Id")) for r in registros if r.get("Id")]
        if ids_ext:
            self.env.cr.execute(
                "SELECT externo_id FROM gz_ponto_batida "
                "WHERE externo_id = ANY(%s)", (ids_ext,))
            existentes = {row[0] for row in self.env.cr.fetchall()}

        criadas = 0
        dias_com_novas = set()
        for reg in registros:
            ext = str(reg.get("Id")) if reg.get("Id") else False
            if ext and ext in existentes:
                continue
            data, hora = self._gz_data_hora(reg)
            if not data:
                continue
            Batida.create({
                "employee_id": emp.id,
                "data": data, "hora": hora,
                "tipo_batida": self._gz_tipo_batida(reg),
                "origem": "pontoweb",
                "externo_id": ext or False,
            })
            criadas += 1
            dias_com_novas.add(data)

        # #5 — A SECULLUM É A FONTE DA VERDADE. Se o dia recebeu
        # batida NOVA do relógio, os ajustes manuais daquele dia caem:
        # ajuste feito lá (que gera batida nova aqui) prevalece sobre
        # o paliativo feito no Odoo. Dia sem novidade do relógio
        # mantém o ajuste manual — a Secullum não trouxe nada melhor.
        if dias_com_novas:
            manuais = Batida.search([
                ("employee_id", "=", emp.id),
                ("data", "in", list(dias_com_novas)),
                ("origem", "in", ("manual", "ajuste")),
            ])
            if manuais:
                resumo = ", ".join(sorted(
                    d.strftime("%d/%m") for d in set(
                        manuais.mapped("data"))))
                manuais.unlink()
                self.message_post(body=_(
                    "Ajustes manuais substituídos pelo relógio "
                    "(Secullum prevalece): %s.") % resumo)

        # Afastamentos do período (férias, atestado) para não virar falta.
        try:
            a = self.gz_importar_afastamentos(ini, fim, self.company_id.id)
            afast = a.get("criados", 0)
        except Exception:  # noqa: BLE001
            afast = 0

        if criadas or afast:
            self.message_post(body=_(
                "Importado do Secullum: %(b)s batida(s) nova(s), "
                "%(a)s afastamento(s).") % {"b": criadas, "a": afast})
        return {"criadas": criadas, "afastamentos": afast}

    # ------------------------------------------------------------------
    def action_apurar(self):
        """Monta os dias do mês a partir das batidas.

        TODOS os dias do mês são criados, não só os com batida. O dia
        sem batida É a falta — e era justamente o que não existia na
        versão anterior: `dias_falta` saía zero quando alguém faltava
        o dia inteiro.
        """
        avisos = []
        for f in self:
            if f.state == "fechado":
                raise UserError(_(
                    "Fechamento já fechado. Reabra antes de reapurar."))
            ini = f.competencia.replace(day=1)
            prox = (ini + timedelta(days=32)).replace(day=1)
            fim = prox - timedelta(days=1)

            # NUNCA apurar o futuro — 07/09/2026. Apurar dia 7 criava
            # os 30 dias do mês e marcava FALTA do 8 ao 30: 176 horas
            # de dívida que ninguém devia, e o banco de horas nascia
            # estourado. O ponto só existe até hoje; o resto do mês
            # ainda não aconteceu.
            hoje = fields.Date.context_today(f)
            if ini > hoje:
                raise UserError(_(
                    "A competência %s ainda não começou — não há "
                    "ponto para apurar.") % ini.strftime("%m/%Y"))
            fim = min(fim, hoje)

            # Puxa do Secullum ANTES de montar os dias. Falha NÃO
            # passa em silêncio: volta na notificação (o chatter
            # também guarda).
            resultado = f._gz_importar_do_relogio(ini, fim)
            if resultado and resultado.get("aviso"):
                avisos.append("%s: %s" % (
                    f.employee_id.name, resultado["aviso"]))

            Batida = self.env["gz.ponto.batida"]
            Dia = self.env["gz.ponto.dia"]

            # Desvincula dias anteriores para não acumular de rodadas
            # anteriores.
            f.dia_ids.write({"fechamento_id": False})

            batidas = Batida.search([
                ("employee_id", "=", f.employee_id.id),
                ("data", ">=", ini), ("data", "<=", fim),
            ])

            # Mapa data→batidas para não buscar dentro do laço.
            batidas_por_data = {}
            for b in batidas:
                batidas_por_data.setdefault(b.data, self.env["gz.ponto.batida"])
                batidas_por_data[b.data] |= b

            # TODOS os dias do mês, não só os com batida.
            dias_do_mes = [ini + timedelta(days=i)
                           for i in range((fim - ini).days + 1)]

            for data in dias_do_mes:
                dia = Dia.search([
                    ("employee_id", "=", f.employee_id.id),
                    ("data", "=", data)], limit=1)
                if not dia:
                    dia = Dia.create({
                        "employee_id": f.employee_id.id, "data": data})
                dia_batidas = batidas_por_data.get(data)
                if dia_batidas:
                    dia_batidas.write({"dia_id": dia.id})
                dia.fechamento_id = f.id

            # TURNO NOTURNO — parear batidas que cruzam a meia-noite.
            #
            # Quem bate ponto às 22h no dia D e sai às 02h no dia D+1
            # produz batida ímpar nos dois dias. O pareamento move a
            # saída do dia D+1 para o dia D, usando dois critérios:
            #
            # 1. Se `tipo_batida` está preenchido (PontoWeb manda E/S):
            #    última do dia D é "E" + primeira do dia D+1 é "S" → par.
            #
            # 2. Se não há tipo: última do dia D > 20h + primeira do
            #    dia D+1 < 8h + ambos ímpares → provável virada.
            #
            # Mover a batida é mais limpo que duplicar: o dia D fica
            # com as horas reais, e o dia D+1 perde o que não era dele.
            self._gz_parear_turnos_noturnos(f, dias_do_mes)

            # Busca saldo do fechamento anterior para o banco acumulado.
            anterior = self.search([
                ("employee_id", "=", f.employee_id.id),
                ("competencia", "<", f.competencia),
            ], order="competencia desc", limit=1)
            f.saldo_anterior = anterior.saldo_acumulado if anterior else 0.0

            # Vincula ocorrências do mês aos dias correspondentes.
            # Atestado no dia 12 → dia apurado do dia 12 fica abonado.
            ocorrencias = self.env["gz.rh.ocorrencia"].search([
                ("employee_id", "=", f.employee_id.id),
                ("data", ">=", ini), ("data", "<=", fim),
                # Mesma família do bug do abono: só atestado
                # vinculava. Férias importadas ficavam órfãs e o dia
                # continuava como falta.
                ("tipo", "in", ("atestado", "ferias", "suspensao",
                                "afastamento")),
            ])
            # Mapa data→dia para vincular sem search dentro do laço.
            mapa_dia_oc = {d.data: d for d in f.dia_ids}
            for oc in ocorrencias:
                dia = mapa_dia_oc.get(oc.data)
                if dia and not dia.ocorrencia_id:
                    dia.ocorrencia_id = oc.id
                    if oc.data_fim:
                        d_atual = oc.data + timedelta(days=1)
                        while d_atual <= oc.data_fim:
                            dia2 = mapa_dia_oc.get(d_atual)
                            if dia2 and not dia2.ocorrencia_id:
                                dia2.ocorrencia_id = oc.id
                            d_atual += timedelta(days=1)

            f.dia_ids.invalidate_recordset()

        # #2 — falha de conexão NÃO passa em silêncio. O chatter
        # guarda o detalhe; a notificação garante que o operador viu.
        if avisos:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Apurado com avisos"),
                    "message": "\n".join(avisos),
                    "type": "warning",
                    "sticky": True,
                },
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Apuração"),
                "message": _("Ponto apurado até a data atual."),
                "type": "success",
                "next": {"type": "ir.actions.act_window",
                          "res_model": "gz.ponto.fechamento",
                          "res_id": self[:1].id,
                          "view_mode": "form"},
            },
        }

    # ESPELHO DE PONTO — para assinatura via gz_sign.
    # Portaria MTP 671/2021 exige que o funcionário tenha acesso ao
    # espelho e que haja registro de ciência. O gz_sign cuida da
    # trilha; aqui fica o botão e a geração do conteúdo.
    # ESPELHO DE PONTO — vínculo SEM dependência de gz_sign.
    #
    # Many2one para "gz.sign.request" derrubaria a instalação quando
    # gz_sign não estiver instalado (classe 4: comodel fora do depends).
    # Integer + Char guardam a referência sem exigir o modelo.
    gz_sign_request_id = fields.Integer(
        string="Id do espelho", readonly=True, copy=False)
    gz_sign_request_name = fields.Char(
        string="Espelho assinado", readonly=True, copy=False)
    gz_assinatura_status = fields.Selection(
        [("nao_enviado", "Não enviado"),
         ("pendente", "Pendente"),
         ("assinado", "Assinado")],
        compute="_compute_gz_assinatura_status",
        search="_search_gz_assinatura_status",
        string="Status assinatura")
    # AUDITORIA 07/09: era store=True com depends só do id local. O
    # funcionário assinava no gz_sign e NADA tocava o fechamento —
    # o badge ficava "Pendente" para sempre. Non-stored lê o request
    # na hora; o search mantém os filtros da lista funcionando.

    def action_gz_baixar_espelho(self):
        """Download do PDF assinado sem carregar binário na lista."""
        self.ensure_one()
        Request = self.env.get("gz.sign.request")
        if Request is None or not self.gz_sign_request_id:
            raise UserError(_("Este fechamento não tem espelho."))
        req = Request.sudo().browse(self.gz_sign_request_id).exists()
        if not req or not req.documento_assinado:
            raise UserError(_("O espelho ainda não foi assinado."))
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/gz.sign.request/%s/documento_assinado/"
                   "%s?download=true" % (
                       req.id, "espelho_%s.pdf" % _limpo_nome(
                           self.employee_id.name)),
            "target": "self",
        }

    def _search_gz_assinatura_status(self, operator, value):
        if operator not in ("=", "!=") :
            return [("id", "=", 0)]
        Request = self.env.get("gz.sign.request")
        todos = self.sudo().search_read(
            [], ["id", "gz_sign_request_id"])
        req_ids = [t["gz_sign_request_id"] for t in todos
                   if t["gz_sign_request_id"]]
        concluidos = set()
        existentes = set()
        if Request is not None and req_ids:
            for r in Request.sudo().browse(req_ids).exists():
                existentes.add(r.id)
                if r.state == "concluido":
                    concluidos.add(r.id)
        def status_de(t):
            rid = t["gz_sign_request_id"]
            if not rid or rid not in existentes:
                return "nao_enviado"
            return "assinado" if rid in concluidos else "pendente"
        alvo = [t["id"] for t in todos
                if (status_de(t) == value) == (operator == "=")]
        return [("id", "in", alvo)]
    gz_doc_assinado = fields.Binary(
        compute="_compute_gz_doc_assinado",
        string="Espelho assinado (PDF)")
    gz_doc_assinado_nome = fields.Char(
        compute="_compute_gz_doc_assinado")

    @api.depends("gz_sign_request_id")
    def _compute_gz_assinatura_status(self):
        Request = self.env.get("gz.sign.request")
        for f in self:
            if not f.gz_sign_request_id or Request is None:
                f.gz_assinatura_status = "nao_enviado"
                continue
            req = Request.sudo().browse(f.gz_sign_request_id).exists()
            if not req:
                f.gz_assinatura_status = "nao_enviado"
            elif req.state == "concluido":
                f.gz_assinatura_status = "assinado"
            else:
                f.gz_assinatura_status = "pendente"

    @api.depends("gz_sign_request_id")
    def _compute_gz_doc_assinado(self):
        Request = self.env.get("gz.sign.request")
        for f in self:
            if not f.gz_sign_request_id or Request is None:
                f.gz_doc_assinado = False
                f.gz_doc_assinado_nome = False
                continue
            req = Request.sudo().browse(f.gz_sign_request_id).exists()
            if req and req.documento_assinado:
                f.gz_doc_assinado = req.documento_assinado
                f.gz_doc_assinado_nome = req.documento_assinado_nome or (
                    "espelho_%s_%s.pdf" % (
                        f.employee_id.name or "func",
                        f.competencia.strftime("%Y%m")
                        if f.competencia else ""))
            else:
                f.gz_doc_assinado = False
                f.gz_doc_assinado_nome = False

    def _gz_parear_turnos_noturnos(self, fechamento, dias_do_mes):
        """Move batidas de saída noturna para o dia da entrada.

        Turno 22h–02h: a entrada está no dia D e a saída no dia D+1.
        Sem pareamento, os dois dias ficam "ímpares" e nenhum calcula
        horas.

        Usa dicionário de dias em memória (f.dia_ids) em vez de search
        por data — evita 2 × N queries para N dias do mês.
        """
        # Mapa data→dia a partir do que JÁ está vinculado ao fechamento.
        mapa_dia = {d.data: d for d in fechamento.dia_ids}
        for i, data_d in enumerate(dias_do_mes[:-1]):
            data_d1 = dias_do_mes[i + 1]
            dia_d = mapa_dia.get(data_d)
            dia_d1 = mapa_dia.get(data_d1)
            if not dia_d or not dia_d1:
                continue

            bat_d = dia_d.batida_ids.sorted("hora")
            bat_d1 = dia_d1.batida_ids.sorted("hora")
            if not bat_d or not bat_d1:
                continue

            # Só parear se ambos os dias têm batidas ímpares.
            if len(bat_d) % 2 == 0 or len(bat_d1) % 2 == 0:
                continue

            ultima_d = bat_d[-1]
            primeira_d1 = bat_d1[0]

            pareado = False

            # Critério 1: tipo E/S preenchido (PontoWeb).
            if ultima_d.tipo_batida == "E" and primeira_d1.tipo_batida == "S":
                pareado = True

            # Critério 2: heurística por horário.
            Cfg = self.env["gz.rh.config"]
            saida_apos = Cfg.gz_get("gz_rh.noturno_pareia_saida_apos")
            entrada_antes = Cfg.gz_get(
                "gz_rh.noturno_pareia_entrada_antes")
            if not pareado and ultima_d.hora >= saida_apos \
                    and primeira_d1.hora < entrada_antes:
                pareado = True

            if pareado:
                primeira_d1.write({"dia_id": dia_d.id})
                dia_d.invalidate_recordset(["batida_ids"])
                dia_d1.invalidate_recordset(["batida_ids"])

    def action_fechar(self):
        for f in self:
            if f.state == "fechado":
                continue
            # Mês que ainda não acabou não se fecha — 07/09/2026.
            # Fechar dia 7 congelaria um mês pela metade e mandaria
            # "faltas" dos dias que ainda nem aconteceram para a
            # folha. Exceção consciente (desligamento no meio do
            # mês): with_context(gz_fechar_parcial=True).
            hoje = fields.Date.context_today(f)
            ini = f.competencia.replace(day=1)
            fim_mes = ((ini + timedelta(days=32)).replace(day=1)
                       - timedelta(days=1))
            if fim_mes > hoje and not self.env.context.get(
                    "gz_fechar_parcial"):
                raise UserError(_(
                    "A competência %(c)s só termina em %(f)s. Fechar "
                    "agora congelaria o mês pela metade.\n\n"
                    "Se é um desligamento e o fechamento parcial é "
                    "intencional, peça ao administrador.") % {
                        "c": f.competencia.strftime("%m/%Y"),
                        "f": fim_mes.strftime("%d/%m/%Y")})
            if f.dias_impares:
                raise UserError(_(
                    "%(n)s dia(s) com batida ímpar.\n\n"
                    "Alguém esqueceu de bater, e esses dias NÃO entram "
                    "no total — fechar assim mandaria para a "
                    "contabilidade um número que não bate com a "
                    "realidade. Corrija as batidas antes."
                ) % {"n": f.dias_impares})
            f.state = "fechado"
        return True

    def action_reabrir(self):
        self.write({"state": "aberto"})
        return True

    def action_enviar_espelho(self):
        """Gera PDF do espelho via relatório QWeb e envia para assinatura.

        Usa o relatório `gz_rh_clts_pjs.report_ponto` que já existe —
        elimina a duplicação do `_gz_espelho_html` e evita chamar
        `_run_wkhtmltopdf` (API que pode ter mudado entre versões).

        Só funciona com o gz_sign instalado. Sem ele, o botão não
        aparece (invisible na view).
        """
        self.ensure_one()
        if self.state != "fechado":
            raise UserError(_(
                "Feche o ponto antes de enviar o espelho."))
        if self.gz_sign_request_id:
            raise UserError(_(
                "Já existe espelho enviado (%s). Cancele-o antes de "
                "enviar outro.") % (self.gz_sign_request_name or ""))

        if "gz.sign.request" not in self.env:
            raise UserError(_(
                "O módulo GZ Sign não está instalado. Instale-o para "
                "usar a assinatura de espelho de ponto."))

        import base64
        # Gera PDF pelo relatório QWeb existente (M6: fonte única).
        report = self.env.ref("gz_rh_clts_pjs.action_report_ponto")
        pdf_content, _fmt = report._render_qweb_pdf(
            report.report_name, self.ids)
        pdf_b64 = base64.b64encode(pdf_content)
        nome_arquivo = "Espelho_%s_%s.pdf" % (
            (self.employee_id.name or "").replace(" ", "_"),
            self.competencia.strftime("%m_%Y"))

        emp = self.employee_id
        contato = emp.work_contact_id or emp.address_home_id
        email = contato.email if contato else (emp.work_email or "")
        # `.mobile` foi REMOVIDO do res.partner na v19 (11/09/2026):
        # o celular passou a viver em `phone`. Manter a leitura
        # levantaria AttributeError na hora de montar a mensagem —
        # e só quando houvesse contato, o que torna o defeito
        # intermitente.
        telefone = (contato.phone or "") if contato else ""

        # sudo: a permissão de enviar o espelho é IMPLÍCITA em quem
        # pode fechar o ponto (hr.group_hr_manager já chegou até aqui).
        # Exigir também o grupo do gz_sign seria pedir que o gestor de
        # RH acumulasse um grupo de outro módulo só para clicar num
        # botão que o fluxo do ponto já autorizou. O request nasce em
        # nome do usuário atual pelo campo created_uid — sudo não
        # esconde quem enviou.
        request = self.env["gz.sign.request"].sudo().create({
            "assunto": _("Espelho de ponto — %s · %s") % (
                emp.name, self.competencia.strftime("%m/%Y")),
            "documento": pdf_b64,
            "documento_nome": nome_arquivo,
            "res_model": self._name,
            "res_id": self.id,
            "company_id": self.company_id.id,
            "mensagem": _(
                "<p>Confira as horas trabalhadas, extras, faltas e "
                "adicional noturno do mês <b>%s</b>.</p>"
                "<p>Se estiver de acordo, assine abaixo.</p>"
            ) % self.competencia.strftime("%m/%Y"),
            "signatario_ids": [(0, 0, {
                "nome": emp.name,
                "partner_id": contato.id if contato else False,
                "documento": emp.gz_cpf or "",
                "email": email,
                "telefone": telefone,
                "papel": _("Funcionário"),
            })],
        })
        self.gz_sign_request_id = request.id
        self.gz_sign_request_name = request.name

        # request já é sudo (veio do create sudo). action_enviar
        # herda — o envio é parte da mesma permissão implícita.
        if email or telefone:
            request.action_enviar()

        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.sign.request",
            "res_id": request.id,
            "view_mode": "form",
        }


    # ------------------------------------------------------------------
    @api.model
    def gz_importar_pontoweb(self, data_inicio, data_fim, company_id=None):
        """Traz as batidas do relógio e as guarda.

        Casa pelo CPF, com PIS de reserva. `FuncionarioId` é o id
        interno do PontoWeb e não existe aqui.

        Batida já importada é pulada pelo `externo_id` — reimportar o
        mesmo período não duplica nada, que é o comportamento que se
        espera de quem roda de novo por precaução.
        """
        Cliente = self.env["gz.pontoweb.client"]
        Param = self.env["ir.config_parameter"].sudo()
        empresa = company_id or self.env.company.id
        banco = (Param.get_param("gz_rh.pontoweb_banco_%s" % empresa)
                 or Param.get_param("gz_rh.pontoweb_banco"))
        if not banco:
            raise UserError(_(
                "Falta o id do banco do PontoWeb para esta empresa.\n\n"
                "Use o botão Testar Conexão para descobri-lo."))

        token = Cliente.gz_autenticar()
        registros = Cliente.gz_listar_batidas(
            token, banco, data_inicio, data_fim)

        Emp = self.env["hr.employee"].sudo()
        Batida = self.env["gz.ponto.batida"].sudo()
        criadas = puladas = 0
        sem_funcionario = set()

        # Mapa CPF→employee para não buscar dentro do laço.
        # A versão anterior fazia search por registro: 2.000 batidas ×
        # 30 funcionários = 60 mil comparações em Python.
        funcionarios = Emp.search([("company_id", "=", empresa)])
        mapa_cpf = {}
        mapa_pis = {}
        for e in funcionarios:
            cpf = "".join(c for c in (e.gz_cpf or "") if c.isdigit())
            if cpf:
                mapa_cpf[cpf] = e
            pis = "".join(c for c in (e.gz_pis or "") if c.isdigit())
            if pis:
                mapa_pis[pis] = e

        # Set dos externo_id do período para não fazer search_count por
        # batida (era N+1).
        existentes = set()
        if registros:
            ids_brutos = [str(r.get("Id") or "") for r in registros
                          if r.get("Id")]
            if ids_brutos:
                self.env.cr.execute(
                    "SELECT externo_id FROM gz_ponto_batida "
                    "WHERE externo_id = ANY(%s)",
                    [ids_brutos])
                existentes = {row[0] for row in self.env.cr.fetchall()}

        for r in registros:
            ext = str(r.get("Id") or "")
            if ext and ext in existentes:
                puladas += 1
                continue
            func = self._gz_achar_funcionario_mapa(
                r.get("FuncionarioCpf"), r.get("FuncionarioPis"),
                mapa_cpf, mapa_pis)
            if not func:
                sem_funcionario.add(
                    r.get("FuncionarioCpf") or r.get("FuncionarioPis") or "?")
                continue
            data, hora = self._gz_data_hora(r)
            if not data:
                continue
            Batida.create({
                "employee_id": func.id, "data": data, "hora": hora,
                "origem": "pontoweb", "externo_id": ext or False,
                "tipo_batida": self._gz_tipo_batida(r),
            })
            criadas += 1

        if sem_funcionario:
            _logger.warning(
                "PontoWeb: %s documento(s) sem funcionário correspondente: "
                "%s", len(sem_funcionario),
                ", ".join(sorted(sem_funcionario)[:10]))
        _logger.info(
            "PontoWeb: %s batida(s) importada(s), %s já existiam, "
            "%s documento(s) sem cadastro.",
            criadas, puladas, len(sem_funcionario))
        return {"criadas": criadas, "puladas": puladas,
                "sem_cadastro": sorted(sem_funcionario)}

    @api.model
    def _gz_achar_funcionario_mapa(self, cpf, pis, mapa_cpf, mapa_pis):
        """CPF primeiro, PIS de reserva — usando dicionário pré-montado."""
        for valor, mapa in ((cpf, mapa_cpf), (pis, mapa_pis)):
            doc = "".join(c for c in (valor or "") if c.isdigit())
            if doc and doc in mapa:
                return mapa[doc]
        return self.env["hr.employee"].browse()

    @api.model
    def _gz_data_hora(self, registro):
        """Converte o que a API manda para data e hora decimal."""
        bruto = (registro.get("Data") or "")[:10]
        hora_txt = registro.get("Hora") or "00:00"
        try:
            data = datetime.strptime(bruto, "%Y-%m-%d").date()
        except ValueError:
            try:
                data = datetime.strptime(bruto, "%d/%m/%Y").date()
            except ValueError:
                return None, 0.0
        partes = str(hora_txt).split(":")
        try:
            hora = int(partes[0]) + int(partes[1]) / 60.0
        except (ValueError, IndexError):
            hora = 0.0
        return data, round(hora, 4)

    @api.model
    def _gz_tipo_batida(self, registro):
        """Extrai E (entrada) ou S (saída) do registro do PontoWeb.

        O campo `Tipo` no JSON pode ser 'E', 'S', 'Entrada', 'Saída',
        ou número (1=E, 2=S). Normaliza para o Selection.
        """
        raw = str(registro.get("Tipo") or "").strip().upper()
        if raw in ("E", "ENTRADA", "1"):
            return "E"
        if raw in ("S", "SAIDA", "SAÍDA", "2"):
            return "S"
        return False

    @api.model
    def gz_importar_afastamentos(self, data_inicio, data_fim,
                                 company_id=None):
        """Importa férias, atestados e licenças do PontoWeb.

        Sem isto, o dia de férias chega sem batida e o cálculo o trata
        como FALTA — trinta dias de saldo negativo no banco de horas
        de quem estava de férias por direito.

        Cada afastamento vira uma `gz.rh.ocorrencia`, que o dia de
        ponto encontra por (funcionário, data) e usa para abonar.
        Idempotente: afastamento já importado não duplica.
        """
        empresa = company_id or self.env.company.id
        Cliente = self.env["gz.pontoweb.client"]
        Param = self.env["ir.config_parameter"].sudo()
        banco = (Param.get_param("gz_rh.pontoweb_banco_%s" % empresa)
                 or Param.get_param("gz_rh.pontoweb_banco"))
        if not banco:
            raise UserError(_(
                "Falta o id do banco do PontoWeb para esta empresa. "
                "Use Testar Conexão para descobri-lo."))

        token = Cliente.gz_autenticar()
        registros = Cliente.gz_listar_afastamentos(
            token, banco, data_inicio, data_fim)
        if not registros:
            return {"criados": 0, "pulados": 0, "sem_funcionario": 0}

        Emp = self.env["hr.employee"].sudo()
        funcionarios = Emp.search([("company_id", "=", empresa)])
        mapa_cpf, mapa_pis = {}, {}
        for f in funcionarios:
            cpf = "".join(x for x in (f.gz_cpf or "") if x.isdigit()) \
                if "gz_cpf" in f._fields else ""
            pis = "".join(x for x in (f.gz_pis or "") if x.isdigit()) \
                if "gz_pis" in f._fields else ""
            if cpf:
                mapa_cpf[cpf] = f
            if pis:
                mapa_pis[pis] = f

        Ocorr = self.env["gz.rh.ocorrencia"].sudo()
        criados = pulados = sem_func = 0
        for reg in registros:
            cpf = "".join(x for x in str(reg.get("Cpf") or "")
                          if x.isdigit())
            pis = "".join(x for x in str(reg.get("NumeroPis") or "")
                          if x.isdigit())
            emp_rec = self._gz_achar_funcionario_mapa(
                cpf, pis, mapa_cpf, mapa_pis)
            if not emp_rec:
                sem_func += 1
                continue
            ini = self._gz_so_data(reg.get("Inicio"))
            fim = self._gz_so_data(reg.get("Fim"))
            if not ini:
                continue
            motivo = (reg.get("Motivo")
                      or reg.get("JustificativaNome") or "")
            tipo = self._gz_tipo_afastamento(motivo)
            # Idempotência: mesmo funcionário, mesma data de início,
            # mesmo tipo já importado não duplica.
            if Ocorr.search_count([
                    ("employee_id", "=", emp_rec.id),
                    ("data", "=", ini),
                    ("tipo", "=", tipo)]):
                pulados += 1
                continue
            Ocorr.create({
                "employee_id": emp_rec.id,
                "tipo": tipo,
                "data": ini,
                "data_fim": fim or ini,
                "descricao": (motivo or _("Afastamento PontoWeb"))[:200],
            })
            criados += 1
        return {"criados": criados, "pulados": pulados,
                "sem_funcionario": sem_func}

    @api.model
    def _gz_so_data(self, valor):
        """Data de string ISO ou dd/mm/aaaa. None se não der."""
        if not valor:
            return None
        txt = str(valor)[:10]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
            try:
                return datetime.strptime(txt, fmt).date()
            except ValueError:
                continue
        return None

    @api.model
    def _gz_tipo_afastamento(self, motivo):
        """Motivo do PontoWeb → tipo da ocorrência.

        O texto vem livre do Secullum; o casamento é por palavra-chave
        e cai em 'outro' quando não reconhece — nunca em 'falta', que
        descontaria por engano.
        """
        m = (motivo or "").lower()
        if "féri" in m or "feri" in m and "feriado" not in m:
            return "ferias"
        if "atestado" in m or "médic" in m or "medic" in m \
                or "doen" in m or "inss" in m:
            return "atestado"
        if "suspens" in m:
            return "suspensao"
        if "falta" in m:
            return "falta"
        return "outro"

    @api.model
    def _cron_gz_ponto_noturno(self):
        """05:00 — o RH acorda com o trabalho feito (item 2).

        Importa batidas + afastamentos de TODAS as empresas com
        Secullum ativo e reapura os fechamentos ABERTOS do mês
        corrente. "Apurar" vira conferência de algo pronto.
        Ímpar acumulando 3+ dias → atividade para o gestor. Falha de
        conexão → atividade, nunca silêncio.
        """
        Param = self.env["ir.config_parameter"].sudo()
        if Param.get_param("gz_rh.pontoweb_ativo") not in (
                "True", "1", "true"):
            return
        hoje = fields.Date.context_today(self)
        comp = hoje.replace(day=1)
        abertos = self.sudo().search([
            ("state", "=", "aberto"),
            ("competencia", ">=", comp - relativedelta(months=1)),
            ("competencia", "<=", comp),
        ], limit=200)
        falhas = []
        for f in abertos:
            try:
                with self.env.cr.savepoint():  # um fechamento não desfaz os outros
                    f.action_apurar()
            except Exception as exc:  # noqa: BLE001
                falhas.append("%s: %s" % (
                    f.employee_id.name, str(exc)[:80]))
                continue
            f.invalidate_recordset(["dias_impares"])
            minimo = self.env["gz.rh.config"].gz_get(
                "gz_rh.impares_para_atividade")
            if minimo and f.dias_impares >= minimo:
                f.activity_schedule(
                    "mail.mail_activity_data_todo",
                    summary=_("Ponto: %s dia(s) com batida ímpar")
                    % f.dias_impares,
                    note=_("Alguém esqueceu de bater. Corrija as "
                           "batidas antes do fechamento."),
                    user_id=(f.employee_id.parent_id.user_id.id
                             or self.env.ref("base.user_admin").id))
        if falhas:
            admin = self.env.ref("base.user_admin")
            self.env["mail.activity"].sudo().create({
                "res_model_id": self.env["ir.model"]._get_id(
                    "res.company"),
                "res_id": self.env.company.id,
                "activity_type_id": self.env.ref(
                    "mail.mail_activity_data_warning").id,
                "summary": _("Cron do ponto: %s falha(s)")
                % len(falhas),
                "note": "<br/>".join(falhas[:10]),
                "user_id": admin.id,
            })
        _logger.info("Cron ponto noturno: %s apurados, %s falhas.",
                     len(abertos) - len(falhas), len(falhas))

    @api.model
    def gz_recomputar_por_config(self):
        """Recomputa os fechamentos ABERTOS após mudança de config.

        AUDITORIA 07/09/2026 (P1): `gz_extras_pendentes`,
        `gz_dias_acima_limite` e os totais de extra são `store=True` e
        dependem de PARÂMETROS — que não podem entrar no
        `@api.depends`. Sem este empurrão, ligar a exigência de
        aprovação não mudaria nada na tela e, pior,
        `horas_extras_50` continuaria contando extra não aprovada: um
        número indo para a folha em desacordo com a configuração que o
        operador acabou de salvar.

        É o mesmo defeito do badge de assinatura congelado e do
        acumulado que ignorava o razão — a peça nova funciona, a
        integração com a velha é onde mora o bug. Terceira vez hoje.

        Só os ABERTOS: fechamento fechado tem número já entregue à
        contabilidade, e mudar configuração não reescreve o passado.
        """
        abertos = self.sudo().search([("state", "=", "aberto")])
        if abertos:
            abertos._compute_totais()
        return len(abertos)

    @api.model
    def gz_testar_conexao(self):
        return self.env["gz.pontoweb.client"].gz_testar_conexao()
