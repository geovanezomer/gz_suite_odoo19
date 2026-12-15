/**
 * Gestão de Contratos (gz_portal_recepcao, R1) — o JavaScript só MELHORA a página montada no
 * servidor (sem ele, tudo abre e lê do mesmo jeito):
 *  - o contador "Sessão fecha em mm:ss sem uso" (o servidor é quem fecha: a conta aqui é só a cara);
 *    a 1 minuto, o aviso com "Continuar" (POST com o token do formulário) ou "Sair";
 *  - o aviso "Sem internet";
 *  - a gaveta "Histórico e notas" (o mesmo endereço do botão, com ?fragmento=1);
 *  - na conferência: troca de foto (a imagem só é pedida ao servidor quando aparece — cada abertura
 *    fica registrada), zoom e girar (FR6: com zoom, a foto se arrasta com o mouse e com o dedo —
 *    a "mãozinha"; Ctrl + roda amplia; trocar de foto ou voltar ao zoom 1 centraliza), e o
 *    checklist que destaca a foto e o dado a comparar.
 * Sem dado pessoal em armazenamento PERMANENTE do navegador (nada de localStorage nem cache).
 * FR15 (dono, 26/10): o RASCUNHO dos formulários (data-gz-rascunho) fica no sessionStorage da aba:
 * mudar de tela ou de aplicativo e voltar não apaga o que foi digitado. Some ao enviar, ao sair
 * ("Sair"), ao fechar a aba e em 8 horas. Fotos, arquivos e tokens nunca entram.
 */
