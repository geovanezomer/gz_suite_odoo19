/** @odoo-module **/
/**
 * Câmera guiada — câmera, memória da câmera por modo, erros, buffer de quadros e a foto em
 * resolução cheia (2010c, FK1; evolução do `captura_util.js` da FJ2).
 *
 * JS puro (nada do Odoo). Tudo no aparelho.
 */
import {
    LADO_ROSTO_PX,
    criarCanvas,
    desenharRecorte,
    maisNitido,
    modoValido,
    nitidezDaFonte,
    recorteDoModo,
    recorteNaFoto,
} from "./analise";

// ── Resolução e câmera do modo ───────────────────────────────────────────────

/**
 * Resolução pedida no rosto: Full HD. O quadrado de 1080 px sai inteiro dela; mais que isso só
 * pesa a análise ao vivo. É "ideal" (não "exact"): a câmera que não chega lá entrega a maior que
 * tiver, sem erro.
 */
export const RESOLUCAO_ROSTO = { width: { ideal: 1920 }, height: { ideal: 1080 } };
/**
 * Resolução pedida no documento e na fatura: 4K ideal, para o recorte da moldura passar de 1600 px
 * com folga (webcam Full HD ainda dá ~1650 px no documento). "ideal": sem 4K, vem a maior que houver.
 */
export const RESOLUCAO_DOCUMENTO = { width: { ideal: 3840 }, height: { ideal: 2160 } };
/** Câmera padrão do modo no celular: a frontal no rosto, a traseira no documento e na fatura. */
export const CAMERA_DO_MODO = { rosto: "user", documento: "environment", fatura: "environment" };

/**
 * As restrições do `getUserMedia`: a câmera escolhida (pelo id) ou a do modo (frontal/traseira),
 * sempre pedindo a resolução do modo.
 */
export function restricoesVideo(modo, deviceId) {
    const m = modoValido(modo);
    const resolucao = m === "rosto" ? RESOLUCAO_ROSTO : RESOLUCAO_DOCUMENTO;
    const video = deviceId
        ? { deviceId: { exact: deviceId }, ...resolucao }
        : { facingMode: CAMERA_DO_MODO[m], ...resolucao };
    return { audio: false, video };
}

// ── Memória da câmera (por modo) ─────────────────────────────────────────────

/** A chave antiga (FJ2, uma câmera só): vale como a do rosto enquanto ele não tem a própria. */
export const CHAVE_CAMERA_ANTIGA = "gz_clinica.captura_foto.camera";
/** Prefixo da câmera lembrada de cada modo (rosto e documento podem usar câmeras diferentes). */
export const PREFIXO_CHAVE_CAMERA = "gz_clinica.camera_guiada.camera.";

export function chaveCamera(modo) {
    return PREFIXO_CHAVE_CAMERA + modoValido(modo);
}

/** O `localStorage` do navegador, ou null (bloqueado, aba anônima, prévia). Nunca levanta erro. */
export function armazenamentoPadrao() {
    try {
        return window.localStorage || null;
    } catch {
        return null;
    }
}

function ler(armazenamento, chave) {
    try {
        return (armazenamento && armazenamento.getItem(chave)) || "";
    } catch {
        return "";
    }
}

/**
 * A câmera lembrada para o modo ("" sem nenhuma, ou sem armazenamento). Sem a do modo: no rosto,
 * a da FJ2; no documento, a da fatura, e vice-versa (a câmera de documentos do balcão serve às duas).
 */
export function cameraLembrada(armazenamento, modo) {
    const m = modoValido(modo);
    const propria = ler(armazenamento, chaveCamera(m));
    if (propria) {
        return propria;
    }
    if (m === "rosto") {
        return ler(armazenamento, CHAVE_CAMERA_ANTIGA);
    }
    return ler(armazenamento, chaveCamera(m === "documento" ? "fatura" : "documento"));
}

/**
 * Lembra (ou, com "", esquece) a câmera do modo. Esquecer o rosto apaga também a chave da FJ2
 * (senão ela voltaria). Nunca levanta erro; devolve se gravou.
 */
export function lembrarCamera(armazenamento, modo, deviceId) {
    const m = modoValido(modo);
    try {
        if (!armazenamento) {
            return false;
        }
        if (deviceId) {
            armazenamento.setItem(chaveCamera(m), deviceId);
        } else {
            armazenamento.removeItem(chaveCamera(m));
            if (m === "rosto") {
                armazenamento.removeItem(CHAVE_CAMERA_ANTIGA);
            }
        }
        return true;
    } catch {
        return false;
    }
}

/** Erros do `getUserMedia` com o id exato que dizem "essa câmera não está mais aqui". */
export const ERROS_CAMERA_SUMIU = ["OverconstrainedError", "NotFoundError", "DevicesNotFoundError"];

// ── Erros da câmera, em palavras ─────────────────────────────────────────────

