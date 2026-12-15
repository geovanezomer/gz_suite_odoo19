# -*- coding: utf-8 -*-
"""Rota pública do .ics da consulta e links "Salvar na minha agenda" (tarefa T7).

`/gz/agenda/<id>/<token>/consulta.ics`: token HMAC por consulta; leva só
horário, unidade e endereço. O mesmo evento sai pelo link do Google
Agenda (`gz_links_agenda`), que o portal (A1) e a régua (R2) usam.

Vermelho 8 (decisao_admin §4.2, T7): token errado → 404 (com o certo
dando 200, senão a rota inexistente também passaria); UID estável;
SEQUENCE sobe ao remarcar; STATUS:CANCELLED.

Rodar: --test-tags gz_up_t7
"""
import re
from datetime import datetime, time, timedelta
from urllib.parse import parse_qs, urlparse

import pytz

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t7")
class TestAgendaIcs(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_agenda_links_paciente": True,
            "gz_agenda_nome_publico": "Unidade Centro",
            "phone": "+55 48 3333-4444",
            "street": "Rua das Flores, 100",
            "city": "Cocal do Sul",
        })
        usuario = cls.env["res.users"].create({
            "name": "Dr. Ics (T7)", "login": "gz_t7_ics",
            "email": "gz_t7_ics@exemplo.test",
            "group_ids": [(6, 0, cls.env.ref("base.group_user").ids)]})
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dr. Ics Profissional", "is_profissional_saude": True,
            "company_id": cls.empresa.id, "user_id": usuario.id})
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Eletrocardiograma Sigiloso", "tipo": "medica",
            "duracao_padrao": 30})
        cls.paciente = cls.env["res.partner"].create({
            "name": "João Reservado Teste", "is_paciente": True,
            "email": "joao.reservado@exemplo.test", "phone": "+55 48 98888-0002"})
        cls.consulta = cls._nova_consulta(4)
        cls.outra = cls._nova_consulta(5)

    @classmethod
    def _quando(cls, dias, hora=10):
        fuso = pytz.timezone(cls.empresa.partner_id.tz)
        dia = datetime.now(fuso).date() + timedelta(days=dias)
        return fuso.localize(datetime.combine(dia, time(hora, 0))).astimezone(
            pytz.UTC).replace(tzinfo=None)

    @classmethod
    def _nova_consulta(cls, dias, **extra):
        vals = {
            "paciente_id": cls.paciente.id, "profissional_id": cls.medico.id,
            "data_hora": cls._quando(dias), "duracao_minutos": 30,
            "company_id": cls.empresa.id, "tipo_consulta_id": cls.servico.id,
        }
        vals.update(extra)
        return cls.env["gz.clinica.consulta"].create(vals)

    def _caminho(self, consulta, token=None):
        token = token if token is not None else consulta._gz_agenda_token()
        return "/gz/agenda/%s/%s/consulta.ics" % (consulta.id, token)

    def _baixar(self, consulta):
        resposta = self.url_open(self._caminho(consulta))
        self.assertEqual(resposta.status_code, 200, resposta.text[:300])
        self.assertIn("text/calendar", resposta.headers.get("Content-Type", ""))
        return resposta.text

    @staticmethod
    def _linha(texto, chave):
        """Valor da propriedade (linhas dobradas já desdobradas)."""
        desdobrado = re.sub(r"\r\n[ \t]", "", texto)
        achado = re.search(r"^%s[;:](.*)$" % chave, desdobrado, re.M)
        return achado and achado.group(1).strip()

    # ── vermelho 8 ───────────────────────────────────────────────────
    def test_token_errado_da_404(self):
        self._baixar(self.consulta)   # o certo funciona: a rota existe
        for caminho in (
                self._caminho(self.consulta, "0" * 64),
                self._caminho(self.consulta, self.outra._gz_agenda_token()),
                "/gz/agenda/%s/%s/consulta.ics" % (
                    self.outra.id + 100000, self.outra._gz_agenda_token())):
            resposta = self.url_open(caminho)
            self.assertEqual(resposta.status_code, 404, caminho)
            self.assertNotIn("BEGIN:VCALENDAR", resposta.text)

    def test_uid_estavel_e_nada_clinico(self):
        primeira = self._baixar(self.consulta)
        segunda = self._baixar(self.consulta)
        uid = self._linha(primeira, "UID")
        self.assertEqual(uid, self._linha(segunda, "UID"), "UID mudou entre downloads.")
        uuid = self.env["ir.config_parameter"].sudo().get_param("database.uuid")
        self.assertRegex(uid, r"^consulta-%s-%s@[^@\s]+$" % (self.consulta.id, re.escape(uuid)))
        self.assertEqual(self._linha(primeira, "SUMMARY"), "Consulta – Convsul Unidade Centro")
        self.assertIn("Rua das Flores", self._linha(primeira, "LOCATION"))
        descricao = self._linha(primeira, "DESCRIPTION")
        self.assertIn("3333-4444", descricao)
        self.assertIn("/my/consulta/%s" % self.consulta.id, descricao)
        texto = re.sub(r"\r\n[ \t]", "", primeira)
        for proibido in ("João", "Reservado", "joao.reservado", "98888",
                         "Dr. Ics", "Eletrocardiograma", "Sigiloso"):
            self.assertNotIn(proibido, texto, "Dado do paciente/atendimento no .ics")
        self.assertTrue(texto.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(all(len(linha.encode()) <= 75 for linha in primeira.split("\r\n")),
                        "Linha do .ics acima de 75 octetos (RFC 5545 §3.1).")

    def test_sequence_sobe_ao_remarcar(self):
        consulta = self._nova_consulta(6)
        self.assertEqual(self._linha(self._baixar(consulta), "SEQUENCE"), "0")
        uid = self._linha(self._baixar(consulta), "UID")
        consulta.gz_remarcar(self._quando(7, 15))
        depois = self._baixar(consulta)
        self.assertEqual(self._linha(depois, "SEQUENCE"), "1")
        self.assertEqual(self._linha(depois, "UID"), uid, "Remarcar não pode trocar o UID.")
        self.assertEqual(self._linha(depois, "DTSTART"),
                         self._quando(7, 15).strftime("%Y%m%dT%H%M%SZ"))

    def test_cancelada_sai_com_status_cancelled(self):
        consulta = self._nova_consulta(8)
        self.assertEqual(self._linha(self._baixar(consulta), "STATUS"), "CONFIRMED")
        consulta.action_confirmar_cancelamento()
        self.assertEqual(self._linha(self._baixar(consulta), "STATUS"), "CANCELLED")

    # ── links e configuração ─────────────────────────────────────────
    def test_links_da_agenda(self):
        links = self.consulta.gz_links_agenda()
        self.assertEqual(set(links), {"google", "ics"})
        self.assertTrue(links["ics"].endswith(self._caminho(self.consulta)))
        google = urlparse(links["google"])
        self.assertEqual(google.netloc, "calendar.google.com")
        args = parse_qs(google.query)
        self.assertEqual(args["action"], ["TEMPLATE"])
        self.assertEqual(args["text"], ["Consulta – Convsul Unidade Centro"])
        inicio = self.consulta.data_hora.strftime("%Y%m%dT%H%M%SZ")
        fim = self.consulta.data_hora_fim.strftime("%Y%m%dT%H%M%SZ")
        self.assertEqual(args["dates"], ["%s/%s" % (inicio, fim)])
        self.assertNotIn("João", links["google"])
        self.assertNotIn("Jo%C3%A3o", links["google"])

    def test_links_desligados_na_filial(self):
        self.empresa.gz_agenda_links_paciente = False
        self.assertEqual(self.consulta.gz_links_agenda(), {})
        resposta = self.url_open(self._caminho(self.consulta))
        self.assertEqual(resposta.status_code, 404)

    def test_teleatendimento_fica_on_line(self):
        consulta = self._nova_consulta(9, tipo_visita="teleatendimento")
        self.assertEqual(self._linha(self._baixar(consulta), "LOCATION"), "On-line")

    def test_portal_mostra_os_botoes(self):
        """Âncora documentada em `agenda_ics_templates.xml` (A1 mexe no
        template base na onda 2): a herança tem de continuar aplicada."""
        arch = self.env.ref("gz_clinica.portal_consulta_detalhe").get_combined_arch()
        self.assertIn("gz_links_agenda", arch)
