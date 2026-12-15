# -*- coding: utf-8 -*-
"""Feriados e recessos da clínica.

**O que isto resolve.** Fechar a clínica no dia 7 de setembro exigia
lançar ausência para cada profissional, um por um. Cinco profissionais,
cinco registros — e se alguém esquecer um, a agenda dele continua
oferecendo vaga num dia em que a porta está fechada.

O recesso de fim de ano é a mesma coisa, multiplicada pelos dias.

## Um modelo só, com período

Feriado e recesso não são coisas diferentes: **feriado é o recesso em
que início e fim coincidem**. Dois modelos exigiriam duas telas, duas
consultas na agenda e a pergunta "onde eu cadastro isso?" toda vez.

`data_fim` em branco significa um dia só. Quem cadastra 25/12 não
precisa preencher nada além.

## Por que não usar `resource.calendar.leaves` do Odoo

O Odoo tem ausência de recurso, e a tentação é reaproveitar. Duas razões
para não:

1. ela é **por recurso** — voltaríamos a lançar um por profissional,
   que é justamente o problema;
2. `resource.calendar` global existiria, mas prende a clínica ao
   calendário de trabalho da empresa, que serve ao RH e tem outra
   semântica. Fechamento de atendimento e jornada de funcionário são
   decisões diferentes que às vezes coincidem.

Modelo próprio, pequeno, com uma pergunta só: *a clínica atende neste
dia?*
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .consulta_agenda import ESTADOS_LIVRES

_logger = logging.getLogger(__name__)


class GzClinicaFechamento(models.Model):
    _name = "gz.clinica.fechamento"
    _description = "Feriado ou recesso da clínica"
    _order = "data_inicio desc"

    name = fields.Char(
        "Motivo", required=True,
        help="O que o paciente e a recepção leem. 'Feriado' explica "
             "menos que 'Independência' quando alguém consulta o "
             "histórico dois anos depois.")
    data_inicio = fields.Date(
        "De", required=True, index=True,
        default=fields.Date.context_today, help="Primeiro dia do período do fechamento.")
    data_fim = fields.Date(
        "Até", index=True,
        help="Em branco, vale só para o dia de início. Um feriado é o "
             "recesso em que os dois coincidem — por isso não há dois "
             "modelos.")

    tipo = fields.Selection(
        [("feriado", "Feriado"),
         ("recesso", "Recesso"),
         ("outro", "Outro fechamento")],
        string="Tipo", default="feriado", required=True,
        help="Só para organizar a listagem. A agenda trata os três "
             "igual: se o dia está aqui, não há vaga.")

    profissional_ids = fields.Many2many(
        "hr.employee", string="Só estes profissionais",
        domain=[("is_profissional_saude", "=", True)],
        help="Em branco, fecha a clínica INTEIRA — que é o caso comum.\n\n"
             "Preencha quando o fechamento for parcial: um plantão de "
             "sábado em que só a odontologia atende, por exemplo.")

    active = fields.Boolean(
        default=True,
        help="Desmarque para desfazer sem apagar. O histórico explica "
             "por que a agenda de um dia passado estava vazia.")
    observacoes = fields.Text("Observações", help="Anotações do fechamento.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True,
        help="Filial que fecha. O dia é o do relógio dela.")

    dias = fields.Integer(
        "Dias", compute="_compute_dias", store=True,
        help="Quantos dias o fechamento cobre. Ajuda a conferir o "
             "recesso de fim de ano de relance.")

    @api.depends("data_inicio", "data_fim")
    def _compute_dias(self):
        for rec in self:
            if not rec.data_inicio:
                rec.dias = 0
            elif not rec.data_fim:
                rec.dias = 1
            else:
                rec.dias = (rec.data_fim - rec.data_inicio).days + 1

    @api.constrains("data_inicio", "data_fim")
    def _check_periodo(self):
        for rec in self:
            if rec.data_fim and rec.data_fim < rec.data_inicio:
                raise ValidationError(_(
                    "O fechamento '%(nome)s' termina antes de começar.\n\n"
                    "Para um dia só, deixe 'Até' em branco."
                ) % {"nome": rec.name})

    def _compute_display_name(self):
        """Mostra o período no rótulo.

        Quem escolhe um fechamento numa lista precisa ver as datas —
        "Recesso" sozinho não distingue o de 2026 do de 2027.

        **`_compute_display_name` e não `name_get`.** O segundo é o
        padrão até a v16 e o Odoo 19 simplesmente NÃO O CHAMA — o
        método fica no arquivo, parece certo, e o rótulo continua sendo
        o `name` cru.

        Escrevi `name_get` por hábito, e só um teste pegou. O resto do
        portfólio já usa a forma nova (`atestado.py`, `cid10.py`).
        """
        for rec in self:
            if not rec.data_inicio:
                rec.display_name = rec.name or ""
                continue
            if rec.data_fim and rec.data_fim != rec.data_inicio:
                rec.display_name = "%s (%s a %s)" % (
                    rec.name,
                    rec.data_inicio.strftime("%d/%m"),
                    rec.data_fim.strftime("%d/%m/%Y"))
            else:
                rec.display_name = "%s (%s)" % (
                    rec.name, rec.data_inicio.strftime("%d/%m/%Y"))

    # ── A consulta que a agenda faz ──────────────────────────────────

    @api.private
    @api.model
    def gz_fechado_em(self, dia, profissional=None, company=None):
        """A clínica está fechada neste dia? Devolve o registro ou vazio.

        Devolve o REGISTRO, não booleano: quem chama pode querer o
        motivo — para dizer ao paciente "fechado: recesso de fim de ano"
        em vez de "sem horários disponíveis", que é a mensagem que
        gera telefonema.

        `profissional` restringe: um fechamento parcial só vale para
        quem está na lista dele.
        """
        if not dia:
            return self.browse()
        company = company or self.env.company

        dominio = [
            ("company_id", "=", company.id),
            ("data_inicio", "<=", dia),
            "|", ("data_fim", "=", False), ("data_fim", ">=", dia),
        ]
        candidatos = self.sudo().search(dominio)
        if not candidatos:
            return self.browse()

        # `data_fim` em branco vale só para o dia de início — o domínio
        # acima deixaria passar qualquer dia posterior.
        candidatos = candidatos.filtered(
            lambda f: f.data_fim or f.data_inicio == dia)

        if not profissional:
            # Sem profissional informado, só os fechamentos GERAIS
            # contam: um parcial não fecha a clínica.
            return candidatos.filtered(lambda f: not f.profissional_ids)[:1]

        return candidatos.filtered(
            lambda f: not f.profissional_ids
            or profissional in f.profissional_ids
        )[:1]

    @api.private
    @api.model
    def gz_dias_fechados(self, de, ate, profissional=None, company=None):
        """Conjunto de datas fechadas no intervalo.

        Para quem monta grade de vários dias: uma consulta em vez de
        uma por dia.
        """
        company = company or self.env.company
        fechamentos = self.sudo().search([
            ("company_id", "=", company.id),
            ("data_inicio", "<=", ate),
            "|", ("data_fim", "=", False), ("data_fim", ">=", de),
        ])
        if profissional:
            fechamentos = fechamentos.filtered(
                lambda f: not f.profissional_ids
                or profissional in f.profissional_ids)
        else:
            fechamentos = fechamentos.filtered(
                lambda f: not f.profissional_ids)

        dias = set()
        for f in fechamentos:
            fim = f.data_fim or f.data_inicio
            atual = max(f.data_inicio, de)
            limite = min(fim, ate)
            while atual <= limite:
                dias.add(atual)
                atual = fields.Date.add(atual, days=1)
        return dias


class GzClinicaConsultaFechamento(models.Model):
    """A agenda respeita o fechamento."""

    _inherit = "gz.clinica.consulta"

    gz_fechamento_ok = fields.Boolean(
        "Permitir em dia fechado", copy=False,
        help="Atendimento excepcional em feriado ou recesso (plantão, "
             "urgência, o profissional que aceitou vir). Fica registrado "
             "quem autorizou, para que ninguém precise adivinhar depois por "
             "que houve consulta num dia fechado.")
    gz_dia_fechado_motivo = fields.Char(
        "Dia fechado", compute="_compute_gz_dia_fechado_motivo",
        help="Feriado ou recesso que fecha a clínica (ou este profissional) "
             "no dia da consulta, no fuso da filial. Com ele preenchido, o "
             "formulário oferece \"Permitir em dia fechado\".")

    @api.depends("data_hora", "profissional_id", "company_id")
    def _compute_gz_dia_fechado_motivo(self):
        # Campo só do formulário (um registro por vez); a pergunta é a
        # mesma da constraint abaixo.
        for rec in self:
            fechado = rec._gz_fechamento_do_dia()
            rec.gz_dia_fechado_motivo = fechado.name if fechado else False

    def _gz_fechamento_do_dia(self):
        """Fechamento que cobre o dia LOCAL da consulta, ou vazio.

        Dia local da FILIAL da consulta (upgrade clínico, T1a): era o do
        usuário, e a consulta das 22h de um feriado (1h do dia seguinte em
        UTC) escapava ou caía no dia errado conforme o navegador.
        """
        self.ensure_one()
        if not self.data_hora:
            return self.env["gz.clinica.fechamento"]
        return self.env["gz.clinica.fechamento"].gz_fechado_em(
            self._gz_data_local(), self.profissional_id,
            self.company_id or self.env.company)

    @api.constrains("data_hora", "profissional_id", "estado",
                    "gz_fechamento_ok", "company_id")
    def _check_fechamento(self):
        """Impede agendar em dia fechado.

        Recusa no SALVAMENTO, não só na grade: a grade esconde a vaga,
        mas a recepção agenda por outros caminhos — importação, API,
        edição direta. Sem a constraint, a consulta entraria num dia em
        que ninguém vai trabalhar.

        A válvula é o CAMPO `gz_fechamento_ok` ("Permitir em dia
        fechado", no formulário). Até o upgrade a regra só lia uma chave
        de contexto que a tela nunca enviava: marcar a caixa não
        adiantava, e a única saída era o banco (T1a).
        """
        for consulta in self:
            if consulta.gz_fechamento_ok or not consulta.data_hora:
                continue
            if consulta.estado in ESTADOS_LIVRES:
                continue
            fechado = consulta._gz_fechamento_do_dia()
            if fechado:
                raise ValidationError(_(
                    "A clínica não atende em %(dia)s: %(motivo)s.\n\n"
                    "Se for atendimento excepcional — plantão, urgência "
                    "—, marque 'Permitir em dia fechado' na consulta."
                ) % {
                    "dia": consulta._gz_data_local().strftime("%d/%m/%Y"),
                    "motivo": fechado.name,
                })

    @api.constrains("gz_fechamento_ok")
    def _check_fechamento_autorizado(self):
        """Registra quem autorizou o atendimento em dia fechado.

        A caixa sozinha não diz quem marcou. Sem o rastro, daqui a um
        ano ninguém explica por que houve consulta em 25 de dezembro.
        """
        for consulta in self.filtered("gz_fechamento_ok"):
            consulta.message_post(body=_(
                "⚠ Autorizado atendimento em dia fechado por %s."
            ) % self.env.user.name)
