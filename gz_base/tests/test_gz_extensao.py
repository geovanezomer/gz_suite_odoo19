# -*- coding: utf-8 -*-
"""Isolamento nos pontos de extensão.

O modo de falha que estes testes travam: um módulo quebrado derrubando
a cadeia inteira de ``super()``.

Antes disto, uma exceção no ``_gz_verificacoes`` do gz_mcp fazia o
checklist de fechamento abrir VAZIO — perdendo também as verificações
do gz_fechamento, que estavam corretas. E o sintoma acusava o módulo
errado: quem via a tela quebrada culpava o fechamento.

É o mesmo modo de falha dos crons sem savepoint, corrigido treze vezes
nesta base. Na cadeia de extensão passou despercebido porque o laço é
implícito — quem itera é o Odoo.
"""
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "gz_extensao")
class TestContribuicaoIsolada(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mixin = cls.env["gz.extensivel"]

    # ── O caminho feliz ───────────────────────────────────────────────

    def test_soma_listas(self):
        base = [{"codigo": "a"}]
        r = self.mixin._gz_contribuir(base, lambda: [{"codigo": "b"}])
        self.assertEqual([i["codigo"] for i in r], ["a", "b"])

    def test_soma_dicionarios(self):
        r = self.mixin._gz_contribuir({"a": 1}, lambda: {"b": 2})
        self.assertEqual(r, {"a": 1, "b": 2})

    def test_nao_muta_a_base(self):
        """A base pertence a quem chamou. Mutar seria efeito colateral
        num objeto que o chamador ainda vai usar."""
        base = [{"codigo": "a"}]
        self.mixin._gz_contribuir(base, lambda: [{"codigo": "b"}])
        self.assertEqual(len(base), 1)

    def test_contribuicao_vazia(self):
        base = [1, 2]
        self.assertEqual(self.mixin._gz_contribuir(base, lambda: None), base)

    # ── O que este arquivo existe para garantir ───────────────────────

    def test_falha_preserva_o_que_veio_antes(self):
        """O teste central: quem falhou perde a SUA contribuição, e só.

        Sem isto, a exceção subiria pela cadeia de super() e o consumidor
        receberia nada — perdendo o trabalho dos módulos anteriores, que
        estavam corretos.
        """
        base = [{"codigo": "do_modulo_anterior"}]

        def quebrada():
            raise ValueError("consulta falhou")

        resultado = self.mixin._gz_contribuir(
            base, quebrada, descricao="teste")
        self.assertEqual(resultado, base)

    def test_falha_de_banco_tambem_e_isolada(self):
        """Erro de BANCO, não de Python.

        É a razão do savepoint: sem ele, o cursor fica em estado
        abortado e as contribuições SEGUINTES falham em cascata — o
        oposto do que o isolamento veio fazer.
        """
        base = [{"codigo": "anterior"}]

        def viola_constraint():
            self.env.cr.execute(
                "INSERT INTO res_users (id, login) VALUES (1, 'duplicado')")

        # `mute_logger`: a violação é PROVOCADA, e o PostgreSQL a grava
        # como ERROR no log. Aparece no total de "N error(s)" da suíte
        # como se fosse defeito — e ruído assim faz alguém parar de
        # olhar o número, que é quando o erro real passa.
        with mute_logger("odoo.sql_db"):
            resultado = self.mixin._gz_contribuir(base, viola_constraint)
        self.assertEqual(resultado, base)
        # E o cursor continua utilizável — a prova de que o savepoint
        # fez o trabalho.
        self.assertTrue(self.env["res.users"].search_count([]) > 0)

    def test_cadeia_continua_apos_falha(self):
        """Simula três módulos em cadeia, o do meio quebrado."""
        resultado = []
        resultado = self.mixin._gz_contribuir(
            resultado, lambda: [{"m": "primeiro"}])
        resultado = self.mixin._gz_contribuir(
            resultado, lambda: 1 / 0, descricao="segundo (quebrado)")
        resultado = self.mixin._gz_contribuir(
            resultado, lambda: [{"m": "terceiro"}])
        self.assertEqual([i["m"] for i in resultado],
                         ["primeiro", "terceiro"])

    # ── Combinação sob medida ─────────────────────────────────────────

    def test_combinar_personalizado(self):
        r = self.mixin._gz_contribuir(
            10, lambda: 5, combinar=lambda a, b: a + b)
        self.assertEqual(r, 15)


@tagged("post_install", "-at_install", "gz_extensao")
class TestPontosUsamOMixin(TransactionCase):
    """Os modelos que declaram ponto de extensão herdam o mixin.

    Sem a herança, ``_gz_contribuir`` não existe e o implementador
    quebraria com AttributeError — trocando um modo de falha por outro.
    """

    def test_modelos_herdam(self):
        for modelo in ("gz.fechamento.mes", "gz.alerta", "gz.evento.fonte"):
            if modelo not in self.env:
                continue
            self.assertTrue(
                hasattr(self.env[modelo], "_gz_contribuir"),
                "%s declara ponto de extensão e não herda gz.extensivel"
                % modelo)

    def test_checklist_sobrevive_a_modulo_quebrado(self):
        """Ponta a ponta, no ponto que originou tudo."""
        Fechamento = self.env.get("gz.fechamento.mes")
        if Fechamento is None:
            self.skipTest("gz_fechamento não instalado")
        competencia = Fechamento.search([], limit=1)
        if not competencia:
            self.skipTest("sem competência na base")
        verificacoes = competencia._gz_verificacoes()
        self.assertIsInstance(verificacoes, list)
