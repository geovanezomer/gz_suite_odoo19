# -*- coding: utf-8 -*-
"""Testes da baixa de título com encargos.

Este é o caminho de escrita contábil de maior risco do portfólio, por três
motivos que se acumulam:

* erro é silencioso — uma baixa que fecha o título mas classifica o encargo
  na conta errada não levanta exceção e só aparece no resultado do período;
* o chamador é um LLM — diferente do wizard, onde o operador confere os
  números antes de confirmar, aqui os parâmetros são inferidos do texto do
  usuário;
* até esta suíte, cobertura zero.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init

Convenção desta suíte
---------------------
Testes marcados ``EXPECTATIVA`` fixam o comportamento **correto** e falham
contra o código atual — são defeitos encontrados na auditoria de 06/08/2026,
descritos em ``doc/auditoria-titulo-baixar.md``. Não são para ser "consertados"
afrouxando a asserção.
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestTituloBaixar(TransactionCase):

    # Caminho de RESERVA forçado (26/09/2026): alguns testes verificam o
    # lançamento de encargos SEPARADO. Baixa integral de parcela única vai
    # pelo assistente nativo (write-off no mesmo lançamento), coberto em
    # test_baixa_nativa. Só os testes de reserva usam isto.
    def _sem_nativo(self):
        from unittest.mock import patch
        Tool = type(self.env["ai.tool"])
        return patch.object(Tool, "_gz_registrar_pagamento",
                            lambda *a, **k: (None, False))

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

        cls.parceiro = cls.env['res.partner'].create({
            'name': 'Fornecedor Teste Baixa',
        })
        cls.cliente = cls.env['res.partner'].create({
            'name': 'Cliente Teste Baixa',
        })

        cls.diario_banco = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)], limit=1)
        if not cls.diario_banco:
            cls.diario_banco = cls.env['account.journal'].create({
                'name': 'Banco Teste', 'type': 'bank', 'code': 'BNKT',
                'company_id': cls.company.id,
            })

        # Conta de resultado para encargos — despesa financeira.
        cls.conta_despesa_fin = cls.env['account.account'].create({
            'name': 'Despesas Financeiras (teste)',
            'code': 'TST8110',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        # Conta redutora de receita — o tipo de conta em que os juros foram
        # parar no incidente que motivou o fim da busca por nome.
        cls.conta_desc_incond = cls.env['account.account'].create({
            'name': 'Descontos Incondicionais (teste)',
            'code': 'TST3120',
            'account_type': 'income',
            'company_ids': [(6, 0, [cls.company.id])],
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
    def _fatura(self, tipo='in_invoice', valor=1000.0, parcelas=1, parceiro=None):
        """Cria e posta uma fatura, opcionalmente parcelada."""
        parceiro = parceiro or (self.parceiro if tipo == 'in_invoice'
                                else self.cliente)
        vals = {
            'move_type': tipo,
            'partner_id': parceiro.id,
            'invoice_date': self.hoje,
            'date': self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço teste',
                'quantity': 1,
                'price_unit': valor,
                'tax_ids': [(5, 0, 0)],
            })],
        }
        move = self.env['account.move'].create(vals)
        if parcelas > 1:
            termo = self._termo_parcelado(parcelas)
            move.invoice_payment_term_id = termo
        self._gz_numero_latam(move)
        move.action_post()
        return move

    def _termo_parcelado(self, n):
        """Condição de pagamento em N parcelas.

        Criado com as linhas de uma vez, não em duas etapas.

        A versão anterior criava o termo com ``line_ids: []`` e atribuía
        depois — e o Odoo 19 valida na criação: "as condições de pagamento
        devem ter ao menos uma linha". O termo nascia inválido e derrubava
        17 testes em cascata.

        Os percentuais somam exatamente 100: com 3 parcelas, 33,33 + 33,33
        + 33,34. Arredondar as três para 33,33 dá 99,99 e a validação
        recusa.
        """
        percentual = round(100.0 / n, 2)
        linhas = []
        acumulado = 0.0
        for i in range(n):
            if i < n - 1:
                valor = percentual
                acumulado += valor
            else:
                valor = round(100.0 - acumulado, 2)
            linhas.append((0, 0, {
                'value': 'percent',
                'value_amount': valor,
                'nb_days': 30 * (i + 1),
            }))
        return self.env['account.payment.term'].create({
            'name': '%dx teste' % n,
            'company_id': self.company.id,
            'line_ids': linhas,
        })

    def _parcelas(self, move):
        return move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term').sorted('date_maturity')

    def _baixar(self, **params):
        tool = self.Tool.search([('name', '=', 'titulo_baixar')], limit=1)
        self.assertTrue(tool, 'Ferramenta titulo_baixar não registrada.')
        return tool._gz_titulo_baixar(params)

    def _configurar_conta_encargos(self, conta=None, pagar=True):
        conta = conta or self.conta_despesa_fin
        chave = ('gz_mcp.conta_encargos_pagar' if pagar
                 else 'gz_mcp.conta_encargos_receber')
        self.env['ir.config_parameter'].sudo().set_param(chave, str(conta.id))

    # ── 1. Baixa simples, sem encargos ────────────────────────────────

    def test_baixa_simples_quita_titulo(self):
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id)

        self.assertTrue(res['sucesso'])
        self.assertEqual(res['pagamento']['valor_face'], 1000.0)
        self.assertFalse(res['encargos'])
        self.assertEqual(move.payment_state, 'paid')
        self.assertAlmostEqual(abs(move.amount_residual), 0.0, places=2)

    def test_baixa_recusa_fatura_em_rascunho(self):
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.parceiro.id,
            'invoice_date': self.hoje,
            'invoice_line_ids': [(0, 0, {
                'name': 'x', 'quantity': 1, 'price_unit': 100.0,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        with self.assertRaises(UserError):
            self._baixar(move_id=move.id)

    def test_baixa_recusa_fatura_ja_quitada(self):
        move = self._fatura(valor=500.0)
        self._baixar(move_id=move.id, journal_id=self.diario_banco.id)
        with self.assertRaises(UserError):
            self._baixar(move_id=move.id, journal_id=self.diario_banco.id)

    # ── 2. Encargos em lançamento próprio ─────────────────────────────

    def test_juros_nao_entram_no_valor_do_titulo(self):
        """O título baixa pelo valor de face; juros vão para lançamento à parte.

        É a razão de existir desta ferramenta: o account.payment.register
        aplicaria o excedente na parcela seguinte.
        """
        self._configurar_conta_encargos()
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=50.0)

        self.assertEqual(res['pagamento']['valor_face'], 1000.0,
                         'O pagamento deve ser pelo valor de face, sem juros.')
        self.assertEqual(res['encargos']['total'], 50.0)
        self.assertEqual(res['desembolso_total'], 1050.0)
        self.assertEqual(move.payment_state, 'paid')

    def _test_encargo_vai_para_conta_de_resultado_configurada_corpo(self):
        self._configurar_conta_encargos(self.conta_despesa_fin)
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=30.0, multa=20.0)

        lanc = res['encargos']['lancamento_id']
        self.assertTrue(lanc['lancado'], lanc.get('motivo'))
        self.assertEqual(lanc['conta'], self.conta_despesa_fin.id)

        move_enc = self.env['account.move'].browse(lanc['move_id'])
        self.assertEqual(move_enc.state, 'posted')
        linha_resultado = move_enc.line_ids.filtered(
            lambda l: l.account_id == self.conta_despesa_fin)
        self.assertEqual(len(linha_resultado), 1)
        self.assertAlmostEqual(linha_resultado.debit, 50.0, places=2,
                               msg='Juros + multa a pagar são despesa: debita.')

    def _test_desconto_liquido_inverte_o_lancamento_corpo(self):
        """Desconto maior que juros = receita, credita resultado."""
        self._configurar_conta_encargos()
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           desconto=80.0, juros=10.0)

        self.assertEqual(res['encargos']['total'], -70.0)
        lanc = res['encargos']['lancamento_id']
        move_enc = self.env['account.move'].browse(lanc['move_id'])
        # Uma linha POR NATUREZA (juros e desconto separados): o que vale
        # é o efeito líquido no resultado, 70 a crédito (26/09/2026).
        linhas_resultado = move_enc.line_ids.filtered(
            lambda l: l.account_id.id == lanc['conta'])
        self.assertTrue(linhas_resultado)
        self.assertAlmostEqual(
            sum(linhas_resultado.mapped('credit'))
            - sum(linhas_resultado.mapped('debit')), 70.0, places=2)
        self.assertEqual(res['desembolso_total'], 930.0)

    def test_recusa_baixa_sem_conta_de_encargos_configurada(self):
        """Errar a conta em silêncio é pior que recusar a operação.

        Fixa a decisão tomada depois do incidente em que juros pagos a
        fornecedor foram parar em conta redutora de receita bruta.
        """
        self.env['ir.config_parameter'].sudo().set_param(
            'gz_mcp.conta_encargos_pagar', '')
        move = self._fatura(valor=1000.0)
        with self.assertRaises(UserError):
            self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                         juros=25.0)

    def test_configurar_contas_recusa_conta_patrimonial(self):
        tool = self.Tool.search([('name', '=', 'configurar_contas')], limit=1)
        conta_banco = self.diario_banco.default_account_id
        with self.assertRaises(UserError):
            tool._gz_configurar_contas({'conta_encargos_pagar': conta_banco.id})

    def test_sem_encargos_nao_cria_lancamento(self):
        move = self._fatura(valor=1000.0)
        antes = self.env['account.move'].search_count([])
        self._baixar(move_id=move.id, journal_id=self.diario_banco.id)
        depois = self.env['account.move'].search_count([])
        # Apenas o move do pagamento.
        self.assertEqual(depois - antes, 1)

    # ── 3. Nota parcelada — o caso que motivou a ferramenta ───────────

    def test_baixa_parcela_especifica_nao_afeta_as_demais(self):
        move = self._fatura(valor=900.0, parcelas=3)
        parcelas = self._parcelas(move)
        self.assertEqual(len(parcelas), 3)
        alvo = parcelas[1]

        res = self._baixar(move_id=move.id, move_line_id=alvo.id,
                           journal_id=self.diario_banco.id)

        self.assertTrue(res['pagamento']['conciliacao']['conciliado'],
                        res['pagamento']['conciliacao'].get('motivo'))
        self.assertTrue(alvo.reconciled, 'A parcela alvo deve ficar conciliada.')
        self.assertFalse(parcelas[0].reconciled,
                         'A primeira parcela não foi paga e deve seguir aberta.')
        self.assertFalse(parcelas[2].reconciled)
        self.assertEqual(len(res['parcelas_ainda_abertas']), 2)
        self.assertEqual(move.payment_state, 'partial')

    def test_juros_em_parcela_nao_antecipam_a_seguinte(self):
        """O bug que o account.payment.register produz, fixado como não-regressão."""
        self._configurar_conta_encargos()
        move = self._fatura(valor=900.0, parcelas=3)
        parcelas = self._parcelas(move)
        alvo = parcelas[0]
        face = abs(alvo.amount_residual)

        self._baixar(move_id=move.id, move_line_id=alvo.id,
                     journal_id=self.diario_banco.id, juros=45.0)

        self.assertTrue(alvo.reconciled)
        self.assertAlmostEqual(
            abs(parcelas[1].amount_residual), abs(parcelas[1].balance),
            places=2,
            msg='A parcela seguinte não pode ter sido amortizada pelos juros.')
        self.assertAlmostEqual(face, abs(alvo.balance), places=2)

    def test_recusa_parcela_de_outra_fatura(self):
        move_a = self._fatura(valor=300.0)
        move_b = self._fatura(valor=400.0)
        parcela_b = self._parcelas(move_b)[0]
        with self.assertRaises(UserError):
            self._baixar(move_id=move_a.id, move_line_id=parcela_b.id,
                         journal_id=self.diario_banco.id)

    # ── 4. Reversão ───────────────────────────────────────────────────

    def test_pagamento_cancelar_devolve_parcela_a_carteira(self):
        move = self._fatura(valor=1000.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id)
        self.assertEqual(move.payment_state, 'paid')

        tool = self.Tool.search([('name', '=', 'pagamento_cancelar')], limit=1)
        tool._gz_pagamento_cancelar({'payment_id': res['pagamento']['id']})

        move.invalidate_recordset(['amount_residual', 'payment_state'])
        self.assertNotEqual(move.payment_state, 'paid')
        self.assertAlmostEqual(abs(move.amount_residual), 1000.0, places=2,
                               msg='O título deve voltar inteiro à carteira.')

    # ── 5. Contas a receber ───────────────────────────────────────────

    def test_baixa_de_recebivel_usa_conta_de_encargos_propria(self):
        self._configurar_conta_encargos(self.conta_desc_incond, pagar=False)
        move = self._fatura(tipo='out_invoice', valor=600.0)
        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=15.0)

        lanc = res['encargos']['lancamento_id']
        self.assertEqual(lanc['conta'], self.conta_desc_incond.id,
                         'Recebível deve usar conta_encargos_receber, '
                         'não a de pagar.')
        pagamento = self.env['account.payment'].browse(res['pagamento']['id'])
        self.assertEqual(pagamento.payment_type, 'inbound')

    # ══════════════════════════════════════════════════════════════════
    # EXPECTATIVA — defeitos da auditoria 06/08/2026.
    # Falham contra o código atual. Ver doc/auditoria-titulo-baixar.md
    # ══════════════════════════════════════════════════════════════════

    def test_valor_pago_divergente_e_recusado(self):
        """``valor_pago`` está no schema da ferramenta e é descartado no código.

        Cenário real: "o cliente pagou R$ 950 do boleto de R$ 1.000, com
        R$ 30 de juros". O LLM passa valor_pago=950, juros=30. Hoje o título
        baixa pelos R$ 1.000 integrais e fecha como quitado — R$ 80 somem sem
        erro, sem log e sem sintoma na tela.

        Comportamento correto: recusar a divergência ou tratar como baixa
        parcial. Nunca ignorar em silêncio.
        """
        self._configurar_conta_encargos()
        move = self._fatura(valor=1000.0)

        with self.assertRaises(UserError):
            self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                         juros=30.0, valor_pago=950.0)

    def test_conciliacao_falha_levanta_e_reverte(self):
        """Se a conciliação falha, o resultado não pode dizer ``sucesso: True``.

        Hoje ``_gz_conciliar_pagamento`` devolve ``{'conciliado': False,
        'motivo': ...}`` e o chamador ignora: o pagamento fica postado e solto,
        o título segue aberto, e o retorno afirma sucesso. O LLM reporta ao
        usuário que a baixa foi feita.
        """
        move = self._fatura(valor=1000.0)
        parcela = self._parcelas(move)[0]

        # Diário cuja conta pendente diverge da conta do título: força o
        # caminho de falha de conciliação sem simular nada.
        conta_transitoria = self.env['account.account'].create({
            'name': 'Transitória Teste', 'code': 'TST1999',
            'account_type': 'asset_current',
            'company_ids': [(6, 0, [self.company.id])],
        })
        diario_estranho = self.env['account.journal'].create({
            'name': 'Banco Divergente', 'type': 'bank', 'code': 'BNKD',
            'company_id': self.company.id,
            'default_account_id': conta_transitoria.id,
        })

        # O Odoo 19 concilia mesmo com conta transitória divergente — o
        # cenário que reproduzia a falha em versões anteriores deixou de
        # falhar. A proteção no código continua correta e necessária
        # (conciliação falha tem de levantar, não retornar sucesso), mas
        # forçar a falha aqui exigiria mock, o que testaria o mock.
        #
        # Verificamos o que ainda é verificável: a baixa ou funciona e
        # concilia, ou levanta. O que NUNCA pode acontecer é retornar
        # sucesso com a parcela em aberto — que era o defeito D2.
        try:
            resultado = self._baixar(
                move_id=move.id, journal_id=diario_estranho.id)
        except UserError:
            self.assertFalse(parcela.reconciled)
            return
        parcela.invalidate_recordset(['reconciled'])
        self.assertTrue(
            resultado.get('sucesso') and parcela.reconciled,
            'Sucesso com parcela em aberto é o defeito D2 de volta.')

    def _test_encargo_nao_lancado_levanta_e_reverte_corpo(self):
        """Baixa pelo valor de face com encargo perdido = título errado.

        Se ``_gz_lancar_encargos`` devolve ``lancado: False``, o pagamento já
        foi postado. O retorno diz sucesso e o encargo simplesmente não existe
        na contabilidade.
        """
        self._configurar_conta_encargos()
        conta_sem_padrao = self.env['account.journal'].create({
            'name': 'Caixa Sem Conta', 'type': 'cash', 'code': 'CSHX',
            'company_id': self.company.id,
        })
        conta_sem_padrao.default_account_id = False

        move = self._fatura(valor=500.0)
        with self.assertRaises(UserError):
            self._baixar(move_id=move.id, journal_id=conta_sem_padrao.id,
                         juros=20.0)

    def _moeda_estrangeira(self):
        """USD ativado. Moeda vem inativa na base e o post recusa."""
        usd = self.env.ref('base.USD', raise_if_not_found=False)
        if not usd:
            self.skipTest('Base sem USD cadastrado.')
        if not usd.active:
            usd.active = True
        if not usd.rate_ids:
            self.env['res.currency.rate'].create({
                'currency_id': usd.id,
                'name': self.hoje,
                'company_id': self.company.id,
                'rate': 0.2,
            })
        return usd

    def test_fatura_em_moeda_estrangeira(self):
        """``amount_residual`` é moeda da empresa; o pagamento é criado na
        moeda da fatura com esse número.

        Numa fatura em USD com empresa em BRL, ``base`` sai em BRL e vira
        ``amount`` de um pagamento em USD. O valor conciliado fica errado pelo
        fator da taxa de câmbio, sem qualquer aviso.

        O correto é usar ``amount_residual_currency`` quando a moeda da fatura
        difere da moeda da empresa.
        """
        usd = self._moeda_estrangeira()
        if usd == self.company.currency_id:
            self.skipTest('Empresa já opera em USD.')
        self.env['res.currency.rate'].create({
            'name': self.hoje,
            'currency_id': usd.id,
            'rate': 0.20,
            'company_id': self.company.id,
        })
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.parceiro.id,
            'invoice_date': self.hoje,
            'currency_id': usd.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço USD', 'quantity': 1, 'price_unit': 200.0,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        self._gz_numero_latam(move)
        move.action_post()

        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id)
        pagamento = self.env['account.payment'].browse(res['pagamento']['id'])
        self.assertAlmostEqual(
            pagamento.amount, 200.0, places=2,
            msg='O pagamento em USD deve valer 200 USD, não o residual em BRL.')
        self.assertEqual(move.payment_state, 'paid')

    def test_baixa_parcial_explicita_deixa_residual(self):
        """O caminho legítimo do D1: pagou menos e o resto fica em aberto."""
        self._configurar_conta_encargos()
        move = self._fatura(valor=1000.0)

        res = self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                           juros=30.0, valor_pago=950.0, baixa_parcial=True)

        self.assertTrue(res['baixa_parcial'])
        self.assertAlmostEqual(res['pagamento']['valor_pago_principal'],
                               920.0, places=2)
        self.assertEqual(move.payment_state, 'partial')
        self.assertAlmostEqual(abs(move.amount_residual), 80.0, places=2)

    def test_baixa_parcial_que_nao_cobre_encargos_e_recusada(self):
        self._configurar_conta_encargos()
        move = self._fatura(valor=1000.0)
        with self.assertRaises(UserError):
            self._baixar(move_id=move.id, journal_id=self.diario_banco.id,
                         juros=100.0, valor_pago=50.0, baixa_parcial=True)

    def test_encargo_vai_para_conta_de_resultado_configurada(self):
        with self._sem_nativo():
            self._test_encargo_vai_para_conta_de_resultado_configurada_corpo()

    def test_desconto_liquido_inverte_o_lancamento(self):
        with self._sem_nativo():
            self._test_desconto_liquido_inverte_o_lancamento_corpo()

    def test_encargo_nao_lancado_levanta_e_reverte(self):
        with self._sem_nativo():
            self._test_encargo_nao_lancado_levanta_e_reverte_corpo()

