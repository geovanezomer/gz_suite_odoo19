/**
 * GZ Autoatendimento — a câmera guiada no site (2010c, FK2).
 *
 * A câmera ao vivo do núcleo do `gz_clinica` (`@gz_clinica/js/camera_guiada/camera_guiada`, o
 * mesmo do balcão) nos dois lugares do site que pedem foto:
 *   - o autoatendimento (`gz_adesao.js`, etapa "Convênio e documentos"): `criarCampoCamera`;
 *   - a página de documentos por link (`/adesao/documentos/...`, formulário comum):
 *     `melhorarPaginaDocumentos`. A foto tirada entra no próprio `<input type="file">` do
 *     formulário: o envio continua o mesmo POST de sempre, com as validações do servidor.
 * Também no computador (webcam). Modo pelo campo: selfie → rosto (oval), documento e verso →
 * documento, conta de luz → fatura (A4 em pé). O `<input>` de arquivo fica só como "Enviar
 * arquivo" (sem `capture`: o celular oferece a câmera dele OU os arquivos; o PDF chega).
 * Nada sai do aparelho para análise; nada muda no servidor.
 */
import { abrirCameraGuiada } from "@gz_clinica/js/camera_guiada/camera_guiada";

/** O modo da câmera guiada de cada foto do pedido (`FOTOS` do servidor). */
export const MODO_DO_CAMPO = {
    foto_conta: "fatura",
    foto_documento: "documento",
    foto_documento_verso: "documento",
    foto_selfie: "rosto",
};

/** O documento escolhido, para a frase da moldura ("Encaixe a frente da CNH na moldura"). */
const NOME_DO_DOCUMENTO = { cnh: "da CNH", rg: "do RG", cin: "da identidade" };

/**
 * As frases do público que mudam com o campo e o tipo do documento (as outras são as do núcleo,
 * `TEXTOS.publico`).
 */
export function textosDaCamera(campo, tipoDocumento) {
    if (campo === "foto_documento") {
        const nome = NOME_DO_DOCUMENTO[tipoDocumento];
        return { encaixe_documento: nome ? `Encaixe a frente ${nome} na moldura`
            : "Encaixe o documento na moldura" };
    }
    if (campo === "foto_documento_verso") {
        return { encaixe_documento: "Encaixe o verso do RG na moldura" };
    }
    return {};
}

/** Uma câmera aberta por vez na página: abrir outra fecha a anterior. */
let aberta = null;

/** Fecha a câmera aberta (troca de tela, saída da página). */
export function fecharCameraAberta() {
    if (aberta) {
        aberta.fechar();
    }
}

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

/**
 * O campo de uma foto com a câmera guiada: o botão que abre a câmera, o palco (aqui mesmo, na
 * página), a miniatura da foto tirada e, se `arquivo` não for `false`, o "Enviar arquivo".
 *
 * @param {object} op
 * @param {string} op.campo      `foto_conta` | `foto_documento` | `foto_documento_verso` | `foto_selfie`
 * @param {string} op.rotulo     o texto do botão da câmera
 * @param {function} op.aoCapturar  recebe a foto do núcleo ({dataUrl, base64, canvas, largura, altura…})
 * @param {function} [op.aoArquivo] recebe o `File` escolhido no "Enviar arquivo"
 * @param {string|false} [op.arquivo] o texto do "Enviar arquivo" (`false`: sem ele)
 * @param {string} [op.aceita]   o `accept` do "Enviar arquivo" (padrão `image/*`)
 * @param {function} [op.textos] devolve as frases do momento (o tipo do documento muda)
 * @param {function} [op.aoAbrir] chamado antes de ligar a câmera (ex.: limpar um aviso)
 * @returns {{bloco: HTMLElement, botao: HTMLButtonElement, arquivo: HTMLInputElement|null,
 *            abrir: function, fechar: function, mostrarPrevia: function, esconderPrevia: function}}
 */
