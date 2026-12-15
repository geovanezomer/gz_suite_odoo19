# -*- coding: utf-8 -*-
"""Caixa da recepção: o livro caixa e a conferência."""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import RelogioDaUnidade


@tagged("post_install", "-at_install", "gz_caixa")
class TestCaixa(RelogioDaUnidade, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.Dia = cls.env["gz.caixa.dia"]
        cls.diario = cls.env["account.journal"].search(
            [("type", "=", "cash"), ("company_id", "=", cls.empresa.id)], limit=1)
        cls.empresa.write({"gz_caixa_journal_id": cls.diario.id, "gz_caixa_fundo_troco": 100.0,
                           "gz_caixa_deposito_journal_id": False})
        cls.agua = cls.env.ref("gz_clinica_caixa.categoria_agua")
        # A abertura dos testes difere do último fechamento REAL da base: há
        # quebra de caixa, e a contabilização precisa da conta dela.
        cls.quebra = cls.env["account.account"].search([
            ("company_ids", "in", cls.empresa.id), ("account_type", "=", "expense")], limit=1)
        cls.empresa.gz_caixa_conta_quebra_id = cls.quebra
        cls.entrada = cls.env.ref("gz_clinica_caixa.categoria_entrada_outra")
        # Nenhum caixa anterior da empresa interfere no teste.
        cls.Dia.sudo().search([("company_id", "=", cls.empresa.id)]).write({"estado": "fechado"})
        cls.env.cr.execute("UPDATE gz_caixa_dia SET data = data - 3650 WHERE company_id = %s",
                           (cls.empresa.id,))

    def _aberto(self, contado=100.0, motivo=None):
        # A diferença é contra o último fechamento — ou R$ 0,00 quando não
        # há nenhum (a base de testes pode não ter caixa anterior).
        ultimo = self.Dia._gz_ultimo_fechado(self.empresa)
        base = ultimo.fechamento_contado if ultimo else 0.0
        return self.Dia.browse(self.Dia.gz_abrir(
            contado, motivo or ("teste" if base != contado else None)))

    def test_abertura_com_diferenca_exige_motivo(self):
        # CLI-3 (pacote 0811p): o PRIMEIRO dia da unidade é implantação, sem diferença; a regra
        # vale contra o último fechamento — que este teste garante existir
        if not self.Dia._gz_ultimo_fechado(self.empresa):
            ontem = self._aberto(100.0)
            ontem.gz_fechar(100.0)
            ontem.sudo().data = ontem.data - timedelta(days=1)
        ultimo = self.Dia._gz_ultimo_fechado(self.empresa)
        base = ultimo.fechamento_contado if ultimo else 0.0
        with self.assertRaisesRegex(UserError, "Explique"):
            self.Dia.gz_abrir(base + 10.0)
        dia = self.Dia.browse(self.Dia.gz_abrir(base + 10.0, "achei 10 reais na gaveta"))
        self.assertEqual(dia.abertura_diferenca, 10.0)
        with self.assertRaisesRegex(UserError, "já está aberto"):
            self.Dia.gz_abrir(base)

    def test_saida_regras_e_saldo(self):
        dia = self._aberto()
        # Sem foto do comprovante (28/09/2026): a nota fiscal existe.
        dia.gz_lancar("saida", self.agua.id, 60.0, "galões de água")
        with self.assertRaisesRegex(UserError, "Descreva"):
            dia.gz_lancar("saida", self.agua.id, 10.0, "a")
        with self.assertRaisesRegex(UserError, "gaveta tem"):
            dia.gz_lancar("saida", self.agua.id, 5000.0, "muito dinheiro")
        dia.gz_lancar("saida", self.agua.id, 12.5, "2 galões de água")
        dia.gz_lancar("entrada", self.entrada.id, 20.0, "troco devolvido")
        self.assertEqual(dia.saldo_esperado, dia.abertura_contado - 60.0 - 12.5 + 20.0)

    def test_estorno_e_livro_imutavel(self):
        dia = self._aberto()
        mov = self.env["gz.caixa.movimento"].browse(
            dia.gz_lancar("saida", self.agua.id, 10.0, "água lançada errada"))
        with self.assertRaises(UserError):
            mov.write({"valor": 1.0})
        with self.assertRaises(UserError):
            mov.unlink()
        antes = dia.saldo_esperado
        dia.gz_estornar(mov.id, "lancei o valor errado")
        self.assertEqual(dia.saldo_esperado, antes + 10.0)
        with self.assertRaisesRegex(UserError, "não pode ser estornado"):
            dia.gz_estornar(mov.id, "de novo")

    def test_fechamento_e_saldo_passa_para_o_dia_seguinte(self):
        dia = self._aberto(100.0)
        dia.gz_lancar("saida", self.agua.id, 30.0, "água")
        with self.assertRaisesRegex(UserError, "Explique"):
            dia.gz_fechar(65.0)
        dia.gz_fechar(65.0, "faltou troco de 5 reais")
        self.assertEqual(dia.estado, "fechado")
        self.assertEqual(dia.fechamento_diferenca, -5.0)
        dia.sudo().data = dia.data - timedelta(days=1)   # "ontem"
        amanha = self.Dia.browse(self.Dia.gz_abrir(65.0))
        self.assertEqual(amanha.saldo_anterior, 65.0)
        self.assertFalse(amanha.abertura_diferenca)

    def test_recebimento_em_dinheiro_entra_sozinho_uma_vez(self):
        if not self.diario:
            self.skipTest("sem diário de caixa")
        dia = self._aberto()
        cliente = self.env["res.partner"].create({"name": "Paciente Caixa"})
        pagamento = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": cliente.id,
            "amount": 60.0, "journal_id": self.diario.id, "date": dia.data})
        pagamento.action_post()
        dia._gz_sincronizar()
        dia._gz_sincronizar()
        auto = dia.movimento_ids.filtered("automatico")
        self.assertEqual(len(auto), 1)
        self.assertEqual(auto.valor, 60.0)

    def _recebimento(self, valor, data):
        cliente = self.env["res.partner"].create({"name": "Paciente Retroativo"})
        pagamento = self.env["account.payment"].create({
            "payment_type": "inbound", "partner_type": "customer", "partner_id": cliente.id,
            "amount": valor, "journal_id": self.diario.id, "date": data})
        pagamento.action_post()
        return pagamento

    def _garantir_diario(self):
        """A base de teste pode não ter diário de caixa nesta empresa: cria um (o B5 precisa
        rodar, não ser pulado)."""
        if not self.diario:
            self.diario = self.env["account.journal"].create({
                "name": "Caixa B5", "type": "cash", "code": "CXB5",
                "company_id": self.empresa.id})
            self.empresa.gz_caixa_journal_id = self.diario

    def _ontem_fechado_e_hoje_aberto(self):
        self._garantir_diario()
        ontem = self._aberto(100.0)
        ontem.gz_fechar(100.0)
        ontem.sudo().data = ontem.data - timedelta(days=1)
        # o fechamento foi "ontem à noite": no teste tudo roda numa transação só, e o
        # `create_date` do recebimento (o início dela) ficaria antes do `fechado_em`
        self.env.cr.execute("UPDATE gz_caixa_dia SET fechado_em = now() at time zone 'UTC' "
                            "- interval '2 hours' WHERE id = %s", (ontem.id,))
        ontem.invalidate_recordset(["fechado_em"])
        return ontem, self.Dia.browse(self.Dia.gz_abrir(100.0))

    def test_recebimento_com_data_de_ontem_entra_no_caixa_aberto(self):
        """B5 (levantamento de 11/11/2026): o recebimento em dinheiro lançado HOJE com a data de
        ONTEM (depois do fechamento de ontem) não entrava em caixa nenhum — o dinheiro estava na
        gaveta e o livro não tinha, e o fechamento de hoje acusava diferença. Vermelho contra
        `0020f21` (a sincronização só olhava `date = dia.data`)."""
        ontem, hoje = self._ontem_fechado_e_hoje_aberto()
        self._recebimento(45.0, ontem.data)
        hoje._gz_sincronizar()
        auto = hoje.movimento_ids.filtered("automatico")
        self.assertEqual(auto.mapped("valor"), [45.0])
        self.assertIn("lançado depois", auto.descricao)
        self.assertIn(ontem.data.strftime("%d/%m/%Y"), auto.descricao)
        hoje._gz_sincronizar()
        self.assertEqual(len(hoje.movimento_ids.filtered("automatico")), 1, "uma vez só")

    def test_recebimento_antigo_de_antes_do_ultimo_fechamento_nao_entra(self):
        """O que foi lançado ANTES do último fechamento já foi visto (ou explicado como diferença)
        naquele dia: não reaparece hoje — nem o acumulado de antes desta versão."""
        ontem, hoje = self._ontem_fechado_e_hoje_aberto()
        antigo = self._recebimento(70.0, ontem.data - timedelta(days=5))
        self.env.cr.execute("UPDATE account_payment SET create_date = %s WHERE id = %s",
                            (ontem.fechado_em - timedelta(hours=1), antigo.id))
        antigo.invalidate_recordset(["create_date"])
        hoje._gz_sincronizar()
        self.assertFalse(hoje.movimento_ids.filtered("automatico"))

    # ── FIN-2 / BUG-03 / ENG-01: o caixa acompanha o recebimento desfeito ──
    @staticmethod
    def _cancelar(pagamento):
        """Como o financeiro (e o cancelamento do mesmo dia da emissão rápida) cancela."""
        pagamento.action_draft()
        pagamento.action_cancel()

    def _sem_quebra_no_fechamento(self, dia):
        dia.invalidate_recordset(["saldo_esperado"])
        dia.gz_fechar(dia.saldo_esperado)          # sem motivo: não há diferença a explicar
        self.assertFalse(dia.fechamento_diferenca)
        self.assertFalse(dia.contabil_pendente, dia.contabil_motivo)

    def test_recebimento_cancelado_no_dia_ganha_estorno_automatico(self):
        """FIN-2: o recebimento em dinheiro cancelado depois de entrar no livro ficava lá — a
        recepcionista tinha de "explicar" a diferença e o fechamento lançava quebra fictícia.
        A mensagem do estorno manual ("o caixa acompanha") passa a ser verdade."""
        self._garantir_diario()
        dia = self._aberto(100.0)
        pagamento = self._recebimento(60.0, dia.data)
        dia._gz_sincronizar()
        self.assertEqual(dia.saldo_esperado, 160.0)
        auto = dia.movimento_ids.filtered("payment_id")
        with self.assertRaisesRegex(UserError, "o caixa acompanha"):
            dia.gz_estornar(auto.id, "a recepção não estorna recebimento")
        self._cancelar(pagamento)
        dia._gz_sincronizar()
        dia._gz_sincronizar()                      # uma vez só
        estorno = dia.movimento_ids.filtered("estorno_de_id")
        self.assertEqual(len(estorno), 1)
        self.assertEqual((estorno.tipo, estorno.valor, estorno.estorno_de_id), ("saida", 60.0, auto))
        self.assertTrue(estorno.automatico)
        self.assertEqual(auto.estornado_por_id, estorno)
        self.assertIn("cancelado", estorno.descricao)
        dia.invalidate_recordset(["saldo_esperado"])
        self.assertEqual(dia.saldo_esperado, 100.0)
        self._sem_quebra_no_fechamento(dia)
        self.assertFalse(dia.move_id.line_ids.filtered(lambda l: "cancelado" in (l.name or "")),
                         "o estorno automático não vai à contabilidade de novo")

    def test_recebimento_cancelado_depois_do_fechamento_estorna_no_caixa_de_hoje(self):
        """FIN-2: o dia do recebimento já fechou → o estorno entra no caixa aberto de hoje, com a
        data do recebimento na descrição (o mesmo padrão do "lançado depois" do B5)."""
        self._garantir_diario()
        ultimo = self.Dia._gz_ultimo_fechado(self.empresa)
        ontem = self.Dia.sudo().create({
            "company_id": self.empresa.id, "data": fields.Date.context_today(self.Dia) - timedelta(days=1),
            "abertura_contado": ultimo.fechamento_contado if ultimo else 0.0})
        pagamento = self._recebimento(60.0, ontem.data)
        ontem._gz_sincronizar()
        self.assertEqual(ontem.movimento_ids.payment_id, pagamento)
        ontem.gz_fechar(ontem.saldo_esperado)
        self.env.cr.execute("UPDATE gz_caixa_dia SET fechado_em = now() at time zone 'UTC' "
                            "- interval '2 hours' WHERE id = %s", (ontem.id,))
        ontem.invalidate_recordset(["fechado_em"])
        hoje = self.Dia.browse(self.Dia.gz_abrir(ontem.fechamento_contado))
        self._cancelar(pagamento)
        hoje._gz_sincronizar()
        estorno = hoje.movimento_ids.filtered("estorno_de_id")
        self.assertEqual(estorno.mapped("valor"), [60.0])
        self.assertEqual(estorno.estorno_de_id.dia_id, ontem)
        self.assertIn("Recebimento de %s cancelado" % ontem.data.strftime("%d/%m/%Y"),
                      estorno.descricao)
        self.assertEqual(hoje.saldo_esperado, ontem.fechamento_contado - 60.0)
        self.assertFalse(ontem.movimento_ids.filtered("estorno_de_id"), "o dia fechado não muda")

    def test_recebimento_corrigido_de_valor_troca_no_livro(self):
        """BUG-03: o recebimento voltou a rascunho, mudou de valor e foi lançado de novo — o livro
        ficava com o valor antigo. Agora: estorno do antigo e o novo valor, no mesmo dia."""
        self._garantir_diario()
        dia = self._aberto(100.0)
        pagamento = self._recebimento(60.0, dia.data)
        dia._gz_sincronizar()
        pagamento.action_draft()
        pagamento.amount = 40.0
        pagamento.action_post()
        dia._gz_sincronizar()
        vivos = dia.movimento_ids.filtered(lambda m: not m.estorno_de_id and not m.estornado_por_id)
        self.assertEqual(vivos.mapped("valor"), [40.0])
        self.assertEqual(vivos.payment_id, pagamento)
        dia.invalidate_recordset(["saldo_esperado"])
        self.assertEqual(dia.saldo_esperado, 140.0)
        dia._gz_sincronizar()
        self.assertEqual(len(dia.movimento_ids), 3, "antigo, estorno e o novo — nada mais")
        self._sem_quebra_no_fechamento(dia)

    def test_cancelamento_de_antes_do_ultimo_fechamento_nao_reaparece(self):
        """O que foi cancelado ANTES do último fechamento já foi visto (ou explicado) naquele dia —
        inclusive o acumulado de antes desta versão: não vira estorno no caixa de hoje."""
        ontem, hoje = self._ontem_fechado_e_hoje_aberto()
        antigo = self._recebimento(30.0, ontem.data)
        self.env["gz.caixa.movimento"].sudo().create({
            "dia_id": ontem.id, "tipo": "entrada", "valor": 30.0, "descricao": "legado",
            "categoria_id": self.entrada.id, "payment_id": antigo.id, "automatico": True})
        self._cancelar(antigo)
        self.env.cr.execute("UPDATE account_payment SET write_date = %s WHERE id = %s",
                            (ontem.fechado_em - timedelta(hours=1), antigo.id))
        antigo.invalidate_recordset(["write_date"])
        hoje._gz_sincronizar()
        self.assertFalse(hoje.movimento_ids)

    def test_fechar_contabiliza_sozinho(self):
        """A recepção é dona do caixa: fechar já contabiliza."""
        self._garantir_diario()      # o tmpl_prod não tem diário de caixa: o teste falhava por isso
        despesa = self.env["account.account"].search([
            ("company_ids", "in", self.empresa.id), ("account_type", "=", "expense")], limit=1)
        self.agua.with_company(self.empresa).account_id = despesa
        dia = self._aberto(100.0)
        dia.gz_lancar("saida", self.agua.id, 20.0, "água")
        dia.gz_fechar(80.0)
        self.assertEqual(dia.estado, "fechado")
        self.assertFalse(dia.contabil_pendente)
        self.assertEqual(dia.move_id.state, "posted")
        self.assertAlmostEqual(sum(dia.move_id.line_ids.mapped("debit")),
                               sum(dia.move_id.line_ids.mapped("credit")))

    def test_sem_conta_fecha_mesmo_assim_e_fica_pendente(self):
        self._garantir_diario()
        self.agua.with_company(self.empresa).account_id = False
        self.empresa.gz_caixa_conta_despesa_id = False
        self.empresa.gz_caixa_conta_quebra_id = self.quebra
        dia = self._aberto(100.0)
        dia.gz_lancar("saida", self.agua.id, 20.0, "água")
        dia.gz_fechar(80.0)                      # nunca trava a recepção
        self.assertEqual(dia.estado, "fechado")
        self.assertTrue(dia.contabil_pendente)
        self.assertIn("Água", dia.contabil_motivo)
        despesa = self.env["account.account"].search([
            ("company_ids", "in", self.empresa.id), ("account_type", "=", "expense")], limit=1)
        self.agua.with_company(self.empresa).account_id = despesa
        dia.with_user(self.env.ref("base.user_admin")).action_contabilizar()
        self.assertFalse(dia.contabil_pendente)
        self.assertTrue(dia.move_id)

    def test_deposito_so_com_banco_configurado(self):
        deposito = self.env.ref("gz_clinica_caixa.categoria_deposito")
        nomes = [c["nome"] for c in self.Dia.gz_tela()["categorias"]["saida"]]
        self.assertNotIn(deposito.name, nomes, "sem banco configurado, nem aparece")
        dia = self._aberto(100.0)
        with self.assertRaisesRegex(UserError, "banco de depósito"):
            dia.gz_lancar("saida", deposito.id, 10.0, "depósito")
        banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.empresa.id)], limit=1)
        if not banco:
            self.skipTest("sem diário de banco")
        self.empresa.gz_caixa_deposito_journal_id = banco
        nomes = [c["nome"] for c in self.Dia.gz_tela()["categorias"]["saida"]]
        self.assertIn(deposito.name, nomes)
        dia.gz_lancar("saida", deposito.id, 10.0, "depósito no Santander")

    def test_deposito_conta_uma_vez_no_banco_e_casa_com_o_extrato(self):
        """FIN-1 (avaliação de 11/11/2026; o dono confirmou unidade com "Banco para depósito"):
        o fechamento lançava o depósito DIRETO na conta do banco (D banco / C caixa). Quando o
        extrato trazia o mesmo depósito, o banco subia de novo e a linha do extrato não tinha com
        o que casar — banco contábil = extrato + depósitos. A perna do depósito vai para a conta
        de transferência entre contas da empresa (conciliável); a linha do extrato casa com ela."""
        self._garantir_diario()
        banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.empresa.id)], limit=1)
        transito = self.empresa.transfer_account_id
        self.assertTrue(banco and transito.reconcile, "a base de teste tem banco e conta de trânsito")
        self.empresa.gz_caixa_deposito_journal_id = banco
        deposito = self.env.ref("gz_clinica_caixa.categoria_deposito")
        dia = self._aberto(100.0)
        dia.gz_lancar("saida", deposito.id, 60.0, "depósito no Santander")
        dia.gz_fechar(40.0)
        self.assertFalse(dia.contabil_pendente, dia.contabil_motivo)
        # o OFX traz o mesmo depósito
        extrato = self.env["account.bank.statement.line"].create({
            "journal_id": banco.id, "date": dia.data, "amount": 60.0,
            "payment_ref": "DEPOSITO EM DINHEIRO"})
        conta_banco = banco.default_account_id
        no_banco = (dia.move_id | extrato.move_id).line_ids.filtered(
            lambda l: l.account_id == conta_banco)
        self.assertEqual(sum(no_banco.mapped("balance")), 60.0,
                         "saldo do banco = extrato (o depósito conta uma vez só)")
        perna = dia.move_id.line_ids.filtered(lambda l: l.account_id == transito)
        self.assertEqual(perna.debit, 60.0)
        candidatos = self.env["account.move.line"].search(
            extrato._get_default_amls_matching_domain())
        self.assertIn(perna, candidatos, "a linha do extrato acha o depósito para casar")
        # a conciliação: a contrapartida do extrato vai para o trânsito e casa com o depósito
        _liquidez, suspensa, _outras = extrato._seek_for_lines()
        extrato.move_id.with_context(skip_readonly_check=True).write(
            {"line_ids": [(1, suspensa.id, {"account_id": transito.id})]})
        (extrato.move_id.line_ids.filtered(lambda l: l.account_id == transito) | perna).reconcile()
        self.assertTrue(perna.reconciled)
        self.assertTrue(extrato.is_reconciled)

    def test_deposito_sem_conta_de_transito_fica_pendente_para_o_financeiro(self):
        """FIN-1: sem a conta de transferência entre contas, o dia fecha do mesmo jeito e a
        contabilização fica pendente dizendo o que falta — nunca cai na conta do banco."""
        self._garantir_diario()
        banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.empresa.id)], limit=1)
        self.empresa.gz_caixa_deposito_journal_id = banco
        self.env.cr.execute("UPDATE res_company SET transfer_account_id = NULL WHERE id = %s",
                            (self.empresa.id,))
        self.empresa.invalidate_recordset(["transfer_account_id"])
        dia = self._aberto(100.0)
        dia.gz_lancar("saida", self.env.ref("gz_clinica_caixa.categoria_deposito").id, 60.0,
                      "depósito no Santander")
        dia.gz_fechar(40.0)
        self.assertEqual(dia.estado, "fechado")
        self.assertTrue(dia.contabil_pendente)
        self.assertIn("transferência entre contas", dia.contabil_motivo)

    def test_nao_lanca_no_caixa_de_outra_unidade(self):
        outra = self.env["res.company"].create({"name": "Outra Unidade Caixa"})
        dia = self.Dia.sudo().create({"company_id": outra.id, "abertura_contado": 50.0})
        usuario = self.env["res.users"].create({
            "name": "Recepcionista Caixa", "login": "recep_caixa_teste",
            "company_id": self.empresa.id, "company_ids": [(6, 0, [self.empresa.id])],
            "group_ids": [(6, 0, [self.env.ref("gz_clinica_caixa.group_caixa_recepcao").id,
                                  self.env.ref("base.group_user").id])]})
        with self.assertRaisesRegex(UserError, "outra unidade"):
            dia.with_user(usuario).gz_lancar("saida", self.agua.id, 5.0, "água")

    def test_tela(self):
        tela = self.Dia.gz_tela()
        self.assertIn(tela["estado"], ("sem_dia", "fechado_hoje", "aberto"))
        self.assertTrue(tela["categorias"]["saida"])
        self.assertNotIn("Coparticipação", [c["nome"] for c in tela["categorias"]["entrada"]],
                         "a automática não vira cartão")
