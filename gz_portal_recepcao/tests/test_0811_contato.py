# -*- coding: utf-8 -*-
"""Obra 0811 — lote R-SEG, parte 2: o contato na Gestão de Contratos.

* "Atualizar contato" (CD-1; PRD §3 R1, §5-B): só o titular com contrato assinado desta unidade;
  documento conferido; o código vai ao contato NOVO e a pessoa o digita no aparelho dela (a página
  pública do núcleo) — a área nunca mostra o código; a situação é só de quem começou; o contato
  anterior não aparece; "Não fui eu" e a 2ª troca em 90 dias ficam com o gestor; teto por hora;
* O7 (b): o Corrigir do pedido NÃO assinado muda o celular e o e-mail (o termo refeito vai ao
  contato novo); depois de assinado, não;
* item 13: "Número errado" bloqueia o número; o Reenviar recusa; o "Desfazer" solta;
* Q3: no Contrato de Dependentes o celular compartilhado segue com aviso (o da equipe, não);
* canal (N2b): o e-mail de usuário do sistema é recusado com a frase da EQUIPE na área e com a
  frase neutra na página pública (pedido devolvido), que nunca diz que o e-mail tem conta;
* SEG-1: a recepcionista não troca o próprio nome, celular nem e-mail pela conta do portal;
* `_gz_contato_da_equipe` estendido: a recepcionista que também é associada é da equipe."""
import json
import re
import secrets
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..controllers import area as area_ctl
from .comum import AREA, arvore, valor
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

CELULAR_NOVO = "(48) 99917-4950"


def _erros(html):
    return re.findall(r'class="gz-erro"[^>]*>([^<]*)<', html)


