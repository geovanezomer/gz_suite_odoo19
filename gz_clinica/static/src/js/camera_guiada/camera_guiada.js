/** @odoo-module **/
/**
 * Câmera guiada — o núcleo único, para o balcão (ação interna) e para o site (2010c, FK1).
 *
 * JS puro: não depende do Odoo (nem de OWL, nem de `@web`). Monta a câmera ao vivo dentro de um
 * elemento, confere o enquadramento na hora, fala o que corrigir e captura sozinho quando tudo
 * fica verde por ~1 s. Tudo no aparelho: nenhuma imagem sai para análise; o detector de rosto é o
 * MediaPipe vendorizado (`static/lib/mediapipe/`), carregado só no modo rosto.
 *
 * ## Uso
 *
 *     import { abrirCameraGuiada } from "@gz_clinica/js/camera_guiada/camera_guiada";
 *
 *     const camera = abrirCameraGuiada(elemento, {
 *         modo: "rosto",            // "rosto" | "documento" | "fatura" (padrão "rosto")
 *         operador: "publico",      // "publico" (autoatendimento) | "balcao" (padrão)
 *         aoCapturar(foto) {        // a foto escolhida; a câmera já desligou
 *             // foto = {base64, dataUrl, canvas, largura, altura, modo, origem, automatica,
 *             //         mimetype: "image/jpeg"}
 *         },
 *         aoErro(erro) {},          // {codigo, titulo, dica}: sem câmera/permissão/HTTPS
 *         aoAviso(texto) {},        // ex.: a câmera lembrada sumiu (sem ele, aparece no palco)
 *         aoMudarEstado(estado) {}, // "iniciando" | "camera" | "capturando" | "parado" | "erro"
 *     });
 *     camera.reabrir();   // "Refazer": liga a câmera de novo
 *     camera.capturar();  // o mesmo que o botão "Tirar foto"
 *     camera.fechar();    // desliga a câmera e limpa o elemento (chame ao sair da tela)
 *
 * Opções avançadas: `textos` (troca qualquer frase por chave, ver `TEXTOS`), `autoCaptura`
 * (padrão true), `armazenamento` (onde lembrar a câmera; padrão `localStorage`, sempre em
 * try/catch), `mediaDevices`, `detector` (resultado do rosto injetado: testes), `agora` (relógio).
 *
 * ## Regras
 * - **Nada gravado espelhado.** A prévia ao vivo só espelha no rosto; documento e fatura nunca.
 * - **Câmera lembrada por modo** naquele navegador (`camera.js`); se a lembrada sumir, avisa e
 *   abre a do modo (frontal no rosto, traseira no documento/fatura), com as outras na lista.
 * - **Resolução** máxima do modo (Full HD no rosto, até 4K no documento/fatura).
 * - **Captura automática** com tudo verde por `VERDE_MS`; "Tirar foto" e o timer de 3 s continuam.
 * - **Gravação**: rosto 1080×1080; documento/fatura = recorte da moldura, 1600–2048 px; JPEG.
 *
 * ## No site (`web.assets_frontend`)
 * O `gz_clinica` declara o bundle `gz_clinica.camera_guiada` (estes arquivos + o CSS); o módulo do
 * site põe `("include", "gz_clinica.camera_guiada")` no `web.assets_frontend` e importa como acima
 * (todo arquivo em `static/src` é módulo do Odoo e pode `import`ar outro módulo do mesmo bundle).
 */
import {
    NITIDEZ_DOC_LADO,
    QUALIDADE_JPEG,
    RelogioVerde,
    VERDE_MS,
    avaliarDocumento,
    criarCanvas,
    espelharPrevia,
    luminancia,
    modoValido,
    molduraDoModo,
    nitidezDoCinza,
    recorteDoModo,
} from "./analise";
import {
    BUFFER_QUADROS,
    BUFFER_QUADROS_DOC,
    BufferQuadros,
    ERROS_CAMERA_SUMIU,
    armazenamentoPadrao,
    cameraLembrada,
    erroDaCamera,
    escolherFoto,
    lembrarCamera,
    restricoesVideo,
    vibrar,
} from "./camera";
import { avaliarRosto, carregarDetectorRosto } from "./rosto";

