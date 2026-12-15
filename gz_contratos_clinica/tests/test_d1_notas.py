# -*- coding: utf-8 -*-
"""FD1 (entrega 1710d, 17/10/2026) — o lado da página (`gz_contratos_clinica`): a faixa do
gargalo, o ícone e o painel "Notas e histórico" da aba dos parados, as rotas novas
(`/gz/termos/painel/notas/<ref>`, `/gz/termos/painel/whatsapp/lead/<id>`), o registro e os tetos.

Quem sabe o que é pedido, lead e chatter é o autoatendimento (`gz_clinica_adesao`, testado com o
CRM de verdade em `tests/test_d1_parados_crm.py`); aqui os ganchos de `gz.termo.link` são
SIMULADOS — o teste é do contrato da página: referência tipada conferida (`^[pl][0-9]{1,9}$`),
sessão revalidada, página neutra (404) + "Recusado" para o que o gancho não dá, CSRF no POST, HTML
escapado, cabeçalhos privados, o teto próprio das notas (300/h) e o das ações (60/h).

Cada teste falha em `entrega-1710c` (as rotas, os ganchos, a faixa e o painel não existiam).

FD2 (auditorias da `d1`): os `test_d2_*` falham na tag `d1` — o POST que não grava é uma leitura
(teto das notas e `viu_notas`, D1-1), o caso que andou e saiu da lista ainda recebe a anotação sem o
histórico (D1-M1c), o motivo da recusa no cabeçalho (D1-M2b) e "Buscar" procura em todos os
estágios (D1-B3).

FD2b: os `test_d2b_*` falham na tag `d2` — o formulário do painel leva a assinatura da linha (HMAC
do servidor, 24 h) e todo POST exige a desta linha, deste link e deste endereço.
"""
import re
import secrets
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from odoo import Command, fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_contratos_clinica.models import termo_link
from odoo.addons.gz_contratos_clinica.models.termo_link import GzTermoLink
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .assinatura_linha import VALIDADE_SEGUNDOS, agora_epoch, assinar_linha
from .test_pagina_multiunidade import NAVEGADOR, _Cenario

