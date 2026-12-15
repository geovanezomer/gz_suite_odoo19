# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): o modo restrito do WhatsApp na camada comum de envio.

O número da Convsul estava sendo bloqueado pelo volume. Decisão do dono: um interruptor nas
Configurações; no modo RESTRITO só saem o código de validação e os envios manuais. Estes testes
falhariam contra o código anterior: a chave não existia (padrão), `send_text_safe` sempre ia ao
provedor, o provedor não conferia nada, a campanha agendada saía e os crons tinham `active` no XML
(o -u religava a rotina que o dono desligou).
"""
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import convert_file

# Só o que já existia antes do FW1 no import do arquivo (o vermelho roda contra a base); o resto,
# em texto ou importado no teste.
from odoo.addons.whatsapp_mkt.models.wl_provider import (
    EvolutionProvider, MetaProvider, WlProviderError, send_text_safe)

PARAM_MODO_ENVIO = "gz_whatsapp.modo_envio"
MODO_NORMAL, MODO_RESTRITO, STATUS_RESTRITO = "normal", "restrito", "restrito"
CTX_MANUAL, CTX_CODIGO = "gz_wa_manual", "gz_wa_codigo"

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
PROVEDOR_CAMPANHA = "odoo.addons.whatsapp_mkt.models.wl_campaign.get_provider"


class _Base(TransactionCase):

    def setUp(self):
        super().setUp()
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("wl.test_mode", "False")
        self.ICP.set_param("wl.max_per_hour", "0")
        self.ICP.set_param("wl.evolution_url", "http://evolution.invalid")
        self.ICP.set_param("wl.evolution_key", "chave")
        self.ICP.set_param("wl.evolution_instance", "convsul")

    def _modo(self, modo):
        self.ICP.set_param(PARAM_MODO_ENVIO, modo)


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw1")
class TestFw1Configuracao(_Base):

    def test_padrao_apos_instalacao_e_restrito(self):
        """A atualização do módulo deixou a chave em "restrito" (decisão do dono)."""
        self.assertEqual(self.ICP.get_param(PARAM_MODO_ENVIO), MODO_RESTRITO)

    def test_garantir_padrao_so_grava_se_ausente(self):
        self._modo(MODO_NORMAL)
        self.env["wl.modo.envio"]._wl_garantir_padrao()
        self.assertEqual(self.ICP.get_param(PARAM_MODO_ENVIO), MODO_NORMAL)
        self.ICP.search([("key", "=", PARAM_MODO_ENVIO)]).unlink()
        self.env["wl.modo.envio"]._wl_garantir_padrao()
        self.assertEqual(self.ICP.get_param(PARAM_MODO_ENVIO), MODO_RESTRITO)

    def test_ausente_ou_invalido_vale_restrito(self):
        from odoo.addons.whatsapp_mkt.models.wl_provider import modo_envio
        self.ICP.search([("key", "=", PARAM_MODO_ENVIO)]).unlink()
        self.assertEqual(modo_envio(self.env), MODO_RESTRITO)
        self._modo("qualquer")
        self.assertEqual(modo_envio(self.env), MODO_RESTRITO)

    def test_configuracao_persiste(self):
        Config = self.env["res.config.settings"]
        Config.create({"gz_whatsapp_modo_envio": MODO_NORMAL}).execute()
        self.assertEqual(self.ICP.get_param(PARAM_MODO_ENVIO), MODO_NORMAL)
        self.assertEqual(Config.create({}).gz_whatsapp_modo_envio, MODO_NORMAL)
        Config.create({"gz_whatsapp_modo_envio": MODO_RESTRITO}).execute()
        self.assertEqual(self.ICP.get_param(PARAM_MODO_ENVIO), MODO_RESTRITO)
        self.assertEqual(Config.create({}).gz_whatsapp_modo_envio, MODO_RESTRITO)


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw1")
class TestFw1SendTextSafe(_Base):

    def test_restrito_nao_chama_o_provedor_nem_gasta_o_teto(self):
        self._modo(MODO_RESTRITO)
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env, "+5548999990101", "lembrete", source="fw1_auto")
        self.assertEqual(res["status"], STATUS_RESTRITO)
        provedor.send_text.assert_not_called()
        self.assertFalse(self.env["wl.send.log"].search([("source", "=", "fw1_auto")]))

    def test_codigo_e_manual_saem_no_restrito(self):
        self._modo(MODO_RESTRITO)
        for argumentos in ({"codigo": True}, {"manual": True}):
            provedor = MagicMock()
            with patch(PROVEDOR, return_value=provedor) as fabrica:
                res = send_text_safe(self.env, "+5548999990102", "123456", source="fw1_ok",
                                     **argumentos)
            self.assertEqual(res["status"], "sent", argumentos)
            provedor.send_text.assert_called_once()
            # o provedor é LIBERADO por argumento do servidor (a última barreira deixa passar)
            self.assertTrue(fabrica.call_args.kwargs.get("liberado"))

    def test_marca_no_contexto_vale_como_manual(self):
        self._modo(MODO_RESTRITO)
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env(context=dict(self.env.context, **{CTX_MANUAL: True})),
                                 "+5548999990103", "oi", source="fw1_ctx")
        self.assertEqual(res["status"], "sent")

    def test_marca_forjada_por_portal_nao_vale(self):
        """Segurança FW1-I1: a marca vem do contexto, que o cliente controla no `call_kw`; para
        usuário que não é interno ela não vale — nem no `send_text_safe`, nem no provedor."""
        self._modo(MODO_RESTRITO)
        portal = self.env["res.users"].create({
            "name": "Portal FW1", "login": "portal_fw1",
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        forjado = self.env(user=portal, context=dict(self.env.context, **{
            CTX_MANUAL: True, CTX_CODIGO: True}))
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(forjado, "+5548999990109", "spam", source="fw1_portal")
        self.assertEqual(res["status"], STATUS_RESTRITO)
        provedor.send_text.assert_not_called()
        with patch("requests.post") as postar:
            with self.assertRaisesRegex(WlProviderError, "modo restrito"):
                EvolutionProvider(forjado).send_text("5548999990109", "spam")
        postar.assert_not_called()

    def test_codigo_continua_respeitando_o_teto(self):
        self._modo(MODO_RESTRITO)
        self.ICP.set_param("wl.max_per_hour", "1")
        self.env["wl.rate.limiter"].consume_budget(1, source="ocupa")
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env, "+5548999990104", "123456", source="fw1_teto",
                                 codigo=True)
        self.assertEqual(res["status"], "rate_limited")
        provedor.send_text.assert_not_called()

    def test_normal_envia_como_antes(self):
        self._modo(MODO_NORMAL)
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env, "+5548999990105", "oi", source="fw1_normal")
        self.assertEqual(res["status"], "sent")
        provedor.send_text.assert_called_once()


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw1")
class TestFw1Provedor(_Base):
    """A última barreira: quem chama o provedor direto, sem marca, não envia no restrito."""

    def _resposta(self):
        resposta = MagicMock(status_code=201, content=b"{}")
        resposta.json.return_value = {"key": {"id": "X"}}
        return resposta

    def test_evolution_recusa_sem_marca(self):
        self._modo(MODO_RESTRITO)
        with patch("requests.post", return_value=self._resposta()) as postar:
            with self.assertRaisesRegex(WlProviderError, "modo restrito"):
                EvolutionProvider(self.env).send_text("5548999990106", "automático")
        postar.assert_not_called()

    def test_meta_recusa_sem_marca(self):
        self._modo(MODO_RESTRITO)
        with patch("requests.post", return_value=self._resposta()) as postar:
            with self.assertRaisesRegex(WlProviderError, "modo restrito"):
                MetaProvider(self.env).send_text("5548999990107", "automático")
        postar.assert_not_called()

    def test_evolution_envia_com_marca_ou_no_normal(self):
        self._modo(MODO_RESTRITO)
        marcado = self.env(context=dict(self.env.context, **{CTX_CODIGO: True}))
        with patch("requests.post", return_value=self._resposta()) as postar:
            EvolutionProvider(marcado).send_text("5548999990108", "123456")
        postar.assert_called_once()
        self._modo(MODO_NORMAL)
        with patch("requests.post", return_value=self._resposta()) as postar:
            EvolutionProvider(self.env).send_text("5548999990108", "oi")
        postar.assert_called_once()


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw1")
class TestFw1Campanha(_Base):

    def _campanha(self):
        campanha = self.env["wl.campaign"].create({
            "name": "FW1", "body": "Promoção", "recipient_type": "system",
            "state": "scheduled", "scheduled_date": "2026-01-01 08:00:00"})
        self.env["wl.campaign.recipient"].create([
            {"campaign_id": campanha.id, "phone": "55489999901%02d" % i, "state": "pending"}
            for i in range(3)])
        return campanha

    def test_campanha_agendada_no_restrito_encerra_sem_enviar(self):
        self._modo(MODO_RESTRITO)
        campanha = self._campanha()
        provedor = MagicMock()
        with patch(PROVEDOR_CAMPANHA, return_value=provedor), \
                patch.object(type(campanha), "_prepare_recipients", lambda self: None):
            self.env["wl.campaign"]._cron_process_scheduled()
        provedor.send_text.assert_not_called()
        self.assertEqual(campanha.state, "sent")
        self.assertEqual(set(campanha.recipient_result_ids.mapped("state")), {"restrito"})
        # voltar ao Normal NÃO solta o retido
        self._modo(MODO_NORMAL)
        with patch(PROVEDOR_CAMPANHA, return_value=provedor):
            self.env["wl.campaign"]._cron_process_scheduled()
        provedor.send_text.assert_not_called()
        self.assertEqual(set(campanha.recipient_result_ids.mapped("state")), {"restrito"})

    def test_enviar_agora_no_restrito_recusa(self):
        self._modo(MODO_RESTRITO)
        campanha = self._campanha()
        with self.assertRaises(UserError):
            campanha.action_send_now()

    def test_teste_da_campanha_e_manual(self):
        self._modo(MODO_RESTRITO)
        self.ICP.set_param("wl.test_phone", "5548999990199")
        campanha = self._campanha()
        provedor = MagicMock()
        with patch(PROVEDOR_CAMPANHA, return_value=provedor) as fabrica:
            campanha.action_send_test()
        provedor.send_text.assert_called_once()
        self.assertTrue(fabrica.call_args.kwargs.get("liberado"))


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw1")
class TestFw1CronsNaoReligam(TransactionCase):
    """Requisito do coordenador (22/10/2026): em produção as rotinas foram desligadas e o -u do
    pacote não pode religá-las. Recarregar o XML como no -u (modo update, sem noupdate) mantém a
    rotina desligada — com `active` no XML, voltava a True."""

    ARQUIVOS = ("data/cron_jobs.xml", "data/wl_sequence_cron.xml")
    CRONS = ("cron_wl_process_scheduled_campaigns", "cron_wl_sync_group_counts",
             "cron_wl_gc_send_log", "cron_wl_sequence_auto_enroll",
             "cron_wl_sequence_process_enrollments")

    def test_update_nao_religa(self):
        crons = self.env["ir.cron"]
        for xmlid in self.CRONS:
            crons |= self.env.ref("whatsapp_mkt.%s" % xmlid)
        crons.write({"active": False})
        for arquivo in self.ARQUIVOS:
            convert_file(self.env, "whatsapp_mkt", arquivo, {}, mode="update", noupdate=False)
        crons.invalidate_recordset()
        self.assertEqual(crons.mapped("active"), [False] * len(self.CRONS))
