/** @odoo-module **/
/**
 * Captura de foto pela câmera — dentro do próprio Odoo (modal), com a CÂMERA GUIADA (2010c, FK1).
 *
 * `ir.actions.client` com target="new": o action_service embrulha o componente num ActionDialog;
 * ao fechar, o `onClose` do botão do formulário recarrega o registro (a foto aparece na hora).
 *
 * A câmera ao vivo, as molduras, as checagens, a captura automática e a memória da câmera são do
 * núcleo `@gz_clinica/js/camera_guiada/camera_guiada` (JS puro, o mesmo do site). Aqui fica o que é
 * do Odoo: a prévia, o "Enviar arquivo" e a gravação.
 *
 * Parâmetros da ação (`params`):
 * - `res_model`, `res_id`, `field` — onde gravar (padrão `res.partner` / `image_1920`);
 * - `modo` — "rosto" (padrão), "documento" ou "fatura" (a moldura e as checagens);
 * - `metodo` (opcional) — nome de um método do servidor. SEM ele, grava como antes:
 *   `orm.write(res_model, [res_id], {field: base64})`, que respeita o acesso de quem usa (foto do
 *   paciente/profissional). COM ele, chama `orm.call(res_model, metodo, [res_id],
 *   {campo: field, dado: base64})` e NUNCA escreve o campo direto: quem confere papel, unidade e o
 *   arquivo é o método (ex.: os campos `readonly` do pedido de adesão, FK3);
 * - `record_name` — só para o título.
 * O base64 vai SEM o prefixo `data:`.
 */
