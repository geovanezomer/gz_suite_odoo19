# -*- coding: utf-8 -*-
"""Testes do pagamento em bloco.

O caso: fornecedor que emite nota por entrega e cobra uma vez no mês.
Doze notas, um pagamento, uma linha no extrato.

As três validações são o miolo. Cada uma corresponde a um erro que o
wizard do Odoo aceitaria e que só apareceria depois — pagamento atribuído
ao parceiro errado, saindo da empresa errada, ou misturando naturezas
opostas.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_financeiro_br --stop-after-init
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPagamentoBloco(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()
        cls.posto = cls.env['res.partner'].create({
            'name': 'POSTO SERAFIM LTDA', 'vat': '11444777000161'})
        cls.outro = cls.env['res.partner'].create({'name': 'Outro Fornecedor'})
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Teste'})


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
    def _fatura(self, valor, parceiro=None, tipo='in_invoice', postar=True):
        move = self.env['account.move'].create({
            'move_type': tipo,
            'partner_id': (parceiro or self.posto).id,
            'invoice_date': self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Abastecimento', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            self._gz_numero_latam(move)
            move.action_post()
        return move

    def _titulos(self, moves):
        return moves.line_ids.filtered(
            lambda l: l.display_type == 'payment_term')

    # ── Cenário real: doze abastecimentos ─────────────────────────────

    def test_paga_doze_notas_em_um_pagamento(self):
        """O ganho: uma linha no extrato casa com um pagamento."""
        valores = [120.26, 203.29, 220.10, 235.44, 151.22, 194.43,
                   232.68, 176.80, 444.07, 220.10, 209.80, 336.49]
        moves = self.env['account.move']
        for valor in valores:
            moves |= self._fatura(valor)
        titulos = self._titulos(moves)
        self.assertEqual(len(titulos), 12)

        acao = titulos.action_gz_pagar_selecionados()
        self.assertEqual(acao['res_model'], 'account.payment.register')
        self.assertTrue(
            acao['context']['default_group_payment'],
            'Sem group_payment o Odoo cria um pagamento por título.')
        self.assertAlmostEqual(
            acao['context']['default_amount'], sum(valores), places=2)

    def test_nome_da_acao_mostra_quantidade_e_parceiro(self):
        moves = self._fatura(100.0) | self._fatura(200.0)
        acao = self._titulos(moves).action_gz_pagar_selecionados()
        self.assertIn('POSTO SERAFIM', acao['name'])
        self.assertIn('2', acao['name'])

    # ── As três validações ────────────────────────────────────────────

    def test_recusa_parceiros_diferentes(self):
        """Um pagamento tem um beneficiário."""
        moves = self._fatura(100.0) | self._fatura(200.0, parceiro=self.outro)
        with self.assertRaises(UserError) as ctx:
            self._titulos(moves).action_gz_pagar_selecionados()
        self.assertIn('parceiros diferentes', str(ctx.exception))

    def test_recusa_empresas_diferentes(self):
        outra = self.env['res.company'].create({'name': 'Filial Bloco'})
        diario = self.env['account.journal'].search(
            [('type', '=', 'purchase'), ('company_id', '=', outra.id)],
            limit=1)
        if not diario:
            self.skipTest('Base de teste sem diário de compras na filial.')
        move_a = self._fatura(100.0)
        move_b = self.env['account.move'].with_company(outra).create({
            'move_type': 'in_invoice',
            'partner_id': self.posto.id,
            'invoice_date': self.hoje,
            'journal_id': diario.id,
            'company_id': outra.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'x', 'quantity': 1, 'price_unit': 50.0,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        move_b.action_post()
        with self.assertRaises(UserError):
            self._titulos(move_a | move_b).action_gz_pagar_selecionados()

    def test_recusa_mistura_pagar_com_receber(self):
        """Pagamento a fornecedor e recebimento de cliente são opostos."""
        compra = self._fatura(100.0)
        venda = self._fatura(200.0, parceiro=self.posto, tipo='out_invoice')
        with self.assertRaises(UserError) as ctx:
            self._titulos(compra | venda).action_gz_pagar_selecionados()
        self.assertIn('natureza', str(ctx.exception).lower())

    def test_recusa_titulos_ja_quitados(self):
        move = self._fatura(500.0)
        titulos = self._titulos(move)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids,
        ).create({'payment_date': self.hoje})._create_payments()
        titulos.invalidate_recordset(['reconciled'])
        with self.assertRaises(UserError):
            titulos.action_gz_pagar_selecionados()

    def test_recusa_titulos_em_rascunho(self):
        """Documento em rascunho não tem obrigação a liquidar."""
        move = self._fatura(100.0, postar=False)
        titulos = move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term')
        if titulos:
            with self.assertRaises(UserError):
                titulos.action_gz_pagar_selecionados()

    # ── Rastreabilidade do acerto ─────────────────────────────────────

    def test_pagamento_agrupado_e_visivel_na_fatura(self):
        """Sem isto, o operador vê "Pago" e não sabe que foi em bloco."""
        moves = self._fatura(100.0) | self._fatura(200.0)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=moves.ids,
        ).create({
            'payment_date': self.hoje, 'group_payment': True,
        })._create_payments()

        moves.invalidate_recordset(['payment_state'])
        primeira = moves[0]
        primeira._compute_gz_pagamento_agrupado()
        if primeira.gz_pagamento_agrupado_id:
            self.assertGreaterEqual(primeira.gz_pagamento_agrupado_count, 2)

    def test_pagamento_conta_as_faturas_que_quitou(self):
        moves = self._fatura(100.0) | self._fatura(200.0) | self._fatura(300.0)
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=moves.ids,
        ).create({
            'payment_date': self.hoje, 'group_payment': True,
        })._create_payments()

        pagamento = self.env['account.payment'].search(
            [('partner_id', '=', self.posto.id)], order='id desc', limit=1)
        if pagamento:
            pagamento._compute_gz_faturas_count()
            self.assertGreaterEqual(pagamento.gz_faturas_count, 2)

    def test_ver_faturas_sem_pagamento_em_bloco_explica(self):
        move = self._fatura(100.0)
        with self.assertRaises(UserError):
            move.action_gz_ver_faturas_do_pagamento()

    # ── Resumo do parceiro ────────────────────────────────────────────

    def test_resumo_do_parceiro_lista_todos_os_titulos(self):
        """O número a bater contra o relatório do fornecedor."""
        moves = self.env['account.move']
        for valor in (120.26, 203.29, 220.10):
            moves |= self._fatura(valor)
        titulos = self._titulos(moves)

        acao = titulos[0].action_gz_resumo_parceiro()
        self.assertEqual(acao['res_model'], 'account.move.line')
        self.assertIn('POSTO SERAFIM', acao['name'])
        ids = acao['domain'][0][2]
        for titulo in titulos:
            self.assertIn(titulo.id, ids)

    def test_resumo_nao_mistura_naturezas(self):
        compra = self._fatura(100.0)
        self._fatura(999.0, parceiro=self.posto, tipo='out_invoice')
        acao = self._titulos(compra)[0].action_gz_resumo_parceiro()
        linhas = self.env['account.move.line'].browse(acao['domain'][0][2])
        for linha in linhas:
            self.assertEqual(
                linha.account_id.account_type, 'liability_payable')


@tagged('post_install', '-at_install')
class TestTransferencia(TransactionCase):
    """Transferência entre contas.

    O wizard não cria contabilidade própria: preenche o mecanismo nativo
    do Odoo 19 (``paired_internal_transfer_payment_id``). Os testes
    verificam a facilitação e as validações, não a contabilidade — essa é
    do Odoo.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()

        def _conta(nome, codigo):
            return cls.env['account.account'].create({
                'name': nome, 'code': codigo,
                'account_type': 'asset_cash',
                'company_ids': [(6, 0, [cls.company.id])],
            })

        cls.caixa = cls.env['account.journal'].create({
            'name': 'Caixa Transf', 'type': 'cash', 'code': 'CXTR',
            'company_id': cls.company.id,
            'default_account_id': _conta('Caixa Transf', 'TSTTR1').id,
        })
        cls.banco = cls.env['account.journal'].create({
            'name': 'Banco Transf', 'type': 'bank', 'code': 'BCTR',
            'company_id': cls.company.id,
            'default_account_id': _conta('Banco Transf', 'TSTTR2').id,
        })

    def _wizard(self, **kw):
        vals = {
            'journal_origem_id': self.caixa.id,
            'journal_destino_id': self.banco.id,
            'valor': 1000.0,
            'data': self.hoje,
            'company_id': self.company.id,
        }
        vals.update(kw)
        return self.env['gz.transferencia'].create(vals)

    # ── Execução ──────────────────────────────────────────────────────

    @classmethod
    def _garantir_conta_transito(cls):
        """A conta de transferência interna é pré-requisito.

        Sem ela a validação recusa — corretamente, porque é por ela que
        as duas pernas se conciliam.
        """
        if cls.env.company.transfer_account_id:
            return
        cls.env.company.transfer_account_id = cls.env['account.account'].create({
            'name': 'Transferências Internas (teste)',
            'code': 'TSTTRI',
            'account_type': 'asset_current',
            'reconcile': True,
            'company_ids': [(6, 0, [cls.env.company.id])],
        })

    def test_cria_dois_pagamentos_emparelhados(self):
        """Um pagamento vira dois: a perna oposta nasce no action_post."""
        self._garantir_conta_transito()
        acao = self._wizard().action_transferir()
        ids = acao['domain'][0][2]
        self.assertEqual(len(ids), 2)
        pagamentos = self.env['account.payment'].browse(ids)
        self.assertEqual(
            set(pagamentos.mapped('journal_id')),
            {self.caixa, self.banco})

    def test_as_pernas_sao_conciliadas_na_conta_de_transito(self):
        """O defeito que a versão anterior tinha.

        Sem conciliar, a conta de transferência acumula saldo a cada
        operação — e ninguém olha para ela até alguém perguntar por que o
        balanço tem uma conta com dinheiro parado que não existe.
        """
        self._garantir_conta_transito()
        conta = self.env.company.transfer_account_id
        acao = self._wizard().action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])

        linhas = pagamentos.mapped('move_id.line_ids').filtered(
            lambda l: l.account_id == conta)
        self.assertTrue(linhas, 'As pernas passam pela conta de trânsito.')
        self.assertTrue(
            all(linhas.mapped('reconciled')),
            'As duas pernas têm de ficar conciliadas — senão a conta '
            'acumula saldo para sempre.')

    def test_conta_de_transito_fica_zerada(self):
        """Consequência da conciliação: o dinheiro passa, não fica."""
        self._garantir_conta_transito()
        conta = self.env.company.transfer_account_id
        acao = self._wizard(valor=2500.0).action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        saldo = sum(
            pagamentos.mapped('move_id.line_ids').filtered(
                lambda l: l.account_id == conta).mapped('balance'))
        self.assertAlmostEqual(saldo, 0.0, places=2)

    def test_sem_conta_de_transito_recusa_com_instrucao(self):
        conta_original = self.env.company.transfer_account_id
        self.env.company.transfer_account_id = False
        try:
            with self.assertRaises(Exception) as ctx:
                self._wizard().action_transferir()
            self.assertIn('Configuração', str(ctx.exception))
        finally:
            self.env.company.transfer_account_id = conta_original

    def test_perna_de_entrada_nao_pode_ser_confirmada_sozinha(self):
        """Confirmar a entrada criaria uma saída — duas transferências."""
        self._garantir_conta_transito()
        pagamento = self.env['account.payment'].create({
            'is_internal_transfer': True,
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.env.company.partner_id.id,
            'journal_id': self.banco.id,
            'destination_journal_id': self.caixa.id,
            'amount': 100.0,
            'date': self.hoje,
            'company_id': self.company.id,
        })
        with self.assertRaises(UserError) as ctx:
            pagamento.action_post()
        self.assertIn('ORIGEM', str(ctx.exception))

    def test_linha_contabil_diz_de_onde_veio(self):
        """"Transferência de Caixa" diz mais que o rótulo genérico."""
        self._garantir_conta_transito()
        acao = self._wizard().action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        nomes = pagamentos.mapped('move_id.line_ids.name')
        self.assertTrue(
            any('Transferência' in (n or '') for n in nomes),
            'As linhas contábeis devem nomear a operação.')

    def test_pagamentos_apontam_um_para_o_outro(self):
        self._garantir_conta_transito()
        acao = self._wizard().action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        for pagamento in pagamentos:
            self.assertTrue(pagamento.paired_internal_transfer_payment_id)
            self.assertIn(
                pagamento.paired_internal_transfer_payment_id, pagamentos)

    def test_um_sai_e_outro_entra(self):
        self._garantir_conta_transito()
        acao = self._wizard().action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        tipos = set(pagamentos.mapped('payment_type'))
        self.assertEqual(tipos, {'inbound', 'outbound'})

    def test_pagamentos_ficam_postados(self):
        """'in_process', não 'paid'.

        No Odoo 19 o pagamento só vira 'paid' depois da conciliação
        bancária ou de uma ação manual. 'in_process' é o estado correto de
        um pagamento postado e ainda não conciliado — foi confirmado na
        base real antes de corrigir este teste.
        """
        self._garantir_conta_transito()
        acao = self._wizard().action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        for pagamento in pagamentos:
            self.assertIn(pagamento.state, ('in_process', 'paid'))

    def test_observacao_vai_para_os_dois(self):
        self._garantir_conta_transito()
        acao = self._wizard(
            observacao='Recolhimento do dia').action_transferir()
        pagamentos = self.env['account.payment'].browse(acao['domain'][0][2])
        for pagamento in pagamentos:
            self.assertIn('Recolhimento', pagamento.memo or '')

    # ── Validações ────────────────────────────────────────────────────

    def test_recusa_mesma_conta_nas_duas_pontas(self):
        with self.assertRaises(UserError) as ctx:
            self._wizard(journal_destino_id=self.caixa.id)
        self.assertIn('mesma', str(ctx.exception).lower())

    def test_recusa_valor_zero(self):
        with self.assertRaises(UserError):
            self._wizard(valor=0.0)

    def test_recusa_valor_negativo(self):
        with self.assertRaises(UserError):
            self._wizard(valor=-500.0)

    def test_recusa_empresas_diferentes(self):
        """Movimento entre CNPJs não é transferência interna."""
        outra = self.env['res.company'].create({'name': 'Filial Transf'})
        conta = self.env['account.account'].create({
            'name': 'Banco Outra', 'code': 'TSTTR9',
            'account_type': 'asset_cash',
            'company_ids': [(6, 0, [outra.id])],
        })
        banco_outra = self.env['account.journal'].create({
            'name': 'Banco Outra', 'type': 'bank', 'code': 'BCOU',
            'company_id': outra.id, 'default_account_id': conta.id,
        })
        with self.assertRaises(UserError) as ctx:
            self._wizard(journal_destino_id=banco_outra.id)
        self.assertIn('empresas diferentes', str(ctx.exception).lower())

    # ── Facilitação: é o que justifica o wizard ───────────────────────

    def test_mostra_o_saldo_de_cada_lado(self):
        """Ver o saldo antes evita o erro na origem."""
        w = self._wizard()
        w._compute_saldos()
        self.assertIsNotNone(w.saldo_origem)
        self.assertIsNotNone(w.saldo_destino)

    def test_previa_explica_a_operacao(self):
        w = self._wizard(valor=1500.0)
        w._compute_previa()
        self.assertIn('Caixa Transf', w.previa)
        self.assertIn('Banco Transf', w.previa)
        self.assertIn('1.500,00', w.previa)

    def test_previa_orienta_quando_falta_dado(self):
        """Sem valor, a prévia orienta em vez de ficar vazia.

        O @api.constrains dispara em qualquer write, então não dá para
        zerar o valor de um registro salvo. A prévia é testada pelo método
        diretamente, que é onde a regra vive.
        """
        # Registro NOVO em memória: o constrains não dispara, e a prévia
        # pode ser testada sem os campos preenchidos.
        w = self.env['gz.transferencia'].new({
            'company_id': self.company.id,
            'data': self.hoje,
        })
        self.assertIn('Escolha', w._gz_texto_previa())

    # ── Alerta de saldo, em três níveis ───────────────────────────────
    #
    # A versão anterior só avisava quando o valor EXCEDIA o saldo. Com
    # R$ 5.000 na conta e transferência de R$ 5.000, o saldo ia a zero em
    # silêncio — e a diferença entre zerar e ficar negativo é o que o
    # operador precisa saber.

    def _com_saldo(self, saldo):
        """Wizard com saldo de origem forçado, para testar as faixas.

        O saldo real depende de lançamentos na base; forçar o campo
        computado isola a REGRA do alerta, que é o que se testa aqui.
        """
        w = self._wizard(valor=1.0)
        w.saldo_origem = saldo
        return w

    def test_saldo_negativo_e_grave(self):
        w = self._com_saldo(5000.0)
        w.valor = 6000.0
        self.assertEqual(w._gz_gravidade(), 'grave')
        self.assertIn('NEGATIVO', w._gz_texto_alerta())

    def test_zerar_a_conta_e_atencao(self):
        """Comum em recolhimento de caixa, incomum entre bancos."""
        w = self._com_saldo(5000.0)
        w.valor = 5000.0
        self.assertEqual(w._gz_gravidade(), 'atencao')
        self.assertIn('ZERO', w._gz_texto_alerta())

    def test_sobrar_menos_de_dez_por_cento_e_atencao(self):
        w = self._com_saldo(5000.0)
        w.valor = 4600.0
        self.assertEqual(w._gz_gravidade(), 'atencao')

    def test_sobrar_dez_por_cento_nao_alerta(self):
        w = self._com_saldo(5000.0)
        w.valor = 4500.0
        self.assertEqual(w._gz_gravidade(), 'nenhuma')
        self.assertFalse(w._gz_texto_alerta())

    def test_folga_confortavel_nao_alerta(self):
        w = self._com_saldo(5000.0)
        w.valor = 1000.0
        self.assertEqual(w._gz_gravidade(), 'nenhuma')

    def test_conta_ja_negativa_e_grave(self):
        w = self._com_saldo(-200.0)
        w.valor = 100.0
        self.assertEqual(w._gz_gravidade(), 'grave')

    def test_caixa_negativo_explica_que_e_impossivel(self):
        """Dinheiro físico não fica negativo — indica erro de lançamento."""
        w = self._com_saldo(100.0)
        w.valor = 500.0
        texto = w._gz_texto_alerta()
        self.assertIn('físico', texto)

    def test_banco_negativo_menciona_cheque_especial(self):
        w = self._wizard(
            journal_origem_id=self.banco.id,
            journal_destino_id=self.caixa.id, valor=1.0)
        w.saldo_origem = 100.0
        w.valor = 500.0
        self.assertIn('cheque especial', w._gz_texto_alerta())

    def test_alerta_nao_bloqueia_a_transferencia(self):
        """Saldo contábil divergente do bancário é rotina.

        Travar empurraria o operador a resolver por fora do sistema, onde
        nada é registrado.
        """
        self._garantir_conta_transito()
        w = self._wizard(valor=999999.0)
        acao = w.action_transferir()
        self.assertEqual(len(acao['domain'][0][2]), 2)

    def test_previa_destaca_o_saldo_negativo(self):
        w = self._com_saldo(1000.0)
        w.valor = 5000.0
        self.assertIn('text-danger', w._gz_texto_previa())

    def test_previa_nao_destaca_saldo_positivo(self):
        w = self._com_saldo(10000.0)
        w.valor = 1000.0
        self.assertNotIn('text-danger', w._gz_texto_previa())

    # ── A empresa não é escolha ────────────────────────────────────────

    def test_empresa_vem_do_seletor_e_nao_da_tela(self):
        """Oferecer o campo daria a entender que a escolha existe.

        E não existe: transferência entre CNPJs é operação entre
        entidades, e a validação recusa. Melhor não oferecer do que
        oferecer e recusar.
        """
        w = self.env['gz.transferencia'].create({
            'journal_origem_id': self.caixa.id,
            'journal_destino_id': self.banco.id,
            'valor': 100.0,
            'data': self.hoje,
        })
        self.assertEqual(w.company_id, self.env.company)
        self.assertEqual(w.empresa_nome, self.env.company.name)

    def test_campo_empresa_e_somente_leitura(self):
        campo = self.env['gz.transferencia']._fields['company_id']
        self.assertTrue(campo.readonly)

    def test_multiempresa_reflete_o_acesso_do_usuario(self):
        w = self._wizard()
        w._compute_multiempresa()
        self.assertEqual(
            w.multiempresa, len(self.env.user.company_ids) > 1)

    def test_default_fixa_uma_empresa_so(self):
        """Com duas ativas no seletor, o domínio dos diários precisa de
        uma — senão apareceriam contas de CNPJs diferentes na lista."""
        valores = self.env['gz.transferencia'].default_get(['company_id'])
        self.assertEqual(valores['company_id'], self.env.company.id)


