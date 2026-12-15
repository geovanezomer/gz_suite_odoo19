# -*- coding: utf-8 -*-
"""Obra 0811 — o contato do signatário e a prova honesta (ENG-CONTATO-5/-6/-10, SEG-2, BUG-08, Q12).

* `_gz_trocar_contato`: o link e o código que foram ao contato antigo morrem, o contato novo entra,
  a trilha registra o ato sem o contato antigo e, com `reenviar`, o link novo vai ao contato novo.
  Quem já assinou não muda.
* `_gz_link_valido` ouve o gancho da origem `_gz_sign_bloqueio(pedido, signatario)` — também na
  assinatura com a autenticação prévia.
* quem não recebe mensagens (`_gz_recebe_mensagens`, que a ponte da clínica responde) não recebe
  link, aviso de cancelamento nem cópia, e o link dele não assina.
* Q12: com o código pelos dois canais, nenhum texto da prova diz "Identidade confirmada por"; a
  assinatura de antes (sem `prova_envio`) mantém o texto da época.

Vermelhos contra a base 0811 (`c0735d9`): o método e o campo não existiam, o gancho não era ouvido,
os envios não perguntavam e o texto dizia "Identidade confirmada por código enviado ao WhatsApp X e
ao e-mail Y". Rodar: --test-tags /gz_sign:TestContatoSignatario,/gz_sign:TestBloqueioDaOrigem,...
"""
import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from .test_configuracoes import _param, _pedido
from .test_e1_selo_por_empresa import gz_pdf_teste
from .test_m1_autenticacao_previa import NAVEGADOR, CasoPrevia, _texto_pdf

CODIGO = "odoo.addons.gz_sign.models.gz_sign_seguranca.secrets.randbelow"
IDENTIDADE = "Identidade confirmada por"
# Os textos por extenso (e não as constantes do módulo): o teste diz o que a pessoa e a equipe leem.
PAGINA_SUSPENSA = "Este documento não pode ser assinado pelo link agora. Fale com a unidade."
ORIGEM_SEGURA = "O documento de origem não libera a assinatura pelo link agora."
REENVIO_FALHOU = ("O link novo não saiu depois da troca do contato (erro no envio; detalhes no "
                  "registro do servidor). Use \"Reenviar link\".")
#: A página pública com um navegador de verdade — sem ele, `_gz_robo()` dá a prévia neutra.
NAVEGA = {"User-Agent": NAVEGADOR}


def _ligar(env):
    env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
    _param(env, "link_email", "True")
    _param(env, "link_whatsapp", False)
    _param(env, "codigo_exigir", "True")
    _param(env, "copia_conclusao", "True")


def _emails_para(env, email, modelo=None):
    dominio = [("email_to", "=", email)]
    if modelo:
        dominio.append(("model", "=", modelo))
    return env["mail.mail"].sudo().search(dominio)


