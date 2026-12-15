# -*- coding: utf-8 -*-
"""FN4 (21/10/2026, pacote 2110b): os textos depois de assinar — `decisao_n4.md`.

1. "Levo na recepção": o "Enviado para aprovação" diz o que levar à recepção da unidade (frase do
   dono), nunca "Você pode enviar pelo mesmo link" — pelo {faltam_frase}, que vale também para o
   texto que a unidade personalizou com essa variável.
2. "Enviar depois": UMA mensagem só — o link das fotos sai na hora; o "em aprovação… ainda
   faltam… pelo mesmo link" que esperava a tela das fotos é descartado ("Descartada: já recebeu o
   link dos documentos.").
3. As mensagens de documentos (texto padrão) dizem o mesmo que o alerta da tela: a liberação do
   cadastro para agendar depende dos documentos. O texto que a unidade salvou não muda.
4. "Convênio Convênio" no servidor: a mensagem de indicação, o {dependentes_frase} e o exemplo dele
   — a regra do JS, num ajudante só (`com_convenio`).
5. A situação do pedido pelo link pessoal: assinado, sem o "Prefiro fazer com ajuda" (antes de
   assinar, continua) — no navegador.

Acréscimo (auditoria de segurança da n123, "Segurança 2110b"):
6. N-B1: o e-mail obrigatório não se contorna pelo "salvar parcial" — o envio reconfere os dados
   salvos com a regra da T3, e o parcial grava só e-mail válido.
7. N-I1: a espera da página tem teto (30 min), mesmo com a data gravada no futuro.
8. N-I2: a equipe não grava por RPC os campos que só o servidor grava (`CAMPOS_DO_SERVIDOR`).

O WhatsApp é SEMPRE simulado. Os termos são reais."""
from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import unquote

import odoo.tests

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from .test_cadastro_titular import DADOS_TITULAR, _foto
from .test_m2_funil_curto import DEP, SILENCIO, _M2, _M2Tour

try:
    from ..models.mensagens import EXEMPLO, com_convenio
except ImportError:  # o vermelho: a n123 ainda não tem o ajudante
    com_convenio = None
    from ..models.mensagens import EXEMPLO

APROVACAO = "foi enviado para aprovação"
PELO_LINK = "pelo mesmo link"
#: o alerta da tela das fotos (FN1), como frase de mensagem
ALERTA = ("A liberação do seu cadastro para agendar consultas e exames depende do recebimento "
          "destes documentos.")


