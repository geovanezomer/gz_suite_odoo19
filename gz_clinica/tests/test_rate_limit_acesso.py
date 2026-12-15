# -*- coding: utf-8 -*-
"""O teto de pedidos de código, exercido com o CPF como ele é gravado.

**Por que este arquivo é o próprio bug.** `gz_pode_pedir_codigo` existia,
tinha docstring explicando por que a contagem mora no banco, e nunca foi
testada — grep do nome em `gz_clinica/tests/` voltava vazio.

A busca era `[("paciente_id.vat", "like", cpf_digitos[:9])]`. O l10n_br
grava o CPF FORMATADO (`529.982.247-25`) e o app manda só dígitos, então
`LIKE '%529982247%'` nunca casava. A função devolvia True em toda chamada,
e o teto de 5 pedidos por hora NUNCA se aplicou: `/acesso/solicitar`
disparava WhatsApp sem limite contra o telefone de qualquer paciente.

O detalhe que faz este teste valer: o parceiro é criado com o VAT
**formatado**, que é como o l10n_br grava. Um teste que gravasse só
dígitos passaria contra o código quebrado — e teria dado a falsa
segurança de cobertura.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_rate_limit_acesso")
class TestRateLimitAcesso(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Acesso = cls.env["gz.clinica.paciente.acesso"]

        # VAT FORMATADO — é a forma que o l10n_br grava, e a que quebrava
        # o LIKE. CPFs válidos, para não esbarrar em validação do módulo
        # brasileiro caso ela esteja ativa.
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Teto (teste)",
            "vat": "529.982.247-25",
            "phone": "+5548999990000",
        })
        cls.outro = cls.env["res.partner"].create({
            "name": "Outro Paciente (teste)",
            "vat": "111.444.777-35",
            "phone": "+5548999990001",
        })
        # Token e validade são obrigatórios no modelo (26/09/2026).
        from datetime import timedelta
        from odoo import fields as _f
        cls.acesso = cls.Acesso.sudo().create({
            "paciente_id": cls.paciente.id, "token": "tok-rate-limit-teste",
            "validade": _f.Datetime.now() + timedelta(days=1)})

    # ══════════════════════════════════════════════════════════════════
    def test_cpf_formatado_encontra_o_registro(self):
        """A regressão exata: dígitos consultam VAT formatado.

        Falha contra o código antigo — que é o critério de um teste
        valer alguma coisa.
        """
        self.acesso.write({
            "pedidos_janela": 99,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertFalse(
            self.Acesso.gz_pode_pedir_codigo("52998224725", 5),
            "O acesso tem 99 pedidos na janela e mesmo assim passou — "
            "sinal de que a busca não encontrou o registro. É o defeito "
            "do LIKE contra VAT formatado.")

    def test_cpf_com_pontuacao_tambem_e_aceito(self):
        """O app manda dígitos, mas o painel pode mandar formatado."""
        self.acesso.write({
            "pedidos_janela": 99,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertFalse(
            self.Acesso.gz_pode_pedir_codigo("529.982.247-25", 5))

    def test_abaixo_do_teto_passa(self):
        self.acesso.write({
            "pedidos_janela": 4,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertTrue(self.Acesso.gz_pode_pedir_codigo("52998224725", 5))

    def test_no_teto_recusa(self):
        self.acesso.write({
            "pedidos_janela": 5,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertFalse(self.Acesso.gz_pode_pedir_codigo("52998224725", 5))

    def test_janela_expirada_zera(self):
        """Passada a hora, a contagem recomeça — senão o teto vira banimento."""
        self.acesso.write({
            "pedidos_janela": 99,
            "pedidos_desde": fields.Datetime.now() - timedelta(hours=2),
        })
        self.assertTrue(self.Acesso.gz_pode_pedir_codigo("52998224725", 5))

    def test_teto_de_um_nao_afeta_o_outro(self):
        """Contagem por CPF, não global.

        Sem isto, um paciente insistente bloquearia a clínica inteira.
        """
        self.acesso.write({
            "pedidos_janela": 99,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertTrue(
            self.Acesso.gz_pode_pedir_codigo("11144477735", 5),
            "O teto de um paciente não pode barrar outro.")

    def test_cpf_desconhecido_passa(self):
        """Quem não existe não gasta WhatsApp.

        E barrá-lo criaria diferença de comportamento observável —
        exatamente o que a resposta neutra do endpoint evita.
        """
        self.assertTrue(self.Acesso.gz_pode_pedir_codigo("39053344705", 5))

    def test_cpf_malformado_passa_sem_quebrar(self):
        for entrada in ("", None, "123", "abc", "1234567890123"):
            with self.subTest(entrada=entrada):
                self.assertTrue(self.Acesso.gz_pode_pedir_codigo(entrada, 5))

    # ══════════════════════════════════════════════════════════════════
    # O portão compartilhado — a defesa contra a divergência entre as
    # duas superfícies de autenticação.
    # ══════════════════════════════════════════════════════════════════
    def test_portao_unico_usa_o_teto_do_modelo(self):
        """`gz_dentro_do_limite` sem teto explícito usa o padrão.

        Existe porque havia DUAS rotas para o mesmo fluxo — REST e
        jsonrpc — e o teto vivia só na primeira. A segunda não tinha
        limite nenhum, e a superfície mais fraca definia o teto real.
        """
        self.acesso.write({
            "pedidos_janela": self.Acesso.GZ_LIMITE_CODIGO_HORA,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.assertFalse(self.Acesso.gz_dentro_do_limite("52998224725"))

    def test_contador_incrementa_e_reinicia_a_janela(self):
        """`_gz_contar_pedido` é o outro lado do teto.

        Contar errado tornaria a consulta correta inútil.
        """
        self.acesso.write({
            "pedidos_janela": 3,
            "pedidos_desde": fields.Datetime.now(),
        })
        self.acesso._gz_contar_pedido()
        self.assertEqual(self.acesso.pedidos_janela, 4)

        self.acesso.write({
            "pedidos_desde": fields.Datetime.now() - timedelta(hours=3)})
        self.acesso._gz_contar_pedido()
        self.assertEqual(
            self.acesso.pedidos_janela, 1,
            "Janela expirada reinicia em 1, não continua somando.")
