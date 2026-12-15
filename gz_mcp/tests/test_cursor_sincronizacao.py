# -*- coding: utf-8 -*-
"""Cursor de sincronização das notas recebidas da Focus.

**A regressão que esta suíte existe para impedir.**

``listar_nfes_recebidas`` devolve, além dos registros, dois cabeçalhos
HTTP: ``X-Total-Count`` e ``X-Max-Version``. Os dois descrevem a
*coleção* do CNPJ, não a página devolvida.

O laço de sincronização movia o cursor para o ``X-Max-Version`` logo
depois de gravar a primeira página. A volta seguinte pedia então
``versao=<topo da coleção>``, recebia lista vazia e encerrava. Resultado
observado em produção: 100 notas importadas — as mais recentes, porque a
listagem vem da mais nova para a mais antiga —, cursor gravado no topo, e
todo o histórico anterior inalcançável para sempre, já que dali em diante
toda sincronização pedia apenas o que fosse maior que o topo.

Sintoma para o operador: configurou a Focus para distribuir desde
janeiro, e só o mês corrente apareceu no Odoo.

A função irmã ``_sincronizar_nfse`` sempre usou a ``versao`` de cada
registro e nunca teve o problema. A assimetria entre as duas é o que
denuncia o descuido — e é ela que o primeiro teste fixa.

Rodar com:
    odoo -d gzteste2 --test-enable -u gz_mcp \\
         --test-tags /gz_mcp:TestCursorSincronizacao --stop-after-init
"""
from unittest.mock import patch

from odoo.tests.common import TransactionCase
from odoo.tests import tagged


class ClienteFocusFalso:
    """Dublê da Focus que reproduz o comportamento dos cabeçalhos.

    O ponto: ``X-Max-Version`` responde com o topo da COLEÇÃO em toda
    chamada, independentemente de quais registros a página trouxe. É o
    que a API real faz e o que o código antigo interpretou errado.
    """

    PAGINA = 100

    def __init__(self, versoes, pagina=None):
        # CRESCENTE: a listagem vem do menor para o maior acima do
        # cursor, como o distNSU da SEFAZ, do qual a Focus deriva.
        #
        # Esteve invertido na primeira versão desta suíte, e cinco
        # testes falharam por isso — com a página trazendo sempre os 100
        # MAIORES, a paginação por cursor é estruturalmente impossível.
        # O código estava certo, acusando "paginação por cursor
        # INVIÁVEL"; o dublê é que reproduzia o cenário errado. Para
        # esse cenário existe o ClienteDecrescente abaixo.
        self.versoes = sorted(versoes)
        self.topo = max(self.versoes) if self.versoes else 0
        self.pagina = pagina or self.PAGINA
        self.chamadas = []

    def _notas_acima(self, versao):
        return [v for v in self.versoes if v > (versao or 0)]

    def listar_nfes_recebidas(self, cnpj, versao=None, **kwargs):
        self.chamadas.append(versao or 0)
        candidatas = self._notas_acima(versao)[:self.pagina]
        lista = [{
            'chave_nfe': '%044d' % v,
            'versao': v,
            'numero': v,
            'valor_total': 10.0,
            'data_emissao': '2026-01-15',
            'documento_emitente': '11222333000181',
            'nome_emitente': 'Fornecedor Teste',
        } for v in candidatas]
        # Cabeçalhos da COLEÇÃO, não da página. Este é o detalhe inteiro.
        return lista, len(self.versoes), self.topo

    def listar_nfse_recebidas(self, versao_minima=0, limite=200):
        return []


class ClienteDecrescente(ClienteFocusFalso):
    """A API entregando do mais novo para o mais antigo.

    Nesse cenário a paginação por cursor é IMPOSSÍVEL: a primeira
    página já contém o topo da coleção, e o parâmetro ``versao`` filtra
    por "maior que" — não existe cursor que caminhe para trás. O que o
    código pode fazer é detectar e declarar, em vez de fingir que
    varreu a coleção inteira.
    """

    def _notas_acima(self, versao):
        return sorted(
            (v for v in self.versoes if v > (versao or 0)), reverse=True)


