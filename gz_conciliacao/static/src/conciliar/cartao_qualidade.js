import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

/**
 * "Quality" strip (T13 metrics, last 30 days): precision of Ready, one-click
 * rate, automatic share and old pending lines. Read only; the details are in
 * "⋯ More › Quality (pivot)".
 */
export class CartaoQualidade extends Component {
    static template = "gz_conciliacao.CartaoQualidade";
    static props = { model: Object, onDetalhes: Function };

    setup() {
        this.model = useState(this.props.model);
    }

    get q() {
        return this.model.painelInfo?.qualidade || null;
    }

    get visivel() {
        const q = this.q;
        return Boolean(q && ((q.contagens?.decisoes || 0) > 0 || (q.pendencias_idade?.mais_30d || 0) > 0));
    }

    pct(valor) {
        return valor === null || valor === undefined ? "—" : `${valor}%`;
    }

    get disjuntorLigado() {
        return Object.values(this.q?.disjuntor || {}).some(Boolean);
    }

    get itens() {
        const q = this.q;
        return [
            { codigo: "verde", rotulo: _t("Ready precision"), valor: this.pct(q.precisao_verde) },
            { codigo: "um_clique", rotulo: _t("One click"), valor: this.pct(q.um_clique) },
            {
                codigo: "auto",
                rotulo: _t("Automatic"),
                valor: `${this.pct(q.automatico?.pct)} · ${_t("%s undone", q.automatico?.desfeitas || 0)}`,
            },
            { codigo: "antigas", rotulo: _t("Pending > 30 days"), valor: String(q.pendencias_idade?.mais_30d || 0) },
        ];
    }
}
