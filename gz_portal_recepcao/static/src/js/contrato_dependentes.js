/**
 * Gestão de Contratos (gz_portal_recepcao) — o "Contrato novo" (obra 0811: 3 passos, D-V9) e a busca
 * do CEP pelo SERVIDOR (item 4) nas duas telas que têm CEP (Contrato novo e Contrato de dependentes).
 * Só MELHORA a página do servidor (sem JS: os 3 passos empilhados, o servidor confere tudo de novo):
 *  - os passos: um por vez; "Continuar" confere os campos do passo; o indicador leva ao passo (para a
 *    frente, conferindo os do meio); Enter num campo dos passos 1–2 = "Continuar" (BF-02: nunca abre
 *    a revisão pela metade); campo inválido de outro passo leva ao passo dele;
 *  - o aviso do passo 3 (D-V9) com o celular e o e-mail digitados; sem e-mail, só o WhatsApp;
 *  - incluir e remover dependentes; o CPF por idade (F7: obrigatório a partir de 18 anos na data da
 *    UNIDADE, que o servidor manda);
 *  - "Não tem e-mail" com o motivo (A8) e a caixa da FR9 (papel);
 *  - as fotos pela câmera/arquivo, reduzidas a 1600 px antes de enviar;
 *  - a revisão ("Confira os dados antes de enviar") antes do envio;
 *  - o CEP: POST /recepcao/contratos/cep (rota do REL, com o token do formulário); a página não fala
 *    com nenhum serviço de fora (a CSP é a da área).
 * Nada vai para o armazenamento do navegador (o rascunho da FR15 é do area.js).
 */