@tagged('post_install', '-at_install')
class TestCursorSincronizacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Recebida = cls.env['gz.nfe.recebida']
        cls.company = cls.env.company
        cls.company.sudo().write({
            'vat': cls.company.vat or '11222333000181',
            'gz_nfe_recebida_versao': 0,
            'gz_nfse_recebida_versao': 0,
        })

    def _sincronizar(self, cliente, **kwargs):
        with patch.object(type(self.company), '_get_fiscal_api_client',
                          return_value=cliente):
            return self.Recebida.sincronizar(company=self.company, **kwargs)

    # ── A regressão ───────────────────────────────────────────────────

    def test_cursor_nao_salta_para_o_topo_da_colecao(self):
        """O bug em uma asserção.

        341 notas na coleção, página de 100. Depois da primeira volta o
        cursor tem que estar na menor versão da página lida (242), não no
        topo (341) — senão as 241 restantes ficam inalcançáveis.
        """
        cliente = ClienteFocusFalso(range(1, 342))
        self._sincronizar(cliente, paginas=1)
        cursor = self.company.gz_nfe_recebida_versao
        self.assertLess(
            cursor, cliente.topo,
            'O cursor saltou para o X-Max-Version — as notas entre a '
            'página lida e o topo da coleção ficaram inalcançáveis.')
        maior_importada = max(self.Recebida.search([
            ('company_id', '=', self.company.id),
            ('tipo_documento', '=', 'nfe'),
        ]).mapped('versao') or [0])
        self.assertEqual(cursor, maior_importada,
                         'O cursor tem que ser a maior versão GRAVADA.')

    def test_colecao_inteira_entra_paginando(self):
        """Com o cursor certo, o laço de fato pagina."""
        cliente = ClienteFocusFalso(range(1, 342))
        resultado = self._sincronizar(cliente, paginas=5)
        self.assertEqual(resultado['criadas'], 341)
        self.assertEqual(self.company.gz_nfe_recebida_versao, 341)
        self.assertFalse(resultado['ha_mais'])
        # Quatro chamadas: 100 + 100 + 100 + 41.
        self.assertEqual(len(cliente.chamadas), 4)

    def test_execucoes_sucessivas_continuam_de_onde_pararam(self):
        """O comportamento incremental que o operador espera."""
        cliente = ClienteFocusFalso(range(1, 342))
        primeira = self._sincronizar(cliente, paginas=1)
        self.assertEqual(primeira['criadas'], 100)
        self.assertTrue(primeira['ha_mais'])

        segunda = self._sincronizar(cliente, paginas=1)
        self.assertEqual(segunda['criadas'], 100)
        self.assertEqual(segunda['atualizadas'], 0,
                         'A segunda volta não pode reler a primeira página.')

        terceira = self._sincronizar(cliente, paginas=10)
        self.assertEqual(terceira['criadas'], 141)
        self.assertFalse(terceira['ha_mais'])
        self.assertEqual(self.company.gz_nfe_recebida_versao, 341)

    def test_nada_novo_nao_mexe_no_cursor(self):
        cliente = ClienteFocusFalso(range(1, 51))
        self._sincronizar(cliente, paginas=5)
        antes = self.company.gz_nfe_recebida_versao
        resultado = self._sincronizar(cliente, paginas=5)
        self.assertEqual(resultado['criadas'], 0)
        self.assertEqual(self.company.gz_nfe_recebida_versao, antes)

    def test_resumo_sem_versao_interrompe_em_vez_de_saltar(self):
        """Sem ``versao`` no retorno, parar é mais seguro que avançar.

        Avançar arriscaria pular o que não foi lido — que é exatamente o
        estrago que esta suíte previne.
        """
        class SemVersao(ClienteFocusFalso):
            def listar_nfes_recebidas(self, cnpj, versao=None, **kwargs):
                lista, total, topo = super().listar_nfes_recebidas(
                    cnpj, versao, **kwargs)
                for item in lista:
                    item.pop('versao')
                return lista, total, topo

        cliente = SemVersao(range(1, 342))
        self._sincronizar(cliente, paginas=5)
        self.assertEqual(self.company.gz_nfe_recebida_versao, 0,
                         'Sem versão legível, o cursor não pode avançar.')

    def test_ordem_decrescente_e_detectada_e_declarada(self):
        """Quando a API entrega do mais novo para o mais antigo, a
        paginação por cursor é impossível — e o código precisa dizer
        isso em vez de fingir que varreu a coleção.

        Foi o cenário que meu dublê reproduzia por engano na primeira
        versão da suíte. O código acertou; o teste é que esperava a
        coisa errada. Agora ele existe de propósito.
        """
        cliente = ClienteDecrescente(range(1, 342))
        resultado = self._sincronizar(cliente, paginas=5)
        self.assertEqual(resultado['ordenacao_da_api'], 'decrescente')
        self.assertTrue(resultado['paginacao_por_cursor_inviavel'])
        self.assertEqual(resultado['criadas'], 100,
                         'Só a primeira página é alcançável nesse cenário.')

    def test_ordem_crescente_e_detectada(self):
        cliente = ClienteFocusFalso(range(1, 342))
        resultado = self._sincronizar(cliente, paginas=5)
        self.assertEqual(resultado['ordenacao_da_api'], 'crescente')
        self.assertFalse(resultado['paginacao_por_cursor_inviavel'])

    # ── Observabilidade ───────────────────────────────────────────────

    def test_retorno_declara_quanto_falta(self):
        """O ``X-Total-Count`` era lido e descartado.

        Sem ele, "criadas: 100" parecia conclusão tanto quando a coleção
        acabou quanto quando o laço parou no meio — e foi esse silêncio
        que segurou o bug do cursor.
        """
        cliente = ClienteFocusFalso(range(1, 342))
        resultado = self._sincronizar(cliente, paginas=1)
        self.assertEqual(resultado['total_no_cnpj'], 341)
        self.assertEqual(resultado['topo_da_colecao'], 341)
        self.assertTrue(resultado['ha_mais'])
        self.assertTrue(resultado['parou_no_teto_de_paginas'])

    # ── Diagnóstico e recuperação ─────────────────────────────────────

    def test_diagnostico_acusa_cursor_adiantado(self):
        cliente = ClienteFocusFalso(range(1, 51))
        self._sincronizar(cliente, paginas=5)
        # Simula o estrago do bug antigo: cursor no topo, base com pouco.
        self.company.sudo().gz_nfe_recebida_versao = 9999
        diag = self.Recebida.gz_diagnosticar_cursor(company=self.company)
        self.assertTrue(diag['nfe']['suspeito'])
        self.assertEqual(diag['nfe']['maior_versao_importada'], 50)
        self.assertGreater(diag['nfe']['distancia'], 100)

    def test_diagnostico_silencia_quando_esta_coerente(self):
        cliente = ClienteFocusFalso(range(1, 51))
        self._sincronizar(cliente, paginas=5)
        diag = self.Recebida.gz_diagnosticar_cursor(company=self.company)
        self.assertFalse(diag['nfe']['suspeito'])

    def test_recuperacao_traz_o_que_o_cursor_adiantado_escondia(self):
        """O caso real: cursor no topo, histórico faltando."""
        cliente = ClienteFocusFalso(range(1, 342))
        # Estado deixado pelo bug: só as 100 mais recentes entraram e o
        # cursor foi para o topo da coleção.
        self._sincronizar(cliente, paginas=1)
        self.company.sudo().gz_nfe_recebida_versao = cliente.topo
        existentes = self.Recebida.search_count([
            ('company_id', '=', self.company.id),
            ('tipo_documento', '=', 'nfe')])
        self.assertEqual(existentes, 100)

        with patch.object(type(self.company), '_get_fiscal_api_client',
                          return_value=cliente):
            resultado = self.Recebida.gz_recuperar_historico(
                company=self.company, paginas=50)

        self.assertEqual(resultado['criadas'], 241,
                         'As 241 notas escondidas pelo cursor têm que voltar.')
        self.assertEqual(resultado['atualizadas'], 100,
                         'As 100 que já existiam são atualizadas, não '
                         'duplicadas.')
        self.assertEqual(self.Recebida.search_count([
            ('company_id', '=', self.company.id),
            ('tipo_documento', '=', 'nfe')]), 341)

    def test_recuperacao_nao_desfaz_vinculo_com_fatura(self):
        """Recarregar não pode desfazer trabalho já lançado.

        É a condição que torna a recuperação segura em produção — sem
        ela, recuperar histórico exigiria conferir cada nota já lançada.
        """
        cliente = ClienteFocusFalso(range(1, 51))
        self._sincronizar(cliente, paginas=5)
        nota = self.Recebida.search([
            ('company_id', '=', self.company.id)], limit=1)
        fatura = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': self.env['res.partner'].create(
                {'name': 'Fornecedor Vinculo'}).id,
        })
        nota.write({'move_id': fatura.id})

        with patch.object(type(self.company), '_get_fiscal_api_client',
                          return_value=cliente):
            self.Recebida.gz_recuperar_historico(company=self.company)

        self.assertEqual(nota.move_id, fatura,
                         'A recuperação desfez o vínculo com a fatura.')
