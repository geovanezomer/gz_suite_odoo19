# -*- coding: utf-8 -*-
"""Correções da régua: confirmação, recall, janela local, opt-in e tipo
(tarefa T6 do upgrade clínico).

Os achados (parecer de UX, confirmados no código — decisão Q9):

* **Confirmação em dois campos.** O webhook da clínica gravava
  `wl_confirmacao`; o resto do sistema lia `gz_confirmada`. Agora o
  webhook e o envio com botões gravam o selo único, por
  `gz_marcar_confirmacao`.
* **Recall em toda consulta finalizada (A3).** A regra
  `rule_recall_tratamento` nasceu como evento "finalizada": o paciente
  recebia "faz tempo que não nos vemos" minutos depois de sair. E o cron
  de recall achava a regra pelo NOME (`ilike 'recall'`).
* **Janela em UTC (A5).** A ajuda dizia "hora local", o código comparava
  com a hora UTC: a regra "8h–20h" enviava das 5h às 17h.
* **Opt-in nunca ligado (A4).** Nenhum caminho do dia a dia marcava o
  consentimento; sem ele a régua pula o paciente. Agora há o toggle na
  ficha da consulta, e todo opt-in carimba data e origem.
* **Tipo de agendamento.** O filtro da regra tinha 3 dos 6 valores.

Rodar: --test-tags gz_up_t6
"""
import importlib.util
import json
import pathlib
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tests.common import freeze_time
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

FUSO = "America/Sao_Paulo"
PROVEDOR = "odoo.addons.gz_clinica_whatsapp.models.gz_whatsapp_message.get_provider"
MIGRACOES = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.1.20.0"


def _migracao(nome):
    spec = importlib.util.spec_from_file_location(
        "gz_wa_t6_%s" % nome.replace("-", "_").replace(".py", ""),
        MIGRACOES / nome)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _provedor_falso():
    provedor = MagicMock()
    provedor.send_text.return_value = {"provider_message_id": "t6-texto"}
    provedor.send_interactive_buttons.return_value = {
        "provider_message_id": "t6-botoes"}
    return provedor


class _ReguaT6Comum:
    """Fixtures da régua: empresa no fuso de Brasília, régua ligada, envio
    real (sem modo teste), sem teto e sem pausa entre envios."""

    @classmethod
    def _preparar_regua(cls):
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_clinica_wa.enabled", "True"),
                             ("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0"),
                             ("wl.send_delay_seconds", "0"),
                             # FW1: a régua descrita aqui é a do modo Normal do WhatsApp
                             ("gz_whatsapp.modo_envio", "normal")):
            ICP.set_param(chave, valor)
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dr. Régua T6", "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Régua T6", "is_paciente": True,
            "phone": "5548999990061"})
        cls.Msg = cls.env["gz.clinica.whatsapp.message"]
        cls.Rule = cls.env["gz.clinica.whatsapp.rule"]

    @classmethod
    def _nova_consulta(cls, data_hora=None, paciente=None, empresa=None,
                       profissional=None, **vals):
        empresa = empresa or cls.empresa
        return cls.env["gz.clinica.consulta"].create(dict({
            "paciente_id": (paciente or cls.paciente).id,
            "profissional_id": (profissional or cls.profissional).id,
            "company_id": empresa.id,
            # Longe no futuro: agendar no passado é recusado.
            "data_hora": data_hora or datetime(2030, 3, 15, 12, 0),
        }, **vals))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t6")