(function () {
    "use strict";
    // obra 0811 (L1b): a marca "tem JS" nasce primeiro — o CSS das telas (.gz-js …) e os testes
    // (test_fr12_tours) dependem dela antes de qualquer outra coisa
    document.documentElement.classList.add("gz-js");

    function cada(seletor, raiz, fn) {
        Array.prototype.forEach.call((raiz || document).querySelectorAll(seletor), fn);
    }

    // ── sessão ─────────────────────────────────────────────────────────
    function iniciarSessao() {
        var relogio = document.querySelector(".gz-relogio");
        if (!relogio) {
            return;
        }
        var total = parseInt(relogio.getAttribute("data-segundos"), 10) || 7200;
        var fim = Date.now() + total * 1000;
        var dialogo = document.getElementById("gz-dlg-sessao");
        var avisou = false;

        function mostrar(segundos) {
            var m = Math.floor(segundos / 60);
            var s = segundos % 60;
            relogio.textContent = (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
        }

        function tique() {
            var restam = Math.max(0, Math.round((fim - Date.now()) / 1000));
            mostrar(restam);
            if (restam <= 60 && !avisou && dialogo && typeof dialogo.showModal === "function") {
                avisou = true;
                dialogo.showModal();
            }
            if (restam <= 0) {
                window.location.assign("/recepcao/contratos");
                return;
            }
            window.setTimeout(tique, 1000);
        }

        // BUG (dono, 12/11): o botão do AVISO de sessão tem atributo próprio e é procurado DENTRO do aviso.
        // Antes era o primeiro `[data-gz-continuar]` da página — no Contrato novo, o "Continuar" do passo 1,
        // que renovava a sessão sem token e mandava para a página inicial.
        var continuar = dialogo && dialogo.querySelector("[data-gz-sessao-continuar]");
        if (continuar) {
            var renovar = function () {
                var corpo = new URLSearchParams();
                corpo.set("csrf_token", continuar.getAttribute("data-csrf") || "");
                fetch("/recepcao/contratos/continuar", {
                    method: "POST", credentials: "same-origin", body: corpo,
                    headers: { "Content-Type": "application/x-www-form-urlencoded" },
                }).then(function (resposta) {
                    if (!resposta.ok) {
                        throw new Error("sessão");
                    }
                    return resposta.json();
                }).then(function (dados) {
                    fim = Date.now() + ((dados && dados.segundos) || total) * 1000;
                    avisou = false;
                    if (dialogo && dialogo.open) {
                        dialogo.close();
                    }
                }).catch(function () {
                    window.location.assign("/recepcao/contratos");
                });
            };
            continuar.addEventListener("click", renovar);
            // BF-19 (obra 0811): Esc no aviso = "Continuar" (renova); antes, o Esc só fechava o aviso
            // e a sessão caía sem aviso nenhum
            if (dialogo) {
                dialogo.addEventListener("cancel", function (evento) {
                    evento.preventDefault();
                    renovar();
                });
            }
        }
        tique();
    }

    // ── sem internet ───────────────────────────────────────────────────
    function iniciarConexao() {
        var faixa = document.getElementById("gz-offline");
        if (!faixa) {
            return;
        }
        function atualizar() {
            faixa.hidden = navigator.onLine !== false;
        }
        window.addEventListener("online", atualizar);
        window.addEventListener("offline", atualizar);
        atualizar();
    }

    // ── gaveta "Histórico e notas" ─────────────────────────────────────
    function iniciarGaveta() {
        var gaveta = document.getElementById("gz-gaveta");
        var fundo = document.querySelector(".gz-gaveta-fundo");
        if (!gaveta || !fundo) {
            return;
        }
        var origem = null;

        // UIX-09 / BF-08 (obra 0811): com a gaveta aberta, o resto da página fica inerte — o Tab
        // não sai para trás do véu (o atributo hidden da gaveta continua: os testes usam)
        function inerte(ligar) {
            cada(".gz-app, .gz-pular", document, function (el) {
                el.toggleAttribute("inert", ligar);
            });
        }

        function fechar() {
            gaveta.hidden = true;
            fundo.hidden = true;
            gaveta.innerHTML = "";
            inerte(false);
            if (origem) {
                origem.focus();
                origem = null;
            }
        }

        document.addEventListener("click", function (evento) {
            var botao = evento.target.closest("[data-gz-gaveta]");
            if (botao) {
                evento.preventDefault();
                origem = botao;
                fetch(botao.getAttribute("data-gz-gaveta"), { credentials: "same-origin" })
                    .then(function (resposta) {
                        if (!resposta.ok) {
                            throw new Error("gaveta");
                        }
                        return resposta.text();
                    }).then(function (html) {
                        var modelo = document.createElement("template");
                        modelo.innerHTML = html;
                        gaveta.replaceChildren(modelo.content);
                        gaveta.hidden = false;
                        fundo.hidden = false;
                        inerte(true);
                        gaveta.focus();
                    }).catch(function () {
                        window.location.assign(botao.getAttribute("href"));
                    });
                return;
            }
            if (evento.target.closest("[data-gz-fechar-gaveta]")) {
                evento.preventDefault();
                fechar();
            }
        });
        document.addEventListener("keydown", function (evento) {
            if (evento.key === "Escape" && !gaveta.hidden) {
                fechar();
            }
        });
    }

    // FR13: a pergunta de segunda-feira vem aberta na página (funciona sem JS); com JS, vira modal.
    function iniciarPerguntaEnvio() {
        var dlg = document.querySelector("dialog[data-gz-abrir-modal]");
        if (!dlg || typeof dlg.showModal !== "function") {
            return;
        }
        try {
            dlg.close();
            dlg.showModal();
        } catch (e) {
            dlg.setAttribute("open", "open");
        }
        // 2610n (dono): nenhum botão vem escolhido — o foco fica no título, e um Enter
        // esquecido não grava "Sim" (o showModal punha o foco no primeiro botão)
        var titulo = dlg.querySelector("h2");
        if (titulo) {
            titulo.setAttribute("tabindex", "-1");
            titulo.focus();
        }
    }

    // ── FR15: rascunho dos formulários (sessionStorage da aba) ──────────
    var RASCUNHO_HORAS = 8;
    var FORA_DO_RASCUNHO = /^(csrf_token|ato|versao|etapa|modo)$|_b64$/;

    // UIX-08 (obra 0811): a UNIDADE na chave — o endereço do Contrato novo é o mesmo nas 5 unidades
    // e a troca no topo não pode trazer o que foi digitado para outra unidade
    function rascunhoChave() {
        var u = document.body.getAttribute("data-gz-u") || "0";
        var unidade = document.body.getAttribute("data-gz-unidade") || "0";
        return "gzrc-rascunho:" + u + ":" + unidade + ":" + location.pathname;
    }

    function rascunhoCampos(form) {
        return Array.prototype.filter.call(form.elements, function (el) {
            if (!el.name || el.disabled || FORA_DO_RASCUNHO.test(el.name)) {
                return false;
            }
            if (el.closest && el.closest("fieldset[disabled]")) {
                return false;
            }
            return ["file", "hidden", "password", "submit", "button"].indexOf(el.type) < 0;
        });
    }

    function rascunhoLer(form) {
        var dados = {};
        rascunhoCampos(form).forEach(function (el) {
            var lista = dados[el.name] || (dados[el.name] = []);
            if (el.type === "checkbox" || el.type === "radio") {
                lista.push(el.checked ? el.value : null);
            } else {
                lista.push(el.value);
            }
        });
        return dados;
    }

    // 12/11 (dono): "Começar do zero" desliga o rascunho desta página até ela sair — senão o
    // `visibilitychange` da saída (e o salvamento atrasado) gravava de novo o que estava na tela
    var rascunhoParado = false;

    function rascunhoGuardar(form) {
        if (rascunhoParado) {
            return;
        }
        try {
            sessionStorage.setItem(rascunhoChave(), JSON.stringify(
                {quando: Date.now(), dados: rascunhoLer(form)}));
        } catch (e) { /* sem armazenamento: segue sem rascunho */ }
    }

    function rascunhoApagarTudo() {
        try {
            for (var i = sessionStorage.length - 1; i >= 0; i--) {
                var k = sessionStorage.key(i);
                if (k && k.indexOf("gzrc-rascunho:") === 0) {
                    sessionStorage.removeItem(k);
                }
            }
        } catch (e) { /* nada a apagar */ }
    }

    function rascunhoRestaurar(form, guardado) {
        var dados = guardado.dados || {};
        // as listas que crescem ("+ Adicionar dependente"): cria os blocos que faltam
        var mais = form.querySelector("[data-gz-add-dep]");
        var nomeDep = dados.dep_nome || [];
        var existentes = rascunhoCampos(form).filter(function (el) { return el.name === "dep_nome"; });
        for (var n = existentes.length; mais && n < nomeDep.length; n++) {
            mais.click();
        }
        var vistos = {};
        rascunhoCampos(form).forEach(function (el) {
            var lista = dados[el.name];
            if (!lista) {
                return;
            }
            var i = vistos[el.name] = (vistos[el.name] === undefined ? 0 : vistos[el.name] + 1);
            if (i >= lista.length) {
                return;
            }
            if (el.type === "checkbox" || el.type === "radio") {
                el.checked = lista[i] !== null && lista[i] === el.value;
            } else if (lista[i] !== null && lista[i] !== undefined) {
                el.value = lista[i];
            }
            el.dispatchEvent(new Event("input", {bubbles: true}));
            el.dispatchEvent(new Event("change", {bubbles: true}));
        });
        var aviso = document.createElement("div");
        aviso.className = "gz-rascunho-aviso";
        aviso.setAttribute("role", "status");
        aviso.innerHTML = "Recuperamos o que você tinha digitado aqui. ";
        var limpar = document.createElement("button");
        limpar.type = "button";
        limpar.className = "gz-btn-mini gz-btn-contorno";
        limpar.textContent = "Começar do zero";
        limpar.addEventListener("click", function () {
            rascunhoParado = true;
            try { sessionStorage.removeItem(rascunhoChave()); } catch (e) { /* ok */ }
            form.reset();
            location.reload();
        });
        aviso.appendChild(limpar);
        // dono (10/11): o aviso fica no cabeçalho, ao lado do "Como funciona" — não vira uma coluna a
        // mais dentro do formulário; sem cabeçalho, segue no topo do formulário como antes
        var cab = document.querySelector(".gz-conteudo .gz-cab");
        var ajuda = cab && cab.querySelector(":scope > .gz-ajuda");
        if (cab) {
            aviso.classList.add("gz-rascunho-no-cab");
            cab.insertBefore(aviso, ajuda || null);
        } else {
            form.insertBefore(aviso, form.firstChild);
        }
    }

    // as páginas de "deu certo" (o que foi digitado já foi gravado no servidor)
    var AVISOS_DE_SUCESSO = ["editado", "editado_papel", "saida_salvo", "saida_enviado",
                             "corrigido", "devolvido", "repetido"];

    function iniciarRascunho() {
        cada("form.gz-sair-form, #gz-form-sair", document, function (f) {
            f.addEventListener("submit", rascunhoApagarTudo);
        });
        var aviso = new URLSearchParams(location.search).get("aviso");
        if (AVISOS_DE_SUCESSO.indexOf(aviso) >= 0 ||
                /^\/recepcao\/contratos\/(contrato|saida)\/\d+$/.test(location.pathname)) {
            rascunhoApagarTudo();
        }
        var form = document.querySelector("form[data-gz-rascunho]");
        if (!form) {
            return;
        }
        var guardado = null;
        try {
            guardado = JSON.parse(sessionStorage.getItem(rascunhoChave()) || "null");
        } catch (e) {
            guardado = null;
        }
        if (guardado && Date.now() - (guardado.quando || 0) > RASCUNHO_HORAS * 3600 * 1000) {
            try { sessionStorage.removeItem(rascunhoChave()); } catch (e) { /* ok */ }
            guardado = null;
        }
        if (guardado && form.hasAttribute("data-gz-rascunho-novo")) {
            rascunhoRestaurar(form, guardado);
        }
        var espera = null;
        function agendar() {
            clearTimeout(espera);
            espera = setTimeout(function () { rascunhoGuardar(form); }, 400);
        }
        form.addEventListener("input", agendar);
        form.addEventListener("change", agendar);
        document.addEventListener("visibilitychange", function () {
            if (document.visibilityState === "hidden") {
                rascunhoGuardar(form);
            }
        });
        form.addEventListener("submit", function (evento) {
            clearTimeout(espera);
            // "Revisar"/"Buscar" ainda não gravam nada: o rascunho fica até o envio final
            var botao = evento.submitter;
            // 2611a (BF-01): "voltar" também não grava nada — o rascunho fica
            if (botao && ["revisar", "buscar", "editar", "voltar"].indexOf(botao.value) >= 0) {
                rascunhoGuardar(form);
                return;
            }
            try { sessionStorage.removeItem(rascunhoChave()); } catch (e) { /* ok */ }
        });
    }

    // 29/10/2026: rede de segurança — o navegador recusa o envio por um campo que NÃO aparece
    // na tela (escondido) e não mostra nada ("cliquei e nada aconteceu"). Aqui o problema vira
    // uma mensagem visível acima dos botões, com o nome do campo e o que está errado.
    function visivel(el) {
        return Boolean(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
    }
    function rotuloDoCampo(el) {
        var rotulo = el.labels && el.labels[0] ? el.labels[0].textContent : "";
        return (rotulo || el.getAttribute("aria-label") || el.getAttribute("placeholder")
                || el.name || "um campo").replace(/\s+/g, " ").trim();
    }
    function iniciarCampoEscondido() {
        document.addEventListener("invalid", function (evento) {
            var el = evento.target;
            var form = el && el.form;
            if (!form || visivel(el)) {
                return;
            }
            var caixa = form.querySelector(".gz-erros");
            if (!caixa) {
                caixa = document.createElement("div");
                caixa.className = "gz-erros";
                caixa.setAttribute("role", "alert");
                form.insertBefore(caixa, form.firstChild);
            }
            caixa.hidden = false;
            caixa.textContent = "Não deu para enviar: o campo \u201c" + rotuloDoCampo(el)
                + "\u201d está com um problema (" + (el.validationMessage || "valor inválido")
                + "), mas ele está escondido. Confira as opções marcadas acima (por exemplo, "
                + "\u201cNão tem e-mail\u201d) ou apague o que foi digitado nele.";
            caixa.scrollIntoView({block: "center"});
        }, true);
    }

    // obra 0811 · L4 (item 4): o CEP é buscado pelo SERVIDOR — o código mora no
    // contrato_dependentes.js (POST /recepcao/contratos/cep); a página não fala com o viacep.

    function iniciar() {
        // depois dos outros scripts da página (o "+ Adicionar dependente" já tem o clique)
        setTimeout(iniciarRascunho, 0);
        iniciarCampoEscondido();
        iniciarPerguntaEnvio();
        iniciarSessao();
        iniciarConexao();
        iniciarGaveta();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
