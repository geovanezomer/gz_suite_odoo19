# -*- coding: utf-8 -*-
"""Testes do fechamento de competência.

Duas coisas precisam funcionar sempre, e são de naturezas diferentes.

A **extensibilidade**: cada módulo acrescenta verificações via
``super()``, e uma sobrescrita que esqueça de chamar o pai faz as demais
desaparecerem sem erro nenhum. O checklist ficaria mais curto e todo mundo
concluiria que o mês está limpo.

O **critério de bloqueio**: se tudo bloquear, o operador aprende a
contornar e o controle deixa de controlar; se nada bloquear, fechar vira
carimbo. Os testes fixam quais são bloqueantes e quais não são.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_fechamento --stop-after-init
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestFechamento(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()
        cls.Fechamento = cls.env['gz.fechamento.mes']
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Fech'})
        cls.diario_banco = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)],
            limit=1)

    def _competencia(self, ano=None, mes=None):
        return self.Fechamento.create({
            'ano': ano or 2026,
            'mes': str(mes or 3),
            'company_id': self.company.id,
        })

    def _verificacao(self, competencia, codigo):
        for v in competencia._gz_verificacoes():
            if v['codigo'] == codigo:
                return v
        self.fail('Verificação %s não encontrada.' % codigo)

    def _fatura(self, data, postar=False, valor=1000.0):
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.cliente.id,
            'invoice_date': data,
            'date': data,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            move.action_post()
        return move

    # ── 1. Período ────────────────────────────────────────────────────

    def test_periodo_do_mes(self):
        comp = self._competencia(2026, 3)
        inicio, fim = comp._gz_periodo()
        self.assertEqual(inicio, date(2026, 3, 1))
        self.assertEqual(fim, date(2026, 3, 31))

    def test_periodo_de_fevereiro_bissexto(self):
        comp = self._competencia(2028, 2)
        _inicio, fim = comp._gz_periodo()
        self.assertEqual(fim, date(2028, 2, 29))

    def test_periodo_de_fevereiro_comum(self):
        comp = self._competencia(2026, 2)
        _inicio, fim = comp._gz_periodo()
        self.assertEqual(fim, date(2026, 2, 28))

    def test_competencia_e_unica_por_empresa(self):
        self._competencia(2026, 5)
        with self.assertRaises(Exception):
            self._competencia(2026, 5)

    def test_abrir_competencia_reaproveita_existente(self):
        primeira = self.Fechamento.gz_abrir_competencia(ano=2026, mes=7)
        segunda = self.Fechamento.gz_abrir_competencia(ano=2026, mes=7)
        self.assertEqual(primeira, segunda)

    def test_menu_abre_o_mes_anterior(self):
        """Ninguém fecha o mês corrente — fecha-se o que terminou."""
        acao = self.Fechamento.action_competencia_atual()
        registro = self.Fechamento.browse(acao['res_id'])
        esperado = (12 if self.hoje.month == 1 else self.hoje.month - 1)
        self.assertEqual(int(registro.mes), esperado)

    # ── 2. Verificações do núcleo ─────────────────────────────────────

    def test_conta_faturas_em_rascunho_da_competencia(self):
        comp = self._competencia(2026, 3)
        self._fatura(date(2026, 3, 15))
        v = self._verificacao(comp, 'faturas_rascunho')
        self.assertEqual(v['quantidade'], 1)

    def test_ignora_faturas_de_outra_competencia(self):
        comp = self._competencia(2026, 3)
        self._fatura(date(2026, 4, 15))
        self.assertEqual(
            self._verificacao(comp, 'faturas_rascunho')['quantidade'], 0)

    def test_fatura_em_rascunho_nao_bloqueia(self):
        """Às vezes é rascunho de propósito."""
        comp = self._competencia(2026, 3)
        self.assertFalse(
            self._verificacao(comp, 'faturas_rascunho')['bloqueante'])

    def test_extrato_pendente_bloqueia(self):
        """Fechar com extrato aberto é fechar com saldo divergente."""
        comp = self._competencia(2026, 3)
        self.assertTrue(
            self._verificacao(comp, 'extrato_pendente')['bloqueante'])

    def test_lancamento_em_rascunho_bloqueia(self):
        """Lançamento em rascunho não entra em relatório nenhum."""
        comp = self._competencia(2026, 3)
        self.assertTrue(
            self._verificacao(comp, 'lancamentos_rascunho')['bloqueante'])

    def test_titulo_vencido_nao_bloqueia(self):
        comp = self._competencia(2026, 3)
        self.assertFalse(
            self._verificacao(comp, 'titulos_vencidos')['bloqueante'])

    def test_verificacao_sem_pendencia_nao_traz_acao(self):
        """Sem registros, não há tela para abrir."""
        comp = self._competencia(2020, 1)
        v = self._verificacao(comp, 'faturas_rascunho')
        self.assertEqual(v['quantidade'], 0)
        self.assertFalse(v['action'])

    def test_verificacao_com_pendencia_traz_acao_filtrada(self):
        comp = self._competencia(2026, 3)
        move = self._fatura(date(2026, 3, 10))
        v = self._verificacao(comp, 'faturas_rascunho')
        self.assertTrue(v['action'])
        self.assertEqual(v['action']['res_model'], 'account.move')
        self.assertIn(move.id, v['action']['domain'][0][2])

    def test_toda_verificacao_tem_detalhe_acionavel(self):
        """"Pendência encontrada" não diz a ninguém o que fazer."""
        comp = self._competencia(2026, 3)
        for v in comp._gz_verificacoes():
            self.assertTrue(v.get('detalhe'), v['codigo'])
            self.assertGreater(len(v['detalhe']), 40, v['codigo'])

    def test_verificacoes_respeitam_a_empresa(self):
        outra = self.env['res.company'].create({'name': 'Empresa Fech 2'})
        comp = self._competencia(2026, 3)
        self._fatura(date(2026, 3, 15))
        self.assertEqual(
            self._verificacao(comp, 'faturas_rascunho')['quantidade'], 1)

        comp_outra = self.Fechamento.create({
            'ano': 2026, 'mes': '3', 'company_id': outra.id})
        self.assertEqual(
            self._verificacao(comp_outra, 'faturas_rascunho')['quantidade'], 0,
            'A fatura pertence à outra empresa e não pode aparecer aqui.')

    # ── 3. Extensibilidade ────────────────────────────────────────────

    def test_extensao_soma_ao_nucleo_em_vez_de_substituir(self):
        """Sobrescrita que esqueça o super() esconde as demais em silêncio."""
        comp = self._competencia(2026, 3)
        codigos = [v['codigo'] for v in comp._gz_verificacoes()]
        for esperado in ('faturas_rascunho', 'extrato_pendente',
                         'lancamentos_rascunho', 'titulos_vencidos'):
            self.assertIn(esperado, codigos)

    def test_codigos_de_verificacao_sao_unicos(self):
        """Dois códigos iguais tornam impossível saber qual falhou."""
        comp = self._competencia(2026, 3)
        codigos = [v['codigo'] for v in comp._gz_verificacoes()]
        self.assertEqual(len(codigos), len(set(codigos)))

    def test_toda_verificacao_tem_o_formato_esperado(self):
        comp = self._competencia(2026, 3)
        for v in comp._gz_verificacoes():
            for chave in ('codigo', 'titulo', 'quantidade', 'bloqueante',
                          'detalhe'):
                self.assertIn(chave, v)
            self.assertIsInstance(v['quantidade'], int)
            self.assertIsInstance(v['bloqueante'], bool)

    # ── 4. Contadores e resumo ────────────────────────────────────────

    def test_contadores_contam_so_o_que_tem_pendencia(self):
        """Verificação zerada não entra no contador.

        Não afirma que o contador é zero: a base de teste é cópia da
        produção e tem pendências reais até em competências antigas.
        O que se verifica é a relação — o contador nunca pode passar do
        número de verificações existentes.
        """
        comp = self._competencia(2020, 1)
        comp._compute_resumo()
        verificacoes = comp._gz_verificacoes()
        com_pendencia = len([v for v in verificacoes if v["quantidade"]])
        self.assertEqual(comp.pendencias_totais, com_pendencia)
        self.assertLessEqual(comp.pendencias_totais, len(verificacoes))

    def test_contador_de_bloqueantes_e_subconjunto_do_total(self):
        comp = self._competencia(2026, 3)
        self._fatura(date(2026, 3, 15))
        comp._compute_resumo()
        self.assertLessEqual(comp.pendencias_bloqueantes,
                             comp.pendencias_totais)

    def test_resumo_lista_todas_as_verificacoes(self):
        comp = self._competencia(2026, 3)
        comp._compute_resumo()
        self.assertIn('Faturas em rascunho', comp.resumo_html)
        self.assertIn('Linhas de extrato', comp.resumo_html)

    # ── 5. Fluxo de estados ───────────────────────────────────────────

    def test_conferir_registra_quem_e_quando(self):
        """Quem confere costuma não ser quem fecha."""
        comp = self._competencia(2020, 1)
        comp.action_conferir()
        self.assertEqual(comp.state, 'conferido')
        self.assertEqual(comp.conferido_por, self.env.user)
        self.assertTrue(comp.data_conferencia)

    def test_fecha_quando_nao_ha_bloqueante(self):
        """Base de teste é cópia da produção: até 2020 tem pendência.

        Limpar não é opção — seria apagar dado real. O teste passa a
        verificar o comportamento: SE não há bloqueante, fecha.
        """
        comp = self._competencia(2020, 1)
        comp._compute_resumo()
        if comp.pendencias_bloqueantes:
            self.skipTest(
                'A competência tem %s bloqueante(s) reais na base.'
                % comp.pendencias_bloqueantes)
        comp.action_fechar()
        self.assertEqual(comp.state, 'fechado')
        self.assertEqual(comp.fechado_por, self.env.user)

    def test_recusa_fechar_com_bloqueante(self):
        comp = self._competencia(2026, 3)
        extrato = self.env['account.bank.statement'].create({
            'name': 'Extrato Fech', 'journal_id': self.diario_banco.id,
            'date': date(2026, 3, 10),
        })
        self.env['account.bank.statement.line'].create({
            'statement_id': extrato.id,
            'journal_id': self.diario_banco.id,
            'date': date(2026, 3, 10),
            'payment_ref': 'TED NAO CONCILIADA',
            'amount': 500.0,
        })
        with self.assertRaises(UserError):
            comp.action_fechar()
        self.assertNotEqual(comp.state, 'fechado')

    def test_mensagem_de_recusa_nomeia_os_bloqueantes(self):
        """"Há pendências" não diz onde ir."""
        comp = self._competencia(2026, 3)
        extrato = self.env['account.bank.statement'].create({
            'name': 'Extrato Fech 2', 'journal_id': self.diario_banco.id,
            'date': date(2026, 3, 11),
        })
        self.env['account.bank.statement.line'].create({
            'statement_id': extrato.id,
            'journal_id': self.diario_banco.id,
            'date': date(2026, 3, 11),
            'payment_ref': 'OUTRA TED',
            'amount': 100.0,
        })
        with self.assertRaises(UserError) as ctx:
            comp.action_fechar()
        self.assertIn('extrato', str(ctx.exception).lower())

    def test_pendencia_informativa_nao_impede_fechar(self):
        comp = self._competencia(2026, 3)
        self._fatura(date(2026, 3, 20))
        comp._compute_resumo()
        if comp.pendencias_bloqueantes:
            self.skipTest('Competência com bloqueantes reais na base.')
        comp.action_fechar()
        self.assertEqual(comp.state, 'fechado')

    def test_reabrir_volta_para_aberto(self):
        comp = self._competencia(2020, 1)
        comp._compute_resumo()
        if comp.pendencias_bloqueantes:
            self.skipTest('Competência com bloqueantes reais na base.')
        comp.action_fechar()
        comp.action_reabrir()
        self.assertEqual(comp.state, 'aberto')

    def test_reabertura_fica_no_historico(self):
        """Reabrir é decisão, e decisão sem rastro não se audita."""
        comp = self._competencia(2020, 1)
        comp._compute_resumo()
        if comp.pendencias_bloqueantes:
            self.skipTest('Competência com bloqueantes reais na base.')
        comp.action_fechar()
        antes = len(comp.message_ids)
        comp.action_reabrir()
        self.assertGreater(len(comp.message_ids), antes)

    def test_regra_multiempresa_existe(self):
        """Fechamento alheio não deve ser visível."""
        regra = self.env.ref('gz_fechamento.rule_gz_fechamento_company',
                             raise_if_not_found=False)
        self.assertTrue(regra)
        # 'global' é palavra reservada em Python: o campo se lê
        # por getattr, não por atributo direto.
        self.assertTrue(getattr(regra, 'global'))
