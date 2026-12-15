/** @odoo-module **/
/**
 * Câmera guiada — rosto e olhos no aparelho (2010c, FK1).
 *
 * - **Detector**: MediaPipe Face Landmarker 0.10.35 VENDORIZADO em `gz_clinica/static/lib/mediapipe/`
 *   (Apache 2.0; origem, versão e sha256 no README de lá). Carregado SÓ quando o modo rosto abre
 *   (`import()` dinâmico + o WASM e o modelo pelo próprio Odoo), nunca de CDN, uma vez por página.
 *   Sem o modelo (falhou, sem WASM SIMD), `carregarDetectorRosto` rejeita e a câmera segue sem a
 *   checagem do rosto: avisa e deixa o botão manual.
 * - **Olho aberto** pela razão de aspecto do olho (EAR, Soukupová & Čech 2016) a partir dos pontos
 *   das pálpebras.
 * - **Ponto de injeção para testes** (`definirDetectorDeTeste`): o tour e os testes Hoot dão o
 *   resultado da detecção sem depender do modelo real.
 */
import { LUZ_MIN, LUZ_MUITO_ESCURA, luzDe } from "./analise";

/** Onde moram os arquivos do MediaPipe (servidos pelo Odoo, mesma origem). */
export const BASE_MEDIAPIPE = "/gz_clinica/static/lib/mediapipe";

let detectorDeTeste = null;
let carregando = null;

/**
 * Para testes: um detector `{detectar(fonte, agora) → {faceLandmarks: [[{x, y}...]]}}` usado no
 * lugar do MediaPipe (null volta ao real). Não carrega nada.
 */
export function definirDetectorDeTeste(detector) {
    detectorDeTeste = detector || null;
}

/**
 * O detector de rosto (carregado uma vez por página e reaproveitado).
 * @param {{base?: string, importar?: function}} [opcoes] `importar` só para teste
 * @returns {Promise<{detectar: function, origem: string}>}
 */
export function carregarDetectorRosto(opcoes = {}) {
    if (detectorDeTeste) {
        return Promise.resolve({
            detectar: (fonte, agora) => detectorDeTeste.detectar(fonte, agora),
            origem: "teste",
        });
    }
    if (!carregando) {
        const base = opcoes.base || BASE_MEDIAPIPE;
        const importar = opcoes.importar || ((url) => import(url));
        carregando = (async () => {
            const vision = await importar(`${base}/vision_bundle.mjs`);
            // Fileset montado à mão (o FilesetResolver escolheria a variante sem SIMD, que não
            // vendorizamos): o carregador e o binário daqui.
            const fileset = {
                wasmLoaderPath: `${base}/vision_wasm_internal.js`,
                wasmBinaryPath: `${base}/vision_wasm_internal.wasm`,
            };
            // A saída de erro do WASM vai por padrão para `console.error`, até a linha
            // "INFO: Created TensorFlow Lite XNNPACK delegate for CPU." de toda carga. O
            // `self.Module` é lido (e apagado) pelo vision_bundle ao criar o WASM: INFO vira
            // `console.debug`, o resto `console.warn` — sem "erro" no console por informação.
            const saida = {
                print: (texto) => console.debug("[MediaPipe]", texto),
                printErr: (texto) =>
                    (/^INFO:/.test(String(texto)) ? console.debug : console.warn)("[MediaPipe]",
                        texto),
            };
            self.Module = saida;
            let marcador;
            try {
                marcador = await vision.FaceLandmarker.createFromOptions(fileset, {
                    baseOptions: { modelAssetPath: `${base}/face_landmarker.task`, delegate: "CPU" },
                    runningMode: "VIDEO",
                    numFaces: 1,
                    outputFaceBlendshapes: false,
                    outputFacialTransformationMatrixes: false,
                });
            } finally {
                if (self.Module === saida) {
                    self.Module = undefined;
                }
            }
            let ultimo = 0;
            return {
                // detectForVideo exige carimbo de tempo crescente
                detectar(fonte, agora) {
                    ultimo = Math.max(ultimo + 1, Math.round(agora));
                    return marcador.detectForVideo(fonte, ultimo);
                },
                origem: "mediapipe",
            };
        })();
        // falhou: a próxima abertura tenta de novo
        carregando.catch(() => {
            carregando = null;
        });
    }
    return carregando;
}

// ── Olhos ────────────────────────────────────────────────────────────────────

/**
 * Pontos do Face Landmarker para a EAR, na ordem p1…p6 (canto, pálpebra de cima ×2, canto,
 * pálpebra de baixo ×2). "Esquerdo"/"direito" como no MediaPipe (`FACE_LANDMARKS_LEFT_EYE` /
 * `FACE_LANDMARKS_RIGHT_EYE`): o da pessoa.
 */
export const OLHO_ESQUERDO = [362, 385, 387, 263, 373, 380];
export const OLHO_DIREITO = [33, 160, 158, 133, 153, 144];

/**
 * EAR mínima de olho aberto, no MENOR dos dois olhos. Medido com o Face Landmarker vendorizado em
 * modo VÍDEO (o modo do núcleo, que acompanha o rosto entre quadros — auditoria funcional final da
 * 2010c): aberto ~0,27, de óculos 0,22, fechado 0,12 (no modo de foto parada o fechado dava 0,09; a
 * média dos dois olhos subia o fechado para 0,16 e deixava passar — K-M1, desfeito). 0,17 fica no meio
 * do óculos e do fechado. O botão manual continua.
 */
export const OLHO_ABERTO_MIN = 0.17;

function distancia(a, b) {
    return Math.hypot(a.x - b.x, a.y - b.y);
}

