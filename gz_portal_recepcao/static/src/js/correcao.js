/**
 * Gestão de Contratos (gz_portal_recepcao, R3) — "Corrigir dados" e "Editar contrato". Só MELHORA a
 * página do servidor (o servidor valida tudo de novo e monta o antes → depois da confirmação):
 *  - o campo alterado fica em laranja (comparado com o valor de quando a página abriu);
 *  - Corrigir: a UC mudou → aparece (e passa a ser obrigatória) a foto da conta de luz nova;
 *    "Revisar a correção" só com alguma alteração;
 *  - o CPF do dependente por idade (F7: obrigatório a partir de 18 anos na data da UNIDADE);
 *  - Contrato de dependentes (o Editar; obra 0811): incluir e remover dependentes novos; "Excluir",
 *    "Trocar" e "Desfazer" (só com JS; sem JS, o "Continua no contrato?"); o "O que vai acontecer"
 *    AO VIVO (a prévia que vale é a da confirmação, do servidor); Enter num campo não envia a
 *    revisão pela metade (BF-02); R4: a UC mudou → a foto da conta nova e o "no nome do titular".
 *    O e-mail do titular é só leitura (item 8): nada a fazer aqui. O CEP está no
 *    contrato_dependentes.js (pela rota do servidor).
 * Nada vai para o armazenamento do navegador.
 */
