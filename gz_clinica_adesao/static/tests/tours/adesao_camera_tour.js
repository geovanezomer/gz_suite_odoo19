/**
 * Tours da câmera guiada no site (2010c, FK2), com a câmera simulada do `gz_clinica`
 * (`canvas.captureStream()` no lugar de `getUserMedia`, `enumerateDevices` com duas câmeras):
 *
 * - `gz_adesao_camera_site` — o autoatendimento, tela das fotos (FM2, 2110a: depois de assinar; o
 *   Python prepara a sessão com o pedido enviado e a selfie ligada na unidade): conta de luz no modo fatura (moldura A4, captura automática, prévia
 *   sem espelho); o tipo RG escolhido LOGO depois da conta (J3-B2: as gravações parciais saem uma
 *   por vez — cada uma demora 400 ms aqui); frente do RG no modo documento ("Encaixe a frente do
 *   RG", "Segure firme" com o borrado, troca para a câmera USB, captura automática com o nítido);
 *   verso com a câmera lembrada; selfie no oval com a detecção injetada ("Abra os olhos" → captura
 *   automática, 1080 px sem espelho); nada de pedido para fora; segue para os dependentes.
 * - `gz_adesao_camera_documentos` — a página de documentos por link: o `<input>` sem `capture`
 *   (só "Enviar arquivo"), a câmera guiada põe a foto no próprio `<input>` e o "Enviar" de sempre
 *   manda (o servidor valida como antes).
 * Zero erro de console (o runner do Odoo falharia). O Python confere os arquivos gravados.
 */
import { registry } from "@web/core/registry";

import { definirDetectorDeTeste } from "@gz_clinica/js/camera_guiada/rosto";
import { chaveCamera } from "@gz_clinica/js/camera_guiada/camera";
import {
    corEm,
    criarCena,
    imagemDe,
    mediaDevicesSimulado,
    pontosDoRosto,
} from "@gz_clinica/../tests/helpers/camera_simulada";

/** Quanto cada gravação parcial demora aqui (ms): deixa a corrida do J3-B2 acontecer sempre. */
const ATRASO_PARCIAL_MS = 400;

const cenario = {};

function instalarCamera() {
    cenario.inicio = performance.now();
    cenario.cena = criarCena(1280, 720).desenhar("vazio");
    cenario.sim = mediaDevicesSimulado(cenario.cena);
    Object.defineProperty(window.navigator, "mediaDevices", {
        value: cenario.sim.mediaDevices,
        configurable: true,
    });
    window.ImageCapture = undefined;
    for (const modo of ["rosto", "documento", "fatura"]) {
        localStorage.removeItem(chaveCamera(modo));
    }
}

/** Conta as gravações parciais ao mesmo tempo (J3-B2), cada uma atrasada `ATRASO_PARCIAL_MS`. */
function espiarGravacoes() {
    const parciais = { abertas: 0, maximo: 0, total: 0, campos: [] };
    cenario.parciais = parciais;
    const original = window.fetch;
    window.fetch = async function (url, opcoes) {
        if (!String(url).includes("/adesao/api/fotos")) {
            return original.call(this, url, opcoes);
        }
        parciais.abertas += 1;
        parciais.total += 1;
        parciais.maximo = Math.max(parciais.maximo, parciais.abertas);
        parciais.campos.push(Object.keys(JSON.parse(opcoes.body).params.dados).sort().join(","));
        try {
            await new Promise((ok) => setTimeout(ok, ATRASO_PARCIAL_MS));
            return await original.call(this, url, opcoes);
        } finally {
            parciais.abertas -= 1;
        }
    };
}

/** Sem rolagem horizontal na página (celular 390 e computador). */
function semRolagemHorizontal() {
    const largura = document.documentElement.scrollWidth;
    if (largura > window.innerWidth + 1) {
        throw new Error(`rolagem horizontal: ${largura} > ${window.innerWidth}`);
    }
}

/** A foto (miniatura) não está espelhada: vermelho à esquerda, azul à direita. */
async function semEspelho(seletor, xEsq, xDir, y) {
    const img = await imagemDe(document.querySelector(seletor).src);
    const w = img.naturalWidth;
    const h = img.naturalHeight;
    const esq = corEm(img, w * xEsq, h * y);
    const dir = corEm(img, w * xDir, h * y);
    if (esq !== "vermelho" || dir !== "azul") {
        throw new Error(`foto espelhada ou errada: esquerda=${esq}, direita=${dir} (${w}×${h})`);
    }
    return { w, h };
}

