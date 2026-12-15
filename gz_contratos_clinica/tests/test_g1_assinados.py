# -*- coding: utf-8 -*-
"""FG1 (entrega 1910b, 19/10/2026) — o lado da página (`gz_contratos_clinica`): o WhatsApp e o ícone
das Notas na aba "Contratos assinados", ao lado do "Baixar PDF", como na aba dos parados.

Pedido do dono: "Naquele link onde aparecem os termos, na parte de termos assinados, junto com o
botão de 'baixar', preciso também de um botão de WhatsApp e notas. Semelhante ao que temos na aba de
'Contratos parados'."

Quem sabe o número, o texto da unidade e o chatter é o autoatendimento (`gz_clinica_adesao`,
testado de verdade em `tests/test_g1_assinados.py` de lá); aqui os ganchos `_gz_assinados_*` são
SIMULADOS — o teste é do contrato da página: botões só com o gancho (sem o autoatendimento, a coluna
de sempre), referência tipada `t<id>` conferida, só o termo da aba daquele link, a página neutra
(404) + "Recusado" para o resto, a assinatura da linha (HMAC, 24 h) e o CSRF no POST, HTML escapado,
o número nunca no HTML, os registros com o termo e os tetos. Download, hash e verificação iguais.

Cada teste falha em `f1` (os ganchos, a rota do WhatsApp do termo e a referência `t<id>` não
existiam).
"""
import re
import secrets
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo import Command
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_contratos_clinica.models.termo_link import GzTermoLink
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .assinatura_linha import assinar_linha
from .test_pagina_multiunidade import NAVEGADOR, _Cenario

