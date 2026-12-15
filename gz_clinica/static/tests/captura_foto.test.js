/**
 * Ação "Capturar foto" (`gz_clinica.captura_foto`) com a câmera guiada (2010c: FJ2 + FK1): grava
 * sem espelho, usa a `takePhoto()` quando o navegador tem, lembra a câmera por modo (e avisa
 * quando a lembrada sumiu), e o contrato de parâmetros `{res_model, res_id, field, modo, metodo?}`
 * — sem `metodo`, `orm.write`; com `metodo`, `orm.call(res_model, metodo, [res_id], {campo, dado})`
 * e nenhuma escrita direta.
 *
 * Sem câmera de verdade: o vídeo vem de um `canvas.captureStream()` e o rosto tem a detecção
 * injetada (`definirDetectorDeTeste`). Rodam pelo `gz_clinica/tests/test_fk1_camera_guiada.py`
 * (e pelo `gz_clinica_adesao/tests/test_fj2_captura_hoot.py`).
 */
import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { afterEach, describe, expect, test } from "@odoo/hoot";
import { animationFrame, click, queryOne, waitFor, waitUntil } from "@odoo/hoot-dom";
import { mountWithCleanup, onRpc, patchWithCleanup } from "@web/../tests/web_test_helpers";
import { browser } from "@web/core/browser/browser";

import { CapturaFotoAction } from "@gz_clinica/js/captura_foto/captura_foto_action";
import { LADO_ROSTO_PX, criarCanvas } from "@gz_clinica/js/camera_guiada/analise";
import { CHAVE_CAMERA_ANTIGA, chaveCamera } from "@gz_clinica/js/camera_guiada/camera";
import { definirDetectorDeTeste } from "@gz_clinica/js/camera_guiada/rosto";
import {
    corEm,
    criarCena,
    imagemDe,
    mediaDevicesSimulado,
} from "@gz_clinica/../tests/helpers/camera_simulada";

describe.current.tags("desktop");
// Os serviços do `mail` (no bundle porque o gz_clinica depende dele) pedem os modelos do Discuss.
defineMailModels();

const TIRAR = ".gzcg-tirar";
const SALVAR = ".gzcf-salvar";

/** Xadrez preto e `cor`: bordas duras = nítido. */
function xadrez(lado, casa, cor = "#ffffff") {
    const canvas = criarCanvas(lado, lado);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, lado, lado);
    ctx.fillStyle = cor;
    for (let y = 0; y < lado; y += casa) {
        for (let x = 0; x < lado; x += casa) {
            if (((x + y) / casa) % 2 === 0) {
                ctx.fillRect(x, y, casa, casa);
            }
        }
    }
    return canvas;
}

let simulacao = null;
afterEach(() => {
    definirDetectorDeTeste(null);
    if (simulacao) {
        simulacao.parar();
        simulacao = null;
    }
    for (const modo of ["rosto", "documento", "fatura"]) {
        browser.localStorage.removeItem(chaveCamera(modo));
    }
    browser.localStorage.removeItem(CHAVE_CAMERA_ANTIGA);
});

/** Câmera simulada no `navigator` e, no rosto, uma detecção sem rosto (nunca captura sozinho). */
function cameraSimulada(cena, opcoes = {}) {
    simulacao = mediaDevicesSimulado(cena, opcoes);
    patchWithCleanup(window.navigator, { mediaDevices: simulacao.mediaDevices });
    definirDetectorDeTeste({ detectar: () => ({ faceLandmarks: [] }) });
    return simulacao;
}

async function montarCaptura(params = {}, rpc = {}) {
    const gravado = {};
    const chamadas = [];
    onRpc("res.partner", "write", ({ args }) => {
        Object.assign(gravado, args[1]);
        return true;
    });
    if (rpc.metodo) {
        onRpc(params.res_model || "res.partner", rpc.metodo, ({ args, kwargs }) => {
            chamadas.push({ args, kwargs });
            return true;
        });
    }
    await mountWithCleanup(CapturaFotoAction, {
        props: {
            action: {
                params: { res_model: "res.partner", res_id: 7, field: "image_1920", ...params },
            },
        },
    });
    await waitFor(`${TIRAR}:enabled`, { timeout: 5000 });
    return { gravado, chamadas };
}

async function tirarESalvar() {
    await click(`${TIRAR}:enabled`);
    await waitFor(".gzcf-previa", { timeout: 5000 });
    await click(SALVAR);
    await animationFrame();
}

