# -*- coding: utf-8 -*-
"""Demo data of gz_conciliacao (decisao_admin §5 T22) — loaded ONLY with demo data.

Called once by ``demo/gzc_demo.xml`` (``<function>``). It builds a fictitious
company with the generic chart of accounts and a statement that covers every
state of the Reconcile screen, so that a new user can reconcile the first
statement by following the screen alone:

* previous month: a few lines reconciled through ``gzc.api`` (they teach the
  engine the "parking" and "bakery" patterns and fill the Done tab);
* current month: an OFX file imported through the real importer (FITIDs,
  bank balance) with ~60 transactions — Ready by document / tax ID / rule,
  Check (learned pattern, above the Ready ceiling, far from the due date, rule
  that only suggests, difference), Attention (two identical bills, possible
  duplicate), No suggestion, transfer between own accounts (both ends and
  waiting for the other end) and two lines left for later.

Dates are relative to the installation day, so the demo works whenever it is
installed. CNPJs are fictitious with valid check digits; names are invented.
No ``ir.model.data`` is created for the generated records (nothing to
translate, nothing for the .pot).
"""
import base64
import logging
import uuid
from datetime import timedelta

from odoo import Command, api, fields, models

_logger = logging.getLogger(__name__)

#: Fictitious company.
EMPRESA = {'name': 'Clínica Demonstração Ltda', 'sigla': 'DEMO', 'vat': '23.097.215/0001-78'}
#: Bank account number of the main journal (also the ACCTID of the demo OFX).
CONTA_BANCO = '0001-0123456-7'

#: Customers: (name, CNPJ). Receivables are matched by the tax ID in the bank text.
CLIENTES = (
    ('Odonto Sorriso Pleno Ltda', '13.405.928/0001-06'),
    ('Instituto Visão Clara Ltda', '60.909.446/0001-65'),
    ('Laboratório Vida Análises Ltda', '32.198.905/0001-04'),
    ('Clínica Bem Estar Integrado Ltda', '95.426.482/0001-52'),
    ('Fisio Movimento Reabilitação Ltda', '44.260.580/0001-21'),
    ('Centro Médico Aurora Ltda', '64.848.662/0001-07'),
    ('Pediatria Pequenos Passos Ltda', '49.569.049/0001-59'),
    ('Dermato Pele Saudável Ltda', '98.886.861/0001-13'),
    ('Ortopedia Passo Firme Ltda', '17.516.603/0001-43'),
    ('Cardio Ritmo Clínica Ltda', '83.601.732/0001-64'),
    ('Nutri Equilíbrio Consultoria Ltda', '08.652.553/0001-30'),
    ('Psico Escuta Atendimentos Ltda', '70.182.310/0001-50'),
    ('Imagem Total Diagnósticos Ltda', '36.129.701/0001-72'),
    ('Convênio Saúde Mais Ltda', '78.294.771/0001-26'),
)
#: Vendors: (name, CNPJ, short name used in the bank text).
FORNECEDORES = (
    ('Dental Supply Distribuidora Ltda', '51.941.028/0001-64', 'DENTAL SUPPLY'),
    ('Limpa Bem Serviços Ltda', '51.512.964/0001-50', 'LIMPA BEM'),
    ('Imobiliária Porto Seguro Ltda', '20.135.138/0001-05', 'IMOB PORTO SEGURO'),
    ('Energia Sul Distribuidora S.A.', '47.120.419/0001-40', 'ENERGIA SUL'),
    ('Telecom Conecta Ltda', '79.365.182/0001-54', 'TELECOM CONECTA'),
    ('Contábil Exata Assessoria Ltda', '03.690.337/0001-66', 'CONTABIL EXATA'),
    ('Gateway Motors Locação Ltda', '60.674.331/0001-39', 'GATEWAY MOTORS'),
    ('Software Clínico Nuvem Ltda', '11.444.777/0001-61', 'SOFT CLINICO'),
)


