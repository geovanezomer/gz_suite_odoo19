/**
 * Tour da câmera guiada no backend (2010c, FK1), com a câmera simulada (`canvas.captureStream()`
 * no lugar de `getUserMedia`/`enumerateDevices`, duas câmeras):
 *
 * 1. documento borrado → "Segure firme"; a troca para a "Câmera USB de documentos"; documento
 *    nítido → captura automática; prévia não espelhada; arquivo gravado (paciente B);
 * 2. segunda abertura do documento: a câmera lembrada (a USB) e o MediaPipe ainda não carregado;
 * 3. rosto com o MediaPipe vendorizado de verdade (carregado só agora, sem CDN);
 * 4. rosto com o resultado da detecção injetado → captura automática, prévia não espelhada,
 *    arquivo gravado (paciente A).
 * O Python (`tests/test_fk1_camera_guiada.py`) prepara os pacientes, roda o tour (zero erro de
 * console) e confere os arquivos gravados.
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

const PACIENTE_ROSTO = "Tour Câmera Guiada Rosto";
const PACIENTE_DOCUMENTO = "Tour Câmera Guiada Documento";

const cenario = {};

function servicos() {
    return odoo.__WOWL_DEBUG__.root.env.services;
}

async function idDoPaciente(nome) {
    const ids = await servicos().orm.search("res.partner", [["name", "=", nome]]);
    if (ids.length !== 1) {
        throw new Error(`paciente do tour não encontrado: ${nome}`);
    }
    return ids[0];
}

function mediapipeCarregado() {
    return performance
        .getEntriesByType("resource")
        .filter((r) => r.name.includes("/gz_clinica/static/lib/mediapipe/"))
        .map((r) => r.name.split("/").pop());
}

async function abrirDocumento() {
    const id = await idDoPaciente(PACIENTE_DOCUMENTO);
    await servicos().action.doAction({
        type: "ir.actions.client",
        tag: "gz_clinica.captura_foto",
        target: "new",
        name: "Capturar documento",
        params: { res_model: "res.partner", res_id: id, field: "image_1920", modo: "documento" },
        context: { dialog_size: "large", footer: false },
    });
}

async function abrirRosto() {
    const id = await idDoPaciente(PACIENTE_ROSTO);
    // a ação de verdade do botão "Capturar foto" do paciente
    const acao = await servicos().orm.call("res.partner", "action_capturar_foto_camera", [[id]]);
    await servicos().action.doAction(acao);
}

/** A prévia (o arquivo que será gravado) não está espelhada: vermelho à esquerda, azul à direita. */
async function conferirPreviaSemEspelho(xEsq, xDir, y) {
    const img = await imagemDe(document.querySelector(".gzcf-previa").src);
    const w = img.naturalWidth;
    const h = img.naturalHeight;
    const esq = corEm(img, w * xEsq, h * y);
    const dir = corEm(img, w * xDir, h * y);
    if (esq !== "vermelho" || dir !== "azul") {
        throw new Error(`prévia espelhada ou errada: esquerda=${esq}, direita=${dir} (${w}×${h})`);
    }
    return { w, h };
}