/** Intervalo das análises ao vivo e dos quadros do buffer (ms): ~8 por segundo. */
export const CICLO_MS = 120;
/** Lado maior do quadro de análise (px): rápido de varrer, com detalhe para as bordas. */
export const ANALISE_LADO = 320;
/** Contagem do timer (s). */
export const TIMER_S = 3;
/**
 * Depois de quanto tempo com o documento ainda borrado aparece a dica da webcam (ms): webcam de
 * notebook não foca de perto, e insistir não resolve.
 */
export const DICA_WEBCAM_MS = 4000;
/** Quanto tempo o aviso fica no palco quando a tela não trata `aoAviso` (ms). */
export const AVISO_MS = 6000;

/** As frases, por quem opera. Chaves = as de `avaliarDocumento` e `avaliarRosto`. */
export const TEXTOS = {
    publico: {
        iniciando: "Ligando a câmera…",
        permissao: "Se o navegador pedir, toque em Permitir.",
        capturando: "Escolhendo a foto mais nítida…",
        carregando_detector: "Preparando a checagem do rosto…",
        sem_detector: "A checagem do rosto não carregou neste aparelho. Tire a foto pelo botão.",
        olhe: "Olhe para a câmera",
        aproxime_rosto: "Aproxime o rosto",
        afaste_rosto: "Afaste um pouco o rosto",
        centralize_rosto: "Centralize o rosto no oval",
        abra_olhos: "Abra os olhos",
        tremor_rosto: "Segure firme",
        mais_luz: "Mais luz: procure um lugar mais claro",
        segure_firme: "Segure firme",
        encaixe_documento: "Encaixe o documento na moldura",
        aproxime_documento: "Aproxime o documento",
        afaste_documento: "Afaste o documento",
        reflexo: "Reflexo forte: incline um pouco o documento",
        encaixe_fatura: "Encaixe a página inteira na moldura",
        aproxime_fatura: "Aproxime a conta",
        afaste_fatura: "Afaste a conta até caber a página inteira",
        pronto: "Perfeito! Segure assim…",
        dica_webcam: "Aproxime o documento da câmera ou use uma câmera de documentos.",
        camera_sumiu: "A câmera usada da última vez não foi encontrada. Usando outra câmera.",
        tirar_foto: "Tirar foto",
        timer: "Timer 3s",
        cancelar_timer: "Cancelar timer",
        trocar: "Trocar câmera",
        tentar: "Tentar novamente",
        escolher_camera: "Escolher a câmera",
    },
    balcao: {
        iniciando: "Ligando a câmera…",
        permissao: "Se o navegador pedir permissão, clique em Permitir.",
        capturando: "Escolhendo a foto mais nítida…",
        carregando_detector: "Preparando a checagem do rosto…",
        sem_detector: "A checagem do rosto não carregou neste computador. Tire a foto pelo botão.",
        olhe: "Peça ao paciente para olhar para a câmera",
        aproxime_rosto: "Peça ao paciente para se aproximar",
        afaste_rosto: "Peça ao paciente para se afastar um pouco",
        centralize_rosto: "Centralize o rosto do paciente no oval",
        abra_olhos: "O paciente está de olhos fechados",
        tremor_rosto: "Peça ao paciente para ficar parado",
        mais_luz: "Mais luz: o rosto ou o documento está escuro",
        segure_firme: "Segure firme",
        encaixe_documento: "Encaixe o documento na moldura",
        aproxime_documento: "Aproxime o documento da câmera",
        afaste_documento: "Afaste o documento",
        reflexo: "Reflexo forte: incline um pouco o documento",
        encaixe_fatura: "Encaixe a página inteira na moldura",
        aproxime_fatura: "Aproxime a conta da câmera",
        afaste_fatura: "Afaste a conta até caber a página inteira",
        pronto: "Perfeito! Segure assim…",
        dica_webcam: "Aproxime o documento da câmera ou use uma câmera de documentos.",
        camera_sumiu: "A câmera usada da última vez não foi encontrada. Usando a câmera padrão.",
        tirar_foto: "Tirar foto",
        timer: "Timer 3s",
        cancelar_timer: "Cancelar timer",
        trocar: "Trocar câmera",
        tentar: "Tentar novamente",
        escolher_camera: "Trocar de câmera",
    },
};