import { Component, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { QUALIDADE_JPEG, desenharSemEspelho, modoValido } from "../camera_guiada/analise";
import { abrirCameraGuiada } from "../camera_guiada/camera_guiada";

/** O "Enviar arquivo" de documento e fatura aceita PDF (CNH/identidade digital, conta em PDF). */
const ACEITA = { rosto: "image/*", documento: "image/*,application/pdf",
    fatura: "image/*,application/pdf" };

export class CapturaFotoAction extends Component {
    static template = "gz_clinica.CapturaFotoAction";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        const params = (this.props.action && this.props.action.params) || {};
        this.resModel = params.res_model || "res.partner";
        this.resId = params.res_id;
        this.campo = params.field || "image_1920";
        this.modo = modoValido(params.modo);
        this.metodo = typeof params.metodo === "string" && params.metodo ? params.metodo : "";
        this.nomeRegistro = params.record_name || "";
        this.aceita = ACEITA[this.modo];
        this.captura = this.modo === "rosto" ? "user" : undefined;

        this.nucleoRef = useRef("nucleo");
        this.canvasRef = useRef("canvas");
        this.arquivoRef = useRef("arquivo");
        this.camera = null;

        this.state = useState({
            // camera | previa | salvando
            etapa: "camera",
            aoVivo: false,
            previaUrl: "",
            // o que vai ser gravado: base64 sem prefixo
            dado: "",
            pdfNome: "",
        });

        this._onKeydown = (ev) => {
            if (this.state.etapa === "camera" && this.state.aoVivo && ev.code === "Space") {
                ev.preventDefault();
                this.camera.capturar();
            }
        };

        onMounted(() => {
            document.addEventListener("keydown", this._onKeydown);
            this.camera = abrirCameraGuiada(this.nucleoRef.el, {
                modo: this.modo,
                operador: "balcao",
                armazenamento: browser.localStorage,
                aoCapturar: (foto) => this.mostrarPrevia(foto.dataUrl, foto.base64),
                aoAviso: (texto) => this.notification.add(texto, { type: "warning" }),
                aoMudarEstado: (estado) => {
                    this.state.aoVivo = estado === "camera";
                },
            });
        });

        onWillUnmount(() => {
            document.removeEventListener("keydown", this._onKeydown);
            if (this.camera) {
                this.camera.fechar();
            }
        });
    }

    // ------------------------------------------------------------------
    // Prévia: é o próprio arquivo que será gravado (sem espelho)
    // ------------------------------------------------------------------

    mostrarPrevia(dataUrl, base64) {
        this.state.previaUrl = dataUrl;
        this.state.dado = base64;
        this.state.pdfNome = "";
        this.state.etapa = "previa";
    }

    async refazer() {
        this.state.previaUrl = "";
        this.state.dado = "";
        this.state.pdfNome = "";
        this.state.etapa = "camera";
        if (this.camera) {
            await this.camera.reabrir();
        }
    }

    // ------------------------------------------------------------------
    // Alternativa: enviar arquivo
    // ------------------------------------------------------------------

    abrirSeletorArquivo() {
        if (this.arquivoRef.el) {
            this.arquivoRef.el.click();
        }
    }

    onArquivoSelecionado(ev) {
        const arquivo = ev.target.files && ev.target.files[0];
        ev.target.value = "";
        if (!arquivo) {
            return;
        }
        const heic = /^image\/hei[cf]/i.test(arquivo.type || "") || /\.hei[cf]$/i.test(arquivo.name || "");
        const pdf = arquivo.type === "application/pdf" || /\.pdf$/i.test(arquivo.name || "");
        if (pdf && this.modo !== "rosto") {
            // PDF vai como chegou; quem confere (páginas, senha, campo que aceita) é o servidor.
            return this.lerOriginal(arquivo, { pdf: true });
        }
        if (!(arquivo.type || "").startsWith("image/") && !heic) {
            this.notification.add(
                this.modo === "rosto"
                    ? _t("Selecione um arquivo de imagem.")
                    : _t("Selecione uma foto ou um PDF."),
                { type: "warning" }
            );
            return;
        }
        const url = URL.createObjectURL(arquivo);
        const img = new Image();
        img.onload = () => {
            URL.revokeObjectURL(url);
            if (this.modo === "rosto") {
                // rosto: recorte quadrado central, sem espelho (como a câmera)
                const canvas = this.canvasRef.el;
                desenharSemEspelho(canvas, img, img.naturalWidth, img.naturalHeight);
                const dataUrl = canvas.toDataURL("image/jpeg", QUALIDADE_JPEG);
                this.pararCamera();
                this.mostrarPrevia(dataUrl, dataUrl.split(",")[1]);
                return;
            }
            // documento/fatura: o arquivo original (sem recorte; o servidor tira os metadados)
            this.lerOriginal(arquivo, { pdf: false });
        };
        img.onerror = () => {
            URL.revokeObjectURL(url);
            // HEIC do iPhone que este navegador não abre: a frase que diz o que fazer.
            this.notification.add(
                heic
                    ? _t("O formato da foto do iPhone não abriu aqui; tire a foto pela câmera desta página.")
                    : _t("Não foi possível ler a imagem selecionada."),
                { type: "danger" }
            );
        };
        img.src = url;
    }

    lerOriginal(arquivo, { pdf }) {
        const leitor = new FileReader();
        leitor.onload = () => {
            const dataUrl = String(leitor.result || "");
            const base64 = dataUrl.split(",")[1] || "";
            this.pararCamera();
            this.state.previaUrl = pdf ? "" : dataUrl;
            this.state.dado = base64;
            this.state.pdfNome = pdf ? arquivo.name || "documento.pdf" : "";
            this.state.etapa = "previa";
        };
        leitor.onerror = () => {
            this.notification.add(_t("Não foi possível ler o arquivo selecionado."), { type: "danger" });
        };
        leitor.readAsDataURL(arquivo);
    }

    pararCamera() {
        if (this.camera) {
            this.camera.pararStream();
            this.camera.mudarEstado("parado");
        }
    }

    // ------------------------------------------------------------------
    // Gravação
    // ------------------------------------------------------------------

    async salvar() {
        if (!this.state.dado || !this.resId) {
            return;
        }
        this.state.etapa = "salvando";
        try {
            if (this.metodo) {
                // O servidor confere e grava; o campo nunca é escrito daqui.
                await this.orm.call(this.resModel, this.metodo, [this.resId], {
                    campo: this.campo,
                    dado: this.state.dado,
                });
            } else {
                await this.orm.write(this.resModel, [this.resId], { [this.campo]: this.state.dado });
            }
        } catch (erro) {
            this.state.etapa = "previa";
            throw erro; // o diálogo de erro padrão do Odoo já explica o motivo
        }
        this.notification.add(
            this.metodo ? _t("Arquivo salvo.") : _t("Foto salva no cadastro."),
            { type: "success" }
        );
        this.fechar();
    }

    /**
     * Fecha o ActionDialog. Isso dispara o `onClose` do botão do formulário,
     * que recarrega o registro — a foto nova aparece na hora.
     */
    fechar() {
        this.action.doAction({ type: "ir.actions.act_window_close" });
    }
}

registry.category("actions").add("gz_clinica.captura_foto", CapturaFotoAction);
