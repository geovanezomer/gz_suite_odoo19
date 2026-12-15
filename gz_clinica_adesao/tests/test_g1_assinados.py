# -*- coding: utf-8 -*-
"""FG1 (entrega 1910b, 19/10/2026): WhatsApp e Notas na aba "Contratos assinados" da página dos termos.

Pedido do dono (literal, 19/10/2026 15:02, com os prints das duas abas): "Naquele link onde aparecem
os termos, na parte de termos assinados, junto com o botão de 'baixar', preciso também de um botão de
WhatsApp e notas. Semelhante ao que temos na aba de 'Contratos parados'."

Decisões do coordenador (`decisao_g1.md`), uma classe de teste, pela ROTA (HttpCase), com TRÊS
unidades — duas no link e uma fora — e o WhatsApp sempre simulado:

1. onde: ao lado do "Baixar PDF", o WhatsApp e o ícone das Notas;
2. a linha é o termo ("t<id>"), só os que a aba mostraria àquele link (página neutra + "Recusado");
3. o número: termo do autoatendimento → o MESMO destino das mensagens do pedido; do balcão → o
   telefone do cadastro do titular; fixo, sem número, opt-out; o texto por unidade com {nome},
   {unidade} e {termo} (variável desconhecida recusada; o padrão nas empresas que já existiam);
4. as Notas: o MESMO painel (histórico higienizado, notas do CRM), lido do lead + pedido + termo
   (autoatendimento) ou do termo (balcão), gravado no lead/pedido ou no termo — nota interna, sem
   e-mail; HMAC da linha no POST; `viu_notas`/`anotou` com o termo;
5. o contador de anotações no ícone;
6. nada muda no download, no hash, na verificação e na lista; sem CPF/telefone/e-mail no HTML.

Vermelhos: todos falham em `f1` (o campo, os ganchos e a referência `t<id>` não existiam), menos o
marcado "Guarda" (o download e a lista de sempre).
"""
import base64
import hashlib
import re
import secrets
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_contratos_clinica.tests.assinatura_linha import assinar_linha
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_adesao import ENVIO, _Base
from .test_pagina_parados import NAVEGADOR, _AuxParados
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

CPF_A = "529.982.247-25"
CPF_B = "111.444.777-35"
CPF_C = "390.533.447-05"
#: o celular CONFIRMADO do pedido (o destino das mensagens dele) — diferente do telefone do cadastro
CEL_PEDIDO = "48988112233"
CEL_PEDIDO_B = "48977665544"
FONE_BALCAO = "(048) 99677-1234"          # o 0 do DDD sai
FONE_FIXO = "(48) 3434-5566"
FONE_SAIU = "48 99555-4433"
PADRAO = ("Olá {nome}, aqui é da {unidade}. Recebemos o seu termo assinado ({termo}). Posso ajudar "
          "em algo?")
SCRIPT = "<script>alert(1)</script>"


