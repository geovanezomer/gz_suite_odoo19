# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo B (avaliação de 11/11/2026): a fila do WhatsApp da clínica.

* **BUG-01** — a resposta "Confirmo/Remarcar" nunca chegava à consulta: o webhook comparava o
  remetente (só dígitos, `5548999990062`) por IGUALDADE com o celular gravado pela adesão
  (`+55 48 99999-0062`), e o reserva procurava os 8 últimos dígitos, que no texto gravado têm um
  hífen no meio. Pelo provedor Meta o `button_reply` nem chegava à clínica. Agora os donos do
  celular vêm do núcleo (`res.partner._gz_donos_do_celular`, a `chave_celular` da suíte) e as duas
  rotas usam a mesma interpretação; só vale consulta das últimas 12 h para a frente.
* **BUG-02** — lembrete "amanhã"/"confirma presença?" saía para consulta do mesmo dia, já atendida
  ou já passada. O despacho pula o lembrete ANTES da consulta quando ela não está mais agendada,
  quando já passou, ou (régua em dias) quando o dia dela não é mais o do texto; a rotina não cria o
  lembrete que já passou da metade do prazo.
* **BUG-04** — dentro da rotina o despacho grava a cada mensagem: a trava do teto e a linha da
  consulta não ficam presas pelo lote inteiro, e o que saiu não volta para a fila num rollback.
* **BUG-05** (Q15) — quem remarca recebe o lembrete e a pergunta de novo para o horário novo: a
  mensagem guarda o horário da consulta a que se refere.
* **DB-5** (Q10) — rotina diária apaga da fila o que já terminou há mais de 180 dias.

