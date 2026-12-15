import { Component, useEffect, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { Pager } from "@web/core/pager/pager";
import { centavos } from "./conciliar_model";
import { dinheiro } from "./formatos";
import { ItemFila } from "./item_fila";

/**
 * The queue: `role="listbox"` with `aria-activedescendant`; the listbox keeps
 * the DOM focus, the focused line is only a visual/ARIA state (no
 * DOM queries, only refs).
 */
export class Fila extends Component {
    static template = "gz_conciliacao.Fila";
    static components = { ItemFila, Pager };
    static props = {
        model: Object,
        compacta: Boolean,
        onAbrirLinha: Function,
        onImportar: Function,
        onConfirmarProntos: Function,
    };

    setup() {
        this.model = useState(this.props.model);
        this.listaRef = useRef("lista");
        this.esqueleto = [1, 2, 3, 4, 5, 6, 7, 8];
        // DOM focus follows the model's focus requests (after confirm, J/K…).
        useEffect(
            () => {
                const el = this.listaRef.el;
                if (el && this.model.focoPedido) {
                    if (!el.contains(document.activeElement) || document.activeElement === document.body) {
                        el.focus({ preventScroll: true });
                    }
                }
            },
            () => [this.model.focoPedido]
        );
        // Keep the focused option visible.
        useEffect(
            (id) => {
                const el = this.listaRef.el;
                if (!el || !id) {
                    return;
                }
                const item = [...el.children].find((c) => c.id === `gzc_linha_${id}`);
                if (item && typeof item.scrollIntoView === "function") {
                    item.scrollIntoView({ block: "nearest" });
                }
            },
            () => [this.model.focoId]
        );
    }

    get idAtivo() {
        return this.model.focoId ? `gzc_linha_${this.model.focoId}` : "";
    }

    get nomesEmpresasMarcadas() {
        return this.model.empresasMarcadas.map((e) => e.sigla || e.name || e.nome).join(", ");
    }

    get prontosDaPagina() {
        return this.model.linhas.filter((l) => l.exibicao === "pronto");
    }

    get totalProntos() {
        return dinheiro(
            this.prontosDaPagina.reduce((s, l) => s + centavos(l.valor), 0) / 100,
            this.prontosDaPagina[0]?.moeda
        );
    }

    get diferencaSaldo() {
        return dinheiro(this.model.saldo?.diferenca || 0);
    }

    get textoEmpresasMarcadas() {
        return _t("Companies selected: %s.", this.nomesEmpresasMarcadas || "—");
    }

    onFocar(id) {
        this.model.focar(id);
        this.props.onAbrirLinha(id);
    }

    onSelecionar(id) {
        this.model.alternarSelecao(id);
    }

    onPager({ offset, limit }) {
        return this.model.definirPagina(offset, limit);
    }
}
