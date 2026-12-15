import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { dinheiro, dinheiroComSinal } from "./formatos";

/**
 * Extrato − Selecionado = Falta.  Pure display: `soma` comes from the model
 * (`model.soma`), which is also what enables the main button.
 */
export class BarraSoma extends Component {
    static template = "gz_conciliacao.BarraSoma";
    static props = {
        soma: Object, // {extrato, selecionado, falta, ok}
        moeda: { optional: true },
    };

    fmt(valor) {
        return Math.round((Number(valor) || 0) * 100) === 0
            ? dinheiro(0, this.props.moeda)
            : dinheiroComSinal(valor, this.props.moeda);
    }

    get zerada() {
        return Math.round(this.props.soma.falta * 100) === 0;
    }

    get anuncio() {
        if (this.zerada) {
            return _t("Nothing missing, you can confirm.");
        }
        if (this.props.soma.ok) {
            return _t("Difference handled, you can confirm.");
        }
        return _t("Missing %s.", dinheiro(Math.abs(this.props.soma.falta), this.props.moeda));
    }
}
