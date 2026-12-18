# -*- coding: utf-8 -*-
"""RT27 E8 — o botão da Reforma Tributária 2027 (T41–T48).

Funcionalidade nova (nada a comparar com o grupo A): o que se prova é o comportamento — contas
achadas/estendidas/criadas sem duplicar, impostos com as flags do cálculo nativo (ODO-1) e a
alíquota da vigência, idempotência, recusa sem pré-requisito sem gravar nada, uma empresa por vez,
Simples sem impostos e a chave só do administrador.
"""
from datetime import date

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from .rt27_comum import Rt27Botao


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e8")
class TestRt27Botao(Rt27Botao):

    @classmethod
    def _outra_empresa(cls, nome, regime="real"):
        brasil = cls.env.ref("base.br")
        empresa = cls.env["res.company"].create({
            "name": nome, "country_id": brasil.id, "l10n_br_tax_regime": regime,
            "currency_id": cls.empresa.currency_id.id,
            "gz_classificacao_tributaria_id": cls.classificacao.id})
        cls.env.user.company_ids |= empresa
        grupo = cls.env["account.tax.group"].create({
            "name": "ISS %s" % nome, "company_id": empresa.id, "country_id": brasil.id})
        conta_iss = cls.env["account.account"].with_company(empresa).create({
            "name": "ISS %s" % nome, "code": "201010997", "account_type": "liability_current",
            "company_ids": [(6, 0, empresa.ids)]})
        cls.env["account.tax"].create({
            "name": "ISS 2%% %s" % nome, "amount": 2.0, "type_tax_use": "sale",
            "company_id": empresa.id, "country_id": brasil.id, "tax_group_id": grupo.id,
            "gz_nfse_tributo": "iss", "price_include_override": "tax_included",
            "include_base_amount": True,
            "invoice_repartition_line_ids": [
                (5, 0, 0), (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": conta_iss.id})],
            "refund_repartition_line_ids": [
                (5, 0, 0), (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": conta_iss.id})]})
        return empresa

    def _conta(self, codigo, empresa=None):
        Conta = self.env["account.account"].with_context(active_test=False)
        empresa = empresa or self.empresa
        return Conta.with_company(empresa).search(
            [*Conta._check_company_domain(empresa), ("code", "=", codigo)])

    # ── T41 ───────────────────────────────────────────────────────────
    def test_t41_ligar_cria_e_reaproveita(self):
        """Fase 1: contas do padrão l10n_br — CBS .17, IBS UF .19, IBS Mun .20; a recuperar CBS
        .10 e IBS .11. A .18 fica intocada; os rótulos pt trocados de .09/.10 são corrigidos."""
        for codigo in ("2.01.01.09.19", "2.01.01.09.20", "1.01.02.03.11"):
            self.assertFalse(self._conta(codigo))
        self._ligar()
        e = self.empresa
        self.assertEqual(e.gz_rt_conta_cbs_id, self.conta_17, "reaproveita a .17 (520)")
        self.assertEqual(e.gz_rt_conta_cbs_recuperar_id, self.conta_10, "CBS a recuperar = .10")
        self.assertEqual(self._pt(self.conta_18), "IBS a pagar – corrente", ".18 intocada")
        self.assertEqual(self._pt(self.conta_17), "CBS a pagar – corrente", ".17 fica como está")
        self.assertEqual(self._pt(self.conta_09), "IS Específico a Recuperar", "rótulo .09")
        self.assertEqual(self._pt(self.conta_10), "CBS a Recuperar", "rótulo .10")
        if (self.env["res.lang"]._get_code("pt_BR")
                and self.env["res.lang"]._get_code("en_US")):
            self.assertEqual(self.conta_09.with_context(lang="en_US").name,
                             "IS Specific to Recover - Credit", "só o rótulo pt muda")
        criadas = {
            "gz_rt_conta_ibs_uf_id": ("2.01.01.09.19", "IBS UF a pagar – corrente",
                                      "liability_current"),
            "gz_rt_conta_ibs_mun_id": ("2.01.01.09.20", "IBS Mun. a pagar – corrente",
                                       "liability_current"),
            "gz_rt_conta_ibs_recuperar_id": ("1.01.02.03.11", "IBS a Recuperar",
                                             "asset_current"),
        }
        for campo, (codigo, nome, tipo) in criadas.items():
            nova = self._conta(codigo)
            self.assertEqual(len(nova), 1, codigo)
            self.assertEqual(e[campo], nova, campo)
            self.assertEqual(self._pt(nova), nome)
            self.assertEqual(nova.account_type, tipo, "tipo do padrão")
            self.assertFalse(nova.reconcile, "reconcile do padrão (vazio)")
        nova = self._conta("2.01.01.09.20")
        self.assertFalse(self._conta("1.01.02.03.98") | self._conta("1.01.02.03.99"),
                         "nada de .98/.99 (veredito do conselho fiscal)")
        impostos = self._rt_impostos()
        self.assertEqual(len(impostos), 3)
        esperado = {"cbs": (4.16, 10, self.conta_17),
                    "ibs_uf": (0.02, 11, self._conta("2.01.01.09.19")),
                    "ibs_mun": (0.02, 12, nova)}
        for imposto in impostos:
            aliquota, sequencia, conta = esperado[imposto.gz_nfse_tributo]
            self.assertAlmostEqual(imposto.amount, aliquota, places=4)
            self.assertEqual(imposto.sequence, sequencia)
            self.assertEqual(imposto.price_include_override, "tax_excluded")
            self.assertFalse(imposto.include_base_amount)
            self.assertFalse(imposto.is_base_affected)
            self.assertEqual(imposto.type_tax_use, "sale")
            self.assertEqual(imposto.company_id, self.empresa)
            for pernas in (imposto.invoice_repartition_line_ids,
                           imposto.refund_repartition_line_ids):
                tax = pernas.filtered(lambda p: p.repartition_type == "tax")
                self.assertEqual(tax.account_id, conta, "uma perna para a conta a recolher")
                self.assertEqual(tax.factor_percent, 100)
        self.assertEqual(len(impostos.tax_group_id), 3, "um grupo por tributo")
        self.assertTrue(all(g.company_id == self.empresa for g in impostos.tax_group_id))
        self.assertIn("ligada", " ".join(self.empresa.message_ids.mapped("body")))

    # ── T42 ───────────────────────────────────────────────────────────
    def test_t42_segunda_empresa_estende_as_mesmas_contas(self):
        self._ligar()
        ica = self._outra_empresa("ICA RT27")
        self._ligar(ica)
        for campo in ("gz_rt_conta_cbs_id", "gz_rt_conta_ibs_uf_id", "gz_rt_conta_ibs_mun_id",
                      "gz_rt_conta_cbs_recuperar_id", "gz_rt_conta_ibs_recuperar_id"):
            self.assertEqual(ica[campo], self.empresa[campo], "o MESMO registro: %s" % campo)
            self.assertIn(ica, ica[campo].company_ids)
        for codigo in ("2.01.01.09.19", "2.01.01.09.20", "1.01.02.03.11"):
            self.assertEqual(len(self._conta(codigo, ica)), 1)
            self.assertEqual(self._conta(codigo, ica).with_company(ica).code, codigo)
        self.assertFalse(self._rt_impostos(ica) & self._rt_impostos(), "impostos próprios")
        self.assertEqual(self._rt_impostos(ica).company_id, ica)

    # ── T43 ───────────────────────────────────────────────────────────
    def test_t43_ligar_desligar_ligar_nao_duplica(self):
        self._ligar()
        antes = {c: self.empresa[c].id for c in (
            "gz_rt_conta_cbs_id", "gz_rt_conta_ibs_uf_id", "gz_rt_conta_ibs_mun_id",
            "gz_rt_tax_cbs_id", "gz_rt_tax_ibs_uf_id", "gz_rt_tax_ibs_mun_id")}
        n_impostos = self.env["account.tax"].with_context(active_test=False).search_count([])
        n_grupos = self.env["account.tax.group"].search_count([])
        n_contas = self.env["account.account"].with_context(active_test=False).search_count([])
        self.empresa.gz_rt_ativo = False
        self.assertTrue(self.empresa.gz_rt_tax_cbs_id.active, "desligar não arquiva nada")
        self.empresa.gz_rt_tax_cbs_id.active = False     # arquivado à mão: religar reativa
        self._ligar()
        self.assertEqual(antes, {c: self.empresa[c].id for c in antes})
        self.assertTrue(self.empresa.gz_rt_tax_cbs_id.active)
        self.assertEqual(n_impostos, self.env["account.tax"].with_context(
            active_test=False).search_count([]))
        self.assertEqual(n_grupos, self.env["account.tax.group"].search_count([]))
        self.assertEqual(n_contas, self.env["account.account"].with_context(
            active_test=False).search_count([]))
        # "Salvar" de novo sem mudança não dispara.
        mensagens = len(self.empresa.message_ids)
        self.empresa.write({"gz_rt_ativo": True})
        self.assertEqual(mensagens, len(self.empresa.message_ids))

    def test_escolha_manual_vence(self):
        manual = self.env["account.account"].create({
            "name": "CBS manual", "code": "2.01.01.09.77", "account_type": "liability_current"})
        self.empresa.gz_rt_conta_cbs_id = manual
        self._ligar()
        self.assertEqual(self.empresa.gz_rt_conta_cbs_id, manual)
        self.assertEqual(self.empresa.gz_rt_tax_cbs_id.invoice_repartition_line_ids.filtered(
            lambda p: p.repartition_type == "tax").account_id, manual)

    # ── T44 ───────────────────────────────────────────────────────────
    def test_t44_sem_vigencia_recusa_e_nada_grava(self):
        self.vigencia_2027.active = False
        with self.assertRaises(ValidationError) as erro:     # assertRaises: com savepoint
            self._ligar()
        self.assertIn("vigência de alíquotas", str(erro.exception))
        self.env.invalidate_all()        # o que vale é o banco, depois do rollback do savepoint
        self.assertFalse(self.empresa.gz_rt_ativo)
        self.assertFalse(self.empresa.gz_rt_conta_cbs_id)
        self.assertFalse(self._conta("2.01.01.09.19"))
        self.assertEqual(self._pt(self.conta_09), "CBS a Recuperar", "rótulo não corrigido")

    def test_sem_iss_e_sem_classificacao_lista_tudo(self):
        self.iss.active = False
        self.empresa.gz_classificacao_tributaria_id = False
        with self.assertRaises(ValidationError) as erro:
            self._ligar()
        self.assertIn("ISS", str(erro.exception))
        self.assertIn("classificação", str(erro.exception))

    # ── T45 ───────────────────────────────────────────────────────────
    def test_t45_tela_liga_so_a_empresa_ativa(self):
        """Fase 1: salvar as configurações não liga (a caixa é indicador); a ação abre a prévia
        da empresa da tela e o "Confirmar" liga só ela."""
        ica = self._outra_empresa("ICA RT27")
        config = self.env["res.config.settings"].with_company(self.empresa).create(
            {"gz_rt_ativo": True})
        config.execute()
        self.assertFalse(self.empresa.gz_rt_ativo, "a caixa não liga mais")
        acao = config.action_gz_rt_ligar_previa()
        self.assertEqual(acao["res_model"], "gz.rt.ligar.wizard")
        wizard = self.env["gz.rt.ligar.wizard"].with_context(acao["context"]).create({})
        self.assertEqual(wizard.company_id, self.empresa)
        wizard.action_confirmar()
        self.assertTrue(self.empresa.gz_rt_ativo)
        self.assertFalse(ica.gz_rt_ativo)
        self.assertFalse(ica.gz_rt_tax_cbs_id)

    # ── T46 ───────────────────────────────────────────────────────────
    def test_t46_simples_so_associa_contas(self):
        fornecedora = self._outra_empresa("FOR RT27", regime="simples")
        self.assertEqual(fornecedora.gz_rt_regime_ibscbs, "simples_das")
        self._ligar(fornecedora)
        self.assertTrue(fornecedora.gz_rt_conta_cbs_id)
        self.assertTrue(fornecedora.gz_rt_conta_ibs_mun_id)
        self.assertFalse(self._rt_impostos(fornecedora), "o Simples não lança CBS/IBS")

    # ── T47 ───────────────────────────────────────────────────────────
    def test_t47_so_o_administrador_liga(self):
        contador = new_test_user(self.env, "contador_rt27",
                                 groups="account.group_account_manager,base.group_user",
                                 company_id=self.empresa.id)
        with self.assertRaises(AccessError):
            self.empresa.with_user(contador).write({"gz_rt_ativo": True})
        self.assertFalse(self.empresa.gz_rt_ativo)

    def test_t47_conta_de_outra_empresa_recusada(self):
        ica = self._outra_empresa("ICA RT27")
        alheia = self.env["account.account"].with_company(ica).create({
            "name": "Só da ICA", "code": "2.01.01.09.66", "account_type": "liability_current",
            "company_ids": [(6, 0, ica.ids)]})
        with self.assertRaises(UserError):
            self.empresa.gz_rt_conta_cbs_id = alheia

    # ── T48 ───────────────────────────────────────────────────────────
    def test_t48_data_de_inicio(self):
        for data in (date(2027, 1, 15), date(2026, 12, 1)):
            with self.assertRaises(ValidationError) as erro:
                self.empresa.gz_rt_data_inicio = data
            self.assertIn("dia 1", str(erro.exception))
        self.empresa.gz_rt_data_inicio = date(2027, 2, 1)
        self.assertEqual(self.empresa.gz_rt_data_inicio, date(2027, 2, 1))

    def test_vigencia_da_empresa_vence_a_geral(self):
        """BUG-14: com `company_id desc`, a vigência geral (NULL) vinha primeiro."""
        propria = self.env["gz.aliquota.ibscbs"].create({
            "nome": "2027 só desta empresa", "data_inicio": date(2027, 1, 1),
            "data_fim": date(2028, 12, 31), "cbs": 9.0, "ibs_uf": 0.05, "ibs_mun": 0.05,
            "company_id": self.empresa.id})
        self.assertEqual(self.env["gz.aliquota.ibscbs"].gz_vigente(
            date(2027, 3, 1), self.empresa), propria)

    def test_pendencias_da_empresa_so_com_o_botao_ligado(self):
        chaves = lambda: {i["chave"] for i in self.empresa._gz_pendencias_fiscais()}
        self.assertFalse({c for c in chaves() if c.startswith("rt.")}, "desligado: como antes")
        self._ligar()
        self.assertIn("rt.arredondamento", chaves(), "sugere a conta de arredondamento")
        self.assertTrue(self.empresa.gz_rt_situacao.startswith(self.empresa.name),
                        "a situação começa pelo nome da empresa")
