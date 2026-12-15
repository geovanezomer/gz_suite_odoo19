/** @odoo-module **/
/**
 * INCORPORADO de `baha_form_ux` 19.0.1.0.0 (Bahrom Najmiddinov,
 * LGPL-3) em 07/09/2026, com uma mudança: respeita a configuração.
 *
 * O original aplica o patch sempre. Aqui ele só age quando o Form UX
 * está ligado — a mensagem detalhada de campos obrigatórios faz parte
 * do mesmo conjunto de melhorias, e ligar metade seria confuso.
 *
 * O patch em si vale ser lido: em vez de mexer no renderer, ele
 * CLICA no link de navegação que o próprio `Notebook` do core marca
 * como `o_page_invalid`. Assim o core continua sendo a autoridade
 * sobre qual aba está inválida, e a melhoria sobrevive a mudanças
 * internas dele. É o padrão que a gente também segue.
 */
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { Record } from "@web/model/relational_model/record";

/**
 * Make "Missing required fields" actionable: name the fields, open the
 * notebook tab holding the first one, and scroll it into view.
 *
 * Core raises a bare "Missing required fields" and relies on the red styling
 * on the field itself to say which. That only works for a field you can see.
 * On a long sheet, or on an unopened notebook tab, the message is a dead end.
 *
 * Core does already work out which tabs contain invalid fields - `Notebook`
 * tags those nav links `o_page_invalid` (`core/notebook/notebook.js`,
 * `computeInvalidPages`) - it just never navigates to them. So the tab switch
 * below clicks core's own nav link rather than reaching into the renderer:
 * core stays the authority on which page is invalid and on how to activate a
 * page, and this keeps working if either changes.
 *
 * All DOM work is best-effort and wrapped: a future markup change should cost
 * the convenience, never the save.
 */

// Beyond this the notification turns into a wall of text; the styling on the
// fields carries the rest.
const MAX_LISTED = 6;

// Enough passes to walk into a notebook nested inside a notebook - the inner
// nav links do not exist in the DOM until the outer page is activated.
const MAX_TAB_PASSES = 3;

function nextFrame() {
    return new Promise((resolve) => window.requestAnimationFrame(() => resolve()));
}

/** The form the user is actually looking at: a dialog wins over the sheet behind it. */
function activeFormRoot() {
    return (
        document.querySelector(".modal.show .o_form_view") ||
        document.querySelector(".o_form_view")
    );
}

/**
 * Open the tab holding the first invalid field, then scroll to it.
 */
async function revealFirstInvalidField() {
    // The notification fires before the re-render that paints the invalid
    // classes, so wait for the frame that adds them.
    await nextFrame();

    let root = activeFormRoot();
    if (!root) {
        return;
    }

    for (let pass = 0; pass < MAX_TAB_PASSES; pass++) {
        // An invalid page that is already active needs no click; one that is
        // not is the tab to open. Nested notebooks appear only after their
        // parent page is activated, hence the loop.
        const navLink = root.querySelector(".o_notebook .nav-link.o_page_invalid:not(.active)");
        if (!navLink) {
            break;
        }
        navLink.click();
        await nextFrame();
        root = activeFormRoot() || root;
    }

    const field = root.querySelector(".o_field_widget.o_field_invalid");
    if (!field) {
        return;
    }

    const rect = field.getBoundingClientRect();
    const onScreen = rect.top >= 0 && rect.bottom <= window.innerHeight;
    if (!onScreen) {
        const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        field.scrollIntoView({ block: "center", behavior: reduced ? "auto" : "smooth" });
    }

    // `preventScroll` so focusing does not fight the smooth scroll above.
    // `.o_radio_input` because a radio group is one of the widgets that has no
    // `.o_input` at all - the case that started this.
    const control = field.querySelector(
        "input.o_input, textarea.o_input, .o_input_dropdown input, .o_radio_input, .form-check-input, input, textarea, select"
    );
    control?.focus({ preventScroll: true });
}

patch(Record.prototype, {
    _displayInvalidFieldNotification() {
        // Respeita a configuração: sem o Form UX ligado, o
        // comportamento do Odoo fica intacto.
        if (!session.gz_form_ux) {
            return super._displayInvalidFieldNotification();
        }
        try {
            revealFirstInvalidField();
        } catch {
            // Convenience only - never let it interfere with the message.
        }

        const names = [...(this._invalidFields || [])];
        if (!names.length) {
            // Invalid for a reason that is not a named field - let core speak.
            return super._displayInvalidFieldNotification(...arguments);
        }

        // `fields[name].string` is the model's label, not the one the arch may
        // have overridden with `string="..."`; the record has no view context
        // to consult. They agree in the overwhelming majority of cases, and a
        // slightly different label still points at the right field.
        const labels = names.map((name) => this.fields[name]?.string || name);
        const listed = labels.slice(0, MAX_LISTED).join(", ");
        const message =
            labels.length > MAX_LISTED
                ? _t("%(fields)s and %(count)s more", {
                      fields: listed,
                      count: labels.length - MAX_LISTED,
                  })
                : listed;

        // Plain text, never markup: these labels come from the database, and
        // rendering them as HTML would make a field label an injection point.
        return this.model.notification.add(message, {
            title: _t("Missing required fields"),
            type: "danger",
        });
    },
});