const SVG = "http://www.w3.org/2000/svg";

function el(tag, classe, texto) {
    const n = document.createElement(tag);
    if (classe) {
        n.className = classe;
    }
    if (texto) {
        n.textContent = texto;
    }
    return n;
}

/** Abre a câmera guiada em `elemento` (ver o topo do arquivo). */
export function abrirCameraGuiada(elemento, opcoes = {}) {
    const camera = new CameraGuiada(elemento, opcoes);
    camera.iniciar();
    return camera;
}

export class CameraGuiada {
    constructor(elemento, opcoes = {}) {
        this.elemento = elemento;
        this.opcoes = opcoes;
        this.modo = modoValido(opcoes.modo);
        this.operador = opcoes.operador === "publico" ? "publico" : "balcao";
        this.textos = { ...TEXTOS[this.operador], ...(opcoes.textos || {}) };
        this.armazenamento = "armazenamento" in opcoes ? opcoes.armazenamento : armazenamentoPadrao();
        this.agora = opcoes.agora || (() => performance.now());
        this.autoCaptura = opcoes.autoCaptura !== false;
        this.estado = "iniciando";
        this.stream = null;
        this.cameras = [];
        this.cameraId = cameraLembrada(this.armazenamento, this.modo);
        this.buffer = new BufferQuadros(this.modo === "rosto" ? BUFFER_QUADROS : BUFFER_QUADROS_DOC);
        this.relogio = new RelogioVerde(VERDE_MS);
        this.detector = null;
        this.detectorSituacao = this.modo === "rosto" ? "carregando" : "nao_usado";
        this.ultimaAvaliacao = null;
        this.caixaAnterior = null;
        this.borradoDesde = null;
        this.capturou = false;
        this._ciclo = null;
        this._contagem = null;
        this._aviso = null;
        this._geracao = 0;
        this.fechada = false;
        this.analise = criarCanvas(ANALISE_LADO, ANALISE_LADO);
        this.ctxAnalise = this.analise.getContext("2d", { willReadFrequently: true });
        this.copiaNitidez = criarCanvas(NITIDEZ_DOC_LADO, NITIDEZ_DOC_LADO);
        this.ctxNitidez = this.copiaNitidez.getContext("2d", { willReadFrequently: true });
        this.montar();
    }

    get mediaDevices() {
        if (this.opcoes.mediaDevices) {
            return this.opcoes.mediaDevices;
        }
        return (window.navigator && window.navigator.mediaDevices) || null;
    }

    // ── DOM ──────────────────────────────────────────────────────────────

