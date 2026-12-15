# -*- coding: utf-8 -*-
"""Núcleo ORM do MCP: projeção, paginação, modo estrito e introspecção.

Estas ferramentas não entregam funcionalidade de negócio — elas são o que
torna tudo o mais possível. Por isso a suíte é mais dura aqui do que numa
ferramenta de domínio: um defeito em ``search_records`` não aparece como
erro, aparece como *número errado* numa conversa.

O que cada bloco protege:

* **Modo estrito** — a regressão que ele impede é a pior de todas: domínio
  com nome de campo trocado devolvia a tabela inteira em vez de recusar.
  Sem erro, sem log lido por ninguém, e o resultado virando frase.
* **Envelope** — truncagem silenciosa. Uma lista de 200 registros não
  consegue dizer que existem 1.093.
* **model_schema** — os valores de ``selection`` precisam vir resolvidos.
  Ler o atributo cru devolve o nome do método quando a selection é
  dinâmica, que é justamente o caso de ``account_type``.

Rodar com:
    odoo -d gzteste2 --test-enable -u gz_mcp --stop-after-init
"""
from odoo.tests.common import TransactionCase
from odoo.tests import tagged
from odoo.exceptions import UserError


@tagged('post_install', '-at_install')
class TestNucleoOrm(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env['ai.tool']
        cls.busca = cls._ferramenta('search_records')
        cls.schema = cls._ferramenta('model_schema')
        cls._liberar('res.groups')
        cls._liberar('res.currency')

    @classmethod
    def _ferramenta(cls, nome):
        """Ferramenta pelo nome, criada se o seed de dados não a trouxe.

        Não depende do XML de dados ter rodado: a suíte precisa passar
        tanto em ``-i`` quanto em ``-u``, e num banco onde alguém
        desativou a ferramenta pela interface.
        """
        tool = cls.env['ai.tool'].with_context(active_test=False).search(
            [('name', '=', nome)], limit=1)
        if tool:
            tool.active = True
            return tool
        return cls.env['ai.tool'].create({
            'name': nome,
            'description': nome,
            'implementation': 'builtin',
        })

    @classmethod
    def _liberar(cls, model_name, **extras):
        """Regra de allow-list para o modelo, sem depender do seed."""
        model_id = cls.env['ir.model']._get_id(model_name)
        vals = dict({'allow_read': True}, **extras)
        rule = cls.env['ai.tool.access'].with_context(
            active_test=False).search([('model_id', '=', model_id)], limit=1)
        if rule:
            rule.write(dict(vals, active=True))
        else:
            cls.env['ai.tool.access'].create(dict(vals, model_id=model_id))

    # ── Modo estrito ──────────────────────────────────────────────────

    def test_dominio_com_campo_inexistente_levanta(self):
        """Era o defeito mais perigoso: recusar em silêncio e responder.

        A folha inválida era descartada e a busca rodava sem ela — pedir
        "títulos do fornecedor X" com o campo trocado devolvia a carteira
        inteira, com cara de resposta certa.
        """
        with self.assertRaises(UserError) as ctx:
            self.busca.execute({
                'model': 'res.groups',
                'domain': [['campo_que_nao_existe', '=', 1]],
            })
        self.assertIn('campo_que_nao_existe', str(ctx.exception))
        self.assertIn('model_schema', str(ctx.exception),
                      'A mensagem precisa dizer como descobrir o nome certo.')

    def test_campo_inexistente_em_fields_levanta(self):
        with self.assertRaises(UserError) as ctx:
            self.busca.execute({
                'model': 'res.groups',
                'fields': ['name', 'nao_existe_mesmo'],
            })
        self.assertIn('nao_existe_mesmo', str(ctx.exception))

    def test_estrito_desligado_por_chamada_volta_a_ignorar(self):
        """A exploração ainda é possível — mas exige pedir.

        Com a folha descartada, a busca equivale a domínio vazio: o teste
        compara com a contagem total para provar que o filtro sumiu, em vez
        de só conferir que a chamada não estourou.
        """
        total = self.env['res.groups'].search_count([])
        resultado = self.busca.execute({
            'model': 'res.groups',
            'domain': [['campo_que_nao_existe', '=', 1]],
            'estrito': False,
            'count_only': True,
        })
        self.assertEqual(resultado['total'], total,
                         'A folha inválida deveria ter sido descartada.')

    def test_travessia_valida_e_aceita(self):
        """``partner_id.name`` é domínio legítimo; o ORM resolve."""
        resultado = self.busca.execute({
            'model': 'res.currency',
            'domain': [['currency_unit_label', '!=', False]],
            'fields': ['name'],
            'limit': 1,
        })
        self.assertIn('registros', resultado)

    def test_travessia_com_campo_final_invalido_e_recusada(self):
        """Regressão: só o primeiro segmento era validado.

        ``partner_id.nao_existe`` passava reto e estourava depois dentro do
        ORM, com uma mensagem sobre outra coisa.
        """
        with self.assertRaises(UserError) as ctx:
            self.busca.execute({
                'model': 'res.users',
                'domain': [['partner_id.nao_existe_mesmo', '=', 1]],
            })
        self.assertIn('partner_id.nao_existe_mesmo', str(ctx.exception))

    def test_travessia_sobre_campo_nao_relacional_e_recusada(self):
        with self.assertRaises(UserError):
            self.busca.execute({
                'model': 'res.users',
                'domain': [['login.qualquer_coisa', '=', 1]],
            })

    def test_like_com_curinga_gera_aviso(self):
        """A armadilha que separou 19 registros de 612.

        Não bloqueamos — o operador é legítimo —, mas quem chamou precisa
        saber que 'not like' testa 'contém', não 'começa com'.
        """
        resultado = self.busca.execute({
            'model': 'res.groups',
            'domain': [['name', 'not like', 'Test%']],
            'fields': ['name'],
            'limit': 1,
        })
        self.assertTrue(
            any('=like' in aviso for aviso in resultado.get('avisos', [])),
            'Faltou o aviso sobre o curinga implícito.')

    def test_limite_invalido_produz_erro_legivel(self):
        """Erro tem que ensinar o próximo passo, inclusive na porta de entrada."""
        with self.assertRaises(UserError) as ctx:
            self.busca.execute({'model': 'res.groups', 'limit': 'todos'})
        self.assertIn('limit', str(ctx.exception))
        self.assertNotIn('invalid literal', str(ctx.exception))

    def test_incluir_arquivados_enxerga_inativos(self):
        """Sem isto, arquivar e depois conferir o que foi arquivado é impossível.

        É o fecho do ciclo do caso de uso principal: analisar o plano de
        contas, arquivar o que não serve, conferir o que foi arquivado.

        Usa `res.partner` e não `res.currency`: a moeda em uso por uma
        empresa tem `_check_company_currency_stays_active` e recusa o
        arquivamento — a primeira versão deste teste caiu por isso.
        """
        self._liberar('res.partner')
        parceiro = self.env['res.partner'].create(
            {'name': 'GZ Arquivar Teste'})
        parceiro.active = False
        pedido = {
            'model': 'res.partner',
            'domain': [['id', '=', parceiro.id]],
            'count_only': True,
        }
        self.assertEqual(self.busca.execute(dict(pedido))['total'], 0)
        self.assertEqual(
            self.busca.execute(dict(pedido, incluir_arquivados=True))['total'],
            1)

    def test_paginacao_acrescenta_desempate_por_id(self):
        """``offset`` sobre ordenação não-única pode pular registro."""
        moedas = self.env['res.currency']
        self.assertEqual(self.Tool._gz_order_estavel('code asc', moedas),
                         'code asc, id asc')
        self.assertEqual(self.Tool._gz_order_estavel('id desc', moedas),
                         'id desc')
        self.assertEqual(self.Tool._gz_order_estavel('name, id asc', moedas),
                         'name, id asc')

    # ── Escopo de empresa ─────────────────────────────────────────────
    #
    # Ler de todas as empresas é intencional — o administrador analisa uma
    # ou outra conforme a pergunta. O que estes testes protegem é a
    # *declaração*: o número tem que sair dizendo de onde veio.

    def test_busca_declara_as_empresas_do_escopo(self):
        if 'account.move' not in self.env:
            self.skipTest('Módulo account não instalado.')
        self._liberar('account.move')
        resultado = self.busca.execute({
            'model': 'account.move', 'fields': ['name'], 'limit': 1,
        })
        for chave in ('empresa_ids', 'empresas', 'consolidado'):
            self.assertIn(chave, resultado)

    def test_modelo_sem_empresa_nao_ganha_bloco_de_escopo(self):
        """``res.currency`` é compartilhada — declarar empresa ali é ruído."""
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'], 'limit': 1,
        })
        self.assertNotIn('empresa_ids', resultado)

    def test_company_id_de_empresa_sem_acesso_e_recusado(self):
        """Aceitar id arbitrário driblaria as ir.rule por parâmetro."""
        if 'account.move' not in self.env:
            self.skipTest('Módulo account não instalado.')
        self._liberar('account.move')
        outra = self.env['res.company'].create({'name': 'Empresa Fora do MCP'})
        self.env.user.company_ids = [(3, outra.id, 0)]
        with self.assertRaises(UserError) as ctx:
            self.busca.execute({
                'model': 'account.move', 'company_id': outra.id,
            })
        self.assertIn('Empresa Fora do MCP', str(ctx.exception))

    # ── Envelope e paginação ──────────────────────────────────────────

    def test_envelope_traz_metadados(self):
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'], 'limit': 2,
        })
        for chave in ('modelo', 'total', 'retornados', 'offset', 'truncado',
                      'registros'):
            self.assertIn(chave, resultado)
        self.assertEqual(resultado['modelo'], 'res.currency')

    def test_truncagem_e_declarada_e_indica_o_proximo_offset(self):
        # Sem active_test=False: a busca padrão não enxerga arquivados, e
        # comparar contagens de escopos diferentes daria falso negativo.
        total = self.env['res.currency'].search_count([])
        if total < 3:
            self.skipTest('Base sem moedas suficientes para paginar.')
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'],
            'limit': 1, 'order': 'id asc',
        })
        self.assertTrue(resultado['truncado'])
        self.assertEqual(resultado['proximo_offset'], 1)
        self.assertIn('aviso', resultado)

    def test_offset_avanca_o_conjunto(self):
        primeira = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'],
            'limit': 1, 'offset': 0, 'order': 'id asc',
        })
        segunda = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'],
            'limit': 1, 'offset': 1, 'order': 'id asc',
        })
        if not primeira['registros'] or not segunda['registros']:
            self.skipTest('Base sem moedas suficientes para paginar.')
        self.assertNotEqual(primeira['registros'][0]['id'],
                            segunda['registros'][0]['id'])
        self.assertEqual(segunda['offset'], 1)

    def test_offset_alem_do_fim_nao_inventa_o_total(self):
        """Regressão: o total era derivado do offset, não medido.

        Com lote vazio, ``offset + lidos`` dizia que o conjunto tinha o
        tamanho do offset — pedir offset=5000 numa base de 40 registros
        reportava 5.000. Número que ninguém contou, com cara de contagem.
        """
        total_real = self.env['res.currency'].search_count([])
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'],
            'limit': 10, 'offset': total_real + 5000,
        })
        self.assertEqual(resultado['registros'], [])
        self.assertEqual(resultado['total'], total_real)
        self.assertFalse(resultado['truncado'])

    def test_count_only_nao_trafega_registros(self):
        resultado = self.busca.execute({
            'model': 'res.currency', 'count_only': True,
        })
        self.assertTrue(resultado['contagem'])
        self.assertEqual(resultado['registros'], [])
        self.assertIsInstance(resultado['total'], int)

    def test_limite_acima_do_teto_e_reduzido_com_aviso(self):
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'],
            'limit': self.Tool._GZ_LIMITE_MAXIMO + 500,
        })
        # Os avisos foram unificados numa lista quando o envelope ganhou
        # o bloco de empresa — não há mais chave `aviso_limite` solta.
        self.assertTrue(
            any('teto por chamada' in aviso
                for aviso in resultado.get('avisos', [])),
            'Faltou declarar que o limite pedido foi reduzido.')

    def test_projecao_devolve_apenas_os_campos_pedidos(self):
        resultado = self.busca.execute({
            'model': 'res.currency', 'fields': ['name'], 'limit': 1,
        })
        if not resultado['registros']:
            self.skipTest('Base sem moedas.')
        # 'id' vem sempre do .read(); o resto tem que ser só o pedido.
        self.assertEqual(set(resultado['registros'][0]) - {'id'}, {'name'})

    # ── model_schema ──────────────────────────────────────────────────

    def test_schema_descreve_campos_e_tipos(self):
        resultado = self.schema.execute({'model': 'res.currency'})
        self.assertEqual(resultado['modelo'], 'res.currency')
        self.assertIn('name', resultado['campos'])
        self.assertEqual(resultado['campos']['name']['type'], 'char')

    def test_schema_resolve_valores_de_selection(self):
        """O ponto inteiro da ferramenta.

        Sem isto, descobrir que ``account_type`` aceita ``asset_receivable``
        e não ``receivable`` custa uma gravação recusada por tentativa.
        """
        if 'account.account' not in self.env:
            self.skipTest('Módulo account não instalado.')
        self._liberar('account.account')
        resultado = self.schema.execute({
            'model': 'account.account', 'campos': ['account_type'],
        })
        opcoes = resultado['campos']['account_type']['selection']
        self.assertTrue(opcoes, 'A selection veio vazia.')
        valores = {o['valor'] for o in opcoes}
        self.assertIn('asset_receivable', valores)

    def test_schema_filtra_por_busca(self):
        resultado = self.schema.execute({
            'model': 'res.currency', 'busca': 'name',
        })
        self.assertTrue(all('name' in nome or 'name' in str(
            info.get('string', '')).lower()
            for nome, info in resultado['campos'].items()))

    def test_schema_recusa_campo_inexistente(self):
        with self.assertRaises(UserError):
            self.schema.execute({
                'model': 'res.currency', 'campos': ['nao_existe_mesmo'],
            })

    def test_schema_trunca_modelo_largo_preservando_o_relevante(self):
        """A ironia da primeira versão: a ferramenta que existe para evitar
        payload gigante devolvia um payload gigante.

        O corte é por relevância — obrigatórios e armazenados primeiro —,
        porque cortar em ordem alfabética descartaria ``account_type`` e
        manteria ``activity_state``.
        """
        if 'account.move' not in self.env:
            self.skipTest('Módulo account não instalado.')
        self._liberar('account.move')
        resultado = self.schema.execute({'model': 'account.move'})
        self.assertLessEqual(resultado['retornados'],
                             self.Tool._GZ_SCHEMA_MAX_CAMPOS)
        if resultado.get('truncado'):
            self.assertIn('aviso', resultado)
            self.assertGreater(resultado['total_campos'],
                               resultado['retornados'])

    def test_schema_com_campos_explicitos_nao_trunca(self):
        """Pediu por nome, recebe por nome — o teto é para o caso aberto."""
        resultado = self.schema.execute({
            'model': 'res.currency', 'campos': ['name', 'symbol'],
        })
        self.assertEqual(resultado['retornados'], 2)
        self.assertFalse(resultado.get('truncado'))

    def test_schema_traz_restricoes(self):
        resultado = self.schema.execute({'model': 'res.currency'})
        self.assertIn('restricoes', resultado)
        self.assertIsInstance(resultado['restricoes'], list)

    def test_schema_respeita_a_allow_list(self):
        """Introspecção é leitura — e passa pelo mesmo portão."""
        model_id = self.env['ir.model']._get_id('res.groups')
        rule = self.env['ai.tool.access'].with_context(
            active_test=False).search([('model_id', '=', model_id)], limit=1)
        rule.write({'allow_read': False})
        with self.assertRaises(UserError):
            self.schema.execute({'model': 'res.groups'})


