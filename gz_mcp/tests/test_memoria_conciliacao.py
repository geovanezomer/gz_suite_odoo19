# -*- coding: utf-8 -*-
"""Testes da memória de conciliação.

A parte mais delicada é a **assinatura**: ela decide o que é o mesmo
padrão e o que não é. Errar para o lado frouxo agrupa coisas diferentes e
o sistema passa a sugerir a conta errada com confiança; errar para o lado
rígido cria uma assinatura por ocorrência e a memória nunca casa — o que
equivale a não existir.

A primeira versão errava para o lado rígido: mantinha números curtos, e
``PIX JOAO 18/07`` virava ``PIX JOAO 18`` enquanto ``PIX JOAO 22/08``
virava ``PIX JOAO 22``. Os testes de data existem por causa disso.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
"""
from datetime import date

from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger
from odoo.tests import tagged
from ._ponte import pular_se_ponte


@tagged('post_install', '-at_install')
class TestMemoriaConciliacao(TransactionCase):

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
        cls.Memoria = cls.env['gz.conciliacao.memoria']

        cls.conta_tarifa = cls.env['account.account'].create({
            'name': 'Tarifas Bancárias Mem', 'code': 'TSTM499',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        cls.conta_energia = cls.env['account.account'].create({
            'name': 'Energia Elétrica Mem', 'code': 'TSTM431',
            'account_type': 'expense',
            'company_ids': [(6, 0, [cls.company.id])],
        })
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Mem'})
        cls.outro = cls.env['res.partner'].create({'name': 'Outro Mem'})

    # ── 1. Assinatura ─────────────────────────────────────────────────

    def test_assinatura_remove_numero_de_documento(self):
        a = self.Memoria._gz_assinatura('TARIFA PACOTE SERVICOS 4471829')
        b = self.Memoria._gz_assinatura('TARIFA PACOTE SERVICOS 9982211')
        self.assertEqual(a, b)
        self.assertEqual(a, 'TARIFA PACOTE SERVICOS')

    def test_assinatura_remove_data_em_barra(self):
        """O defeito que a primeira versão tinha."""
        a = self.Memoria._gz_assinatura('PIX RECEBIDO JOAO DA SILVA 18/07')
        b = self.Memoria._gz_assinatura('PIX RECEBIDO JOAO DA SILVA 22/08')
        self.assertEqual(a, b)

    def test_assinatura_remove_data_completa_com_hifen(self):
        a = self.Memoria._gz_assinatura('DEB AUTOM CELESC 15-08-2026')
        b = self.Memoria._gz_assinatura('DEB AUTOM CELESC 12-09-2026')
        self.assertEqual(a, b)
        self.assertEqual(a, 'DEB AUTOM CELESC')

    def test_assinatura_ignora_acento_e_caixa(self):
        a = self.Memoria._gz_assinatura('Débito automático CELESC')
        b = self.Memoria._gz_assinatura('DEBITO AUTOMATICO CELESC')
        self.assertEqual(a, b)

    def test_assinatura_distingue_padroes_diferentes(self):
        a = self.Memoria._gz_assinatura('TARIFA PACOTE SERVICOS')
        b = self.Memoria._gz_assinatura('DEB AUTOM ENERGIA CELESC')
        self.assertNotEqual(a, b)

    def test_assinatura_vazia_quando_nao_ha_texto_util(self):
        self.assertEqual(self.Memoria._gz_assinatura(''), '')
        self.assertEqual(self.Memoria._gz_assinatura('123456789'), '')
        self.assertEqual(self.Memoria._gz_assinatura(None), '')

    def test_assinatura_limita_o_tamanho(self):
        longa = 'PAGAMENTO REFERENTE A PRESTACAO DE SERVICOS TECNICOS ESPECIALIZADOS CONFORME CONTRATO'
        self.assertLessEqual(
            len(self.Memoria._gz_assinatura(longa).split()), 6)

    # ── 2. Registro ───────────────────────────────────────────────────

    def test_registrar_cria_com_uma_ocorrencia(self):
        m = self.Memoria.gz_registrar(
            'TARIFA PACOTE SERVICOS 111', self.conta_tarifa, valor=45.0)
        self.assertTrue(m)
        self.assertEqual(m.ocorrencias, 1)
        self.assertFalse(m.confiavel, 'Uma vez não vira regra.')

    def test_registrar_reforca_em_vez_de_duplicar(self):
        self.Memoria.gz_registrar(
            'TARIFA PACOTE SERVICOS 111', self.conta_tarifa, valor=45.0)
        m = self.Memoria.gz_registrar(
            'TARIFA PACOTE SERVICOS 222', self.conta_tarifa, valor=47.0)
        self.assertEqual(m.ocorrencias, 2)
        self.assertEqual(self.Memoria.search_count([
            ('assinatura', '=', 'TARIFA PACOTE SERVICOS'),
            ('company_id', '=', self.company.id),
        ]), 1)

    def test_valor_medio_acompanha_as_ocorrencias(self):
        self.Memoria.gz_registrar('TARIFA X 1', self.conta_tarifa, valor=100.0)
        m = self.Memoria.gz_registrar('TARIFA X 2', self.conta_tarifa,
                                      valor=200.0)
        self.assertAlmostEqual(m.valor_medio, 150.0, places=2)

    def test_confiavel_apos_o_minimo(self):
        for i in range(3):
            m = self.Memoria.gz_registrar(
                'DEB AUTOM CELESC %d' % i, self.conta_energia, valor=300.0)
        self.assertEqual(m.ocorrencias, 3)
        self.assertTrue(m.confiavel)

    def test_parceiro_inconsistente_e_descartado(self):
        """Padrão que aparece com parceiros diferentes é despesa, não cliente.

        Sugerir o parceiro errado é pior que não sugerir nenhum.
        """
        self.Memoria.gz_registrar('PIX RECEBIDO 1', self.conta_tarifa,
                                  partner=self.cliente, valor=100.0)
        m = self.Memoria.gz_registrar('PIX RECEBIDO 2', self.conta_tarifa,
                                      partner=self.outro, valor=100.0)
        self.assertFalse(m.partner_id)

    def test_parceiro_consistente_e_mantido(self):
        self.Memoria.gz_registrar('MENSALIDADE CLIENTE 1', self.conta_tarifa,
                                  partner=self.cliente, valor=100.0)
        m = self.Memoria.gz_registrar('MENSALIDADE CLIENTE 2',
                                      self.conta_tarifa,
                                      partner=self.cliente, valor=100.0)
        self.assertEqual(m.partner_id, self.cliente)

    def test_registrar_sem_texto_util_nao_cria_nada(self):
        m = self.Memoria.gz_registrar('123456', self.conta_tarifa, valor=10.0)
        self.assertFalse(m)

    def test_registrar_sem_conta_nao_cria_nada(self):
        m = self.Memoria.gz_registrar(
            'TARIFA QUALQUER', self.env['account.account'], valor=10.0)
        self.assertFalse(m)

    # ── 3. Consulta ───────────────────────────────────────────────────

    def test_consulta_ignora_memoria_imatura(self):
        """Abaixo do mínimo, existe mas não é sugerida.

        A primeira vez pode ter sido erro do operador, e um erro repetido
        uma vez só não se distingue de acerto.
        """
        self.Memoria.gz_registrar('TARIFA NOVA 1', self.conta_tarifa,
                                  valor=10.0)
        self.assertFalse(self.Memoria.gz_consultar('TARIFA NOVA 2'))

    def test_consulta_encontra_memoria_confiavel(self):
        for i in range(3):
            self.Memoria.gz_registrar('DEB AUTOM CELESC %d' % i,
                                      self.conta_energia, valor=300.0)
        m = self.Memoria.gz_consultar('DEB AUTOM CELESC 15/09/2026')
        self.assertTrue(m)
        self.assertEqual(m.account_id, self.conta_energia)

    def test_memoria_desativada_nao_e_consultada(self):
        for i in range(3):
            m = self.Memoria.gz_registrar('TARIFA DESATIVAR %d' % i,
                                          self.conta_tarifa, valor=10.0)
        m.ativo = False
        self.assertFalse(self.Memoria.gz_consultar('TARIFA DESATIVAR 99'))

    def test_memoria_e_por_empresa(self):
        outra = self.env['res.company'].create({'name': 'Empresa Mem 2'})
        for i in range(3):
            self.Memoria.gz_registrar('TARIFA EMPRESA UM %d' % i,
                                      self.conta_tarifa, valor=10.0)
        self.assertTrue(self.Memoria.gz_consultar('TARIFA EMPRESA UM 9'))
        self.assertFalse(
            self.Memoria.gz_consultar('TARIFA EMPRESA UM 9', company=outra))

    # ── 4. Ferramenta MCP ─────────────────────────────────────────────

    def test_ferramenta_consulta_devolve_padroes(self):
        pular_se_ponte(self)
        for i in range(3):
            self.Memoria.gz_registrar('TARIFA FERRAMENTA %d' % i,
                                      self.conta_tarifa, valor=10.0)
        tool = self.env['ai.tool'].search(
            [('name', '=', 'conciliacao_memoria')], limit=1)
        self.assertTrue(tool, 'Ferramenta não registrada.')
        res = tool._gz_conciliacao_memoria({})
        self.assertTrue(res['sucesso'])
        self.assertGreaterEqual(res['total'], 1)

    def test_ferramenta_filtra_por_descricao(self):
        pular_se_ponte(self)
        for i in range(3):
            self.Memoria.gz_registrar('TARIFA FILTRO %d' % i,
                                      self.conta_tarifa, valor=10.0)
        for i in range(3):
            self.Memoria.gz_registrar('DEB CELESC FILTRO %d' % i,
                                      self.conta_energia, valor=10.0)
        tool = self.env['ai.tool'].search(
            [('name', '=', 'conciliacao_memoria')], limit=1)
        res = tool._gz_conciliacao_memoria({'descricao': 'TARIFA FILTRO 999'})
        self.assertEqual(res['total'], 1)
        self.assertEqual(res['padroes'][0]['conta_id'], self.conta_tarifa.id)

    def test_aprender_do_historico_nao_altera_contabilidade(self):
        """Escreve só na memória — nenhuma conciliação é criada ou desfeita."""
        movimentos_antes = self.env['account.move'].search_count([])
        conciliacoes_antes = self.env['account.partial.reconcile'].search_count([])

        self.Memoria.gz_aprender_do_historico(meses=12)

        self.assertEqual(
            self.env['account.move'].search_count([]), movimentos_antes)
        self.assertEqual(
            self.env['account.partial.reconcile'].search_count([]),
            conciliacoes_antes)

    def test_regra_multiempresa_existe(self):
        """Correção S1 da auditoria: o campo existia, o isolamento não.

        O código já filtrava por empresa em gz_consultar. O que faltava
        era a camada que a TELA atravessa — ir.rule —, e correção no lugar
        certo esconde a ausência no outro.
        """
        regra = self.env.ref(
            'gz_mcp.rule_gz_conciliacao_memoria_company',
            raise_if_not_found=False)
        self.assertTrue(regra, 'Sem ir.rule, a memória vaza entre empresas.')
        # 'global' é palavra reservada em Python: o campo se lê
        # por getattr, não por atributo direto.
        self.assertTrue(getattr(regra, 'global'))


@tagged('post_install', '-at_install')
class TestTrilhaDecisoes(TransactionCase):
    """Trilha de decisões e pontuação normalizada.

    A trilha fecha a lacuna que o portfólio carregava: três memórias que
    aprendem e nenhuma sabia se acertava. Uma memória que aprendeu errado
    se reforça sozinha, e não havia número para provar que o sistema
    ajuda.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Decisao = cls.env['gz.conciliacao.decisao']
        cls.company = cls.env.company
        cls.parceiro = cls.env['res.partner'].create({'name': 'Cliente Trilha'})

    # ── Pontuação normalizada ─────────────────────────────────────────

    def test_pesos_somam_um(self):
        """Senão a confiança máxima não seria 100%."""
        Tool = self.env['ai.tool']
        self.assertAlmostEqual(sum(Tool._GZ_PESOS.values()), 1.0, places=4)

    def test_todo_sinal_tem_rotulo(self):
        Tool = self.env['ai.tool']
        self.assertFalse(
            set(Tool._GZ_PESOS) - set(Tool._GZ_ROTULO_SINAL))

    def test_valor_exato_vale_quarenta_por_cento(self):
        """O sinal de maior peso: mesmo centavo raramente é coincidência."""
        Tool = self.env['ai.tool']
        self.assertEqual(Tool._gz_sinal_valor(100.0, 100.0, 0.0, 0.02), 1.0)
        # Recalibrado para 0,35 (os seis pesos somam 1). O que não pode
        # mudar: o valor continua o sinal de MAIOR peso, e a soma é 1.
        pesos = Tool._GZ_PESOS
        self.assertEqual(max(pesos, key=pesos.get), 'valor')
        self.assertAlmostEqual(sum(pesos.values()), 1.0, places=6)

    def test_valor_proximo_pontua_menos(self):
        Tool = self.env['ai.tool']
        nota = Tool._gz_sinal_valor(100.0, 101.0, 1.0, 0.02)
        self.assertGreater(nota, 0)
        self.assertLess(nota, 1.0)

    def test_valor_incompativel_zera(self):
        """Sem semelhança de valor não há conciliação plausível."""
        Tool = self.env['ai.tool']
        self.assertEqual(Tool._gz_sinal_valor(100.0, 50.0, -50.0, 0.02), 0.0)

    def test_pagamento_parcial_pontua_pouco(self):
        Tool = self.env['ai.tool']
        nota = Tool._gz_sinal_valor(100.0, 500.0, 400.0, 0.02)
        self.assertGreater(nota, 0)
        self.assertLessEqual(nota, 0.3)

    # ── Trilha ────────────────────────────────────────────────────────

    def test_taxa_sem_decisoes_explica(self):
        """Zero por cento e "ainda não há dados" são coisas diferentes."""
        # A cópia da produção traz as decisões do dia (01/10/2026: 6): o
        # "nenhum dado" é garantido aqui, e a transação é desfeita no fim.
        self.Decisao.sudo().search([]).unlink()
        resultado = self.Decisao.gz_taxa_de_acerto(dias=1)
        self.assertIn('observacao', resultado)
        self.assertEqual(resultado['com_sugestao'], 0)

    def test_taxa_devolve_estrutura_completa(self):
        r = self.Decisao.gz_taxa_de_acerto(dias=90)
        for chave in ('total', 'com_sugestao', 'aceitas', 'corrigidas',
                      'taxa', 'observacao'):
            self.assertIn(chave, r)

    def test_onde_erra_devolve_padroes(self):
        r = self.Decisao.gz_onde_erra(dias=90)
        self.assertIn('padroes', r)
        self.assertIsInstance(r['padroes'], list)
        self.assertIn('orientacao', r)

    def test_corrigida_e_computada_da_divergencia(self):
        """O sinal mais valioso da trilha: mostra ONDE o sistema erra."""
        decisao = self.Decisao.create({
            'origem': 'pontuacao',
            'company_id': self.company.id,
            'descricao': 'TESTE CORRIGIDA',
        })
        self.assertFalse(decisao.corrigida)

    def test_registro_falho_nao_derruba_a_conciliacao(self):
        """A trilha é observação — não pode desfazer o que já foi feito.

        `mute_logger`: o registro FALHA de propósito aqui, e o
        PostgreSQL grava a violação como ERROR no log. É o
        comportamento correto sendo exercitado — mas aparece no total
        de "N error(s)" da suíte como se fosse defeito.

        Ruído assim faz alguém parar de olhar o número, que é
        exatamente quando o erro de verdade passa despercebido.
        """
        with mute_logger("odoo.sql_db",
                         "odoo.addons.gz_mcp.models.gz_conciliacao_decisao"):
            resultado = self.Decisao.gz_registrar(
                self.env['account.bank.statement.line'], origem='manual')
        self.assertFalse(resultado)
