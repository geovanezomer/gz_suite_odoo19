/** @odoo-module **/
/**
 * Captura de foto — a API da FJ2, agora só uma FACHADA do núcleo da câmera guiada (2010c, FK1).
 *
 * Toda a lógica mora em `../camera_guiada/` (JS puro, o mesmo do site). Este arquivo só mantém os
 * nomes e assinaturas da FJ2 (uma câmera só = a do modo rosto) para quem ainda importa daqui; não
 * acrescente nada novo aqui — use o núcleo.
 */
import {
    CHAVE_CAMERA_ANTIGA,
    RESOLUCAO_ROSTO,
    armazenamentoPadrao,
    cameraLembrada as cameraLembradaDoModo,
    lembrarCamera as lembrarCameraDoModo,
    restricoesVideo as restricoesVideoDoModo,
} from "../camera_guiada/camera";

export {
    BUFFER_QUADROS,
    BufferQuadros,
    escolherFoto,
    fotoEmResolucaoCheia,
} from "../camera_guiada/camera";
export {
    LADO_ROSTO_PX as LADO_PX,
    NITIDEZ_LADO,
    QUALIDADE_JPEG,
    criarCanvas,
    desenharSemEspelho,
    maisNitido,
    nitidezDaFonte,
    nitidezDe,
} from "../camera_guiada/analise";

/** A chave da FJ2 (vale como a câmera do rosto). */
export const CHAVE_CAMERA = CHAVE_CAMERA_ANTIGA;
/** Full HD ideal (a resolução do modo rosto). */
export const RESOLUCAO_IDEAL = RESOLUCAO_ROSTO;

/** O armazenamento do navegador, ou null. */
export function armazenamentoLocal() {
    return armazenamentoPadrao();
}

/** A câmera lembrada (a do rosto). */
export function cameraLembrada(armazenamento) {
    return cameraLembradaDoModo(armazenamento, "rosto");
}

/** Lembra (ou, com "", esquece) a câmera do rosto. */
export function lembrarCamera(armazenamento, deviceId) {
    return lembrarCameraDoModo(armazenamento, "rosto", deviceId);
}

/** As restrições do `getUserMedia` do rosto (a câmera escolhida ou a frontal, Full HD). */
export function restricoesVideo(deviceId) {
    return restricoesVideoDoModo("rosto", deviceId);
}