class _N4(_M2):

    def _rpc(self, url, **params):
        resultado = super()._rpc(url, **params)
        self.env.invalidate_all()               # a página gravou noutro ambiente
        return resultado

    def _rodar_fila(self):
        super()._rodar_fila()
        self.env.invalidate_all()

    def _envio(self, adesao, momento):
        return adesao.sudo().envio_ids.filtered(lambda e: e.momento == momento)

    def _assinado(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self._rodar_fila()                       # a pessoa está na tela das fotos
        self.assertFalse(self._textos(APROVACAO), "o 'em aprovação' espera a tela das fotos")
        return adesao

    def _unidade_nome(self):
        return self.unidade._gz_adesao_recepcao()["nome"]

    def _ao_associado(self):
        return [t for _f, t in self.enviados if "código Convsul" not in t]


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn4")
class TestN4Mensagens(_N4, HttpCase):

    # ── 1. Levo na recepção ─────────────────────────────────────────────
    def test_levo_na_recepcao_diz_o_que_levar_e_nao_o_link(self):
        adesao = self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")["ok"])
        self._rodar_fila()
        textos = self._textos(APROVACAO)
        self.assertEqual(len(textos), 1, textos)
        self.assertIn(
            "Leve a conta de luz e o documento com foto à recepção da %s. A liberação do seu "
            "cadastro para agendar consultas e exames depende desses documentos." % self._unidade_nome(),
            textos[0])
        self.assertNotIn(PELO_LINK, textos[0])
        self.assertNotIn("ainda faltam", textos[0])
        self.assertFalse(self._envio(adesao, "documentos_faltam"), "sem lembrete de documentos")

    def test_levo_na_recepcao_so_o_que_ainda_falta(self):
        self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")["ok"])
        self._rodar_fila()
        textos = self._textos(APROVACAO)
        self.assertEqual(len(textos), 1, textos)
        self.assertIn("Leve o documento com foto à recepção da %s. A liberação do seu cadastro para "
                      "agendar consultas e exames depende desse documento." % self._unidade_nome(),
                      textos[0])
        self.assertNotIn("conta de luz", textos[0])
        self.assertNotIn(PELO_LINK, textos[0])

    def test_texto_personalizado_com_faltam_frase_recebe_a_frase_da_recepcao(self):
        """O mecanismo é a variável {faltam_frase}: a unidade que personalizou o texto com ela
        recebe a frase da recepção; o texto dela não é regravado."""
        mensagem = self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "em_aprovacao")
        proprio = "{nome}, recebemos o seu {tipo_pedido} nº {pedido}.\n{faltam_frase}"
        mensagem.texto_whatsapp = proprio
        self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")["ok"])
        self._rodar_fila()
        textos = self._textos("recebemos o seu pré-cadastro")
        self.assertEqual(len(textos), 1, self._ao_associado())
        self.assertIn("Leve a conta de luz e o documento com foto à recepção da", textos[0])
        self.assertNotIn(PELO_LINK, textos[0])
        self.assertEqual(mensagem.texto_whatsapp, proprio)

    def test_pedido_de_documento_da_equipe_continua_com_o_link(self):
        """A frase da recepção é só para as fotos do cadastro: o documento que a equipe pediu
        (com o link) continua "pelo mesmo link"."""
        adesao = self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")["ok"])
        adesao.sudo().write({"docs_pedidos": "foto_conta"})
        frase = adesao.sudo()._gz_mensagem_valores("em_aprovacao")["faltam_frase"]
        self.assertIn(PELO_LINK, frase)

    # ── 2. Enviar depois ────────────────────────────────────────────────
    def test_enviar_depois_manda_uma_mensagem_so(self):
        adesao = self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="depois")["ok"])
        aprovacao = self._envio(adesao, "em_aprovacao")
        self.assertEqual(aprovacao.estado, "cancelado", "descartado já na escolha")
        self.assertEqual(aprovacao.erro, "Descartada: já recebeu o link dos documentos.")
        self._rodar_fila()
        self.assertFalse(self._textos(APROVACAO), self._ao_associado())
        self.assertFalse(self._textos(PELO_LINK))
        links = self._textos("/adesao/documentos/%s/" % adesao.id)
        self.assertEqual(len(links), 1, "o link das fotos sai na hora")
        self.assertIn("ainda precisamos de: a foto da conta de luz e a foto do documento", links[0])
        self.assertIn(ALERTA, links[0], "o link diz o que falta e o que acontece sem os documentos")
        textos = self._ao_associado()
        self.assertEqual(len(textos), 2, textos)
        self.assertIn("foi assinado agora", textos[0])
        self.assertIn("/adesao/documentos/%s/" % adesao.id, textos[1])
        # o "em aprovação" de um fato DEPOIS do link (uma alteração) é outra notícia: vale
        depois = adesao.sudo()._gz_avisar("em_aprovacao", chave="em_aprovacao:alt:9")
        self.assertEqual(depois._gz_por_que_nao_vale(), "")

    def test_enviar_depois_sem_o_link_a_aprovacao_ainda_sai(self):
        """Com o momento "Documentos que faltam" desligado na unidade o link não sai: o "em
        aprovação" é a única mensagem e sai, com o que falta."""
        self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "documentos_faltam").ativo = False
        self._assinado()
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="depois")["ok"])
        self._rodar_fila()
        textos = self._textos(APROVACAO)
        self.assertEqual(len(textos), 1, self._ao_associado())
        self.assertIn("ainda faltam: a foto da conta de luz e a foto do documento", textos[0])

    # ── 3. O alerta da tela nas mensagens de documentos ─────────────────
    def test_mensagens_de_documentos_com_o_alerta_da_tela(self):
        adesao = self._assinado()
        tela = adesao.sudo()._gz_docs_alerta().lower()
        self.assertIn(ALERTA.lower().rstrip("."), tela, "a mesma frase do alerta da tela")
        for momento in ("documentos_faltam", "documento_pedido"):
            with self.subTest(momento=momento):
                padrao = self.unidade._gz_adesao_mensagem(momento)["texto_whatsapp"]
                self.assertIn(ALERTA, padrao)
                self.assertNotIn("para aprovar", padrao)
        lembrete = adesao.sudo()._gz_avisar("documentos_faltam", chave="documentos_faltam:1")
        self.assertIn(ALERTA, lembrete._gz_texto())
        self.assertIn("ainda precisamos de: a foto da conta de luz", lembrete._gz_texto())
        # o texto que a unidade salvou continua o dela
        mensagem = self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "documentos_faltam")
        mensagem.texto_whatsapp = "Faltam {faltam}: {link_documentos}"
        self.assertNotIn(ALERTA, lembrete._gz_texto())
        self.assertTrue(mensagem.personalizado)

    # ── 4. "Convênio Convênio" no servidor ──────────────────────────────
    def test_convenio_sem_duplicar_no_servidor(self):
        self.assertTrue(com_convenio, "o ajudante único do servidor (com_convenio)")
        for nome, esperado in (("Coop Auto", "convênio Coop Auto"),
                               ("Convênio Coop Auto", "Convênio Coop Auto"),
                               ("CONVENIO Coop", "CONVENIO Coop"),
                               ("convênio", "convênio"),
                               ("  Convenio  Sul ", "Convenio  Sul"),
                               ("Convenios Unidos", "convênio Convenios Unidos"),
                               ("", "convênio")):
            with self.subTest(nome=nome):
                self.assertEqual(com_convenio(nome), esperado)
        self.assertNotRegex(EXEMPLO["dependentes_frase"], r"(?i)conv[eê]nio\s+conv[eê]nio")
        self.assertIn("no seu Convênio Exemplo", EXEMPLO["dependentes_frase"])
        self.coop.gz_adesao_nome = "Convênio Coop Auto"
        adesao = self._assinado()
        registro = adesao.sudo()
        frase = registro._gz_mensagem_valores("aprovado")["dependentes_frase"]()
        self.assertIn("Bem-vindo(a) ao Convênio Coop Auto!", frase)
        registro.titular_id.gz_referral_codigo = "QZ7K9"
        indicacao = unquote(registro._gz_tela_indicacao())
        self.assertIn("Fiz meu cadastro no Convênio Coop Auto pela Convsul", indicacao)
        self.coop.gz_adesao_nome = "Coop Auto"
        self.assertIn("Fiz meu cadastro no convênio Coop Auto pela Convsul",
                      unquote(registro._gz_tela_indicacao()))
        self.assertIn("Bem-vindo(a) ao convênio Coop Auto!",
                      registro._gz_mensagem_valores("aprovado")["dependentes_frase"]())

    def test_inclusao_aprovada_sem_convenio_duplicado(self):
        """O {dependentes_frase} da inclusão ("Bruna já está no seu convênio …")."""
        self.coop.gz_adesao_nome = "CONVÊNIO Coop Auto"
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "inclusao", "estado": "concluida", "titular_id": self.titular.id,
            "titular_vinculo_id": self.vinculo.id, "convenio_id": self.coop.id,
            "company_id": self.unidade.id})
        self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": "Bruna Lima", "data_nascimento": "2014-01-01",
            "parentesco": "filho", "situacao": "incluido"})
        with patch.object(type(pedido), "_gz_frase_fora_do_pedido", lambda self: ""):
            frase = pedido._gz_mensagem_valores("aprovado")["dependentes_frase"]()
        self.assertEqual(frase, "Bruna já está no seu CONVÊNIO Coop Auto. ")
        self.coop.gz_adesao_nome = "Coop Auto"
        with patch.object(type(pedido), "_gz_frase_fora_do_pedido", lambda self: ""):
            frase = pedido._gz_mensagem_valores("aprovado")["dependentes_frase"]()
        self.assertEqual(frase, "Bruna já está no seu convênio Coop Auto. ")

    # ── 5. A situação do pedido (servidor) ──────────────────────────────
    def test_situacao_diz_se_ja_foi_assinado(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertFalse(adesao.sudo()._gz_situacao_publica(detalhe=True)["assinado"])
        self.assertTrue(self._assinar()["ok"])
        self.assertTrue(adesao.sudo()._gz_situacao_publica(detalhe=True)["assinado"])
        self.assertTrue(adesao.sudo()._gz_situacao_publica()["assinado"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn4")
class TestN4Seguranca(_N4, HttpCase):

    # ── 6. N-B1: o e-mail pelo "salvar parcial" ─────────────────────────
    def test_email_vazio_pelo_salvar_parcial_e_recusado_no_envio(self):
        """A chamada da evidência: o parcial sem e-mail, sem passar pela T3, e o envio."""
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular_parcial",
                                  dados=dict(DADOS_TITULAR, email=""))["ok"])
        self._rpc("/adesao/api/etapa", etapa="t4")
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertFalse(r.get("ok"), r)
        self.assertIn("Informe o seu e-mail", r.get("erro") or "")
        self.assertEqual(self._adesao().estado, "identificada", "o pedido não sai")

    def test_email_trocado_depois_de_validado_e_recusado(self):
        """A outra chamada: a T3 válida e depois o parcial com dois endereços colados."""
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        self._rpc("/adesao/api/titular_parcial",
                  dados={"email": "carlos@example.com,outro@example.com"})
        self.assertFalse(self._adesao().t_email, "o parcial não grava e-mail inválido")
        self._rpc("/adesao/api/etapa", etapa="t4")
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertFalse(r.get("ok"), r)
        self.assertEqual(self._adesao().estado, "identificada")
        # o parcial com e-mail válido continua gravando, e o envio segue
        self._rpc("/adesao/api/titular_parcial", dados={"email": "carlos@example.com"})
        self.assertEqual(self._adesao().t_email, "carlos@example.com")
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertTrue(r.get("ok"), r)

    def test_outros_dados_do_titular_tambem_sao_reconferidos(self):
        """Pelo mesmo caminho (parcial sem a T3) saía também o CEP faltando."""
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular_parcial", dados=dict(DADOS_TITULAR, cep=""))
        self._rpc("/adesao/api/etapa", etapa="t4")
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertFalse(r.get("ok"), r)
        self.assertIn("CEP", r.get("erro") or "")

    # ── 7. N-I1: a espera da página tem teto ────────────────────────────
    def test_espera_da_pagina_tem_teto_com_data_no_futuro(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        adesao.sudo().write({"autenticado_em": datetime(2099, 1, 1)})
        agora = fields.Datetime.now()
        espera = adesao.sudo()._gz_espera_na_pagina("recebido", agora)
        self.assertTrue(espera)
        self.assertLessEqual(espera, agora + timedelta(minutes=30), "no máximo 30 min de agora")
        recebido = self._envio(adesao, "recebido")
        recebido.sudo().write({"proxima_em": agora - timedelta(seconds=1)})
        self._rodar_fila()
        self.assertLessEqual(recebido.proxima_em, fields.Datetime.now() + timedelta(minutes=30))
        # passados os 30 min desde que entrou na fila, a data no futuro não segura mais
        self.env.cr.execute("UPDATE gz_clinica_adesao_envio SET create_date = %s WHERE id = %s",
                            (agora - timedelta(minutes=31), recebido.id))
        recebido.invalidate_recordset()
        recebido.sudo().write({"proxima_em": agora - timedelta(seconds=1)})
        self._rodar_fila()
        self.assertEqual(recebido.estado, "enviado", recebido.erro)
        self.assertEqual(len(self._textos("Falta 1 passo")), 1)
        # o mesmo para a tela das fotos (marca t6 no futuro)
        cadastro = adesao.sudo()
        cadastro.write({"funil_marcas": dict(cadastro.funil_marcas, t6="2099-01-01 00:00:00")})
        with patch.object(type(cadastro), "_gz_fotos_faltando", lambda self: ["foto_conta"]):
            espera = cadastro._gz_espera_na_pagina("em_aprovacao", agora)
            self.assertTrue(espera)
            self.assertLessEqual(espera, agora + timedelta(minutes=30))
            self.assertFalse(cadastro._gz_espera_na_pagina(
                "em_aprovacao", agora, registrada_em=agora - timedelta(minutes=31)))

    # ── 8. N-I2: os campos do servidor ──────────────────────────────────
    def test_equipe_nao_grava_os_campos_do_servidor(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        recepcao = new_test_user(
            self.env, login="fn4_recepcao", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        gestor = new_test_user(
            self.env, login="fn4_gestor", groups="base.group_user,gz_clinica.group_gestor",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        agora = fields.Datetime.now()
        for usuario in (recepcao, gestor):
            pedido = adesao.with_user(usuario).with_context(allowed_company_ids=self.unidade.ids)
            for vals in ({"autenticado_em": agora}, {"autenticacao_final": "0000"},
                         {"funil_marcas": {"t6": "2099-01-01 00:00:00"}},
                         {"docs_escolha": "recepcao"}, {"docs_escolha_em": agora},
                         {"aceite_em": agora}, {"assinada_em": agora},
                         {"primeiro_envio_em": agora}):
                with self.subTest(usuario=usuario.login, campos=sorted(vals)):
                    with self.assertRaises(AccessError):
                        pedido.write(vals)
            # guarda: o resto do pedido segue gravável pela equipe
            pedido.write({"alertas": "Conferir no balcão."})
        adesao.invalidate_recordset()
        self.assertFalse(adesao.docs_escolha)
        self.assertNotIn("t6", adesao.funil_marcas or {})
        # o sistema (sudo, nos fatos) e o administrador continuam gravando
        self.assertTrue(self._assinar()["ok"])
        self.env.invalidate_all()
        self.assertTrue(adesao.assinada_em)
        admin = new_test_user(self.env, login="fn4_admin", groups="base.group_system",
                              company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        adesao.with_user(admin).with_context(allowed_company_ids=self.unidade.ids).write(
            {"docs_escolha_em": agora})
        self.assertEqual(adesao.docs_escolha_em, agora)


class _N4Tour(_M2Tour):
    """A situação do pedido pelo link pessoal, no navegador (o tour `gz_adesao_situacao_ajuda`
    decide pelo título: "Falta a sua assinatura" → o botão de ajuda aparece; assinado → não
    aparece, e a recepção da unidade sim)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.unidade.gz_adesao_whatsapp_recepcao = "48 99952-9503"

    def _abrir_pelo_link(self, adesao):
        link = adesao.sudo()._gz_link_acompanhar()
        with mute_logger(*SILENCIO):
            self.start_tour(link[link.index("/adesao/r/"):], "gz_adesao_situacao_ajuda", timeout=120)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn4")
class TestN4TourSituacao(_N4Tour, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_pedido_assinado_sem_prefiro_fazer_com_ajuda(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self._abrir_pelo_link(adesao)

    @odoo.tests.no_retry
    def test_antes_de_assinar_continua_com_a_ajuda(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self._abrir_pelo_link(adesao)
