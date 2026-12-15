/* Tela de emissão rápida — comportamento do formulário.
   JavaScript puro: a página é servida fora do framework de website, sem
   os assets do backend, então não há jQuery nem OWL disponíveis. */

/* O valor em reais, do jeito que o balcão digita — a MESMA regra do servidor
   (`EmissaoRapida._ler_valor`). A3 (11/11/2026): o aviso de teto lia "1.500" como 1500 e a
   divisão lia 1,50; a nota saía com o do servidor. Um leitor só, usado pelos dois.
   Devolve centavos inteiros; `NaN` quando o texto não ficou claro ("1.500" sem vírgula é
   mil e quinhentos ou um e cinquenta? — o servidor recusa com a pergunta). */
var gzEmissaoReais = {
    centavos: function (bruto) {
        var texto = (bruto || "").replace(/[^0-9,.\-]/g, "");
        if (!texto) { return 0; }
        var virgula = texto.lastIndexOf(",");
        if (virgula >= 0) {
            var inteiro = texto.slice(0, virgula);
            var casas = texto.slice(virgula + 1);
            if (inteiro.indexOf(",") >= 0 || casas.length > 2) { return NaN; }
            texto = inteiro.replace(/\./g, "") + "." + casas;
        } else if ((texto.match(/\./g) || []).length > 1) {
            texto = texto.replace(/\./g, "");
        } else if (/\.\d{3}$/.test(texto)) {
            return NaN;
        }
        var n = parseFloat(texto);
        return isNaN(n) ? NaN : Math.round(n * 100);
    },
};

