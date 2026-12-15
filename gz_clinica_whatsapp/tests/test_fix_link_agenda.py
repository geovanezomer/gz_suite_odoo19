# -*- coding: utf-8 -*-
"""`{link_agenda}` com o link do Google E o .ics (auditoria A-05, 13/10/2026).

Decisão 4 do dono: o paciente recebe "link Google + .ics com UID fixo na
confirmação do WhatsApp e no portal". A auditoria achou só o placeholder, e
só com o .ics; nenhuma mensagem semeada o usava.

Vermelhos (falham na entrega auditada):
  1. `{link_agenda}` traz "Salvar na agenda" com o Google e o .ics;
  2. com os links desligados na filial, a linha do placeholder some (antes
     ficava uma linha em branco a mais);
  3. instalação nova: confirmação de agendamento e lembrete D-1 semeados
     com `{link_agenda}` (o H-2, com botões, não), no mesmo texto que a
     migração grava;
  4. a migração `post-40` só troca o texto de FÁBRICA da v83, é idempotente
     e não toca régua editada, a H-2 nem cópia não semeada;
  5. o modelo "Confirmar consulta de amanhã" leva o link no envio de um
     paciente, e o lote (campanha) abre sem a linha que ele não preenche.

Rodar: --test-tags gz_up_fix_telas
"""
import importlib.util
import pathlib
from datetime import datetime, time, timedelta

import pytz
from lxml import etree

from odoo import fields
from odoo.tests import TransactionCase, tagged

FUSO = "America/Sao_Paulo"
MODULO = pathlib.Path(__file__).parents[1]
MIGRACAO = MODULO / "migrations" / "19.0.1.20.0" / "post-40-link_agenda.py"
SEMEADAS = ("rule_confirmacao_agendamento", "rule_lembrete_d1")


