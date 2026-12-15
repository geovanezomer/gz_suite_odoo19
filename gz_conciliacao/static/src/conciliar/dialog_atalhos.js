import { Component } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";

/** Keyboard cheat sheet (H). Keys checked against the hotkey service whitelist. */
export const ATALHOS = [
    { teclas: ["↓", "J"], acao: _t("Next line") },
    { teclas: ["↑", "K"], acao: _t("Previous line") },
    { teclas: ["Home", "End"], acao: _t("First / last line") },
    { teclas: ["PageDown", "PageUp"], acao: _t("Next / previous page") },
    { teclas: ["Enter"], acao: _t("Main action of the panel") },
    { teclas: ["Shift+Enter"], acao: _t("Confirm the selected lines") },
    { teclas: ["Space"], acao: _t("Select / unselect the line") },
    { teclas: ["Shift+↓", "Shift+↑"], acao: _t("Extend the selection") },
    { teclas: ["1", "2", "3"], acao: _t("Match / Post / Transfer") },
    { teclas: ["F"], acao: _t("Search an open item") },
    { teclas: ["E"], acao: _t("Edit the proposal") },
    { teclas: ["D"], acao: _t("Difference block") },
    { teclas: ["S"], acao: _t("Split (Post)") },
    { teclas: ["→", "←"], acao: _t("Open / close other possibilities") },
    { teclas: ["R"], acao: _t("Create a rule from the line") },
    { teclas: ["A"], acao: _t("Leave for later") },
    { teclas: ["U"], acao: _t("Undo the last action of the session") },
    { teclas: ["O"], acao: _t("Open the journal entry (Done)") },
    { teclas: ["G"], acao: _t("Go to the filters") },
    { teclas: ["Esc"], acao: _t("Leave the field / clear the selection / close the panel") },
    { teclas: ["H"], acao: _t("This sheet") },
];

export class DialogAtalhos extends Component {
    static template = "gz_conciliacao.DialogAtalhos";
    static components = { Dialog };
    static props = { close: Function };

    setup() {
        this.atalhos = ATALHOS;
    }
}