(function () {
    "use strict";

    function rpc(url, params) {
        return fetch(url, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: params || {},
            }),
        }).then(function (r) { return r.json(); })
          .then(function (d) { return (d && d.result) || {}; });
    }

    function soDigitos(v) { return (v || "").replace(/\D/g, ""); }

    // ------------------------------------------------------------------
    // Busca do tomador pelo documento
    //
    // Sem isso, o operador redigita nome, e-mail, telefone e cidade a cada
    // atendimento de cliente recorrente — e ele volta, porque atendimento
    // de balcão é repetitivo.
    // ------------------------------------------------------------------
    var doc = document.getElementById("gz-doc");
    if (doc) {
        var msg = document.getElementById("gz-doc-msg");
        var ultimoBuscado = "";

        function buscar() {
            var v = soDigitos(doc.value);
            if (v === ultimoBuscado) { return; }
            if (v.length !== 11 && v.length !== 14) {
                msg.textContent = "";
                msg.className = "gz-doc-msg";
                return;
            }
            ultimoBuscado = v;
            msg.textContent = "buscando...";
            msg.className = "gz-doc-msg gz-doc-buscando";

            var base = window.location.pathname.split("?")[0].replace(/\/$/, "");
            rpc(base + "/buscar", {documento: v}).then(function (d) {
                if (d && d.encontrado) {
                    // Só preenche campo vazio: se o operador já digitou
                    // algo, foi de propósito e sobrescrever seria hostil.
                    [["gz-nome", d.nome], ["gz-email", d.email],
                     ["gz-tel", d.telefone], ["gz-cidade", d.cidade],
                     ["gz-cep", d.cep]].forEach(function (par) {
                        var el = document.getElementById(par[0]);
                        if (el && !el.value && par[1]) { el.value = par[1]; }
                    });
                    msg.textContent = "cliente encontrado";
                    msg.className = "gz-doc-msg gz-doc-ok";
                } else if (d && d.valido === false) {
                    // Dígito verificador errado. Avisa aqui, enquanto o
                    // campo ainda está sob o cursor — e não depois do
                    // pagamento lançado, com a prefeitura recusando.
                    msg.textContent = (d.tipo || "documento")
                        + " inválido — confira os números";
                    msg.className = "gz-doc-msg gz-doc-invalido";
                } else {
                    // Discreto de propósito: cadastro novo é rotina, não
                    // problema. O aviso existe para que o operador
                    // perceba quando NÃO deveria ser novo — CPF digitado
                    // errado que não encontra ninguém e vira duplicata.
                    msg.textContent = "cliente novo — será cadastrado";
                    msg.className = "gz-doc-msg gz-doc-novo";
                }
            }).catch(function () {
                msg.textContent = "";
                msg.className = "gz-doc-msg";
            });
        }

        doc.addEventListener("blur", buscar);
        // Também ao completar os dígitos, para quem não sai do campo.
        doc.addEventListener("input", function () {
            var v = soDigitos(doc.value);
            if (v.length === 11 || v.length === 14) { buscar(); }
        });
    }

    // ------------------------------------------------------------------
    // Altura do cabeçalho
    //
    // O calc() do CSS precisa do valor real: o cabeçalho muda de altura
    // conforme o endereço da empresa ocupa uma ou duas linhas. Valor fixo
    // erraria em algumas filiais e geraria a barra de rolagem que se quer
    // justamente evitar.
    // ------------------------------------------------------------------
    function ajustarAltura() {
        var topo = document.querySelector(".gz-topo");
        if (!topo) { return; }
        document.documentElement.style.setProperty(
            "--gz-topo", topo.offsetHeight + "px");
    }
    ajustarAltura();
    window.addEventListener("resize", ajustarAltura);

    // ------------------------------------------------------------------
    // Alternância entre nota e recibo
    //
    // O bloco de motivo só aparece no modo recibo: pedir justificativa
    // para quem está emitindo nota normalmente seria ruído.
    // ------------------------------------------------------------------
    var tipoNota = document.getElementById("gz-tipo-nota");
    var tipoRecibo = document.getElementById("gz-tipo-recibo");
    var blocoMotivo = document.getElementById("gz-motivo-bloco");
    if (tipoRecibo && blocoMotivo) {
        function alternar() {
            blocoMotivo.className = tipoRecibo.checked ? "" : "gz-oculto";
            var btn = document.querySelector("#gz-form button[type=submit]");
            if (btn && !btn.disabled) {
                btn.textContent = tipoRecibo.checked
                    ? "Receber e gerar recibo"
                    : "Receber e emitir nota";
            }
        }
        tipoNota.addEventListener("change", alternar);
        tipoRecibo.addEventListener("change", alternar);
        alternar();
    }

    // ------------------------------------------------------------------
    // Aviso de limite enquanto digita
    //
    // O servidor é quem barra de fato — validação no navegador é
    // contornável. Isto existe só para avisar antes de o operador
    // preencher o resto e descobrir a recusa no fim.
    // ------------------------------------------------------------------
    var campoValor = document.getElementById("gz-valor");
    if (campoValor) {
        var aviso = document.getElementById("gz-valor-msg");
        var teto = parseFloat(campoValor.dataset.teto || "0");
        var msgTeto = campoValor.dataset.msg || "Valor acima do limite.";
        var btn = document.querySelector("#gz-form button[type=submit]");
        // o servidor já pode ter desligado o botão (sem forma de pagamento): não religar
        var travadoNoServidor = !!(btn && btn.disabled);

        campoValor.addEventListener("input", function () {
            var c = gzEmissaoReais.centavos(campoValor.value || "0");
            var ambiguo = isNaN(c);
            var excede = !ambiguo && teto > 0 && c / 100 > teto;
            aviso.textContent = ambiguo
                ? "Escreva os centavos depois da vírgula (ex.: 1.500,00 ou 1,50)."
                : (excede ? msgTeto : "");
            excede = excede || ambiguo;
            aviso.className = excede ? "gz-erro" : "gz-erro gz-oculto";
            campoValor.classList.toggle("gz-campo-erro", excede);
            if (btn) { btn.disabled = travadoNoServidor || excede; }
        });
    }

    // ------------------------------------------------------------------
    // Um envio só (FIN-6 / UIX-02, avaliação de 11/11/2026)
    //
    // Com a Focus demorando, o segundo toque em "Receber e emitir nota"
    // gerava a segunda nota. O botão desliga no envio e diz que está
    // trabalhando; a garantia de verdade é do servidor (a chave oculta do
    // formulário devolve o mesmo atendimento) — isto evita o segundo POST.
    // ------------------------------------------------------------------
    var formulario = document.getElementById("gz-form");
    if (formulario) {
        formulario.addEventListener("submit", function (ev) {
            var botao = document.getElementById("gz-enviar");
            if (formulario.dataset.enviando === "1") {
                ev.preventDefault();
                return;
            }
            formulario.dataset.enviando = "1";
            if (botao) {
                botao.dataset.rotulo = botao.textContent;
                botao.disabled = true;
                botao.textContent = "Emitindo…";
            }
        });
        // Voltar pelo histórico (bfcache) traz a página como ficou: religa.
        window.addEventListener("pageshow", function (ev) {
            if (ev.persisted) {
                formulario.dataset.enviando = "";
                var botao = document.getElementById("gz-enviar");
                if (botao && botao.dataset.rotulo) {
                    botao.disabled = false;
                    botao.textContent = botao.dataset.rotulo;
                }
            }
        });
    }

    // ------------------------------------------------------------------
    // Acompanhamento da nota
    //
    // A administração leva de segundos a minutos. Recarregar a página na
    // mão com o cliente esperando é ruim; a consulta periódica resolve e
    // para sozinha quando conclui.
    // ------------------------------------------------------------------
    var area = document.getElementById("gz-nota");
    if (area) {
        var token = area.dataset.token;
        var registro = area.dataset.registro;
        var tentativas = 0;
        var MAX = 40;   // ~2 minutos a 3s

        function render(d) {
            if (d.fiscal_state === "authorized") {
                area.innerHTML =
                    '<div class="gz-nota-ok">' +
                    '<strong>Nota fiscal ' + (d.numero || "") + ' autorizada</strong>' +
                    (d.codigo ? '<div class="gz-cod">Cód. ' + d.codigo + '</div>' : '') +
                    '</div>' +
                    '<div class="gz-downloads">' +
                    // Imprimir abre o PDF numa aba e dispara o diálogo de
                    // impressão. Sem abrir, imprimir a página traria a tela
                    // do sistema em vez do documento fiscal.
                    (d.tem_pdf ? '<button type="button" class="gz-btn gz-btn-dl" ' +
                        'onclick="gzImprimirNota(\'' + token + '\',' + registro + ')">' +
                        'Imprimir</button>' : '') +
                    (d.tem_pdf ? '<a class="gz-btn gz-btn-dl gz-btn-sec" href="/emitir/' +
                        token + '/baixar/' + registro + '/pdf">Baixar PDF</a>' : '') +
                    (d.tem_xml ? '<a class="gz-btn gz-btn-dl gz-btn-sec" href="/emitir/' +
                        token + '/baixar/' + registro + '/xml">Baixar XML</a>' : '') +
                    '</div>' +
                    (d.url_publica ? '<a class="gz-link-pub" target="_blank" href="' +
                        d.url_publica + '">Ver na prefeitura</a>' : '');
                return true;
            }
            if (d.situacao === "erro") {
                area.innerHTML =
                    '<div class="gz-nota-erro">' +
                    '<strong>A nota não foi emitida</strong>' +
                    '<p>O pagamento está registrado. A nota será reenviada ' +
                    'pelo administrador.</p>' +
                    (d.mensagem ? '<small>' + d.mensagem + '</small>' : '') +
                    '</div>';
                return true;
            }
            return false;
        }

        function verificar() {
            tentativas += 1;
            rpc("/emitir/" + token + "/status/" + registro, {}).then(function (d) {
                if (render(d)) { return; }
                if (tentativas < MAX) {
                    setTimeout(verificar, 3000);
                } else {
                    // Desistir de esperar não é falha: o recibo já saiu e a
                    // nota chega por e-mail quando autorizar.
                    var pend = document.getElementById("gz-nota-pend");
                    if (pend) {
                        pend.innerHTML = "A nota ainda está em processamento. " +
                            "Ela será enviada por e-mail quando autorizada.";
                        pend.className = "gz-nota-pend";
                    }
                }
            }).catch(function () {
                if (tentativas < MAX) { setTimeout(verificar, 5000); }
            });
        }

        setTimeout(verificar, 1500);
    }

    // ------------------------------------------------------------------
    // Impressão da nota
    //
    // Precisa ser global: o botão é criado por innerHTML depois que a
    // administração autoriza, e handlers ligados antes não o alcançam.
    //
    // Abre o PDF numa aba oculta e chama print() nela. Imprimir a página
    // atual traria a tela do sistema — cabeçalho, formulário, botões — em
    // vez do documento fiscal.
    // ------------------------------------------------------------------
    window.gzImprimirNota = function (token, registro) {
        var url = "/emitir/" + token + "/baixar/" + registro + "/pdf";
        var frame = document.getElementById("gz-print-frame");
        if (!frame) {
            frame = document.createElement("iframe");
            frame.id = "gz-print-frame";
            frame.style.display = "none";
            document.body.appendChild(frame);
        }
        frame.src = url;
        frame.onload = function () {
            try {
                frame.contentWindow.focus();
                frame.contentWindow.print();
            } catch (e) {
                // Alguns navegadores bloqueiam print() em iframe de PDF.
                // Abrir em aba nova é o caminho que sempre funciona.
                window.open(url, "_blank");
            }
        };
    };
})();

