# -*- coding: utf-8 -*-
"""R4 — o relatório semanal ao gestor (e-mail interno, por unidade, aos responsáveis do
autoatendimento): as correções da recepção (quem, quantas), os "preenchidos e aprovados pela mesma
pessoa", os "Não fui eu", os pedidos de desistência/cancelamento, o tempo médio de conferência e as
mensagens não entregues — SEM dado do associado (só nomes da equipe, números e contagens), com o
link para o Odoo; uma vez por semana; unidade desligada fica de fora.

Vermelhos: todos (na `r3` o modelo, a rotina e o modelo do e-mail não existem)."""
import re

from odoo.tests import HttpCase, tagged

from .comum_r3 import CPF, CPF_DIGITOS
from .comum_r4 import UC_ATUAL, _R4


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4RelatorioSemanal(_R4, HttpCase):

    def _semanal(self):
        return self.env["gz.recepcao.relatorio.semanal"].sudo()

    def test_conteudo_sem_dado_do_associado(self):
        pedido = self._contrato_aprovado()
        self.assertTrue(pedido.gz_rc_mesma_pessoa, "A9: a recepcionista preencheu e aprovou")
        # uma correção da recepção e um pedido de cancelamento registrado
        self.env["gz.recepcao.correcao"].sudo().create({
            "pedido_id": pedido.id, "empresa_id": self.unidade.id, "usuario_id": self.recep.id,
            "usuario_nome": self.recep.name, "origem": "recepcao", "mudancas": []})
        from odoo.addons.gz_portal_recepcao.models.ator import Ator
        ator = Ator(self.recep, self.unidade, self.unidade)
        registrado = self.env["gz.recepcao.desistencia"].with_user(self.recep).sudo() \
            ._gz_registrar(ator, CPF, "", "", "whatsapp", "", "codigo-semanal-r4-0001")
        self.assertTrue(registrado["ok"], registrado)
        email = self._semanal()._gz_enviar(self.unidade)
        self.assertEqual(len(email), 1)
        self.assertEqual(email.recipient_ids, self.gestor.partner_id)
        corpo = email.body_html
        self.assertIn("Convsul Teste", email.subject)
        for esperado in ("Tempo médio de conferência", "1 aprovação(ões) pela área",
                         "Rosana Corrige: 1 correção(ões)",
                         "Preenchidos e aprovados pela mesma pessoa", pedido.name,
                         "/odoo/gz.clinica.adesao/%d" % pedido.id, registrado["registro"].name,
                         "nos 7 dias", "Mensagens não entregues pendentes agora",
                         "/odoo/gestao-contratos-acessos"):
            self.assertIn(esperado, corpo)
        texto = re.sub(r"<[^>]+>", " ", corpo)
        for sensivel in ("Carlos", "Pereira", CPF, CPF_DIGITOS, "533.447", UC_ATUAL, "99123",
                         "Rua das Flores", "Lia"):
            self.assertNotIn(sensivel, texto, "dado do associado no e-mail: %s" % sensivel)
        self.assertTrue(self.unidade.gz_rc_semanal_enviado_em)
        # a rotina não manda de novo na mesma semana
        self.assertFalse(self._semanal()._gz_enviar(self.unidade))

    def test_rotina_so_das_unidades_ligadas_e_uma_por_vez(self):
        desligada = self.env["res.company"].create({"name": "Unidade desligada (r4)"})
        desligada.sudo().gz_adesao_responsavel_ids = [(6, 0, self.gestor.ids)]
        antes = self.env["mail.mail"].sudo().search_count([])
        self.assertGreaterEqual(self._semanal()._cron_enviar(), 1)
        emails = self.env["mail.mail"].sudo().search([], order="id desc",
                                                     limit=self.env["mail.mail"].sudo()
                                                     .search_count([]) - antes)
        self.assertTrue(emails.filtered(lambda m: "Convsul Teste" in (m.subject or "")))
        self.assertFalse(emails.filtered(lambda m: "desligada" in (m.subject or "")))
        self.assertFalse(desligada.gz_rc_semanal_enviado_em)
        cron = self.env.ref("gz_portal_recepcao.cron_gz_recepcao_relatorio_semanal")
        self.assertEqual((cron.interval_number, cron.interval_type), (1, "weeks"))
        self.assertTrue(cron.active)
        # Segunda-feira, 7h de Brasília (10:00 UTC): é o que o `data/r4.xml` agenda, e cada rodada
        # soma uma semana. "Depois de agora" só valia logo após a instalação — o registro é
        # `noupdate`, e no banco de teste (cópia, sem rotinas rodando) a data fica no passado
        # (F5.2, obra 2811: era a "falha de ambiente" da R4).
        self.assertEqual((cron.nextcall.weekday(), cron.nextcall.hour, cron.nextcall.minute),
                         (0, 10, 0), cron.nextcall)
