# -*- coding: utf-8 -*-
"""Configuração do rastreamento, POR SITE."""
import json
import re

from markupsafe import Markup

from odoo import api, fields, models

GRUPO_ADMIN = "base.group_system"
_ID_PIXEL = re.compile(r"^\d{8,20}$")
_ID_GTM = re.compile(r"^GTM-[A-Z0-9]{4,12}$")
_ID_GA4 = re.compile(r"^G-[A-Z0-9]{4,15}$")


class Website(models.Model):
    _inherit = "website"

    gz_trk_ativo = fields.Boolean("Rastreamento ativo")
    # ── Meta ──
    gz_trk_meta_pixel_id = fields.Char("ID do Pixel")
    gz_trk_meta_token = fields.Char(
        "Token da API de Conversões", groups=GRUPO_ADMIN, copy=False,
        help="Gerenciador de Eventos → o Pixel → Configurações → API de "
             "Conversões → Gerar token. Fica só no servidor.")
    gz_trk_meta_test_code = fields.Char(
        "Código de teste", copy=False,
        help="Gerenciador de Eventos → Testar eventos. Com ele preenchido, os "
             "eventos do servidor aparecem na aba de teste, e não nos "
             "relatórios. Apague ao terminar os testes.")
    gz_trk_meta_api_versao = fields.Char("Versão da API do Meta", default="v23.0")
    gz_trk_meta_correspondencia = fields.Boolean(
        "Correspondência avançada", default=True,
        help="Envia e-mail, telefone e nome (criptografados) quando o site os "
             "conhece — melhora muito a atribuição das conversões.")
    gz_trk_meta_pageview_servidor = fields.Boolean(
        "PageView também pelo servidor", default=True,
        help="Cobre visitantes com bloqueador de anúncios. Desligue em sites "
             "de tráfego muito alto, se o volume de eventos incomodar.")
    # ── Google ──
    gz_trk_gtm_id = fields.Char("ID do Google Tag Manager", help="GTM-XXXXXXX")
    gz_trk_ga4_api_secret = fields.Char(
        "Segredo do Measurement Protocol (GA4)", groups=GRUPO_ADMIN, copy=False,
        help="GA4 → Administrador → Fluxos de dados → o fluxo → Measurement "
             "Protocol → Criar. Com ele, a COMPRA chega ao GA4 pelo servidor, "
             "mesmo com bloqueador de anúncios.")
    gz_trk_ga4_id = fields.Char(
        "ID do GA4 (para o servidor)",
        help="G-XXXXXXXXXX. Usado só pelo envio da compra pelo servidor; o GA4 "
             "no navegador fica no GTM (recomendado) ou no campo nativo do "
             "Google Analytics do site.")
    # ── Microsoft Clarity ──
    gz_trk_clarity_id = fields.Char(
        "ID do projeto no Clarity",
        help="Mapas de calor e gravação de sessões (gratuito).")
    # ── Regras ──
    gz_trk_exigir_consentimento = fields.Boolean(
        "Exigir consentimento de cookies", default=True,
        help="Sem o aceite na barra de cookies do site, nada é enviado ao Meta "
             "ou ao Clarity, e o Google opera em modo de consentimento negado.")
    gz_trk_ignorar_internos = fields.Boolean(
        "Não rastrear usuários internos", default=True,
        help="A equipe navegando no site não entra nas estatísticas.")
    gz_trk_depuracao = fields.Boolean(
        "Modo de depuração", help="Mostra cada evento no console do navegador.")
    # ── Eventos ──
    gz_trk_contato = fields.Boolean(
        "Cliques de contato (WhatsApp, telefone, e-mail)", default=True)
    gz_trk_agendar_seletor = fields.Char(
        "Botões de agendamento (seletor CSS)",
        default='a[href*="calendly"], a[href*="agendar"], [data-gz-track="Schedule"]')
    gz_trk_engajamento = fields.Boolean(
        "Visitante engajado", default=True,
        help="Evento 'EngagedVisitor' quando o visitante fica 30 s na página e "
             "rola metade dela — um público ótimo para remarketing.")
    gz_trk_abandono_segundos = fields.Integer(
        "Abandono do checkout (segundos)", default=90,
        help="Sem avançar no checkout nesse tempo, dispara 'AbandonedCheckout'. "
             "0 desliga.")
    gz_trk_inscricao_lead = fields.Boolean(
        "Inscrição gratuita conta como Lead", default=True)

    # ── Estado derivado ──
    def _gz_trk_meta_capi_ok(self):
        self.ensure_one()
        return bool(self.gz_trk_ativo and self.gz_trk_meta_pixel_id
                    and self.sudo().gz_trk_meta_token)

    def _gz_trk_ga4_mp_ok(self):
        self.ensure_one()
        return bool(self.gz_trk_ativo and self.gz_trk_ga4_id
                    and self.sudo().gz_trk_ga4_api_secret)

    def _gz_trk_avisos(self):
        """O que está configurado de um jeito que mede errado."""
        self.ensure_one()
        avisos = []
        if self.gz_trk_ativo and self.gz_trk_exigir_consentimento and not self.cookies_bar:
            avisos.append("A barra de cookies do site está desligada: sem ela "
                          "não há como colher o consentimento. Ligue-a em "
                          "Site → Configurações, ou desmarque 'Exigir "
                          "consentimento'.")
        if self.gz_trk_gtm_id and self.google_analytics_key:
            avisos.append("O GA4 está no campo nativo do site E há um GTM. Se o "
                          "GA4 também estiver no GTM, tudo conta em dobro: "
                          "deixe-o em um lugar só.")
        for campo, regex, nome in (
                ("gz_trk_meta_pixel_id", _ID_PIXEL, "ID do Pixel (só números)"),
                ("gz_trk_gtm_id", _ID_GTM, "ID do GTM (GTM-XXXXXXX)"),
                ("gz_trk_ga4_id", _ID_GA4, "ID do GA4 (G-XXXXXXXXXX)")):
            valor = (self[campo] or "").strip()
            if valor and not regex.match(valor):
                avisos.append("%s com formato estranho: %s" % (nome, valor))
        if self.gz_trk_meta_test_code:
            avisos.append("O código de teste do Meta está preenchido: os eventos "
                          "do servidor vão para a aba de TESTE, não para os "
                          "relatórios.")
        return avisos

    # ── O que vai para a página ──
    def _gz_trk_config_pagina(self, extra=None):
        """Configuração entregue ao navegador. NUNCA inclui tokens."""
        self.ensure_one()
        config = {
            "pixel": (self.gz_trk_meta_pixel_id or "").strip() or None,
            "gtm": (self.gz_trk_gtm_id or "").strip() or None,
            "clarity": (self.gz_trk_clarity_id or "").strip() or None,
            "consent": bool(self.gz_trk_exigir_consentimento and self.cookies_bar),
            "capi": self._gz_trk_meta_capi_ok(),
            "capiPageView": bool(self.gz_trk_meta_pageview_servidor),
            "debug": bool(self.gz_trk_depuracao),
            "contact": bool(self.gz_trk_contato),
            "schedule": self.gz_trk_agendar_seletor or "",
            "engaged": bool(self.gz_trk_engajamento),
            "abandon": max(0, self.gz_trk_abandono_segundos or 0),
            "events": [],
            "am": {},
        }
        config.update(extra or {})
        return config

    @api.model
    def _gz_trk_json(self, dados):
        """JSON seguro para dentro de <script>: `</` não pode fechar a tag."""
        return Markup(json.dumps(dados, ensure_ascii=False)
                      .replace("</", "<\\/").replace("<!--", "<\\!--"))

    def _gz_trk_head_script(self, config):
        """Roda ANTES de qualquer tag: o consentimento padrão precisa estar
        valendo quando o GTM e o Pixel carregam (Consent Mode v2)."""
        return Markup(_SCRIPT_CABECALHO % self._gz_trk_json(config))


