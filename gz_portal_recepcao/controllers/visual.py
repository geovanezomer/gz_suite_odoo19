# -*- coding: utf-8 -*-
"""Obra 0811 (L1b) — a CASCA do visual novo da Gestão de Contratos: o menu lateral em 4 grupos com os
contadores das filas (D-V1), o topo (D-V2), a barra de baixo do celular (D-V3) e o tema claro/escuro
gravado num cookie que o servidor lê (CD-V2). Na cadeia dos controladores da área (herda o último).

O que o layout recebe a mais de `_gz_valores` (as chaves de quem chama vencem — `setdefault`):
* `versao_estaticos` — o `?v=` do CSS/JS: SEMPRE a versão do manifesto. A ficha, o Corrigir e o
  Devolver passam a `versao` do PEDIDO (a versão vista) com o mesmo nome `versao` e sobrescreviam o
  `?v=` (achado do T0): o `<head>` usa só esta.
* `tela_ativa` — o item do menu com `aria-current` (derivado do endereço; quem quiser outro passa
  `tela_ativa=...`: o andamento do "Esperando" passa "esperando"). NÃO é `tela` (a tela Ligar já usa
  `tela` para o seu dicionário).
* `menu` — `Menu` (preguiçoso: as filas são contadas UMA vez, quando o layout pede; a gaveta e as
  respostas JSON não pagam a conta) ou None sem unidade escolhida e na escolha da unidade.
* `tema` ("claro" | "escuro" | None = o do sistema), `menu_recolhido`, `unidade_id`, `unidades_menu`
  ([{id, nome, atual}], só com mais de uma), `iniciais`, `volta` (o caminho para voltar depois de
  gravar a preferência sem JS), `aviso_tom` (o tom do aviso do topo: `AVISOS_TOM`, padrão "ok").

Rota nova: POST /recepcao/contratos/preferencias (pela porta, sem exigir unidade): `tema` (claro,
escuro, auto) e `menu` (aberto, recolhido) só da lista branca; grava os cookies `gz_rc_tema` e
`gz_rc_menu` (caminho da área, 1 ano, HttpOnly, SameSite=Lax, Secure no https) e volta (303) para
`volta` — só caminho da área (o `Referrer-Policy: no-referrer` da área não deixa usar o Referer); com
`fragmento=1` (o menu.js) responde JSON.
"""
import functools
import re
from urllib.parse import urlencode, urlsplit

from odoo import http
from odoo.http import request

from ..models.consultas import ABAS
from .area import AREA, AVISOS_TOM, VERSAO, porta
from .contato import GzRecepcaoContatoCtl

#: os cookies das preferências (o equipamento de QA usa o do tema). Valor só da lista branca.
COOKIE_TEMA = "gz_rc_tema"
COOKIE_MENU = "gz_rc_menu"
TEMAS = ("claro", "escuro", "auto")
MENUS = ("aberto", "recolhido")
UM_ANO = 365 * 24 * 3600
#: o tom do aviso do topo (classes .gz-toast-* da base); fora daqui, "ok"
TONS_DO_AVISO = ("ok", "info", "atencao", "alerta", "perigo")
#: o que NÃO volta no `volta` (o aviso de um ato apareceria de novo depois de trocar o tema)
FORA_DA_VOLTA = ("aviso", "ap", "zerada", "fragmento")
VOLTA_MAXIMA = 500