def _sem_mensagens(env, nomes):
    """Os signatários destes nomes "não recebem mensagens" (o que a ponte da clínica responde
    pelo contato: falecimento informado, mensagens suspensas). `create=True`: na base antiga o
    método não existe — e nada o pergunta."""
    return patch.object(type(env["gz.sign.signer"]), "_gz_recebe_mensagens",
                        lambda rec: rec.nome not in nomes, create=True)


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestContatoSignatario(TransactionCase):

    def setUp(self):
        super().setUp()
        _ligar(self.env)

    def _enviado(self, *pessoas):
        pessoas = pessoas or ({"nome": "Ana", "email": "ana.antigo@example.com",
                               "telefone": "48999990011"},)
        pedido = _pedido(self.env, list(pessoas))
        pedido.action_enviar()
        return pedido

    def test_link_e_codigo_antigos_morrem_e_a_trilha_nao_tem_o_contato_antigo(self):
        pedido = self._enviado()
        signatario = pedido.signatario_ids
        token = signatario._gz_gerar_token()
        self.assertEqual(signatario._gz_por_token(token), signatario)
        with patch(CODIGO, return_value=123456):
            enviado, _aviso = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.assertTrue(signatario.sudo().codigo_hash)

        trocados = signatario._gz_trocar_contato(
            telefone="48999990022", email="ana.novo@example.com",
            motivo="Contato atualizado no cadastro (TC/2026/00001).")

        self.assertEqual(trocados, 1)
        self.assertFalse(signatario._gz_por_token(token), "o link antigo não abre mais")
        self.assertEqual(signatario.gz_conferir_codigo("123456"),
                         (False, "Peça o código antes de assinar."), "o código antigo morreu")
        dados = signatario.sudo()
        self.assertFalse(dados.token_hash)
        self.assertFalse(dados.codigo_hash)
        self.assertFalse(dados.codigo_validade)
        self.assertFalse(dados.codigo_enviado_telefone or dados.codigo_enviado_email
                         or dados.codigo_canais)
        self.assertEqual((signatario.telefone, signatario.email),
                         ("48999990022", "ana.novo@example.com"))
        self.assertFalse(signatario.link_enviado_em,
                         "sem reenvio: o lembrete diário não manda link a quem ficou sem")
        trilha = pedido.log_ids.filtered(lambda l: l.acao == "contato")
        self.assertEqual(len(trilha), 1)
        self.assertEqual(trilha.signer_id, signatario)
        self.assertIn("celular e e-mail", trilha.notas)
        self.assertIn("TC/2026/00001", trilha.notas)
        for dado in ("ana.antigo", "0011", "ana.novo", "0022"):
            self.assertNotIn(dado, trilha.notas, "a trilha não leva o contato (antigo nem novo)")

    def test_reenviar_manda_o_link_novo_so_ao_contato_novo(self):
        pedido = self._enviado()
        signatario = pedido.signatario_ids
        antigos = len(_emails_para(self.env, "ana.antigo@example.com", "gz.sign.signer"))
        self.assertEqual(antigos, 1, "o envio de sempre: o link no e-mail do cadastro")

        signatario._gz_trocar_contato(email="ana.novo@example.com", motivo="(TC/2026/00002)",
                                      reenviar=True)

        self.assertTrue(signatario.sudo().token_hash, "link novo")
        self.assertTrue(signatario.link_enviado_em)
        self.assertEqual(len(_emails_para(self.env, "ana.novo@example.com", "gz.sign.signer")), 1)
        self.assertEqual(len(_emails_para(self.env, "ana.antigo@example.com", "gz.sign.signer")),
                         antigos, "nada novo ao e-mail antigo")
        self.assertEqual(signatario.telefone, "48999990011", "o canal que não mudou fica")
        self.assertIn("e-mail)", pedido.log_ids.filtered(lambda l: l.acao == "contato").notas)

    def test_quem_assinou_ou_pedido_encerrado_nao_muda(self):
        pedido = self._enviado(
            {"nome": "Ana", "email": "ana.antigo@example.com", "telefone": "48999990011"},
            {"nome": "Bia", "email": "bia.antigo@example.com", "telefone": "48999990033"})
        ana, bia = pedido.signatario_ids
        self.assertTrue(ana._gz_registrar_assinatura(aceite="Ana", ip="10.0.0.1"))

        self.assertEqual((ana | bia)._gz_trocar_contato(email="novo@example.com"), 1)

        self.assertEqual(ana.email, "ana.antigo@example.com", "quem assinou fica com o da época")
        self.assertEqual(bia.email, "novo@example.com")
        self.assertEqual(pedido.log_ids.filtered(lambda l: l.acao == "contato").signer_id, bia)

        cancelado = self._enviado({"nome": "Caio", "email": "caio@example.com"})
        cancelado.action_cancelar()
        self.assertEqual(cancelado.signatario_ids._gz_trocar_contato(email="x@example.com"), 0)
        self.assertEqual(cancelado.signatario_ids.email, "caio@example.com")

    def test_reenvio_que_falha_nao_desfaz_a_troca(self):
        """Revisão 1 (Minor 7): o reenvio roda num savepoint — a falha vira o ato "Link não
        entregue" e a nota no pedido; a troca e a revogação do link antigo ficam."""
        pedido = self._enviado()
        signatario = pedido.signatario_ids
        antigo = signatario._gz_gerar_token()

        def quebra(_pedido, _signatarios, reenvio=False, lembrete=False):
            raise UserError("servidor de e-mail fora do ar (simulado)")
        falhas = []
        # o ERROR do registro é o que este teste provoca (o envio quebrado de propósito)
        with patch.object(type(pedido), "_gz_entregar_links", quebra), \
                mute_logger("odoo.addons.gz_sign.models.gz_sign_signer"):
            trocados = signatario._gz_trocar_contato(
                email="ana.novo@example.com", motivo="(TC/2026/00003)", reenviar=True,
                falhas=falhas)
        self.assertEqual(trocados, 1)
        self.assertEqual(falhas, [pedido])
        self.assertEqual(signatario.email, "ana.novo@example.com", "a troca ficou")
        self.assertFalse(signatario._gz_por_token(antigo), "o link antigo continua morto")
        self.assertEqual(pedido.log_ids.filtered(lambda l: l.acao == "contato").signer_id,
                         signatario)
        retido = pedido.log_ids.filtered(lambda l: l.acao == "retido")
        self.assertEqual(retido.notas, REENVIO_FALHOU)
        self.assertIn("O link novo não saiu", str(pedido.message_ids.mapped("body")))

    def test_codigo_confirmado_pelo_contato_antigo_nao_vai_para_a_assinatura_nova(self):
        """Revisão 1 (Important 1): o que o código confirmou pelo contato antigo (canais, contato,
        `prova_envio`) também sai, como no `action_reabrir` — a assinatura do contato novo não diz
        que o código foi ao antigo."""
        pedido = self._enviado()
        signatario = pedido.signatario_ids
        with patch(CODIGO, return_value=123456):
            self.assertTrue(signatario.gz_enviar_codigo()[0])
        self.assertTrue(signatario.gz_conferir_codigo("123456")[0])
        self.assertEqual(signatario.confirmado_email, "ana.antigo@example.com")

        signatario._gz_trocar_contato(email="ana.novo@example.com", motivo="(TC/2026/00006)")

        dados = signatario.sudo()
        self.assertFalse(dados.codigo_confirmado or dados.confirmado_telefone
                         or dados.confirmado_email or dados.confirmado_canais or dados.prova_envio)
        self.assertEqual(signatario.gz_texto_confirmacao(), "")


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestBloqueioDaOrigem(CasoPrevia):
    """O gancho da origem em `_gz_link_valido`: vale para a página e para a autenticação prévia."""

    TEXTO = "Por segurança, até 15/11, este termo só se assina no balcão, com a pessoa presente."

    def _bloquear(self):
        return patch.object(type(self.env["res.partner"]), "_gz_sign_bloqueio",
                            lambda rec, pedido, signatario: self.TEXTO, create=True)

    def test_origem_que_bloqueia_derruba_o_link_e_a_autenticacao_previa(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        self.assertEqual(signatario._gz_link_valido(), (True, ""))
        with self._bloquear():
            self.assertEqual(signatario._gz_link_valido(), (False, self.TEXTO))
            with self.assertRaisesRegex(UserError, "Por segurança, até 15/11"):
                self._assinar_previa(pedido)
        self._nada_assinado(pedido)
        self.assertTrue(self._assinar_previa(pedido), "sem o bloqueio, assina como sempre")

    def test_origem_que_bloqueia_nao_recebe_o_link(self):
        pedido = self._pedido_previo(enviar=False)
        with self._bloquear():
            pedido.action_enviar()
        signatario = pedido.signatario_ids
        self.assertFalse(signatario.sudo().token_hash, "nenhum link saiu")
        self.assertFalse(_emails_para(self.env, "ana.m1@example.com", "gz.sign.signer"))
        # Revisão 1 (Minor 3): o ato é "Link não entregue" (não "enviado"), com o motivo para a
        # EQUIPE — a origem sem o gancho da equipe dá a frase geral, nunca o texto da página.
        retido = pedido.log_ids.filtered(lambda l: l.acao == "retido")
        self.assertEqual(retido.signer_id, signatario)
        self.assertEqual(retido.notas, ORIGEM_SEGURA)
        self.assertNotIn("Por segurança", "\n".join(pedido.log_ids.mapped("notas")))
        self.assertFalse(pedido.log_ids.filtered(
            lambda l: l.acao == "enviado" and "NÃO entregue" in (l.notas or "")))

    def test_origem_com_motivo_da_equipe(self):
        """A origem que diz o motivo para a equipe (`_gz_sign_bloqueio_equipe`, a ponte da clínica)
        tem esse motivo na trilha."""
        pedido = self._pedido_previo(enviar=False)
        motivo = "Espera de segurança depois da troca de contato: até 15/11."
        with self._bloquear(), patch.object(
                type(self.env["res.partner"]), "_gz_sign_bloqueio_equipe",
                lambda rec, pedido, signatario: motivo, create=True):
            pedido.action_enviar()
        self.assertEqual(pedido.log_ids.filtered(lambda l: l.acao == "retido").notas, motivo)


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestSemMensagens(TransactionCase):
    """BUG-08: quem não recebe mensagens não recebe link, aviso de cancelamento nem cópia — e o
    link dele não assina (o código só sai pela página, depois de `_gz_link_valido`)."""

    def setUp(self):
        super().setUp()
        _ligar(self.env)

    def _pedido_ana_bia(self):
        return _pedido(self.env, [{"nome": "Ana", "email": "ana.sm@example.com"},
                                  {"nome": "Bia", "email": "bia.sm@example.com"}],
                       documento=base64.b64encode(gz_pdf_teste("Termo sem mensagens")))

    def test_link_nao_vai_e_nao_assina(self):
        pedido = self._pedido_ana_bia()
        with _sem_mensagens(self.env, {"Bia"}):
            pedido.action_enviar()
            ana, bia = pedido.signatario_ids
            self.assertEqual(len(_emails_para(self.env, "ana.sm@example.com", "gz.sign.signer")),
                             1)
            self.assertFalse(_emails_para(self.env, "bia.sm@example.com", "gz.sign.signer"))
            self.assertFalse(bia.sudo().token_hash)
            pode, motivo = bia._gz_link_valido()
            self.assertFalse(pode)
            self.assertEqual(motivo, PAGINA_SUSPENSA)
            self.assertTrue(ana._gz_link_valido()[0])
        retido = pedido.log_ids.filtered(lambda l: l.acao == "retido")
        self.assertEqual(retido.signer_id, bia)
        self.assertEqual(retido.notas, "Mensagens suspensas para esta pessoa.")

    def test_codigo_nao_sai_nem_chamado_direto(self):
        """Revisão 1 (Minor 6): o remetente do código também pergunta (`_gz_bloqueio`) — não só a
        rota."""
        pedido = self._pedido_ana_bia()
        pedido.action_enviar()
        bia = pedido.signatario_ids[1]
        with _sem_mensagens(self.env, {"Bia"}), patch(CODIGO, return_value=555555):
            enviado, aviso = bia.gz_enviar_codigo()
        self.assertFalse(enviado)
        self.assertEqual(aviso, PAGINA_SUSPENSA)
        self.assertFalse(bia.sudo().codigo_hash, "nenhum código nasceu")
        self.assertFalse(bia.codigo_envios)
        self.assertFalse(pedido.log_ids.filtered(lambda l: l.acao == "codigo"))

    def test_aviso_de_cancelamento_nao_vai(self):
        pedido = self._pedido_ana_bia()
        pedido.action_enviar()
        antes = {e: len(_emails_para(self.env, e, "gz.sign.signer"))
                 for e in ("ana.sm@example.com", "bia.sm@example.com")}
        self.assertEqual(antes, {"ana.sm@example.com": 1, "bia.sm@example.com": 1}, "os links")
        with _sem_mensagens(self.env, {"Bia"}):
            pedido.with_context(gz_sign_motivo="Termo refeito",
                                gz_sign_avisar=True).action_cancelar()
        self.assertEqual(len(_emails_para(self.env, "ana.sm@example.com", "gz.sign.signer")), 2,
                         "o aviso de cancelamento a quem recebe")
        self.assertEqual(len(_emails_para(self.env, "bia.sm@example.com", "gz.sign.signer")), 1,
                         "nada a quem está com as mensagens suspensas")

    def test_copia_assinada_nao_vai(self):
        pedido = self._pedido_ana_bia()
        pedido.action_enviar()
        ana, bia = pedido.signatario_ids
        with _sem_mensagens(self.env, {"Bia"}):
            ana._gz_registrar_assinatura(aceite="Ana", ip="10.0.0.1")
            bia._gz_registrar_assinatura(aceite="Bia", ip="10.0.0.2")
        self.assertEqual(pedido.state, "assinado")
        self.assertTrue(_emails_para(self.env, "ana.sm@example.com", "gz.sign.request"))
        self.assertFalse(_emails_para(self.env, "bia.sm@example.com", "gz.sign.request"))

    def test_lembrete_pula_quem_esta_retido(self):
        _param(self.env, "lembrete_ativo", "True")
        pedido = self._pedido_ana_bia()
        pedido.action_enviar()
        pedido.signatario_ids.sudo().write(
            {"link_enviado_em": fields.Datetime.now() - timedelta(days=30)})
        with _sem_mensagens(self.env, {"Ana", "Bia"}):
            self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertFalse(pedido.log_ids.filtered(
            lambda l: l.acao == "enviado" and "Lembrete" in (l.notas or "")))
        self.assertEqual(pedido.signatario_ids.mapped("lembretes_enviados"), [0, 0])


class _CodigoPelosDoisCanais:
    """O código pelos dois canais, os dois aceitos (WhatsApp pelo provedor, e-mail pelo servidor)."""

    def _ligar_whatsapp(self):
        classe = type(self.env["gz.sign.request"])
        for nome in ("_gz_whatsapp_configurado", "_gz_whatsapp_enviar"):
            remendo = patch.object(classe, nome, lambda *a, **k: True)
            remendo.start()
            self.addCleanup(remendo.stop)


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestProvaHonesta(_CodigoPelosDoisCanais, TransactionCase):

    def setUp(self):
        super().setUp()
        _ligar(self.env)
        self._ligar_whatsapp()

    def test_codigo_pelos_dois_canais_nao_diz_identidade_confirmada(self):
        pedido = _pedido(self.env, [{"nome": "Ana", "email": "ana.q12@example.com",
                                     "telefone": "48999529503"}],
                         documento=base64.b64encode(gz_pdf_teste("Termo Q12")))
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        with patch(CODIGO, return_value=246810):
            self.assertTrue(signatario.gz_enviar_codigo()[0])
        self.assertTrue(signatario.gz_conferir_codigo("246810")[0])
        self.assertTrue(signatario._gz_registrar_assinatura(aceite="Ana", ip="10.0.0.1"))
        self.assertTrue(signatario.prova_envio)

        texto = signatario.gz_texto_confirmacao()
        self.assertEqual(texto, "Código enviado ao WhatsApp +55 (48) 99952-9503 e ao e-mail "
                                "ana.q12@example.com (aceito pelos provedores) e digitado pelo "
                                "signatário")
        self.assertEqual(signatario.gz_texto_verificacao(),
                         "Código enviado por WhatsApp e e-mail (aceito pelos provedores) e "
                         "digitado pelo signatário")
        trilha = "\n".join(pedido.log_ids.mapped("notas"))
        self.assertIn("(aceito pelos provedores) e digitado pelo signatário", trilha)
        self.assertNotIn(IDENTIDADE, trilha)
        self.assertEqual(pedido.state, "assinado")
        pdf = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("e digitado pelo signatário", pdf)
        self.assertNotIn(IDENTIDADE, pdf)

    def test_um_canal_so_a_frase_de_sempre(self):
        pedido = _pedido(self.env, [{"nome": "Ana", "email": "ana.q12b@example.com"}])
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        with patch(CODIGO, return_value=135791):
            signatario.gz_enviar_codigo()
        signatario.gz_conferir_codigo("135791")
        self.assertEqual(signatario.gz_texto_confirmacao(),
                         "Identidade confirmada por código enviado ao e-mail ana.q12b@example.com")

    def test_assinatura_de_antes_fica_como_estava(self):
        pedido = _pedido(self.env, [{"nome": "Ana", "email": "ana.antes@example.com",
                                     "telefone": "48999529503"}])
        pedido.action_enviar()
        antes = pedido.signatario_ids.sudo()
        # como gravava a assinatura de antes desta obra: sem `prova_envio`
        antes.write({"state": "assinado", "data_assinatura": fields.Datetime.now(),
                     "codigo_confirmado": "WhatsApp e e-mail",
                     "confirmado_telefone": "48999529503",
                     "confirmado_email": "ana.antes@example.com",
                     "confirmado_canais": "WhatsApp ****9503: aceito pelo provedor"})
        self.assertFalse(antes.prova_envio)
        self.assertEqual(antes.gz_texto_confirmacao(),
                         "Identidade confirmada por código enviado ao WhatsApp +55 (48) "
                         "99952-9503 e ao e-mail ana.antes@example.com")
        self.assertEqual(antes.gz_texto_verificacao(),
                         "Identidade confirmada por código (WhatsApp e e-mail)")


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestProvaHonestaPrevia(CasoPrevia):

    def test_autenticacao_previa_pelos_dois_canais(self):
        origem = self._origem(email="ana.q12@example.com")
        pedido = self._pedido_previo(origem=origem)
        evidencia = self._evidencia(
            origem, metodo="codigo_whatsapp_email", email_mascarado="a•••@example.com",
            canais="WhatsApp ****9503: aceito pelo provedor; e-mail a•••@example.com: aceito "
                   "pelo servidor de e-mail")
        self.assertTrue(self._assinar_previa(pedido, evidencia))
        signatario = pedido.signatario_ids.sudo()
        texto = signatario.gz_texto_confirmacao()
        self.assertTrue(texto.startswith(
            "Código enviado ao WhatsApp +55 (48) 99952-9503 e ao e-mail ana.q12@example.com "
            "(aceito pelos provedores) e digitado pelo signatário em "), texto)
        self.assertEqual(signatario.gz_texto_verificacao(),
                         "Código enviado por WhatsApp e e-mail, no início do atendimento (aceito "
                         "pelos provedores) e digitado pelo signatário")
        self.assertNotIn(IDENTIDADE, "\n".join(pedido.log_ids.mapped("notas")))
        pdf = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("e digitado pelo signatário em", pdf)
        self.assertNotIn(IDENTIDADE, pdf)


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestVerificacaoPublicaQ12(HttpCase):

    def test_pagina_diz_o_que_aconteceu_e_a_antiga_nao_muda(self):
        pedido = _pedido(self.env, [{"nome": "Ana Nova", "email": "ana.v@example.com"},
                                    {"nome": "Bia Antiga", "email": "bia.v@example.com"}])
        pedido.action_enviar()
        nova, antiga = pedido.signatario_ids.sudo()
        comum = {"state": "assinado", "data_assinatura": fields.Datetime.now(),
                 "codigo_confirmado": "WhatsApp e e-mail", "confirmado_telefone": "48999529503"}
        nova.write(dict(comum, confirmado_email="ana.v@example.com", prova_envio=True))
        antiga.write(dict(comum, confirmado_email="bia.v@example.com"))
        resposta = self.url_open("/gz/verificar/%s" % pedido.codigo_verificacao)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Código enviado por WhatsApp e e-mail (aceito pelos provedores) e digitado "
                      "pelo signatário", resposta.text)
        self.assertEqual(resposta.text.count(IDENTIDADE), 1, "só a assinatura de antes")
        self.assertIn("Identidade confirmada por código (WhatsApp e e-mail)", resposta.text)
        self.assertNotIn("ana.v@example.com", resposta.text, "a página pública não leva contato")


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestPreviaEmailTrocado(CasoPrevia):
    """Revisão 1 (⚠️ autenticação prévia × troca de e-mail): a autenticação que a origem guardou de
    ANTES da troca do contato não assina. A do e-mail não caía sozinha: ela confere o e-mail da
    origem (FW2), não o do signatário — e a máscara do antigo e a do novo coincidem. Depois da
    troca, o código novo assina como sempre."""

    def test_codigo_no_email_antigo_nao_assina_depois_da_troca(self):
        origem = self._origem(email="ana.m1@example.com")
        pedido = self._pedido_previo(origem=origem)
        agora = fields.Datetime.now()
        antiga = self._evidencia(
            origem, metodo="codigo_email", email_mascarado="a•••@example.com",
            canais="e-mail a•••@example.com: aceito pelo servidor de e-mail",
            autenticado_em=agora - timedelta(minutes=3))
        # a troca SÓ do e-mail, um minuto depois do código (a trilha guarda a hora)
        with freeze_time(agora - timedelta(minutes=2)):
            pedido.signatario_ids._gz_trocar_contato(email="ana.novo@example.com",
                                                     motivo="(TC/2026/00004)")
        with self.assertRaisesRegex(UserError, "O contato de quem assina mudou depois deste "
                                               "código"):
            self._assinar_previa(pedido, antiga)
        self._nada_assinado(pedido)

        # o código novo, pedido depois da troca, ao e-mail novo (a origem já tem o novo)
        origem.email = "ana.novo@example.com"
        self.assertTrue(self._assinar_previa(pedido, dict(antiga,
                                                          autenticado_em=agora - timedelta(minutes=1))))
        self.assertEqual(pedido.signatario_ids.sudo().confirmado_email, "ana.novo@example.com")


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestPaginaPublicaBloqueada(HttpCase):
    """Revisão 1 (Minor 8): o link aberto como PÚBLICO, com o signatário bloqueado — a página diz
    o motivo e nada é registrado como lido."""

    def test_link_bloqueado_mostra_o_motivo_e_nao_registra_leitura(self):
        _ligar(self.env)
        origem = self.env["res.partner"].create({"name": "Origem da página bloqueada"})
        pedido = _pedido(self.env, [{"nome": "Ana Pública", "email": "ana.pub@example.com",
                                     "partner_id": origem.id}],
                         documento=base64.b64encode(gz_pdf_teste("Termo da página")),
                         res_model="res.partner", res_id=origem.id)
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        token = signatario._gz_gerar_token()
        texto = "Por segurança, isto agora é na recepção."
        with patch.object(type(self.env["res.partner"]), "_gz_sign_bloqueio",
                          lambda rec, ped, sig: texto, create=True):
            pagina = self.url_open("/gz/sign/%s" % token, headers=NAVEGA)
            documento = self.url_open("/gz/sign/%s/documento" % token, headers=NAVEGA)
            assinar = self.url_open("/gz/sign/%s/assinar" % token, data={"aceite": "Ana Pública"},
                                    headers=NAVEGA)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn(texto, pagina.text)
        self.assertIn(texto, assinar.text)
        self.assertNotEqual(documento.headers.get("Content-Type"), "application/pdf")
        self.assertIn(texto, documento.text)
        with _sem_mensagens(self.env, {"Ana Pública"}):
            suspensa = self.url_open("/gz/sign/%s" % token, headers=NAVEGA)
        self.assertIn(PAGINA_SUSPENSA, suspensa.text)
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "pendente")
        self.assertFalse(signatario.aberto_em)
        self.assertFalse(pedido.log_ids.filtered(lambda l: l.acao in ("visualizado", "baixado",
                                                                       "assinado")))


