# -*- coding: utf-8 -*-
"""Testes da conciliação bancária — ``conciliar_sugerir`` e ``conciliar_aplicar``.

O par forma o segundo caminho de escrita contábil exposto ao assistente.
Diferente de ``titulo_baixar``, aqui as falhas levantam ``UserError`` em vez
de retornar silêncio — o que já é o comportamento correto. O risco desta
dupla está na assimetria entre as duas etapas: ``sugerir`` valida natureza,
valor, data e parceiro; ``aplicar`` aceita os ids que receber.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init

Convenção: testes ``EXPECTATIVA`` fixam o comportamento correto e falham
contra o código atual. Ver ``doc/auditoria-conciliacao.md``.
"""
from datetime import date, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged
from ._ponte import pular_se_ponte


@tagged('post_install', '-at_install')
class TestConciliacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ai.tool.access"].sudo().search([
            ("model_name", "in", [
                "account.move", "account.move.line", "account.payment",
                "account.bank.statement.line", "account.journal",
                "gz.nfe.recebida", "gz.conta.memoria",
                "gz.conciliacao.memoria", "gz.analitica.memoria",
            ])]).write({
                "allow_read": True, "allow_create": True,
                "allow_update": True})

        cls.company = cls.env.company
        cls.hoje = date.today()

        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Concilia'})
        cls.outro_cliente = cls.env['res.partner'].create({'name': 'Outro Cliente'})
        cls.fornecedor = cls.env['res.partner'].create({'name': 'Fornec Concilia'})

        cls.diario = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        if not cls.diario:
            cls.diario = cls.env['account.journal'].create({
                'name': 'Banco Concilia', 'type': 'bank', 'code': 'BNKC',
                'company_id': cls.company.id,
            })

        cls.Tool = cls.env['ai.tool']

    # ── Helpers ───────────────────────────────────────────────────────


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
    def _fatura(self, tipo='out_invoice', valor=1000.0, parceiro=None,
                dias_vencimento=0, data=None):
        parceiro = parceiro or (self.cliente if tipo == 'out_invoice'
                                else self.fornecedor)
        data = data or self.hoje
        move = self.env['account.move'].create({
            'move_type': tipo,
            'partner_id': parceiro.id,
            'invoice_date': data,
            'date': data,
            'invoice_date_due': data + timedelta(days=dias_vencimento),
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço concilia', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        self._gz_numero_latam(move)
        move.action_post()
        return move

    def _parcela(self, move):
        return move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term')[0]

    def _linha_extrato(self, valor, parceiro=None, descricao='TED RECEBIDA',
                       data=None):
        extrato = self.env['account.bank.statement'].create({
            'name': 'Extrato teste %s' % valor,
            'journal_id': self.diario.id,
            'date': data or self.hoje,
        })
        linha = self.env['account.bank.statement.line'].create({
            'statement_id': extrato.id,
            'journal_id': self.diario.id,
            'date': data or self.hoje,
            'payment_ref': descricao,
            'amount': valor,
            'partner_id': parceiro.id if parceiro else False,
        })
        return linha

    def _sugerir(self, **params):
        tool = self.Tool.search([('name', '=', 'conciliar_sugerir')], limit=1)
        self.assertTrue(tool, 'Ferramenta conciliar_sugerir não registrada.')
        return tool._gz_conciliar_sugerir(params)

    def _aplicar(self, **params):
        tool = self.Tool.search([('name', '=', 'conciliar_aplicar')], limit=1)
        self.assertTrue(tool, 'Ferramenta conciliar_aplicar não registrada.')
        return tool._gz_conciliar_aplicar(params)

    # ── 1. Sugestão ───────────────────────────────────────────────────

    def test_sugere_titulo_de_valor_identico(self):
        pular_se_ponte(self)
        move = self._fatura(valor=1000.0)
        linha = self._linha_extrato(1000.0, self.cliente)

        res = self._sugerir(statement_line_id=linha.id)

        self.assertTrue(res['sugestoes'])
        topo = res['sugestoes'][0]
        self.assertEqual(topo['move_line_id'], self._parcela(move).id)
        self.assertTrue(topo['casamento_exato'])
        self.assertTrue(any('idêntico' in r for r in topo['razoes']))
        self.assertGreaterEqual(topo['pontuacao'], 50)

    def test_recebimento_busca_contas_a_receber(self):
        """Sinal do valor determina a natureza. Entrada = recebível."""
        self._fatura(tipo='out_invoice', valor=500.0)
        self._fatura(tipo='in_invoice', valor=500.0)
        linha = self._linha_extrato(500.0)

        res = self._sugerir(statement_line_id=linha.id)

        self.assertEqual(res['linha_extrato']['natureza'], 'recebimento')
        self.assertEqual(res['buscou_por'], 'contas a receber')
        for s in res['sugestoes']:
            aml = self.env['account.move.line'].browse(s['move_line_id'])
            self.assertEqual(aml.account_id.account_type, 'asset_receivable')

    def test_pagamento_busca_contas_a_pagar(self):
        self._fatura(tipo='in_invoice', valor=700.0)
        linha = self._linha_extrato(-700.0, descricao='PAGTO FORNECEDOR')

        res = self._sugerir(statement_line_id=linha.id)

        self.assertEqual(res['linha_extrato']['natureza'], 'pagamento')
        for s in res['sugestoes']:
            aml = self.env['account.move.line'].browse(s['move_line_id'])
            self.assertEqual(aml.account_id.account_type, 'liability_payable')

    def test_mesmo_parceiro_pontua_mais(self):
        pular_se_ponte(self)
        self._fatura(valor=800.0, parceiro=self.cliente)
        self._fatura(valor=800.0, parceiro=self.outro_cliente)
        linha = self._linha_extrato(800.0, self.cliente)

        res = self._sugerir(statement_line_id=linha.id)
        topo = res['sugestoes'][0]
        self.assertEqual(topo['parceiro'], self.cliente.display_name)
        self.assertTrue(any('parceiro' in r for r in topo['razoes']))

    def test_valor_muito_distante_nao_e_sugerido(self):
        """Título menor que a linha e fora da tolerância não pontua."""
        self._fatura(valor=100.0)
        linha = self._linha_extrato(5000.0, self.cliente)

        res = self._sugerir(statement_line_id=linha.id)
        ids = [s['move_line_id'] for s in res['sugestoes']]
        self.assertNotIn(self._parcela(
            self.env['account.move'].search(
                [('partner_id', '=', self.cliente.id)], limit=1)).id, ids)

    def test_sugerir_nao_grava_nada(self):
        move = self._fatura(valor=1000.0)
        linha = self._linha_extrato(1000.0, self.cliente)
        parcela = self._parcela(move)

        self._sugerir(statement_line_id=linha.id)

        self.assertFalse(parcela.reconciled)
        self.assertFalse(linha.is_reconciled)

    def test_janela_de_data_limita_candidatos(self):
        # Data na CRIAÇÃO, não por write depois de postar: o Odoo 19
        # recusa alterar campos readonly em movimentação postada.
        move = self._fatura(valor=300.0,
                            data=self.hoje - timedelta(days=400))
        linha = self._linha_extrato(300.0, self.cliente)

        res = self._sugerir(statement_line_id=linha.id, janela_dias=30)
        ids = [s['move_line_id'] for s in res['sugestoes']]
        self.assertNotIn(self._parcela(move).id, ids)

    # ── 2. Aplicação ──────────────────────────────────────────────────

    def test_aplica_conciliacao_e_quita_titulo(self):
        move = self._fatura(valor=1000.0)
        parcela = self._parcela(move)
        linha = self._linha_extrato(1000.0, self.cliente)

        res = self._aplicar(statement_line_id=linha.id,
                            move_line_ids=[parcela.id])

        self.assertTrue(res['sucesso'])
        self.assertTrue(parcela.reconciled)
        self.assertEqual(move.payment_state, 'paid')
        self.assertTrue(res['titulos_conciliados'][0]['quitado'])

    def test_recusa_titulo_ja_conciliado(self):
        move = self._fatura(valor=1000.0)
        parcela = self._parcela(move)
        linha_a = self._linha_extrato(1000.0, self.cliente)
        self._aplicar(statement_line_id=linha_a.id, move_line_ids=[parcela.id])

        linha_b = self._linha_extrato(1000.0, self.cliente)
        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha_b.id,
                          move_line_ids=[parcela.id])

    def test_recusa_titulos_em_contas_diferentes(self):
        recebivel = self._parcela(self._fatura(tipo='out_invoice', valor=100.0))
        pagavel = self._parcela(self._fatura(tipo='in_invoice', valor=100.0))
        linha = self._linha_extrato(200.0)

        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id,
                          move_line_ids=[recebivel.id, pagavel.id])

    def test_recusa_sem_parametros(self):
        linha = self._linha_extrato(100.0)
        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id)

    def test_recusa_linha_inexistente(self):
        parcela = self._parcela(self._fatura(valor=100.0))
        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=999999999,
                          move_line_ids=[parcela.id])

    def test_conciliacao_parcial_deixa_saldo(self):
        """Linha menor que o título: quita em parte e mantém o resto aberto."""
        move = self._fatura(valor=1000.0)
        parcela = self._parcela(move)
        linha = self._linha_extrato(400.0, self.cliente)

        res = self._aplicar(statement_line_id=linha.id,
                            move_line_ids=[parcela.id])

        self.assertFalse(res['titulos_conciliados'][0]['quitado'])
        self.assertAlmostEqual(
            abs(res['titulos_conciliados'][0]['saldo_restante']), 600.0,
            places=2)
        self.assertEqual(move.payment_state, 'partial')

    # ══════════════════════════════════════════════════════════════════
    # EXPECTATIVA — defeitos da auditoria 06/08/2026.
    # Ver doc/auditoria-conciliacao.md
    # ══════════════════════════════════════════════════════════════════

    def test_aplicar_recusa_natureza_invertida(self):
        """Entrada de caixa não pode ser conciliada contra conta a pagar.

        ``conciliar_sugerir`` deriva a natureza do sinal do valor e nunca
        sugere isso. ``conciliar_aplicar`` aceita os ids que receber, sem
        reconferir — e o assistente pode chamar ``aplicar`` direto, sem
        passar por ``sugerir``.

        O resultado é um recebimento amortizando um título de fornecedor:
        a carteira de contas a pagar encolhe sem que ninguém tenha pago.
        """
        pagavel = self._parcela(self._fatura(tipo='in_invoice', valor=600.0))
        linha = self._linha_extrato(600.0, descricao='TED RECEBIDA')

        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id,
                          move_line_ids=[pagavel.id])

    def test_aplicar_recusa_titulos_de_parceiros_diferentes(self):
        """Uma linha de extrato tem um pagador. Vários parceiros = erro.

        Hoje o código valida conta única, mas resolve o parceiro com
        ``titulos[0].partner_id`` — os demais são descartados em silêncio e a
        linha do extrato fica atribuída a apenas um deles.
        """
        pular_se_ponte(self)
        a = self._parcela(self._fatura(valor=300.0, parceiro=self.cliente))
        b = self._parcela(self._fatura(valor=300.0,
                                       parceiro=self.outro_cliente))
        linha = self._linha_extrato(600.0)

        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id,
                          move_line_ids=[a.id, b.id])

    def test_aplicar_recusa_divergencia_distribuida(self):
        """Títulos somando muito mais que a linha devem exigir confirmação.

        ``sugerir`` tem tolerância e descarta candidatos fora dela.
        ``aplicar`` concilia R$ 200 de extrato contra R$ 10.000 de títulos sem
        dizer nada: a linha some da conciliação bancária e dez títulos ficam
        marcados como parcialmente pagos.
        """
        parcelas = [
            self._parcela(self._fatura(valor=1000.0, parceiro=self.cliente))
            for _ in range(3)
        ]
        linha = self._linha_extrato(200.0, self.cliente)

        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id,
                          move_line_ids=[p.id for p in parcelas])

    def test_recusa_diario_sem_conta_transitoria(self):
        """Sem conta transitória no diário, ``_gz_linha_suspensa`` devolve
        ``candidatas[0]`` — e o chamador sobrescreve o ``account_id`` dela.

        A ordem de ``line_ids`` não carrega semântica. Escolher por posição e
        então reescrever a conta da linha escolhida é gravar em lugar
        arbitrário. Sem conta transitória configurada, o correto é recusar.
        """
        # A linha de extrato precisa de conta padrão no diário, mesmo
        # sem conta transitória: sem ela o Odoo recusa criar a linha com
        # "não é possível criar uma nova linha de demonstrativo sem uma
        # conta", e o teste falharia antes de chegar no que ele verifica.
        conta_banco = self.env['account.account'].create({
            'name': 'Banco Sem Suspensa', 'code': 'TSTBNSS',
            'account_type': 'asset_cash',
            'company_ids': [(6, 0, [self.company.id])],
        })
        diario_sem_suspensa = self.env['account.journal'].create({
            'name': 'Banco Sem Suspensa', 'type': 'bank', 'code': 'BNSS',
            'company_id': self.company.id,
            'default_account_id': conta_banco.id,
        })
        # A conta transitória é removida DEPOIS de criar a linha: o Odoo
        # exige a conta para criar a linha de extrato, e o que se testa
        # aqui é o comportamento de conciliar_aplicar quando ela não
        # existe — não a criação da linha.

        extrato = self.env['account.bank.statement'].create({
            'name': 'Extrato sem suspensa',
            'journal_id': diario_sem_suspensa.id,
            'date': self.hoje,
        })
        linha = self.env['account.bank.statement.line'].create({
            'statement_id': extrato.id,
            'journal_id': diario_sem_suspensa.id,
            'date': self.hoje,
            'payment_ref': 'TED SEM SUSPENSA',
            'amount': 500.0,
        })
        parcela = self._parcela(self._fatura(valor=500.0))

        # A conta transitória sai DEPOIS de a linha existir: o Odoo exige
        # a conta para criar a linha de extrato, e o que se testa aqui é
        # conciliar_aplicar sem ela — não a criação da linha.
        diario_sem_suspensa.suspense_account_id = False

        with self.assertRaises(UserError):
            self._aplicar(statement_line_id=linha.id,
                          move_line_ids=[parcela.id])

    def test_parcial_em_um_unico_titulo_continua_permitido(self):
        """O critério do C2 é contagem, não percentual.

        Pagamento parcial de uma duplicata é rotina diária e não pode exigir
        confirmação — se exigisse, o clique viraria automático e o controle
        deixaria de controlar.
        """
        move = self._fatura(valor=1000.0)
        parcela = self._parcela(move)
        linha = self._linha_extrato(400.0, self.cliente)

        res = self._aplicar(statement_line_id=linha.id,
                            move_line_ids=[parcela.id])
        self.assertTrue(res['sucesso'])
        self.assertEqual(move.payment_state, 'partial')

    def test_parcial_distribuido_passa_com_confirmacao_explicita(self):
        pular_se_ponte(self)
        parcelas = [
            self._parcela(self._fatura(valor=1000.0, parceiro=self.cliente))
            for _ in range(3)
        ]
        linha = self._linha_extrato(200.0, self.cliente)

        res = self._aplicar(statement_line_id=linha.id,
                            move_line_ids=[p.id for p in parcelas],
                            confirmar_parcial=True)
        self.assertTrue(res['sucesso'])

    # ══════════════════════════════════════════════════════════════════
    # Ponte com os account.reconcile.model configurados na base
    # ══════════════════════════════════════════════════════════════════

    def _limpar_reconcile_models(self):
        """A base de teste é cópia da produção e traz regras próprias.

        Sem isolar, uma regra pré-existente casava antes da cadastrada
        aqui — o que revelou o defeito da regra sem condição, mas torna o
        teste não determinístico.
        """
        self.env['account.reconcile.model'].search([
            ('company_id', '=', self.company.id)]).unlink()

    def test_sugerir_encontra_regra_por_rotulo(self):
        self._limpar_reconcile_models()
        """Conhecimento cadastrado pelo usuário vale mais que semelhança.

        O cron do base_accounting_kit já usava estas regras; conciliar_sugerir
        as ignorava — dois cérebros sobre o mesmo extrato, e o assistente
        sugeria pior do que o cron resolvia sozinho.
        """
        conta = self.env['account.account'].create({
            'name': 'Tarifas Bancárias', 'code': 'TST4991',
            'account_type': 'expense',
            'company_ids': [(6, 0, [self.company.id])],
        })
        self.env['account.reconcile.model'].create({
            'name': 'Tarifas do banco',
            'company_id': self.company.id,
            'match_label': 'contains',
            'match_label_param': 'TARIFA',
            'line_ids': [(0, 0, {
                'account_id': conta.id,
                'amount_type': 'percentage',
                'amount_string': '100',
            })],
        })
        linha = self._linha_extrato(-45.0, descricao='TARIFA MANUTENCAO CONTA')

        res = self._sugerir(statement_line_id=linha.id)
        regra = res.get('regra_configurada') or {}
        self.assertTrue(regra, 'A regra cadastrada deveria ter sido encontrada.')
        self.assertEqual(regra['conta_id'], conta.id)
        self.assertIn('Tarifas do banco', regra['orientacao'])

    def test_sugerir_sem_regra_devolve_vazio(self):
        self._limpar_reconcile_models()
        linha = self._linha_extrato(-45.0, descricao='PIX ENVIADO FULANO')
        res = self._sugerir(statement_line_id=linha.id)
        self.assertFalse(res.get('regra_configurada'))

    def test_regra_com_regex_invalida_e_recusada_pelo_odoo(self):
        """O Odoo 19 valida a regex na gravação — a proteção é redundante.

        A versão anterior cadastrava uma regra com regex malformada e
        verificava que conciliar_sugerir não quebrava. Não é possível: o
        ``_check_match_label_param`` do account recusa a criação.

        A proteção no ``_gz_regra_casa`` fica: regra gravada antes de a
        validação existir, ou por SQL direto, ainda chegaria lá. Mas o
        cenário não se reproduz pela API, e forçar exigiria escrever no
        banco por fora — o que testaria o PostgreSQL.
        """
        self._limpar_reconcile_models()
        conta = self.env['account.account'].create({
            'name': 'Conta Regex', 'code': 'TST4992',
            'account_type': 'expense',
            'company_ids': [(6, 0, [self.company.id])],
        })
        with self.assertRaises(Exception):
            self.env['account.reconcile.model'].create({
                'name': 'Regra quebrada',
                'company_id': self.company.id,
                'match_label': 'match_regex',
                'match_label_param': '[[[',
                'line_ids': [(0, 0, {
                    'account_id': conta.id,
                    'amount_type': 'percentage',
                    'amount_string': '100',
                })],
            })

    def test_sugerir_expoe_memoria_confiavel(self):
        """A memória aparece no retorno para o usuário decidir com ela à vista."""
        pular_se_ponte(self)
        conta = self.env['account.account'].create({
            'name': 'Energia Sugestão', 'code': 'TST4312',
            'account_type': 'expense',
            'company_ids': [(6, 0, [self.company.id])],
        })
        Memoria = self.env['gz.conciliacao.memoria']
        for i in range(3):
            Memoria.gz_registrar('DEB AUTOM CELESC %d' % i, conta,
                                 valor=300.0, company=self.company)

        linha = self._linha_extrato(-300.0, descricao='DEB AUTOM CELESC 09/2026')
        res = self._sugerir(statement_line_id=linha.id)
        memoria = res.get('memoria') or {}
        self.assertTrue(memoria, 'A memória confiável deveria aparecer.')
        self.assertEqual(memoria['conta_id'], conta.id)
        self.assertEqual(memoria['ocorrencias'], 3)

    def test_sugerir_nao_expoe_memoria_imatura(self):
        conta = self.env['account.account'].create({
            'name': 'Conta Imatura', 'code': 'TST4313',
            'account_type': 'expense',
            'company_ids': [(6, 0, [self.company.id])],
        })
        self.env['gz.conciliacao.memoria'].gz_registrar(
            'PADRAO NOVO UNICO', conta, valor=10.0, company=self.company)
        linha = self._linha_extrato(-10.0, descricao='PADRAO NOVO UNICO 55')
        res = self._sugerir(statement_line_id=linha.id)
        self.assertFalse(res.get('memoria'))

    def test_aplicar_registra_a_memoria(self):
        """Aprende do que foi confirmado por um humano, não do que foi sugerido."""
        pular_se_ponte(self)
        move = self._fatura(valor=1000.0)
        parcela = self._parcela(move)
        linha = self._linha_extrato(1000.0, self.cliente,
                                    descricao='PIX MENSALIDADE CLIENTE 77')

        res = self._aplicar(statement_line_id=linha.id,
                            move_line_ids=[parcela.id])
        registrada = res.get('memoria_registrada') or {}
        self.assertTrue(registrada)
        self.assertEqual(registrada['assinatura'], 'PIX MENSALIDADE CLIENTE')
        self.assertEqual(registrada['ocorrencias'], 1)
        self.assertFalse(registrada['confiavel'])


