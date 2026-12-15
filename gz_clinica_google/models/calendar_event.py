# -*- coding: utf-8 -*-
"""Cópia da consulta no Google como "Ocupado" — ponte gz_clinica + google_calendar (T7).

Fonte da verdade: a clínica. Fundamentação (parecer odoo §2, conferido no
fonte 19.0):

* Odoo → Google: `_google_values()` (`google_calendar/models/calendar.py:
  320-396`) manda título, descrição, local e participantes com e-mail, e
  cria Meet quando não há local (`:369-370`). Para a cópia, o payload é
  neutro: "Ocupado", sem participantes, sem descrição, sem local, privado,
  opaco, sem `conferenceData`, `status` conforme `active` (e "confirmed" ao
  reativar). `_need_video_call` (`google_sync.py:295`, usado no insert
  `:311`) é False.
* Google → Odoo: alteração mais recente do lado do Google seria aplicada
  por `_write_from_google` (`google_sync.py:200-209,341`) — aqui é desfeita
  e a versão da clínica volta ao Google (`need_sync` → `_google_patch`).
  Sem pingue-pongue: o eco neutro do próprio envio não diverge e não
  regrava. Cancelado no Google chama `_cancel()` (`google_sync.py:154-156`,
  `calendar.py:398-407`), que apagaria a cópia: aqui a cópia fica e é
  reinserida (ativa) ou só perde o `google_id` (arquivada).
* Evento pessoal novo vindo do Google sem `visibility` entra privado
  (`_odoo_values`, `calendar.py:159,178`), sem mexer no
  `calendar.default_privacy` dos usuários.
* `unlink` chama a mesma trava do `gz_clinica`: a ordem de herança entre os
  dois módulos não é garantida, e o `unlink` do Google arquiva sem chamar
  `super` quando o evento já foi sincronizado (`google_sync.py:110-125`).
* Envio com a filial da cópia: `_google_insert/_google_patch/_google_delete`
  rodam depois do commit com o contexto de quem disparou
  (`google_sync.py:28-50`). Ao abrir o Calendário, esse contexto é o do
  navegador (`controllers/main.py:46`): o profissional das filiais A e B
  com só a A selecionada inseria a cópia da B no Google e não conseguia
  gravar o `google_id` (a regra global da filial a esconde) — duplicata a
  cada rodada. Para a cópia, o envio leva `allowed_company_ids=[filial da
  cópia]`, como o espelho já faz (parecer odoo §0.2).

Toda desfeita vinda do Google deixa nota no chatter da consulta.
"""
import logging

from markupsafe import Markup

from odoo import api, models
from odoo.addons.google_account.models.google_service import TIMEOUT
from odoo.addons.gz_clinica.models.gz_marcas import MARCA

_logger = logging.getLogger(__name__)


