# -*- coding: utf-8 -*-
"""Importação pura (T2): OFX, CSV e anti-duplicidade em três níveis — sem banco.

Arquivos em ``tests/arquivos/`` (anonimizados):

* ``santander_20260911_0709.ofx`` / ``santander_20260911_1112.ofx`` —
  reprodução do caso de produção de 11/09/2026 (docstring de
  ``gz_mcp/models/mcp_banco.py::_gz_detectar_duplicadas``): mesma conta,
  mesmo período reexportado às 11h12; FITID = agência + conta + carimbo
  da EXPORTAÇÃO + sequência, então os catorze FITIDs mudam; treze
  transações já estavam na base; caixa e espaços do histórico mudam
  ("PIX ENVIADO     ORTHOPHYSIO" × "Pix Enviado Orthophysio"); oito
  lançamentos de 10/09. Estrutura SGML OFX 1.02 com CHARSET 1252, ACCTID
  com agência e conta grudadas — o que a suíte documenta do Santander.
* ``santander_20260915_0830.ofx`` — exportação parcialmente sobreposta.
* ``bb_generico_sgml.ofx``, ``itau_generico_sgml.ofx``,
  ``sicoob_generico_xml.ofx``, ``sicredi_generico_sgml_latin1.ofx`` —
  **genéricos**: só os códigos COMPE (001, 0341, 756, 748) são do banco;
  o layout é OFX padrão em variações que o parser precisa aguentar (SGML
  com e sem fechamento de elementos, tudo numa linha, XML 2.x com
  entidades, latin-1, vírgula decimal). Não afirmam particularidade de
  nenhum banco.
* ``santander_extrato_valor_unico.csv`` — preâmbulo AGENCIA/CONTA e
  títulos "Data;Histórico;Documento;Valor (R$);Saldo (R$)" como descrito
  em ``gz_financeiro_br/models/import_bank_statement.py``; latin-1.
* ``generico_debito_credito.csv`` — genérico, débito e crédito separados,
  vírgula como separador e ponto decimal.
"""
import importlib.util
import os
from datetime import date

from odoo.modules.module import get_module_path
from odoo.tests import tagged
from odoo.tests.common import BaseCase

from odoo.addons.gz_conciliacao.importacao import ErroImportacao, Transacao
from odoo.addons.gz_conciliacao.importacao import csv as gzc_csv
from odoo.addons.gz_conciliacao.importacao import dedupe, ofx

ARQUIVOS = os.path.join(os.path.dirname(__file__), 'arquivos')


def _ler(nome):
    with open(os.path.join(ARQUIVOS, nome), 'rb') as f:
        return f.read()