    montar() {
        const t = this.textos;
        this.raiz = el("div", "gzcg");
        this.raiz.dataset.modo = this.modo;
        this.raiz.dataset.operador = this.operador;
        this.raiz.dataset.detector = this.detectorSituacao;

        this.palco = el("div", "gzcg-palco");
        this.video = el("video", "gzcg-video");
        this.video.autoplay = true;
        this.video.muted = true;
        this.video.playsInline = true;
        this.video.setAttribute("playsinline", "");
        this.video.setAttribute("muted", "");
        if (espelharPrevia(this.modo)) {
            this.video.classList.add("gzcg-espelhado");
        }
        this.svg = document.createElementNS(SVG, "svg");
        this.svg.setAttribute("class", "gzcg-moldura");
        this.svg.setAttribute("preserveAspectRatio", "none");
        this.svg.setAttribute("aria-hidden", "true");
        this.sombra = document.createElementNS(SVG, "path");
        this.sombra.setAttribute("class", "gzcg-sombra");
        this.sombra.setAttribute("fill-rule", "evenodd");
        this.contorno = document.createElementNS(SVG, this.modo === "rosto" ? "ellipse" : "rect");
        this.contorno.setAttribute("class", "gzcg-contorno");
        this.svg.append(this.sombra, this.contorno);

        this.mensagem = el("div", "gzcg-mensagem");
        this.mensagem.setAttribute("role", "status");
        this.mensagem.setAttribute("aria-live", "polite");
        this.dica = el("div", "gzcg-dica d-none");
        this.avisoTopo = el("div", "gzcg-aviso-topo d-none");
        this.avisoTopo.setAttribute("role", "alert");
        this.contagemEl = el("div", "gzcg-contagem d-none");

        this.painel = el("div", "gzcg-painel");
        this.painelTitulo = el("p", "gzcg-painel-titulo", t.iniciando);
        this.painelDica = el("p", "gzcg-painel-dica", t.permissao);
        this.painelBotao = el("button", "btn btn-primary btn-sm gzcg-tentar d-none", t.tentar);
        this.painelBotao.type = "button";
        this.painelBotao.addEventListener("click", () => this.reabrir());
        this.painel.append(el("i", "fa fa-spinner fa-spin fa-2x gzcg-painel-icone"),
            this.painelTitulo, this.painelDica, this.painelBotao);

        this.palco.append(this.video, this.svg, this.mensagem, this.dica, this.avisoTopo,
            this.contagemEl, this.painel);

        this.barra = el("div", "gzcg-barra");
        this.seletor = el("select", "form-select form-select-sm gzcg-seletor d-none");
        this.seletor.title = t.escolher_camera;
        this.seletor.setAttribute("aria-label", t.escolher_camera);
        this.seletor.addEventListener("change", () => this.trocarCamera(this.seletor.value));
        this.botaoTrocar = el("button", "btn btn-sm btn-outline-secondary gzcg-trocar d-none");
        this.botaoTrocar.type = "button";
        this.botaoTrocar.append(el("i", "fa fa-refresh me-1"), document.createTextNode(t.trocar));
        this.botaoTrocar.addEventListener("click", () => this.proximaCamera());
        this.botaoTimer = el("button", "btn btn-outline-secondary gzcg-timer", t.timer);
        this.botaoTimer.type = "button";
        this.botaoTimer.addEventListener("click", () => this.iniciarContagem());
        this.botaoTirar = el("button", "btn btn-primary gzcg-tirar");
        this.botaoTirar.type = "button";
        this.botaoTirar.append(el("i", "fa fa-camera me-1"), document.createTextNode(t.tirar_foto));
        this.botaoTirar.addEventListener("click", () => this.capturar());
        const esquerda = el("div", "gzcg-barra-esq");
        esquerda.append(this.seletor, this.botaoTrocar);
        const direita = el("div", "gzcg-barra-dir");
        direita.append(this.botaoTimer, this.botaoTirar);
        this.barra.append(esquerda, direita);

        this.raiz.append(this.palco, this.barra);
        this.elemento.replaceChildren(this.raiz);
        this.mudarEstado("iniciando");
    }

    mudarEstado(estado) {
        this.estado = estado;
        this.raiz.dataset.estado = estado;
        const aoVivo = estado === "camera";
        this.botaoTirar.disabled = !aoVivo;
        this.botaoTimer.disabled = !aoVivo;
        this.seletor.disabled = !aoVivo;
        this.botaoTrocar.disabled = !aoVivo;
        this.svg.classList.toggle("d-none", !aoVivo);
        this.mensagem.classList.toggle("d-none", !aoVivo);
        if (!aoVivo) {
            this.dica.classList.add("d-none");
        }
        const t = this.textos;
        const painel = {
            iniciando: [t.iniciando, t.permissao],
            capturando: [t.capturando, ""],
        }[estado];
        if (painel) {
            this.mostrarPainel(painel[0], painel[1], false, true);
        } else if (estado !== "erro") {
            this.painel.classList.add("d-none");
        }
        if (this.opcoes.aoMudarEstado) {
            this.opcoes.aoMudarEstado(estado);
        }
    }

    mostrarPainel(titulo, dica, comBotao, girando) {
        this.painel.classList.remove("d-none");
        this.painel.classList.toggle("gzcg-painel-erro", !girando);
        this.painel.classList.toggle("gzcg-painel-sobreposto", this.estado === "capturando");
        const icone = this.painel.querySelector(".gzcg-painel-icone");
        icone.className = girando
            ? "fa fa-spinner fa-spin fa-2x gzcg-painel-icone"
            : "fa fa-video-camera fa-2x gzcg-painel-icone";
        this.painelTitulo.textContent = titulo;
        this.painelDica.textContent = dica;
        this.painelBotao.classList.toggle("d-none", !comBotao);
    }

