# -*- coding: utf-8 -*-
"""T12 — the six tours of the Reconcile screen against the real ``gzc.api`` (decisao_admin §5 T12).

Each tour runs in headless Chrome on data built here in Python (two of the five
companies carry the scenario; the five exist, with their short codes) and the
test checks the accounting result afterwards. The number of user interactions
of each flow is fixed by the tour steps (one step = one interaction) and
compared with the targets of §6 item 7 / UI-X U2–U6:

=====  ==========================================  =====  ======
Tour   Flow                                        Goal   Steps
=====  ==========================================  =====  ======
1      Enter confirms a Ready line                  1      1
2      Batch of Ready lines                         —      3
3      1:N with a difference                        ≤6     6
4      Transfer between companies with its pair    ≤2     2
5      Rule from the line                           —      4
6      Keyboard-only session (import → 20 lines     100%   43
       → 1 rule → undo 1)                                 (GZC_INTERACOES in the log)
7      Check with an account change (usual          ≤3     2
       category chip, Enter)
8      100 lines: 70 Ready (batch) + 20 Check       ≤12    54
       (Enter) + 10 Attention (E, Space, Enter)     min    (GZC_BENCH in the log)
=====  ==========================================  =====  ======

Tour 8 is the end-to-end benchmark of rubric §6 item 7: it logs the interactions and the
machine time measured in the browser (``GZC_BENCH``), and the test logs the server-side wall
time and the estimated human time (``SEGUNDOS_POR_INTERACAO`` per interaction + the machine
time). The target is 12 minutes of human work for 100 lines.
"""
import logging
import time
from pathlib import Path

from odoo import Command
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_conciliacao.services import sugestoes

from .test_aplicador import AplicadorCommon

_logger = logging.getLogger(__name__)

ARQUIVOS = Path(__file__).resolve().parent / 'arquivos'
#: Conservative time of one human interaction (read the line, decide, press/click), seconds.
SEGUNDOS_POR_INTERACAO = 5
#: Interactions of tour 8 (see the table above): 3 + 1 + 20×1 + 10×3.
INTERACOES_TOUR_8 = 54
#: Suppliers of tour 8 with two bills of the same amount each (Attention).
FORNECEDORES_100 = ('Gateway Motors', 'Truxton Properties', 'Wayne Logistics', 'Stark Tooling',
                    'Acme Rockets', 'Umbrella Pharma', 'Initech Systems', 'Hooli Cloud',
                    'Globex Energy', 'Soylent Foods')


def cnpj_valido(numero):
    """A valid, formatted CNPJ built from an integer (12 digits + the two check digits)."""
    base = [int(c) for c in '%08d0001' % numero]
    for pesos in ((5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2), (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)):
        resto = sum(d * p for d, p in zip(base, pesos)) % 11
        base.append(0 if resto < 2 else 11 - resto)
    t = ''.join(map(str, base))
    return '%s.%s.%s/%s-%s' % (t[:2], t[2:5], t[5:8], t[8:12], t[12:])
#: OFX of the keyboard-only session (tour 6): 20 mixed lines of September 2026.
OFX_SESSAO = ARQUIVOS / 't12_sessao_teclado.ofx'
SIGLAS = {'A': 'FOR', 'B': 'MFU', 'C': 'IMB', 'D': 'ICA', 'E': 'GPR'}
CNPJ_B = '86.533.346/0001-70'
#: Customers of the session file: (name, CNPJ, amount) — receivables matched by tax ID.
CLIENTES = (
    ('Clinica Alfa', '11.222.333/0001-81', 1250.00),
    ('Clinica Beta', '04.252.011/0001-10', 980.40),
    ('Clinica Gama', '33.000.167/0001-01', 2310.00),
    ('Clinica Delta', '60.701.190/0001-04', 455.90),
    ('Clinica Epsilon', '00.360.305/0001-04', 1780.00),
    ('Clinica Zeta', '07.526.557/0001-00', 620.00),
    ('Clinica Eta', '61.186.888/0001-93', 3150.75),
    ('Clinica Teta', '02.558.157/0001-62', 845.00),
    ('Clinica Iota', '76.535.764/0001-43', 1999.90),
    ('Clinica Kapa', '47.508.411/0001-56', 512.30),
)


