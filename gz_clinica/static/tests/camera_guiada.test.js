/**
 * Câmera guiada (2010c, FK1): as funções puras (EAR, nitidez, luz, reflexo, moldura, escolha da
 * câmera por modo, "verde por 1 s" com relógio simulado, nada espelhado, recorte) e o núcleo com a
 * câmera simulada (`canvas.captureStream()`; o rosto com o resultado da detecção injetado).
 *
 * Rodam pelo `gz_clinica/tests/test_fk1_camera_guiada.py` (suíte `@gz_clinica/camera_guiada`).
 */
import { afterEach, describe, expect, getFixture, test } from "@odoo/hoot";
import { waitUntil } from "@odoo/hoot-dom";

import {
    LADO_DOC_MAX_PX,
    LADO_DOC_MIN_PX,
    LADO_ROSTO_PX,
    LUZ_MIN,
    NITIDEZ_MIN_DOC,
    PROPORCAO_DOCUMENTO,
    PROPORCAO_FATURA,
    RelogioVerde,
    VERDE_MS,
    avaliarDocumento,
    bordasNaMoldura,
    criarCanvas,
    desenharRecorte,
    espelharPrevia,
    luminancia,
    luzDe,
    modoValido,
    molduraDoModo,
    nitidezDoCinza,
    recorteDoModo,
    recorteNaFoto,
    regiaoDoVideoNaFoto,
} from "@gz_clinica/js/camera_guiada/analise";
import {
    CHAVE_CAMERA_ANTIGA,
    cameraLembrada,
    chaveCamera,
    erroDaCamera,
    lembrarCamera,
    restricoesVideo,
} from "@gz_clinica/js/camera_guiada/camera";
import { TEXTOS, abrirCameraGuiada } from "@gz_clinica/js/camera_guiada/camera_guiada";
import {
    OLHO_ABERTO_MIN,
    OLHO_DIREITO,
    OLHO_ESQUERDO,
    avaliarRosto,
    carregarDetectorRosto,
    definirDetectorDeTeste,
    razaoAspectoOlho,
} from "@gz_clinica/js/camera_guiada/rosto";
import * as fachadaFj2 from "@gz_clinica/js/captura_foto/captura_util";
import {
    corEm,
    criarCena,
    imagemDe,
    mediaDevicesSimulado,
    pontosDoRosto,
} from "@gz_clinica/../tests/helpers/camera_simulada";

describe.current.tags("desktop");

// ── Utilidades ───────────────────────────────────────────────────────────────

/** O quadro de análise (320 px) da cena, como o núcleo mede, e a moldura nele. */
function analisar(cena, modo) {
    const escala = 320 / Math.max(cena.largura, cena.altura);
    const aw = Math.round(cena.largura * escala);
    const ah = Math.round(cena.altura * escala);
    const c = criarCanvas(aw, ah);
    const ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(cena.canvas, 0, 0, aw, ah);
    const cinza = luminancia(ctx.getImageData(0, 0, aw, ah).data, aw, ah);
    const m = molduraDoModo(modo, cena.largura, cena.altura);
    const n = criarCanvas(1, 1);
    const en = 480 / Math.max(m.w, m.h);
    n.width = Math.round(m.w * en);
    n.height = Math.round(m.h * en);
    const nctx = n.getContext("2d", { willReadFrequently: true });
    nctx.drawImage(cena.canvas, m.x, m.y, m.w, m.h, 0, 0, n.width, n.height);
    const nitidez = nitidezDoCinza(luminancia(nctx.getImageData(0, 0, n.width, n.height).data,
        n.width, n.height), n.width, n.height);
    const moldura = { x: m.x * escala, y: m.y * escala, w: m.w * escala, h: m.h * escala };
    return { cinza, largura: aw, altura: ah, moldura, nitidez, modo };
}

function armazenamentoEmMemoria() {
    const memoria = new Map();
    return {
        memoria,
        getItem: (k) => (memoria.has(k) ? memoria.get(k) : null),
        setItem: (k, v) => memoria.set(String(k), String(v)),
        removeItem: (k) => memoria.delete(k),
    };
}

