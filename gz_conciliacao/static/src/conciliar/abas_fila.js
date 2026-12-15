import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";

/** Pending · Ready · Waiting for pair · Later · Done · To review (Manager only). */
export class AbasFila extends Component {
    static template = "gz_conciliacao.AbasFila";
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
    }

    get abas() {
        const abas = [
            { codigo: "pendentes", rotulo: _t("Pending") },
            { codigo: "prontos", rotulo: _t("Ready"), icone: "fa-check" },
            { codigo: "aguardando_par", rotulo: _t("Waiting for pair"), icone: "fa-exchange" },
            { codigo: "depois", rotulo: _t("Later"), icone: "fa-clock-o" },
            { codigo: "feitas", rotulo: _t("Done") },
        ];
        // T10: `contadores.revisar` only comes for a Manager.
        if (this.model.isGestor || this.model.contadores.revisar !== undefined) {
            abas.push({ codigo: "revisar", rotulo: _t("To review"), icone: "fa-flag" });
        }
        return abas;
    }
}
