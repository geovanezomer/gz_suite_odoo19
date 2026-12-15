# -*- coding: utf-8 -*-
"""Emissão de eventos: UM evento, vários destinos, sem duplicar.

Cada conversão nasce uma vez, com um `event_id`. O servidor a enfileira
para a API de Conversões do Meta (e o GA4, no caso da compra) e, quando há
um navegador do cliente na requisição, guarda a mesma conversão na sessão
para o Pixel e o dataLayer dispararem na próxima página — com o MESMO
`event_id`. O Meta junta os dois e conta uma vez só.
"""
import json
import logging
import re
import time
import uuid
from urllib.parse import unquote

from odoo import api, models
from odoo.http import request

from . import normalizacao as norm

_logger = logging.getLogger(__name__)

#: Nome no Meta → nome no GA4 (dataLayer). Os que não estão aqui vão em
#: snake_case como evento próprio.
GA4 = {
    "PageView": None,  # o GTM/GA4 já mede a visita
    "ViewContent": "view_item",
    "Search": "search",
    "AddToCart": "add_to_cart",
    "InitiateCheckout": "begin_checkout",
    "AddPaymentInfo": "add_payment_info",
    "Purchase": "purchase",
    "Lead": "generate_lead",
    "CompleteRegistration": "sign_up",
    "Contact": "contact",
    "Schedule": "schedule",
}
PADRAO_META = set(GA4) | {"AddToWishlist", "CustomizeProduct", "Donate",
                          "FindLocation", "StartTrial", "SubmitApplication",
                          "Subscribe"}
_BOT = re.compile(r"bot|crawl|spider|slurp|preview|headless|lighthouse|"
                  r"pingdom|uptime|monitor|facebookexternalhit", re.I)
_CHAVE_SESSAO = "gz_trk_eventos"

#: Páginas com token (ou dado pessoal) no ENDEREÇO: nelas nenhum rastreador
#: carrega (A18, conselho do autoatendimento, 15/10/2026). O Pixel e o GA4
#: mandam o endereço inteiro ao Meta e ao Google, e o Clarity grava a tela —
#: o token da assinatura, dos documentos ou dos termos iria junto. Prefixos
#: separados por vírgula; o parâmetro do sistema SUBSTITUI esta lista (vazio
#: ou só vírgulas = esta lista). "/my/" também vale para "/my". A troca de
#: senha e o cadastro (`/web/reset_password`, `/web/signup`) levam o token do
#: convite ou da redefinição no endereço (?token=...): também são privados.
PARAM_CAMINHOS_PRIVADOS = "gz_tracking.caminhos_privados"
CAMINHOS_PRIVADOS_PADRAO = ("/gz/sign/,/gz/verificar,/gz/termos/,/adesao/r/,"
                            "/adesao/k/,/adesao/documentos/,/emitir/,/my/,"
                            "/web/reset_password/,/web/signup/")

#: Chave, no `environ` da requisição, que marca o HTML desta visita como SÓ
#: DELA: levou os eventos da sessão ou a correspondência avançada (dados do
#: visitante), ou saiu sem rastreador porque a visita foi ignorada (robô).
#: O cache de página do site (`website.page`) guarda o HTML de um visitante
#: e o serve a todos: com a marca, esse HTML não entra no cache (A18b,
#: `models/website_page.py`).
MARCA_PAGINA_PESSOAL = "gz_tracking.pagina_pessoal"


def site_da_requisicao():
    """O site da requisição atual, ou None.

    No Odoo 19, `request.website` (e `request.cart`) só existem em ROTAS
    DO SITE. No aviso de pagamento do banco ou na equipe trabalhando no
    Odoo, acessá-los direto dá AttributeError — e isso derrubava a
    confirmação do pagamento (auditoria de 27/09/2026)."""
    return getattr(request, "website", None) if request else None


def nome_ga4(nome):
    if nome in GA4:
        return GA4[nome]
    return re.sub(r"(?<!^)(?=[A-Z])", "_", nome).lower()


