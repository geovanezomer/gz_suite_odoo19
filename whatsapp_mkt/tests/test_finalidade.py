# -*- coding: utf-8 -*-
"""Processo × marketing: finalidade="processo" passa por cima do opt-out, CANCELAR/REMOVER deixam
de ser saída, gancho de opt-out e migração das palavras (decisao_admin §1.1 D4, §3: F3/D4, D4/A7,
D4'). Dona: AD1W (onda a1).

Decisão do dono (D4, 15/10/2026): "Separar processo de marketing". Quem respondeu SAIR/PARAR não
recebe mais divulgação, mas continua recebendo as mensagens do pedido que ele mesmo começou
(o código pedido na tela, o termo, a aprovação). "Cancelar" e "remover" deixam de descadastrar:
são palavras comuns na conversa de um pedido ("quero cancelar", "remover meu filho") e viravam
opt-out global sem ninguém saber.

Vermelhos (falham no código de `adesao_w0`): test_processo_ignora_optout_de_marketing,
test_cancelar_e_remover_nao_sao_saida, test_migracao_tira_cancelar_e_remover,
test_opt_out_chama_gancho. Os demais são guardas (passam antes e depois).
"""
import importlib.util
import pathlib
from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.whatsapp_mkt.controllers.wl_webhook import WlWebhookController
from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.7.10.0"
            / "post-10-palavras.py")
RESPOSTA_ANTIGA = ("Você não receberá mais mensagens nossas. Para voltar a receber, entre em "
                   "contato conosco.")
RESPOSTA_NOVA = ("Você não receberá mais mensagens de divulgação. Avisos de um pedido ou "
                 "atendimento que você já começou continuam chegando.")


