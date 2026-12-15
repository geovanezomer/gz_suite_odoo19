# -*- coding: utf-8 -*-
"""Envio dos contatos a fazer pelo WhatsApp (tarefa R2; Q3, LGPD).

A regra que estes testes fixam (decisão Q3):

* motivo OPERACIONAL (confirmação, desmarcou, retorno, falta, orçamento,
  tratamento) sai por clique, por `send_text_safe` — que sempre respeita o
  opt-out do `wl.consent` — sem exigir o aceite de marketing;
* motivo de RELACIONAMENTO (em risco, inativo, aniversário) só sai com
  `wl.consent.state = 'opted_in'`, na linha e no lote;
* em lote nada é enviado: nasce uma `wl.campaign` em rascunho só com quem
  pode receber;
* os 9 modelos de mensagem não citam procedimento, exame nem diagnóstico;
* a régua ganha `{link_agenda}` (link do Google e .ics com token da
  consulta — o Google entrou com a auditoria A-05).

Vermelhos declarados (decisao_admin §4.3, R2) — 1 e 2 estão em
`gz_clinica/tests/test_contatos.py`:
  3. aniversariante sem `opted_in` não envia, e com opt-out nada envia;
  4. o lote cria campanha só com os permitidos;
  5. `{link_agenda}` gera URL com token válido.

Rodar: --test-tags gz_up_r2
"""
import re
from datetime import datetime, time, timedelta
from unittest.mock import MagicMock, patch

import pytz
from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import consteq

from odoo.addons.gz_clinica.models.gz_selecoes import MOTIVOS_CONTATO

FUSO = "America/Sao_Paulo"
PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
ORIGEM = "gz_clinica_contatos"


def _provedor_falso():
    provedor = MagicMock()
    provedor.send_text.return_value = {"provider_message_id": "r2"}
    return provedor


def _local_utc(empresa, dias=0, hora=10):
    fuso = empresa._gz_fuso()
    dia = pytz.UTC.localize(fields.Datetime.now()).astimezone(fuso).date() \
        + timedelta(days=dias)
    return fuso.localize(datetime.combine(dia, time(hora))).astimezone(
        pytz.UTC).replace(tzinfo=None)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r2")
