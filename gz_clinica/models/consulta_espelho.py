# -*- coding: utf-8 -*-
"""Cópia da consulta no Calendário do Odoo — o "espelho" (upgrade clínico, T7).

Para que serve
--------------
A cópia em `calendar.event` existe para a agenda PESSOAL do profissional
(e para o Google dele, pela ponte `gz_clinica_google`). A agenda da
clínica é a visão calendário da própria consulta. Por isso:

* organizador e ÚNICO participante = `profissional_id.user_id`, aceito.
  Sem usuário, não há cópia (e a que houver é arquivada);
* nada do paciente: título "<tipo de agendamento> · <código>", descrição
  vazia, local = sala, `privacy='private'`, `show_as='busy'`;
* `active = estado != 'cancelada'` (D13: arquivar, não apagar; com o
  Google, arquivar manda `status: cancelled`, `google_calendar/models/
  calendar.py:377-378`). Falta não arquiva: o horário ficou reservado;
* grava só o que mudou — toda gravação refazia `partner_ids` e `start`, e
  isso disparava convite e "data alterada" (`calendar_event.py:851-864`);
* a consulta é a fonte da verdade: mexer na cópia pelo Calendário dá
  UserError (`_gz_travar_espelho`), e apagar a cópia NÃO apaga a consulta
  (`ondelete="set null"`; antes `cascade` apagava a consulta por SQL, sem
  passar pelo `unlink` protegido dela);
* visibilidade por filial: `gz_company_id` + regra GLOBAL
  `rule_calendar_espelho_empresa` (`security/espelho_rules.xml`). Regra de
  grupo não restringe: a do calendário é `1=1` e elas se somam.

Contexto (`CTX_ESPELHO`, parecer odoo §1.1, conferido no fonte 19.0)
-------------------------------------------------------------------
`no_mail_to_attendees` (`calendar_attendee.py:141`), `skip_attendee_
notification` (`calendar_event.py:851-864`), `skip_contact_description`
(`:671-696`), `dont_notify` (`:725,839`), `tracking_disable`
(`mail_thread.py`), `send_updates=False` (insert no Google sem convite,
`google_sync.py:309`) e `gz_espelho_interno` (libera a trava; FH1: com a
sentinela do servidor, `gz_marcas.MARCA` — o `True` de uma RPC não libera). Mais
`allowed_company_ids=[filial da consulta]`: o envio ao Google roda depois
do commit com o usuário do profissional e ESTE contexto
(`google_sync.py:28-50`); com a filial de quem gravou, o insert podia sair
no Google e falhar ao gravar o `google_id` — duplicata na rodada seguinte.

Também aqui: o .ics e os links "Salvar na minha agenda" do paciente
(`gz_links_agenda`, `_gz_agenda_token`, `_gz_agenda_ics`; rota em
`controllers/agenda_ics.py`) e a rotina diária de reconciliação.

ORDEM DE IMPORT: logo depois de `consulta` — o `create`/`write`/`unlink`
daqui envolvem diretamente os de lá (ver `models/__init__.py`).
"""
import logging
from datetime import timedelta
from urllib.parse import quote, urlencode, urlparse

from odoo import api, fields, models, tools
from odoo.exceptions import UserError
from odoo.fields import Command, Domain
from odoo.tools import is_html_empty
from .gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

#: Contexto de toda gravação do sistema na cópia (ver a docstring).
CTX_ESPELHO = {
    "gz_espelho_interno": MARCA,
    "no_mail_to_attendees": True,
    "skip_attendee_notification": True,
    "skip_contact_description": True,
    "dont_notify": True,
    "tracking_disable": True,
    "send_updates": False,
}

#: Campos da consulta que mudam a cópia. `tipo_consulta_id` e
#: `is_encaixe` entram porque recalculam duração e tipo sem aparecer em
#: `vals` (T3: duração vinda do serviço, encaixe derivado do tipo).
CAMPOS_GATILHO = frozenset({
    "data_hora", "duracao_minutos", "tipo_consulta_id", "profissional_id",
    "consultorio_id", "tipo_visita", "is_encaixe", "estado", "company_id",
    "name",
})

