/**
 * Gestão de Contratos (gz_portal_recepcao) — conferencia.js (obra 0811, lote L3). Só MELHORA a página
 * do servidor: sem JS, todo formulário envia e o servidor confere tudo de novo.
 *
 *  - "um clique só": o botão CLICADO fica desligado depois do envio (o servidor também ignora o
 *    repetido); ao voltar pelo "Voltar" do navegador (página restaurada), tudo religa;
 *  - a ficha: as fotos (abas, zoom, girar, arrastar com o mouse e o dedo, Ctrl + roda, e — com zoom —
 *    as SETAS do teclado no visor, BF-20), o destaque do item (foto e dado), o checklist
 *    (Confere/Não, os 4 números da UC SEM veredito — quem confere é o servidor —, a contagem e a
 *    barra, "Aprovar e abrir o próximo" só com tudo conferido, o diálogo "Aprovar o contrato de…"),
 *    "Algo não confere…" num <dialog> (sem JS, a página /algo), e a foto que sobe pela ficha
 *    reduzida a 1600 px antes de ir (BF-16);
 *  - a nota da gaveta sem sair da página; a câmera do balcão; o acompanhar da assinatura.
 * Vindas do area.js nesta obra (UIX §5.5): o visor, o destaque e o "Upload da …".
 * Sem dado pessoal no armazenamento do navegador: só as marcas do checklist na aba (sessionStorage),
 * nunca a UC digitada. Pode ser carregado de novo na mesma página (o teste do 2610n faz isso): os
 * ouvintes do documento entram uma vez; cada formulário novo é preparado uma vez.
 */