    avisar(texto) {
        if (this.opcoes.aoAviso) {
            this.opcoes.aoAviso(texto);
            return;
        }
        this.avisoTopo.textContent = texto;
        this.avisoTopo.classList.remove("d-none");
        clearTimeout(this._aviso);
        this._aviso = setTimeout(() => this.avisoTopo.classList.add("d-none"), AVISO_MS);
    }

    falhar(erro) {
        const e = erroDaCamera(erro, this.operador);
        this.pararStream();
        this.mudarEstado("erro");
        this.mostrarPainel(e.titulo, e.dica, e.codigo !== "https" && e.codigo !== "sem_suporte",
            false);
        if (this.opcoes.aoErro) {
            this.opcoes.aoErro(e);
        }
        return e;
    }

    /** A moldura no SVG (coordenadas do vídeo) e o palco na proporção do vídeo. */
    desenharMoldura(largura, altura) {
        this.palco.style.setProperty("--gzcg-razao", String(largura / altura));
        this.svg.setAttribute("viewBox", `0 0 ${largura} ${altura}`);
        const m = molduraDoModo(this.modo, largura, altura);
        this.moldura = m;
        let furo;
        if (m.forma === "oval") {
            const rx = m.w / 2;
            const ry = m.h / 2;
            const cx = m.x + rx;
            const cy = m.y + ry;
            furo = `M${cx - rx},${cy} a${rx},${ry} 0 1,0 ${2 * rx},0 a${rx},${ry} 0 1,0 ${-2 * rx},0 Z`;
            this.contorno.setAttribute("cx", cx);
            this.contorno.setAttribute("cy", cy);
            this.contorno.setAttribute("rx", rx);
            this.contorno.setAttribute("ry", ry);
        } else {
            furo = `M${m.x},${m.y} h${m.w} v${m.h} h${-m.w} Z`;
            const raio = Math.min(m.w, m.h) * 0.04;
            this.contorno.setAttribute("x", m.x);
            this.contorno.setAttribute("y", m.y);
            this.contorno.setAttribute("width", m.w);
            this.contorno.setAttribute("height", m.h);
            this.contorno.setAttribute("rx", raio);
        }
        this.sombra.setAttribute("d", `M0,0 H${largura} V${altura} H0 Z ${furo}`);
        this.contorno.style.strokeWidth = `${Math.max(3, Math.round(Math.min(largura, altura) / 160))}px`;
    }

    // ── Câmera ───────────────────────────────────────────────────────────

    iniciar() {
        if (this.modo === "rosto" && !this.detector) {
            this.carregarDetector();
        }
        return this.ligarCamera();
    }

    carregarDetector() {
        const injetado = this.opcoes.detector;
        const promessa = injetado
            ? Promise.resolve({ detectar: (f, a) => injetado.detectar(f, a), origem: "teste" })
            : carregarDetectorRosto();
        this.mudarDetector("carregando");
        promessa.then(
            (detector) => {
                if (this.fechada) {
                    return;
                }
                this.detector = detector;
                this.mudarDetector(detector.origem === "teste" ? "teste" : "pronto");
            },
            () => {
                if (!this.fechada) {
                    this.mudarDetector("indisponivel");
                }
            }
        );
    }

    mudarDetector(situacao) {
        this.detectorSituacao = situacao;
        this.raiz.dataset.detector = situacao;
    }

