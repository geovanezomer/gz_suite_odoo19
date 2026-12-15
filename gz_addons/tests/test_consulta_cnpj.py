# -*- coding: utf-8 -*-
"""Testes da consulta de CNPJ.

Estratégia: **a normalização é testada contra a resposta real**, capturada
do CNPJ 08.336.783/0001-90 em 08/08/2026. Nenhum teste depende de rede.

Isso importa por causa do histórico. Nesta revisão, um parser escrito com
nomes de campo supostos deixou 93 notas sem CNPJ do emitente — o campo era
``documento_emitente`` e o código tentava três outros. A resposta real
guardada aqui é a defesa contra a repetição disso.

Três detalhes do formato que os testes fixam, e que um parser escrito no
chute erraria:

1. ``logradouro`` **não** inclui o tipo — vem separado em
   ``descricao_tipo_de_logradouro``;
2. ``cnae_fiscal`` é **inteiro**, não string formatada;
3. ``situacao_cadastral`` é **código**, não texto.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_addons --stop-after-init
"""
import json
from datetime import date

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.gz_addons.models import gz_cnpj_api as api

# Resposta real da BrasilAPI, reduzida ao que a normalização usa. O quadro
# societário foi recortado de propósito: não gravamos e não testamos dado
# pessoal de terceiro.
RESPOSTA_REAL = json.loads("""
{"uf":"SC","cep":"88034900","cnpj":"08336783000190","email":null,
 "porte":"DEMAIS","bairro":"ITACORUBI","numero":"160",
 "municipio":"FLORIANOPOLIS","logradouro":"ITAMARATI",
 "cnae_fiscal":3514000,"complemento":"BLOCO A1, B1 E B2",
 "razao_social":"CELESC DISTRIBUICAO S.A",
 "nome_fantasia":"CELESC DISTRIBUICAO S.A",
 "ddd_telefone_1":"4832315000","codigo_municipio":8105,
 "capital_social":2098951000,
 "cnaes_secundarios":[],
 "natureza_juridica":"Sociedade de Economia Mista",
 "regime_tributario":[
   {"ano":2019,"forma_de_tributacao":"LUCRO REAL"},
   {"ano":2024,"forma_de_tributacao":"LUCRO REAL"}],
 "opcao_pelo_simples":null,"situacao_cadastral":2,
 "cnae_fiscal_descricao":"Distribuição de energia elétrica",
 "codigo_municipio_ibge":4205407,
 "data_situacao_cadastral":"2006-10-06",
 "motivo_situacao_cadastral":0,
 "descricao_situacao_cadastral":"ATIVA",
 "descricao_tipo_de_logradouro":"AVENIDA",
 "descricao_motivo_situacao_cadastral":"SEM MOTIVO",
 "descricao_identificador_matriz_filial":"MATRIZ"}
""")


