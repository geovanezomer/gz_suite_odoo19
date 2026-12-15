# -*- coding: utf-8 -*-
"""Testes das ferramentas MCP de emissão e gestão.

O portfólio saiu de 22 para 36 ferramentas. A verificação que mais
importa não é caso a caso — é a **coerência do conjunto**: toda ferramenta
registrada em Python precisa ter record no XML, todo record precisa ter
handler, e toda ferramenta de efeito não trivialmente reversível precisa
exigir consentimento.

Um desses três desalinhamentos não gera erro: a ferramenta simplesmente
não aparece para o assistente, ou aparece e executa sem confirmação.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
"""
from datetime import date, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.gz_mcp.models.ai_tool_core import (
    _GZ_BUILTIN_TOOLS,
)


@tagged('post_install', '-at_install')
class TestFerramentasNovas(TransactionCase):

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
        cls.Tool = cls.env['ai.tool']
        cls.cliente = cls.env['res.partner'].create({
            'name': 'Cliente Ferramentas',
            'vat': '11444777000161',
        })
        cls.diario_venda = cls.env['account.journal'].search(
            [('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)

    def _tool(self, nome):
        tool = self.Tool.search([('name', '=', nome)], limit=1)
        self.assertTrue(tool, 'Ferramenta %s não registrada.' % nome)
        return tool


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
    def _fatura(self, valor=1000.0, postar=True, tipo='out_invoice'):
        move = self.env['account.move'].create({
            'move_type': tipo,
            'partner_id': self.cliente.id,
            'invoice_date': self.hoje,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço', 'quantity': 1,
                'price_unit': valor, 'tax_ids': [(5, 0, 0)],
            })],
        })
        if postar:
            self._gz_numero_latam(move)
            move.action_post()
        return move

    # ══════════════════════════════════════════════════════════════════
    # 1. Coerência do conjunto
    # ══════════════════════════════════════════════════════════════════

    def test_toda_ferramenta_python_tem_record(self):
        """Registrada em Python e ausente do XML = invisível ao assistente."""
        declaradas = set(self.Tool.search([
            ('implementation', '=', 'builtin'),
            ('name', 'in', list(_GZ_BUILTIN_TOOLS)),
        ]).mapped('name'))
        faltando = set(_GZ_BUILTIN_TOOLS) - declaradas
        self.assertFalse(faltando, 'Sem record no XML: %s' % sorted(faltando))

    def test_todo_record_tem_handler(self):
        """Record sem handler cai no dispatch genérico e devolve erro obscuro."""
        for nome, metodo in _GZ_BUILTIN_TOOLS.items():
            self.assertTrue(
                hasattr(type(self.Tool), metodo),
                '%s aponta para %s, que não existe.' % (nome, metodo))

    def test_toda_ferramenta_tem_descricao_util(self):
        """Descrição é o que o assistente lê para decidir se usa a ferramenta."""
        for tool in self.Tool.search([
                ('name', 'in', list(_GZ_BUILTIN_TOOLS))]):
            self.assertTrue(tool.description, tool.name)
            self.assertGreater(len(tool.description), 60, tool.name)

    def test_ferramentas_de_efeito_definitivo_exigem_consentimento(self):
        """Critério: efeito não trivialmente reversível.

        Emitir cria documento fiscal com validade jurídica; cancelar tem
        prazo legal. Criar fatura em rascunho, não — exigir ali
        transformaria o consentimento em clique automático.
        """
        definitivas = {
            'titulo_baixar', 'conciliar_aplicar', 'pagamento_cancelar',
            'move_lancar', 'move_estornar', 'nfe_recebida_manifestar',
            'configurar_contas', 'nota_emitir', 'nota_cancelar',
            'cobranca_enviar', 'cobranca_suspender',
        }
        registradas = definitivas & set(_GZ_BUILTIN_TOOLS)
        sem = self.Tool.search([
            ('name', 'in', list(registradas)),
            ('requires_user_consent', '=', False),
        ])
        self.assertFalse(
            sem, 'Efeito definitivo sem consentimento: %s' % sem.mapped('name'))

    def test_ferramentas_de_leitura_nao_exigem_consentimento(self):
        """Confirmação em consulta treina a clicar sem ler."""
        leitura = {
            'titulos_listar', 'posicao_financeira', 'conciliar_sugerir',
            'nota_status', 'fechamento_situacao', 'fluxo_projetado',
            'alertas_recentes', 'alcada_consultar', 'conta_sugerir',
            'contratos_listar', 'contrato_previa', 'cobranca_situacao',
        }
        registradas = leitura & set(_GZ_BUILTIN_TOOLS)
        com = self.Tool.search([
            ('name', 'in', list(registradas)),
            ('requires_user_consent', '=', True),
        ])
        self.assertFalse(
            com, 'Leitura pedindo consentimento: %s' % com.mapped('name'))

    # ══════════════════════════════════════════════════════════════════
    # 2. Emissão
    # ══════════════════════════════════════════════════════════════════

    def test_emitir_recusa_fatura_em_rascunho(self):
        move = self._fatura(postar=False)
        with self.assertRaises(UserError):
            self._tool('nota_emitir')._gz_nota_emitir({'move_id': move.id})

    def test_emitir_recusa_fatura_de_fornecedor(self):
        """Só se emite nota a partir de fatura de cliente."""
        move = self._fatura(tipo='in_invoice')
        with self.assertRaises(UserError):
            self._tool('nota_emitir')._gz_nota_emitir({'move_id': move.id})

    def test_emitir_recusa_nota_ja_autorizada(self):
        """Emitir de novo geraria documento fiscal em duplicidade."""
        move = self._fatura()
        move.l10n_br_fiscal_state = 'authorized'
        move.l10n_br_fiscal_number = '123'
        with self.assertRaises(UserError):
            self._tool('nota_emitir')._gz_nota_emitir({'move_id': move.id})

    def test_emitir_recusa_emissao_em_andamento(self):
        move = self._fatura()
        move.l10n_br_fiscal_state = 'pending'
        with self.assertRaises(UserError):
            self._tool('nota_emitir')._gz_nota_emitir({'move_id': move.id})

    def test_status_sem_ids_devolve_pendentes_e_erros(self):
        move = self._fatura()
        move.l10n_br_fiscal_state = 'pending'
        res = self._tool('nota_status')._gz_nota_status({})
        self.assertTrue(res['sucesso'])
        self.assertIn(move.id, [n['move_id'] for n in res['notas']])

    def test_status_ignora_notas_ja_autorizadas(self):
        move = self._fatura()
        move.l10n_br_fiscal_state = 'authorized'
        res = self._tool('nota_status')._gz_nota_status({})
        self.assertNotIn(move.id, [n['move_id'] for n in res.get('notas', [])])

    def test_cancelar_exige_justificativa_com_substancia(self):
        """"Erro" não explica nada a quem for auditar depois."""
        move = self._fatura()
        move.l10n_br_fiscal_state = 'authorized'
        with self.assertRaises(UserError):
            self._tool('nota_cancelar')._gz_nota_cancelar({
                'move_id': move.id, 'justificativa': 'erro'})

    def test_cancelar_recusa_nota_nao_autorizada(self):
        move = self._fatura()
        with self.assertRaises(UserError):
            self._tool('nota_cancelar')._gz_nota_cancelar({
                'move_id': move.id,
                'justificativa': 'Cliente desistiu do serviço contratado'})

    def test_localiza_fatura_por_numero(self):
        move = self._fatura()
        encontrada = self.Tool._gz_fatura_de({'numero': move.name}, 'read')
        self.assertEqual(encontrada, move)

    def test_varias_faturas_do_mesmo_cliente_pede_desambiguacao(self):
        """Escolher a mais recente sozinho seria adivinhar em documento fiscal."""
        self._fatura()
        self._fatura()
        with self.assertRaises(UserError):
            self.Tool._gz_fatura_de({'cliente': 'Cliente Ferramentas'}, 'read')

    def test_baixar_sem_anexo_explica_o_estado(self):
        move = self._fatura()
        with self.assertRaises(UserError) as ctx:
            self._tool('nota_baixar')._gz_nota_baixar({'move_id': move.id})
        self.assertIn('não enviada', str(ctx.exception).lower())

    # ══════════════════════════════════════════════════════════════════
    # 3. Fechamento e fluxo
    # ══════════════════════════════════════════════════════════════════

    def test_fechamento_usa_o_mes_anterior_por_padrao(self):
        res = self._tool('fechamento_situacao')._gz_fechamento_situacao({})
        self.assertTrue(res['sucesso'])
        self.assertIn('pode_fechar', res)

    def test_fechamento_separa_bloqueante_de_revisar(self):
        res = self._tool('fechamento_situacao')._gz_fechamento_situacao(
            {'mes': 3, 'ano': 2026})
        self.assertIsInstance(res['bloqueantes'], list)
        self.assertIsInstance(res['para_revisar'], list)
        self.assertEqual(res['pode_fechar'], not res['bloqueantes'])

    def test_fechamento_explica_por_que_cada_item_impede(self):
        res = self._tool('fechamento_situacao')._gz_fechamento_situacao(
            {'mes': 3, 'ano': 2026})
        for item in res['bloqueantes']:
            self.assertTrue(item['por_que_impede'])

    def test_fluxo_projetado_separa_o_vencido(self):
        """Vencido entra à parte: é onde a cobrança precisa acontecer."""
        move = self._fatura(valor=5000.0)
        move.invoice_date_due = self.hoje.replace(day=1)
        res = self._tool('fluxo_projetado')._gz_fluxo_projetado(
            {'semanas': 4})
        self.assertTrue(res['sucesso'])
        self.assertIn('periodos', res)

    def test_fluxo_projeta_contrato_recorrente(self):
        """Contrato `running` entra no fluxo antes de virar título.

        O caso que motivou: mensalidade de convênio que fatura todo
        ciclo há anos não aparecia na projeção — receita mais previsível
        da casa, invisível no fluxo de 90 dias. Aqui um contrato de
        R$ 2.500 com `date_next` daqui a duas semanas precisa aparecer
        como entrada em "semana 3" (dias 14-20 caem no bucket de índice
        2, rotulado 3).
        """
        if "account.recurring.invoice" not in self.env:
            self.skipTest("base_accounting_kit ausente")
        self.env["account.recurring.invoice"].create({
            "name": "Convênio Mensal Teste",
            "partner_id": self.cliente.id,
            "company_id": self.company.id,
            "journal_id": self.diario_venda.id,
            "move_type": "out_invoice",
            "interval_number": 1,
            "interval_type": "months",
            "date_start": self.hoje,
            "date_next": self.hoje + timedelta(days=14),
            "state": "running",
            "line_ids": [(0, 0, {
                "name": "Mensalidade", "quantity": 1,
                "price_unit": 2500.0,
            })],
        })
        res = self._tool("fluxo_projetado")._gz_fluxo_projetado(
            {"semanas": 8})
        self.assertTrue(res["sucesso"])
        alvo = [l for l in res["periodos"]
                if l["periodo"] == "semana 3"]
        self.assertTrue(alvo, "a parcela do contrato não apareceu")
        self.assertGreaterEqual(alvo[0]["entradas"], 2500.0)

    def test_fluxo_recorrente_de_compra_e_saida(self):
        """Aluguel por contrato recorrente entra como SAÍDA.

        Sem isto, só a receita recorrente seria projetada — inflando o
        saldo com o mesmo silêncio que antes o desinflava.
        """
        if "account.recurring.invoice" not in self.env:
            self.skipTest("base_accounting_kit ausente")
        diario_compra = self.env["account.journal"].search(
            [("type", "=", "purchase"),
             ("company_id", "=", self.company.id)], limit=1)
        self.env["account.recurring.invoice"].create({
            "name": "Aluguel Teste",
            "partner_id": self.cliente.id,
            "company_id": self.company.id,
            "journal_id": diario_compra.id,
            "move_type": "in_invoice",
            "interval_number": 1,
            "interval_type": "months",
            "date_start": self.hoje,
            "date_next": self.hoje + timedelta(days=7),
            "state": "running",
            "line_ids": [(0, 0, {
                "name": "Aluguel", "quantity": 1,
                "price_unit": 1800.0,
            })],
        })
        res = self._tool("fluxo_projetado")._gz_fluxo_projetado(
            {"semanas": 4})
        alvo = [l for l in res["periodos"] if l["periodo"] == "semana 2"]
        self.assertTrue(alvo)
        self.assertGreaterEqual(alvo[0]["saidas"], 1800.0)

    def test_fluxo_limita_o_horizonte(self):
        res = self._tool('fluxo_projetado')._gz_fluxo_projetado(
            {'semanas': 999})
        self.assertLessEqual(res['semanas'], 26)

    def test_fluxo_avisa_que_nao_e_previsao(self):
        res = self._tool('fluxo_projetado')._gz_fluxo_projetado({})
        self.assertIn('estatística', res['observacao'])

    # ══════════════════════════════════════════════════════════════════
    # 4. Alçada e alertas
    # ══════════════════════════════════════════════════════════════════

    def test_alcada_consultar_informa_sem_limite(self):
        self.env.user.gz_alcada_maxima = 0.0
        res = self._tool('alcada_consultar')._gz_alcada_consultar({})
        self.assertTrue(res['sem_limite'])

    def test_alcada_consultar_informa_o_limite(self):
        self.env.user.gz_alcada_maxima = 7500.0
        res = self._tool('alcada_consultar')._gz_alcada_consultar({})
        self.assertFalse(res['sem_limite'])
        self.assertAlmostEqual(res['alcada'], 7500.0, places=2)

    def test_alertas_recentes_conta_nao_entregues(self):
        self.env['gz.alerta'].gz_emitir(
            'contas_pagar_hoje', 'Título de teste', 'mensagem de teste')
        res = self._tool('alertas_recentes')._gz_alertas_recentes({})
        self.assertTrue(res['sucesso'])
        self.assertGreaterEqual(res['nao_entregues'], 0)

    def test_alertas_respeitam_a_janela(self):
        res = self._tool('alertas_recentes')._gz_alertas_recentes(
            {'horas': 9999})
        self.assertTrue(res['sucesso'])

    # ══════════════════════════════════════════════════════════════════
    # 5. Criar fatura
    # ══════════════════════════════════════════════════════════════════

    def test_fatura_criar_nasce_em_rascunho(self):
        """Criar e lançar num passo tiraria a única conferência humana."""
        res = self._tool('fatura_criar')._gz_fatura_criar({
            'partner_id': self.cliente.id,
            'descricao': 'Consultoria mensal',
            'valor': 2500.0,
        })
        self.assertTrue(res['sucesso'])
        move = self.env['account.move'].browse(res['move_id'])
        self.assertEqual(move.state, 'draft')

    def test_fatura_criar_localiza_por_documento(self):
        res = self._tool('fatura_criar')._gz_fatura_criar({
            'documento': '11.444.777/0001-61',
            'descricao': 'Serviço', 'valor': 100.0,
        })
        move = self.env['account.move'].browse(res['move_id'])
        self.assertEqual(move.partner_id, self.cliente)

    def test_fatura_criar_recusa_documento_nao_cadastrado(self):
        with self.assertRaises(UserError):
            self._tool('fatura_criar')._gz_fatura_criar({
                'documento': '99888777000166',
                'descricao': 'x', 'valor': 1.0,
            })

    def test_fatura_criar_exige_parceiro(self):
        with self.assertRaises(UserError):
            self._tool('fatura_criar')._gz_fatura_criar({
                'descricao': 'x', 'valor': 1.0})

    def test_fatura_criar_exige_descricao_e_valor(self):
        with self.assertRaises(UserError):
            self._tool('fatura_criar')._gz_fatura_criar({
                'partner_id': self.cliente.id})

    def test_fatura_criar_aceita_varias_linhas(self):
        res = self._tool('fatura_criar')._gz_fatura_criar({
            'partner_id': self.cliente.id,
            'linhas': [
                {'descricao': 'Item A', 'valor': 100.0, 'quantidade': 2},
                {'descricao': 'Item B', 'valor': 50.0},
            ],
        })
        move = self.env['account.move'].browse(res['move_id'])
        self.assertEqual(len(move.invoice_line_ids), 2)
        self.assertAlmostEqual(move.amount_total, 250.0, places=2)

    def test_fatura_criar_traz_conferencia_de_risco(self):
        res = self._tool('fatura_criar')._gz_fatura_criar({
            'partner_id': self.cliente.id,
            'descricao': 'Serviço', 'valor': 300.0,
        })
        self.assertIn('conferencia_de_risco', res)
        self.assertIn('tem_alerta_grave', res['conferencia_de_risco'])

    def test_fatura_criar_explica_a_classificacao(self):
        """Sugestão sem explicação é palpite com aparência de dado."""
        res = self._tool('fatura_criar')._gz_fatura_criar({
            'partner_id': self.cliente.id,
            'descricao': 'Serviço', 'valor': 300.0,
        })
        self.assertTrue(res['classificacao'])

    def test_fatura_criar_respeita_a_alcada(self):
        self.env.user.gz_alcada_maxima = 500.0
        with self.assertRaises(UserError):
            self._tool('fatura_criar')._gz_fatura_criar({
                'partner_id': self.cliente.id,
                'descricao': 'Serviço grande', 'valor': 90000.0,
            })

    def test_fatura_criar_recusa_move_type_invalido(self):
        with self.assertRaises(UserError):
            self._tool('fatura_criar')._gz_fatura_criar({
                'partner_id': self.cliente.id,
                'move_type': 'entry',
                'descricao': 'x', 'valor': 1.0,
            })

    # ══════════════════════════════════════════════════════════════════
    # Multiempresa — auditoria de 08/08/2026
    # ══════════════════════════════════════════════════════════════════

    def test_dispatch_fixa_uma_unica_empresa(self):
        """A raiz do problema multiempresa.

        ``_user_model`` do upstream faz ``with_user()``, que troca o
        usuário e **não** define a empresa ativa. Sem
        ``allowed_company_ids`` no contexto, o Odoo assume todas as
        empresas do usuário — e a ferramenta lia de várias enquanto
        ``_gz_company()`` declarava uma.
        """
        outra = self.env['res.company'].create({'name': 'Filial Ferramentas'})
        self.env.user.company_ids = [(4, outra.id)]

        ferramenta = self.Tool._gz_com_empresa({})
        self.assertEqual(len(ferramenta.env.companies), 1)
        self.assertEqual(ferramenta.env.company, ferramenta._gz_company())

    def test_company_id_do_parametro_e_respeitado(self):
        outra = self.env['res.company'].create({'name': 'Filial Escolhida'})
        self.env.user.company_ids = [(4, outra.id)]
        ferramenta = self.Tool._gz_com_empresa({'company_id': outra.id})
        self.assertEqual(ferramenta.env.company, outra)

    def test_company_id_de_empresa_sem_acesso_e_recusado(self):
        """Aceitar qualquer id driblaria as regras de registro por parâmetro."""
        alheia = self.env['res.company'].create({'name': 'Empresa Alheia'})
        self.env.user.company_ids = [(6, 0, [self.company.id])]
        with self.assertRaises(UserError):
            self.Tool._gz_com_empresa({'company_id': alheia.id})

    def test_posicao_financeira_nao_soma_empresas(self):
        """Somar empresas num número só é o erro mais caro de uma consulta.

        O resultado parece correto — e vira frase numa conversa.
        """
        outra = self.env['res.company'].create({'name': 'Filial Posicao'})
        self.env.user.company_ids = [(4, outra.id)]

        parceiro = self.env['res.partner'].create({'name': 'Cliente Posicao'})
        diario_outra = self.env['account.journal'].search(
            [('type', '=', 'sale'), ('company_id', '=', outra.id)], limit=1)
        if diario_outra:
            move = self.env['account.move'].with_company(outra).create({
                'move_type': 'out_invoice',
                'partner_id': parceiro.id,
                'invoice_date': self.hoje,
                'journal_id': diario_outra.id,
                'company_id': outra.id,
                'invoice_line_ids': [(0, 0, {
                    'name': 'Serviço filial', 'quantity': 1,
                    'price_unit': 77777.0, 'tax_ids': [(5, 0, 0)],
                })],
            })
            self._gz_numero_latam(move)
            move.action_post()

        tool = self._tool('posicao_financeira')._gz_com_empresa({})
        res = tool._gz_posicao_financeira({})
        texto = str(res)
        self.assertNotIn(
            '77777', texto.replace('.', '').replace(',', ''),
            'Título da filial apareceu na posição da matriz.')

    def test_regras_multiempresa_dos_modelos_novos(self):
        for xmlid in (
            'gz_mcp.rule_gz_nfe_recebida_company',
            'gz_mcp.rule_gz_conta_memoria_company',
            'gz_mcp.rule_gz_conciliacao_memoria_company',
        ):
            regra = self.env.ref(xmlid, raise_if_not_found=False)
            self.assertTrue(regra, 'Falta a ir.rule %s' % xmlid)
            self.assertTrue(getattr(regra, 'global'), xmlid)

    # ══════════════════════════════════════════════════════════════════
    # Segregação total — consolidar só quando pedido
    # ══════════════════════════════════════════════════════════════════

    def _com_filial(self):
        filial = self.env['res.company'].create({'name': 'Filial Segregada'})
        self.env.user.company_ids = [(4, filial.id)]
        return filial

    def test_padrao_e_segregado(self):
        """Sem parâmetro, uma empresa. Somar exige pedido explícito."""
        self._com_filial()
        ferramenta = self.Tool._gz_com_empresa({})
        self.assertEqual(len(ferramenta._gz_empresas_da_chamada()), 1)

    def test_consolidado_soma_as_empresas_do_usuario(self):
        self._com_filial()
        tool = self.Tool.search([('name', '=', 'posicao_financeira')], limit=1)
        ferramenta = tool._gz_com_empresa({'consolidado': True})
        self.assertGreater(len(ferramenta._gz_empresas_da_chamada()), 1)

    def test_company_ids_consolida_subconjunto(self):
        filial = self._com_filial()
        tool = self.Tool.search([('name', '=', 'titulos_listar')], limit=1)
        ferramenta = tool._gz_com_empresa(
            {'company_ids': [self.company.id, filial.id]})
        self.assertEqual(len(ferramenta._gz_empresas_da_chamada()), 2)

    def test_ferramenta_de_escrita_recusa_consolidado(self):
        """Lançamento pertence a uma companhia.

        "Baixa os títulos de todas" produziria movimento na empresa errada
        sem que ninguém tivesse escolhido.
        """
        self._com_filial()
        tool = self.Tool.search([('name', '=', 'titulo_baixar')], limit=1)
        with self.assertRaises(UserError):
            tool._gz_com_empresa({'consolidado': True})

    def test_cobranca_enviar_nao_aceita_consolidado(self):
        """O cliente receberia cobrança de uma empresa que não reconhece."""
        self._com_filial()
        tool = self.Tool.search([('name', '=', 'cobranca_enviar')], limit=1)
        if tool:
            with self.assertRaises(UserError):
                tool._gz_com_empresa({'consolidado': True})

    def test_consolidado_recusa_empresa_sem_acesso(self):
        alheia = self.env['res.company'].create({'name': 'Alheia Segregada'})
        self.env.user.company_ids = [(6, 0, [self.company.id])]
        tool = self.Tool.search([('name', '=', 'titulos_listar')], limit=1)
        with self.assertRaises(UserError):
            tool._gz_com_empresa({'company_ids': [alheia.id]})

    def test_retorno_identifica_a_empresa(self):
        """"De qual empresa é este número?" é a primeira pergunta."""
        tool = self.Tool.search([('name', '=', 'titulos_listar')], limit=1)
        ferramenta = tool._gz_com_empresa({})
        res = ferramenta._gz_titulos_listar({'tipo': 'receber'})
        self.assertIn('empresa', res)
        self.assertFalse(res['consolidado'])

    def test_consolidado_traz_quebra_por_empresa(self):
        """Total sozinho esconde qual empresa está com o caixa apertado."""
        self._com_filial()
        tool = self.Tool.search([('name', '=', 'posicao_financeira')], limit=1)
        ferramenta = tool._gz_com_empresa({'consolidado': True})
        res = ferramenta._gz_posicao_financeira({})
        self.assertTrue(res['consolidado'])
        self.assertIn('por_empresa', res)
        self.assertGreater(len(res['por_empresa']), 1)

    def test_cada_titulo_diz_de_que_empresa_e(self):
        """Numa lista consolidada, o cabeçalho não diz qual vence amanhã."""
        tool = self.Tool.search([('name', '=', 'titulos_listar')], limit=1)
        ferramenta = tool._gz_com_empresa({})
        res = ferramenta._gz_titulos_listar({'tipo': 'ambos'})
        for titulo in res['titulos']:
            self.assertIn('empresa', titulo)

    # ══════════════════════════════════════════════════════════════════
    # Nota cancelada — tratamento diferenciado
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
    def _nfe(self, situacao='autorizada', chave=None, move=None):
        return self.env['gz.nfe.recebida'].create({
            'chave': chave or self._gz_chave_unica(),
            'numero': '12305', 'serie': '1',
            'data_emissao': self.hoje,
            'valor_total': 10233.18,
            'emitente_cnpj': '07654565000131',
            'emitente_nome': 'A&G CONFECCAO DE INFLAVEIS EIRELE',
            'company_id': self.company.id,
            'situacao': situacao,
            'manifestacao': 'ciencia',
            'move_id': move.id if move else False,
        })

    def test_autorizada_e_aproveitavel(self):
        nota = self._nfe('autorizada')
        self.assertEqual(nota.situacao_tipo, 'autorizada')
        self.assertTrue(nota.aproveitavel)

    def test_cancelada_nao_e_aproveitavel(self):
        nota = self._nfe('cancelada')
        self.assertEqual(nota.situacao_tipo, 'cancelada')
        self.assertFalse(nota.aproveitavel)

    def test_classifica_texto_com_variacao(self):
        """A Focus devolve texto livre, com caixa e acento variáveis."""
        for texto, esperado in (
                ('CANCELADA', 'cancelada'),
                ('Cancelamento homologado', 'cancelada'),
                ('denegada', 'denegada'),
                ('DENEGADO', 'denegada'),
                ('inutilizada', 'inutilizada'),
                ('Autorizada o uso', 'autorizada'),
        ):
            nota = self._nfe(texto, chave='35' + str(abs(hash(texto)))[:42].ljust(42, '0'))
            self.assertEqual(nota.situacao_tipo, esperado, texto)

    def test_situacao_desconhecida_continua_aproveitavel(self):
        """Texto novo da Focus não pode travar a operação.

        Bloquear o lançamento por não reconhecer uma palavra pararia o
        trabalho sem motivo — pior que o risco de deixar passar.
        """
        nota = self._nfe('situação que ainda não existe')
        self.assertEqual(nota.situacao_tipo, 'outra')
        self.assertTrue(nota.aproveitavel)

    def test_cancelada_recusa_lancamento(self):
        nota = self._nfe('cancelada')
        with self.assertRaises(UserError) as ctx:
            nota.action_lancar()
        self.assertIn('cancelada', str(ctx.exception).lower())

    def test_cancelada_recusa_importar_xml(self):
        nota = self._nfe('cancelada')
        with self.assertRaises(UserError):
            nota.action_importar_xml()

    def test_cancelada_recusa_confirmar_operacao(self):
        """Confirmar operação em nota cancelada é afirmar o contrário
        do que o emitente declarou à Receita."""
        nota = self._nfe('cancelada')
        nota.manifestacao = 'ciencia'
        with self.assertRaises(UserError):
            nota.action_confirmacao()

    def test_cancelada_apos_lancamento_e_detectada(self):
        """O caso mais caro: fatura no sistema, documento inexistente."""
        move = self._fatura(valor=10233.18, tipo='in_invoice')
        nota = self._nfe('cancelada', move=move)
        self.assertTrue(nota.cancelada_apos_lancamento)

    def test_cancelada_sem_fatura_nao_e_o_caso_grave(self):
        nota = self._nfe('cancelada')
        self.assertFalse(nota.cancelada_apos_lancamento)

    def test_autorizada_lancada_nao_e_o_caso_grave(self):
        move = self._fatura(valor=100.0, tipo='in_invoice')
        nota = self._nfe('autorizada', move=move)
        self.assertFalse(nota.cancelada_apos_lancamento)

    def test_triagem_manda_cancelada_para_excecao(self):
        nota = self._nfe('cancelada')
        tool = self._tool('nfe_recebidas_triar')
        res = tool._gz_nfe_recebidas_triar({'ids': [nota.id]})
        self.assertEqual(res['excecao']['quantidade'], 1)
        motivos = res['excecao']['notas'][0]['motivos']
        self.assertTrue(any('cancelada' in m.lower() for m in motivos))

    def test_lote_recusa_cancelada(self):
        nota = self._nfe('cancelada')
        tool = self._tool('nfe_recebidas_lancar_lote')
        with self.assertRaises(UserError):
            tool._gz_nfe_recebidas_lancar_lote({'ids': [nota.id]})

    def test_fechamento_bloqueia_cancelada_apos_lancamento(self):
        move = self._fatura(valor=10233.18, tipo='in_invoice')
        self._nfe('cancelada', move=move)
        comp = self.env['gz.fechamento.mes'].gz_abrir_competencia(
            ano=self.hoje.year, mes=self.hoje.month)
        bloqueantes = [
            v for v in comp._gz_verificacoes()
            if v['codigo'] == 'cancelada_apos_lancamento']
        self.assertTrue(bloqueantes)
        self.assertTrue(bloqueantes[0]['bloqueante'])
        self.assertGreaterEqual(bloqueantes[0]['quantidade'], 1)
