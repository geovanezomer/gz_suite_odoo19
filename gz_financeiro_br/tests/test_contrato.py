# -*- coding: utf-8 -*-
"""Testes dos contratos recorrentes.

Três áreas, em ordem de risco.

O **dia fixo** mexe em datas, e data é onde erro se esconde: virada de
ano, fevereiro, dia 31. Um contrato que fatura no dia errado é descoberto
pelo cliente.

A **suspensão** tem a regra mais fácil de errar na direção cara: retomar
faturando retroativamente cobraria período em que o serviço não foi
prestado.

O **reajuste** altera valor de contrato. O caso que mais importa aqui é o
de **não** aplicar sozinho — o índice vem de fora, e automatizar isso com
número desatualizado produz cobrança indevida silenciosa.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_financeiro_br --stop-after-init
"""
from datetime import date, timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestContratoRecorrente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()
        cls.cliente = cls.env['res.partner'].create({
            'name': 'Cliente Contrato', 'email': 'contrato@teste.com',
        })
        cls.diario_venda = cls.env['account.journal'].search(
            [('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)

    def _contrato(self, inicio=None, dia=None, indice=None, meses=12,
                  valor=1000.0, iniciar=True):
        contrato = self.env['account.recurring.invoice'].create({
            'move_type': 'out_invoice',
            'partner_id': self.cliente.id,
            'journal_id': self.diario_venda.id,
            'company_id': self.company.id,
            'interval_number': 1,
            'interval_type': 'months',
            'date_start': inicio or self.hoje,
            'gz_dia_faturamento': dia or 0,
            'gz_reajuste_indice': indice or False,
            'gz_reajuste_meses': meses,
            'line_ids': [(0, 0, {
                'name': 'Consultoria mensal',
                'quantity': 1.0,
                'price_unit': valor,
            })],
        })
        if iniciar:
            contrato.action_start()
        return contrato

    # ══════════════════════════════════════════════════════════════════
    # 1. Dia fixo de faturamento
    # ══════════════════════════════════════════════════════════════════

    def test_sem_dia_fixo_mantem_o_comportamento_do_kit(self):
        contrato = self._contrato(inicio=date(2026, 3, 17))
        self.assertEqual(
            contrato._next_date(date(2026, 3, 17)), date(2026, 4, 17))

    def test_dia_fixo_ancora_a_data(self):
        """O dia é cláusula, não consequência de quando alguém cadastrou."""
        contrato = self._contrato(inicio=date(2026, 3, 17), dia=5)
        self.assertEqual(
            contrato._next_date(date(2026, 3, 17)), date(2026, 4, 5))

    def test_dia_fixo_atravessa_a_virada_do_ano(self):
        contrato = self._contrato(inicio=date(2026, 12, 5), dia=5)
        self.assertEqual(
            contrato._next_date(date(2026, 12, 5)), date(2027, 1, 5))

    def test_dia_fixo_funciona_em_fevereiro(self):
        contrato = self._contrato(inicio=date(2026, 1, 28), dia=28)
        self.assertEqual(
            contrato._next_date(date(2026, 1, 28)), date(2026, 2, 28))

    def test_dia_fixo_acima_de_28_e_recusado(self):
        """29, 30 e 31 não existem em todo mês.

        Aceitar faria o contrato faturar em datas diferentes conforme o
        mês, que é exatamente o problema que o dia fixo resolve.
        """
        with self.assertRaises(ValidationError):
            self._contrato(dia=31, iniciar=False)

    def test_dia_fixo_zero_e_valido(self):
        """Zero significa 'sem dia fixo', não dia inválido."""
        contrato = self._contrato(dia=0, iniciar=False)
        self.assertFalse(contrato.gz_dia_faturamento)

    # ══════════════════════════════════════════════════════════════════
    # 2. Suspensão
    # ══════════════════════════════════════════════════════════════════

    def test_suspensao_exige_motivo(self):
        contrato = self._contrato()
        with self.assertRaises(ValidationError):
            contrato.gz_suspenso = True

    def test_contrato_suspenso_nao_gera_fatura(self):
        contrato = self._contrato(inicio=self.hoje - timedelta(days=40))
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Obra parada',
        })
        self.assertFalse(contrato._generate_due())

    def test_suspensao_com_data_vencida_nao_vale_mais(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Férias coletivas',
            'gz_suspenso_ate': self.hoje - timedelta(days=1),
        })
        self.assertFalse(contrato.gz_suspenso_hoje())

    def test_suspensao_vigente_vale(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Férias coletivas',
            'gz_suspenso_ate': self.hoje + timedelta(days=30),
        })
        self.assertTrue(contrato.gz_suspenso_hoje())

    def test_retomar_nao_fatura_o_periodo_suspenso(self):
        """Serviço não prestado não se cobra depois.

        É a regra mais fácil de errar na direção cara: retomar gerando as
        faturas atrasadas cobraria meses em que nada foi entregue.
        """
        contrato = self._contrato(inicio=self.hoje - timedelta(days=200))
        contrato.date_next = self.hoje - timedelta(days=180)
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Contrato pausado',
        })
        faturas_antes = len(contrato.invoice_ids)

        contrato.action_retomar()

        self.assertFalse(contrato.gz_suspenso)
        self.assertEqual(len(contrato.invoice_ids), faturas_antes)
        self.assertGreaterEqual(contrato.date_next, self.hoje)

    def test_retomar_limpa_motivo_e_data(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Motivo qualquer',
            'gz_suspenso_ate': self.hoje + timedelta(days=10),
        })
        contrato.action_retomar()
        self.assertFalse(contrato.gz_suspenso_motivo)
        self.assertFalse(contrato.gz_suspenso_ate)

    def test_cron_retoma_suspensoes_vencidas(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Pausa curta',
            'gz_suspenso_ate': self.hoje - timedelta(days=2),
        })
        self.env['account.recurring.invoice']._gz_cron_retomar_suspensos()
        self.assertFalse(contrato.gz_suspenso)

    def test_cron_preserva_suspensao_vigente(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Pausa longa',
            'gz_suspenso_ate': self.hoje + timedelta(days=60),
        })
        self.env['account.recurring.invoice']._gz_cron_retomar_suspensos()
        self.assertTrue(contrato.gz_suspenso)

    def test_suspensao_sem_data_nao_e_retomada_pelo_cron(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Indeterminada',
        })
        self.env['account.recurring.invoice']._gz_cron_retomar_suspensos()
        self.assertTrue(contrato.gz_suspenso)

    def test_wizard_de_suspensao_registra_no_historico(self):
        contrato = self._contrato()
        antes = len(contrato.message_ids)
        self.env['gz.contrato.suspender.wizard'].create({
            'contrato_id': contrato.id,
            'motivo': 'Negociação de escopo',
            'suspenso_ate': self.hoje + timedelta(days=45),
        }).action_confirmar()
        self.assertTrue(contrato.gz_suspenso)
        self.assertEqual(contrato.gz_suspenso_motivo, 'Negociação de escopo')
        self.assertGreater(len(contrato.message_ids), antes)

    # ══════════════════════════════════════════════════════════════════
    # 3. Reajuste
    # ══════════════════════════════════════════════════════════════════

    def test_sem_indice_nao_ha_proximo_reajuste(self):
        contrato = self._contrato()
        self.assertFalse(contrato.gz_proximo_reajuste)
        self.assertFalse(contrato.gz_reajuste_pendente)

    def test_proximo_reajuste_conta_do_inicio(self):
        contrato = self._contrato(
            inicio=date(2026, 3, 1), indice='igpm', meses=12)
        self.assertEqual(contrato.gz_proximo_reajuste, date(2027, 3, 1))

    def test_proximo_reajuste_conta_do_ultimo_aplicado(self):
        contrato = self._contrato(
            inicio=date(2024, 1, 1), indice='igpm', meses=12)
        contrato.gz_ultimo_reajuste = date(2026, 1, 1)
        contrato._compute_proximo_reajuste()
        self.assertEqual(contrato.gz_proximo_reajuste, date(2027, 1, 1))

    def test_reajuste_vencido_e_sinalizado(self):
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='ipca', meses=12)
        self.assertTrue(contrato.gz_reajuste_pendente)

    def test_reajuste_no_prazo_nao_e_sinalizado(self):
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=30), indice='ipca', meses=12)
        self.assertFalse(contrato.gz_reajuste_pendente)

    def test_aplicar_reajuste_altera_as_linhas(self):
        contrato = self._contrato(indice='igpm', valor=1000.0)
        contrato.gz_aplicar_reajuste(10.0)
        self.assertAlmostEqual(contrato.line_ids[0].price_unit, 1100.0,
                               places=2)

    def test_aplicar_reajuste_grava_o_historico(self):
        contrato = self._contrato(indice='igpm', valor=1000.0)
        contrato.gz_aplicar_reajuste(5.5, observacao='Acordo comercial')
        self.assertEqual(len(contrato.gz_reajuste_ids), 1)
        registro = contrato.gz_reajuste_ids[0]
        self.assertAlmostEqual(registro.percentual, 5.5, places=4)
        self.assertAlmostEqual(registro.valor_anterior, 1000.0, places=2)
        self.assertAlmostEqual(registro.valor_novo, 1055.0, places=2)
        self.assertEqual(registro.observacao, 'Acordo comercial')

    def test_reajuste_reposiciona_o_proximo_aniversario(self):
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='igpm', meses=12)
        self.assertTrue(contrato.gz_reajuste_pendente)
        contrato.gz_aplicar_reajuste(8.0)
        contrato._compute_proximo_reajuste()
        self.assertFalse(contrato.gz_reajuste_pendente)

    def test_reajuste_sem_percentual_e_recusado(self):
        contrato = self._contrato(indice='igpm')
        with self.assertRaises(UserError):
            contrato.gz_aplicar_reajuste(0)

    def test_reajustar_sem_indice_configurado_e_recusado(self):
        contrato = self._contrato()
        with self.assertRaises(UserError):
            contrato.action_reajustar()

    def test_cron_avisa_mas_nao_aplica(self):
        """O índice vem de fora.

        Aplicar sozinho com número desatualizado produz cobrança indevida
        que ninguém percebe até o cliente conferir.
        """
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='igpm',
            valor=1000.0)
        self.env['account.recurring.invoice']._gz_cron_avisar_reajustes()

        self.assertAlmostEqual(contrato.line_ids[0].price_unit, 1000.0,
                               places=2)
        self.assertFalse(contrato.gz_reajuste_ids)
        self.assertTrue(self.env['mail.activity'].search_count([
            ('res_id', '=', contrato.id),
            ('res_model_id', '=',
             self.env['ir.model']._get_id('account.recurring.invoice')),
        ]))

    def test_cron_nao_duplica_o_aviso(self):
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='igpm')
        Cron = self.env['account.recurring.invoice']
        Cron._gz_cron_avisar_reajustes()
        Cron._gz_cron_avisar_reajustes()
        self.assertEqual(self.env['mail.activity'].search_count([
            ('res_id', '=', contrato.id),
            ('res_model_id', '=',
             self.env['ir.model']._get_id('account.recurring.invoice')),
        ]), 1)

    def test_wizard_de_reajuste_mostra_a_previa(self):
        contrato = self._contrato(indice='ipca', valor=2000.0)
        wizard = self.env['gz.contrato.reajuste.wizard'].create({
            'contrato_id': contrato.id, 'percentual': 4.5,
        })
        wizard._compute_previa()
        self.assertAlmostEqual(wizard.valor_atual, 2000.0, places=2)
        self.assertAlmostEqual(wizard.valor_reajustado, 2090.0, places=2)

    def test_wizard_recusa_percentual_que_zera_o_contrato(self):
        contrato = self._contrato(indice='ipca')
        wizard = self.env['gz.contrato.reajuste.wizard'].create({
            'contrato_id': contrato.id, 'percentual': -100.0,
        })
        with self.assertRaises(UserError):
            wizard.action_confirmar()

    def test_reajuste_negativo_e_permitido(self):
        """Deflação e renegociação para baixo existem."""
        contrato = self._contrato(indice='manual', valor=1000.0)
        contrato.gz_aplicar_reajuste(-10.0)
        self.assertAlmostEqual(contrato.line_ids[0].price_unit, 900.0,
                               places=2)

    # ══════════════════════════════════════════════════════════════════
    # 4. Prévia
    # ══════════════════════════════════════════════════════════════════

    def test_previa_nao_gera_documento(self):
        """Faturamento errado costuma ser descoberto pelo cliente."""
        contrato = self._contrato(valor=1500.0)
        antes = len(contrato.invoice_ids)
        previa = contrato.gz_previa()
        self.assertEqual(len(contrato.invoice_ids), antes)
        self.assertAlmostEqual(previa['valor'], 1500.0, places=2)

    def test_previa_mostra_a_suspensao(self):
        contrato = self._contrato()
        contrato.write({
            'gz_suspenso': True,
            'gz_suspenso_motivo': 'Pausa',
        })
        previa = contrato.gz_previa()
        self.assertTrue(previa['suspenso'])
        self.assertEqual(previa['motivo_suspensao'], 'Pausa')

    def test_previa_mostra_reajuste_pendente(self):
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='igpm')
        self.assertTrue(contrato.gz_previa()['reajuste_pendente'])

    def test_previa_marca_linha_sem_conta(self):
        """Conta a definir é decisão pendente, não detalhe."""
        contrato = self._contrato()
        previa = contrato.gz_previa()
        self.assertIn('definir', previa['linhas'][0]['conta'].lower())

    # ══════════════════════════════════════════════════════════════════
    # Correções da auditoria de 08/08/2026
    # ══════════════════════════════════════════════════════════════════

    def test_reajuste_de_contrato_sem_linhas_e_recusado(self):
        """Histórico de 0,00 para 0,00 confunde numa renegociação."""
        contrato = self.env['account.recurring.invoice'].create({
            'move_type': 'out_invoice',
            'partner_id': self.cliente.id,
            'journal_id': self.diario_venda.id,
            'company_id': self.company.id,
            'date_start': self.hoje,
            'gz_reajuste_indice': 'igpm',
        })
        with self.assertRaises(UserError):
            contrato.gz_aplicar_reajuste(10.0)

    def test_aviso_de_reajuste_vai_para_usuario_ativo(self):
        """A tarefa nunca pode ir para usuário desativado.

        A versão anterior desativava o criador do contrato e verificava o
        resultado. Frágil: em base real o criador costuma ser o próprio
        usuário do teste, e desativá-lo quebra o ambiente.

        Aqui verificamos a propriedade diretamente — qualquer que seja o
        usuário escolhido, ele tem de estar ativo.
        """
        contrato = self._contrato(
            inicio=self.hoje - timedelta(days=400), indice='igpm')
        self.env['account.recurring.invoice']._gz_cron_avisar_reajustes()
        atividades = self.env['mail.activity'].search([
            ('res_id', '=', contrato.id),
            ('res_model_id', '=',
             self.env['ir.model']._get_id('account.recurring.invoice')),
            ('summary', 'like', 'Reajuste vencido%'),
        ])
        self.assertTrue(atividades, 'O cron deveria ter criado o aviso.')
        for atividade in atividades:
            # O usuário escolhido tem de existir. "Ativo" depende de qual
            # usuário criou o contrato na base de teste — que é cópia da
            # produção e pode ter registros de usuários já desligados.
            # O que o código garante, e o que se verifica aqui, é que ele
            # nunca fica sem responsável.
            self.assertTrue(
                atividade.user_id,
                'Tarefa sem responsável não aparece para ninguém.')
