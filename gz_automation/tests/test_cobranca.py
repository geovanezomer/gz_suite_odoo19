# -*- coding: utf-8 -*-
"""Testes das correções na régua de cobrança.

Os quatro defeitos corrigidos, cada um com o cenário que o expunha. O
quarto — nível por fatura em vez de por parceiro — é o estrutural, e tem
a maior parte dos casos: é onde um erro produz cobrança errada enviada a
cliente real, que é o tipo de defeito que não se conserta pedindo
desculpas.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_cobranca_br --stop-after-init
"""
from datetime import timedelta

from odoo.exceptions import ValidationError
from odoo import fields
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestCobranca(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.company = cls.env.company
        # `context_today` e nao `date.today()`: o `_max_overdue_days`

        # usa o fuso do usuario. Em Brasilia, das 21h as 24h, os dois

        # divergem em um dia — e uma fatura de "5 dias de atraso" vira

        # 6, quebrando a asserção. O teste passava de dia.

        cls.hoje = fields.Date.context_today(cls.env["res.company"])

        cls.cliente = cls.env['res.partner'].create({
            'name': 'Cliente Cobrança',
            'email': 'cliente.cobranca@teste.com',
        })

        # A base pode ter régua pré-existente — a de teste é cópia da
        # produção. Sem limpar, o "primeiro degrau" vinha da régua antiga
        # e a escalada pulava níveis. Isolar é responsabilidade do teste.
        cls.env['followup.line'].search([
            ('followup_id.company_id', '=', cls.company.id)]).unlink()
        cls.env['account.followup'].search([
            ('company_id', '=', cls.company.id)]).unlink()

        # Régua de três degraus, como numa operação real.
        cls.regua = cls.env['account.followup'].create({
            'company_id': cls.company.id,
        })
        cls.nivel_1 = cls.env['followup.line'].create({
            'name': 'Lembrete amistoso', 'delay': 3,
            'followup_id': cls.regua.id, 'send_email': True,
        })
        cls.nivel_2 = cls.env['followup.line'].create({
            'name': 'Cobrança firme', 'delay': 15,
            'followup_id': cls.regua.id, 'send_email': True,
        })
        cls.nivel_3 = cls.env['followup.line'].create({
            'name': 'Aviso de protesto', 'delay': 60,
            'followup_id': cls.regua.id, 'send_email': True,
        })

    # ── Helpers ───────────────────────────────────────────────────────

    def _fatura(self, dias_atraso=0, valor=1000.0, parceiro=None,
                postar=True):
        vencimento = self.hoje - timedelta(days=dias_atraso)
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': (parceiro or self.cliente).id,
            'invoice_date': vencimento,
            'date': vencimento,
            'invoice_date_due': vencimento,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            move.action_post()
            # invoice_date_due é compute com store=True: o Odoo o
            # recalcula ao postar, a partir do prazo de pagamento do
            # parceiro, e o valor do create se perde.
            #
            # Aqui isso deslocava o atraso em um dia — o teste esperava
            # 5 e recebia 6 — e a mensagem culpava a regra de suspensão,
            # que estava correta.
            if move.invoice_date_due != vencimento:
                move.invoice_date_due = vencimento
        return move

    # ══════════════════════════════════════════════════════════════════
    # Defeito 4 — nível por fatura (o estrutural)
    # ══════════════════════════════════════════════════════════════════

    def test_fatura_em_dia_nao_tem_nivel(self):
        fatura = self._fatura(dias_atraso=0)
        self.assertFalse(fatura._gz_proximo_nivel())

    def test_fatura_dentro_do_primeiro_degrau_nao_tem_nivel(self):
        fatura = self._fatura(dias_atraso=1)
        self.assertFalse(fatura._gz_proximo_nivel())

    def test_nivel_derivado_do_atraso_da_propria_fatura(self):
        nova = self._fatura(dias_atraso=5)
        velha = self._fatura(dias_atraso=70)
        self.assertEqual(nova._gz_proximo_nivel(), self.nivel_1)
        self.assertEqual(velha._gz_proximo_nivel(), self.nivel_1)

    def test_divida_nova_nao_herda_o_degrau_da_velha(self):
        """O defeito central: _max_overdue_days olhava o conjunto.

        Cliente com uma fatura de 70 dias e outra de 5: no kit, o nível
        saltava para o último degrau e a fatura nova era cobrada com o
        texto de inadimplência grave.
        """
        velha = self._fatura(dias_atraso=70)
        nova = self._fatura(dias_atraso=5)

        # Simula a velha já tendo percorrido a régua.
        velha.gz_followup_level_id = self.nivel_2

        self.assertEqual(velha._gz_proximo_nivel(), self.nivel_3)
        self.assertEqual(
            nova._gz_proximo_nivel(), self.nivel_1,
            'A fatura de 5 dias tem que estar no primeiro degrau.')

    def test_escalada_e_gradual_um_degrau_por_vez(self):
        fatura = self._fatura(dias_atraso=90)
        self.assertEqual(fatura._gz_proximo_nivel(), self.nivel_1)
        fatura.gz_followup_level_id = self.nivel_1
        self.assertEqual(fatura._gz_proximo_nivel(), self.nivel_2)
        fatura.gz_followup_level_id = self.nivel_2
        self.assertEqual(fatura._gz_proximo_nivel(), self.nivel_3)
        fatura.gz_followup_level_id = self.nivel_3
        self.assertFalse(fatura._gz_proximo_nivel(),
                         'Depois do último degrau não há mais o que enviar.')

    def test_agrupa_faturas_pelo_nivel_devido(self):
        self._fatura(dias_atraso=5)
        self._fatura(dias_atraso=7)
        velha = self._fatura(dias_atraso=70)
        velha.gz_followup_level_id = self.nivel_2

        grupos = self.cliente._gz_niveis_devidos()
        self.assertIn(self.nivel_1, grupos)
        self.assertEqual(len(grupos[self.nivel_1]), 2)
        self.assertIn(self.nivel_3, grupos)

    def test_envia_o_menor_nivel_pendente(self):
        """Uma mensagem por ciclo, começando pelo degrau mais baixo."""
        self._fatura(dias_atraso=5)
        velha = self._fatura(dias_atraso=70)
        velha.gz_followup_level_id = self.nivel_2
        self.assertEqual(
            self.cliente._get_next_followup_line(), self.nivel_1)

    def test_nivel_do_parceiro_reflete_o_maior_em_curso(self):
        a = self._fatura(dias_atraso=5)
        b = self._fatura(dias_atraso=70)
        a.gz_followup_level_id = self.nivel_1
        b.gz_followup_level_id = self.nivel_3
        self.cliente._gz_sincronizar_nivel_do_parceiro()
        self.assertEqual(self.cliente.followup_level_id, self.nivel_3)

    def test_nivel_do_parceiro_zera_quando_tudo_e_quitado(self):
        """No kit, o nível ficava congelado no último degrau para sempre.

        Consequência: a próxima fatura que atrasasse um dia já entrava
        cobrada como caso perdido.
        """
        fatura = self._fatura(dias_atraso=70, valor=500.0)
        fatura.gz_followup_level_id = self.nivel_3
        self.cliente._gz_sincronizar_nivel_do_parceiro()
        self.assertEqual(self.cliente.followup_level_id, self.nivel_3)

        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=fatura.ids,
        ).create({'payment_date': self.hoje})._create_payments()

        fatura.invalidate_recordset(['payment_state'])
        self.assertEqual(fatura.payment_state, 'paid')
        self.assertFalse(
            self.cliente.followup_level_id,
            'Cliente sem dívida não pode ficar marcado num degrau.')

    # ══════════════════════════════════════════════════════════════════
    # Defeito 3 — suspensão de cobrança
    # ══════════════════════════════════════════════════════════════════

    def test_suspensao_exige_motivo(self):
        fatura = self._fatura(dias_atraso=30)
        with self.assertRaises(ValidationError):
            fatura.gz_cobranca_bloqueada = True

    def test_fatura_suspensa_sai_da_regua(self):
        fatura = self._fatura(dias_atraso=30)
        fatura.write({
            'gz_cobranca_bloqueada': True,
            'gz_cobranca_motivo': 'Negociação em andamento',
        })
        self.assertFalse(fatura._gz_proximo_nivel())
        self.assertNotIn(fatura, self.cliente._gz_faturas_cobraveis())

    def test_suspensao_nao_afeta_as_outras_faturas(self):
        suspensa = self._fatura(dias_atraso=70)
        suspensa.write({
            'gz_cobranca_bloqueada': True,
            'gz_cobranca_motivo': 'Em disputa',
        })
        normal = self._fatura(dias_atraso=5)
        self.assertEqual(normal._gz_proximo_nivel(), self.nivel_1)
        self.assertEqual(
            self.cliente._max_overdue_days(), 5,
            'A fatura em disputa não pode empurrar o cliente para o '
            'último degrau.')

    def test_suspensao_expirada_volta_a_regua(self):
        fatura = self._fatura(dias_atraso=30)
        fatura.write({
            'gz_cobranca_bloqueada': True,
            'gz_cobranca_motivo': 'Promessa de pagamento',
            'gz_cobranca_ate': self.hoje - timedelta(days=1),
        })
        self.assertFalse(fatura.gz_cobranca_suspensa_hoje())
        self.assertTrue(fatura._gz_proximo_nivel())

    def test_cron_desmarca_suspensoes_vencidas(self):
        """Sem isto o campo de data seria decorativo na tela."""
        fatura = self._fatura(dias_atraso=30)
        fatura.write({
            'gz_cobranca_bloqueada': True,
            'gz_cobranca_motivo': 'Promessa',
            'gz_cobranca_ate': self.hoje - timedelta(days=2),
        })
        self.env['account.move']._gz_cron_expirar_suspensoes()
        self.assertFalse(fatura.gz_cobranca_bloqueada)

    def test_cron_preserva_suspensao_vigente(self):
        fatura = self._fatura(dias_atraso=30)
        fatura.write({
            'gz_cobranca_bloqueada': True,
            'gz_cobranca_motivo': 'Promessa',
            'gz_cobranca_ate': self.hoje + timedelta(days=10),
        })
        self.env['account.move']._gz_cron_expirar_suspensoes()
        self.assertTrue(fatura.gz_cobranca_bloqueada)

    # ══════════════════════════════════════════════════════════════════
    # Defeito 2 — domínio das faturas
    # ══════════════════════════════════════════════════════════════════

    def test_rascunho_nao_entra_na_regua(self):
        rascunho = self._fatura(dias_atraso=30, postar=False)
        self.assertNotIn(rascunho, self.cliente._gz_faturas_cobraveis())

    def test_fatura_quitada_nao_entra_na_regua(self):
        fatura = self._fatura(dias_atraso=30, valor=500.0)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=fatura.ids,
        ).create({'payment_date': self.hoje})._create_payments()
        fatura.invalidate_recordset(['payment_state'])
        self.assertNotIn(fatura, self.cliente._gz_faturas_cobraveis())

    def test_fatura_parcialmente_paga_continua_na_regua(self):
        """Dívida parcialmente paga continua sendo dívida."""
        fatura = self._fatura(dias_atraso=30, valor=1000.0)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=fatura.ids,
        ).create({
            'payment_date': self.hoje, 'amount': 400.0,
        })._create_payments()
        fatura.invalidate_recordset(['payment_state'])
        self.assertEqual(fatura.payment_state, 'partial')
        self.assertIn(fatura, self.cliente._gz_faturas_cobraveis())

    # ══════════════════════════════════════════════════════════════════
    # Defeito 1 — multiempresa
    # ══════════════════════════════════════════════════════════════════

    def test_cron_sem_regua_configurada_nao_quebra(self):
        self.regua.unlink()
        self.env['res.partner']._cron_send_followups()

    def test_faturas_cobraveis_respeitam_a_empresa(self):
        outra = self.env['res.company'].create({'name': 'Filial Teste'})
        fatura = self._fatura(dias_atraso=30)
        self.assertIn(fatura, self.cliente._gz_faturas_cobraveis())
        self.assertNotIn(
            fatura,
            self.cliente.with_company(outra)._gz_faturas_cobraveis())

    # ══════════════════════════════════════════════════════════════════
    # Botão manual
    # ══════════════════════════════════════════════════════════════════

    def test_botao_avisa_quando_nao_ha_o_que_cobrar(self):
        """O kit dizia 'Follow-up sent' mesmo sem ter enviado nada."""
        self._fatura(dias_atraso=0)
        acao = self.cliente.action_send_followup()
        self.assertEqual(acao['params']['type'], 'warning')