# Consentimento padrão → GTM → Pixel (em "revogado" até o aceite) → Clarity.
_SCRIPT_CABECALHO = """(function(w,d){
var C=w.gzTrk=%s;
function aceito(){try{var m=d.cookie.match(/(?:^|; )website_cookies_bar=([^;]*)/);return !!(m&&JSON.parse(decodeURIComponent(m[1])).optional===true);}catch(e){return false;}}
C.granted=!C.consent||aceito();
w.dataLayer=w.dataLayer||[];w.gtag=w.gtag||function(){w.dataLayer.push(arguments);};
var s=C.granted?'granted':'denied';
w.gtag('consent','default',{ad_storage:s,analytics_storage:s,ad_user_data:s,ad_personalization:s,wait_for_update:500});
if(C.gtm){w.dataLayer.push({'gtm.start':new Date().getTime(),event:'gtm.js'});var g=d.createElement('script');g.async=true;g.src='https://www.googletagmanager.com/gtm.js?id='+encodeURIComponent(C.gtm);d.head.appendChild(g);}
if(C.pixel){!function(f,b,e,v,n,t,x){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version='2.0';n.queue=[];t=b.createElement(e);t.async=!0;t.src=v;x=b.getElementsByTagName(e)[0];x.parentNode.insertBefore(t,x)}(w,d,'script','https://connect.facebook.net/en_US/fbevents.js');
if(!C.granted){w.fbq('consent','revoke');}
w.fbq('init',C.pixel,C.am||{});}
})(window,document);"""
