# -*- coding: utf-8 -*-
"""FD2 (entrega 1710d, 17/10/2026): as correções das duas auditorias da tag `d1`.

* Segurança (`auditoria_adesao_1610a.md`, "Auditoria da 1710d"): os ataques do auditor
  (`aud_ataques/tests/test_d1.py`, 14 casos) trazidos para cá, no cenário da FD1 (`_CenarioD1`) e
  sem o módulo dele — D1-1 (o POST que não grava lê o histórico sem teto e sem rastro), D1-2 (a
  higiene: NBSP, travessões, marcação, link sem esquema, caminho relativo, o corpo do WhatsApp ao
  cliente), D1-3 (nome do lead com telefone/e-mail na lista), D1-4 (`gz_adesao_ids` quebrava o
  `read()` do vendedor do CRM), D1-5 (anotação invisível e bidi).
* Funcional (`auditoria_funcional_1710b.md`, "Auditoria da 1710d"): D1-M1 (a anotação do caso que
  andou), D1-M2 ("Aviso à equipe" e o motivo da recusa), D1-M3 (lead reaberto de pedido encerrado),
  D1-B1…B6 e B9.

FD2b (`TestD2bAssinatura`, vermelhos contra a tag `d2`): gravar exige a assinatura da linha que o
painel de uma linha parada emite (HMAC do servidor, 24 h, deste link e deste endereço).

Vermelhos contra a tag `d1`: todos os `test_d2_*`, menos os marcados **Guarda** (o ataque do auditor
que já passava na `d1` e continua valendo). A vendedora (`vera`) é USUÁRIA INTERNA: na FD2 o corpo de
uma nota só sai na anotação de usuário interno ou da página (D1-2c) — com ela, a máscara é testada de
verdade.
"""
import re
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, quote, urlsplit

from markupsafe import Markup

from odoo import Command, fields
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_contratos_clinica.tests.assinatura_linha import (VALIDADE_SEGUNDOS, agora_epoch,
                                                                     assinar_linha)
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor, contato_de_teste

from .test_adesao import ENVIO, _Base
from .test_d1_parados_crm import CPF_PAULO, FONE_PAULO, FONE_SITE, _CenarioD1, _migracao
from .test_jornada import _Jornada
from .test_pagina_parados import NAVEGADOR

NOTAS = "/gz/termos/painel/notas/%s"
DIGITOS = re.compile(r"\d")
SAIU = "Anotação salva. Este caso andou e saiu da lista."
ASSINATURA_HTML = re.compile(r'<input type="hidden" name="assinatura" value="([^"]*)"/>')


def _digitos(texto):
    return len(DIGITOS.findall(texto or ""))


def _sem_csrf(html):
    """O HTML sem os valores do CSRF e da assinatura da linha (FD2b) — tokens, não dado de ninguém."""
    html = re.sub(r'name="csrf_token" value="[^"]*"', 'name="csrf_token" value=""', html)
    return re.sub(r'name="assinatura" value="[^"]*"', 'name="assinatura" value=""', html)


def _atributos(html):
    return re.findall(r'\s(title|aria-label|data-[\w-]+|value|placeholder)="([^"]*)"', html)