registry.category("web_tour.tours").add("gz_clinica_camera_guiada", {
    steps: () => [
        {
            content: "câmera simulada (duas câmeras) e nada do MediaPipe carregado",
            trigger: ".o_main_navbar",
            run() {
                cenario.cena = criarCena(1280, 720).desenhar("documento_borrado");
                cenario.sim = mediaDevicesSimulado(cenario.cena);
                Object.defineProperty(window.navigator, "mediaDevices", {
                    value: cenario.sim.mediaDevices,
                    configurable: true,
                });
                window.ImageCapture = undefined;
                localStorage.removeItem(chaveCamera("documento"));
                localStorage.removeItem(chaveCamera("fatura"));
                localStorage.removeItem(chaveCamera("rosto"));
                if (mediapipeCarregado().length) {
                    throw new Error("o MediaPipe carregou antes do modo rosto");
                }
            },
        },
        // ── 1. documento ──────────────────────────────────────────────────
        {
            content: "abre a câmera guiada no modo documento",
            trigger: ".o_main_navbar",
            run: abrirDocumento,
        },
        {
            content: "a moldura do documento aparece, e a prévia ao vivo não é espelhada",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-moldura rect.gzcg-contorno",
        },
        {
            content: "vídeo do documento sem espelho",
            trigger: ".gzcg[data-modo=documento] .gzcg-video:not(.gzcg-espelhado)",
        },
        {
            content: "troca para a câmera USB de documentos",
            trigger: ".gzcg-seletor:not(.d-none):enabled",
            run() {
                this.anchor.value = "cam-b";
                this.anchor.dispatchEvent(new Event("change"));
            },
        },
        {
            content: "documento borrado: 'Segure firme'",
            trigger: ".gzcg[data-estado=camera] .gzcg-mensagem:contains(Segure firme)",
            timeout: 15000,
        },
        {
            content: "a troca ficou lembrada para o documento; agora o documento nítido",
            trigger: ".gzcg[data-checagem=segure_firme]",
            run() {
                const pedido = cenario.sim.pedidos.at(-1).video;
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
            content: "captura automática com o nítido: a prévia aparece sozinha",
            trigger: ".gzcf-previa",
            timeout: 15000,
            async run() {
                const { w, h } = await conferirPreviaSemEspelho(0.15, 0.85, 0.4);
                if (w < 1600 || Math.abs(w / h - 85.6 / 54) > 0.05) {
                    throw new Error(`recorte do documento fora do formato: ${w}×${h}`);
                }
            },
        },
        {
            content: "salva o documento",
            trigger: ".gzcf-salvar:enabled",
            run: "click",
        },
        {
            content: "a janela fechou",
            trigger: "body:not(:has(.gzcf-wrap))",
        },
        // ── 2. segunda abertura: a câmera lembrada ────────────────────────
        {
            content: "abre o documento de novo",
            trigger: ".o_main_navbar",
            run() {
                cenario.pedidosAntes = cenario.sim.pedidos.length;
                cenario.cena.desenhar("vazio");
                return abrirDocumento();
            },
        },
        {
            content: "abriu a câmera lembrada (USB), sem perguntar",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-seletor",
            run() {
                const pedido = cenario.sim.pedidos[cenario.pedidosAntes].video;
                if (!pedido.deviceId || pedido.deviceId.exact !== "cam-b") {
                    throw new Error(`não abriu a câmera lembrada: ${JSON.stringify(pedido)}`);
                }
                if (this.anchor.value !== "cam-b") {
                    throw new Error(`o seletor mostra ${this.anchor.value}`);
                }
                if (localStorage.getItem(chaveCamera("rosto"))) {
                    throw new Error("a câmera do documento vazou para o rosto");
                }
                if (mediapipeCarregado().length) {
                    throw new Error("o MediaPipe carregou no modo documento");
                }
            },
        },
        {
            content: "fecha sem salvar",
            trigger: ".gzcf-cancelar",
            run: "click",
        },
        {
            content: "a janela fechou",
            trigger: "body:not(:has(.gzcf-wrap))",
        },
        // ── 3. rosto com o MediaPipe vendorizado de verdade ───────────────
        {
            content: "abre o rosto pelo botão do paciente (o MediaPipe carrega agora)",
            trigger: ".o_main_navbar",
            run() {
                cenario.cena.desenhar("rosto");
                return abrirRosto();
            },
        },
        {
            content: "o detector de verdade carregou (do próprio Odoo) e a prévia do rosto é espelhada",
            trigger: ".gzcg[data-modo=rosto][data-detector=pronto] .gzcg-video.gzcg-espelhado",
            timeout: 45000,
            run() {
                const carregados = mediapipeCarregado();
                for (const arquivo of ["vision_bundle.mjs", "vision_wasm_internal.js",
                    "vision_wasm_internal.wasm", "face_landmarker.task"]) {
                    if (!carregados.includes(arquivo)) {
                        throw new Error(`não carregou ${arquivo}: ${carregados.join(", ")}`);
                    }
                }
                const fora = performance
                    .getEntriesByType("resource")
                    .filter((r) => !r.name.startsWith(location.origin) && !r.name.startsWith("data:")
                        && !r.name.startsWith("blob:"));
                if (fora.length) {
                    throw new Error(`pedido para fora: ${fora.map((r) => r.name).join(", ")}`);
                }
            },
        },
        {
            content: "o oval aparece e há uma mensagem para o balcão",
            trigger: ".gzcg[data-modo=rosto] .gzcg-moldura ellipse.gzcg-contorno",
        },
        {
            content: "fecha",
            trigger: ".gzcf-cancelar",
            run: "click",
        },
        {
            content: "a janela fechou",
            trigger: "body:not(:has(.gzcf-wrap))",
        },
        // ── 4. rosto com a detecção injetada: captura automática ──────────
        {
            content: "abre o rosto com o resultado da detecção injetado (olhos fechados)",
            trigger: ".o_main_navbar",
            run() {
                cenario.pontos = pontosDoRosto(1280, 720, { olhosFechados: true });
                definirDetectorDeTeste({ detectar: () => ({ faceLandmarks: [cenario.pontos] }) });
                return abrirRosto();
            },
        },
        {
            content: "'O paciente está de olhos fechados'",
            trigger: ".gzcg[data-detector=teste] .gzcg-mensagem:contains(O paciente está de olhos fechados)",
            timeout: 15000,
            run() {
                cenario.pontos = pontosDoRosto(1280, 720);
            },
        },
        {
            content: "olhos abertos, rosto no oval: captura automática; a prévia não é espelhada",
            trigger: ".gzcf-previa",
            timeout: 15000,
            async run() {
                const { w, h } = await conferirPreviaSemEspelho(0.06, 0.94, 0.5);
                if (w !== 1080 || h !== 1080) {
                    throw new Error(`rosto fora de 1080×1080: ${w}×${h}`);
                }
            },
        },
        {
            content: "salva no cadastro",
            trigger: ".gzcf-salvar:enabled",
            run: "click",
        },
        {
            content: "a janela fechou e a foto foi salva",
            trigger: ".o_notification:contains(Foto salva no cadastro)",
            run() {
                definirDetectorDeTeste(null);
                cenario.sim.parar();
            },
        },
        {
            content: "fim",
            trigger: "body:not(:has(.gzcf-wrap))",
        },
    ],
});