function conferirDocumento({ w, h }) {
    if (w < 1600 || Math.abs(w / h - 85.6 / 54) > 0.05) {
        throw new Error(`recorte do documento fora do formato: ${w}×${h}`);
    }
}

/** Nenhum pedido para fora da origem depois que a câmera abriu (nada de CDN, nada a terceiros). */
function nadaParaFora() {
    const fora = performance
        .getEntriesByType("resource")
        .filter((r) => r.startTime >= cenario.inicio)
        .filter((r) => !r.name.startsWith(location.origin) && !r.name.startsWith("data:")
            && !r.name.startsWith("blob:"));
    if (fora.length) {
        throw new Error(`pedido para fora: ${fora.map((r) => r.name).join(", ")}`);
    }
    const mediapipe = performance.getEntriesByType("resource")
        .filter((r) => r.name.includes("/static/lib/mediapipe/"));
    if (mediapipe.length) {
        throw new Error("o MediaPipe carregou com a detecção injetada");
    }
}

function ultimoPedido(indice) {
    const pedido = cenario.sim.pedidos[indice ?? cenario.sim.pedidos.length - 1];
    return pedido && pedido.video;
}

const FOTO = (campo) => `.gz-adesao [data-gz-foto=${campo}]`;
const PREVIA = (campo) => `${FOTO(campo)} .gz-cam-previa:not(.d-none) img.gz-cam-miniatura[src]`;

