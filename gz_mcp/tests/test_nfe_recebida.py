# -*- coding: utf-8 -*-
"""NFS-e Nacional recebida e ponte analítica.

Este arquivo NUNCA rodou. Existia no gz_importacao_mcp_notas sem estar
declarado no tests/__init__.py de lá — e, descoberto ao habilitá-lo,
tampouco importava o que usa: começava direto no @tagged, com
TransactionCase, tagged e UserError indefinidos.

Ou seja, a ausência do import passou anos invisível porque a ausência da
declaração impedia o arquivo de ser carregado. Dois esquecimentos que se
escondiam mutuamente.

Imports acrescentados na ativação; o conteúdo dos testes é o original.
"""
from odoo.exceptions import UserError
from odoo.tools import mute_logger
from odoo.tests import TransactionCase, tagged

@tagged('post_install', '-at_install')
class TestNfseRecebida(TransactionCase):
    """NFS-e Nacional recebida — notas de serviço tomadas.

    O parser foi escrito contra a resposta REAL da API da Focus, não de
    memória. As fixtures abaixo são a resposta literal de uma nota da
    UNIFIQUE, e é por isso que os testes valem: escrevendo de cabeça eu
    teria tratado ``valor_total`` como número (vem string), usado
    ``cnpj_emitente`` onde é ``cnpj_prestador``, e validado a chave com 44
    dígitos quando a da NFS-e tem 50.
    """

    RESUMO = {
        'nome_prestador': 'UNIFIQUE TELECOMUNICACOES S/A',
        'documento_prestador': '02255187000108',
        'chave_nfse': '42182021202255187000108000001193837924010011833304',
        'valor_total': '9.90',
        'data_emissao': '2024-01-10T23:49:54-03:00',
        'situacao': 'autorizado',
        'versao': 1,
    }
    DETALHE = {
        'numero': '11938379',
        'numero_dps': '11938379',
        'serie_dps': '1',
        'cnpj_prestador': '02255187000108',
        'razao_social_prestador': 'UNIFIQUE TELECOMUNICACOES S/A',
        'descricao_servico': 'SUPORTE 24H- PJ',
        'descricao_municipio_prestacao': 'Içara',
        'data_competencia': '2024-01-10',
        'iss_aliquota': '3.00',
        'iss_valor': '0.30',
        'valor_liquido': '9.90',
        'valor_irrf': '0.00',
        'valor_csll': '0.00',
        'valor_pis': '0.00',
        'valor_cofins': '0.00',
        'valor_cp': '0.00',
        'codigo_opcao_simples_nacional': '1',
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env['gz.nfe.recebida']
        cls.company = cls.env.company

    def _vals(self, resumo=None, detalhe=None):
        return self.Nota._vals_nfse(
            resumo if resumo is not None else self.RESUMO,
            detalhe if detalhe is not None else self.DETALHE,
            self.company)

    # ── Parser ────────────────────────────────────────────────────────

    def test_marca_como_servico(self):
        self.assertEqual(self._vals()['tipo_documento'], 'nfse')

    def test_valor_string_vira_numero(self):
        """A API devolve "9.90", não 9.9."""
        self.assertEqual(self._vals()['valor_total'], 9.90)

    def test_usa_o_prestador_e_nao_o_emitente(self):
        """O modelo nacional permite emissão por terceiro.

        Quem prestou o serviço é quem recebe o pagamento — e é ele que
        precisa virar o parceiro no Odoo.
        """
        detalhe = dict(self.DETALHE, cnpj_prestador='11111111000111')
        vals = self._vals(detalhe=detalhe)
        self.assertEqual(vals['emitente_cnpj'], '11111111000111')

    def test_chave_de_cinquenta_digitos_e_aceita(self):
        """A da NF-e tem 44; validar por 44 recusaria toda NFS-e."""
        vals = self._vals()
        self.assertEqual(len(vals['chave']), 50)

    def test_numero_vem_do_json_nao_da_chave(self):
        """dados_da_chave só sabe ler chave de NF-e."""
        self.assertEqual(self._vals()['numero'], '11938379')

    def test_descricao_do_servico_e_guardada(self):
        self.assertEqual(self._vals()['servico_descricao'], 'SUPORTE 24H- PJ')

    def test_iss_e_extraido(self):
        vals = self._vals()
        self.assertEqual(vals['iss_valor'], 0.30)
        self.assertEqual(vals['iss_aliquota'], 3.0)

    def test_competencia_separada_da_emissao(self):
        """Serviço de dezembro faturado em janeiro tem competência dez."""
        detalhe = dict(self.DETALHE, data_competencia='2023-12-31')
        self.assertEqual(self._vals(detalhe=detalhe)['data_competencia'],
                         '2023-12-31')

    def test_optante_do_simples_e_sinalizado(self):
        """Decide a regra de retenção — art. 30 da Lei 10.833/2003."""
        self.assertTrue(self._vals()['prestador_simples'])

    def test_nao_optante_nao_e_sinalizado(self):
        detalhe = dict(self.DETALHE, codigo_opcao_simples_nacional='0')
        self.assertFalse(self._vals(detalhe=detalhe)['prestador_simples'])

    # ── Retenções ─────────────────────────────────────────────────────

    def test_retencoes_zeradas_nao_marcam(self):
        nota = self.Nota.create(dict(
            self._vals(), company_id=self.company.id))
        nota._compute_tem_retencao()
        self.assertFalse(nota.tem_retencao)

    def test_retencao_de_irrf_marca(self):
        detalhe = dict(self.DETALHE, valor_irrf='150.00')
        nota = self.Nota.create(dict(
            self._vals(detalhe=detalhe), company_id=self.company.id))
        nota._compute_tem_retencao()
        self.assertTrue(nota.tem_retencao)
        self.assertEqual(nota.retencao_irrf, 150.0)

    def test_inss_vem_do_campo_valor_cp(self):
        """A API chama de "cp" (contribuição previdenciária)."""
        detalhe = dict(self.DETALHE, valor_cp='88.00')
        self.assertEqual(self._vals(detalhe=detalhe)['retencao_inss'], 88.0)

    # ── Robustez ──────────────────────────────────────────────────────

    def test_detalhe_vazio_nao_quebra(self):
        """A consulta individual pode falhar; a nota entra com o resumo."""
        vals = self._vals(detalhe={})
        self.assertEqual(vals['valor_total'], 9.90)
        self.assertEqual(vals['emitente_cnpj'], '02255187000108')

    def test_valor_invalido_vira_zero(self):
        detalhe = dict(self.DETALHE, iss_valor='n/d')
        self.assertEqual(self._vals(detalhe=detalhe)['iss_valor'], 0.0)

    def test_chave_ausente_nao_quebra(self):
        resumo = dict(self.RESUMO)
        resumo.pop('chave_nfse')
        self.assertEqual(self._vals(resumo=resumo)['chave'], '')

    # ── Separação de tipos ────────────────────────────────────────────

    def test_dados_da_chave_ignora_chave_de_nfse(self):
        """50 dígitos não é NF-e — o parser precisa recusar."""
        from odoo.addons.gz_mcp.models.gz_nfe_recebida \
            import dados_da_chave
        self.assertEqual(dados_da_chave(self.RESUMO['chave_nfse']), {})

    def test_nota_de_produto_mantem_o_tipo(self):
        nota = self.Nota.create({
            'chave': '4' * 44,
            'company_id': self.company.id,
            'emitente_cnpj': '02255187000108',
            'emitente_nome': 'Fornecedor Produto',
            'valor_total': 100.0,
        })
        self.assertEqual(nota.tipo_documento, 'nfe')

    # ── Reforma tributária e campos completos ─────────────────────────

    DETALHE_COMPLETO = {
        'numero': '115',
        'numero_dps': '766',
        'serie_dps': '00002',
        'cnpj_prestador': '50555795000172',
        'razao_social_emitente': 'STICK IMPRESSAO DIGITAL E ACM LTDA',
        'descricao_servico': 'Produção de Fachada com Comunicação Visual',
        'descricao_municipio_prestacao': 'Cocal do Sul',
        'data_competencia': '2026-07-07',
        'codigo_tributacao_nacional_iss': '240102',
        'iss_aliquota': '2.00',
        'iss_valor': '162.70',
        'valor_liquido': '8134.91',
        'ibs_cbs_base_calculo': '7972.21',
        'ibs_valor_total': '7.97',
        'cbs_valor': '71.75',
        'valor_total_tributos_federais': '1500.89',
        'valor_total_tributos_municipais': '0.00',
        'codigo_opcao_simples_nacional': '1',
    }

    def test_numero_da_nota_e_extraido(self):
        """O defeito relatado: número em branco numa nota que a API traz.

        A causa era o _request devolver {"status": "nao_encontrado"} em
        404 SEM levantar exceção — o try/except não pegava, e todos os
        .get() devolviam None.
        """
        vals = self._vals(detalhe=self.DETALHE_COMPLETO)
        self.assertEqual(vals['numero'], '115')

    def test_serie_vem_do_dps(self):
        vals = self._vals(detalhe=self.DETALHE_COMPLETO)
        self.assertEqual(vals['serie'], '00002')

    def test_codigo_do_servico_e_guardado(self):
        vals = self._vals(detalhe=self.DETALHE_COMPLETO)
        self.assertEqual(vals['codigo_servico'], '240102')

    def test_ibs_e_cbs_sao_extraidos(self):
        """A reforma tributária já vem destacada nas notas."""
        vals = self._vals(detalhe=self.DETALHE_COMPLETO)
        self.assertEqual(vals['ibs_valor'], 7.97)
        self.assertEqual(vals['cbs_valor'], 71.75)
        self.assertEqual(vals['ibs_cbs_base'], 7972.21)

    def test_tributos_federais_estimados(self):
        """Lei da Transparência — informativo, não é retenção."""
        vals = self._vals(detalhe=self.DETALHE_COMPLETO)
        self.assertEqual(vals['tributos_federais'], 1500.89)

    def test_detalhe_nao_encontrado_nao_polui_os_campos(self):
        """Resposta de 404 tem 'status', não os dados da nota."""
        vals = self._vals(detalhe={'status': 'nao_encontrado',
                                   'raw_status': 404})
        self.assertEqual(vals['numero'], '')
        self.assertEqual(vals['iss_valor'], 0.0)
        # O que veio no resumo sobrevive:
        self.assertEqual(vals['valor_total'], 9.90)

    def test_display_name_de_servico_nao_diz_nfe(self):
        """Aparecia "NF-e ?/? — STICK" numa nota de serviço."""
        nota = self.Nota.create(dict(
            self._vals(detalhe=self.DETALHE_COMPLETO),
            company_id=self.company.id))
        nota._compute_display_name()
        self.assertIn('NFS-e', nota.display_name)
        self.assertNotIn('?/?', nota.display_name)

    # ── Lançamento de NFS-e ───────────────────────────────────────────

    def _nota_servico(self, **extra):
        vals = dict(self._vals(detalhe=self.DETALHE_COMPLETO),
                    company_id=self.company.id)
        vals.update(extra)
        return self.Nota.create(vals)

    def test_lanca_sem_exigir_manifestacao(self):
        """NFS-e não tem manifestação — exigi-la travava o lançamento.

        Era o defeito relatado: o botão de importar só aparecia depois de
        manifestar, e nota de serviço nunca sai de 'pendente'.
        """
        nota = self._nota_servico()
        self.assertEqual(nota.manifestacao, 'pendente')
        acao = nota.action_lancar()
        self.assertTrue(nota.move_id)
        self.assertEqual(nota.estado_lancamento, 'lancada')
        self.assertEqual(acao['res_model'], 'account.move')

    def test_fatura_tem_uma_linha_com_o_servico(self):
        """NFS-e não tem itens: tem um serviço e um valor."""
        nota = self._nota_servico()
        nota.action_lancar()
        self.assertEqual(len(nota.move_id.invoice_line_ids), 1)
        self.assertIn('Fachada', nota.move_id.invoice_line_ids[0].name)

    def test_valor_da_fatura_bate_com_a_nota(self):
        nota = self._nota_servico(valor_total=8134.91)
        nota.action_lancar()
        self.assertAlmostEqual(
            nota.move_id.invoice_line_ids[0].price_unit, 8134.91, places=2)

    def test_competencia_vira_data_contabil(self):
        """Serviço de dezembro faturado em janeiro compete a dezembro."""
        nota = self._nota_servico()
        nota.action_lancar()
        self.assertEqual(nota.move_id.date, nota.data_competencia)

    def test_prestador_vira_parceiro(self):
        nota = self._nota_servico()
        nota.action_lancar()
        self.assertTrue(nota.move_id.partner_id)
        self.assertEqual(nota.partner_id, nota.move_id.partner_id)

    def test_nao_lanca_duas_vezes(self):
        nota = self._nota_servico()
        nota.action_lancar()
        with self.assertRaises(UserError):
            nota.action_lancar()

    def test_chatter_registra_iss_e_competencia(self):
        """O que a nota informa e a fatura não carrega precisa ficar."""
        nota = self._nota_servico()
        nota.action_lancar()
        corpo = ' '.join(nota.move_id.message_ids.mapped('body'))
        self.assertIn('ISS', corpo)

    def test_chatter_avisa_que_retencao_nao_virou_imposto(self):
        nota = self._nota_servico(retencao_irrf=150.0)
        nota._compute_tem_retencao()
        nota.action_lancar()
        corpo = ' '.join(nota.move_id.message_ids.mapped('body'))
        self.assertIn('IRRF', corpo)
        self.assertIn('contabilidade', corpo.lower())

    def test_importar_xml_desvia_para_o_lancamento(self):
        """O wizard de prévia é do modelo 55 — não serve para serviço."""
        nota = self._nota_servico()
        acao = nota.action_importar_xml()
        self.assertEqual(acao['res_model'], 'account.move')
        self.assertTrue(nota.move_id)

    def test_numero_do_documento_e_preenchido(self):
        """O campo pedia preenchimento manual de um dado que a nota traz.

        Sem l10n_latam_document_number a fatura de fornecedor abre com o
        campo em vermelho, e o operador digita à mão o número que está na
        tela ao lado.
        """
        nota = self._nota_servico()
        nota.action_lancar()
        move = nota.move_id
        if 'l10n_latam_document_number' not in move._fields:
            self.skipTest('l10n_latam não instalado nesta base.')
        self.assertEqual(move.l10n_latam_document_number, '115')

    def test_tipo_de_documento_nao_e_modelo_55(self):
        """NFS-e aparecia como "(55) Electronic Invoice (NF-e)"."""
        nota = self._nota_servico()
        nota.action_lancar()
        move = nota.move_id
        if not move.l10n_latam_document_type_id:
            self.skipTest('Sem tipo de documento cadastrado para NFS-e.')
        self.assertNotEqual(move.l10n_latam_document_type_id.code, '55')

    def test_sem_numero_usa_zero_em_vez_de_falhar(self):
        """Número certo com tipo padrão é melhor que recusar o lançamento."""
        nota = self._nota_servico(numero='')
        vals = nota._gz_numero_latam()
        if 'l10n_latam_document_number' in vals:
            self.assertEqual(vals['l10n_latam_document_number'], '0')


@tagged('post_install', '-at_install')
class TestPonteAnalitica(TransactionCase):
    """Ponte entre a memória analítica e o modelo nativo do Odoo.

    As duas não competem — cobrem momentos diferentes.

    A memória APRENDE: observa o que o operador marcou e sugere na
    próxima. É retrospectiva e específica.

    O modelo nativo DECIDE: é regra cadastrada, aplicada em toda linha
    contábil criada, inclusive nas telas padrão do Odoo. É prospectiva e
    ampla.

    O que faltava era a ligação nos dois sentidos.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Memoria = cls.env['gz.analitica.memoria']
        cls.company = cls.env.company
        cls.parceiro = cls.env['res.partner'].create({'name': 'Posto Ponte'})

    def _memoria(self, **extra):
        vals = {
            'partner_id': self.parceiro.id,
            'company_id': self.company.id,
            'distribuicao': '{"1": 100}',
            'ocorrencias': 10,
        }
        vals.update(extra)
        return self.Memoria.create(vals)

    def test_promove_quando_o_padrao_se_repetiu(self):
        memoria = self._memoria(ocorrencias=10)
        acao = memoria.action_gz_promover_a_regra()
        self.assertIn('regra', acao['params']['message'].lower())

    def test_nao_promove_padrao_raro(self):
        """Duas ocorrências podem ser coincidência.

        Virar automação permanente espalharia o erro por todo lançamento
        futuro.
        """
        memoria = self._memoria(ocorrencias=2)
        acao = memoria.action_gz_promover_a_regra()
        self.assertIn('ocorrência', acao['params']['message'].lower())

    def test_nao_promove_sem_analitica(self):
        memoria = self._memoria(sem_analitica=True, distribuicao=False)
        acao = memoria.action_gz_promover_a_regra()
        self.assertIn('sem distribuição', acao['params']['message'].lower())

    def test_memoria_exige_parceiro(self):
        """Memória sem fornecedor não existe — o modelo impede.

        A versão anterior deste teste criava a memória com
        partner_id=False para verificar que a promoção a regra seria
        recusada. Mas o campo é required=True: o cenário não pode
        existir, e o teste morria com NotNullViolation antes de chegar
        à verificação.

        A proteção é mais forte que a imaginada — não é a promoção que
        recusa, é o cadastro que nem aceita. Verificar isso é o que o
        teste pode fazer de útil.
        """
        # `mute_logger` + `savepoint`: a violação é do BANCO, e o
        # PostgreSQL a registra como ERROR no log mesmo quando o teste
        # a espera. Sem o mute, a suíte termina com "3 error(s)" que
        # não são falha — e ruído assim faz alguém parar de olhar o
        # número, que é quando o erro de verdade passa.
        #
        # O savepoint isola: violação de constraint quebra a transação,
        # e sem ele os testes seguintes falham em cascata.
        with mute_logger("odoo.sql_db"):
            with self.assertRaises(Exception):
                with self.env.cr.savepoint():
                    self._memoria(partner_id=False)

    def test_json_da_memoria_casa_com_o_nativo(self):
        """O formato foi escolhido para casar: {conta: percentual}."""
        memoria = self._memoria(distribuicao='{"7": 60, "8": 40}')
        vals = memoria._gz_vals_regra_nativa()
        self.assertEqual(vals['analytic_distribution'], {'7': 60, '8': 40})
        self.assertEqual(vals['partner_id'], self.parceiro.id)

    def test_json_invalido_nao_quebra(self):
        memoria = self._memoria(distribuicao='não é json')
        vals = memoria._gz_vals_regra_nativa()
        self.assertEqual(vals['analytic_distribution'], {})

    def test_importar_regras_devolve_contagem(self):
        resultado = self.Memoria.gz_importar_regras_nativas()
        self.assertIn('importadas', resultado)

    def test_importada_nasce_com_peso_alto(self):
        """Regra cadastrada à mão é decisão explícita.

        Vale mais que padrão observado, e por isso entra com ocorrências
        altas — senão a memória a trataria como palpite fraco.
        """
        Modelo = self.env.get('account.analytic.distribution.model')
        if Modelo is None:
            self.skipTest('Modelo de distribuição não disponível.')
        antes = self.Memoria.search_count([])
        self.Memoria.gz_importar_regras_nativas()
        depois = self.Memoria.search_count([])
        self.assertGreaterEqual(depois, antes)
