# -*- coding: utf-8 -*-
"""R4c (decisão do dono): a comunicação com a cooperativa é MANUAL, da recepcionista. Na troca de
UC e na exclusão de dependente assinadas: NENHUMA atividade (nem e-mail, nem fila); o LEMBRETE
discreto na área ("Lembrete: avise a cooperativa — …") com o botão "Já avisei", que só grava a nota
no histórico do pedido (quem, quando) e o lembrete some. O relatório semanal ao gestor mostra só a
contagem dos lembretes em aberto.

Vermelhos contra `r4c`: lá a troca de UC e a exclusão criavam atividades para os responsáveis e
não havia lembrete, nem "Já avisei", nem a contagem."""
import re

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from .comum import AREA, CSRF, campos, formulario
from .comum_r4 import UC_ATUAL, _R4

LEMBRETE_EXCLUSAO = "Lembrete: avise a cooperativa — exclusão de Lia Pereira Dias da UC %s" % UC_ATUAL
ACAO = re.compile(r'action="(/recepcao/contratos/pedido/(\d+)/cooperativa_avisada)"')


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4cLembreteCooperativa(_R4, HttpCase):

    def _excluir_lia(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        posicao = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(vinculo)[
            "dependentes"]].index(lia.id)
        _h, _r, confirmacao = self._editar(vinculo, ex={posicao: {"sai": "pedido_titular"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        termo = pedido._gz_termo_para_assinar()
        self.assertFalse(pedido.gz_rc_coop_lembrete, "o lembrete só depois da assinatura")
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertFalse(lia.ativo)
        return pedido, termo

    def _ja_avisei(self, caminho, html):
        csrf = CSRF.search(html).group(1)
        # o código de ato do formulário do "Já avisei" deste lembrete
        form = formulario(html, '//form[contains(@action, "%s")]' % caminho)
        self.assertIsNotNone(form, "a lista sem o \"Já avisei\" de %s" % caminho)
        ato = campos(form)["ato"]
        with mute_logger("odoo.http"):
            return self.url_open(caminho, data={"csrf_token": csrf, "ato": ato},
                                 allow_redirects=False), ato

    def test_exclusao_assinada_lembrete_sem_atividade_e_ja_avisei(self):
        pedido, termo = self._excluir_lia()
        atividades = self.env["mail.activity"].sudo().search(
            [("summary", "ilike", "cooperativa")])
        self.assertFalse(atividades, "R4c: nenhuma atividade de cooperativa")
        self.assertFalse(termo.activity_ids.filtered(lambda a: a.user_id == self.gestor))
        self.assertEqual(pedido.gz_rc_coop_lembrete,
                         "exclusão de Lia Pereira Dias da UC %s" % UC_ATUAL)
        enviados = self.env["mail.mail"].sudo().search([("body_html", "ilike", "avise a cooperativa")])
        self.assertFalse(enviados, "sem e-mail do lembrete")

        self._como(self.recep)
        lista = self.url_open(AREA)
        self.assertIn(LEMBRETE_EXCLUSAO, lista.text)
        # V4 (dono, 09/11 19:04): o "Já avisei" virou o "Sim" da pergunta única "Já enviou?"
        self.assertIn("A recepção avisa. Já enviou?", lista.text)
        self.assertNotIn("Já avisei", lista.text)
        caminho = AREA + "/pedido/%d/cooperativa_avisada" % pedido.id
        self.assertIn(caminho, lista.text)
        resolvidos = self.url_open(AREA + "?aba=resolvidos")
        self.assertIn(LEMBRETE_EXCLUSAO, resolvidos.text)

        resposta, ato = self._ja_avisei(caminho, lista.text)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        self.assertIn("aviso=cooperativa", resposta.headers.get("Location", ""))
        pedido.invalidate_recordset()
        self.assertFalse(pedido.gz_rc_coop_lembrete)
        self.assertEqual(pedido.gz_rc_coop_avisado_por_id, self.recep)
        self.assertTrue(pedido.gz_rc_coop_avisado_em)
        nota = pedido.message_ids.filtered(lambda m: "Cooperativa avisada pela recepção" in
                                           (m.body or ""))
        self.assertEqual(len(nota), 1)
        self.assertEqual(nota.author_id, self.recep.partner_id, "quem")
        self.assertIn("exclusão de Lia Pereira Dias da UC %s" % UC_ATUAL, nota.body)
        self.assertIn(self.recep.name, nota.body)
        self.assertRegex(nota.body, r"\d\d/\d\d/\d{4} às \d\d:\d\d", "quando")
        self.assertFalse(self.env["mail.activity"].sudo().search(
            [("summary", "ilike", "cooperativa")]), "o \"Já avisei\" não cria atividade")
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search(
            [("ato", "=", "avisou_cooperativa"), ("pedido_id", "=", pedido.id)]))
        depois = self.url_open(AREA)
        self.assertNotIn(LEMBRETE_EXCLUSAO, depois.text, "o lembrete some")
        self.assertIn("a cooperativa foi avisada", self.url_open(
            AREA + "?aviso=cooperativa").text)
        # o mesmo POST de novo (duplo clique): o lembrete já saiu, a rota é neutra; nada repete
        de_novo, _ato = self._ja_avisei(caminho, lista.text)
        self.assertEqual(de_novo.status_code, 404)
        self.assertEqual(len(pedido.message_ids.filtered(
            lambda m: "Cooperativa avisada pela recepção" in (m.body or ""))), 1)

    def test_ja_avisei_de_outra_unidade_ou_sem_lembrete_e_neutro(self):
        pedido, _termo = self._excluir_lia()
        caminho = AREA + "/pedido/%d/cooperativa_avisada" % pedido.id
        self._como(self.recep)
        html = self.url_open(AREA).text
        outra = self.env["res.company"].sudo().create({
            "name": "Unidade R4c (outra)", "gz_adesao_nome_unidade": "Convsul Outra",
            "gz_rc_ligada": True})
        de_outra = new_test_user(
            self.env, login="rc_r4c_outra", name="Olga Outra",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=outra.id, company_ids=[(6, 0, outra.ids)])
        self._como(de_outra)
        dela = self.url_open(AREA).text
        self.assertNotIn("avise a cooperativa", dela, "o lembrete é só da unidade do pedido")
        with mute_logger("odoo.http"):
            resposta = self.url_open(caminho, data={"csrf_token": CSRF.search(dela).group(1),
                                                    "ato": "codigo-r4c-outra-unidade-01"},
                                     allow_redirects=False)
        self.assertEqual(resposta.status_code, 404, "a recepcionista de outra unidade")
        # id forjado e o pedido sem lembrete
        self._como(self.recep)
        html = self.url_open(AREA).text
        forjado, _ato = self._ja_avisei(caminho.replace(str(pedido.id), str(pedido.id + 99999)),
                                        html.replace(caminho, caminho.replace(
                                            str(pedido.id), str(pedido.id + 99999))))
        self.assertEqual(forjado.status_code, 404)
        pedido.invalidate_recordset()
        self.assertTrue(pedido.gz_rc_coop_lembrete, "nada mudou")
        # o campo é do servidor: ninguém grava pela tela/RPC
        from odoo.exceptions import AccessError
        with self.assertRaises(AccessError):
            pedido.with_user(self.gestor).write({"gz_rc_coop_lembrete": False})

    def test_relatorio_semanal_conta_os_lembretes_em_aberto(self):
        pedido, _termo = self._excluir_lia()
        Semanal = self.env["gz.recepcao.relatorio.semanal"].sudo()
        from datetime import timedelta
        from odoo import fields
        agora = fields.Datetime.now()
        dados = Semanal._gz_dados(self.unidade, agora - timedelta(days=7), agora)
        self.assertEqual(dados["lembretes_cooperativa"], 1)
        html = str(self.env["ir.qweb"].sudo()._render(
            "gz_portal_recepcao.email_relatorio_semanal", {"d": dados}))
        self.assertIn("Lembretes de cooperativa em aberto", html)
        self.assertNotIn("Lia Pereira Dias", html, "só a contagem, sem dado do associado")
        self.assertNotIn(UC_ATUAL, html)
        pedido.sudo().gz_rc_coop_lembrete = False
        self.assertEqual(Semanal._gz_dados(self.unidade, agora - timedelta(days=7), agora)[
            "lembretes_cooperativa"], 0)
