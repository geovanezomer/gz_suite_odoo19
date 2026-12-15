/** @odoo-module **/
// gz_portal — a casca: lateral, gaveta no celular e tema.
//
// Vanilla de propósito. Não há estado a sincronizar com o servidor,
// não há componente a reutilizar, e OWL aqui seria peso sem função.
// O que muda é uma classe no contêiner e um atributo no <html>.
//
// O tema PERSISTE em localStorage: portal que a pessoa abre toda
// semana não pode perguntar o tema toda vez. `prefers-color-scheme`
// é o ponto de partida quando ainda não há escolha salva.

(function () {
    "use strict";

    function iniciar() {
        var casca = document.getElementById("gzp-casca");
        if (!casca) { return; }

        var CHAVE = "gzp-tema";
        var raiz = document.documentElement;

        function aplicarTema(escuro) {
            raiz.setAttribute("data-gzp-tema", escuro ? "escuro" : "claro");
            var icone = document.getElementById("gzp-icone-tema");
            if (icone) { icone.className = escuro ? "fa fa-sun-o" : "fa fa-moon-o"; }
        }

        var salvo = null;
        try { salvo = window.localStorage.getItem(CHAVE); } catch (e) { /* modo privado */ }
        var escuro = salvo ? salvo === "escuro"
            : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
        aplicarTema(escuro);

        var btnTema = document.getElementById("gzp-btn-tema");
        if (btnTema) {
            btnTema.addEventListener("click", function () {
                escuro = !escuro;
                aplicarTema(escuro);
                try { window.localStorage.setItem(CHAVE, escuro ? "escuro" : "claro"); } catch (e) { /* ignora */ }
            });
        }

        var btnEncolher = document.getElementById("gzp-btn-encolher");
        if (btnEncolher) {
            var encolhida = false;
            try { encolhida = window.localStorage.getItem("gzp-lateral") === "encolhida"; } catch (e) { /* ignora */ }
            if (encolhida) { casca.classList.add("encolhida"); }
            btnEncolher.addEventListener("click", function () {
                var agora = casca.classList.toggle("encolhida");
                try { window.localStorage.setItem("gzp-lateral", agora ? "encolhida" : "aberta"); } catch (e) { /* ignora */ }
            });
        }

        var btnMenu = document.getElementById("gzp-btn-menu");
        var sombra = document.getElementById("gzp-sombra");
        if (btnMenu) { btnMenu.addEventListener("click", function () { casca.classList.toggle("menu-aberto"); }); }
        if (sombra) { sombra.addEventListener("click", function () { casca.classList.remove("menu-aberto"); }); }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
