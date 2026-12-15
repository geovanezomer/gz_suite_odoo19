# -*- coding: utf-8 -*-
"""Ferramentas contábeis: relatórios, lançamento e datas de bloqueio.

O que estas três destravam, e por que elas faltavam:

* **`relatorio_contabil`** — havia ferramenta para lançar, baixar,
  conciliar e emitir, e nenhuma para ler o resultado disso. O
  assistente conhecia movimentos e não conhecia a contabilidade.
* **`lancamento_criar`** — só existia `fatura_criar`, que produz
  documento comercial. Provisão, reclassificação e zeramento de
  resultado são partida dobrada pura e não tinham caminho.
* **`datas_bloqueio_definir`** — `res.company` está em `GZ_NEVER_WRITE`
  de propósito; o wizard do kit é a via suportada.

**A propriedade mais importante desta suíte** está em
`test_lancamento_desbalanceado_e_recusado`: o Odoo também recusaria,
mas com mensagem sobre a linha que sobrou. A diferença exata é o que o
operador precisa ver, e é o que a ferramenta calcula antes de tocar a
base.

Rodar com:
    odoo -d gzcon --test-enable -u gz_mcp \\
         --test-tags /gz_mcp:TestLancamentoCriar --stop-after-init
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


class _BaseContabil(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls._liberar("account.move", allow_create=True, allow_update=True)
        cls._liberar("account.move.line")
        cls._liberar("account.account")
        cls._liberar("account.journal")

    @classmethod
    def _ferramenta(cls, nome):
        tool = cls.env["ai.tool"].with_context(active_test=False).search(
            [("name", "=", nome)], limit=1)
        if tool:
            tool.active = True
            return tool
        return cls.env["ai.tool"].create({
            "name": nome, "description": nome, "implementation": "builtin"})

    @classmethod
    def _liberar(cls, model_name, **extras):
        if model_name not in cls.env:
            return
        model_id = cls.env["ir.model"]._get_id(model_name)
        vals = dict({"allow_read": True}, **extras)
        regra = cls.env["ai.tool.access"].with_context(
            active_test=False).search([("model_id", "=", model_id)], limit=1)
        if regra:
            regra.write(dict(vals, active=True))
        else:
            cls.env["ai.tool.access"].create(dict(vals, model_id=model_id))

    @classmethod
    def _conta(cls, tipo, sufixo):
        """Conta existente do tipo pedido, ou criada."""
        Conta = cls.env["account.account"]
        conta = Conta.search([("account_type", "=", tipo)], limit=1)
        if conta:
            return conta
        return Conta.create({
            "code": "9999%s" % sufixo,
            "name": "GZ Teste %s" % sufixo,
            "account_type": tipo,
        })


@tagged("post_install", "-at_install", "gz_contabil")
class TestLancamentoCriar(_BaseContabil):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ferramenta = cls._ferramenta("lancamento_criar")
        cls.despesa = cls._conta("expense", "01")
        cls.passivo = cls._conta("liability_current", "02")
        cls.env.user.gz_alcada_maxima = 0

    def _linhas(self, valor=1000.0):
        return [
            {"conta": self.despesa.code, "debito": valor,
             "descricao": "Provisão de teste"},
            {"conta": self.passivo.code, "credito": valor},
        ]

    # ── Balanceamento ─────────────────────────────────────────────────

    def test_lancamento_balanceado_nasce_em_rascunho(self):
        r = self.ferramenta.execute({
            "linhas": self._linhas(), "ref": "Provisão 08/2026"})
        self.assertTrue(r["sucesso"])
        self.assertEqual(r["estado"], "draft",
                         "Lançamento tem que nascer em rascunho para ser "
                         "conferido antes de virar contabilidade.")
        self.assertEqual(r["total"], 1000.0)
        self.assertIn("move_lancar", r["aviso"])

    def test_lancamento_desbalanceado_e_recusado_dizendo_a_diferenca(self):
        """A propriedade central.

        O Odoo também recusa, mas falando da linha que sobrou. A
        diferença exata é o que responde "quanto falta" — e é ela que o
        operador precisa para corrigir.
        """
        linhas = self._linhas()
        linhas[1]["credito"] = 950.0
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": linhas})
        msg = str(ctx.exception)
        self.assertIn("50", msg, "A diferença exata tem que aparecer.")
        self.assertIn("Nada foi gravado", msg)

    def test_debito_e_credito_na_mesma_linha_e_recusado(self):
        linhas = self._linhas()
        linhas[0]["credito"] = 10.0
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": linhas})
        self.assertIn("não os dois", str(ctx.exception))

    def test_linha_sem_valor_e_recusada(self):
        linhas = self._linhas()
        linhas[0].pop("debito")
        with self.assertRaises(UserError):
            self.ferramenta.execute({"linhas": linhas})

    def test_uma_linha_so_nao_e_partida_dobrada(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": [self._linhas()[0]]})
        self.assertIn("duas linhas", str(ctx.exception))

    # ── Resolução de conta ────────────────────────────────────────────

    def test_conta_por_codigo_e_resolvida(self):
        """É como o plano de contas é lido e como o contador fala."""
        r = self.ferramenta.execute({"linhas": self._linhas()})
        move = self.env["account.move"].browse(r["move_id"])
        self.assertIn(self.despesa, move.line_ids.mapped("account_id"))

    def test_conta_por_id_tambem_funciona(self):
        linhas = [
            {"account_id": self.despesa.id, "debito": 500.0},
            {"account_id": self.passivo.id, "credito": 500.0},
        ]
        self.assertTrue(self.ferramenta.execute({"linhas": linhas})["sucesso"])

    def test_conta_inexistente_sugere_vizinhas(self):
        """Erro de dígito é o caso comum — "não achei" não ajuda."""
        linhas = self._linhas()
        linhas[0]["conta"] = "9999999999"
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": linhas})
        msg = str(ctx.exception)
        self.assertIn("não existe", msg)
        self.assertIn("parecido", msg)

    def test_linha_sem_conta_e_recusada(self):
        linhas = self._linhas()
        linhas[0].pop("conta")
        with self.assertRaises(UserError):
            self.ferramenta.execute({"linhas": linhas})

    # ── Diário ────────────────────────────────────────────────────────

    def test_diario_padrao_e_o_de_diversos(self):
        """Cair no diário de vendas para um ajuste embaralharia a
        apuração daquele diário."""
        r = self.ferramenta.execute({"linhas": self._linhas()})
        move = self.env["account.move"].browse(r["move_id"])
        self.assertEqual(move.journal_id.type, "general")

    def test_diario_por_codigo(self):
        diario = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)],
            limit=1)
        if not diario:
            self.skipTest("Empresa sem diário do tipo Diversos.")
        r = self.ferramenta.execute({
            "linhas": self._linhas(), "journal_code": diario.code})
        self.assertEqual(r["diario"], diario.name)

    # ── Volume ────────────────────────────────────────────────────────

    def test_lancamento_gigante_e_recusado(self):
        """Centenas de linhas costuma ser importação disfarçada."""
        muitas = []
        for _i in range(60):
            muitas.append({"conta": self.despesa.code, "debito": 1.0})
            muitas.append({"conta": self.passivo.code, "credito": 1.0})
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": muitas})
        self.assertIn("teto", str(ctx.exception).lower())

    # ── Alçada ────────────────────────────────────────────────────────

    def test_alcada_financeira_barra_o_lancamento(self):
        self.env.user.gz_alcada_maxima = 500.0
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"linhas": self._linhas(1000.0)})
        self.assertIn("Nada foi gravado", str(ctx.exception))
        self.env.user.gz_alcada_maxima = 0

    # ── auto_post ─────────────────────────────────────────────────────

    def test_auto_post_posta_de_verdade(self):
        r = self.ferramenta.execute({
            "linhas": self._linhas(), "auto_post": True})
        self.assertEqual(r["estado"], "posted")
        self.assertIn("POSTADO", r["aviso"])


@tagged("post_install", "-at_install", "gz_contabil")
class TestRelatorioContabil(_BaseContabil):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ferramenta = cls._ferramenta("relatorio_contabil")

    def test_relatorio_desconhecido_lista_os_validos(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"relatorio": "fluxo_de_caixa_magico"})
        self.assertIn("balancete", str(ctx.exception))

    def test_balancete_devolve_estrutura_esperada(self):
        if "account.balance.report" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        r = self.ferramenta.execute({"relatorio": "balancete"})
        for chave in ("relatorio", "titulo", "data_inicio", "data_fim",
                      "moeda", "total_linhas", "linhas", "truncado"):
            self.assertIn(chave, r)
        if r["linhas"]:
            for chave in ("codigo", "conta", "debito", "credito", "saldo"):
                self.assertIn(chave, r["linhas"][0])

    def test_periodo_padrao_e_o_exercicio_corrente(self):
        if "account.balance.report" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        r = self.ferramenta.execute({"relatorio": "balancete"})
        self.assertEqual(r["data_inicio"].month, 1)
        self.assertEqual(r["data_inicio"].day, 1)

    def test_rascunho_nao_entra_por_padrao(self):
        """Um balancete que soma lançamento não postado mostra um número
        que ninguém encontra no razão."""
        if "account.balance.report" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        r = self.ferramenta.execute({"relatorio": "balancete"})
        self.assertTrue(r["somente_lancado"])

    def test_data_invertida_e_recusada(self):
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "relatorio": "balancete",
                "data_inicio": "2026-08-31", "data_fim": "2026-08-01"})
        self.assertIn("posterior", str(ctx.exception))

    def test_relatorio_declara_a_empresa(self):
        if "account.balance.report" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        self.assertIn("empresas", self.ferramenta.execute(
            {"relatorio": "balancete"}))

    def test_razao_orienta_o_caminho_alternativo(self):
        """Recusar dizendo o que fazer vale mais que recusar."""
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"relatorio": "razao"})
        self.assertIn("agrupar_registros", str(ctx.exception))

    def test_truncagem_e_declarada(self):
        """Quem recebe 400 de 3.000 linhas e não sabe conclui sobre o
        conjunto todo."""
        linhas = [{"codigo": str(i)} for i in range(600)]
        r = self.ferramenta._gz_truncar(linhas)
        self.assertTrue(r["truncado"])
        self.assertEqual(r["total_linhas"], 600)
        self.assertEqual(len(r["linhas"]),
                         self.ferramenta._GZ_RELATORIO_MAX_LINHAS)
        self.assertIn("NÃO trate", r["aviso"])

    def test_sem_truncagem_nao_polui(self):
        r = self.ferramenta._gz_truncar([{"codigo": "1"}])
        self.assertFalse(r["truncado"])
        self.assertNotIn("aviso", r)


@tagged("post_install", "-at_install", "gz_contabil")
class TestDatasBloqueio(_BaseContabil):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.definir = cls._ferramenta("datas_bloqueio_definir")
        cls.consultar = cls._ferramenta("datas_bloqueio_consultar")

    def test_consulta_devolve_as_quatro_datas(self):
        r = self.consultar.execute({})
        self.assertTrue(r["empresas"])
        for campo in ("sale_lock_date", "purchase_lock_date",
                      "tax_lock_date", "hard_lock_date"):
            self.assertIn(campo, r["empresas"][0])

    def test_definir_sem_data_alguma_e_recusado(self):
        with self.assertRaises(UserError) as ctx:
            self.definir.execute({})
        self.assertIn("ao menos uma data", str(ctx.exception))

    def test_hard_lock_exige_confirmacao_explicita(self):
        """É via de mão única: o Odoo não permite recuar a data depois.
        Confirmar antes é a diferença entre decisão e acidente."""
        if "account.lock.date" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        with self.assertRaises(UserError) as ctx:
            self.definir.execute({"hard_lock_date": "2020-01-31"})
        msg = str(ctx.exception)
        # A mensagem diz "NÃO PODE SER RECUADA", que é mais concreto que
        # a palavra "irreversível" — quem lê entende a consequência sem
        # precisar do termo técnico. O teste segue o texto real.
        self.assertIn("NÃO PODE SER RECUADA", msg.upper())
        self.assertIn("TODOS OS USUÁRIOS", msg.upper())
        self.assertIn("confirmar_hard", msg)

    def test_data_reversivel_nao_exige_confirmacao(self):
        if "account.lock.date" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        alvo = fields.Date.to_date("2020-01-31")
        r = self.definir.execute({"sale_lock_date": str(alvo)})
        self.assertTrue(r["sucesso"])
        self.assertEqual(r["depois"]["sale_lock_date"], str(alvo))

    def test_retorno_mostra_antes_e_depois(self):
        """Sem o antes, não há como saber o que a chamada mudou."""
        if "account.lock.date" not in self.env:
            self.skipTest("base_accounting_kit não instalado.")
        r = self.definir.execute({"purchase_lock_date": "2020-02-29"})
        self.assertIn("antes", r)
        self.assertIn("depois", r)
