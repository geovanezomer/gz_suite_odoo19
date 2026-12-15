import { Component, useState } from "@odoo/owl";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { Dialog } from "@web/core/dialog/dialog";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { serializeDate, today } from "@web/core/l10n/dates";
import { RecordSelector } from "@web/core/record_selectors/record_selector";

/** Leave for later: date + reason (required) + optional person in charge. */
export class DialogDepois extends Component {
    static template = "gz_conciliacao.DialogDepois";
    static components = { Dialog, DateTimeInput, RecordSelector };
    static props = {
        close: Function,
        model: Object,
        ids: Array,
        motivoFixo: { type: String, optional: true },
    };

    setup() {
        this.state = useState({
            ate: today().plus({ days: 7 }),
            motivo: this.props.motivoFixo || "",
            responsavel_id: false,
            enviando: false,
        });
        useHotkey("control+enter", () => this.salvar(), { bypassEditableProtection: true });
    }

    get valido() {
        return Boolean(this.state.ate && this.state.motivo.trim());
    }

    async salvar() {
        if (!this.valido || this.state.enviando) {
            return;
        }
        this.state.enviando = true;
        const res = await this.props.model.adiar(
            this.props.ids,
            serializeDate(this.state.ate),
            this.state.motivo.trim(),
            this.state.responsavel_id
        );
        this.state.enviando = false;
        if (res) {
            this.props.close();
        }
    }
}
