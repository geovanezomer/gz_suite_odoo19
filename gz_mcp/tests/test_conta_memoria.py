# -*- coding: utf-8 -*-
"""Testes da memória de classificação contábil.

O risco aqui não é técnico, é contábil: uma sugestão errada aceita por
distração classifica despesa na conta errada, e isso não gera erro nenhum
— os totais fecham, o DRE sai, e só o comparativo entre meses fica sem
sentido. Por isso os casos mais importantes são os de **não sugerir**:
histórico curto, fornecedor sem predominância, memória desativada.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
"""
from datetime import date

from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestContaMemoria(TransactionCase):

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
        cls.Memoria = cls.env['gz.conta.memoria']

        cls.energia = cls.env['account.account'].create({
            'name': 'Energia Elétrica', 'code': 'TSTC4311',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        cls.combustivel = cls.env['account.account'].create({
            'name': 'Combustíveis e Lubrificantes', 'code': 'TSTC4321',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        cls.refeicoes = cls.env['account.account'].create({
            'name': 'Refeições e Lanches', 'code': 'TSTC4331',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })

        cls.concessionaria = cls.env['res.partner'].create({
            'name': 'CELESC Distribuição', 'vat': '08336783000190',
        })
        cls.posto = cls.env['res.partner'].create({
            'name': 'Posto Serafim', 'vat': '11444777000161',
        })
        cls.novo = cls.env['res.partner'].create({'name': 'Fornecedor Novo'})


    def _gz_numero_latam(self, move):
        """Número exigido pela localização latam — ver test_titulo_baixar."""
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
    def _aprender(self, partner, conta, vezes=3, descricao=None, valor=100.0):
        for i in range(vezes):
            self.Memoria.gz_registrar(
                partner, conta,
                descricao=(descricao % i) if descricao and '%' in descricao
                else descricao,
                valor=valor, company=self.company)

    # ── 1. Registro nos dois níveis ───────────────────────────────────

    def test_registra_nivel_do_item_e_do_fornecedor(self):
        """Um registro para o item, outro para o fornecedor inteiro."""
        self.Memoria.gz_registrar(
            self.posto, self.combustivel,
            descricao='GASOLINA COMUM 45L', valor=300.0)
        self.assertTrue(self.Memoria.search([
            ('partner_id', '=', self.posto.id),
            ('padrao_item', '!=', False),
        ]))
        self.assertTrue(self.Memoria.search([
            ('partner_id', '=', self.posto.id),
            ('padrao_item', '=', False),
        ]))

    def test_item_com_numeros_diferentes_e_o_mesmo_padrao(self):
        self.Memoria.gz_registrar(self.posto, self.combustivel,
                                  descricao='GASOLINA COMUM 45,3L')
        self.Memoria.gz_registrar(self.posto, self.combustivel,
                                  descricao='GASOLINA COMUM 38,7L')
        registros = self.Memoria.search([
            ('partner_id', '=', self.posto.id),
            ('padrao_item', '!=', False),
        ])
        self.assertEqual(len(registros), 1)
        self.assertEqual(registros.ocorrencias, 2)

    def test_sem_parceiro_ou_conta_nao_registra(self):
        self.assertFalse(self.Memoria.gz_registrar(
            self.env['res.partner'], self.energia))
        self.assertFalse(self.Memoria.gz_registrar(
            self.posto, self.env['account.account']))

    # ── 2. Sugestão ───────────────────────────────────────────────────

    def test_nao_sugere_com_historico_curto(self):
        """Uma classificação pode ter sido descuido de quem lançou."""
        self.Memoria.gz_registrar(self.concessionaria, self.energia)
        self.assertFalse(self.Memoria.gz_sugerir(self.concessionaria))

    def test_sugere_apos_o_minimo(self):
        self._aprender(self.concessionaria, self.energia, vezes=3)
        sugestao = self.Memoria.gz_sugerir(self.concessionaria)
        self.assertEqual(sugestao['account_id'], self.energia.id)
        self.assertEqual(sugestao['nivel'], 'fornecedor')

    def test_item_tem_precedencia_sobre_fornecedor(self):
        """Posto vende combustível e também lanche.

        A classificação do item específico tem que vencer a conta geral do
        fornecedor — é justamente o caso que a granularidade dupla existe
        para resolver.
        """
        self._aprender(self.posto, self.combustivel, vezes=8,
                       descricao='GASOLINA COMUM %d L')
        self._aprender(self.posto, self.refeicoes, vezes=3,
                       descricao='LANCHE CONVENIENCIA %d')

        sugestao = self.Memoria.gz_sugerir(
            self.posto, descricao='LANCHE CONVENIENCIA 99')
        self.assertEqual(sugestao['account_id'], self.refeicoes.id)
        self.assertEqual(sugestao['nivel'], 'item')

    def test_fornecedor_sem_predominancia_nao_sugere_conta(self):
        """Notas espalhadas por várias contas não têm conta habitual.

        Responder a mais frequente seria chute com aparência de dado.
        """
        self._aprender(self.posto, self.combustivel, vezes=4)
        self._aprender(self.posto, self.refeicoes, vezes=4)
        sugestao = self.Memoria.gz_sugerir(self.posto)
        self.assertTrue(sugestao.get('indefinido'))
        self.assertFalse(sugestao.get('account_id'))
        self.assertTrue(sugestao.get('candidatas'))

    def test_predominancia_clara_sugere(self):
        self._aprender(self.posto, self.combustivel, vezes=9)
        self._aprender(self.posto, self.refeicoes, vezes=1)
        sugestao = self.Memoria.gz_sugerir(self.posto)
        self.assertEqual(sugestao['account_id'], self.combustivel.id)

    def test_fornecedor_sem_historico_nao_sugere(self):
        self.assertFalse(self.Memoria.gz_sugerir(self.novo))

    def test_memoria_desativada_nao_sugere(self):
        self._aprender(self.concessionaria, self.energia, vezes=3)
        self.Memoria.search([
            ('partner_id', '=', self.concessionaria.id)]).ativo = False
        self.assertFalse(self.Memoria.gz_sugerir(self.concessionaria))

    def test_sugestao_sempre_traz_a_razao(self):
        """Sugestão sem explicação é palpite com aparência de dado."""
        self._aprender(self.concessionaria, self.energia, vezes=4)
        sugestao = self.Memoria.gz_sugerir(self.concessionaria)
        self.assertTrue(sugestao.get('razao'))
        self.assertIn('4', sugestao['razao'])

    def test_memoria_separa_compra_de_venda(self):
        self._aprender(self.concessionaria, self.energia, vezes=3)
        self.assertFalse(self.Memoria.gz_sugerir(
            self.concessionaria, move_type='out_invoice'))

    def test_memoria_e_por_empresa(self):
        outra = self.env['res.company'].create({'name': 'Empresa Conta 2'})
        self._aprender(self.concessionaria, self.energia, vezes=3)
        self.assertTrue(self.Memoria.gz_sugerir(self.concessionaria))
        self.assertFalse(
            self.Memoria.gz_sugerir(self.concessionaria, company=outra))

    # ── 3. Aprendizado ao postar ──────────────────────────────────────

    def test_postar_fatura_alimenta_a_memoria(self):
        """Postar é quando a classificação vira decisão contábil."""
        diario = self.env['account.journal'].search(
            [('type', '=', 'purchase'),
             ('company_id', '=', self.company.id)], limit=1)
        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.concessionaria.id,
            'invoice_date': self.hoje,
            'journal_id': diario.id,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'CONSUMO ENERGIA 08/2026',
                'quantity': 1, 'price_unit': 850.0,
                'account_id': self.energia.id,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        antes = self.Memoria.search_count([
            ('partner_id', '=', self.concessionaria.id)])
        self._gz_numero_latam(move)
        move.action_post()
        depois = self.Memoria.search_count([
            ('partner_id', '=', self.concessionaria.id)])
        self.assertGreater(depois, antes)

    def test_rascunho_nao_alimenta_a_memoria(self):
        """Rascunho é palpite que ainda pode ser corrigido."""
        diario = self.env['account.journal'].search(
            [('type', '=', 'purchase'),
             ('company_id', '=', self.company.id)], limit=1)
        self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.novo.id,
            'invoice_date': self.hoje,
            'journal_id': diario.id,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'ITEM QUALQUER', 'quantity': 1,
                'price_unit': 100.0, 'account_id': self.energia.id,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        self.assertFalse(self.Memoria.search_count([
            ('partner_id', '=', self.novo.id)]))

    # ── 4. Ferramenta MCP ─────────────────────────────────────────────

    def _tool(self):
        tool = self.env['ai.tool'].search(
            [('name', '=', 'conta_sugerir')], limit=1)
        self.assertTrue(tool, 'Ferramenta conta_sugerir não registrada.')
        return tool

    def test_ferramenta_encontra_por_documento(self):
        self._aprender(self.concessionaria, self.energia, vezes=3)
        res = self._tool()._gz_conta_sugerir(
            {'documento': '08.336.783/0001-90'})
        self.assertTrue(res['sucesso'])
        self.assertEqual(res['sugestao']['account_id'], self.energia.id)

    def test_ferramenta_encontra_por_nome(self):
        self._aprender(self.concessionaria, self.energia, vezes=3)
        res = self._tool()._gz_conta_sugerir({'nome': 'CELESC'})
        self.assertTrue(res['sucesso'])
        self.assertEqual(res['sugestao']['account_id'], self.energia.id)

    def test_ferramenta_sem_fornecedor_explica(self):
        res = self._tool()._gz_conta_sugerir({})
        self.assertFalse(res['sucesso'])
        self.assertTrue(res['motivo'])

    def test_ferramenta_sem_historico_explica_o_minimo(self):
        res = self._tool()._gz_conta_sugerir({'partner_id': self.novo.id})
        self.assertTrue(res['sucesso'])
        self.assertFalse(res['sugestao'])
        self.assertIn('3', res['motivo'])

    # ── 5. Triagem usa a classificação ────────────────────────────────

    def test_triagem_manda_fornecedor_sem_conta_habitual_para_excecao(self):
        """Sem conta habitual, alguém precisa decidir — é o critério da pilha."""
        nota = self.env['gz.nfe.recebida'].create({
            'chave': '42' + '5' * 42,
            'numero': '1', 'serie': '1',
            'data_emissao': self.hoje,
            'valor_total': 100.0,
            'emitente_cnpj': '11444777000161',
            'emitente_nome': 'Posto Serafim',
            'company_id': self.company.id,
            'manifestacao': 'ciencia',
        })
        tool = self.env['ai.tool'].search(
            [('name', '=', 'nfe_recebidas_triar')], limit=1)
        res = tool._gz_nfe_recebidas_triar({'ids': [nota.id]})
        self.assertEqual(res['excecao']['quantidade'], 1)

    def test_regra_multiempresa_existe(self):
        regra = self.env.ref(
            'gz_mcp.rule_gz_conta_memoria_company',
            raise_if_not_found=False)
        self.assertTrue(regra)
        # 'global' é palavra reservada em Python: o campo se lê
        # por getattr, não por atributo direto.
        self.assertTrue(getattr(regra, 'global'))