export function criarCampoCamera(op) {
    const modo = MODO_DO_CAMPO[op.campo] || "documento";
    const bloco = el("div", "gz-cam");
    bloco.dataset.gzCamera = op.campo;
    bloco.dataset.gzModo = modo;

    const botao = el("button", "btn btn-outline-secondary w-100 text-start gz-cam-abrir");
    botao.type = "button";
    botao.dataset.gzAbrirCamera = op.campo;
    botao.textContent = op.rotulo || "";

    const palco = el("div", "gz-cam-palco mt-2 d-none");
    const lugar = el("div", "gz-cam-lugar border rounded overflow-hidden");
    const fecharBotao = el("button", "btn btn-link btn-sm px-0 gz-cam-fechar", "Fechar a câmera");
    fecharBotao.type = "button";
    palco.append(lugar, fecharBotao);

    const previa = el("div", "gz-cam-previa d-none mt-2 d-flex align-items-center gap-2");
    const miniatura = el("img", "gz-cam-miniatura border rounded");
    miniatura.alt = "Foto tirada";
    const previaTexto = el("span", "small text-success fw-semibold", "Foto pronta");
    previa.append(miniatura, previaTexto);

    bloco.append(botao, palco, previa);

    let seletor = null;
    if (op.arquivo !== false) {
        seletor = el("input", "d-none");
        seletor.type = "file";
        seletor.accept = op.aceita || "image/*";
        const rotuloArquivo = el("label", "btn btn-link btn-sm px-0 gz-cam-arquivo");
        rotuloArquivo.dataset.gzArquivo = op.campo;
        const icone = el("span", "", "📁 ");
        icone.setAttribute("aria-hidden", "true");
        rotuloArquivo.append(icone, document.createTextNode(op.arquivo || "Enviar arquivo"), seletor);
        seletor.addEventListener("change", () => {
            const escolhido = seletor.files && seletor.files[0];
            seletor.value = "";
            if (escolhido) {
                fechar();
                if (op.aoArquivo) {
                    op.aoArquivo(escolhido);
                }
            }
        });
        bloco.append(rotuloArquivo);
    }

    let camera = null;
    const api = {};

    function fechar() {
        if (camera) {
            const c = camera;
            camera = null;
            c.fechar();
        }
        if (aberta === api) {
            aberta = null;
        }
        palco.classList.add("d-none");
        bloco.classList.remove("gz-cam-aberta");
        botao.setAttribute("aria-expanded", "false");
    }

    function abrir() {
        if (aberta && aberta !== api) {
            aberta.fechar();
        }
        fechar();
        if (op.aoAbrir) {
            op.aoAbrir();
        }
        aberta = api;
        bloco.classList.remove("gz-cam-erro");
        palco.classList.remove("d-none");
        bloco.classList.add("gz-cam-aberta");
        botao.setAttribute("aria-expanded", "true");
        camera = abrirCameraGuiada(lugar, {
            modo,
            operador: "publico",
            textos: op.textos ? op.textos() : {},
            aoCapturar(foto) {
                fechar();
                mostrarPrevia(foto.dataUrl);
                op.aoCapturar(foto);
            },
            aoErro() {
                // O palco mostra o erro (permissão, HTTPS, sem câmera) com o "Enviar arquivo" ao
                // lado; o botão de arquivo fica em destaque.
                bloco.classList.add("gz-cam-erro");
            },
        });
        if (palco.scrollIntoView) {
            palco.scrollIntoView({ block: "nearest" });
        }
    }

    function mostrarPrevia(dataUrl) {
        miniatura.src = dataUrl;
        previa.classList.remove("d-none");
    }

    function esconderPrevia() {
        previa.classList.add("d-none");
        miniatura.removeAttribute("src");
    }

    botao.addEventListener("click", () => {
        if (camera) {
            fechar();
            return;
        }
        abrir();
    });
    fecharBotao.addEventListener("click", () => fechar());

    Object.assign(api, {
        bloco, botao, arquivo: seletor, abrir, fechar, mostrarPrevia, esconderPrevia,
        previaTexto,
    });
    return api;
}

/** O navegador deixa pôr um arquivo num `<input type="file">` (a página de documentos)? */
export function podePorArquivoNoFormulario() {
    try {
        const dt = new DataTransfer();
        dt.items.add(new File(["x"], "x.txt", { type: "text/plain" }));
        const entrada = document.createElement("input");
        entrada.type = "file";
        entrada.files = dt.files;
        return entrada.files.length === 1;
    } catch {
        return false;
    }
}

