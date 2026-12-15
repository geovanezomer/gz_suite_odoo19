import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { useDebounced } from "@web/core/utils/timing";
import { distribuicaoDe, mensagemErro } from "./conciliar_model";

/** Fixed part of the bank text: numbers and dates removed (§2.3 i). */
export function textoFixo(historico) {
    return (historico || "")
        .replace(/\d+([./-]\d+)*/g, " ")
        .replace(/\s+/g, " ")
        .trim();
}

/**
 * Create a rule from the line, with a live preview (debounce 400 ms).
 * Saving requires a preview without errors and a non-generic key.
 */
export class DialogRegra extends Component {
    static template = "gz_conciliacao.DialogRegra";
    static components = { Dialog, RecordSelector };
    static props = { close: Function, model: Object, linha: Object, aoSalvar: { type: Function, optional: true } };

    setup() {
        const linha = this.props.linha;
        const det = this.props.model.detalhe;
        const rateio = this.props.model.propostas.lancar.rateio[0] || {};
        this.state = useState({
            texto: textoFixo(linha.historico),
            sentido: Number(linha.valor) < 0 ? "saida" : "entrada",
            valorOp: "qualquer",
            valorMin: "",
            valorMax: "",
            soEstaConta: true,
            account_id: rateio.account_id || false,
            partner_id: rateio.partner_id || false,
            modo: "sugerir",
            usarDocumento: Boolean(det?.linha?.documento),
            previa: null,
            valsPrevia: "",
            previaErro: null,
            carregando: false,
            enviando: false,
        });
        // 2611 (owner): the rule repeats the WHOLE posting of this line — each split line as a
        // percentage of the amount (the last one closes 100%), with its cost centers.
        this.divisao = this._divisao(this.props.model.propostas.lancar.rateio || []);
        this.journalId = det?.linha?.journal?.id || false;
        this.documento = det?.linha?.documento || "";
        this.seqPrevia = 0;
        this.previaDepois = useDebounced(() => this.atualizarPrevia(), 400);
        // Ctrl+Enter saves and applies (decision §4.2), also from a field.
        useHotkey("control+enter", () => this.salvar(), { bypassEditableProtection: true });
        onWillStart(() => this.atualizarPrevia());
    }

    _divisao(rateio) {
        const total = rateio.reduce((t, r) => t + Math.abs(Number(r.valor) || 0), 0);
        let usado = 0;
        return rateio.map((r, i) => {
            let pct = 100;
            if (rateio.length > 1 && total > 0) {
                pct = i === rateio.length - 1
                    ? Math.round((100 - usado) * 100) / 100
                    : Math.round((Math.abs(Number(r.valor) || 0) / total) * 10000) / 100;
                usado += pct;
            }
            return {
                account_id: r.account_id || false,
                partner_id: r.partner_id || false,
                product_id: r.product_id || false,
                pct,
                analytic: distribuicaoDe(r.analiticos),
            };
        });
    }

    /** "60% → account A (cost centers…)" lines of the split, for the summary in the dialog. */
    get resumoDivisao() {
        return this.divisao.length > 1 || this.divisao.some((d) => Object.keys(d.analytic).length);
    }

    /**
     * Rule values in the exact §2.4 shape (`services/regras.py` refuses unknown
     * keys). The amount operator of the form maps to the engine's: "equal to"
     * is `between` with min = max.
     */
    get vals() {
        const s = this.state;
        const linha = this.props.linha;
        let valor = {};
        if (s.valorOp !== "qualquer") {
            const min = Math.abs(parseFloat(String(s.valorMin).replace(",", ".")) || 0);
            const max =
                s.valorOp === "igual" ? min : Math.abs(parseFloat(String(s.valorMax || s.valorMin).replace(",", ".")) || 0);
            valor = { op: "between", min, max };
        }
        return {
            linha_id: linha.id,
            nome: s.texto.trim(),
            condicoes: {
                texto: s.texto.trim(),
                sentido: s.sentido,
                valor,
                journal_ids: s.soEstaConta && this.journalId ? [this.journalId] : [],
                documento: s.usarDocumento ? this.documento : "",
                partner_ids: [],
            },
            acao: {
                linhas: (this.divisao.length ? this.divisao : [{ pct: 100, analytic: {} }]).map((d, i) => ({
                    // the first line follows the fields of the dialog (account, partner)
                    account_id: (i === 0 ? s.account_id : d.account_id) || false,
                    partner_id: (i === 0 ? s.partner_id : d.partner_id) || false,
                    product_id: d.product_id || false,
                    // one line: 100% of what is left; a split: % of the BANK LINE ("percentage"
                    // in a rule is of the remaining balance — 60/40 would book 60/16)
                    amount_type: this.divisao.length > 1 ? "percentage_st_line" : "percentage",
                    amount_string: String(d.pct),
                    analytic: d.analytic || {},
                })),
            },
            destino: s.modo === "sugerir" ? "sugerir" : "pronto",
            trigger: s.modo === "automatico" ? "auto_reconcile" : "manual",
            company_ids: linha.empresa ? [linha.empresa.id] : [],
        };
    }

    get previaAtual() {
        return Boolean(this.state.previa && this.state.valsPrevia === JSON.stringify(this.vals));
    }

    get podeSalvar() {
        const p = this.state.previa;
        return Boolean(
            p &&
                p.token &&
                this.previaAtual &&
                !p.generica &&
                !(p.erros || []).length &&
                this.state.account_id &&
                !this.state.enviando &&
                !this.state.carregando
        );
    }

    get textoPendentes() {
        return _t("%s pending line(s) now", this.state.previa?.pendentes?.total || 0);
    }

    alterar(campo, valor) {
        this.state[campo] = valor;
        this.previaDepois();
    }

    async atualizarPrevia() {
        if (!this.state.texto.trim()) {
            this.state.previa = null;
            return;
        }
        const vals = this.vals;
        const assinatura = JSON.stringify(vals);
        const seq = ++this.seqPrevia;
        this.state.carregando = true;
        try {
            const previa = await this.props.model.regraPrevia(vals);
            if (seq !== this.seqPrevia) {
                return;
            }
            this.state.previa = previa;
            this.state.valsPrevia = assinatura;
            this.state.previaErro = null;
        } catch (error) {
            if (seq === this.seqPrevia) {
                this.state.previa = null;
                this.state.previaErro = mensagemErro(error).mensagem;
            }
        } finally {
            if (seq === this.seqPrevia) {
                this.state.carregando = false;
            }
        }
    }

    async salvar() {
        if (!this.podeSalvar) {
            return;
        }
        this.state.enviando = true;
        try {
            // The token was issued for exactly these values (T11: same vals, same user).
            const vals = { ...JSON.parse(this.state.valsPrevia), previa_token: this.state.previa.token };
            const res = await this.props.model.regraSalvar(vals, true);
            this.props.close();
            this.props.model.notificar(
                _t("Rule saved. %s pending line(s) now follow it.", res?.aplicadas || 0),
                "success"
            );
            if (this.props.aoSalvar) {
                // 2611: from the "Create rule" checkbox — the line is confirmed now (it refreshes)
                await this.props.aoSalvar();
            } else {
                await this.props.model.recarregar();
            }
        } catch (error) {
            this.state.previaErro = mensagemErro(error).mensagem;
        } finally {
            this.state.enviando = false;
        }
    }
}