const abertas = [];
afterEach(() => {
    definirDetectorDeTeste(null);
    while (abertas.length) {
        const { camera, sim } = abertas.pop();
        camera.fechar();
        sim.parar();
    }
});

/** Abre o núcleo num elemento da página com a câmera simulada. */
async function abrir(cena, opcoes = {}) {
    const sim = mediaDevicesSimulado(cena, opcoes.simulacao || {});
    const alvo = document.createElement("div");
    alvo.style.width = "800px";
    getFixture().appendChild(alvo);
    const capturas = [];
    const avisos = [];
    const camera = abrirCameraGuiada(alvo, {
        operador: "balcao",
        armazenamento: armazenamentoEmMemoria(),
        ImageCapture: undefined,
        mediaDevices: sim.mediaDevices,
        aoCapturar: (foto) => capturas.push(foto),
        aoAviso: (texto) => avisos.push(texto),
        ...opcoes,
    });
    abertas.push({ camera, sim });
    await waitUntil(() => camera.estado === "camera", { timeout: 5000 });
    return { camera, sim, alvo, capturas, avisos };
}

/** Espera a mensagem do palco conter `texto`. */
function esperarMensagem(alvo, texto) {
    return waitUntil(() => alvo.querySelector(".gzcg-mensagem").textContent.includes(texto), {
        timeout: 5000,
    });
}

// ── Olhos e rosto ────────────────────────────────────────────────────────────

describe("rosto", () => {
    test("EAR: aberto passa do mínimo, fechado não; a proporção do quadro é desfeita", () => {
        const aberto = pontosDoRosto(1280, 720);
        const fechado = pontosDoRosto(1280, 720, { olhosFechados: true });
        const earAberto = razaoAspectoOlho(aberto, OLHO_ESQUERDO, 1280, 720);
        expect(earAberto).toBeCloseTo(0.3, { margin: 0.02 });
        expect(razaoAspectoOlho(aberto, OLHO_DIREITO, 1280, 720)).toBeGreaterThan(OLHO_ABERTO_MIN);
        expect(razaoAspectoOlho(fechado, OLHO_DIREITO, 1280, 720)).toBeLessThan(OLHO_ABERTO_MIN);
        // sem desfazer a proporção (1×1), a mesma pálpebra mede outra coisa
        expect(Math.abs(razaoAspectoOlho(aberto, OLHO_ESQUERDO) - earAberto)).toBeGreaterThan(0.05);
        expect(razaoAspectoOlho([], OLHO_ESQUERDO)).toBe(0);
    });

    test("avaliarRosto: olhe, aproxime, afaste, centralize, olhos, tremor e pronto", () => {
        const L = 1280;
        const A = 720;
        const moldura = molduraDoModo("rosto", L, A);
        const avaliar = (pontos, anterior = null) =>
            avaliarRosto({ resultado: { faceLandmarks: pontos ? [pontos] : [] }, largura: L,
                altura: A, moldura, anterior }).chave;
        expect(avaliar(null)).toBe("olhe");
        expect(avaliar(pontosDoRosto(L, A, { escala: 0.5 }))).toBe("aproxime_rosto");
        expect(avaliar(pontosDoRosto(L, A, { escala: 1.4 }))).toBe("afaste_rosto");
        expect(avaliar(pontosDoRosto(L, A, { dx: 0.3 }))).toBe("centralize_rosto");
        expect(avaliar(pontosDoRosto(L, A, { olhosFechados: true }))).toBe("abra_olhos");
        const certo = avaliarRosto({ resultado: { faceLandmarks: [pontosDoRosto(L, A)] }, largura: L,
            altura: A, moldura });
        expect(certo.chave).toBe("pronto");
        expect(certo.verde).toBe(true);
        // andou 10% da altura do rosto desde a última análise: tremido
        const andou = { ...certo.caixa, cy: certo.caixa.cy + certo.caixa.h * 0.1 };
        expect(avaliar(pontosDoRosto(L, A), andou)).toBe("tremor_rosto");
        expect(avaliar(pontosDoRosto(L, A), certo.caixa)).toBe("pronto");
    });

    test("avaliarRosto: rosto escuro pede mais luz", () => {
        const L = 1280;
        const A = 720;
        const escuro = new Float32Array(320 * 180).fill(LUZ_MIN - 20);
        const r = avaliarRosto({ resultado: { faceLandmarks: [pontosDoRosto(L, A)] }, largura: L,
            altura: A, moldura: molduraDoModo("rosto", L, A), cinza: escuro, cinzaLargura: 320,
            cinzaAltura: 180 });
        expect(r.chave).toBe("mais_luz");
    });

    test("o detector que não carrega rejeita, e a próxima abertura tenta de novo", async () => {
        let tentativas = 0;
        const falha = () => {
            tentativas++;
            return Promise.reject(new Error("sem WASM"));
        };
        await expect(carregarDetectorRosto({ importar: falha })).rejects.toMatch("sem WASM");
        await expect(carregarDetectorRosto({ importar: falha })).rejects.toMatch("sem WASM");
        expect(tentativas).toBe(2);
    });
});

