# -*- coding: utf-8 -*-
"""Google mostrando só "Ocupado" (tarefa T7, ponte `gz_clinica_google`).

O Odoo manda ao Google o título, a descrição, o local e os participantes
com e-mail (`google_calendar/models/calendar.py:320-396`), e cria um Meet
quando não há local (`:369-370`). Para a cópia da consulta, o payload
passa a ser neutro. O que vem do Google para a cópia é desfeito: a
clínica é a fonte da verdade.

Sem rede: o serviço (`GoogleCalendarService.insert/patch/delete`) é
simulado, e os envios pós-commit (`_google_insert/_google_patch/
_google_delete`, `google_sync.py:262-316`) rodam na hora, pela função
original sem o decorador `after_commit`.

Vermelho 9 (decisao_admin §4.2, T7): `test_payload_*`, `test_cancel_*`
e `test_alteracao_vinda_do_google_*`.

Rodar: --test-tags gz_up_t7
"""
import json
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytz

from odoo.addons.google_calendar.models.google_sync import GoogleCalendarSync
from odoo.addons.google_calendar.models.res_users import ResUsers
from odoo.addons.google_calendar.utils.google_calendar import GoogleCalendarService
from odoo.addons.google_calendar.utils.google_event import GoogleEvent
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t7")
class TestGoogleEspelho(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("google_calendar_sync_paused", False)
        cls.empresa = cls.env.company
        cls.empresa_b = cls.env["res.company"].create({"name": "Filial B Google (T7)"})
        for empresa in cls.empresa | cls.empresa_b:
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.gz_validar_agenda_profissional = False
        cls.u_medico = cls.env["res.users"].create({
            "name": "Dra. Google (T7)", "login": "gz_t7_google",
            "email": "gz_t7_google@exemplo.test",
            "company_id": cls.empresa.id,
            "company_ids": [(6, 0, (cls.empresa | cls.empresa_b).ids)],
            "group_ids": [(6, 0, cls.env.ref("base.group_user").ids)]})
        ajustes = cls.env["res.users.settings"].sudo()._find_or_create_for_user(cls.u_medico)
        ajustes.write({"google_calendar_rtoken": "rtoken-falso",
                       "google_calendar_token": "token-falso"})
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dra. Google Profissional", "is_profissional_saude": True,
            "company_id": cls.empresa.id, "user_id": cls.u_medico.id})
        cls.medico_b = cls.env["hr.employee"].create({
            "name": "Dra. Google na Filial B", "is_profissional_saude": True,
            "company_id": cls.empresa_b.id, "user_id": cls.u_medico.id})
        cls.sem_usuario = cls.env["hr.employee"].create({
            "name": "Dr. Sem Google", "is_profissional_saude": True,
            "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Ana Confidencial Teste", "is_paciente": True,
            "email": "ana.confidencial@exemplo.test"})

    # ── simulação do Google ──────────────────────────────────────────
    @contextmanager
    def _google(self):
        self.inseridos, self.alterados, self.apagados = [], [], []
        teste = self

        def inserir(servico, values, token=None, timeout=None, need_video_call=True):
            if not values.get("id"):
                values["id"] = uuid4().hex   # como o serviço real (google_calendar.py:78-79)
            teste.inseridos.append((json.loads(json.dumps(values)), need_video_call))
            return {}

        def alterar(servico, event_id, values, token=None, timeout=None):
            teste.alterados.append((event_id, json.loads(json.dumps(values))))

        def apagar(servico, event_id, token=None, timeout=None):
            teste.apagados.append(event_id)

        with patch.object(ResUsers, "_get_google_calendar_token", lambda user: "token-falso"), \
                patch.object(GoogleCalendarService, "insert", autospec=True, side_effect=inserir), \
                patch.object(GoogleCalendarService, "patch", autospec=True, side_effect=alterar), \
                patch.object(GoogleCalendarService, "delete", autospec=True, side_effect=apagar), \
                patch.object(GoogleCalendarSync, "_google_insert",
                             GoogleCalendarSync._google_insert.__wrapped__), \
                patch.object(GoogleCalendarSync, "_google_patch",
                             GoogleCalendarSync._google_patch.__wrapped__), \
                patch.object(GoogleCalendarSync, "_google_delete",
                             GoogleCalendarSync._google_delete.__wrapped__):
            yield

    def _quando(self, dias, hora=10):
        fuso = pytz.timezone(self.empresa.partner_id.tz)
        dia = datetime.now(fuso).date() + timedelta(days=dias)
        return fuso.localize(datetime.combine(dia, time(hora, 0))).astimezone(
            pytz.UTC).replace(tzinfo=None)

    def _consulta(self, dias=3, profissional=None, empresa=None):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": (profissional or self.medico).id,
            "data_hora": self._quando(dias), "duracao_minutos": 30,
            "company_id": (empresa or self.empresa).id})

    def _sincronizar(self, eventos_google):
        """Google → Odoo como o `res.users._sync_google_calendar` faz
        (`res_users.py:63-75`), na sessão do profissional."""
        Ev = self.env["calendar.event"].with_user(self.u_medico).sudo()
        eventos_google.clear_type_ambiguity(Ev.env)
        return Ev._sync_google2odoo(eventos_google)

    def _evento_google(self, evento, **mudancas):
        """O evento como o Google o devolveria, com `mudancas` por cima."""
        fuso = pytz.timezone(self.empresa.partner_id.tz)
        valores = {
            "id": evento.google_id,
            "status": "confirmed",
            "updated": (datetime.utcnow() + timedelta(days=1)).isoformat() + "Z",
            "summary": "Ocupado",
            "visibility": "private",
            "transparency": "opaque",
            "start": {"dateTime": pytz.utc.localize(evento.start).astimezone(fuso).isoformat(),
                      "timeZone": "America/Sao_Paulo"},
            "end": {"dateTime": pytz.utc.localize(evento.stop).astimezone(fuso).isoformat(),
                    "timeZone": "America/Sao_Paulo"},
            "organizer": {"email": self.u_medico.email, "self": True},
            "reminders": {"useDefault": False},
            "extendedProperties": {"shared": {
                "%s_odoo_id" % self.env.cr.dbname: evento.id}},
        }
        valores.update(mudancas)
        return GoogleEvent([valores])

    # ── vermelho 9a ──────────────────────────────────────────────────
    def test_payload_e_ocupado_sem_participantes_sem_meet(self):
        with self._google():
            consulta = self._consulta(dias=3)
        self.assertEqual(len(self.inseridos), 1, "A cópia vai ao Google na criação.")
        valores, com_meet = self.inseridos[0]
        self.assertEqual(valores["summary"], "Ocupado")
        self.assertEqual(valores["attendees"], [])
        self.assertNotIn("conferenceData", valores)
        self.assertFalse(com_meet, "Sem Meet: conferenceDataVersion=0.")
        self.assertEqual(valores["description"], "")
        self.assertEqual(valores["location"], "")
        self.assertEqual(valores["visibility"], "private")
        self.assertEqual(valores["transparency"], "opaque")
        self.assertEqual(valores.get("status"), "confirmed")
        tudo = json.dumps(valores, ensure_ascii=False)
        for proibido in ("Ana", "Confidencial", "ana.confidencial", consulta.name):
            self.assertNotIn(proibido, tudo, "Dado do paciente/consulta no payload do Google")
        evento = consulta.calendar_event_id
        self.assertTrue(evento.google_id, "O id do Google volta para o evento.")

    def test_payload_da_alteracao_tambem_e_neutro(self):
        with self._google():
            consulta = self._consulta(dias=4)
            evento = consulta.calendar_event_id
            consulta.gz_remarcar(self._quando(5, 14))
        self.assertTrue(self.alterados, "Remarcar atualiza o Google.")
        event_id, valores = self.alterados[-1]
        self.assertEqual(event_id, evento.google_id)
        self.assertEqual(valores["summary"], "Ocupado")
        self.assertEqual(valores["attendees"], [])
        self.assertIsNone(valores.get("conferenceData"),
                          "No patch, conferenceData nulo remove Meet antigo.")
        self.assertEqual(valores["start"]["dateTime"],
                         pytz.utc.localize(self._quando(5, 14)).isoformat())

    def test_payload_de_cancelada_vai_como_cancelled(self):
        with self._google():
            consulta = self._consulta(dias=6)
            consulta.action_confirmar_cancelamento()
        self.assertEqual(self.alterados[-1][1]["status"], "cancelled")

    def test_evento_comum_nao_e_tocado(self):
        with self._google():
            self.env["calendar.event"].with_user(self.u_medico).create({
                "name": "Almoço com a família", "start": self._quando(3, 12),
                "stop": self._quando(3, 13), "location": "Restaurante",
                "user_id": self.u_medico.id})
        valores, _meet = self.inseridos[0]
        self.assertEqual(valores["summary"], "Almoço com a família")
        self.assertEqual(valores["location"], "Restaurante")

    def test_envio_leva_a_filial_da_copia(self):
        """Calendário aberto com só a filial A: a cópia da B vai ao Google
        e o `google_id` volta — sem isso, duplicata a cada rodada."""
        consulta = self._consulta(dias=5, profissional=self.medico_b,
                                  empresa=self.empresa_b)   # fora do _google: fica pendente
        evento = consulta.calendar_event_id
        self.assertFalse(evento.google_id)
        sessao = self.env["calendar.event"].with_user(self.u_medico).with_context(
            allowed_company_ids=self.empresa.ids).sudo()   # como o sync_data do navegador
        with self._google():
            sessao.browse(evento.id)._sync_odoo2google(
                GoogleCalendarService(self.env["google.service"]))
        self.assertEqual(len(self.inseridos), 1)
        self.assertEqual(self.inseridos[0][0]["summary"], "Ocupado")
        self.assertTrue(evento.google_id, "O google_id não voltou: a próxima rodada duplicaria.")

    def test_usuario_sem_a_filial_nao_envia(self):
        """Configuração errada (usuário sem a filial do profissional): o
        insert sairia e o `google_id` não voltaria. Fica pendente, sem
        duplicar, e a ficha do profissional avisa."""
        u_so_a = self.env["res.users"].create({
            "name": "Dr. Só Filial A (T7)", "login": "gz_t7_so_a",
            "email": "gz_t7_so_a@exemplo.test",
            "company_id": self.empresa.id, "company_ids": [(6, 0, self.empresa.ids)],
            "group_ids": [(6, 0, self.env.ref("base.group_user").ids)]})
        self.env["res.users.settings"].sudo()._find_or_create_for_user(u_so_a).write(
            {"google_calendar_rtoken": "rtoken-falso", "google_calendar_token": "token-falso"})
        mal_configurado = self.env["hr.employee"].sudo().create({
            "name": "Dr. Mal Configurado", "is_profissional_saude": True,
            "company_id": self.empresa_b.id, "user_id": u_so_a.id})
        self.assertFalse(mal_configurado.gz_google_empresa_ok)
        with self._google():
            consulta = self._consulta(dias=6, profissional=mal_configurado,
                                      empresa=self.empresa_b)
        evento = consulta.calendar_event_id.sudo()
        self.assertTrue(evento, "A cópia existe no Odoo.")
        self.assertFalse(self.inseridos, "Sem a filial no usuário, nada vai ao Google.")
        self.assertFalse(evento.google_id)
        self.assertTrue(evento.need_sync, "Fica pendente para quando a filial for dada.")

    # ── vermelho 9b ──────────────────────────────────────────────────
    def test_cancel_de_evento_ativo_marca_reinsercao(self):
        """Apagado no Google: não apaga no Odoo (nem a consulta); reinsere."""
        with self._google():
            consulta = self._consulta(dias=7)
            evento = consulta.calendar_event_id
            gid = evento.google_id
            self._sincronizar(GoogleEvent([{"id": gid, "status": "cancelled"}]))
        self.env.invalidate_all()
        self.assertTrue(consulta.exists(), "Cancelar no Google apagou a consulta.")
        self.assertTrue(evento.exists(), "Cancelar no Google apagou a cópia.")
        self.assertTrue(evento.active)
        self.assertFalse(evento.google_id, "Sem google_id: a próxima rodada reinsere.")
        self.assertTrue(evento.need_sync)
        self.assertEqual(consulta.calendar_event_id, evento)
        self.assertIn(evento, self.env["calendar.event"].with_user(
            self.u_medico)._get_records_to_sync(),
            "A cópia tem de entrar na próxima ida Odoo → Google.")
        self.assertTrue(consulta.message_ids.filtered(lambda m: "Google" in (m.body or "")),
                        "A consulta registra que a clínica desfez algo vindo do Google.")

    def test_cancel_de_evento_arquivado_nao_reinsere(self):
        with self._google():
            consulta = self._consulta(dias=8)
            evento = consulta.calendar_event_id
            consulta.action_confirmar_cancelamento()
            evento._cancel()
        self.assertTrue(evento.exists())
        self.assertFalse(evento.active)
        self.assertFalse(evento.google_id)
        self.assertFalse(evento.need_sync)

    # ── vermelho 9c ──────────────────────────────────────────────────
    def test_alteracao_vinda_do_google_e_desfeita(self):
        with self._google():
            consulta = self._consulta(dias=9)
            evento = consulta.calendar_event_id
            inicio, fim = evento.start, evento.stop
            fuso = pytz.timezone(self.empresa.partner_id.tz)
            mais_tarde = {
                "start": {"dateTime": pytz.utc.localize(inicio + timedelta(hours=2)).astimezone(fuso).isoformat()},
                "end": {"dateTime": pytz.utc.localize(fim + timedelta(hours=2)).astimezone(fuso).isoformat()},
            }
            self.alterados.clear()
            self._sincronizar(
                self._evento_google(evento, summary="Consulta da Ana", **mais_tarde))
        self.env.invalidate_all()
        self.assertEqual(evento.start, inicio, "O horário do Google mudou a cópia.")
        self.assertEqual(evento.stop, fim)
        self.assertEqual(evento.name, "Consulta · %s" % consulta.name)
        self.assertEqual(consulta.data_hora, inicio, "O Google não remarca consulta.")
        self.assertTrue(self.alterados, "A versão da clínica volta ao Google.")
        _gid, valores = self.alterados[-1]
        self.assertEqual(valores["summary"], "Ocupado")
        self.assertEqual(valores["start"]["dateTime"], pytz.utc.localize(inicio).isoformat())

    def test_eco_do_proprio_envio_nao_regrava(self):
        """Sem pingue-pongue: o evento neutro que volta do Google não muda nada."""
        with self._google():
            consulta = self._consulta(dias=10)
            evento = consulta.calendar_event_id
            self.alterados.clear()
            self._sincronizar(self._evento_google(evento))
        self.assertFalse(self.alterados)
        self.assertFalse(consulta.message_ids.filtered(lambda m: "Google" in (m.body or "")))

    # ── evento pessoal e trava ───────────────────────────────────────
    def test_evento_pessoal_importado_vira_privado(self):
        fuso = pytz.timezone(self.empresa.partner_id.tz)
        with self._google():
            self._sincronizar(GoogleEvent([{
                    "id": "pessoalgzt7", "status": "confirmed",
                    "updated": datetime.utcnow().isoformat() + "Z",
                    "summary": "Reunião da escola do filho",
                    "start": {"dateTime": pytz.utc.localize(self._quando(3, 18)).astimezone(fuso).isoformat()},
                    "end": {"dateTime": pytz.utc.localize(self._quando(3, 19)).astimezone(fuso).isoformat()},
                    "organizer": {"email": self.u_medico.email, "self": True},
                    "reminders": {"useDefault": False},
                }]))
        pessoal = self.env["calendar.event"].sudo().search([("google_id", "=", "pessoalgzt7")])
        self.assertTrue(pessoal)
        self.assertEqual(pessoal.privacy, "private",
                         "Evento pessoal vindo do Google entra privado.")
        self.assertFalse(pessoal.gz_consulta_id)

    def test_apagar_copia_sincronizada_e_recusado(self):
        with self._google():
            consulta = self._consulta(dias=11)
            evento = consulta.calendar_event_id.with_user(self.u_medico)
            self.assertTrue(evento.google_id)
            with self.assertRaisesRegex(UserError, "Remarque ou cancele pela consulta"):
                evento.unlink()
        self.assertTrue(evento.exists() and evento.active)

    def test_ficha_mostra_google_conectado(self):
        self.assertTrue(self.medico.gz_google_conectado)
        self.assertFalse(self.sem_usuario.gz_google_conectado)
        self.assertTrue(self.medico.gz_google_empresa_ok)