#: o menu (D-V1): (chave do grupo, nome, itens); item = (tela, rótulo, ícone, endereço, contador).
#: A ordem dos endereços é gancho: os dois últimos `a.gz-aba` são o relatório e a Auditoria
#: (test_fr11).
MENU = (
    ("hoje", "Hoje", (
        ("dia", "Meu dia", "inicio", AREA, None),
    )),
    ("filas", "Filas", (
        ("conferir", "Para conferir", "conferir", AREA + "?aba=conferir", "conferir"),
        ("esperando", "Esperando o associado", "relogio", AREA + "?aba=esperando", "esperando"),
        ("ligar", "Ligar", "telefone", AREA + "?aba=ligar", "ligar"),
        ("resolvidos", "Concluídos", "concluido", AREA + "?aba=resolvidos", None),
    )),
    ("contratos", "Contratos", (
        ("novo", "Contrato novo", "novo", AREA + "/contrato/novo", None),
        # OP (dono, 25/11): "Contrato de dependentes" = achar o contrato (baixar, enviar cópia);
        # "Alterar dependentes ou editar contrato" = a busca do topo → a ficha da família ("O que a
        # pessoa quer fazer?"). As duas em controllers/contratos_v.py
        ("dependentes", "Contrato de dependentes", "dependentes", AREA + "/dependentes", None),
        ("alterar", "Alterar dependentes ou editar contrato", "saida", AREA + "/alterar", None),
    )),
    ("relatorios", "Relatórios", (
        ("relatorio", "Relatórios de contratos", "relatorio", AREA + "/relatorio", None),
        ("auditoria", "Auditoria", "auditoria", AREA + "/auditoria", None),
    )),
)
#: a barra de baixo do celular (D-V3); o "Mais" (abre o menu) vem no template
ATALHOS = (
    ("dia", "Início", "inicio", AREA, None),
    ("conferir", "Conferir", "conferir", AREA + "?aba=conferir", "conferir"),
    ("esperando", "Esperando", "relogio", AREA + "?aba=esperando", "esperando"),
    ("ligar", "Ligar", "telefone", AREA + "?aba=ligar", "ligar"),
)
#: contador em laranja (acento: "há trabalho"): só o "Para conferir" (o prazo da unidade corre). V6 (dono,
#: 10/11, Q3 do conselho V5): a MESMA regra no menu do computador e na barra do celular
QUENTES_NO_MENU = ("conferir",)
QUENTES_NA_BARRA = QUENTES_NO_MENU
#: o 1º pedaço do caminho → a tela do menu (o resto: nenhuma)
TELA_DO_CAMINHO = {
    "pedido": "conferir", "contrato": "novo", "dependentes": "dependentes", "editar": "alterar",
    "alterar": "alterar", "saida": "alterar", "cancelamento": "alterar", "relatorio": "relatorio",
    "auditoria": "auditoria",
    "unidade": "unidade",
}
#: palavras que não dão inicial ("Maria da Conceição" → "MC")
PARTICULAS = frozenset(("da", "das", "de", "di", "do", "dos", "du", "e", "d"))


def tela_da_requisicao(caminho, aba=None):
    """A tela do menu para o endereço `caminho` (com o `aba` da URL ou do formulário da busca)."""
    if not isinstance(caminho, str) or not (caminho == AREA or caminho.startswith(AREA + "/")):
        return ""
    partes = [parte for parte in caminho[len(AREA):].split("/") if parte]
    if not partes or partes[0] == "buscar":
        return aba if aba in ABAS else "dia"
    if partes[0] == "pedido" and partes[2:3] == ["telefone"]:
        return "ligar"
    return TELA_DO_CAMINHO.get(partes[0], "")


def volta_da_area(volta):
    """O caminho de volta depois de gravar a preferência sem JS: só um caminho DA ÁREA, sem `//`,
    sem barra invertida, sem espaço nem controle, sem esquema nem servidor — senão, o início."""
    if not isinstance(volta, str) or not volta or len(volta) > VOLTA_MAXIMA:
        return AREA
    if "//" in volta or "\\" in volta or any(ord(letra) <= 32 or ord(letra) == 127 for letra in volta):
        return AREA
    partes = urlsplit(volta)
    if partes.scheme or partes.netloc:
        return AREA
    if not (partes.path == AREA or partes.path.startswith(AREA + "/")):
        return AREA
    return partes.path + ("?" + partes.query if partes.query else "")


def iniciais(nome):
    """As iniciais do avatar: a 1ª e a última palavra (sem "da", "dos"…); uma palavra, uma letra."""
    palavras = [p for p in re.findall(r"[^\W\d_]+", nome or "") if p.lower() not in PARTICULAS]
    if not palavras:
        return "?"
    letras = palavras[0][0] + (palavras[-1][0] if len(palavras) > 1 else "")
    return letras.upper()


def tom_do_aviso(codigo, tons):
    """O tom do aviso `codigo` (o `AVISOS_TOM` do area.py), só dos tons que a base desenha."""
    tom = tons.get(codigo) if isinstance(codigo, str) else None
    return tom if tom in TONS_DO_AVISO else "ok"


def qtd_texto(qtd):
    """O número do contador como cabe no selo: até 99; depois, "99+"."""
    return str(qtd) if qtd < 100 else "99+"


class Menu:
    """O menu da casca e os atalhos do celular. Preguiçoso: `contar()` (as filas da unidade) roda na
    1ª vez que o layout pede e uma vez só, mesmo com o menu e a barra de baixo na mesma página."""

    def __init__(self, contar, tela_ativa):
        self._contar = contar
        self._qtd = None
        self.tela_ativa = tela_ativa

    def _contadores(self):
        if self._qtd is None:
            self._qtd = dict(self._contar() or {})
        return self._qtd

    def _item(self, item, quentes):
        tela, rotulo, icone, url, contador = item
        qtd = max(int(self._contadores().get(contador) or 0), 0) if contador else 0
        return {"chave": tela, "rotulo": rotulo, "icone": icone, "url": url, "qtd": qtd,
                "qtd_texto": qtd_texto(qtd) if qtd else "", "quente": bool(qtd) and contador in quentes,
                "ativo": tela == self.tela_ativa}

    def grupos(self):
        return [{"chave": chave, "nome": nome, "itens": [self._item(item, QUENTES_NO_MENU) for item in itens]}
                for chave, nome, itens in MENU]

    def atalhos(self):
        return [self._item(item, QUENTES_NA_BARRA) for item in ATALHOS]