// ── Documento e fatura, sem IA ───────────────────────────────────────────────

describe("documento e fatura", () => {
    test("nitidez: o documento nítido passa do mínimo, o borrado não", () => {
        const cena = criarCena(1280, 720);
        const nitido = analisar(cena.desenhar("documento"), "documento").nitidez;
        const borrado = analisar(cena.desenhar("documento_borrado"), "documento").nitidez;
        expect(nitido).toBeGreaterThan(NITIDEZ_MIN_DOC);
        expect(borrado).toBeLessThan(NITIDEZ_MIN_DOC);
        expect(nitido).toBeGreaterThan(borrado * 10);
    });

    test("bordas: dentro, aproxime, afaste e fora da moldura", () => {
        const cena = criarCena(1280, 720);
        const situacao = (opcoes, tipo = "documento") => {
            const a = analisar(cena.desenhar(tipo, opcoes), "documento");
            return bordasNaMoldura(a.cinza, a.largura, a.altura, a.moldura).situacao;
        };
        expect(situacao({})).toBe("dentro");
        expect(situacao({ escala: 0.88 })).toBe("aproxime");
        expect(situacao({ escala: 1.12 })).toBe("afaste");
        expect(situacao({}, "vazio")).toBe("fora");
        expect(situacao({ escala: 0.7 })).toBe("fora");
    });

    test("avaliarDocumento: luz, encaixe, segure firme, reflexo e pronto (documento e fatura)", () => {
        const cena = criarCena(1280, 720);
        const chave = (tipo, opcoes = {}, modo = "documento") =>
            avaliarDocumento(analisar(cena.desenhar(tipo, opcoes), modo)).chave;
        expect(chave("escuro")).toBe("mais_luz");
        expect(chave("vazio")).toBe("encaixe_documento");
        expect(chave("documento", { escala: 0.88 })).toBe("aproxime_documento");
        expect(chave("documento", { escala: 1.12 })).toBe("afaste_documento");
        expect(chave("documento_borrado")).toBe("segure_firme");
        expect(chave("documento", { reflexo: true })).toBe("reflexo");
        expect(chave("documento")).toBe("pronto");
        expect(chave("fatura", {}, "fatura")).toBe("pronto");
        expect(chave("vazio", {}, "fatura")).toBe("encaixe_fatura");
        // na fatura (papel branco) não há checagem de reflexo
        expect(chave("fatura", { reflexo: true }, "fatura")).toBe("pronto");
    });

    test("luzDe: média e fração estourada", () => {
        const cinza = new Float32Array([0, 100, 255, 255]);
        const luz = luzDe(cinza, 2, 2);
        expect(luz.media).toBe(152.5);
        expect(luz.estourados).toBe(0.5);
        expect(luzDe(cinza, 2, 2, { x: 0, y: 0, w: 1, h: 1 }).media).toBe(0);
    });
});

// ── Molduras, recorte e espelho ──────────────────────────────────────────────

