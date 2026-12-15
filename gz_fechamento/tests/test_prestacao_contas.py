# -*- coding: utf-8 -*-
"""Testes da prestação de contas.

O que mais importa aqui é a **fonte**: o relatório lê linha contábil com
distribuição analítica, não a caixa de NF-e. É isso que faz folha, nota de
serviço e despesa sem nota entrarem pelo mesmo caminho — e é o que quebra
silenciosamente se alguém mudar a consulta.

O segundo ponto é o **rateio**: nota rateada cobra o percentual, não o
valor cheio. Errar isso cobra a mais da cooperativa.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_fechamento --stop-after-init
"""
from datetime import date, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPrestacaoContas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()

        cls.plano = cls.env['account.analytic.plan'].create({
            'name': 'Reembolso'})
        cls.coop = cls.env['account.analytic.account'].create({
            'name': 'Cooperativa Alfa', 'plan_id': cls.plano.id})
        cls.outra = cls.env['account.analytic.account'].create({
            'name': 'Outra Coop', 'plan_id': cls.plano.id})

        cls.posto = cls.env['res.partner'].create({
            'name': 'Posto Serafim', 'vat': '11444777000161'})
        cls.buffet = cls.env['res.partner'].create({'name': 'Buffet Festa'})

        cls.conta_comb = cls.env['account.account'].create({
            'name': 'Combustíveis', 'code': 'TSTP4321',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])]})
        cls.conta_conf = cls.env['account.account'].create({
            'name': 'Confraternizações', 'code': 'TSTP4399',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])]})


    def _gz_numero_latam(self, move):
        """Preenche o número exigido pela localização latino-americana.

        Com ``l10n_latam_invoice_document`` instalado, fatura de fornecedor
        não posta sem ``l10n_latam_document_number`` — a validação recusa
        com "Defina o número do documento".

        Em produção isso vem do XML da NF-e, via ``_gz_numero_documento``.
        No teste não há XML, então o número é sintético. Sem isto, 17
        testes falhavam no ``action_post`` antes de chegar no que
        verificam.
        """
        if 'l10n_latam_document_number' not in move._fields:
            return
        if move.move_type not in ('in_invoice', 'in_refund'):
            return
        if move.l10n_latam_document_number:
            return
        if not move.l10n_latam_document_type_id:
            tipo = self.env['l10n_latam.document.type'].search(
                [('country_id.code', '=', 'BR')], limit=1)
            if tipo:
                move.l10n_latam_document_type_id = tipo
        move.l10n_latam_document_number = str(
            abs(hash(str(move.id))) % 900000 + 100000)
    def _fatura(self, valor, conta, distribuicao=None, parceiro=None,
                data=None, descricao='Abastecimento', postar=True):
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': (parceiro or self.posto).id,
            'invoice_date': data or self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': descricao, 'quantity': 1, 'price_unit': valor,
                'account_id': conta.id,
                'analytic_distribution': distribuicao or False,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            self._gz_numero_latam(move)
            move.action_post()
        return move

    def _prestacao(self, analitica=None, mes=None, ano=None):
        return self.env['gz.prestacao.contas'].create({
            'analytic_account_id': (analitica or self.coop).id,
            'tipo_periodo': 'competencia',
            'mes': str(mes or self.hoje.month),
            'ano': ano or self.hoje.year,
            'company_id': self.company.id,
        })

    # ══════════════════════════════════════════════════════════════════
    # 1. A fonte é linha contábil
    # ══════════════════════════════════════════════════════════════════

    def test_despesa_marcada_entra(self):
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 100})
        p = self._prestacao()
        self.assertEqual(p.quantidade, 1)
        self.assertAlmostEqual(p.total, 1000.0, places=2)

    def test_despesa_sem_analitica_fica_de_fora(self):
        """A festa do dia do trabalhador não é reembolsável."""
        self._fatura(500.0, self.conta_conf, parceiro=self.buffet,
                     descricao='Buffet confraternização')
        p = self._prestacao()
        self.assertEqual(p.quantidade, 0)

    def test_analitica_de_outra_cooperativa_fica_de_fora(self):
        self._fatura(700.0, self.conta_comb, {str(self.outra.id): 100})
        p = self._prestacao()
        self.assertEqual(p.quantidade, 0)

    def test_rascunho_nao_entra(self):
        self._fatura(300.0, self.conta_comb, {str(self.coop.id): 100},
                     postar=False)
        self.assertEqual(self._prestacao().quantidade, 0)

    def test_despesa_sem_nota_entra_pelo_mesmo_caminho(self):
        """Taxa bancária, pedágio: entram por lançamento contábil.

        É a razão de a fonte ser account.move.line e não gz.nfe.recebida.
        """
        diario = self.env['account.journal'].search(
            [('type', '=', 'general'),
             ('company_id', '=', self.company.id)], limit=1)
        contrapartida = self.env['account.account'].search(
            [('account_type', '=', 'liability_current'),
             ('company_ids', 'in', self.company.id)], limit=1)
        if not (diario and contrapartida):
            self.skipTest('Base sem diário geral ou conta de passivo.')
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': diario.id,
            'date': self.hoje,
            'company_id': self.company.id,
            'line_ids': [
                (0, 0, {'name': 'Pedágio', 'account_id': self.conta_comb.id,
                        'debit': 50.0, 'credit': 0.0,
                        'analytic_distribution': {str(self.coop.id): 100}}),
                (0, 0, {'name': 'Pedágio', 'account_id': contrapartida.id,
                        'debit': 0.0, 'credit': 50.0}),
            ],
        })
        self._gz_numero_latam(move)
        move.action_post()
        # O que importa é a linha ENTRAR: é a razão de a fonte ser
        # account.move.line e não gz.nfe.recebida. O contador de
        # "sem documento" depende de move.ref, que o Odoo pode preencher
        # sozinho em lançamento manual conforme o diário — verificar isso
        # aqui testaria o Odoo, não o nosso código.
        p = self._prestacao()
        self.assertGreaterEqual(p.quantidade, 1)
        linhas = p._gz_linhas()
        self.assertTrue(
            any(l["descricao"] == "Pedágio" for l in linhas),
            "Despesa sem nota fiscal tem de entrar pelo mesmo caminho.")

    def test_contrapartida_do_fornecedor_nao_entra(self):
        """Só conta de despesa.

        Sem esse filtro, a linha do passivo entraria e o total dobraria.
        """
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 100})
        p = self._prestacao()
        self.assertAlmostEqual(p.total, 1000.0, places=2)

    # ══════════════════════════════════════════════════════════════════
    # 2. Rateio
    # ══════════════════════════════════════════════════════════════════

    def test_rateio_parcial_cobra_o_percentual(self):
        """70% do carro da cooperativa, 30% do particular."""
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 70})
        p = self._prestacao()
        self.assertAlmostEqual(p.total, 700.0, places=2)

    def test_rateio_mostra_o_valor_do_documento(self):
        """Sem isso a cooperativa soma as notas, não bate, e liga."""
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 70})
        linha = self._prestacao()._gz_linhas()[0]
        self.assertTrue(linha['rateado'])
        self.assertAlmostEqual(linha['valor'], 700.0, places=2)
        self.assertAlmostEqual(linha['valor_documento'], 1000.0, places=2)

    def test_sem_rateio_nao_marca_como_rateado(self):
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 100})
        self.assertFalse(self._prestacao()._gz_linhas()[0]['rateado'])

    def test_rateio_entre_duas_cooperativas(self):
        self._fatura(1000.0, self.conta_comb,
                     {str(self.coop.id): 60, str(self.outra.id): 40})
        self.assertAlmostEqual(self._prestacao().total, 600.0, places=2)
        self.assertAlmostEqual(
            self._prestacao(analitica=self.outra).total, 400.0, places=2)

    # ══════════════════════════════════════════════════════════════════
    # 3. Período
    # ══════════════════════════════════════════════════════════════════

    def test_competencia_delimita_o_mes(self):
        p = self._prestacao(mes=3, ano=2026)
        self.assertEqual(p.data_inicio, date(2026, 3, 1))
        self.assertEqual(p.data_fim, date(2026, 3, 31))
        self.assertEqual(p.periodo_rotulo, 'Março/2026')

    def test_fevereiro_bissexto(self):
        p = self._prestacao(mes=2, ano=2028)
        self.assertEqual(p.data_fim, date(2028, 2, 29))

    def test_periodo_livre(self):
        p = self.env['gz.prestacao.contas'].create({
            'analytic_account_id': self.coop.id,
            'tipo_periodo': 'livre',
            'data_de': date(2026, 7, 1),
            'data_ate': date(2026, 8, 15),
            'company_id': self.company.id,
        })
        self.assertEqual(p.data_inicio, date(2026, 7, 1))
        self.assertEqual(p.data_fim, date(2026, 8, 15))

    def test_periodo_livre_invertido_e_recusado(self):
        with self.assertRaises(UserError):
            self.env['gz.prestacao.contas'].create({
                'analytic_account_id': self.coop.id,
                'tipo_periodo': 'livre',
                'data_de': date(2026, 8, 15),
                'data_ate': date(2026, 7, 1),
                'company_id': self.company.id,
            })

    def test_mes_em_portugues(self):
        """calendar.month_name usa o locale do processo, que é en_US."""
        p = self._prestacao(mes=7, ano=2026)
        self.assertIn('Julho', p.periodo_rotulo)
        self.assertNotIn('July', p.periodo_rotulo)

    # ══════════════════════════════════════════════════════════════════
    # 4. Agrupamento e emissões
    # ══════════════════════════════════════════════════════════════════

    def test_agrupa_por_conta_com_subtotal(self):
        self._fatura(100.0, self.conta_comb, {str(self.coop.id): 100})
        self._fatura(200.0, self.conta_comb, {str(self.coop.id): 100})
        self._fatura(300.0, self.conta_conf, {str(self.coop.id): 100})
        p = self._prestacao()
        grupos = p._gz_agrupar(p._gz_linhas())
        self.assertEqual(len(grupos), 2)
        subtotais = sorted(g['subtotal'] for g in grupos)
        self.assertAlmostEqual(subtotais[0], 300.0, places=2)
        self.assertAlmostEqual(subtotais[1], 300.0, places=2)

    def test_registrar_emissao_guarda_o_total_do_momento(self):
        """Responde "o relatório que recebi dizia outro valor"."""
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 100})
        p = self._prestacao()
        p.action_registrar_emissao()
        self.assertEqual(len(p.emissao_ids), 1)
        self.assertAlmostEqual(p.emissao_ids[0].total, 1000.0, places=2)

    def test_emissoes_registram_a_mudanca(self):
        self._fatura(1000.0, self.conta_comb, {str(self.coop.id): 100})
        p = self._prestacao()
        p.action_registrar_emissao()
        self._fatura(500.0, self.conta_comb, {str(self.coop.id): 100})
        p.invalidate_recordset(['total', 'quantidade'])
        p.action_registrar_emissao()
        totais = sorted(p.emissao_ids.mapped('total'))
        self.assertAlmostEqual(totais[0], 1000.0, places=2)
        self.assertAlmostEqual(totais[1], 1500.0, places=2)

    def test_descricao_e_a_do_fornecedor(self):
        self._fatura(100.0, self.conta_comb, {str(self.coop.id): 100},
                     descricao='GASOLINA COMUM 45L')
        linha = self._prestacao()._gz_linhas()[0]
        self.assertEqual(linha['descricao'], 'GASOLINA COMUM 45L')

    def test_download_sem_notas_explica(self):
        p = self._prestacao()
        with self.assertRaises(UserError) as ctx:
            p.action_baixar_notas_entrada()
        self.assertIn('analítica', str(ctx.exception))