    async ligarCamera() {
        const geracao = ++this._geracao;
        this.capturou = false;
        this.relogio.zerar();
        this.caixaAnterior = null;
        this.borradoDesde = null;
        this.mudarEstado("iniciando");
        if (window.isSecureContext === false) {
            return this.falhar("https");
        }
        const media = this.mediaDevices;
        if (!media || !media.getUserMedia) {
            return this.falhar("sem_suporte");
        }
        const escolhida = this.cameraId;
        let stream;
        try {
            this.pararStream();
            stream = await media.getUserMedia(restricoesVideo(this.modo, escolhida));
        } catch (erro) {
            if (!escolhida || !ERROS_CAMERA_SUMIU.includes(erro && erro.name)) {
                return geracao === this._geracao ? this.falhar(erro) : null;
            }
            // A câmera lembrada não está mais ligada: avisa, esquece e abre a do modo.
            this.avisar(this.textos.camera_sumiu);
            this.cameraId = "";
            lembrarCamera(this.armazenamento, this.modo, "");
            try {
                stream = await media.getUserMedia(restricoesVideo(this.modo, ""));
            } catch (outro) {
                return geracao === this._geracao ? this.falhar(outro) : null;
            }
        }
        if (this.fechada || geracao !== this._geracao) {
            // fechada (ou reaberta) enquanto esperava a permissão
            stream.getTracks().forEach((faixa) => faixa.stop());
            return null;
        }
        this.stream = stream;
        this.video.srcObject = stream;
        try {
            await this.video.play();
        } catch {
            // alguns navegadores recusam o play() automático; o autoplay do elemento resolve
        }
        await this.carregarCameras();
        if (this.fechada || geracao !== this._geracao) {
            return null;
        }
        await this.esperarQuadro();
        if (this.fechada || geracao !== this._geracao) {
            return null;
        }
        this.desenharMoldura(this.video.videoWidth || 640, this.video.videoHeight || 480);
        this.buffer.limpar();
        this.mudarEstado("camera");
        this.atualizarMensagem(this.modo === "rosto" && this.detectorSituacao === "carregando"
            ? "carregando_detector" : null);
        this._ciclo = setInterval(() => this.ciclo(), CICLO_MS);
        return stream;
    }

    /** Espera o vídeo ter tamanho (até ~3 s); sem isso a moldura não tem onde cair. */
    async esperarQuadro() {
        for (let i = 0; i < 150 && !this.video.videoWidth && !this.fechada; i++) {
            await new Promise((ok) => setTimeout(ok, 20));
        }
    }

    async carregarCameras() {
        // Os nomes só vêm depois da permissão: por isso a lista sai DEPOIS do getUserMedia.
        try {
            const todos = await this.mediaDevices.enumerateDevices();
            this.cameras = todos
                .filter((d) => d.kind === "videoinput")
                .map((d, i) => ({ id: d.deviceId, rotulo: d.label || `Câmera ${i + 1}` }));
        } catch {
            this.cameras = [];
        }
        const faixa = this.stream && this.stream.getVideoTracks()[0];
        const cfg = faixa && faixa.getSettings ? faixa.getSettings() : {};
        if (cfg.deviceId) {
            // o seletor mostra a câmera que de fato abriu
            this.cameraAberta = cfg.deviceId;
        } else {
            this.cameraAberta = this.cameraId;
        }
        this.seletor.replaceChildren(
            ...this.cameras.map((c) => {
                const opcao = el("option", "", c.rotulo);
                opcao.value = c.id;
                opcao.selected = c.id === this.cameraAberta;
                return opcao;
            })
        );
        if (this.cameraAberta) {
            this.seletor.value = this.cameraAberta;
        }
        const varias = this.cameras.length > 1;
        this.seletor.classList.toggle("d-none", !varias);
        this.botaoTrocar.classList.toggle("d-none", !varias);
    }

    /** Troca de câmera e lembra a escolha para este modo. */
    async trocarCamera(id) {
        this.cameraId = id || "";
        lembrarCamera(this.armazenamento, this.modo, this.cameraId);
        return this.ligarCamera();
    }

    /** O botão "Trocar câmera" (celular: frontal ↔ traseira): a próxima da lista. */
    proximaCamera() {
        if (this.cameras.length < 2) {
            return null;
        }
        const atual = this.cameras.findIndex((c) => c.id === this.cameraAberta);
        const proxima = this.cameras[(atual + 1) % this.cameras.length];
        return this.trocarCamera(proxima.id);
    }

    pararStream() {
        if (this._ciclo) {
            clearInterval(this._ciclo);
            this._ciclo = null;
        }
        this.limparContagem();
        if (this.stream) {
            this.stream.getTracks().forEach((faixa) => faixa.stop());
            this.stream = null;
        }
        if (this.video) {
            this.video.srcObject = null;
        }
    }

    reabrir() {
        if (this.fechada) {
            return null;
        }
        return this.ligarCamera();
    }

    fechar() {
        this.fechada = true;
        this._geracao++;
        this.pararStream();
        clearTimeout(this._aviso);
        this.buffer.limpar();
        if (this.raiz && this.raiz.parentNode) {
            this.raiz.remove();
        }
    }