describe("molduras e recorte", () => {
    test("cada modo tem a sua moldura, centralizada e no formato certo", () => {
        const oval = molduraDoModo("rosto", 1280, 720);
        expect(oval.forma).toBe("oval");
        expect(oval.w / oval.h).toBeCloseTo(0.75, { margin: 0.001 });
        const doc = molduraDoModo("documento", 1280, 720);
        expect(doc.forma).toBe("retangulo");
        expect(doc.w / doc.h).toBeCloseTo(PROPORCAO_DOCUMENTO, { margin: 0.001 });
        expect(doc.x + doc.w / 2).toBeCloseTo(640, { margin: 0.01 });
        const fatura = molduraDoModo("fatura", 720, 1280);
        expect(fatura.w / fatura.h).toBeCloseTo(PROPORCAO_FATURA, { margin: 0.001 });
        expect(fatura.h).toBeLessThan(1280);
        expect(modoValido("qualquer")).toBe("rosto");
    });

    test("recorte: rosto 1080 quadrado; documento e fatura de 1600 a 2048 px", () => {
        const rosto = recorteDoModo("rosto", 1920, 1080);
        expect([rosto.sw, rosto.sh, rosto.saidaW, rosto.saidaH]).toEqual([1080, 1080, 1080, 1080]);
        expect(rosto.sx).toBe(420);
        const webcam = recorteDoModo("documento", 1280, 720);
        expect(webcam.saidaW).toBe(LADO_DOC_MIN_PX); // fonte menor: vai a 1600
        expect(webcam.saidaW / webcam.saidaH).toBeCloseTo(webcam.sw / webcam.sh, { margin: 0.01 });
        const quatroK = recorteDoModo("documento", 3840, 2160);
        expect(quatroK.saidaW).toBe(LADO_DOC_MAX_PX); // fonte maior: limita a 2048
        const fatura = recorteDoModo("fatura", 1920, 1080);
        expect(fatura.saidaH).toBe(LADO_DOC_MIN_PX);
        expect(fatura.saidaW).toBeLessThan(fatura.saidaH); // em pé
    });

    test("a foto do takePhoto 4:3 cai na mesma moldura do vídeo 16:9; deitada x em pé: nada", () => {
        const regiao = regiaoDoVideoNaFoto(4000, 3000, 1920, 1080);
        expect(regiao.sw).toBe(4000);
        expect(regiao.sh).toBe(2250);
        expect(regiao.sy).toBe(375);
        const r = recorteNaFoto("documento", 4000, 3000, 1920, 1080);
        const v = recorteDoModo("documento", 1920, 1080);
        expect(r.sx / 4000).toBeCloseTo(v.sx / 1920, { margin: 0.001 });
        expect((r.sy - 375) / 2250).toBeCloseTo(v.sy / 1080, { margin: 0.001 });
        expect(regiaoDoVideoNaFoto(3000, 4000, 1920, 1080)).toBe(null);
    });

    test("nada é gravado espelhado; a prévia ao vivo só espelha no rosto", () => {
        expect(espelharPrevia("rosto")).toBe(true);
        expect(espelharPrevia("documento")).toBe(false);
        expect(espelharPrevia("fatura")).toBe(false);
        const cena = criarCena(1280, 720).desenhar("documento");
        for (const modo of ["rosto", "documento", "fatura"]) {
            const r = recorteDoModo(modo, 1280, 720);
            const saida = desenharRecorte(criarCanvas(1, 1), cena.canvas, r);
            if (modo === "documento") {
                expect(corEm(saida, saida.width * 0.15, saida.height * 0.4)).toBe("vermelho");
                expect(corEm(saida, saida.width * 0.85, saida.height * 0.4)).toBe("azul");
            }
            expect(saida.width).toBe(r.saidaW);
        }
    });
});

// ── Câmera do modo, lembrada ─────────────────────────────────────────────────