@tagged('post_install', '-at_install')
class TestRevisaoConciliacao(TransactionCase):
    """Revisão de conciliação — acha onde o extrato e o sistema divergem.

    A ferramenta DIAGNOSTICA e não corrige, e os testes refletem isso:
    verificam que as divergências são encontradas e classificadas, nunca
    que algo foi alterado.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from odoo.addons.gz_mcp.models.conciliacao_revisao \
            import RevisaoConciliacao
        cls.Revisao = RevisaoConciliacao
        cls.company = cls.env.company

        cls.conta = cls.env['account.account'].create({
            'name': 'Banco Revisão', 'code': 'TSTREV',
            'account_type': 'asset_cash',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        cls.diario = cls.env['account.journal'].create({
            'name': 'Banco Revisão', 'type': 'bank', 'code': 'BREV',
            'company_id': cls.company.id,
            'default_account_id': cls.conta.id,
        })

    def _extrato(self, transacoes, saldo_final=0.0):
        return {
            'banco': '033', 'conta': '12345',
            'data_inicio': '2026-08-01', 'data_fim': '2026-08-31',
            'saldo_final': saldo_final,
            'transacoes': transacoes,
        }

    def _revisao(self, extrato):
        return self.Revisao(
            self.env, extrato,
            {'id': self.diario.id, 'nome': self.diario.name},
            self.company,
        )

    def _tipos(self, resultado):
        return {a['tipo'] for a in resultado['achados']}

    # ── Divergências ──────────────────────────────────────────────────

    def test_transacao_sem_lancamento_e_apontada(self):
        """O caso mais comum: está no banco e não no sistema."""
        extrato = self._extrato([
            {'data': '2026-08-05', 'valor': -150.0,
             'descricao': 'TARIFA MANUTENCAO CONTA'},
        ])
        resultado = self._revisao(extrato).revisar()
        self.assertIn('falta_lancar', self._tipos(resultado))

    def test_hipotese_reconhece_tarifa(self):
        """Palpite pelo texto — e a redação diz que é palpite."""
        extrato = self._extrato([
            {'data': '2026-08-05', 'valor': -47.9,
             'descricao': 'TARIFA PACOTE SERVICOS'},
        ])
        resultado = self._revisao(extrato).revisar()
        achado = resultado['achados'][0]
        self.assertIn('tarifa', achado['hipotese'].lower())

    def test_hipotese_reconhece_pix(self):
        extrato = self._extrato([
            {'data': '2026-08-05', 'valor': -1200.0,
             'descricao': 'PIX ENVIADO JOAO SILVA'},
        ])
        resultado = self._revisao(extrato).revisar()
        self.assertIn('PIX', resultado['achados'][0]['hipotese'])

    def test_duplicidade_no_extrato_e_detectada(self):
        """Extrato baixado com períodos sobrepostos."""
        transacao = {'data': '2026-08-10', 'valor': -300.0,
                     'descricao': 'PAGAMENTO FORNECEDOR X'}
        extrato = self._extrato([dict(transacao), dict(transacao)])
        resultado = self._revisao(extrato).revisar()
        self.assertIn('duplicidade', self._tipos(resultado))

    def test_extrato_vazio_nao_quebra(self):
        resultado = self._revisao(self._extrato([])).revisar()
        self.assertIn('achados', resultado)
        self.assertIn('saldos', resultado)

    # ── Saldos ────────────────────────────────────────────────────────

    def test_compara_saldo_do_banco_com_o_contabil(self):
        resultado = self._revisao(
            self._extrato([], saldo_final=5000.0)).revisar()
        saldos = resultado['saldos']
        self.assertEqual(saldos['banco'], 5000.0)
        self.assertIn('contabil', saldos)
        self.assertIn('diferenca', saldos)

    def test_diferenca_e_banco_menos_contabil(self):
        resultado = self._revisao(
            self._extrato([], saldo_final=1234.56)).revisar()
        saldos = resultado['saldos']
        self.assertAlmostEqual(
            saldos['diferenca'], saldos['banco'] - saldos['contabil'],
            places=2)

    def test_saldo_zerado_fecha(self):
        resultado = self._revisao(
            self._extrato([], saldo_final=0.0)).revisar()
        self.assertTrue(resultado['saldos']['fecha'])

    # ── Resumo ────────────────────────────────────────────────────────

    def test_resumo_diz_quando_esta_tudo_certo(self):
        resultado = self._revisao(
            self._extrato([], saldo_final=0.0)).revisar()
        self.assertIn('correta', resultado['resumo'])

    def test_resumo_cita_a_diferenca_quando_nao_fecha(self):
        resultado = self._revisao(
            self._extrato([], saldo_final=999.0)).revisar()
        self.assertIn('999', resultado['resumo'])

    def test_achados_vem_ordenados_por_valor(self):
        """Diferença grande explica o descasamento; centavo é ruído."""
        extrato = self._extrato([
            {'data': '2026-08-05', 'valor': -10.0, 'descricao': 'PEQUENO'},
            {'data': '2026-08-06', 'valor': -5000.0, 'descricao': 'GRANDE'},
            {'data': '2026-08-07', 'valor': -200.0, 'descricao': 'MEDIO'},
        ])
        resultado = self._revisao(extrato).revisar()
        valores = [abs(a['valor']) for a in resultado['achados']
                   if a['tipo'] == 'falta_lancar']
        self.assertEqual(valores, sorted(valores, reverse=True))

    # ── Não altera nada ───────────────────────────────────────────────

    def test_revisao_nao_cria_lancamento(self):
        """A ferramenta diagnostica; corrigir é decisão de gente."""
        antes = self.env['account.move.line'].search_count([
            ('account_id', '=', self.conta.id)])
        self._revisao(self._extrato([
            {'data': '2026-08-05', 'valor': -150.0, 'descricao': 'TESTE'},
        ])).revisar()
        depois = self.env['account.move.line'].search_count([
            ('account_id', '=', self.conta.id)])
        self.assertEqual(antes, depois)

    def test_diario_sem_conta_padrao_explica(self):
        """Diário sem conta contábil é recusado com mensagem clara.

        O diário precisa ser esvaziado EXPLICITAMENTE: no Odoo 19, criar
        um journal do tipo 'bank' gera e atribui a conta padrão sozinho.
        A versão anterior deste teste só criava o diário e esperava que
        nascesse sem conta — premissa que deixou de valer, e o
        assertRaises falhava com "UserError not raised" sobre um código
        que está correto.
        """
        diario = self.env['account.journal'].create({
            'name': 'Sem conta', 'type': 'bank', 'code': 'BSC',
            'company_id': self.company.id,
        })
        diario.default_account_id = False
        self.assertFalse(
            diario.default_account_id,
            "não foi possível esvaziar a conta do diário nesta versão")

        revisao = self.Revisao(
            self.env, self._extrato([]),
            {'id': diario.id, 'nome': diario.name}, self.company)
        with self.assertRaises(UserError) as ctx:
            revisao.revisar()
        self.assertIn('conta contábil', str(ctx.exception))