(function () {
    "use strict";

    var IDADE_CPF = 18;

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

    function cpfPorIdade(bloco, hoje) {
        var nasc = bloco.querySelector(".gz-dep-nasc");
        var cpf = bloco.querySelector(".gz-dep-cpf");
        if (!nasc || !cpf) {
            return;
        }
        var rotulo = bloco.querySelector(".gz-dep-cpf-rotulo");
        var dica = bloco.querySelector(".gz-dep-cpf-dica");
        var anos = idade(nasc.value, hoje);
        var menor = anos !== null && anos < IDADE_CPF;
        cpf.required = anos !== null && !menor;
        if (rotulo) {
            rotulo.textContent = menor ? "CPF (opcional)" : "CPF";
        }
        if (dica) {
            dica.textContent = menor ? "Costuma estar na certidão de nascimento" : "";
        }
    }

    function limpo(valor) {
        return (valor || "").replace(/\s+/g, " ").trim();
    }

    /** Liga o destaque "alterado" e devolve a função que conta quantos campos mudaram. */
    function destacarMudancas(form, aoMudar) {
        var campos = form.querySelectorAll("[data-gz-orig]");
        function contar() {
            var n = 0;
            Array.prototype.forEach.call(campos, function (campo) {
                var mudou = limpo(campo.value) !== limpo(campo.getAttribute("data-gz-orig"));
                campo.classList.toggle("gz-mudou", mudou);
                if (mudou) {
                    n += 1;
                }
            });
            if (aoMudar) {
                aoMudar(n);
            }
            return n;
        }
        form.addEventListener("input", contar);
        form.addEventListener("change", contar);
        return contar;
    }

    function reduzirFoto(form, chip) {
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
                form.dispatchEvent(new Event("change"));
            }
            if (!/^image\//.test(f.type)) {
                guardada.value = "";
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
                arquivo.value = "";
                pronto();
            };
            img.onerror = function () {
                URL.revokeObjectURL(url);
                pronto();
            };
            img.src = url;
        });
    }

    // ── Corrigir dados ─────────────────────────────────────────────────
    function iniciarCorrigir() {
        var form = document.getElementById("gz-corrigir");
        if (!form) {
            return;
        }
        var hoje = form.getAttribute("data-gz-hoje");
        var ucCampo = form.querySelector("[data-gz-uc-campo]");
        var ucNova = form.querySelector("[data-gz-uc-nova]");
        var revisar = form.querySelector("[data-gz-revisar-correcao]");
        var semMudanca = form.querySelector(".gz-sem-mudanca");
        var foto = ucNova ? ucNova.querySelector("input[type=file]") : null;
        var guardada = form.querySelector('input[name="foto_conta_b64"]');
        if (ucNova) {
            reduzirFoto(form, ucNova.querySelector("[data-gz-foto-chip]"));
        }
        function atualizar(n) {
            var ucMudou = ucCampo && limpo(ucCampo.value).replace(/\D/g, "")
                !== limpo(ucCampo.getAttribute("data-gz-orig")).replace(/\D/g, "");
            if (ucNova) {
                ucNova.hidden = !ucMudou;
                if (foto) {
                    foto.required = Boolean(ucMudou && !(guardada && guardada.value));
                }
            }
            revisar.disabled = n === 0;
            if (semMudanca) {
                semMudanca.hidden = n !== 0;
            }
        }
        var contar = destacarMudancas(form, atualizar);
        Array.prototype.forEach.call(form.querySelectorAll(".gz-dep-bloco"), function (bloco) {
            cpfPorIdade(bloco, hoje);
        });
        form.addEventListener("change", function (evento) {
            if (evento.target.classList && evento.target.classList.contains("gz-dep-nasc")) {
                cpfPorIdade(evento.target.closest(".gz-dep-bloco"), hoje);
            }
        });
        contar();
    }

    // ── Editar contrato ────────────────────────────────────────────────
    function iniciarEditar() {
        var form = document.getElementById("gz-editar");
        if (!form) {
            return;
        }
        var hoje = form.getAttribute("data-gz-hoje");
        var deps = document.getElementById("gz-deps");
        var modelo = document.getElementById("gz-dep-modelo");
        var previa = null;      // a função do "O que vai acontecer" (abaixo)
        function numerar() {
            Array.prototype.forEach.call(deps.querySelectorAll(".gz-dep-bloco"), function (bloco, i) {
                var n = bloco.querySelector(".gz-dep-n");
                if (n) {
                    n.textContent = String(i + 1);
                }
                var remover = bloco.querySelector("[data-gz-remover-dep]");
                if (remover) {
                    remover.hidden = false;
                }
                cpfPorIdade(bloco, hoje);
            });
            if (previa) {
                previa();
            }
        }
        // só com JS: o "Incluir", e "Excluir"/"Trocar" (o "Desfazer" aparece em quem sai)
        form.setAttribute("data-gz-pronto", "1");
        form.querySelector("[data-gz-add-dep]").hidden = false;
        Array.prototype.forEach.call(form.querySelectorAll("[data-gz-excluir-dep], [data-gz-trocar-dep]"),
            function (botao) { botao.hidden = false; });
        form.querySelector("[data-gz-add-dep]").addEventListener("click", function () {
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
            }
        });
        form.addEventListener("change", function (evento) {
            if (evento.target.classList && evento.target.classList.contains("gz-dep-nasc")) {
                cpfPorIdade(evento.target.closest(".gz-dep-bloco"), hoje);
            }
        });
        Array.prototype.forEach.call(form.querySelectorAll(".gz-dep-atual"), function (bloco) {
            cpfPorIdade(bloco, hoje);
        });
        numerar();
        // FR15: "Tirar dependente" / "Pôr outra pessoa no lugar" / "Desfazer" (glossário, O4A). O servidor
        // decide tudo pelo motivo do select (sem JS, o select faz o mesmo).
        // 2610n (dono): "Excluir" não escolhe o motivo — o select pede "escolha o motivo…" e o
        // envio fica barrado até a recepção escolher (antes, vinha "Pedido do titular" sozinho)
        var ESCOLHA_MOTIVO = "Escolha por que o dependente sai do contrato.";
        function marcarSaida(bloco, sai) {
            var select = bloco.querySelector("select[data-gz-sai]");
            if (!select) {
                return;
            }
            var escolha = select.querySelector("option[data-gz-escolha-motivo]");
            if (sai && !select.value) {
                if (!escolha) {
                    escolha = document.createElement("option");
                    escolha.value = "";
                    escolha.setAttribute("data-gz-escolha-motivo", "1");
                    escolha.textContent = "Tirar dependente: escolha o motivo…";
                    select.insertBefore(escolha, select.options[1] || null);
                }
                escolha.selected = true;
            }
            if (!sai) {
                if (escolha) {
                    escolha.remove();
                }
                select.value = "";
            }
            var faltaMotivo = Boolean(sai && !select.value);
            select.setCustomValidity(faltaMotivo ? ESCOLHA_MOTIVO : "");
            if (escolha && select.value) {
                escolha.remove();  // escolheu o motivo: o "escolha…" sai da lista
            }
            var on = Boolean(select.value) || faltaMotivo;
            bloco.classList.toggle("gz-dep-sai-on", on);
            Array.prototype.forEach.call(bloco.querySelectorAll("input.gz-campo"), function (campo) {
                campo.readOnly = on;
            });
            var selo = bloco.querySelector(".gz-dep-selo");
            if (selo) {
                selo.hidden = !on;
            }
            var desfazer = bloco.querySelector("[data-gz-desfazer-dep]");
            if (desfazer) {
                desfazer.hidden = !on;
            }
            Array.prototype.forEach.call(bloco.querySelectorAll("[data-gz-excluir-dep], [data-gz-trocar-dep]"),
                function (b) { b.hidden = on; });
            if (on) {
                select.focus();
            }
            if (previa) {
                previa();
            }
        }
        form.addEventListener("click", function (evento) {
            var alvo = evento.target;
            var bloco = alvo.closest ? alvo.closest(".gz-dep-atual") : null;
            if (!bloco) {
                return;
            }
            if (alvo.closest("[data-gz-excluir-dep]")) {
                marcarSaida(bloco, true);
            } else if (alvo.closest("[data-gz-desfazer-dep]")) {
                marcarSaida(bloco, false);
            } else if (alvo.closest("[data-gz-trocar-dep]")) {
                marcarSaida(bloco, true);
                form.querySelector("[data-gz-add-dep]").click();
                var novos = deps.querySelectorAll(".gz-dep-bloco");
                var novo = novos[novos.length - 1];
                if (novo && !novo.querySelector(".gz-dep-no-lugar")) {
                    var aviso = document.createElement("p");
                    aviso.className = "gz-sub gz-dep-no-lugar";
                    aviso.textContent = "Entra no lugar de " +
                        (alvo.closest("[data-gz-trocar-dep]").getAttribute("data-gz-nome") || "quem sai") +
                        " (conta como troca).";
                    novo.insertBefore(aviso, novo.querySelector(".gz-grade"));
                }
                if (previa) {
                    previa();
                }
            }
        });
        form.addEventListener("change", function (evento) {
            if (evento.target.matches && evento.target.matches("select[data-gz-sai]")) {
                var opcao = evento.target.selectedOptions && evento.target.selectedOptions[0];
                var aindaEscolhendo = Boolean(opcao && opcao.hasAttribute("data-gz-escolha-motivo"));
                marcarSaida(evento.target.closest(".gz-dep-atual"),
                            Boolean(evento.target.value) || aindaEscolhendo);
            }
        });
        Array.prototype.forEach.call(form.querySelectorAll(".gz-dep-atual"), function (bloco) {
            var select = bloco.querySelector("select[data-gz-sai]");
            if (select && select.value) {
                marcarSaida(bloco, true);
            }
        });
        // R4: a UC mudou → a foto da conta nova e o "está no nome do titular" (o servidor exige)
        var ucCampo = form.querySelector("[data-gz-uc-campo]");
        var ucNova = form.querySelector("[data-gz-uc-nova]");
        var fotoUc = ucNova ? ucNova.querySelector("input[type=file]") : null;
        var guardadaUc = form.querySelector('input[name="foto_conta_b64"]');
        var noNome = form.querySelector("[data-gz-conta-no-nome]");
        if (ucNova) {
            reduzirFoto(form, ucNova.querySelector("[data-gz-foto-chip]"));
        }
        function atualizarUc() {
            if (!ucCampo || !ucNova) {
                return;
            }
            var mudou = limpo(ucCampo.value).replace(/\D/g, "")
                !== limpo(ucCampo.getAttribute("data-gz-orig")).replace(/\D/g, "");
            ucNova.hidden = !mudou;
            if (fotoUc) {
                fotoUc.required = Boolean(mudou && !(guardadaUc && guardadaUc.value));
            }
            if (noNome) {
                noNome.required = mudou;
            }
        }
        destacarMudancas(form, atualizarUc)();

        // ── "O que vai acontecer" ao vivo (o texto fixo sem JS; a confirmação do servidor é a que vale) ──
        var caixa = document.querySelector("[data-gz-previa-viva]");
        var vazia = caixa ? caixa.querySelector("[data-gz-previa-vazia]") : null;
        var pessoasTexto = document.querySelector("[data-gz-pessoas-texto]");
        var pessoasHoje = Number(form.getAttribute("data-gz-pessoas")) || 1;
        function item(titulo, detalhe, selo, tom) {
            var linha = document.createElement("div");
            linha.className = "gz-dep";
            linha.setAttribute("data-gz-previa-item", "1");
            var texto = document.createElement("span");
            texto.className = "gz-pilha-curta";
            var b = document.createElement("b");
            b.textContent = titulo;
            var small = document.createElement("small");
            small.textContent = detalhe;
            texto.appendChild(b);
            texto.appendChild(small);
            var marca = document.createElement("span");
            marca.className = "gz-selo gz-selo-" + tom;
            marca.textContent = selo;
            linha.appendChild(texto);
            linha.appendChild(marca);
            return linha;
        }
        function nomeDo(bloco) {
            var b = bloco.querySelector(".gz-dep-nome");
            return b ? b.textContent.trim().split(" ")[0] : "";
        }
        previa = function () {
            if (!caixa) {
                return;
            }
            Array.prototype.forEach.call(caixa.querySelectorAll("[data-gz-previa-item]"), function (el) { el.remove(); });
            var novos = Array.prototype.map.call(deps.querySelectorAll('.gz-dep-bloco [name="dep_nome"]'),
                function (c) { return c.value.trim().split(" ")[0]; }).filter(Boolean);
            var trocas = deps.querySelectorAll(".gz-dep-no-lugar").length;
            var saem = Array.prototype.map.call(form.querySelectorAll(".gz-dep-atual.gz-dep-sai-on"), nomeDo);
            var mudou = Array.prototype.filter.call(form.querySelectorAll("[data-gz-orig].gz-mudou"), function (campo) {
                return !campo.closest(".gz-dep-sai-on");
            });
            var uc = form.querySelector("[data-gz-uc-campo].gz-mudou");
            var itens = [];
            if (mudou.length) {
                itens.push(item(uc ? "Termo aditivo e nova conta de luz" : "Termo aditivo",
                                mudou.length === 1 ? "1 dado corrigido · o titular assina" : mudou.length + " dados corrigidos · o titular assina",
                                "Muda", "info"));
            }
            if (novos.length) {
                itens.push(item("Termo de inclusão", novos.join(", ") + " · o titular assina", "Entra", "ok"));
            }
            if (saem.length) {
                itens.push(item("Termo de exclusão", saem.join(", ") + " · o titular assina", "Sai", "alerta"));
            }
            if (trocas) {
                itens.push(item(trocas === 1 ? "Usa 1 vaga de substituição" : "Usa " + trocas + " vagas de substituição",
                                "O plano limita as substituições no período", "Substituição", "alerta"));
            }
            itens.forEach(function (el) { caixa.appendChild(el); });
            if (vazia) {
                vazia.hidden = itens.length > 0;
            }
            if (pessoasTexto) {
                var depois = pessoasHoje - saem.length + novos.length;
                pessoasTexto.textContent = depois === pessoasHoje ? String(pessoasHoje) : pessoasHoje + " → " + depois;
            }
        };
        form.addEventListener("input", previa);
        form.addEventListener("change", previa);
        previa();

        // BF-02: Enter num campo não envia a revisão pela metade (o envio é só pelo botão)
        form.addEventListener("keydown", function (evento) {
            var alvo = evento.target;
            if (evento.key === "Enter" && alvo && alvo.id !== "gz-cep" && alvo.tagName !== "TEXTAREA"
                    && alvo.tagName !== "BUTTON" && alvo.tagName !== "A" && alvo.tagName !== "SUMMARY") {
                evento.preventDefault();
            }
        });
    }

    function iniciar() {
        iniciarCorrigir();
        iniciarEditar();
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