LIVRE = {"pode": True, "motivo": ""}
SCRIPT = "<script>alert(1)</script>"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD1NotasPagina(HttpCase, _Cenario):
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
                            ("_gz_parados_pagina", self._pagina_falsa),
                            ("_gz_parados_notas", self._notas_falsas),
                            ("_gz_parados_anotar", self._anotar_falso),
                            ("_gz_parados_whatsapp_lead", self._whatsapp_lead_falso)):
            simulacao = patch.object(Link, nome, valor)
            simulacao.start()
            self.addCleanup(simulacao.stop)
        self.registro = self.emp_a.partner_id
        self.link = self._entrar(self.emp_a | self.emp_b, "Kamila — recepção")

    # ── os ganchos simulados (o contrato de `gz.termo.link`; métodos do TESTE, presos à classe do
    # link por `patch.object` — como na FC6, sem o `self` do link) ──────────────────
    def _linhas(self):
        return [
            {"id": 9101, "ref": "p9101", "lead": False, "entrada": "08/10/2026 13:34",
             "unidade": "Unidade A", "titular": "Eduardo Medeiros Silveira",
             "primeiro_nome": "Eduardo", "pedido": "AUT/2026/09101", "tipo": "Pedido de inclusão",
             "dependentes": ["Raquel Nicoski Damasio"], "mais": 0,
             "movimentacao": "17/10/2026 09:30", "situacao": "termo_recusado",
             "situacao_rotulo": "Termo recusado",
             "estagio": {"id": 3, "nome": "Assinatura Contrato", "cor": 8,
                         "dias": "há 9 dias neste estágio", "detalhe": "Termo recusado"},
             "reenviar": LIVRE, "sem_reenvio": False, "whatsapp": LIVRE, "optout": False,
             "anotacoes": 2},
            {"id": 7001, "ref": "l7001", "lead": True,
             "lead_nome": "Contado do Site - INCLUIR DEPENDENTE", "entrada": "05/10/2026 10:00",
             "unidade": self.emp_b.name, "titular": "Joana Prado", "primeiro_nome": "Joana",
             "pedido": "", "tipo": "Lead do CRM", "dependentes": [], "mais": 0,
             "movimentacao": "05/10/2026 10:00", "situacao": "lead", "situacao_rotulo": "Novo Lead",
             "estagio": {"id": 1, "nome": "Novo Lead", "cor": 11,
                         "dias": "há 12 dias neste estágio", "detalhe": ""},
             "reenviar": {"pode": False, "motivo": ""}, "sem_reenvio": True, "whatsapp": LIVRE,
             "optout": False, "anotacoes": 0},
        ]

    def _pagina_falsa(self, busca=None, de=None, ate=None, pagina=1, por_pagina=50, unidade=None,
                      estagio=None):
        self.chamadas.append(("pagina", estagio))
        faixa = [{"id": 1, "nome": "Novo Lead", "cor": 11, "total": 1},
                 {"id": 5, "nome": "Autoatendimento: celular confirmado", "cor": 0, "total": 0},
                 {"id": 3, "nome": "Assinatura Contrato", "cor": 8, "total": 1}]
        valido = estagio if estagio in (1, 5, 3) else 0
        return {"linhas": self._linhas() if por_pagina else [], "total": 2, "total_geral": 5,
                "tem_mais": False, "cpf": False, "pagina": 1, "estagios": faixa,
                "estagio": valido}

    def _notas_falsas(self, ref):
        self.chamadas.append(("notas", ref))
        linha = {linha["ref"]: linha for linha in self._linhas()}.get(ref)
        if not linha:
            return None
        return {"linha": linha, "notas_crm": "Cliente pediu retorno <b>à tarde</b>.",
                "historico": [
                    {"quando": "17/10/2026 14:05", "quem": "Kamila (página de termos)",
                     "tipo": "Anotação", "classe": "anotacao",
                     "texto": "%s vai mandar os documentos" % SCRIPT, "origem": "CRM"},
                    {"quando": "16/10/2026 08:00", "quem": "Sistema", "tipo": "Estágio",
                     "classe": "estagio", "texto": "Estágio: Novo Lead → Assinatura Contrato",
                     "origem": "CRM"}],
                "mais": 3, "registro": self.registro, "empresa": self.emp_a,
                "referencia": "AUT/2026/09101" if ref == "p9101" else "Lead 7001 · Contado",
                "motivo_recusa": "Desisti <b>foi engano</b>" if ref == "p9101" else ""}

    def _anotar_falso(self, ref, texto):
        self.chamadas.append(("anotar", ref, texto))
        if ref == "p9102":
            # FD2 (D1-M1): o caso das unidades do link que andou e saiu da lista (ler: 404).
            base = {"registro": self.registro, "empresa": self.emp_a,
                    "referencia": "AUT/2026/09102", "saiu": True}
            if not texto.strip():
                return dict(base, ok=False, mensagem="Escreva a anotação antes de salvar.")
            return dict(base, ok=True, mensagem="Anotação salva. Este caso andou e saiu da lista.")
        if ref not in ("p9101", "l7001"):
            return None
        base = {"registro": self.registro, "empresa": self.emp_a, "referencia": "AUT/2026/09101"}
        if not texto.strip():
            return dict(base, ok=False, mensagem="Escreva a anotação antes de salvar.")
        return dict(base, ok=True, mensagem="Anotação salva no CRM.")

    def _whatsapp_lead_falso(self, lead_id):
        self.chamadas.append(("whatsapp_lead", lead_id))
        if lead_id != 7001:
            return None
        return {"url": "https://wa.me/5548996972759?text=Ol%C3%A1%20Joana", "registro": self.registro,
                "empresa": self.emp_b, "referencia": "Lead 7001 · Contado do Site"}

    # ── auxiliares ──────────────────────────────────────────────────────
    def _entrar(self, empresas, nome):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        resposta = self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return link

    def _parados(self, **params):
        return self.url_open("/gz/termos/painel", params=dict(params, aba="parados"),
                             allow_redirects=False)

    def _csrf(self):
        return re.search(r'name="csrf_token" value="([^"]+)"', self._parados().text).group(1)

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
        """POST do formulário do painel. FD2b: com a assinatura da linha (a que o painel dela leva);
        `assinatura=False` manda sem, uma string manda aquela."""
        dados = {"csrf_token": csrf or self._csrf(), "texto": texto}
        if assinatura is None:
            assinatura = assinar_linha(self.link, ref)
        if assinatura:
            dados["assinatura"] = assinatura
        if fragmento:
            dados["fragmento"] = "1"
        return self.url_open("/gz/termos/painel/notas/%s" % ref, data=dados, allow_redirects=False)

    @staticmethod
    def _linha(html, ref):
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        return [parte.split("</tr>", 1)[0] for parte in corpo.split("<tr")[1:]
                if 'data-gz-notas="%s"' % ref in parte][0]

    # ── ganchos padrão ──────────────────────────────────────────────────
    def test_ganchos_padrao_e_sem_o_autoatendimento(self):
        self.assertIsNone(GzTermoLink._gz_parados_notas(self.link, "p1"))
        self.assertIsNone(GzTermoLink._gz_parados_anotar(self.link, "p1", "texto"))
        self.assertIsNone(GzTermoLink._gz_parados_whatsapp_lead(self.link, 1))
        padrao = GzTermoLink._gz_parados_pagina(self.link, estagio=3)
        self.assertEqual((padrao["estagios"], padrao["estagio"], padrao["total_geral"]), ([], 0, 0))
        neutro = self._neutro()
        csrf = self._csrf()
        with patch.object(type(self.env["gz.termo.link"]), "_gz_parados_disponivel",
                          lambda _registro: False):
            for resposta in (self._notas("p9101"), self._notas("p9101", fragmento=False),
                             self._anotar("p9101", "x", csrf=csrf),
                             self.url_open("/gz/termos/painel/whatsapp/lead/7001",
                                           allow_redirects=False)):
                self.assertEqual(resposta.status_code, 404)
                self.assertEqual(resposta.content, neutro)
        self.assertFalse([c for c in self.chamadas if c[0] != "pagina"],
                         "sem o autoatendimento, nenhum gancho novo é chamado")

    # ── A4 / B1: faixa, selo e ícone ─────────────────────────────────────
    def test_faixa_do_gargalo_selo_do_estagio_e_icone_das_notas(self):
        html = self._parados().text
        faixa = re.findall(r'<button([^>]*\bname="estagio"[^>]*)>(.*?)</button>', html, re.S)
        valores = [re.search(r'value="([^"]*)"', atributos).group(1) for atributos, _c in faixa]
        self.assertEqual(valores, ["todos", "1", "5", "3"], "Todos e o funil, na ordem do gancho")
        todos, novo, celular, assinatura = faixa
        self.assertIn('form="gz-filtros"', todos[0], "o mesmo formulário (POST) dos filtros")
        self.assertIn('aria-pressed="true"', todos[0])
        self.assertIn(">5<", todos[1], "Todos = o total geral")
        self.assertIn("gz-etapa-vazia", celular[0], "estágio com 0, esmaecido")
        self.assertIn("gz-cor-8", assinatura[0])
        self.assertRegex(html, r'Contratos parados\s*<span class="gz-contador">\s*5\s*</span>',
                         "o contador da aba é o total geral")
        self.assertIn("Mostrando 1–2 de 2", html, "a lista, o total filtrado")
        eduardo = self._linha(html, "p9101")
        self.assertIn('class="gz-situacao gz-estagio gz-cor-8"', eduardo)
        self.assertIn(">Assinatura Contrato<", eduardo)
        self.assertIn('<span class="gz-detalhe">Termo recusado</span>', eduardo)
        self.assertIn('<span class="gz-dias">há 9 dias neste estágio</span>', eduardo)
        self.assertIn('href="/gz/termos/painel/notas/p9101"', eduardo)
        self.assertIn('aria-label="Notas e histórico de Eduardo (2 anotações)"', eduardo)
        self.assertIn('title="Notas e histórico"', eduardo)
        self.assertIn("Reenviar link", eduardo)
        self.assertIn('href="/gz/termos/painel/whatsapp/9101"', eduardo, "a rota do pedido, igual")
        joana = self._linha(html, "l7001")
        self.assertIn("Lead do CRM · Contado do Site - INCLUIR DEPENDENTE", joana)
        self.assertNotIn("Reenviar link", joana, "lead: sem o botão nem o motivo")
        self.assertNotIn("gz-motivo", joana)
        self.assertIn('href="/gz/termos/painel/whatsapp/lead/7001"', joana)
        self.assertIn("Notas e histórico de Joana (0 anotações)", joana)
        self.assertIn('data-n="0"', joana)
        # O painel lateral (escondido) e o JS dele.
        self.assertRegex(html, r'<section class="gz-painel-caixa" role="dialog" aria-modal="true"\s*'
                               r'aria-labelledby="gz-painel-titulo"')
        script = html.split("<script>", 1)[1]
        for trecho in ('"?fragmento=1"', "FormData", '"Escape"', "gz-modal-aberto",
                       "este caso saiu da lista (andou no funil) ou a sessão terminou",
                       "localStorage", "gz-erro-envio", "data-gz-anterior",
                       "data-gz-proximo", "origem.focus()"):
            self.assertIn(trecho, script, trecho)
        # Os estilos: alvo de 40 px, painel de 480 px, faixa que rola dentro do cartão.
        self.assertRegex(html, r"\.gz-notas \{[^}]*min-width: 40px; min-height: 40px")
        self.assertRegex(html, r"\.gz-painel-caixa \{[^}]*width: 480px")
        self.assertRegex(html, r"\.gz-gargalo-trilha \{[^}]*overflow-x: auto")

    def test_estagio_da_faixa_chega_ao_gancho_so_em_digitos(self):
        csrf = self._csrf()

        def postar(**dados):
            self.chamadas.clear()
            resposta = self.url_open("/gz/termos/painel", data=dict(
                dados, csrf_token=csrf, aba_atual="parados"), allow_redirects=False)
            self.assertEqual(resposta.status_code, 200)
            return [c[1] for c in self.chamadas if c[0] == "pagina"][0], resposta.text

        self.assertEqual(postar(estagio="3")[0], 3)
        self.assertEqual(postar(estagio_atual="3")[0], 3, "o filtro que já valia continua")
        self.assertEqual(postar(estagio="1", estagio_atual="3")[0], 1, "o botão tocado vence")
        self.assertIsNone(postar(estagio="todos", estagio_atual="3")[0], "'Todos' limpa")
        for forjado in ("abc", "²", "3; DROP", "99999999999", "-3", " "):
            with self.subTest(estagio=forjado):
                self.assertIsNone(postar(estagio=forjado)[0])
        _valor, html = postar(estagio="3")
        self.assertRegex(html, r'name="estagio_atual" value="3"')
        marcado = re.search(r'<button([^>]*value="3"[^>]*)>', html).group(1)
        self.assertIn('aria-pressed="true"', marcado)
        self.assertIn("gz-etapa-ativa", marcado)

    # ── B7: a referência tipada ─────────────────────────────────────────
    def test_referencia_fora_do_formato_ou_que_o_gancho_nao_da_404(self):
        neutro = self._neutro()
        csrf = self._csrf()
        invalidas = ["x1", "p", "P12", "p0123456789", "l12a", "p-1", "pl1", "%C2%B2"]
        for ref in invalidas:
            with self.subTest(ref=ref):
                for resposta in (self._notas(ref), self._anotar(ref, "x", csrf=csrf)):
                    self.assertEqual(resposta.status_code, 404)
                    self.assertEqual(resposta.content, neutro)
        self.assertFalse([c for c in self.chamadas if c[0] in ("notas", "anotar")],
                         "fora do formato: o gancho nem é chamado")
        for resposta in (self._notas("p9999"), self._anotar("l9999", "x", csrf=csrf)):
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, neutro)
        self.assertIn(("notas", "p9999"), self.chamadas)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)),
                         2 * len(invalidas) + 2, "cada recusa no registro da sessão")
        self.assertFalse(self._logs(acao="viu_notas"))
        # Sem sessão: a neutra também.
        self.url_open("/gz/termos/sair")
        self.assertEqual(self._notas("p9101").content, neutro)

    # ── B2/B3: o painel ──────────────────────────────────────────────────
    def test_painel_em_fragmento_e_pagina_inteira_escapados(self):
        resposta = self._notas("p9101")
        self.assertEqual(resposta.status_code, 200)
        for cabecalho, esperado in (("Cache-Control", "no-store"), ("X-Robots-Tag", "noindex"),
                                    ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY")):
            self.assertIn(esperado, resposta.headers.get(cabecalho, ""), cabecalho)
        html = resposta.text
        self.assertNotIn("<html", html, "só o painel, para o JS")
        self.assertIn('<h2 id="gz-painel-titulo" tabindex="-1">Eduardo Medeiros Silveira</h2>', html)
        self.assertIn('data-gz-linha="p9101"', html)
        self.assertIn('data-gz-anotacoes="2"', html)
        self.assertIn("Pedido de inclusão AUT/2026/09101", html)
        self.assertIn("Raquel Nicoski Damasio", html)
        self.assertIn("Assinatura Contrato", html)
        self.assertIn("Reenviar link", html, "os botões da linha, com os mesmos estados")
        self.assertIn("Notas do CRM", html)
        self.assertIn("Cliente pediu retorno &lt;b&gt;à tarde&lt;/b&gt;.", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; vai mandar os documentos", html)
        self.assertNotIn(SCRIPT, html)
        self.assertIn("e mais 3 no Odoo", html)
        self.assertIn('action="/gz/termos/painel/notas/p9101"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertRegex(html, r'<textarea id="gz-nota-texto" name="texto"[^>]*\bmaxlength="1000"')
        self.assertRegex(html, r'<textarea id="gz-nota-texto"[^>]*\brequired="required"')
        self.assertIn('placeholder="Ex.: cliente vai enviar os documentos na segunda-feira"', html)
        self.assertIn("Salvar anotação", html)
        self.assertNotIn("data-gz-notas", html, "o painel não tem ícone (anterior/próximo é da lista)")
        log = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual(len(log), 1)
        self.assertEqual((log.res_model, log.res_id, log.company_id, log.referencia),
                         ("res.partner", self.registro.id, self.emp_a, "AUT/2026/09101"))
        # Sem JS: a página inteira, com o layout próprio e "Voltar à lista".
        pagina = self._notas("l7001", fragmento=False)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("<html", pagina.text)
        self.assertIn('<meta name="robots" content="noindex,nofollow"/>', pagina.text)
        self.assertIn('href="/gz/termos/painel?aba=parados"', pagina.text)
        self.assertIn("Voltar à lista", pagina.text)
        self.assertIn("Lead do CRM · Contado do Site - INCLUIR DEPENDENTE", pagina.text)
        self.assertNotIn("Reenviar link", pagina.text.split("<main", 1)[1], "lead: sem reenvio")
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), 2)

    # ── B5: gravar ───────────────────────────────────────────────────────
    def test_anotacao_por_post_com_csrf(self):
        sem_csrf = self.url_open("/gz/termos/painel/notas/p9101", data={"texto": "x"},
                                 allow_redirects=False)
        self.assertGreaterEqual(sem_csrf.status_code, 400)
        self.assertFalse([c for c in self.chamadas if c[0] == "anotar"])
        resposta = self._anotar("p9101", "Cliente vai enviar na segunda")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(("anotar", "p9101", "Cliente vai enviar na segunda"), self.chamadas)
        self.assertNotIn("<html", resposta.text, "com JS: o painel atualizado")
        self.assertRegex(resposta.text, r'<div role="status" class="gz-aviso gz-aviso-ok">'
                                        r'Anotação salva no CRM\.<')
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.res_model, log.company_id), (1, "res.partner", self.emp_a))
        self.assertFalse(self._logs(acao="viu_notas"), "devolver o painel não conta como abertura")
        erro = self._anotar("p9101", "  ")
        self.assertIn("gz-aviso-erro", erro.text)
        self.assertEqual(len(self._logs(acao="anotou")), 1, "sem gravar, sem registro de anotação")
        self.assertEqual(len(self._logs(acao="viu_notas")), 1,
                         "FD2 (D1-1): o painel devolvido sem gravar é uma leitura")
        sem_js = self._anotar("l7001", "Retorno na sexta", fragmento=False)
        self.assertIn("<html", sem_js.text)
        self.assertIn("Anotação salva no CRM.", sem_js.text)

    # ── B6: tetos e retenção ─────────────────────────────────────────────
    def test_tetos_registro_e_retencao(self):
        self.assertIn("anotou", termo_link.ATOS_COM_TETO)
        self.assertNotIn("viu_notas", termo_link.ATOS_COM_TETO)
        self.assertEqual(termo_link.NOTAS_POR_HORA, 300)
        self.assertEqual((termo_link.RETENCAO_MESES["anotou"], termo_link.RETENCAO_MESES["viu_notas"]),
                         (12, 12))
        acoes = dict(termo_link.ACOES_LOG)
        self.assertEqual((acoes["anotou"], acoes["viu_notas"]), ("Fez uma anotação", "Abriu as notas"))
        Log = self.env["gz.termo.link.log"].sudo()
        Log.create([{"acao": "whatsapp", "link_id": self.link.id} for _i in range(60)])
        self.assertEqual(self._notas("p9101").status_code, 200, "o teto das ações não barra a leitura")
        self.assertEqual(self._anotar("p9101", "x").status_code, 429, "gravar conta nas ações")
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(299)])
        excesso = self._notas("p9101")
        self.assertEqual(excesso.status_code, 429)
        self.assertIn("Limite de consultas às notas desta hora atingido", excesso.text)
        self.assertEqual(len(self._logs(acao="limite", link_id=self.link.id)), 2)
        # Retenção: 12 meses.
        velhos = Log.create([{"acao": acao, "link_id": self.link.id} for acao in ("anotou", "viu_notas")])
        novos = Log.create([{"acao": acao, "link_id": self.link.id} for acao in ("anotou", "viu_notas")])
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_termo_link_log SET create_date = %s WHERE id IN %s",
                            (fields.Datetime.now() - timedelta(days=380), tuple(velhos.ids)))
        self.env.cr.execute("UPDATE gz_termo_link_log SET create_date = %s WHERE id IN %s",
                            (fields.Datetime.now() - timedelta(days=330), tuple(novos.ids)))
        self.env.invalidate_all()
        Log._cron_expurgo()
        self.assertFalse(velhos.exists())
        self.assertEqual(len(novos.exists()), 2)

    # ── A8: a rota do WhatsApp do lead ───────────────────────────────────
    def test_whatsapp_do_lead_tem_rota_propria(self):
        resposta = self.url_open("/gz/termos/painel/whatsapp/lead/7001", allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertEqual(urlsplit(resposta.headers["Location"]).netloc, "wa.me")
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        log = self._logs(acao="whatsapp", link_id=self.link.id)
        self.assertEqual((log.referencia, log.company_id), ("Lead 7001 · Contado do Site", self.emp_b))
        neutro = self._neutro()
        outra = self.url_open("/gz/termos/painel/whatsapp/lead/7002", allow_redirects=False)
        self.assertEqual((outra.status_code, outra.content), (404, neutro))
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 1)
        self.opener.headers["User-Agent"] = "WhatsApp/2.24.12.78 A"
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/lead/7001",
                                       allow_redirects=False).status_code, 404)
        self.assertEqual(len(self._logs(acao="whatsapp", link_id=self.link.id)), 1)

    # ── FD2 (auditorias da d1) ───────────────────────────────────────────
    def test_d2_post_que_nao_grava_e_uma_leitura(self):
        """D1-1: o POST que NÃO grava devolve o histórico — é uma leitura como o GET: `viu_notas` e
        o teto próprio das notas (300/h); sem isto um link vazado lia tudo sem limite nem rastro."""
        vazio = self._anotar("p9101", "")
        self.assertEqual(vazio.status_code, 200)
        self.assertIn("gz-aviso-erro", vazio.text)
        self.assertIn("vai mandar os documentos", vazio.text, "premissa: devolve o histórico")
        log = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual(len(log), 1, "a leitura pelo POST deixa rastro")
        self.assertEqual((log.res_model, log.res_id, log.company_id, log.referencia),
                         ("res.partner", self.registro.id, self.emp_a, "AUT/2026/09101"))
        self.env["gz.termo.link.log"].sudo().create(
            [{"acao": "viu_notas", "link_id": self.link.id} for _i in range(299)])
        for _vez in range(3):
            excesso = self._anotar("p9101", "   ")
            self.assertEqual(excesso.status_code, 429)
            self.assertIn("Limite de consultas às notas desta hora atingido", excesso.text)
            self.assertNotIn("vai mandar os documentos", excesso.text, "acima do teto, sem histórico")
        self.assertEqual(len(self._logs(acao="viu_notas", link_id=self.link.id)), 300)
        self.assertFalse(self._logs(acao="anotou"))
        # Gravar continua no teto das ações (a anotação fica no chatter e conta nas 60/h).
        gravou = self._anotar("p9101", "Retorno amanhã")
        self.assertEqual(gravou.status_code, 200)
        self.assertIn("Anotação salva no CRM.", gravou.text)
        self.assertEqual(len(self._logs(acao="anotou", link_id=self.link.id)), 1)

    def test_d2_caso_que_saiu_grava_sem_historico(self):
        """D1-M1c: o caso das unidades do link que andou e saiu da lista com o painel aberto — a
        anotação vale ("Anotação salva. Este caso andou e saiu da lista."), sem devolver o histórico
        nem os dados dele; ler continua 404."""
        resposta = self._anotar("p9102", "Assinou durante a ligação")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.text
        self.assertNotIn("<html", html, "com JS: só o painel")
        self.assertRegex(html, r'<div role="status" class="gz-aviso gz-aviso-ok">Anotação salva\. '
                               r'Este caso andou e saiu da lista\.<')
        self.assertIn('<h2 id="gz-painel-titulo" tabindex="-1">Este caso saiu da lista</h2>', html)
        self.assertIn('data-gz-linha="p9102"', html)
        self.assertIn('data-gz-saiu="1"', html)
        self.assertIn('action="/gz/termos/painel/notas/p9102"', html, "a caixa continua")
        for proibido in ("Notas do CRM", 'class="gz-h ', "Eduardo", "Reenviar link", "Raquel",
                         "AUT/2026/09102", "data-gz-anotacoes"):
            self.assertNotIn(proibido, html, proibido)
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual((len(log), log.referencia), (1, "AUT/2026/09102"))
        self.assertNotIn(("notas", "p9102"), self.chamadas, "o histórico dele nem é pedido")
        # Não gravou (vazio): o aviso e a caixa, sem histórico nem registro de leitura.
        vazio = self._anotar("p9102", "  ")
        self.assertEqual(vazio.status_code, 200)
        self.assertIn("gz-aviso-erro", vazio.text)
        self.assertNotIn('class="gz-h ', vazio.text)
        self.assertFalse(self._logs(acao="viu_notas"))
        self.assertEqual(len(self._logs(acao="anotou", link_id=self.link.id)), 1)
        # Sem JS: a página inteira com "Voltar à lista".
        pagina = self._anotar("p9102", "De novo", fragmento=False)
        self.assertIn("<html", pagina.text)
        self.assertIn("Anotação salva. Este caso andou e saiu da lista.", pagina.text)
        self.assertIn('href="/gz/termos/painel?aba=parados"', pagina.text)
        # Ler o caso que saiu: a neutra.
        self.assertEqual(self._notas("p9102").content, self._neutro())

    def test_d2_motivo_da_recusa_no_cabecalho_escapado(self):
        """D1-M2b: o motivo que o titular digitou, no cabeçalho do painel, escapado."""
        html = self._notas("p9101").text
        self.assertIn('<p class="gz-motivo-recusa"><strong>Motivo da recusa:</strong> '
                      'Desisti &lt;b&gt;foi engano&lt;/b&gt;</p>', html)
        self.assertLess(html.index("gz-motivo-recusa"), html.index("gz-ficha-contexto"),
                        "no cabeçalho, antes do contexto")
        self.assertNotIn("Motivo da recusa", self._notas("l7001").text, "sem recusa, sem a linha")

    def test_d2_buscar_procura_em_todos_os_estagios(self):
        """D1-B3: "Buscar" (o botão; Enter na caixa usa o mesmo, o primeiro do formulário) zera o
        filtro da faixa; a mensagem de vazio com o estágio valendo diz onde procurou."""
        csrf = self._csrf()

        def postar(**dados):
            self.chamadas.clear()
            resposta = self.url_open("/gz/termos/painel", data=dict(
                dados, csrf_token=csrf, aba_atual="parados"), allow_redirects=False)
            self.assertEqual(resposta.status_code, 200)
            return [c[1] for c in self.chamadas if c[0] == "pagina"][0]

        html = self._parados().text
        self.assertIn('<button type="submit" name="buscar" value="1" class="gz-botao">Buscar</button>',
                      html)
        self.assertLess(html.index('name="buscar"'), html.index('name="estagio"'),
                        "o botão padrão do formulário (Enter) é o Buscar")
        self.assertIsNone(postar(estagio_atual="3", q="Eduardo", buscar="1"), "Buscar zera")
        self.assertEqual(postar(estagio_atual="3", q="Eduardo", periodo="30"), 3,
                         "trocar o período mantém o estágio")
        self.assertEqual(postar(estagio="1", estagio_atual="3", q="Eduardo"), 1,
                         "o botão da faixa tocado com a busca valendo filtra")
        Link = type(self.env["gz.termo.link"])
        with patch.object(Link, "_gz_parados_pagina",
                          lambda _r, **kw: dict(self._pagina_falsa(**kw), linhas=[], total=0)):
            vazio = self.url_open("/gz/termos/painel", data={
                "csrf_token": csrf, "aba_atual": "parados", "estagio": "3", "q": "Eduardo"},
                allow_redirects=False).text
        self.assertIn("Nada encontrado para “Eduardo” em “Assinatura Contrato”. Toque em “Todos” "
                      "para procurar em todos os estágios.", vazio)

    # ── FD2b: a assinatura da linha ──────────────────────────────────────
    @staticmethod
    def _assinatura_do_html(html):
        achado = re.search(r'<input type="hidden" name="assinatura" value="([^"]*)"/>', html)
        return achado.group(1) if achado else None

    def test_d2b_painel_leva_a_assinatura_da_linha(self):
        """O formulário do painel (fragmento e página sem JS) leva a assinatura daquela linha: HMAC
        do servidor sobre (link, impressão atual, ref, carimbo)."""
        for ref, fragmento in (("p9101", True), ("l7001", False)):
            with self.subTest(ref=ref):
                html = self._notas(ref, fragmento=fragmento).text
                assinatura = self._assinatura_do_html(html)
                self.assertRegex(assinatura or "", r"^\d{9,12}\.[0-9a-f]{64}$")
                carimbo = int(assinatura.split(".")[0])
                self.assertLessEqual(abs(carimbo - agora_epoch()), 60)
                self.assertEqual(assinatura, assinar_linha(self.link, ref, carimbo))
        # O POST que devolve o painel (não gravou) também leva uma.
        devolvida = self._assinatura_do_html(self._anotar("p9101", "  ").text)
        self.assertEqual(devolvida, assinar_linha(self.link, "p9101", int(devolvida.split(".")[0])))

    def test_d2b_post_exige_a_assinatura_da_linha(self):
        """Ausente, vazia, malformada, de outra ref, de outro link, de outro endereço, vencida ou do
        futuro: a página neutra e o "Recusado" — o gancho nem é chamado (igual à ref que não
        existe). Válida (até 24 h): grava."""
        neutro = self._neutro()
        csrf = self._csrf()
        agora = agora_epoch()
        outro = self.env["gz.termo.link"].create({"name": "Outro link",
                                                  "company_ids": [Command.set((self.emp_a | self.emp_b).ids)]})
        outro.action_gerar()
        valida = assinar_linha(self.link, "p9101", agora)
        ruins = {
            "ausente": False, "vazia": "", "malformada": "abc", "so_carimbo": "%s." % agora,
            "carimbo_enorme": "9" * 20 + ".00", "hex_trocado": valida[:-1] + ("1" if valida.endswith("0") else "0"),
            "outra_ref": assinar_linha(self.link, "l7001"),
            "outro_link": assinar_linha(outro, "p9101"),
            "outro_endereco": assinar_linha(self.link, "p9101", impressao="0" * 64),
            "vencida": assinar_linha(self.link, "p9101", agora - VALIDADE_SEGUNDOS - 5),
            "do_futuro": assinar_linha(self.link, "p9101", agora + 3600),
        }
        for nome, assinatura in ruins.items():
            with self.subTest(caso=nome):
                self.chamadas.clear()
                resposta = self._anotar("p9101", "Retorno amanhã", csrf=csrf, assinatura=assinatura)
                self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
                self.assertFalse([c for c in self.chamadas if c[0] == "anotar"], "o gancho nem é chamado")
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), len(ruins))
        self.assertFalse(self._logs(acao="anotou"))
        # Válida — também perto do fim das 24 h.
        for carimbo in (None, agora - VALIDADE_SEGUNDOS + 120):
            self.chamadas.clear()
            resposta = self._anotar("p9101", "Retorno amanhã", csrf=csrf,
                                    assinatura=assinar_linha(self.link, "p9101", carimbo))
            self.assertEqual(resposta.status_code, 200)
            self.assertIn(("anotar", "p9101", "Retorno amanhã"), self.chamadas)
        self.assertEqual(len(self._logs(acao="anotou", link_id=self.link.id)), 2)

    def test_d2b_endereco_trocado_invalida_a_assinatura(self):
        antiga = self._assinatura_do_html(self._notas("p9101").text)
        url = self.link.action_gerar()["context"]["default_url"]
        self.assertEqual(self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                       allow_redirects=False).status_code, 303)
        self.chamadas.clear()
        resposta = self._anotar("p9101", "Com a assinatura do endereço antigo", assinatura=antiga)
        self.assertEqual((resposta.status_code, resposta.content), (404, self._neutro()))
        self.assertFalse([c for c in self.chamadas if c[0] == "anotar"])
        nova = self._assinatura_do_html(self._notas("p9101").text)
        self.assertNotEqual(nova.split(".")[1], antiga.split(".")[1])
        self.assertEqual(self._anotar("p9101", "Com a nova", assinatura=nova).status_code, 200)

    def test_d2b_caso_que_saiu_devolve_a_mesma_assinatura(self):
        """O caso que andou não ganha assinatura nova: a caixa devolve a que chegou."""
        assinatura = assinar_linha(self.link, "p9102", agora_epoch() - 3600)
        resposta = self._anotar("p9102", "Assinou durante a ligação", assinatura=assinatura)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Anotação salva. Este caso andou e saiu da lista.", resposta.text)
        self.assertEqual(self._assinatura_do_html(resposta.text), assinatura)

    # ── FD2c (reauditoria da d3) ─────────────────────────────────────────
    def test_d2c_rascunho_em_localstorage_por_link_e_linha(self):
        """D3-B1: o rascunho vale noutra aba (o link aberto de novo pelo WhatsApp): `localStorage`
        por (link, linha), 24 h, apagado ao salvar, com try/catch; o recado do 404 diz o que fazer."""
        html = self._parados().text
        self.assertRegex(html, r'<div id="gz-painel" class="gz-painel" hidden="hidden"\s+'
                               r'data-gz-link="%s">' % self.link.id)
        script = html.split("<script>", 1)[1]
        self.assertNotIn("sessionStorage", script)
        for trecho in ('var RASCUNHO_PREFIXO = "gz-nota-";', "var RASCUNHO_VALIDADE = 24 * 3600 * 1000;",
                       'RASCUNHO_PREFIXO + linkDoPainel + "-" + ref', "window.localStorage.setItem",
                       "JSON.stringify({t: Date.now(), v: texto})", "limparRascunhosVencidos();",
                       "Abra o link de novo (pode ser noutra aba): o texto fica guardado neste navegador "
                       "por 24 horas."):
            self.assertIn(trecho, script, trecho)
