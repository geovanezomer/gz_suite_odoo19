# -*- coding: utf-8 -*-
"""A higiene do que a página pública dos termos mostra do chatter e do CRM (FD1/FD2/FD2c, entrega 1710d).

A página é pública por token: tudo o que vem do chatter, das "Notas" do lead e dos nomes de lead,
contato e titular sai em TEXTO PURO e mascarado — e-mail, CPF, CNPJ e telefone → "•••"; link (com
ou sem esquema, caminho, WhatsApp, token) → "[link]". No Odoo o texto fica inteiro. Usado pela aba
dos parados (`pagina_parados.py`) e pelo painel das notas (`pagina_parados_crm.py`).

FD2c (reauditorias da `d3`): a máscara concilia as duas pressões — não deixar passar dado pessoal
(D3-1: e-mail com dígitos; D3-4: link em formato menos comum) e não comer o que a recepção precisa
ler (D3-M1: datas, endereços, "Dra.Marta/recepção"). Regras do coordenador:

1. HTML → texto SEM marcas (não o `html2plaintext`, que põe `*negrito*` e `/itálico/`): parágrafo e
   quebra viram linha, as tags saem (o telefone partido por `<b>` fica emendado), entidades
   decodificadas; depois NFKC, todo espaço Unicode → espaço, todo travessão → "-".
2. Ordem fixa: (a) e-mail → •••; (b) links → [link]; (c) guardar datas, horas, valores, nº de pedido
   e código curto; (d) números (CNPJ e 8+ dígitos) → •••.
3. Link = esquema ou `www.`; host com TLD de verdade (genéricos comuns, os reservados de teste e os
   ccTLD de 2 letras) seguido de `/`, `?`, `#` ou `:porta`; host:porta/…; qualquer palavra com um
   caminho sensível (`/gz/sign/`, `/adesao/`, `/gz/termos/`, `/web/`, `/my/`, `/mail/`, `/odoo/`) ou
   com `?param=`; caminho relativo com 2+ segmentos e alguma letra; `wa.me`/`api.whatsapp.com`; e a
   rede de segurança: 20+ caracteres `[A-Za-z0-9_-]` com letra e dígito (token).
4. Número = 8+ dígitos com até 3 separadores (espaço, ".", "-", "(", ")") — NÃO "/" nem "*" —, sem
   começar logo depois de "/" ou de dígito: "20/10", "1500/1203" e "17/10 18/10 20/10" ficam; "1234 -
   1001" (o fixo sem DDD) e o CEP continuam mascarados (privacidade primeiro). FD2d (D4-1): o número
   grudado depois de "/" ("3434-5566/99988-7766") tem uma passada própria.
"""
import re
import unicodedata

import pytz
from lxml import etree
from lxml import html as lxml_html

#: cada texto do chatter mostrado na página
TEXTO_MAX = 2000
MASCARA = "•••"
_INVISIVEIS = ("Cc", "Cf")

# ── (a) e-mail: qualquer coisa@domínio.tld, inclusive com dígitos no nome (D3-1) ──────────────
_EMAIL = re.compile(r"[^\s@<>()\[\]{}\"',;:]+@[^\s@<>()\[\]{}\"',;:/?#]+\.\w+")

# ── (b) links ─────────────────────────────────────────────────────────────────────────────────
#: TLDs genéricos comuns + os reservados (RFC 2606/6761: testes e rede local); os ccTLD de 2 letras
#: são os códigos de país ISO 3166 (`pytz.country_names`) + uk, eu, ac. Lista fechada: "Dra.Marta/…" e
#: "doc.pessoal/RG" não têm TLD e ficam.
_TLDS_GENERICOS = (
    "com", "net", "org", "info", "biz", "app", "dev", "link", "site", "online", "store", "shop", "xyz",
    "top", "club", "tech", "cloud", "page", "live", "gov", "edu", "mil", "int", "name", "pro", "blog",
    "digital", "email", "news", "social", "tools", "company", "group", "global", "agency", "studio",
    "solutions", "services", "academy", "center", "health", "care", "clinic", "dental", "med", "vip",
    "work", "website", "space", "world", "today", "zone", "one", "win", "bet",
    "test", "example", "invalid", "local", "localhost", "internal", "lan")