describe("câmera por modo", () => {
    test("frontal no rosto, traseira no documento e na fatura; resolução do modo", () => {
        expect(restricoesVideo("rosto", "").video.facingMode).toBe("user");
        expect(restricoesVideo("rosto", "").video.width).toEqual({ ideal: 1920 });
        expect(restricoesVideo("documento", "").video.facingMode).toBe("environment");
        expect(restricoesVideo("fatura", "").video.width).toEqual({ ideal: 3840 });
        expect(restricoesVideo("documento", "cam-b").video.deviceId).toEqual({ exact: "cam-b" });
        expect(restricoesVideo("documento", "cam-b").video.facingMode).toBe(undefined);
    });

    test("lembra por modo; documento e fatura se emprestam; a chave da FJ2 vale no rosto", () => {
        const arm = armazenamentoEmMemoria();
        expect(cameraLembrada(arm, "rosto")).toBe("");
        arm.setItem(CHAVE_CAMERA_ANTIGA, "cam-fj2");
        expect(cameraLembrada(arm, "rosto")).toBe("cam-fj2");
        expect(cameraLembrada(arm, "documento")).toBe("");
        lembrarCamera(arm, "documento", "cam-doc");
        expect(cameraLembrada(arm, "documento")).toBe("cam-doc");
        expect(cameraLembrada(arm, "fatura")).toBe("cam-doc");
        lembrarCamera(arm, "fatura", "cam-fatura");
        expect(cameraLembrada(arm, "fatura")).toBe("cam-fatura");
        expect(cameraLembrada(arm, "documento")).toBe("cam-doc");
        lembrarCamera(arm, "rosto", "cam-rosto");
        expect(arm.getItem(chaveCamera("rosto"))).toBe("cam-rosto");
        lembrarCamera(arm, "rosto", "");
        expect(cameraLembrada(arm, "rosto")).toBe(""); // esquecer apaga a da FJ2 também
        const quebrado = {
            getItem() {
                throw new Error("bloqueado");
            },
            setItem() {
                throw new Error("bloqueado");
            },
        };
        expect(cameraLembrada(quebrado, "rosto")).toBe("");
        expect(lembrarCamera(quebrado, "rosto", "x")).toBe(false);
        expect(cameraLembrada(null, "documento")).toBe("");
    });

    test("a fachada da FJ2 (captura_util) é o núcleo no modo rosto", () => {
        const arm = armazenamentoEmMemoria();
        expect(fachadaFj2.CHAVE_CAMERA).toBe(CHAVE_CAMERA_ANTIGA);
        expect(fachadaFj2.LADO_PX).toBe(LADO_ROSTO_PX);
        expect(fachadaFj2.restricoesVideo("")).toEqual(restricoesVideo("rosto", ""));
        expect(fachadaFj2.lembrarCamera(arm, "cam-x")).toBe(true);
        expect(cameraLembrada(arm, "rosto")).toBe("cam-x");
        expect(fachadaFj2.cameraLembrada(arm)).toBe("cam-x");
        expect(cameraLembrada(arm, "documento")).toBe("");
        expect(typeof fachadaFj2.escolherFoto).toBe("function");
        expect(typeof fachadaFj2.BufferQuadros).toBe("function");
    });

    test("os erros em palavras, conforme quem opera", () => {
        expect(erroDaCamera({ name: "NotAllowedError" }, "balcao").titulo).toBe(
            "Permissão de câmera negada"
        );
        expect(erroDaCamera({ name: "NotReadableError" }, "balcao").titulo).toBe("Câmera ocupada");
        expect(erroDaCamera("https", "balcao").dica).toInclude("https://");
        expect(erroDaCamera("https", "publico").dica).toInclude("Enviar arquivo");
        expect(erroDaCamera({ name: "Esquisito", message: "x" }, "publico").codigo).toBe("outro");
    });
});

// ── Verde por 1 s ────────────────────────────────────────────────────────────

describe("captura automática", () => {
    test("só depois de 1 s seguido de verde (relógio simulado)", () => {
        const relogio = new RelogioVerde();
        expect(VERDE_MS).toBe(1000);
        expect(relogio.atualizar(true, 0)).toBe(false);
        expect(relogio.atualizar(true, 999)).toBe(false);
        expect(relogio.progresso(500)).toBe(0.5);
        expect(relogio.atualizar(true, 1000)).toBe(true);
        // um vermelho zera
        expect(relogio.atualizar(false, 1100)).toBe(false);
        expect(relogio.atualizar(true, 1200)).toBe(false);
        expect(relogio.atualizar(true, 2150)).toBe(false);
        expect(relogio.atualizar(true, 2200)).toBe(true);
    });
});

// ── O núcleo com a câmera simulada ───────────────────────────────────────────