class GzcDemo(models.AbstractModel):
    _name = 'gzc.demo'
    _description = 'Bank reconciliation demo data'

    # ------------------------------------------------------------- helpers
    @api.model
    def _gzc_demo_conta(self, company, codigo, nome, tipo):
        Conta = self.env['account.account'].with_company(company)
        conta = Conta.search([('code', '=', codigo), *Conta._check_company_domain(company)], limit=1)
        return conta or Conta.create({'code': codigo, 'name': nome, 'account_type': tipo,
                                      'company_ids': [Command.link(company.id)]})

    @api.model
    def _gzc_demo_fatura(self, company, tipo, parceiro, valor, data, vencimento, ref=False,
                         conta=None, descricao='Serviços'):
        move = self.env['account.move'].with_company(company).create({
            'move_type': tipo,
            'partner_id': parceiro.id,
            'invoice_date': data,
            'invoice_date_due': vencimento,
            'ref': ref,
            'invoice_line_ids': [Command.create({
                'name': descricao, 'quantity': 1, 'price_unit': valor,
                'account_id': conta.id if conta else False, 'tax_ids': [Command.clear()]})],
        })
        move.action_post()
        return move

    @staticmethod
    def _gzc_demo_ofx(transacoes, saldo_final, de, ate):
        """OFX 1.02 SGML of the demo bank account (same layout the Brazilian banks export)."""
        linhas = ['OFXHEADER:100', 'DATA:OFXSGML', 'VERSION:102', 'CHARSET:1252', '',
                  '<OFX>', '<BANKMSGSRSV1>', '<STMTTRNRS>', '<STMTRS>', '<CURDEF>BRL',
                  '<BANKACCTFROM>', '<BANKID>999', '<ACCTID>%s' % CONTA_BANCO.replace('-', ''),
                  '<ACCTTYPE>CHECKING', '</BANKACCTFROM>', '<BANKTRANLIST>',
                  '<DTSTART>%s' % de.strftime('%Y%m%d'), '<DTEND>%s' % ate.strftime('%Y%m%d')]
        for indice, (data, valor, texto) in enumerate(transacoes, start=1):
            linhas += ['<STMTTRN>', '<TRNTYPE>%s' % ('CREDIT' if valor > 0 else 'DEBIT'),
                       '<DTPOSTED>%s' % data.strftime('%Y%m%d'), '<TRNAMT>%.2f' % valor,
                       '<FITID>DEMO%s%03d' % (ate.strftime('%y%m'), indice),
                       '<MEMO>%s' % texto, '</STMTTRN>']
        linhas += ['</BANKTRANLIST>', '<LEDGERBAL>', '<BALAMT>%.2f' % saldo_final,
                   '<DTASOF>%s' % ate.strftime('%Y%m%d'), '</LEDGERBAL>', '</STMTRS>',
                   '</STMTTRNRS>', '</BANKMSGSRSV1>', '</OFX>', '']
        return '\n'.join(linhas).encode('cp1252')

    # ---------------------------------------------------------------- main
    @api.model
    def _gzc_carregar_demo(self):
        from ..services import sugestoes as svc_sugestoes

        admin = self.env.ref('base.user_admin')
        if self.env['res.company'].search_count([('name', '=', EMPRESA['name'])]):
            return
        hoje = fields.Date.context_today(self)
        d = lambda dias: hoje - timedelta(days=dias)  # noqa: E731

        # 1. Company with the generic chart, BRL, short code and difference accounts.
        brl = self.env.ref('base.BRL')
        brl.active = True
        company = self.env['res.company'].create({
            'name': EMPRESA['name'], 'currency_id': brl.id, 'gzc_sigla': EMPRESA['sigla'],
            'vat': EMPRESA['vat'],
        })
        # _load directly: try_loading() warns when called while the registry is still loading
        # (demo data); the generic chart has no dependency on modules loaded later.
        self.env['account.chart.template']._load('generic_coa', company, install_demo=False)
        company.currency_id = brl  # the generic chart sets USD; no journal item exists yet
        admin.write({'company_ids': [Command.link(company.id)], 'company_id': company.id})
        env = self.env(context=dict(self.env.context, allowed_company_ids=[company.id]))
        self = self.with_env(env)  # noqa: PLW0642

        conta = lambda *a: self._gzc_demo_conta(company, *a)  # noqa: E731
        receita = conta('400000', 'Product Sales', 'income')
        despesa = conta('600000', 'Expenses', 'expense')
        tarifa = conta('620000', 'Bank Fees', 'expense')
        estacionamento = conta('600100', 'Estacionamento e transporte', 'expense')
        copa = conta('600200', 'Copa e cozinha', 'expense')
        juros_pagos = conta('642100', 'Juros e multas pagos', 'expense')
        juros_recebidos = conta('442100', 'Juros e multas recebidos', 'income')
        desc_concedido = conta('443100', 'Descontos concedidos', 'expense')
        desc_obtido = conta('643100', 'Descontos obtidos', 'income')
        arredondamento = conta('642200', 'Arredondamentos', 'expense')
        rendimento = conta('450100', 'Rendimentos de aplicação', 'income_other')
        iof = conta('620100', 'IOF', 'expense')
        transferencia = conta('101701', 'Liquidity Transfer', 'asset_current')
        company.write({
            'transfer_account_id': transferencia.id,
            'gzc_conta_tarifa_id': tarifa.id,
            'gzc_conta_juros_pagos_id': juros_pagos.id,
            'gzc_conta_juros_recebidos_id': juros_recebidos.id,
            'gzc_conta_desconto_concedido_id': desc_concedido.id,
            'gzc_conta_desconto_obtido_id': desc_obtido.id,
            'gzc_conta_arredondamento_id': arredondamento.id,
        })

        # 2. Bank journals: the main account (with its number, checked against the OFX)
        #    and a second one for transfers between own accounts.
        Journal = self.env['account.journal'].with_company(company)
        banco = Journal.search([('company_id', '=', company.id), ('type', '=', 'bank')], limit=1)
        conta_bancaria = self.env['res.partner.bank'].create({
            'acc_number': CONTA_BANCO, 'partner_id': company.partner_id.id})
        banco.write({'name': 'Banco Demo', 'bank_account_id': conta_bancaria.id})
        # The chart may have loaded translated journal names: rename in every language.
        banco.update_field_translations('name', {
            code: 'Banco Demo' for code, _nome in self.env['res.lang'].get_installed()})
        reserva = Journal.create({'name': 'Banco Reserva', 'code': 'BRES', 'type': 'bank',
                                  'company_id': company.id})

        # 3. Partners (shared, fictitious) and open items.
        Partner = self.env['res.partner']
        clientes = [Partner.create({'name': n, 'vat': v, 'is_company': True,
                                    'customer_rank': 1}) for n, v in CLIENTES]
        fornecedores = [Partner.create({'name': n, 'vat': v, 'is_company': True,
                                        'supplier_rank': 1}) for n, v, _a in FORNECEDORES]

        def receber(i, valor, venc, data=None):
            return self._gzc_demo_fatura(company, 'out_invoice', clientes[i], valor,
                                         data or venc - timedelta(days=30), venc, conta=receita)

        def pagar(i, valor, venc, nf, conta_desp=None):
            return self._gzc_demo_fatura(company, 'in_invoice', fornecedores[i], valor,
                                         venc - timedelta(days=20), venc, ref=nf,
                                         conta=conta_desp or despesa, descricao='NF %s' % nf)

        def cnpj(i):
            return CLIENTES[i][1]

        transacoes = []
        add = lambda dias, valor, texto: transacoes.append((d(dias), valor, texto))  # noqa: E731

        # Ready: receivables with the customer's CNPJ, exact amount, near the due date.
        prontos_receber = ((0, 1250.00, 24), (1, 980.40, 23), (2, 2310.00, 22), (3, 455.90, 21),
                           (4, 1780.00, 20), (5, 620.00, 18), (6, 3150.75, 17), (7, 845.00, 15),
                           (8, 1999.90, 14), (9, 512.30, 12), (10, 1340.00, 9), (11, 760.00, 7))
        for i, valor, dias in prontos_receber:
            receber(i, valor, d(dias))
            add(dias, valor, 'PIX RECEBIDO %s %s' % (cnpj(i), CLIENTES[i][0].upper()))
        # Ready: payables with the bill number (NF) in the text.
        prontos_pagar = ((0, 3480.00, 22, '4521'), (1, 1890.00, 20, '1187'),
                         (3, 1012.37, 16, '880231'), (4, 389.90, 13, '55120'),
                         (5, 1500.00, 10, '2026'), (7, 649.00, 6, '7781'))
        for i, valor, dias, nf in prontos_pagar:
            pagar(i, valor, d(dias), nf)
            add(dias, -valor, 'PIX ENVIADO %s NF %s' % (FORNECEDORES[i][2], nf))
        # Rent: bill paid by boleto, CNPJ in the text.
        pagar(2, 4200.00, d(19), '0925')
        add(19, -4200.00, 'PAGTO BOLETO %s ALUGUEL NF 0925' % FORNECEDORES[2][1])
        # Check: above the Ready ceiling (R$ 5.000,00).
        receber(13, 7850.00, d(16))
        add(16, 7850.00, 'TED RECEBIDA %s CONVENIO SAUDE MAIS' % cnpj(13))
        # Check: due date far from the bank date (beyond the green window).
        receber(12, 2680.00, d(48), data=d(70))
        add(11, 2680.00, 'PIX RECEBIDO %s IMAGEM TOTAL' % cnpj(12))
        # Check: customer paid two invoices in one transfer (1:N).
        receber(1, 430.00, d(9))
        receber(1, 270.00, d(8))
        add(8, 700.00, 'TED RECEBIDA %s INSTITUTO VISAO CLARA' % cnpj(1))
        # Check: customer paid with a small discount (difference R$ 2,35).
        receber(4, 892.35, d(6))
        add(5, 890.00, 'PIX RECEBIDO %s FISIO MOVIMENTO' % cnpj(4))
        # Attention: two identical open bills of the same vendor, no number in the text.
        pagar(6, 411.35, d(14), '30001')
        pagar(6, 411.35, d(13), '30002')
        add(13, -411.35, 'PIX ENV GATEWAY MOTORS')
        # Attention: possible duplicate (same day, same amount, imported twice by the bank).
        receber(9, 318.00, d(4))
        add(4, 318.00, 'PIX RECEBIDO %s CARDIO RITMO' % cnpj(9))
        add(4, 318.00, 'PIX RECEBIDO CARDIO RITMO CLINICA')
        # Bills not posted yet (energy, phone): no suggestion, "post the bill first".
        add(10, -687.42, 'DEB AUTOMATICO ENERGIA SUL UC 30012345')
        add(9, -189.90, 'DEB AUTOMATICO TELECOM CONECTA')
        # Ready by rule (bank fees, rule "Ready"), Check by rule that only suggests.
        for dias, valor, texto in ((24, -59.55, 'TARIFA PACOTE SERVICOS'),
                                   (17, -8.90, 'TARIFA PIX ENVIADO'),
                                   (10, -12.50, 'TAR DOC/TED ELETRONICO'),
                                   (3, -59.55, 'TARIFA PACOTE SERVICOS')):
            add(dias, valor, texto)
        add(15, -3.18, 'IOF S/ OPERACAO')
        add(2, 41.27, 'RENDIMENTO APLIC AUTOMATICA')
        # Check by learned pattern (taught by the previous month).
        add(19, -15.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK')
        add(8, -18.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK')
        add(12, -46.80, 'PIX ENV PADARIA PAO QUENTE')
        # Transfers between own accounts: both ends, and one waiting for the other end.
        add(18, -10000.00, 'TED TRANSF ENTRE CONTAS BANCO RESERVA')
        add(5, -3000.00, 'TED ENVIADA %s CLINICA DEMONSTRACAO' % EMPRESA['vat'])
        # No suggestion: nothing in the system explains these lines.
        for dias, valor, texto in ((23, -35.00, 'PIX ENV JOAO PEREIRA 778'),
                                   (20, 150.00, 'PIX REC MARIA OLIVEIRA'),
                                   (16, -23.40, 'COMPRA CARTAO FARMACIA POPULAR'),
                                   (14, -200.00, 'SAQUE 24H BANCO DIA'),
                                   (11, -1250.00, 'PAGTO BOLETO 23793.38128 60000.000003'),
                                   (7, 95.00, 'PIX REC CONSULTA PARTICULAR'),
                                   (6, -78.00, 'PIX ENV FLORICULTURA JARDIM'),
                                   (3, -320.00, 'PIX ENV MANUTENCAO AR CONDICIONADO'),
                                   (2, 2500.00, 'DEP DINHEIRO CAIXA'),
                                   (1, -64.90, 'COMPRA CARTAO PAPELARIA CENTRAL'),
                                   (1, 180.00, 'PIX REC ANA SOUZA')):
            add(dias, valor, texto)
        # Two more Ready payables near the end of the period.
        pagar(2, 210.00, d(4), '0926')
        add(4, -210.00, 'PAGTO BOLETO %s CONDOMINIO NF 0926' % FORNECEDORES[2][1])
        pagar(1, 945.00, d(2), '1201')
        add(2, -945.00, 'PIX ENVIADO LIMPA BEM NF 1201')
        # Partner learned from the previous month (no NF, no CNPJ in the text).
        pagar(0, 2150.00, d(3), '4602')
        add(3, -2150.00, 'PIX ENV DENTAL SUPPLY DISTRIB')
        transacoes.sort(key=lambda t: t[0])

        # 4. Previous month, already reconciled through the API: teaches the patterns.
        Linha = self.env['account.bank.statement.line'].with_company(company)
        historico = [(d(56), 25000.00, 'SALDO INICIAL TRANSFERIDO'),
                     (d(55), -15.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK'),
                     (d(50), -12.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK'),
                     (d(45), -20.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK'),
                     (d(40), -15.00, 'PIX ENV ESTACIONAMENTO CENTRAL PARK'),
                     (d(52), -39.90, 'PIX ENV PADARIA PAO QUENTE'),
                     (d(46), -52.10, 'PIX ENV PADARIA PAO QUENTE'),
                     (d(38), -44.00, 'PIX ENV PADARIA PAO QUENTE'),
                     (d(36), -59.55, 'TARIFA PACOTE SERVICOS')]
        destinos = {'SALDO': receita.id, 'ESTACIONAMENTO': estacionamento.id,
                    'PADARIA': copa.id, 'TARIFA': tarifa.id}
        api_admin = self.env['gzc.api'].with_user(admin).with_context(
            allowed_company_ids=[company.id])
        for data, valor, texto in historico:
            linha = Linha.create({'journal_id': banco.id, 'date': data, 'payment_ref': texto,
                                  'amount': valor})
            destino = next(c for chave, c in destinos.items() if chave in texto)
            api_admin.aplicar(linha.id, {
                'acao': 'lancar',
                'rateio': [{'account_id': destino, 'valor': abs(valor), 'rotulo': texto}],
            }, str(uuid.uuid4()))

        # ... and three bills of the same vendor paid without NF: the engine learns the partner.
        for dias, valor, nf in ((58, 980.00, '4410'), (48, 1240.50, '4477'), (39, 760.00, '4533')):
            bill = pagar(0, valor, d(dias), nf)
            linha = Linha.create({'journal_id': banco.id, 'date': d(dias), 'amount': -valor,
                                  'payment_ref': 'PIX ENV DENTAL SUPPLY DISTRIB'})
            api_admin.aplicar(linha.id, {
                'acao': 'casar',
                'aml_ids': bill.line_ids.filtered(
                    lambda l: l.account_id.account_type == 'liability_payable').ids,
            }, str(uuid.uuid4()))
            historico.append((d(dias), -valor, 'PIX ENV DENTAL SUPPLY DISTRIB'))

        # 5. The other end of the internal transfer arrives in Banco Reserva.
        Linha.create({'journal_id': reserva.id, 'date': d(18), 'amount': 10000.00,
                      'payment_ref': 'TED TRANSF ENTRE CONTAS BANCO DEMO'})

        # 6. Ready-made rules: bank fees confirm in one Enter; IOF and income only suggest.
        Regra = self.env['account.reconcile.model'].with_company(company)
        for nome, regex, sentido, conta_regra, destino in (
                ('Tarifas bancárias', r'\bTARIFA|\bTAR\b', 'saida', tarifa, 'pronto'),
                ('IOF', r'\bIOF\b', 'saida', iof, 'sugerir'),
                ('Rendimentos de aplicação', r'\bRENDIMENTOS?\b', 'entrada', rendimento,
                 'sugerir')):
            Regra.create({
                'name': nome, 'company_id': company.id, 'trigger': 'manual',
                'gzc_destino': destino, 'gzc_sentido': sentido,
                'match_label': 'match_regex', 'match_label_param': regex,
                'line_ids': [Command.create({'account_id': conta_regra.id, 'label': nome,
                                             'amount_type': 'percentage',
                                             'amount_string': '100'})]})

        # 7. Current month: the OFX file imported through the real importer.
        saldo_antes = sum(v for _d, v, _t in historico)
        saldo_final = round(saldo_antes + sum(v for _d, v, _t in transacoes), 2)
        ofx = self._gzc_demo_ofx(transacoes, saldo_final, transacoes[0][0], d(1))
        previa = api_admin.importar_previa(banco.id, 'extrato_demo.ofx',
                                           base64.b64encode(ofx).decode())
        resultado = api_admin.importar(previa['token'], [], str(uuid.uuid4()))
        linhas = Linha.search([('statement_id', '=', resultado['statement_id'])])

        # 8. Possible duplicate flag, two lines left for later, suggestions computed now.
        por_texto = {l.payment_ref: l for l in linhas}
        por_texto['PIX RECEBIDO CARDIO RITMO CLINICA'].gzc_possivel_duplicata = True
        api_admin.adiar([por_texto['SAQUE 24H BANCO DIA'].id], d(-7),
                        'Aguardando comprovante do saque', chave=str(uuid.uuid4()))
        api_admin.adiar([por_texto['PIX ENV FLORICULTURA JARDIM'].id], d(-3),
                        'Confirmar com a recepção se foi despesa da clínica',
                        chave=str(uuid.uuid4()))
        svc_sugestoes.recalcular(self.env, journal=banco)
        _logger.info("gzc demo: company %s, %s statement lines imported", company.id, len(linhas))
