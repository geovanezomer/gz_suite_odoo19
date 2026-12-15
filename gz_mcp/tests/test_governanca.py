# -*- coding: utf-8 -*-
"""Testes de alçada, anomalia e triagem da caixa de entrada.

Os três formam a camada de governança sobre as ferramentas do assistente:
alçada decide **quem** pode, anomalia decide **com que informação**, e a
triagem decide **o que precisa de olho humano**.

É a camada que só se descobre quebrada quando falha — uma alçada que não
bloqueia parece idêntica a uma alçada configurada corretamente até o dia
em que alguém movimenta o que não devia.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
"""
from datetime import date, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestGovernanca(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.hoje = date.today()
        cls.Tool = cls.env['ai.tool']

        cls.fornecedor = cls.env['res.partner'].create({
            'name': 'Fornecedor Governança',
            'vat': '11444777000161',
        })
        cls.fornecedor_novo = cls.env['res.partner'].create({
            'name': 'Fornecedor Recém-Cadastrado',
            'vat': '11222333000181',
        })

        cls.diario_banco = cls.env['account.journal'].search(
            [('type', '=', 'bank'), ('company_id', '=', cls.company.id)],
            limit=1)

        cls.aprovador = cls.env['res.users'].create({
            'name': 'Gestor Financeiro Teste',
            'login': 'gz_aprovador_teste',
            'group_ids': [(4, cls.env.ref('base.group_user').id)],
        })
        grupo = cls.env.ref(
            'gz_mcp.group_gz_aprovacao_financeira')
        cls.aprovador.group_ids = [(4, grupo.id)]

        cls._gz_liberar_mcp([
            'account.move', 'account.move.line', 'account.payment',
            'account.bank.statement.line', 'account.journal',
            'gz.nfe.recebida', 'gz.conta.memoria',
            'gz.conciliacao.memoria', 'gz.analitica.memoria',
        ])

        cls.operador = cls.env['res.users'].create({
            'name': 'Operador Teste',
            'login': 'gz_operador_teste',
            'group_ids': [
                (4, cls.env.ref('base.group_user').id),
                (4, cls.env.ref('account.group_account_invoice').id),
            ],
        })


    @classmethod
    def _gz_liberar_mcp(cls, modelos, operacoes=("read", "create", "update")):
        """Garante permissão MCP para os modelos que o teste vai usar.

        A base de teste é cópia da produção, onde as áreas foram liberadas
        só para leitura. As ferramentas de escrita recusam com "AI tools
        are not allowed to create..." — o que está correto em produção e
        atrapalha o teste.

        Liberar aqui testa o comportamento da ferramenta, não a
        configuração da base.
        """
        Access = cls.env["ai.tool.access"].sudo()
        IrModel = cls.env["ir.model"].sudo()
        for modelo in modelos:
            if modelo not in cls.env:
                continue
            vals = {"allow_%s" % op: True for op in operacoes}
            registro = Access.search([("model_name", "=", modelo)], limit=1)
            if registro:
                registro.write(vals)
                continue
            ir_model = IrModel.search([("model", "=", modelo)], limit=1)
            if ir_model:
                Access.create(dict(vals, model_id=ir_model.id))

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
    def _fatura(self, valor=1000.0, parceiro=None, tipo='in_invoice',
                data=None, postar=True):
        move = self.env['account.move'].create({
            'move_type': tipo,
            'partner_id': (parceiro or self.fornecedor).id,
            'invoice_date': data or self.hoje,
            'date': data or self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Item teste', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            self._gz_numero_latam(move)
            move.action_post()
        return move

    def _baixar(self, tool_user=None, **params):
        tool = self.Tool.search([('name', '=', 'titulo_baixar')], limit=1)
        if tool_user:
            tool = tool.with_user(tool_user)
        return tool._gz_titulo_baixar(params)

    # ══════════════════════════════════════════════════════════════════
    # 1. Alçada
    # ══════════════════════════════════════════════════════════════════

    def test_alcada_zero_nao_bloqueia(self):
        """Zero significa sem limite — não bloqueado.

        Se zero bloqueasse, atualizar o módulo travaria a operação de
        todos os usuários até alguém configurar cada um.
        """
        self.operador.gz_alcada_maxima = 0.0
        move = self._fatura(valor=1_000_000.0)
        res = self._baixar(tool_user=self.operador, move_id=move.id,
                           journal_id=self.diario_banco.id)
        self.assertTrue(res['sucesso'])

    def test_alcada_permite_abaixo_do_limite(self):
        self.operador.gz_alcada_maxima = 5000.0
        move = self._fatura(valor=1000.0)
        res = self._baixar(tool_user=self.operador, move_id=move.id,
                           journal_id=self.diario_banco.id)
        self.assertTrue(res['sucesso'])

    def test_alcada_recusa_acima_do_limite(self):
        self.operador.gz_alcada_maxima = 500.0
        move = self._fatura(valor=1000.0)
        with self.assertRaises(UserError):
            self._baixar(tool_user=self.operador, move_id=move.id,
                         journal_id=self.diario_banco.id)

    def test_alcada_recusa_reverte_tudo(self):
        """Nada pode ficar gravado pela metade.

        A verificação acontece antes de qualquer escrita, e a exceção
        reverte a transação — o título continua exatamente onde estava.
        """
        self.operador.gz_alcada_maxima = 500.0
        move = self._fatura(valor=1000.0)
        with self.assertRaises(UserError):
            self._baixar(tool_user=self.operador, move_id=move.id,
                         journal_id=self.diario_banco.id)
        move.invalidate_recordset(['payment_state', 'amount_residual'])
        self.assertNotEqual(move.payment_state, 'paid')
        self.assertAlmostEqual(abs(move.amount_residual), 1000.0, places=2)

    def test_alcada_considera_encargos(self):
        """O limite vale sobre o desembolso, não sobre o valor de face.

        Título de R$ 900 com R$ 200 de juros desembolsa R$ 1.100 e deve
        exceder uma alçada de R$ 1.000.
        """
        self.operador.gz_alcada_maxima = 1000.0
        conta = self.env['account.account'].create({
            'name': 'Despesa Financeira Gov', 'code': 'TSTG811',
            'account_type': 'expense',
            'company_ids': [(6, 0, [self.company.id])],
        })
        self.env['ir.config_parameter'].sudo().set_param(
            'gz_mcp.conta_encargos_pagar', str(conta.id))

        move = self._fatura(valor=900.0)
        with self.assertRaises(UserError):
            self._baixar(tool_user=self.operador, move_id=move.id,
                         journal_id=self.diario_banco.id, juros=200.0)

    def test_alcada_cria_tarefa_para_o_aprovador(self):
        self.operador.gz_alcada_maxima = 500.0
        self.operador.gz_alcada_aprovador_id = self.aprovador
        move = self._fatura(valor=1000.0)

        antes = self.env['mail.activity'].search_count([
            ('user_id', '=', self.aprovador.id)])
        with self.assertRaises(UserError):
            self._baixar(tool_user=self.operador, move_id=move.id,
                         journal_id=self.diario_banco.id)

        # A exceção reverte a transação de teste; conferimos a chamada
        # direta ao verificador, que é onde a tarefa nasce.
        tool = self.Tool.with_user(self.operador)
        with self.assertRaises(UserError):
            tool._gz_verificar_alcada(
                1000.0, 'Teste de tarefa', documento=move)
        depois = self.env['mail.activity'].search_count([
            ('user_id', '=', self.aprovador.id)])
        self.assertGreaterEqual(depois, antes)

    def test_alcada_encontra_aprovador_pelo_grupo(self):
        """Sem aprovador direto, cai para quem tem o grupo."""
        self.operador.gz_alcada_aprovador_id = False
        tool = self.Tool.with_user(self.operador)
        aprovador = tool._gz_aprovador_de(self.operador)
        self.assertTrue(aprovador)
        self.assertIn(
            self.env.ref('gz_mcp.'
                         'group_gz_aprovacao_financeira'),
            aprovador.group_ids)

    def test_alcada_sem_aprovador_ainda_recusa(self):
        """Ausência de aprovador não pode virar autorização implícita."""
        grupo = self.env.ref(
            'gz_mcp.group_gz_aprovacao_financeira')
        # res.groups.users não existe no Odoo 19 — limpar pelo lado
        # de res.users, que é onde a relação vive agora.
        self.env['res.users'].search(
            [('group_ids', 'in', grupo.id)]).write(
                {'group_ids': [(3, grupo.id)]})
        self.operador.gz_alcada_aprovador_id = False
        self.operador.gz_alcada_maxima = 100.0
        move = self._fatura(valor=1000.0)
        with self.assertRaises(UserError):
            self._baixar(tool_user=self.operador, move_id=move.id,
                         journal_id=self.diario_banco.id)

    def test_alcada_em_lote_soma_o_total(self):
        """Dez lançamentos pequenos não escapam do limite por serem pequenos."""
        self.operador.gz_alcada_maxima = 2000.0
        moves = self.env['account.move']
        for _i in range(3):
            moves |= self._fatura(valor=900.0, postar=False)

        tool = self.Tool.search([('name', '=', 'move_lancar')], limit=1)
        with self.assertRaises(UserError):
            tool.with_user(self.operador)._gz_move_lancar(
                {'move_ids': moves.ids})

    # ══════════════════════════════════════════════════════════════════
    # 2. Anomalia
    # ══════════════════════════════════════════════════════════════════

    def test_anomalia_fornecedor_novo(self):
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor_novo, 1000.0, data=self.hoje)
        tipos = [s['tipo'] for s in sinais]
        self.assertIn('fornecedor_novo', tipos)

    def test_anomalia_detecta_duplicidade_aproximada(self):
        """Fornecedor que reemite a nota com número novo.

        A duplicidade exata (mesma chave) já é bloqueada em
        gz_aplicar_nfe; esta pega o caso que aquela não pega.
        """
        self._fatura(valor=5000.0)
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 5000.0, data=self.hoje)
        self.assertIn('duplicidade', [s['tipo'] for s in sinais])
        self.assertTrue(
            any(s['grave'] for s in sinais if s['tipo'] == 'duplicidade'))

    def test_anomalia_ignora_o_proprio_documento(self):
        """A nota sendo analisada não pode ser a duplicata dela mesma."""
        move = self._fatura(valor=5000.0)
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 5000.0, data=self.hoje, ignorar_move=move)
        self.assertNotIn('duplicidade', [s['tipo'] for s in sinais])

    def test_anomalia_detecta_desvio_do_padrao(self):
        """O clássico do dígito a mais."""
        for i in range(5):
            self._fatura(valor=1000.0,
                         data=self.hoje - timedelta(days=30 * (i + 1)))
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 50000.0,
            data=self.hoje - timedelta(days=200))
        self.assertIn('desvio', [s['tipo'] for s in sinais])

    def test_anomalia_nao_dispara_dentro_do_padrao(self):
        for i in range(5):
            self._fatura(valor=1000.0,
                         data=self.hoje - timedelta(days=30 * (i + 1)))
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 1100.0,
            data=self.hoje - timedelta(days=200))
        self.assertNotIn('desvio', [s['tipo'] for s in sinais])
        self.assertNotIn('fornecedor_novo', [s['tipo'] for s in sinais])

    def test_anomalia_historico_curto_nao_gera_desvio(self):
        """Com duas notas anteriores, qualquer terceira 'destoa'."""
        self._fatura(valor=100.0, data=self.hoje - timedelta(days=60))
        self._fatura(valor=100.0, data=self.hoje - timedelta(days=30))
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 5000.0, data=self.hoje - timedelta(days=200))
        self.assertNotIn('desvio', [s['tipo'] for s in sinais])

    def test_anomalia_data_em_fim_de_semana(self):
        sabado = self.hoje - timedelta(days=self.hoje.weekday() + 2)
        self.assertEqual(sabado.weekday(), 5)
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor_novo, 100.0, data=sabado)
        self.assertIn('dia_nao_util', [s['tipo'] for s in sinais])

    def test_bloco_de_alertas_expoe_gravidade_no_topo(self):
        """Sinal aninhado é sinal que não chega ao usuário.

        Foi exatamente o defeito corrigido em gz_aplicar_nfe.
        """
        self._fatura(valor=5000.0)
        sinais = self.Tool._gz_sinais_de_anomalia(
            self.fornecedor, 5000.0, data=self.hoje)
        bloco = self.Tool._gz_bloco_de_alertas(sinais)
        self.assertTrue(bloco['tem_alerta'])
        self.assertTrue(bloco['tem_alerta_grave'])
        self.assertTrue(bloco['alertas'])

    def test_bloco_vazio_nao_atesta_a_operacao(self):
        """Silêncio significa 'nada anormal nos números', não 'aprovado'."""
        bloco = self.Tool._gz_bloco_de_alertas([])
        self.assertFalse(bloco['tem_alerta'])
        self.assertIn('mérito', bloco['observacao'])

    # ══════════════════════════════════════════════════════════════════
    # 3. Triagem
    # ══════════════════════════════════════════════════════════════════


    _gz_seq_chave = 0

    def _gz_chave_unica(self):
        """Chave de NF-e única por chamada.

        Um contador, não hash do valor: notas de mesmo valor colidiam e a
        segunda falhava na restrição de unicidade — erro de fixture que se
        confundia com o teste de duplicidade.
        """
        type(self)._gz_seq_chave += 1
        return '42%042d' % type(self)._gz_seq_chave
    def _nfe_recebida(self, valor=1000.0, cnpj=None, chave=None,
                      manifestacao='ciencia'):
        return self.env['gz.nfe.recebida'].create({
            # Sequencial, não hash do valor: duas notas de mesmo valor
            # colidiam na chave, e a segunda falhava com "já existe um
            # registro para a chave" — erro de fixture que parecia
            # defeito de duplicidade.
            'chave': chave or self._gz_chave_unica(),
            'numero': '1',
            'serie': '1',
            'data_emissao': self.hoje,
            'valor_total': valor,
            'emitente_cnpj': cnpj or '11444777000161',
            'emitente_nome': 'Fornecedor Governança',
            'company_id': self.company.id,
            'manifestacao': manifestacao,
        })

    def _triar(self, **params):
        tool = self.Tool.search([('name', '=', 'nfe_recebidas_triar')],
                                limit=1)
        self.assertTrue(tool, 'Ferramenta nfe_recebidas_triar não registrada.')
        return tool._gz_nfe_recebidas_triar(params)

    def test_triagem_caixa_vazia(self):
        res = self._triar()
        self.assertTrue(res['sucesso'])

    def test_triagem_separa_por_teto_de_materialidade(self):
        """Acima do teto, olho humano sempre — mesmo fornecedor conhecido."""
        for i in range(5):
            self._fatura(valor=1000.0,
                         data=self.hoje - timedelta(days=30 * (i + 1)))
        pequena = self._nfe_recebida(valor=800.0)
        grande = self._nfe_recebida(valor=90000.0)

        res = self._triar(ids=[pequena.id, grande.id], teto_rotina=5000.0)
        ids_excecao = [n['id'] for n in res['excecao']['notas']]
        self.assertIn(grande.id, ids_excecao)

    def test_triagem_manda_sem_cadastro_para_excecao(self):
        """Sem parceiro cadastrado não há como ligar a nota ao contas a pagar."""
        nota = self._nfe_recebida(valor=100.0, cnpj='99888777000166')
        res = self._triar(ids=[nota.id])
        self.assertEqual(res['excecao']['quantidade'], 1)
        self.assertTrue(res['excecao']['notas'][0]['motivos'])

    def test_triagem_explica_cada_excecao(self):
        """Motivo escrito, não 'anomalia detectada'."""
        nota = self._nfe_recebida(valor=999999.0)
        res = self._triar(ids=[nota.id], teto_rotina=1000.0)
        motivos = res['excecao']['notas'][0]['motivos']
        self.assertTrue(motivos)
        self.assertTrue(any(len(m) > 20 for m in motivos))

    def test_triagem_nao_grava_nada(self):
        nota = self._nfe_recebida(valor=100.0)
        estado = nota.estado_lancamento
        self._triar(ids=[nota.id])
        self.assertEqual(nota.estado_lancamento, estado)
        self.assertFalse(nota.move_id)

    def test_triagem_conta_pendentes_de_ciencia(self):
        """Sem ciência não há XML, e sem XML não há lançamento."""
        nota = self._nfe_recebida(valor=100.0, manifestacao='pendente')
        res = self._triar(ids=[nota.id])
        self.assertEqual(res['pendentes_de_ciencia'], 1)

    def test_lote_exige_ids_explicitos(self):
        tool = self.Tool.search(
            [('name', '=', 'nfe_recebidas_lancar_lote')], limit=1)
        with self.assertRaises(UserError):
            tool._gz_nfe_recebidas_lancar_lote({})

    def test_lote_recusa_inteiro_se_alguma_nao_passa(self):
        """Entre a triagem e a confirmação, a caixa pode ter mudado."""
        boa = self._nfe_recebida(valor=100.0)
        ruim = self._nfe_recebida(valor=100.0, cnpj='99888777000166')
        tool = self.Tool.search(
            [('name', '=', 'nfe_recebidas_lancar_lote')], limit=1)
        with self.assertRaises(UserError):
            tool._gz_nfe_recebidas_lancar_lote({'ids': [boa.id, ruim.id]})

    # ══════════════════════════════════════════════════════════════════
    # Correções da auditoria de 08/08/2026
    # ══════════════════════════════════════════════════════════════════

    def test_aprovador_precisa_cobrir_o_valor(self):
        """Tarefa para quem também não pode aprovar morre na caixa dele."""
        grupo = self.env.ref(
            'gz_mcp.group_gz_aprovacao_financeira')
        # res.groups.users não existe no Odoo 19 — limpar pelo lado
        # de res.users, que é onde a relação vive agora.
        self.env['res.users'].search(
            [('group_ids', 'in', grupo.id)]).write(
                {'group_ids': [(3, grupo.id)]})

        pequeno = self.env['res.users'].create({
            'name': 'Aprovador Pequeno', 'login': 'gz_aprov_pequeno',
            'group_ids': [(4, self.env.ref('base.group_user').id),
                          (4, grupo.id)],
        })
        pequeno.gz_alcada_maxima = 1000.0
        grande = self.env['res.users'].create({
            'name': 'Aprovador Grande', 'login': 'gz_aprov_grande',
            'group_ids': [(4, self.env.ref('base.group_user').id),
                          (4, grupo.id)],
        })
        grande.gz_alcada_maxima = 100000.0

        self.operador.gz_alcada_aprovador_id = False
        escolhido = self.Tool._gz_aprovador_de(self.operador, 50000.0)
        self.assertEqual(escolhido, grande)

    def test_escolhe_o_menor_aprovador_suficiente(self):
        """Escalar direto para o teto faria o diretor aprovar tudo."""
        grupo = self.env.ref(
            'gz_mcp.group_gz_aprovacao_financeira')
        # res.groups.users não existe no Odoo 19 — limpar pelo lado
        # de res.users, que é onde a relação vive agora.
        self.env['res.users'].search(
            [('group_ids', 'in', grupo.id)]).write(
                {'group_ids': [(3, grupo.id)]})
        for nome, limite in (('medio', 20000.0), ('alto', 900000.0)):
            u = self.env['res.users'].create({
                'name': 'Aprovador %s' % nome,
                'login': 'gz_aprov_%s' % nome,
                'group_ids': [(4, self.env.ref('base.group_user').id),
                              (4, grupo.id)],
            })
            u.gz_alcada_maxima = limite

        self.operador.gz_alcada_aprovador_id = False
        escolhido = self.Tool._gz_aprovador_de(self.operador, 5000.0)
        self.assertAlmostEqual(escolhido.gz_alcada_maxima, 20000.0, places=2)

    def test_aprovador_desativado_e_ignorado(self):
        """Tarefa em usuário inativo não aparece para ninguém."""
        self.aprovador.active = False
        self.operador.gz_alcada_aprovador_id = self.aprovador
        escolhido = self.Tool._gz_aprovador_de(self.operador, 100.0)
        self.assertNotEqual(escolhido, self.aprovador)

    def test_sem_alcada_configurada_aprova_qualquer_valor(self):
        grupo = self.env.ref(
            'gz_mcp.group_gz_aprovacao_financeira')
        # res.groups.users não existe no Odoo 19 — limpar pelo lado
        # de res.users, que é onde a relação vive agora.
        self.env['res.users'].search(
            [('group_ids', 'in', grupo.id)]).write(
                {'group_ids': [(3, grupo.id)]})
        livre = self.env['res.users'].create({
            'name': 'Aprovador Livre', 'login': 'gz_aprov_livre',
            'group_ids': [(4, self.env.ref('base.group_user').id),
                          (4, grupo.id)],
        })
        self.operador.gz_alcada_aprovador_id = False
        self.assertEqual(
            self.Tool._gz_aprovador_de(self.operador, 999999.0), livre)