_TLDS = sorted(set(_TLDS_GENERICOS) | {c.lower() for c in pytz.country_names} | {"uk", "eu", "ac"},
               key=len, reverse=True)
_FIM_LINK = r"[^\s<>\"']*"
_LINK_ESQUEMA = re.compile(r"(?i)\b(?:[a-z][a-z0-9+.-]{1,15}://|www\.)" + _FIM_LINK)
_LINK_SENSIVEL = re.compile(
    r"(?i)[^\s<>\"']*(?:/gz/sign/|/gz/termos/|/adesao/|/web/|/my/|/mail/|/odoo/)" + _FIM_LINK)
_LINK_HOST = re.compile(r"(?i)(?<![\w@.-])(?:[a-z0-9-]+\.)+(?:%s)(?::\d{1,5}(?!\d)|(?=[/?#]))%s"
                        % ("|".join(_TLDS), _FIM_LINK))
_LINK_PORTA = re.compile(r"(?i)(?<![\w@.-])(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|[a-z0-9-]+(?:\.[a-z0-9-]+)+)"
                         r":\d{2,5}(?=[/?#])" + _FIM_LINK)
_LINK_PARAMETRO = re.compile(r"[^\s<>\"'?]+\?[\w.%-]+=" + _FIM_LINK)
_CAMINHO = re.compile(r"(?<![\w/.:@-])/[^\s/<>\"']+(?:/[^\s<>\"']*)+")
_WHATSAPP = re.compile(r"(?i)\b(?:wa\.me|api\.whatsapp\.com)\b" + _FIM_LINK)
_TOKEN = re.compile(r"(?<![\w-])(?=[A-Za-z0-9_-]*[A-Za-z])(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}(?![\w-])")
_LETRA = re.compile(r"[^\W\d_]")
_LINKS_SEGUIDOS = re.compile(r"\[link\](?:\s*\[link\])+")

# ── (c) o que fica: datas (dia 1–31, mês 1–12), horas, valores, nº de pedido, código curto ──────
_DIA = r"(?:0?[1-9]|[12]\d|3[01])"
_MES = r"(?:0?[1-9]|1[0-2])"
_ANO = r"(?:19|20)\d{2}"
_PROTEGIDO = re.compile(
    r"(?<![\w/.-])%(d)s/%(m)s(?:/(?:%(a)s|\d{2}))?(?![\w/])"         # 20/10, 17/10/2026, 05/03/15
    r"|(?<![\w/.-])%(d)s-%(m)s-%(a)s(?![\w/.-])"                      # 17-10-2026
    r"|(?<![\w/.-])%(d)s\.%(m)s\.%(a)s(?![\w/.-])"                    # 17.10.2026
    r"|(?<![\w:])\d{1,2}:\d{2}(?::\d{2})?(?![\w:])"                   # 18:37
    r"|(?<!\w)\d{1,2}h(?:\d{2})?(?!\w)"                               # 14h30, 8h
    r"|R\$ ?\d[\d.,]*"                                                # R$ 1.234,56
    r"|\b[A-Za-z]{2,}/%(a)s/\d{1,6}\b"                                # AUT/2026/00023
    r"|\b[^\W\d_]{1,5}\d{1,4}\b" % {"d": _DIA, "m": _MES, "a": _ANO})  # D2, Apto B12

