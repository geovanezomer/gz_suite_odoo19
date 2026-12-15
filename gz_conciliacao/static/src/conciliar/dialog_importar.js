import { Component, onWillStart, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useDropzone } from "@web/core/dropzone/dropzone_hook";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { getDataURLFromFile } from "@web/core/utils/urls";
import { mensagemErro } from "./conciliar_model";
import { dataCurta, dinheiro, dinheiroComSinal } from "./formatos";

/** Severity of each server warning code (`importar_previa.avisos[].codigo`). */
const NIVEL_AVISO = {
    balance_mismatch: "danger",
    account_mismatch: "danger",
    currency_mismatch: "danger",
    gap: "warning",
    no_closing_balance: "warning",
    rows_with_errors: "warning",
    account_unknown: "warning",
    parser_warning: "warning",
};
const ORDEM_NIVEL = { danger: 0, warning: 1, success: 2 };

/**
 * Import a statement: account + file (OFX/CSV, click or drop) → preview
 * (`importar_previa`) → import (`importar`). The file is read in the browser
 * and sent as base64 (the contract takes `arquivo_b64`), so the core
 * FileInput, which uploads to an attachment route, is not used.
 */
export class DialogImportar extends Component {
    static template = "gz_conciliacao.DialogImportar";
    static components = { Dialog, RecordSelector };
    static props = {
        close: Function,
        model: Object,
        journalId: { type: [Number, Boolean], optional: true },
        arquivo: { type: Object, optional: true },
        onImportado: Function,
    };

    setup() {
        this.arquivoRef = useRef("arquivo");
        this.zonaRef = useRef("zona");
        this.state = useState({
            journal_id: this.props.journalId || false,
            nome: "",
            b64: "",
            csv: false,
            mapeamento: { data: "", historico: "", valor: "", debito: "", credito: "", documento: "", formato_data: "%d/%m/%Y", decimal: "," },
            previa: null,
            forcar: [],
            ignorarErros: false,
            erro: null,
            carregando: false,
            verDuplicadas: true,
            verNovas: false,
        });
        this.orm = useService("orm");
        onWillStart(async () => {
            if (!this.state.journal_id) {
                // One bank account in the current company: no need to choose it.
                try {
                    const ids = await this.orm.search("account.journal", [
                        ["type", "=", "bank"],
                        ["company_id", "=", user.activeCompany.id],
                    ]);
                    if (ids.length === 1) {
                        this.state.journal_id = ids[0];
                    }
                } catch {
                    // The user picks it.
                }
            }
            if (this.props.arquivo) {
                await this.lerArquivo(this.props.arquivo);
            }
        });
        useDropzone(this.zonaRef, (ev) => this.lerArquivo(ev.dataTransfer?.files?.[0]), "o_gzc_dropzone");
        // Ctrl+Enter = next step (Preview, then Import), also from a field.
        useHotkey("control+enter", () => this.proximoPasso(), { bypassEditableProtection: true });
    }

    proximoPasso() {
        return this.state.previa ? this.importar() : this.prever();
    }

    /** `erros[]` are `{codigo, mensagem}` (T7); older strings still render. */
    textoErro(e) {
        return typeof e === "string" ? e : e?.mensagem || e?.codigo || "";
    }

    /** Coloured alerts of the preview, most critical first (red, yellow, green). */
    get alertas() {
        const p = this.state.previa;
        if (!p) {
            return [];
        }
        const titulos = {
            balance_mismatch: _t("Balance does not match."),
            account_mismatch: _t("Different bank account."),
            currency_mismatch: _t("Different currency."),
            gap: _t("Gap between statements."),
            no_closing_balance: _t("No closing balance in the file."),
            rows_with_errors: _t("Lines with errors."),
            account_unknown: _t("Bank account not checked."),
        };
        const lista = (p.erros || []).map((e) => ({
            nivel: "danger",
            icone: "fa-times-circle",
            titulo: _t("File refused."),
            texto: this.textoErro(e),
        }));
        for (const a of p.avisos || []) {
            const codigo = typeof a === "string" ? "" : a.codigo;
            const nivel = NIVEL_AVISO[codigo] || "warning";
            lista.push({
                nivel,
                icone: nivel === "danger" ? "fa-exclamation-circle" : "fa-exclamation-triangle",
                titulo: titulos[codigo] || "",
                texto: typeof a === "string" ? a : a.mensagem,
            });
        }
        if (p.saldo_confere && !lista.some((a) => a.nivel === "danger")) {
            lista.push({
                nivel: "success",
                icone: "fa-check-circle",
                titulo: _t("Balance matches."),
                texto: _t("After the import, the system balance will equal the bank's closing balance."),
            });
        }
        return lista.sort((a, b) => ORDEM_NIVEL[a.nivel] - ORDEM_NIVEL[b.nivel]);
    }