class _CenarioG1(_AuxParados):
    """Unidades A e B no link, C fora; termos assinados do autoatendimento (com e sem lead) e do
    balcão (celular, fixo, sem telefone, quem pediu para sair), o de fora e o que não foi assinado."""

    @classmethod
    def _montar_g1(cls):
        env = cls.env
        cls.empresas_antes = env["res.company"].search([])
        cls.titular, cls.vinculo = cls._cenario(env, cpf=CPF_A, sufixo=" G1A")
        cls.unidade = cls.vinculo.convenio_id.convenio_company_id
        cls.titular_b, cls.vinculo_b = cls._cenario(env, cpf=CPF_B, sufixo=" G1B")
        cls.unidade_b = cls.vinculo_b.convenio_id.convenio_company_id
        cls.titular_c, cls.vinculo_c = cls._cenario(env, cpf=CPF_C, sufixo=" G1C")
        cls.unidade_c = cls.vinculo_c.convenio_id.convenio_company_id
        for empresa, nome in ((cls.unidade, "Convsul Unidade G1A"),
                              (cls.unidade_b, "Convsul Unidade G1B"),
                              (cls.unidade_c, "Convsul Unidade G1C")):
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.write({"gz_adesao_nome_unidade": nome,
                           "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        agora = fields.Datetime.now()
        # Autoatendimento com lead: o pedido na conferência (tudo assinado) e o lead do CRM.
        cls.t_auto = cls._assinado(cls.vinculo, cls.unidade, agora - timedelta(days=1), "inclusao")
        cls.p_auto = cls._pedido(estado="pendente", celular=CEL_PEDIDO,
                                 identificada_em=agora - timedelta(days=3))
        cls.p_auto.with_context(gz_sem_crm=marca_do_servidor()).write({"contrato_id": cls.t_auto.id})
        cls._dependentes(cls.p_auto, ["Raquel Damasio G1"])
        cls.p_auto._gz_crm_sincronizar()
        cls.lead = cls.p_auto.lead_id
        cls.lead.description = ("<p>Retorno à tarde. Fone 48 99988-7766 · marina@familia.test · "
                                "https://convsul.test/r/SEGREDO-G1</p>")
        # Autoatendimento sem lead (na unidade B).
        cls.t_sem_lead = cls._assinado(cls.vinculo_b, cls.unidade_b, agora - timedelta(days=2))
        cls.p_sem_lead = cls._pedido(company=cls.unidade_b, titular_id=cls.titular_b.id,
                                     titular_vinculo_id=cls.vinculo_b.id,
                                     convenio_id=cls.vinculo_b.convenio_id.id,
                                     cpf=re.sub(r"\D", "", CPF_B), estado="concluida",
                                     celular=CEL_PEDIDO_B,
                                     identificada_em=agora - timedelta(days=4))
        cls.p_sem_lead.with_context(gz_sem_crm=marca_do_servidor()).write({"contrato_id": cls.t_sem_lead.id})
        # Balcão (sem pedido): celular com o 0 do DDD, fixo, sem telefone, quem pediu para sair.
        cls.t_balcao = cls._assinado(cls._vinculo("Bruna Balcão G1", FONE_BALCAO, "UC-G1-BAL"),
                                     cls.unidade, agora - timedelta(days=3))
        cls.t_fixo = cls._assinado(cls._vinculo("Fábio Fixo G1", FONE_FIXO, "UC-G1-FIX",
                                                cls.vinculo_b), cls.unidade_b,
                                   agora - timedelta(days=4))
        cls.t_sem_fone = cls._assinado(cls._vinculo("Sérgio Sem Fone G1", False, "UC-G1-SEM"),
                                       cls.unidade, agora - timedelta(days=5))
        cls.t_saiu = cls._assinado(cls._vinculo("Sara Saiu G1", FONE_SAIU, "UC-G1-SAIU"),
                                   cls.unidade, agora - timedelta(days=6))
        env["wl.consent"].sudo().set_state(FONE_SAIU, "opted_out", source="teste FG1")
        # Fora: o termo da unidade C e o termo da A ainda não assinado.
        cls.t_fora = cls._assinado(cls.vinculo_c, cls.unidade_c, agora - timedelta(days=1))
        cls.t_nao_assinado = env["gz.contrato"].create({
            "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": cls.unidade.id, "vinculo_id": cls.vinculo.id})
        cls.t_nao_assinado.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        cls.vera = new_test_user(env, login="vera_g1", name="Vera Vendedora G1",
                                 email="vera.g1@convsul.test", groups="base.group_user").partner_id

    @classmethod
    def _vinculo(cls, nome, telefone, uc, base=None):
        paciente = cls.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO,
                                                  "phone": telefone})
        return cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": (base or cls.vinculo).convenio_id.id,
            "numero_identificacao": uc})

    @classmethod
    def _assinado(cls, vinculo, empresa, quando, efeito="adesao"):
        env = cls.env
        contrato = env["gz.contrato"].create({
            "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_%s" % efeito).id,
            "company_id": empresa.id, "vinculo_id": vinculo.id})
        final = b"%PDF-1.4\n% G1 " + secrets.token_hex(12).encode() + b"\n%%EOF\n"
        pedido = env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 original"), "documento_nome": "termo.pdf",
            "company_id": empresa.id, "res_model": "gz.contrato", "res_id": contrato.id,
            "state": "assinado", "documento_assinado": base64.b64encode(final),
            "documento_assinado_nome": "assinado_%s.pdf" % contrato.id,
            "documento_assinado_hash": hashlib.sha256(final).hexdigest(),
            "codigo_verificacao": secrets.token_urlsafe(9)})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": "assinado", "request_id": pedido.id, "data_assinatura": quando,
            "efeito_estado": "executado"})
        return contrato

    # ── auxiliares ──────────────────────────────────────────────────────
    def _entrar_link(self, empresas, nome="Kamila — recepção G1"):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        self._entrar(url.rsplit("/gz/termos/", 1)[1])
        return link

    def _assinados(self, **params):
        return self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)

    @staticmethod
    def _ref(contrato):
        return "t%s" % contrato.id

    @staticmethod
    def _linha_termo(html, contrato):
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        linhas = [parte.split("</tr>", 1)[0] for parte in corpo.split("<tr")[1:]
                  if '/gz/termos/painel/pdf/%s"' % contrato.id in parte]
        assert len(linhas) == 1, "o termo %s aparece %s vez(es)" % (contrato.name, len(linhas))
        return linhas[0]

    def _notas(self, ref, fragmento=True):
        return self.url_open("/gz/termos/painel/notas/%s" % ref,
                             params={"fragmento": "1"} if fragmento else None,
                             allow_redirects=False)

    def _anotar(self, ref, texto, fragmento=True, assinatura=None):
        csrf = self._csrf(self._assinados().text)
        dados = {"csrf_token": csrf, "texto": texto}
        if assinatura is None:
            assinatura = assinar_linha(self.link, ref)
        if assinatura:
            dados["assinatura"] = assinatura
        if fragmento:
            dados["fragmento"] = "1"
        return self.url_open("/gz/termos/painel/notas/%s" % ref, data=dados, allow_redirects=False)

    def _whatsapp(self, contrato):
        return self.url_open("/gz/termos/painel/whatsapp/termo/%s" % contrato.id,
                             allow_redirects=False)

    def _mensagem(self, registro, **vals):
        dados = {"model": registro._name, "res_id": registro.id, "message_type": "notification",
                 "author_id": self.env.ref("base.partner_root").id}
        dados.update(vals)
        return self.env["mail.message"].sudo().create(dados)

    def _nota_de_pessoa(self, registro, texto):
        return self._mensagem(registro, message_type="comment", body="<p>%s</p>" % texto,
                              subtype_id=self.env.ref("mail.mt_note").id, author_id=self.vera.id)

    def _notas_da_pagina(self, registro, trecho):
        return registro.sudo().message_ids.filtered(
            lambda m: trecho in (m.body or "") and (m.email_from or "").endswith("(página de termos)"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fg1")
class TestG1Assinados(HttpCase, _CenarioG1, _Base):
    """Decisões 1–6 com o autoatendimento de verdade."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar_g1()

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append({"fone": fone, "texto": texto}) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link = self._entrar_link(self.unidade | self.unidade_b)

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    # ── decisões 1, 3 e 5: os botões, o número e o contador ─────────────
    def test_botoes_estados_do_whatsapp_e_contador(self):
        self.assertTrue(self.lead, "premissa: o pedido do termo tem lead")
        self.assertFalse(self.p_sem_lead.lead_id, "premissa: este pedido não tem lead")
        self._nota_de_pessoa(self.lead, "Nota no lead.")
        self._nota_de_pessoa(self.p_auto, "Nota no pedido.")
        self._nota_de_pessoa(self.t_auto, "Nota no termo.")
        self._mensagem(self.t_auto, body="<p>Termo enviado para assinatura.</p>")   # sistema
        self._nota_de_pessoa(self.t_balcao, "Nota do balcão.")
        html = self._assinados().text
        auto = self._linha_termo(html, self.t_auto)
        self.assertRegex(auto, r'<a class="gz-botao gz-baixar"[^>]*href="/gz/termos/painel/pdf/%s"'
                               % self.t_auto.id)
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_auto.id, auto)
        self.assertIn('data-gz-notas="%s"' % self._ref(self.t_auto), auto)
        self.assertIn('aria-label="Notas e histórico de Marina (3 anotações)"', auto,
                      "lead + pedido + termo; as do sistema não contam")
        self.assertIn('<span class="gz-notas-n" data-n="3">3</span>', auto)
        self.assertIn("Notas e histórico de Bruna (1 anotação)",
                      self._linha_termo(html, self.t_balcao))
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_balcao.id,
                      self._linha_termo(html, self.t_balcao))
        fixo = self._linha_termo(html, self.t_fixo)
        self.assertIn('disabled="disabled" title="Telefone fixo, sem WhatsApp: ligue para a família."',
                      fixo)
        self.assertNotIn("whatsapp/termo", fixo)
        sem = self._linha_termo(html, self.t_sem_fone)
        self.assertIn('<span class="gz-motivo">Sem celular no cadastro do titular: ligue para a '
                      'família.</span>', sem)
        saiu = self._linha_termo(html, self.t_saiu)
        self.assertIn("Pediu para sair do WhatsApp", saiu)
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_saiu.id, saiu,
                      "opt-out: o selo, e o botão manual continua (como nos parados)")
        self.assertNotIn("Pediu para sair", auto)
        # Fora da aba: o termo da C e o não assinado nem aparecem.
        self.assertNotIn("/gz/termos/painel/pdf/%s\"" % self.t_fora.id, html)
        self.assertNotIn("/gz/termos/painel/pdf/%s\"" % self.t_nao_assinado.id, html)
        # Decisão 6: sem CPF, telefone nem e-mail no HTML.
        for dado in ("529.982.247-25", "52998224725", "99988", "98811", "99677", "3434-5566",
                     "99555", "@familia.test", "wa.me", "SEGREDO-G1"):
            self.assertNotIn(dado, html, dado)

    def test_whatsapp_numero_e_texto_da_unidade(self):
        # Termo do autoatendimento de titular ATIVO: o celular ATUAL do cadastro (obra 0811,
        # BUG-12 — era o que o pedido guardou no dia em que nasceu; o contato pode ter mudado).
        resposta = self._whatsapp(self.t_auto)
        self.assertEqual(resposta.status_code, 303)
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual((destino.netloc, destino.path),
                         ("wa.me", "/%s" % re.sub(r"\D", "", self.titular.phone)))
        self.assertNotEqual(destino.path, "/55%s" % CEL_PEDIDO)
        self.assertEqual(parse_qs(destino.query)["text"], [
            "Olá Marina, aqui é da Convsul Unidade G1A. Recebemos o seu termo assinado (%s). "
            "Posso ajudar em algo?" % self.t_auto.name])
        log = self._logs(acao="whatsapp", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.res_model, log.res_id, log.referencia,
                          log.company_id),
                         (1, self.t_auto, "gz.contrato", self.t_auto.id, self.t_auto.name,
                          self.unidade), "registro com o termo")
        # Balcão: o telefone do cadastro do titular (o 0 do DDD sai).
        balcao = urlsplit(self._whatsapp(self.t_balcao).headers["Location"])
        self.assertEqual(balcao.path, "/5548996771234")
        self.assertTrue(parse_qs(balcao.query)["text"][0].startswith("Olá Bruna, aqui é da "))
        # Texto da unidade DO TERMO, com as três variáveis.
        self.unidade_b.gz_adesao_whatsapp_assinados_texto = "Oi, {nome}! {unidade} · termo {termo}"
        sem_lead = urlsplit(self._whatsapp(self.t_sem_lead).headers["Location"])
        # BUG-12 (obra 0811): a titular está ativa — o celular atual do cadastro dela
        self.assertEqual(sem_lead.path, "/%s" % re.sub(r"\D", "", self.titular_b.phone))
        self.assertNotEqual(sem_lead.path, "/55%s" % CEL_PEDIDO_B)
        self.assertEqual(parse_qs(sem_lead.query)["text"],
                         ["Oi, Marina! Convsul Unidade G1B · termo %s" % self.t_sem_lead.name])
        # Fixo, sem número, de outra unidade, não assinado: a página neutra e o "Recusado".
        neutro = self.url_open("/gz/termos/%s" % ("x" * 43), allow_redirects=False).content
        for contrato in (self.t_fixo, self.t_sem_fone, self.t_fora, self.t_nao_assinado):
            recusa = self._whatsapp(contrato)
            self.assertEqual((recusa.status_code, recusa.content), (404, neutro), contrato.name)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 4)
        self.assertEqual(len(self._logs(acao="whatsapp", link_id=self.link.id)), 3)
        self.assertFalse(self.enviados, "o botão só abre a conversa: nada sai pela fila")

    def test_texto_da_mensagem_por_unidade(self):
        empresa = self.unidade
        self.assertEqual(empresa._fields["gz_adesao_whatsapp_assinados_texto"].string,
                         "Mensagem do WhatsApp (contratos assinados)")
        self.assertEqual(empresa.gz_adesao_whatsapp_assinados_texto, PADRAO)
        self.assertTrue(self.empresas_antes)
        self.assertEqual(set(self.empresas_antes.mapped("gz_adesao_whatsapp_assinados_texto")),
                         {PADRAO}, "as empresas que já existiam ganharam o texto padrão")
        with self.assertRaises(ValidationError):
            empresa.gz_adesao_whatsapp_assinados_texto = "Olá {nome}, seu CPF {cpf}"
        empresa.gz_adesao_whatsapp_assinados_texto = "Olá {nome} ({unidade}, {termo})"
        empresa.gz_adesao_whatsapp_assinados_texto = ""
        self.assertEqual(empresa._gz_adesao_whatsapp_assinados("Ana", "TADES/2026/0001"),
                         "Olá Ana, aqui é da Convsul Unidade G1A. Recebemos o seu termo assinado "
                         "(TADES/2026/0001). Posso ajudar em algo?", "em branco: o padrão")
        self.assertEqual(empresa._gz_adesao_whatsapp_assinados("", "T1"),
                         "Olá, aqui é da Convsul Unidade G1A. Recebemos o seu termo assinado (T1). "
                         "Posso ajudar em algo?", "sem nome, sem a vírgula solta")
        # Nas Definições, ao lado do dos parados (Contratos › Autoatendimento do convênio).
        self.env["res.config.settings"].with_company(self.unidade_b).create(
            {"gz_adesao_whatsapp_assinados_texto": "Oi {nome} da {unidade}: {termo}"})
        self.assertEqual(self.unidade_b.gz_adesao_whatsapp_assinados_texto,
                         "Oi {nome} da {unidade}: {termo}")
        arco = self.env.ref("gz_clinica_adesao.res_config_settings_view_form_gz_adesao").arch_db
        self.assertLess(arco.index('name="gz_adesao_whatsapp_parados_texto"'),
                        arco.index('name="gz_adesao_whatsapp_assinados_texto"'))

    # ── decisões 2 e 4: o painel ────────────────────────────────────────
    def test_painel_do_termo_do_autoatendimento_crm_pedido_e_termo_higienizados(self):
        agora = fields.Datetime.now()
        self._nota_de_pessoa(self.lead, "Ligar 48 99988-7766; e-mail marina@familia.test")
        self._nota_de_pessoa(self.p_auto, "Conferi a carteirinha.")
        self._mensagem(self.t_auto, date=agora - timedelta(hours=2),
                       body="<p>Link de assinatura https://convsul.test/gz/sign/TOKEN-G1-abc123def456 "
                            "enviado para 48 98811-2233</p>")
        resposta = self._notas(self._ref(self.t_auto))
        self.assertEqual(resposta.status_code, 200)
        html = resposta.text
        self.assertIn('id="gz-painel-titulo" tabindex="-1">Marina Souza Lima G1A<', html)
        self.assertIn('<span class="gz-situacao gz-situacao-conferencia">Em conferência</span>', html)
        self.assertIn("<dt>Pedido</dt><dd>%s</dd>" % self.p_auto.name, html)
        self.assertIn("Inclusão %s" % self.t_auto.name, html)
        self.assertIn('href="/gz/termos/painel/pdf/%s"' % self.t_auto.id, html)
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_auto.id, html)
        for origem in ("CRM", "Pedido", "Termo"):
            self.assertIn('<span class="gz-h-origem">%s</span>' % origem, html, origem)
        self.assertIn("Notas do CRM", html)
        self.assertIn("Retorno à tarde.", html, "as notas do CRM (description do lead)")
        self.assertIn("Conferi a carteirinha.", html)
        self.assertIn("[link]", html)
        for dado in ("99988", "98811", "marina@familia.test", "TOKEN-G1", "gz/sign", "SEGREDO-G1",
                     "529.982.247-25", "wa.me"):
            self.assertNotIn(dado, html, dado)
        log = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.res_model, log.referencia, log.company_id),
                         (1, self.t_auto, "gz.contrato", self.t_auto.name, self.unidade))

    def test_painel_e_anotacao_do_termo_do_balcao_no_chatter_do_termo(self):
        self._nota_de_pessoa(self.t_balcao, "Trouxe o comprovante.")
        html = self._notas(self._ref(self.t_balcao)).text
        self.assertIn("Trouxe o comprovante.", html)
        self.assertNotIn("Notas do CRM", html, "termo do balcão: não há CRM")
        self.assertNotIn("gz-h-origem", html, "uma origem só: sem o rótulo")
        antes = (self.env["mail.mail"].sudo().search_count([]),
                 self.env["mail.notification"].sudo().search_count([]))
        self.t_balcao.message_subscribe(partner_ids=self.vera.ids, subtype_ids=[
            self.env.ref("mail.mt_note").id, self.env.ref("mail.mt_comment").id])
        resposta = self._anotar(self._ref(self.t_balcao), "Vai voltar sexta %s" % SCRIPT)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Anotação salva no termo.", resposta.text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", resposta.text)
        self.assertNotIn(SCRIPT, resposta.text)
        self.assertIn('data-gz-anotacoes="2"', resposta.text, "o contador volta atualizado")
        nota = self._notas_da_pagina(self.t_balcao, "Vai voltar sexta")
        self.assertEqual(len(nota), 1)
        self.assertEqual((nota.message_type, nota.subtype_id, nota.author_id, nota.email_from),
                         ("comment", self.env.ref("mail.mt_note"), self.env["res.partner"],
                          "Kamila — recepção G1 (página de termos)"))
        self.assertIn("&lt;script&gt;", nota.body, "escapado também no Odoo")
        self.assertEqual((self.env["mail.mail"].sudo().search_count([]),
                          self.env["mail.notification"].sudo().search_count([])), antes,
                         "nota interna: nenhum e-mail nem notificação, nem ao seguidor")
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.res_model, log.res_id, log.referencia),
                         (1, self.t_balcao, "gz.contrato", self.t_balcao.id, self.t_balcao.name))

    def test_anotacao_do_autoatendimento_vai_ao_lead_ou_ao_pedido(self):
        crm = self._anotar(self._ref(self.t_auto), "Cliente pediu a segunda via")
        self.assertIn("Anotação salva no CRM.", crm.text)
        self.assertEqual(len(self._notas_da_pagina(self.lead, "segunda via")), 1)
        self.assertFalse(self._notas_da_pagina(self.p_auto, "segunda via"))
        self.assertFalse(self._notas_da_pagina(self.t_auto, "segunda via"))
        self.assertIn("Kamila — recepção G1 (página de termos)", crm.text, "no histórico do painel")
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((log.contrato_id, log.res_model, log.res_id),
                         (self.t_auto, "crm.lead", self.lead.id))
        pedido = self._anotar(self._ref(self.t_sem_lead), "Assinou no balcão também")
        self.assertIn("Anotação salva no pedido.", pedido.text)
        self.assertEqual(len(self._notas_da_pagina(self.p_sem_lead, "no balcão também")), 1)
        # Texto obrigatório e até 1000 (nada gravado; o POST que não grava é uma leitura).
        self.assertIn("Escreva a anotação antes de salvar.",
                      self._anotar(self._ref(self.t_auto), " ​ ").text)
        longo = self._anotar(self._ref(self.t_auto), "x" * 1001)
        self.assertIn("o limite é 1000", longo.text)
        self.assertEqual(len(self._logs(acao="anotou", link_id=self.link.id)), 2)
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), 2)

    # ── decisões 2 e 4: segurança ───────────────────────────────────────
    def test_seguranca_ref_forjada_outra_unidade_sem_hmac(self):
        neutro = self.url_open("/gz/termos/%s" % ("x" * 43), allow_redirects=False).content
        for ref in (self._ref(self.t_fora), self._ref(self.t_nao_assinado), "t999999999",
                    "t%sx" % self.t_auto.id, "c%s" % self.t_auto.id):
            resposta = self._notas(ref)
            self.assertEqual((resposta.status_code, resposta.content), (404, neutro), ref)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 5)
        # Gravar: sem a assinatura, com a de outro termo ou com a do termo de fora → nada gravado.
        for ref, assinatura in ((self._ref(self.t_auto), False),
                                (self._ref(self.t_auto), assinar_linha(self.link, self._ref(self.t_balcao))),
                                (self._ref(self.t_auto), assinar_linha(self.link, "p%s" % self.p_auto.id)),
                                (self._ref(self.t_fora), None)):
            resposta = self._anotar(ref, "Forjada", assinatura=assinatura)
            self.assertEqual((resposta.status_code, resposta.content), (404, neutro), ref)
        for registro in (self.lead, self.p_auto, self.t_auto, self.t_fora):
            self.assertFalse(registro.sudo().message_ids.filtered(
                lambda m: "Forjada" in (m.body or "")), registro)
        self.assertFalse(self._logs(acao="anotou"))
        # Um link de OUTRA unidade não vê os termos deste.
        self.url_open("/gz/termos/sair", allow_redirects=False)
        self.link = self._entrar_link(self.unidade_c, "Carla — recepção G1C")
        self.assertEqual(self._notas(self._ref(self.t_auto)).status_code, 404)
        self.assertEqual(self._whatsapp(self.t_auto).status_code, 404)
        self.assertEqual(self._notas(self._ref(self.t_fora)).status_code, 200)

    def test_tetos_das_notas_e_das_acoes(self):
        Log = self.env["gz.termo.link.log"].sudo()
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(300)])
        self.assertEqual(self._notas(self._ref(self.t_auto)).status_code, 429)
        self.assertEqual(self._whatsapp(self.t_auto).status_code, 303, "o WhatsApp não é leitura")
        Log.create([{"acao": "baixou", "link_id": self.link.id} for _i in range(60)])
        self.assertEqual(self._whatsapp(self.t_auto).status_code, 429)
        self.assertEqual(self._anotar(self._ref(self.t_auto), "x").status_code, 429)

    # ── decisão 6 (Guarda: verde também em `f1`) ────────────────────────
    def test_guarda_download_hash_verificacao_e_lista_de_sempre(self):
        html = self._assinados().text
        auto = self._linha_termo(html, self.t_auto)
        assinado = self.t_auto.request_id
        self.assertIn(self.t_auto.name, auto)
        self.assertIn("Pedido %s" % self.p_auto.name, auto)
        self.assertIn("Em conferência", auto)
        self.assertIn('data-gz-copiar="%s"' % assinado.documento_assinado_hash, auto)
        self.assertIn('href="/gz/verificar/%s"' % assinado.codigo_verificacao, auto)
        self.assertIn("Aprovado", self._linha_termo(html, self.t_sem_lead), "pedido concluído")
        pdf = self.url_open("/gz/termos/painel/pdf/%s" % self.t_auto.id, allow_redirects=False)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.content, base64.b64decode(assinado.documento_assinado))
        self.assertEqual(len(self._logs(acao="baixou", link_id=self.link.id)), 1)
        self.assertEqual(self.url_open("/gz/termos/painel/pdf/%s" % self.t_fora.id,
                                       allow_redirects=False).status_code, 404)
