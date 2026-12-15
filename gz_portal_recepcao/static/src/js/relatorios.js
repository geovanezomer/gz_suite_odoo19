/* Gestão de Contratos — relatorios.js (obra 0811, lote REL). Dono: REL (PLANO.md §5.2).
   As telas "Relatórios de contratos" e "Auditoria". Só MELHORA: sem JavaScript tudo funciona (os
   filtros são um formulário GET com "Visualizar"; a pergunta "Você já enviou…?" aparece na próxima vez
   que a página abrir, porque o servidor sabe do download; "Ainda não" é um link).

   1. Chip escolhido com o mouse ou o dedo atualiza a tela na hora (como no mockup). Pelo teclado, não:
      a seta num grupo de rádios marca o próximo a cada toque, e a página recarregaria a cada passo
      (WCAG 3.2.2) — no teclado vale o "Visualizar". "Intervalo" não envia: mostra as datas (CSS) e
      leva o foco à data "De".
   2. Logo depois de baixar o PDF ou o pacote, a pergunta deste arquivo aparece (#gz-rel-enviou-js).
   3. "Ainda não" fecha a pergunta e diz o que fazer, sem recarregar (sem JS, o link recarrega a página
      com o mesmo aviso e esconde a pergunta só desta vez).
   Nada de estilo pelo JS (só o atributo hidden), nada guardado no navegador. */
(function () {
    "use strict";

    //: quanto esperar depois do envio do formulário de baixar (o arquivo começa a baixar e a página fica)
    var ESPERA_DOWNLOAD_MS = 1200;
    //: o "change" do rádio que vem até este tanto depois de um toque/clique foi escolha com o ponteiro
    var JANELA_PONTEIRO_MS = 1500;

    function cada(seletor, raiz, funcao) {
        Array.prototype.forEach.call((raiz || document).querySelectorAll(seletor), funcao);
    }

    function enviar(form) {
        if (typeof form.requestSubmit === "function") {
            form.requestSubmit();
        } else {
            form.submit();
        }
    }

    // ── 1. filtros (Relatório de, Período; na Auditoria, Ação e Período) ──────────────────────────
    function iniciarFiltros() {
        cada("form[data-gz-rel-filtros]", document, function (form) {
            var ponteiro = 0;
            form.addEventListener("pointerdown", function () {
                ponteiro = Date.now();
            });
            form.addEventListener("change", function (evento) {
                var campo = evento.target;
                if (!campo || !campo.classList || !campo.classList.contains("gz-chip-radio")) {
                    return;
                }
                var comPonteiro = Date.now() - ponteiro <= JANELA_PONTEIRO_MS;
                if (campo.value === "intervalo") {
                    var de = form.querySelector(".gz-rel-intervalo input[type=date]");
                    if (comPonteiro && de) {
                        de.focus();
                    }
                    return;
                }
                if (comPonteiro) {
                    enviar(form);
                }
            });
        });
    }

    // ── 2. a pergunta deste arquivo, logo depois de baixar ────────────────────────────────────────
    function mostrarPergunta() {
        var faixa = document.getElementById("gz-rel-enviou-js");
        var depois = document.getElementById("gz-rel-depois");
        if (!faixa) {
            return;
        }
        faixa.hidden = false;
        if (depois) {
            depois.hidden = true;
        }
    }

    function iniciarDownload() {
        cada("form[data-gz-exportar-form]", document, function (form) {
            form.addEventListener("submit", function () {
                window.setTimeout(mostrarPergunta, ESPERA_DOWNLOAD_MS);
            });
        });
    }

    // ── 3. "Ainda não" ────────────────────────────────────────────────────────────────────────────
    function iniciarAindaNao() {
        document.addEventListener("click", function (evento) {
            var alvo = evento.target;
            var botao = alvo && alvo.closest ? alvo.closest("[data-gz-enviou-depois]") : null;
            var faixa = botao ? botao.closest("[data-gz-enviou-faixa]") : null;
            if (!faixa) {
                return;
            }
            evento.preventDefault();
            faixa.hidden = true;
            var depois = document.getElementById("gz-rel-depois");
            if (depois) {
                depois.hidden = false;
            }
        });
    }

    function iniciar() {
        iniciarFiltros();
        iniciarDownload();
        iniciarAindaNao();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