/** A foto do núcleo como `File` JPEG (para o formulário comum da página de documentos). */
export function arquivoDaFoto(foto, nome) {
    return new Promise((ok, falha) => {
        foto.canvas.toBlob((blob) => {
            if (!blob) {
                falha(new Error("foto vazia"));
                return;
            }
            ok(new File([blob], nome, { type: "image/jpeg" }));
        }, "image/jpeg", 0.92);
    });
}

/**
 * A página de documentos por link: em cada campo de foto do formulário (`[data-gz-campo]`), a
 * câmera guiada; a foto tirada vai para o `<input>` do próprio campo e o "Enviar" manda como
 * sempre. Sem `DataTransfer` (navegador antigo), a página fica como era (só o `<input>`).
 */
export function melhorarPaginaDocumentos(formulario) {
    if (!formulario || formulario.dataset.gzCameraPronta || !podePorArquivoNoFormulario()) {
        return false;
    }
    formulario.dataset.gzCameraPronta = "1";
    const tipoMarcado = () => {
        const marcado = formulario.querySelector("input[name=tipo_documento]:checked");
        return marcado ? marcado.value : "";
    };
    const campos = [];
    formulario.querySelectorAll("[data-gz-campo]").forEach((item) => {
        const campo = item.dataset.gzCampo;
        const entrada = item.querySelector("input[type=file]");
        if (!MODO_DO_CAMPO[campo] || !entrada) {
            return;
        }
        // O <input> fica só como "Enviar arquivo": sem `capture`, o celular oferece os arquivos.
        entrada.removeAttribute("capture");
        const cam = criarCampoCamera({
            campo,
            rotulo: "",
            arquivo: false,
            textos: () => textosDaCamera(campo, tipoMarcado()),
            aoCapturar(foto) {
                arquivoDaFoto(foto, `${campo}.jpg`).then((arquivo) => {
                    const dt = new DataTransfer();
                    dt.items.add(arquivo);
                    entrada.files = dt.files;
                    entrada.dataset.gzDaCamera = "1";
                    rotular(true);
                }, () => rotular(false));
            },
        });
        const rotular = (pronta) => {
            cam.botao.replaceChildren();
            const icone = el("span", "", pronta ? "✓ " : "📷 ");
            icone.setAttribute("aria-hidden", "true");
            cam.botao.append(icone, document.createTextNode(
                pronta ? "Foto tirada · tirar de novo" : "Tirar a foto com a câmera"));
            cam.botao.classList.toggle("btn-outline-success", pronta);
            cam.botao.classList.toggle("btn-outline-secondary", !pronta);
            if (!pronta) {
                cam.esconderPrevia();
            }
        };
        rotular(false);
        cam.previaTexto.textContent = "Foto pronta para enviar";
        entrada.addEventListener("change", () => {
            // escolheu um arquivo à mão (pôr a foto por código não dispara `change`): vale o
            // arquivo, a foto da câmera sai
            if (entrada.dataset.gzDaCamera) {
                delete entrada.dataset.gzDaCamera;
                rotular(false);
            }
        });
        // a frase do erro da câmera ("Use “Enviar arquivo”") aponta para cá
        const ou = el("div", "small text-muted mt-2 mb-1",
            /pdf/.test(entrada.accept || "") ? "Enviar arquivo (foto ou PDF):" : "Enviar arquivo (foto):");
        entrada.before(cam.bloco, ou);
        campos.push(cam);
    });
    // Trocou o tipo do documento: a câmera do documento reabre com a frase certa.
    formulario.querySelectorAll("input[name=tipo_documento]").forEach((radio) => {
        radio.addEventListener("change", () => {
            if (aberta && campos.includes(aberta) && aberta.bloco.dataset.gzModo === "documento") {
                aberta.abrir();
            }
        });
    });
    formulario.addEventListener("submit", () => fecharCameraAberta());
    return true;
}

window.addEventListener("pagehide", () => fecharCameraAberta());
