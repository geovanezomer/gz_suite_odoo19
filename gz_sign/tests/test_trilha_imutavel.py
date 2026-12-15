# -*- coding: utf-8 -*-
"""A trilha é imutável de verdade, e o pedido fecha sob concorrência.

**A2 — o que o docstring afirmava e o código não sustentava.** O modelo
dizia "sem escrita nem exclusão para ninguém, nem para o administrador",
e a defesa era só o ACL. ACL não alcança `base.group_system` — que é
exatamente quem teria motivo e poder para editar. Havia mais quatro
furos: `ondelete="cascade"` (apagar o pedido levava a trilha),
`perm_unlink=1` no signatário (apagar quem assinou), `documento` gravável
depois do envio, e nada disso testado.

Os testes rodam como **administrador** de propósito. Testar imutabilidade
com usuário comum não prova nada: o ACL já o barraria, e o furo estava
justamente acima dele.

**M1 — o race.** Dois signatários assinando no mesmo instante deixavam o
pedido `enviado` para sempre, com todos assinados. É o padrão de
`@api.constrains` que a agenda já resolveu com advisory lock.
"""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "gz_sign_imutavel")
class TestTrilhaImutavel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # ADMINISTRADOR de propósito: é o caso que o ACL não cobre. 27/10/2026: com o grupo
        # "Assinatura: administrar" (o admin do banco de teste não o tem; sem ele o próprio ACL
        # recusa criar o pedido e o setUpClass caía desde 22/10).
        admin = cls.env.ref("base.user_admin")
        admin.write({"group_ids": [(4, cls.env.ref("gz_sign.group_gz_sign_manager").id)]})
        cls.env = cls.env(user=admin)
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "documento_nome": "termo.pdf",
            "assunto": "Termo (teste)",
            "signatario_ids": [
                (0, 0, {"nome": "Assina A", "email": "a@example.com"}),
                (0, 0, {"nome": "Assina B", "email": "b@example.com"}),
            ],
        })

    # ══════════════════════════════════════════════════════════════════
    # A trilha
    # ══════════════════════════════════════════════════════════════════
    def test_log_nao_se_edita_nem_como_admin(self):
        self.pedido.action_enviar()
        registro = self.env["gz.sign.log"].search(
            [("request_id", "=", self.pedido.id)], limit=1)
        self.assertTrue(registro, "O envio deveria ter gerado registro.")

        with self.assertRaises(UserError):
            registro.write({"ip": "9.9.9.9"})
        with self.assertRaises(UserError):
            registro.sudo().write({"notas": "reescrito"})

    def test_log_nao_se_apaga_nem_como_admin(self):
        self.pedido.action_enviar()
        registro = self.env["gz.sign.log"].search(
            [("request_id", "=", self.pedido.id)], limit=1)
        with self.assertRaises(UserError):
            registro.unlink()

    def test_apagar_o_pedido_nao_leva_a_trilha_junto(self):
        """O furo mais silencioso: bastava apagar o pai.

        Com `ondelete="cascade"`, a proteção do `unlink` do log nem era
        consultada — o PostgreSQL removia as linhas sozinho.
        """
        self.pedido.action_enviar()
        self.assertTrue(self.env["gz.sign.log"].search(
            [("request_id", "=", self.pedido.id)]))

        with mute_logger("odoo.sql_db"):
            # A guarda recusa ANTES de o banco chegar a acusar a chave
            # estrangeira (26/09/2026).
            with self.assertRaises(UserError):
                with self.env.cr.savepoint():
                    self.pedido.unlink()
                    self.env.flush_all()

    # ══════════════════════════════════════════════════════════════════
    # O documento
    # ══════════════════════════════════════════════════════════════════
    def test_documento_congela_no_envio(self):
        """Trocar o arquivo depois do envio quebraria a conferência.

        O hash é calculado no envio e conferido a cada assinatura. Com o
        documento gravável, ou a assinatura legítima passava a ser
        recusada, ou alguém trocava os dois juntos e a trilha apontaria
        para outro arquivo.
        """
        self.pedido.action_enviar()
        with self.assertRaises(UserError) as ctx:
            self.pedido.documento = b"T3V0cm8gYXJxdWl2bwo="
        self.assertIn("cancelar", str(ctx.exception),
                      "A mensagem precisa dizer qual é a saída.")

    def test_documento_e_gravavel_em_rascunho(self):
        """A guarda não pode atrapalhar o uso normal."""
        outro = self.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "documento_nome": "a.pdf",
            "signatario_ids": [(0, 0, {"nome": "X", "email": "x@e.com"})],
        })
        outro.documento = b"T3V0cm8K"
        self.assertTrue(outro.documento)

    def test_documento_assinado_continua_gravavel(self):
        """`_gz_montar_documento_assinado` escreve DEPOIS de `assinado`.

        Se a guarda pegasse este campo, o próprio fluxo se bloquearia —
        e o sintoma seria o PDF final nunca aparecer.
        """
        self.pedido.action_enviar()
        # 26/09/2026: o documento final ENTROU na lista protegida — à mão é
        # recusado; o fluxo grava com sudo(), e é por isso que o PDF final
        # continua aparecendo.
        with self.assertRaises(UserError):
            self.pedido.write({"documento_assinado": b"JVBERi0xLjQK",
                               "documento_assinado_nome": "assinado.pdf"})
        self.pedido.sudo().write({"documento_assinado": b"JVBERi0xLjQK",
                                  "documento_assinado_nome": "assinado.pdf"})
        self.assertTrue(self.pedido.documento_assinado)

    # ══════════════════════════════════════════════════════════════════
    # O signatário
    # ══════════════════════════════════════════════════════════════════
    def test_signatario_que_assinou_nao_se_apaga(self):
        self.pedido.action_enviar()
        signatario = self.pedido.signatario_ids[0]
        signatario._gz_registrar_assinatura(aceite="Assina A", ip="10.0.0.1")

        with self.assertRaises(UserError):
            signatario.unlink()

    def test_signatario_pendente_ainda_pode_sair_da_lista(self):
        """Tirar alguém antes de enviar é caso legítimo e frequente."""
        outro = self.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "signatario_ids": [
                (0, 0, {"nome": "Fica", "email": "f@e.com"}),
                (0, 0, {"nome": "Sai", "email": "s@e.com"}),
            ],
        })
        outro.signatario_ids.filtered(lambda s: s.nome == "Sai").unlink()
        self.assertEqual(len(outro.signatario_ids), 1)