/**
 * Razão de aspecto do olho: (|p2−p6| + |p3−p5|) / (2·|p1−p4|), em pixels (os pontos vêm
 * normalizados de 0 a 1 em cada eixo; `largura`/`altura` desfazem a distorção).
 */
export function razaoAspectoOlho(pontos, indices, largura = 1, altura = 1) {
    const p = indices.map((i) => pontos[i]);
    if (p.some((ponto) => !ponto)) {
        return 0;
    }
    const px = p.map((ponto) => ({ x: ponto.x * largura, y: ponto.y * altura }));
    const horizontal = distancia(px[0], px[3]);
    if (!horizontal) {
        return 0;
    }
    return (distancia(px[1], px[5]) + distancia(px[2], px[4])) / (2 * horizontal);
}

/** A caixa dos pontos do rosto, em px do quadro. */
export function caixaDosPontos(pontos, largura, altura) {
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (const p of pontos) {
        x0 = Math.min(x0, p.x);
        y0 = Math.min(y0, p.y);
        x1 = Math.max(x1, p.x);
        y1 = Math.max(y1, p.y);
    }
    const x = x0 * largura;
    const y = y0 * altura;
    const w = (x1 - x0) * largura;
    const h = (y1 - y0) * altura;
    return { x, y, w, h, cx: x + w / 2, cy: y + h / 2 };
}

// ── Avaliação do rosto ───────────────────────────────────────────────────────

/**
 * Altura do rosto (testa ao queixo, pelos pontos) em relação à altura do oval. Abaixo de 55%, o
 * rosto fica pequeno na foto ("aproxime"); acima de 92%, a testa ou o queixo saem do oval ("afaste").
 */
export const ROSTO_ALTURA_MIN = 0.55;
export const ROSTO_ALTURA_MAX = 0.92;
/** Quanto o centro do rosto pode fugir do centro do oval (fração da largura/altura do oval). */
export const ROSTO_CENTRO_TOL = 0.18;
/**
 * Quanto o centro do rosto pode andar entre duas análises (fração da altura do rosto) e ainda
 * contar como parado: acima, a foto sai tremida ("segure firme").
 */
export const TREMOR_MAX = 0.04;

/**
 * As checagens do rosto, na ordem em que a pessoa deve corrigir.
 * @param {{resultado: {faceLandmarks?: Array}, largura: number, altura: number,
 *          moldura: {x,y,w,h}, cinza?: Float32Array, cinzaLargura?: number,
 *          cinzaAltura?: number, anterior?: {cx: number, cy: number, h: number}|null}} p
 *   largura/altura e moldura em px do vídeo; `cinza` = quadro de análise (escala menor)
 * @returns {{chave: string, verde: boolean, caixa: object|null, medidas: object}}
 */
export function avaliarRosto(p) {
    const medidas = {};
    const escala = p.cinza ? p.cinzaLargura / p.largura : 0;
    if (p.cinza) {
        medidas.luzGeral = luzDe(p.cinza, p.cinzaLargura, p.cinzaAltura).media;
        if (medidas.luzGeral < LUZ_MUITO_ESCURA) {
            return { chave: "mais_luz", verde: false, caixa: null, medidas };
        }
    }
    const rostos = (p.resultado && p.resultado.faceLandmarks) || [];
    if (!rostos.length || !rostos[0] || !rostos[0].length) {
        return { chave: "olhe", verde: false, caixa: null, medidas };
    }
    const pontos = rostos[0];
    const caixa = caixaDosPontos(pontos, p.largura, p.altura);
    const m = p.moldura;
    medidas.altura = caixa.h / m.h;
    if (medidas.altura < ROSTO_ALTURA_MIN) {
        return { chave: "aproxime_rosto", verde: false, caixa, medidas };
    }
    if (medidas.altura > ROSTO_ALTURA_MAX) {
        return { chave: "afaste_rosto", verde: false, caixa, medidas };
    }
    const dx = Math.abs(caixa.cx - (m.x + m.w / 2)) / m.w;
    const dy = Math.abs(caixa.cy - (m.y + m.h / 2)) / m.h;
    if (dx > ROSTO_CENTRO_TOL || dy > ROSTO_CENTRO_TOL) {
        return { chave: "centralize_rosto", verde: false, caixa, medidas };
    }
    // O MENOR dos dois olhos (no vídeo, a média deixava o olho fechado passar — K-M1).
    medidas.olhos = Math.min(
        razaoAspectoOlho(pontos, OLHO_ESQUERDO, p.largura, p.altura),
        razaoAspectoOlho(pontos, OLHO_DIREITO, p.largura, p.altura)
    );
    if (medidas.olhos < OLHO_ABERTO_MIN) {
        return { chave: "abra_olhos", verde: false, caixa, medidas };
    }
    if (p.cinza) {
        const regiao = { x: caixa.x * escala, y: caixa.y * escala, w: caixa.w * escala,
            h: caixa.h * escala };
        medidas.luz = luzDe(p.cinza, p.cinzaLargura, p.cinzaAltura, regiao).media;
        if (medidas.luz < LUZ_MIN) {
            return { chave: "mais_luz", verde: false, caixa, medidas };
        }
    }
    if (p.anterior) {
        medidas.tremor = Math.hypot(caixa.cx - p.anterior.cx, caixa.cy - p.anterior.cy) / caixa.h;
        if (medidas.tremor > TREMOR_MAX) {
            return { chave: "tremor_rosto", verde: false, caixa, medidas };
        }
    }
    return { chave: "pronto", verde: true, caixa, medidas };
}
