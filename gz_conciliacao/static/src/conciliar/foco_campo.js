import { useEffect, useRef } from "@odoo/owl";

const CAMPOS = "input:not([type=hidden]):not([disabled]), textarea, select, button:not([disabled])";

/**
 * Focuses the element of `refName` when the model asks for `alvo`
 * (`model.pedirFocoCampo`). Only refs are used; when the ref wraps a core
 * component (RecordSelector…), the first field *inside that ref* is focused.
 * The request is consumed so a later remount does not steal the focus.
 */
export function useFocoCampo(getModel, alvo, refName) {
    const ref = useRef(refName);
    useEffect(
        (n, pedido) => {
            const el = ref.el;
            if (!n || pedido !== alvo || !el) {
                return;
            }
            const campo = el.matches(CAMPOS) ? el : el.querySelector(CAMPOS);
            if (campo) {
                campo.focus();
                if (typeof campo.select === "function" && campo.tagName === "INPUT") {
                    campo.select();
                }
            }
            getModel().focoCampo.alvo = null;
        },
        () => [getModel().focoCampo.n, getModel().focoCampo.alvo]
    );
    return ref;
}