const ERROS = {
    balcao: {
        https: ["Conexão não segura",
            "Os navegadores só liberam a câmera em HTTPS ou em localhost. "
            + "Acesse o Odoo por https:// para usar a captura de foto."],
        sem_suporte: ["Câmera indisponível neste navegador",
            "Use uma versão atualizada do Chrome, Edge ou Firefox."],
        NotAllowedError: ["Permissão de câmera negada",
            "Clique no cadeado na barra de endereço, libere o acesso à câmera para este site e "
            + "tente novamente."],
        PermissionDeniedError: ["Permissão de câmera negada",
            "Libere o acesso à câmera nas configurações do navegador."],
        NotFoundError: ["Nenhuma câmera encontrada",
            "Conecte uma webcam ao computador ou use o envio de arquivo."],
        NotReadableError: ["Câmera ocupada",
            "Outro programa está usando a câmera (Teams, Meet, Zoom…). Feche-o e tente novamente."],
        TrackStartError: ["Câmera ocupada",
            "Outro programa está usando a câmera. Feche-o e tente novamente."],
        OverconstrainedError: ["Câmera incompatível",
            "A câmera selecionada não aceita a resolução pedida. Escolha outra."],
        outro: ["Não foi possível acessar a câmera", "Erro desconhecido."],
    },
    publico: {
        https: ["Câmera indisponível nesta página",
            "A câmera só funciona em página segura (https://). Use \"Enviar arquivo\"."],
        sem_suporte: ["Câmera indisponível neste navegador",
            "Atualize o navegador ou use \"Enviar arquivo\"."],
        NotAllowedError: ["Permita o uso da câmera",
            "Toque no cadeado ao lado do endereço, permita a câmera e tente de novo. "
            + "Se preferir, use \"Enviar arquivo\"."],
        PermissionDeniedError: ["Permita o uso da câmera",
            "Libere a câmera nas configurações do navegador ou use \"Enviar arquivo\"."],
        NotFoundError: ["Nenhuma câmera encontrada", "Use \"Enviar arquivo\"."],
        NotReadableError: ["Câmera ocupada",
            "Feche outro aplicativo que esteja usando a câmera e tente de novo."],
        TrackStartError: ["Câmera ocupada",
            "Feche outro aplicativo que esteja usando a câmera e tente de novo."],
        OverconstrainedError: ["Câmera incompatível", "Escolha outra câmera ou use \"Enviar arquivo\"."],
        outro: ["Não foi possível abrir a câmera", "Tente de novo ou use \"Enviar arquivo\"."],
    },
};
ERROS.balcao.DevicesNotFoundError = ERROS.balcao.NotFoundError;
ERROS.publico.DevicesNotFoundError = ERROS.publico.NotFoundError;

/**
 * O erro da câmera em palavras, conforme quem opera.
 * @param {Error|{name?: string, message?: string}|string} erro um erro do `getUserMedia`, ou
 *   "https" / "sem_suporte"
 * @returns {{codigo: string, titulo: string, dica: string}}
 */
export function erroDaCamera(erro, operador = "balcao") {
    const tabela = ERROS[operador === "publico" ? "publico" : "balcao"];
    const codigo = typeof erro === "string" ? erro : (erro && erro.name) || "outro";
    const par = tabela[codigo];
    if (par) {
        return { codigo, titulo: par[0], dica: par[1] };
    }
    const [titulo, dica] = tabela.outro;
    const detalhe = operador !== "publico" && erro && erro.message;
    return { codigo: "outro", titulo, dica: detalhe || dica };
}

// ── Vibração ─────────────────────────────────────────────────────────────────

/** Vibração curta na captura (celular). Sem suporte (computador, iPhone), nada. */
export const VIBRACAO_MS = 60;

export function vibrar(navegador = window.navigator) {
    try {
        if (navegador && typeof navegador.vibrate === "function") {
            return navegador.vibrate(VIBRACAO_MS);
        }
    } catch {
        // sem vibração: segue
    }
    return false;
}

// ── Buffer dos últimos quadros ───────────────────────────────────────────────

/**
 * Quantos quadros guardar para escolher o mais nítido. Rosto: 8 quadros de 1080×1080 (~1 s com
 * o ciclo de análise, ≈ 37 MB). Documento/fatura: 4 (cada um até 2048 px ≈ 10 MB; mais que isso
 * pesa no celular).
 */
export const BUFFER_QUADROS = 8;
export const BUFFER_QUADROS_DOC = 4;

/**
 * Os últimos `tamanho` quadros, já recortados como serão gravados, cada um com a sua nitidez e se
 * estava tudo verde (`ok`). Os canvases são reaproveitados em anel (sem lixo a cada quadro).
 */
export class BufferQuadros {
    constructor(tamanho = BUFFER_QUADROS, opcoes = {}) {
        this.tamanho = tamanho;
        this.criarCanvas = opcoes.criarCanvas || criarCanvas;
        this.lado = opcoes.lado || LADO_ROSTO_PX;
        this.quadros = [];
        this.proximo = 0;
    }