#: Campos da cópia que só o sistema grava. Os demais ficam livres —
#: inclusive `google_id` e `need_sync`, que a sincronização do Google
#: grava (`google_sync.py:271,285,312`), e lembretes/notas pessoais.
CAMPOS_TRAVADOS = frozenset({
    "start", "stop", "start_date", "stop_date", "allday", "duration",
    "name", "description", "location", "partner_ids", "attendee_ids",
    "user_id", "privacy", "show_as", "active", "recurrency", "rrule",
    "videocall_location", "gz_consulta_id", "gz_company_id",
})

#: Horizonte da rotina de reconciliação (consultas agendadas).
DIAS_RECONCILIACAO = 60

#: Escopo do HMAC do .ics (`odoo/tools/misc.py:1781`).
ESCOPO_TOKEN_ICS = "gz-consulta-ics"


# ── iCalendar (RFC 5545), gerado à mão: só o que o contrato pede ────────
def _ics_data(valor):
    """Datetime UTC ingênuo → `AAAAMMDDTHHMMSSZ`."""
    return fields.Datetime.to_datetime(valor).strftime("%Y%m%dT%H%M%SZ")


def _ics_texto(valor):
    """Escapa TEXT (§3.3.11): barra, ponto e vírgula, vírgula e quebra."""
    return ((valor or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n"))


def _ics_dobrar(linha):
    """Dobra em até 75 octetos por linha (§3.1); a continuação começa com espaço."""
    partes, atual = [], ""
    for caractere in linha:
        if len((atual + caractere).encode("utf-8")) > 75:
            partes.append(atual)
            atual = " " + caractere
        else:
            atual += caractere
    partes.append(atual)
    return "\r\n".join(partes)


class ConsultaEspelho(models.Model):
    _inherit = "gz.clinica.consulta"

    # Relação, e não herança, com calendar.event. Movido de `consulta.py`
    # na onda 0; a T7 troca `cascade` por `set null` (o registry recria a
    # FK no -u, `odoo/orm/registry.py:966-968`).
    calendar_event_id = fields.Many2one(
        "calendar.event", string="Cópia no Calendário",
        ondelete="set null", copy=False, readonly=True,
        help="Cópia desta consulta na agenda pessoal do profissional "
             "(Calendário do Odoo e, se ligado, Google). Sem dado do "
             "paciente; muda sozinha com a consulta. Apagar a cópia não "
             "apaga a consulta.")

    # ── criação, alteração e exclusão ────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._gz_sincronizar_espelho()
        return records

    def write(self, vals):
        result = super().write(vals)
        if CAMPOS_GATILHO.intersection(vals):
            self._gz_sincronizar_espelho()
        return result

    def unlink(self):
        # Lidas ANTES: depois do `super()` a consulta não existe mais (e o
        # `set null` já soltou o vínculo).
        copias = self.sudo().calendar_event_id
        result = super().unlink()
        copias = copias.exists()
        if copias:
            copias.with_context(**CTX_ESPELHO).unlink()
        return result

    # ── a cópia ──────────────────────────────────────────────────────
    def _gz_rotulo_tipo(self):
        """Rótulo do tipo de agendamento ("Consulta", "Retorno"...)."""
        self.ensure_one()
        opcoes = dict(self._fields["tipo_visita"]._description_selection(self.env))
        return opcoes.get(self.tipo_visita) or ""

    def _gz_valores_espelho(self):
        """Valores neutros da cópia: nada do paciente."""
        self.ensure_one()
        return {
            "name": "%s · %s" % (self._gz_rotulo_tipo(), self.name),
            "description": False,
            "start": self.data_hora,
            "stop": self.data_hora_fim or self.data_hora,
            "allday": False,
            "privacy": "private",
            "show_as": "busy",
            "location": self.consultorio_id.name or False,
            "active": self.estado != "cancelada",
            "gz_consulta_id": self.id,
            "gz_company_id": self.company_id.id,
        }

    @staticmethod
    def _gz_difere(evento, campo, valor):
        atual = evento[campo]
        if isinstance(atual, models.BaseModel):
            return atual.id != (valor or False)
        if campo == "description":
            return not is_html_empty(atual) or bool(valor)
        return (atual or False) != (valor or False)

    def _gz_sincronizar_espelho(self):
        """Cria, corrige ou arquiva a cópia de cada consulta — só o que mudou.

        Roda como sistema (`sudo`): quem move o fluxo (enfermagem, portal)
        não precisa de permissão em `calendar.event`.
        """
        Evento = self.env["calendar.event"]
        for rec in self.sudo():
            Ev = Evento.sudo().with_context(
                **CTX_ESPELHO, allowed_company_ids=[rec.company_id.id])
            evento = Ev.browse(rec.calendar_event_id.id).exists()
            if evento and evento.gz_consulta_id and evento.gz_consulta_id != rec:
                # Dado legado: a cópia é de outra consulta. Esta ganha a sua.
                evento = Ev.browse()
            usuario = rec.profissional_id.user_id
            vals = rec._gz_valores_espelho()
            if not usuario:
                # Sem agenda pessoal, sem cópia: a que houver sai da agenda,
                # neutra. O único participante que fica é o organizador
                # INTERNO (no histórico, quem agendou): se ele sincroniza com
                # o Google, é por ser participante que o `cancelled` chega lá
                # (`google_calendar/models/calendar.py:144-156`). Organizador
                # do portal sai da cópia — no histórico, é o próprio paciente
                # (o `create` com `sudo()` mantinha o usuário do portal).
                if evento:
                    vals["active"] = False
                    mudou = {k: v for k, v in vals.items() if rec._gz_difere(evento, k, v)}
                    organizador = evento.user_id
                    if organizador and (organizador.share
                                        or organizador.partner_id == rec.paciente_id):
                        mudou["user_id"] = False
                        organizador = organizador.browse()
                    if evento.partner_ids != organizador.partner_id:
                        mudou["partner_ids"] = [Command.set(organizador.partner_id.ids)]
                    if mudou:
                        evento.write(mudou)
                continue
            parceiro = usuario.partner_id
            vals["user_id"] = usuario.id
            if not evento:
                if not vals["active"]:
                    continue
                vals.update(
                    partner_ids=[Command.set(parceiro.ids)],
                    # `attendee_ids` explícito evita o recálculo a partir de
                    # `partner_ids` (`calendar_event.py:660-669`).
                    attendee_ids=[Command.create({"partner_id": parceiro.id,
                                                  "state": "accepted"})])
                evento = Ev.create(vals)
                # Vínculo gravado pelo SISTEMA: passa pela imutabilidade da
                # consulta finalizada (registro retroativo).
                rec.with_context(gz_recompute_interno=MARCA).calendar_event_id = evento
                continue
            mudou = {k: v for k, v in vals.items() if rec._gz_difere(evento, k, v)}
            if evento.partner_ids != parceiro:
                mudou["partner_ids"] = [Command.set(parceiro.ids)]
            if mudou:
                evento.write(mudou)
            pendentes = evento.attendee_ids.filtered(
                lambda a: a.partner_id == parceiro and a.state != "accepted")
            if pendentes:
                pendentes.write({"state": "accepted"})

    # ── rotina diária de reconciliação ───────────────────────────────
    @api.model
    def _gz_espelho_dominio_pendente(self):
        """Agendadas dos próximos `DIAS_RECONCILIACAO` dias cuja cópia falta,
        está arquivada ou perdeu o vínculo — ou que têm cópia ativa sem
        profissional com usuário. Cobre evento apagado por SQL ou pelo
        Google e o histórico anterior à T7."""
        agora = fields.Datetime.now()
        return Domain.AND([
            [("estado", "=", "agendada"), ("data_hora", ">=", agora),
             ("data_hora", "<", agora + timedelta(days=DIAS_RECONCILIACAO))],
            Domain.OR([
                Domain.AND([
                    [("profissional_id.user_id", "!=", False)],
                    Domain.OR([[("calendar_event_id", "=", False)],
                               [("calendar_event_id.active", "=", False)],
                               [("calendar_event_id.gz_consulta_id", "=", False)]]),
                ]),
                [("profissional_id.user_id", "=", False),
                 ("calendar_event_id.active", "=", True)],
            ]),
        ])

    @api.model
    def _cron_gz_espelho_reconciliar(self, limite=500):
        """Ressincroniza as cópias pendentes, filial por filial.

        Teto `limite` por rodada (o que sobra continua casando com o
        domínio e entra na próxima) e savepoint por consulta: uma cópia
        com problema não impede as outras. Devolve quantas acertou.
        """
        if limite <= 0:
            return 0
        Consulta = self.sudo()
        dominio = self._gz_espelho_dominio_pendente()
        feitas = 0
        for (empresa,) in Consulta._read_group(dominio, ["company_id"]):
            if feitas >= limite:
                break
            consultas = Consulta.search(
                Domain.AND([dominio, [("company_id", "=", empresa.id)]]),
                order="data_hora, id", limit=limite - feitas)
            for consulta in consultas:
                try:
                    with self.env.cr.savepoint():
                        consulta._gz_sincronizar_espelho()
                    feitas += 1
                except Exception:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception(
                        "Cópia no Calendário da consulta %s não reconciliada", consulta.id)
        return feitas

    # ── agenda do paciente: .ics e link do Google ────────────────────
    def _gz_agenda_token(self):
        """Token HMAC da consulta para a rota pública do .ics (conferido
        com `tools.consteq` no controller)."""
        self.ensure_one()
        return tools.hmac(self.env(su=True), ESCOPO_TOKEN_ICS, self.id)

    def _gz_agenda_dados(self):
        """O evento que o paciente salva: só horário, unidade e endereço.

        Fonte única do .ics e do link do Google. Nada clínico: nem nome do
        paciente, nem profissional, nem serviço — o arquivo pode ser
        encaminhado.
        """
        self.ensure_one()
        empresa = self.company_id.sudo()
        unidade = empresa.gz_agenda_nome_publico or empresa.name or ""
        if unidade.lower().startswith("convsul"):
            titulo = self.env._("Consulta – %(unidade)s", unidade=unidade)
        else:
            titulo = self.env._("Consulta – Convsul %(unidade)s", unidade=unidade)
        if self.tipo_visita == "teleatendimento":
            local = self.env._("On-line")
        else:
            linhas = empresa.partner_id._display_address(without_company=True).splitlines()
            local = ", ".join(p.strip() for p in linhas if p.strip()) or unidade
        base = self.get_base_url()
        descricao = []
        if empresa.phone:
            descricao.append(self.env._("Telefone da unidade: %(telefone)s",
                                        telefone=empresa.phone))
        descricao.append(self.env._("Detalhes e remarcação: %(link)s",
                                    link="%s/my/consulta/%s" % (base, self.id)))
        uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid") or ""
        host = urlparse(base).hostname or "odoo"
        return {
            "uid": "consulta-%s-%s@%s" % (self.id, uuid, host),
            "inicio": self.data_hora,
            "fim": self.data_hora_fim or self.data_hora,
            "sequencia": self.gz_remarcacoes or 0,
            "status": "CANCELLED" if self.estado == "cancelada" else "CONFIRMED",
            "titulo": titulo,
            "local": local,
            "descricao": "\n".join(descricao),
        }

    def _gz_agenda_ics(self):
        """Texto iCalendar da consulta. UID estável por consulta e banco;
        SEQUENCE = remarcações; STATUS:CANCELLED na cancelada — o app de
        agenda do paciente atualiza o mesmo evento em vez de duplicar."""
        self.ensure_one()
        dados = self._gz_agenda_dados()
        linhas = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//GZ Consultoria//gz_clinica//PT-BR",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            "UID:%s" % dados["uid"],
            "DTSTAMP:%s" % _ics_data(fields.Datetime.now()),
            "DTSTART:%s" % _ics_data(dados["inicio"]),
            "DTEND:%s" % _ics_data(dados["fim"]),
            "SEQUENCE:%d" % dados["sequencia"],
            "STATUS:%s" % dados["status"],
            "SUMMARY:%s" % _ics_texto(dados["titulo"]),
            "LOCATION:%s" % _ics_texto(dados["local"]),
            "DESCRIPTION:%s" % _ics_texto(dados["descricao"]),
            "TRANSP:OPAQUE",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
        return "\r\n".join(_ics_dobrar(linha) for linha in linhas) + "\r\n"

    @api.private
    def gz_links_agenda(self):
        """`{"google": url, "ics": url}` para o paciente salvar a consulta.

        Vazio quando a filial desligou `gz_agenda_links_paciente`. Usado
        pelo portal (A1) e pela régua `{link_agenda}` (R2).
        """
        self.ensure_one()
        if not self.company_id.sudo().gz_agenda_links_paciente or not self.data_hora:
            return {}
        dados = self._gz_agenda_dados()
        base = self.get_base_url()
        google = "https://calendar.google.com/calendar/render?" + urlencode({
            "action": "TEMPLATE",
            "text": dados["titulo"],
            "dates": "%s/%s" % (_ics_data(dados["inicio"]), _ics_data(dados["fim"])),
            "details": dados["descricao"],
            "location": dados["local"],
        }, quote_via=quote)
        ics = "%s/gz/agenda/%s/%s/consulta.ics" % (base, self.id, self._gz_agenda_token())
        return {"google": google, "ics": ics}


class CalendarEventEspelho(models.Model):
    _inherit = "calendar.event"

    gz_consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta de origem",
        index="btree_not_null", ondelete="set null", copy=False,
        help="Consulta da clínica de que este evento é a cópia. Evento com "
             "consulta se muda pela consulta, não pelo calendário.")
    gz_company_id = fields.Many2one(
        "res.company", string="Filial da consulta",
        help="Filial da consulta de origem. Usada pela regra de acesso que "
             "esconde a cópia de quem não está com a filial ativa.")

    _gz_consulta_unica = models.UniqueIndex(
        "(gz_consulta_id) WHERE gz_consulta_id IS NOT NULL")

    def write(self, vals):
        if CAMPOS_TRAVADOS.intersection(vals):
            self._gz_travar_espelho("write")
        return super().write(vals)

    def unlink(self):
        self._gz_travar_espelho("unlink")
        return super().unlink()

    def _gz_travar_espelho(self, operacao):
        """Recusa mexer na cópia fora do sistema (contexto `gz_espelho_interno`).

        Lê com `sudo`: em evento privado, quem não participa lê `False` nos
        campos não públicos (`calendar_event.py:742-766`), e a trava não
        pode depender de quem pergunta.
        """
        if gz_marca(self.env, "gz_espelho_interno"):
            return
        copias = self.sudo().filtered("gz_consulta_id")
        if not copias:
            return
        if operacao == "unlink":
            raise UserError(self.env._(
                "Remarque ou cancele pela consulta.\n\n"
                "\"%(evento)s\" é a cópia da consulta na agenda do "
                "profissional: ela sai sozinha quando a consulta é cancelada.",
                evento=copias[0].name))
        raise UserError(self.env._(
            "Remarque ou cancele pela consulta.\n\n"
            "\"%(evento)s\" é a cópia da consulta na agenda do profissional "
            "e acompanha a consulta sozinha. Alterá-la pelo Calendário "
            "deixaria a agenda da clínica diferente da do profissional.",
            evento=copias[0].name))


class ResCompanyAgendaExterna(models.Model):
    _inherit = "res.company"

    gz_agenda_nome_publico = fields.Char(
        string="Nome da unidade na agenda do paciente",
        help="Como a unidade aparece no evento que o paciente salva na "
             "agenda dele (.ics ou Google). Vazio: o nome da empresa.")
    gz_agenda_links_paciente = fields.Boolean(
        string="Links de agenda para o paciente", default=True,
        help="Mostra ao paciente os botões \"Salvar na minha agenda\" "
             "(Google e arquivo .ics) no portal e nas mensagens. O evento "
             "leva só horário, unidade e endereço — nada clínico.")


class ResConfigSettingsAgendaExterna(models.TransientModel):
    _inherit = "res.config.settings"

    gz_agenda_nome_publico = fields.Char(
        related="company_id.gz_agenda_nome_publico", readonly=False)
    gz_agenda_links_paciente = fields.Boolean(
        related="company_id.gz_agenda_links_paciente", readonly=False)
