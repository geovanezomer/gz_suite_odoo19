/* GZ Autoatendimento — as etapas da inclusão de dependentes.
 *
 * Monta o formulário em cada `.gz-adesao` da página (o bloco do editor ou
 * a página /adesao). No modo de edição do site não monta: o editor mostra
 * o aviso que o bloco traz.
 * Funil curto (FM2, 2110a, 21/10/2026): T1 convênio + CPF (com o cartão de preço da unidade) →
 * T2 celular e o código ÚNICO → T3 seus dados (CEP primeiro; endereço livre) → T4 dependentes
 * ([Só eu] / [+ Adicionar], total ao vivo) → T5 revise e assine ("Assinar como <nome>", sem outro
 * código na mesma sessão de 30 min) → T6 as fotos ([Enviar agora] [Enviar depois] [Levo na
 * recepção]). Inclusão de dependente: T1 → T2 → T4 → T5. A página pergunta o CONVÊNIO, não a
 * cidade (o dono, 21/10). Página com convênio FIXO (marcada no convênio, /adesao/<endereço> ou
 * ?convenio=) já vem com ele marcado.
 * Pedido em andamento (10/10/2026): o CPF com pedido enviado vê a situação
 * e altera o MESMO pedido (inclui, corrige, remove) com o código no celular
 * confirmado, até a conferência da equipe.
 * Tela final (AD2W, 15/10/2026): o servidor monta (`_gz_tela_final`, a mesma da
 * página do gz_sign depois de assinar) e `desenharTelaFinal` só desenha —
 * nenhuma frase do processo mora aqui. A assinatura abre sozinha em 5 s, com
 * a contagem anunciada e "Assinar depois" (WCAG 2.2.1).
 * Toda regra está no servidor; aqui só a conversa com a pessoa.
 * Câmera guiada (2010c, FK2): as fotos (conta, documento, verso, selfie) pela câmera ao vivo do
 * núcleo do `gz_clinica` (`gz_adesao_camera.js`), também a webcam do computador; o arquivo fica
 * como "Enviar arquivo". As gravações parciais saem uma por vez (`gravarParcial`, J3-B2).
 */
import {
    criarCampoCamera,
    fecharCameraAberta,
    melhorarPaginaDocumentos,
    textosDaCamera,
} from "@gz_clinica_adesao/js/gz_adesao_camera";
import { chamarServidor } from "@gz_clinica_adesao/js/gz_adesao_rede";