registry.category("web_tour.tours").add("gz_adesao_camera_site", {
    steps: () => [
        // ── conta de luz: modo fatura ────────────────────────────────────
        {
            content: "a etapa dos documentos: abre a câmera da conta de luz",
            trigger: `${FOTO("foto_conta")} [data-gz-abrir-camera]:contains(Foto da conta de luz)`,
            run() {
                instalarCamera();
                espiarGravacoes();
                const arquivo = document.querySelector(`${FOTO("foto_conta")} [data-gz-arquivo] input`);
                if (!arquivo || arquivo.hasAttribute("capture")
                        || arquivo.accept !== "application/pdf,image/*") {
                    throw new Error("o 'Enviar arquivo' da conta não é só arquivo (foto ou PDF)");
                }
                if (document.querySelector(".gz-adesao input[capture]")) {
                    throw new Error("sobrou <input capture> no autoatendimento");
                }
                this.anchor.click();
            },
        },
        {
            content: "a moldura A4 da conta aparece; vídeo sem espelho; sem rolagem horizontal",
            trigger: `${FOTO("foto_conta")} .gzcg[data-modo=fatura][data-operador=publico][data-estado=camera] rect.gzcg-contorno`,
            run() {
                if (document.querySelector(".gzcg[data-modo=fatura] .gzcg-video.gzcg-espelhado")) {
                    throw new Error("a prévia da conta está espelhada");
                }
                semRolagemHorizontal();
            },
        },
        {
            content: "sem a conta: 'Encaixe a página inteira na moldura'",
            trigger: ".gzcg[data-modo=fatura] .gzcg-mensagem:contains(Encaixe a página inteira na moldura)",
            timeout: 15000,
            run() {
                cenario.cena.desenhar("fatura");
            },
        },
        {
            content: "captura automática da conta; LOGO em seguida, o tipo RG (J3-B2)",
            trigger: PREVIA("foto_conta"),
            timeout: 15000,
            async run() {
                document.querySelector(".gz-adesao [data-gz-tipo-documento] input[value=rg]").click();
                if (document.querySelector(".gzcg")) {
                    throw new Error("a câmera da conta não fechou depois da foto");
                }
                const { w, h } = await semEspelho(PREVIA("foto_conta"), 0.15, 0.85, 0.3);
                if (h < 1600 || Math.abs(w / h - 210 / 297) > 0.03) {
                    throw new Error(`recorte da conta fora do A4: ${w}×${h}`);
                }
            },
        },
        // ── frente do RG: modo documento ─────────────────────────────────
        {
            content: "o RG pede frente e verso: abre a câmera da frente",
            trigger: `${FOTO("foto_documento")}:not(.d-none) [data-gz-abrir-camera]:contains(Foto da frente do RG)`,
            run: "click",
        },
        {
            content: "'Encaixe a frente do RG na moldura'; vídeo sem espelho",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-mensagem:contains(Encaixe a frente do RG na moldura)",
            timeout: 15000,
            run() {
                if (document.querySelector(".gzcg[data-modo=documento] .gzcg-video.gzcg-espelhado")) {
                    throw new Error("a prévia do documento está espelhada");
                }
                semRolagemHorizontal();
            },
        },
        {
            content: "troca para a câmera USB de documentos e mostra o documento borrado",
            trigger: ".gzcg[data-modo=documento] .gzcg-seletor:not(.d-none):enabled",
            run() {
                cenario.cena.desenhar("documento_borrado");
                this.anchor.value = "cam-b";
                this.anchor.dispatchEvent(new Event("change"));
            },
        },
        {
            content: "documento borrado: 'Segure firme'",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-mensagem:contains(Segure firme)",
            timeout: 15000,
            run() {
                const pedido = ultimoPedido();
                if (!pedido.deviceId || pedido.deviceId.exact !== "cam-b") {
                    throw new Error(`a troca não abriu a cam-b: ${JSON.stringify(pedido)}`);
                }
                if (localStorage.getItem(chaveCamera("documento")) !== "cam-b") {
                    throw new Error("a câmera do documento não ficou lembrada");
                }
                cenario.cena.desenhar("documento");
            },
        },
        {
            content: "captura automática com o nítido: frente do RG ≥ 1600 px, sem espelho",
            trigger: PREVIA("foto_documento"),
            timeout: 15000,
            async run() {
                conferirDocumento(await semEspelho(PREVIA("foto_documento"), 0.15, 0.85, 0.4));
            },
        },
        // ── verso do RG: a câmera lembrada ───────────────────────────────
        {
            content: "abre a câmera do verso",
            trigger: `${FOTO("foto_documento_verso")}:not(.d-none) [data-gz-abrir-camera]:contains(Foto do verso do RG)`,
            run() {
                cenario.pedidosAntes = cenario.sim.pedidos.length;
                cenario.cena.desenhar("vazio");
                this.anchor.click();
            },
        },
        {
            content: "'Encaixe o verso do RG na moldura', com a câmera USB lembrada",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-mensagem:contains(Encaixe o verso do RG na moldura)",
            timeout: 15000,
            run() {
                const pedido = ultimoPedido(cenario.pedidosAntes);
                if (!pedido.deviceId || pedido.deviceId.exact !== "cam-b") {
                    throw new Error(`não abriu a câmera lembrada: ${JSON.stringify(pedido)}`);
                }
                cenario.cena.desenhar("documento");
            },
        },
        {
            content: "captura automática do verso",
            trigger: PREVIA("foto_documento_verso"),
            timeout: 15000,
            async run() {
                conferirDocumento(await semEspelho(PREVIA("foto_documento_verso"), 0.15, 0.85, 0.4));
            },
        },
        // ── selfie: modo rosto ───────────────────────────────────────────
        {
            content: "abre a câmera da selfie (detecção injetada, olhos fechados)",
            trigger: `${FOTO("foto_selfie")} [data-gz-abrir-camera]:contains(Selfie)`,
            run() {
                cenario.cena.desenhar("rosto");
                cenario.pontos = pontosDoRosto(1280, 720, { olhosFechados: true });
                definirDetectorDeTeste({ detectar: () => ({ faceLandmarks: [cenario.pontos] }) });
                this.anchor.click();
            },
        },
        {
            content: "o oval, a prévia espelhada (só no rosto) e a frase do público: 'Abra os olhos'",
            trigger: ".gzcg[data-modo=rosto][data-operador=publico][data-detector=teste] .gzcg-mensagem:contains(Abra os olhos)",
            timeout: 15000,
            run() {
                if (!document.querySelector(".gzcg[data-modo=rosto] .gzcg-video.gzcg-espelhado")
                        || !document.querySelector(".gzcg[data-modo=rosto] ellipse.gzcg-contorno")) {
                    throw new Error("sem o oval ou sem a prévia espelhada no rosto");
                }
                semRolagemHorizontal();
                cenario.pontos = pontosDoRosto(1280, 720);
            },
        },
        {
            content: "olhos abertos: captura automática; selfie 1080×1080 sem espelho",
            trigger: PREVIA("foto_selfie"),
            timeout: 15000,
            async run() {
                definirDetectorDeTeste(null);
                const { w, h } = await semEspelho(PREVIA("foto_selfie"), 0.06, 0.94, 0.5);
                if (w !== 1080 || h !== 1080) {
                    throw new Error(`selfie fora de 1080×1080: ${w}×${h}`);
                }
            },
        },
        // ── J3-B2 e o fim da etapa ───────────────────────────────────────
        {
            content: "as gravações parciais saíram uma por vez (J3-B2), e nada foi para fora",
            trigger: `${FOTO("foto_selfie")} [data-gz-abrir-camera]:contains(trocar)`,
            timeout: 20000,
            async run() {
                const p = cenario.parciais;
                for (let i = 0; i < 100 && p.abertas; i++) {
                    await new Promise((ok) => setTimeout(ok, 100));
                }
                const esperado = ["foto_conta", "tipo_documento",
                    "foto_documento,tipo_documento", "foto_documento_verso", "foto_selfie"];
                if (p.maximo !== 1 || p.abertas || JSON.stringify(p.campos) !== JSON.stringify(esperado)) {
                    throw new Error(`gravações parciais ao mesmo tempo: ${JSON.stringify(p)}`);
                }
                nadaParaFora();
                cenario.sim.parar();
            },
        },
        {
            content: "[Enviar agora] (FM2: as fotos depois da assinatura)",
            trigger: ".gz-adesao button.btn-primary:contains(Enviar agora)",
            run: "click",
        },
        {
            content: "a tela final (o servidor aceitou as fotos); nenhuma câmera ficou aberta",
            trigger: ".gz-adesao h4:contains(enviado para aprovação), .gz-adesao h4:contains(Falta só assinar)",
            timeout: 20000,
            run() {
                if (document.querySelector(".gzcg")) {
                    throw new Error("a câmera ficou aberta depois da troca de tela");
                }
            },
        },
    ],
});