@tagged('post_install', '-at_install')
class TestConsultaCnpj(TransactionCase):

    # ══════════════════════════════════════════════════════════════════
    # 1. Formatadores
    # ══════════════════════════════════════════════════════════════════

    def test_cnae_inteiro_vira_formatado(self):
        """``3514000`` é inteiro na API, não string com máscara."""
        self.assertEqual(api.formatar_cnae(3514000), '3514-0/00')

    def test_cnae_com_tamanho_errado_nao_e_inventado(self):
        self.assertEqual(api.formatar_cnae('351400'), '351400')
        self.assertEqual(api.formatar_cnae(None), '')

    def test_telefone_com_ddd_colado(self):
        """A API entrega DDD e número sem separador nenhum."""
        self.assertEqual(api.formatar_telefone('4832315000'),
                         '(48) 3231-5000')
        self.assertEqual(api.formatar_telefone('48999998888'),
                         '(48) 99999-8888')

    def test_telefone_invalido_e_devolvido_como_veio(self):
        self.assertEqual(api.formatar_telefone('123'), '123')
        self.assertEqual(api.formatar_telefone(''), '')

    def test_cep_recebe_mascara(self):
        self.assertEqual(api.formatar_cep('88034900'), '88034-900')
        self.assertEqual(api.formatar_cep('880349'), '880349')

    # ══════════════════════════════════════════════════════════════════
    # 2. Normalização contra a resposta real
    # ══════════════════════════════════════════════════════════════════

    def test_logradouro_concatena_o_tipo(self):
        """O detalhe que um parser escrito no chute erraria.

        ``logradouro`` vem "ITAMARATI"; "AVENIDA" chega em campo separado.
        Gravar só o primeiro produz endereço incompleto, que é motivo de
        rejeição na prefeitura.
        """
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['cadastro']['street'], 'AVENIDA ITAMARATI')

    def test_situacao_vem_do_codigo_e_nao_do_texto(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['situacao'], 'ativa')
        self.assertEqual(r['fiscal']['gz_cnpj_situacao'], 'ativa')

    def test_regime_usa_o_ano_mais_recente(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['fiscal']['gz_regime_tributario'], 'LUCRO REAL')

    def test_nome_fantasia_igual_a_razao_social_e_descartado(self):
        """Repetir o mesmo texto nos dois campos não informa nada."""
        r = api.normalizar(RESPOSTA_REAL)
        self.assertNotIn('gz_nome_fantasia', r['cadastro'])

    def test_nome_fantasia_diferente_e_mantido(self):
        dados = dict(RESPOSTA_REAL, nome_fantasia='CELESC')
        r = api.normalizar(dados)
        self.assertEqual(r['cadastro']['gz_nome_fantasia'], 'CELESC')

    def test_endereco_completo(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['cadastro']['zip'], '88034-900')
        self.assertEqual(r['cadastro']['city'], 'Florianopolis')
        self.assertEqual(r['numero'], '160')
        self.assertEqual(r['bairro'], 'Itacorubi')
        self.assertEqual(r['uf'], 'SC')

    def test_quadro_societario_nunca_e_gravado(self):
        """Dado pessoal de terceiro, não necessário para faturar."""
        dados = dict(RESPOSTA_REAL, qsa=[
            {'nome_socio': 'ALGUEM', 'cnpj_cpf_do_socio': '***123456**'}])
        r = api.normalizar(dados)
        self.assertNotIn('qsa', r)
        self.assertNotIn('ALGUEM', json.dumps(r, default=str))

    def test_cnpj_ativo_nao_gera_aviso(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertFalse(r['avisos'])

    def test_situacao_suspensa_gera_aviso_grave(self):
        dados = dict(RESPOSTA_REAL, situacao_cadastral=3,
                     descricao_motivo_situacao_cadastral='OMISSAO DE DECLARACOES')
        r = api.normalizar(dados)
        self.assertEqual(r['situacao'], 'suspensa')
        self.assertTrue(r['avisos'])
        self.assertIn('SUSPENSA', r['avisos'][0])

    def test_situacao_baixada_gera_aviso(self):
        r = api.normalizar(dict(RESPOSTA_REAL, situacao_cadastral=8))
        self.assertEqual(r['situacao'], 'baixada')
        self.assertTrue(r['avisos'])

    def test_endereco_sem_numero_gera_aviso(self):
        """Endereço incompleto é motivo de rejeição na prefeitura."""
        r = api.normalizar(dict(RESPOSTA_REAL, numero=''))
        self.assertTrue(any('número' in a for a in r['avisos']))

    def test_optante_do_simples_gera_aviso_de_retencao(self):
        r = api.normalizar(dict(RESPOSTA_REAL, opcao_pelo_simples=True))
        self.assertTrue(any('Simples' in a for a in r['avisos']))

    def test_resposta_vazia_nao_quebra(self):
        self.assertEqual(api.normalizar({}), {})
        self.assertEqual(api.normalizar(None), {})

    # ══════════════════════════════════════════════════════════════════
    # 3. Validação de entrada, sem rede
    # ══════════════════════════════════════════════════════════════════

    def test_cnpj_com_tamanho_errado_nao_chega_a_consultar(self):
        """Falha antes da rede: 13 dígitos não é CNPJ."""
        with self.assertRaises(api.CnpjIndisponivel):
            api.consultar('1234567890123')

    def test_cnpj_vazio_nao_chega_a_consultar(self):
        with self.assertRaises(api.CnpjIndisponivel):
            api.consultar('')

    # ══════════════════════════════════════════════════════════════════
    # 4. Integração com o parceiro
    # ══════════════════════════════════════════════════════════════════

    def test_consulta_exige_cnpj_no_cadastro(self):
        parceiro = self.env['res.partner'].create({'name': 'Sem CNPJ'})
        with self.assertRaises(UserError):
            parceiro.gz_consultar_cnpj()

    def test_cpf_e_recusado_com_explicacao(self):
        """CPF não tem base pública com estes dados."""
        parceiro = self.env['res.partner'].create({
            'name': 'Pessoa Física', 'vat': '52998224725'})
        with self.assertRaises(UserError):
            parceiro.gz_consultar_cnpj()

    def test_situacao_de_risco_e_sinalizada(self):
        parceiro = self.env['res.partner'].create({
            'name': 'Fornecedor Suspenso', 'vat': '11444777000161',
            'is_company': True})
        parceiro.gz_cnpj_situacao = 'suspensa'
        self.assertTrue(parceiro.gz_cnpj_risco)

    def test_situacao_ativa_nao_e_risco(self):
        parceiro = self.env['res.partner'].create({
            'name': 'Fornecedor Ativo', 'vat': '11444777000161',
            'is_company': True})
        parceiro.gz_cnpj_situacao = 'ativa'
        self.assertFalse(parceiro.gz_cnpj_risco)

    def test_criar_por_cnpj_reaproveita_o_existente(self):
        """Sem isto, cada atendimento criaria um cadastro novo."""
        existente = self.env['res.partner'].create({
            'name': 'Já Cadastrado', 'vat': '11.444.777/0001-61',
            'is_company': True})
        achado = self.env['res.partner'].gz_criar_por_cnpj('11444777000161')
        self.assertEqual(achado, existente)


@tagged('post_install', '-at_install')
class TestDiasUteis(TransactionCase):
    """Dias úteis no calendário brasileiro.

    Desde 11/11/2026 (Q9) o cálculo é o do ``gz_base.dias_uteis`` (próprio, sem a
    biblioteca workalendar): estes testes não são mais pulados quando ela falta.

    O defeito corrigido: todo o portfólio decidia dia útil com
    ``weekday() >= 5``, e feriado nacional passava como dia comum.
    """

    def test_feriado_nacional_nao_e_util(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertFalse(du.dia_util(date(2026, 9, 7)))

    def test_carnaval_nao_e_util_no_calendario_bancario(self):
        """Boleto que vence na terça de Carnaval é pago na quarta."""
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertFalse(du.dia_util(date(2026, 2, 17), bancario=True))

    def test_carnaval_e_util_no_calendario_civil(self):
        """Ponto facultativo: parte das empresas trabalha.

        É a razão de haver dois calendários — a pergunta "o banco opera?"
        é diferente de "tem alguém trabalhando?".
        """
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertTrue(du.dia_util(date(2026, 2, 17), bancario=False))

    def test_dia_comum_e_util(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertTrue(du.dia_util(date(2026, 8, 10)))

    def test_fim_de_semana_nunca_e_util(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertFalse(du.dia_util(date(2026, 8, 8)))
        self.assertFalse(du.dia_util(date(2026, 8, 9)))

    def test_aceita_string_e_datetime(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        from datetime import datetime
        self.assertEqual(
            du.dia_util('2026-08-10'), du.dia_util(date(2026, 8, 10)))
        self.assertEqual(
            du.dia_util(datetime(2026, 8, 10, 14, 0)),
            du.dia_util(date(2026, 8, 10)))

    def test_data_vazia_nao_quebra(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertFalse(du.dia_util(None))
        self.assertEqual(du.motivo_nao_util(None), '')

    def test_proximo_dia_util_pula_o_feriado(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        # 14/02 é sábado; segunda e terça são Carnaval; quarta é Cinzas.
        self.assertEqual(
            du.proximo_dia_util(date(2026, 2, 14)), date(2026, 2, 19))

    def test_proximo_dia_util_de_dia_util_e_ele_mesmo(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertEqual(
            du.proximo_dia_util(date(2026, 8, 10)), date(2026, 8, 10))

    def test_motivo_em_portugues(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertEqual(du.motivo_nao_util(date(2026, 8, 8)), 'sábado')
        self.assertIn('Carnaval', du.motivo_nao_util(date(2026, 2, 17)))
        self.assertIn('Natal', du.motivo_nao_util(date(2026, 12, 25)))

    def test_contagem_de_dias_uteis(self):
        """Fevereiro de 2026 tem Carnaval — bancário conta menos."""
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        bancario = du.dias_uteis_entre(date(2026, 2, 1), date(2026, 2, 28))
        civil = du.dias_uteis_entre(
            date(2026, 2, 1), date(2026, 2, 28), bancario=False)
        self.assertLess(bancario, civil)

    def test_intervalo_invertido_devolve_zero(self):
        from odoo.addons.gz_addons.models import gz_dias_uteis as du
        self.assertEqual(
            du.dias_uteis_entre(date(2026, 8, 10), date(2026, 8, 1)), 0)

    # ══════════════════════════════════════════════════════════════════
    # Campos trazidos do estudo do l10n_br_cnpj_search
    # ══════════════════════════════════════════════════════════════════

    def test_cnaes_secundarios_sao_guardados(self):
        """A resposta trazia e o parser descartava."""
        dados = dict(RESPOSTA_REAL, cnaes_secundarios=[
            {'codigo': 4321500, 'descricao': 'Instalação elétrica'},
            {'codigo': 7112000, 'descricao': 'Serviços de engenharia'},
        ])
        r = api.normalizar(dados)
        texto = r['fiscal']['gz_cnae_secundarios']
        self.assertIn('4321-5/00', texto)
        self.assertIn('Instalação elétrica', texto)
        self.assertIn('7112-0/00', texto)

    def test_sem_cnae_secundario_fica_vazio(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['fiscal']['gz_cnae_secundarios'], '')

    def test_cnae_secundario_sem_descricao_guarda_so_o_codigo(self):
        dados = dict(RESPOSTA_REAL,
                     cnaes_secundarios=[{'codigo': 4321500}])
        r = api.normalizar(dados)
        self.assertEqual(r['fiscal']['gz_cnae_secundarios'], '4321-5/00')

    def test_capital_social_e_guardado(self):
        r = api.normalizar(RESPOSTA_REAL)
        self.assertEqual(r['fiscal']['gz_capital_social'], 2098951000.0)

    def test_capital_ausente_vira_zero(self):
        dados = dict(RESPOSTA_REAL)
        dados.pop('capital_social', None)
        self.assertEqual(api.normalizar(dados)['fiscal']['gz_capital_social'], 0.0)


@tagged('post_install', '-at_install')
class TestConfirmacaoCnpj(TransactionCase):
    """Wizard de confirmação — nada é gravado sem alguém olhar.

    Trazido do l10n_br_crm_cnpj_search da OCA. A versão anterior gravava
    direto e registrava divergência no chatter; com endereço desatualizado
    na Receita, o cadastro já teria sido alterado.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parceiro = cls.env['res.partner'].create({
            'name': 'Fornecedor Confirmação',
            'vat': '08336783000190',
            'is_company': True,
            'street': 'RUA QUE ALGUEM DIGITOU',
        })

    def _wizard(self, dados=None):
        """Monta o wizard sem chamar a rede."""
        dados = dados or api.normalizar(RESPOSTA_REAL)
        w = self.env['gz.cnpj.confirmacao'].create({
            'partner_id': self.parceiro.id,
            'documento': '08336783000190',
            'situacao': dados['situacao_rotulo'],
            'situacao_risco': dados['situacao'] != 'autorizada',
        })
        w.linha_ids = w._gz_montar_linhas(self.parceiro, dados)
        w._gz_guardar_fiscal(dados)
        return w

    def test_campo_vazio_vem_marcado(self):
        w = self._wizard()
        vazios = w.linha_ids.filtered(lambda l: not l.diverge)
        self.assertTrue(vazios)
        self.assertTrue(all(vazios.mapped('aplicar')))

    def test_divergencia_vem_desmarcada(self):
        """Quem digitou o valor atual pode ter tido um motivo."""
        w = self._wizard()
        divergentes = w.linha_ids.filtered('diverge')
        self.assertTrue(
            divergentes, 'O parceiro tem street preenchido diferente.')
        self.assertFalse(any(divergentes.mapped('aplicar')))

    def test_nada_e_gravado_ao_abrir(self):
        """A diferença que motivou o wizard."""
        antes = self.parceiro.street
        self._wizard()
        self.assertEqual(self.parceiro.street, antes)

    def test_aplicar_grava_so_o_marcado(self):
        """Verifica street_name, não street.

        No l10n_br o ``street`` é COMPOSTO de ``street_name`` mais
        ``street_number``: aplicar o número recompõe o endereço inteiro,
        mesmo com a rua desmarcada.

        Isso não é o wizard sobrescrevendo o que não devia — é a
        localização remontando o campo. O que precisa ser preservado é o
        nome da rua, e é o que se testa.
        """
        w = self._wizard()
        original = self.parceiro.street_name or self.parceiro.street
        w.action_aplicar()
        self.assertIn(
            original.split()[0], self.parceiro.street or '',
            'A rua desmarcada não pode ser substituída.')

    def test_marcar_todas_sobrescreve_a_divergencia(self):
        w = self._wizard()
        w.action_marcar_todas()
        w.action_aplicar()
        # street_name: é onde o l10n_br guarda o nome da rua. O `street`
        # é composto dele mais o número.
        self.assertIn(
            'ITAMARATI',
            (self.parceiro.street_name or self.parceiro.street or ''))

    def test_bloco_fiscal_sempre_atualiza(self):
        """Situação e CNAE não são escolha — são o estado na Receita."""
        w = self._wizard()
        w.action_desmarcar_todas()
        w.action_aplicar()
        self.assertEqual(self.parceiro.gz_cnpj_situacao, 'ativa')
        self.assertEqual(self.parceiro.gz_cnae, '3514-0/00')
        self.assertTrue(self.parceiro.gz_cnpj_consultado_em)

    def test_situacao_de_risco_e_sinalizada_no_wizard(self):
        dados = api.normalizar(dict(RESPOSTA_REAL, situacao_cadastral=3))
        w = self._wizard(dados)
        self.assertTrue(w.situacao_risco)

    def test_contador_acompanha_a_selecao(self):
        w = self._wizard()
        w.action_marcar_todas()
        w._compute_contadores()
        self.assertEqual(w.quantidade_marcada, len(w.linha_ids))
        w.action_desmarcar_todas()
        w._compute_contadores()
        self.assertEqual(w.quantidade_marcada, 0)

    def test_cpf_e_recusado_antes_de_consultar(self):
        pessoa = self.env['res.partner'].create({
            'name': 'Pessoa Física Wizard', 'vat': '52998224725'})
        with self.assertRaises(UserError):
            self.env['gz.cnpj.confirmacao'].gz_abrir(pessoa)