    /**
     * Guarda o quadro atual de `fonte` (vídeo, canvas, imagem) recortado por `recorte`
     * (`recorteDoModo`; sem ele, o quadrado central no `lado` do buffer).
     */
    guardar(fonte, largura, altura, recorte = null, marcas = {}) {
        if (!largura || !altura) {
            return null;
        }
        const r = recorte || { ...recorteDoModo("rosto", largura, altura), saidaW: this.lado,
            saidaH: this.lado };
        let quadro = this.quadros[this.proximo];
        if (!quadro) {
            quadro = { canvas: this.criarCanvas(r.saidaW, r.saidaH), nitidez: 0, ok: false };
            this.quadros[this.proximo] = quadro;
        }
        desenharRecorte(quadro.canvas, fonte, r);
        quadro.nitidez = nitidezDaFonte(quadro.canvas, r.saidaW, r.saidaH, {
            criarCanvas: this.criarCanvas,
        });
        quadro.ok = Boolean(marcas.ok);
        this.proximo = (this.proximo + 1) % this.tamanho;
        return quadro;
    }

    /** O quadro mais nítido guardado (ou null); com `soOk`, entre os que estavam verdes, se houver. */
    melhor(opcoes = {}) {
        if (opcoes.soOk) {
            const verdes = this.quadros.filter((q) => q.ok);
            if (verdes.length) {
                return maisNitido(verdes);
            }
        }
        return maisNitido(this.quadros);
    }

    limpar() {
        this.quadros = [];
        this.proximo = 0;
    }
}

// ── A foto em resolução cheia e a escolha da foto ────────────────────────────

/**
 * A foto em resolução cheia pela `ImageCapture.takePhoto()`, recortada como os quadros do modo
 * (a moldura cai no mesmo lugar: `recorteNaFoto`). Sem `ImageCaptureCtor` (o navegador não tem),
 * sem faixa de vídeo, foto que não corresponde ao vídeo, ou com falha: null — fica o quadro do vídeo.
 * @returns {Promise<{canvas: HTMLCanvasElement, nitidez: number, origem: string}|null>}
 */
export async function fotoEmResolucaoCheia(faixa, ImageCaptureCtor, opcoes = {}) {
    if (!faixa || typeof ImageCaptureCtor !== "function") {
        return null;
    }
    const fazer = opcoes.criarCanvas || criarCanvas;
    const modo = modoValido(opcoes.modo);
    try {
        const captura = new ImageCaptureCtor(faixa);
        const blob = await captura.takePhoto();
        const bitmap = await (opcoes.criarBitmap || createImageBitmap)(blob);
        const videoW = opcoes.videoLargura || bitmap.width;
        const videoH = opcoes.videoAltura || bitmap.height;
        const recorte = recorteNaFoto(modo, bitmap.width, bitmap.height, videoW, videoH);
        if (!recorte) {
            if (bitmap.close) {
                bitmap.close();
            }
            return null;
        }
        if (opcoes.lado) {
            recorte.saidaW = opcoes.lado;
            recorte.saidaH = opcoes.lado;
        }
        const canvas = desenharRecorte(fazer(recorte.saidaW, recorte.saidaH), bitmap, recorte);
        if (bitmap.close) {
            bitmap.close();
        }
        return {
            canvas,
            nitidez: nitidezDaFonte(canvas, recorte.saidaW, recorte.saidaH, { criarCanvas: fazer }),
            origem: "foto",
        };
    } catch {
        return null;
    }
}

/**
 * A foto a gravar: o mais nítido entre o melhor quadro do buffer (de preferência um que estava
 * verde) e a foto em resolução cheia (`takePhoto`, quando houver). Sem nenhum dos dois, o quadro
 * atual da `fonte`.
 * @param {{modo?: string, buffer?: BufferQuadros, faixa?: MediaStreamTrack,
 *          ImageCaptureCtor?: function, fonte?: CanvasImageSource, largura?: number,
 *          altura?: number, soOk?: boolean, criarCanvas?: function, criarBitmap?: function}} p
 * @returns {Promise<{canvas: HTMLCanvasElement, nitidez: number, origem: string}|null>}
 */
export async function escolherFoto(p) {
    const fazer = p.criarCanvas || criarCanvas;
    const modo = modoValido(p.modo);
    const candidatos = [];
    const doBuffer = p.buffer && p.buffer.melhor({ soOk: p.soOk });
    if (doBuffer) {
        candidatos.push({ canvas: doBuffer.canvas, nitidez: doBuffer.nitidez, origem: "quadro" });
    }
    const foto = await fotoEmResolucaoCheia(p.faixa, p.ImageCaptureCtor, {
        modo,
        videoLargura: p.largura,
        videoAltura: p.altura,
        criarCanvas: fazer,
        criarBitmap: p.criarBitmap,
    });
    if (foto) {
        candidatos.push(foto);
    }
    if (!candidatos.length && p.fonte && p.largura && p.altura) {
        const r = recorteDoModo(modo, p.largura, p.altura);
        const canvas = desenharRecorte(fazer(r.saidaW, r.saidaH), p.fonte, r);
        candidatos.push({ canvas, nitidez: 0, origem: "quadro" });
    }
    return maisNitido(candidatos);
}