class GzcTourCommon(AplicadorCommon, HttpCase):
    """Two companies with the difference accounts and the A↔B pair (AplicadorCommon),
    plus the short codes of the five companies (V16) and helpers for open items."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for sigla, codigo in SIGLAS.items():
            cls.empresas[sigla].sudo().gzc_sigla = codigo
        cls.journal = cls.dados['A']['default_journal_bank']
        cls.journal_b = cls.dados['B']['default_journal_bank']
        cls.env.user.write({'company_ids': [Command.link(c.id) for c in cls.todas_empresas]})

    # ------------------------------------------------------------ data
    @classmethod
    def novo_parceiro(cls, nome, vat=False):
        return cls.env['res.partner'].sudo().create({'name': nome, 'vat': vat, 'company_id': False})

    @classmethod
    def titulo_de(cls, valor, parceiro, tipo='receber', sigla='A', vencimento='2026-09-10'):
        return cls.titulo(valor, tipo=tipo, sigla=sigla, parceiro=parceiro, vencimento=vencimento)

    def recalcular(self, *linhas):
        alvo = self.env['account.bank.statement.line'].browse([l.id for l in linhas])
        sugestoes.recalcular(self.env, linhas=alvo)
        alvo.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])
        return alvo

    def exibicao(self, linha):
        linha.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])
        return linha.gzc_sugestao_id.exibicao or 'sem'

    def abrir(self, tour, journal=None, siglas=('A',), **kwargs):
        cids = '-'.join(str(self.empresas[s].id) for s in siglas)
        url = '/odoo/action-gz_conciliacao.conciliar'
        self.start_tour(url, tour, login=self.env.user.login, cookies={'cids': cids},
                        timeout=240, **kwargs)


@tagged('post_install', '-at_install', 'gzc_tours')
class TestTours(GzcTourCommon):

    # ---------------------------------------------------------------- 1
    def test_tour_1_enter_confirma_pronto(self):
        """U2: a Ready line is reconciled with ONE interaction (Enter), no modal."""
        alfa = self.novo_parceiro('Clinica Alfa', CLIENTES[0][1])
        beta = self.novo_parceiro('Clinica Beta', CLIENTES[1][1])
        self.titulo_de(250.0, alfa, vencimento='2026-09-05')
        self.titulo_de(980.40, beta, vencimento='2026-09-06')
        l1 = self.criar_linha('A', 250.0, '2026-09-05', 'PIX RECEBIDO %s CLINICA ALFA' % CLIENTES[0][1])
        sem = self.criar_linha('A', -12.0, '2026-09-05', 'PIX ENV QUALQUER COISA 778')
        l2 = self.criar_linha('A', 980.40, '2026-09-06', 'PIX RECEBIDO %s CLINICA BETA' % CLIENTES[1][1])
        self.recalcular(l1, sem, l2)
        self.assertEqual([self.exibicao(l) for l in (l1, sem, l2)], ['pronto', 'sem', 'pronto'])
        self.abrir('gzc_tour_1_enter_pronto')
        l1.invalidate_recordset()
        self.assertTrue(l1.is_reconciled)
        self.assertEqual(l1.gzc_estado, 'conciliada')
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', l1.id)])
        self.assertEqual((decisao.canal, decisao.exibicao, decisao.resultado), ('ui', 'pronto', 'aceitou'))
        self.assertFalse(l2.is_reconciled, "one Enter, one line")

    # ---------------------------------------------------------------- 2
    def test_tour_2_lote_prontos(self):
        """Batch of Ready lines: Ready tab → "Confirm all" → confirmation dialog (3 steps)."""
        linhas = []
        for indice, (nome, cnpj, valor) in enumerate(CLIENTES[:3]):
            parceiro = self.novo_parceiro(nome, cnpj)
            data = '2026-09-%02d' % (5 + indice)
            self.titulo_de(valor, parceiro, vencimento=data)
            linhas.append(self.criar_linha('A', valor, data, 'TED RECEBIDA %s %s' % (cnpj, nome.upper())))
        outra = self.criar_linha('A', -33.0, '2026-09-05', 'PIX ENV SEM NADA 1')
        self.recalcular(*linhas, outra)
        self.assertEqual([self.exibicao(l) for l in linhas], ['pronto'] * 3)
        self.abrir('gzc_tour_2_lote_prontos')
        for linha in linhas:
            linha.invalidate_recordset()
            self.assertTrue(linha.is_reconciled)
        lotes = self.env['gzc.decisao'].search([('statement_line_id', 'in', [l.id for l in linhas])])
        self.assertEqual(set(lotes.mapped('canal')), {'lote'})
        self.assertEqual(len(lotes.lote_id), 1)
        outra.invalidate_recordset()
        self.assertFalse(outra.is_reconciled)

    # ---------------------------------------------------------------- 3
    def test_tour_3_um_para_n_com_diferenca(self):
        """U4: 1:N with a bank fee difference — F, mark 2 items, D, choose, Enter (6)."""
        # 20.00 on 2,480.00 is immaterial for this company (both limits), so the fee
        # can be written off without a Manager justification.
        self.empresas['A'].sudo().write({'gzc_dif_abs': 50.0, 'gzc_dif_pct': 1.0})
        fulano = self.novo_parceiro('Clinica Fulano')
        t1 = self.titulo_de(1500.0, fulano, vencimento='2026-08-20')
        t2 = self.titulo_de(1000.0, fulano, vencimento='2026-08-28')
        linha = self.criar_linha('A', 2480.0, '2026-09-08', 'TED REC CLIENTE 0099')
        self.recalcular(linha)
        self.abrir('gzc_tour_3_um_para_n')
        linha.invalidate_recordset()
        self.assertTrue(linha.is_reconciled)
        self.assertTrue(t1.reconciled and t2.reconciled)
        contas_dif = self.env['account.account'].browse(
            [c.id for c in self.contas['A'].values()])
        diferenca = linha.move_id.line_ids.filtered(lambda l: l.account_id in contas_dif)
        self.assertAlmostEqual(abs(diferenca.balance), 20.0, 2)
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        self.assertEqual(decisao.canal, 'ui')

    # ---------------------------------------------------------------- 4
    def test_tour_4_transferencia_entre_empresas(self):
        """U5: transfer FOR → MFU with its pair found — 3, Enter (2), never Ready (V9)."""
        B = self.empresas['B']
        B.sudo().vat = CNPJ_B
        la = self.criar_linha('A', -20000.0, '2026-09-06', 'TED ENV %s' % CNPJ_B.replace('.', '')
                              .replace('/', '').replace('-', ''))
        lb = self.criar_linha('B', 20000.0, '2026-09-06', 'TED REC FORTALEZA ODONTO')
        self.recalcular(la)
        self.assertEqual(la.gzc_sugestao_id.acao, 'intercompany')
        self.assertEqual(self.exibicao(la), 'confira', "intercompany is never Ready (V9)")
        self.abrir('gzc_tour_4_entre_empresas', siglas=('A', 'B'))
        la.invalidate_recordset()
        lb.invalidate_recordset()
        self.assertEqual((la.gzc_estado, lb.gzc_estado), ('conciliada', 'conciliada'))
        self.assertEqual(la.gzc_linha_par_id, lb)
        mutuo = la.move_id.line_ids.filtered(lambda l: l.account_id == self.contas['A']['mutuo'])
        self.assertAlmostEqual(mutuo.balance, 20000.0, 2)

    # ---------------------------------------------------------------- 5
    def test_tour_5_regra_da_linha(self):
        """Rule from the line: R, type the account, pick it, Ctrl+Enter (4); preview mandatory."""
        linha = self.criar_linha('A', -59.55, '2026-09-05', 'TARIFA PACOTE SERVICOS 09/2026')
        outra = self.criar_linha('A', -61.20, '2026-09-20', 'TARIFA PACOTE SERVICOS 10/2026')
        self.recalcular(linha, outra)
        self.assertEqual(self.exibicao(linha), 'sem')
        self.abrir('gzc_tour_5_regra')
        regra = self.env['account.reconcile.model'].search(
            [('company_id', '=', self.empresas['A'].id), ('gzc_chave', '!=', False)])
        self.assertEqual(len(regra), 1)
        self.assertEqual((regra.match_label, regra.match_label_param, regra.trigger),
                         ('contains', 'TARIFA PACOTE SERVICOS', 'manual'))
        self.assertEqual(regra.line_ids.account_id, self.contas['A']['tarifa'])
        outra.invalidate_recordset(['gzc_sugestao_id', 'gzc_sugestao_ids'])
        self.assertEqual(outra.gzc_sugestao_id.regra_id, regra, "applied to the pending lines")

    # ---------------------------------------------------------------- 6
    def test_tour_6_sessao_so_teclado(self):
        """U6: import the OFX → reconcile 20 mixed lines → 1 rule → undo 1, keyboard only."""
        for dia, (nome, cnpj, valor) in enumerate(CLIENTES, 1):
            self.titulo_de(valor, self.novo_parceiro(nome, cnpj), vencimento='2026-09-%02d' % dia)
        gateway = self.novo_parceiro('Gateway Motors')
        self.titulo_de(411.35, gateway, tipo='pagar', vencimento='2026-09-12')
        self.titulo_de(411.35, gateway, tipo='pagar', vencimento='2026-10-10')
        self.journal.bank_acc_number = '0001012345678'
        # The file of tests/arquivos is handed to the browser through an attachment
        # (a tour cannot read the server disk); the tour "chooses" it in the file input.
        self.env['ir.attachment'].create({
            'name': OFX_SESSAO.name, 'raw': OFX_SESSAO.read_bytes(), 'public': True,
            'mimetype': 'application/x-ofx'})
        self.abrir('gzc_tour_6_sessao_teclado')
        linhas = self.env['account.bank.statement.line'].search([('journal_id', '=', self.journal.id)])
        self.assertEqual(len(linhas), 20, "the 20 lines of the file were imported once")
        conciliadas = linhas.filtered('is_reconciled')
        self.assertEqual(len(conciliadas), 19, "20 reconciled, then 1 undone with U")
        regras = self.env['account.reconcile.model'].search(
            [('company_id', '=', self.empresas['A'].id), ('gzc_chave', '!=', False)])
        self.assertEqual(len(regras), 1)
        desfeitas = self.env['gzc.decisao'].search(
            [('statement_line_id', 'in', linhas.ids), ('resultado', '=', 'desfeita')])
        self.assertEqual(len(desfeitas), 1)


    # ---------------------------------------------------------------- 7
    def test_tour_7_confira_com_troca_de_conta(self):
        """Rubric item 7: a Check posting whose account is wrong — one click on the usual
        category, Enter (2 interactions, target ≤ 3)."""
        tarifa = self.contas['A']['tarifa']
        # Two fees reconciled to "Bank fees" make it a usual outgoing category.
        for indice, valor in enumerate((-15.0, -17.5)):
            antiga = self.criar_linha('A', valor, '2026-09-1%s' % indice, 'TARIFA AVULSA %s' % indice)
            self.aplicar(antiga, {'acao': 'lancar', 'rateio': [
                {'account_id': tarifa.id, 'valor': abs(valor)}]})
        despesa = self.dados['A']['default_account_expense']
        self.env['account.reconcile.model'].create({
            'name': 'Parking', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'ESTACIONAMENTO',
            'gzc_sentido': 'saida', 'line_ids': [Command.create({
                'account_id': despesa.id, 'amount_type': 'percentage', 'amount_string': '100'})]})
        linha = self.criar_linha('A', -32.0, '2026-09-20', 'ESTACIONAMENTO SHOPPING CENTRO')
        self.recalcular(linha)
        self.assertEqual((linha.gzc_sugestao_id.acao, self.exibicao(linha)), ('lancar', 'confira'))
        self.abrir('gzc_tour_7_confira_troca_conta')
        linha.invalidate_recordset()
        self.assertTrue(linha.is_reconciled)
        _liq, _susp, outras = linha._seek_for_lines()
        self.assertEqual(outras.account_id, tarifa)
        decisao = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)])
        self.assertEqual((decisao.canal, decisao.exibicao, decisao.resultado),
                         ('ui', 'confira', 'ajustou'))


    # ---------------------------------------------------------------- 9
    def test_tour_9_corrigir_e_desfazer(self):
        """CONC12: Done → Correct (description, in place) → Undo with one button: back to
        the previous version, the line stays reconciled, the correction is struck."""
        despesa = self.dados['A']['default_account_expense']
        linha = self.criar_linha('A', -19.9, '2026-09-12', 'TARIFA CORRIGIR')
        self.aplicar(linha, {'acao': 'lancar', 'rateio': [
            {'account_id': despesa.id, 'valor': 19.9, 'rotulo': 'TARIFA CORRIGIR'}]})
        nome = linha.move_id.name
        self.abrir('gzc_tour_9_corrigir_desfazer')
        linha.invalidate_recordset()
        self.assertTrue(linha.is_reconciled)
        self.assertEqual(linha.move_id.name, nome)
        _liq, _susp, outras = linha._seek_for_lines()
        self.assertEqual(outras.name, 'TARIFA CORRIGIR', "back to the previous version")
        decisoes = self.env['gzc.decisao'].search([('statement_line_id', '=', linha.id)], order='id')
        self.assertEqual(decisoes.mapped('resultado'), ['manual', 'corrigida', 'desfeita'])
        self.assertIn('Tarifa de pacote 12/2026', str(decisoes[1].rateio_json['depois']))


@tagged('post_install', '-at_install', 'gzc_tours', 'gzc_desempenho')
class TestTourCemLinhas(GzcTourCommon):
    """Rubric §6 item 7: 100 lines (70 Ready / 20 Check / 10 Attention) end to end."""

    def _cenario(self):
        linhas = {'pronto': [], 'confira': [], 'atencao': []}
        for k in range(70):
            documento = cnpj_valido(31000000 + 7919 * k)
            parceiro = self.novo_parceiro('Clinica Cem %02d' % k, documento)
            valor = 150.0 + 13.17 * k
            self.titulo_de(valor, parceiro, vencimento='2026-09-15')
            linhas['pronto'].append(self.criar_linha(
                'A', valor, '2026-09-15', 'PIX RECEBIDO %s CLINICA CEM %02d' % (documento, k)))
        self.env['account.reconcile.model'].create({
            'name': 'Bank fee package', 'company_id': self.empresas['A'].id,
            'match_label': 'contains', 'match_label_param': 'TARIFA PACOTE',
            'gzc_sentido': 'saida', 'line_ids': [Command.create({
                'account_id': self.contas['A']['tarifa'].id, 'amount_type': 'percentage',
                'amount_string': '100'})]})
        for k in range(20):
            linhas['confira'].append(self.criar_linha(
                'A', -(9.0 + k), '2026-09-01', 'TARIFA PACOTE SERVICOS REF %s' % (101 + k)))
        for k, nome in enumerate(FORNECEDORES_100):
            fornecedor = self.novo_parceiro(nome)
            valor = 401.35 + 37 * k
            self.titulo_de(valor, fornecedor, tipo='pagar', vencimento='2026-09-12')
            self.titulo_de(valor, fornecedor, tipo='pagar', vencimento='2026-10-10')
            linhas['atencao'].append(self.criar_linha(
                'A', -valor, '2026-09-02', 'PIX ENVIADO %s' % nome.upper()))
        todas = [l for grupo in linhas.values() for l in grupo]
        self.recalcular(*todas)
        for grupo, lista in linhas.items():
            self.assertEqual({self.exibicao(l) for l in lista}, {grupo}, grupo)
        return linhas, todas

    def test_tour_8_cem_linhas(self):
        linhas, todas = self._cenario()
        inicio = time.monotonic()
        self.abrir('gzc_tour_8_cem_linhas')
        parede = time.monotonic() - inicio
        alvo = self.env['account.bank.statement.line'].browse([l.id for l in todas])
        alvo.invalidate_recordset()
        self.assertTrue(all(alvo.mapped('is_reconciled')), "the 100 lines are reconciled")
        decisoes = self.env['gzc.decisao'].search([('statement_line_id', 'in', alvo.ids)])
        canais = {}
        for decisao in decisoes:
            canais[decisao.canal] = canais.get(decisao.canal, 0) + 1
        self.assertEqual(canais, {'lote': 70, 'ui': 30})
        humano = INTERACOES_TOUR_8 * SEGUNDOS_POR_INTERACAO + parede
        _logger.info("GZC_BENCH tour=8 linhas=100 interacoes=%s parede_s=%.1f "
                     "estimativa_humana_min=%.1f (meta 12 min; %s s por interacao + tempo de "
                     "maquina)", INTERACOES_TOUR_8, parede, humano / 60.0, SEGUNDOS_POR_INTERACAO)
        self.assertLessEqual(humano, 12 * 60, "100 lines in at most 12 minutes")