LIVRE = {"pode": True, "motivo": ""}
FIXO = "Telefone fixo, sem WhatsApp: ligue para a família."
SCRIPT = "<script>alert(1)</script>"
NUMERO = "5548999887766"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fg1")
class TestG1AssinadosPagina(HttpCase, _Cenario):
    """O contrato da página com o autoatendimento, com os ganchos simulados."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.chamadas = []
        Link = type(self.env["gz.termo.link"])
        for nome, valor in (("_gz_parados_disponivel", lambda _registro: True),
                            ("_gz_assinados_acoes", self._acoes_falsas),
                            ("_gz_assinados_whatsapp", self._whatsapp_falso),
                            ("_gz_assinados_notas", self._notas_falsas),
                            ("_gz_assinados_anotar", self._anotar_falso),
                            ("_gz_parados_notas", self._parados_notas_falsas)):
            simulacao = patch.object(Link, nome, valor)
            simulacao.start()
            self.addCleanup(simulacao.stop)
        # O link vê A e B; a C fica fora (t_c, t_todas_c).
        self.link = self._entrar(self.emp_a | self.emp_b, "Kamila — recepção G1")

    # ── os ganchos simulados (métodos do TESTE presos à classe do link: sem o `self` do link) ──
    def _acoes_falsas(self, contratos):
        self.chamadas.append(("acoes", set(contratos.ids)))
        acoes = {
            self.t_a.id: {"ref": "t%s" % self.t_a.id, "primeiro_nome": "Alice", "whatsapp": LIVRE,
                          "optout": False, "anotacoes": 2},
            self.t_b.id: {"ref": "t%s" % self.t_b.id, "primeiro_nome": "Bruno",
                          "whatsapp": {"pode": False, "motivo": FIXO}, "optout": False,
                          "anotacoes": 0},
            self.t_todas_a.id: {"ref": "t%s" % self.t_todas_a.id, "primeiro_nome": "Tadeu",
                                "whatsapp": LIVRE, "optout": True, "anotacoes": 1},
        }
        return {chave: valor for chave, valor in acoes.items() if chave in contratos.ids}

    def _whatsapp_falso(self, contrato_id):
        self.chamadas.append(("whatsapp", contrato_id))
        if contrato_id != self.t_a.id:
            return None
        return {"url": "https://wa.me/%s?text=Ol%%C3%%A1%%20Alice" % NUMERO, "contrato": self.t_a,
                "registro": self.t_a, "empresa": self.emp_a, "referencia": self.t_a.name}

    def _notas_falsas(self, ref):
        self.chamadas.append(("notas", ref))
        contrato = {"t%s" % self.t_a.id: self.t_a, "t%s" % self.t_b.id: self.t_b}.get(ref)
        if not contrato:
            return None
        return {"contrato": contrato, "notas_crm": "Cliente pediu retorno <b>à tarde</b>.",
                "sem_crm": contrato == self.t_b,
                "historico": [
                    {"quando": "19/10/2026 14:05", "quem": "Kamila (página de termos)",
                     "tipo": "Anotação", "classe": "anotacao",
                     "texto": "%s vai trazer a carteirinha" % SCRIPT, "origem": "Termo"},
                    {"quando": "18/10/2026 08:00", "quem": "", "tipo": "Registro",
                     "classe": "registro", "texto": "Termo assinado", "origem": "Pedido"}],
                "mais": 0, "registro": contrato, "empresa": self.emp_a, "referencia": contrato.name,
                "motivo_recusa": ""}

    def _anotar_falso(self, ref, texto):
        self.chamadas.append(("anotar", ref, texto))
        if ref not in ("t%s" % self.t_a.id, "t%s" % self.t_b.id):
            return None
        base = {"contrato": self.t_a, "registro": self.t_a, "empresa": self.emp_a,
                "referencia": self.t_a.name}
        if not texto.strip():
            return dict(base, ok=False, mensagem="Escreva a anotação antes de salvar.")
        return dict(base, ok=True, mensagem="Anotação salva no termo.")

    def _parados_notas_falsas(self, ref):
        self.chamadas.append(("parados_notas", ref))
        return None

    # ── auxiliares ──────────────────────────────────────────────────────
    def _entrar(self, empresas, nome):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        resposta = self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return link

    def _assinados(self, **params):
        return self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)

    def _csrf(self):
        return re.search(r'name="csrf_token" value="([^"]+)"', self._assinados().text).group(1)

    def _neutro(self):
        resposta = self.url_open("/gz/termos/%s" % secrets.token_urlsafe(32), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    def _notas(self, ref, fragmento=True):
        return self.url_open("/gz/termos/painel/notas/%s" % ref,
                             params={"fragmento": "1"} if fragmento else None,
                             allow_redirects=False)

    def _anotar(self, ref, texto, fragmento=True, csrf=None, assinatura=None):
        dados = {"csrf_token": csrf or self._csrf(), "texto": texto}
        if assinatura is None:
            assinatura = assinar_linha(self.link, ref)
        if assinatura:
            dados["assinatura"] = assinatura
        if fragmento:
            dados["fragmento"] = "1"
        return self.url_open("/gz/termos/painel/notas/%s" % ref, data=dados, allow_redirects=False)

    @staticmethod
    def _linha(html, contrato):
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        linhas = [parte.split("</tr>", 1)[0] for parte in corpo.split("<tr")[1:]
                  if "/gz/termos/painel/pdf/%s\"" % contrato.id in parte]
        assert len(linhas) == 1, "o termo %s aparece %s vez(es)" % (contrato.name, len(linhas))
        return linhas[0]

    def _ref(self, contrato):
        return "t%s" % contrato.id

    # ── decisão 1: os ganchos padrão e a página sem o autoatendimento ───
    def test_ganchos_padrao_e_sem_o_autoatendimento(self):
        self.assertEqual(GzTermoLink._gz_assinados_acoes(self.link, self.t_a), {})
        self.assertIsNone(GzTermoLink._gz_assinados_whatsapp(self.link, self.t_a.id))
        self.assertIsNone(GzTermoLink._gz_assinados_notas(self.link, self._ref(self.t_a)))
        self.assertIsNone(GzTermoLink._gz_assinados_anotar(self.link, self._ref(self.t_a), "x"))
        # O termo da aba: o domínio de sempre, de todas as unidades do link.
        self.assertEqual(self.link._gz_termo_da_aba(self.t_a.id), self.t_a)
        self.assertEqual(self.link._gz_termo_da_aba(self.t_todas_a.id), self.t_todas_a)
        for fora in (self.t_c.id, self.t_todas_c.id, 0, -1, "%s" % self.t_a.id, True, None):
            self.assertFalse(self.link._gz_termo_da_aba(fora), fora)
        neutro = self._neutro()
        csrf = self._csrf()
        self.chamadas.clear()
        with patch.object(type(self.env["gz.termo.link"]), "_gz_parados_disponivel",
                          lambda _registro: False):
            html = self._assinados().text
            self.assertNotIn("whatsapp/termo", html)
            self.assertNotIn("data-gz-notas", html.split("<tbody>", 1)[1].split("</tbody>", 1)[0])
            self.assertNotIn('id="gz-painel"', html, "sem os botões, sem o painel")
            self.assertRegex(html, r'<td class="gz-acao">\s*<a class="gz-botao gz-baixar"[^>]*'
                                   r'href="/gz/termos/painel/pdf/%s"[^>]*>Baixar PDF</a>\s*</td>'
                             % self.t_a.id, "a coluna de sempre: só o Baixar PDF")
            self.assertIn('<span class="gz-so-leitor">Baixar</span>', html)
            for resposta in (self.url_open("/gz/termos/painel/whatsapp/termo/%s" % self.t_a.id,
                                           allow_redirects=False),
                             self._notas(self._ref(self.t_a)),
                             self._notas(self._ref(self.t_a), fragmento=False),
                             self._anotar(self._ref(self.t_a), "x", csrf=csrf)):
                self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
        self.assertFalse(self.chamadas, "sem o autoatendimento, nenhum gancho novo é chamado")

    # ── decisões 1, 2, 3, 5 e 6: os botões na aba dos assinados ─────────
    def test_botoes_whatsapp_e_notas_ao_lado_do_baixar(self):
        html = self._assinados().text
        listados = {self.t_a.id, self.t_a_nasceu_b.id, self.t_b.id, self.t_todas_a.id}
        self.assertIn(("acoes", listados), self.chamadas, "um pedido só, com os termos da página")
        self.assertIn('<th scope="col" class="gz-col-acoes">Ações</th>', html)
        alice = self._linha(html, self.t_a)
        self.assertIn('class="gz-acao gz-acao-parado"', alice)
        self.assertRegex(alice, r'<a class="gz-botao gz-baixar"[^>]*href="/gz/termos/painel/pdf/%s"'
                                r'[^>]*>Baixar PDF</a>' % self.t_a.id)
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_a.id, alice)
        self.assertIn('href="/gz/termos/painel/notas/t%s"' % self.t_a.id, alice)
        self.assertIn('data-gz-notas="t%s"' % self.t_a.id, alice)
        self.assertIn('aria-label="Notas e histórico de Alice (2 anotações)"', alice)
        self.assertIn('title="Notas e histórico"', alice)
        self.assertIn('<span class="gz-notas-n" data-n="2">2</span>', alice, "o contador")
        self.assertLess(alice.index("Baixar PDF"), alice.index("WhatsApp"),
                        "o WhatsApp e as notas ao lado do Baixar PDF")
        self.assertNotIn("Reenviar link", alice)
        self.assertNotIn("gz-selo-sair", alice)
        bruno = self._linha(html, self.t_b)
        self.assertIn('<button type="button" class="gz-botao" disabled="disabled" title="%s">'
                      'WhatsApp</button>' % FIXO, bruno, "fixo: desabilitado, com o motivo")
        self.assertIn('<span class="gz-motivo">%s</span>' % FIXO, bruno)
        self.assertNotIn("whatsapp/termo", bruno)
        self.assertIn("Notas e histórico de Bruno (0 anotações)", bruno)
        tadeu = self._linha(html, self.t_todas_a)
        self.assertIn("Pediu para sair do WhatsApp", tadeu)
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_todas_a.id, tadeu,
                      "opt-out: o selo, e o botão manual continua")
        # O termo que o gancho não deu (t_a_nasceu_b): a coluna de sempre.
        sem = self._linha(html, self.t_a_nasceu_b)
        self.assertIn('<td class="gz-acao">', sem)
        self.assertNotIn("WhatsApp", sem)
        # Decisão 6: download, hash e verificação iguais; nada de número no HTML.
        for contrato in (self.t_a, self.t_b):
            linha = self._linha(html, contrato)
            pedido = contrato.request_id
            self.assertIn('data-gz-copiar="%s"' % pedido.documento_assinado_hash, linha)
            self.assertIn('href="/gz/verificar/%s"' % pedido.codigo_verificacao, linha)
        self.assertNotIn(NUMERO, html)
        self.assertNotIn("wa.me", html)
        # O painel lateral (escondido), o JS e a explicação.
        self.assertRegex(html, r'<div id="gz-painel" class="gz-painel" hidden="hidden"')
        self.assertIn('"?fragmento=1"', html.split("<script>", 1)[1])
        self.assertIn('"WhatsApp" abre a conversa com o titular', html)

    def test_aba_dos_parados_continua_com_as_rotas_de_la(self):
        """A referência `p`/`l` continua indo para os ganchos dos parados; `t` para os novos."""
        self._notas("p%s" % self.t_a.id)
        self.assertIn(("parados_notas", "p%s" % self.t_a.id), self.chamadas)
        self._notas(self._ref(self.t_a))
        self.assertIn(("notas", self._ref(self.t_a)), self.chamadas)
        self.assertNotIn(("parados_notas", self._ref(self.t_a)), self.chamadas)

    # ── decisão 3: a rota do WhatsApp do termo ──────────────────────────
    def test_whatsapp_do_termo_rota_propria_e_registro(self):
        resposta = self.url_open("/gz/termos/painel/whatsapp/termo/%s" % self.t_a.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual((destino.netloc, destino.path), ("wa.me", "/%s" % NUMERO))
        self.assertEqual(parse_qs(destino.query)["text"], ["Olá Alice"])
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        log = self._logs(acao="whatsapp", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.res_model, log.res_id, log.referencia,
                          log.company_id),
                         (1, self.t_a, "gz.contrato", self.t_a.id, self.t_a.name, self.emp_a))
        neutro = self._neutro()
        for outro in (self.t_b.id, self.t_c.id, 999999999):
            recusa = self.url_open("/gz/termos/painel/whatsapp/termo/%s" % outro,
                                   allow_redirects=False)
            self.assertEqual((recusa.status_code, recusa.content), (404, neutro), outro)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 3)
        # Robô de pré-visualização: neutro, sem consultar nem registrar.
        self.opener.headers["User-Agent"] = "WhatsApp/2.24.12.78 A"
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/termo/%s" % self.t_a.id,
                                       allow_redirects=False).status_code, 404)
        self.assertEqual(len(self._logs(acao="whatsapp", link_id=self.link.id)), 1)
        self.opener.headers["User-Agent"] = NAVEGADOR
        # Teto das ações (60/h): o clique conta.
        self.env["gz.termo.link.log"].sudo().create(
            [{"acao": "baixou", "link_id": self.link.id} for _i in range(59)])
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/termo/%s" % self.t_a.id,
                                       allow_redirects=False).status_code, 429)

    # ── decisões 2 e 4: o painel do termo ───────────────────────────────
    def test_painel_do_termo_ref_tipada_escapado_e_registro(self):
        ref = self._ref(self.t_a)
        resposta = self._notas(ref)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        html = resposta.text
        self.assertNotIn("<html", html, "?fragmento=1: só o painel")
        self.assertIn('data-gz-linha="%s"' % ref, html)
        self.assertIn('id="gz-painel-titulo" tabindex="-1">Alice Unidade A<', html)
        self.assertIn('<span class="gz-situacao gz-situacao-aprovado">Aprovado</span>', html,
                      "a situação do termo, a da lista")
        self.assertIn("<dt>Termo</dt><dd>Adesão %s</dd>" % self.t_a.name, html)
        self.assertIn("<dt>Assinado em</dt>", html)
        self.assertIn('href="/gz/termos/painel/pdf/%s"' % self.t_a.id, html, "o Baixar PDF")
        self.assertIn('href="/gz/termos/painel/whatsapp/termo/%s"' % self.t_a.id, html)
        self.assertNotIn("data-gz-notas", html, "no painel, sem o ícone de novo")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; vai trazer a carteirinha", html)
        self.assertNotIn(SCRIPT, html)
        self.assertIn("Cliente pediu retorno &lt;b&gt;à tarde&lt;/b&gt;.", html)
        self.assertIn('<span class="gz-h-origem">Termo</span>', html)
        self.assertIn('name="assinatura" value="', html, "o formulário leva a assinatura da linha")
        self.assertTrue(self.link._gz_assinatura_valida(
            ref, re.search(r'name="assinatura" value="([^"]+)"', html).group(1)))
        log = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.res_model, log.referencia),
                         (1, self.t_a, "gz.contrato", self.t_a.name))
        # Termo do balcão (sem CRM): sem o bloco "Notas do CRM".
        balcao = self._notas(self._ref(self.t_b)).text
        self.assertNotIn("Notas do CRM", balcao)
        self.assertIn("Notas do CRM", html)
        # Sem JS: a página inteira, da aba dos assinados.
        inteira = self._notas(ref, fragmento=False).text
        self.assertIn("<html", inteira)
        self.assertIn('<p class="gz-sub">Contratos assinados</p>', inteira)
        self.assertIn('<a class="gz-ficha-voltar" href="/gz/termos/painel">‹ Voltar à lista</a>',
                      inteira)

    def test_ref_forjada_ou_de_outro_termo_404_e_negado(self):
        neutro = self._neutro()
        for ref in ("t", "t1x", "T%s" % self.t_a.id, "t%s0" % ("9" * 9), "x%s" % self.t_a.id,
                    "t-%s" % self.t_a.id, "t%s" % self.t_c.id, "t%s" % self.t_todas_c.id):
            resposta = self._notas(ref)
            self.assertEqual((resposta.status_code, resposta.content), (404, neutro), ref)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 8)
        chamadas = [c[1] for c in self.chamadas if c[0] == "notas"]
        self.assertEqual(chamadas, ["t%s" % self.t_c.id, "t%s" % self.t_todas_c.id],
                         "fora do formato, o gancho nem é chamado")
        self.assertFalse(self._logs(acao="viu_notas"))

    # ── decisão 4: gravar exige o HMAC do painel daquele termo ──────────
    def test_anotacao_no_termo_exige_assinatura_e_csrf(self):
        ref = self._ref(self.t_a)
        neutro = self._neutro()
        sem_csrf = self.url_open("/gz/termos/painel/notas/%s" % ref,
                                 data={"texto": "x", "assinatura": assinar_linha(self.link, ref)},
                                 allow_redirects=False)
        self.assertGreaterEqual(sem_csrf.status_code, 400)
        for assinatura in (False, "", "abc", assinar_linha(self.link, self._ref(self.t_b)),
                           assinar_linha(self.link, "p%s" % self.t_a.id),
                           assinar_linha(self.link, ref, impressao="0" * 64)):
            resposta = self._anotar(ref, "Vai trazer a carteirinha", assinatura=assinatura)
            self.assertEqual((resposta.status_code, resposta.content), (404, neutro), assinatura)
        self.assertFalse([c for c in self.chamadas if c[0] == "anotar"],
                         "sem a assinatura desta linha, o gancho nem é chamado")
        self.assertFalse(self._logs(acao="anotou"))
        resposta = self._anotar(ref, "Vai trazer a carteirinha %s" % SCRIPT)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(("anotar", ref, "Vai trazer a carteirinha %s" % SCRIPT), self.chamadas)
        self.assertRegex(resposta.text, r'class="gz-aviso gz-aviso-ok">Anotação salva no termo\.<')
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.contrato_id, log.referencia), (1, self.t_a, self.t_a.name))
        self.assertFalse(self._logs(acao="viu_notas"), "devolver o painel não conta como abertura")
        erro = self._anotar(ref, "   ")
        self.assertIn("gz-aviso-erro", erro.text)
        self.assertEqual(len(self._logs(acao="anotou")), 1)
        self.assertEqual(len(self._logs(acao="viu_notas", contrato_id=self.t_a.id)), 1,
                         "o POST que não grava é uma leitura (FD2, D1-1)")
        # Termo que o gancho não dá (fora da aba): 404, mesmo com a assinatura dele.
        fora = self._anotar(self._ref(self.t_c), "x")
        self.assertEqual((fora.status_code, fora.content), (404, neutro))

    def test_tetos_das_notas_e_das_acoes(self):
        Log = self.env["gz.termo.link.log"].sudo()
        ref = self._ref(self.t_a)
        Log.create([{"acao": "whatsapp", "link_id": self.link.id} for _i in range(60)])
        self.assertEqual(self._notas(ref).status_code, 200, "o teto das ações não barra a leitura")
        self.assertEqual(self._anotar(ref, "x").status_code, 429, "gravar conta nas ações")
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(299)])
        excesso = self._notas(ref)
        self.assertEqual(excesso.status_code, 429)
        self.assertIn("Limite de consultas às notas desta hora atingido", excesso.text)
