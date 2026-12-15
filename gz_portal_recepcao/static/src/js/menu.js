/**
 * Gestão de Contratos — menu.js (obra 0811, L1b): a casca. Só MELHORA a página do servidor. Sem JS:
 * ☰ e "Mais" abrem o menu do celular pelo #gz-menu (:target), × e o véu fecham (#gz-conteudo); tema e
 * "Recolher o menu" são formulários (POST /preferencias → cookie gz_rc_tema / gz_rc_menu → 303); a
 * unidade troca pelo botão "Trocar".
 * Com JS:
 *  - o menu do celular (≤ 860 px) vira gaveta modal: abre sem mexer no endereço, o resto fica inerte
 *    (inert), o foco vai para o menu e volta para quem abriu; Esc, × e o véu fecham; passar de 860 px
 *    fecha (UIX-09, BF-08);
 *  - tema e recolher valem na hora (sem recarregar) e são gravados por fetch (fragmento=1); deu erro,
 *    o formulário vai pelo caminho sem JS;
 *  - "/" leva à busca (fora de campo de texto, sem Ctrl/Alt/⌘);
 *  - a unidade troca sozinha quando escolhida com o mouse ou o dedo; no teclado, o botão "Trocar" (no
 *    Windows a seta dispara "change" a cada opção: WCAG 3.2.2).
 * Nada no armazenamento do navegador: as preferências moram no cookie, lidas pelo servidor (CD-V2).
 */