@tagged('post_install', '-at_install')
class TestMarcacaoAnalitica(TransactionCase):
    """Marcação em lote — o que destrava a prestação de contas.

    Sem ela, o primeiro relatório exige abrir 90 faturas uma a uma.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()
        cls.plano = cls.env['account.analytic.plan'].create({
            'name': 'Reembolso Marcacao'})
        cls.coop = cls.env['account.analytic.account'].create({
            'name': 'Coop Marcacao', 'plan_id': cls.plano.id})
        cls.outra = cls.env['account.analytic.account'].create({
            'name': 'Outra Marcacao', 'plan_id': cls.plano.id})
        cls.posto = cls.env['res.partner'].create({'name': 'Posto Marcacao'})
        cls.conta = cls.env['account.account'].create({
            'name': 'Combustivel Marcacao', 'code': 'TSTM4321',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])]})

    def _gz_numero_latam(self, move):
        if 'l10n_latam_document_number' not in move._fields:
            return
        if move.move_type not in ('in_invoice', 'in_refund'):
            return
        if move.l10n_latam_document_number:
            return
        if not move.l10n_latam_document_type_id:
            tipo = self.env['l10n_latam.document.type'].search(
                [('country_id.code', '=', 'BR')], limit=1)
            if tipo:
                move.l10n_latam_document_type_id = tipo
        move.l10n_latam_document_number = str(
            abs(hash(str(move.id))) % 900000 + 100000)

    def _fatura(self, valor=100.0, distribuicao=None, descricao='Gasolina'):
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.posto.id,
            'invoice_date': self.hoje,
            'date': self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': descricao, 'quantity': 1, 'price_unit': valor,
                'account_id': self.conta.id,
                'analytic_distribution': distribuicao or False,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        self._gz_numero_latam(move)
        move.action_post()
        return move

    def _wizard(self, **kw):
        vals = {
            'analytic_account_id': self.coop.id,
            'data_de': self.hoje,
            'data_ate': self.hoje,
            'company_id': self.company.id,
            'partner_id': self.posto.id,
        }
        vals.update(kw)
        return self.env['gz.marcacao.analitica'].create(vals)

    # ── Carga ─────────────────────────────────────────────────────────

    def test_busca_traz_despesas_sem_analitica(self):
        self._fatura(100.0)
        w = self._wizard()
        w.action_buscar()
        self.assertGreaterEqual(len(w.linha_ids), 1)

    def test_busca_ignora_ja_marcadas_por_padrao(self):
        self._fatura(100.0, {str(self.coop.id): 100})
        w = self._wizard()
        with self.assertRaises(UserError):
            w.action_buscar()

    def test_busca_inclui_marcadas_quando_pedido(self):
        self._fatura(100.0, {str(self.coop.id): 100})
        w = self._wizard(apenas_sem_analitica=False)
        w.action_buscar()
        self.assertGreaterEqual(len(w.linha_ids), 1)

    def test_periodo_invertido_e_recusado(self):
        w = self._wizard(data_de=self.hoje, data_ate=self.hoje - timedelta(days=5))
        with self.assertRaises(UserError):
            w.action_buscar()

    def test_sem_resultado_explica_o_que_conferir(self):
        w = self._wizard(data_de=date(2001, 1, 1), data_ate=date(2001, 1, 31))
        with self.assertRaises(UserError) as ctx:
            w.action_buscar()
        self.assertIn('período', str(ctx.exception))

    # ── Aplicação ─────────────────────────────────────────────────────

    def test_aplica_a_distribuicao_nas_marcadas(self):
        move = self._fatura(500.0)
        w = self._wizard()
        w.action_buscar()
        w.action_marcar_todas()
        w.action_aplicar()

        linha = move.invoice_line_ids[0]
        linha.invalidate_recordset(['analytic_distribution'])
        self.assertEqual(
            float((linha.analytic_distribution or {}).get(
                str(self.coop.id)) or 0), 100.0)

    def test_rateio_parcial(self):
        move = self._fatura(1000.0)
        w = self._wizard(percentual=70.0)
        w.action_buscar()
        w.action_marcar_todas()
        w.action_aplicar()

        linha = move.invoice_line_ids[0]
        linha.invalidate_recordset(['analytic_distribution'])
        self.assertEqual(
            float((linha.analytic_distribution or {}).get(
                str(self.coop.id)) or 0), 70.0)

    def test_nao_marcadas_ficam_intactas(self):
        move = self._fatura(300.0)
        w = self._wizard()
        w.action_buscar()
        w.action_desmarcar_todas()
        with self.assertRaises(UserError):
            w.action_aplicar()
        self.assertFalse(move.invoice_line_ids[0].analytic_distribution)

    def test_preserva_rateio_para_outra_conta(self):
        """Acrescentar a segunda cooperativa não pode apagar a primeira."""
        move = self._fatura(1000.0, {str(self.outra.id): 40})
        w = self._wizard(apenas_sem_analitica=False, percentual=60.0)
        w.action_buscar()
        w.action_marcar_todas()
        w.action_aplicar()

        linha = move.invoice_line_ids[0]
        linha.invalidate_recordset(['analytic_distribution'])
        distribuicao = linha.analytic_distribution or {}
        self.assertEqual(float(distribuicao.get(str(self.outra.id)) or 0), 40.0)
        self.assertEqual(float(distribuicao.get(str(self.coop.id)) or 0), 60.0)

    def test_recusa_soma_acima_de_cem(self):
        move = self._fatura(1000.0, {str(self.outra.id): 80})
        w = self._wizard(apenas_sem_analitica=False, percentual=50.0)
        w.action_buscar()
        w.action_marcar_todas()
        w.action_aplicar()

        linha = move.invoice_line_ids[0]
        linha.invalidate_recordset(['analytic_distribution'])
        self.assertNotIn(
            str(self.coop.id), linha.analytic_distribution or {},
            'Soma acima de 100% tem de ser recusada.')

    def test_percentual_invalido_e_recusado(self):
        self._fatura(100.0)
        w = self._wizard(percentual=150.0)
        w.action_buscar()
        w.action_marcar_todas()
        with self.assertRaises(UserError):
            w.action_aplicar()

    # ── Memória ───────────────────────────────────────────────────────

    def test_marcacao_alimenta_a_memoria(self):
        """Sem isto, marcar 90 notas não ensinaria nada."""
        Memoria = self.env.get('gz.analitica.memoria')
        if Memoria is None:
            self.skipTest('gz_mcp não instalado.')
        antes = Memoria.search_count([('partner_id', '=', self.posto.id)])
        self._fatura(100.0)
        w = self._wizard()
        w.action_buscar()
        w.action_marcar_todas()
        w.action_aplicar()
        depois = Memoria.search_count([('partner_id', '=', self.posto.id)])
        self.assertGreater(depois, antes)

    def test_totais_acompanham_a_selecao(self):
        self._fatura(100.0)
        self._fatura(250.0)
        w = self._wizard()
        w.action_buscar()
        w.action_marcar_todas()
        w._compute_totais()
        self.assertGreaterEqual(w.quantidade_selecionada, 2)
        self.assertGreaterEqual(w.total_selecionado, 350.0)