class _AuxD2(_CenarioD1):

    @classmethod
    def _montar_d2(cls):
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar_d1()
        A, B = cls.unidade, cls.unidade_b
        cls.vera_user = new_test_user(
            cls.env, login="d2_vera", name="Vera Vendedora D1", email="vera.vendas@convsul.test",
            groups="base.group_user", company_id=A.id, company_ids=[(6, 0, (A | B).ids)])
        cls.vera = cls.vera_user.partner_id
        cls.vendedor = new_test_user(
            cls.env, login="d2_vend", groups="base.group_user,sales_team.group_sale_salesman",
            company_id=A.id, company_ids=[(6, 0, (A | B).ids)], email="vend.d1@convsul.test")
        cls.portal = new_test_user(cls.env, login="d2_portal", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="d2_interno", groups="base.group_user",
                                    company_id=A.id, company_ids=[(6, 0, A.ids)])

    def _preparar(self):
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append(fone) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Kamila — auditoria D1")

    def _get_notas(self, ref, fragmento=True):
        return self.url_open(NOTAS % quote(ref, safe=""),
                             params={"fragmento": "1"} if fragmento else None,
                             allow_redirects=False)

    def _post_notas(self, ref, texto, csrf, fragmento=True, extra=None, files=None,
                    assinatura=None):
        """POST do formulário do painel. FD2b: com a assinatura da linha (a que o painel dela leva);
        `assinatura=False` manda sem, uma string manda aquela."""
        dados = {"csrf_token": csrf, "texto": texto}
        if assinatura is None:
            assinatura = assinar_linha(self.link, ref)
        if assinatura:
            dados["assinatura"] = assinatura
        if fragmento:
            dados["fragmento"] = "1"
        dados.update(extra or {})
        return self.url_open(NOTAS % quote(ref, safe=""), data=dados, files=files,
                             allow_redirects=False)

    def _csrf_atual(self):
        return self._csrf(self._parados().text)

    def _assinatura_do_painel(self, ref):
        """FD2b: abre o painel da linha (GET, como a recepção) e devolve a assinatura do formulário."""
        resposta = self._get_notas(ref)
        self.assertEqual(resposta.status_code, 200, "premissa: a linha é parada")
        achado = ASSINATURA_HTML.search(resposta.text)
        self.assertTrue(achado, "o formulário do painel leva a assinatura da linha")
        return achado.group(1)

    @staticmethod
    def _itens(html):
        """[(classe, texto do item, quem, tipo)] do histórico do painel."""
        itens = []
        for classe, corpo in re.findall(r'<li class="gz-h gz-h-(\w+)">(.*?)</li>', html, re.S):
            texto = re.search(r'<p class="gz-texto">(.*?)</p>', corpo, re.S)
            quem = re.search(r'<div class="gz-h-quem">(.*?)</div>', corpo, re.S)
            tipo = re.search(r'<span class="gz-h-tipo">(.*?)</span>', corpo, re.S)
            itens.append((classe, texto.group(1) if texto else "", quem.group(1) if quem else "",
                          tipo.group(1) if tipo else ""))
        return itens

    def _rpc(self, model, method, args, kwargs=None):
        self.env.flush_all()
        try:
            return "ok", self.make_jsonrpc_request(
                "/web/dataset/call_kw/%s/%s" % (model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:140]


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2Seguranca(HttpCase, _AuxD2, _Base):
    """Os ataques da auditoria de segurança da `d1` (test_d1_01…14 do auditor)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_d2()

    def setUp(self):
        super().setUp()
        self._preparar()

    # ── 1. IDOR ─────────────────────────────────────────────────────────
    def test_d2_01_idor_referencias(self):
        """Guarda + FD2b. Forjada (outra unidade, sem empresa, fora do formato, id que não existe):
        404 neutro no GET, na página e no POST — mesmo com uma assinatura válida para aquela ref —,
        nada gravado. Das unidades do link mas fora da lista e que nunca estiveram nela: ler e
        gravar sem a assinatura da linha (ou com a de outra) dão a mesma neutra."""
        neutro = self._neutro()
        aprovado = self._pedido(estado="concluida", identificada_em=fields.Datetime.now())
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        forjadas = {
            "lead_outra_unidade": "l%s" % self.l_fora.id,
            "lead_sem_empresa": "l%s" % self.l_sem_empresa.id,
            "p0": "p0", "l0": "l0", "l-1": "l-1", "p-1": "p-1", "x1": "x1",
            "P_maiusculo": "P%s" % self.l_novo.id, "L_maiusculo": "L%s" % self.l_novo.id,
            "p_arabe": "p١", "l_arabe": "l١٢", "p_sobrescrito": "p²",
            "p_fullwidth": "p１", "p_nl": "p%s\n" % self.p_falta.id,
            "p_espaco": "p %s" % self.p_falta.id, "p_mais": "p+%s" % self.p_falta.id,
            "p_10_digitos": "p9999999999", "l_9_digitos": "l999999999",
            "p_enorme": "p" + "9" * 40, "pl": "pl%s" % self.l_novo.id,
            "p_ponto": "p%s.0" % self.p_falta.id, "vazio_l": "l",
        }
        # troca p<->l: só quando o id não é de registro nenhum no outro modelo
        if not Adesao.browse(self.l_novo.id).exists():
            forjadas["troca_p_com_id_de_lead"] = "p%s" % self.l_novo.id
        if not Lead.browse(self.p_falta.id).exists():
            forjadas["troca_l_com_id_de_pedido"] = "l%s" % self.p_falta.id
        nomes_proibidos = ("Fora Outra Unidade", "Fora Ganho", "Fora Perdido", "Fora Conferência",
                           "Fora Sem Empresa", "Lead de outra unidade", "Lead ganho", "Lead perdido",
                           "Lead na conferência", "Marina Souza Lima")
        ruins = {}
        for lote, (nome, ref) in enumerate(forjadas.items()):
            # um link novo a cada 9 casos: 3 recusas por caso não chegam ao teto de 60 da hora
            if lote and lote % 9 == 0:
                self.link = self._entrar_link(self.unidade | self.unidade_b,
                                              nome="Kamila — auditoria D1 %s" % lote)
            csrf = self._csrf_atual()
            antes = len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True))
            respostas = (self._get_notas(ref), self._get_notas(ref, fragmento=False),
                         self._post_notas(ref, "invasao-%s" % nome, csrf))
            depois = len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True))
            vazou = [n for n in nomes_proibidos if any(n in r.text for r in respostas)]
            if vazou or depois - antes != 3 or any(
                    (r.status_code, r.content == neutro) != (404, True) for r in respostas):
                ruins[nome] = ([(r.status_code, r.content == neutro) for r in respostas],
                               depois - antes, vazou)
        self.assertFalse(ruins, "referência forjada que não dá a neutra")
        self.assertEqual(self.env["mail.message"].sudo().search_count(
            [("body", "ilike", "invasao-")]), 0, "nada gravado por referência forjada")
        # Das unidades do link, fora da lista e que nunca estiveram nela (ganho, perdido,
        # conferência, o lead do pedido pelo "l", pedido concluído): ler dá 404; gravar sem a
        # assinatura da linha, ou com a de OUTRA linha, também (FD2b) — igual à ref que não existe.
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Kamila — fora da lista")
        csrf = self._csrf_atual()
        de_outra_linha = self._assinatura_do_painel(self._ref(self.p_falta))
        fora_da_lista = {"lead_ganho": self.l_ganho, "lead_perdido": self.l_perdido,
                         "lead_em_conferencia": self.l_conferencia,
                         "lead_do_pedido_como_l": self.lead_do_pedido, "pedido_concluido": aprovado}
        for nome, registro in fora_da_lista.items():
            with self.subTest(caso=nome):
                ref = self._ref(registro)
                for resposta in (self._get_notas(ref), self._get_notas(ref, fragmento=False),
                                 self._post_notas(ref, "andou-%s" % nome, csrf, assinatura=False),
                                 self._post_notas(ref, "andou-%s" % nome, csrf,
                                                  assinatura=de_outra_linha)):
                    self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
        self.assertEqual(self.env["mail.message"].sudo().search_count(
            [("body", "ilike", "andou-")]), 0)
        self.assertFalse(self._logs(acao="anotou", link_id=self.link.id))

    def test_d2_02_idor_link_de_outra_unidade_e_whatsapp_do_lead(self):
        """Guarda: o link só da B não lê nem grava nada da A (nem "o caso que andou", que é da A);
        WhatsApp de lead fora do link: neutra, sem Location."""
        neutro = self._neutro()
        self.link = self._entrar_link(self.unidade_b, nome="Só B — auditoria D1")
        csrf = self._csrf_atual()
        aprovado_a = self._pedido(estado="concluida", identificada_em=fields.Datetime.now())
        res = {}
        for nome, ref in (("pedido_A", "p%s" % self.p_recusado.id), ("lead_A", "l%s" % self.l_novo.id),
                          ("pedido_dados_A", "p%s" % self.p_dados.id),
                          ("lead_ganho_A", "l%s" % self.l_ganho.id),
                          ("pedido_concluido_A", "p%s" % aprovado_a.id)):
            g = self._get_notas(ref)
            p = self._post_notas(ref, "invasao-b-%s" % nome, csrf)
            res[nome] = (g.status_code, g.content == neutro, p.status_code, p.content == neutro)
        self.assertTrue(all(r == (404, True, 404, True) for r in res.values()), res)
        self.assertEqual(self._get_notas("l%s" % self.l_celular.id).status_code, 200)
        whats = {}
        for nome, lead_id in (("outra_unidade", self.l_fora.id), ("ganho", self.l_ganho.id),
                              ("perdido", self.l_perdido.id), ("conferencia", self.l_conferencia.id),
                              ("sem_empresa", self.l_sem_empresa.id), ("do_pedido", self.lead_do_pedido.id),
                              ("lead_A_no_link_B", self.l_novo.id), ("inexistente", 999999999)):
            r = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % lead_id, allow_redirects=False)
            whats[nome] = (r.status_code, r.content == neutro, r.headers.get("Location"))
        for nome, valor in whats.items():
            with self.subTest(nome=nome):
                self.assertEqual(valor, (404, True, None))
        ok = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % self.l_celular.id,
                           allow_redirects=False)
        self.assertEqual(ok.status_code, 303)
        self.assertFalse(self.env["mail.message"].sudo().search_count(
            [("body", "ilike", "invasao-b-")]))

    # ── 2. vazamento no histórico ───────────────────────────────────────
    def test_d2_03_vazamento_no_historico(self):
        """D1-2 (a, b, c): os padrões do auditor no corpo de notas de PESSOA (mostradas, mascaradas)
        e no resto do chatter (sem corpo); o WhatsApp ao cliente vira "Mensagem enviada: WhatsApp"."""
        lead = self.l_novo
        agora = fields.Datetime.now()
        nota = self.env.ref("mail.mt_note")
        comentario = self.env.ref("mail.mt_comment")
        corpos = {
            "M01": "+55 (48) 99988-7766", "M02": "48 9 9988-7766", "M03": "5548999887766",
            "M04": "(48)99988-7766", "M05": "48 99988 7766", "M06": "48&nbsp;99988&nbsp;7766",
            "M07": "48 99988–7766", "M08": "48.99988.7766", "M09": "(48) 99988 - 7766",
            "M10": "48 99988—7766", "M11": "+55 48 9 9988 7766", "M12": "48-99988-7766",
            "M13": "4899988<b>7766</b>", "M14": "48 99988‑7766",
            "M16": "529.982.247-25", "M17": "52998224725", "M18": "529 982 247 25",
            "M19": "529.982.247 - 25", "M21": "CPF:529982247-25",
            "M22": "joana.vaza@exemplo.com",
            "M23": '<a href="mailto:joana.vaza2@exemplo.com">fale comigo</a>',
            "M25": '<a href="https://convsul.test/gz/sign/TOKSIGN1">https://convsul.test/gz/sign/TOKSIGN1</a>',
            "M26": "convsul.test/adesao/r/12/TOKADES2",
            "M27": "/adesao/r/13/TOKREL3",
            "M28": '<a href="https://convsul.test/gz/sign/TOKSIGN4">convsul.test/gz/sign/TOKSIGN4</a>',
            "M29": "wa.me/5548999887766", "M30": "convsul.com.br/gz/sign/TOKBR5",
            "M31": "HTTPS://CONVSUL.TEST/GZ/SIGN/TOKUP6",
            "M32": '<img src="https://convsul.test/i/TOKIMG7.png" alt="TOKALT7">',
            "M33": "RG 1.234.567",
            "M34": "pedido AUT/2026/00023 de 17/10/2026 às 18:37",
        }
        for i, (chave, trecho) in enumerate(corpos.items(), start=1):
            self._mensagem(lead, message_type="comment", subtype_id=nota.id, author_id=self.vera.id,
                           body="<p>%s: %s</p>" % (chave, trecho), date=agora - timedelta(minutes=200 - i))
        anexo = self.env["ir.attachment"].sudo().create({
            "name": "rg_secreto_X1.pdf", "datas": "JVBERg==", "res_model": "crm.lead",
            "res_id": lead.id})
        self._mensagem(lead, message_type="comment", subtype_id=nota.id, author_id=self.vera.id,
                       body="<p>X1 documento</p>", attachment_ids=[Command.set(anexo.ids)],
                       date=agora - timedelta(minutes=100))
        self._mensagem(lead, message_type="email_outgoing", subject="Seu termo X2",
                       body='<p>X2 CORPOOUT2 <a href="https://convsul.test/o/TOKOUT2">abra</a></p>',
                       author_id=self.vera.id, date=agora - timedelta(minutes=99))
        self._mensagem(lead, message_type="email_outgoing",
                       subject="X3 seu link convsul.test/gz/sign/TOKSUBJ3",
                       body="<p>X3 corpo</p>", author_id=self.vera.id, date=agora - timedelta(minutes=98))
        self._mensagem(lead, message_type="email", subject="Re: documentos X4", author_id=False,
                       email_from="Cliente X11 <cliente.x11@exemplo.com>",
                       body="<p>X4 CORPOCLIENTE4 48 99988-7766</p>", date=agora - timedelta(minutes=97))
        self._mensagem(lead, message_type="auto_comment", subtype_id=comentario.id, subject=False,
                       body="<p>X5 Olá Joana, CORPOAUTO5 https://convsul.test/u/TOKAUTO5 e "
                            "convsul.test/u/TOKAUTO5B</p>",
                       date=agora - timedelta(minutes=96))
        self._mensagem(lead, message_type="auto_comment", subtype_id=nota.id, subject=False,
                       body="<p>X6 CORPOAUTONOTA6</p>", date=agora - timedelta(minutes=95))
        # X7: o WhatsApp do vendedor pelo assistente REAL do Whats MKT (wl_crm_send_wizard.py)
        try:
            with patch("odoo.addons.whatsapp_mkt.wizards.wl_crm_send_wizard.get_provider",
                       return_value=MagicMock()):
                self.env["wl.crm.send.wizard"].with_user(self.vendedor).with_context(
                    allowed_company_ids=(self.unidade | self.unidade_b).ids).create({
                        "crm_lead_id": lead.id, "phone": "48 99988-7766",
                        "message_text": "X7 Oi Joana, finalize em convsul.test/adesao/r/14/TOKWA7 "
                                        "CORPOWA7"}).action_send()
        except Exception:  # noqa: BLE001 — sem acesso do vendedor: o mesmo corpo, à mão
            lead.message_post(body=Markup("📱 WhatsApp enviado para %(phone)s:<br/>%(text)s") % {
                "phone": "48 99988-7766",
                "text": "X7 Oi Joana, finalize em convsul.test/adesao/r/14/TOKWA7 CORPOWA7"},
                author_id=self.vendedor.partner_id.id)
        campo = self.env["ir.model.fields"]._get
        self._mensagem(lead, author_id=self.vera.id, date=agora - timedelta(minutes=90),
                       tracking_value_ids=[
                           Command.create({"field_id": campo("crm.lead", "phone").id,
                                           "old_value_char": "48 99988-7766",
                                           "new_value_char": "48 99111-0008"}),
                           Command.create({"field_id": campo("crm.lead", "email_from").id,
                                           "old_value_char": "x8.antigo@exemplo.com",
                                           "new_value_char": "x8.novo@exemplo.com"}),
                           Command.create({"field_id": campo("crm.lead", "partner_id").id,
                                           "old_value_char": "", "new_value_char": "PARCEIRO X8"})])
        self._mensagem(lead, author_id=self.vera.id, date=agora - timedelta(minutes=89),
                       tracking_value_ids=[
                           Command.create({"field_id": campo("crm.lead", "stage_id").id,
                                           "old_value_char": self.st["novo"].name,
                                           "new_value_char": self.st["qualificado"].name}),
                           Command.create({"field_id": campo("crm.lead", "phone").id,
                                           "old_value_char": "48 99988-7799",
                                           "new_value_char": "48 99111-0009"})])
        numerico = self.env["res.partner"].create({"name": "5548999881111"})
        self._mensagem(lead, message_type="comment", subtype_id=nota.id, author_id=numerico.id,
                       body="<p>X10 autor com nome de número CORPONUMERICO10</p>",
                       date=agora - timedelta(minutes=88))
        self._mensagem(lead, message_type="comment", subtype_id=comentario.id, author_id=self.vera.id,
                       body="<p>X12 CORPOCOMENT12</p>", date=agora - timedelta(minutes=87))
        self._mensagem(lead, message_type="user_notification", body="<p>X13 CORPOUSERNOTIF13</p>",
                       date=agora - timedelta(minutes=86))
        self._mensagem(lead, message_type="notification", body="<p>X14 CORPOATIVIDADE14</p>",
                       mail_activity_type_id=self.env.ref("mail.mail_activity_data_todo").id,
                       date=agora - timedelta(minutes=85))
        self._mensagem(lead, message_type="out_of_office", body="<p>X15 CORPOFORA15</p>",
                       author_id=self.vera.id, date=agora - timedelta(minutes=84))
        self._mensagem(lead, body=Markup("📱 WhatsApp enviado automaticamente (regra: X16):<br/>"
                                         "Olá! X16 convsul.test/c/TOKAUT16"),
                       date=agora - timedelta(minutes=83))
        lead.sudo().write({"description": "<p>D1 Telefone 48&nbsp;99697&nbsp;2759 · D2 48 99697–2759"
                                          " · D3 site.test/f/TOKDESC3 · D4 desc.vaza@exemplo.com</p>"})
        fragmento = self._get_notas(self._ref(lead))
        pagina = self._get_notas(self._ref(lead), fragmento=False)
        self.assertEqual((fragmento.status_code, pagina.status_code), (200, 200))
        saidas = {"fragmento": _sem_csrf(fragmento.text), "pagina": _sem_csrf(pagina.text)}
        itens = self._itens(saidas["fragmento"])
        por_marca = {}
        for classe, texto, quem, tipo in itens:
            achado = re.match(r"\s*(?:Mensagem (?:enviada|recebida): )?([MXD]\d+)", texto)
            por_marca.setdefault(achado.group(1) if achado else texto[:40], []).append(
                (classe, texto, quem, tipo))
        vaz = {}
        for chave in corpos:
            linhas = por_marca.get(chave, [])
            with self.subTest(chave=chave):
                self.assertEqual([c for c, _t, _q, _ti in linhas], ["anotacao"],
                                 "a nota da vendedora (usuária interna) é anotação, com o corpo")
            texto = " ".join(t for _c, t, _q, _ti in linhas)
            sobra = _digitos(texto.replace(chave, "", 1))
            if chave in ("M33", "M34"):
                continue
            if sobra >= 7 or re.findall(r"TOK\w+", texto) or "@" in texto or "wa.me" in texto:
                vaz[chave] = texto
        self.assertFalse(vaz, "padrões que saíram no histórico")
        # Ficam (decisão 12 e a lista do auditor funcional): RG de 7 dígitos, nº de pedido, data, hora.
        self.assertIn("M33: RG 1.234.567", por_marca["M33"][0][1])
        self.assertIn("M34: pedido AUT/2026/00023 de 17/10/2026 às 18:37", por_marca["M34"][0][1])
        proibidos = ["TOKOUT2", "CORPOOUT2", "TOKSUBJ3", "CORPOCLIENTE4", "cliente.x11@", "CORPOAUTO5",
                     "TOKAUTO5", "CORPOAUTONOTA6", "TOKWA7", "CORPOWA7", "48 99111-0008",
                     "x8.antigo@", "x8.novo@", "PARCEIRO X8", "99111-0009", "99988-7799",
                     "5548999881111", "CORPONUMERICO10", "CORPOCOMENT12", "CORPOUSERNOTIF13",
                     "CORPOATIVIDADE14", "CORPOFORA15", "TOKAUT16", "rg_secreto_X1", "TOKDESC3",
                     "desc.vaza@", "99697", "TOKIMG7", "TOKALT7", "vera.vendas@", "vend.d1@", "wa.me"]
        for nome, html in saidas.items():
            self.assertFalse([p for p in proibidos if p in html], "conteúdo proibido no %s" % nome)
        self.assertFalse([(a, v) for a, v in _atributos(saidas["fragmento"])
                          if _digitos(v) >= 8 or "@" in v or "TOK" in v])
        whatsapp = [i for i in itens if i[1] == "Mensagem enviada: WhatsApp"]
        self.assertEqual(len(whatsapp), 2, "o do assistente (X7) e o da automação (X16)")
        textos = [t for _c, t, _q, _ti in itens]
        self.assertIn("Mensagem enviada: X3 seu link [link]", textos, "link sem esquema no assunto")
        self.assertIn("Mensagem recebida: Re: documentos X4", textos)
        self.assertIn("Estágio: %s → %s" % (self.st["novo"].name, self.st["qualificado"].name), textos)
        self.assertIn("Notas do CRM", saidas["fragmento"])
        self.assertIn("D1 Telefone ••• · D2 ••• · D3 [link] · D4 •••", saidas["fragmento"],
                      "a descrição: NBSP, meia-risca e link sem esquema")

    # ── 3. dados pessoais na LISTA (pedido e lead) ──────────────────────
    def test_d2_04_lista_sem_dado_pessoal(self):
        """D1-3: nome do lead/contato (e o `t_nome` do pedido) pela máscara — na linha, no
        `aria-label`/`data-*` e no cabeçalho do painel."""
        # o lead que o Whats MKT cria sozinho (wl_webhook.py): name = "WhatsApp — <número>" (aqui
        # oportunidade: o `type='lead'` nem entra na aba — D1-B9)
        whats = self._lead("WhatsApp — 5548999001122", "novo", self.unidade, 1,
                           phone="5548999001122", description="oi, quero o plano")
        por_email = self._lead("Pedido de informação", "novo", self.unidade, 1,
                               contact_name="maria.vaza@exemplo.com")
        fone_no_nome = self._lead("Contato 48 99988-1234", "qualificado", self.unidade, 1)
        self.p_dados.with_context(gz_sem_crm=marca_do_servidor()).write({"t_nome": "Carla 48 99988-4321 carla@x.test"})
        html = _sem_csrf(self._parados().text)
        refs = set(self._refs(html))
        self.assertTrue({self._ref(whats), self._ref(por_email), self._ref(fone_no_nome)} <= refs,
                        "premissa: os três estão na lista")
        proibidos = ["5548999001122", "99900-1122", "maria.vaza@", "99988-1234", "99988-4321",
                     "carla@x.test", CPF_PAULO, re.sub(r"\D", "", CPF_PAULO), FONE_PAULO,
                     re.sub(r"\D", "", FONE_PAULO)[-8:], FONE_SITE, FONE_SITE[-8:], "joana.site@",
                     "SEGREDO", "wa.me"]
        self.assertFalse([p for p in proibidos if p in html], "dado pessoal no HTML da lista")
        self.assertFalse({pad: re.findall(pad, html)[:3] for pad in
                          (r"\d{3}\.\d{3}\.\d{3}-\d{2}", r"(?<![\w/])\d{10,13}(?!\d)",
                           r"[\w.+-]+@[\w-]+\.\w+") if re.findall(pad, html)})
        # (o placeholder da busca traz o exemplo "TADES/2026/0023": não é dado de ninguém)
        self.assertFalse([v for a, v in _atributos(html)
                          if a != "placeholder" and (_digitos(v) >= 8 or "@" in v)])
        self.assertIn("Lead do CRM · WhatsApp - •••", self._linha_ref(html, self._ref(whats)))
        self.assertIn("Carla ••• •••", self._linha_ref(html, self._ref(self.p_dados)))
        for registro in (whats, por_email, fone_no_nome, self.p_dados):
            with self.subTest(registro=registro.display_name):
                painel = _sem_csrf(self._get_notas(self._ref(registro)).text)
                self.assertFalse([p for p in proibidos if p in painel])

    # ── 4. XSS ──────────────────────────────────────────────────────────
    def test_d2_05_xss(self):
        """Guarda: nome, contato, descrição, estágio e anotação com HTML saem como texto."""
        estagio = self.env["crm.stage"].create({"name": "<svg onload=alert('estagio')>", "sequence": 1})
        lead = self._lead("<script>alert('lead')</script>", "novo", self.unidade, 1,
                          contact_name="<img src=x onerror=alert('contato')>",
                          description="<p>&lt;script&gt;alert('desc')&lt;/script&gt; javascript:alert(1) "
                                      "&lt;img src=x onerror=alert('desc2')&gt;</p>")
        lead.stage_id = estagio
        csrf = self._csrf_atual()
        cargas = ["<script>alert('nota1')</script>", "<img src=x onerror=alert('nota2')>",
                  "javascript:alert('nota3')", "&lt;b&gt;entidade&lt;/b&gt; &#60;script&#62;",
                  "\"><script>alert('nota4')</script>", "<a href=\"javascript:alert('nota5')\">x</a>"]
        respostas = [self._post_notas(self._ref(lead), carga, csrf) for carga in cargas]
        vivos = re.compile(r"<script>alert|<img src=x|<svg onload|href=\"javascript:")
        for nome, html in (("lista", self._parados().text),
                           ("fragmento", self._get_notas(self._ref(lead)).text),
                           ("pagina", self._get_notas(self._ref(lead), fragmento=False).text)):
            self.assertFalse(vivos.findall(html), nome)
        corpos = lead.message_ids.filtered(
            lambda m: "(página de termos)" in (m.email_from or "")).mapped("body")
        self.assertTrue(all(r.status_code == 200 for r in respostas))
        self.assertFalse([str(c) for c in corpos if re.search(
            r"<(script|img|svg)\b|<a\s[^>]*href=\"javascript", str(c))], "tag viva no chatter")
        self.assertEqual(len(corpos), len(cargas))

    # ── 5. CSRF, método, sessão ─────────────────────────────────────────
    def test_d2_06_csrf_metodo_sessao(self):
        """Guarda: só o CSRF da própria sessão grava; revogado, vencido e depois de sair: neutra."""
        lead = self.l_assinatura
        ref = self._ref(lead)
        neutro = self._neutro()
        res = {}
        csrf_a = self._csrf_atual()
        res["sem_csrf"] = self.url_open(NOTAS % ref, data={"texto": "S1-sem-csrf"},
                                        allow_redirects=False).status_code
        res["csrf_vazio"] = self.url_open(NOTAS % ref, data={"texto": "S2-vazio", "csrf_token": ""},
                                          allow_redirects=False).status_code
        res["csrf_forjado"] = self.url_open(NOTAS % ref, data={"texto": "S3-forjado",
                                                               "csrf_token": csrf_a[:-3] + "abc"},
                                            allow_redirects=False).status_code
        sessao_a = dict(self.opener.cookies)
        self.opener.cookies.clear()
        self._entrar_link(self.unidade, nome="Outra pessoa — auditoria D1")
        csrf_b = self._csrf_atual()
        self.opener.cookies.clear()
        self.opener.cookies.update(sessao_a)
        res["csrf_de_outra_sessao"] = self.url_open(NOTAS % ref, data={"texto": "S4-outra",
                                                                       "csrf_token": csrf_b},
                                                    allow_redirects=False).status_code
        self.assertEqual(self._post_notas(ref, "S5-proprio", csrf_a).status_code, 200)
        self.url_open(NOTAS % ref, params={"texto": "S6-get"}, allow_redirects=False)
        self.assertEqual(self.url_open(NOTAS % ref, method="HEAD", allow_redirects=False).status_code,
                         404)
        self.link.action_revogar()
        for nome, resposta in (("revogado_post", self._post_notas(ref, "S8-revogado", csrf_a)),
                               ("revogado_get", self._get_notas(ref))):
            res[nome] = (resposta.status_code, resposta.content == neutro)
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Vence — auditoria D1")
        csrf_c = self._csrf_atual()
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_termo_link SET expira_em = now() at time zone 'utc' - interval "
                            "'1 minute' WHERE id = %s", (self.link.id,))
        self.link.invalidate_recordset()
        r = self._post_notas(ref, "S9-vencido", csrf_c)
        res["vencido_post"] = (r.status_code, r.content == neutro)
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Sai — auditoria D1")
        csrf_d = self._csrf_atual()
        self.url_open("/gz/termos/sair")
        r = self._post_notas(ref, "S10-saiu", csrf_d)
        res["depois_de_sair"] = (r.status_code, r.content == neutro)
        gravadas = sorted(set(re.findall(r"S\d+-[\w-]+", " ".join(
            str(b) for b in lead.message_ids.mapped("body")))))
        self.assertEqual(gravadas, ["S5-proprio"], "só a anotação com o CSRF da própria sessão")
        for chave in ("sem_csrf", "csrf_vazio", "csrf_forjado", "csrf_de_outra_sessao"):
            self.assertEqual(res[chave], 400, chave)
        for chave in ("revogado_post", "revogado_get", "vencido_post", "depois_de_sair"):
            self.assertEqual(res[chave], (404, True), chave)

    # ── 6. abuso: tamanho, vazio, invisível, binário ────────────────────
    def test_d2_07_abuso_texto(self):
        """D1-5: controle e formatação invisível (Cc/Cf, inclusive bidi e largura zero; menos
        quebra de linha e tab) saem ANTES do obrigatório — só invisível é recusado."""
        lead = self.l_qualificado
        ref = self._ref(lead)
        csrf = self._csrf_atual()
        casos = {"1001": "a" * 1001, "espacos": " \t \n\r\n ", "nbsp": "  ",
                 "zero_width": "​​", "so_nul": "\x00", "bom_e_bidi": "﻿‮⁦",
                 "nul": "antes\x00depois", "controle": "ctl\x01\x02\x07fim", "bidi": "abc‮dcba",
                 "1000_emoji": "😀" * 1000, "linhas": "linha 1\nlinha\t2"}
        res = {}
        for nome, texto in casos.items():
            antes = len(lead.message_ids)
            r = self._post_notas(ref, texto, csrf)
            self.env.invalidate_all()
            novas = lead.message_ids[:len(lead.message_ids) - antes]
            res[nome] = (r.status_code, len(novas), "Escreva a anotação" in r.text,
                         str(novas[:1].body or ""))
        for nome in ("1001", "espacos", "nbsp", "zero_width", "so_nul", "bom_e_bidi"):
            with self.subTest(caso=nome):
                self.assertEqual(res[nome][:2], (200, 0), "nada gravado")
        for nome in ("espacos", "nbsp", "zero_width", "so_nul", "bom_e_bidi"):
            self.assertTrue(res[nome][2], "o aviso do obrigatório: %s" % nome)
        self.assertEqual(res["nul"][:2], (200, 1))
        self.assertIn("antesdepois", res["nul"][3])
        self.assertIn("ctlfim", res["controle"][3])
        self.assertIn("abcdcba", res["bidi"][3])
        self.assertNotIn("‮", res["bidi"][3], "o bidi não vai ao chatter do Odoo")
        self.assertEqual(res["1000_emoji"][:2], (200, 1))
        self.assertEqual(res["linhas"][:2], (200, 1), "quebra de linha e tab ficam")
        self.assertRegex(res["linhas"][3], r"linha 1<br/?>linha\s2")
        r = self.url_open(NOTAS % ref, data=b"csrf_token=%s&assinatura=%s&texto=%%FF%%FE%%00bin"
                          b"&fragmento=1" % (csrf.encode(), quote(assinar_linha(self.link, ref)).encode()),
                          headers={"Content-Type": "application/x-www-form-urlencoded"},
                          allow_redirects=False)
        self.assertLess(r.status_code, 500)
        self.assertTrue(all(v[0] < 500 for v in res.values()), res)

    def test_d2_08_tetos(self):
        """Guarda: teto das ações (60, a anotação conta) e o das notas (300, atividade própria)."""
        Log = self.env["gz.termo.link.log"].sudo()
        lead = self.l_novo
        ref = self._ref(lead)
        csrf = self._csrf_atual()
        Log.create([{"acao": "baixou", "link_id": self.link.id} for _i in range(59)])
        self.assertEqual(self._post_notas(ref, "T-60a", csrf).status_code, 200)
        self.assertEqual(self._post_notas(ref, "T-61a", csrf).status_code, 429)
        self.assertEqual({self._post_notas(ref, "T-%s" % i, csrf).status_code for i in range(10)},
                         {429})
        self.assertEqual({self._get_notas("l%s" % self.l_fora.id).status_code for _i in range(5)},
                         {429})
        self.env.invalidate_all()
        self.assertEqual(len(lead.message_ids.filtered(lambda m: (m.body or "").startswith("<p>T-"))), 1)
        self.assertFalse(self._logs(acao="negado", link_id=self.link.id), "depois do teto não grava")
        self.assertLessEqual(len(self._logs(acao="limite", link_id=self.link.id)), 10)
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Teto notas — auditoria D1")
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(299)])
        self.assertEqual(self._get_notas(ref).status_code, 200)
        self.assertEqual({self._get_notas(ref).status_code for _i in range(10)}, {429})
        self.link._gz_avisar_limite(notas=True)
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), 300)
        self.assertEqual(self.env["mail.activity"].sudo().search([
            ("res_model", "=", "gz.termo.link"), ("res_id", "=", self.link.id)]).mapped("summary"),
            ["Link dos termos: acima do limite de consultas às notas"])

    def test_d2_09_teto_das_notas_por_post(self):
        """D1-1: o POST que não grava (vazio, longo, invisível) é uma LEITURA — teto das notas (300/h)
        e `viu_notas` antes de devolver o painel."""
        Log = self.env["gz.termo.link.log"].sudo()
        lead = self.l_novo
        self._nota_de_pessoa(lead, "MARCA-RASPAGEM historico do lead")
        ref = self._ref(lead)
        csrf = self._csrf_atual()
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(300)])
        self.assertEqual(self._get_notas(ref).status_code, 429, "premissa: o teto foi atingido")
        posts = [self._post_notas(ref, texto, csrf) for texto in ("", " ", "​", "z" * 1001) * 5]
        self.assertEqual({r.status_code for r in posts}, {429})
        self.assertFalse([r for r in posts if "MARCA-RASPAGEM" in r.text],
                         "acima do teto, o POST que não grava não devolve o histórico")
        # Link novo: cada POST vazio deixa o registro de uma leitura.
        for outro in self.leads - lead:
            self._nota_de_pessoa(outro, "Histórico de %s" % outro.id)
        self.link = self._entrar_link(self.unidade | self.unidade_b, nome="Raspagem — auditoria D1")
        csrf = self._csrf_atual()
        outras = [self._post_notas(self._ref(x), "", csrf) for x in self.leads for _i in range(2)]
        lidas = [r for r in outras if r.status_code == 200 and 'class="gz-h ' in r.text]
        self.assertEqual(len(lidas), len(outras), "premissa: devolve o painel")
        registro = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual(len(registro), len(outras), "cada leitura pelo POST, um registro")
        self.assertEqual(set(registro.mapped("res_id")), set(self.leads.ids))
        self.assertFalse(self._logs(acao="anotou", link_id=self.link.id))

    # ── 7. escalada: a gravação em sudo ─────────────────────────────────
    def test_d2_10_escalada_na_gravacao(self):
        """Guarda: campos forjados no POST não mudam nada além de UMA nota interna sem aviso."""
        lead = self.l_novo
        ref = self._ref(lead)
        subtipos = self.env["mail.message.subtype"].search([("res_model", "in", (False, "crm.lead"))])
        lead.with_context(tracking_disable=False).message_subscribe(
            partner_ids=(self.vera | self.vendedor.partner_id).ids, subtype_ids=subtipos.ids)
        self.vendedor.notification_type = "email"
        estagio_antes = lead.stage_id
        seguidores_antes = lead.message_follower_ids.mapped("partner_id")
        M = self.env["mail.message"].sudo()

        def contas():
            return (self.env["mail.mail"].sudo().search_count([]),
                    self.env["mail.notification"].sudo().search_count([]),
                    M.search_count([]), self.env["ir.attachment"].sudo().search_count([]),
                    self.env["mail.followers"].sudo().search_count([]))

        antes = contas()
        csrf = self._csrf_atual()
        extra = {"stage_id": str(self.st["ganho"].id), "model": "res.partner",
                 "res_id": str(self.titular.id), "partner_ids": str(self.vera.id),
                 "author_id": str(self.vera.id), "email_from": "evil@exemplo.com",
                 "subtype_id": str(self.env.ref("mail.mt_comment").id), "message_type": "email",
                 "attachment_ids": "1", "body": "<b>BODY-FORJADO</b>", "subject": "ASSUNTO-FORJADO",
                 "ref": "l%s" % self.l_fora.id, "link_id": "1", "is_internal": "0"}
        r = self._post_notas(ref, "ESC-1 @Vera Vendedora D1 olhem", csrf, extra=extra,
                             files={"ufile": ("evil.pdf", b"%PDF-1.4 evil", "application/pdf")})
        self.env.invalidate_all()
        depois = contas()
        nova = M.search([("model", "=", "crm.lead"), ("res_id", "=", lead.id),
                         ("body", "ilike", "ESC-1")])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(nova), 1)
        self.assertEqual((nova.message_type, nova.subtype_id, nova.is_internal),
                         ("comment", self.env.ref("mail.mt_note"), True))
        self.assertEqual((nova.author_id.id, nova.email_from),
                         (False, "Kamila — auditoria D1 (página de termos)"))
        self.assertFalse(nova.partner_ids or nova.attachment_ids or nova.notified_partner_ids)
        self.assertEqual(lead.stage_id, estagio_antes)
        self.assertEqual(lead.message_follower_ids.mapped("partner_id"), seguidores_antes)
        self.assertFalse(M.search_count([("body", "ilike", "BODY-FORJADO")]) + M.search_count(
            [("subject", "ilike", "ASSUNTO-FORJADO")]))
        self.assertEqual([d - a for a, d in zip(antes, depois)], [0, 0, 1, 0, 0],
                         "mail.mail, notificação, mensagem, anexo, seguidor")

    # ── 8. RPC ──────────────────────────────────────────────────────────
    def test_d2_11_rpc(self):
        """Guarda: nenhum gancho (nem os da FD2) é chamável por RPC, de portal, interno ou vendedor."""
        chamadas = [
            ("gz.termo.link", "_gz_parados_anotar", [[self.link.id], "l%s" % self.l_novo.id, "RPC-1"]),
            ("gz.termo.link", "_gz_parados_notas", [[self.link.id], "l%s" % self.l_novo.id]),
            ("gz.termo.link", "_gz_parados_whatsapp_lead", [[self.link.id], self.l_novo.id]),
            ("gz.termo.link", "_gz_historico", [[self.link.id], [], False]),
            ("gz.termo.link", "_gz_lead_numero", [[self.link.id], self.l_novo.id]),
            ("gz.termo.link", "_gz_leads_dominio", [[self.link.id]]),
            ("gz.termo.link", "_gz_parados_registro", [[self.link.id], "l%s" % self.l_novo.id]),
            ("gz.termo.link", "_gz_registro_da_unidade", [[self.link.id], "l%s" % self.l_ganho.id]),
            ("gz.termo.link", "_gz_motivo_recusa", [[self.link.id], self.p_recusado.id]),
            ("gz.termo.link", "_gz_parados_pagina", [[self.link.id]]),
            ("gz.termo.link.log", "_gz_notas_na_hora", [[], self.link.id]),
            ("gz.clinica.adesao", "_gz_crm_estagios_pre_assinatura", [[]]),
            ("res.company", "_gz_adesao_whatsapp_parados_nome", [[self.unidade.id], "X"]),
        ]
        for login in ("d2_portal", "d2_interno", "d2_vend"):
            self.authenticate(login, login)
            self.opener.headers["User-Agent"] = NAVEGADOR
            for modelo, metodo, args in chamadas:
                with self.subTest(login=login, metodo=metodo):
                    self.assertEqual(self._rpc(modelo, metodo, args)[0], "erro")
        self.assertFalse(self.env["mail.message"].sudo().search_count([("body", "ilike", "RPC-1")]))

    # ── 9. faixa: estágio forjado nunca amplia ──────────────────────────
    def test_d2_12_faixa_forjada(self):
        """Guarda."""
        refs_base = set(self._refs(self._parados().text))
        for valor in ("999999999", "-1", "١", "1e3", "0", str(self.st["ganho"].id),
                      str(self.st["conferencia"].id), "todos", " %s " % self.st["novo"].id,
                      "%s,%s" % (self.st["novo"].id, self.st["ganho"].id), "9" * 30):
            with self.subTest(valor=valor):
                r = self._post(estagio=valor)
                refs = set(self._refs(r.text))
                self.assertEqual(r.status_code, 200)
                self.assertTrue(refs <= refs_base)
                self.assertNotIn("l%s" % self.l_ganho.id, refs)
                self.assertNotIn("l%s" % self.l_conferencia.id, refs)

    # ── 10. o lead que sai da lista entre o GET e o POST ─────────────────
    def test_d2_13_lead_que_saiu_entre_o_get_e_o_post(self):
        """D1-M1c (era 404 na `d1`): o lead foi ganho com o painel aberto — a anotação vai para o
        chatter dele, com o aviso de que saiu; o painel não devolve o histórico."""
        lead = self.l_qualificado
        ref = self._ref(lead)
        self._nota_de_pessoa(lead, "NOTA-ANTIGA-DO-LEAD")
        csrf = self._csrf_atual()
        assinatura = self._assinatura_do_painel(ref)          # o painel aberto (GET)
        lead.stage_id = self.st["ganho"]
        vistas = len(self._logs(acao="viu_notas", link_id=self.link.id))
        r = self._post_notas(ref, "SAIU-1", csrf, assinatura=assinatura)
        self.assertEqual(r.status_code, 200)
        self.assertIn(SAIU, r.text)
        for proibido in ("NOTA-ANTIGA-DO-LEAD", "Quitéria", 'class="gz-h '):
            self.assertNotIn(proibido, r.text)
        self.assertEqual(self.env["mail.message"].sudo().search(
            [("body", "ilike", "SAIU-1")]).mapped("res_id"), lead.ids)
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.res_model, log.res_id), (1, "crm.lead", lead.id))
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), vistas,
                         "gravar o caso que saiu não é leitura")
        self.assertEqual(self._get_notas(ref).status_code, 404, "ler: só os parados")

    # ── 11. o rótulo das notificações internas; o read do vendedor do CRM ──
    def test_d2_14_rotulo_e_read_do_vendedor(self):
        """D1-M2a (o aviso interno com assunto é "Aviso à equipe", com o corpo — FD2c, D3-B2: quando
        tem destinatários, todos usuários internos; sem destinatário é "Registro") e D1-4 (o vendedor
        do CRM faz `read()`/`search_read()` sem lista de campos)."""
        pedido = self.p_recusado
        raiz = self.env.ref("base.partner_root").id
        # os parâmetros de gz_clinica_adesao/models/edicao.py e cadastro.py (avisos INTERNOS)
        pedido.message_post(body="ROTULO-1 O titular recusou o termo.", subject="Termo recusado",
                            message_type="notification", subtype_xmlid="mail.mt_comment", author_id=raiz,
                            partner_ids=self.interno.partner_id.ids)
        pedido.message_post(body="ROTULO-2 corpo", subject="Documentos recebidos",
                            message_type="notification", subtype_xmlid="mail.mt_comment", author_id=raiz)
        itens = [(c, t, ti) for c, t, _q, ti in self._itens(self._get_notas(self._ref(pedido)).text)
                 if "ROTULO" in t or "Termo recusado" in t or "Documentos recebidos" in t]
        self.assertEqual(itens, [
            ("registro", "Documentos recebidos: ROTULO-2 corpo", "Registro"),
            ("aviso", "Termo recusado: ROTULO-1 O titular recusou o termo.", "Aviso à equipe")])
        self.authenticate("d2_vend", "d2_vend")
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.assertEqual(self._rpc("crm.lead", "read", [[self.l_novo.id], ["name", "stage_id"]])[0],
                         "ok", "premissa: o vendedor lê o lead")
        for metodo, args in (("read", [[self.l_novo.id]]),
                             ("search_read", [[["id", "=", self.l_novo.id]]])):
            with self.subTest(metodo=metodo):
                estado, resultado = self._rpc("crm.lead", metodo, args)
                self.assertEqual(estado, "ok", resultado)
                self.assertNotIn("gz_adesao_ids", resultado[0])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2Funcional(HttpCase, _AuxD2, _Base):
    """Os achados da auditoria funcional da `d1` (D1-M1…M3, B1…B6, B9)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_d2()

    def setUp(self):
        super().setUp()
        self._preparar()

    # ── D1-M1 ───────────────────────────────────────────────────────────
    def test_d2_m1_anotacao_do_caso_que_andou_com_o_painel_aberto(self):
        """O cenário do auditor: painel do pedido "falta assinar" aberto, texto digitado, o cliente
        assina pelo link; "Salvar anotação" grava no chatter do caso e avisa que ele saiu."""
        pedido = self.p_falta
        ref = self._ref(pedido)
        csrf = self._csrf_atual()
        assinatura = self._assinatura_do_painel(ref)          # o painel aberto (GET)
        # o cliente assina pelo link: termo assinado, pedido na conferência
        pedido.contrato_id.with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        pedido.sudo().write({"estado": "pendente", "assinada_em": fields.Datetime.now()})
        self.assertNotIn(ref, self._refs(self._parados().text), "premissa: saiu da lista")
        vistas = len(self._logs(acao="viu_notas", link_id=self.link.id))
        texto = "Cliente assinou agora durante a ligação, confirmou os dependentes."
        resposta = self._post_notas(ref, texto, csrf, assinatura=assinatura)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(SAIU, resposta.text)
        self.assertIn('data-gz-linha="%s"' % ref, resposta.text)
        for proibido in ("Marina", pedido.name, 'class="gz-h ', "Notas do CRM", "Reenviar link"):
            self.assertNotIn(proibido, resposta.text, proibido)
        alvo = pedido.lead_id or pedido
        nota = alvo.message_ids.filtered(lambda m: "Cliente assinou agora" in (m.body or ""))
        self.assertEqual(len(nota), 1)
        self.assertEqual((nota.message_type, nota.subtype_id, nota.author_id.id, nota.email_from),
                         ("comment", self.env.ref("mail.mt_note"), False,
                          "Kamila — auditoria D1 (página de termos)"))
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.res_model, log.res_id, log.referencia, log.company_id),
                         (1, alvo._name, alvo.id, pedido.name, self.unidade))
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), vistas,
                         "gravar o caso que saiu não é leitura")
        # Ler continua só para os parados: a neutra.
        self.assertEqual(self._get_notas(ref).content, self._neutro())
        # Sem texto: o aviso e a caixa (nada gravado), ainda sem o histórico.
        vazio = self._post_notas(ref, "  ", csrf, assinatura=assinatura)
        self.assertIn("Escreva a anotação antes de salvar.", vazio.text)
        self.assertNotIn('class="gz-h ', vazio.text)
        self.assertEqual(len(self._logs(acao="anotou", link_id=self.link.id)), 1)

    # ── D1-M2 ───────────────────────────────────────────────────────────
    def test_d2_m2_aviso_a_equipe_e_mensagens_ao_cliente(self):
        """(a) o aviso do autoatendimento à equipe (OdooBot, destinatários internos) = "Aviso à
        equipe" com assunto + corpo mascarado; a notificação a contato de fora e o e-mail de modelo
        (`message_post_with_source`, leva link pessoal) = "Mensagem enviada", só o assunto."""
        pedido = self.p_recusado
        raiz = self.env.ref("base.partner_root").id
        responsavel = new_test_user(self.env, login="d2_resp", groups="base.group_user",
                                    company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        agora = fields.Datetime.now()
        pedido.message_post(
            body="O titular recusou o termo TINC/2026/0009 em 17/10 18:37. Ligue 48 99988-7766.",
            subject="Termo recusado", message_type="notification", subtype_xmlid="mail.mt_comment",
            partner_ids=responsavel.partner_id.ids, author_id=raiz)
        contato_de_teste(self.titular, email="marina.d2@exemplo.com")
        pedido.message_post(body="CORPOAOTITULAR https://convsul.test/x/TOKAVISO",
                            subject="Aviso ao titular", message_type="notification",
                            subtype_xmlid="mail.mt_comment", partner_ids=self.titular.ids,
                            author_id=raiz)
        modelo = self.env["mail.template"].create({
            "name": "Modelo D2", "model_id": self.env["ir.model"]._get_id("gz.clinica.adesao"),
            "subject": "Seu termo para assinar",
            "body_html": '<p>CORPOMODELO <a href="https://convsul.test/gz/sign/TOKMODELO">assine</a></p>',
            "email_to": "{{ object.titular_id.email }}"})
        # o e-mail de modelo ao titular (o compositor com o modelo, como o "Enviar mensagem")
        pedido.message_post_with_source(modelo, subtype_xmlid="mail.mt_comment",
                                        partner_ids=[Command.set(self.titular.ids)])
        self.assertTrue(pedido.message_ids.filtered(lambda m: m.subject == "Seu termo para assinar"
                                                    and m.date >= agora - timedelta(minutes=1)),
                        "premissa: o e-mail de modelo está no chatter do pedido")
        html = _sem_csrf(self._get_notas(self._ref(pedido)).text)
        itens = self._itens(html)
        aviso = [i for i in itens if i[0] == "aviso" and i[1].startswith("Termo recusado")]
        self.assertEqual(len(aviso), 1)
        self.assertEqual(aviso[0][3], "Aviso à equipe")
        self.assertEqual(aviso[0][1], "Termo recusado: O titular recusou o termo TINC/2026/0009 em "
                                      "17/10 18:37. Ligue •••.")
        textos = [t for _c, t, _q, _ti in itens]
        self.assertIn("Mensagem enviada: Aviso ao titular", textos)
        self.assertIn("Mensagem enviada: Seu termo para assinar", textos)
        self.assertNotIn("Mensagem enviada: Termo recusado", textos)
        for proibido in ("CORPOAOTITULAR", "TOKAVISO", "CORPOMODELO", "TOKMODELO", "99988-7766",
                         "marina.d2@"):
            self.assertNotIn(proibido, html, proibido)

    # ── D1-M3 ───────────────────────────────────────────────────────────
    def test_d2_m3_lead_reaberto_de_pedido_encerrado_volta_a_lista(self):
        """O lead de pedido ENCERRADO (cancelado) que o comercial reabriu aparece como lead; o de
        pedido em andamento ou concluído, não (o pedido é a linha)."""
        agora = fields.Datetime.now()
        reaberto = self._lead("Marta reaberta", "qualificado", self.unidade, 3,
                              contact_name="Marta Reaberta")
        encerrado = self._pedido(estado="cancelada", identificada_em=agora - timedelta(days=5))
        encerrado.with_context(gz_sem_crm=marca_do_servidor()).write({"lead_id": reaberto.id})
        com_aberto = self._lead("Lead com pedido aberto", "qualificado", self.unidade, 3,
                                contact_name="Com Pedido Aberto")
        self.p_dados.with_context(gz_sem_crm=marca_do_servidor()).write({"lead_id": com_aberto.id})
        com_concluido = self._lead("Lead com pedido concluído", "qualificado", self.unidade, 3,
                                   contact_name="Com Pedido Concluido")
        concluido = self._pedido(estado="concluida", identificada_em=agora - timedelta(days=4))
        concluido.with_context(gz_sem_crm=marca_do_servidor()).write({"lead_id": com_concluido.id})
        self.assertEqual((reaberto.active, reaberto.stage_id), (True, self.st["qualificado"]),
                         "premissa")
        html = self._parados().text
        refs = self._refs(html)
        self.assertIn(self._ref(reaberto), refs)
        self.assertNotIn(self._ref(com_aberto), refs)
        self.assertNotIn(self._ref(com_concluido), refs)
        self.assertEqual(refs.count(self._ref(self.p_dados)), 1, "uma linha: a do pedido")
        contagem = {nome: n for _v, n, nome, _c, _p in self._faixa(html)}
        self.assertEqual(contagem[self.st["qualificado"].name], 2, "Quitéria e a Marta reaberta")
        self.assertEqual(self._get_notas(self._ref(reaberto)).status_code, 200)

    # ── D1-B9 ───────────────────────────────────────────────────────────
    def test_d2_b9_so_oportunidades(self):
        """O `type='lead'` (menu Leads) não está no kanban do funil: nem na aba."""
        menu_leads = self._lead("Lead do menu Leads", "novo", self.unidade, 2, type="lead",
                                contact_name="Tipo Lead Fora", phone="48 99777-1111")
        html = self._parados().text
        self.assertNotIn(self._ref(menu_leads), self._refs(html))
        self.assertNotIn("Tipo Lead Fora", html)
        self.assertEqual(self._get_notas(self._ref(menu_leads)).status_code, 404)
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/lead/%s" % menu_leads.id,
                                       allow_redirects=False).status_code, 404)

    # ── D1-B1 ───────────────────────────────────────────────────────────
    def test_d2_b1_dias_no_estagio_pela_data_local(self):
        """Sandro mudou ontem às 23h (local), visto hoje às 18:49: "desde ontem", não "desde hoje"."""
        estagio = self.st["novo"]
        agora = datetime(2026, 10, 17, 21, 49)                  # 18:49 em São Paulo

        def texto(desde):
            return self.link._gz_estagio_da_linha(estagio, desde, agora, "", self.unidade)["dias"]

        self.assertEqual(texto(datetime(2026, 10, 17, 2, 0)), "neste estágio desde ontem")   # 16/10 23h
        self.assertEqual(texto(datetime(2026, 10, 17, 3, 30)), "neste estágio desde hoje")   # 17/10 0h30
        self.assertEqual(texto(datetime(2026, 10, 16, 2, 59)), "há 2 dias neste estágio")    # 15/10 23h59
        self.assertEqual(texto(datetime(2026, 10, 8, 3, 0)), "há 9 dias neste estágio")      # 08/10 0h

    # ── D1-B2 ───────────────────────────────────────────────────────────
    def test_d2_b2_migracao_preserva_o_tempo_no_estagio(self):
        """O Eduardo esperava a assinatura havia ~9 dias: depois de a migração o pôr em
        "Assinatura", a página diz "há 9 dias", não "desde hoje" — a data do último rastreio para o
        estágio de agora; sem rastreio, a última movimentação do pedido."""
        conferencia, assinatura = self.st["conferencia"], self.st["assinatura"]
        agora = fields.Datetime.now()
        campo = self.env["ir.model.fields"]._get("crm.lead", "stage_id")

        def como_na_producao(pedido, rastreio_em=None):
            self._termo(pedido)
            pedido._gz_crm_sincronizar()
            self.assertEqual(pedido.lead_id.stage_id, assinatura, "premissa")
            if rastreio_em:
                self._mensagem(pedido.lead_id, date=rastreio_em, tracking_value_ids=[Command.create({
                    "field_id": campo.id, "old_value_char": self.st["novo"].name,
                    "new_value_char": assinatura.name, "old_value_integer": self.st["novo"].id,
                    "new_value_integer": assinatura.id})])
            # a regra da 1610a: termo recusado → pedido na conferência, lead em "Em conferência"
            pedido.with_context(gz_sem_crm=marca_do_servidor()).write({"estado": "pendente",
                                                        "termo_alerta": "recusado"})
            pedido.lead_id.write({"stage_id": conferencia.id})
            self._mensagem(pedido.lead_id, date=agora - timedelta(hours=6), tracking_value_ids=[
                Command.create({"field_id": campo.id, "old_value_char": assinatura.name,
                                "new_value_char": conferencia.name,
                                "old_value_integer": assinatura.id,
                                "new_value_integer": conferencia.id})])
            return pedido

        nove_dias = (agora - timedelta(days=9)).replace(microsecond=0)
        eduardo = como_na_producao(self._pedido(
            estado="aguardando_assinatura", identificada_em=agora - timedelta(days=12)), nove_dias)
        sem_rastreio = como_na_producao(self._pedido(
            estado="aguardando_assinatura", identificada_em=agora - timedelta(days=4)))
        movimentacao = sem_rastreio._gz_parado_movimentacao()
        self.env.flush_all()
        _migracao().migrate(self.env.cr, "19.0.5.11.0")
        self.env.invalidate_all()
        self.assertEqual(eduardo.lead_id.stage_id, assinatura)
        self.assertEqual(eduardo.lead_id.date_last_stage_update, nove_dias)
        self.assertEqual(sem_rastreio.lead_id.stage_id, assinatura)
        self.assertEqual(sem_rastreio.lead_id.date_last_stage_update, movimentacao)
        html = self._parados().text
        self.assertIn("há 9 dias neste estágio", self._linha_ref(html, self._ref(eduardo)))

    # ── D1-B3 ───────────────────────────────────────────────────────────
    def test_d2_b3_buscar_procura_em_todos_os_estagios(self):
        novo = str(self.st["novo"].id)
        filtrado = self._post(estagio=novo, periodo="todos").text
        self.assertEqual(set(self._refs(filtrado)), {self._ref(self.l_novo)}, "premissa")
        # Buscar (o botão ou Enter) com o filtro da faixa valendo: procura em todos.
        achou = self._post(estagio_atual=novo, q="Sandro", buscar="1", periodo="todos").text
        self.assertEqual(set(self._refs(achou)), {self._ref(self.l_assinatura)})
        # O botão da faixa tocado com a busca valendo: filtra, e o vazio diz onde procurou.
        vazio = self._post(estagio=novo, q="Sandro", periodo="todos").text
        self.assertFalse(self._refs(vazio))
        self.assertIn("Nada encontrado para “Sandro” em “%s”. Toque em “Todos” para procurar em "
                      "todos os estágios." % self.st["novo"].name, vazio)

    # ── D1-B4 ───────────────────────────────────────────────────────────
    def test_d2_b4_usuario_publico_vira_autoatendimento(self):
        campo = self.env["ir.model.fields"]._get("crm.lead", "stage_id")
        publico = self.env.ref("base.public_user").partner_id
        self._mensagem(self.l_novo, author_id=publico.id, tracking_value_ids=[Command.create({
            "field_id": campo.id, "old_value_char": self.st["novo"].name,
            "new_value_char": self.st["celular"].name})])
        itens = self._itens(self._get_notas(self._ref(self.l_novo)).text)
        estagio = [i for i in itens if i[0] == "estagio"]
        self.assertEqual(estagio[0][2], "Autoatendimento")
        self.assertNotIn(publico.name, [q for _c, _t, q, _ti in itens])

    # ── D1-B5 ───────────────────────────────────────────────────────────
    def test_d2_b5_zero_do_ddd_no_numero_do_lead(self):
        lead = self._lead("Lead com zero no DDD", "novo", self.unidade, 1,
                          contact_name="Ilda Zero", phone="(048) 99697-0555")
        resposta = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % lead.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertEqual(urlsplit(resposta.headers["Location"]).path, "/5548996970555")

    # ── D1-B6 ───────────────────────────────────────────────────────────
    def test_d2_b6_sem_nome_nao_fica_virgula_antes_da_pontuacao(self):
        self.unidade.gz_adesao_whatsapp_parados_texto = "Oi, {nome}! Aqui é a {unidade}."
        self.assertEqual(self.unidade._gz_adesao_whatsapp_parados_nome(""),
                         "Oi! Aqui é a Convsul Unidade D1A.")
        self.assertEqual(self.unidade._gz_adesao_whatsapp_parados_nome("Joana"),
                         "Oi, Joana! Aqui é a Convsul Unidade D1A.")
        sem_nome = self._lead("Lead sem nome de contato", "novo", self.unidade, 1,
                              phone="48 99888-7777")
        resposta = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % sem_nome.id,
                                 allow_redirects=False)
        self.assertEqual(parse_qs(urlsplit(resposta.headers["Location"]).query)["text"],
                         ["Oi! Aqui é a Convsul Unidade D1A."])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2bAssinatura(HttpCase, _AuxD2, _Base):
    """FD2b: gravar uma anotação exige a assinatura da linha — HMAC do servidor sobre (link,
    impressão atual do link, ref, carimbo), 24 h — que só o painel de uma linha PARADA emite. Fecha o
    "gravar em qualquer id das unidades" e o oráculo 200 × 404 do caso que andou (decisão nova nº 1
    da FD2)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_d2()

    def setUp(self):
        super().setUp()
        self._preparar()

    def _notas_gravadas(self, registro, marca):
        return registro.with_context(active_test=False).message_ids.filtered(
            lambda m: marca in (m.body or ""))

    def test_d2b_caso_que_andou_so_com_a_assinatura_do_painel(self):
        pedido = self.p_falta
        ref = self._ref(pedido)
        neutro = self._neutro()
        csrf = self._csrf_atual()
        assinatura = self._assinatura_do_painel(ref)
        de_outra_linha = self._assinatura_do_painel(self._ref(self.l_novo))
        pedido.contrato_id.with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        pedido.sudo().write({"estado": "pendente", "assinada_em": fields.Datetime.now()})
        self.assertNotIn(ref, self._refs(self._parados().text), "premissa: andou e saiu da lista")
        alvo = pedido.lead_id or pedido
        negados = len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True))
        outro = self.env["gz.termo.link"].create({
            "name": "Outro link", "company_ids": [Command.set((self.unidade | self.unidade_b).ids)]})
        outro.action_gerar()
        ruins = {"sem": False, "vazia": "", "outra_ref": de_outra_linha,
                 "outro_link": assinar_linha(outro, ref),
                 "vencida": assinar_linha(self.link, ref, agora_epoch() - VALIDADE_SEGUNDOS - 5),
                 "adulterada": assinatura.split(".")[0] + "." + "0" * 64}
        for nome, valor in ruins.items():
            with self.subTest(caso=nome):
                resposta = self._post_notas(ref, "ANDOU-%s" % nome, csrf, assinatura=valor)
                self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
        self.assertFalse(self._notas_gravadas(alvo, "ANDOU-"), "nada gravado")
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)),
                         negados + len(ruins), "cada uma, um Recusado — como a ref que não existe")
        gravou = self._post_notas(ref, "ANDOU-ok", csrf, assinatura=assinatura)
        self.assertEqual(gravou.status_code, 200)
        self.assertIn(SAIU, gravou.text)
        self.assertEqual(len(self._notas_gravadas(alvo, "ANDOU-ok")), 1)
        self.assertEqual(ASSINATURA_HTML.search(gravou.text).group(1), assinatura,
                         "a caixa devolve a mesma assinatura (o caso que saiu não ganha outra)")

    def test_d2b_id_que_nunca_foi_parado_igual_ao_inexistente(self):
        """Sem assinatura, o id das unidades que nunca esteve na lista dá a MESMA resposta do id
        que não existe — sem oráculo."""
        csrf = self._csrf_atual()
        aprovado = self._pedido(estado="concluida", identificada_em=fields.Datetime.now())
        inexistente = self._post_notas("l999999999", "NUNCA-inexistente", csrf, assinatura=False)
        self.assertEqual(inexistente.status_code, 404)
        for registro in (self.l_ganho, self.l_conferencia, self.l_perdido, aprovado,
                         self.lead_do_pedido):
            with self.subTest(registro=registro.display_name):
                resposta = self._post_notas(self._ref(registro), "NUNCA-%s" % registro.id, csrf,
                                            assinatura=False)
                self.assertEqual((resposta.status_code, resposta.content, resposta.headers.get(
                    "Content-Type")), (404, inexistente.content, inexistente.headers.get("Content-Type")))
        self.assertEqual(self.env["mail.message"].sudo().search_count(
            [("body", "ilike", "NUNCA-")]), 0)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 6)

    def test_d2b_linha_parada_tambem_exige_a_assinatura(self):
        """Uma regra só para o POST: a linha ainda parada também precisa da assinatura."""
        lead = self.l_assinatura
        ref = self._ref(lead)
        csrf = self._csrf_atual()
        sem = self._post_notas(ref, "PARADO-sem", csrf, assinatura=False)
        self.assertEqual((sem.status_code, sem.content), (404, self._neutro()))
        self.assertFalse(self._notas_gravadas(lead, "PARADO-sem"))
        com = self._post_notas(ref, "PARADO-com", csrf, assinatura=self._assinatura_do_painel(ref))
        self.assertIn("Anotação salva no CRM.", com.text)
        self.assertEqual(len(self._notas_gravadas(lead, "PARADO-com")), 1)
        nova = ASSINATURA_HTML.search(com.text).group(1)
        self.assertEqual(nova, assinar_linha(self.link, ref, int(nova.split(".")[0])),
                         "o painel devolvido (linha parada) leva assinatura nova")

    def test_d2b_endereco_trocado_invalida_a_assinatura(self):
        """Gerar outro endereço muda a impressão do link: a assinatura do endereço antigo não vale
        mais, nem na sessão nova."""
        ref = self._ref(self.l_novo)
        antiga = self._assinatura_do_painel(ref)
        url = self.link.action_gerar()["context"]["default_url"]
        self._entrar(url.rsplit("/gz/termos/", 1)[1])
        csrf = self._csrf_atual()
        velha = self._post_notas(ref, "ENDERECO-antigo", csrf, assinatura=antiga)
        self.assertEqual((velha.status_code, velha.content), (404, self._neutro()))
        self.assertFalse(self._notas_gravadas(self.l_novo, "ENDERECO-antigo"))
        nova = self._assinatura_do_painel(ref)
        self.assertNotEqual(nova.split(".")[1], antiga.split(".")[1])
        self.assertIn("Anotação salva no CRM.",
                      self._post_notas(ref, "ENDERECO-novo", csrf, assinatura=nova).text)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2Higiene(TransactionCase):
    """D1-2a/b, D1-3, D1-5: a máscara em si (os padrões do auditor e o que tem de ficar)."""

    def test_d2_higiene_padroes(self):
        from odoo.addons.gz_clinica_adesao.models.higiene import (
            nome_seguro, primeiro_nome_seguro, sem_invisiveis, texto_do_html, texto_seguro)
        mascarados = {
            "48 99988 7766": "•••", "48 99988–7766": "•••", "48 99988—7766": "•••",
            "48 99988‑7766": "•••", "(48) 99988 - 7766": "•••", "529.982.247 - 25": "•••",
            "convsul.com.br/gz/sign/TOKBR5": "[link]", "ver /adesao/r/13/TOKREL3": "ver [link]",
            "wa.me/5548999887766": "[link]", "api.whatsapp.com/send?phone=55": "[link]",
            "D2 48 99697–2759": "D2 •••", "CPF52998224725": "CPF•••",
        }
        for entrada, saida in mascarados.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(texto_seguro(entrada), saida)
        for fica in ("17/10/2026", "AUT/2026/00023", "TADES/2026/0001 em 17/10 18:37", "RG 1.234.567",
                     "R$ 1.500,00", "Morro da Fumaça / SC", "e/ou", "2 filhos e 3 netos"):
            with self.subTest(fica=fica):
                self.assertEqual(texto_seguro(fica), fica)
        self.assertEqual(texto_do_html("<p>4899988<b>7766</b></p>"), "•••")
        self.assertEqual(texto_do_html('<p><a href="https://x.test/a">convsul.test/gz/sign/TOK</a></p>'),
                         "[link]")
        self.assertEqual(len(texto_seguro("a" * 400, 300)), 300)
        # D1-3: o nome pela máscara, sem corte; o primeiro nome nunca é um número ou e-mail.
        self.assertEqual(nome_seguro("Contato 48 99988-1234"), "Contato •••")
        self.assertEqual(nome_seguro("Maria " + "b" * 3000), "Maria " + "b" * 3000)
        for nome, primeiro in (("maria.vaza@exemplo.com", ""), ("5548999001122", ""),
                               ("JOANA prado", "Joana"), ("", "")):
            self.assertEqual(primeiro_nome_seguro(nome), primeiro)
        # D1-5: controle e formatação fora (menos quebra de linha e tab).
        self.assertEqual(sem_invisiveis("​​\x00﻿‮"), "")
        self.assertEqual(sem_invisiveis("a‮b\x00c\nd\te"), "abc\nd\te")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD2Jornada(TransactionCase, _Jornada):
    """D1-M2 pela jornada REAL: o titular recusa pelo `gz_sign` com um motivo."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_d2_m2_recusa_real_mostra_o_motivo_e_o_aviso_a_equipe(self):
        adesao = self._enviado()
        self._rodar()
        link = self.env["gz.termo.link"].create({"name": "Recepção jornada D2",
                                                 "company_ids": [Command.set(self.unidade.ids)]})
        self.assertEqual(link._gz_parados_notas("p%s" % adesao.id)["motivo_recusa"], "",
                         "esperando a assinatura: sem motivo")
        motivo = "Desisti, foi engano. Me liga no 48 99988-7766 " + "x" * 400
        self._signatario(adesao.contrato_id)._gz_registrar_recusa(motivo, ip="203.0.113.9")
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("pendente", "recusado"))
        dados = link._gz_parados_notas("p%s" % adesao.id)
        self.assertTrue(dados, "premissa: o pedido recusado é parado")
        self.assertTrue(dados["motivo_recusa"].startswith("Desisti, foi engano. Me liga no ••• xxx"),
                        dados["motivo_recusa"][:80])
        self.assertLessEqual(len(dados["motivo_recusa"]), 300)
        recusa = [i for i in dados["historico"] if i["texto"].startswith("Termo recusado: ")]
        self.assertEqual(len(recusa), 1, [i["texto"][:60] for i in dados["historico"]])
        self.assertEqual((recusa[0]["classe"], recusa[0]["tipo"]), ("aviso", "Aviso à equipe"))
        self.assertIn("O titular recusou o termo", recusa[0]["texto"])
        self.assertFalse([i for i in dados["historico"]
                          if i["texto"].startswith("Mensagem enviada: Termo recusado")])