def _migracao():
    spec = importlib.util.spec_from_file_location(
        "gz_wa_fix_post_40_link_agenda", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _corpo_no_xml(arquivo, xmlid):
    arvore = etree.parse(str(MODULO / "data" / arquivo))
    return arvore.find(".//record[@id='%s']/field[@name='body']" % xmlid).text


def _local_utc(empresa, dias=0, hora=10):
    fuso = empresa._gz_fuso()
    dia = pytz.UTC.localize(fields.Datetime.now()).astimezone(fuso).date() \
        + timedelta(days=dias)
    return fuso.localize(datetime.combine(dia, time(hora))).astimezone(
        pytz.UTC).replace(tzinfo=None)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_telas")
class TestLinkAgendaGoogleEIcs(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.write({"gz_validar_agenda_profissional": False,
                           "gz_agenda_links_paciente": True})
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0"),
                             ("wl.require_opt_in", "False")):
            ICP.set_param(chave, valor)
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dra. Agenda (fix A-05)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Rosa Reservada Fixa", "is_paciente": True,
            "phone": "48999990451"})
        cls.consulta = cls.env["gz.clinica.consulta"].create({
            "paciente_id": cls.paciente.id,
            "profissional_id": cls.profissional.id,
            "company_id": cls.empresa.id,
            "data_hora": _local_utc(cls.empresa, dias=1, hora=9)})
        cls.Rule = cls.env["gz.clinica.whatsapp.rule"]
        cls.regra = cls.Rule.create({
            "name": "Régua com agenda (fix A-05)", "active": False,
            "company_id": cls.empresa.id, "trigger_mode": "evento",
            "trigger_estado": "agendada", "requires_opt_in": False,
            "body": "Oi {primeiro_nome}!\n{link_agenda}\nAté amanhã."})

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos 1 e 2 — Google + .ics; desligado, a linha some
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_link_agenda_traz_google_e_ics(self):
        links = self.consulta.gz_links_agenda()
        self.assertEqual(set(links), {"google", "ics"})
        corpo = self.regra._render_body(self.consulta)
        self.assertEqual(
            corpo,
            "Oi Rosa!\nSalvar na agenda:\nGoogle: %s\niPhone/Outlook: %s\n"
            "Até amanhã." % (links["google"], links["ics"]))
        self.assertTrue(links["google"].startswith(
            "https://calendar.google.com/calendar/render?"))
        self.assertIn("/gz/agenda/%s/%s/consulta.ics" % (
            self.consulta.id, self.consulta._gz_agenda_token()), links["ics"])
        # LGPD: nada do paciente nos links (só horário, unidade, endereço).
        for link in links.values():
            self.assertNotIn("Rosa", link)
            self.assertNotIn("Reservada", link)

    def test_vermelho_2_links_desligados_a_linha_some(self):
        self.empresa.gz_agenda_links_paciente = False
        self.assertEqual(self.regra._render_body(self.consulta),
                         "Oi Rosa!\nAté amanhã.")
        # No meio de uma frase continua virando vazio, como sempre foi.
        self.regra.body = "Agenda: {link_agenda}."
        self.assertEqual(self.regra._render_body(self.consulta), "Agenda: .")

    def test_pre_visualizacao_usa_o_mesmo_texto(self):
        corpo = self.regra._render_body_with_mock()
        self.assertIn("Salvar na agenda:\nGoogle: https://", corpo)
        self.assertIn("\niPhone/Outlook: https://", corpo)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — instalação nova semeia o placeholder
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_reguas_semeadas_nascem_com_link_agenda(self):
        """Lê o XML (registros noupdate: num banco que já os tinha, quem
        acrescenta é a post-40, testada abaixo)."""
        for xmlid in SEMEADAS:
            corpo = _corpo_no_xml("rule_demo_data.xml", xmlid)
            self.assertIn("{endereco}\n{link_agenda}\n\n", corpo, xmlid)
        migracao = _migracao()
        for xmlid in SEMEADAS:
            corpo = _corpo_no_xml("rule_demo_data.xml", xmlid)
            self.assertEqual(corpo, migracao.novo_texto(xmlid),
                             "%s: a migração grava o texto da instalação "
                             "nova" % xmlid)
        self.assertNotIn(
            "{link_agenda}",
            _corpo_no_xml("rule_demo_data.xml", "rule_confirmacao_h2"),
            "H-2 (botões, 2 h antes) fica sem o link")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — migração só no texto de fábrica
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_migracao_post40_so_toca_o_texto_de_fabrica(self):
        migracao = _migracao()
        conf = self.env.ref("gz_clinica_whatsapp.rule_confirmacao_agendamento")
        d1 = self.env.ref("gz_clinica_whatsapp.rule_lembrete_d1")
        h2 = self.env.ref("gz_clinica_whatsapp.rule_confirmacao_h2")
        # O texto gravado no banco por instalação/atualização é o de
        # fábrica da v83 (antes da post-40) ou o novo (instalação nova):
        # prova que a constante casa com o que o -u semeou.
        for regra, xmlid in ((conf, SEMEADAS[0]), (d1, SEMEADAS[1])):
            self.assertIn(regra.body, (migracao.ANTIGO[xmlid],
                                       migracao.novo_texto(xmlid)), xmlid)

        conf.body = migracao.ANTIGO["rule_confirmacao_agendamento"]
        editado = migracao.ANTIGO["rule_lembrete_d1"].replace(
            "15 min", "10 min")
        d1.body = editado
        h2_antes = h2.body
        copia = self.Rule.create({
            "name": "Cópia não semeada (fix A-05)", "active": False,
            "company_id": self.empresa.id, "trigger_mode": "evento",
            "trigger_estado": "agendada", "requires_opt_in": False,
            "body": migracao.ANTIGO["rule_confirmacao_agendamento"]})
        self.env.flush_all()

        for _vez in range(2):   # idempotente
            migracao.migrate(self.env.cr, "19.0.1.19.0")
            self.env.invalidate_all()
            self.assertEqual(conf.body,
                             migracao.novo_texto("rule_confirmacao_agendamento"))
            self.assertEqual(conf.body.count("{link_agenda}"), 1)
        self.assertEqual(d1.body, editado, "texto editado pela clínica fica")
        self.assertEqual(h2.body, h2_antes)
        self.assertEqual(copia.body,
                         migracao.ANTIGO["rule_confirmacao_agendamento"],
                         "só as semeadas (por xmlid)")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 5 — contatos a fazer: confirmação com o link; lote sem
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_5_confirmacao_dos_contatos_leva_o_link(self):
        corpo = _corpo_no_xml("contato_templates.xml",
                              "contato_template_confirmacao")
        self.assertTrue(corpo.endswith("\n{link_agenda}"), corpo)
        # O registro é noupdate: o banco de teste pode ter o texto antigo.
        modelo = self.env.ref("gz_clinica_whatsapp.contato_template_confirmacao")
        modelo.body = corpo

        Pendente = self.env["gz.clinica.contato.pendente"]
        Pendente.invalidate_model()
        linha = Pendente.search([("paciente_id", "=", self.paciente.id),
                                 ("motivo", "=", "confirmacao")])
        self.assertEqual(len(linha), 1)
        links = self.consulta.gz_links_agenda()
        texto = linha._gz_renderizar_whatsapp(corpo)
        self.assertTrue(texto.startswith("Olá, Rosa!"), texto)
        self.assertTrue(texto.endswith(
            "\nSalvar na agenda:\nGoogle: %s\niPhone/Outlook: %s"
            % (links["google"], links["ics"])), texto)

        # Links desligados: a linha sai, sem sobra.
        self.empresa.gz_agenda_links_paciente = False
        self.assertNotIn("\n", linha._gz_renderizar_whatsapp(corpo))
        self.empresa.gz_agenda_links_paciente = True

        # Em lote a campanha não conhece a consulta: a linha sai do texto
        # e a campanha nasce (antes: "Tire do texto: {link_agenda}").
        acao = linha.action_gz_whatsapp_lote()
        texto_lote = acao["context"]["default_texto"]
        self.assertNotIn("{link_agenda}", texto_lote)
        self.assertTrue(texto_lote.startswith("Olá, {nome}!"))
        assistente = self.env["gz.clinica.contato.whatsapp.wizard"] \
            .with_context(acao["context"]).create({})
        resultado = assistente.action_enviar()
        campanha = self.env["wl.campaign"].browse(resultado["res_id"])
        self.assertEqual(campanha.body, texto_lote)
        self.assertEqual(campanha.partner_ids, self.paciente)

    def test_lote_nao_engole_variavel_no_meio_da_frase(self):
        """Só a linha que é SÓ a variável sai; no meio da frase a
        conferência da campanha continua pedindo para tirar."""
        from odoo.addons.gz_clinica_whatsapp.models.contato_whatsapp import (
            _gz_texto_da_campanha)
        self.assertEqual(
            _gz_texto_da_campanha("Olá, {nome}!\n  {link_agenda}  \nAté."),
            "Olá, {nome}!\nAté.")
        self.assertEqual(_gz_texto_da_campanha("Dia {data}: {link_agenda}"),
                         "Dia {data}: {link_agenda}")