class _Contato(_R4):

    def _postar(self, caminho, dados=None, pagina=AREA, **kw):
        """Um POST da área com o CSRF da página e um código de ato NOVO (o que o servidor gera)."""
        csrf = valor(arvore(self.url_open(pagina).text), "csrf_token")
        dados = dict(dados or {}, csrf_token=csrf, ato=secrets.token_urlsafe(24))
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data=dados, allow_redirects=False, **kw)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811Contato(_Contato, HttpCase):

    def setUp(self):
        super().setUp()
        self.whatsapps = []
        Troca = type(self.env["gz.clinica.contato.troca"])

        def whatsapp(registro, telefone, texto):
            self.whatsapps.append((telefone, texto))
            return {"ok": True, "motivo": ""}

        def email(registro, para, assunto, texto):
            return {"ok": True, "fila": False, "erro": ""}

        for nome, falso in (("_gz_whatsapp", whatsapp), ("_gz_email", email)):
            remendo = patch.object(Troca, nome, falso)
            remendo.start()
            self.addCleanup(remendo.stop)

    # ── utilidades ──────────────────────────────────────────────────────
    def _gaveta(self, vinculo):
        return AREA + "/editar/%d/contato" % vinculo.id

    def _enviar_codigo(self, vinculo, documento=True, **dados):
        pagina = self._gaveta(vinculo)
        html = arvore(self.url_open(pagina).text)
        campos = {"csrf_token": valor(html, "csrf_token"), "ato": valor(html, "ato")}
        if documento:
            campos["documento"] = "1"
        campos.update(dados)
        with mute_logger(*SILENCIO):
            return self.url_open(pagina, data=campos, allow_redirects=False)

    def _log(self, ato):
        return self.env["gz.recepcao.log"].sudo().search([("ato", "=", ato)])

    def _confirmar_como_pessoa(self, texto):
        """A PESSOA, no celular novo: abre o link da mensagem e digita o código lá."""
        codigo = re.search(r"\*(\d{6})\*", texto).group(1)
        token = re.search(r"/contato/confirmar/([A-Za-z0-9_\-]+)", texto).group(1)
        self.opener.cookies.clear()
        self.authenticate(None, None)
        pagina = self.url_open("/contato/confirmar/%s" % token)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)
        resposta = self.url_open("/contato/confirmar/%s" % token,
                                 data={"csrf_token": csrf, "codigo": codigo})
        self.assertIn("Pronto", resposta.text)
        return codigo

    # ── Atualizar contato ──────────────────────────────────────────────
    def test_atualizar_contato_presente_com_o_codigo_no_aparelho_da_pessoa(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        gaveta = self.url_open(self._gaveta(vinculo)).text
        self.assertIn("Atualizar contato", gaveta)
        self.assertIn("(48) 99123-4567", gaveta, "o contato de hoje, inteiro (B3)")
        # sem o documento conferido: recusa, nada começa
        resposta = self._enviar_codigo(vinculo, documento=False, celular=CELULAR_NOVO)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Marque que conferiu o documento original com foto.", resposta.text)
        self.assertFalse(self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", titular.id)]))
        self.assertEqual(len(self._log("contato_negado")), 1)
        # com o documento: o código vai ao celular NOVO; a área não vê o código
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", titular.id)])
        self.assertEqual(troca.estado, "aguardando")
        self.assertEqual(troca.origem, "Gestão de Contratos")
        self.assertTrue(resposta.headers["Location"].endswith(
            "/editar/%d/contato/%d" % (vinculo.id, troca.id)))
        telefone, texto = self.whatsapps[-1]
        self.assertTrue(re.sub(r"\D", "", telefone).endswith("48999174950"))
        codigo = re.search(r"\*(\d{6})\*", texto).group(1)
        situacao = self.url_open(resposta.headers["Location"]).text
        self.assertIn("Código enviado para", situacao)
        self.assertIn("(48) 99917-4950", situacao)
        self.assertIn("Ver se já confirmou", situacao)
        self.assertNotIn(codigo, situacao, "a área mostrou o código")
        self.assertEqual(self._log("contato_codigo").campo, troca.name)
        self.assertNotIn(codigo, " ".join(self._log("contato_codigo").mapped("campo")))
        # a pessoa confirma no aparelho dela; a recepcionista vê a conclusão
        self._confirmar_como_pessoa(texto)
        self._como(self.recep)
        for _vez in range(2):
            pronto = self.url_open(resposta.headers["Location"]).text
        self.assertIn("Pronto. O contato de", pronto)
        self.assertIn("Celular agora: (48) 99917-4950.", pronto)
        self.assertIn("Links e códigos enviados ao contato antigo deixaram de valer.", pronto)
        self.assertNotIn("99123-4567", pronto, "o contato anterior apareceu (CD-2)")
        self.assertEqual(len(self._log("contato_trocou")), 1, "uma linha por troca")
        titular.invalidate_recordset()
        self.assertTrue(re.sub(r"\D", "", titular.phone).endswith("48999174950"))

    def test_a_troca_e_so_de_quem_comecou(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        situacao = resposta.headers["Location"]
        self._como(self.recep2)
        self.assertEqual(self.url_open(situacao).status_code, 404)
        # vínculo que não é de titular com contrato assinado (forjado): 404 neutro
        self.assertEqual(self.url_open(AREA + "/editar/999999/contato").status_code, 404)
        dependente = self._familia(vinculo).filtered(lambda v: v.tipo_titularidade == "dependente")
        self.assertEqual(self.url_open(self._gaveta(dependente[:1])).status_code, 404)

    def test_reenviar_espera_um_minuto_e_corrigir_o_numero_cancela(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        situacao = resposta.headers["Location"]
        self.assertIn("Reenviar", self.url_open(situacao).text)
        resposta = self._postar(situacao + "/reenviar", pagina=situacao)
        self.assertIn("Espere 1 minuto para reenviar.", resposta.text)
        resposta = self._postar(situacao + "/cancelar", pagina=situacao)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(self._gaveta(vinculo)))
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", vinculo.paciente_id.id)])
        self.assertEqual(troca.estado, "cancelada")
        self.assertIn("Nada foi trocado", self.url_open(situacao).text)

    def test_nao_fui_eu_fica_com_o_gestor(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        bloqueado = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", CPF_DIGITOS)], limit=1)
        bloqueado.write({"gz_rc_suspeita_em": fields.Datetime.now()})
        gaveta = self.url_open(self._gaveta(vinculo)).text
        self.assertIn("alguém disse que não fez um pedido com este CPF", gaveta)
        self.assertNotIn('name="celular"', gaveta)
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("A troca de contato fica com o gestor.", resposta.text)
        self.assertFalse(self.whatsapps)
        # o gestor (no Odoo) troca
        troca = vinculo.paciente_id.sudo()._gz_atualizar_contato(
            celular="48999174950", autor=self.gestor, unidade=self.unidade,
            documento_conferido=True)
        self.assertEqual(troca.sudo().estado, "aguardando")

    def test_segunda_troca_em_90_dias_fica_com_o_gestor(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id.sudo()
        titular._gz_atualizar_contato(
            email="carlos.provado@example.com", autor=self.gestor, unidade=self.unidade,
            como="aprovacao", prova={"ref": "teste", "nome": "AUT/TESTE", "texto": "teste",
                                     "celular": None, "email": "carlos.provado@example.com"})
        gaveta = self.url_open(self._gaveta(vinculo)).text
        self.assertIn("já trocou o contato em", gaveta)
        self.assertIn("Outra troca em menos de 90 dias fica com o gestor.", gaveta)
        self.assertNotIn('name="celular"', gaveta)

    def test_sem_teto_da_area_no_envio_do_codigo(self):
        """V4 (conselho V3, ENG-02; régua do dono: só a validade de 10 min e as 5 tentativas do
        código): a área não tem mais teto por hora no "Enviar o código" — com 40 envios e recusas
        na hora, o envio segue (antes: 429 "Muitas trocas de contato nesta hora")."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        Log = self.env["gz.recepcao.log"].sudo()
        for ato in ("contato_codigo", "contato_negado") * 20:
            Log.create({"ato": ato, "usuario_id": self.recep.id, "empresa_id": self.unidade.id})
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        self.assertEqual(resposta.status_code, 303, resposta.text[:300])
        self.assertNotIn("contato_codigo", area_ctl.TETOS)

    def test_gaveta_e_situacao_com_teto_e_registro(self):
        """Revisão p2 (I1, Minor 5): a gaveta mostra o contato COMPLETO — cada abertura deixa uma
        linha (`abriu_contato`) e tem teto por hora; a situação também."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self.url_open(self._gaveta(vinculo))
        self.assertEqual(len(self._log("abriu_contato")), 1)
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        situacao = resposta.headers["Location"]
        self.assertEqual(len(self._log("abriu_contato")), 2, "o GET do envio também conta")
        with patch.dict(area_ctl.TETOS, {"abriu_contato": 0}):
            self.assertEqual(self.url_open(self._gaveta(vinculo)).status_code, 429)
            self.assertEqual(self.url_open(situacao).status_code, 429)
        # o re-render da recusa do POST também conta
        antes = len(self._log("abriu_contato"))
        self._enviar_codigo(vinculo, documento=False, celular="(48) 99917-4951")
        self.assertEqual(len(self._log("abriu_contato")), antes + 2)

    def test_vinculo_de_outra_unidade_e_acoes_de_outra_recepcionista(self):
        """Revisão p2 (Minor 4): o titular de OUTRA unidade → 404; o "Reenviar" e o "Corrigir o
        número" de outra recepcionista → 404 (a troca segue esperando)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        resposta = self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        situacao = resposta.headers["Location"]
        self._como(self.recep2)
        for acao in ("reenviar", "cancelar"):
            self.assertEqual(self._postar(situacao + "/" + acao).status_code, 404, acao)
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", vinculo.paciente_id.id)])
        self.assertEqual(troca.estado, "aguardando")
        outra = self.env["res.company"].create({"name": "Unidade Outra (contato)"})
        vinculo.convenio_id.sudo().convenio_company_id = outra
        self.assertEqual(self.url_open(self._gaveta(vinculo)).status_code, 404)

    def test_confirmada_entra_no_registro_sem_reabrir(self):
        """Revisão p2 (Minor 6): a confirmação no aparelho da pessoa já grava `contato_trocou`
        (com quem começou), sem a recepcionista reabrir a situação."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._enviar_codigo(vinculo, celular=CELULAR_NOVO)
        self._confirmar_como_pessoa(self.whatsapps[-1][1])
        registro = self._log("contato_trocou")
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.usuario_id, self.recep)
        self.assertFalse(registro.ip, "a confirmação é do aparelho da pessoa")

    def test_slots_do_contato(self):
        """Os slots (o L2/L3/L4 os chamam): o "Atualizar contato" do titular com contrato
        assinado; nunca na ficha de conferência."""
        pedido = self._cadastro_assinado()
        Consulta = self.env["gz.recepcao.consulta"]
        self.assertEqual(Consulta._gz_ficha_extra(pedido)["contato"]["url"], "",
                         "na conferência o Atualizar contato não aparece")
        self.assertIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get("Location", ""))
        vinculo = pedido.titular_vinculo_id
        Qweb = self.env["ir.qweb"]
        url = self._gaveta(vinculo)
        html = str(Qweb._render("gz_portal_recepcao.slot_titular_contato",
                                {"vinculo_id": vinculo.id}))
        self.assertIn(url, html)
        # OP (25/11): o "Editar contrato" leva à ficha; o endereço do contato vem pronto (`contato`)
        html = str(Qweb._render("gz_portal_recepcao.slot_busca_contato", {"r": {
            "editar": AREA + "/familia/%d" % vinculo.id,
            "contato": self.env["gz.recepcao.contato"]._gz_url(vinculo, self.unidade)}}))
        self.assertIn(url, html)
        self.assertNotIn("Atualizar", str(Qweb._render(
            "gz_portal_recepcao.slot_busca_contato", {"r": {"editar": "", "contato": ""}})))
        pedido.invalidate_recordset()
        self.assertEqual(Consulta._gz_ficha_extra(pedido)["contato"]["url"], url)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811ContatoPedido(_Contato, HttpCase):
    """O7 (b), item 13, Q3 e o canal da recusa — o contato do PEDIDO."""

    def _esperando(self):
        """O pré-cadastro pela área, ainda NÃO assinado (esperando o associado)."""
        resposta = self._enviar()
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        return self._pedido()

    # ── O7 (b): o Corrigir antes da assinatura ─────────────────────────
    def test_corrigir_muda_o_celular_e_o_email_antes_da_assinatura(self):
        pedido = self._esperando()
        form = self.env["gz.recepcao.acao"]._gz_corrigir_form(pedido)
        self.assertTrue(form["contato"]["pode"])
        revisao, confirmacao = self._corrigir(pedido, celular="(48) 99555-0001",
                                              email="carlos.certo@example.com")
        self.assertTrue(confirmacao, re.findall(r'class="gz-erro"[^>]*>([^<]*)<', revisao.text))
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido.invalidate_recordset()
        self.assertTrue(pedido.celular.endswith("48995550001"))
        self.assertEqual(pedido.t_email, "carlos.certo@example.com")
        correcao = pedido.gz_rc_correcao_ids[:1]
        rotulos = {m["rotulo"]: m for m in correcao.mudancas}
        self.assertIn("Celular", rotulos)
        self.assertEqual(rotulos["Celular"]["antes"], "", "o contato anterior não fica (CD-2)")
        self.assertIn("E-mail", rotulos)
        # o termo refeito foi ao celular NOVO (nada ao anterior)
        self._rodar_fila()
        para_novo = [t for f, t in self.enviados if "48995550001" in re.sub(r"\D", "", f)]
        self.assertTrue(para_novo, "o termo refeito não foi ao celular novo")

    def test_previa_e_gravacao_pela_regra_unica_da_adesao(self):
        """V4 (conselho V3, ENG-04): a regra do O7 mora só na adesão — a PRÉVIA do Corrigir chama
        `_gz_contato_da_correcao(simular=True)` e a gravação a chama de novo (sem simular); a
        cópia da área (`_gz_rc_contato_proposto`) saiu. Antes: a prévia tinha a regra própria e
        não chamava a da adesão."""
        pedido = self._esperando()
        Adesao = type(self.env["gz.clinica.adesao"])
        original = Adesao._gz_contato_da_correcao
        chamadas = []

        def espia(registro, *args, **kwargs):
            chamadas.append(bool(kwargs.get("simular")))
            return original(registro, *args, **kwargs)

        with patch.object(Adesao, "_gz_contato_da_correcao", espia):
            revisao, confirmacao = self._corrigir(pedido, celular="(48) 99555-0003")
        self.assertTrue(confirmacao, re.findall(r'class="gz-erro"[^>]*>([^<]*)<', revisao.text))
        self.assertIn(True, chamadas, "a prévia não chamou a regra da adesão (simular=True)")
        self.assertIn(False, chamadas, "a gravação não passou pela regra da adesão")
        self.assertFalse(hasattr(Adesao, "_gz_rc_contato_proposto"), "a cópia da área ficou")

    def test_corrigir_o_contato_depois_de_assinado_e_recusado(self):
        pedido = self._cadastro_assinado()
        form = self.env["gz.recepcao.acao"]._gz_corrigir_form(pedido)
        self.assertFalse(form["contato"]["pode"])
        self.assertIn("Atualizar contato", form["contato"]["motivo"])
        revisao, confirmacao = self._corrigir(pedido, celular="(48) 99555-0002")
        self.assertIsNone(confirmacao)
        pedido.invalidate_recordset()
        self.assertTrue(pedido.celular.endswith("48991234567"))

    def test_corrigir_com_o_email_da_equipe_diz_o_motivo(self):
        """Canal da EQUIPE (`autor`): a recusa diz o motivo."""
        pedido = self._esperando()
        revisao, confirmacao = self._corrigir(pedido, email="gustavo.gestor@convsul.test")
        self.assertIsNone(confirmacao)
        self.assertIn("Este e-mail é de um usuário do sistema", revisao.text)
        revisao, confirmacao = self._corrigir(pedido, celular="(48) 99777-1234")
        self.assertIsNotNone(confirmacao)   # celular livre: segue
        self.recep2.partner_id.sudo().phone = "+55 48 99777-0099"
        revisao, confirmacao = self._corrigir(pedido, celular="(48) 99777-0099")
        self.assertIsNone(confirmacao)
        self.assertIn("Este celular é de alguém da equipe", revisao.text)

    def test_devolvido_pela_pagina_a_frase_neutra(self):
        """Canal da PÁGINA (o associado corrige o pedido devolvido, sem `autor`): a frase neutra —
        a página nunca diz que o e-mail tem conta."""
        pedido = self._cadastro_assinado()
        caminho = AREA + "/pedido/%d/devolver" % pedido.id
        _html, csrf, ato, versao = self._form(caminho)
        with mute_logger(*SILENCIO):
            self.url_open(caminho, data={"csrf_token": csrf, "ato": ato, "versao": versao,
                                         "motivo": "o número da casa está faltando"},
                          allow_redirects=False)
        self._como_pessoa(trecho="pediu uma correção")
        self.assertTrue(self._rpc("/adesao/api/pedido/codigo_enviar")["ok"])
        info = self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        titular = dict(info["salvos"]["dados"], numero="121", email="gustavo.gestor@convsul.test")
        resposta = self._rpc("/adesao/api/pedido/salvar", aceite=True, titular=titular,
                             dependentes=[])
        self.assertFalse(resposta["ok"])
        texto = str(resposta)
        self.assertIn("Este e-mail não pode ser usado neste pedido", texto)
        self.assertNotIn("usuário do sistema", texto)

    # ── item 13: número errado ─────────────────────────────────────────
    def test_numero_errado_bloqueia_o_reenvio_e_o_desfazer_solta(self):
        pedido = self._esperando()
        pedido.sudo().write({"aviso_falhou": True})
        resposta = self._postar(AREA + "/pedido/%d/ligacao" % pedido.id,
                                {"resultado": "numero_errado"})
        self.assertIn("aviso=numero_errado", resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertTrue(pedido._gz_numero_bloqueado())
        # quem marcou, no mesmo dia, vê o "Desfazer"
        extra = self.env["gz.recepcao.consulta"].with_user(self.recep)._gz_ficha_extra(pedido)
        self.assertIn("Número marcado como errado", extra["contato"]["numero_errado"])
        resposta = self._postar(AREA + "/pedido/%d/reenviar" % pedido.id)
        self.assertIn("Este número foi marcado como errado. Atualize o contato antes de "
                      "reenviar.", resposta.text)
        resposta = self._postar(extra["contato"]["desfazer"])
        self.assertIn("aviso=numero_errado_desfeito", resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertFalse(pedido._gz_numero_bloqueado())

    def test_desfazer_so_de_quem_marcou_e_no_mesmo_dia(self):
        """Ruling da revisão p2 (I2): o "Desfazer" é de QUEM marcou e só no MESMO DIA local da
        unidade; outra recepcionista ou o dia seguinte → recusa, e o número continua bloqueado."""
        pedido = self._esperando()
        pedido.sudo().write({"aviso_falhou": True})
        self._postar(AREA + "/pedido/%d/ligacao" % pedido.id, {"resultado": "numero_errado"})
        desfazer = AREA + "/pedido/%d/numero_errado/desfazer" % pedido.id
        Consulta = self.env["gz.recepcao.consulta"]
        self._como(self.recep2)
        self.assertEqual(Consulta.with_user(self.recep2)._gz_ficha_extra(pedido)["contato"][
            "desfazer"], "")
        resposta = self._postar(desfazer)
        self.assertIn("Só quem marcou o número como errado desfaz", resposta.text)
        pedido.invalidate_recordset()
        self.assertTrue(pedido._gz_numero_bloqueado())
        # o autor, no dia seguinte
        self._como(self.recep)
        self.env.cr.execute("UPDATE gz_clinica_adesao SET numero_errado_em = numero_errado_em "
                            "- interval '1 day' WHERE id = %s", (pedido.id,))
        self.env.invalidate_all()
        self.assertEqual(Consulta.with_user(self.recep)._gz_ficha_extra(pedido)["contato"][
            "desfazer"], "")
        resposta = self._postar(desfazer)
        self.assertIn("Só quem marcou o número como errado desfaz", resposta.text)
        pedido.invalidate_recordset()
        self.assertTrue(pedido._gz_numero_bloqueado())

    def test_numero_errado_de_outra_unidade_sem_o_nome(self):
        """Revisão p2 (Minor 2, R2-B1): a marca feita noutra unidade aparece sem o nome de quem
        marcou (nada de lá)."""
        pedido = self._esperando()
        outra = self.env["res.company"].create({"name": "Unidade Outra (número)"})
        marca = self.env["gz.clinica.adesao"].sudo().create({
            "cpf": "52998224725", "company_id": outra.id, "convenio_id": self.coop.id,
            "tipo": "cadastro", "estado": "cancelada"})
        marca.write({"numero_errado_em": fields.Datetime.now(),
                     "numero_errado_por_id": self.recep2.id})
        with patch.object(type(pedido), "_gz_numero_errado_marca", lambda registro: marca):
            texto = self.env["gz.recepcao.consulta"]._gz_ficha_extra(pedido)["contato"][
                "numero_errado"]
        self.assertIn("Número marcado como errado em", texto)
        self.assertNotIn(self.recep2.name, texto)

    def test_corrigir_inclusao_nao_muda_o_contato(self):
        """Revisão p2 (Minor 4): no pedido de INCLUSÃO o contato é o do cadastro do titular — o
        Corrigir não o muda (só pelo "Atualizar contato")."""
        aprovado = self._contrato_aprovado()
        resposta = self._enviar(self._dados(
            dep_nome=["Rui Pereira Dias"], dep_data_nascimento=["2019-01-10"],
            dep_parentesco=["filho"], dep_cpf=[""], dep_nome_mae=["Rosa Pereira Dias"],
            dep_nome_pai=["Não declarado"]))
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", aprovado.titular_id.id), ("tipo", "=", "inclusao")],
            order="id desc", limit=1)
        form = self.env["gz.recepcao.acao"]._gz_corrigir_form(pedido)
        self.assertFalse(form["contato"]["pode"])
        self.assertIn("Atualizar contato", form["contato"]["motivo"])
        celular = pedido.celular
        self._corrigir(pedido, celular="(48) 99555-0009")
        pedido.invalidate_recordset()
        self.assertEqual(pedido.celular, celular)

    # ── Q3: o celular compartilhado no balcão ──────────────────────────
    def test_celular_de_outro_cadastro_segue_com_aviso(self):
        self.env["res.partner"].create({"name": "Marta Mesma Casa", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "phone": "+55 48 99123-4567"})
        pedido = self._esperando()
        self.assertIn("Este celular também é usado por Marta", pedido.sudo().alertas or "")


    # ── O8 com o registro de trocas do núcleo e o Corrigir (O7) ──────────
    def test_o8_troca_do_nucleo_e_contato_corrigido(self):
        """O8 (parte 2): quem mudou o contato do pedido no Corrigir (O7) não aprova (outra pessoa
        aprova); e a troca confirmada no registro do NÚCLEO conta como "trocado há menos de 7
        dias"."""
        pedido = self._cadastro_assinado()
        self.env["gz.recepcao.correcao"].sudo().create({
            "pedido_id": pedido.id, "empresa_id": pedido.company_id.id, "origem": "recepcao",
            "usuario_id": self.recep.id, "usuario_nome": self.recep.name,
            "mudancas": [{"quem": "Titular", "rotulo": "Celular", "antes": "",
                          "depois": "(48) 99555-0003"}]})
        ficha = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        self.assertIn("Você mudou o celular ou o e-mail deste pedido no Corrigir", ficha)
        self.assertNotIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get(
            "Location", ""))
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")
        self._como(self.recep2)
        self.assertIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get("Location", ""))
        Acao = self.env["gz.recepcao.acao"]
        pedido.invalidate_recordset()
        self.assertFalse(Acao._gz_contato_trocado_ha_pouco(pedido))
        pedido.titular_id.sudo()._gz_atualizar_contato(
            email="carlos.provado@example.com", autor=self.gestor, unidade=self.unidade,
            como="aprovacao", prova={"ref": "teste", "nome": "AUT/TESTE", "texto": "teste",
                                     "celular": None, "email": "carlos.provado@example.com"})
        self.assertTrue(Acao._gz_contato_trocado_ha_pouco(pedido))


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811ContatoEquipe(_Contato, HttpCase):
    """SEG-1 e SEG-3 do lado da recepcionista."""

    def test_recepcionista_nao_troca_o_proprio_contato_pelo_portal(self):
        parceiro = self.recep.partner_id
        antes = (parceiro.name, parceiro.email, parceiro.phone)
        pagina = self.url_open("/my/account", allow_redirects=False)
        self.assertEqual(pagina.status_code, 303, "a conta do portal leva à área")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', self.url_open(AREA).text).group(1)
        resposta = self.url_open("/my/address/submit", data={
            "csrf_token": csrf, "partner_id": str(parceiro.id), "name": "Outro Nome",
            "email": "outro@example.com", "phone": "+55 48 99000-1111", "street": "Rua X, 1",
            "city": "Criciúma", "zip": "88800-000", "country_id": str(self.env.ref("base.br").id),
            "state_id": str(self.env["res.country.state"].search(
                [("code", "=", "SC"), ("country_id.code", "=", "BR")], limit=1).id),
            "address_type": "billing"})
        self.assertIn("só pelo administrador",
                      json.dumps(json.loads(resposta.text), ensure_ascii=False))
        parceiro.invalidate_recordset()
        self.assertEqual((parceiro.name, parceiro.email, parceiro.phone), antes)

    def test_recepcionista_arquivada_continua_travada(self):
        """Revisão p2 (Minor 4): a recepcionista ARQUIVADA (volta com a mesma senha) continua com
        nome, celular e e-mail travados na conta do portal."""
        parceiro = self.recep.partner_id
        self.recep.sudo().active = False
        travados = parceiro._gz_portal_campos_travados()
        self.assertTrue({"name", "phone", "email"} <= set(travados))

    def test_recepcionista_associada_e_da_equipe(self):
        """`_gz_contato_da_equipe` (N1a) estendido com o grupo da área: a recepcionista que também
        é associada (portal E paciente) não empresta o celular a um pedido."""
        self.recep.partner_id.sudo().write({"is_paciente": True,
                                            "data_nascimento": NASCIMENTO_ADULTO, "phone": "+55 48 99666-0101"})
        self.assertTrue(self.recep._gz_contato_da_equipe())
        with self.assertRaisesRegex(Exception, "alguém da equipe"):
            self.env["res.partner"]._gz_celular_conferir("48996660101")