class GzTracking(models.AbstractModel):
    _name = "gz.tracking"
    _description = "Rastreamento: emissão de eventos"

    # ── Contexto da requisição ────────────────────────────────────────
    @api.model
    def _gz_contexto(self):
        """IP, navegador, cookies do Meta e do GA4, URL e consentimento do
        visitante da requisição atual. Vazio fora de uma requisição."""
        if not request or not getattr(request, "httprequest", None):
            return {}
        req = request.httprequest
        cookies = req.cookies
        # `remote_addr` já vem corrigido pelo proxy (proxy_mode). O
        # X-Forwarded-For cru pode ser forjado pelo próprio visitante.
        ctx = {
            "ip": req.remote_addr or None,
            "ua": req.headers.get("User-Agent"),
            "fbp": cookies.get("_fbp"),
            "fbc": cookies.get("_fbc"),
            "ga_client_id": self._gz_ga_client_id(cookies.get("_ga")),
            "url": req.headers.get("Referer") if req.path.startswith(("/shop/cart/", "/web/", "/gz_tracking/"))
            else req.url,
            "consentimento": self._gz_consentimento_cookie(cookies),
            "ts": int(time.time()),
        }
        if not ctx["fbc"]:
            # Sem o cookie do Pixel (bloqueado), monta-se o `fbc` a partir do
            # clique guardado — com a HORA DO CLIQUE, como o Meta pede.
            atr = self._gz_atribuicao_cookie(cookies)
            toque = next((t for t in (atr.get("l"), atr.get("f"))
                          if t and t.get("fb")), None)
            if toque:
                ctx["fbc"] = "fb.1.%s.%s" % (
                    int((toque.get("ts") or time.time()) * 1000), toque["fb"])
        return ctx

    @staticmethod
    def _gz_ga_client_id(valor):
        """Cookie `_ga` = GA1.1.<id>.<ts> → client_id `<id>.<ts>`."""
        partes = (valor or "").split(".")
        return ".".join(partes[-2:]) if len(partes) >= 4 else None

    @staticmethod
    def _gz_consentimento_cookie(cookies):
        try:
            return json.loads(unquote(cookies.get("website_cookies_bar") or "{}")).get("optional") is True
        except (ValueError, AttributeError):
            return False

    @staticmethod
    def _gz_atribuicao_cookie(cookies):
        try:
            return json.loads(unquote(cookies.get("gz_trk_attr") or "{}")) or {}
        except (ValueError, TypeError):
            return {}

    @api.model
    def _gz_ignorar(self, website, contexto, filtrar_interno=True):
        """Visita que não entra: bot, ou usuário interno (se configurado)."""
        if _BOT.search(contexto.get("ua") or ""):
            return True
        if filtrar_interno and request and website.gz_trk_ignorar_internos:
            user = request.env.user
            if user and not user._is_public() and user._is_internal():
                return True
        return False

    @api.model
    def _gz_pode_enviar(self, website, contexto):
        if not website.gz_trk_exigir_consentimento or not website.cookies_bar:
            return True
        return bool(contexto.get("consentimento"))

    # ── Dados do cliente ──────────────────────────────────────────────
    @api.model
    def _gz_dados_parceiro(self, partner):
        if not partner:
            return {}
        partner = partner.sudo()
        nome, sobrenome = norm.nome_partes(partner.name)
        return {
            "email": partner.email, "telefone": partner.phone,
            "nome": nome, "sobrenome": sobrenome,
            "cidade": partner.city, "uf": partner.state_id.code,
            "cep": partner.zip, "pais": partner.country_id.code,
            "external_id": "p%s" % partner.id,
        }

    @api.model
    def _gz_dados_visitante(self):
        """Quem o site já conhece: o parceiro do visitante, se houver."""
        if not site_da_requisicao():
            return {}
        visitante = request.env["website.visitor"].sudo()._get_visitor_from_request()
        if not visitante:
            return {}
        dados = self._gz_dados_parceiro(visitante.partner_id) if visitante.partner_id else {}
        dados.setdefault("external_id", "v%s" % visitante.access_token[:16])
        return dados

    # ── Emissão ───────────────────────────────────────────────────────
    @api.model
    def _gz_emitir(self, nome, *, website=None, custom=None, ga4=None,
                   dados=None, chave=None, event_id=None, contexto=None,
                   origem=None, navegador=True, acao="website", quando=None):
        """Emite um evento. Devolve o `event_id` (ou None se não saiu).

        * `custom`: parâmetros do Meta (value, currency, content_ids...).
        * `ga4`: parâmetros do GA4 (value, currency, items, transaction_id).
        * `dados`: dados crus do cliente (email, telefone, nome...).
        * `chave`: torna o `event_id` DETERMINÍSTICO ("Purchase.pedido-12"):
          a mesma conversão reenviada tem o mesmo id, e o Meta descarta.
        * `contexto`: IP/cookies capturados antes, para eventos emitidos
          fora da requisição do cliente (aviso de pagamento do Pix).
        * `navegador`: guardar para o Pixel/dataLayer na próxima página.
        * `acao`: `action_source` do Meta — "website" ou, para o CRM,
          "system_generated".
        * `quando`: hora do fato (timestamp), se não for agora.

        NUNCA derruba quem chamou: rastreamento que falha perde o evento,
        não a venda. Tudo roda num ponto de salvamento do banco — um erro
        aqui não envenena a transação do pagamento ou do formulário."""
        try:
            with self.env.cr.savepoint():
                return self._gz_emitir_interno(
                    nome, website=website, custom=custom, ga4=ga4, dados=dados,
                    chave=chave, event_id=event_id, contexto=contexto,
                    origem=origem, navegador=navegador, acao=acao, quando=quando)
        except Exception as erro:  # noqa: BLE001 — rastreamento nunca quebra o negócio
            _logger.exception("gz_tracking: falha ao emitir %s (ignorada)", nome)
            # "Log não é aviso": a falha fica no REGISTRO de eventos, que
            # aparece nas Configurações, no MCP e na lista com erro.
            self._gz_registrar_falha(nome, website, origem, erro)
            return None

    @api.model
    def _gz_registrar_falha(self, nome, website, origem, erro):
        site = website or site_da_requisicao()
        if not site:
            return
        try:
            with self.env.cr.savepoint():
                self.env["gz.tracking.event"].sudo().create({
                    "website_id": site.id, "name": nome, "destino": "meta",
                    "estado": "descartado", "origem": origem,
                    "resposta": "Falha ao montar o evento no Odoo: %s: %s"
                                % (type(erro).__name__, str(erro)[:500])})
        except Exception:  # noqa: BLE001 — nem o registro pode quebrar quem chamou
            _logger.exception("gz_tracking: falha ao registrar a falha de %s", nome)

    @api.model
    def _gz_emitir_interno(self, nome, *, website=None, custom=None, ga4=None,
                           dados=None, chave=None, event_id=None, contexto=None,
                           origem=None, navegador=True, acao="website", quando=None):
        website = website or site_da_requisicao()
        if not website or not website.gz_trk_ativo:
            return None
        # Contexto PASSADO = conversão do servidor (aviso do banco, equipe
        # confirmando): não é a visita da requisição atual. Então nem os
        # dados do visitante dela, nem o filtro de usuário interno — senão
        # a compra confirmada pela equipe no Odoo sumia em silêncio.
        da_requisicao = contexto is None and bool(site_da_requisicao())
        contexto = dict(contexto if contexto is not None else self._gz_contexto())
        if self._gz_ignorar(website, contexto, filtrar_interno=da_requisicao):
            return None
        event_id = event_id or ("%s.%s" % (nome, chave) if chave
                                else "%s.%s" % (nome, uuid.uuid4().hex[:20]))
        visitante = self._gz_dados_visitante() if da_requisicao else {}
        dados = {k: v for k, v in dict(visitante, **(dados or {})).items() if v}
        custom = {k: v for k, v in (custom or {}).items() if v not in (None, "", [])}
        pode = self._gz_pode_enviar(website, contexto)

        # Rota SOMENTE LEITURA (ex.: a página do evento no Odoo 19) não
        # grava: o evento vai ao navegador marcado para ser REPASSADO ao
        # servidor pelo /gz_tracking/e — o Meta recebe do mesmo jeito.
        somente_leitura = bool(getattr(self.env.cr, "readonly", False))
        enfileirado = False
        Fila = self.env["gz.tracking.event"].sudo()
        if somente_leitura:
            pass
        elif pode and website._gz_trk_meta_capi_ok() and (
                nome != "PageView" or website.gz_trk_meta_pageview_servidor):
            Fila._gz_enfileirar_meta(website, nome, event_id, custom,
                                     dict(dados, **{k: contexto.get(k) for k in
                                                    ("ip", "ua", "fbp", "fbc")}),
                                     contexto.get("url"), origem,
                                     acao=acao, quando=quando)
            enfileirado = True
        if not somente_leitura and pode and nome == "Purchase" and ga4 \
                and website._gz_trk_ga4_mp_ok():
            Fila._gz_enfileirar_ga4(website, nome, event_id, ga4,
                                    contexto.get("ga_client_id"), origem)

        if navegador and da_requisicao and hasattr(request, "session"):
            pendentes = list(request.session.get(_CHAVE_SESSAO) or [])
            pendentes.append({
                "name": nome, "id": event_id, "meta": custom,
                # server=False: o navegador repassa ao servidor (rota
                # somente leitura, ou API de Conversões desligada — aí o
                # próprio /gz_tracking/e descarta).
                "server": enfileirado,
                "ga4": ga4 or {}, "user": norm.dados_cliente_google(dados)
                if dados.get("email") or dados.get("telefone") else {},
            })
            request.session[_CHAVE_SESSAO] = pendentes[-20:]
        return event_id

    @api.model
    def _gz_eventos_da_sessao(self):
        """Entrega (e limpa) os eventos guardados para o navegador."""
        if not request or not hasattr(request, "session"):
            return []
        return request.session.pop(_CHAVE_SESSAO, None) or []

    # ── Páginas privadas (A18) ────────────────────────────────────────
    @api.model
    def _gz_caminhos_privados(self):
        """Prefixos de endereço em que nenhum rastreador carrega: o
        parâmetro `gz_tracking.caminhos_privados` ou, sem ele, o padrão."""
        valor = self.env["ir.config_parameter"].sudo().get_param(PARAM_CAMINHOS_PRIVADOS) or ""
        caminhos = tuple(c if c.startswith("/") else "/" + c
                         for c in (p.strip() for p in valor.split(",")) if c)
        return caminhos or tuple(CAMINHOS_PRIVADOS_PADRAO.split(","))

    @api.model
    def _gz_caminho_privado(self, caminho):
        """O caminho (sem domínio) é de página privada? Vale também com o
        idioma do site na frente (/pt_BR/gz/sign/...)."""
        if not isinstance(caminho, str) or not caminho.startswith("/"):
            return False
        privados = self._gz_caminhos_privados()
        if (caminho + "/").startswith(privados):
            return True
        _raiz, primeiro, resto = (caminho.split("/", 2) + [""])[:3]
        if resto and primeiro in {idioma.url_code for idioma
                                  in self.env["res.lang"]._get_frontend().values()}:
            return ("/" + resto + "/").startswith(privados)
        return False

    # ── O que vai para a página ───────────────────────────────────────
    @api.model
    def _gz_config_pagina(self, website):
        """Configuração do navegador para ESTA visita, ou None se nada
        deve ser carregado (desligado, página privada, visitante interno,
        bot)."""
        if not website or not website.gz_trk_ativo:
            return None
        if not (website.gz_trk_meta_pixel_id or website.gz_trk_gtm_id
                or website.gz_trk_clarity_id):
            return None
        # Antes de tirar da sessão os eventos guardados: eles saem na
        # próxima página pública, não se perdem. Só o CAMINHO decide: o
        # cache de página do site (website.page) guarda o HTML por caminho,
        # e uma decisão por visitante ficaria congelada para todos.
        if request and self._gz_caminho_privado(request.httprequest.path):
            return None
        if self._gz_ignorar(website, self._gz_contexto()):
            # Robô (ou interno): a página DELE sai sem rastreador — e não
            # pode virar, no cache, a página de todos.
            self._gz_marcar_pagina_pessoal()
            return None
        extra = {"events": self._gz_eventos_da_sessao()}
        if website.gz_trk_meta_correspondencia:
            dados = self._gz_dados_visitante()
            # Correspondência avançada do Pixel: ele mesmo faz o hash.
            extra["am"] = {k: v for k, v in (
                ("em", norm.email(dados.get("email"))),
                ("ph", norm.telefone(dados.get("telefone"), dados.get("pais") or "BR")),
                ("fn", norm.texto(dados.get("nome"))),
                ("ln", norm.texto(dados.get("sobrenome"))),
                ("external_id", dados.get("external_id")),
            ) if v}
        if extra["events"] or extra.get("am"):
            self._gz_marcar_pagina_pessoal()
        return website._gz_trk_config_pagina(extra)

    # ── Cache de página do site (A18b) ────────────────────────────────
    @api.model
    def _gz_marcar_pagina_pessoal(self):
        """Marca a requisição: o HTML desta visita não pode ir para o cache
        de página do site (`website.page._allow_cache_insertion`)."""
        if request:
            request.httprequest.environ[MARCA_PAGINA_PESSOAL] = True

    @api.model
    def _gz_pagina_pessoal(self):
        """O HTML montado nesta requisição levou dado só desta visita (ou
        saiu sem rastreador por ela ter sido ignorada)?"""
        return bool(request) and bool(
            request.httprequest.environ.get(MARCA_PAGINA_PESSOAL))

    @api.model
    def _gz_visita_pessoal(self):
        """A página desta visita sairia diferente da de todos? Então ela é
        montada na hora, não servida do cache (`website.page.
        _allow_to_use_cache`): há eventos guardados na sessão (saem nela e
        a sessão é esvaziada), a visita é ignorada (robô: sem rastreador),
        ou a correspondência avançada está ligada e o site já conhece o
        visitante (vão os dados dele). Mesma ordem de `_gz_config_pagina`."""
        if not request or not hasattr(request, "session"):
            return False
        if request.session.get(_CHAVE_SESSAO):
            return True
        website = site_da_requisicao()
        if not website or not website.gz_trk_ativo:
            return False
        if self._gz_ignorar(website, self._gz_contexto()):
            return True
        return bool(website.gz_trk_meta_correspondencia and self._gz_dados_visitante())