@tagged("post_install", "-at_install", "gz_sign", "gz_obra_0811")
class TestTrocaZeraLeitura(HttpCase):
    """Revisão 1 (Important 1): a troca do contato zera a LEITURA feita pelo link revogado (estado,
    abriu, baixou, percorreu, navegador) — a assinatura do contato novo não herda a prova de outra
    pessoa. O que aconteceu com o link antigo continua na trilha."""

    def test_troca_zera_a_leitura_do_link_antigo(self):
        _ligar(self.env)
        _param(self.env, "leitura_obrigatoria", False)
        pedido = _pedido(self.env, [{"nome": "Ana Leitora", "email": "ana.leu@example.com"}],
                         documento=base64.b64encode(gz_pdf_teste("Termo lido")))
        pedido.action_enviar()
        signatario = pedido.signatario_ids
        antigo = signatario._gz_gerar_token()
        # pelo link ANTIGO: abriu, baixou e percorreu (sem o código, o "Assinar" só pede o código)
        self.assertEqual(self.url_open("/gz/sign/%s" % antigo, headers=NAVEGA).status_code, 200)
        self.assertEqual(self.url_open("/gz/sign/%s/documento" % antigo,
                                       headers=NAVEGA).headers.get("Content-Type"),
                         "application/pdf")
        with patch(CODIGO, return_value=111111):
            self.url_open("/gz/sign/%s/assinar" % antigo, headers=NAVEGA,
                          data={"aceite": "Ana Leitora", "percorrido": "1", "conferido": "1"})
        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "visualizado")
        self.assertTrue(signatario.aberto_em and signatario.documento_aberto
                        and signatario.documento_percorrido)

        signatario._gz_trocar_contato(email="ana.nova@example.com", motivo="(TC/2026/00005)")

        signatario.invalidate_recordset()
        self.assertEqual(signatario.state, "pendente")
        self.assertFalse(signatario.aberto_em)
        self.assertFalse(signatario.documento_aberto)
        self.assertFalse(signatario.documento_percorrido)
        self.assertFalse(signatario.user_agent)
        self.assertEqual(sorted(pedido.log_ids.filtered(
            lambda l: l.acao in ("visualizado", "baixado")).mapped("acao")),
            ["baixado", "visualizado"], "a trilha guarda o que aconteceu com o link antigo")

        novo = signatario._gz_gerar_token()
        self.assertEqual(self.url_open("/gz/sign/%s" % novo, headers=NAVEGA).status_code, 200)
        self.assertEqual(len(pedido.log_ids.filtered(lambda l: l.acao == "visualizado")), 2,
                         "abrir o link novo é um \"visualizado\" novo")
        signatario.invalidate_recordset()
        self.assertTrue(signatario._gz_registrar_assinatura(aceite="Ana Leitora", ip="10.0.0.9"))
        nota = pedido.log_ids.filtered(lambda l: l.acao == "assinado").notas
        self.assertIn("Documento aberto antes de assinar: não.", nota)
        self.assertNotIn("Percorreu o documento", nota)