describe("ação de captura", () => {
    test("rosto: prévia ao vivo espelhada, gravado sem espelho (orm.write)", async () => {
        const cena = criarCena(1280, 720).desenhar("rosto");
        cameraSimulada(cena);
        patchWithCleanup(window, { ImageCapture: undefined });
        const { gravado } = await montarCaptura();
        expect(".gzcg-video.gzcg-espelhado").toHaveCount(1);
        expect(".gzcg-moldura ellipse").toHaveCount(1);
        await tirarESalvar();
        await waitUntil(() => gravado.image_1920, { timeout: 3000 });
        const img = await imagemDe(gravado.image_1920);
        expect(img.naturalWidth).toBe(LADO_ROSTO_PX);
        expect(corEm(img, 60, LADO_ROSTO_PX / 2)).toBe("vermelho");
        expect(corEm(img, LADO_ROSTO_PX - 60, LADO_ROSTO_PX / 2)).toBe("azul");
    });

    test("usa a takePhoto quando o navegador tem", async () => {
        const cena = criarCena(1280, 720).desenhar("rosto");
        cameraSimulada(cena);
        let chamadas = 0;
        class FalsaImageCapture {
            async takePhoto() {
                chamadas++;
                return await new Promise((ok) =>
                    xadrez(1440, 40, "#00ff00").toBlob(ok, "image/png")
                );
            }
        }
        patchWithCleanup(window, { ImageCapture: FalsaImageCapture });
        const { gravado } = await montarCaptura();
        await tirarESalvar();
        await waitUntil(() => gravado.image_1920, { timeout: 3000 });
        expect(chamadas).toBe(1);
        const img = await imagemDe(gravado.image_1920);
        const cores = new Set();
        for (let x = 10; x < LADO_ROSTO_PX; x += 37) {
            cores.add(corEm(img, x, 10));
        }
        expect(cores.has("verde")).toBe(true); // é a foto do takePhoto, não o vídeo
        expect(cores.has("vermelho")).toBe(false);
    });

    test("abre a câmera lembrada do modo (e a da FJ2 no rosto), pedindo a resolução do modo", async () => {
        browser.localStorage.setItem(CHAVE_CAMERA_ANTIGA, "cam-b");
        const cena = criarCena(1280, 720).desenhar("rosto");
        const sim = cameraSimulada(cena);
        patchWithCleanup(window, { ImageCapture: undefined });
        await montarCaptura();
        expect(sim.pedidos[0].video.deviceId).toEqual({ exact: "cam-b" });
        expect(sim.pedidos[0].video.width).toEqual({ ideal: 1920 });
        expect(".gzcg-seletor").toHaveValue("cam-b");
    });

    test("câmera lembrada que sumiu: avisa e usa a padrão do modo", async () => {
        browser.localStorage.setItem(chaveCamera("rosto"), "cam-velha");
        const cena = criarCena(1280, 720).desenhar("rosto");
        const sim = cameraSimulada(cena, { sumir: ["cam-velha"] });
        patchWithCleanup(window, { ImageCapture: undefined });
        await montarCaptura();
        expect(sim.pedidos.length).toBe(2);
        expect(sim.pedidos[1].video.facingMode).toBe("user");
        expect(".o_notification:contains(não foi encontrada)").toHaveCount(1);
        expect(browser.localStorage.getItem(chaveCamera("rosto"))).toBe(null);
    });

    test("trocar de câmera fica lembrado para o modo", async () => {
        const cena = criarCena(1280, 720).desenhar("vazio");
        const sim = cameraSimulada(cena);
        patchWithCleanup(window, { ImageCapture: undefined });
        await montarCaptura({ modo: "documento" });
        expect(".gzcg-video.gzcg-espelhado").toHaveCount(0);
        const seletor = queryOne(".gzcg-seletor");
        seletor.value = "cam-b";
        seletor.dispatchEvent(new Event("change"));
        await waitUntil(() => sim.pedidos.length === 2, { timeout: 3000 });
        await waitFor(`${TIRAR}:enabled`, { timeout: 5000 });
        expect(browser.localStorage.getItem(chaveCamera("documento"))).toBe("cam-b");
        expect(browser.localStorage.getItem(chaveCamera("rosto"))).toBe(null);
        expect(sim.pedidos.at(-1).video.deviceId).toEqual({ exact: "cam-b" });
        expect(sim.pedidos.at(-1).video.width).toEqual({ ideal: 3840 });
    });

    test("com 'metodo': chama o servidor com {campo, dado} e não escreve o campo", async () => {
        const cena = criarCena(1280, 720).desenhar("documento");
        cameraSimulada(cena);
        patchWithCleanup(window, { ImageCapture: undefined });
        const params = {
            res_model: "res.partner",
            res_id: 7,
            field: "image_1920",
            modo: "documento",
            metodo: "gz_capturar_foto",
        };
        const { gravado, chamadas } = await montarCaptura(params, { metodo: "gz_capturar_foto" });
        // documento nítido na moldura: a captura é automática; só falta salvar
        await waitFor(".gzcf-previa", { timeout: 5000 });
        await click(SALVAR);
        await waitUntil(() => chamadas.length, { timeout: 3000 });
        expect(chamadas[0].args).toEqual([7]); // orm.call(res_model, metodo, [res_id], …)
        expect(Object.keys(chamadas[0].kwargs).filter((k) => k !== "context").sort()).toEqual([
            "campo",
            "dado",
        ]);
        expect(chamadas[0].kwargs.campo).toBe("image_1920");
        expect(chamadas[0].kwargs.dado.startsWith("data:")).toBe(false);
        const img = await imagemDe(chamadas[0].kwargs.dado);
        expect(img.naturalWidth).toBe(1600);
        expect(gravado).toEqual({}); // nenhum write
    });

    test("documento: 'Enviar arquivo' manda o PDF como está pelo método", async () => {
        const cena = criarCena(1280, 720).desenhar("vazio");
        cameraSimulada(cena);
        patchWithCleanup(window, { ImageCapture: undefined });
        const { chamadas } = await montarCaptura(
            { modo: "fatura", metodo: "gz_capturar_foto", field: "image_1920" },
            { metodo: "gz_capturar_foto" }
        );
        expect(queryOne(".gzcf-opcoes input[type=file]").getAttribute("accept")).toBe(
            "image/*,application/pdf"
        );
        const pdf = new File(["%PDF-1.4\n%%EOF\n"], "conta.pdf", { type: "application/pdf" });
        const entrada = queryOne(".gzcf-opcoes input[type=file]");
        Object.defineProperty(entrada, "files", { value: [pdf], configurable: true });
        entrada.dispatchEvent(new Event("change"));
        await waitFor(".gzcf-pdf:contains(conta.pdf)", { timeout: 3000 });
        await click(SALVAR);
        await waitUntil(() => chamadas.length, { timeout: 3000 });
        expect(atob(chamadas[0].kwargs.dado)).toBe("%PDF-1.4\n%%EOF\n");
    });
});