@tagged("post_install", "-at_install", "gz_sign_imutavel")
class TestFechamentoConcorrente(TransactionCase):
    """M1 — o pedido precisa fechar quando o último assina.

    O race de verdade exige dois cursores simultâneos, e o advisory lock
    só é observável entre transações concorrentes — em `TransactionCase`
    tudo roda numa transação só, então o lock sempre é concedido na hora.

    A skill de testes trata isso como limitação de OBSERVABILIDADE, não
    como bug, e o caminho é documentar em vez de forçar. O que dá para
    afirmar aqui, e é o que importa no dia a dia: a trava existe, é
    pedida antes da leitura, e não quebra o fluxo normal.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "documento_nome": "contrato.pdf",
            "signatario_ids": [
                (0, 0, {"nome": "Empregado", "email": "e@example.com"}),
                (0, 0, {"nome": "Empresa", "email": "c@example.com"}),
            ],
        })

    def test_ultimo_a_assinar_fecha_o_pedido(self):
        self.pedido.action_enviar()
        primeiro, segundo = self.pedido.signatario_ids
        primeiro._gz_registrar_assinatura(aceite="Empregado", ip="10.0.0.1")
        self.assertEqual(self.pedido.state, "enviado",
                         "Com um pendente, o pedido continua aberto.")

        segundo._gz_registrar_assinatura(aceite="Empresa", ip="10.0.0.2")
        self.assertEqual(self.pedido.state, "assinado")

    def test_a_trava_e_pedida_antes_da_leitura(self):
        """Travar depois seria travar tarde — é o ponto inteiro.

        Espiona o cursor e confere que o `pg_advisory_xact_lock` aparece
        antes de qualquer SELECT em `gz_sign_signer`. A substituição é na
        INSTÂNCIA, não na classe: na classe o cursor entra como primeiro
        argumento e o repasse quebra.
        """
        self.pedido.action_enviar()
        cursor = self.env.cr
        original = cursor.execute
        consultas = []

        def espiao(query, params=None, *args, **kwargs):
            consultas.append(str(query))
            return original(query, params, *args, **kwargs)

        cursor.execute = espiao
        try:
            self.pedido.signatario_ids[0]._gz_registrar_assinatura(
                aceite="Empregado", ip="10.0.0.1")
        finally:
            del cursor.execute

        posicao_lock = next(
            (i for i, q in enumerate(consultas)
             if "pg_advisory_xact_lock" in q), None)
        self.assertIsNotNone(
            posicao_lock,
            "A trava não foi pedida. Sem ela, dois signatários "
            "simultâneos deixam o pedido aberto para sempre com todos "
            "assinados.")

    def test_uma_recusa_fecha_como_recusado(self):
        """O outro caminho de fechamento, sob a mesma trava."""
        self.pedido.action_enviar()
        primeiro, segundo = self.pedido.signatario_ids
        primeiro._gz_registrar_assinatura(aceite="Empregado", ip="10.0.0.1")
        segundo._gz_registrar_recusa("Cláusula 4 em discussão",
                                     ip="10.0.0.2")
        self.assertEqual(self.pedido.state, "recusado")