class TestContatoWhatsapp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_agenda_links_paciente": True,
            "gz_contato_intervalo_dias": 30,
        })
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0"),
                             ("wl.require_opt_in", "True")):
            ICP.set_param(chave, valor)
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dra. Contatos (R2)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id})
        cls.Pendente = cls.env["gz.clinica.contato.pendente"]
        cls.Registro = cls.env["gz.clinica.contato.registro"]
        cls.Assistente = cls.env["gz.clinica.contato.whatsapp.wizard"]
        cls._seq = 0

    # ── auxiliares ────────────────────────────────────────────────────
    def _hoje(self):
        return pytz.UTC.localize(fields.Datetime.now()).astimezone(
            self.empresa._gz_fuso()).date()

    def _paciente(self, nome, fone, consentimento=None, **extra):
        paciente = self.env["res.partner"].create(dict({
            "name": nome, "is_paciente": True, "phone": fone or False,
        }, **extra))
        if consentimento:
            self.env["wl.consent"].set_state(fone, consentimento,
                                             source="teste R2")
        return paciente

    def _aniversariante(self, nome, fone, consentimento=None):
        nascimento = self._hoje() + timedelta(days=1) - relativedelta(years=30)
        return self._paciente(nome, fone, consentimento,
                              data_nascimento=nascimento)

    def _consulta(self, paciente, quando, **vals):
        type(self)._seq += 1
        return self.env["gz.clinica.consulta"].create(dict({
            "paciente_id": paciente.id,
            "profissional_id": self.profissional.id,
            "company_id": self.empresa.id,
            "data_hora": quando + timedelta(minutes=45 * (self._seq % 11)),
        }, **vals))

    def _retorno(self, nome, fone, consentimento=None):
        paciente = self._paciente(nome, fone, consentimento)
        self._consulta(paciente, _local_utc(self.empresa, dias=-20, hora=8),
                       estado="finalizada",
                       gz_retorno_previsto=self._hoje() - timedelta(days=3))
        return paciente

    def _linha(self, paciente, motivo):
        self.Pendente.invalidate_model()
        linha = self.Pendente.search([("paciente_id", "=", paciente.id),
                                      ("motivo", "=", motivo)])
        self.assertEqual(len(linha), 1, "%s em %s" % (paciente.name, motivo))
        return linha

    def _assistente(self, contatos, modo, texto):
        return self.Assistente.create({
            "contato_ids": [Command.set(contatos.ids)],
            "modo": modo, "texto": texto})

    def _abrir(self, acao):
        return self.Assistente.with_context(acao["context"]).create({})

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — relacionamento exige opt-in; opt-out bloqueia tudo
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_relacionamento_exige_opt_in_e_opt_out_bloqueia(self):
        sem_aceite = self._aniversariante("Ana Sem Aceite", "48999990301")
        com_optout = self._aniversariante("Bia Opt-out", "48999990302",
                                          "opted_out")
        retorno_optout = self._retorno("Caio Retorno Opt-out", "48999990303",
                                       "opted_out")
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            linha = self._linha(sem_aceite, "aniversario")
            with self.assertRaisesRegex(UserError, "aceite expresso"):
                linha.action_gz_whatsapp()
            # Nem o assistente montado por fora do botão envia.
            with self.assertRaisesRegex(UserError, "aceite expresso"):
                self._assistente(linha, "linha", "Parabéns!").action_enviar()
            # Opt-out vence tudo, inclusive o operacional.
            for paciente, motivo in ((com_optout, "aniversario"),
                                     (retorno_optout, "retorno")):
                linha = self._linha(paciente, motivo)
                with self.assertRaisesRegex(UserError, "opt-out"):
                    linha.action_gz_whatsapp()
                with self.assertRaisesRegex(UserError, "opt-out"):
                    self._assistente(linha, "linha", "Olá!").action_enviar()
            # Em lote, nenhum dos dois aniversariantes entra.
            lote = (self._linha(sem_aceite, "aniversario")
                    | self._linha(com_optout, "aniversario"))
            with self.assertRaisesRegex(UserError, "Nenhum dos pacientes"):
                self._assistente(lote, "lote", "Parabéns, {nome}!") \
                    .action_enviar()
        provedor.send_text.assert_not_called()
        todos = sem_aceite | com_optout | retorno_optout
        self.assertFalse(self.Registro.search(
            [("paciente_id", "in", todos.ids)]))
        self.assertFalse(self.env["wl.campaign"].search(
            [("partner_ids", "in", todos.ids)]))

        # Com o aceite expresso, o mesmo aniversário sai — e fica registrado.
        self.env["wl.consent"].set_state("48999990301", "opted_in",
                                         source="teste R2")
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            assistente = self._abrir(
                self._linha(sem_aceite, "aniversario").action_gz_whatsapp())
            self.assertEqual(assistente.modo, "linha")
            self.assertIn("Feliz aniversário, Ana!", assistente.texto)
            assistente.action_enviar()
        provedor.send_text.assert_called_once_with(
            "5548999990301", assistente.texto)
        registro = self.Registro.search([("paciente_id", "=", sem_aceite.id)])
        self.assertEqual((registro.motivo, registro.canal),
                         ("aniversario", "whatsapp"))
        nota = sem_aceite.message_ids.filtered(
            lambda m: "Contatos a fazer" in (m.body or ""))
        self.assertTrue(nota, "envio registrado no histórico do paciente")
        self.assertIn("Feliz aniversário, Ana!", nota[0].body)
        self.assertTrue(self.env["wl.send.log"].sudo().search(
            [("source", "=", ORIGEM)]))
        self.Pendente.invalidate_model()
        self.assertFalse(self.Pendente.search(
            [("paciente_id", "=", sem_aceite.id)]), "contatado sai da lista")

    def test_operacional_sai_por_clique_sem_aceite_de_marketing(self):
        """Q3: o operacional não depende do opt-in (nem do de marketing,
        nem do `gz_wa_opt_in` da régua) — só o opt-out o bloqueia."""
        paciente = self._retorno("Bruno Retorno", "48999990311")
        self.assertFalse(paciente.gz_wa_opt_in)
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            assistente = self._abrir(
                self._linha(paciente, "retorno").action_gz_whatsapp())
            self.assertIn("Olá, Bruno!", assistente.texto)
            assistente.action_enviar()
        provedor.send_text.assert_called_once_with(
            "5548999990311", assistente.texto)
        self.assertEqual(
            self.Registro.search([("paciente_id", "=", paciente.id)]).motivo,
            "retorno")

    def test_sem_telefone_e_teto_por_hora(self):
        sem_fone = self._aniversariante("Duda Sem Telefone", False)
        with self.assertRaisesRegex(UserError, "não tem telefone"):
            self._linha(sem_fone, "aniversario").action_gz_whatsapp()
        # Teto da hora cheio: nada sai e nada é registrado.
        paciente = self._retorno("Edu Teto", "48999990312")
        linha = self._linha(paciente, "retorno")
        with patch.object(type(self.env["wl.rate.limiter"]), "consume_budget",
                          return_value=0), \
                patch(PROVEDOR, return_value=_provedor_falso()) as fabrica:
            with self.assertRaisesRegex(UserError, "limite de mensagens"):
                self._assistente(linha, "linha", "Olá!").action_enviar()
        fabrica.return_value.send_text.assert_not_called()
        self.assertFalse(self.Registro.search(
            [("paciente_id", "=", paciente.id)]))

    def test_variaveis_da_linha_incluem_link_da_agenda(self):
        paciente = self._paciente("Fábio Confirmação", "48999990313")
        consulta = self._consulta(paciente, _local_utc(self.empresa, dias=1))
        linha = self._linha(paciente, "confirmacao")
        texto = linha._gz_renderizar_whatsapp(
            "{nome}, {data} às {hora}: {link_agenda}")
        local = consulta._gz_local(consulta.data_hora)
        self.assertIn("Fábio, %s às %s: " % (local.strftime("%d/%m/%Y"),
                                             local.strftime("%H:%M")), texto)
        self.assertIn("/gz/agenda/%s/%s/consulta.ics" % (
            consulta.id, consulta._gz_agenda_token()), texto)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — o lote cria campanha só com os permitidos
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_lote_cria_campanha_so_com_os_permitidos(self):
        com = self._aniversariante("Carla Com Aceite", "48999990321",
                                   "opted_in")
        sem = self._aniversariante("Davi Sem Aceite", "48999990322")
        fora = self._aniversariante("Eva Opt-out", "48999990323", "opted_out")
        sem_fone = self._aniversariante("Fábio Sem Telefone", False)
        linhas = self.Pendente.browse()
        for paciente in (com, sem, fora, sem_fone):
            linhas |= self._linha(paciente, "aniversario")
        modelo = self.env.ref("gz_clinica_whatsapp.contato_template_aniversario")

        assistente = self._abrir(linhas.action_gz_whatsapp_lote())
        self.assertEqual(
            (assistente.modo, assistente.motivo, assistente.qtd_permitidos,
             assistente.qtd_sem_aceite),
            ("lote", "aniversario", 1, 3))
        self.assertEqual(assistente.texto, modelo.body)
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            acao = assistente.action_enviar()
        provedor.send_text.assert_not_called()   # nada sai daqui

        self.assertEqual(acao["res_model"], "wl.campaign")
        campanha = self.env["wl.campaign"].browse(acao["res_id"])
        self.assertEqual(
            (campanha.state, campanha.recipient_type, campanha.template_id,
             campanha.body),
            ("draft", "partners", modelo, modelo.body))
        self.assertEqual(campanha.partner_ids, com)
        campanha._compute_partner_ids()   # recalcular o filtro não amplia
        self.assertEqual(campanha.partner_ids, com)
        registros = self.Registro.search(
            [("paciente_id", "in", (com | sem | fora | sem_fone).ids)])
        self.assertEqual(registros.paciente_id, com)
        self.assertIn(campanha.name, registros.observacao)

        # Operacional com "exigir opt-in" desligado: entra quem não pediu
        # para sair. Relacionamento continua exigindo o aceite expresso.
        self.env["ir.config_parameter"].sudo().set_param(
            "wl.require_opt_in", "False")
        ret_sem = self._retorno("Gil Retorno", "48999990324")
        ret_fora = self._retorno("Hugo Retorno Opt-out", "48999990325",
                                 "opted_out")
        retornos = (self._linha(ret_sem, "retorno")
                    | self._linha(ret_fora, "retorno"))
        assistente = self._abrir(retornos.action_gz_whatsapp_lote())
        self.assertEqual(
            (assistente.qtd_permitidos, assistente.qtd_sem_aceite), (1, 1))
        campanha = self.env["wl.campaign"].browse(
            assistente.action_enviar()["res_id"])
        self.assertEqual(campanha.partner_ids, ret_sem)
        with self.assertRaisesRegex(UserError, "Nenhum dos pacientes"):
            self._assistente(self._linha(sem, "aniversario"), "lote",
                             "Parabéns, {nome}!").action_enviar()

    def test_lote_recusa_motivos_misturados_e_variavel_da_linha(self):
        aniv = self._aniversariante("Ivo Aniversário", "48999990331",
                                    "opted_in")
        ret = self._retorno("Jó Retorno", "48999990332", "opted_in")
        mistura = self._linha(aniv, "aniversario") | self._linha(ret, "retorno")
        with self.assertRaisesRegex(UserError, "um motivo por vez"):
            mistura.action_gz_whatsapp_lote()
        with self.assertRaisesRegex(UserError, "Tire do texto"):
            self._assistente(self._linha(ret, "retorno"), "lote",
                             "Olá {nome}, dia {data}").action_enviar()

    # ══════════════════════════════════════════════════════════════════
    # Modelos de mensagem (LGPD) e tela
    # ══════════════════════════════════════════════════════════════════
    def test_nove_modelos_sem_dado_clinico(self):
        proibidos = re.compile(
            r"procediment|exame|diagn[oó]stic|tratament|\bcid\b|receita|"
            r"\{(preparo|especialidade|profissional|procedimento|exame)\}",
            re.I)
        for codigo, rotulo in MOTIVOS_CONTATO:
            nome = "contato_template_%s" % codigo
            modelo = self.env.ref("gz_clinica_whatsapp.%s" % nome)
            self.assertEqual(modelo._name, "wl.message.template")
            self.assertTrue(self.env["ir.model.data"].search([
                ("module", "=", "gz_clinica_whatsapp"), ("name", "=", nome),
                ("noupdate", "=", True)]), "%s é noupdate" % nome)
            self.assertFalse(proibidos.search(modelo.body),
                             "%s: %s" % (rotulo, modelo.body))
            variaveis = set(re.findall(r"\{(\w+)\}", modelo.body))
            if codigo == "confirmacao":
                # Auditoria A-05: a confirmação leva também {link_agenda}
                # (Google + .ics, nada clínico). O registro é noupdate:
                # banco que já o tinha fica sem a linha até a clínica pôr.
                self.assertIn("nome", variaveis, rotulo)
                self.assertLessEqual(variaveis, {"nome", "link_agenda"},
                                     rotulo)
            else:
                self.assertEqual(variaveis, {"nome"}, rotulo)

    def test_botoes_da_lista(self):
        lista = etree.fromstring(self.Pendente.get_views(
            [(False, "list")])["views"]["list"]["arch"])
        whatsapp = lista.xpath("/list/button[@name='action_gz_whatsapp']")
        self.assertEqual(len(whatsapp), 1)
        self.assertEqual(
            (whatsapp[0].get("icon"), whatsapp[0].get("invisible")),
            ("fa-whatsapp", "not telefone"))
        self.assertFalse(whatsapp[0].get("string"), "botão só com ícone")
        self.assertTrue(lista.xpath(
            "//header/button[@name='action_gz_whatsapp_lote']"))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r2")