# ── (d) números ──────────────────────────────────────────────────────────────────────────────
_CNPJ = re.compile(r"(?<![\d/])\d{2}\.?\d{3}\.?\d{3}/\d{4}-?\d{2}(?!\d)")
_NUMERO = re.compile(r"(?<![/\d])(?:\+ ?)?\(?\d(?:[ .()-]{0,3}\d)+")
#: FD2d (D4-1): o número GRUDADO depois de "/" — a lista "3434-5566/99988-7766", "CPF a/b" — numa
#: passada própria, só com separadores sem espaço: "1500/1203" (4 dígitos) fica; "20/10" e "17/10/2026"
#: já foram guardados antes.
_NUMERO_DEPOIS_DA_BARRA = re.compile(r"(?<=/)\(?\d(?:[.()-]{0,3}\d){7,}")

# ── HTML → texto ─────────────────────────────────────────────────────────────────────────────
_BLOCOS = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "ul",
           "ol", "table", "section", "article", "header", "footer", "dt", "dd"}
_FORA = {"script", "style", "head", "title", "img", "svg", "template"}


def sem_invisiveis(texto):
    """O texto sem caracteres de controle nem de formatação (bidi, largura zero, BOM, NUL), menos
    a quebra de linha e o tab (FD2, D1-5)."""
    return "".join(letra for letra in (texto or "")
                   if letra in "\n\t" or unicodedata.category(letra) not in _INVISIVEIS)


def _normalizar(texto):
    """O texto numa forma só antes da máscara — NFKC (dígitos e espaços "largos" viram os comuns),
    sem invisíveis, todo espaço Unicode vira espaço (o NBSP do editor do Odoo) e todo
    travessão/hífen Unicode vira "-"."""
    texto = sem_invisiveis(unicodedata.normalize("NFKC", texto.replace("\r\n", "\n")))
    texto = re.sub(r"[^\S\n]", " ", texto)
    return "".join("-" if unicodedata.category(letra) == "Pd" or letra == "−" else letra
                   for letra in texto)


def _mascarar(texto, dados=True):
    """A máscara sobre o texto JÁ normalizado (`_normalizar`), na ordem fixa (FD2c). `dados=False`
    (27/10/2026, política única de máscara): e-mail, CPF, CNPJ e telefone ficam INTEIROS — as telas
    internas da equipe; links e tokens continuam virando "[link]" (segurança, não privacidade)."""
    emails = []
    if dados:
        texto = _EMAIL.sub(MASCARA, texto)
    else:
        def guardar_email(achado):
            emails.append(achado.group())
            return "\x01%s\x01" % chr(0xE000 + len(emails) - 1)
        texto = _EMAIL.sub(guardar_email, texto)
    for regra in (_LINK_ESQUEMA, _LINK_SENSIVEL, _LINK_PORTA, _LINK_HOST, _LINK_PARAMETRO, _WHATSAPP):
        texto = regra.sub("[link]", texto)
    texto = _CAMINHO.sub(lambda achado: "[link]" if _LETRA.search(achado.group()) else achado.group(),
                         texto)
    texto = _TOKEN.sub("[link]", texto)
    if not dados:
        texto = re.sub("\x01(.)\x01", lambda achado: emails[ord(achado.group(1)) - 0xE000], texto)
        return _LINKS_SEGUIDOS.sub("[link]", texto)
    guardados = []

    def guardar(achado):
        guardados.append(achado.group())
        return "\x00%s\x00" % chr(0xE000 + len(guardados) - 1)

    texto = _PROTEGIDO.sub(guardar, texto)
    texto = _CNPJ.sub(MASCARA, texto)
    texto = _NUMERO.sub(lambda achado: MASCARA if len(re.sub(r"\D", "", achado.group())) >= 8
                        else achado.group(), texto)
    texto = _NUMERO_DEPOIS_DA_BARRA.sub(MASCARA, texto)
    texto = re.sub("\x00(.)\x00", lambda achado: guardados[ord(achado.group(1)) - 0xE000], texto)
    return _LINKS_SEGUIDOS.sub("[link]", texto)