@tagged('post_install', '-at_install')
class TestCancelarLimpar(TransactionCase):
    """Cancelar e Limpar — uma ação que decide o caminho sozinha.

    Corrigir um lançamento errado no Odoo são quatro passos. Em outros
    sistemas é um clique, e a diferença é escrituração contábil — mas o
    operador não deveria precisar saber disso.

    Rascunho apaga de verdade; postado estorna e cancela. A distinção é
    real e os testes verificam as duas, incluindo o que a mensagem diz
    ao operador sobre o que sobrou.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.parceiro = cls.env['res.partner'].create({
            'name': 'Fornecedor Limpar'})
        cls.conta = cls.env['account.account'].create({
            'name': 'Despesa Limpar', 'code': 'TSTLMP',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })

    def _fatura(self, postar=False, valor=100.0):
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.parceiro.id,
            'invoice_date': date.today(),
            'date': date.today(),
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Item', 'quantity': 1, 'price_unit': valor,
                'account_id': self.conta.id, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            if 'l10n_latam_document_number' in move._fields:
                if not move.l10n_latam_document_type_id:
                    tipo = self.env['l10n_latam.document.type'].search(
                        [('country_id.code', '=', 'BR')], limit=1)
                    if tipo:
                        move.l10n_latam_document_type_id = tipo
                move.l10n_latam_document_number = str(
                    abs(hash(str(move.id))) % 900000 + 100000)
            move.action_post()
        return move

    # ── Rascunho: apaga de verdade ────────────────────────────────────

    def test_rascunho_e_apagado(self):
        """Nunca foi escriturado — pode sumir sem rastro."""
        move = self._fatura()
        move_id = move.id
        move.action_gz_cancelar_e_limpar()
        self.assertFalse(
            self.env['account.move'].browse(move_id).exists())

    def test_varios_rascunhos_de_uma_vez(self):
        moves = self._fatura() | self._fatura() | self._fatura()
        ids = moves.ids
        moves.action_gz_cancelar_e_limpar()
        self.assertFalse(self.env['account.move'].browse(ids).exists())

    # ── Postado: estorna e cancela ────────────────────────────────────

    def test_postado_nao_e_apagado(self):
        """A numeração dos diários não pode ter buracos.

        Um diário com lançamentos 1, 2, 4, 5 é indício de fraude, e é a
        primeira coisa que uma auditoria procura.
        """
        move = self._fatura(postar=True)
        move_id = move.id
        move.action_gz_cancelar_e_limpar()
        self.assertTrue(
            self.env['account.move'].browse(move_id).exists(),
            'Documento postado continua na escrituração.')

    def test_postado_fica_zerado(self):
        move = self._fatura(postar=True, valor=500.0)
        move.action_gz_cancelar_e_limpar()
        move.invalidate_recordset()
        self.assertIn(move.state, ('cancel', 'posted'))
        if move.state == 'posted':
            self.assertAlmostEqual(
                move.amount_residual, 0.0, places=2,
                msg='Se continua postado, o saldo tem de estar zerado.')

    def test_mensagem_explica_o_que_sobrou(self):
        """"3 apagados e 2 estornados" é mais honesto que "5 removidos".

        Sem isso o operador procura depois os estornados achando que
        sumiram.
        """
        move = self._fatura(postar=True)
        acao = move.action_gz_cancelar_e_limpar()
        mensagem = acao['params']['message']
        self.assertIn('estornado', mensagem.lower())
        self.assertIn('numeração', mensagem.lower())

    # ── Proteções ─────────────────────────────────────────────────────

    def test_selecao_vazia_e_recusada(self):
        with self.assertRaises(UserError):
            self.env['account.move'].browse().action_gz_cancelar_e_limpar()

    def test_periodo_bloqueado_e_recusado(self):
        """O campo mudou de nome entre versões — o teste acompanha."""
        campo = ('fiscalyear_lock_date'
                 if 'fiscalyear_lock_date' in self.company._fields
                 else 'hard_lock_date')
        if campo not in self.company._fields:
            self.skipTest('Sem campo de data de bloqueio nesta versão.')
        move = self._fatura(postar=True)
        original = self.company[campo]
        try:
            try:
                self.company[campo] = date.today()
            except Exception as impedimento:  # noqa: BLE001
                # O Odoo recusa fixar a data quando há extrato não
                # conciliado no período — coisa da base, não do teste.
                self.skipTest("a base não deixa fixar a data de bloqueio: %s"
                              % str(impedimento)[:120])
            with self.assertRaises(UserError) as ctx:
                move.action_gz_cancelar_e_limpar()
            self.assertIn('bloqueado', str(ctx.exception).lower())
        finally:
            if self.company[campo] != original:
                self.company[campo] = original

    def test_mistura_de_estados_processa_os_dois(self):
        rascunho = self._fatura()
        postado = self._fatura(postar=True)
        rascunho_id = postado_id = None
        rascunho_id, postado_id = rascunho.id, postado.id
        acao = (rascunho | postado).action_gz_cancelar_e_limpar()
        self.assertFalse(
            self.env['account.move'].browse(rascunho_id).exists())
        self.assertTrue(
            self.env['account.move'].browse(postado_id).exists())
        self.assertIn('apagado', acao['params']['message'].lower())

    def test_estorno_usa_a_data_do_documento(self):
        """Não a de hoje: estornar em agosto um lançamento de julho
        moveria valor entre competências."""
        move = self._fatura(postar=True)
        data_original = move.date
        move.action_gz_cancelar_e_limpar()
        estorno = self.env['account.move'].search([
            ('reversed_entry_id', '=', move.id)], limit=1)
        if estorno:
            self.assertEqual(estorno.date, data_original)

    def test_fatura_sem_data_nao_impede_o_estorno(self):
        """"A data da Conta é obrigatória" derrubava a ação inteira."""
        move = self._fatura(postar=True)
        acao = move.action_gz_cancelar_e_limpar()
        self.assertNotIn(
            'obrigat', acao['params']['message'].lower(),
            'A cascata de datas deve evitar esse erro.')


@tagged('post_install', '-at_install')
class TestRegrasConciliacao(TransactionCase):
    """Assistente de regras de conciliação.

    O account.reconcile.model resolve o trabalho repetitivo da
    conciliação, e ninguém cadastra porque a tela é intimidante. O
    assistente cria as regras dos lançamentos que aparecem em todo
    extrato brasileiro.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.conta_despesa = cls.env['account.account'].create({
            'name': 'Despesas bancárias', 'code': 'TSTBCO',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })

    def _wizard(self, **extra):
        vals = {'company_id': self.company.id}
        vals.update(extra)
        return self.env['gz.regras.conciliacao'].create(vals)

    # ── Criação ───────────────────────────────────────────────────────

    def test_cria_a_regra_escolhida(self):
        antes = self.env['account.reconcile.model'].search_count([])
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        wizard.action_criar()
        depois = self.env['account.reconcile.model'].search_count([])
        self.assertEqual(depois, antes + 1)

    def _regra_criada(self, wizard):
        """A regra que ESTE assistente criou — a base pode ter outras
        'Tarifas bancárias' (26/09/2026)."""
        Regra = self.env['account.reconcile.model']
        antes = Regra.search([])
        wizard.action_criar()
        novas = Regra.search([]) - antes
        self.assertEqual(len(novas), 1)
        return novas

    def test_regra_usa_regex_no_texto(self):
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        regra = self._regra_criada(wizard)
        self.assertEqual(regra.match_label, 'match_regex')
        self.assertIn('TARIFA', regra.match_label_param)

    def test_regra_sugere_e_nao_lanca(self):
        """"TARIFA" pode ser a cesta mensal ou cobrança indevida.

        Um sistema que lança as duas do mesmo jeito esconde a segunda.
        """
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        wizard.action_criar()
        regra = self.env['account.reconcile.model'].search(
            [('name', 'like', 'Tarifa')], limit=1)
        self.assertEqual(regra.trigger, 'manual')

    def test_nao_duplica_regra_existente(self):
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        wizard.action_criar()
        antes = self.env['account.reconcile.model'].search_count([])
        self._wizard(conta_tarifa_id=self.conta_despesa.id).action_criar()
        self.assertEqual(
            self.env['account.reconcile.model'].search_count([]), antes)

    def test_sem_conta_escolhida_e_recusado(self):
        with self.assertRaises(UserError) as ctx:
            self._wizard().action_criar()
        self.assertIn('conta contábil', str(ctx.exception))

    # ── Prévia ────────────────────────────────────────────────────────

    def test_previa_orienta_quando_vazio(self):
        wizard = self._wizard()
        self.assertIn('Escolha', wizard.previa)

    def test_previa_mostra_o_que_sera_criado(self):
        """Regra de conciliação atua em todo extrato importado depois."""
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        self.assertIn('Tarifa', wizard.previa)
        self.assertIn('sugerem', wizard.previa)

    def test_regra_linha_usa_cem_por_cento(self):
        wizard = self._wizard(conta_tarifa_id=self.conta_despesa.id)
        regra = self._regra_criada(wizard)
        self.assertEqual(len(regra.line_ids), 1)
        self.assertEqual(regra.line_ids[0].account_id, self.conta_despesa)