class TestLinkAgendaNaRegua(HttpCase):
    """`{link_agenda}` na régua: o .ics da consulta, com token HMAC que a
    rota pública aceita (T7)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.write({"gz_validar_agenda_profissional": False,
                           "gz_agenda_links_paciente": True})
        profissional = cls.env["hr.employee"].create({
            "name": "Dr. Link Agenda (R2)", "is_profissional_saude": True,
            "company_id": cls.empresa.id})
        paciente = cls.env["res.partner"].create({
            "name": "Laura Link Reservada", "is_paciente": True,
            "phone": "48999990341"})
        cls.consulta = cls.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id, "profissional_id": profissional.id,
            "company_id": cls.empresa.id,
            "data_hora": _local_utc(cls.empresa, dias=4)})
        cls.regra = cls.env["gz.clinica.whatsapp.rule"].create({
            "name": "Lembrete com agenda (R2)", "active": False,
            "company_id": cls.empresa.id, "trigger_mode": "evento",
            "trigger_estado": "agendada", "requires_opt_in": False,
            "body": "Salve na agenda: {link_agenda}"})

    def test_vermelho_5_link_agenda_gera_url_com_token_valido(self):
        corpo = self.regra._render_body(self.consulta)
        achado = re.search(r"https?://\S+?(/gz/agenda/(\d+)/(\w+)/consulta\.ics)",
                           corpo)
        self.assertTrue(achado, corpo)
        caminho, consulta_id, token = achado.groups()
        self.assertEqual(int(consulta_id), self.consulta.id)
        self.assertTrue(consteq(token, self.consulta._gz_agenda_token()))
        resposta = self.url_open(caminho)
        self.assertEqual(resposta.status_code, 200, resposta.text[:300])
        self.assertIn("BEGIN:VCALENDAR", resposta.text)
        self.assertNotIn("Laura", resposta.text)

        # A filial desligou os links da agenda: a variável fica vazia.
        self.empresa.gz_agenda_links_paciente = False
        self.assertEqual(self.regra._render_body(self.consulta),
                         "Salve na agenda: ")
