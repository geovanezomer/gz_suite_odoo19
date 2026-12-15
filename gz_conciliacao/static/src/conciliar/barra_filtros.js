import { Component, onWillStart, useState } from "@odoo/owl";
import { DateTimeInput } from "@web/core/datetime/datetime_input";
import { deserializeDate, serializeDate } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { SelectMenu } from "@web/core/select_menu/select_menu";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { useDebounced } from "@web/core/utils/timing";
import { useFocoCampo } from "./foco_campo";

/**
 * Accounts · Period · Search. Which companies are shown comes from Odoo's own company
 * switcher (top right); the screen has no company selector of its own.
 */
export class BarraFiltros extends Component {
    static template = "gz_conciliacao.BarraFiltros";
    static components = { SelectMenu, DateTimeInput };
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.orm = useService("orm");
        this.ui = useState(useService("ui"));
        this.state = useState({ busca: this.model.filtros.busca || "", diarios: [], aberto: false });
        this.buscaRef = useFocoCampo(() => this.model, "filtros", "busca");
        this.buscarDepois = useDebounced((valor) => this.model.definirFiltros({ busca: valor }), 300);
        onWillStart(async () => {
            try {
                this.state.diarios = await this.orm.searchRead(
                    "account.journal",
                    [["type", "in", ["bank", "cash"]]],
                    ["display_name", "company_id"],
                    { order: "sequence, id" }
                );
            } catch {
                // The workspace still works without the account list.
                this.state.diarios = [];
            }
        });
    }

    /** Phones: only the search is visible; the other filters fold. */
    get recolhido() {
        return this.ui.isSmall && !this.state.aberto;
    }

    get nFiltros() {
        const f = this.model.filtros;
        return (f.journal_ids.length ? 1 : 0) + (f.periodo.de || f.periodo.ate ? 1 : 0);
    }

    /** Bank/cash accounts of the companies ticked in Odoo's company switcher. */
    get escolhasDiarios() {
        const empresas = user.activeCompanies.filter(Boolean).map((c) => c.id);
        return this.state.diarios
            .filter((d) => !empresas.length || empresas.includes(d.company_id?.[0] ?? d.company_id))
            .map((d) => ({ value: d.id, label: d.display_name }));
    }

    get rotuloDiarios() {
        const ids = this.model.filtros.journal_ids;
        if (ids.length === 1) {
            const diario = this.state.diarios.find((d) => d.id === ids[0]);
            if (diario) {
                return diario.display_name;
            }
        }
        return ids.length ? _t("%s selected", ids.length) : _t("All accounts");
    }

    get de() {
        return this.model.filtros.periodo.de ? deserializeDate(this.model.filtros.periodo.de) : false;
    }

    get ate() {
        return this.model.filtros.periodo.ate ? deserializeDate(this.model.filtros.periodo.ate) : false;
    }

    onDiarios(ids) {
        this.model.definirFiltros({ journal_ids: ids || [] });
    }

    onData(campo, valor) {
        const periodo = { ...this.model.filtros.periodo, [campo]: valor ? serializeDate(valor) : false };
        this.model.definirFiltros({ periodo });
    }

    onBusca(ev) {
        this.state.busca = ev.target.value;
        this.buscarDepois(ev.target.value);
    }

    onBuscaTecla(ev) {
        if (ev.key === "Enter") {
            this.buscarDepois.cancel();
            this.model.definirFiltros({ busca: this.state.busca });
        }
    }
}
