# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
"""Teto global de mensagens por hora.

**A regressão que esta suíte existe para impedir.**

A contagem de envios de módulos-cliente vivia num dict de módulo
(`_CLIENT_SENDS`) protegido por `threading.Lock`, com o comentário
"usa Lock para não perder contagem em concorrência de workers".

`threading.Lock` serializa threads dentro de UM processo. Os workers do
Odoo são processos separados, cada um com seu próprio dict, começando do
zero e sem enxergar os demais. Com `--workers=4`, o teto de 200/h
autorizava até 800 envios.

Nenhum teste pegaria aquilo — ambiente de teste roda num processo só, e
é justamente por isso que estes testes atacam o *mecanismo* (a contagem
está no banco? a reserva é atômica?) em vez de tentar simular workers.

O teto protege a reputação do número: estourar significa bloqueio pelo
WhatsApp, e aí não sai nem campanha nem lembrete de consulta nem
cobrança. Um limitador que erra para cima é pior que nenhum, porque
passa a sensação de proteção.

Rodar com:
    odoo -d gzteste2 --test-enable -u whatsapp_mkt \\
         --test-tags /whatsapp_mkt:TestRateLimiter --stop-after-init
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestRateLimiter(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Limitador = cls.env["wl.rate.limiter"]
        cls.Log = cls.env["wl.send.log"]
        cls.ICP = cls.env["ir.config_parameter"].sudo()
        cls.ICP.set_param("wl.max_per_hour", "10")
        # Base limpa: outro teste ou dado de demo na janela falsearia
        # todas as contas abaixo.
        cls.Log.sudo().search([]).unlink()

    # ── A regressão ───────────────────────────────────────────────────

    def test_contagem_esta_no_banco_e_nao_em_memoria(self):
        """O ponto inteiro da correção.

        Se a contagem voltar para um dict de módulo, este teste passa a
        falhar — não há linha em `wl.send.log` para encontrar.
        """
        self.Limitador.record_sent(3, source="teste")
        self.assertEqual(
            self.Log.search_count([]), 1,
            "O envio tem que virar linha em wl.send.log, não contador "
            "em memória de processo.")
        self.assertEqual(self.Log.search([], limit=1).count, 3)

    def test_um_registro_por_lote_e_nao_por_mensagem(self):
        """150 mensagens gravam uma linha, não 150."""
        self.Limitador.record_sent(150, source="teste")
        self.assertEqual(self.Log.search_count([]), 1)
        self.assertEqual(self.Limitador.sent_last_hour(), 150)

    # ── Janela deslizante ─────────────────────────────────────────────

    def test_envio_antigo_sai_da_janela(self):
        self.Limitador.record_sent(5, source="teste")
        antigo = self.Log.search([], limit=1)
        antigo.sent_at = fields.Datetime.now() - timedelta(hours=2)
        self.assertEqual(self.Limitador.sent_last_hour(), 0)

    def test_envio_na_borda_conta(self):
        self.Limitador.record_sent(5, source="teste")
        self.Log.search([], limit=1).sent_at = (
            fields.Datetime.now() - timedelta(minutes=59))
        self.assertEqual(self.Limitador.sent_last_hour(), 5)

    # ── Reserva ───────────────────────────────────────────────────────

    def test_reserva_dentro_do_teto_autoriza_tudo(self):
        self.assertEqual(self.Limitador.consume_budget(4, source="t"), 4)
        self.assertEqual(self.Limitador.sent_last_hour(), 4)

    def test_reserva_acima_do_teto_autoriza_o_que_cabe(self):
        """Autoriza parcial em vez de recusar tudo.

        Recusar o lote inteiro faria o cron adiar 50 mensagens porque
        cabiam 49 — e no ciclo seguinte o mesmo, indefinidamente.
        """
        self.Limitador.record_sent(7, source="t")
        self.assertEqual(self.Limitador.consume_budget(10, source="t"), 3)
        self.assertEqual(self.Limitador.sent_last_hour(), 10)

    def test_reserva_com_teto_cheio_devolve_zero(self):
        self.Limitador.record_sent(10, source="t")
        self.assertEqual(self.Limitador.consume_budget(1, source="t"), 0)

    def test_reserva_registra_antes_do_envio(self):
        """Erra para menos capacidade, nunca para mais mensagens.

        É o lado certo de errar: reservar demais adia mensagem, estourar
        o teto derruba o número.
        """
        self.Limitador.consume_budget(6, source="t")
        self.assertEqual(self.Limitador.remaining_budget(), 4,
                         "A reserva tem que aparecer no saldo na hora.")

    def test_reservas_sucessivas_nao_leem_o_mesmo_saldo(self):
        """O check-then-act que a reserva atômica elimina.

        Com `remaining_budget` as duas chamadas viam 10 e ambas
        enviariam 10. Com `consume_budget`, a segunda vê o consumo da
        primeira.
        """
        primeira = self.Limitador.consume_budget(10, source="a")
        segunda = self.Limitador.consume_budget(10, source="b")
        self.assertEqual(primeira, 10)
        self.assertEqual(segunda, 0)
        self.assertEqual(self.Limitador.sent_last_hour(), 10)

    def test_sem_teto_configurado_autoriza_tudo(self):
        self.ICP.set_param("wl.max_per_hour", "0")
        self.assertIsNone(self.Limitador.remaining_budget())
        self.assertEqual(self.Limitador.consume_budget(500, source="t"), 500)

    def test_reserva_de_zero_ou_negativo_nao_grava(self):
        self.assertEqual(self.Limitador.consume_budget(0), 0)
        self.assertEqual(self.Limitador.consume_budget(-5), 0)
        self.assertEqual(self.Log.search_count([]), 0)

    # ── Devolução ─────────────────────────────────────────────────────

    def test_devolucao_libera_o_teto(self):
        """Falha do provider não pode comer teto de quem ainda vai sair."""
        self.Limitador.consume_budget(10, source="t")
        self.assertEqual(self.Limitador.remaining_budget(), 0)
        self.Limitador.release_budget(4, source="t")
        self.assertEqual(self.Limitador.remaining_budget(), 4)
        self.assertEqual(self.Limitador.sent_last_hour(), 6)

    def test_devolucao_grava_negativo_e_preserva_o_rastro(self):
        """Apagar a reserva perderia o registro do que foi tentado.

        Quando alguém pergunta por que o disparo foi barrado, a linha
        negativa é o que conta a história.
        """
        self.Limitador.consume_budget(5, source="lembretes")
        self.Limitador.release_budget(2, source="lembretes")
        self.assertEqual(self.Log.search_count([]), 2)
        devolucao = self.Log.search([("count", "<", 0)], limit=1)
        self.assertEqual(devolucao.count, -2)
        self.assertIn("devolvido", devolucao.source)

    # ── Origem ────────────────────────────────────────────────────────

    def test_origem_e_registrada(self):
        """Responde 'quem consumiu o teto' quando um disparo é barrado."""
        self.Limitador.consume_budget(2, source="gz_cobranca")
        self.Limitador.consume_budget(3, source="gz_clinica_whatsapp")
        origens = set(self.Log.search([]).mapped("source"))
        self.assertEqual(origens, {"gz_cobranca", "gz_clinica_whatsapp"})

    def test_origem_longa_nao_derruba_o_envio(self):
        """Truncar é melhor que estourar no meio de um disparo."""
        self.Limitador.record_sent(1, source="x" * 500)
        self.assertLessEqual(len(self.Log.search([], limit=1).source), 64)

    # ── Limpeza ───────────────────────────────────────────────────────

    def test_limpeza_remove_so_o_que_saiu_da_retencao(self):
        self.Limitador.record_sent(1, source="recente")
        self.Limitador.record_sent(1, source="antigo")
        antigo = self.Log.search([("source", "=", "antigo")], limit=1)
        antigo.sent_at = fields.Datetime.now() - timedelta(days=30)
        removidos = self.Log._gc_send_log(dias=7)
        self.assertEqual(removidos, 1)
        self.assertEqual(self.Log.search_count([]), 1)
        self.assertEqual(self.Log.search([], limit=1).source, "recente")


@tagged("post_install", "-at_install")
class TestRateLimiterFonteUnica(TransactionCase):
    """A contagem por `wl.campaign.recipient` foi retirada.

    Manter duas fontes impedia a reserva atômica de cobrir campanhas: ou
    o advisory lock ficaria segurado durante os envios HTTP — travando
    lembrete clínico e cobrança por minutos —, ou o `recipient` só
    apareceria na contagem no commit, tarde demais.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Limitador = cls.env["wl.rate.limiter"]
        cls.env["wl.send.log"].sudo().search([]).unlink()

    def test_contagem_vem_apenas_do_send_log(self):
        self.assertEqual(self.Limitador.sent_last_hour(), 0)
        self.Limitador.record_sent(4, source="campanha")
        self.assertEqual(self.Limitador.sent_last_hour(), 4)

    def test_campanha_e_cliente_debitam_do_mesmo_teto(self):
        """O teto é do NÚMERO, e o número é um só.

        Campanha, lembrete de consulta, cobrança e alerta saem todos
        pela mesma instância — separar orçamentos recriaria o problema
        original, em que cada emissor achava que tinha 200.
        """
        self.env["ir.config_parameter"].sudo().set_param(
            "wl.max_per_hour", "10")
        self.Limitador.consume_budget(6, source="wl_campaign:1")
        self.assertEqual(
            self.Limitador.consume_budget(6, source="gz_clinica_whatsapp"),
            4, "O cliente tem que enxergar o que a campanha consumiu.")
