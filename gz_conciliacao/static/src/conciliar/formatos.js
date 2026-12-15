import { deserializeDate, formatDate } from "@web/core/l10n/dates";
import { formatMonetary } from "@web/views/fields/formatters";

/** Small display helpers shared by the workspace components. */

export function idMoeda(moeda) {
    if (typeof moeda === "number") {
        return moeda;
    }
    return moeda?.id || undefined;
}

export function dinheiro(valor, moeda) {
    return formatMonetary(Number(valor) || 0, { currencyId: idMoeda(moeda) });
}

/** Signed amount: "+100.00" / "−1,181.25" (sign is also text, not only colour). */
export function dinheiroComSinal(valor, moeda) {
    const n = Number(valor) || 0;
    const texto = formatMonetary(Math.abs(n), { currencyId: idMoeda(moeda) });
    return `${n < 0 ? "−" : "+"}${texto}`;
}

export function dataCurta(valor) {
    if (!valor) {
        return "";
    }
    const d = deserializeDate(valor);
    return d.isValid ? formatDate(d, { format: "dd/MM" }) : String(valor);
}

export function dataLonga(valor) {
    if (!valor) {
        return "";
    }
    const d = deserializeDate(valor);
    return d.isValid ? formatDate(d) : String(valor);
}