(function () {
    "use strict";

    var raiz = document.documentElement;
    raiz.classList.add("gz-js");
    var PRIMEIRA = !window.gzConferenciaPronta;
    window.gzConferenciaPronta = true;
    var LADO_MAXIMO = 1600;
    var PASSO_SETA = 40;

    function cada(seletor, base, fn) {
        Array.prototype.forEach.call((base || document).querySelectorAll(seletor), fn);
    }

    function semMovimento() {
        return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }

    // ── um clique só ───────────────────────────────────────────────────
    function iniciarUmClique() {
        document.addEventListener("submit", function (evento) {
            var form = evento.target;
            if (evento.defaultPrevented || !form || !form.querySelector) {
                return;
            }
            var clicado = evento.submitter;
            var botao = clicado && clicado.hasAttribute("data-gz-uma-vez") ? clicado
                : form.querySelector("[data-gz-uma-vez]");
            if (!botao) {
                return;
            }
            if (form.getAttribute("data-gz-enviando") === "1") {
                evento.preventDefault();
                return;
            }
            form.setAttribute("data-gz-enviando", "1");
            window.setTimeout(function () {
                botao.disabled = true;
                botao.setAttribute("data-gz-desligou", "1");
                // V6 (T2/UXA-10): o estado ocupado (o CSS gira um sinal; o leitor de tela ouve "ocupado")
                botao.setAttribute("aria-busy", "true");
            }, 0);
        }, true);
        // a página volta do cache do navegador ("Voltar"): o que o JS desligou religa
        window.addEventListener("pageshow", function (evento) {
            if (!evento.persisted) {
                return;
            }
            cada("form[data-gz-enviando]", document, function (f) { f.removeAttribute("data-gz-enviando"); });
            cada("form[data-gz-confirmado]", document, function (f) { f.removeAttribute("data-gz-confirmado"); });
            cada("[data-gz-desligou]", document, function (b) {
                b.disabled = false;
                b.removeAttribute("data-gz-desligou");
                b.removeAttribute("aria-busy");
            });
            cada("[data-gz-rotulo-antes]", document, function (s) {
                s.textContent = s.getAttribute("data-gz-rotulo-antes");
                s.removeAttribute("data-gz-rotulo-antes");
            });
            cada("#gz-conf-form", document, function (f) {
                if (f.gzAtualizar) {
                    f.gzAtualizar();
                }
            });
        });
    }

    // ── o visor das fotos ─────────────────────────────────────────────
    function estadoDo(visor) {
        if (!visor.gzEstado) {
            visor.gzEstado = { zoom: 1, giro: 0, x: 0, y: 0, arrasto: null };
        }
        return visor.gzEstado;
    }

    function painelAtivo(visor) {
        return visor.querySelector(".gz-visor-painel:not([hidden])");
    }

    function giroAtivo(visor) {
        var painel = painelAtivo(visor);
        return painel && painel.querySelector(".gz-visor-giro");
    }

    function limitar(visor, estado, giro) {
        // até a metade da foto ampliada para cada lado: a foto nunca some do visor
        var img = giro && giro.querySelector("img");
        var largura = img ? img.offsetWidth : visor.clientWidth;
        var altura = img ? img.offsetHeight : visor.clientHeight;
        if (estado.giro % 180) {
            var troca = largura;
            largura = altura;
            altura = troca;
        }
        var limX = largura * estado.zoom / 2;
        var limY = altura * estado.zoom / 2;
        estado.x = Math.round(Math.min(limX, Math.max(-limX, estado.x)));
        estado.y = Math.round(Math.min(limY, Math.max(-limY, estado.y)));
    }

    function aplicar(visor) {
        var estado = estadoDo(visor);
        var giro = giroAtivo(visor);
        if (estado.zoom <= 1) {
            estado.x = 0;
            estado.y = 0;
        }
        visor.classList.toggle("gz-visor-zoom", estado.zoom > 1 && !!giro);
        if (giro) {
            limitar(visor, estado, giro);
            giro.style.transform = "translate(" + estado.x + "px, " + estado.y + "px) scale("
                + estado.zoom + ") rotate(" + estado.giro + "deg)";
        }
    }

    function zoom(visor, passo) {
        var estado = estadoDo(visor);
        estado.zoom = Math.min(3, Math.max(0.6, Math.round((estado.zoom + passo * 0.2) * 10) / 10));
        aplicar(visor);
    }

    function mostrarFoto(campo) {
        var visor = document.querySelector(".gz-visor");
        if (!visor || !campo) {
            return;
        }
        var alvo = visor.querySelector('[data-gz-painel="' + campo + '"]');
        if (!alvo) {
            return;
        }
        cada(".gz-visor-painel", visor, function (painel) { painel.hidden = painel !== alvo; });
        cada("[data-gz-foto]", document, function (aba) {
            var ligada = aba.getAttribute("data-gz-foto") === campo;
            aba.classList.toggle("gz-ftab-on", ligada);
            aba.setAttribute("aria-pressed", ligada ? "true" : "false");
        });
        var midia = alvo.querySelector("[data-src]");
        if (midia && !midia.getAttribute("src")) {
            midia.setAttribute("src", midia.getAttribute("data-src"));
        }
        var estado = estadoDo(visor);
        estado.zoom = 1;
        estado.giro = 0;
        estado.x = 0;
        estado.y = 0;
        estado.arrasto = null;
        visor.classList.remove("gz-visor-arrastando");
        aplicar(visor);
    }

    function destacar(item) {
        cada("[data-gz-item]", document, function (outro) {
            var ligado = outro === item;
            outro.classList.toggle("gz-item-on", ligado);
            outro.setAttribute("aria-pressed", ligado ? "true" : "false");
        });
        var dados = (item.getAttribute("data-gz-dados") || "").split(" ").filter(Boolean);
        cada("[data-gz-hl]", document, function (campo) {
            campo.classList.toggle("gz-hl-on", dados.indexOf(campo.getAttribute("data-gz-hl")) >= 0);
        });
        mostrarFoto(item.getAttribute("data-gz-foto-item"));
    }

    function soltar(evento) {
        var visor = document.querySelector(".gz-visor");
        var estado = visor && estadoDo(visor);
        if (!estado || !estado.arrasto || evento.pointerId !== estado.arrasto.id) {
            return;
        }
        estado.arrasto = null;
        visor.classList.remove("gz-visor-arrastando");
        try {
            visor.releasePointerCapture(evento.pointerId);
        } catch (erro) {
            // o ponteiro já foi solto
        }
    }

    function iniciarVisor() {
        document.addEventListener("click", function (evento) {
            var alvo = evento.target.closest ? evento.target : null;
            if (!alvo) {
                return;
            }
            var aba = alvo.closest("[data-gz-foto]");
            var botaoZoom = alvo.closest("[data-gz-zoom]");
            var girar = alvo.closest("[data-gz-girar]");
            var item = alvo.closest("[data-gz-item]");
            var visor = document.querySelector(".gz-visor");
            if (aba) {
                mostrarFoto(aba.getAttribute("data-gz-foto"));
            } else if (botaoZoom && visor) {
                zoom(visor, parseInt(botaoZoom.getAttribute("data-gz-zoom"), 10) || 0);
            } else if (girar && visor) {
                estadoDo(visor).giro = (estadoDo(visor).giro + 90) % 360;
                aplicar(visor);
            } else if (item) {
                destacar(item);
            }
        });
        // arrastar com o mouse e com o dedo (pointer events), só com zoom (FR6)
        document.addEventListener("pointerdown", function (evento) {
            var visor = evento.target.closest && evento.target.closest(".gz-visor");
            if (!visor) {
                return;
            }
            var estado = estadoDo(visor);
            if (estado.zoom <= 1 || !giroAtivo(visor)
                    || (evento.pointerType === "mouse" && evento.button !== 0)) {
                return;
            }
            estado.arrasto = { id: evento.pointerId, x: evento.clientX - estado.x, y: evento.clientY - estado.y };
            try {
                visor.setPointerCapture(evento.pointerId);
            } catch (erro) {
                // sem captura: o arrasto continua enquanto o ponteiro estiver no visor
            }
            visor.classList.add("gz-visor-arrastando");
            evento.preventDefault();
        });
        document.addEventListener("pointermove", function (evento) {
            var visor = document.querySelector(".gz-visor");
            var estado = visor && estadoDo(visor);
            if (!estado || !estado.arrasto || evento.pointerId !== estado.arrasto.id) {
                return;
            }
            estado.x = evento.clientX - estado.arrasto.x;
            estado.y = evento.clientY - estado.arrasto.y;
            aplicar(visor);
            evento.preventDefault();
        });
        document.addEventListener("pointerup", soltar);
        document.addEventListener("pointercancel", soltar);
        document.addEventListener("lostpointercapture", soltar, true);
        // BF-20: com o foco no visor, as setas movem a foto ampliada; + e − ampliam
        document.addEventListener("keydown", function (evento) {
            var visor = evento.target.classList && evento.target.classList.contains("gz-visor") ? evento.target : null;
            if (!visor || evento.altKey || evento.ctrlKey || evento.metaKey) {
                return;
            }
            var estado = estadoDo(visor);
            var passo = evento.shiftKey ? PASSO_SETA * 3 : PASSO_SETA;
            var mover = { ArrowLeft: [passo, 0], ArrowRight: [-passo, 0], ArrowUp: [0, passo], ArrowDown: [0, -passo] }[evento.key];
            if (evento.key === "+" || evento.key === "=") {
                zoom(visor, 1);
            } else if (evento.key === "-") {
                zoom(visor, -1);
            } else if (mover && estado.zoom > 1 && giroAtivo(visor)) {
                estado.x += mover[0];
                estado.y += mover[1];
                aplicar(visor);
            } else {
                return;
            }
            evento.preventDefault();
        });
    }

    function prepararVisor() {
        // a roda com Ctrl (e o "pinçar" do touchpad) amplia; a roda sozinha rola a página
        cada(".gz-visor", document, function (visor) {
            if (visor.gzRoda) {
                return;
            }
            visor.gzRoda = true;
            visor.addEventListener("wheel", function (evento) {
                if (!evento.ctrlKey || !giroAtivo(visor)) {
                    return;
                }
                evento.preventDefault();
                zoom(visor, evento.deltaY < 0 ? 1 : -1);
            }, { passive: false });
        });
    }

    // ── o checklist e o Aprovar ────────────────────────────────────────
    function faltaTexto(faltam, total) {
        if (!faltam) {
            return "Tudo conferido";
        }
        return faltam === 1 ? "Falta 1 de " + total : "Faltam " + faltam + " de " + total;
    }

    function prepararChecklist(form) {
        if (!form || form.gzAtualizar) {
            return;
        }
        var aprovar = form.querySelector("[data-gz-aprovar]");
        var avisoNao = form.querySelector(".gz-aviso-nao");
        var uc = form.querySelector('input[name="uc4"]');
        // V6-FICHA F2: a contagem do cabeçalho e a do rótulo do Aprovar desligado
        var contagens = form.querySelectorAll("[data-gz-contagem]");
        var barra = form.querySelector("progress.gz-prog");
        var dialogo = form.querySelector("#gz-dlg-aprovar");
        var itens = form.querySelectorAll(".gz-chk");

        function digitosUc() {
            if (!uc) {
                return "";
            }
            var digitos = (uc.value || "").replace(/\D/g, "").slice(0, 4);
            if (uc.value !== digitos) {
                uc.value = digitos;
            }
            return digitos;
        }

        function valorDo(item) {
            if (item.contains(uc)) {
                return digitosUc().length === 4 ? "sim" : "";
            }
            var marcado = item.querySelector("input[type=radio]:checked");
            return marcado ? marcado.value : "";
        }

        function atualizar() {
            var feitos = 0;
            var algumNao = false;
            Array.prototype.forEach.call(itens, function (item) {
                var valor = valorDo(item);
                var ehUc = item.contains(uc);
                item.classList.toggle("gz-chk-ok", valor === "sim" && !ehUc);
                item.classList.toggle("gz-chk-feito", valor === "sim" && ehUc);
                item.classList.toggle("gz-chk-mal", valor === "nao");
                feitos += valor === "sim" ? 1 : 0;
                algumNao = algumNao || valor === "nao";
            });
            var total = itens.length;
            if (barra) {
                barra.max = total;
                barra.value = feitos;
            }
            var texto = faltaTexto(total - feitos, total);
            Array.prototype.forEach.call(contagens, function (contagem) {
                if (contagem.textContent !== texto) {
                    contagem.textContent = texto;
                }
            });
            if (uc) {
                var pronto = form.querySelector(".gz-uc-ok");
                if (pronto) {
                    pronto.textContent = digitosUc().length === 4
                        ? "Anotado. O sistema confere os 4 números quando você aprovar." : "";
                }
            }
            if (aprovar) {
                aprovar.disabled = feitos !== total;
            }
            if (avisoNao) {
                avisoNao.hidden = !algumNao;
            }
        }
        form.gzAtualizar = atualizar;

        // 2610n (dono): as marcações sobrevivem à ida a "Algo não confere…" e à volta. Só
        // "cN=sim/nao" na aba, nunca a UC; a chave leva a versão vista (mudou, as marcas não valem)
        var versao = form.querySelector('input[name="versao"]');
        var chave = "gzrc-rascunho:conf:" + (document.body.getAttribute("data-gz-u") || "0") + ":"
            + form.getAttribute("action") + ":" + (versao ? versao.value : "");

        function marcasGuardar() {
            var marcas = {};
            cada(".gz-chk input[type=radio]:checked", form, function (radio) { marcas[radio.name] = radio.value; });
            try {
                sessionStorage.setItem(chave, JSON.stringify(marcas));
            } catch (e) { /* sem armazenamento: segue sem guardar */ }
        }

        function marcasRestaurar() {
            if (form.querySelector(".gz-chk input[type=radio]:checked")) {
                return;  // o servidor devolveu as marcas (volta de um erro ao aprovar)
            }
            var marcas = null;
            try {
                marcas = JSON.parse(sessionStorage.getItem(chave) || "null");
            } catch (e) { /* nada guardado */ }
            if (!marcas) {
                return;
            }
            Object.keys(marcas).forEach(function (nome) {
                if (!/^c[0-9]$/.test(nome) || (marcas[nome] !== "sim" && marcas[nome] !== "nao")) {
                    return;
                }
                var radio = form.querySelector('input[type=radio][name="' + nome + '"][value="' + marcas[nome] + '"]');
                if (radio) {
                    radio.checked = true;
                }
            });
        }

        // 2610n (dono): "Confere" leva ao próximo item ainda sem resposta (destaca a foto dele)
        function irAoProximo(item) {
            var lista = Array.prototype.slice.call(itens);
            var i = lista.indexOf(item);
            var depois = lista.slice(i + 1).concat(lista.slice(0, i));
            var proximo = null;
            depois.some(function (outro) {
                if (valorDo(outro) !== "sim") {
                    proximo = outro;
                }
                return !!proximo;
            });
            if (!proximo) {
                if (aprovar) {
                    aprovar.focus({ preventScroll: true });
                }
                return;
            }
            if (proximo.contains(uc)) {
                uc.focus({ preventScroll: true });  // o foco no campo da UC destaca o item
            } else {
                var botao = proximo.querySelector("[data-gz-item]");
                if (botao) {
                    destacar(botao);
                }
                var primeiro = proximo.querySelector('input[type=radio][value="sim"]');
                if (primeiro) {
                    primeiro.focus({ preventScroll: true });
                }
            }
            proximo.scrollIntoView({ block: "nearest", behavior: semMovimento() ? "auto" : "smooth" });
        }

        form.addEventListener("change", function (evento) {
            atualizar();
            marcasGuardar();
            var alvo = evento.target;
            if (alvo && alvo.type === "radio" && alvo.value === "sim" && alvo.checked) {
                irAoProximo(alvo.closest(".gz-chk"));
            }
        });
        if (uc) {
            uc.addEventListener("input", function () {
                atualizar();
                if (digitosUc().length === 4) {
                    irAoProximo(uc.closest(".gz-chk"));
                }
            });
            uc.addEventListener("focus", function () {
                var botao = form.querySelector('[data-gz-item="' + uc.getAttribute("data-gz-item-uc") + '"]');
                if (botao) {
                    destacar(botao);
                }
            });
        }
        form.addEventListener("submit", function (evento) {
            if (form.getAttribute("data-gz-confirmado") === "1" || !dialogo
                    || typeof dialogo.showModal !== "function") {
                return;
            }
            evento.preventDefault();
            evento.stopImmediatePropagation();
            if (aprovar && !aprovar.disabled) {
                dialogo.showModal();
            }
        }, true);
        if (dialogo) {
            var confirmar = dialogo.querySelector("[data-gz-confirmar-aprovar]");
            confirmar.addEventListener("click", function () {
                confirmar.disabled = true;
                confirmar.setAttribute("data-gz-desligou", "1");
                confirmar.setAttribute("aria-busy", "true");
                try {
                    sessionStorage.removeItem(chave);
                } catch (erro) { /* nada a apagar */ }
                form.setAttribute("data-gz-confirmado", "1");
                dialogo.close();
                if (typeof form.requestSubmit === "function") {
                    form.requestSubmit(aprovar);
                } else {
                    form.submit();
                }
            });
        }
        marcasRestaurar();
        atualizar();
    }

    // ── os diálogos da ficha ("Algo não confere…" e o do Aprovar) ───────
    function iniciarDialogos() {
        var origem = null;
        document.addEventListener("click", function (evento) {
            var alvo = evento.target.closest ? evento.target : null;
            if (!alvo) {
                return;
            }
            var abrir = alvo.closest("[data-gz-abrir-algo]");
            var dialogo = document.getElementById("gz-dlg-algo");
            if (abrir && dialogo && typeof dialogo.showModal === "function") {
                evento.preventDefault();
                origem = abrir;
                dialogo.showModal();
                var primeira = dialogo.querySelector(".gz-opt");
                if (primeira) {
                    primeira.focus();
                }
                return;
            }
            var fechar = alvo.closest("[data-gz-fechar-dialogo]");
            var dono = fechar && fechar.closest("dialog");
            if (dono && dono.closest(".gz-tela-ficha") && dono.open) {
                dono.close();
                return;
            }
            // clique no fundo escuro (fora do conteúdo) fecha o "Algo não confere…"
            if (dialogo && alvo === dialogo && dialogo.open) {
                dialogo.close();
            }
        });
        document.addEventListener("close", function (evento) {
            if (evento.target && evento.target.id === "gz-dlg-algo" && origem) {
                origem.focus();
                origem = null;
            }
        }, true);
    }

    // ── "Upload da …" (FR12): escolheu, envia — reduzida a 1600 px (BF-16) ─
    function reduzir(arquivo) {
        return new Promise(function (resolver) {
            if (!arquivo || !/^image\/(jpeg|png|webp)$/.test(arquivo.type) || typeof DataTransfer !== "function") {
                resolver(null);
                return;
            }
            var url = URL.createObjectURL(arquivo);
            var img = new Image();
            img.onload = function () {
                var maior = Math.max(img.naturalWidth, img.naturalHeight);
                if (maior <= LADO_MAXIMO) {
                    URL.revokeObjectURL(url);
                    resolver(null);
                    return;
                }
                var escala = LADO_MAXIMO / maior;
                var tela = document.createElement("canvas");
                tela.width = Math.round(img.naturalWidth * escala);
                tela.height = Math.round(img.naturalHeight * escala);
                tela.getContext("2d").drawImage(img, 0, 0, tela.width, tela.height);
                URL.revokeObjectURL(url);
                tela.toBlob(function (blob) {
                    if (!blob) {
                        resolver(null);
                        return;
                    }
                    var nome = (arquivo.name || "foto").replace(/\.[^.]*$/, "") + ".jpg";
                    resolver(new File([blob], nome, { type: "image/jpeg" }));
                }, "image/jpeg", 0.88);
            };
            img.onerror = function () {
                URL.revokeObjectURL(url);
                resolver(null);
            };
            img.src = url;
        });
    }

    function iniciarSubstituir() {
        document.addEventListener("change", function (evento) {
            var campo = evento.target;
            var form = campo && campo.type === "file" && campo.closest("[data-gz-enviar-ao-escolher]");
            if (!form || !campo.files || !campo.files.length || form.getAttribute("data-gz-enviando")) {
                return;
            }
            form.setAttribute("data-gz-enviando", "1");
            var rotulo = form.querySelector(".gz-substituir-botao span");
            if (rotulo) {
                rotulo.setAttribute("data-gz-rotulo-antes", rotulo.textContent);
                rotulo.textContent = "Enviando…";
            }
            reduzir(campo.files[0]).then(function (menor) {
                if (menor) {
                    var lista = new DataTransfer();
                    lista.items.add(menor);
                    campo.files = lista.files;
                }
                form.submit();
            });
        });
    }

    // ── nota na gaveta (o conteúdo é trocado pelo fragmento do servidor) ──
    function iniciarNota() {
        document.addEventListener("submit", function (evento) {
            var form = evento.target;
            if (!form.classList || !form.classList.contains("gz-nota-form")) {
                return;
            }
            var gaveta = document.getElementById("gz-gaveta");
            if (!gaveta || !gaveta.contains(form)) {
                return;
            }
            evento.preventDefault();
            var corpo = new FormData(form);
            corpo.set("fragmento", "1");
            fetch(form.getAttribute("action"), {
                method: "POST", credentials: "same-origin", body: corpo,
            }).then(function (resposta) {
                if (!resposta.ok) {
                    throw new Error("nota");
                }
                return resposta.text();
            }).then(function (html) {
                var modelo = document.createElement("template");
                modelo.innerHTML = html;
                gaveta.replaceChildren(modelo.content);
                var campo = gaveta.querySelector("#gz-nota");
                if (campo) {
                    campo.focus();
                }
            }).catch(function () {
                form.removeAttribute("data-gz-enviando");
                cada("[data-gz-uma-vez]", form, function (botao) {
                    botao.disabled = false;
                    botao.removeAttribute("data-gz-desligou");
                    botao.removeAttribute("aria-busy");
                });
                var erro = form.querySelector(".gz-erro") || document.createElement("p");
                erro.className = "gz-erro";
                erro.textContent = "Não deu para salvar a nota (sem conexão?). O texto continua aqui: tente de novo.";
                form.insertBefore(erro, form.lastElementChild);
            });
        });
    }

    // ── câmera do balcão ───────────────────────────────────────────────
    function iniciarCaptura() {
        var temCamera = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
        cada("[data-gz-captura]", document, function (form) {
            var abrir = form.querySelector("[data-gz-abrir-camera]");
            var tirar = form.querySelector("[data-gz-tirar-foto]");
            var caixa = form.querySelector(".gz-camera");
            var video = form.querySelector("video");
            var arquivo = form.querySelector("input[type=file]");
            var fluxo = null;
            if (!temCamera || form.gzCaptura) {
                return;
            }
            form.gzCaptura = true;
            abrir.hidden = false;
            abrir.addEventListener("click", function () {
                navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false })
                    .then(function (stream) {
                        fluxo = stream;
                        video.srcObject = stream;
                        video.play();
                        caixa.hidden = false;
                        tirar.hidden = false;
                        abrir.hidden = true;
                    }).catch(function () {
                        abrir.textContent = "Câmera indisponível: use o botão do arquivo";
                        abrir.disabled = true;
                    });
            });
            tirar.addEventListener("click", function () {
                var largura = video.videoWidth || 1280;
                var altura = video.videoHeight || 720;
                var escala = Math.min(1, LADO_MAXIMO / Math.max(largura, altura));
                var tela = document.createElement("canvas");
                tela.width = Math.round(largura * escala);
                tela.height = Math.round(altura * escala);
                tela.getContext("2d").drawImage(video, 0, 0, tela.width, tela.height);
                tela.toBlob(function (blob) {
                    if (!blob) {
                        return;
                    }
                    var lista = new DataTransfer();
                    lista.items.add(new File([blob], "balcao.jpg", { type: "image/jpeg" }));
                    arquivo.files = lista.files;
                    if (fluxo) {
                        fluxo.getTracks().forEach(function (faixa) { faixa.stop(); });
                    }
                    caixa.hidden = true;
                    tirar.hidden = true;
                    abrir.hidden = false;
                    abrir.textContent = "Tirar de novo";
                }, "image/jpeg", 0.88);
            });
        });
    }

    // ── acompanhar a assinatura do Contrato de Dependentes ─────────────
    function iniciarAcompanhar() {
        var tela = document.querySelector("[data-gz-situacao]");
        if (!tela || tela.getAttribute("data-gz-assinou") === "1" || tela.gzAcompanhar) {
            return;
        }
        tela.gzAcompanhar = true;
        var url = tela.getAttribute("data-gz-situacao");
        // Até 20 minutos: perguntar mantém a sessão viva, e a tela parada não deve fazer isso.
        var ate = Date.now() + 20 * 60 * 1000;
        function perguntar() {
            if (Date.now() > ate) {
                return;
            }
            fetch(url, { credentials: "same-origin" }).then(function (resposta) {
                return resposta.ok ? resposta.json() : null;
            }).then(function (dados) {
                if (dados && dados.assinou) {
                    window.location.reload();
                    return;
                }
                // FW2: o aviso do último código (WhatsApp e/ou e-mail), quando a pessoa pede um
                var aviso = document.querySelector("[data-gz-codigo-aviso]");
                var texto = document.querySelector("[data-gz-codigo-texto]");
                if (dados && aviso && texto && dados.codigo) {
                    texto.textContent = dados.codigo;
                    aviso.hidden = false;
                }
                window.setTimeout(perguntar, 5000);
            }).catch(function () {
                window.setTimeout(perguntar, 15000);
            });
        }
        window.setTimeout(perguntar, 5000);
    }

    function iniciar() {
        if (PRIMEIRA) {
            iniciarUmClique();
            iniciarVisor();
            iniciarDialogos();
            iniciarSubstituir();
            iniciarNota();
        }
        prepararVisor();
        prepararChecklist(document.getElementById("gz-conf-form"));
        iniciarCaptura();
        iniciarAcompanhar();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