Vermelhos contra `7bd4b8a`.
"""
import hashlib
import hmac
import json
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tests.common import freeze_time

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_regua_correcoes import PROVEDOR, _provedor_falso, _ReguaT6Comum


class _LoteBComum(_ReguaT6Comum):

    @classmethod
    def _preparar_lote_b(cls):
        cls._preparar_regua()
        # Só as réguas deste teste: as semeadas (confirmação de agendamento etc.) ocupariam o lote.
        cls.Rule.search([]).write({"active": False})
        comum = {"company_id": cls.empresa.id, "trigger_mode": "agendado",
                 "anchor_field": "data_hora", "send_window_start": 8.0,
                 "send_window_end": 20.0, "requires_opt_in": False}
        cls.d1 = cls.Rule.create(dict(comum, name="D-1 (lote B)", offset_value=-1,
                                      offset_unit="days", body="Consulta *amanhã*: {data}"))
        cls.h2 = cls.Rule.create(dict(comum, name="H-2 (lote B)", offset_value=-2,
                                      offset_unit="hours", use_buttons=True,
                                      body="É *hoje* às {hora}. Confirma?"))

    def setUp(self):
        super().setUp()
        self.Msg.search([("state", "=", "queued")]).write({"state": "cancelled"})

    def _fila(self, regra, consulta, quando):
        return self.Msg.create({
            "rule_id": regra.id, "consulta_id": consulta.id,
            "partner_id": consulta.paciente_id.id, "phone": "5548999990061",
            "body": regra.body, "state": "queued", "scheduled_at": quando})

    def _despachar(self, quando_utc, contexto=None):
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor), freeze_time(quando_utc):
            self.Msg.with_context(**(contexto or {}))._cron_dispatch()
        self.env.invalidate_all()
        return provedor

    def _da_consulta(self, regra, consulta):
        return self.Msg.search([("rule_id", "=", regra.id), ("consulta_id", "=", consulta.id)])


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_b")
class TestLembreteForaDeHora(_LoteBComum, TransactionCase):
    """BUG-02. Horários em UTC; a filial está em Brasília (UTC-3)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_lote_b()

    def test_consulta_do_mesmo_dia_nao_recebe_amanha(self):
        """Marcada às 10h para as 16h do mesmo dia: nenhum "amanhã" sai; a H-2 sai às 14h."""
        with freeze_time("2030-03-15 13:00:00"):                 # 10h em Brasília
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 19, 0))  # 16h
            self.Msg._cron_enqueue()
        self._despachar("2030-03-15 13:10:00")
        self._despachar("2030-03-15 17:05:00")                   # 14h05: a hora da H-2
        self.assertFalse(self._da_consulta(self.d1, consulta).filtered(
            lambda m: m.state == "sent"), "o paciente leu 'amanhã' sobre a consulta de hoje")
        self.assertEqual(self._da_consulta(self.h2, consulta).state, "sent")

    def test_d1_retida_pela_janela_nao_sai_no_dia_da_consulta(self):
        """D-1 das 6h de ontem (fora da janela) não sai às 8h de hoje dizendo "amanhã"."""
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 13, 0))  # 10h
        msg = self._fila(self.d1, consulta, datetime(2030, 3, 14, 13, 0))
        self._despachar("2030-03-15 11:05:00")                   # 8h05 do dia da consulta
        self.assertEqual(msg.state, "skipped")
        self.assertIn("não é mais", msg.skip_reason)

    def test_consulta_ja_atendida_nao_recebe_lembrete_nem_pergunta(self):
        with freeze_time("2030-03-15 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 17, 0))  # 14h
        d1 = self._fila(self.d1, consulta, datetime(2030, 3, 14, 17, 0))
        h2 = self._fila(self.h2, consulta, datetime(2030, 3, 15, 15, 0))
        consulta = consulta.with_context(gz_recompute_interno=marca_do_servidor())
        for estado in ("sala_espera", "em_atendimento", "finalizada"):
            consulta._gz_mudar_estado(estado)
        provedor = self._despachar("2030-03-15 17:45:00")
        provedor.send_interactive_buttons.assert_not_called()
        provedor.send_text.assert_not_called()
        for msg in (d1, h2):
            self.assertEqual(msg.state, "skipped")
            self.assertIn("não está mais agendada", msg.skip_reason)

    def test_pergunta_depois_da_hora_da_consulta_nao_sai(self):
        """Consulta às 8h: a H-2 (6h) espera a janela das 8h — e não sai mais."""
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 11, 0))  # 8h
        msg = self._fila(self.h2, consulta, datetime(2030, 3, 15, 9, 0))
        self._despachar("2030-03-15 11:00:00")
        self.assertEqual(msg.state, "skipped")
        self.assertIn("já passou", msg.skip_reason)
        self.assertFalse(consulta.gz_confirmada, "nada foi perguntado: não fica 'aguardando'")

    def test_lembrete_na_vespera_continua_saindo(self):
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
        msg = self._fila(self.d1, consulta, datetime(2030, 3, 15, 13, 0))
        self._despachar("2030-03-15 13:00:00")
        self.assertEqual(msg.state, "sent")


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_b")
class TestRemarcarPerguntaDeNovo(_LoteBComum, TransactionCase):
    """BUG-05 (Q15)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_lote_b()

    def test_remarcou_recebe_lembrete_do_horario_novo(self):
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 12, 0))
        antigo = self._fila(self.d1, consulta, datetime(2030, 3, 14, 12, 0))
        antigo.write({"state": "sent", "sent_at": datetime(2030, 3, 14, 12, 0)})
        with freeze_time("2030-03-14 13:00:00"):
            consulta.gz_remarcar(datetime(2030, 3, 18, 12, 0))
            self.Msg._cron_enqueue()
        novo = self._da_consulta(self.d1, consulta).filtered(lambda m: m.state == "queued")
        self.assertEqual(len(novo), 1, "quem remarcou ficou sem o lembrete do horário novo")
        self.assertEqual(novo.scheduled_at, datetime(2030, 3, 17, 12, 0))
        self.assertEqual(antigo.state, "sent", "o lembrete que já saiu fica no histórico")

    def test_mesmo_horario_nao_duplica(self):
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 12, 0))
            self.Msg._cron_enqueue()
            self.Msg._cron_enqueue()
        self.assertEqual(len(self._da_consulta(self.d1, consulta)), 1)


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_b")
class TestDespachoGravaACadaMensagem(_LoteBComum, TransactionCase):
    """BUG-04: na rotina, o despacho grava depois de cada mensagem."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_lote_b()

    def test_commit_por_mensagem_na_rotina(self):
        with freeze_time("2030-03-10 12:00:00"):
            c1 = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
            c2 = self._nova_consulta(data_hora=datetime(2030, 3, 16, 14, 0))
        self._fila(self.d1, c1, datetime(2030, 3, 15, 13, 0))
        self._fila(self.d1, c2, datetime(2030, 3, 15, 13, 0))
        with patch.object(type(self.env["ir.cron"]), "_commit_progress",
                          autospec=True, return_value=999.0) as progresso:
            self._despachar("2030-03-15 14:00:00", contexto={"cron_id": 1})
        self.assertGreaterEqual(progresso.call_count, 2,
                                "o lote inteiro numa transação segura a trava do teto")

    def test_fora_da_rotina_nao_grava(self):
        with freeze_time("2030-03-10 12:00:00"):
            c1 = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
        self._fila(self.d1, c1, datetime(2030, 3, 15, 13, 0))
        with patch.object(type(self.env["ir.cron"]), "_commit_progress",
                          autospec=True) as progresso:
            self._despachar("2030-03-15 14:00:00")
        progresso.assert_not_called()


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_b")
class TestLimpezaDaFila(_LoteBComum, TransactionCase):
    """DB-5 (Q10): o que terminou há mais de 180 dias sai da fila."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_lote_b()

    def test_apaga_o_que_terminou_ha_mais_de_180_dias(self):
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
        agora = fields.Datetime.now()
        velho, recente = agora - timedelta(days=181), agora - timedelta(days=10)
        regras = self.Rule.create([dict(
            name="Limpeza %s" % i, company_id=self.empresa.id, trigger_mode="evento",
            trigger_estado="agendada", body="x", active=False) for i in range(8)])
        msgs = {}
        for regra, (estado, quando) in zip(regras, [
                ("sent", velho), ("skipped", velho), ("cancelled", velho), ("failed", velho),
                ("restrito", velho), ("queued", velho), ("sent", recente), ("skipped", recente)]):
            msgs[(estado, quando)] = self.Msg.create({
                "rule_id": regra.id, "consulta_id": consulta.id, "phone": "5548999990061",
                "body": "x", "state": estado, "scheduled_at": quando})
        self.Msg._cron_limpar_fila()
        sobrou = {k for k, m in msgs.items() if m.exists()}
        self.assertEqual(sobrou, {("queued", velho), ("sent", recente), ("skipped", recente)})

    def test_recall_antigo_fica_sem_o_texto_e_continua_trancando(self):
        """O recall enviado é a trava de "não repetir" (`_cron_recall_planos`): fica, sem o texto."""
        recall = self.env.ref("gz_clinica_whatsapp.rule_recall_tratamento")
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
        msg = self.Msg.create({
            "rule_id": recall.id, "consulta_id": consulta.id, "phone": "5548999990061",
            "body": "Faz tempo que não nos vemos, Fulano", "state": "sent",
            "scheduled_at": fields.Datetime.now() - timedelta(days=200)})
        self.Msg._cron_limpar_fila()
        self.assertTrue(msg.exists())
        self.assertFalse(msg.body)
        self.assertFalse(msg.phone)
        self.assertEqual(msg.state, "sent")

    def test_rotina_diaria_existe(self):
        rotina = self.env.ref("gz_clinica_whatsapp.cron_wa_limpar_fila")
        self.assertEqual((rotina.interval_number, rotina.interval_type), (1, "days"))
        self.assertTrue(rotina.active)


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_b")
class TestRespostaPeloCelularDoCadastro(_ReguaT6Comum, HttpCase):
    """BUG-01: o celular como a adesão grava (`+55 48 99999-0062`), pelas duas rotas."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()
        ICP = cls.env["ir.config_parameter"].sudo()
        ICP.set_param("wl.webhook_secret", "segredo-lote-b")
        ICP.set_param("wl.meta_app_secret", "segredo-meta-lote-b")
        cls.associado = cls.env["res.partner"].create({
            "name": "Associada Lote B", "is_paciente": True, "phone": "+55 48 99999-0062"})

    def _aguardando(self, **vals):
        consulta = self._nova_consulta(paciente=self.associado, **vals)
        consulta.write({"gz_confirmada": "aguardando", "gz_confirmada_canal": "whatsapp"})
        return consulta

    def _evolution(self, remetente, texto=None, botao=None):
        mensagem = {"conversation": texto} if texto else {
            "buttonsResponseMessage": {"selectedButtonId": botao, "selectedDisplayText": botao}}
        corpo = {"event": "messages.upsert", "data": {
            "key": {"remoteJid": "%s@s.whatsapp.net" % remetente, "fromMe": False},
            "message": mensagem}}
        resposta = self.url_open("/wl/webhook/evolution?token=segredo-lote-b",
                                 data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200)
        self.env.invalidate_all()

    def _meta(self, remetente, botao_id, titulo):
        corpo = json.dumps({"entry": [{"changes": [{"value": {"messages": [{
            "from": remetente, "type": "interactive",
            "interactive": {"type": "button_reply",
                            "button_reply": {"id": botao_id, "title": titulo}}}]}}]}]})
        assinatura = hmac.new(b"segredo-meta-lote-b", corpo.encode(), hashlib.sha256).hexdigest()
        resposta = self.url_open("/wl/webhook/meta", data=corpo, headers={
            "Content-Type": "application/json", "X-Hub-Signature-256": "sha256=" + assinatura})
        self.assertEqual(resposta.status_code, 200)
        self.env.invalidate_all()

    def test_confirmo_pela_evolution_com_o_celular_formatado(self):
        consulta = self._aguardando()
        self._evolution("5548999990062", texto="1")
        self.assertEqual(consulta.gz_confirmada, "confirmada")

    def test_remetente_sem_o_nono_digito(self):
        consulta = self._aguardando()
        self._evolution("554899990062", botao="gz_reschedule")
        self.assertEqual(consulta.gz_confirmada, "desmarcou")

    def test_botao_pela_meta_chega_a_consulta(self):
        consulta = self._aguardando()
        self._meta("5548999990062", "gz_confirm", "✅ Confirmo")
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "whatsapp")

    def test_consulta_de_ontem_nao_leva_a_resposta(self):
        ontem = self._aguardando()
        hoje = self._aguardando(data_hora=datetime(2030, 3, 20, 12, 0))
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = now() at time zone 'utc' - interval '1 day' "
            "WHERE id = %s", (ontem.id,))
        self.env.invalidate_all()
        self._evolution("5548999990062", texto="sim")
        self.assertEqual(hoje.gz_confirmada, "confirmada")
        self.assertEqual(ontem.gz_confirmada, "aguardando")

    def test_outro_numero_nao_confirma(self):
        consulta = self._aguardando()
        self._evolution("5548988887777", texto="1")
        self.assertEqual(consulta.gz_confirmada, "aguardando")