(function () {
    "use strict";

    var IDADE_CPF = 18;
    var CEP_ROTA = "/recepcao/contratos/cep";
    var CEP_ESPERA_MS = 10000;
    var CEP_FALHOU = "Não deu para buscar o CEP agora (sem internet ou o serviço de CEP fora do ar). "
        + "Preencha o endereço à mão.";

    // FR6 (dono, 24/10): a área mostra o CPF e o celular inteiros ("(48) 99123-4567")
    function celularFormatado(digitos) {
        var d = digitos.length >= 12 && digitos.indexOf("55") === 0 ? digitos.slice(2) : digitos;
        if (d.length === 11) {
            return "(" + d.slice(0, 2) + ") " + d.slice(2, 7) + "-" + d.slice(7);
        }
        if (d.length === 10) {
            return "(" + d.slice(0, 2) + ") " + d.slice(2, 6) + "-" + d.slice(6);
        }
        return d;
    }

    function idade(nascimento, hoje) {
        if (!nascimento || !hoje) {
            return null;
        }
        var n = nascimento.split("-").map(Number);
        var h = hoje.split("-").map(Number);
        if (n.length !== 3 || h.length !== 3) {
            return null;
        }
        var anos = h[0] - n[0];
        if (h[1] < n[1] || (h[1] === n[1] && h[2] < n[2])) {
            anos -= 1;
        }
        return anos;
    }

    function cada(seletor, raiz, fn) {
        Array.prototype.forEach.call((raiz || document).querySelectorAll(seletor), fn);
    }

    // FR9: depois de salvar para a assinatura em papel, tenta abrir o PDF do termo (o navegador
    // pode bloquear a janela: o botão "Imprimir PDF do termo" continua na tela)
    function abrirImpressao() {
        var link = document.querySelector("[data-gz-imprimir-papel][data-gz-abrir]");
        if (link) {
            try {
                window.open(link.href, "_blank", "noopener");
            } catch (erro) { /* bloqueado: fica o botão */ }
        }
    }

    // ── o CEP pelo servidor (as duas telas) ─────────────────────────────────
    function cepAviso(botao) {
        var linha = botao.closest(".gz-linha-campo") || botao.parentNode;
        var aviso = linha.parentNode.querySelector(".gz-cep-aviso");
        if (!aviso) {
            aviso = document.createElement("small");
            aviso.className = "gz-cep-aviso";
            aviso.setAttribute("role", "status");
            aviso.setAttribute("aria-live", "polite");
            linha.insertAdjacentElement("afterend", aviso);
        }
        return aviso;
    }

    function cepBuscar(botao) {
        var form = botao.form || botao.closest("form");
        var cep = form ? form.querySelector("#gz-cep") : null;
        var token = form ? form.querySelector('input[name="csrf_token"]') : null;
        if (!cep || botao.getAttribute("data-gz-buscando") === "1") {
            return;
        }
        var aviso = cepAviso(botao);
        aviso.classList.remove("gz-cep-erro");
        var n = (cep.value || "").replace(/\D/g, "");
        if (n.length !== 8) {
            aviso.textContent = "Digite os 8 números do CEP.";
            aviso.classList.add("gz-cep-erro");
            cep.focus();
            return;
        }
        botao.setAttribute("data-gz-buscando", "1");
        aviso.textContent = "Buscando o CEP…";
        var corpo = new URLSearchParams();
        corpo.set("csrf_token", token ? token.value : "");
        corpo.set("cep", n);
        var controle = typeof AbortController === "function" ? new AbortController() : null;
        var relogio = controle ? setTimeout(function () { controle.abort(); }, CEP_ESPERA_MS) : null;
        var opcoes = {method: "POST", credentials: "same-origin", body: corpo,
                      headers: {"Content-Type": "application/x-www-form-urlencoded"}};
        if (controle) {
            opcoes.signal = controle.signal;
        }
        fetch(CEP_ROTA, opcoes).then(function (r) {
            // 200 e o 429 do teto respondem JSON com a frase; o resto (404 neutro, 400 do token) não
            var tipo = (r.headers && r.headers.get("Content-Type")) || "";
            if (tipo.indexOf("json") < 0) {
                throw new Error("cep " + r.status);
            }
            return r.json();
        }).then(function (d) {
            if (!d || !d.ok) {
                aviso.textContent = (d && d.erro) || CEP_FALHOU;
                aviso.classList.add("gz-cep-erro");
                cep.focus();
                return;
            }
            [["gz-rua", d.rua], ["gz-bairro", d.bairro], ["gz-cidade", d.cidade], ["gz-uf", d.uf]]
                .forEach(function (par) {
                    var campo = form.querySelector("#" + par[0]);
                    if (campo && par[1]) {
                        campo.value = par[1];
                        campo.dispatchEvent(new Event("input", {bubbles: true}));
                        campo.dispatchEvent(new Event("change", {bubbles: true}));
                    }
                });
            aviso.textContent = d.rua ? "Endereço preenchido pelo CEP. Confira e complete o número."
                : "CEP encontrado, mas sem rua (CEP da cidade toda): preencha a rua e o bairro à mão.";
            var proximo = form.querySelector(d.rua ? "#gz-num" : "#gz-rua");
            if (proximo) {
                proximo.focus();
            }
        }).catch(function () {
            aviso.textContent = CEP_FALHOU;
            aviso.classList.add("gz-cep-erro");
        }).then(function () {
            if (relogio) {
                clearTimeout(relogio);
            }
            botao.removeAttribute("data-gz-buscando");
        });
    }

    function iniciarCep() {
        cada("[data-gz-cep]", document, function (botao) { botao.hidden = false; });
        // em CAPTURA e parando a propagação: enquanto o area.js ainda tiver o CEP antigo (o
        // coordenador o apaga na integração), só esta busca responde
        document.addEventListener("click", function (evento) {
            var botao = evento.target.closest ? evento.target.closest("[data-gz-cep]") : null;
            if (botao) {
                evento.stopPropagation();
                cepBuscar(botao);
            }
        }, true);
        // Enter no CEP busca o endereço (não envia o formulário pela metade)
        document.addEventListener("keydown", function (evento) {
            if (evento.key !== "Enter" || !evento.target || evento.target.id !== "gz-cep") {
                return;
            }
            var botao = evento.target.form && evento.target.form.querySelector("[data-gz-cep]");
            if (botao) {
                evento.preventDefault();
                evento.stopPropagation();
                cepBuscar(botao);
            }
        }, true);
    }

    // ── o Contrato novo ──────────────────────────────────────────────────────
    function iniciarContrato() {
        var form = document.getElementById("gz-contrato");
        if (!form) {
            return;
        }
        var hoje = form.getAttribute("data-gz-hoje");
        var deps = document.getElementById("gz-deps");
        var modelo = document.getElementById("gz-dep-modelo");
        var semDeps = form.querySelector("[data-gz-sem-deps]");
        var adicionar = form.querySelector("[data-gz-add-dep]");

        function cpfPorIdade(bloco) {
            var nasc = bloco.querySelector(".gz-dep-nasc");
            var cpf = bloco.querySelector(".gz-dep-cpf");
            var rotulo = bloco.querySelector(".gz-dep-cpf-rotulo");
            var dica = bloco.querySelector(".gz-dep-cpf-dica");
            var anos = idade(nasc.value, hoje);
            var menor = anos !== null && anos < IDADE_CPF;
            cpf.required = anos !== null && !menor;
            rotulo.textContent = menor ? "CPF (opcional)" : "CPF";
            cpf.placeholder = menor ? "Costuma estar na certidão de nascimento" : "000.000.000-00";
            dica.textContent = menor ? "Costuma estar na certidão de nascimento" : "";
        }

        function numerar() {
            var blocos = deps.querySelectorAll(".gz-dep-bloco");
            Array.prototype.forEach.call(blocos, function (bloco, i) {
                bloco.querySelector(".gz-dep-n").textContent = String(i + 1);
                var remover = bloco.querySelector("[data-gz-remover-dep]");
                if (remover) {
                    remover.hidden = false;
                }
                cpfPorIdade(bloco);
            });
            if (semDeps) {
                semDeps.hidden = blocos.length > 0;
            }
        }

        adicionar.hidden = false;
        adicionar.addEventListener("click", function () {
            var novo = modelo.firstElementChild.cloneNode(true);
            novo.disabled = false;
            deps.appendChild(novo);
            numerar();
            novo.querySelector("input").focus();
        });
        deps.addEventListener("click", function (evento) {
            var botao = evento.target.closest("[data-gz-remover-dep]");
            if (botao) {
                botao.closest(".gz-dep-bloco").remove();
                numerar();
                adicionar.focus();
            }
        });
        deps.addEventListener("change", function (evento) {
            if (evento.target.classList.contains("gz-dep-nasc")) {
                cpfPorIdade(evento.target.closest(".gz-dep-bloco"));
            }
        });
        numerar();

        // ── e-mail, papel (FR9) e o aviso do passo 3 (D-V9) ─────────────────
        var semEmail = document.getElementById("gz-sem-email");
        var email = document.getElementById("gz-email");
        var motivo = document.getElementById("gz-motivo-email");
        var offline = document.getElementById("gz-sem-canal");
        var papel = form.querySelector("[data-gz-papel]");
        var celular = document.getElementById("gz-cel");
        var canalCelular = form.querySelector("[data-gz-canal-celular]");
        var canalEmail = form.querySelector("[data-gz-canal-email]");
        var linhaEmail = form.querySelector("[data-gz-canal-email-linha]");
        var linhaSemEmail = form.querySelector("[data-gz-canal-sem-email]");
        function semCanal() {
            return Boolean(offline && offline.checked);
        }
        function atualizarCanais() {
            var cel = (celular.value || "").replace(/\D/g, "");
            var mail = (email.value || "").trim();
            if (canalCelular) {
                canalCelular.textContent = cel ? celularFormatado(cel) : "o celular digitado no passo 1";
            }
            if (canalEmail) {
                canalEmail.textContent = mail || "o e-mail digitado no passo 1";
            }
            if (linhaEmail && linhaSemEmail) {
                linhaEmail.hidden = semEmail.checked;
                linhaSemEmail.hidden = !semEmail.checked;
            }
        }
        function atualizarEmail() {
            email.hidden = semEmail.checked;
            email.required = !semEmail.checked && !semCanal();
            motivo.hidden = !semEmail.checked;
            motivo.required = semEmail.checked && !semCanal();
            // 29/10/2026: o campo escondido fica DESLIGADO — o que foi digitado nele antes de
            // marcar "Não tem e-mail" não trava o envio sem aviso
            email.disabled = email.hidden;
            motivo.disabled = motivo.hidden;
            atualizarCanais();
        }
        function atualizarOffline() {
            if (papel) {
                papel.disabled = !semCanal();
            }
            if (celular) {
                celular.required = !semCanal();
            }
            atualizarEmail();
        }
        semEmail.addEventListener("change", atualizarEmail);
        celular.addEventListener("input", atualizarCanais);
        email.addEventListener("input", atualizarCanais);
        if (offline) {
            offline.addEventListener("change", atualizarOffline);
        }
        atualizarOffline();

        // ── fotos: reduz a imagem e guarda na página (base64) ───────────────
        cada("[data-gz-foto-chip]", form, function (chip) {
            var campo = chip.getAttribute("data-gz-foto-chip");
            var arquivo = chip.querySelector("input[type=file]");
            var guardada = form.querySelector('input[name="' + campo + '_b64"]');
            var texto = chip.querySelector(".gz-foto-chip-txt");
            arquivo.addEventListener("change", function () {
                var f = arquivo.files && arquivo.files[0];
                if (!f) {
                    return;
                }
                function pronto() {
                    chip.classList.add("gz-chip-on");
                    texto.textContent = chip.getAttribute("data-gz-tirada");
                }
                if (!/^image\//.test(f.type)) {
                    guardada.value = "";        // PDF: vai o arquivo como está
                    pronto();
                    return;
                }
                var img = new Image();
                var url = URL.createObjectURL(f);
                img.onload = function () {
                    var escala = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
                    var tela = document.createElement("canvas");
                    tela.width = Math.round(img.naturalWidth * escala);
                    tela.height = Math.round(img.naturalHeight * escala);
                    tela.getContext("2d").drawImage(img, 0, 0, tela.width, tela.height);
                    URL.revokeObjectURL(url);
                    guardada.value = tela.toDataURL("image/jpeg", 0.88);
                    arquivo.value = "";        // a reduzida vai no lugar do arquivo grande
                    pronto();
                };
                img.onerror = function () {
                    URL.revokeObjectURL(url);
                    pronto();
                };
                img.src = url;
            });
        });

        // ── os passos ───────────────────────────────────────────────────────
        var passos = Array.prototype.slice.call(form.querySelectorAll("[data-gz-passo]"));
        var indicadores = Array.prototype.slice.call(document.querySelectorAll("[data-gz-ir-passo]"));
        var atual = 1;
        function corpo(n) {
            return passos[n - 1];
        }
        function passoDe(el) {
            var secao = el.closest ? el.closest("[data-gz-passo]") : null;
            return secao ? Number(secao.getAttribute("data-gz-passo")) : 0;
        }
        function campos(n) {
            return Array.prototype.filter.call(corpo(n).querySelectorAll("input, select, textarea"),
                function (el) {
                    return !el.disabled && el.type !== "hidden" && !el.closest("fieldset[disabled]");
                });
        }
        /** O 1º campo inválido dos passos de `de` até `ate` (ou null). */
        function invalido(de, ate) {
            for (var n = de; n <= ate; n++) {
                var achado = campos(n).filter(function (el) { return !el.checkValidity(); })[0];
                if (achado) {
                    return achado;
                }
            }
            return null;
        }
        function ir(n, focar) {
            atual = Math.max(1, Math.min(passos.length, n));
            passos.forEach(function (secao, i) { secao.hidden = i + 1 !== atual; });
            indicadores.forEach(function (link) {
                if (Number(link.getAttribute("data-gz-ir-passo")) === atual) {
                    link.setAttribute("aria-current", "step");
                } else {
                    link.removeAttribute("aria-current");
                }
            });
            form.setAttribute("data-gz-passo-atual", String(atual));
            if (focar !== false) {
                var titulo = corpo(atual).querySelector("h2");
                if (titulo) {
                    titulo.setAttribute("tabindex", "-1");
                    titulo.focus({preventScroll: true});
                }
                var lista = indicadores[0] ? indicadores[0].closest("ol") : null;
                (lista || corpo(atual)).scrollIntoView({block: "start"});
            }
        }
        /** Vai ao passo `n` conferindo os passos do meio; para no 1º campo inválido. */
        function avancar(n) {
            var ruim = n > atual ? invalido(atual, n - 1) : null;
            if (ruim) {
                ir(passoDe(ruim), false);
                ruim.reportValidity();
                return false;
            }
            ir(n);
            return true;
        }
        if (passos.length) {
            form.setAttribute("data-gz-passos", "js");
            cada(".gz-passo-acoes", form, function (barra) { barra.hidden = false; });
            form.addEventListener("click", function (evento) {
                var continuar = evento.target.closest("[data-gz-continuar]");
                var voltar = evento.target.closest("[data-gz-voltar-passo]");
                if (continuar) {
                    avancar(Number(continuar.getAttribute("data-gz-continuar")));
                } else if (voltar) {
                    ir(Number(voltar.getAttribute("data-gz-voltar-passo")));
                }
            });
            indicadores.forEach(function (link) {
                link.addEventListener("click", function (evento) {
                    evento.preventDefault();
                    avancar(Number(link.getAttribute("data-gz-ir-passo")));
                });
            });
            // o navegador recusa um campo de outro passo (escondido): leva ao passo dele
            form.addEventListener("invalid", function (evento) {
                var n = passoDe(evento.target);
                if (n && n !== atual) {
                    ir(n, false);
                }
            }, true);
            ir(1, false);
        }

        // ── a revisão antes de enviar ───────────────────────────────────────
        var revisar = form.querySelector("[data-gz-revisar]");
        var enviar = form.querySelector("[data-gz-enviar]");
        var revisado = document.getElementById("gz-revisado");
        var dialogo = document.getElementById("gz-dlg-revisar");
        var comRevisao = Boolean(dialogo && typeof dialogo.showModal === "function");

        // BF-02: Enter num campo dos passos 1–2 = "Continuar"; no 3, a revisão (nunca pela metade)
        form.addEventListener("keydown", function (evento) {
            var alvo = evento.target;
            if (evento.key !== "Enter" || evento.defaultPrevented || !alvo || alvo.id === "gz-cep"
                    || alvo.tagName === "TEXTAREA" || alvo.tagName === "BUTTON" || alvo.tagName === "A"
                    || (alvo.closest && alvo.closest("dialog"))) {
                return;
            }
            var n = passoDe(alvo);
            if (!n || !passos.length) {
                return;
            }
            evento.preventDefault();
            if (n < passos.length) {
                avancar(n + 1);
            } else if (comRevisao) {
                revisar.click();
            }
        });

        if (!comRevisao) {
            return;
        }
        revisar.hidden = false;
        enviar.hidden = true;
        revisado.closest("label").hidden = true;
        function valor(nome) {
            var campo = form.querySelector('[name="' + nome + '"]');
            return campo ? (campo.value || "").trim() : "";
        }
        function linha(rotulo, texto) {
            var p = document.createElement("span");
            var b = document.createElement("b");
            b.textContent = rotulo + ": ";
            p.appendChild(b);
            p.appendChild(document.createTextNode(texto));
            return p;
        }
        revisar.addEventListener("click", function () {
            var ruim = passos.length ? invalido(1, passos.length) : null;
            if (ruim) {
                ir(passoDe(ruim), false);
                ruim.reportValidity();
                return;
            }
            if (!form.reportValidity()) {
                return;
            }
            var caixa = dialogo.querySelector(".gz-revisao");
            caixa.replaceChildren();
            var convenio = form.querySelector("#gz-convenio");
            var cpf = valor("cpf").replace(/\D/g, "");
            var cel = valor("celular").replace(/\D/g, "");
            var nomes = Array.prototype.map.call(deps.querySelectorAll('[name="dep_nome"]'), function (c) {
                return c.value.trim();
            }).filter(Boolean);
            var fotos = Array.prototype.filter.call(form.querySelectorAll("[data-gz-foto-chip]"), function (c) {
                return c.classList.contains("gz-chip-on");
            }).length;
            caixa.appendChild(linha("Tipo", "Contrato novo · " + ((convenio.selectedOptions[0] || {}).textContent || "")));
            caixa.appendChild(linha("Titular", valor("nome") + " · CPF " + cpf.slice(0, 3) + "." + cpf.slice(3, 6) + "."
                + cpf.slice(6, 9) + "-" + cpf.slice(9, 11)));
            caixa.appendChild(linha("Endereço", valor("endereco") + ", " + valor("numero") + " — " + valor("bairro")
                + ", " + valor("cidade") + "/" + valor("uf") + " · UC " + valor("uc")));
            caixa.appendChild(linha("Dependentes", nomes.length ? nomes.join(", ") : "nenhum"));
            caixa.appendChild(linha("Fotos", fotos ? fotos + (fotos === 1 ? " tirada agora" : " tiradas agora")
                : "a pessoa manda depois pelo link"));
            caixa.appendChild(linha("WhatsApp", celularFormatado(cel)));
            caixa.appendChild(linha("E-mail", semEmail.checked ? "sem e-mail (" + valor("motivo_email") + ")" : valor("email")));
            var aviso = document.createElement("p");
            aviso.textContent = "O termo vai pelo WhatsApp e o mesmo código vai também pelo e-mail"
                + (semEmail.checked ? " (sem e-mail: só pelo WhatsApp)" : "") + ". "
                + (valor("nome").split(" ")[0] || "A pessoa") + " pode abrir um ou outro e assina no próprio "
                + "celular. O contrato é salvo agora; se não assinar, fica em \"Esperando o associado\".";
            caixa.appendChild(aviso);
            dialogo.showModal();
        });
        // 2611a (BF-02): o envio sem passar pela revisão abre a revisão. Na JANELA, em captura: antes
        // do "um clique só" (documento), que marcaria o formulário como enviado e travaria o envio de
        // verdade depois da revisão
        var confirmado = false;
        window.addEventListener("submit", function (evento) {
            var botao = evento.submitter;
            if (evento.target !== form || confirmado || (botao && botao !== enviar)) {
                return;
            }
            evento.preventDefault();
            evento.stopImmediatePropagation();
            revisar.click();
        }, true);
        dialogo.querySelector("[data-gz-fechar-dialogo]").addEventListener("click", function () {
            dialogo.close();
        });
        dialogo.querySelector("[data-gz-confirmar-envio]").addEventListener("click", function (e) {
            e.currentTarget.disabled = true;
            confirmado = true;
            revisado.checked = true;
            dialogo.close();
            if (typeof form.requestSubmit === "function") {
                form.requestSubmit(enviar);
            } else {
                form.submit();
            }
        });
    }

    function iniciar() {
        abrirImpressao();
        iniciarCep();
        iniciarContrato();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
