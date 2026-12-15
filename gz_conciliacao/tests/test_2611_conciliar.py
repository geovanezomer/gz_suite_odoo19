# -*- coding: utf-8 -*-
"""2611 (owner, 02/11/2026): one payment that settles many bills, the difference account shown
and pre-chosen, and a note for the record that goes to the chatter.

* ``buscar_candidatos(..., todos=True)`` brings every item of the search (past the 20 of the
  grid page), oldest due date first — the "Mark all" and "Cover the amount" buttons;
* the difference options name their nature and account, the policy one first with
  ``sugerida=True`` (a late boleto paid: "Interest and late fees paid → 3.99.02 …"), followed by
  the other configured accounts that fit the case (a bank fee), never one of the wrong sign;
* the decision takes ``nota``: it goes to the chatter of the bank entry and of every document the
  line settled; not a string, or longer than 2000 characters, is refused.

Red against ``19.0.1.0.14``: ``todos`` did not exist (capped at 100, offset kept); the options
had no ``sugerida``/``natureza`` and only the policy account; ``nota`` was an unknown field."""
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import simulacao

from .test_aplicador import AplicadorCommon


@tagged('post_install', '-at_install', 'gz_up_2611_gzc')
class Test2611Conciliar(AplicadorCommon):

    def _api(self):
        return self.env['gzc.api']

    def test_marcar_todos_traz_alem_da_pagina(self):
        titulos = self.env['account.move.line']
        for i in range(25):
            titulos |= self.titulo(10.0 + i, tipo='pagar', vencimento='2026-09-%02d' % (i + 1))
        linha = self.criar_linha(valor=-5000.0, texto='PIX ENVIADO FORNECEDOR')
        busca = self.parceiro.name
        pagina = self._api().buscar_candidatos(linha.id, busca=busca)
        self.assertEqual(len(pagina['candidatos']), 20, "a página da grade tem 20")
        todos = self._api().buscar_candidatos(linha.id, busca=busca, offset=20, todos=True)
        ids = [c['aml_id'] for c in todos['candidatos']]
        self.assertEqual(todos['total'], 25)
        self.assertEqual(set(ids), set(titulos.ids), "todos, desde o primeiro (o offset não vale)")
        self.assertEqual(ids[0], titulos[0].id, "o vencimento mais antigo primeiro")

    def test_diferenca_do_boleto_atrasado_sugere_juros_pagos(self):
        titulo = self.titulo(100.0, tipo='pagar')
        linha = self.criar_linha(valor=-103.5, texto='PAGAMENTO BOLETO ATRASADO')
        res = simulacao.simular(self.env, linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        opcoes = res['diferenca']['opcoes']
        baixar = [o for o in opcoes if o['modo'] == 'baixar']
        juros = self.contas['A']['juros_pagos']
        self.assertEqual(baixar[0]['account_id'], juros.id)
        self.assertTrue(baixar[0]['sugerida'])
        self.assertEqual(baixar[0]['natureza'], 'juros_pagos')
        self.assertIn("Interest and late fees paid", baixar[0]['rotulo'])
        self.assertIn(juros.code, baixar[0]['rotulo'])
        outras = {o['account_id'] for o in baixar[1:]}
        self.assertIn(self.contas['A']['tarifa'].id, outras, "a tarifa também serve (pagou mais)")
        self.assertNotIn(self.contas['A']['desconto_obtido'].id, outras,
                         "desconto obtido é do pagamento A MENOS")
        self.assertFalse(any(o.get('sugerida') for o in baixar[1:]))

    def test_pagou_menos_sugere_desconto_obtido(self):
        titulo = self.titulo(100.0, tipo='pagar')
        linha = self.criar_linha(valor=-97.0, texto='PAGAMENTO COM DESCONTO')
        res = simulacao.simular(self.env, linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        baixar = [o for o in res['diferenca']['opcoes'] if o['modo'] == 'baixar']
        self.assertEqual(baixar[0]['account_id'], self.contas['A']['desconto_obtido'].id)
        self.assertTrue(baixar[0]['sugerida'])
        self.assertNotIn(self.contas['A']['juros_pagos'].id, {o['account_id'] for o in baixar})

    def test_um_pix_varias_notas_com_juros_e_nota_no_chatter(self):
        titulos = self.titulo(100.0, tipo='pagar') | self.titulo(200.0, tipo='pagar') \
            | self.titulo(300.0, tipo='pagar')
        linha = self.criar_linha(valor=-606.0, texto='PIX ENVIADO POSTO')
        nota = "Um Pix pagou as 3 notas de setembro.\nMulta de atraso cobrada pelo posto."
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulos.ids, 'nota': nota,
                             'justificativa': 'Multa de atraso do posto',
                             'diferenca': {'modo': 'baixar',
                                           'account_id': self.contas['A']['juros_pagos'].id}})
        self.assert_move_integro(linha)
        juros = linha.move_id.line_ids.filtered(
            lambda l: l.account_id == self.contas['A']['juros_pagos'])
        self.assertAlmostEqual(juros.balance, 6.0, 2)
        # the write-off says where it came from: the nature, the bank text, the documents
        self.assertIn("Interest and late fees paid", juros.name)
        self.assertIn("PIX ENVIADO POSTO", juros.name)
        self.assertIn(titulos[0].move_id.name, juros.name)
        for move in titulos.move_id | linha.move_id:
            corpos = ' '.join(move.message_ids.mapped('body'))
            self.assertIn("Um Pix pagou as 3 notas de setembro.", corpos, move.name)
            self.assertIn("Multa de atraso cobrada pelo posto.", corpos)
        no_titulo = ' '.join(titulos[0].move_id.message_ids.mapped('body'))
        self.assertIn("Settled by the bank line of", no_titulo)

    def test_sem_nota_nada_a_mais_no_documento(self):
        titulo = self.titulo(50.0, tipo='pagar')
        antes = len(titulo.move_id.message_ids)
        linha = self.criar_linha(valor=-50.0, texto='PIX ENVIADO')
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        self.assertEqual(len(titulo.move_id.message_ids), antes)

    def test_nota_invalida_ou_longa_e_recusada(self):
        titulo = self.titulo(50.0, tipo='pagar')
        linha = self.criar_linha(valor=-50.0, texto='PIX ENVIADO')
        with self.assertRaisesRegex(UserError, "Invalid note"):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids, 'nota': ['x']})
        with self.assertRaisesRegex(UserError, "too long"):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids, 'nota': 'x' * 2001})
        linha.invalidate_recordset()
        self.assertFalse(linha.is_reconciled)

    def test_lancar_dividido_entre_centros_de_custo(self):
        plano = self.env['account.analytic.plan'].create({'name': 'Centros de custo 2611'})
        cc1, cc2 = self.env['account.analytic.account'].create([
            {'name': 'Clínica', 'plan_id': plano.id, 'company_id': self.empresas['A'].id},
            {'name': 'Administrativo', 'plan_id': plano.id, 'company_id': self.empresas['A'].id}])
        linha = self.criar_linha(valor=-1000.0, texto='CONTA DE LUZ')
        despesa = self.contas['A']['tarifa']
        self.aplicar(linha, {'acao': 'lancar', 'rateio': [
            {'account_id': despesa.id, 'valor': 1000.0,
             'analytic_distribution': {str(cc1.id): 60, str(cc2.id): 40}}],
            'nota': 'Luz rateada entre clínica e administrativo.'})
        self.assert_move_integro(linha)
        lancada = linha.move_id.line_ids.filtered(lambda l: l.account_id == despesa)
        self.assertEqual(lancada.analytic_distribution, {str(cc1.id): 60, str(cc2.id): 40})
        self.assertIn('Luz rateada', ' '.join(linha.move_id.message_ids.mapped('body')))