class TestReguaCorrecoes(_ReguaT6Comum, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()

    def setUp(self):
        super().setUp()
        # A fila é da base inteira: o que estiver pendente de outros
        # testes não pode ocupar o lote do despacho.
        self.Msg.search([("state", "=", "queued")]).write(
            {"state": "cancelled"})

    # ── auxiliares ───────────────────────────────────────────────────
    def _regra(self, **vals):
        return self.Rule.create(dict({
            "name": "Régua de teste T6",
            "company_id": self.empresa.id,
            "trigger_mode": "agendado",
            "anchor_field": "data_hora",
            "offset_value": -1,
            "offset_unit": "days",
            "send_window_start": 8.0,
            "send_window_end": 20.0,
            "requires_opt_in": False,
            "body": "Olá {primeiro_nome}, até amanhã.",
        }, **vals))

    def _mensagem(self, regra, consulta):
        return self.Msg.create({
            "rule_id": regra.id,
            "consulta_id": consulta.id,
            "partner_id": consulta.paciente_id.id,
            "phone": consulta.paciente_id.phone,
            "body": "lembrete T6",
            "scheduled_at": datetime(2030, 3, 1, 0, 0),
            "state": "queued",
        })

    def _despachar(self, quando_utc, provedor=None):
        provedor = provedor or _provedor_falso()
        with patch(PROVEDOR, return_value=provedor), freeze_time(quando_utc):
            self.Msg._cron_dispatch()
        self.env.invalidate_all()
        return provedor

    @staticmethod
    def _finalizar(consulta):
        consulta = consulta.with_context(gz_recompute_interno=marca_do_servidor())
        for estado in ("sala_espera", "em_atendimento", "finalizada"):
            consulta._gz_mudar_estado(estado)

    # ── A5: janela no fuso da filial da consulta ─────────────────────
    def test_janela_no_fuso_da_filial(self):
        """Vermelho nº 4: janela 8–20 é hora LOCAL. Às 06h locais (09h
        UTC) a mensagem espera; às 09h locais (12h UTC) sai."""
        regra = self._regra()
        consulta = self._nova_consulta()
        msg = self._mensagem(regra, consulta)

        self._despachar("2030-03-14 09:00:00")      # 06:00 em Brasília
        self.assertEqual(
            msg.state, "queued",
            "Às 6h da manhã a régua 8h–20h não pode mandar mensagem")

        self._despachar("2030-03-14 12:00:00")      # 09:00 em Brasília
        self.assertEqual(msg.state, "sent")

    def test_janela_usa_o_fuso_da_filial_da_consulta(self):
        """Cinco filiais: o que vale é o fuso da filial da CONSULTA, não o
        da empresa ativa nem o do servidor. Às 11h30 UTC são 08h30 em
        Brasília (dentro) e 07h30 em Manaus (fora)."""
        manaus = self.env["res.company"].create({"name": "Filial Manaus T6"})
        manaus.partner_id.tz = "America/Manaus"
        manaus.gz_validar_agenda_profissional = False
        prof_manaus = self.env["hr.employee"].create({
            "name": "Dra. Manaus T6", "company_id": manaus.id})
        regra = self._regra()
        msg_sul = self._mensagem(regra, self._nova_consulta())
        regra_manaus = self._regra(company_id=manaus.id)
        msg_manaus = self._mensagem(regra_manaus, self._nova_consulta(
            empresa=manaus, profissional=prof_manaus))

        self._despachar("2030-03-14 11:30:00")
        self.assertEqual(msg_sul.state, "sent")
        self.assertEqual(msg_manaus.state, "queued")

    # ── A3: recall só pela rotina ────────────────────────────────────
    def test_finalizar_nao_enfileira_recall(self):
        """Vermelho nº 3: finalizar a consulta não dispara "faz tempo que
        não nos vemos". O registro é noupdate: quem o corrige é a
        migração post-20, aplicada aqui como o upgrade faz."""
        recall = self.env.ref("gz_clinica_whatsapp.rule_recall_tratamento")
        _migracao("post-20-recall.py").migrate(self.env.cr, "19.0.1.19.0")
        self.env.invalidate_all()
        recall.active = True
        consulta = self._nova_consulta()
        self._finalizar(consulta)
        self.assertFalse(
            self.Msg.search([("rule_id", "=", recall.id),
                             ("consulta_id", "=", consulta.id)]),
            "A consulta acabou de ser finalizada e o paciente já recebeu o "
            "recall de tratamento parado")
        self.assertEqual(recall.trigger_mode, "cron")
        self.assertFalse(recall.trigger_estado)

    def test_regra_de_rotina_nunca_entra_pelo_evento(self):
        """Mesmo com um estado esquecido no registro, regra de rotina não
        é enfileirada pela mudança de estado da consulta."""
        rotina = self._regra(trigger_mode="cron", trigger_estado="finalizada")
        consulta = self._nova_consulta()
        self._finalizar(consulta)
        self.Msg._enqueue_for_consulta(consulta, rules=rotina)
        self.assertFalse(self.Msg.search([("rule_id", "=", rotina.id)]))

    def _cenario_recall(self):
        """Plano aprovado, paciente com opt-in e última consulta há 60 dias."""
        recall = self.env.ref("gz_clinica_whatsapp.rule_recall_tratamento")
        _migracao("post-20-recall.py").migrate(self.env.cr, "19.0.1.19.0")
        self.env.invalidate_all()
        recall.active = True
        paciente = self.env["res.partner"].create({
            "name": "Paciente Recall T6", "is_paciente": True,
            "phone": "5548999990062", "gz_wa_opt_in": True})
        # Data no passado e dia qualquer: escrita do sistema, não
        # agendamento (as duas válvulas da agenda).
        passada = self.env["gz.clinica.consulta"].with_context(
            gz_recompute_interno=marca_do_servidor(), gz_fechamento_ok=True).create({
                "paciente_id": paciente.id,
                "profissional_id": self.profissional.id,
                "company_id": self.empresa.id,
                "data_hora": fields.Datetime.now() - timedelta(days=60),
            })
        self._finalizar(passada)
        self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": paciente.id,
            "company_id": self.empresa.id,
            "estado": "aprovado",
        })
        # Uma régua qualquer com "recall" no nome: o cron antigo a pegava
        # pelo nome, no lugar da regra de verdade.
        isca = self._regra(name="Recall de campanha (não é a do plano)",
                           sequence=1)
        return recall, passada, isca

    def test_recall_acha_a_regra_pelo_xmlid(self):
        recall, passada, isca = self._cenario_recall()
        recall.name = "Plano de tratamento parado"
        self.Msg._cron_recall_planos()
        self.assertTrue(self.Msg.search([("rule_id", "=", recall.id),
                                         ("consulta_id", "=", passada.id),
                                         ("state", "=", "queued")]))
        self.assertFalse(self.Msg.search([("rule_id", "=", isca.id)]),
                         "O recall usou outra régua só porque o nome casava")

    def test_recall_desligado_nao_envia(self):
        recall, passada, isca = self._cenario_recall()
        recall.active = False
        self.Msg._cron_recall_planos()
        self.assertFalse(self.Msg.search(
            [("consulta_id", "=", passada.id),
             ("rule_id", "in", (recall | isca).ids)]))

    def test_recall_retoma_o_que_nunca_saiu(self):
        """A mensagem criada pelo defeito (evento "finalizada"), pulada por
        falta de opt-in, trancava o recall daquela consulta para sempre
        (UNIQUE regra × consulta). Nunca enviada, ela volta para a fila."""
        recall, passada, _isca = self._cenario_recall()
        antiga = self.Msg.create({
            "rule_id": recall.id, "consulta_id": passada.id,
            "partner_id": passada.paciente_id.id, "phone": "5548999990062",
            "body": "texto antigo", "state": "skipped",
            "skip_reason": "Paciente sem opt-in de lembrete",
            "scheduled_at": fields.Datetime.now() - timedelta(days=59)})
        self.Msg._cron_recall_planos()
        self.assertEqual(antiga.state, "queued")
        self.assertFalse(antiga.skip_reason)
        self.assertNotEqual(antiga.body, "texto antigo")

    def test_recall_ja_enviado_nao_repete(self):
        recall, passada, _isca = self._cenario_recall()
        enviada = self.Msg.create({
            "rule_id": recall.id, "consulta_id": passada.id,
            "partner_id": passada.paciente_id.id, "phone": "5548999990062",
            "body": "enviado", "state": "sent",
            "scheduled_at": fields.Datetime.now() - timedelta(days=5)})
        self.Msg._cron_recall_planos()
        self.assertEqual(enviada.state, "sent")
        self.assertEqual(self.Msg.search_count(
            [("rule_id", "=", recall.id), ("consulta_id", "=", passada.id)]), 1)

    # ── confirmação pelo envio com botões ────────────────────────────
    def test_envio_com_botoes_pede_confirmacao_no_selo_unico(self):
        regra = self._regra(use_buttons=True, send_window_start=0.0,
                            send_window_end=24.0)
        consulta = self._nova_consulta()
        msg = self._mensagem(regra, consulta)
        provedor = self._despachar("2030-03-14 15:00:00")
        self.assertEqual(msg.state, "sent")
        self.assertTrue(provedor.send_interactive_buttons.called)
        self.assertEqual(consulta.gz_confirmada, "aguardando")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")

    def test_envio_com_botoes_nao_desfaz_quem_ja_confirmou(self):
        regra = self._regra(use_buttons=True, send_window_start=0.0,
                            send_window_end=24.0)
        consulta = self._nova_consulta()
        consulta.write({"gz_confirmada": "confirmada",
                        "gz_confirmada_canal": "telefone"})
        self._mensagem(regra, consulta)
        self._despachar("2030-03-14 15:00:00")
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "telefone")

    # ── A4: opt-in com data e origem ─────────────────────────────────
    def test_opt_in_carimba_data_e_origem(self):
        """Vermelho nº 5: marcar o consentimento registra QUANDO e COMO."""
        paciente = self.env["res.partner"].create(
            {"name": "Opt-in T6", "is_paciente": True})
        with freeze_time("2030-01-10 14:00:00"):
            paciente.write({"gz_wa_opt_in": True})
        self.assertEqual(paciente.gz_wa_opt_in_date,
                         datetime(2030, 1, 10, 14, 0))
        self.assertTrue(paciente.gz_wa_opt_in_source)

    def test_opt_in_respeita_origem_informada_e_nao_recarimba(self):
        paciente = self.env["res.partner"].create(
            {"name": "Opt-in Origem T6", "is_paciente": True})
        with freeze_time("2030-01-10 14:00:00"):
            paciente.write({"gz_wa_opt_in": True,
                            "gz_wa_opt_in_source": "autocheckin"})
        with freeze_time("2030-02-01 10:00:00"):
            paciente.write({"gz_wa_opt_in": True})
        self.assertEqual(paciente.gz_wa_opt_in_source, "autocheckin")
        self.assertEqual(paciente.gz_wa_opt_in_date,
                         datetime(2030, 1, 10, 14, 0),
                         "Gravar de novo o mesmo consentimento não muda a data")

    def test_opt_in_na_criacao_tambem_carimba(self):
        paciente = self.env["res.partner"].create({
            "name": "Opt-in Criação T6", "is_paciente": True,
            "gz_wa_opt_in": True})
        self.assertTrue(paciente.gz_wa_opt_in_date)
        self.assertTrue(paciente.gz_wa_opt_in_source)

    def test_toggle_da_consulta_marca_o_paciente(self):
        """A recepção capta o consentimento na ficha da consulta."""
        paciente = self.env["res.partner"].create(
            {"name": "Opt-in Ficha T6", "is_paciente": True})
        consulta = self._nova_consulta(paciente=paciente)
        self.assertFalse(consulta.gz_wa_opt_in_paciente)
        consulta.gz_wa_opt_in_paciente = True
        self.assertTrue(paciente.gz_wa_opt_in)
        self.assertEqual(paciente.gz_wa_opt_in_source, "Ficha da consulta")
        self.assertTrue(paciente.gz_wa_opt_in_date)

    # ── tipo de agendamento ──────────────────────────────────────────
    def test_regra_aceita_filtro_teleatendimento(self):
        """Vermelho nº 7: o filtro da regra conhece os 6 tipos."""
        regra = self._regra(tipo_visita="teleatendimento")
        tele = self._nova_consulta(tipo_visita="teleatendimento")
        presencial = self._nova_consulta(
            data_hora=datetime(2030, 3, 15, 14, 0), tipo_visita="consulta")
        self.assertTrue(regra._matches_consulta(tele)[0])
        self.assertFalse(regra._matches_consulta(presencial)[0])
        self.assertEqual(
            self.Rule._fields["tipo_visita"].selection,
            self.env["gz.clinica.consulta"]._fields["tipo_visita"].selection,
            "O filtro da régua e a consulta usam a mesma lista de tipos")

    # ── migrações (19.0.1.20.0) ──────────────────────────────────────
    def test_migracao_post10_leva_wl_confirmacao_ao_selo_unico(self):
        """`wl_confirmacao` → `gz_confirmada` (canal WhatsApp), só onde o
        selo ainda está vazio. Roda antes de o Odoo derrubar a coluna."""
        cr = self.env.cr
        cr.execute("ALTER TABLE gz_clinica_consulta "
                   "ADD COLUMN IF NOT EXISTS wl_confirmacao varchar")
        casos = {}
        for i, wl in enumerate(("pendente", "confirmada", "recusada",
                                "nao_solicitada", "recusada")):
            casos[i] = self._nova_consulta(
                data_hora=datetime(2030, 5, 6 + i, 12, 0))
            cr.execute("UPDATE gz_clinica_consulta SET wl_confirmacao = %s "
                       "WHERE id = %s", (wl, casos[i].id))
        # Já confirmada por outro canal: a migração não sobrescreve.
        cr.execute("UPDATE gz_clinica_consulta SET gz_confirmada = 'confirmada', "
                   "gz_confirmada_canal = 'telefone' WHERE id = %s",
                   (casos[4].id,))
        _migracao("post-10-confirmacao.py").migrate(cr, "19.0.1.19.0")
        self.env.invalidate_all()
        esperado = {0: ("aguardando", "whatsapp"), 1: ("confirmada", "whatsapp"),
                    2: ("desmarcou", "whatsapp"), 3: (False, False),
                    4: ("confirmada", "telefone")}
        for i, (situacao, canal) in esperado.items():
            self.assertEqual(
                (casos[i].gz_confirmada, casos[i].gz_confirmada_canal),
                (situacao, canal), "caso %s" % i)

    def test_migracao_post20_regua_de_recall_vira_rotina(self):
        recall = self.env.ref("gz_clinica_whatsapp.rule_recall_tratamento")
        # Como estava na v83: evento "finalizada" e mensagens na fila.
        self.env.cr.execute(
            "UPDATE gz_clinica_whatsapp_rule SET trigger_mode = 'evento', "
            "trigger_estado = 'finalizada' WHERE id = %s", (recall.id,))
        consulta = self._nova_consulta()
        na_fila = self._mensagem(recall, consulta)
        outra = self._nova_consulta(data_hora=datetime(2030, 3, 15, 15, 0))
        ja_saiu = self._mensagem(recall, outra)
        ja_saiu.state = "sent"
        _migracao("post-20-recall.py").migrate(self.env.cr, "19.0.1.19.0")
        self.env.invalidate_all()
        self.assertEqual(recall.trigger_mode, "cron")
        self.assertFalse(recall.trigger_estado)
        self.assertEqual(
            na_fila.state, "cancelled",
            "Recall enfileirado pelo defeito não pode sair depois do upgrade")
        self.assertEqual(ja_saiu.state, "sent", "O histórico fica")

    def test_reguas_semeadas_nascem_com_janela_local(self):
        """Instalação nova: o arquivo de dados semeia 8h–20h (hora local).

        Lê o XML (e não o banco): o registro é noupdate, então num banco que
        já passou pela 19.0.1.20.0 quem corrige é a post-30, testada abaixo."""
        from lxml import etree
        arq = MIGRACOES.parent.parent / "data" / "rule_demo_data.xml"
        arvore = etree.parse(str(arq))
        for xmlid in ("rule_lembrete_d1", "rule_confirmacao_h2"):
            registro = arvore.find(".//record[@id='%s']" % xmlid)
            janela = tuple(
                float(registro.find("field[@name='%s']" % campo).text)
                for campo in ("send_window_start", "send_window_end"))
            self.assertEqual(
                janela, (8.0, 20.0),
                "%s: a janela é hora local; 11–23 era o equivalente UTC" % xmlid)

    def test_migracao_post30_janela_de_fabrica_vira_hora_local(self):
        """11–23 de fábrica (pensado em UTC) vira 8–20; ajuste da clínica fica."""
        d1 = self.env.ref("gz_clinica_whatsapp.rule_lembrete_d1")
        h2 = self.env.ref("gz_clinica_whatsapp.rule_confirmacao_h2")
        self.env.cr.execute(
            "UPDATE gz_clinica_whatsapp_rule SET send_window_start = 11.0, "
            "send_window_end = 23.0 WHERE id = %s", (d1.id,))
        self.env.cr.execute(
            "UPDATE gz_clinica_whatsapp_rule SET send_window_start = 9.0, "
            "send_window_end = 18.0 WHERE id = %s", (h2.id,))
        _migracao("post-30-janela_local.py").migrate(self.env.cr, "19.0.1.19.0")
        self.env.invalidate_all()
        self.assertEqual((d1.send_window_start, d1.send_window_end), (8.0, 20.0))
        self.assertEqual((h2.send_window_start, h2.send_window_end), (9.0, 18.0),
                         "Janela ajustada pela clínica não é tocada")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t6")