class GzRecepcaoVisualCtl(GzRecepcaoContatoCtl):

    # ── preferências (cookie) ─────────────────────────────────────────
    @staticmethod
    def _gz_preferencia(nome, aceitos):
        valor = request.httprequest.cookies.get(nome)
        return valor if valor in aceitos else None

    def _gz_tema(self):
        """"claro" ou "escuro" (a escolha gravada); None = o tema do sistema."""
        tema = self._gz_preferencia(COOKIE_TEMA, TEMAS)
        return tema if tema in ("claro", "escuro") else None

    def _gz_menu_recolhido(self):
        return self._gz_preferencia(COOKIE_MENU, MENUS) == "recolhido"

    # ── a casca em toda página ────────────────────────────────────────
    def _gz_contadores_casca(self, ator):
        """As filas da unidade (`_gz_contadores`, a mesma conta das listas). O `Menu` chama UMA vez
        por página, quando o layout o desenha."""
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        return Consulta._gz_contadores(ator.unidade)

    def _gz_volta(self, tela_ativa):
        """De volta à MESMA página depois de gravar a preferência sem JS (GET: o endereço sem o aviso
        do ato); página de POST (busca, erro de um ato) não se repete: volta à tela do menu."""
        pedido = request.httprequest
        if pedido.method != "GET":
            enderecos = {item[0]: item[3] for _c, _n, itens in MENU for item in itens}
            return enderecos.get(tela_ativa, AREA)
        parametros = [(chave, valor) for chave, valor in pedido.args.items(multi=True)
                      if chave not in FORA_DA_VOLTA]
        return volta_da_area(pedido.path + ("?" + urlencode(parametros) if parametros else ""))

    def _gz_valores(self, ator, **extra):
        valores = super()._gz_valores(ator, **extra)
        # o ?v= dos estáticos é sempre o do manifesto (nunca a `versao` de um ato: achado do T0)
        valores["versao_estaticos"] = VERSAO
        tela = valores.get("tela_ativa") or tela_da_requisicao(
            request.httprequest.path, request.params.get("aba"))
        com_menu = bool(ator.unidade) and tela != "unidade"
        casca = {
            "tela_ativa": tela,
            "tema": self._gz_tema(),
            "menu_recolhido": self._gz_menu_recolhido(),
            "menu": Menu(functools.partial(self._gz_contadores_casca, ator), tela) if com_menu else None,
            "unidade_id": ator.unidade.id if ator.unidade else None,
            "unidades_menu": [{"id": empresa.id, "nome": empresa._gz_adesao_nome_unidade(),
                               "atual": empresa == ator.unidade}
                              for empresa in ator.unidades] if len(ator.unidades) > 1 else [],
            "iniciais": iniciais(valores.get("quem")),
            "volta": self._gz_volta(tela),
            "aviso_tom": tom_do_aviso(request.params.get("aviso"), AVISOS_TOM),
        }
        for chave, valor in casca.items():
            valores.setdefault(chave, valor)
        return valores

    def _gz_neutro(self, status=404, motivo=None, registrar=True):
        """A página neutra com o tema do cookie e o `?v=` do manifesto (sem menu, sem contador)."""
        resposta = super()._gz_neutro(status=status, motivo=motivo, registrar=registrar)
        resposta.qcontext.update(versao_estaticos=VERSAO, tema=self._gz_tema())
        return resposta

    # ── a rota das preferências ────────────────────────────────────────
    @http.route(AREA + "/preferencias", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta(precisa_unidade=False)
    def gz_rc_preferencias(self, ator, tema=None, menu=None, volta=None, fragmento=None, **kw):
        """Tema e menu recolhido (CD-V2). Valor fora da lista branca não grava nada."""
        gravar = [(nome, valor) for nome, valor, aceitos in ((COOKIE_TEMA, tema, TEMAS),
                                                              (COOKIE_MENU, menu, MENUS))
                  if valor in aceitos]
        if fragmento == "1":
            resposta = request.make_json_response(
                {"ok": bool(gravar), "tema": tema if tema in TEMAS else None,
                 "menu": menu if menu in MENUS else None}, status=200 if gravar else 400)
        else:
            resposta = request.redirect(volta_da_area(volta), code=303)
        for nome, valor in gravar:
            resposta.set_cookie(nome, valor, max_age=UM_ANO, path=AREA, httponly=True, samesite="Lax",
                                secure=request.httprequest.scheme == "https")
        return resposta
