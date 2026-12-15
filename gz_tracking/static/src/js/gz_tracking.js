/* GZ Rastreamento — navegador.
 *
 * Lê window.gzTrk (montado no cabeçalho pelo servidor) e:
 *  - guarda a ORIGEM do visitante (UTMs, cliques do Meta e do Google);
 *  - dispara cada evento no Pixel e no dataLayer com um event_id, e manda
 *    o mesmo evento ao servidor (endereço do próprio site: bloqueadores
 *    de anúncio não barram), que o repassa à API de Conversões — o Meta
 *    junta os dois pelo event_id e conta UMA vez;
 *  - reage ao consentimento da barra de cookies do Odoo.
 *
 * Para marcar qualquer botão sem código:
 *   <a data-gz-track="Lead" data-gz-params='{"content_name":"Plano Família"}'>
 * Ou, por script: window.gzTrack('Lead', {content_name: 'Plano Família'}).
 */
(function () {
    "use strict";
    var w = window, d = document, C = w.gzTrk;
    if (!C || w.__gzTrkPronto) {
        return;
    }
    w.__gzTrkPronto = true;
    w.dataLayer = w.dataLayer || [];

    var PADRAO = {PageView: 1, ViewContent: 1, Search: 1, AddToCart: 1, InitiateCheckout: 1,
        AddPaymentInfo: 1, Purchase: 1, Lead: 1, CompleteRegistration: 1, Contact: 1,
        Schedule: 1, AddToWishlist: 1, CustomizeProduct: 1, Donate: 1, FindLocation: 1,
        StartTrial: 1, SubmitApplication: 1, Subscribe: 1};
    var GA4 = {PageView: null, ViewContent: "view_item", Search: "search",
        AddToCart: "add_to_cart", InitiateCheckout: "begin_checkout",
        AddPaymentInfo: "add_payment_info", Purchase: "purchase", Lead: "generate_lead",
        CompleteRegistration: "sign_up", Contact: "contact", Schedule: "schedule"};
    var ECOMMERCE = {view_item: 1, add_to_cart: 1, begin_checkout: 1, add_payment_info: 1, purchase: 1};
    var NOME_VALIDO = /^[A-Z][A-Za-z0-9_]{1,39}$/;

    function log() {
        if (C.debug && w.console) {
            console.log.apply(console, ["[gz_tracking]"].concat([].slice.call(arguments)));
        }
    }
    function uid() {
        var base = w.crypto && w.crypto.randomUUID ? w.crypto.randomUUID().replace(/-/g, "")
            : Date.now().toString(36) + Math.random().toString(36).slice(2);
        return base.slice(0, 20);
    }
    function ga4Nome(nome) {
        return Object.prototype.hasOwnProperty.call(GA4, nome) ? GA4[nome]
            : nome.replace(/([a-z0-9])([A-Z])/g, "$1_$2").toLowerCase();
    }
    function lerCookie(nome) {
        var m = d.cookie.match(new RegExp("(?:^|; )" + nome + "=([^;]*)"));
        return m ? decodeURIComponent(m[1]) : null;
    }
    function gravarCookie(nome, valor, dias) {
        d.cookie = nome + "=" + encodeURIComponent(valor) + "; expires=" +
            new Date(Date.now() + dias * 864e5).toUTCString() + "; path=/; SameSite=Lax" +
            (location.protocol === "https:" ? "; Secure" : "");
    }

    /* ── Origem do visitante (primeiro e último toque, 90 dias) ───────── */
    var CAMPOS = {utm_source: "s", utm_medium: "m", utm_campaign: "c", utm_content: "ct",
        utm_term: "t", fbclid: "fb", gclid: "g", gbraid: "g", wbraid: "g", msclkid: "ms", ttclid: "tt"};
    function capturarOrigem() {
        if (!C.granted) {
            return;
        }
        var q = new URLSearchParams(location.search), toque = {}, comCampanha = false;
        Object.keys(CAMPOS).forEach(function (k) {
            var v = q.get(k);
            if (v) {
                toque[CAMPOS[k]] = v.slice(0, 200);
                comCampanha = true;
            }
        });
        var origem = "";
        try {
            origem = d.referrer ? new URL(d.referrer).hostname : "";
        } catch (e) {
            origem = "";
        }
        var externo = origem && origem !== location.hostname;
        var atual = {};
        try {
            atual = JSON.parse(lerCookie("gz_trk_attr") || "{}") || {};
        } catch (e) {
            atual = {};
        }
        if (!comCampanha && !externo && atual.f) {
            return; // navegação interna: a origem não muda
        }
        if (!comCampanha && externo) {
            toque.r = origem;
        }
        toque.lp = location.pathname.slice(0, 200);
        toque.ts = Math.floor(Date.now() / 1000);
        if (!atual.f) {
            atual.f = toque;
        }
        atual.l = toque;
        gravarCookie("gz_trk_attr", JSON.stringify(atual), 90);
        if (toque.fb && !lerCookie("_fbc")) {
            gravarCookie("_fbc", "fb.1." + Date.now() + "." + toque.fb, 90);
        }
    }

    /* ── Um evento, todos os destinos ─────────────────────────────────── */
    var disparados = {};
    function paraServidor(nome, id, meta) {
        if (!C.capi || !C.granted || (nome === "PageView" && !C.capiPageView)) {
            return;
        }
        var corpo = JSON.stringify({n: nome, id: id, p: meta || {}, u: location.href});
        try {
            var ok = navigator.sendBeacon &&
                navigator.sendBeacon("/gz_tracking/e", new Blob([corpo], {type: "application/json"}));
            if (!ok) {
                fetch("/gz_tracking/e", {method: "POST", body: corpo, keepalive: true,
                    headers: {"Content-Type": "application/json"}});
            }
        } catch (e) { /* o Pixel ainda leva o evento */ }
    }
    function track(nome, meta, opcoes) {
        opcoes = opcoes || {};
        meta = meta || {};
        var id = opcoes.id || nome + "." + uid();
        if (disparados[id]) {
            return id;
        }
        disparados[id] = 1;
        if (C.pixel && w.fbq) {
            w.fbq(PADRAO[nome] ? "track" : "trackCustom", nome, meta, {eventID: id});
        }
        var g = ga4Nome(nome);
        if (g) {
            var camada = {event: g, gz_event_id: id};
            var params = opcoes.ga4 || {};
            if (ECOMMERCE[g]) {
                w.dataLayer.push({ecommerce: null}); // limpa o anterior (recomendação do GA4)
                camada.ecommerce = params;
            } else {
                Object.keys(params).forEach(function (k) { camada[k] = params[k]; });
            }
            if (opcoes.user && Object.keys(opcoes.user).length) {
                camada.user_data = opcoes.user; // conversões otimizadas do Google
            }
            w.dataLayer.push(camada);
        }
        if (!opcoes.server) {
            paraServidor(nome, id, meta);
        }
        log(nome, id, meta, opcoes.ga4 || "");
        return id;
    }
    w.gzTrack = function (nome, meta, ga4) {
        if (!NOME_VALIDO.test(nome || "")) {
            log("nome de evento inválido:", nome);
            return null;
        }
        return track(nome, meta, {ga4: ga4});
    };

    /* ── Consentimento (barra de cookies do Odoo) ─────────────────────── */
    var idPageView = null;
    function carregarClarity() {
        if (!C.clarity || !C.granted || w.clarity) {
            return;
        }
        (function (c, l, a, r, i, t, y) {
            c[a] = c[a] || function () { (c[a].q = c[a].q || []).push(arguments); };
            t = l.createElement(r); t.async = 1; t.src = "https://www.clarity.ms/tag/" + i;
            y = l.getElementsByTagName(r)[0]; y.parentNode.insertBefore(t, y);
        })(w, d, "clarity", "script", C.clarity);
    }
    function consentimento(concedido) {
        var s = concedido ? "granted" : "denied";
        w.gtag("consent", "update", {ad_storage: s, analytics_storage: s,
            ad_user_data: s, ad_personalization: s});
        if (C.pixel && w.fbq) {
            w.fbq("consent", concedido ? "grant" : "revoke");
        }
        var antes = C.granted;
        C.granted = concedido;
        if (concedido && !antes) {
            carregarClarity();
            capturarOrigem();
            if (idPageView) {
                paraServidor("PageView", idPageView, {}); // o do carregamento, agora
            }
        }
        log("consentimento:", s);
    }
    d.addEventListener("optionalCookiesAccepted", function () { consentimento(true); });
    d.addEventListener("optionalCookiesDenied", function () { consentimento(false); });

    /* ── Página ───────────────────────────────────────────────────────── */
    capturarOrigem();
    carregarClarity();
    idPageView = track("PageView");
    (C.events || []).forEach(function (e) {
        track(e.name, e.meta, {id: e.id, server: e.server !== false, ga4: e.ga4, user: e.user});
    });
    var busca = new URLSearchParams(location.search);
    var termo = busca.get("search") || busca.get("q");
    if (termo) {
        track("Search", {search_string: termo.slice(0, 100)}, {ga4: {search_term: termo.slice(0, 100)}});
    }

    /* ── Cliques: botões marcados, agendamento, contato ───────────────── */
    var recentes = {};
    function umaVez(chave, ms) {
        var agora = Date.now();
        if (recentes[chave] && agora - recentes[chave] < ms) {
            return false;
        }
        recentes[chave] = agora;
        return true;
    }
    d.addEventListener("click", function (ev) {
        var alvo = ev.target && ev.target.closest ? ev.target : null;
        if (!alvo) {
            return;
        }
        var marcado = alvo.closest("[data-gz-track]");
        if (marcado) {
            var nome = marcado.getAttribute("data-gz-track");
            var params = {};
            try {
                params = JSON.parse(marcado.getAttribute("data-gz-params") || "{}");
            } catch (e) {
                params = {};
            }
            if (NOME_VALIDO.test(nome || "") && umaVez("m:" + nome, 3000)) {
                track(nome, params);
            }
            return;
        }
        if (C.schedule) {
            var agenda = null;
            try {
                agenda = alvo.closest(C.schedule);
            } catch (e) {
                agenda = null; // seletor inválido nas configurações
            }
            if (agenda) {
                if (umaVez("agenda", 3000)) {
                    track("Schedule", {content_name: (agenda.textContent || "").trim().slice(0, 60)});
                }
                return;
            }
        }
        if (C.contact) {
            var link = alvo.closest("a[href]");
            var href = link ? link.getAttribute("href") || "" : "";
            var tipo = /^tel:/i.test(href) ? "Telefone" : /^mailto:/i.test(href) ? "E-mail"
                : /wa\.me|whatsapp\.com|^whatsapp:/i.test(href) ? "WhatsApp" : null;
            if (tipo && umaVez("c:" + href, 5000)) {
                track("Contact", {content_name: tipo}, {ga4: {method: tipo}});
            }
        }
    }, true);

    /* ── Visitante engajado: 30 s visível + metade da página rolada ──── */
    if (C.engaged) {
        var chaveEng = "gz_trk_eng";
        var visivelMs = 0, desde = d.visibilityState === "visible" ? Date.now() : null, rolou = 0;
        var checar = function () {
            try {
                if (sessionStorage.getItem(chaveEng)) {
                    return;
                }
            } catch (e) { /* sem sessionStorage: segue */ }
            var total = visivelMs + (desde ? Date.now() - desde : 0);
            if (total >= 30000 && rolou >= 0.5) {
                try {
                    sessionStorage.setItem(chaveEng, "1");
                } catch (e) { /* ignora */ }
                track("EngagedVisitor", {content_name: d.title});
            }
        };
        w.addEventListener("scroll", function () {
            var alto = Math.max(d.documentElement.scrollHeight - w.innerHeight, 1);
            rolou = Math.max(rolou, w.scrollY / alto);
        }, {passive: true});
        d.addEventListener("visibilitychange", function () {
            if (d.visibilityState === "visible") {
                desde = Date.now();
            } else if (desde) {
                visivelMs += Date.now() - desde;
                desde = null;
            }
        });
        setInterval(checar, 5000);
    }

    /* ── Abandono do checkout: parado na etapa por N segundos ─────────── */
    var etapa = (location.pathname.match(/^\/shop\/(checkout|address|payment)/) || [])[1];
    if (C.abandon > 0 && etapa) {
        setTimeout(function () {
            var chaveAb = "gz_trk_ab_" + etapa;
            try {
                if (sessionStorage.getItem(chaveAb)) {
                    return;
                }
                sessionStorage.setItem(chaveAb, "1");
            } catch (e) { /* ignora */ }
            track("AbandonedCheckout", {content_name: etapa});
        }, C.abandon * 1000);
    }
})();
