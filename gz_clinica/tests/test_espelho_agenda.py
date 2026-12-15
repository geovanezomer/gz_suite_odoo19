# -*- coding: utf-8 -*-
"""Espelho neutro da consulta no Calendário do Odoo (tarefa T7).

A cópia da consulta em `calendar.event` existe para a agenda PESSOAL do
profissional (e para o Google dele, pela ponte `gz_clinica_google`). Até a
onda 0 ela levava o paciente como participante — com convite e aviso de
troca de data por e-mail — e o nome dele no título e na descrição; apagar
o evento apagava a consulta (`ondelete="cascade"`); arrastar o evento
deixava a consulta divergente; e a filial não existia no evento.

Vermelhos (decisao_admin §4.2, T7): 1 a 7 nesta classe.

Rodar: --test-tags gz_up_t7
"""
from datetime import datetime, time, timedelta
from unittest.mock import patch

import pytz

from odoo import fields
from odoo.addons.calendar.models.calendar_event import CalendarEvent as CalendarEventBase
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from .comum import marca_do_servidor


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t7")
class TestEspelhoAgenda(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Evento = cls.env["calendar.event"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create({"name": "Filial B (T7)"})
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.gz_validar_agenda_profissional = False
        grupo_interno = cls.env.ref("base.group_user")

        def usuario(login, empresas):
            return cls.env["res.users"].create({
                "name": "Usuário %s" % login, "login": login,
                "email": "%s@exemplo.test" % login,
                "company_id": empresas[0].id,
                "company_ids": [(6, 0, empresas.ids)],
                "group_ids": [(6, 0, grupo_interno.ids)],
            })

        cls.u_medico = usuario("gz_t7_medico", cls.empresa_a | cls.empresa_b)
        cls.u_medico2 = usuario("gz_t7_medico2", cls.empresa_a)
        cls.u_medico_b = usuario("gz_t7_medico_b", cls.empresa_b)
        cls.u_observador = usuario("gz_t7_obs", cls.empresa_a | cls.empresa_b)

        Emp = cls.env["hr.employee"]
        cls.medico = Emp.create({
            "name": "Dra. Espelho (T7)", "is_profissional_saude": True,
            "company_id": cls.empresa_a.id, "user_id": cls.u_medico.id})
        cls.medico2 = Emp.create({
            "name": "Dr. Substituto (T7)", "is_profissional_saude": True,
            "company_id": cls.empresa_a.id, "user_id": cls.u_medico2.id})
        cls.medico_b = Emp.create({
            "name": "Dr. Filial B (T7)", "is_profissional_saude": True,
            "company_id": cls.empresa_b.id, "user_id": cls.u_medico_b.id})
        cls.sem_usuario = Emp.create({
            "name": "Dra. Sem Usuário (T7)", "is_profissional_saude": True,
            "company_id": cls.empresa_a.id})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Maria Sigilosa Teste", "is_paciente": True,
            "email": "maria.sigilosa@exemplo.test", "phone": "+55 48 99999-0001"})

    # ── auxiliares ───────────────────────────────────────────────────
    def _quando(self, dias, hora=10, empresa=None):
        """`dias` à frente, às `hora` LOCAIS da filial, em UTC ingênuo."""
        empresa = empresa or self.empresa_a
        fuso = pytz.timezone(empresa.partner_id.tz)
        dia = datetime.now(fuso).date() + timedelta(days=dias)
        local = fuso.localize(datetime.combine(dia, time(hora, 0)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _consulta(self, dias=3, hora=10, profissional=None, empresa=None, **extra):
        empresa = empresa or self.empresa_a
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": (profissional or self.medico).id,
            "data_hora": self._quando(dias, hora, empresa),
            "duracao_minutos": 30,
            "company_id": empresa.id,
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    def _emails_do_calendario_ao_paciente(self):
        return self.env["mail.mail"].sudo().search_count([
            ("recipient_ids", "in", self.paciente.ids),
            ("model", "=", "calendar.event"),
        ])

    # ── vermelho 1 ───────────────────────────────────────────────────
    def test_agendar_e_remarcar_nao_mandam_email_ao_paciente(self):
        """Agendar e remarcar não criam `mail.mail` do calendário ao paciente.

        Antes: o paciente era participante do evento; o `create` mandava o
        convite (`_send_invitation_emails`) e a troca de data mandava
        "data alterada" (`calendar_template_meeting_changedate`), com o
        .ics anexado — e-mail com dado de saúde que a clínica não decidiu
        mandar.
        """
        antes = self._emails_do_calendario_ao_paciente()
        consulta = self._consulta(dias=4)
        self.env.flush_all()
        self.assertEqual(
            self._emails_do_calendario_ao_paciente(), antes,
            "Agendar mandou e-mail do calendário ao paciente.")
        consulta.gz_remarcar(self._quando(5, 11))
        self.env.flush_all()
        self.assertEqual(
            self._emails_do_calendario_ao_paciente(), antes,
            "Remarcar mandou e-mail do calendário ao paciente.")
        self.assertFalse(
            self.env["calendar.attendee"].sudo().search_count(
                [("partner_id", "=", self.paciente.id)]),
            "O paciente não pode ser participante de evento nenhum.")

    # ── vermelho 2 ───────────────────────────────────────────────────
    def test_evento_e_neutro_sem_paciente(self):
        """Paciente fora de `partner_ids`/`attendee_ids`; nome dele fora de
        `name` e da descrição. O evento é privado, "ocupado", do profissional."""
        consulta = self._consulta(dias=3)
        evento = consulta.calendar_event_id.sudo()
        self.assertTrue(evento, "A consulta de profissional com usuário tem cópia.")
        self.assertNotIn(self.paciente, evento.partner_ids)
        self.assertNotIn(self.paciente, evento.attendee_ids.partner_id)
        self.assertNotIn("Maria", evento.name or "")
        self.assertNotIn("Maria", evento.description or "")
        self.assertNotIn("maria.sigilosa", evento.description or "")
        self.assertEqual(evento.name, "Consulta · %s" % consulta.name)
        self.assertEqual(evento.privacy, "private")
        self.assertEqual(evento.show_as, "busy")
        self.assertEqual(evento.user_id, self.u_medico)
        self.assertEqual(evento.partner_ids, self.u_medico.partner_id,
                         "O profissional é o único participante.")
        self.assertEqual(evento.attendee_ids.mapped("state"), ["accepted"])
        self.assertEqual(evento.gz_consulta_id, consulta)
        self.assertEqual(evento.gz_company_id, self.empresa_a)
        self.assertEqual(evento.start, consulta.data_hora)
        self.assertEqual(evento.stop, consulta.data_hora_fim)

    # ── vermelho 3 ───────────────────────────────────────────────────
    def test_apagar_o_evento_nao_apaga_a_consulta(self):
        """`ondelete="set null"`: o evento some, a consulta fica.

        Antes, `cascade` apagava a consulta por SQL, sem passar pelo
        `unlink` protegido dela (só agendada, só gestor/recepção).
        """
        consulta = self._consulta(dias=6)
        evento = consulta.calendar_event_id
        evento.with_context(gz_espelho_interno=marca_do_servidor()).sudo().unlink()
        self.env.invalidate_all()
        self.assertTrue(consulta.exists(), "Apagar o evento apagou a consulta.")
        self.assertFalse(consulta.calendar_event_id)

    # ── vermelho 4 ───────────────────────────────────────────────────
    def test_evento_de_outra_filial_fica_invisivel(self):
        """Regra GLOBAL `rule_calendar_espelho_empresa`.

        A regra do grupo usuário do calendário é `1=1` e regras de grupo se
        somam: só uma regra global restringe (`ir_rule.py:158-173`).
        """
        consulta = self._consulta(dias=3, profissional=self.medico_b,
                                  empresa=self.empresa_b)
        evento = consulta.calendar_event_id
        self.assertTrue(evento)
        Ev = self.Evento.with_user(self.u_observador)
        so_a = Ev.with_context(allowed_company_ids=self.empresa_a.ids)
        as_duas = Ev.with_context(
            allowed_company_ids=(self.empresa_a | self.empresa_b).ids)
        self.assertFalse(
            so_a.search([("id", "=", evento.id)]),
            "Com só a filial A ativa, a cópia da consulta da B apareceu.")
        self.assertEqual(as_duas.search([("id", "=", evento.id)]), evento)
        # Evento comum (sem consulta) não é afetado pela regra.
        comum = self.Evento.create({
            "name": "Reunião de equipe", "start": self._quando(3, 15),
            "stop": self._quando(3, 16), "partner_ids": []})
        self.assertEqual(so_a.search([("id", "=", comum.id)]), comum)

    # ── vermelho 5 ───────────────────────────────────────────────────
    def test_cancelar_arquiva_e_reabrir_reativa(self):
        """D13: cancelar arquiva (com o Google, arquivar manda `cancelled`);
        reabrir reativa."""
        consulta = self._consulta(dias=7)
        evento = consulta.calendar_event_id
        consulta.action_confirmar_cancelamento()
        self.assertEqual(consulta.estado, "cancelada")
        self.assertFalse(evento.active, "Cancelar não arquivou a cópia.")
        self.assertEqual(consulta.calendar_event_id, evento,
                         "A consulta continua apontando para a cópia arquivada.")
        consulta.action_reabrir()
        self.assertEqual(consulta.estado, "agendada")
        self.assertTrue(evento.active, "Reabrir não reativou a cópia.")

    # ── vermelho 6 ───────────────────────────────────────────────────
    def test_arrastar_ou_apagar_o_evento_e_recusado(self):
        """Mexer na cópia pelo Calendário dá UserError: muda-se pela consulta."""
        consulta = self._consulta(dias=8)
        evento = consulta.calendar_event_id.with_user(self.u_medico)
        with self.assertRaisesRegex(UserError, "Remarque ou cancele pela consulta"):
            evento.write({"start": self._quando(8, 14), "stop": self._quando(8, 15)})
        with self.assertRaisesRegex(UserError, "Remarque ou cancele pela consulta"):
            evento.unlink()
        with self.assertRaisesRegex(UserError, "Remarque ou cancele pela consulta"):
            evento.action_archive()
        self.assertEqual(consulta.calendar_event_id.sudo().start, consulta.data_hora)
        # Campo que não diverge da consulta continua livre (lembrete pessoal).
        evento.write({"notes": "<p>Levar o laudo impresso</p>"})

    # ── vermelho 7 ───────────────────────────────────────────────────
    def test_profissional_sem_usuario_fica_sem_evento(self):
        """A cópia existe para a agenda pessoal: sem usuário, não há agenda."""
        consulta = self._consulta(dias=3, profissional=self.sem_usuario)
        self.assertFalse(consulta.calendar_event_id)
        self.assertFalse(self.Evento.sudo().with_context(active_test=False).search(
            [("gz_consulta_id", "=", consulta.id)]))

    # ── comportamento complementar ───────────────────────────────────
    def test_falta_nao_arquiva(self):
        """Falta não arquiva: o horário passou e ficou reservado."""
        consulta = self._consulta(dias=2)
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = %s, data_hora_fim = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(hours=3),
             fields.Datetime.now() - timedelta(hours=2, minutes=30), consulta.id])
        self.env.invalidate_all()
        consulta.action_marcar_falta()
        self.assertEqual(consulta.estado, "falta")
        self.assertTrue(consulta.calendar_event_id.active)

    def test_remarcar_move_a_copia(self):
        consulta = self._consulta(dias=9)
        nova = self._quando(10, 16)
        consulta.gz_remarcar(nova)
        evento = consulta.calendar_event_id.sudo()
        self.assertEqual(evento.start, nova)
        self.assertEqual(evento.stop, nova + timedelta(minutes=30))

    def test_grava_so_o_que_mudou(self):
        """Toda gravação refazia `partner_ids` e `start` — e isso disparava
        convite e "data alterada". Agora só vai ao evento o que mudou."""
        consulta = self._consulta(dias=11)
        sala = self.env["gz.clinica.consultorio"].create(
            {"name": "Sala Espelho T7", "company_id": self.empresa_a.id})
        chamadas = []
        original = CalendarEventBase.write

        def espiao(registros, vals):
            chamadas.append(dict(vals))
            return original(registros, vals)

        with patch.object(CalendarEventBase, "write", espiao):
            consulta.write({"tipo_visita": consulta.tipo_visita,
                            "data_hora": consulta.data_hora})
            self.assertEqual(chamadas, [], "Nada mudou e o evento foi regravado.")
            consulta.write({"consultorio_id": sala.id})
        self.assertEqual(len(chamadas), 1)
        # `need_sync` é do Google (google_sync.py:68), quando instalado.
        self.assertEqual(set(chamadas[0]) - {"need_sync"}, {"location"})
        self.assertEqual(consulta.calendar_event_id.sudo().location, "Sala Espelho T7")

    def test_trocar_profissional_troca_o_dono_da_copia(self):
        consulta = self._consulta(dias=12)
        evento = consulta.calendar_event_id.sudo()
        consulta.profissional_id = self.medico2
        self.assertEqual(evento.user_id, self.u_medico2)
        self.assertEqual(evento.partner_ids, self.u_medico2.partner_id)
        self.assertEqual(evento.attendee_ids.partner_id, self.u_medico2.partner_id)
        self.assertEqual(evento.attendee_ids.mapped("state"), ["accepted"])
        consulta.profissional_id = self.sem_usuario
        self.assertFalse(evento.active,
                         "Profissional sem usuário: a cópia sai da agenda.")

    def test_apagar_consulta_agendada_leva_a_copia(self):
        consulta = self._consulta(dias=13)
        evento = consulta.calendar_event_id
        consulta.unlink()
        self.assertFalse(evento.exists() and evento.active)

    def test_rotina_reconstroi_copia_perdida(self):
        """Evento apagado por SQL (ou pelo Google) volta na rotina diária."""
        consulta = self._consulta(dias=14)
        antigo = consulta.calendar_event_id.id
        self.env.flush_all()
        self.env.cr.execute("DELETE FROM calendar_event WHERE id = %s", [antigo])
        self.env.invalidate_all()
        self.assertFalse(consulta.calendar_event_id,
                         "A FK precisa ser `set null` para a consulta sobreviver.")
        arquivada = self._consulta(dias=15)
        arquivada.calendar_event_id.with_context(gz_espelho_interno=marca_do_servidor()).active = False
        feitas = self.Consulta._cron_gz_espelho_reconciliar(limite=1000)
        self.assertGreaterEqual(feitas, 2)
        self.assertTrue(consulta.calendar_event_id)
        self.assertNotEqual(consulta.calendar_event_id.id, antigo)
        self.assertEqual(consulta.calendar_event_id.sudo().gz_consulta_id, consulta)
        self.assertTrue(arquivada.calendar_event_id.active)
        # Idempotente: rodar de novo não troca a cópia de quem já está em dia.
        ids = (consulta.calendar_event_id.id, arquivada.calendar_event_id.id)
        self.Consulta._cron_gz_espelho_reconciliar(limite=1000)
        self.assertEqual(
            (consulta.calendar_event_id.id, arquivada.calendar_event_id.id), ids)
        # Teto: nunca processa mais que o limite.
        self.assertEqual(self.Consulta._cron_gz_espelho_reconciliar(limite=0), 0)

    def _copia_legada(self, consulta, organizador):
        """Evento como a versão 83 gravava: paciente participante e no título."""
        evento = self.Evento.sudo().with_context(
            no_mail_to_attendees=True, skip_contact_description=True).create({
                "name": "%s - %s" % (consulta.name, self.paciente.name),
                "description": "Paciente: %s" % self.paciente.name,
                "start": consulta.data_hora, "stop": consulta.data_hora_fim,
                "user_id": organizador.id,
                "partner_ids": [(6, 0, self.paciente.ids)]})
        consulta.with_context(gz_recompute_interno=marca_do_servidor()).sudo().calendar_event_id = evento
        return evento

    def test_legado_de_profissional_com_usuario_fica_neutro(self):
        """O que a pós-migração post-70 faz em cada consulta com evento."""
        consulta = self._consulta(dias=16)
        consulta.calendar_event_id.with_context(gz_espelho_interno=marca_do_servidor()).sudo().unlink()
        evento = self._copia_legada(consulta, self.u_medico)
        consulta._gz_sincronizar_espelho()
        evento = evento.sudo()
        self.assertEqual(evento.name, "Consulta · %s" % consulta.name)
        self.assertFalse(evento.description)
        self.assertEqual(evento.partner_ids, self.u_medico.partner_id)
        self.assertNotIn(self.paciente, evento.attendee_ids.partner_id)
        self.assertEqual(evento.user_id, self.u_medico)
        self.assertEqual((evento.privacy, evento.gz_consulta_id, evento.gz_company_id),
                         ("private", consulta, self.empresa_a))

    def test_legado_criado_pelo_portal_sai_sem_o_paciente(self):
        """Na v83 a consulta criada pelo portal (profissional sem usuário)
        deixava o usuário do PACIENTE como organizador da cópia."""
        portal = self.env["res.users"].create({
            "name": self.paciente.name, "login": "gz_t7_portal_paciente",
            "partner_id": self.paciente.id,
            "group_ids": [(6, 0, self.env.ref("base.group_portal").ids)]})
        consulta = self._consulta(dias=17, profissional=self.sem_usuario)
        evento = self._copia_legada(consulta, portal)
        consulta._gz_sincronizar_espelho()
        evento = evento.sudo()
        self.assertFalse(evento.active)
        self.assertFalse(evento.user_id, "O usuário do paciente não pode ser o dono da cópia.")
        self.assertFalse(evento.partner_ids)
        self.assertFalse(evento.attendee_ids)
        self.assertNotIn("Maria", evento.name)
        self.assertEqual(evento.gz_consulta_id, consulta)

    def test_regra_da_filial_e_global(self):
        regra = self.env.ref("gz_clinica.rule_calendar_espelho_empresa")
        self.assertFalse(regra.groups, "Regra de grupo em calendar.event não restringe nada.")
        self.assertIn("gz_company_id", regra.domain_force)