/* ── Pagamento dividido ─────────────────────────────────────────────
   O somatório é conferido aqui E no servidor. Aqui porque o operador
   precisa ver a diferença enquanto digita, com o cliente esperando;
   no servidor porque validação de navegador não é validação — basta
   desligar o JS para lançar uma fatura meio paga.

   A conta usa centavos inteiros. Somar 0.1 + 0.2 em ponto flutuante dá
   0.30000000000000004, e o operador veria "faltam R$ 0,00" com o botão
   recusando o envio. */
(function () {
    "use strict";

    function iniciar() {
        var check = document.getElementById("gz-dividir-ck");
        var campos = document.getElementById("gz-dividir-campos");
        var saldo = document.getElementById("gz-dividir-saldo");
        if (!check || !campos || !saldo) { return; }

        var total = document.querySelector('input[name="valor"]');
        var extras = campos.querySelectorAll(".gz-valor-dividido");

        function formatar(c) {
            return "R$ " + (c / 100).toFixed(2).replace(".", ",");
        }

        function recalcular() {
            if (campos.classList.contains("gz-oculto")) {
                saldo.textContent = "";
                return;
            }
            var alvo = gzEmissaoReais.centavos(total ? total.value : "0");
            var soma = 0;
            extras.forEach(function (campo) { soma += gzEmissaoReais.centavos(campo.value); });

            // A primeira forma leva o resto. É como a recepção pensa:
            // "R$ 20 no cartão, o resto em dinheiro" — e evita obrigar
            // o operador a fazer a subtração de cabeça.
            var primeira = alvo - soma;
            if (isNaN(primeira)) {
                saldo.textContent = "Escreva os centavos depois da vírgula "
                    + "(ex.: 1.500,00 ou 1,50).";
                saldo.className = "gz-ajuda gz-saldo-erro";
            } else if (primeira < 0) {
                saldo.textContent = "As formas somam " + formatar(soma)
                    + ", acima do total de " + formatar(alvo) + ".";
                saldo.className = "gz-ajuda gz-saldo-erro";
            } else {
                saldo.textContent = "Na forma selecionada acima: "
                    + formatar(primeira) + ".";
                saldo.className = "gz-ajuda gz-saldo-ok";
            }
        }

        check.addEventListener("change", function () {
            campos.classList.toggle("gz-oculto", !check.checked);
            if (!check.checked) {
                extras.forEach(function (c) { c.value = ""; });
            }
            recalcular();
        });
        extras.forEach(function (c) {
            c.addEventListener("input", recalcular);
        });
        if (total) { total.addEventListener("input", recalcular); }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", iniciar);
    } else {
        iniciar();
    }
})();
