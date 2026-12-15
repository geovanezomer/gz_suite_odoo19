# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A3 (12/11/2026).

* CLI-3: o PRIMEIRO dia do caixa de uma unidade (sem fechamento anterior) é a implantação do livro:
  o contado é o saldo de partida — sem "quebra", sem motivo obrigatório —, e a contabilização lança
  o saldo de partida contra a conta de implantação (não como "Quebra na abertura"). Cocal do Sul vai
  abrir assim. Contra o código antigo: abrir sem motivo era recusado ("Explique a diferença") e o
  fundo inteiro virava quebra.

Rodar: --test-tags /gz_clinica_caixa:TestCli3Implantacao
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import RelogioDaUnidade


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli3Implantacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.Dia = cls.env["gz.caixa.dia"]
        # Nenhum caixa anterior da unidade: é o primeiro dia.
        cls.Dia.sudo().search([("company_id", "=", cls.empresa.id)]).write({"estado": "fechado"})
        cls.env.cr.execute("DELETE FROM gz_caixa_movimento WHERE company_id = %s", (cls.empresa.id,))
        cls.env.cr.execute("DELETE FROM gz_caixa_dia WHERE company_id = %s", (cls.empresa.id,))
        cls.diario = cls.env["account.journal"].create({
            "name": "Caixa CLI-3", "type": "cash", "code": "CXC3",
            "company_id": cls.empresa.id})
        cls.implantacao = cls.env["account.account"].create({
            "code": "2.4.9.03", "name": "Implantação do caixa (CLI-3)",
            "account_type": "equity"})
        cls.empresa.write({"gz_caixa_journal_id": cls.diario.id,
                           "gz_caixa_deposito_journal_id": False,
                           "gz_caixa_conta_quebra_id": False,
                           "gz_caixa_conta_implantacao_id": cls.implantacao.id})
        cls.caixa = cls.diario.default_account_id

    def test_primeiro_dia_abre_sem_motivo_e_sem_quebra(self):
        dia = self.Dia.browse(self.Dia.gz_abrir(100.0))
        self.assertTrue(dia.implantacao)
        self.assertEqual(dia.saldo_anterior, 100.0)
        self.assertFalse(dia.abertura_diferenca)
        self.assertEqual(dia.saldo_esperado, 100.0)

    def test_primeiro_dia_contabiliza_o_saldo_de_partida(self):
        dia = self.Dia.browse(self.Dia.gz_abrir(100.0))
        dia.gz_fechar(100.0)
        self.assertFalse(dia.contabil_pendente, dia.contabil_motivo)
        linhas = dia.move_id.line_ids
        self.assertFalse(linhas.filtered(lambda l: "Quebra" in (l.name or "")))
        self.assertEqual(sum(linhas.filtered(lambda l: l.account_id == self.caixa)
                             .mapped("debit")), 100.0)
        self.assertEqual(sum(linhas.filtered(lambda l: l.account_id == self.implantacao)
                             .mapped("credit")), 100.0)

    def test_conta_do_caixa_ja_com_o_saldo_nao_lanca_de_novo(self):
        """O contador já lançou o balanço de abertura: lançar de novo contaria duas vezes."""
        contra = self.env["account.account"].search([
            ("company_ids", "in", self.empresa.id), ("account_type", "=", "equity")], limit=1)
        abertura = self.env["account.move"].create({
            "move_type": "entry", "date": fields.Date.context_today(self.Dia) - timedelta(days=5),
            "journal_id": self.diario.id, "line_ids": [
                (0, 0, {"account_id": self.caixa.id, "debit": 100.0, "credit": 0.0}),
                (0, 0, {"account_id": contra.id, "debit": 0.0, "credit": 100.0})]})
        abertura.action_post()
        dia = self.Dia.browse(self.Dia.gz_abrir(100.0))
        dia.gz_fechar(100.0)
        self.assertFalse(dia.contabil_pendente, dia.contabil_motivo)
        self.assertFalse(dia.move_id, "Nada a lançar: o saldo de partida já estava na conta")

    def test_conta_do_caixa_com_outro_saldo_fica_pendente_e_diz_os_numeros(self):
        contra = self.env["account.account"].search([
            ("company_ids", "in", self.empresa.id), ("account_type", "=", "equity")], limit=1)
        abertura = self.env["account.move"].create({
            "move_type": "entry", "date": fields.Date.context_today(self.Dia) - timedelta(days=5),
            "journal_id": self.diario.id, "line_ids": [
                (0, 0, {"account_id": self.caixa.id, "debit": 60.0, "credit": 0.0}),
                (0, 0, {"account_id": contra.id, "debit": 0.0, "credit": 60.0})]})
        abertura.action_post()
        dia = self.Dia.browse(self.Dia.gz_abrir(100.0))
        dia.gz_fechar(100.0)          # nunca trava a recepção
        self.assertEqual(dia.estado, "fechado")
        self.assertTrue(dia.contabil_pendente)
        self.assertIn("Saldo de partida", dia.contabil_motivo)

    def test_segundo_dia_com_diferenca_continua_pedindo_motivo(self):
        ontem = self.Dia.browse(self.Dia.gz_abrir(100.0))
        ontem.gz_fechar(100.0)
        ontem.sudo().data = ontem.data - timedelta(days=1)
        with self.assertRaisesRegex(UserError, "Explique"):
            self.Dia.gz_abrir(90.0)
        hoje = self.Dia.browse(self.Dia.gz_abrir(90.0, "faltou troco"))
        self.assertFalse(hoje.implantacao)
        self.assertEqual(hoje.abertura_diferenca, -10.0)

    def test_tela_avisa_que_e_o_primeiro_dia(self):
        tela = self.Dia.gz_tela()
        self.assertEqual(tela["estado"], "sem_dia")
        self.assertTrue(tela["implantacao"])


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli7Categoria(RelogioDaUnidade, TransactionCase):
    """CLI-7: o recebimento em dinheiro só entra como "Coparticipação" quando É coparticipação (o
    atendimento com a regra do convênio). Contra o código antigo: todo recebimento (o particular, a
    taxa) entrava como "Coparticipação"."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        cls.Dia = cls.env["gz.caixa.dia"]
        cls.Dia.sudo().search([("company_id", "=", cls.empresa.id)]).write({"estado": "fechado"})
        cls.env.cr.execute("UPDATE gz_caixa_dia SET data = data - 3650 WHERE company_id = %s",
                           (cls.empresa.id,))
        cls.diario = cls.env["account.journal"].create({
            "name": "Caixa CLI-7", "type": "cash", "code": "CXC7", "company_id": cls.empresa.id})
        cls.empresa.gz_caixa_journal_id = cls.diario
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (CLI-7)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 38.0})
        cls.titular = cls.env["res.partner"].create({
            "name": "Associado CLI-7", "is_paciente": True, "vat": "529.982.247-25",
            # obra 0512 (Q47): só adulto vira titular
            "data_nascimento": fields.Date.today() - timedelta(days=40 * 366)})
        cls.particular = cls.env["res.partner"].create({
            "name": "Particular CLI-7", "is_paciente": True, "vat": "111.444.777-35"})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-CLI7", "ativo": True})
        produto = cls.env["product.product"].create({
            "name": "Eletro (CLI-7)", "type": "service", "list_price": 100.0, "taxes_id": False})
        cls.eletro = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletrocardiograma CLI-7", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0})
        cls.prof = cls.env["hr.employee"].create({"name": "Prof (CLI-7)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create({"name": "Tipo (CLI-7)"})

    def _recebido_em_dinheiro(self, paciente):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id, "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id})
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        fatura = consulta.fatura_id
        fatura.action_post()
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fatura.ids).create({
                "journal_id": self.diario.id})._create_payments()
        return consulta

    def _categoria_do_livro(self, dia):
        dia._gz_sincronizar()
        return dia.movimento_ids.filtered("automatico")[-1:].categoria_id

    def test_coparticipacao_so_quando_e_coparticipacao(self):
        dia = self.Dia.browse(self.Dia.gz_abrir(0.0))
        self._recebido_em_dinheiro(self.titular)
        self.assertEqual(self._categoria_do_livro(dia),
                         self.env.ref("gz_clinica_caixa.categoria_coparticipacao"))

    def test_atendimento_particular_nao_e_coparticipacao(self):
        dia = self.Dia.browse(self.Dia.gz_abrir(0.0))
        consulta = self._recebido_em_dinheiro(self.particular)
        self.assertFalse(consulta.procedimento_ids.regra_id)
        self.assertEqual(self._categoria_do_livro(dia),
                         self.env.ref("gz_clinica_caixa.categoria_atendimento"))

    def test_recebimento_sem_atendimento_e_generico(self):
        dia = self.Dia.browse(self.Dia.gz_abrir(0.0))
        cliente = self.env["res.partner"].create({"name": "Taxa CLI-7"})
        pagamento = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": cliente.id,
            "amount": 20.0, "journal_id": self.diario.id,
            "date": fields.Date.context_today(self.Dia)})
        pagamento.action_post()
        self.assertEqual(self._categoria_do_livro(dia),
                         self.env.ref("gz_clinica_caixa.categoria_recebimento"))
