# -*- coding: utf-8 -*-
"""Testes do painel financeiro.

O foco é a estrutura do retorno e as bordas: base vazia, divisão por
zero, mês sem movimento. Um painel que quebra ao abrir é pior que um
painel feio — e a base de vocês foi limpa recentemente, então "vazio" é
o estado real, não hipótese.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_financeiro_br --stop-after-init
"""
from datetime import date

from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestPainelFinanceiro(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Painel = cls.env['gz.painel.financeiro']

    # ── Estrutura ─────────────────────────────────────────────────────

    def test_retorna_todos_os_blocos(self):
        dados = self.Painel.get_painel_data()
        for chave in ('indicadores', 'serie', 'aging', 'despesas',
                      'vencendo', 'ultimos', 'pendencias', 'moeda'):
            self.assertIn(chave, dados)

    def test_base_vazia_nao_quebra(self):
        """O estado real depois da limpeza da base."""
        dados = self.Painel.get_painel_data()
        self.assertIsInstance(dados['serie'], list)
        self.assertIsInstance(dados['ultimos'], list)
        self.assertIsInstance(dados['despesas']['itens'], list)

    def test_periodo_invalido_cai_no_padrao(self):
        """Parâmetro vindo da tela não é confiável."""
        self.assertEqual(self.Painel.get_painel_data(meses=999)['meses'], 12)
        self.assertEqual(self.Painel.get_painel_data(meses=0)['meses'], 12)

    def test_periodos_aceitos(self):
        for meses in (6, 12, 24):
            self.assertEqual(
                self.Painel.get_painel_data(meses=meses)['meses'], meses)

    def test_serie_tem_o_tamanho_do_periodo(self):
        dados = self.Painel.get_painel_data(meses=6)
        self.assertLessEqual(len(dados['serie']), 6)

    def test_serie_traz_rotulo_em_portugues(self):
        dados = self.Painel.get_painel_data(meses=6)
        if dados['serie']:
            rotulo = dados['serie'][-1]['rotulo']
            self.assertRegex(rotulo, r'^[a-z]{3}/\d{2}$')

    # ── Indicadores ───────────────────────────────────────────────────

    def test_quatro_indicadores_presentes(self):
        ind = self.Painel.get_painel_data()['indicadores']
        for chave in ('receita', 'despesa', 'saldo', 'resultado'):
            self.assertIn(chave, ind)
            self.assertIn('valor', ind[chave])
            self.assertIn('rotulo', ind[chave])

    def test_despesa_inverte_a_cor_da_variacao(self):
        """Despesa subindo é ruim — o mesmo +8% da receita é vermelho."""
        ind = self.Painel.get_painel_data()['indicadores']
        self.assertTrue(ind['despesa'].get('inverter_cor'))
        self.assertFalse(ind['receita'].get('inverter_cor'))

    def test_resultado_e_receita_menos_despesa(self):
        dados = self.Painel.get_painel_data()
        if dados['serie']:
            mes = dados['serie'][-1]
            self.assertAlmostEqual(
                mes['resultado'], mes['receita'] - mes['despesa'], places=2)

    def test_a_receber_e_a_pagar_sao_numeros(self):
        ind = self.Painel.get_painel_data()['indicadores']
        self.assertIsInstance(ind['a_receber'], float)
        self.assertIsInstance(ind['a_pagar'], float)

    # ── Aging ─────────────────────────────────────────────────────────

    def test_aging_tem_as_cinco_faixas_nos_dois_lados(self):
        aging = self.Painel.get_painel_data()['aging']
        self.assertEqual(len(aging['receber']), 5)
        self.assertEqual(len(aging['pagar']), 5)

    # Estes três testes descreviam o desenho ANTIGO das barras, que
    # misturava "a vencer" com faixas de atraso (a_vencer, d0_30,
    # d90_mais). O painel foi refatorado: as barras respondem só ao
    # vencimento futuro, e o vencido virou lista com nome e dias de
    # atraso — porque cobrança se faz por nome, não por faixa (ver o
    # comentário de FAIXAS no modelo).
    #
    # A suíte acusou 'd8_14' != 'a_vencer'. O código estava certo; os
    # testes é que sobreviveram à refatoração descrevendo um conceito
    # que não existe mais. Reescritos para o desenho atual.

    def test_nada_no_aging_esta_vencido(self):
        """A consulta filtra vencimento >= hoje: por construção, nenhuma
        barra representa atraso."""
        aging = self.Painel.get_painel_data()['aging']
        for lado in ('receber', 'pagar'):
            for faixa in aging[lado]:
                self.assertFalse(faixa['vencido'], f"{lado}/{faixa['codigo']}")

    def test_faixas_estao_em_ordem_crescente_de_prazo(self):
        aging = self.Painel.get_painel_data()['aging']
        codigos = [f['codigo'] for f in aging['receber']]
        self.assertEqual(
            codigos, ['d1_7', 'd8_14', 'd15_30', 'd31_60', 'd60_mais'])

    def test_classificacao_de_faixa(self):
        """_gz_faixa recebe (hoje - vencimento), então futuro é negativo:
        -10 significa "vence em 10 dias" → faixa de 8 a 14."""
        casos = [(0, 'd1_7'), (-7, 'd1_7'), (-8, 'd8_14'), (-10, 'd8_14'),
                 (-14, 'd8_14'), (-15, 'd15_30'), (-30, 'd15_30'),
                 (-31, 'd31_60'), (-60, 'd31_60'), (-61, 'd60_mais'),
                 (-400, 'd60_mais')]
        for dias, esperado in casos:
            self.assertEqual(
                self.Painel._gz_faixa(dias), esperado, '%s dias' % dias)

    # ── Despesas ──────────────────────────────────────────────────────

    def test_despesas_somam_cem_por_cento(self):
        despesas = self.Painel.get_painel_data()['despesas']
        if despesas['itens']:
            soma = sum(i['percentual'] for i in despesas['itens'])
            self.assertAlmostEqual(soma, 100.0, delta=0.5)

    def test_despesas_sem_movimento_devolve_vazio(self):
        despesas = self.Painel._gz_despesas_por_conta(
            [self.env.company.id], date(2001, 1, 15))
        self.assertEqual(despesas['total'], 0.0)
        self.assertEqual(despesas['itens'], [])

    def test_despesas_agrupa_o_excedente(self):
        """Sete contas ou mais viram seis fatias mais "demais contas"."""
        despesas = self.Painel.get_painel_data()['despesas']
        self.assertLessEqual(len(despesas['itens']), 7)

    # ── Pendências ────────────────────────────────────────────────────

    def test_pendencias_traz_contadores(self):
        pend = self.Painel.get_painel_data()['pendencias']
        self.assertIn('extrato', pend)
        self.assertIn('rascunhos', pend)
        for valor in pend.values():
            self.assertIsInstance(valor, int)

    def test_vencendo_tem_estrutura_util(self):
        venc = self.Painel.get_painel_data()['vencendo']
        self.assertIn('itens', venc)
        self.assertIn('valor_semana', venc)
        for item in venc['itens']:
            self.assertIn('move_id', item)
            self.assertIn('vencimento', item)
            self.assertIn('entrada', item)

    # ── A vencer vs. vencido ──────────────────────────────────────────

    def test_aging_traz_so_o_futuro(self):
        """As barras respondem "quanto entra"; o vencido tem card próprio.

        Antes as duas coisas dividiam a mesma barra — e são perguntas
        diferentes: planejamento de caixa versus cobrança.
        """
        aging = self.Painel.get_painel_data()['aging']
        for faixa in aging['receber'] + aging['pagar']:
            self.assertFalse(faixa['vencido'], faixa['codigo'])

    def test_faixas_sao_de_prazo_futuro(self):
        aging = self.Painel.get_painel_data()['aging']
        codigos = [f['codigo'] for f in aging['receber']]
        self.assertEqual(
            codigos, ['d1_7', 'd8_14', 'd15_30', 'd31_60', 'd60_mais'])

    def test_classificacao_por_dias_ate_vencer(self):
        """A consulta devolve (hoje - vencimento): futuro vem negativo."""
        casos = [(0, 'd1_7'), (-3, 'd1_7'), (-7, 'd1_7'), (-8, 'd8_14'),
                 (-14, 'd8_14'), (-15, 'd15_30'), (-30, 'd15_30'),
                 (-31, 'd31_60'), (-60, 'd31_60'), (-90, 'd60_mais')]
        for dias, esperado in casos:
            self.assertEqual(
                self.Painel._gz_faixa(dias), esperado,
                'dias=%s' % dias)

    def test_vencidos_tem_os_dois_lados(self):
        vencidos = self.Painel.get_painel_data()['vencidos']
        self.assertIn('receber', vencidos)
        self.assertIn('pagar', vencidos)
        for lado in ('receber', 'pagar'):
            self.assertIn('itens', vencidos[lado])
            self.assertIn('total', vencidos[lado])
            self.assertIn('quantidade', vencidos[lado])

    def test_vencido_traz_nome_e_dias(self):
        """Cobrança se faz por nome, não por faixa."""
        vencidos = self.Painel.get_painel_data()['vencidos']
        for lado in ('receber', 'pagar'):
            for item in vencidos[lado]['itens']:
                self.assertIn('parceiro', item)
                self.assertIn('dias', item)
                self.assertIn('gravidade', item)
                self.assertGreater(item['dias'], 0)

    def test_gravidade_acompanha_o_atraso(self):
        """Acima de 90 dias a chance de receber cai muito."""
        vencidos = self.Painel.get_painel_data()['vencidos']
        for lado in ('receber', 'pagar'):
            for item in vencidos[lado]['itens']:
                esperado = ('critico' if item['dias'] > 90
                            else 'alto' if item['dias'] > 30
                            else 'medio')
                self.assertEqual(item['gravidade'], esperado)

    def test_quantidade_pode_passar_dos_itens_listados(self):
        """O card mostra 8; o "ver todos" existe por causa do resto."""
        vencidos = self.Painel.get_painel_data()['vencidos']
        for lado in ('receber', 'pagar'):
            self.assertGreaterEqual(
                vencidos[lado]['quantidade'], len(vencidos[lado]['itens']))