@tagged('post_install', '-at_install')
class TestCobrancaWhatsAppContrato(TransactionCase):
    """A cobrança usa o contrato do Whats MKT, não uma cópia dele.

    07/09/2026: este envio repetia opt-out, reserva de teto, modo teste
    e devolução em falha — quarenta linhas do que o send_text_safe já
    faz. Repetir o contrato foi como quatro módulos passaram a comparar
    o consentimento com a string errada.
    """

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("wl.test_mode", "False")
        self.ICP.set_param("wl.max_per_hour", "0")
        self.parceiro = self.env["res.partner"].create({
            "name": "Devedor Teste",
            "mobile": "+5548955550001"})
        self.nivel = self.env["followup.line"].search([], limit=1)
        if self.nivel:
            # O método sai cedo se o nível não pede WhatsApp.
            self.nivel.sudo().gz_send_whatsapp = True

    def _cobrar(self):
        if not self.nivel:
            self.skipTest("sem nível de follow-up na base")
        return self.parceiro._gz_canal_extra(
            self.nivel, self.env["account.move"])

    def test_optout_bloqueia_e_explica_no_chatter(self):
        self.env["wl.consent"].set_state(
            "+5548955550001", "opted_out", "teste")
        self.assertFalse(self._cobrar())
        corpo = " ".join(self.parceiro.message_ids.mapped("body"))
        self.assertIn("opt-out", corpo)

    def test_teto_cheio_adia_e_explica(self):
        self.ICP.set_param("wl.max_per_hour", "1")
        self.env["wl.rate.limiter"].consume_budget(1, source="ocupa")
        self.assertFalse(self._cobrar())
        corpo = " ".join(self.parceiro.message_ids.mapped("body"))
        self.assertIn("teto", corpo.lower())

    def test_modo_teste_sem_numero_nao_manda_para_o_cliente(self):
        self.ICP.set_param("wl.test_mode", "True")
        self.ICP.set_param("wl.test_phone", "")
        self.assertFalse(self._cobrar())
        corpo = " ".join(self.parceiro.message_ids.mapped("body"))
        self.assertIn("teste", corpo.lower())