def texto_seguro(texto, limite=TEXTO_MAX, dados=True):
    """O texto como a página pública pode mostrar: e-mail, CPF, CNPJ e telefone → "•••"; link →
    "[link]"; no máximo `limite` caracteres (None: sem corte). A máscara corre sobre o texto
    normalizado; se ela não achou nada, volta o texto como foi escrito (sem os invisíveis) — o
    travessão de "Kamila — recepção" fica. `dados=False`: tela interna da equipe — os dados
    pessoais inteiros, só links e tokens saem (política única de máscara, 27/10/2026)."""
    original = sem_invisiveis((texto or "").replace("\r\n", "\n")).strip()
    normal = _normalizar(original).strip()
    if not normal:
        return ""
    mascarado = _mascarar(normal, dados)
    texto = original if mascarado == normal else mascarado
    if limite and len(texto) > limite:
        texto = texto[:limite - 1].rstrip() + "…"
    return texto


def _raiz_html(html):
    try:
        return lxml_html.fragment_fromstring(html, create_parent="div")
    except (etree.ParserError, ValueError):
        try:
            return lxml_html.document_fromstring(html).body
        except (etree.ParserError, ValueError):
            return None


def _html_para_texto(html):
    """FD2c (decisão 1, D3-B3): o HTML do chatter em texto SEM marcas — parágrafo, item e quebra
    viram linha; as tags saem sem deixar espaço (o telefone partido por `<b>` fica emendado e a
    máscara o pega); o texto do link fica, seguido de "[link]" (o endereço nunca); imagem, script e
    estilo saem; entidades decodificadas."""
    html = str(html or "")
    if not html.strip():
        return ""
    raiz = _raiz_html(html)
    if raiz is None:
        return ""
    for no in list(raiz.iter()):
        if not isinstance(no.tag, str):
            continue                                   # comentário, instrução
        tag = no.tag.lower()
        if tag in _FORA:
            no.drop_tree()                             # o tail (o texto depois) fica
        elif tag == "br":
            no.tail = "\n" + (no.tail or "")
        elif tag == "a" and no.get("href"):
            no.tail = " [link]" + (no.tail or "")
        elif tag in ("td", "th"):
            no.tail = " " + (no.tail or "")
        elif tag in _BLOCOS:
            no.text = "\n" + (no.text or "")
            no.tail = "\n" + (no.tail or "")
    return "\n".join(linha.strip() for linha in raiz.text_content().split("\n") if linha.strip())


def texto_do_html(html, limite=TEXTO_MAX, dados=True):
    """O HTML do chatter (ou das notas do lead) em texto puro seguro (`dados`: ver `texto_seguro`)."""
    return texto_seguro(_html_para_texto(html), limite, dados)


def primeiro_nome(nome):
    """O primeiro nome, com maiúscula ("MARINA souza" → "Marina"); vazio sem nome."""
    partes = (nome or "").split()
    return partes[0].capitalize() if partes else ""


def nome_seguro(nome):
    """FD2 (D1-3): o nome de titular, contato ou lead como a página mostra — pela máscara, sem corte
    (o Whats MKT cria lead com o número no nome: "WhatsApp — 5548…")."""
    return texto_seguro(nome or "", None)


def primeiro_nome_seguro(nome):
    """O primeiro nome para o rótulo e para o {nome} do WhatsApp — vazio quando o "nome" é um
    número, e-mail ou link mascarado (não se chama ninguém de "•••")."""
    primeiro = primeiro_nome(nome_seguro(nome))
    return "" if MASCARA in primeiro or "[link]" in primeiro.lower() else primeiro


def juntar(itens):
    """"João", "João e Ana", "João, Ana e Bia" (os vazios saem). Público desde a revisão do N2b
    (Menor 11): os arquivos de modelo o importam no topo, sem import dentro do método."""
    itens = [i for i in itens if i]
    if len(itens) <= 1:
        return "".join(itens)
    return "%s e %s" % (", ".join(itens[:-1]), itens[-1])
