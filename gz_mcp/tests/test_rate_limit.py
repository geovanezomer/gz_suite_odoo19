# -*- coding: utf-8 -*-
"""O teto de requisições vale para o servidor, não para o processo.

**A5.** O limitador vivia num dict de módulo (`bot_auth._rate_store`). O
Odoo roda com vários workers, cada um processo separado com o seu próprio
dict: o VPS roda `workers = 2`, e um teto de 30/min autorizava 60/min. E
o contador sumia a cada restart, devolvendo o acesso a quem estava sendo
barrado.

Nada disso produzia sintoma. Em desenvolvimento há um worker só, então
tudo parecia funcionar — que é exatamente por que o mesmo defeito já
apareceu duas vezes neste portfólio: no limitador do WhatsApp (200/h com
4 workers autorizava 800) e no contador de pedidos de código do paciente.

**Por que o teste não simula workers.** Não dá, e não precisa: o que se
afirma aqui é que a contagem está EM TABELA, e tabela é compartilhada por
definição. Um teste que tentasse simular processos separados testaria o
PostgreSQL, não este código.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.utils.bot_auth import check_rate_limit


@tagged("post_install", "-at_install", "gz_rate_limit")
class TestRateLimitPersistente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Contador = cls.env["gz.mcp.rate.limit"]

    def test_contagem_fica_na_tabela(self):
        """A regressão exata: memória de processo não protege nada."""
        check_rate_limit("203.0.113.1", self.env)
        registro = self.Contador.search([("origem", "=", "203.0.113.1")])
        self.assertTrue(
            registro,
            "A contagem não foi para a tabela. Em memória, cada worker "
            "tem a sua e o teto vale N vezes mais.")
        self.assertEqual(registro.contagem, 1)

    def test_teto_recusa_a_partir_do_limite(self):
        origem = "203.0.113.2"
        self.Contador.create({
            "origem": origem,
            "janela_inicio": fields.Datetime.now(),
            "contagem": 3,
        })
        self.assertTrue(self.Contador._gz_registrar(origem, 5, 60))
        self.assertTrue(self.Contador._gz_registrar(origem, 5, 60))
        self.assertFalse(
            self.Contador._gz_registrar(origem, 5, 60),
            "A sexta requisição com teto 5 precisa ser recusada.")

    def test_bloqueio_e_contado(self):
        """Distingue erro de configuração de alguém insistindo."""
        origem = "203.0.113.3"
        for _ in range(3):
            self.Contador._gz_registrar(origem, 2, 60)
        registro = self.Contador.search([("origem", "=", origem)])
        self.assertGreaterEqual(registro.bloqueios, 1)

    def test_janela_expirada_reinicia(self):
        """Senão o teto vira banimento permanente."""
        from datetime import timedelta

        origem = "203.0.113.4"
        self.Contador.create({
            "origem": origem,
            "janela_inicio": fields.Datetime.now() - timedelta(minutes=10),
            "contagem": 999,
        })
        self.assertTrue(
            self.Contador._gz_registrar(origem, 5, 60),
            "Passada a janela, a contagem recomeça.")
        registro = self.Contador.search([("origem", "=", origem)])
        self.assertEqual(registro.contagem, 1)

    def test_origens_diferentes_nao_se_afetam(self):
        self.Contador._gz_registrar("203.0.113.5", 1, 60)
        self.assertFalse(self.Contador._gz_registrar("203.0.113.5", 1, 60))
        self.assertTrue(
            self.Contador._gz_registrar("203.0.113.6", 1, 60),
            "O teto de uma origem não pode barrar outra.")

    def test_sem_env_cai_para_a_memoria_sem_quebrar(self):
        """Compatibilidade: `env` é opcional.

        Chamador antigo — ou teste unitário sem ORM — continua
        funcionando com o contador em memória, que protege parcialmente.
        O que não pode é quebrar.
        """
        self.assertIsInstance(check_rate_limit("203.0.113.7"), bool)

    def test_expurgo_tem_teto(self):
        """`search` sem `limit` em cron carrega a tabela inteira.

        É a regra da casa, e vale para o contador como valeu para a
        auditoria e para a idempotência.
        """
        import inspect

        fonte = inspect.getsource(type(self.Contador)._cron_gz_limpar)
        self.assertIn(
            "limit=", fonte,
            "O cron de limpeza precisa de teto por rodada.")