class TestWebhookConfirmacao(_ReguaT6Comum, HttpCase):
    """O webhook da clínica grava o selo único (rota: HttpCase)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()
        cls.env["ir.config_parameter"].sudo().set_param(
            "wl.webhook_secret", "segredo-t6")

    def _responder(self, texto=None, botao=None):
        mensagem = {"conversation": texto} if texto else {
            "buttonsResponseMessage": {"selectedButtonId": botao,
                                       "selectedDisplayText": botao}}
        corpo = {"event": "messages.upsert", "data": {
            "key": {"remoteJid": "%s@s.whatsapp.net" % self.paciente.phone,
                    "fromMe": False},
            "message": mensagem}}
        resposta = self.url_open(
            "/wl/webhook/evolution?token=segredo-t6",
            data=json.dumps(corpo),
            headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200)
        self.env.invalidate_all()

    def _aguardando(self, **vals):
        consulta = self._nova_consulta(**vals)
        # Como o envio com botões deixa a consulta (sem passar pelo método,
        # para o teste valer também contra o código antigo).
        consulta.write({"gz_confirmada": "aguardando",
                        "gz_confirmada_canal": "whatsapp"})
        return consulta

    def test_sim_no_webhook_confirma_pelo_whatsapp(self):
        """Vermelho nº 1: "SIM" grava `gz_confirmada='confirmada'` e canal
        WhatsApp — o campo que a recepção, o portal e o app leem."""
        consulta = self._aguardando()
        self._responder(texto="SIM")
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")
        self.assertTrue(consulta.gz_confirmada_em)

    def test_botao_remarcar_avisa_que_nao_vem(self):
        consulta = self._aguardando()
        self._responder(botao="gz_reschedule")
        self.assertEqual(consulta.gz_confirmada, "desmarcou")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")

    def test_resposta_vale_para_a_consulta_mais_proxima(self):
        depois = self._aguardando(data_hora=datetime(2030, 3, 20, 12, 0))
        antes = self._aguardando(data_hora=datetime(2030, 3, 16, 12, 0))
        self._responder(texto="confirmo")
        self.assertEqual(antes.gz_confirmada, "confirmada")
        self.assertEqual(depois.gz_confirmada, "aguardando")