    // ── Análise ao vivo ──────────────────────────────────────────────────

    /** Um ciclo: guarda o quadro, confere tudo, fala, e captura sozinho depois de 1 s verde. */
    ciclo() {
        if (this.estado !== "camera" || this.fechada) {
            return;
        }
        const v = this.video;
        const largura = v.videoWidth;
        const altura = v.videoHeight;
        if (!largura || !altura) {
            return;
        }
        if (!this.moldura || this.svg.getAttribute("viewBox") !== `0 0 ${largura} ${altura}`) {
            this.desenharMoldura(largura, altura);
            this.buffer.limpar();
        }
        const avaliacao = this.avaliar(v, largura, altura);
        this.ultimaAvaliacao = avaliacao;
        this.buffer.guardar(v, largura, altura, recorteDoModo(this.modo, largura, altura),
            { ok: avaliacao.verde });
        this.atualizarMensagem(avaliacao.chave);
        this.raiz.classList.toggle("gzcg-verde", avaliacao.verde);
        this.raiz.dataset.checagem = avaliacao.chave;
        const agora = this.agora();
        this.atualizarDica(avaliacao.chave, agora);
        const podeAuto = this.autoCaptura && !this.capturou && !this._contagem
            && (this.modo !== "rosto" || this.detector);
        if (this.relogio.atualizar(avaliacao.verde, agora) && podeAuto) {
            this.capturar({ automatica: true });
        }
    }

    /** As checagens do modo sobre o quadro atual. */
    avaliar(fonte, largura, altura) {
        const escala = ANALISE_LADO / Math.max(largura, altura);
        const aw = Math.max(3, Math.round(largura * escala));
        const ah = Math.max(3, Math.round(altura * escala));
        if (this.analise.width !== aw || this.analise.height !== ah) {
            this.analise.width = aw;
            this.analise.height = ah;
        }
        this.ctxAnalise.drawImage(fonte, 0, 0, aw, ah);
        const cinza = luminancia(this.ctxAnalise.getImageData(0, 0, aw, ah).data, aw, ah);
        const m = this.moldura;
        if (this.modo === "rosto") {
            if (!this.detector) {
                return {
                    chave: this.detectorSituacao === "indisponivel" ? "sem_detector"
                        : "carregando_detector",
                    verde: false,
                };
            }
            let resultado = null;
            try {
                resultado = this.detector.detectar(fonte, this.agora());
            } catch {
                this.detector = null;
                this.mudarDetector("indisponivel");
                return { chave: "sem_detector", verde: false };
            }
            const r = avaliarRosto({
                resultado,
                largura,
                altura,
                moldura: m,
                cinza,
                cinzaLargura: aw,
                cinzaAltura: ah,
                anterior: this.caixaAnterior,
            });
            this.caixaAnterior = r.caixa;
            return r;
        }
        // nitidez do documento numa cópia do recorte da moldura
        const mw = Math.max(3, Math.round(m.w));
        const mh = Math.max(3, Math.round(m.h));
        const en = NITIDEZ_DOC_LADO / Math.max(mw, mh);
        const nw = Math.max(3, Math.round(mw * en));
        const nh = Math.max(3, Math.round(mh * en));
        if (this.copiaNitidez.width !== nw || this.copiaNitidez.height !== nh) {
            this.copiaNitidez.width = nw;
            this.copiaNitidez.height = nh;
        }
        this.ctxNitidez.drawImage(fonte, m.x, m.y, m.w, m.h, 0, 0, nw, nh);
        const cinzaDoc = luminancia(this.ctxNitidez.getImageData(0, 0, nw, nh).data, nw, nh);
        return avaliarDocumento({
            cinza,
            largura: aw,
            altura: ah,
            moldura: { x: m.x * escala, y: m.y * escala, w: m.w * escala, h: m.h * escala },
            nitidez: nitidezDoCinza(cinzaDoc, nw, nh),
            modo: this.modo,
        });
    }

