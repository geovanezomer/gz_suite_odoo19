# -*- coding: utf-8 -*-
"""Testes da aplicação de NF-e sobre a fatura.

``account.move.gz_aplicar_nfe`` é o ponto único de entrada de NF-e:
wizard da interface, ferramentas MCP e lançamento a partir da NF-e
recebida chamam todos este método. A unificação foi a decisão certa, e
concentrou o risco — um defeito aqui sai por três portas.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init

Convenção: testes ``EXPECTATIVA`` fixam o comportamento correto e falham
contra o código atual. Ver ``doc/auditoria-fase3.md``.
"""
from datetime import date, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

CNPJ_EMPRESA = "11222333000181"
CNPJ_FORNECEDOR = "44555666000199"
CNPJ_CLIENTE = "77888999000122"


@tagged('post_install', '-at_install')
class TestAplicarNfe(TransactionCase):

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
        cls.company.vat = CNPJ_EMPRESA
        cls.hoje = date.today()

        cls.diario_compra = cls.env['account.journal'].search(
            [('type', '=', 'purchase'), ('company_id', '=', cls.company.id)],
            limit=1)
        cls.diario_venda = cls.env['account.journal'].search(
            [('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)

    # ── Helpers ───────────────────────────────────────────────────────

    def _nfe(self, emitente_doc=CNPJ_FORNECEDOR, destinatario_doc=CNPJ_EMPRESA,
             valor=1000.0, duplicatas=None, chave=None):
        """Monta o dicionário no formato que ``nfe_parser.parse_nfe`` devolve."""
        return {
            'chave': chave or ('35' + '1' * 42),
            'numero': '12345',
            'serie': '1',
            'data_emissao': self.hoje,
            'emitente': {
                'documento': emitente_doc,
                'nome': 'Fornecedor Teste LTDA',
                'logradouro': 'Rua das Notas',
                'municipio': 'Tubarão',
            },
            'destinatario': {
                'documento': destinatario_doc,
                'nome': 'Cliente Teste LTDA',
                'municipio': 'Tubarão',
            },
            'natureza_operacao': 'Compra para revenda',
            # Chaves conforme nfe_parser._parse_itens: o consumidor
            # (_gz_linhas_da_nfe) lê 'valor_liquido', não 'valor_total'.
            'itens': [{
                'item': 1,
                'codigo': 'TST01',
                'descricao': 'Serviço de teste',
                'quantidade': 1.0,
                'valor_unitario': valor,
                'valor_produto': valor,
                'valor_desconto': 0.0,
                'valor_liquido': valor,
            }],
            'totais': {'valor_nota': valor},
            'duplicatas': duplicatas or [],
        }

    def _fatura(self, move_type='in_invoice'):
        journal = (self.diario_compra if move_type in ('in_invoice', 'in_refund')
                   else self.diario_venda)
        return self.env['account.move'].create({
            'move_type': move_type,
            'journal_id': journal.id,
            'company_id': self.company.id,
        })

    def _parcelas(self, move):
        return move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term').sorted('date_maturity')

    # ── 1. Titularidade ───────────────────────────────────────────────

    def test_aceita_nota_contra_a_empresa_em_conta_a_pagar(self):
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe())
        self.assertTrue(res['sucesso'])
        self.assertEqual(move.partner_id.vat and
                         ''.join(c for c in move.partner_id.vat if c.isdigit()),
                         CNPJ_FORNECEDOR)

    def test_recusa_nota_de_terceiro(self):
        """A empresa não aparece em nenhum dos lados."""
        move = self._fatura('in_invoice')
        nfe = self._nfe(emitente_doc=CNPJ_FORNECEDOR,
                        destinatario_doc=CNPJ_CLIENTE)
        with self.assertRaises(UserError):
            move.gz_aplicar_nfe(nfe)

    def test_recusa_nota_emitida_pela_empresa_em_conta_a_pagar(self):
        """Lado invertido: sem esta checagem a contraparte inverteria."""
        move = self._fatura('in_invoice')
        nfe = self._nfe(emitente_doc=CNPJ_EMPRESA,
                        destinatario_doc=CNPJ_CLIENTE)
        with self.assertRaises(UserError):
            move.gz_aplicar_nfe(nfe)

    def test_recusa_nota_contra_a_empresa_em_fatura_de_cliente(self):
        move = self._fatura('out_invoice')
        nfe = self._nfe(emitente_doc=CNPJ_FORNECEDOR,
                        destinatario_doc=CNPJ_EMPRESA)
        with self.assertRaises(UserError):
            move.gz_aplicar_nfe(nfe)

    def test_empresa_sem_cnpj_avisa_mas_nao_bloqueia(self):
        """Bloquear puniria quem só não configurou a empresa."""
        self.company.vat = False
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe())
        self.assertTrue(res['sucesso'])
        self.assertTrue(res['avisos'], 'Deveria avisar sobre o CNPJ ausente.')

    def test_validar_false_pula_a_checagem(self):
        move = self._fatura('in_invoice')
        nfe = self._nfe(emitente_doc=CNPJ_FORNECEDOR,
                        destinatario_doc=CNPJ_CLIENTE)
        res = move.gz_aplicar_nfe(nfe, validar=False)
        self.assertTrue(res['sucesso'])

    # ── 2. Contrato do método ─────────────────────────────────────────

    def test_recusa_fatura_fora_de_rascunho(self):
        move = self._fatura('in_invoice')
        move.gz_aplicar_nfe(self._nfe())
        move.action_post()
        with self.assertRaises(UserError):
            move.gz_aplicar_nfe(self._nfe())

    def test_respeita_o_move_type_existente(self):
        """Quem abriu a fatura já escolheu entrada ou saída."""
        move = self._fatura('in_invoice')
        move.gz_aplicar_nfe(self._nfe())
        self.assertEqual(move.move_type, 'in_invoice')

    def test_partner_id_forcado_ignora_a_busca_por_cnpj(self):
        forcado = self.env['res.partner'].create({'name': 'Forçado Teste'})
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(), partner_id=forcado.id)
        self.assertEqual(move.partner_id, forcado)
        self.assertFalse(res['parceiro']['criado'])

    def test_partner_id_inexistente_levanta(self):
        move = self._fatura('in_invoice')
        with self.assertRaises(UserError):
            move.gz_aplicar_nfe(self._nfe(), partner_id=999999999)

    def test_reaplicar_nao_acumula_linhas(self):
        """Command.clear() no início: reimportar substitui, não soma."""
        move = self._fatura('in_invoice')
        move.gz_aplicar_nfe(self._nfe())
        n1 = len(move.invoice_line_ids)
        move.gz_aplicar_nfe(self._nfe())
        self.assertEqual(len(move.invoice_line_ids), n1)

    # ── 3. Duplicatas ─────────────────────────────────────────────────

    def test_sem_duplicatas_mantem_condicao_do_parceiro(self):
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(duplicatas=[]))
        self.assertFalse(res['vencimentos']['aplicado'])

    def test_duplicata_unica_define_o_vencimento(self):
        venc = self.hoje + timedelta(days=30)
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(duplicatas=[
            {'numero': '001', 'vencimento': venc, 'valor': 1000.0},
        ]))
        self.assertTrue(res['vencimentos']['aplicado'])
        self.assertEqual(move.invoice_date_due, venc)

    def test_tres_duplicatas_viram_tres_parcelas(self):
        dups = [
            {'numero': '001', 'vencimento': self.hoje + timedelta(days=30),
             'valor': 333.33},
            {'numero': '002', 'vencimento': self.hoje + timedelta(days=60),
             'valor': 333.33},
            {'numero': '003', 'vencimento': self.hoje + timedelta(days=90),
             'valor': 333.34},
        ]
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(valor=1000.0, duplicatas=dups))

        self.assertTrue(res['vencimentos']['aplicado'])
        parcelas = self._parcelas(move)
        self.assertEqual(len(parcelas), 3)
        self.assertAlmostEqual(
            sum(abs(p.balance) for p in parcelas), 1000.0, places=2,
            msg='A soma das parcelas deve fechar com o total da fatura.')

    def test_residuo_de_arredondamento_cai_na_ultima_parcela(self):
        """Três parcelas de 1/3 de 1000: a última absorve o centavo."""
        dups = [
            {'numero': str(i), 'vencimento': self.hoje + timedelta(days=30 * i),
             'valor': 1000.0 / 3}
            for i in (1, 2, 3)
        ]
        move = self._fatura('in_invoice')
        move.gz_aplicar_nfe(self._nfe(valor=1000.0, duplicatas=dups))
        parcelas = self._parcelas(move)
        soma = round(sum(abs(p.balance) for p in parcelas), 2)
        self.assertEqual(soma, 1000.0)

    # ══════════════════════════════════════════════════════════════════
    # Correções da auditoria 06/08/2026 (Fase 3) — N1, N2 e N3
    # ══════════════════════════════════════════════════════════════════

    def test_mesma_chave_nao_lanca_duas_vezes(self):
        """A checagem de duplicidade não é consultada por ``gz_aplicar_nfe``.

        ``gz_nfe_ja_lancada`` existe e é chamada só pelo wizard;
        ``_gz_checar_duplicidade`` é uma segunda implementação chamada só
        por ``nfe_lancar``. ``nfe_importar_em`` e
        ``gz.nfe.recebida.action_lancar`` não chamam nenhuma das duas.

        O correto é a proteção viver dentro de ``gz_aplicar_nfe``, para que
        todo chamador a herde sem precisar lembrar dela.
        """
        chave = '35' + '7' * 42
        primeira = self._fatura('in_invoice')
        primeira.gz_aplicar_nfe(self._nfe(chave=chave))
        primeira.action_post()

        segunda = self._fatura('in_invoice')
        with self.assertRaises(UserError):
            segunda.gz_aplicar_nfe(self._nfe(chave=chave))

    def test_divergencia_grande_fecha_via_linha_de_ajuste(self):
        """O total SEMPRE fecha com o vNF — por construção.

        ``_gz_linhas_da_nfe`` calcula a diferença entre a soma dos itens e o
        ``valor_nota`` e acrescenta uma linha de fechamento. Logo
        ``_gz_conferir_total`` praticamente não tem como falhar, e a
        preocupação real é outra: uma divergência grande entra como linha
        rotulada "Ajuste de arredondamento".

        Este teste fixa o comportamento atual. O EXPECTATIVA seguinte fixa o
        que falta.
        """
        move = self._fatura('in_invoice')
        nfe = self._nfe(valor=1000.0)
        nfe['totais']['valor_nota'] = 1500.0

        res = move.gz_aplicar_nfe(nfe)
        self.assertTrue(res['conferencia']['confere'])
        ajuste = move.invoice_line_ids.filtered(
            lambda l: 'Ajuste' in (l.name or ''))
        self.assertTrue(ajuste, 'Deveria haver linha de fechamento.')
        self.assertAlmostEqual(abs(ajuste.price_unit), 500.0, places=2)

    def test_ajuste_grande_gera_aviso_no_topo(self):
        """Meio milhar rotulado como arredondamento não é arredondamento.

        A linha de fechamento existe por um bom motivo: o total da fatura
        precisa bater com o vNF, que é o valor que vira título. Mas o rótulo
        "Ajuste de arredondamento" descreve centavos, e a mesma linha
        absorve em silêncio uma diferença de qualquer tamanho — imposto não
        mapeado, item faltando no XML, erro de parsing.

        Acima de um limiar (centavos), o resultado deveria trazer um aviso
        explícito, no mesmo lugar em que ``gz_validar_titularidade`` já
        deposita os seus.
        """
        move = self._fatura('in_invoice')
        nfe = self._nfe(valor=1000.0)
        nfe['totais']['valor_nota'] = 1500.0

        res = move.gz_aplicar_nfe(nfe)
        avisos = ' '.join(res.get('avisos') or [])
        self.assertIn(
            '500', avisos,
            'Diferença de R$ 500 absorvida sem aviso no resultado.')
        self.assertTrue(res['requer_conferencia'])

    def test_falha_nas_duplicatas_gera_aviso_no_topo(self):
        """Degradar para parcela única muda a carteira e precisa aparecer.

        Quando ``_gz_aplicar_duplicatas`` cai no ``except``, uma nota de três
        parcelas vira uma só, com o valor total e a data da primeira. Antes
        isso ficava como ``aplicado: False`` num dicionário aninhado, sob um
        ``sucesso: True``. Agora sobe para ``avisos`` e marca
        ``requer_conferencia``.
        """
        dups = [
            {'numero': '001', 'vencimento': self.hoje + timedelta(days=30),
             'valor': 500.0},
            {'numero': '002', 'vencimento': self.hoje + timedelta(days=60),
             'valor': 500.0},
        ]
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(valor=1000.0, duplicatas=dups))

        if not res['vencimentos'].get('aplicado'):
            self.assertTrue(
                res['requer_conferencia'],
                'Duplicatas não aplicadas sem marcar conferência.')
            self.assertTrue(
                any('parcela' in a.lower() for a in res['avisos']),
                'Nenhum aviso sobre as parcelas: %s' % res['avisos'])

    def test_conferencia_separa_gravacao_de_divergencia_com_xml(self):
        """As duas perguntas não podem compartilhar um único ``confere``.

        Duplicatas somando menos que o total da nota é situação real
        (imposto fora da cobrança). As parcelas seguem o total da fatura,
        que é o que vira título — a gravação está certa. O que existe é uma
        divergência com o XML, e ela merece sinal próprio.
        """
        dups = [
            {'numero': '001', 'vencimento': self.hoje + timedelta(days=30),
             'valor': 400.0},
            {'numero': '002', 'vencimento': self.hoje + timedelta(days=60),
             'valor': 400.0},
        ]
        move = self._fatura('in_invoice')
        res = move.gz_aplicar_nfe(self._nfe(valor=1000.0, duplicatas=dups))

        conf = res['vencimentos']['conferencia']
        self.assertTrue(conf['gravou_certo'],
                        'As parcelas foram gravadas como planejado.')
        self.assertFalse(conf['bate_com_xml'],
                         'E divergem do XML, que é outra pergunta.')
        self.assertAlmostEqual(conf['soma_gravada'], 1000.0, places=2)
        self.assertAlmostEqual(conf['soma_duplicatas_xml'], 800.0, places=2)
        self.assertTrue(res['requer_conferencia'])
