# -*- coding: utf-8 -*-
"""O estado de lançamento reflete a fatura, não uma cópia.

**O defeito.** `estado_lancamento` era campo armazenado, escrito no
lançamento e nunca revisto. Voltar a fatura a provisório e EXCLUÍ-LA
limpava o `move_id` — mas o estado continuava 'lancada'.

A nota ficava num limbo: sem fatura, marcada como lançada, e a trava do
`action_lancar` impedia refazer. O operador via "Lançada" numa nota que
não existia em lugar nenhum da contabilidade.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_estado_lancamento")
class TestEstadoLancamento(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.parceiro = cls.env["res.partner"].create({"name": "Forn Estado"})

    def _nota(self, sufixo=1):
        return self.Nota.create({
            "chave": "4226" + str(sufixo).zfill(40),
            "company_id": self.env.company.id,
            "emitente_cnpj": "80727977000144",
            "emitente_nome": "Fornecedor Estado",
            "valor_total": 100.0,
            "tipo_documento": "nfse",
        })

    def _fatura(self):
        return self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.parceiro.id,
        })

    # ── O caso relatado ──────────────────────────────────────────────

    def test_excluir_a_fatura_libera_a_nota(self):
        """**O defeito exato que foi relatado.**

        Lançar, voltar a provisório, excluir — e a nota precisa voltar
        para 'A lançar', não ficar presa em 'Lançada'.
        """
        nota = self._nota(1)
        fatura = self._fatura()
        nota.move_id = fatura.id
        self.assertEqual(nota.estado_lancamento, "lancada")

        fatura.unlink()
        nota.invalidate_recordset()
        self.assertFalse(nota.move_id)
        self.assertEqual(
            nota.estado_lancamento, "pendente",
            "sem fatura, a nota tem de voltar para 'A lançar'")

    def test_o_unlink_e_o_gatilho_que_faltava(self):
        """**Por que a primeira correção não bastou.**

        `ondelete='set null'` é restrição do POSTGRES: ao excluir a
        fatura, o banco zera a coluna por SQL e o ORM não participa. O
        `@api.depends('move_id')` nunca dispara, e o estado fica
        'lancada' com `move_id` vazio.

        Tornar o campo computado estava certo — faltava quem chamasse o
        compute. Este teste falha se alguém remover o `unlink` do
        `account.move`.
        """
        nota = self._nota(9)
        fatura = self._fatura()
        nota.move_id = fatura.id
        self.assertEqual(nota.estado_lancamento, "lancada")

        fatura.unlink()

        # SEM invalidate manual: é isso que prova o gatilho. Se o
        # `unlink` não recalculasse, o valor em cache continuaria
        # 'lancada' — exatamente o sintoma relatado.
        self.assertEqual(
            nota.estado_lancamento, "pendente",
            "o unlink de account.move precisa recalcular o estado das "
            "notas vinculadas")

    def test_apos_excluir_o_lancamento_e_permitido(self):
        """A trava não pode sobreviver à fatura que a justificava."""
        nota = self._nota(2)
        fatura = self._fatura()
        nota.move_id = fatura.id
        fatura.unlink()
        nota.invalidate_recordset()
        # `action_lancar` vai falhar adiante por outros motivos (sem
        # XML, sem ciência), mas NÃO pela trava de já estar vinculada.
        try:
            nota.action_lancar()
        except UserError as erro:
            self.assertNotIn("já está vinculada", str(erro))

    # ── A decisão humana é preservada ────────────────────────────────

    def test_ignorada_sobrevive_ao_recompute(self):
        """**A sutileza que quase passou.**

        O estado deixou de ser a fonte da informação "ignorada" — agora
        é `gz_ignorada`. Sem esse campo, marcar como ignorada seria
        desfeito no primeiro recompute, e a decisão humana se perderia.
        """
        nota = self._nota(3)
        nota.action_ignorar()
        self.assertTrue(nota.gz_ignorada)
        self.assertEqual(nota.estado_lancamento, "ignorada")
        nota.invalidate_recordset()
        self.assertEqual(nota.estado_lancamento, "ignorada")

    def test_ignorada_vence_a_ausencia_de_fatura(self):
        """Ignorada sem fatura continua ignorada, não vira pendente."""
        nota = self._nota(4)
        nota.action_ignorar()
        self.assertFalse(nota.move_id)
        self.assertEqual(nota.estado_lancamento, "ignorada")

    # ── Vínculo órfão ────────────────────────────────────────────────

    def test_fatura_existente_ainda_bloqueia(self):
        """A trava continua valendo quando a fatura EXISTE.

        Relançar sobre fatura viva criaria documento duplicado.
        """
        nota = self._nota(5)
        nota.move_id = self._fatura().id
        with self.assertRaises(UserError) as ctx:
            nota.action_lancar()
        msg = str(ctx.exception)
        self.assertIn("já está vinculada", msg)
        # A mensagem precisa dizer o CAMINHO, senão o operador trava.
        self.assertIn("provisório", msg)

    def test_estado_e_filtravel(self):
        """`store=True` é o que permite filtrar e agrupar na lista.

        Computado sem store obrigaria a percorrer 892 registros em
        Python a cada abertura da tela.
        """
        self.assertTrue(
            self.Nota._fields["estado_lancamento"].store,
            "sem store, o filtro 'A lançar' da lista deixaria de "
            "funcionar")