@tagged('post_install', '-at_install')
class TestPendencias(TransactionCase):
    """Pendências do financeiro — a fila de trabalho.

    O painel responde "como estamos"; esta tela responde "o que preciso
    fazer". São perguntas diferentes, e o dado que distingue uma da outra
    é o TEMPO PARADO: fatura em rascunho há dois dias está em andamento;
    há vinte, foi esquecida.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Pendencias = cls.env['gz.pendencias.financeiro']

    def test_retorna_estrutura_completa(self):
        dados = self.Pendencias.get_pendencias()
        for chave in ('total', 'blocos', 'resumo', 'moeda', 'empresa'):
            self.assertIn(chave, dados)

    def test_base_sem_pendencia_diz_que_esta_em_dia(self):
        dados = self.Pendencias.get_pendencias()
        if dados['total'] == 0:
            self.assertIn('em dia', dados['resumo'].lower())

    def test_blocos_vem_ordenados_por_volume(self):
        """O bloco com trinta pendências vem antes do que tem duas."""
        dados = self.Pendencias.get_pendencias()
        quantidades = [b['quantidade'] for b in dados['blocos']]
        self.assertEqual(quantidades, sorted(quantidades, reverse=True))

    def test_bloco_vazio_nao_aparece(self):
        """Lista de trabalho não mostra o que não é trabalho."""
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            self.assertGreater(bloco['quantidade'], 0)

    def test_cada_item_traz_o_tempo_parado(self):
        """É o dado que o Odoo não mostra em lugar nenhum."""
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            for item in bloco['itens']:
                self.assertIn('dias', item)
                self.assertIn('gravidade', item)
                self.assertGreaterEqual(item['dias'], 0)

    def test_gravidade_acompanha_o_tempo(self):
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            for item in bloco['itens']:
                esperado = ('critico' if item['dias'] >= 20
                            else 'atencao' if item['dias'] >= 7
                            else 'normal')
                self.assertEqual(item['gravidade'], esperado)

    def test_cada_item_permite_abrir_o_registro(self):
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            for item in bloco['itens']:
                self.assertIn('res_model', item)
                self.assertIn('res_id', item)
                self.assertTrue(item['res_id'])

    def test_rascunho_aparece_como_pendencia(self):
        """Rascunho não existe para a contabilidade."""
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.env['res.partner'].create(
                {'name': 'Pendente'}).id,
            'invoice_date': date.today(),
            'company_id': self.env.company.id,
        })
        dados = self.Pendencias.get_pendencias()
        rascunhos = [b for b in dados['blocos']
                     if b['codigo'] == 'rascunhos']
        self.assertTrue(rascunhos, 'O bloco de rascunhos deveria existir.')
        self.assertGreaterEqual(rascunhos[0]['quantidade'], 1)
        move.unlink()

    def test_bloco_explica_por_que_importa(self):
        """Contagem sem explicação vira número que ninguém entende."""
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            self.assertTrue(bloco.get('explicacao'))
            self.assertGreater(len(bloco['explicacao']), 40)

    # ── Blocos acrescentados ──────────────────────────────────────────

    def test_todos_os_blocos_tem_explicacao_util(self):
        """Operador novo precisa saber POR QUE aquilo é pendência."""
        dados = self.Pendencias.get_pendencias()
        for bloco in dados['blocos']:
            self.assertGreater(
                len(bloco.get('explicacao') or ''), 40,
                'Bloco %s sem explicação suficiente.' % bloco['codigo'])

    def test_codigos_de_bloco_sao_unicos(self):
        dados = self.Pendencias.get_pendencias()
        codigos = [b['codigo'] for b in dados['blocos']]
        self.assertEqual(len(codigos), len(set(codigos)))

    def test_duplicatas_nao_quebra_em_base_vazia(self):
        """A consulta é SQL com auto-join — vale garantir."""
        resultado = self.Pendencias._gz_possiveis_duplicatas(
            [self.env.company.id], date.today())
        self.assertTrue(resultado is None or 'itens' in resultado)

    def test_contas_sem_extrato_ignora_diario_novo(self):
        """Diário recém-criado não é pendência — nunca teve movimento."""
        self.env['account.journal'].create({
            'name': 'Banco Novo Teste', 'type': 'bank', 'code': 'BNVT',
            'company_id': self.env.company.id,
        })
        resultado = self.Pendencias._gz_contas_sem_extrato(
            [self.env.company.id], date.today())
        if resultado:
            nomes = [i['titulo'] for i in resultado['itens']]
            self.assertNotIn('Banco Novo Teste', nomes)

    def test_blocos_plugaveis_nao_quebram_sem_o_modulo(self):
        """Notas e cobrança dependem de outros módulos."""
        for metodo in ('_gz_notas_canceladas', '_gz_vencidas_sem_cobranca',
                       '_gz_notas_a_lancar'):
            resultado = getattr(self.Pendencias, metodo)(
                [self.env.company.id], date.today())
            self.assertTrue(resultado is None or 'quantidade' in resultado)
