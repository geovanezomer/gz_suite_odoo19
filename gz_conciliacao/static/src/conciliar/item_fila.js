import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { NIVEIS } from "./conciliar_model";
import { dataCurta, dataLonga, dinheiro, dinheiroComSinal } from "./formatos";

/** One statement line in the queue (`role="option"`). */
export class ItemFila extends Component {
    static template = "gz_conciliacao.ItemFila";
    static props = {
        linha: Object,
        focada: Boolean,
        selecionada: Boolean,
        emVoo: Boolean,
        mostrarEmpresa: Boolean,
        compacta: Boolean,
        onFocar: Function,
        onSelecionar: Function,
    };

    get nivel() {
        return NIVEIS[this.props.linha.exibicao] || null;
    }

    /**
     * Badge when there is no display level: only a pending line is still
     * "calculating" (T10 item 1); reconciled / postponed / waiting lines have
     * their own state badge.
     */
    get seloEstado() {
        const estado = this.props.linha.estado;
        if (this.nivel) {
            return null;
        }
        if (estado === "conciliada") {
            return { classe: "o_gzc_selo_feita", icone: "fa-check-circle", rotulo: _t("Reconciled") };
        }
        if (estado === "adiada") {
            return { classe: "o_gzc_selo_sem", icone: "fa-clock-o", rotulo: _t("Later") };
        }
        if (estado === "aguardando_par") {
            return { classe: "o_gzc_selo_confira", icone: "fa-exchange", rotulo: _t("Waiting for pair") };
        }
        return { classe: "o_gzc_selo_calculando", icone: "fa-circle-o-notch fa-spin", rotulo: _t("Calculating…") };
    }

    get dataCurta() {
        return dataCurta(this.props.linha.data);
    }

    get valor() {
        return dinheiroComSinal(this.props.linha.valor, this.props.linha.moeda);
    }

    get entrada() {
        return Number(this.props.linha.valor) > 0;
    }

    /** Full sentence for screen readers: date, text, direction, amount, level, summary. */
    get rotuloAcessivel() {
        const l = this.props.linha;
        const partes = [
            dataLonga(l.data),
            l.historico,
            this.entrada ? _t("incoming") : _t("outgoing"),
            dinheiro(Math.abs(Number(l.valor) || 0), l.moeda),
            this.nivel ? this.nivel.rotulo : this.seloEstado.rotulo,
            l.resumo || "",
        ];
        if (this.props.mostrarEmpresa && l.empresa?.sigla) {
            partes.unshift(l.empresa.sigla);
        }
        return partes.filter(Boolean).join(", ");
    }

    onClick(ev) {
        if (ev.target.closest(".o_gzc_item_check")) {
            return;
        }
        this.props.onFocar(this.props.linha.id);
    }
}