    temSaldo(valor) {
        return valor !== null && valor !== undefined && valor !== false;
    }

    fmtSinal(v) {
        return dinheiroComSinal(v);
    }

    motivoCurto(dup) {
        if (dup.motivo === "fitid") {
            return _t("same bank ID");
        }
        if (dup.motivo === "chave") {
            return _t("same date and amount");
        }
        if (dup.motivo === "fitid_repetido_no_arquivo") {
            return _t("repeated in the file");
        }
        return dup.motivo || "";
    }

    estadoLinha(linha) {
        return (
            {
                pendente: _t("pending"),
                conciliada: _t("reconciled"),
                adiada: _t("postponed"),
                aguardando_par: _t("waiting for the other side"),
            }[linha?.estado] || ""
        );
    }

    get avisos() {
        return (this.state.previa?.avisos || []).map((a) => (typeof a === "string" ? a : a.mensagem));
    }

    /** Rows of the file with errors (CSV): blocked unless the user ticks "skip them" (V4). */
    get nErrosLinhas() {
        const p = this.state.previa;
        return p?.exige_confirmacao_erros ? (p.erros_linhas || []).length || p.n?.erros || 0 : 0;
    }

    /** `duplicadas[].motivo` is a code: `fitid` (never forced) or `chave` (date + amount). */
    motivoDuplicada(dup) {
        if (dup.motivo === "fitid") {
            return _t("same bank id (FITID) already imported");
        }
        if (dup.motivo === "chave") {
            return _t("same date and amount as a line already imported");
        }
        return dup.motivo || "";
    }

    descricaoDuplicada(dup) {
        return [this.data(dup.data), dup.historico, this.fmt(dup.valor)].filter(Boolean).join(" · ");
    }

    get podePrever() {
        return Boolean(this.state.journal_id && this.state.b64 && !this.state.carregando);
    }

    get podeImportar() {
        const p = this.state.previa;
        if (!p || !p.token || (p.erros || []).length || this.state.carregando) {
            return false;
        }
        if (p.pode_importar === false) {
            return false;
        }
        return !this.nErrosLinhas || this.state.ignorarErros;
    }

    get rotuloImportar() {
        const novas = (this.state.previa?.n?.novas || 0) + this.state.forcar.length;
        return _t("Import %s new line(s)", novas);
    }

    fmt(v) {
        return dinheiro(v);
    }

    data(v) {
        return dataCurta(v);
    }

    onDiario(id) {
        this.state.journal_id = id;
        this.state.previa = null;
    }

    onMapa(campo, ev) {
        this.state.mapeamento[campo] = ev.target.value;
        this.state.previa = null;
    }

    escolherArquivo(ev) {
        if (ev?.target === this.arquivoRef.el) {
            return; // the input's own click bubbling up
        }
        this.arquivoRef.el?.click();
    }

    onArquivo(ev) {
        return this.lerArquivo(ev.target.files?.[0]);
    }

    async lerArquivo(arquivo) {
        if (!arquivo) {
            return;
        }
        const url = await getDataURLFromFile(arquivo);
        this.state.nome = arquivo.name;
        this.state.b64 = url.split(",")[1] || "";
        this.state.csv = /\.csv$/i.test(arquivo.name);
        this.state.previa = null;
        this.state.forcar = [];
        this.state.ignorarErros = false;
        this.state.erro = null;
    }

    alternarForcar(indice) {
        const f = this.state.forcar;
        this.state.forcar = f.includes(indice) ? f.filter((i) => i !== indice) : [...f, indice];
    }

    async prever() {
        if (!this.podePrever) {
            return;
        }
        this.state.carregando = true;
        this.state.erro = null;
        try {
            const mapeamento = this.state.csv ? { ...this.state.mapeamento } : null;
            this.state.previa = await this.props.model.importarPrevia(
                this.state.journal_id,
                this.state.nome,
                this.state.b64,
                mapeamento
            );
        } catch (error) {
            this.state.erro = mensagemErro(error).mensagem;
        } finally {
            this.state.carregando = false;
        }
    }

    async importar() {
        if (!this.podeImportar) {
            return;
        }
        this.state.carregando = true;
        try {
            const res = await this.props.model.importar(
                this.state.previa.token,
                [...this.state.forcar],
                Boolean(this.nErrosLinhas && this.state.ignorarErros)
            );
            this.props.close();
            this.props.onImportado(this.state.journal_id, res);
        } catch (error) {
            this.state.erro = mensagemErro(error).mensagem;
        } finally {
            this.state.carregando = false;
        }
    }
}
