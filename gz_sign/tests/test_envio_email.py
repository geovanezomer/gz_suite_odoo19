# -*- coding: utf-8 -*-
"""O link de assinatura precisa CHEGAR ao signatário (23/09/2026).

Antes: "Enviar para assinatura" gerava o token e o descartava — nenhum
e-mail era criado, em toda a história da base. Falha contra o código
anterior. Rodar: --test-tags gz_sign_email
"""
import base64

from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sign_email")
class TestEnvioEmail(TransactionCase):

    def _pedido(self, signatarios):
        return self.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 documento"),
            "documento_nome": "espelho.pdf", "assunto": "Espelho de ponto",
            "signatario_ids": [(0, 0, s) for s in signatarios]})

    def _emails(self, signatario):
        return self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"), ("res_id", "=", signatario.id)])

    def test_enviar_cria_o_email_com_o_link(self):
        pedido = self._pedido([{"nome": "Ana", "email": "ana@teste.com"}])
        pedido.action_enviar()
        email = self._emails(pedido.signatario_ids)
        self.assertEqual(len(email), 1, "Um e-mail na fila para a signatária")
        self.assertIn("ana@teste.com", email.email_to)
        self.assertIn("/gz/sign/", email.body_html,
                      "O e-mail leva o link — que só existe no envio")

    def test_enviar_aciona_a_fila_na_hora(self):
        """Sem isto o e-mail esperava até 1 h pela rotina da fila."""
        fila = self.env.ref("mail.ir_cron_mail_scheduler_action")
        Gatilho = self.env["ir.cron.trigger"].sudo()
        antes = Gatilho.search_count([("cron_id", "=", fila.id)])
        pedido = self._pedido([{"nome": "Eva", "email": "eva@teste.com"}])
        pedido.action_enviar()
        self.assertGreater(
            Gatilho.search_count([("cron_id", "=", fila.id)]), antes)

    def test_email_sem_nome_tecnico_e_reenvio_avisa(self):
        """O layout de notificação escrevia "gz.sign.signer,3" no topo."""
        pedido = self._pedido([{"nome": "Gil", "email": "gil@teste.com"}])
        pedido.action_enviar()
        primeiro = self._emails(pedido.signatario_ids)
        self.assertNotIn("gz.sign.signer", primeiro.body_html)
        self.assertNotIn("substitui o anterior", primeiro.body_html)
        pedido.action_reenviar()
        reenvio = self._emails(pedido.signatario_ids) - primeiro
        self.assertIn("substitui o anterior", reenvio.body_html)
        self.assertEqual(pedido.signatario_ids.display_name, "Gil")

    def test_todos_recebem_no_email_informado(self):
        """Signatário ligado a um contato com OUTRO e-mail (o usuário do
        Odoo com noreplay@) recebia no e-mail do contato, não no seu."""
        contato = self.env["res.partner"].create(
            {"name": "Usuário interno", "email": "noreplay@teste.com"})
        pedido = self._pedido([
            {"nome": "Geo", "email": "geo@pessoal.com",
             "partner_id": contato.id},
            {"nome": "Nico", "email": "nico@empresa.com"},
        ])
        pedido.action_enviar()
        for signatario in pedido.signatario_ids:
            email = self._emails(signatario)
            self.assertEqual(len(email), 1, signatario.nome)
            self.assertEqual(email.email_to, signatario.email)
            self.assertFalse(email.recipient_ids,
                             "Nenhum contato no lugar do e-mail informado")

    def test_conclusao_envia_copia_assinada_a_cada_um(self):
        """Todos assinaram: cada signatário recebe o PDF final, no próprio
        e-mail, sem ver o endereço do outro."""
        contato = self.env["res.partner"].create(
            {"name": "Usuário interno", "email": "noreplay@teste.com"})
        pedido = self._pedido([
            {"nome": "Geo", "email": "geo@pessoal.com",
             "partner_id": contato.id},
            {"nome": "Nico", "email": "nico@empresa.com"},
        ])
        pedido.action_enviar()
        for signatario in pedido.signatario_ids:
            signatario._gz_registrar_assinatura(aceite=signatario.nome,
                                                ip="10.0.0.1")
        self.assertEqual(pedido.state, "assinado")
        conclusao = self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.request"), ("res_id", "=", pedido.id)])
        # Só os e-mails com destinatário direto: a base pode gerar outros
        # registros de mail.mail para o pedido (rastreio) sem email_to.
        self.assertEqual(sorted(e for e in conclusao.mapped("email_to") if e),
                         ["geo@pessoal.com", "nico@empresa.com"])
        # Só as CÓPIAS aos signatários (com email_to): a base pode notificar
        # seguidores do pedido (o usuário técnico, na produção) — isso é
        # outra mensagem, com recipient_ids, e não expõe endereço de
        # signatário a outro signatário (26/09/2026).
        for email in conclusao.filtered("email_to"):
            self.assertFalse(email.recipient_ids)
            self.assertTrue(email.attachment_ids, "O PDF assinado vai anexo")
            self.assertIn("assinado por todos", email.body_html)

    def test_copia_so_depois_de_concluido(self):
        pedido = self._pedido([{"nome": "Ivo", "email": "ivo@teste.com"}])
        pedido.action_enviar()
        with self.assertRaisesRegex(UserError, "todos assinam"):
            pedido.action_enviar_copia()

    def test_sem_canal_para_o_link_e_avisado_no_envio(self):
        """24/09/2026: sem canal ligado que alcance o signatário (só
        telefone, WhatsApp desligado), o envio é recusado com a explicação
        — antes o link simplesmente não chegava."""
        pedido = self._pedido([{"nome": "Beto", "telefone": "48999990000"}])
        pedido.exigir_codigo = False
        with self.assertRaisesRegex(UserError, "Não há como entregar"):
            pedido.action_enviar()

    def test_reenviar_gera_link_novo_para_quem_nao_assinou(self):
        pedido = self._pedido([{"nome": "Caio", "email": "caio@teste.com"}])
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        hash_antigo = signatario.token_hash
        pedido.action_reenviar()
        self.assertNotEqual(signatario.token_hash, hash_antigo,
                            "O link antigo deixa de valer")
        self.assertEqual(len(self._emails(signatario)), 2)

    def test_reenviar_so_aguardando(self):
        pedido = self._pedido([{"nome": "Dora", "email": "dora@teste.com"}])
        with self.assertRaisesRegex(UserError, "aguardando"):
            pedido.action_reenviar()


@tagged("post_install", "-at_install", "gz_sign_email")
class TestLinkInvalido(HttpCase):
    """Link substituído dava a tela genérica "página não encontrada"."""

    def test_link_invalido_explica_o_que_fazer(self):
        resposta = self.url_open("/gz/sign/token-que-nao-existe-mais",
                                 headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Mobile Safari/537.36"})
        self.assertEqual(resposta.status_code, 404)
        self.assertIn("não vale mais", resposta.text)