const DOC = (campo) => `form.gz-adesao-documentos[data-gz-camera-pronta] [data-gz-campo=${campo}]`;

registry.category("web_tour.tours").add("gz_adesao_camera_documentos", {
    steps: () => [
        {
            content: "a página de documentos: o <input> fica só como 'Enviar arquivo'; escolhe CNH",
            trigger: `${DOC("foto_documento")} [data-gz-abrir-camera]:contains(Tirar a foto com a câmera)`,
            run() {
                instalarCamera();
                for (const campo of ["foto_documento", "foto_documento_verso", "foto_selfie"]) {
                    const entrada = document.querySelector(`${DOC(campo)} input[type=file][name=${campo}]`);
                    if (!entrada || entrada.hasAttribute("capture")) {
                        throw new Error(`o campo ${campo} ainda abre só a câmera do celular`);
                    }
                }
                semRolagemHorizontal();
                document.querySelector("input[name=tipo_documento][value=cnh]").click();
                this.anchor.click();
            },
        },
        {
            content: "'Encaixe a frente da CNH na moldura'",
            trigger: ".gzcg[data-modo=documento][data-operador=publico][data-estado=camera] .gzcg-mensagem:contains(Encaixe a frente da CNH na moldura)",
            timeout: 15000,
            run() {
                semRolagemHorizontal();
                cenario.cena.desenhar("documento");
            },
        },
        {
            content: "captura automática: a foto entra no <input> do formulário",
            trigger: `${DOC("foto_documento")} [data-gz-abrir-camera]:contains(Foto tirada)`,
            timeout: 15000,
            async run() {
                const entrada = document.querySelector(`${DOC("foto_documento")} input[name=foto_documento]`);
                const arquivo = entrada.files[0];
                if (!arquivo || arquivo.type !== "image/jpeg" || !arquivo.size) {
                    throw new Error("a foto da câmera não entrou no formulário");
                }
                conferirDocumento(await semEspelho(`${DOC("foto_documento")} img.gz-cam-miniatura`,
                    0.15, 0.85, 0.4));
            },
        },
        {
            content: "abre a câmera da selfie (detecção injetada)",
            trigger: `${DOC("foto_selfie")} [data-gz-abrir-camera]`,
            run() {
                cenario.cena.desenhar("rosto");
                cenario.pontos = pontosDoRosto(1280, 720);
                definirDetectorDeTeste({ detectar: () => ({ faceLandmarks: [cenario.pontos] }) });
                this.anchor.click();
            },
        },
        {
            content: "selfie no oval, captura automática",
            trigger: `${DOC("foto_selfie")} [data-gz-abrir-camera]:contains(Foto tirada)`,
            timeout: 15000,
            run() {
                definirDetectorDeTeste(null);
                const entrada = document.querySelector(`${DOC("foto_selfie")} input[name=foto_selfie]`);
                if (!entrada.files.length) {
                    throw new Error("a selfie não entrou no formulário");
                }
                nadaParaFora();
                cenario.sim.parar();
            },
        },
        {
            content: "envia pelo formulário de sempre",
            trigger: "form.gz-adesao-documentos button[type=submit]",
            run: "click",
            expectUnloadPage: true,
        },
        {
            content: "o servidor recebeu",
            trigger: "h1:contains(Recebemos os seus documentos)",
            timeout: 20000,
        },
    ],
});
