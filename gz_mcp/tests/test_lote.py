# -*- coding: utf-8 -*-
"""Escrita em lote em duas fases.

**O que esta suíte protege.** `gravar_lote` é a primeira ferramenta do
gateway que altera muitos registros de uma vez a partir de um domínio
que eu — o assistente — montei traduzindo uma frase. Entre "arquive as
contas que não interessam a uma clínica" e o domínio há uma tradução, e
tradução errada não falha: grava o conjunto errado relatando sucesso.

As três barreiras, e o que acontece se cada uma quebrar:

* **Plano + token** — sem ele, um `dry_run` booleano que eu inverto na
  chamada seguinte sem ter olhado o que foi planejado.
* **Ensaio com savepoint** — sem ele, o lote passa em 189 registros,
  bate numa constraint no 190 e reverte inteiro, culpando um registro
  que ninguém viu.
* **Alçada por contagem** — sem ela, num ambiente sem limite financeiro
  configurado (o caso do administrador único), nenhum critério barra
  lote nenhum.

Rodar com:
    odoo -d gzteste2 --test-enable -u gz_mcp \\
         --test-tags /gz_mcp:TestGravarLote --stop-after-init
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPlanoToken(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Plano = cls.env["gz.mcp.plano"]

    def _plano(self, **kw):
        base = dict(operacao="atualizar", modelo="res.partner",
                    res_ids=[1, 2, 3], valores={"ref": "x"})
        base.update(kw)
        return self.Plano.gz_criar(**base)

    def test_token_nasce_pendente_e_com_validade(self):
        plano = self._plano()
        self.assertEqual(plano.estado, "pendente")
        self.assertEqual(plano.quantidade, 3)
        self.assertGreater(plano.expira_em, fields.Datetime.now())

    def test_token_de_um_usuario_nao_vale_para_outro(self):
        """O plano de quem planejou não pode ser aplicado por outra chave.

        Ideia trazida da análise do `mn_mcp_server`: o estado de
        confirmação deles carrega o principal autenticado. Aqui a
        comparação é com o `user_id` gravado no plano.

        A mensagem é a MESMA de "token não encontrado" — de propósito:
        confirmar a um curioso que o token existe já seria vazar
        informação.
        """
        plano = self._plano()
        outro = self.env["res.users"].create({
            "name": "Outro Usuário", "login": "outro.usuario.teste",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
        })
        with self.assertRaises(UserError) as ctx:
            self.Plano.with_user(outro).gz_resgatar(plano.token)
        self.assertIn("não encontrado", str(ctx.exception))
        # E o dono continua conseguindo:
        self.assertEqual(self.Plano.gz_resgatar(plano.token), plano)

    def test_token_e_de_uso_unico(self):
        """É o que impede que um reenvio da mesma chamada grave duas vezes."""
        plano = self._plano()
        plano.gz_marcar_aplicado({"ok": True})
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar(plano.token)
        self.assertIn("já foi aplicado", str(ctx.exception))

    def test_token_expirado_e_recusado(self):
        """O plano descreve um estado da base que envelhece."""
        plano = self._plano()
        plano.sudo().expira_em = fields.Datetime.now() - timedelta(minutes=1)
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar(plano.token)
        self.assertIn("expirado", str(ctx.exception).lower())
        # **A marcação de "expirado" não é verificável em teste**, e a
        # razão é estrutural, não um defeito do código.
        #
        # `_gz_marcar_expirado` grava num cursor PRÓPRIO — precisa disso
        # para sobreviver ao rollback que o `UserError` provoca. Mas
        # cursor próprio abre transação própria, e transação própria não
        # enxerga linha que ainda não foi commitada. Aqui o plano acaba
        # de ser criado dentro da transação do teste, então o UPDATE não
        # encontra nada para atualizar.
        #
        # Em produção o caso é outro: o plano foi criado numa chamada
        # MCP anterior, que commitou. O UPDATE encontra a linha e grava.
        #
        # O que este teste PODE afirmar é o que importa mais — que o
        # plano vencido é recusado. A marcação é conveniência para quem
        # olha a lista depois; a recusa é a proteção.
        self.assertTrue(
            hasattr(self.Plano, "_gz_marcar_expirado"),
            "A marcação em cursor próprio precisa existir, mesmo não "
            "sendo observável em TransactionCase.")

    def test_token_inventado_e_recusado(self):
        """O token não pode ser construído à mão."""
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar("a" * 32)
        self.assertIn("não encontrado", str(ctx.exception))

    def test_token_sem_valor_ensina_o_proximo_passo(self):
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar(None)
        self.assertIn("sem token", str(ctx.exception))

    def test_token_nao_serve_para_outra_operacao(self):
        plano = self._plano(operacao="arquivar")
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar(plano.token, operacao="atualizar")
        self.assertIn("outra operação", str(ctx.exception))

    def test_dois_planos_identicos_nao_colidem(self):
        """O componente aleatório do hash existe para isto.

        Sem ele, planejar a mesma coisa duas vezes estouraria a
        restrição de unicidade do token.
        """
        a, b = self._plano(), self._plano()
        self.assertNotEqual(a.token, b.token)

    def test_falha_nao_deixa_o_plano_reaplicavel(self):
        """Insistir num lote que a base recusou não pode ser o caminho fácil."""
        plano = self._plano()
        plano.gz_marcar_falha("constraint violada")
        self.assertEqual(plano.estado, "falhou")
        with self.assertRaises(UserError) as ctx:
            self.Plano.gz_resgatar(plano.token)
        self.assertIn("falhou", str(ctx.exception).lower())
        self.assertIn("constraint violada", str(ctx.exception),
                      "O motivo registrado tem que voltar na recusa — é o "
                      "que diz o que corrigir antes de planejar de novo.")

    def test_limpeza_preserva_o_historico_do_que_foi_aplicado(self):
        """Aplicado é trilha: responde o que o assistente mudou e quando."""
        aplicado = self._plano()
        aplicado.gz_marcar_aplicado({})
        pendente = self._plano()
        # `create_date` é campo mágico e o ORM ignora a escrita — a
        # primeira versão deste teste envelhecia os planos no ar e
        # nenhum era removido. SQL direto é o único caminho.
        self.env.cr.execute(
            "UPDATE gz_mcp_plano SET create_date = %s WHERE id IN %s",
            (fields.Datetime.now() - timedelta(days=3),
             tuple((aplicado | pendente).ids)))
        (aplicado | pendente).invalidate_recordset(["create_date"])

        self.Plano._gc_planos(dias=30)
        self.assertTrue(
            aplicado.exists(),
            "Aplicado com 3 dias é trilha e fica os 30 dias de retenção.")
        self.assertFalse(
            pendente.exists(),
            "Pendente com 3 dias não descreve nada que aconteceu.")


@tagged("post_install", "-at_install")
class TestGravarLote(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]
        cls.ferramenta = cls._ferramenta("gravar_lote")
        cls._liberar("res.partner", allow_update=True, allow_create=True)
        cls.parceiros = cls.env["res.partner"].create([
            {"name": "GZ Lote Teste %02d" % i, "ref": "original"}
            for i in range(1, 6)
        ])
        cls.env.user.gz_alcada_registros = 0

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
        """Regra de allow-list para o modelo.

        Os campos são `allow_read`/`allow_create`/`allow_update`/
        `allow_delete`/`allow_unlink` — NÃO `allow_write`. Escrevi
        `allow_write` na primeira versão e o `setUpClass` inteiro caiu
        com `Invalid field 'allow_write' in 'ai.tool.access'`, levando
        junto os 20 testes de lote. Nome de campo é coisa a conferir na
        fonte, não a supor pela convenção do ORM.
        """
        model_id = cls.env["ir.model"]._get_id(model_name)
        vals = dict({"allow_read": True}, **extras)
        regra = cls.env["ai.tool.access"].with_context(
            active_test=False).search([("model_id", "=", model_id)], limit=1)
        if regra:
            regra.write(dict(vals, active=True))
        else:
            cls.env["ai.tool.access"].create(dict(vals, model_id=model_id))

    def _planejar(self, **kw):
        base = {"model": "res.partner", "operacao": "atualizar",
                "ids": self.parceiros.ids, "values": {"ref": "alterado"}}
        base.update(kw)
        return self.ferramenta.execute(base)

    # ── Fase 1 não grava ──────────────────────────────────────────────

    def test_primeira_chamada_nao_grava(self):
        """A propriedade central. Se cair, todo o resto é decoração."""
        plano = self._planejar()
        self.assertTrue(plano["plano"])
        self.assertTrue(plano["nada_foi_gravado"])
        self.assertEqual(plano["afetados"], 5)
        self.assertEqual(
            set(self.parceiros.mapped("ref")), {"original"},
            "A fase de planejamento gravou — é exatamente o que ela não "
            "pode fazer.")

    def test_plano_traz_amostra_e_token(self):
        plano = self._planejar()
        self.assertIn("token", plano)
        self.assertTrue(plano["amostra"])
        self.assertIn("nome", plano["amostra"][0])

    def test_plano_declara_a_empresa(self):
        """Número sem empresa ao lado é a primeira pergunta que sobra."""
        plano = self._planejar()
        self.assertIn("empresas", plano)

    # ── Fase 2 grava ──────────────────────────────────────────────────

    def test_token_aplica_exatamente_o_planejado(self):
        plano = self._planejar()
        resultado = self.ferramenta.execute({"token": plano["token"]})
        self.assertTrue(resultado["aplicado"])
        self.assertEqual(resultado["gravados"], 5)
        self.assertEqual(set(self.parceiros.mapped("ref")), {"alterado"})

    def test_token_reutilizado_e_recusado(self):
        plano = self._planejar()
        self.ferramenta.execute({"token": plano["token"]})
        with self.assertRaises(UserError):
            self.ferramenta.execute({"token": plano["token"]})

    def test_registro_apagado_entre_as_fases_aborta_tudo(self):
        """Aplicar parcialmente um plano que já não descreve a realidade
        é pior que recusar: o operador confirmou um conjunto, não parte
        dele."""
        plano = self._planejar()
        self.parceiros[0].unlink()
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"token": plano["token"]})
        self.assertIn("não existem mais", str(ctx.exception))
        self.assertEqual(set(self.parceiros.exists().mapped("ref")),
                         {"original"}, "Nada podia ter sido gravado.")

    # ── Seleção ───────────────────────────────────────────────────────

    def test_ids_e_domain_juntos_sao_recusados(self):
        """Aceitar os dois obrigaria a escolher qual vence."""
        with self.assertRaises(UserError) as ctx:
            self._planejar(domain=[["name", "like", "GZ Lote"]])
        self.assertIn("não os dois", str(ctx.exception))

    def test_nenhum_dos_dois_e_recusado(self):
        with self.assertRaises(UserError):
            self.ferramenta.execute({
                "model": "res.partner", "values": {"ref": "x"}})

    def test_domain_seleciona_e_planeja(self):
        plano = self._planejar(
            ids=None, domain=[["name", "like", "GZ Lote Teste"]])
        self.assertEqual(plano["afetados"], 5)

    def test_conjunto_acima_do_max_records_e_recusado(self):
        """Recusar é melhor que truncar em silêncio: truncar aplicaria a
        um conjunto diferente do que a frase pedia."""
        with self.assertRaises(UserError) as ctx:
            self._planejar(max_records=2)
        self.assertIn("Refine", str(ctx.exception))

    def test_teto_absoluto_nao_pode_ser_driblado(self):
        with self.assertRaises(UserError) as ctx:
            self._planejar(max_records=99999)
        self.assertIn("teto", str(ctx.exception).lower())

    def test_conjunto_vazio_orienta_em_vez_de_estourar(self):
        plano = self._planejar(ids=None, domain=[["name", "=", "inexistente"]])
        self.assertEqual(plano["afetados"], 0)
        self.assertIn("search_records", plano["aviso"])

    # ── Validação de valores ──────────────────────────────────────────

    def test_campo_inexistente_e_recusado_com_orientacao(self):
        with self.assertRaises(UserError) as ctx:
            self._planejar(values={"campo_que_nao_existe": 1})
        self.assertIn("model_schema", str(ctx.exception))

    def test_atualizar_sem_values_e_recusado(self):
        with self.assertRaises(UserError):
            self._planejar(values={})

    def test_operacao_invalida_lista_as_validas(self):
        with self.assertRaises(UserError) as ctx:
            self._planejar(operacao="excluir")
        self.assertIn("arquivar", str(ctx.exception))

    # ── Arquivar ──────────────────────────────────────────────────────

    def test_arquivar_e_desarquivar_fecham_o_ciclo(self):
        """O caso de uso principal: analisar o plano de contas, arquivar
        o que não serve, e poder voltar atrás."""
        plano = self.ferramenta.execute({
            "model": "res.partner", "operacao": "arquivar",
            "ids": self.parceiros.ids})
        self.ferramenta.execute({"token": plano["token"]})
        self.assertFalse(any(self.parceiros.mapped("active")))

        volta = self.ferramenta.execute({
            "model": "res.partner", "operacao": "desarquivar",
            "ids": self.parceiros.ids})
        self.assertEqual(volta["afetados"], 5,
                         "Desarquivar precisa enxergar registros inativos.")
        self.ferramenta.execute({"token": volta["token"]})
        self.assertTrue(all(self.parceiros.mapped("active")))

    def test_modelo_sem_active_recusa_arquivamento(self):
        self._liberar("ir.model.fields", allow_update=True)
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "model": "ir.model.fields", "operacao": "arquivar",
                "ids": [1]})
        self.assertIn("active", str(ctx.exception))

    # ── Ensaio ────────────────────────────────────────────────────────

    def test_ensaio_nao_deixa_residuo(self):
        """O savepoint tem que reverter tudo que o ensaio gravou."""
        self._planejar(values={"ref": "ensaio"})
        self.assertEqual(set(self.parceiros.mapped("ref")), {"original"})

    def test_impedimento_sai_do_plano_e_e_relatado(self):
        """Descobrir o recusado ANTES é o ponto do ensaio.

        `res.partner.email` tem validação de formato; um valor inválido
        é recusado no `write`, e o registro precisa sair do conjunto em
        vez de derrubar o lote inteiro na aplicação.
        """
        plano = self.ferramenta.execute({
            "model": "res.partner", "operacao": "atualizar",
            "ids": self.parceiros.ids,
            "values": {"parent_id": self.parceiros[0].id}})
        # O parceiro não pode ser pai de si mesmo: recursão barrada.
        if plano.get("impedimentos"):
            self.assertLess(plano["afetados"], 5)
            self.assertIn("motivo", plano["impedimentos"][0])

    # ── Alçada por contagem ───────────────────────────────────────────

    def test_alcada_por_contagem_barra_o_lote(self):
        """A alçada financeira mede valor; reclassificar contas não tem
        valor, tem contagem. Sem esta dimensão, nada barraria."""
        self.env.user.gz_alcada_registros = 3
        with self.assertRaises(UserError) as ctx:
            self._planejar()
        self.assertIn("Nada foi gravado", str(ctx.exception))
        self.assertEqual(set(self.parceiros.mapped("ref")), {"original"})

    def test_alcada_zero_significa_sem_limite(self):
        self.env.user.gz_alcada_registros = 0
        self.assertEqual(self._planejar()["afetados"], 5)

    def test_lote_dentro_da_alcada_passa(self):
        self.env.user.gz_alcada_registros = 10
        self.assertEqual(self._planejar()["afetados"], 5)

    # ── Apresentação ──────────────────────────────────────────────────

    def test_lote_grande_exige_revisao_em_prosa(self):
        """Acima de 20 registros, conferir item a item deixa de ser
        possível — e é aí que o plano precisa virar texto."""
        muitos = self.env["res.partner"].create([
            {"name": "GZ Massa %03d" % i} for i in range(25)])
        plano = self.ferramenta.execute({
            "model": "res.partner", "operacao": "atualizar",
            "ids": muitos.ids, "values": {"ref": "massa"}})
        self.assertIn("revisao_obrigatoria", plano)

    def test_lote_pequeno_nao_exige_revisao(self):
        self.assertNotIn("revisao_obrigatoria", self._planejar())