(function () {
    "use strict";
    var d = document;
    if (d.body.classList.contains("editor_enable") || /[?&]enable_editor=/.test(location.search)) {
        return;
    }
    /* Segundos até a assinatura abrir sozinha na tela final (decisão de
       02/10/2026: no momento de maior engajamento, sem o clique extra). Era
       1,8 s, sem aviso: leitor de tela e leitura lenta não acompanhavam. */
    var ABRIR_ASSINATURA_S = 5;
    // 2611b: a relação é perguntada, nunca restrita (a mesma lista de PARENTESCO, adesao.py)
    var PARENTESCO = [["filho", "Filho(a)"], ["enteado", "Enteado(a)"],
        ["conjuge", "Cônjuge ou companheiro(a)"], ["pai_mae", "Pai ou mãe"], ["neto", "Neto(a)"],
        ["avo", "Avô ou avó"], ["irmao", "Irmão(ã)"], ["outro", "Outro vínculo"]];

    function el(tag, attrs, filhos) {
        var n = d.createElement(tag);
        Object.keys(attrs || {}).forEach(function (k) {
            if (k === "text") { n.textContent = attrs[k]; }
            else if (k === "html") { n.innerHTML = attrs[k]; }
            else { n.setAttribute(k, attrs[k]); }
        });
        (filhos || []).forEach(function (f) { if (f) { n.appendChild(f); } });
        return n;
    }
    /* Símbolo decorativo (emoji, seta, marca): o leitor de tela não o lê. */
    function icone(simbolo) {
        return el("span", {"aria-hidden": "true", text: simbolo});
    }
    /* FN1 (2110b): "Convênio " + o nome — só quando o nome do convênio já não começa com
       "Convênio" (sem diferenciar maiúsculas nem acento): "Convênio Coopera", nunca
       "Convênio Convênio Coopera". */
    function semAcento(texto) {
        return String(texto || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
    }
    function jaDizConvenio(nome) {
        return /^convenio(\s|$)/.test(semAcento(nome).trim());
    }
    function comConvenio(nome) {
        nome = String(nome || "").trim();
        if (!nome) { return ""; }
        return jaDizConvenio(nome) ? nome : "Convênio " + nome;
    }
    /* FN1: o e-mail do titular é obrigatório no site; o servidor confere de novo
       (`_gz_validar_titular`, a mesma forma). */
    var EMAIL_RE = /^[^@\s,;<>"']+@[^@\s,;<>"']+\.[^@\s,;<>"'.]{2,}$/;
    function erroEmail(valor) {
        valor = (valor || "").trim();
        if (!valor) { return "Informe o seu e-mail (ex.: nome@gmail.com)."; }
        if (!EMAIL_RE.test(valor)) { return "Confira o e-mail: ele precisa ter o @ e o final (ex.: nome@gmail.com)."; }
        return null;
    }
    function copiarTexto(texto) {
        if (navigator.clipboard && window.isSecureContext) {
            return navigator.clipboard.writeText(texto);
        }
        return new Promise(function (ok, falha) {
            var area = el("textarea", {"class": "position-fixed opacity-0", "aria-hidden": "true"});
            area.value = texto;
            d.body.appendChild(area);
            area.select();
            try { if (d.execCommand("copy")) { ok(); } else { falha(new Error("cópia recusada")); } }
            catch (e) { falha(e); }
            area.remove();
        });
    }
    function chamar(url, params) {
        // 2611f: a resposta que não é do servidor (HTML da rede da pessoa, internet caída) vira
        // uma frase clara — antes, "Unexpected token '<'..." (gz_adesao_rede.js)
        return chamarServidor(url, params);
    }
    function mascaraCpf(v) {
        var n = v.replace(/\D/g, "").slice(0, 11);
        return n.replace(/(\d{3})(\d)/, "$1.$2").replace(/(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
            .replace(/(\d{3})\.(\d{3})\.(\d{3})(\d)/, "$1.$2.$3-$4");
    }
    /* 2010c (FJ2): a conta de luz e o documento aceitam PDF (a CNH digital e a identidade
       digital). O PDF vai como está: nunca passa pelo `reduzirFoto` (o canvas não abre PDF).
       O servidor reconhece pela assinatura `%PDF-`, não por isto aqui. */
    var PDF_MAX_BYTES = 6 * 1024 * 1024;     // o mesmo limite do servidor (FOTO_MAX_BYTES)
    var FRASE_HEIC = "O formato da foto do iPhone não abriu aqui; tire a foto pela câmera desta página.";
    function ehPdf(arquivo) {
        return arquivo.type === "application/pdf" || /\.pdf$/i.test(arquivo.name || "");
    }
    function ehHeic(arquivo) {
        return /^image\/hei[cf]/i.test(arquivo.type || "") || /\.hei[cf]$/i.test(arquivo.name || "");
    }
    function lerComoDado(arquivo) {
        return new Promise(function (ok, falha) {
            var leitor = new FileReader();
            leitor.onload = function () { ok(leitor.result); };
            leitor.onerror = falha;
            leitor.readAsDataURL(arquivo);
        });
    }
    /* A frase da recusa do arquivo, para a pessoa. */
    function fraseDoArquivo(erro) {
        var codigo = erro && erro.codigo;
        if (codigo === "heic") { return FRASE_HEIC; }
        if (codigo === "pdf_grande") { return "O PDF passa de 6 MB. Envie um PDF menor ou tire uma foto."; }
        if (codigo === "pdf_nao_aceito") { return "Aqui vale só foto: tire a foto pela câmera."; }
        return "Não conseguimos ler a foto. Tente de novo.";
    }
    function erroArquivo(codigo) {
        var erro = new Error(codigo);
        erro.codigo = codigo;
        return erro;
    }
    /* Foto: reduzida no aparelho (`reduzirFoto`). PDF (só onde `aceitaPdf`): como está, até
       PDF_MAX_BYTES. Devolve {dado, pdf}. */
    function prepararArquivo(arquivo, maximo, aceitaPdf) {
        if (ehPdf(arquivo)) {
            if (!aceitaPdf) { return Promise.reject(erroArquivo("pdf_nao_aceito")); }
            if (arquivo.size > PDF_MAX_BYTES) { return Promise.reject(erroArquivo("pdf_grande")); }
            return lerComoDado(arquivo).then(function (dado) { return {dado: dado, pdf: true}; });
        }
        return reduzirFoto(arquivo, maximo).then(function (dado) { return {dado: dado, pdf: false}; });
    }
    function reduzirFoto(arquivo, maximo) {
        // Foto do celular chega com 4-8 MB: reduz antes de enviar (1024 px;
        // documentos a 1600, para continuarem legíveis na conferência).
        maximo = maximo || 1024;
        if (ehPdf(arquivo)) {
            // PDF não se reduz (e o canvas nem abre): quem manda PDF usa `prepararArquivo`.
            return Promise.reject(erroArquivo("pdf_nao_aceito"));
        }
        return new Promise(function (ok, falha) {
            var leitor = new FileReader();
            leitor.onload = function () {
                var img = new Image();
                img.onload = function () {
                    var escala = Math.min(1, maximo / Math.max(img.width, img.height));
                    var c = d.createElement("canvas");
                    c.width = Math.round(img.width * escala); c.height = Math.round(img.height * escala);
                    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
                    ok(c.toDataURL("image/jpeg", 0.85));
                };
                // HEIC do iPhone que este navegador não abre: a frase que diz o que fazer.
                img.onerror = function () { falha(erroArquivo(ehHeic(arquivo) ? "heic" : "ilegivel")); };
                img.src = leitor.result;
            };
            leitor.onerror = falha;
            leitor.readAsDataURL(arquivo);
        });
    }

    function montar(raiz) {
        raiz.textContent = "";
        var caixa = el("div", {"class": "card shadow-sm"});
        var corpo = el("div", {"class": "card-body p-4"});
        // Informação é `status`; só erro é `alert` (o mesmo nó com os dois se contradizia).
        var aviso = el("div", {"class": "alert d-none", "role": "status"});
        caixa.appendChild(corpo);
        raiz.appendChild(caixa);

        function mostrarAviso(texto, tipo) {
            tipo = tipo || "danger";
            aviso.className = "alert alert-" + tipo + (texto ? "" : " d-none");
            aviso.setAttribute("role", tipo === "danger" ? "alert" : "status");
            aviso.textContent = texto || "";
            // UIX-03 (11/11/2026): no celular o aviso fica ~1000 px acima do "Continuar" — o erro
            // rola até a vista (o aviso informativo não puxa a página)
            if (texto && tipo === "danger" && aviso.scrollIntoView) {
                aviso.scrollIntoView({block: "center", behavior: "smooth"});
            }
        }
        /* UIX-04 (11/11/2026): rótulo ligado ao campo (`for` → `id`) — tocar no rótulo foca o
           campo, e o leitor de tela lê o nome. Campo sem id ganha um único nesta página. */
        var proximoId = 0;
        function idDoCampo(e) {
            if (!e.id) { proximoId += 1; e.id = "gz_campo_" + proximoId; }
            return e.id;
        }
        /* Cada tela troca o conteúdo e leva o foco ao título (tabindex -1): o
           leitor de tela percebe a troca de etapa. Na primeira tela, sem
           interação ainda, não: a página não pula para o formulário.
           `opcoes`: {icone, semAjuda} — a tela final traz a recepção da
           unidade no lugar do "Prefiro fazer com ajuda". */
        function tela(titulo, subtitulo, conteudo, opcoes) {
            opcoes = opcoes || {};
            pararAbertura();
            fecharCameraAberta();          // FK2: nenhuma câmera fica ligada fora da sua tela
            corpo.textContent = "";
            var titulo1 = el("h4", {"class": "mb-1", "tabindex": "-1"});
            if (opcoes.icone) {
                var marca = icone(opcoes.icone);
                marca.className = "text-success me-1";
                titulo1.appendChild(marca);
            }
            titulo1.appendChild(d.createTextNode(titulo || ""));
            var cabeca = el("div", {"class": "d-flex justify-content-between align-items-start gap-2"}, [titulo1]);
            if (emAndamento) {
                // Computador compartilhado (02/10/2026): o próximo não pode
                // cair no cadastro de outra pessoa.
                var recomecar = el("button", {"type": "button", "class": "btn btn-outline-secondary text-nowrap gz-alvo",
                    "title": "Apaga deste computador o que foi preenchido e volta ao início"},
                    [icone("↺ "), d.createTextNode("Recomeçar")]);
                recomecar.addEventListener("click", function () {
                    if (window.confirm("Recomeçar do zero? Os dados preenchidos neste computador serão apagados.")) {
                        reiniciar("");
                    }
                });
                cabeca.appendChild(recomecar);
            }
            corpo.appendChild(cabeca);
            if (subtitulo) { corpo.appendChild(el("p", {"class": "text-muted mb-3", text: subtitulo})); }
            corpo.appendChild(aviso);
            mostrarAviso("");
            if (avisoPendente) { mostrarAviso(avisoPendente, "info"); avisoPendente = ""; }
            // Parte ausente (null) é ignorada: a tela nunca quebra por ela.
            conteudo.forEach(function (c) { if (c) { corpo.appendChild(c); } });
            // "Prefiro fazer com ajuda" em TODAS as telas (02/10/2026). FM2: o número muda quando o
            // convênio é escolhido na primeira tela (`atualizarAjuda`).
            ajudaEl = null;
            if (!opcoes.semAjuda) {
                ajudaEl = el("a", {"class": "btn btn-outline-success w-100 mt-4 gz-alvo", "href": suporteLink || "#",
                    "target": "_blank", "rel": "noopener"}, [icone("💬 "), d.createTextNode("Prefiro fazer com ajuda")]);
                corpo.appendChild(ajudaEl);
                atualizarAjuda();
            }
            if (interagiu) { titulo1.focus(); }
        }
        var ajudaEl = null;
        function atualizarAjuda() {
            if (!ajudaEl) { return; }
            ajudaEl.classList.toggle("d-none", !suporteLink);
            if (suporteLink) { ajudaEl.setAttribute("href", suporteLink); }
        }
        function botao(texto, classe) {
            return el("button", {"type": "button", "class": "btn btn-lg w-100 " + (classe || "btn-primary"), text: texto});
        }
        function ocupado(b, sim, texto) { b.disabled = sim; b.textContent = texto; }

        var convenio = null;   // {id, nome, contato, cartao}

        /* J3-B2 (auditoria funcional 2010c): as gravações parciais do cadastro (a foto que
           acabou de chegar, o tipo do documento, o "Continuar") saem UMA POR VEZ — a seguinte
           espera a anterior. Duas ao mesmo tempo no mesmo pedido batiam no "could not
           serialize access due to concurrent update" (o Odoo repetia; o dado ficava certo, mas
           o log de produção enchia de ERROR). O envio final (`titular`) também espera a fila.
           Falha de uma não trava as seguintes: cada chamada trata o próprio erro. */
        var filaParcial = Promise.resolve();
        function emFila(tarefa) {
            var vez = filaParcial.then(tarefa);
            filaParcial = vez.catch(function () { /* a próxima segue */ });
            return vez;
        }
        function gravarParcial(dados) {
            return emFila(function () { return chamar("/adesao/api/titular_parcial", {dados: dados}); });
        }

        /* Recomeçar: este navegador esquece a solicitação (a pessoa ainda
           continua pelo link do WhatsApp, no celular). E, sem uso por 15
           minutos, recomeça sozinho — quem sai sem clicar em nada não deixa
           o cadastro aberto para o próximo. */
        var emAndamento = false;
        /* O "Prefiro fazer com ajuda" de cada tela. Na primeira tela, o suporte do site (02/10);
           escolhido o convênio, a recepção DA UNIDADE dele, e sem número nela, nenhum botão —
           nunca o de outra unidade (achado 5 da auditoria de 16/10/2026). */
        var suporteLink = null;
        var avisoPendente = "";      // mostrado pela PRÓXIMA tela (a inicial carrega depois)
        var ultimoUso = Date.now();
        var INATIVIDADE_MS = 15 * 60 * 1000;
        var interagiu = false;       // o foco só segue as telas depois do 1º toque
        var cronometro = null;       // a abertura automática da assinatura em curso
        function pararAbertura() {
            if (cronometro) { clearInterval(cronometro); cronometro = null; }
        }
        ["click", "keydown", "input", "touchstart"].forEach(function (evento) {
            raiz.addEventListener(evento, function () { ultimoUso = Date.now(); interagiu = true; }, {passive: true});
        });
        function reiniciar(motivo) {
            emAndamento = false;
            pararAbertura();
            chamar("/adesao/api/reiniciar", {}).catch(function () { /* segue mesmo assim */ })
                .then(function () {
                    avisoPendente = motivo || "";
                    inicio();
                });
        }
        setInterval(function () {
            if (emAndamento && Date.now() - ultimoUso > INATIVIDADE_MS) {
                interagiu = false;   // ninguém na frente: a página não pula para cá
                reiniciar("Por segurança, a página recomeçou depois de 15 minutos sem uso.");
            }
        }, 30000);

        /* FM2 (2110a): a medição do funil — a tela em que a pessoa chegou (só a etapa, sem dado).
           Na mesma fila das gravações (J3-B2): nunca duas no mesmo pedido ao mesmo tempo. */
        function marcarEtapa(etapa) {
            emFila(function () { return chamar("/adesao/api/etapa", {etapa: etapa}); })
                .catch(function () { /* a medição nunca atrapalha */ });
        }
        var inicioT1 = Date.now();

        /* 0. Entrada */
        function inicio() {
            var ref = raiz.getAttribute("data-convenio") ||
                new URLSearchParams(location.search).get("convenio") || "";
            corpo.textContent = "Carregando…";
            chamar("/adesao/api/opcoes", {pagina: location.pathname, convenio: ref}).then(function (r) {
                suporteLink = r.suporte || null;
                // FM2: quem recarregou a página volta à tela em que estava (assinar ou as fotos).
                if (r.fotos) { emAndamento = true; telaFotos(r.fotos, r.tela); return; }
                if (r.revisar) { emAndamento = true; telaRevisar(r.revisar, {}); return; }
                if (r.pedido) {                                        // link pessoal do pedido
                    emAndamento = true;
                    telaPedido(r.pedido, {final: r.final, link: true});
                    return;
                }
                if (r.sessao && r.sessao.edicao) {                     // alterando o pedido
                    emAndamento = true;
                    telaEdicao(r.sessao);
                    return;
                }
                if (r.sessao) {                                        // link pessoal / retomada
                    emAndamento = true;
                    if (r.sessao.cadastro && !(r.sessao.titular_salvo && r.sessao.salvos &&
                            r.sessao.salvos.etapa === 2 && r.sessao.salvos.dados.uc)) { telaDados(r.sessao); }
                    else { telaDependentes(r.sessao); }
                    return;
                }
                telaEntrada(r);
                if (new URLSearchParams(location.search).get("convite") === "invalido") {
                    mostrarAviso("Seu link venceu ou já foi usado. Continue por aqui: leva 1 minuto.", "info");
                }
            }).catch(function (e) { corpo.textContent = e.message; });
        }

        /* T1 (FM2, 21/10/2026): o CONVÊNIO e o CPF numa tela só — o dono: "Ao invés de perguntar a
           cidade da pessoa, pergunte o convênio" (há convênio que pega um pedaço de outra cidade).
           O cartão de preço da unidade do convênio aparece assim que ele é escolhido. Página com
           convênio fixo (/adesao/<endereço>, ?convenio=, página marcada): já vem marcado. */
        /* 14/11 (dono): o preço em destaque da PÁGINA (fora do bloco) acompanha o convênio
           escolhido. A página marca os pontos: [data-gz-preco-dependente] (o valor),
           [data-gz-preco-convenio] (", no convênio X") e [data-gz-preco-prefixo="por"] (o
           "a partir de" vira o texto do atributo). Sem convênio, volta o texto da página. Página
           sem os atributos: nada muda. O valor vem do servidor (valor_dependente do convênio).
           14/11 (dono): também a frase principal, [data-gz-chamada], vira a "Chamada no site" do
           convênio (gz_adesao_chamada); sem ela, fica o texto da página. */
        function precoNaPagina(c) {
            var valor = c ? (+c.valor_dependente || 0) : 0;
            function original(alvo) {
                if (!alvo.hasAttribute("data-gz-preco-original")) {
                    alvo.setAttribute("data-gz-preco-original", alvo.textContent);
                }
                return alvo.getAttribute("data-gz-preco-original");
            }
            d.querySelectorAll("[data-gz-preco-dependente]").forEach(function (alvo) {
                var texto = original(alvo);
                alvo.textContent = valor ? "R$ " + valor.toFixed(2).replace(".", ",") : texto;
            });
            d.querySelectorAll("[data-gz-preco-prefixo]").forEach(function (alvo) {
                var texto = original(alvo);
                alvo.textContent = valor ? alvo.getAttribute("data-gz-preco-prefixo") : texto;
            });
            d.querySelectorAll("[data-gz-chamada]").forEach(function (alvo) {
                var texto = original(alvo);
                alvo.textContent = (c && c.chamada) ? c.chamada : texto;
            });
            d.querySelectorAll("[data-gz-preco-convenio]").forEach(function (alvo) {
                alvo.textContent = valor ? ", no convênio " + c.nome : "";
            });
        }
        function telaEntrada(r) {
            var fixo = r.fixo;
            var lista = r.convenios || [];
            if (!fixo && !lista.length) {
                tela("Autoatendimento indisponível", "Fale com a nossa recepção.", []);
                return;
            }
            inicioT1 = Date.now();
            var suporteSite = r.suporte || null;
            var cartao = el("div", {"class": "alert alert-success mb-3 d-none", "role": "status",
                "data-gz-cartao": "1"});
            var escolhido = null;
            function escolher(c) {
                escolhido = c;
                precoNaPagina(c);
                cartao.textContent = (c && c.cartao) || "";
                cartao.classList.toggle("d-none", !(c && c.cartao));
                // Escolhido o convênio, a recepção DA UNIDADE dele; antes, o suporte do site.
                suporteLink = c ? (c.contato || null) : suporteSite;
                atualizarAjuda();
            }
            var partes = [];
            var qual = null;
            if (fixo) {
                partes.push(el("p", {"class": "mb-2"}, [d.createTextNode(jaDizConvenio(fixo.nome) ? "" : "Convênio "),
                    el("strong", {text: fixo.nome})]));
            } else {
                qual = el("select", {"class": "form-select form-select-lg", "aria-label": "Seu convênio",
                    "data-gz-convenio": "1"});
                qual.appendChild(el("option", {"value": "", text: "Escolha o seu convênio"}));
                lista.forEach(function (c, i) { qual.appendChild(el("option", {"value": String(i), text: c.nome})); });
                qual.appendChild(el("option", {"value": "fora", text: "Meu convênio não está na lista"}));
                qual.addEventListener("change", function () {
                    if (qual.value === "fora") { telaInteresse(); return; }
                    escolher(qual.value === "" ? null : lista[+qual.value]);
                });
                partes.push(el("label", {"class": "form-label", "for": "gz_adesao_convenio", text: "Seu convênio"}));
                qual.id = "gz_adesao_convenio";
                partes.push(qual);
                // 19/11 (dono): abre em "Escolha o seu convênio" (desfaz o "primeiro da lista" de
                // 14/11); com UM convênio só, ele já vem escolhido.
                if (lista.length === 1) { qual.value = "0"; }
            }
            partes.push(el("div", {"class": "mt-3"}, [cartao]));
            var cpf = el("input", {"class": "form-control form-control-lg", "inputmode": "numeric",
                "autocomplete": "off", "placeholder": "000.000.000-00", "aria-label": "CPF do titular",
                "id": "gz_adesao_cpf"});
            cpf.addEventListener("input", function () { cpf.value = mascaraCpf(cpf.value); });
            partes.push(el("label", {"class": "form-label", "for": "gz_adesao_cpf", text: "CPF do titular"}), cpf);
            var b = botao("Começar");
            b.addEventListener("click", function () {
                if (!escolhido) { mostrarAviso("Escolha o seu convênio."); return; }
                if (cpf.value.replace(/\D/g, "").length !== 11) { mostrarAviso("Digite o CPF do titular (11 números)."); return; }
                ocupado(b, true, "Verificando…");
                chamar("/adesao/api/identificar", {cpf: cpf.value, convenio_id: escolhido.id,
                    desde_t1: Math.round((Date.now() - inicioT1) / 1000)}).then(function (x) {
                    ocupado(b, false, "Começar");
                    if ("contato" in x) { suporteLink = x.contato || null; }   // o da unidade
                    if (!x.ok) { mostrarAviso(x.erro); atualizarAjuda(); return; }
                    convenio = escolhido;
                    emAndamento = true;
                    if (x.em_curso) { telaPedido(x.pedido, {final: x.final, contato: x.contato}); return; }
                    telaCelular(x);
                }).catch(function (e) { ocupado(b, false, "Começar"); mostrarAviso(e.message); });
            });
            partes.push(el("div", {"class": "mt-3"}, [b]));
            partes.push(el("p", {"class": "small text-muted mt-2 mb-0", text: "Se você já tem cadastro, " +
                "incluímos os seus dependentes; se não, fazemos o seu cadastro agora. Leva 2 a 3 minutos."}));
            tela("Pré-Cadastro e dependentes", "", partes);
            escolher(fixo || (lista.length === 1 ? lista[0] : null));
        }
        function telaInteresse() {
            var nome = el("input", {"class": "form-control", "autocomplete": "name", "aria-label": "Seu nome"});
            var fone = el("input", {"class": "form-control", "inputmode": "tel", "placeholder": "(48) 99999-9999", "aria-label": "WhatsApp"});
            var cidade = el("input", {"class": "form-control", "aria-label": "Sua cidade"});
            var b = botao("Quero ser avisado");
            b.addEventListener("click", function () {
                ocupado(b, true, "Enviando…");
                chamar("/adesao/api/interesse", {nome: nome.value, telefone: fone.value, cidade: cidade.value}).then(function (r) {
                    ocupado(b, false, "Quero ser avisado");
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    tela("Obrigado!", "Avisaremos quando o autoatendimento chegar ao seu convênio.", []);
                }).catch(function (e) { ocupado(b, false, "Quero ser avisado"); mostrarAviso(e.message); });
            });
            var voltar = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Voltar"});
            voltar.addEventListener("click", inicio);
            tela("O seu convênio ainda não está aqui", "Deixe seu contato: avisamos quando ele entrar.", [
                el("label", {"class": "form-label", text: "Seu nome"}), nome,
                el("label", {"class": "form-label mt-2", text: "WhatsApp com DDD"}), fone,
                el("label", {"class": "form-label mt-2", text: "Sua cidade"}), cidade,
                el("div", {"class": "mt-3"}, [b]), voltar]);
        }
        function linkRecepcao(contato) {
            return contato ? el("a", {"class": "btn btn-outline-success w-100 mt-2", "href": contato,
                "target": "_blank", "rel": "noopener", text: "Falar com a recepção pelo WhatsApp"}) : null;
        }

        /* FW2 (22/10/2026): o aviso do envio do código, conforme o resultado de cada canal (o texto
           vem pronto do servidor): os dois → verde; só o e-mail ou só o WhatsApp → amarelo. */
        function avisoCodigo(x) {
            if (!x || !x.aviso) { return null; }
            var cor = x.situacao === "ambos" ? "alert-success" : "alert-warning";
            return el("div", {"class": "alert " + cor + " mb-2", "role": "status", "data-gz-aviso-codigo": x.situacao || "",
                text: x.aviso});
        }
        function erroCelular(valor) {
            var n = String(valor || "").replace(/\D/g, "");
            if (n.length === 13 && n.indexOf("55") === 0) { n = n.slice(2); }
            if (n.length !== 11 || n.charAt(2) !== "9") { return "Informe o celular com DDD (11 dígitos, começando por 9)."; }
            return null;
        }

        /* T2 (FW2, 22/10/2026): o CELULAR E o E-MAIL na mesma tela — os dois obrigatórios (o e-mail é o
           do titular: não é pedido de novo nos dados) —, e depois o código ÚNICO (FM2: o código
           confirmado aqui vale para a assinatura neste navegador por 30 minutos). O mesmo código vai
           pelo e-mail E pelo WhatsApp; o aviso diz por onde chegou. Cadastro encontrado: o código vai
           ao celular DELE (só o final aparece) — ou "Não tenho mais esse número". O campo do código
           aparece na MESMA tela, com "Reenviar código" e "Corrigir celular ou e-mail" (volta ao que
           foi digitado). Os dois canais falharam: o aviso honesto e "Tentar de novo", sem perder o
           que foi digitado. */
        function telaCelular(r) {
            var contato = r.contato || null;
            var envio = el("div");
            var fone = el("input", {"class": "form-control form-control-lg", "inputmode": "tel",
                "autocomplete": "tel", "placeholder": "(48) 99999-9999", "aria-label": "Celular com DDD",
                "id": "gz_adesao_celular", "required": "required"});
            var email = el("input", {"class": "form-control form-control-lg", "type": "email", "inputmode": "email",
                "autocomplete": "email", "placeholder": "nome@gmail.com", "aria-label": "E-mail",
                "id": "gz_adesao_email", "required": "required"});
            var trocou = false;
            var ROTULO = "Receber o código";
            var receber = botao(ROTULO);
            /* FW2b (FW2-M1): CPF com cadastro — o código vai só aos canais DO CADASTRO (o celular dele e o
               e-mail dele, se houver); na troca de celular, só ao celular novo. O texto não diz se o
               cadastro tem e-mail. */
            function campoEmail(dica) {
                return el("div", {"class": "mt-3"}, [
                    el("label", {"class": "form-label", "for": "gz_adesao_email", text: "Seu e-mail"}), email,
                    el("div", {"class": "form-text", text: dica ||
                        "O código vai também para o e-mail. É nele que chega a cópia do contrato."})]);
            }
            function enviarCodigo(params, botaoUsado) {
                var semEmail = erroEmail(email.value);
                if (semEmail) { mostrarAviso(semEmail); email.focus(); return; }
                params.email = email.value.trim();
                ocupado(botaoUsado, true, "Enviando…");
                chamar("/adesao/api/celular", params).then(function (x) {
                    ocupado(botaoUsado, false, ROTULO);
                    if (!x.ok) {
                        // os dois canais falharam (ou um limite): o que foi digitado fica
                        botaoUsado.textContent = "Tentar de novo";
                        mostrarAviso(x.erro);
                        return;
                    }
                    mostrarCodigo(x);
                }).catch(function (e) { ocupado(botaoUsado, false, ROTULO); mostrarAviso(e.message); });
            }
            receber.addEventListener("click", function () {
                var semCelular = erroCelular(fone.value);
                if (semCelular) { mostrarAviso(semCelular); fone.focus(); return; }
                enviarCodigo({celular: fone.value}, receber);
            });
            function campoNumero() {
                envio.textContent = "";
                envio.appendChild(el("label", {"class": "form-label", "for": "gz_adesao_celular",
                    text: trocou ? "Seu celular novo, com DDD" : "Seu celular com WhatsApp, com DDD"}));
                envio.appendChild(fone);
                envio.appendChild(campoEmail(trocou ? "É nele que chega a cópia do contrato. O código vai " +
                    "para o celular novo." : ""));
                envio.appendChild(el("div", {"class": "mt-3"}, [receber]));
                if (trocou) {
                    envio.appendChild(el("p", {"class": "small text-muted mt-2", text: "Nossa equipe confirma a " +
                        "troca de número na conferência do seu pedido."}));
                } else if (r.aviso) {
                    envio.insertBefore(el("div", {"class": "alert alert-info", text: r.aviso}), envio.firstChild);
                }
            }
            if (r.encontrado) {
                var sim = botao("Enviar o código");
                var nao = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mt-2",
                    text: "Não tenho mais esse número"});
                sim.addEventListener("click", function () { enviarCodigo({}, sim); });
                nao.addEventListener("click", function () { trocou = true; campoNumero(); fone.focus(); });
                envio.appendChild(el("p", {"class": "mb-2", text: "Encontramos o seu cadastro. Vamos enviar um " +
                    "código pelo WhatsApp para o celular terminado em ••••-" + r.final + " e para o e-mail do seu " +
                    "cadastro, se houver."}));
                envio.appendChild(campoEmail("É nele que chega a cópia do contrato."));
                envio.appendChild(el("div", {"class": "mt-3"}, [sim]));
                envio.appendChild(nao);
                ROTULO = "Enviar o código";
            } else {
                campoNumero();
            }
            var area = el("div", {"class": "d-none mt-3", "data-gz-codigo": "1"});
            var avisoArea = el("div");
            var texto = el("p", {"class": "mb-2"});
            var codigo = el("input", {"class": "form-control form-control-lg text-center", "inputmode": "numeric",
                "maxlength": "6", "autocomplete": "one-time-code", "placeholder": "••••••", "aria-label": "Código"});
            var confirmar = botao("Confirmar");
            var reenviar = el("button", {"type": "button", "class": "btn btn-link w-100 mt-1", "data-gz-reenviar": "1",
                text: "Reenviar código"});
            var corrigir = el("button", {"type": "button", "class": "btn btn-link w-100", "data-gz-corrigir": "1",
                text: "Corrigir celular ou e-mail"});
            reenviar.addEventListener("click", function () {
                reenviar.disabled = true;
                chamar("/adesao/api/reenviar", {}).then(function (x) {
                    reenviar.disabled = false;
                    if (!x.ok) { mostrarAviso(x.erro); return; }
                    mostrarCodigo(x);
                    mostrarAviso(x.repetido ? "Acabamos de enviar: use o mesmo código." : "Código reenviado.", "success");
                }).catch(function (e) { reenviar.disabled = false; mostrarAviso(e.message); });
            });
            corrigir.addEventListener("click", function () {
                area.classList.add("d-none");
                envio.classList.remove("d-none");
                mostrarAviso("");
                receber.textContent = ROTULO;
                if (r.encontrado && !trocou) { email.focus(); } else { fone.focus(); }
            });
            confirmar.addEventListener("click", function () {
                ocupado(confirmar, true, "Confirmando…");
                chamar("/adesao/api/codigo", {codigo: codigo.value}).then(function (x) {
                    ocupado(confirmar, false, "Confirmar");
                    if (!x.ok) { mostrarAviso(x.erro); return; }
                    if (x.cadastro) { telaDados(x); } else { telaDependentes(x); }
                }).catch(function (e) { ocupado(confirmar, false, "Confirmar"); mostrarAviso(e.message); });
            });
            codigo.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { confirmar.click(); } });
            area.appendChild(avisoArea);
            area.appendChild(texto);
            area.appendChild(codigo);
            area.appendChild(el("div", {"class": "mt-3"}, [confirmar]));
            area.appendChild(reenviar);
            area.appendChild(corrigir);
            area.appendChild(el("p", {"class": "small text-muted mt-2 mb-1 text-center", text: "Não chegou? Fale com a recepção."}));
            var recepcao = linkRecepcao(contato);
            if (recepcao) { area.appendChild(recepcao); }
            function mostrarCodigo(x) {
                envio.classList.add("d-none");
                area.classList.remove("d-none");
                avisoArea.textContent = "";
                var caixa = avisoCodigo(x);
                if (caixa) { avisoArea.appendChild(caixa); }
                texto.textContent = x.whatsapp
                    ? "Digite o código de 6 números. Pelo WhatsApp, pode levar até 1 minuto."
                    : "Digite o código de 6 números que chegou no seu e-mail.";
                mostrarAviso("");
                codigo.value = "";
                codigo.focus();
            }
            var voltar = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Voltar"});
            voltar.addEventListener("click", function () { reiniciar(""); });
            tela(r.encontrado ? "Confirme que é você" : "Seu celular e e-mail",
                (convenio && convenio.nome ? comConvenio(convenio.nome) + ". " : "") +
                    "É por eles que você recebe o código, assina e recebe os avisos.",
                [envio, area, voltar]);
            if (r.encontrado) { email.focus(); } else { fone.focus(); }
        }

        /* T3 (FM2): os dados do titular numa tela só — nome, nascimento, sexo (FW2: o e-mail ficou
           na tela do celular, T2; o servidor usa aquele, obrigatório),
           o CEP PRIMEIRO (preenche rua, bairro, cidade e UF; tudo continua editável: o endereço é
           livre), número, complemento e a UC. Cada campo é salvo quando muda (a retomada volta com
           ele). As fotos ficam para DEPOIS da assinatura. */
        function telaDados(info) {
            marcarEtapa("t3");
            var t = {};
            function entrada(attrs) { return el("input", Object.assign({"class": "form-control"}, attrs)); }
            function campo(rotulo, e, largura, chave) {
                e.id = "gz_t_" + chave;
                return el("div", {"class": largura || "col-12"}, [el("label", {"class": "form-label mb-1",
                    "for": e.id, text: rotulo}), e]);
            }
            t.nome = entrada({"autocomplete": "name", "autocapitalize": "words"});
            t.nascimento = entrada({"type": "date"});
            t.sexo = el("select", {"class": "form-select"});
            [["", "—"], ["F", "Feminino"], ["M", "Masculino"], ["O", "Outro"]].forEach(function (o) {
                t.sexo.appendChild(el("option", {"value": o[0], text: o[1]}));
            });
            t.cep = entrada({"inputmode": "numeric", "autocomplete": "postal-code", "placeholder": "00000-000"});
            t.endereco = entrada({"autocomplete": "address-line1"});
            t.numero = entrada({"inputmode": "numeric"});
            t.complemento = entrada({"placeholder": "Opcional"});
            t.bairro = entrada({});
            t.cidade = entrada({"autocomplete": "address-level2"});
            t.uf = entrada({"maxlength": "2", "autocomplete": "address-level1"});
            t.uc = entrada({"inputmode": "numeric", "placeholder": "Está na sua conta de luz"});
            var salvos = (info.salvos && info.salvos.dados) || {};
            Object.keys(t).forEach(function (k) { if (salvos[k]) { t[k].value = salvos[k]; } });
            // Salva a cada campo (FM2): só o campo que mudou, pela fila.
            Object.keys(t).forEach(function (k) {
                t[k].addEventListener("change", function () {
                    var envio = {}; envio[k] = t[k].value;
                    gravarParcial(envio).catch(function () { /* vai no "Continuar" */ });
                });
            });
            var achado = el("div", {"class": "form-text d-none", "data-gz-cep": "1"});
            t.cep.addEventListener("input", function () {
                var n = t.cep.value.replace(/\D/g, "").slice(0, 8);
                t.cep.value = n.length > 5 ? n.slice(0, 5) + "-" + n.slice(5) : n;
                if (n.length !== 8) { return; }
                // O CEP preenche o resto (editável); se o serviço falhar, a pessoa digita.
                fetch("https://viacep.com.br/ws/" + n + "/json/").then(function (x) { return x.json(); })
                    .then(function (c) {
                        if (c.erro) { mostrarAviso("CEP não encontrado. Preencha o endereço.", "warning"); return; }
                        var preenchido = {cep: n};
                        [["endereco", c.logradouro], ["bairro", c.bairro], ["cidade", c.localidade], ["uf", c.uf]]
                            .forEach(function (par) {
                                if (par[1]) { t[par[0]].value = par[1]; preenchido[par[0]] = par[1]; }
                            });
                        achado.textContent = [c.logradouro, c.bairro, c.localidade && c.uf ? c.localidade + "/" + c.uf : ""]
                            .filter(Boolean).join(" · ");
                        achado.classList.toggle("d-none", !achado.textContent);
                        gravarParcial(preenchido).catch(function () { /* vai no "Continuar" */ });
                        (c.logradouro ? t.numero : t.endereco).focus();
                    }).catch(function () { /* sem o serviço: preenche à mão */ });
            });
            function conferir() {
                if (t.nome.value.trim().split(/\s+/).length < 2) { t.nome.focus(); return "Informe o nome completo."; }
                if (!t.nascimento.value) { t.nascimento.focus(); return "Informe a data de nascimento."; }
                if (!t.sexo.value) { t.sexo.focus(); return "Informe o sexo."; }
                if (t.cep.value.replace(/\D/g, "").length !== 8) { t.cep.focus(); return "Informe o CEP."; }
                if (!t.endereco.value.trim() || !t.numero.value.trim()) { (t.endereco.value.trim() ? t.numero : t.endereco).focus(); return "Informe a rua e o número."; }
                if (!t.cidade.value.trim() || t.uf.value.trim().length !== 2) { t.cidade.focus(); return "Informe a cidade e a UF."; }
                if (t.uc.value.replace(/\D/g, "").length < 3) { t.uc.focus(); return "Informe o número da UC (está na sua conta de luz)."; }
                return null;
            }
            var avancar = botao("Continuar");
            avancar.addEventListener("click", function () {
                var erro = conferir();
                if (erro) { mostrarAviso(erro); return; }
                var dados = {};
                Object.keys(t).forEach(function (k) { dados[k] = t[k].value; });
                ocupado(avancar, true, "Salvando…");
                emFila(function () {
                    return chamar("/adesao/api/titular", {dados: dados, documentos_depois: true});
                }).then(function (r) {
                    ocupado(avancar, false, "Continuar");
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    var primeiro = t.nome.value.trim().split(/\s+/)[0] || "";
                    primeiro = primeiro.charAt(0).toUpperCase() + primeiro.slice(1).toLowerCase();
                    telaDependentes(Object.assign({}, info, {titular: primeiro}),
                        function () { telaDados(Object.assign({}, info, {salvos: {dados: dados}})); });
                }).catch(function (x) { ocupado(avancar, false, "Continuar"); mostrarAviso(x.message); });
            });
            tela("Seus dados", comConvenio(info.convenio), [
                el("div", {"class": "row g-2"}, [
                    campo("Nome completo", t.nome, "col-12", "nome"),
                    campo("Data de nascimento", t.nascimento, "col-7", "nascimento"),
                    campo("Sexo", t.sexo, "col-5", "sexo"),
                    campo("CEP", t.cep, "col-7", "cep"), el("div", {"class": "col-12 mt-0"}, [achado]),
                    campo("Rua", t.endereco, "col-12", "endereco"),
                    campo("Número", t.numero, "col-4", "numero"),
                    campo("Complemento", t.complemento, "col-8", "complemento"),
                    campo("Bairro", t.bairro, "col-12", "bairro"),
                    campo("Cidade", t.cidade, "col-8", "cidade"),
                    campo("UF", t.uf, "col-4", "uf"),
                    campo("Número da UC (unidade consumidora)", t.uc, "col-12", "uc"),
                ]),
                el("div", {"class": "mt-3"}, [avancar])]);
        }

        /* FN1 (2110b): o alerta dos documentos — caixa de atenção com ícone, `role="alert"` (o
           leitor de tela anuncia; o foco continua no título da tela). O mesmo na T6 e no "Ainda
           falta" da tela final. */
        function alertaDocumentos(texto) {
            if (!texto) { return null; }
            return el("div", {"class": "alert alert-warning d-flex gap-2 align-items-start", "role": "alert",
                "data-gz-alerta-documentos": "1"}, [icone("⚠️"), el("div", {text: texto})]);
        }

        /* Um campo de foto da tela das fotos (T6, FM2): a câmera guiada AQUI na página (o núcleo do
           gz_clinica, também a webcam do computador), no modo do campo, e o "Enviar arquivo" como
           alternativa (onde `opcoes.pdf`, também o PDF). A foto é salva já (`op.guardar`). */
        function campoFoto(chave, rotulo, maximo, opcoes, op) {
            opcoes = opcoes || {};
            var marca = icone("");
            var legenda = el("span");
            var pronta = !!op.salva;
            function rotular(simbolo, texto) { marca.textContent = simbolo + " "; legenda.textContent = texto; }
            var cam = criarCampoCamera({
                campo: chave,
                rotulo: "",
                arquivo: opcoes.pdf || "Enviar arquivo",
                aceita: opcoes.pdf ? "application/pdf,image/*" : "image/*",
                textos: function () { return textosDaCamera(chave, op.tipo()); },
                aoAbrir: function () { mostrarAviso(""); },
                aoCapturar: function (f) { guardar({dado: f.dataUrl, pdf: false}); },
                aoArquivo: recebido,
            });
            var rot = cam.botao;
            rot.appendChild(marca);
            rot.appendChild(legenda);
            function marcarOk(ok) {
                rot.classList.toggle("btn-outline-success", ok);
                rot.classList.toggle("btn-outline-secondary", !ok);
            }
            rotular("📷", rotulo);
            if (pronta) { rotular("✓", rotulo + " (já enviada) · trocar"); marcarOk(true); }
            function guardar(arquivo) {
                rotular("✓", rotulo + (arquivo.pdf ? " (PDF)" : "") + " · trocar");
                marcarOk(true);
                mostrarAviso("");
                // Pronta já: a gravação vai pela fila, e o "Enviar agora" entra na mesma fila depois
                // dela. Se o servidor recusar, volta a faltar.
                pronta = true;
                if (op.mudou) { op.mudou(); }
                op.guardar(chave, arquivo.dado).then(function (x) {
                    if (x && !x.ok) { pronta = false; rotular("📷", rotulo); marcarOk(false); mostrarAviso(x.erro); }
                    if (op.mudou) { op.mudou(); }
                }).catch(function (e) {
                    pronta = false; rotular("📷", rotulo); marcarOk(false); mostrarAviso(e.message);
                    if (op.mudou) { op.mudou(); }
                });
            }
            function recebido(f) {
                if (!f) { return; }
                cam.esconderPrevia();
                rotular("⏳", "Preparando…");
                prepararArquivo(f, maximo, !!opcoes.pdf).then(function (arquivo) {
                    guardar(arquivo);
                    if (!arquivo.pdf) { cam.mostrarPrevia(arquivo.dado); }
                }).catch(function (erro) {
                    rotular("📷", rotulo);
                    mostrarAviso(fraseDoArquivo(erro));
                });
            }
            var filhos = [];
            if (opcoes.titulo) { filhos.push(el("div", {"class": "small fw-semibold mb-1", text: opcoes.titulo})); }
            filhos.push(cam.bloco);
            var bloco = el("div", {"class": "col-12 mb-2", "data-gz-foto": chave}, filhos);
            bloco.rotular = function (texto) {
                rotulo = texto;
                rotular(pronta ? "✓" : "📷", texto + (pronta ? " · trocar" : ""));
            };
            bloco.pronta = function () { return pronta; };
            bloco.fecharCamera = cam.fechar;
            return bloco;
        }

        /* T6 (FM2): depois de assinar, as fotos — a conta de luz (foto ou PDF) e o documento com foto
           do titular (CNH, RG frente e verso, CIN; foto ou PDF), e a selfie só onde a unidade a pede.
           [Enviar agora] [Enviar depois] [Levo na recepção]. FN1 (2110b): o aviso dos documentos é um
           ALERTA em destaque (a frase vem do servidor, `_gz_docs_alerta`), o título vem pronto
           ("Faltam só 2 fotos", "Falta só 1 foto") e, depois de assinado, sem o "Prefiro fazer com
           ajuda" (a recepção da unidade está no alerta e na tela final). Cada foto é salva na hora. */
        function telaFotos(f, telaFinal) {
            marcarEtapa("t6");
            telaFinal = telaFinal || null;
            var salvas = f.salvas || {};
            var tipoDoc = {value: f.tipo_documento || ""};
            function guardarFoto(chave, dado) {
                var envio = {}; envio[chave] = dado;
                if (chave === "foto_documento" && tipoDoc.value) { envio.tipo_documento = tipoDoc.value; }
                return emFila(function () { return chamar("/adesao/api/fotos", {dados: envio}); });
            }
            var op = function (chave) {
                return {salva: !!salvas[chave], tipo: function () { return tipoDoc.value; }, guardar: guardarFoto,
                    mudou: atualizar};
            };
            var TIPOS_DOC = [["cnh", "CNH"], ["rg", "RG"], ["cin", "Identidade nova (CIN)"]];
            var ROTULO_DOC = {"": "Foto do documento (frente)", cnh: "Foto da CNH (frente)",
                rg: "Foto da frente do RG", cin: "Foto da identidade (frente)"};
            var blocoConta = campoFoto("foto_conta", "Foto da conta de luz", 1600,
                {titulo: "1. A conta de luz (foto ou PDF)", pdf: "Enviar arquivo (foto ou PDF da conta)"}, op("foto_conta"));
            var blocoDoc = campoFoto("foto_documento", ROTULO_DOC[""], 1600,
                {pdf: "Enviar arquivo (foto, ou PDF da CNH digital ou da identidade digital)"}, op("foto_documento"));
            var blocoVerso = campoFoto("foto_documento_verso", "Foto do verso do RG", 1600, {}, op("foto_documento_verso"));
            var blocoSelfie = f.selfie ? campoFoto("foto_selfie", "Selfie (foto do seu rosto)", 1024,
                {titulo: "3. Uma selfie"}, op("foto_selfie")) : null;
            var grupo = el("div", {"class": "d-flex flex-wrap gap-2", "role": "radiogroup", "aria-label": "Qual é o seu documento?"});
            var nomeGrupo = "gz_tipo_doc_" + Math.random().toString(36).slice(2, 8);
            TIPOS_DOC.forEach(function (o) {
                var id = nomeGrupo + "_" + o[0];
                var radio = el("input", {"type": "radio", "class": "btn-check", "name": nomeGrupo, "id": id,
                    "value": o[0], "autocomplete": "off"});
                if (o[0] === tipoDoc.value) { radio.checked = true; }
                radio.addEventListener("change", function () {
                    tipoDoc.value = o[0];
                    blocoDoc.fecharCamera();
                    blocoVerso.fecharCamera();
                    aplicarTipo();
                    emFila(function () { return chamar("/adesao/api/fotos", {dados: {tipo_documento: o[0]}}); })
                        .catch(function () { /* vai com a foto */ });
                });
                grupo.appendChild(radio);
                grupo.appendChild(el("label", {"class": "btn btn-outline-primary gz-alvo", "for": id, text: o[1]}));
            });
            var ajudaDoc = el("div", {"class": "form-text mt-1"});
            var quadroTipo = el("div", {"class": "col-12 mb-1", "data-gz-tipo-documento": "1"}, [
                el("div", {"class": "small fw-semibold mb-1", text: "2. O seu documento com foto: qual é?"}),
                grupo, ajudaDoc]);
            function aplicarTipo() {
                var tipo = tipoDoc.value;
                blocoDoc.classList.toggle("d-none", !tipo && !salvas.foto_documento);
                blocoDoc.rotular(ROTULO_DOC[tipo] || ROTULO_DOC[""]);
                blocoVerso.classList.toggle("d-none", tipo !== "rg");
                ajudaDoc.textContent = tipo === "rg" ? "RG: frente e verso (o CPF pode estar no verso)."
                    : (tipo ? "Só a frente." : "Escolha para tirar a foto.");
                atualizar();
            }
            var agora = botao("Enviar agora");
            var depois = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mt-2",
                text: "Enviar depois"});
            var recepcao = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mt-2",
                text: "Levo na recepção"});
            function faltando() {
                var falta = [];
                if (!blocoConta.pronta()) { falta.push("a conta de luz"); }
                if (!tipoDoc.value && !salvas.foto_documento) { falta.push("o tipo do documento"); }
                else if (!blocoDoc.pronta()) { falta.push("a frente do documento"); }
                if (tipoDoc.value === "rg" && !blocoVerso.pronta()) { falta.push("o verso do RG"); }
                if (blocoSelfie && !blocoSelfie.pronta()) { falta.push("a selfie"); }
                return falta;
            }
            function atualizar() {
                if (!agora) { return; }
                agora.classList.toggle("btn-primary", !faltando().length);
                agora.classList.toggle("btn-outline-primary", !!faltando().length);
            }
            function fim(r) {
                if (r && r.tela) { desenharTelaFinal(r.tela); return; }
                if (telaFinal) { desenharTelaFinal(telaFinal); }
            }
            agora.addEventListener("click", function () {
                var falta = faltando();
                if (falta.length) { mostrarAviso("Ainda falta: " + falta.join(", ") + "."); return; }
                ocupado(agora, true, "Enviando…");
                emFila(function () { return chamar("/adesao/api/fotos", {dados: {}, concluir: true}); }).then(function (r) {
                    ocupado(agora, false, "Enviar agora");
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    fim(r);
                }).catch(function (e) { ocupado(agora, false, "Enviar agora"); mostrarAviso(e.message); });
            });
            [[depois, "depois", "Enviar depois"], [recepcao, "recepcao", "Levo na recepção"]].forEach(function (par) {
                par[0].addEventListener("click", function () {
                    ocupado(par[0], true, "Um instante…");
                    emFila(function () { return chamar("/adesao/api/fotos_escolha", {escolha: par[1]}); }).then(function (r) {
                        ocupado(par[0], false, par[2]);
                        if (!r.ok) { mostrarAviso(r.erro); return; }
                        // "Enviar depois": o link das fotos acabou de ir pelo WhatsApp (a frase vem do servidor)
                        if (r.aviso) { avisoPendente = r.aviso; }
                        fim(r);
                    }).catch(function (e) { ocupado(par[0], false, par[2]); mostrarAviso(e.message); });
                });
            });
            var partes = [];
            partes.push(el("div", {"class": "alert alert-success", "role": "status", "data-gz-assinado": "1"}, [
                el("strong", {text: "Termo assinado."}),
                // FW1: no modo restrito do WhatsApp a cópia não vai pelo WhatsApp — a tela fala do e-mail
                d.createTextNode(f.copia ? " A cópia em PDF vai para o seu WhatsApp agora."
                    : (f.copia_email ? " A cópia do termo assinado chega no seu e-mail." : ""))]));
            partes.push(alertaDocumentos(f.aviso));
            partes.push(el("div", {"class": "row g-2"}, [blocoConta, quadroTipo, blocoDoc, blocoVerso, blocoSelfie]));
            partes.push(agora, depois, recepcao);
            var quantas = blocoSelfie ? 3 : 2;
            tela(f.titulo || (quantas === 1 ? "Falta só 1 foto" : "Faltam só " + quantas + " fotos"),
                "Para a equipe conferir e aprovar o seu cadastro.", partes, {semAjuda: true});
            aplicarTipo();
        }

        /* T5 (FM2): revise e assine — o resumo em 3 linhas (quanto paga, permanência, se sair), o
           contrato completo, "Li e concordo" e o botão "Assinar como <nome> (CPF mascarado)". Com o
           código confirmado NESTE navegador há até 30 minutos, assina sem outro código; senão (outro
           aparelho, link do WhatsApp, prazo vencido), o código vai ao celular do pedido UMA vez. */
        function telaRevisar(rv, op) {
            op = op || {};
            marcarEtapa("t5");
            if (rv.recepcao !== undefined) { suporteLink = rv.recepcao || suporteLink; }
            if (!rv.assinar) { if (op.tela) { desenharTelaFinal(op.tela); } else { reiniciar(""); } return; }
            var resumo = el("ul", {"class": "list-unstyled border rounded p-3 mb-3 bg-light", "data-gz-resumo": "1"},
                (rv.linhas || []).map(function (linha) {
                    return el("li", {"class": "d-flex gap-2 mb-1"}, [icone("•"), el("span", {text: linha})]);
                }));
            var mudou = blocoMudou(rv);
            var ler = el("a", {"class": "btn btn-outline-secondary w-100 mb-3", "href": rv.contrato || "/adesao/termo",
                "target": "_blank", "rel": "noopener", "data-gz-contrato": "1"},
                [icone("📄 "), d.createTextNode("Ler o contrato completo")]);
            var aceite = el("input", {"class": "form-check-input", "type": "checkbox", "id": "gz_adesao_li"});
            var termo = el("div", {"class": "form-check mb-3"}, [aceite, el("label", {"class": "form-check-label",
                "for": "gz_adesao_li", text: "Li e concordo com o contrato. Declaro que as informações são verdadeiras " +
                    "e que sou responsável pelos dependentes menores de idade."})]);
            var rotulo = "Assinar como " + (rv.nome || "") + (rv.cpf ? " (CPF " + rv.cpf + ")" : "");
            var assinar = el("button", {"type": "button", "class": "btn btn-lg w-100 btn-success text-wrap",
                "data-gz-assinar": "1", text: rotulo});
            var nota = el("p", {"class": "small text-muted mt-2 text-center", text: rv.sessao
                ? "Você confirmou o celular há pouco: a assinatura vale com aquele código."
                : "Para assinar, enviamos um código ao celular terminado em ••••-" + (rv.final || "") + " e ao seu e-mail."});
            var area = el("div", {"class": "d-none mt-3", "data-gz-codigo": "1"});
            var codigo = el("input", {"class": "form-control form-control-lg text-center", "inputmode": "numeric",
                "maxlength": "6", "autocomplete": "one-time-code", "placeholder": "••••••", "aria-label": "Código"});
            var confirmar = botao("Confirmar e assinar", "btn-success");
            var textoCodigo = el("p", {"class": "mb-2"});
            area.appendChild(textoCodigo);
            area.appendChild(codigo);
            area.appendChild(el("div", {"class": "mt-2"}, [confirmar]));
            var depois = el("button", {"type": "button", "class": "btn btn-link w-100 mt-2", text: "Assinar depois"});
            depois.addEventListener("click", function () {
                if (op.tela) { desenharTelaFinal(op.tela); return; }
                reiniciar("");
            });
            function concluir(r) {
                if (r.fotos) { telaFotos(r.fotos, r.tela); return; }
                desenharTelaFinal(r.tela);
            }
            function tentar() {
                ocupado(assinar, true, "Assinando…");
                chamar("/adesao/api/assinar_sessao", {aceite: true}).then(function (r) {
                    ocupado(assinar, false, rotulo);
                    if (r.codigo) { pedirCodigo(r.final); return; }
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    concluir(r);
                }).catch(function (e) { ocupado(assinar, false, rotulo); mostrarAviso(e.message); });
            }
            function pedirCodigo(final) {
                chamar("/adesao/api/assinar_codigo_enviar", {}).then(function (x) {
                    if (!x.ok) { mostrarAviso(x.erro); return; }
                    assinar.classList.add("d-none");
                    nota.classList.add("d-none");
                    area.classList.remove("d-none");
                    // FW2: o aviso diz por onde o código chegou (WhatsApp, e-mail ou os dois)
                    textoCodigo.textContent = x.aviso || ("Digite o código que enviamos para o celular terminado em ••••-" +
                        (x.final || final || "") + ".");
                    codigo.focus();
                }).catch(function (e) { mostrarAviso(e.message); });
            }
            confirmar.addEventListener("click", function () {
                ocupado(confirmar, true, "Confirmando…");
                chamar("/adesao/api/assinar_codigo", {codigo: codigo.value}).then(function (x) {
                    ocupado(confirmar, false, "Confirmar e assinar");
                    if (!x.ok) { mostrarAviso(x.erro); return; }
                    area.classList.add("d-none");
                    assinar.classList.remove("d-none");
                    tentar();
                }).catch(function (e) { ocupado(confirmar, false, "Confirmar e assinar"); mostrarAviso(e.message); });
            });
            assinar.addEventListener("click", function () {
                if (!aceite.checked) { mostrarAviso("Marque \"Li e concordo\" para assinar."); return; }
                tentar();
            });
            var quem = rv.dependentes && rv.dependentes.length ? "Dependentes: " + rv.dependentes.join(", ") + "." : "";
            tela("Revise e assine", (rv.convenio ? comConvenio(rv.convenio) + ". " : "") + quem,
                [mudou, resumo, ler, termo, assinar, nota, area, depois]);
        }

        /* FR3 (gancho da Gestão de Contratos): "Confira o que mudou" na tela de assinar, quando o
           servidor manda o que mudou (`rv.mudou`: [{rotulo, antes, depois}], gravado no momento da
           correção). Só desenha: o texto, a nota e o "Não pedi esta correção" vêm prontos do
           servidor; sem `rv.mudou`, nada aparece. */
        function blocoMudou(rv) {
            if (!rv.mudou || !rv.mudou.length) { return null; }
            var itens = rv.mudou.map(function (m) {
                return el("li", {"class": "d-flex flex-wrap gap-2 py-1 border-bottom"}, [
                    el("span", {"class": "fw-bold", text: m.rotulo || ""}),
                    el("s", {"class": "text-danger", text: m.antes || "(vazio)"}),
                    icone("→"),
                    el("span", {"class": "fw-bold text-success", text: m.depois || "(vazio)"})]);
            });
            var partes = [el("h5", {"class": "mb-1", text: rv.mudou_titulo || "Confira o que mudou"}),
                el("p", {"class": "mb-2", text: rv.mudou_texto || ""}),
                el("ul", {"class": "list-unstyled mb-2"}, itens)];
            if (rv.mudou_nota) { partes.push(el("p", {"class": "small mb-1", text: rv.mudou_nota})); }
            if (rv.mudou_aviso && rv.mudou_aviso.url) {
                partes.push(el("a", {"href": rv.mudou_aviso.url, "target": "_blank", "rel": "noopener",
                    "class": "small", "data-gz-nao-pedi": "1", text: rv.mudou_aviso.texto || "Não pedi esta correção"}));
            }
            return el("div", {"class": "border border-warning rounded p-3 mb-3", "data-gz-mudou": "1",
                "role": "region", "aria-label": rv.mudou_titulo || "Confira o que mudou"}, partes);
        }

        /* 2d. O cadastro do titular: três etapas curtas, nada se perde ao
           voltar. Os dados só são gravados no fim; o cadastro só vale
           depois da conferência da equipe. */
        function telaTitular(info, edicao) {
            // `edicao` (10/10/2026): corrigir os dados de um pedido já
            // enviado. Nada é gravado etapa a etapa: tudo vai junto no
            // "Salvar alterações" da tela do pedido.
            var t = {};
            function entrada(attrs) { return el("input", Object.assign({"class": "form-control"}, attrs)); }
            function campo(rotulo, e, largura) {
                return el("div", {"class": largura || "col-12"}, [el("label", {"class": "form-label mb-1",
                    "for": idDoCampo(e), text: rotulo}), e]);
            }
            t.nome = entrada({"autocomplete": "name"});
            t.nascimento = entrada({"type": "date"});
            t.sexo = el("select", {"class": "form-select"});
            [["", "—"], ["F", "Feminino"], ["M", "Masculino"], ["O", "Outro"]].forEach(function (o) {
                t.sexo.appendChild(el("option", {"value": o[0], text: o[1]}));
            });
            t.email = entrada({"type": "email", "autocomplete": "email", "inputmode": "email",
                "required": "required", "placeholder": "nome@gmail.com"});   // FN1: obrigatório
            t.cep = entrada({"inputmode": "numeric", "autocomplete": "postal-code", "placeholder": "00000-000"});
            t.endereco = entrada({"autocomplete": "address-line1"});
            t.numero = entrada({"inputmode": "numeric"});
            t.complemento = entrada({"placeholder": "Opcional"});
            t.bairro = entrada({});
            t.cidade = entrada({"value": info.cidade || ""});
            t.uf = entrada({"maxlength": "2", "value": info.uf || ""});
            t.uc = entrada({"inputmode": "numeric", "placeholder": "Está na sua conta de luz"});
            // Retomada (02/10/2026): volta com o que já foi salvo.
            var salvos = (info.salvos && info.salvos.dados) || {};
            Object.keys(t).forEach(function (k) { if (salvos[k]) { t[k].value = salvos[k]; } });
            var fotosSalvas = (info.salvos && info.salvos.fotos) || {};
            var fotos = {};
            /* Um campo de foto (2010c, FK2): o botão abre a câmera guiada AQUI na página (o
               núcleo do gz_clinica, também a webcam do computador), no modo do campo — conta =
               fatura (A4), documento e verso = documento, selfie = rosto (oval) —, e o "Enviar
               arquivo" fica como alternativa: sem `capture` (o celular oferece a câmera dele ou
               os arquivos); onde `opcoes.pdf`, também o PDF. A foto da câmera vai como o núcleo
               entrega (sem espelho; selfie 1080 px, documento e conta ≥ 1600 px); o arquivo passa
               pelo `prepararArquivo` como antes. Salva JÁ (`gravarParcial`): quem para depois não
               tira de novo. `opcoes.titulo`: a frase acima do botão. Devolve o bloco, com
               `.rotular(texto)` (o documento muda com o tipo) e `.fecharCamera()`. */
            function foto(chave, rotulo, maximo, opcoes) {
                opcoes = opcoes || {};
                var marca = icone("");
                var legenda = el("span");
                function rotular(simbolo, texto) { marca.textContent = simbolo + " "; legenda.textContent = texto; }
                var cam = criarCampoCamera({
                    campo: chave,
                    rotulo: "",
                    arquivo: opcoes.pdf || "Enviar arquivo",
                    aceita: opcoes.pdf ? "application/pdf,image/*" : "image/*",
                    textos: function () { return textosDaCamera(chave, t.tipo_documento.value); },
                    aoAbrir: function () { mostrarAviso(""); },
                    aoCapturar: function (f) { guardar({dado: f.dataUrl, pdf: false}); },
                    aoArquivo: recebido,
                });
                var rot = cam.botao;
                rot.appendChild(marca);
                rot.appendChild(legenda);
                function marcarOk(ok) {
                    rot.classList.toggle("btn-outline-success", ok);
                    rot.classList.toggle("btn-outline-secondary", !ok);
                }
                rotular("📷", rotulo);
                if (fotosSalvas[chave]) {
                    rotular("✓", rotulo + " (já enviada) · trocar");
                    marcarOk(true);
                }
                function guardar(pronto) {
                    var dado = pronto.dado;
                    fotos[chave] = dado;
                    // O documento leva o tipo junto (RG pede o verso).
                    var envio = {}; envio[chave] = dado;
                    if (chave === "foto_documento" && t.tipo_documento.value) {
                        envio.tipo_documento = t.tipo_documento.value;
                    }
                    if (!edicao) {
                        gravarParcial(envio).then(function (x) {
                            if (x.ok) { fotosSalvas[chave] = true; } else { mostrarAviso(x.erro); }
                        }).catch(function () { /* fica para o envio final */ });
                    }
                    mostrarAviso("");                 // o aviso da foto que faltava sai
                    rotular("✓", rotulo + (pronto.pdf ? " (PDF)" : "") + " · trocar");
                    marcarOk(true);
                }
                function recebido(f) {
                    if (!f) { return; }
                    cam.esconderPrevia();
                    rotular("⏳", "Preparando…");
                    prepararArquivo(f, maximo, !!opcoes.pdf).then(function (pronto) {
                        guardar(pronto);
                        if (!pronto.pdf) { cam.mostrarPrevia(pronto.dado); }
                    }).catch(function (erro) {
                        rotular("📷", rotulo);
                        mostrarAviso(fraseDoArquivo(erro));
                    });
                }
                var filhos = [];
                if (opcoes.titulo) {
                    filhos.push(el("div", {"class": "small fw-semibold mb-1", text: opcoes.titulo}));
                }
                filhos.push(cam.bloco);
                var bloco = el("div", {"class": "col-12", "data-gz-foto": chave}, filhos);
                bloco.rotular = function (texto) {
                    rotulo = texto;
                    if (!fotos[chave] && !fotosSalvas[chave]) { rotular("📷", texto); }
                    else { rotular("✓", texto + " · trocar"); }
                };
                bloco.fecharCamera = cam.fechar;
                return bloco;
            }
            /* 2010c (FJ2): o tipo do documento ANTES da foto. CNH e identidade nova (CIN): só a
               frente. RG: frente e verso (o CPF pode estar no verso). Um grupo de opções com
               `.value`, como os outros campos de `t` (a retomada e o envio leem igual). */
            var TIPOS_DOC = [["cnh", "CNH"], ["rg", "RG"], ["cin", "Identidade nova (CIN)"]];
            var ROTULO_DOC = {"": "Foto do documento (frente)", cnh: "Foto da CNH (frente)",
                rg: "Foto da frente do RG", cin: "Foto da identidade (frente)"};
            function seletorTipoDocumento() {
                var grupo = el("div", {"class": "d-flex flex-wrap gap-2", "role": "radiogroup",
                    "aria-label": "Qual é o seu documento?"});
                var nome = "gz_tipo_doc_" + Math.random().toString(36).slice(2, 8);
                var opcoes = TIPOS_DOC.map(function (o) {
                    var id = nome + "_" + o[0];
                    var radio = el("input", {"type": "radio", "class": "btn-check", "name": nome, "id": id,
                        "value": o[0], "autocomplete": "off"});
                    radio.addEventListener("change", function () {
                        if (grupo.onTroca) { grupo.onTroca(o[0]); }
                    });
                    grupo.appendChild(radio);
                    grupo.appendChild(el("label", {"class": "btn btn-outline-primary gz-alvo", "for": id, text: o[1]}));
                    return radio;
                });
                Object.defineProperty(grupo, "value", {
                    get: function () {
                        var marcado = opcoes.filter(function (r) { return r.checked; })[0];
                        return marcado ? marcado.value : "";
                    },
                    set: function (v) {
                        opcoes.forEach(function (r) { r.checked = r.value === v; });
                        if (grupo.onTroca) { grupo.onTroca(v || ""); }
                    },
                });
                return grupo;
            }
            t.tipo_documento = seletorTipoDocumento();
            var blocoConta = foto("foto_conta", "Foto da conta de luz", 1600,
                {titulo: "Foto ou PDF da conta de luz", pdf: "Enviar arquivo (foto ou PDF da conta)"});
            var blocoDoc = foto("foto_documento", ROTULO_DOC[""], 1600,
                {titulo: "Foto do documento, ou o PDF da CNH digital ou da identidade digital",
                 pdf: "Enviar arquivo (foto, ou PDF da CNH digital ou da identidade digital)"});
            var blocoVerso = foto("foto_documento_verso", "Foto do verso do RG", 1600);
            var blocoSelfie = foto("foto_selfie", "Selfie (foto do seu rosto)", 1024);
            var ajudaDoc = el("div", {"class": "form-text mt-1"});
            var quadroTipo = el("div", {"class": "col-12", "data-gz-tipo-documento": "1"}, [
                el("div", {"class": "small fw-semibold mb-1", text: "Qual é o seu documento?"}),
                t.tipo_documento, ajudaDoc]);
            function aplicarTipo(tipo) {
                // Antes de escolher o tipo, a foto do documento não aparece (o pedido de antes,
                // que já tem o documento sem tipo, mostra).
                blocoDoc.classList.toggle("d-none", !tipo && !fotosSalvas.foto_documento);
                blocoDoc.rotular(ROTULO_DOC[tipo] || ROTULO_DOC[""]);
                blocoVerso.classList.toggle("d-none", tipo !== "rg");
                ajudaDoc.textContent = tipo === "rg" ? "RG: frente e verso (o CPF pode estar no verso)."
                    : (tipo ? "Só a frente." : "Escolha para tirar a foto.");
            }
            if (salvos.tipo_documento) { t.tipo_documento.value = salvos.tipo_documento; }
            aplicarTipo(t.tipo_documento.value);
            t.tipo_documento.onTroca = function (tipo) {
                blocoDoc.fecharCamera();
                blocoVerso.fecharCamera();
                aplicarTipo(tipo);
                if (!edicao && tipo) {
                    gravarParcial({tipo_documento: tipo}).catch(function () { /* vai no envio final */ });
                }
            };
            t.cep.addEventListener("input", function () {
                var n = t.cep.value.replace(/\D/g, "").slice(0, 8);
                t.cep.value = n.length > 5 ? n.slice(0, 5) + "-" + n.slice(5) : n;
                if (n.length !== 8) { return; }
                // O CEP preenche o resto; se o serviço falhar, a pessoa digita.
                fetch("https://viacep.com.br/ws/" + n + "/json/").then(function (x) { return x.json(); })
                    .then(function (c) {
                        if (c.erro) { mostrarAviso("CEP não encontrado. Preencha o endereço.", "warning"); return; }
                        if (c.logradouro) { t.endereco.value = c.logradouro; }
                        if (c.bairro) { t.bairro.value = c.bairro; }
                        if (c.localidade) { t.cidade.value = c.localidade; }
                        if (c.uf) { t.uf.value = c.uf; }
                        t.numero.focus();
                    }).catch(function () { /* sem o serviço: preenche à mão */ });
            });
            var etapas = [
                {titulo: "Seus dados", campos: [campo("Nome completo", t.nome),
                    campo("Data de nascimento", t.nascimento, "col-sm-6"), campo("Sexo", t.sexo, "col-sm-6"),
                    campo("E-mail", t.email)],
                 conferir: function () {
                     if (t.nome.value.trim().split(/\s+/).length < 2) { return "Informe o nome completo."; }
                     if (!t.nascimento.value) { return "Informe a data de nascimento."; }
                     if (!t.sexo.value) { return "Informe o sexo."; }
                     return erroEmail(t.email.value); }},
                {titulo: "Seu endereço", campos: [campo("CEP", t.cep, "col-sm-6"), el("div", {"class": "col-sm-6"}),
                    campo("Rua", t.endereco), campo("Número", t.numero, "col-sm-4"),
                    campo("Complemento", t.complemento, "col-sm-8"), campo("Bairro", t.bairro),
                    campo("Cidade", t.cidade, "col-sm-8"), campo("UF", t.uf, "col-sm-4")],
                 conferir: function () {
                     if (t.cep.value.replace(/\D/g, "").length !== 8) { return "Informe o CEP."; }
                     if (!t.endereco.value.trim() || !t.numero.value.trim()) { return "Informe a rua e o número."; }
                     if (!t.cidade.value.trim() || t.uf.value.trim().length !== 2) { return "Informe a cidade e a UF."; }
                     return null; }},
                {titulo: "Convênio e documentos", campos: [campo("Número da UC (unidade consumidora)", t.uc),
                    el("p", {"class": "small text-muted mb-1 mt-2", text: "Fotos nítidas, com boa luz:"}),
                    blocoConta, quadroTipo, blocoDoc, blocoVerso, blocoSelfie],
                 conferir: function () {
                     var tipoDoc = t.tipo_documento.value;
                     if (t.uc.value.replace(/\D/g, "").length < 3) { return "Informe o número da UC."; }
                     if (!fotos.foto_conta && !fotosSalvas.foto_conta) { return "Tire a foto da conta de luz."; }
                     if (!tipoDoc && (fotos.foto_documento || !fotosSalvas.foto_documento)) {
                         return "Escolha o seu documento: CNH, RG ou identidade nova (CIN).";
                     }
                     if (!fotos.foto_documento && !fotosSalvas.foto_documento) { return "Tire a foto do documento."; }
                     if (tipoDoc === "rg" && !fotos.foto_documento_verso && !fotosSalvas.foto_documento_verso) {
                         return "Tire a foto do verso do RG.";
                     }
                     if (!fotos.foto_selfie && !fotosSalvas.foto_selfie) { return "Tire a selfie."; }
                     return null; }},
            ];
            var atual = edicao ? 0 : ((info.salvos && info.salvos.etapa) || 0);
            function dadosDaTela() {
                var dados = {};
                Object.keys(t).forEach(function (k) { dados[k] = t[k].value; });
                return dados;
            }
            function enviarTitular(botaoUsado, rotuloBotao, depois) {
                var dados = dadosDaTela();
                // Na correção, a foto tirada de novo vai mesmo que já houvesse uma.
                Object.keys(fotos).forEach(function (k) { if (edicao || !fotosSalvas[k]) { dados[k] = fotos[k]; } });
                if (edicao) { edicao.concluir(dados); return; }
                ocupado(botaoUsado, true, "Salvando…");
                emFila(function () {
                    return chamar("/adesao/api/titular", {dados: dados, documentos_depois: !!depois});
                }).then(function (r) {
                    ocupado(botaoUsado, false, rotuloBotao);
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    irParaDependentes();
                }).catch(function (x) { ocupado(botaoUsado, false, rotuloBotao); mostrarAviso(x.message); });
            }
            function irParaDependentes() {
                // "Voltar aos meus dados" reabre a etapa 3 com tudo
                // preenchido: os campos e as fotos ficam nesta tela.
                var primeiro = t.nome.value.trim().split(/\s+/)[0] || "";
                primeiro = primeiro.charAt(0).toUpperCase() + primeiro.slice(1).toLowerCase();
                telaDependentes(Object.assign({}, info, {titular: primeiro}),
                    function () { atual = etapas.length - 1; mostrar(); });
            }
            function mostrar() {
                var e = etapas[atual];
                var avancar = botao(atual < etapas.length - 1 ? "Continuar"
                    : (edicao ? "Pronto: voltar ao pedido" : "Continuar para os dependentes"));
                var voltar = atual ? el("button", {"type": "button", "class": "btn btn-link w-100", text: "Voltar"}) : null;
                if (voltar) { voltar.addEventListener("click", function () { atual -= 1; mostrar(); }); }
                if (!voltar && edicao) {
                    voltar = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Voltar ao pedido sem corrigir"});
                    voltar.addEventListener("click", edicao.voltar);
                }
                avancar.addEventListener("click", function () {
                    var erro = e.conferir();
                    if (erro) { mostrarAviso(erro); return; }
                    if (atual < etapas.length - 1 && edicao) { atual += 1; mostrar(); return; }
                    if (atual < etapas.length - 1) {
                        // Salvar a cada "Continuar" (02/10/2026).
                        ocupado(avancar, true, "Salvando…");
                        gravarParcial(dadosDaTela()).then(function () {
                            ocupado(avancar, false, "Continuar"); atual += 1; mostrar();
                        }).catch(function () { ocupado(avancar, false, "Continuar"); atual += 1; mostrar(); });
                        return;
                    }
                    enviarTitular(avancar, "Continuar para os dependentes", false);
                });
                // Documentos depois (02/10/2026): segue até a assinatura; a
                // equipe pede as fotos pelo WhatsApp.
                var depois = null;
                if (atual === etapas.length - 1) {
                    depois = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mt-2",
                        text: "Não estou com os documentos agora"});
                    depois.addEventListener("click", function () {
                        if (t.uc.value.replace(/\D/g, "").length < 3) {
                            mostrarAviso("Informe ao menos o número da UC (também aparece no app da cooperativa).");
                            return;
                        }
                        enviarTitular(depois, "Não estou com os documentos agora", true);
                    });
                }
                var progresso = el("div", {"class": "progress mb-3", "style": "height: 6px",
                    "role": "progressbar", "aria-label": "Etapa " + (atual + 1) + " de 3"},
                    [el("div", {"class": "progress-bar", "style": "width: " + Math.round((atual + 1) / 3 * 100) + "%"})]);
                tela(e.titulo, (edicao ? "Corrigir · " : "") + "Etapa " + (atual + 1) + " de 3" +
                    (info.convenio ? " · " + comConvenio(info.convenio) : ""),
                    [progresso, el("div", {"class": "row g-2"}, e.campos), el("div", {"class": "mt-3"}, [avancar]), depois, voltar]);
            }
            mostrar();
        }

        /* 3. Dependentes */
        /* FP1/F7: anos completos de quem nasceu em `nascimentoIso` na data `hojeIso` (as duas
           "AAAA-MM-DD"; a de hoje vem do servidor, na data da UNIDADE, não a do aparelho). */
        function idadeEm(hojeIso, nascimentoIso) {
            var h = (hojeIso || "").split("-").map(Number), d = (nascimentoIso || "").split("-").map(Number);
            if (h.length !== 3 || d.length !== 3 || isNaN(h[0]) || isNaN(d[0])) { return null; }
            return h[0] - d[0] - ((h[1] < d[1] || (h[1] === d[1] && h[2] < d[2])) ? 1 : 0);
        }
        function blocoDependente(n, dados, filiacaoObrigatoria, curto, regraCpf) {
            var campos = {};
            // FL1 (20/10/2026): o servidor manda a chave "Nome dos pais obrigatório" da unidade do
            // pedido (`filiacao_obrigatoria`); sem ela (página antiga), como antes: obrigatório.
            var obrigatoria = filiacaoObrigatoria !== false;
            function campo(rotulo, entrada, largura) {
                return el("div", {"class": largura || "col-12"}, [el("label", {"class": "form-label mb-1",
                    "for": idDoCampo(entrada), text: rotulo}), entrada]);
            }
            campos.nome = el("input", {"class": "form-control", "autocomplete": "off"});
            campos.data_nascimento = el("input", {"class": "form-control", "type": "date"});
            // Filiação (19/10/2026): com a chave da unidade ligada, os dois nomes são obrigatórios
            // para quem entra agora; desligada, opcionais (FL1). O servidor confere
            // (`_gz_validar`, também as regras de texto); aqui só se ajuda a não esquecer.
            function entradaFiliacao() {
                var atributos = {"class": "form-control", "autocomplete": "off",
                    "autocapitalize": "words", "maxlength": "120"};
                if (obrigatoria) { atributos.required = "required"; } else { atributos.placeholder = "Opcional"; }
                return el("input", atributos);
            }
            campos.nome_mae = entradaFiliacao();
            campos.nome_pai = entradaFiliacao();
            // FN1 (2110b) + FP1/F7: o CPF do dependente é obrigatório a partir de 18 anos (pela data
            // de nascimento, que vem ANTES na tela) e opcional abaixo, com a dica discreta. A data de
            // hoje é a da unidade (`regraCpf.hoje`, do servidor); sem ela (página antiga), como
            // antes: obrigatório. O servidor confere tudo de novo (`_gz_validar_dependentes_do_site`).
            campos.cpf = el("input", {"class": "form-control", "inputmode": "numeric", "autocomplete": "off",
                "required": "required", "placeholder": "000.000.000-00", "data-gz-cpf-dependente": "1"});
            campos.cpf.addEventListener("input", function () { campos.cpf.value = mascaraCpf(campos.cpf.value); });
            var rotuloCpf = el("label", {"class": "form-label mb-1", text: "CPF"});
            var dicaCpf = el("div", {"class": "form-text small text-muted mt-1 d-none",
                "data-gz-dica-cpf": "1", text: "Costuma estar na certidão de nascimento."});
            function cpfObrigatorio() {
                if (!regraCpf || !regraCpf.hoje || !campos.data_nascimento.value) { return true; }
                var idade = idadeEm(regraCpf.hoje, campos.data_nascimento.value);
                return idade === null || idade >= (+regraCpf.idade || 18);
            }
            function atualizarCpf() {
                var obrigatorio = cpfObrigatorio();
                if (obrigatorio) { campos.cpf.setAttribute("required", "required"); }
                else { campos.cpf.removeAttribute("required"); }
                rotuloCpf.textContent = obrigatorio ? "CPF" : "CPF (opcional)";
                dicaCpf.classList.toggle("d-none", obrigatorio);
            }
            campos.data_nascimento.addEventListener("input", atualizarCpf);
            campos.data_nascimento.addEventListener("change", atualizarCpf);
            campos.sexo = el("select", {"class": "form-select"});
            [["", "—"], ["F", "Feminino"], ["M", "Masculino"], ["O", "Outro"]].forEach(function (o) {
                campos.sexo.appendChild(el("option", {"value": o[0], text: o[1]}));
            });
            campos.parentesco = el("select", {"class": "form-select"});
            PARENTESCO.forEach(function (o) { campos.parentesco.appendChild(el("option", {"value": o[0], text: o[1]})); });
            campos.foto = el("input", {"class": "form-control", "type": "file", "accept": "image/*"});
            // Remover (02/10/2026): quem incluiu um bloco por engano ficava
            // preso — o envio exigia preenchê-lo.
            var titulo = el("span", {text: "Dependente " + n});
            var remover = el("button", {"type": "button", "class": "btn btn-sm btn-link text-danger p-0",
                "aria-label": "Remover este dependente", text: "✕ Remover"});
            // FM2 (2110a): no fluxo curto, nome, nascimento, parentesco e os pais (pela chave da
            // unidade); a foto da carteirinha sai. FN1 (2110b): o CPF vem para o bloco principal
            // (obrigatório) e "Mais dados (opcional)" fica só com o sexo.
            var extras = [campo("Sexo", campos.sexo, "col-sm-6")];
            var mais = curto
                ? el("details", {"class": "col-12"}, [el("summary", {"class": "small text-muted",
                    text: "Mais dados (opcional): sexo"}), el("div", {"class": "row g-2 mt-1"}, extras)])
                : null;
            var bloco = el("fieldset", {"class": "border rounded p-3 mb-3", "data-gz-dependente": "1"}, [
                el("legend", {"class": "fs-6 fw-bold w-100 px-2 mb-2 d-flex justify-content-between align-items-center"},
                    [titulo, remover]),
                el("div", {"class": "row g-2"}, [
                    campo("Nome completo", campos.nome),
                    campo("Data de nascimento", campos.data_nascimento, "col-7"),
                    campo("Relação com o titular", campos.parentesco, "col-5"),
                    el("div", {"class": "col-12"}, [rotuloCpf, campos.cpf, dicaCpf]),
                    campo("Nome da mãe", campos.nome_mae, "col-sm-6"),
                    campo("Nome do pai", campos.nome_pai, "col-sm-6"),
                    el("div", {"class": "col-12 form-text mt-0", text: obrigatoria
                        ? "Se não souber o nome da mãe ou do pai, escreva “Não declarado”."
                        : "Se não souber o nome da mãe ou do pai, deixe em branco."}),
                ].concat(curto ? [mais] : extras.concat([campo("Foto (opcional, para a carteirinha)", campos.foto)]))),
            ]);
            bloco._titulo = titulo;
            bloco._remover = remover;
            bloco._id = null;
            if (dados) {
                // Alterando o pedido: o bloco vem preenchido e guarda a linha.
                bloco._id = dados.id || null;
                campos.nome.value = dados.nome || "";
                campos.data_nascimento.value = dados.data_nascimento || "";
                campos.nome_mae.value = dados.nome_mae || "";
                campos.nome_pai.value = dados.nome_pai || "";
                campos.cpf.value = dados.cpf || "";
                campos.sexo.value = dados.sexo || "";
                campos.parentesco.value = dados.parentesco || "filho";
                if (dados.foto && campos.foto.parentNode) {
                    campos.foto.parentNode.querySelector("label").textContent =
                        "Foto (já enviada; escolha outra só para trocar)";
                }
                atualizarCpf();
                if (dados.situacao === "conferencia" && dados.motivo) {
                    bloco.appendChild(el("div", {"class": "small text-warning-emphasis mt-2",
                        text: "A equipe vai conferir: " + dados.motivo + " Se o dado estava errado, corrija aqui."}));
                }
            }
            bloco._ler = function () {
                var lidos = {id: bloco._id, nome: campos.nome.value, data_nascimento: campos.data_nascimento.value,
                    nome_mae: campos.nome_mae.value, nome_pai: campos.nome_pai.value,
                    cpf: campos.cpf.value, sexo: campos.sexo.value, parentesco: campos.parentesco.value};
                var arquivo = campos.foto.files && campos.foto.files[0];
                if (!arquivo) { return Promise.resolve(lidos); }
                return reduzirFoto(arquivo).then(function (foto) { lidos.foto = foto; return lidos; });
            };
            bloco._faltaFiliacao = function () {
                // O que falta ANTES de enviar (o servidor diz o resto): o CPF (FN1) e mãe e pai
                // preenchidos — estes só com a chave da unidade ligada (FL1).
                var quem = campos.nome.value.trim().split(/\s+/)[0] || titulo.textContent;
                var digitosCpf = campos.cpf.value.replace(/\D/g, "").length;
                if (regraCpf && regraCpf.hoje && !campos.data_nascimento.value) {
                    campos.data_nascimento.focus();
                    return "Informe a data de nascimento de " + quem + ".";
                }
                if (digitosCpf !== 11 && (digitosCpf || cpfObrigatorio())) {
                    campos.cpf.focus();
                    return digitosCpf || !regraCpf || !regraCpf.hoje
                        ? "Informe o CPF de " + quem + " (11 números)."
                        : "Informe o CPF de " + quem + " (11 números): a partir de 18 anos, o CPF é obrigatório.";
                }
                if (!obrigatoria) { return ""; }
                if (!campos.nome_mae.value.trim()) { campos.nome_mae.focus(); return "Informe o nome da mãe de " + quem + "."; }
                if (!campos.nome_pai.value.trim()) { campos.nome_pai.focus(); return "Informe o nome do pai de " + quem + "."; }
                return "";
            };
            return bloco;
        }
        function telaDependentes(info, voltarAosDados) {
            marcarEtapa("t4");
            var cadastro = !!info.cadastro;
            var lista = el("div");
            // No cadastro novo, dependentes são opcionais: começa sem nenhum ("Só eu").
            var filiacao = info.filiacao_obrigatoria;
            var regraCpf = {hoje: info.hoje, idade: info.idade_cpf};      // FP1/F7
            var blocos = cadastro ? [] : [blocoDependente(1, null, filiacao, true, regraCpf)];
            blocos.forEach(function (x) { lista.appendChild(x); });
            // Preço na hora da decisão: "quanto vai custar?" é o que trava.
            var valor = +info.valor_dependente || 0;
            var valorTitular = cadastro ? (+info.valor_titular || 0) : 0;
            var preco = el("div", {"class": "alert alert-light border mb-3" + (valor || valorTitular ? "" : " d-none")});
            function moeda(v) { return "R$ " + v.toFixed(2).replace(".", ","); }
            function atualizarPreco() {
                var n = blocos.length;
                var partes = [];
                if (cadastro) { partes.push("Titular " + moeda(valorTitular)); }
                if (n) { partes.push(n + (n > 1 ? " dependentes" : " dependente") + " × " + moeda(valor)); }
                preco.textContent = (partes.join(" + ") || "Titular") + " = " + moeda(valorTitular + n * valor) +
                    " por mês, na sua conta de luz. Sem boleto, sem cartão.";
            }
            atualizarPreco();
            function ligarRemover(b) {
                b._remover.addEventListener("click", function () {
                    blocos = blocos.filter(function (x) { return x !== b; });
                    b.remove();
                    atualizarBlocos();
                });
            }
            function atualizarBlocos() {
                // Renumera, recalcula o preço e mostra "Remover" onde cabe: no
                // cadastro, até zerar; na inclusão, fica pelo menos um.
                blocos.forEach(function (x, i) {
                    x._titulo.textContent = "Dependente " + (i + 1);
                    x._remover.classList.toggle("d-none", !cadastro && blocos.length <= 1);
                });
                atualizarPreco();
                if (typeof atualizarEnviar === "function") { atualizarEnviar(); }
            }
            blocos.forEach(ligarRemover);
            var mais = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mb-3",
                text: cadastro ? "+ Adicionar dependente" : "+ Adicionar outro dependente"});
            mais.addEventListener("click", function () {
                if (blocos.length >= 10) { return; }
                var b = blocoDependente(blocos.length + 1, null, filiacao, true, regraCpf);
                ligarRemover(b);
                blocos.push(b); lista.appendChild(b);
                atualizarBlocos();
                b.querySelector("input").focus();
            });
            // FM2: a declaração e o "Li e concordo" vão para a tela de assinar (T5), com o contrato
            // completo à mão. Aqui só [Só eu] / [+ Adicionar] e o total ao vivo.
            var rotuloEnviar = "Continuar";
            var b = botao(rotuloEnviar);
            var atualizarEnviar = function () {
                rotuloEnviar = cadastro && !blocos.length ? "Só eu: continuar" : "Continuar";
                if (!b.disabled) { b.textContent = rotuloEnviar; }
            };
            atualizarBlocos();
            b.addEventListener("click", function () {
                var falta = blocos.map(function (x) { return x._faltaFiliacao(); }).filter(Boolean)[0];
                if (falta) { mostrarAviso(falta); return; }
                ocupado(b, true, "Preparando o contrato…");
                Promise.all(blocos.map(function (x) { return x._ler(); })).then(function (deps) {
                    return emFila(function () {
                        return chamar("/adesao/api/enviar", {dependentes: deps, revisar: true});
                    });
                }).then(function (r) {
                    ocupado(b, false, rotuloEnviar);
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    if (r.revisar && r.revisar.assinar) { telaRevisar(r.revisar, {tela: r.tela}); return; }
                    telaFim(r);
                }).catch(function (e) { ocupado(b, false, rotuloEnviar); mostrarAviso(e.message); });
            });
            var termo = null;
            var atuais = info.dependentes && info.dependentes.length
                ? "Dependentes que você já tem: " + info.dependentes.join(", ") + "." : "";
            var topo = [];
            if (cadastro) {
                topo.push(el("p", {"class": "mb-2", text: "Quer incluir alguém (filhos, cônjuge, pais)? Toque em " +
                    "\"+ Adicionar dependente\". Só você? É só continuar."}));
            } else if (info.dados) {
                topo.push(quadroDados(info.dados));
            }
            var saudacao = info.titular ? ", " + info.titular : "";
            tela(cadastro ? "Quase lá" + saudacao + "!" : "Olá" + saudacao + "!",
                (info.convenio ? comConvenio(info.convenio) + ". " : "") + atuais,
                topo.concat([lista, mais, preco, termo, b, botaoVoltarAosDados()]));

            function botaoVoltarAosDados() {
                if (!voltarAosDados) { return null; }
                var v = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Voltar aos meus dados"});
                v.addEventListener("click", voltarAosDados);
                return v;
            }
        }

        /* Inclusão: confira seus dados. O celular é o canal da assinatura:
           trocar exige o código no número novo. */
        function quadroDados(dados) {
            if (dados.trocou && !dados.nome) {
                // Só o número novo foi provado: nenhum dado do cadastro aparece.
                return el("div", {"class": "alert alert-info"}, [
                    el("div", {"class": "fw-bold mb-1", text: "Celular novo: " + (dados.celular || "")}),
                    el("div", {"class": "small", text: "Você informou um celular novo. Por segurança, os seus " +
                        "dados e os dependentes que já tem aparecem depois da conferência da equipe."})]);
            }
            var numero = el("strong", {text: dados.celular || "—"});
            var caixa = el("div", {"class": "alert alert-warning"}, [
                el("div", {"class": "fw-bold mb-1", text: "Confira o seu celular"}),
                el("div", {"class": "small", text: dados.nome + (dados.email ? " · " + dados.email : "")}),
                el("div", {"class": "small mb-2"}, [d.createTextNode("Celular: "), numero]),
                el("div", {"class": "small text-muted", text: "É por ele que chegam o termo para assinar e os avisos. " +
                    "Se mudou, atualize aqui."})]);
            var abrir = el("button", {"type": "button", "class": "btn btn-sm btn-outline-dark mt-2", text: "Atualizar celular"});
            var painel = el("div", {"class": "mt-2 d-none"});
            var novo = el("input", {"class": "form-control", "inputmode": "tel", "placeholder": "(48) 99999-9999"});
            var codigo = el("input", {"class": "form-control mt-2 d-none", "inputmode": "numeric", "maxlength": "6",
                "placeholder": "Código recebido no número novo"});
            var acao = el("button", {"type": "button", "class": "btn btn-sm btn-dark mt-2", text: "Enviar código"});
            painel.appendChild(novo); painel.appendChild(codigo); painel.appendChild(acao);
            abrir.addEventListener("click", function () { painel.classList.remove("d-none"); abrir.classList.add("d-none"); novo.focus(); });
            acao.addEventListener("click", function () {
                if (codigo.classList.contains("d-none")) {
                    chamar("/adesao/api/celular_atualizar", {celular: novo.value}).then(function (r) {
                        if (!r.ok) { mostrarAviso(r.erro); return; }
                        codigo.classList.remove("d-none"); acao.textContent = "Confirmar o número novo";
                        mostrarAviso(r.aviso || ("Enviamos um código para o número terminado em ••••-" + r.final + "."),
                            r.situacao === "ambos" ? "info" : "warning");
                    }).catch(function (e) { mostrarAviso(e.message); });
                } else {
                    chamar("/adesao/api/celular_confirmar", {codigo: codigo.value}).then(function (r) {
                        if (!r.ok) { mostrarAviso(r.erro); return; }
                        numero.textContent = r.celular; painel.classList.add("d-none");
                        mostrarAviso("Celular atualizado. A equipe confirma na conferência.", "success");
                    }).catch(function (e) { mostrarAviso(e.message); });
                }
            });
            caixa.appendChild(abrir); caixa.appendChild(painel);
            return caixa;
        }

        /* 4. Resultado: a tela que o servidor montou (`tela` do enviar). */
        function telaFim(r) {
            desenharTelaFinal(r.tela, {abrir: true});
        }

        /* A tela final — a mesma no envio, na alteração e (em QWeb) depois de
           assinar. `t` = gz.clinica.adesao._gz_tela_final(): título, texto,
           passos e explicações vêm prontos; aqui só os rótulos e a ordem.
           Uma ação principal por tela: Assinar; senão Enviar os documentos;
           senão Acompanhar o pedido. `op.abrir`: abre a assinatura sozinha. */
        function desenharTelaFinal(t, op) {
            t = t || {};
            op = op || {};
            var frases = t.frases || {};
            var partes = [];
            var temPrincipal = false;
            function classe(principal, contorno) {
                if (principal && !temPrincipal) { temPrincipal = true; return "btn-primary"; }
                return contorno || "btn-outline-primary";
            }
            // Quem escolhe outra coisa (WhatsApp, documentos) não é levado à assinatura.
            function saida(n) { n.addEventListener("click", pararAbertura); return n; }
            if (t.texto) { partes.push(el("p", {"class": "mb-3", text: t.texto})); }

            /* FM2: "Assinar o termo agora" abre a tela "Revise e assine" (com o código da sessão, sem
               outro); sem ela neste navegador, a página de assinatura de sempre. */
            function abrirAssinatura() {
                chamar("/adesao/api/revisar", {}).then(function (x) {
                    if (x.ok && x.assinar) { telaRevisar(x, {tela: t}); return; }
                    window.location.href = "/adesao/assinar";
                }).catch(function () { window.location.href = "/adesao/assinar"; });
            }
            if (t.variante === "assinar" && t.assinar) {
                var assinar = el("a", {"class": "btn btn-lg w-100 mb-2 " + classe(true), "href": "/adesao/assinar",
                    text: "Assinar o termo agora"});
                assinar.addEventListener("click", function (ev) {
                    pararAbertura();
                    ev.preventDefault();
                    abrirAssinatura();
                });
                partes.push(assinar);
                if (op.abrir) {
                    var contagem = el("p", {"class": "small text-muted text-center mb-1",
                        "aria-live": "polite", "aria-atomic": "true"});
                    var depois = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Assinar depois"});
                    var restam = ABRIR_ASSINATURA_S;
                    var mostrarContagem = function () {
                        contagem.textContent = "Abrindo o termo em " + restam + (restam === 1 ? " segundo…" : " segundos…");
                    };
                    depois.addEventListener("click", function () {
                        pararAbertura();
                        contagem.remove();
                        depois.remove();
                        assinar.focus();
                    });
                    partes.push(contagem, depois);
                    // Depois do tela() (que zera a contagem anterior), abaixo.
                    setTimeout(function () {
                        if (!contagem.isConnected) { return; }
                        mostrarContagem();
                        cronometro = setInterval(function () {
                            if (!contagem.isConnected) { pararAbertura(); return; }   // saiu da tela
                            restam -= 1;
                            if (restam > 0) { mostrarContagem(); return; }
                            pararAbertura();
                            contagem.textContent = "Abrindo o termo…";
                            abrirAssinatura();
                        }, 1000);
                    }, 0);
                }
                if (frases.assinar_depois) {
                    partes.push(el("p", {"class": "small text-muted text-center", text: frases.assinar_depois}));
                }
            }
            ["termo_problema", "assinar_preparando"].forEach(function (chave) {
                if (frases[chave]) {
                    partes.push(el("div", {"class": "alert alert-warning", "role": "status", text: frases[chave]}));
                }
            });

            if (t.numero) {
                var copiar = el("button", {"type": "button", "class": "btn btn-sm btn-outline-secondary",
                    "aria-label": "Copiar o número do pedido", text: "Copiar"});
                copiar.addEventListener("click", function () {
                    copiarTexto(t.numero).then(function () {
                        copiar.textContent = "Copiado";
                        mostrarAviso("Número copiado: " + t.numero + ".", "success");
                    }).catch(function () { mostrarAviso("Não deu para copiar. Anote: " + t.numero + ".", "info"); });
                });
                partes.push(el("div", {"class": "border rounded p-3 mb-3 bg-light"}, [
                    el("div", {"class": "small text-muted", text: "Número do pedido"}),
                    el("div", {"class": "d-flex justify-content-between align-items-center gap-2"}, [
                        el("span", {"class": "fs-5 fw-bold text-break", text: t.numero}), copiar]),
                    frases.numero ? el("div", {"class": "small text-muted mt-1", text: frases.numero}) : null]));
            }

            if (t.passos && t.passos.length) {
                var marcas = {feito: "✓", agora: "●", depois: "○"};
                var cores = {feito: "text-success", agora: "text-primary", depois: "text-muted"};
                var lista = el("ol", {"class": "list-unstyled mb-3"});
                t.passos.forEach(function (passo) {
                    var item = el("li", {"class": "d-flex gap-2 mb-2"}, [
                        el("span", {"class": cores[passo.estado] || "text-muted", "aria-hidden": "true",
                            text: marcas[passo.estado] || "○"}),
                        el("div", {}, [
                            el("span", {"class": passo.estado === "agora" ? "fw-bold" : "", text: passo.rotulo}),
                            el("span", {"class": "visually-hidden", text: " (" + (passo.estado || "") + ")"}),
                            passo.detalhe ? el("div", {"class": "small text-muted", text: passo.detalhe}) : null])]);
                    if (passo.estado === "agora") { item.setAttribute("aria-current", "step"); }
                    lista.appendChild(item);
                });
                partes.push(el("h5", {"class": "h6 mt-3 mb-2", text: "O que acontece agora"}), lista);
            }

            if (t.faltam && t.faltam.length) {
                var falta = [el("h5", {"class": "h6", text: "Ainda falta"})];
                if (frases.faltam) { falta.push(el("p", {"class": "mb-2", text: frases.faltam})); }
                if (t.link_documentos) {
                    falta.push(saida(el("a", {"class": "btn btn-lg w-100 " + classe(true, "btn-outline-primary"),
                        "href": t.link_documentos, text: "Enviar os documentos agora"})));
                }
                if (frases.faltam_aviso) {
                    var alerta = alertaDocumentos(frases.faltam_aviso);   // FN1: o mesmo alerta da T6
                    alerta.classList.add("mt-3", "mb-0");
                    falta.push(alerta);
                }
                partes.push(el("div", {"class": "border border-warning rounded p-3 mb-3"}, falta));
            }

            var rec = t.recepcao || {};
            if (rec.nome || rec.numero) {
                partes.push(el("h5", {"class": "h6 mt-4 mb-1", text: "Precisa de ajuda?"}));
                partes.push(el("p", {"class": "small mb-2", text: "Recepção " + (rec.nome || "") +
                    (rec.numero ? " · WhatsApp " + rec.numero : "") + (rec.horario ? " (" + rec.horario + ")" : "")}));
                if (rec.wa_link) {
                    partes.push(saida(el("a", {"class": "btn btn-outline-success w-100 mb-2", "href": rec.wa_link,
                        "target": "_blank", "rel": "noopener", text: "Falar com a recepção"})));
                }
            }

            if (t.variante && t.variante !== "encerrado") {
                // Acompanhar: o CPF nesta página mostra o pedido (sem dados antes do
                // código); o link pessoal está no WhatsApp.
                var acompanhar = el("button", {"type": "button",
                    "class": "btn w-100 mt-2 " + classe(true, "btn-outline-dark"), text: "Acompanhar meu pedido"});
                acompanhar.addEventListener("click", function () { pararAbertura(); reiniciar(""); });
                partes.push(acompanhar);
                if (frases.acompanhar) {
                    partes.push(el("p", {"class": "small text-muted mt-1", text: frases.acompanhar}));
                }
            }

            if (t.indicacao) {
                // Quem acabou de mandar a família é o associado mais satisfeito que existe.
                partes.push(el("hr"));
                partes.push(el("p", {"class": "mb-2", text: "Conhece alguém que também pode aproveitar?"}));
                partes.push(saida(el("a", {"class": "btn btn-outline-success w-100", "target": "_blank", "rel": "noopener",
                    "href": t.indicacao, text: "Indicar pelo WhatsApp"})));
            }
            tela(t.titulo || "", "", partes, {semAjuda: true, icone: t.variante === "aprovacao" ? "✓" : ""});
        }

        /* 5. Pedido em andamento (10/10/2026): a situação, sem dados
           pessoais antes do código; assinar, reenviar o link e alterar. */
        function telaPedido(p, op) {
            op = op || {};
            if ("contato" in op) { suporteLink = op.contato || null; }
            var partes = [el("div", {"class": "alert alert-" + (p.assinar ? "warning" : "info"), text: p.texto})];
            if (p.nomes && p.nomes.length) {
                partes.push(el("p", {"class": "mb-2", text: "No pedido: " + p.nomes.join(", ") + "."}));
            }
            if (p.faltam && p.faltam.length) {
                partes.push(el("div", {"class": "alert alert-warning", text: "Ainda faltam: " + p.faltam.join(", ") +
                    ". Envie pelo \"Alterar meu pedido\"."}));
            }
            // Termo recusado ou vencido (AD2E): um termo novo, com o link pessoal.
            if (p.novo_termo && op.link) { partes.push(botaoNovoTermo()); }
            if (p.assinar) {
                if (op.link) {
                    var assinar = botao("Assinar agora");
                    assinar.addEventListener("click", function () {
                        ocupado(assinar, true, "Abrindo…");
                        chamar("/adesao/api/pedido/assinar", {}).then(function (x) {
                            if (!x.ok) { ocupado(assinar, false, "Assinar agora"); mostrarAviso(x.erro); return; }
                            // FM2: a tela "Revise e assine" (pede o código uma vez, se preciso).
                            if (x.revisar && x.revisar.assinar) { telaRevisar(x.revisar, {}); return; }
                            window.location.href = x.url;
                        }).catch(function (e) { ocupado(assinar, false, "Assinar agora"); mostrarAviso(e.message); });
                    });
                    partes.push(assinar);
                    // Reenviar pede o link pessoal ou o código (A11): só o CPF não basta.
                    var reenviar = el("button", {"type": "button", "class": "btn btn-outline-primary w-100 mt-2",
                        text: "Reenviar o link de assinatura para o meu WhatsApp"});
                    reenviar.addEventListener("click", function () {
                        reenviar.disabled = true;
                        chamar("/adesao/api/pedido/reenviar_assinatura", {}).then(function (x) {
                            reenviar.disabled = false;
                            mostrarAviso(x.ok ? "Enviamos de novo para o celular terminado em ••••-" + (op.final || "") + "."
                                : x.erro, x.ok ? "success" : "danger");
                        }).catch(function (e) { reenviar.disabled = false; mostrarAviso(e.message); });
                    });
                    partes.push(reenviar);
                } else if (p.alterar) {
                    // FM2 (prévia funcional): quem volta pelo site (convênio + CPF), sem o link do
                    // WhatsApp, também assina por aqui — o código no celular do pedido, uma vez, e
                    // direto ao "Revise e assine".
                    var assinarCodigo = botao("Assinar agora");
                    assinarCodigo.addEventListener("click", function () {
                        ocupado(assinarCodigo, true, "Enviando o código…");
                        chamar("/adesao/api/pedido/codigo_enviar", {}).then(function (x) {
                            ocupado(assinarCodigo, false, "Assinar agora");
                            if (!x.ok) { mostrarAviso(x.erro); return; }
                            telaCodigoPedido(x.final, Object.assign({}, op, {assinar: true, envio: x}));
                        }).catch(function (e) { ocupado(assinarCodigo, false, "Assinar agora"); mostrarAviso(e.message); });
                    });
                    partes.push(assinarCodigo);
                }
            }
            if (p.alterar) {
                partes.push(el("hr"));
                partes.push(el("p", {"class": "mb-2", text: "Precisa incluir, corrigir ou remover alguém? Dá para " +
                    "alterar o pedido até a conferência da equipe. Enviamos um código para o celular terminado em ••••-" +
                    (op.final || "") + "."}));
                var alterar = botao("Alterar meu pedido", "btn-outline-dark");
                alterar.addEventListener("click", function () {
                    ocupado(alterar, true, "Enviando o código…");
                    chamar("/adesao/api/pedido/codigo_enviar", {}).then(function (x) {
                        ocupado(alterar, false, "Alterar meu pedido");
                        if (!x.ok) { mostrarAviso(x.erro); return; }
                        telaCodigoPedido(x.final, Object.assign({}, op, {envio: x}));
                    }).catch(function (e) { ocupado(alterar, false, "Alterar meu pedido"); mostrarAviso(e.message); });
                });
                partes.push(alterar);
                partes.push(el("p", {"class": "small text-muted mt-2", text: "Não tem mais esse número? Fale com a recepção."}));
            }
            // FN4 (2110b): pedido já assinado, sem o "Prefiro fazer com ajuda" (regra do dono:
            // depois de assinar, sem o botão) — no lugar, a recepção da unidade do pedido.
            if (p.assinado) {
                partes.push(linkRecepcao(suporteLink));
                tela(p.titulo, "", partes, {semAjuda: true});
                return;
            }
            tela(p.titulo, "", partes);                 // o número já está no texto
        }
        /* "Pedir um termo novo" (termo recusado ou vencido): o servidor refaz o
           termo; a página volta à situação do pedido, já com o "Assinar". */
        function botaoNovoTermo() {
            var novo = botao("Pedir um termo novo", "btn-primary mb-2");
            novo.addEventListener("click", function () {
                ocupado(novo, true, "Pedindo…");
                chamar("/adesao/api/pedido/novo_termo", {}).then(function (x) {
                    if (!x.ok) { ocupado(novo, false, "Pedir um termo novo"); mostrarAviso(x.erro); return; }
                    inicio();
                }).catch(function (e) { ocupado(novo, false, "Pedir um termo novo"); mostrarAviso(e.message); });
            });
            return novo;
        }
        function telaCodigoPedido(final, op) {
            var codigo = el("input", {"class": "form-control form-control-lg text-center", "inputmode": "numeric",
                "maxlength": "6", "autocomplete": "one-time-code", "placeholder": "••••••", "aria-label": "Código"});
            var b = botao("Confirmar");
            var reenviar = el("button", {"type": "button", "class": "btn btn-link w-100 mt-2", "data-gz-reenviar": "1",
                text: "Reenviar código"});
            var avisoArea = el("div");
            function mostrarEnvio(x) {
                avisoArea.textContent = "";
                var caixa = avisoCodigo(x);
                if (caixa) { avisoArea.appendChild(caixa); }
            }
            mostrarEnvio(op && op.envio);
            reenviar.addEventListener("click", function () {
                chamar("/adesao/api/pedido/codigo_enviar", {}).then(function (r) {
                    if (r.ok) { mostrarEnvio(r); }
                    mostrarAviso(r.ok ? "Código reenviado." : r.erro, r.ok ? "success" : "danger");
                }).catch(function (e) { mostrarAviso(e.message); });
            });
            b.addEventListener("click", function () {
                ocupado(b, true, "Confirmando…");
                chamar("/adesao/api/pedido/codigo", {codigo: codigo.value}).then(function (r) {
                    ocupado(b, false, "Confirmar");
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    if (op && op.assinar) {
                        // o código desta tela vale para assinar (30 min, este navegador)
                        return chamar("/adesao/api/pedido/assinar", {}).then(function (x) {
                            if (x.ok && x.revisar && x.revisar.assinar) { telaRevisar(x.revisar, {}); return; }
                            telaEdicao(r);
                        });
                    }
                    telaEdicao(r);
                }).catch(function (e) { ocupado(b, false, "Confirmar"); mostrarAviso(e.message); });
            });
            tela("Digite o código", (op && op.envio && op.envio.aviso) ? "Pelo WhatsApp, pode levar até 1 minuto."
                : "Enviamos um código para o celular terminado em ••••-" + (final || "") + ". Pode levar até 1 minuto.",
                [avisoArea, codigo, el("div", {"class": "mt-3"}, [b]), reenviar, linkRecepcao(op && op.contato)]);
            codigo.focus();
        }

        /* 6. Alterar o pedido: a lista como a pessoa quer que fique. Quem
           sai da lista sai do pedido; o termo é refeito pelo servidor. */
        function telaEdicao(info) {
            var cadastro = !!info.cadastro;
            var p = info.pedido || {};
            var titularEditado = null;
            var filiacao = info.filiacao_obrigatoria;
            var regraCpf = {hoje: info.hoje, idade: info.idade_cpf};      // FP1/F7
            var blocos = (info.pedidos || []).map(function (d, i) { return blocoDependente(i + 1, d, filiacao, false, regraCpf); });
            var lista = el("div");
            blocos.forEach(function (x) { lista.appendChild(x); });
            var valor = +info.valor_dependente || 0;
            var valorTitular = cadastro ? (+info.valor_titular || 0) : 0;
            var preco = el("div", {"class": "alert alert-light border mb-3" + (valor || valorTitular ? "" : " d-none")});
            function moeda(v) { return "R$ " + v.toFixed(2).replace(".", ","); }
            function atualizarBlocos() {
                blocos.forEach(function (x, i) {
                    x._titulo.textContent = "Dependente " + (i + 1);
                    x._remover.classList.toggle("d-none", !cadastro && blocos.length <= 1);
                });
                var n = blocos.length;
                var partes = [];
                if (cadastro) { partes.push("Titular " + moeda(valorTitular)); }
                if (n) { partes.push(n + (n > 1 ? " dependentes" : " dependente") + " × " + moeda(valor)); }
                preco.textContent = (partes.join(" + ") || "Titular") + " = " + moeda(valorTitular + n * valor) +
                    " por mês, na sua conta de luz.";
            }
            function ligarRemover(b) {
                b._remover.addEventListener("click", function () {
                    blocos = blocos.filter(function (x) { return x !== b; });
                    b.remove();
                    atualizarBlocos();
                });
            }
            blocos.forEach(ligarRemover);
            var mais = el("button", {"type": "button", "class": "btn btn-outline-secondary w-100 mb-3",
                text: "+ Incluir dependente"});
            mais.addEventListener("click", function () {
                if (blocos.length >= 10) { return; }
                var b = blocoDependente(blocos.length + 1, null, filiacao, false, regraCpf);
                ligarRemover(b);
                blocos.push(b); lista.appendChild(b);
                atualizarBlocos();
            });
            atualizarBlocos();
            var aceite = el("input", {"class": "form-check-input", "type": "checkbox", "id": "gz_adesao_aceite_ed"});
            var termo = el("div", {"class": "form-check mb-3"}, [aceite, el("label", {"class": "form-check-label",
                "for": "gz_adesao_aceite_ed", text: "Declaro que as informações são verdadeiras e que sou responsável " +
                    "pelos dependentes menores de idade. Sei que, se o pedido mudar, recebo um termo novo para " +
                    "assinar, e que tudo vale depois da conferência da equipe."})]);
            var salvar = botao("Salvar alterações");
            salvar.addEventListener("click", function () {
                if (!aceite.checked) { mostrarAviso("Marque a declaração para continuar."); return; }
                var falta = blocos.map(function (x) { return x._faltaFiliacao(); }).filter(Boolean)[0];
                if (falta) { mostrarAviso(falta); return; }
                ocupado(salvar, true, "Salvando…");
                Promise.all(blocos.map(function (x) { return x._ler(); })).then(function (deps) {
                    return chamar("/adesao/api/pedido/salvar", {dependentes: deps, titular: titularEditado, aceite: true});
                }).then(function (r) {
                    ocupado(salvar, false, "Salvar alterações");
                    if (!r.ok) { mostrarAviso(r.erro); return; }
                    if (!r.mudou) { mostrarAviso("Nada mudou no pedido.", "info"); return; }
                    telaSalvo(r);
                }).catch(function (e) { ocupado(salvar, false, "Salvar alterações"); mostrarAviso(e.message); });
            });
            var assinar = null;
            if (p.novo_termo) {
                assinar = botaoNovoTermo();
            } else if (p.assinar) {
                assinar = el("button", {"type": "button", "class": "btn btn-outline-primary w-100 mb-3",
                    text: "Só assinar o termo, sem alterar"});
                assinar.addEventListener("click", function () {
                    chamar("/adesao/api/pedido/assinar", {}).then(function (x) {
                        if (!x.ok) { mostrarAviso(x.erro); return; }
                        if (x.revisar && x.revisar.assinar) { telaRevisar(x.revisar, {}); return; }
                        window.location.href = x.url;
                    }).catch(function (e) { mostrarAviso(e.message); });
                });
            }
            var sair = el("button", {"type": "button", "class": "btn btn-link w-100", text: "Sair sem alterar"});
            sair.addEventListener("click", function () { reiniciar(""); });
            function quadroTitular() {
                if (!cadastro) { return null; }
                var salvos = (titularEditado || (info.salvos && info.salvos.dados) || {});
                var faltam = info.faltam && info.faltam.length
                    ? el("div", {"class": "small text-warning-emphasis", text: "Faltam: " + info.faltam.join(", ") + "."}) : null;
                var corrigir = el("button", {"type": "button", "class": "btn btn-sm btn-outline-dark mt-2",
                    text: faltam ? "Corrigir meus dados e enviar documentos" : "Corrigir meus dados"});
                corrigir.addEventListener("click", function () {
                    var base = Object.assign({}, info, {salvos: Object.assign({}, info.salvos || {},
                        {dados: Object.assign({}, (info.salvos && info.salvos.dados) || {}, titularEditado || {})})});
                    telaTitular(base, {
                        concluir: function (dados) { titularEditado = Object.assign({}, titularEditado || {}, dados); mostrar(); },
                        voltar: mostrar,
                    });
                });
                return el("div", {"class": "alert alert-light border"}, [
                    el("div", {"class": "fw-bold", text: "Seus dados" + (titularEditado ? " (corrigidos, falta salvar)" : "")}),
                    el("div", {"class": "small", text: [salvos.nome, salvos.cidade && salvos.uf ? salvos.cidade + "/" + salvos.uf : ""]
                        .filter(Boolean).join(" · ")}), faltam, corrigir]);
            }
            function mostrar() {
                tela("Alterar o pedido", p.texto || "",
                    [quadroTitular(), el("p", {"class": "fw-bold mb-2 mt-2", text: "Dependentes do pedido"}),
                     lista, mais, preco, termo, salvar, assinar, sair]);
            }
            mostrar();
        }
        /* Alteração salva: a MESMA tela final (`tela` do salvar). Sem ela, a
           situação do pedido, como o servidor a descreve. */
        function telaSalvo(r) {
            // FM2: com termo novo a assinar, a tela "Revise e assine" (o código da alteração vale).
            if (r.revisar && r.revisar.assinar) { telaRevisar(r.revisar, {tela: r.tela}); return; }
            if (r.tela) { desenharTelaFinal(r.tela, {abrir: true}); return; }
            var p = r.pedido || {};
            tela(p.titulo || "", "", [p.texto ? el("div", {"class": "alert alert-info", "role": "status", text: p.texto}) : null]);
        }

        inicio();
    }

    function iniciar() {
        Array.prototype.forEach.call(d.querySelectorAll(".gz-adesao"), montar);
        // A página de documentos por link (formulário comum): a câmera guiada põe a foto no
        // próprio <input> e o "Enviar" de sempre manda (FK2).
        Array.prototype.forEach.call(d.querySelectorAll("form.gz-adesao-documentos"), melhorarPaginaDocumentos);
    }
    if (d.readyState === "loading") { d.addEventListener("DOMContentLoaded", iniciar); } else { iniciar(); }
})();