class CalendarEventGoogleEspelho(models.Model):
    _inherit = "calendar.event"

    def _gz_titulo_google(self):
        return self.env._("Ocupado")

    # ── Odoo → Google ────────────────────────────────────────────────
    def _gz_com_filial(self):
        """A cópia com a filial dela em `allowed_company_ids` (ver a docstring).

        Devolve vazio quando o usuário que envia não tem a filial: o envio
        sairia no Google e o `google_id` não voltaria (a regra da filial
        esconde a cópia dele) — duplicata a cada rodada. A cópia fica
        pendente até a filial ser dada ao usuário (aviso na ficha do
        profissional, `gz_google_empresa_ok`).
        """
        if len(self) != 1:
            return self
        copia = self.sudo()
        if not (copia.gz_consulta_id and copia.gz_company_id):
            return self
        if copia.gz_company_id not in self.env.user.company_ids:
            _logger.warning(
                "Cópia da consulta %s não enviada ao Google: o usuário %s não "
                "tem a filial %s.", copia.gz_consulta_id.id, self.env.user.login,
                copia.gz_company_id.name)
            return self.browse()
        return self.with_context(allowed_company_ids=copia.gz_company_id.ids)

    def _google_insert(self, google_service, values, timeout=TIMEOUT):
        evento = self._gz_com_filial()
        if evento:
            return super(CalendarEventGoogleEspelho, evento)._google_insert(
                google_service, values, timeout=timeout)
        return None

    def _google_patch(self, google_service, google_id, values, timeout=TIMEOUT):
        evento = self._gz_com_filial()
        if evento:
            return super(CalendarEventGoogleEspelho, evento)._google_patch(
                google_service, google_id, values, timeout=timeout)
        return None

    def _google_delete(self, google_service, google_id, timeout=TIMEOUT):
        evento = self._gz_com_filial()
        if evento:
            return super(CalendarEventGoogleEspelho, evento)._google_delete(
                google_service, google_id, timeout=timeout)
        return None

    def _google_values(self):
        values = super()._google_values()
        if not self.sudo().gz_consulta_id:
            return values
        neutro = {
            "summary": self._gz_titulo_google(),
            "attendees": [],
        }
        if self.user_id:
            # Sem organizador o núcleo restringe as chaves (`calendar.py:
            # 382-395`); com ele, o payload inteiro é neutralizado.
            neutro.update({
                "description": "",
                "location": "",
                "visibility": "private",
                "transparency": "opaque",
                "guestsCanModify": False,
                "reminders": {"overrides": [], "useDefault": False},
                "status": "confirmed" if self.active else "cancelled",
            })
        values.update(neutro)
        if values.get("id"):
            # No patch, `conferenceData` nulo remove um Meet criado antes
            # do upgrade (a cópia antiga sem sala ganhava Meet).
            values["conferenceData"] = None
        else:
            values.pop("conferenceData", None)
        return values

    def _need_video_call(self):
        if self.sudo().gz_consulta_id:
            return False
        return super()._need_video_call()

    # ── Google → Odoo ────────────────────────────────────────────────
    def _gz_google_divergente(self, gevent, vals):
        """O evento do Google difere da versão da clínica?"""
        return bool(
            {"start", "stop"} & vals.keys()
            or vals.get("active") is False
            or (gevent.summary or "") != self._gz_titulo_google()
            or gevent.description
            or gevent.location
            or (gevent.visibility or "") != "private"
            or gevent.attendees
            or gevent.conferenceData
        )

    def _gz_google_anotar(self, texto):
        """Nota (sem notificar ninguém) no chatter da consulta de origem."""
        for evento in self.sudo():
            if evento.gz_consulta_id:
                evento.gz_consulta_id._message_log(body=Markup("<p>%s</p>") % texto)

    def _write_from_google(self, gevent, vals):
        if not self.sudo().gz_consulta_id:
            return super()._write_from_google(gevent, vals)
        if self._gz_google_divergente(gevent, vals):
            # Devolve a versão da clínica: `need_sync` com `google_id` →
            # `_google_patch` com o payload neutro (`google_sync.py:72-75`).
            self.with_context(dont_notify=True, gz_espelho_interno=MARCA).write(
                {"need_sync": True})
            self._gz_google_anotar(self.env._(
                "A cópia desta consulta foi alterada no Google Agenda do "
                "profissional. A alteração foi desfeita e a versão da clínica "
                "reenviada: remarque ou cancele pela consulta."))
        return None

    def _cancel(self):
        clinica = self.sudo().filtered("gz_consulta_id")
        if clinica:
            ctx = {"dont_notify": True, "gz_espelho_interno": MARCA}
            ativas = clinica.filtered("active")
            if ativas:
                # Sem `google_id` e ativa: a próxima ida Odoo → Google
                # reinsere (`google_sync.py:318-332`).
                ativas.with_context(**ctx).write({"google_id": False, "need_sync": True})
                ativas._gz_google_anotar(self.env._(
                    "A cópia desta consulta foi apagada no Google Agenda do "
                    "profissional. Ela continua na agenda da clínica e será "
                    "enviada de novo ao Google: para desmarcar, cancele a "
                    "consulta."))
            arquivadas = clinica - ativas
            if arquivadas:
                arquivadas.with_context(**ctx).write({"google_id": False, "need_sync": False})
        resto = self - clinica
        if resto:
            return super(CalendarEventGoogleEspelho, resto)._cancel()
        return None

    @api.model
    def _odoo_values(self, google_event, default_reminders=()):
        values = super()._odoo_values(google_event, default_reminders)
        if "privacy" in values and not values["privacy"] \
                and not google_event.exists(self.env):
            # Evento pessoal NOVO, sem visibilidade definida no Google.
            values["privacy"] = "private"
        return values

    def unlink(self):
        self._gz_travar_espelho("unlink")
        return super().unlink()