def _parser_antigo():
    """O ``ofx_parser`` do gz_mcp carregado pelo ARQUIVO (é puro).

    Importar ``odoo.addons.gz_mcp.models.ofx_parser`` executaria o
    ``__init__`` do gz_mcp (modelos, dependências) num banco onde ele não
    está instalado. Pelo caminho do arquivo não há efeito colateral.
    """
    caminho = get_module_path('gz_mcp', display_warning=False)
    if not caminho:
        return None
    arquivo = os.path.join(caminho, 'models', 'ofx_parser.py')
    if not os.path.isfile(arquivo):
        return None
    spec = importlib.util.spec_from_file_location('_gzc_ofx_parser_antigo', arquivo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _base(extrato):
    """Linhas "já gravadas" a partir de um extrato: (fitid, data, centavos, hist_norm, ref)."""
    return [(t.fitid, t.data, t.centavos, dedupe.normalizar_historico(t.historico), t.ordem)
            for t in extrato.transacoes]


@tagged('post_install', '-at_install')
class TestImportacaoPura(BaseCase):

    # ------------------------------------------------------------------
    # OFX: paridade com o parser antigo
    # ------------------------------------------------------------------
    def test_paridade_com_parser_antigo(self):
        """Nos arquivos que o antigo lê certo, o resultado é idêntico."""
        antigo = _parser_antigo()
        if antigo is None:
            self.skipTest('gz_mcp is not in the addons path')
        # O OFX dos testes do gz_mcp (vírgula decimal + milhar) e os Santander.
        amostra_gz_mcp = (
            "OFXHEADER:100\nDATA:OFXSGML\nCHARSET:1252\n\n"
            "<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL\n"
            "<BANKACCTFROM><BANKID>033<ACCTID>123456789</BANKACCTFROM>\n"
            "<BANKTRANLIST><DTSTART>20300301<DTEND>20300331\n"
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20300310<TRNAMT>-1.234,56\n"
            "<FITID>A1<MEMO>PAGTO TESTE</STMTTRN>\n"
            "</BANKTRANLIST><LEDGERBAL><BALAMT>10,00<DTASOF>20300331</LEDGERBAL>\n"
            "</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n")
        conteudos = {
            'gz_mcp': amostra_gz_mcp,
            'santander_0709': _ler('santander_20260911_0709.ofx'),
            'santander_1112': _ler('santander_20260911_1112.ofx'),
            'santander_0915': _ler('santander_20260915_0830.ofx'),
            'bb': _ler('bb_generico_sgml.ofx'),
            'itau': _ler('itau_generico_sgml.ofx'),
        }
        for nome, conteudo in conteudos.items():
            with self.subTest(arquivo=nome):
                velho = antigo.parse_ofx(conteudo)
                novo = ofx.como_dict_legado(ofx.parse_ofx(conteudo))
                self.assertEqual(novo['transacoes'], velho['transacoes'])
                self.assertEqual(novo['totais'], velho['totais'])
                for chave in ('banco', 'agencia', 'conta', 'tipo_conta', 'moeda',
                              'saldo_final', 'saldo_data'):
                    self.assertEqual(novo[chave], velho[chave], chave)

    def test_correcoes_sobre_o_parser_antigo(self):
        """O que o antigo errava e o novo acerta (falha contra o antigo)."""
        antigo = _parser_antigo()
        # 1) DTSTART/DTEND ficam DENTRO de <BANKTRANLIST>: o antigo nunca os lia.
        itau = ofx.parse_ofx(_ler('itau_generico_sgml.ofx'))
        self.assertEqual((itau.data_inicio, itau.data_fim), (date(2026, 9, 1), date(2026, 9, 30)))
        self.assertTrue(itau.periodo_declarado)
        # 2) Última <STMTTRN> sem fechamento e sem </BANKTRANLIST>: o antigo a perdia.
        sicredi = ofx.parse_ofx(_ler('sicredi_generico_sgml_latin1.ofx'))
        self.assertEqual([t.centavos for t in sicredi.transacoes], [-123456, 200000])
        # 3) Entidade XML no histórico.
        sicoob = ofx.parse_ofx(_ler('sicoob_generico_xml.ofx'))
        self.assertEqual(sicoob.transacoes[0].historico, 'CRÉD.PIX JOÃO & FILHOS')
        if antigo is not None:
            self.assertEqual(antigo.parse_ofx(_ler('itau_generico_sgml.ofx'))['data_fim'], '2026-09-04')
            self.assertEqual(antigo.parse_ofx(_ler('sicredi_generico_sgml_latin1.ofx'))['totais']['quantidade'], 1)

    # ------------------------------------------------------------------
    # OFX: cabeçalho, saldos, encodings, erros
    # ------------------------------------------------------------------
    def test_santander_cabecalho_e_ledgerbal(self):
        e = ofx.parse_ofx(_ler('santander_20260911_0709.ofx'))
        self.assertEqual(e.formato, 'ofx')
        self.assertEqual((e.banco, e.conta, e.tipo_conta, e.moeda),
                         ('033', '0001012345678', 'CHECKING', 'BRL'))
        self.assertEqual((e.data_inicio, e.data_fim), (date(2026, 9, 1), date(2026, 9, 10)))
        self.assertEqual(e.saldo_final_centavos, 1136306)
        self.assertEqual(e.saldo_data, date(2026, 9, 10))
        self.assertIsNone(e.saldo_disponivel_centavos)
        self.assertEqual(len(e.transacoes), 13)
        self.assertEqual(sum(1 for t in e.transacoes if t.data == date(2026, 9, 10)), 8)
        self.assertEqual(e.totais['liquido_centavos'], 136306)
        self.assertEqual(e.saldo_inicial_calculado_centavos, 1000000)
        primeira = e.transacoes[0]
        self.assertIsInstance(primeira, Transacao)
        self.assertEqual((primeira.fitid, primeira.centavos, primeira.documento, primeira.tipo),
                         ('0001012345678202609110709051', -125000, '000101', 'DEBIT'))
        self.assertTrue(all(t.fitid.startswith('000101234567820260911070905') for t in e.transacoes))

    def test_avail_bal_branch_e_encodings(self):
        bb = ofx.parse_ofx(_ler('bb_generico_sgml.ofx'))
        self.assertEqual((bb.banco, bb.agencia, bb.conta), ('001', '1234-5', '98765-4'))
        self.assertEqual(bb.saldo_disponivel_centavos, 513455)
        self.assertEqual(bb.saldo_disponivel_data, date(2026, 9, 30))
        self.assertEqual(bb.transacoes[-1].historico, 'Tarifa Pacote de Serviços')  # cp1252
        self.assertEqual(bb.encoding, 'cp1252')
        sicredi = ofx.parse_ofx(_ler('sicredi_generico_sgml_latin1.ofx'))
        self.assertEqual(sicredi.transacoes[0].historico, 'PAGTO TÍTULO CONSÓRCIO')
        self.assertEqual(sicredi.saldo_final_centavos, 76544)       # "765,44"
        sicoob = ofx.parse_ofx(_ler('sicoob_generico_xml.ofx'))
        self.assertEqual(sicoob.encoding, 'utf-8')
        self.assertEqual((sicoob.banco, sicoob.agencia, sicoob.conta), ('756', '3069', '123456-7'))
        self.assertEqual((sicoob.saldo_final_centavos, sicoob.saldo_disponivel_centavos), (77000, 70000))
        self.assertEqual(sicoob.transacoes[1].historico, 'DÉB.CONV.ÁGUA')
        # str também é aceito
        self.assertEqual(len(ofx.parse_ofx(_ler('itau_generico_sgml.ofx').decode('ascii')).transacoes), 3)

    def test_itau_name_e_memo_concatenados(self):
        e = ofx.parse_ofx(_ler('itau_generico_sgml.ofx'))
        self.assertEqual(e.transacoes[0].historico, 'FORNECEDOR XYZ LTDA - SISPAG FORNECEDORES')
        self.assertEqual(e.transacoes[0].contraparte, 'FORNECEDOR XYZ LTDA')
        # NAME contido no MEMO não duplica
        self.assertEqual(e.transacoes[1].historico, 'TED 341.1234 CLIENTE ABC')

    def test_ofx_sem_ledgerbal_devolve_none_e_avisa(self):
        texto = ("<OFX><BANKTRANLIST><STMTTRN><DTPOSTED>20260901<TRNAMT>10.00<FITID>X"
                 "</STMTTRN></BANKTRANLIST></OFX>")
        e = ofx.parse_ofx(texto)
        self.assertIsNone(e.saldo_final_centavos)
        self.assertIsNone(e.saldo_inicial_calculado_centavos)
        self.assertTrue(any('LEDGERBAL' in a for a in e.avisos))
        self.assertFalse(e.periodo_declarado)

    def test_ofx_erros_legiveis(self):
        with self.assertRaises(ErroImportacao) as cm:
            ofx.parse_ofx(b'isto nao e um ofx')
        self.assertEqual(cm.exception.codigo, 'not_ofx')
        with self.assertRaises(ofx.OFXParseError) as cm:
            ofx.parse_ofx('<OFX><BANKTRANLIST></BANKTRANLIST></OFX>')
        self.assertEqual(cm.exception.codigo, 'no_transactions')
        # Valor ilegível: o antigo gravava 0,00 calado.
        with self.assertRaises(ofx.OFXParseError) as cm:
            ofx.parse_ofx('<OFX><STMTTRN><DTPOSTED>20260901<TRNAMT>12,3x<FITID>F9</STMTTRN></OFX>')
        self.assertEqual(cm.exception.codigo, 'invalid_amount')
        self.assertEqual(cm.exception.params['fitid'], 'F9')
        with self.assertRaises(ofx.OFXParseError) as cm:
            ofx.parse_ofx('<OFX><STMTTRN><DTPOSTED>20261340<TRNAMT>1.00</STMTTRN></OFX>')
        self.assertEqual(cm.exception.codigo, 'invalid_date')
        duas = ('<OFX><BANKACCTFROM><ACCTID>111</BANKACCTFROM><BANKTRANLIST><STMTTRN>'
                '<DTPOSTED>20260901<TRNAMT>1.00</STMTTRN></BANKTRANLIST>'
                '<BANKACCTFROM><ACCTID>222</BANKACCTFROM><BANKTRANLIST><STMTTRN>'
                '<DTPOSTED>20260901<TRNAMT>1.00</STMTTRN></BANKTRANLIST></OFX>')
        with self.assertRaises(ofx.OFXParseError) as cm:
            ofx.parse_ofx(duas)
        self.assertEqual(cm.exception.codigo, 'multiple_accounts')

    def test_centavos_e_datas(self):
        casos = {'-1.234,56': -123456, '1,234.56': 123456, '1234,5': 123450, '-12.50': -1250,
                 '1.234.567': 123456700, '+7.00': 700, '0.005': 1, '': None, 'abc': None}
        for bruto, esperado in casos.items():
            with self.subTest(bruto=bruto):
                self.assertEqual(ofx.para_centavos(bruto), esperado)
        self.assertEqual(ofx.para_data('20260910120000[-3:BRT]'), date(2026, 9, 10))
        self.assertEqual(ofx.para_data('20260910'), date(2026, 9, 10))
        self.assertIsNone(ofx.para_data('2026091'))
        self.assertIsNone(ofx.para_data('20260231'))

    # ------------------------------------------------------------------
    # Anti-duplicidade
    # ------------------------------------------------------------------
    def test_caso_real_11_09_2026(self):
        """Base com a exportação das 07h09; reexportação das 11h12 com 14 FITIDs novos.

        Esperado: 13 iguais por chave, 1 nova. O critério só-FITID (que a
        prévia antiga usava) anunciava 14 novas e duplicaria o extrato.
        """
        manha = ofx.parse_ofx(_ler('santander_20260911_0709.ofx'))
        reexp = ofx.parse_ofx(_ler('santander_20260911_1112.ofx'))
        fitids_base = {t.fitid for t in manha.transacoes}
        self.assertFalse(fitids_base & {t.fitid for t in reexp.transacoes})
        so_fitid = [t for t in reexp.transacoes if t.fitid not in fitids_base]
        self.assertEqual(len(so_fitid), 14)  # o defeito de produção

        r = dedupe.classificar(reexp.transacoes, _base(manha))
        self.assertEqual(r.contagens, {'arquivo': 14, 'novas': 1, 'dup_fitid': 0, 'dup_chave': 13})
        nova = r.novas[0].transacao
        self.assertEqual((nova.data, nova.centavos), (date(2026, 9, 11), -64000))
        self.assertFalse(r.novas[0].possivel_duplicata)
        # Os dois PIX de 50 de 10/09 casam com os DOIS da base (contagem), com
        # textos de caixa diferente.
        pix = [i for i in r.dup_chave if i.transacao.centavos == -5000]
        self.assertEqual(len(pix), 2)
        self.assertEqual(len({i.existente.ref for i in pix}), 2)
        self.assertEqual(pix[0].transacao.historico, 'Pix Enviado Orthophysio')
        self.assertEqual(pix[0].existente.historico_norm, 'PIX ENVIADO ORTHOPHYSIO')

    def test_reexportacao_santander_sem_novidade_zero_novas(self):
        manha = ofx.parse_ofx(_ler('santander_20260911_0709.ofx'))
        texto = _ler('santander_20260911_0709.ofx').decode('ascii')
        reexportado = texto.replace('20260911070905', '20260911153322').replace(
            'PIX ENVIADO     ORTHOPHYSIO', 'Pix Enviado ORTHOPHYSIO')
        self.assertNotEqual(dedupe.sha256_arquivo(texto), dedupe.sha256_arquivo(reexportado))
        r = dedupe.classificar(ofx.parse_ofx(reexportado).transacoes, _base(manha))
        self.assertEqual(r.contagens, {'arquivo': 13, 'novas': 0, 'dup_fitid': 0, 'dup_chave': 13})

    def test_mesmo_arquivo_duas_vezes(self):
        """Nível 1 (sha256 igual) e, se passasse, nível 2 (FITID) pega tudo."""
        bruto = _ler('bb_generico_sgml.ofx')
        self.assertEqual(dedupe.sha256_arquivo(bruto), dedupe.sha256_arquivo(_ler('bb_generico_sgml.ofx')))
        self.assertEqual(len(dedupe.sha256_arquivo(bruto)), 64)
        e = ofx.parse_ofx(bruto)
        r = dedupe.classificar(e.transacoes, _base(e))
        self.assertEqual(r.contagens, {'arquivo': 3, 'novas': 0, 'dup_fitid': 3, 'dup_chave': 0})
        self.assertTrue(all(i.motivo == 'fitid' for i in r.dup_fitid))

    def test_arquivo_parcialmente_sobreposto(self):
        """Base = 07h09 + a nova de 11/09; arquivo de 15/09 cobre 08/09–15/09."""
        manha = ofx.parse_ofx(_ler('santander_20260911_0709.ofx'))
        reexp = ofx.parse_ofx(_ler('santander_20260911_1112.ofx'))
        base = _base(manha)
        primeira = dedupe.classificar(reexp.transacoes, base)
        base += [(i.transacao.fitid, i.transacao.data, i.transacao.centavos,
                  dedupe.normalizar_historico(i.transacao.historico), 'nova-1112')
                 for i in primeira.novas]
        quinze = ofx.parse_ofx(_ler('santander_20260915_0830.ofx'))
        r = dedupe.classificar(quinze.transacoes, base)
        self.assertEqual(r.contagens, {'arquivo': 13, 'novas': 3, 'dup_fitid': 0, 'dup_chave': 10})
        self.assertEqual(sorted((i.transacao.data, i.transacao.centavos) for i in r.novas),
                         [(date(2026, 9, 12), 210000), (date(2026, 9, 15), -8990),
                          (date(2026, 9, 15), -5000)])

    def test_dois_pix_iguais_no_dia_um_ja_na_base(self):
        dia = date(2026, 9, 10)
        arquivo = [Transacao(0, dia, -5000, 'PIX ENVIADO ORTHOPHYSIO', fitid='A'),
                   Transacao(1, dia, -5000, 'PIX ENVIADO ORTHOPHYSIO', fitid='B')]
        base = [('Z', dia, -5000, 'PIX ENVIADO ORTHOPHYSIO')]
        r = dedupe.classificar(arquivo, base)
        self.assertEqual(r.contagens, {'arquivo': 2, 'novas': 1, 'dup_fitid': 0, 'dup_chave': 1})
        self.assertFalse(r.novas[0].possivel_duplicata)
        # Base com os dois → 0; base vazia → 2.
        self.assertEqual(dedupe.classificar(arquivo, base * 2).contagens['novas'], 0)
        self.assertEqual(dedupe.classificar(arquivo, []).contagens['novas'], 2)

    def test_fitid_consome_o_existente(self):
        """O existente casado por FITID não pode casar de novo por chave."""
        dia = date(2026, 9, 10)
        arquivo = [Transacao(0, dia, 1000, 'TED X', fitid='F1'),
                   Transacao(1, dia, 1000, 'TED Y', fitid='')]
        r = dedupe.classificar(arquivo, [('F1', dia, 1000, 'TED X', 77)])
        self.assertEqual([i.motivo for i in r.dup_fitid], ['fitid'])
        self.assertEqual(r.dup_fitid[0].existente.ref, 77)
        self.assertEqual(len(r.novas), 1)
        self.assertEqual(r.novas[0].indice, 1)
        self.assertTrue(r.novas[0].possivel_duplicata)   # mesma data/valor, texto diferente

    def test_fitid_repetido_no_proprio_arquivo(self):
        dia = date(2026, 9, 10)
        arquivo = [Transacao(0, dia, 1000, 'A', fitid='F1'), Transacao(1, dia, 2000, 'B', fitid='F1')]
        r = dedupe.classificar(arquivo, [])
        self.assertEqual(len(r.novas), 1)
        self.assertEqual(r.dup_fitid[0].motivo, 'fitid_repetido_no_arquivo')

    def test_possivel_duplicata_e_historico_opcional(self):
        dia = date(2026, 9, 10)
        arquivo = [Transacao(0, dia, -9990, 'Pagamento Fornecedor A'),
                   Transacao(1, dia, -9990, 'Pagamento Fornecedor B')]
        base = [('', dia, -9990, dedupe.normalizar_historico('PAGAMENTO FORNECEDOR A'))]
        r = dedupe.classificar(arquivo, base)
        # Pareia o de MESMO texto; o outro entra, marcado como possível duplicata.
        self.assertEqual(r.dup_chave[0].indice, 0)
        self.assertEqual(r.novas[0].indice, 1)
        self.assertTrue(r.novas[0].possivel_duplicata)
        # Com histórico na chave, só o de texto igual é duplicata (mesmo resultado
        # aqui) — e um texto só com caixa/espaço diferente continua igual.
        r2 = dedupe.classificar(arquivo, base, usar_historico=True)
        self.assertEqual((r2.contagens['novas'], r2.contagens['dup_chave']), (1, 1))
        r3 = dedupe.classificar([Transacao(0, dia, -9990, 'pagamento   fornecedor a')], base,
                                usar_historico=True)
        self.assertEqual(r3.contagens['dup_chave'], 1)
        r4 = dedupe.classificar([Transacao(0, dia, -9990, 'Outro texto')], base, usar_historico=True)
        self.assertEqual(r4.contagens['novas'], 1)
        self.assertTrue(r4.novas[0].possivel_duplicata)

    def test_classificar_deterministico_e_particao(self):
        reexp = ofx.parse_ofx(_ler('santander_20260911_1112.ofx'))
        base = _base(ofx.parse_ofx(_ler('santander_20260911_0709.ofx')))
        a = dedupe.classificar(reexp.transacoes, base)
        b = dedupe.classificar(reexp.transacoes, list(base))
        self.assertEqual(a, b)
        indices = sorted(i.indice for i in a.novas + a.dup_fitid + a.dup_chave)
        self.assertEqual(indices, list(range(len(reexp.transacoes))))

    def test_entradas_legadas_e_existente_dict(self):
        """Dict do parser antigo (id_unico/valor em reais/descricao) e datas ISO."""
        arquivo = [{'id_unico': '', 'data': '2026-09-10', 'valor': -0.29, 'descricao': 'IOF'}]
        base = [{'fitid': None, 'data': '2026-09-10', 'centavos': -29, 'historico_norm': 'IOF'}]
        r = dedupe.classificar(arquivo, base)
        self.assertEqual(r.contagens['dup_chave'], 1)
        self.assertEqual(r.dup_chave[0].existente.data, date(2026, 9, 10))
        with self.assertRaises(ValueError):
            dedupe.classificar(arquivo, [('x', '2026-09-10', 1)])

    def test_normalizar_historico(self):
        self.assertEqual(dedupe.normalizar_historico('PIX ENVIADO     ORTHOPHYSIO'),
                         dedupe.normalizar_historico('Pix Enviado Orthophysio'))
        self.assertEqual(dedupe.normalizar_historico('Crédito-Conv. ÁGUA/Luz'), 'CREDITO CONV AGUA LUZ')
        self.assertEqual(dedupe.normalizar_historico(None), '')

    # ------------------------------------------------------------------
    # CSV
    # ------------------------------------------------------------------
    def test_csv_santander_valor_unico(self):
        e = gzc_csv.parse_csv(_ler('santander_extrato_valor_unico.csv'))
        self.assertEqual(e.formato, 'csv')
        self.assertEqual(e.erros, ())
        self.assertEqual((e.agencia, e.conta), ('0001', '012345678'))
        self.assertEqual([t.centavos for t in e.transacoes], [-125000, 340000, -8990, -5000, -5000])
        self.assertEqual(e.transacoes[2].historico, 'TARIFA MENSALIDADE PACOTE SERVIÇOS')  # latin-1
        self.assertEqual(e.transacoes[0].linha, 5)          # linha física no arquivo
        self.assertEqual(e.transacoes[0].documento, '000101')
        self.assertTrue(any('balance' in a for a in e.avisos))  # SALDO ANTERIOR ignorado
        m = e.mapeamento
        self.assertEqual((m['separador'], m['decimal'], m['formato_data'], m['linhas_cabecalho']),
                         (';', ',', '%d/%m/%Y', 3))
        self.assertEqual((m['data'], m['historico'], m['valor'], m['documento']),
                         ('Data', 'Histórico', 'Valor (R$)', 'Documento'))
        # O mapeamento devolvido reaplica e dá o mesmo resultado.
        self.assertEqual(gzc_csv.parse_csv(_ler('santander_extrato_valor_unico.csv'), m).transacoes,
                         e.transacoes)

    def test_csv_debito_credito_separados(self):
        e = gzc_csv.parse_csv(_ler('generico_debito_credito.csv'))
        self.assertEqual(e.erros, ())
        self.assertEqual([(t.data, t.centavos) for t in e.transacoes],
                         [(date(2026, 9, 2), 150000), (date(2026, 9, 5), -32045),
                          (date(2026, 9, 30), -4500)])
        self.assertEqual(e.transacoes[0].historico, 'Pix recebido, Fulano')   # vírgula entre aspas
        self.assertEqual((e.mapeamento['separador'], e.mapeamento['decimal']), (',', '.'))
        self.assertNotIn('valor', e.mapeamento)

    def test_csv_mapeamento_por_indice_sem_titulos(self):
        texto = '10/09/2026|PIX ENVIADO X|-50,00\n11/09/2026|TED|1.234,56\n'
        e = gzc_csv.parse_csv(texto, {'data': 0, 'historico': 1, 'valor': 2,
                                      'separador': '|', 'linhas_cabecalho': 0})
        self.assertEqual([t.centavos for t in e.transacoes], [-5000, 123456])
        self.assertEqual(e.transacoes[1].linha, 2)

    def test_csv_erros_por_linha(self):
        texto = ('Data;Histórico;Valor\n'
                 '10/09/2026;OK;-50,00\n'
                 '31/02/2026;DATA RUIM;10,00\n'
                 '11/09/2026;VALOR RUIM;12,3x\n'
                 '12/09/2026;SEM VALOR;\n'
                 '13/09/2026;CURTA\n')
        e = gzc_csv.parse_csv(texto)
        self.assertEqual(len(e.transacoes), 1)
        self.assertEqual([(x.linha, x.codigo) for x in e.erros],
                         [(3, 'csv_invalid_date'), (4, 'csv_invalid_amount'),
                          (5, 'csv_missing_amount'), (6, 'csv_too_few_columns')])
        self.assertEqual(e.erros[0].coluna, 'Data')
        self.assertIn('Line 3', str(e.erros[0]))

    def test_csv_decimal_errado_nao_vira_valor_errado(self):
        """'1.234' lido com decimal '.' teria 3 casas: erro, nunca R$ 1,23."""
        texto = 'Data;Histórico;Valor\n10/09/2026;X;1.234\n'
        e = gzc_csv.parse_csv(texto, {'decimal': '.'})
        self.assertEqual(e.transacoes, ())
        self.assertEqual(e.erros[0].codigo, 'csv_invalid_amount')
        # Detecção automática: sem centavos com ponto, assume vírgula (BR) → 1234,00.
        self.assertEqual(gzc_csv.parse_csv(texto).transacoes[0].centavos, 123400)

    def test_csv_debito_e_credito_na_mesma_linha(self):
        texto = 'Data;Histórico;Débito;Crédito\n10/09/2026;X;10,00;5,00\n11/09/2026;Y;0,00;5,00\n'
        e = gzc_csv.parse_csv(texto)
        self.assertEqual([x.codigo for x in e.erros], ['csv_debit_and_credit'])
        self.assertEqual([t.centavos for t in e.transacoes], [500])

    def test_csv_mapeamento_invalido_recusa(self):
        texto = 'Data;Histórico;Valor\n10/09/2026;X;1,00\n'
        with self.assertRaises(gzc_csv.ErroCSV) as cm:
            gzc_csv.parse_csv(texto, {'valor': 'Montante'})
        self.assertEqual(cm.exception.codigo, 'csv_column_missing')
        with self.assertRaises(gzc_csv.ErroCSV) as cm:
            gzc_csv.parse_csv('Data;Histórico\n10/09/2026;X\n')
        self.assertEqual(cm.exception.codigo, 'csv_mapping_incomplete')
        with self.assertRaises(gzc_csv.ErroCSV) as cm:
            gzc_csv.parse_csv('a;b;c\n1;2;3\n')
        self.assertEqual(cm.exception.codigo, 'csv_header_not_found')
        with self.assertRaises(gzc_csv.ErroCSV):
            gzc_csv.parse_csv(b'\n\n')

    def test_csv_contra_base_vinda_de_ofx(self):
        """Mesma conta em CSV e OFX: sem FITID, a chave composta resolve."""
        base = _base(ofx.parse_ofx(_ler('santander_20260911_0709.ofx')))
        e = gzc_csv.parse_csv(_ler('santander_extrato_valor_unico.csv'))
        r = dedupe.classificar(e.transacoes, base)
        self.assertEqual(r.contagens, {'arquivo': 5, 'novas': 0, 'dup_fitid': 0, 'dup_chave': 5})
