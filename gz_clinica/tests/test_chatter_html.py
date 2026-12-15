# -*- coding: utf-8 -*-
"""HTML no chatter: as tags têm de renderizar, os valores não.

Origem: a mensagem de receita emitida aparecia no chatter do paciente
com "<b>...</b>" e "<br/>" literais na tela. Duas causas distintas
foram encontradas, e as duas são silenciosas — nada falha, só o texto
sai feio (ou, no caso oposto, seguro demais... ou de menos).

  A) corpo montado como str puro: message_post trata texto simples
     como texto e escapa tudo antes de gravar.
  B) corpo iniciado como Markup e depois somado a um str puro: só o
     trecho somado sai escapado. Foi o caso da triagem, onde os sinais
     vitais vinham depois de um "<br/>" que virava "&lt;br/&gt;".

O teste checa os dois sentidos: a marcação do template sobrevive E o
conteúdo dinâmico continua escapado. Testar só o primeiro deixaria
passar a correção preguiçosa (Markup em volta do texto já interpolado),
que renderiza igual e abre injeção.
"""
from markupsafe import Markup

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_chatter")
class TestChatterHtml(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create({"name": "Paciente HTML"})

    def _ultimo_corpo(self, registro):
        msg = self.env["mail.message"].search(
            [("model", "=", registro._name), ("res_id", "=", registro.id)],
            order="id desc", limit=1)
        return msg.body or ""

    def test_tags_do_template_sobrevivem(self):
        corpo = Markup("💊 <b>%(r)s emitido</b> — %(i)s<br/>Arquivado.") % {
            "r": "Receita Médica", "i": "REC/CON/2026/0001"}
        self.paciente.message_post(body=corpo, subtype_xmlid="mail.mt_note")
        html = self._ultimo_corpo(self.paciente)
        self.assertIn("<b>", html)
        self.assertIn("<br", html)
        self.assertNotIn("&lt;b&gt;", html)

    def test_str_puro_sai_escapado(self):
        """Trava o comportamento que originou o bug — se um dia deixar
        de escapar, é a plataforma que mudou, não o nosso código."""
        self.paciente.message_post(
            body="<b>texto cru</b>", subtype_xmlid="mail.mt_note")
        self.assertIn("&lt;b&gt;", self._ultimo_corpo(self.paciente))

    def test_soma_de_markup_com_str_escapa_o_lado_direito(self):
        """O caso da triagem, isolado."""
        errado = Markup("<b>ok</b>") + "<br/>PA: 20/15"
        self.assertIn("&lt;br/&gt;", str(errado))
        certo = Markup("<b>ok</b>") + Markup("<br/>") + Markup("{}").format("PA: 20/15")
        self.assertIn("<br/>", str(certo))
        self.assertNotIn("&lt;br", str(certo))

    def test_valor_dinamico_continua_escapado(self):
        """A correção não pode virar injeção: o template é seguro, o
        valor não. Markup(_("...%(x)s", x=v)) interpolaria antes de
        marcar como seguro — é exatamente o que NÃO fazemos."""
        corpo = Markup("💊 <b>%(r)s</b> — %(i)s") % {
            "r": "Receita", "i": "<script>alert(1)</script>"}
        self.paciente.message_post(body=corpo, subtype_xmlid="mail.mt_note")
        html = self._ultimo_corpo(self.paciente)
        self.assertIn("<b>Receita</b>", html)
        self.assertNotIn("<script>", html)

    def test_receita_emitida_renderiza_no_paciente(self):
        """Ponta a ponta pelo caminho real: imprimir a receita dispara
        o _render_qweb_pdf que posta no chatter do paciente."""
        prescricao = self.env["gz.clinica.prescricao"].search([], limit=1)
        if not prescricao:
            self.skipTest("sem prescrição na base para exercitar o relatório")
        self.env["ir.actions.report"]._render_qweb_pdf(
            "gz_clinica.receita_medica_document", prescricao.ids)
        html = self._ultimo_corpo(prescricao.paciente_id)
        self.assertNotIn("&lt;b&gt;", html)
        self.assertNotIn("&lt;br", html)