describe("núcleo ao vivo", () => {
    test("documento: borrado pede 'Segure firme'; nítido captura sozinho, sem espelho", async () => {
        const cena = criarCena(1280, 720).desenhar("documento_borrado");
        const { camera, alvo, capturas, sim } = await abrir(cena, { modo: "documento" });
        expect(alvo.querySelector(".gzcg-video").classList.contains("gzcg-espelhado")).toBe(false);
        expect(alvo.querySelectorAll(".gzcg-moldura rect.gzcg-contorno").length).toBe(1);
        expect(sim.pedidos[0].video.facingMode).toBe("environment");
        await esperarMensagem(alvo, "Segure firme");
        await new Promise((ok) => setTimeout(ok, 1300));
        expect(capturas.length).toBe(0); // borrado nunca fica verde
        cena.desenhar("documento");
        await waitUntil(() => capturas.length, { timeout: 5000 });
        const foto = capturas[0];
        expect(foto.automatica).toBe(true);
        expect(foto.largura).toBe(LADO_DOC_MIN_PX);
        expect(foto.largura / foto.altura).toBeCloseTo(PROPORCAO_DOCUMENTO, { margin: 0.02 });
        const img = await imagemDe(foto.dataUrl);
        expect(corEm(img, img.naturalWidth * 0.15, img.naturalHeight * 0.4)).toBe("vermelho");
        expect(corEm(img, img.naturalWidth * 0.85, img.naturalHeight * 0.4)).toBe("azul");
        expect(camera.estado).toBe("parado");
        expect(camera.stream).toBe(null); // a câmera desligou
    });

    test("documento borrado por 4 s: a dica da câmera de documentos", async () => {
        const cena = criarCena(1280, 720).desenhar("documento_borrado");
        let relogio = 0;
        const { camera, alvo } = await abrir(cena, { modo: "documento", agora: () => relogio });
        await esperarMensagem(alvo, "Segure firme");
        expect(alvo.querySelector(".gzcg-dica").classList.contains("d-none")).toBe(true);
        relogio = 5000;
        await waitUntil(() => !alvo.querySelector(".gzcg-dica").classList.contains("d-none"), {
            timeout: 3000,
        });
        expect(alvo.querySelector(".gzcg-dica").textContent).toBe(TEXTOS.balcao.dica_webcam);
        expect(camera.estado).toBe("camera");
    });

    test("rosto: prévia espelhada, mensagens do balcão e captura automática sem espelho", async () => {
        const cena = criarCena(1280, 720).desenhar("rosto");
        let pontos = pontosDoRosto(1280, 720, { olhosFechados: true });
        const { alvo, capturas, sim } = await abrir(cena, {
            modo: "rosto",
            detector: { detectar: () => ({ faceLandmarks: [pontos] }) },
        });
        expect(alvo.querySelector(".gzcg").dataset.detector).toBe("teste");
        expect(alvo.querySelector(".gzcg-video").classList.contains("gzcg-espelhado")).toBe(true);
        expect(alvo.querySelectorAll(".gzcg-moldura ellipse.gzcg-contorno").length).toBe(1);
        expect(sim.pedidos[0].video.facingMode).toBe("user");
        await esperarMensagem(alvo, "O paciente está de olhos fechados");
        pontos = pontosDoRosto(1280, 720, { escala: 0.5 });
        await esperarMensagem(alvo, "Peça ao paciente para se aproximar");
        expect(capturas.length).toBe(0);
        pontos = pontosDoRosto(1280, 720);
        await waitUntil(() => capturas.length, { timeout: 5000 });
        const foto = capturas[0];
        expect([foto.largura, foto.altura]).toEqual([LADO_ROSTO_PX, LADO_ROSTO_PX]);
        const img = await imagemDe(foto.dataUrl);
        expect(corEm(img, 60, 540)).toBe("vermelho");
        expect(corEm(img, 1020, 540)).toBe("azul");
    });

    test("rosto, autoatendimento: as frases do público", async () => {
        const cena = criarCena(1280, 720).desenhar("rosto");
        const { alvo } = await abrir(cena, {
            modo: "rosto",
            operador: "publico",
            detector: { detectar: () => ({ faceLandmarks: [] }) },
        });
        await esperarMensagem(alvo, "Olhe para a câmera");
        expect(alvo.querySelector(".gzcg").dataset.operador).toBe("publico");
    });

    test("sem o detector: avisa e fica só o botão manual", async () => {
        const cena = criarCena(1280, 720).desenhar("rosto");
        const { alvo, capturas, camera } = await abrir(cena, {
            modo: "rosto",
            detector: {
                detectar() {
                    throw new Error("WASM caiu");
                },
            },
        });
        await esperarMensagem(alvo, "não carregou");
        expect(alvo.querySelector(".gzcg").dataset.detector).toBe("indisponivel");
        await new Promise((ok) => setTimeout(ok, 1300));
        expect(capturas.length).toBe(0);
        alvo.querySelector(".gzcg-tirar").click();
        await waitUntil(() => capturas.length, { timeout: 5000 });
        expect(capturas[0].automatica).toBe(false);
        expect(camera.estado).toBe("parado");
    });

    test("documento não carrega o detector de rosto (lazy)", async () => {
        const cena = criarCena(1280, 720).desenhar("vazio");
        const { alvo } = await abrir(cena, { modo: "documento" });
        expect(alvo.querySelector(".gzcg").dataset.detector).toBe("nao_usado");
        await esperarMensagem(alvo, "Encaixe o documento na moldura");
    });

    test("memória por modo: abre a lembrada, a troca fica lembrada só para o modo", async () => {
        const arm = armazenamentoEmMemoria();
        lembrarCamera(arm, "documento", "cam-b");
        const cena = criarCena(1280, 720).desenhar("vazio");
        const { camera, alvo, sim } = await abrir(cena, { modo: "documento", armazenamento: arm });
        expect(sim.pedidos[0].video.deviceId).toEqual({ exact: "cam-b" });
        expect(sim.pedidos[0].video.width).toEqual({ ideal: 3840 });
        const seletor = alvo.querySelector(".gzcg-seletor");
        expect(seletor.classList.contains("d-none")).toBe(false);
        expect(seletor.value).toBe("cam-b");
        await camera.trocarCamera("cam-a");
        expect(cameraLembrada(arm, "documento")).toBe("cam-a");
        expect(arm.getItem(chaveCamera("rosto"))).toBe(null);
        expect(sim.pedidos.at(-1).video.deviceId).toEqual({ exact: "cam-a" });
    });

    test("a câmera lembrada sumiu: avisa, esquece e abre a do modo", async () => {
        const arm = armazenamentoEmMemoria();
        lembrarCamera(arm, "documento", "cam-velha");
        const cena = criarCena(1280, 720).desenhar("vazio");
        const { sim, avisos, camera } = await abrir(cena, {
            modo: "documento",
            armazenamento: arm,
            simulacao: { sumir: ["cam-velha"] },
        });
        expect(sim.pedidos.length).toBe(2);
        expect(sim.pedidos[1].video.facingMode).toBe("environment");
        expect(avisos[0]).toInclude("não foi encontrada");
        expect(cameraLembrada(arm, "documento")).toBe("");
        expect(camera.cameras.map((c) => c.id)).toEqual(["cam-a", "cam-b"]);
    });

    test("sem permissão: a mensagem e o 'Tentar novamente'", async () => {
        const erros = [];
        const alvo = document.createElement("div");
        getFixture().appendChild(alvo);
        const camera = abrirCameraGuiada(alvo, {
            modo: "documento",
            armazenamento: null,
            mediaDevices: {
                async getUserMedia() {
                    const e = new Error("negado");
                    e.name = "NotAllowedError";
                    throw e;
                },
                async enumerateDevices() {
                    return [];
                },
            },
            aoErro: (e) => erros.push(e),
        });
        await waitUntil(() => camera.estado === "erro", { timeout: 3000 });
        expect(erros[0].titulo).toBe("Permissão de câmera negada");
        expect(alvo.querySelector(".gzcg-painel-titulo").textContent).toBe("Permissão de câmera negada");
        expect(alvo.querySelector(".gzcg-tentar").classList.contains("d-none")).toBe(false);
        camera.fechar();
        expect(alvo.children.length).toBe(0);
    });
});