@tagged('post_install', '-at_install')
class TestAllowListFinanceira(TransactionCase):
    """A área ``financeiro`` precisa cobrir o que o administrador vai pedir.

    Modelo fora de ``GZ_AREAS`` nunca ganha regra, por mais que se clique
    nos botões de liberação — foi assim que ``account.report`` e
    ``account.move.reversal`` apareceram como "bloqueados pelo gateway"
    numa sondagem, sem que ninguém tivesse decidido bloqueá-los.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.area = cls.env['ai.tool.access'].GZ_AREAS['financeiro']

    def test_wizards_nativos_estao_na_area(self):
        for modelo in ('account.payment.register', 'account.move.reversal'):
            self.assertIn(modelo, self.area)

    def test_relatorios_do_kit_estao_na_area(self):
        for modelo in ('account.balance.report', 'account.financial.report',
                       'account.report.general.ledger',
                       'account.aged.trial.balance', 'cash.flow.report'):
            self.assertIn(modelo, self.area)

    def test_ativo_imobilizado_usa_o_nome_do_kit(self):
        """``account.asset`` é Enterprise e não existe nesta base."""
        self.assertIn('account.asset.asset', self.area)
        self.assertNotIn('account.asset', self.area)

    def test_lock_date_e_o_caminho_do_fechamento(self):
        self.assertIn('account.lock.date', self.area)

    def test_res_company_continua_sem_escrita(self):
        """Não por falta de poder — por existir caminho melhor.

        As datas de bloqueio saem pelo ``account.lock.date``, que valida o
        grupo e escreve os quatro campos certos. Escrita genérica abriria
        ~200 campos para resolver 4.
        """
        self.assertIn('res.company',
                      self.env['ai.tool.access'].GZ_NEVER_WRITE)

    def test_conciliacao_continua_sem_escrita_direta(self):
        never = self.env['ai.tool.access'].GZ_NEVER_WRITE
        self.assertIn('account.full.reconcile', never)
        self.assertIn('account.partial.reconcile', never)

    def test_liberar_cria_regra_para_os_modelos_instalados(self):
        resumo = self.env['ai.tool.access'].gz_liberar(
            areas=['financeiro'], escrita=True)
        tocados = set(resumo['criados']) | set(resumo['atualizados'])
        for modelo in ('account.move', 'account.account'):
            self.assertIn(modelo, tocados)
        # Modelo inexistente é ignorado em silêncio: a liberação inteira não
        # pode cair porque `account.merge.wizard` não existe nesta versão.
        # A asserção anterior (`tocados & ignorados` vazio) era verdadeira
        # por construção e não provava nada.
        for modelo in tocados:
            self.assertTrue(
                self.env['ai.tool.access'].is_allowed(modelo, 'read'),
                'Modelo %s foi reportado como tocado mas não ficou legível.'
                % modelo)
