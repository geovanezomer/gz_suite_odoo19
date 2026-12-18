import { Component, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { useService } from "@web/core/utils/hooks";
import { dinheiro } from "./formatos";

/**
 * "Classify as…" for the selected lines without a document (cash coding with
 * a lock). Several accounts split each line by percentage (T10 item 14: the
 * percentages must add up to 100).
 */
export class DialogClassificar extends Component {
    static template = "gz_conciliacao.DialogClassificar";
    static components = { Dialog, RecordSelector };
    static props = { close: Function, model: Object, ids: Array };

    setup() {
        this.state = useState({
            linhas: [this.novaLinha(100)],
            enviando: false,
        });
    }

    novaLinha(percentual) {
        return { account_id: false, partner_id: false, analytic_account_id: false, percentual };
    }

    get comCandidato() {
        const ids = new Set(this.props.ids);
        return this.props.model.linhas.filter(
            (l) => ids.has(l.id) && ["casar", "transferir", "intercompany"].includes(l.acao_principal?.acao)
        ).length;
    }

    get dividido() {
        return this.state.linhas.length > 1;
    }

    get somaPercentual() {
        return Math.round(this.state.linhas.reduce((s, l) => s + (Number(l.percentual) || 0), 0) * 100) / 100;
    }

    get valido() {
        const contas = this.state.linhas.every((l) => l.account_id);
        return contas && (!this.dividido || this.somaPercentual === 100);
    }

    adicionar() {
        const resto = Math.max(100 - this.somaPercentual, 0);
        this.state.linhas.push(this.novaLinha(resto));
    }

    remover(indice) {
        if (this.dividido) {
            this.state.linhas.splice(indice, 1);
        }
    }

    onPercentual(linha, ev) {
        linha.percentual = parseFloat(String(ev.target.value).replace(",", ".")) || 0;
    }

    async salvar() {
        if (!this.valido || this.state.enviando || this.comCandidato) {
            return;
        }
        this.state.enviando = true;
        const rateio = this.state.linhas.map((l) => {
            const item = {
                account_id: l.account_id,
                partner_id: l.partner_id || null,
                analytic_distribution: l.analytic_account_id ? { [String(l.analytic_account_id)]: 100 } : {},
            };
            if (this.dividido) {
                item.percentual = Number(l.percentual) || 0;
            }
            return item;
        });
        const res = await this.props.model.classificarLote(this.props.ids, rateio);
        this.state.enviando = false;
        if (res) {
            this.props.close();
        }
    }
}

/** Footer: n selected · sum · Confirm (⇧Enter) · Classify as… · Later · Clear. */
export class BarraLote extends Component {
    static template = "gz_conciliacao.BarraLote";
    static props = { model: Object, onAdiar: Function, onConfirmar: Function };

    setup() {
        this.model = useState(this.props.model);
        this.dialog = useService("dialog");
    }

    get n() {
        return this.model.selecionadas.length;
    }

    get soma() {
        return dinheiro(this.model.somaSelecionadas, this.model.linhasSelecionadas[0]?.moeda);
    }

    /** Done tab: the batch bar undoes instead of confirming (§4.3 flow 8). */
    get abaFeitas() {
        return this.model.filtros.aba === "feitas";
    }

    /** CONC12: Complete tab — fill the blank product/partner of the selected lines. */
    get abaCompletar() {
        return this.model.filtros.aba === "completar";
    }

    async completar() {
        const res = await this.model.completarLote([...this.model.selecionadas]);
        if (res) {
            this.model.limparSelecao();
        }
    }

    /** Tooltip of the disabled bulk undo for an Operator (translatable: not a template literal). */
    get tituloDesfazer() {
        return this.n > 1 && !this.model.isGestor ? _t("Undoing several lines needs a Manager") : "";
    }

    confirmar() {
        this.props.onConfirmar([...this.model.selecionadas]);
    }

    desfazer() {
        const ids = [...this.model.selecionadas];
        this.dialog.add(ConfirmationDialog, {
            title: _t("Undo %s reconciliation(s)", ids.length),
            body: _t(
                "%(n)s line(s), total %(total)s, go back to Pending. The journal items are unmatched and the engine learns that these decisions were wrong.",
                { n: ids.length, total: this.soma }
            ),
            confirmLabel: _t("Undo"),
            confirm: async () => {
                const res = await this.model.desfazer(ids, _t("Undone in batch from the reconciliation screen"));
                if (res) {
                    this.model.limparSelecao();
                }
            },
            cancel: () => {},
        });
    }

    classificar() {
        this.dialog.add(DialogClassificar, { model: this.model, ids: [...this.model.selecionadas] });
    }
}