(function () {
    "use strict";

    var CELULAR = "(max-width: 860px)";
    var ESQUEMA = { claro: "light", escuro: "dark" };

    function cada(seletor, fn, raiz) {
        Array.prototype.forEach.call((raiz || document).querySelectorAll(seletor), fn);
    }

    // ── o menu do celular ───────────────────────────────────────────────
    function iniciarMenu() {
        var menu = document.getElementById("gz-menu");
        if (!menu) {
            return;
        }
        var corpo = document.body;
        var origem = null;
        var midia = window.matchMedia ? window.matchMedia(CELULAR) : null;

        function aberto() {
            return corpo.getAttribute("data-gz-menu-aberto") === "1";
        }

        function inerte(ligar) {
            cada(".gz-principal, .gz-baixo, .gz-pular", function (el) {
                el.toggleAttribute("inert", ligar);
            });
            cada("[data-gz-abre-menu]", function (a) {
                a.setAttribute("aria-expanded", ligar ? "true" : "false");
            });
        }

        function abrir(gatilho) {
            if (aberto()) {
                return;
            }
            origem = gatilho || document.activeElement;
            corpo.setAttribute("data-gz-menu-aberto", "1");
            inerte(true);
            var alvo = menu.querySelector('.gz-menu-item[aria-current="page"]')
                || menu.querySelector(".gz-menu-item") || menu;
            alvo.focus();
        }

        function fechar(devolverFoco) {
            if (!aberto()) {
                return;
            }
            corpo.removeAttribute("data-gz-menu-aberto");
            inerte(false);
            if (devolverFoco !== false && origem && typeof origem.focus === "function") {
                origem.focus();
            }
            origem = null;
        }

        cada("[data-gz-abre-menu]", function (a) {
            a.setAttribute("role", "button");
            a.setAttribute("aria-controls", "gz-menu");
            a.setAttribute("aria-expanded", "false");
        });
        document.addEventListener("click", function (evento) {
            var alvo = evento.target.closest ? evento.target.closest("[data-gz-abre-menu], [data-gz-fecha-menu]") : null;
            if (!alvo) {
                return;
            }
            if (alvo.hasAttribute("data-gz-abre-menu")) {
                evento.preventDefault();
                abrir(alvo);
            } else if (aberto()) {
                // aberto pelo endereço (#gz-menu, sem JS ainda), o link segue e fecha pelo :target
                evento.preventDefault();
                fechar();
            }
        });
        document.addEventListener("keydown", function (evento) {
            if (evento.key === " " && evento.target.closest && evento.target.closest("[data-gz-abre-menu]")) {
                evento.preventDefault();   // role="button": o espaço também abre
                abrir(evento.target.closest("[data-gz-abre-menu]"));
                return;
            }
            if (evento.key !== "Escape") {
                return;
            }
            if (aberto()) {
                evento.preventDefault();
                fechar();
            } else if (location.hash === "#gz-menu") {
                location.hash = "gz-conteudo";
            }
        });
        if (midia) {
            var aoMudar = function () {
                if (!midia.matches) {
                    fechar(false);
                }
            };
            if (midia.addEventListener) {
                midia.addEventListener("change", aoMudar);
            } else if (midia.addListener) {
                midia.addListener(aoMudar);
            }
        }
    }

    // ── tema e menu recolhido (CD-V2) ───────────────────────────────────
    function aplicar(nome, valor) {
        var raiz = document.documentElement;
        if (nome === "tema") {
            if (valor === "claro" || valor === "escuro") {
                raiz.setAttribute("data-tema", valor);
            } else {
                raiz.removeAttribute("data-tema");
            }
            var meta = document.querySelector('meta[name="color-scheme"]');
            if (meta) {
                meta.setAttribute("content", ESQUEMA[valor] || "light dark");
            }
        } else if (nome === "menu") {
            var recolhido = valor === "recolhido";
            if (recolhido) {
                document.body.setAttribute("data-menu", "recolhido");
            } else {
                document.body.removeAttribute("data-menu");
            }
            var texto = recolhido ? "Abrir o menu" : "Recolher o menu";
            cada('form[data-gz-preferencia="menu"] button[name="menu"]', function (botao) {
                botao.value = recolhido ? "aberto" : "recolhido";
                botao.setAttribute("title", texto);
                var rotulo = botao.querySelector(".gz-menu-rot");
                if (rotulo) {
                    rotulo.textContent = texto;
                }
            });
        }
    }

    function enviarSemJs(form, nome, valor) {
        var oculto = document.createElement("input");
        oculto.type = "hidden";
        oculto.name = nome;
        oculto.value = valor;
        form.appendChild(oculto);
        form.submit();
    }

    function iniciarPreferencias() {
        document.addEventListener("submit", function (evento) {
            var form = evento.target;
            if (evento.defaultPrevented || !form.matches || !form.matches("form[data-gz-preferencia]")) {
                return;
            }
            var botao = evento.submitter;
            if (!botao || !botao.name || typeof window.fetch !== "function") {
                return;   // navegador antigo: vai pelo caminho sem JS
            }
            evento.preventDefault();
            var nome = botao.name;
            var valor = botao.value;
            aplicar(nome, valor);
            var dados = new FormData(form);
            dados.set(nome, valor);
            dados.set("fragmento", "1");
            fetch(form.getAttribute("action"), { method: "POST", body: dados, credentials: "same-origin" })
                .then(function (resposta) {
                    if (!resposta.ok) {
                        throw new Error("preferência");
                    }
                }).catch(function () {
                    enviarSemJs(form, nome, valor);
                });
        });
    }

    // ── "/" leva à busca ────────────────────────────────────────────────
    function iniciarAtalhoBusca() {
        var campo = document.getElementById("gz-q");
        if (!campo) {
            return;
        }
        document.addEventListener("keydown", function (evento) {
            if (evento.key !== "/" || evento.ctrlKey || evento.metaKey || evento.altKey || evento.defaultPrevented) {
                return;
            }
            var alvo = evento.target;
            if (alvo && (alvo.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(alvo.tagName))) {
                return;
            }
            if (document.querySelector("dialog[open]") || !campo.getClientRects().length) {
                return;
            }
            evento.preventDefault();
            campo.focus();
            campo.select();
        });
    }

    // ── a unidade: sozinha só pelo mouse ou pelo dedo ───────────────────
    function iniciarUnidade() {
        cada("select[data-gz-trocar-unidade]", function (lista) {
            var form = lista.form;
            if (!form) {
                return;
            }
            var peloPonteiro = false;
            lista.addEventListener("pointerdown", function () { peloPonteiro = true; });
            lista.addEventListener("keydown", function () { peloPonteiro = false; });
            lista.addEventListener("change", function () {
                if (!peloPonteiro) {
                    return;
                }
                if (typeof form.requestSubmit === "function") {
                    form.requestSubmit();
                } else {
                    form.submit();
                }
            });
        });
    }

    function iniciar() {
        iniciarMenu();
        iniciarPreferencias();
        iniciarAtalhoBusca();
        iniciarUnidade();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