def _migracao():
    spec = importlib.util.spec_from_file_location("wl_ad1w_post_10_palavras", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1w")
class TestFinalidade(TransactionCase):
    """Testes da tarefa AD1W."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.ICP = self.env["ir.config_parameter"].sudo()
        # Envio real (sem desvio), sem teto; palavras e resposta no padrão do código.
        self.ICP.set_param("wl.test_mode", "False")
        self.ICP.set_param("wl.max_per_hour", "0")
        self.ICP.search([("key", "in", ("wl.opt_out_keywords",
                                        "wl.opt_out_auto_reply"))]).unlink()
        self.Consent = self.env["wl.consent"]

    def _saida(self, texto):
        return WlWebhookController._e_pedido_de_saida(self.env, texto)

    # ── send_text_safe(finalidade=) ─────────────────────────────────────────

    def test_processo_ignora_optout_de_marketing(self):
        """Opt-out de divulgação não bloqueia a mensagem do processo — e só o opt-out muda."""
        fone = "+5548999881001"
        self.Consent.set_state(fone, "opted_out", source="Palavra-chave no WhatsApp")
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env, fone, "seu código", source="ad1w_proc",
                                 finalidade="processo")
            self.assertEqual(res["status"], "sent")
            self.assertTrue(res.get("optout"),
                            "o chamador precisa saber que passou por cima de um opt-out")
            self.assertEqual(provedor.send_text.call_count, 1)
            self.assertEqual(provedor.send_text.call_args[0][0], "5548999881001")
            # o teto e o registro de quem consumiu continuam valendo
            self.assertEqual(sum(self.env["wl.send.log"].search(
                [("source", "=", "ad1w_proc")]).mapped("count")), 1)

            # sem opt-out, processo não ganha a marca
            res = send_text_safe(self.env, "+5548999881002", "oi", source="ad1w_proc",
                                 finalidade="processo")
            self.assertEqual(res["status"], "sent")
            self.assertNotIn("optout", res)

            # "geral" explícito é o comportamento de sempre: bloqueia antes de gastar teto
            res = send_text_safe(self.env, fone, "promoção", source="ad1w_geral",
                                 finalidade="geral")
            self.assertEqual(res["status"], "opted_out")
            self.assertFalse(self.env["wl.send.log"].search([("source", "=", "ad1w_geral")]))
            self.assertEqual(provedor.send_text.call_count, 2)

            # teto cheio adia também o processo (o número é um só)
            self.ICP.set_param("wl.max_per_hour", "1")
            res = send_text_safe(self.env, fone, "lembrete", source="ad1w_teto",
                                 finalidade="processo")
            self.assertEqual(res["status"], "rate_limited")
            self.assertTrue(res.get("optout"))
            self.ICP.set_param("wl.max_per_hour", "0")

            # modo teste desvia também o processo
            self.ICP.set_param("wl.test_mode", "True")
            self.ICP.set_param("wl.test_phone", "+5548999880000")
            res = send_text_safe(self.env, fone, "aprovado", source="ad1w_teste",
                                 finalidade="processo")
            self.assertEqual(res["status"], "sent")
            self.assertTrue(res.get("test_mode"))
            self.assertEqual(provedor.send_text.call_args[0][0], "5548999880000")

        # finalidade desconhecida é erro de programação: não vira "geral" em silêncio
        with self.assertRaisesRegex(ValueError, "finalidade"):
            send_text_safe(self.env, fone, "oi", source="ad1w", finalidade="processos")

    def test_geral_continua_bloqueado(self):
        """Guarda: quem não diz a finalidade (campanha, régua clínica, RH) segue bloqueado."""
        fone = "+5548999881003"
        self.Consent.set_state(fone, "opted_out", source="teste")
        provedor = MagicMock()
        with patch(PROVEDOR, return_value=provedor):
            res = send_text_safe(self.env, fone, "oi", source="ad1w_padrao")
        self.assertEqual(res["status"], "opted_out")
        self.assertNotIn("optout", res)
        provedor.send_text.assert_not_called()
        self.assertFalse(self.env["wl.send.log"].search([("source", "=", "ad1w_padrao")]))

    # ── palavras de saída ───────────────────────────────────────────────────

    def test_cancelar_e_remover_nao_sao_saida(self):
        """F3: "quero cancelar" e "remover meu filho" são do pedido, não da lista (padrão do código)."""
        for texto in ("CANCELAR", "cancelar", "quero cancelar", "por favor cancelar",
                      "cancelar o pedido", "REMOVER", "remover meu filho",
                      "me remover dessa lista"):
            self.assertFalse(self._saida(texto), repr(texto))
        # O padrão da tela de Configurações é o mesmo do webhook (eram dois, diferentes).
        valores = self.env["res.config.settings"].default_get(["wl_opt_out_keywords"])
        padrao = [p.strip().upper() for p in valores["wl_opt_out_keywords"].split(",")]
        self.assertEqual(set(padrao), {"PARAR", "SAIR", "STOP", "UNSUBSCRIBE", "DESCADASTRAR"})
        for palavra in padrao:
            self.assertTrue(self._saida(palavra), palavra)

    def test_sair_continua_saida(self):
        """Guarda: SAIR, PARAR, STOP, UNSUBSCRIBE e DESCADASTRAR continuam descadastrando."""
        for texto in ("SAIR", "sair", "Sair por favor", "PARAR", "quero parar", "parar!",
                      "STOP", "unsubscribe", "descadastrar"):
            self.assertTrue(self._saida(texto), repr(texto))

    # ── gancho de opt-out ───────────────────────────────────────────────────

    def test_opt_out_chama_gancho(self):
        """D4': quem PASSA a opt-out avisa os interessados (o autoatendimento avisa a recepção)."""
        Classe = type(self.Consent)
        gancho = MagicMock(return_value=None)
        with patch.object(Classe, "_wl_apos_opt_out", gancho, create=True):
            self.Consent.set_state("(48) 99988-1004", "opted_out", source="Palavra-chave")
            gancho.assert_called_once_with("5548999881004", "Palavra-chave")

            # já estava fora: não avisa de novo
            self.Consent.set_state("5548999881004", "opted_out", source="de novo")
            self.assertEqual(gancho.call_count, 1)

            # opt-in não chama; voltar a opt-out depois de um opt-in chama
            self.Consent.set_state("5548999881005", "opted_in", source="cadastro")
            self.assertEqual(gancho.call_count, 1)
            self.Consent.set_state("5548999881005", "opted_out", source="SAIR")
            self.assertEqual(gancho.call_count, 2)
            gancho.assert_called_with("5548999881005", "SAIR")

            # o webhook (palavra-chave recebida) passa pelo mesmo ponto
            with patch(PROVEDOR, return_value=MagicMock()):
                WlWebhookController()._register_opt_out(self.env, "5548999881006")
            self.assertEqual(gancho.call_count, 3)
            gancho.assert_called_with("5548999881006", "Palavra-chave no WhatsApp")
        self.assertTrue(self.Consent.is_blocked("5548999881006"))

    def test_gancho_que_falha_nao_impede_opt_out(self):
        """Guarda: o pedido de saída é obrigação; erro de quem escuta não o desfaz."""
        Classe = type(self.Consent)
        gancho = MagicMock(side_effect=RuntimeError("falha de quem escuta"))
        # o erro vai para o log (ERROR, com a pilha); aqui é o esperado
        with patch.object(Classe, "_wl_apos_opt_out", gancho, create=True), \
                mute_logger("odoo.addons.whatsapp_mkt.models.wl_consent"):
            rec = self.Consent.set_state("5548999881007", "opted_out", source="SAIR")
        self.assertTrue(rec)
        self.assertTrue(self.Consent.is_blocked("5548999881007"))

    # ── migração 19.0.7.10.0 ────────────────────────────────────────────────

    def test_migracao_tira_cancelar_e_remover(self):
        """Tira CANCELAR e REMOVER do valor gravado, mantém as demais; resposta antiga vira a nova."""
        self.ICP.set_param("wl.opt_out_keywords", "PARAR,SAIR,CANCELAR,STOP,REMOVER,CHEGA")
        self.ICP.set_param("wl.opt_out_auto_reply", RESPOSTA_ANTIGA)
        migracao = _migracao()
        migracao.migrate(self.env.cr, "19.0.7.9.0")
        self.assertEqual(self.ICP.get_param("wl.opt_out_keywords"), "PARAR,SAIR,STOP,CHEGA")
        self.assertEqual(self.ICP.get_param("wl.opt_out_auto_reply"), RESPOSTA_NOVA)
        self.assertTrue(self._saida("chega"))
        self.assertFalse(self._saida("quero cancelar"))

        # idempotente: a 2ª execução não muda nada
        migracao.migrate(self.env.cr, "19.0.7.9.0")
        self.assertEqual(self.ICP.get_param("wl.opt_out_keywords"), "PARAR,SAIR,STOP,CHEGA")
        self.assertEqual(self.ICP.get_param("wl.opt_out_auto_reply"), RESPOSTA_NOVA)

        # grafia livre (minúscula, acento, espaço) também sai
        self.ICP.set_param("wl.opt_out_keywords", " parar , Cancelar,remover ,SAIR")
        migracao.migrate(self.env.cr, "19.0.7.9.0")
        self.assertEqual(self.ICP.get_param("wl.opt_out_keywords"), "parar,SAIR")

        # só sobravam as duas: o parâmetro sai e vale o padrão do código (nunca lista vazia)
        self.ICP.set_param("wl.opt_out_keywords", "CANCELAR,REMOVER")
        migracao.migrate(self.env.cr, "19.0.7.9.0")
        self.assertFalse(self.ICP.search([("key", "=", "wl.opt_out_keywords")]))
        self.assertTrue(self._saida("SAIR"))

    def test_migracao_mantem_o_que_foi_personalizado(self):
        """Guarda: resposta escrita pela casa e lista sem as duas palavras ficam como estão."""
        self.ICP.set_param("wl.opt_out_keywords", "PARAR,SAIR,CHEGA")
        self.ICP.set_param("wl.opt_out_auto_reply", "Ok, você saiu da lista da Convsul.")
        _migracao().migrate(self.env.cr, "19.0.7.9.0")
        self.assertEqual(self.ICP.get_param("wl.opt_out_keywords"), "PARAR,SAIR,CHEGA")
        self.assertEqual(self.ICP.get_param("wl.opt_out_auto_reply"),
                         "Ok, você saiu da lista da Convsul.")

        # sem nada gravado, nada é gravado (vale o padrão do código; vazio = sem resposta)
        self.ICP.search([("key", "in", ("wl.opt_out_keywords",
                                        "wl.opt_out_auto_reply"))]).unlink()
        _migracao().migrate(self.env.cr, "19.0.7.9.0")
        self.assertFalse(self.ICP.search([("key", "in", ("wl.opt_out_keywords",
                                                         "wl.opt_out_auto_reply"))]))