    atualizarMensagem(chave) {
        const texto = chave ? this.textos[chave] || "" : "";
        if (this.mensagem.textContent !== texto) {
            this.mensagem.textContent = texto;
        }
        this.mensagem.classList.toggle("gzcg-mensagem-ok", chave === "pronto");
        this.mensagem.classList.toggle("gzcg-mensagem-vazia", !texto);
    }

    /** "Aproxime o documento da câmera ou use uma câmera de documentos" depois de 4 s borrado. */
    atualizarDica(chave, agora) {
        if (this.modo === "rosto" || chave !== "segure_firme") {
            this.borradoDesde = null;
            this.dica.classList.add("d-none");
            return;
        }
        if (this.borradoDesde === null) {
            this.borradoDesde = agora;
        }
        if (agora - this.borradoDesde >= DICA_WEBCAM_MS) {
            this.dica.textContent = this.textos.dica_webcam;
            this.dica.classList.remove("d-none");
        }
    }

    // ── Captura ──────────────────────────────────────────────────────────

    iniciarContagem() {
        if (this._contagem) {
            this.limparContagem();
            return;
        }
        let resta = TIMER_S;
        this.contagemEl.textContent = String(resta);
        this.contagemEl.classList.remove("d-none");
        this.botaoTimer.textContent = this.textos.cancelar_timer;
        this._contagem = setInterval(() => {
            resta -= 1;
            this.contagemEl.textContent = String(resta);
            if (resta <= 0) {
                this.limparContagem();
                this.capturar();
            }
        }, 1000);
    }

    limparContagem() {
        if (this._contagem) {
            clearInterval(this._contagem);
            this._contagem = null;
        }
        if (this.contagemEl) {
            this.contagemEl.classList.add("d-none");
            this.botaoTimer.textContent = this.textos.timer;
        }
    }

    /**
     * Escolhe a foto (o quadro mais nítido dos últimos ~1 s — de preferência um que estava verde —
     * ou a foto em resolução cheia do `takePhoto`, a mais nítida), desliga a câmera e entrega.
     */
    async capturar(opcoes = {}) {
        if (this.estado !== "camera") {
            return null;
        }
        const v = this.video;
        const largura = v.videoWidth;
        const altura = v.videoHeight;
        if (!largura || !altura) {
            return null;
        }
        this.capturou = true;
        const geracao = this._geracao;
        if (this._ciclo) {
            clearInterval(this._ciclo);
            this._ciclo = null;
        }
        this.limparContagem();
        this.mudarEstado("capturando");
        const verde = Boolean(this.ultimaAvaliacao && this.ultimaAvaliacao.verde);
        // o quadro do instante também concorre
        this.buffer.guardar(v, largura, altura, recorteDoModo(this.modo, largura, altura),
            { ok: verde });
        const faixa = this.stream && this.stream.getVideoTracks()[0];
        const ImageCaptureCtor = "ImageCapture" in this.opcoes ? this.opcoes.ImageCapture
            : window.ImageCapture;
        const escolhida = await escolherFoto({
            modo: this.modo,
            buffer: this.buffer,
            faixa,
            ImageCaptureCtor,
            fonte: v,
            largura,
            altura,
            soOk: Boolean(opcoes.automatica),
        });
        if (this.fechada || geracao !== this._geracao) {
            return null;
        }
        if (!escolhida) {
            this.capturou = false;
            this.mudarEstado("camera");
            this._ciclo = setInterval(() => this.ciclo(), CICLO_MS);
            return null;
        }
        // cópia própria: os canvases do buffer são reaproveitados
        const canvas = criarCanvas(escolhida.canvas.width, escolhida.canvas.height);
        canvas.getContext("2d").drawImage(escolhida.canvas, 0, 0);
        const dataUrl = canvas.toDataURL("image/jpeg", QUALIDADE_JPEG);
        const foto = {
            base64: dataUrl.split(",")[1],
            dataUrl,
            canvas,
            largura: canvas.width,
            altura: canvas.height,
            modo: this.modo,
            origem: escolhida.origem,
            automatica: Boolean(opcoes.automatica),
            mimetype: "image/jpeg",
        };
        this.pararStream();
        this.buffer.limpar();
        this.mudarEstado("parado");
        vibrar();
        if (this.opcoes.aoCapturar) {
            this.opcoes.aoCapturar(foto);
        }
        return foto;
    }
}

