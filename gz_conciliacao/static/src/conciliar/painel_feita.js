import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { dinheiro } from "./formatos";

/**
 * CONC12 — Done panel: what the reconciliation booked (account, product, partner, who, when,
 * channel), the versions (an undone one struck), Correct (in place or undo + redo, as the
 * preview says) and Undo with one button and a one-tap reason. All writes go through the
 * model, which only calls `gzc.api`.
 */
export class PainelFeita extends Component {
    static template = "gz_conciliacao.PainelFeita";
    static components = { RecordSelector };
    static props = { model: Object, onAbrirLancamento: Function };

    setup() {
        this.model = useState(this.props.model);
    }

    get feita() {
        return this.model.detalhe?.feita || null;
    }

    get estado() {
        return this.model.feita;
    }

    get linhas() {
        return this.feita?.gravado?.linhas || [];
    }

    get natureza() {
        return this.linhas.filter((l) => l.natureza);
    }

    get liquidez() {
        return this.feita?.gravado?.liquidez || null;
    }

    get companyId() {
        return this.model.linhaAtual?.empresa?.id;
    }

    get dominioConta() {
        return this.companyId ? [["company_ids", "in", [this.companyId]]] : [];
    }

    get dominioEmpresa() {
        return this.companyId ? [["company_id", "in", [this.companyId, false]]] : [];
    }

    get textoCaminho() {
        const previa = this.estado.previa;
        if (!previa?.caminho) {
            return "";
        }
        if (previa.caminho === "no_lugar") {
            return _t("Same entry and number, changed in place.");
        }
        return _t("Same entry and number, undone and booked again (%s).", (previa.porque || []).join(", "));
    }

    get rotuloDesfazer() {
        return this.feita?.desfazer_volta_versao
            ? _t("Undo the correction (back to the previous version)")
            : _t("Undo (back to Pending)");
    }

    get naFilaCompletar() {
        return this.model.filtros.aba === "completar" || (this.feita?.falta || []).length > 0;
    }

    valor(item, campo) {
        const alt = this.estado.alteracoes[item.aml_id];
        return alt && campo in alt ? alt[campo] : item[campo];
    }

    analitico(item) {
        const dist = this.valor(item, "analytic_distribution") || {};
        const ids = Object.keys(dist);
        return ids.length ? parseInt(ids[0], 10) : false;
    }

    definirAnalitico(item, id) {
        this.model.alterarCorrecao(item.aml_id, "analytic_distribution", id ? { [String(id)]: 100 } : {});
    }

    falta(item) {
        return item.natureza && !(item.product_id && item.partner_id);
    }

    fmt(valor) {
        return valor ? dinheiro(valor, this.model.linhaAtual?.moeda) : "";
    }

    abrirLancamento() {
        const moveId = this.model.detalhe?.linha?.move_id;
        if (moveId) {
            this.props.onAbrirLancamento(moveId);
        }
    }

    completar() {
        const linha = this.model.linhaAtual;
        if (linha) {
            this.model.completarLote([linha.id]);
        }
    }
}
