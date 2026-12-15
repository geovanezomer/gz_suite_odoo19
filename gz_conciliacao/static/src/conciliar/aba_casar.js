import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { Pager } from "@web/core/pager/pager";
import { useDebounced } from "@web/core/utils/timing";
import { parseMonetary } from "@web/views/fields/parsers";
import { Operation } from "@web/model/relational_model/operation";
import { BlocoDiferenca } from "./bloco_diferenca";
import { LIMITE_CANDIDATOS } from "./conciliar_model";
import { useFocoCampo } from "./foco_campo";
import { dataCurta, dinheiro } from "./formatos";

/** Candidate grid (`buscar_candidatos`), editable "amount to use", sum and difference. */
export class AbaCasar extends Component {
    static template = "gz_conciliacao.AbaCasar";
    static components = { BlocoDiferenca, Pager };
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.limite = LIMITE_CANDIDATOS;
        this.buscaRef = useFocoCampo(() => this.model, "busca", "busca");
        this.buscarDepois = useDebounced((texto) => this.model.buscarCandidatos(texto, 0), 300);
        onWillStart(() => {
            this.model.buscarCandidatos("", 0);
        });
    }

    get proposta() {
        return this.model.propostas.casar;
    }

    get moeda() {
        return this.model.linhaAtual?.moeda;
    }

    /** Selected items first (even when outside the current search), then results. */
    get linhasGrade() {
        const vistos = new Set();
        const linhas = [];
        for (const id of this.proposta.aml_ids) {
            const item = this.proposta.itens[id];
            if (item) {
                linhas.push(item);
                vistos.add(id);
            }
        }
        for (const item of this.model.candidatos.lista) {
            if (!vistos.has(item.aml_id)) {
                linhas.push(item);
            }
        }
        return linhas;
    }

    get irmas() {
        return this.proposta.linhas_irmas
            .map((id) => this.model.linhas.find((l) => l.id === id))
            .filter(Boolean);
    }

    get mostrarDiferenca() {
        return this.proposta.aml_ids.length > 0 && Math.round(this.model.soma.falta * 100) !== 0;
    }

    selecionado(item) {
        return this.proposta.aml_ids.includes(item.aml_id);
    }

    fmt(valor) {
        return dinheiro(valor, this.moeda);
    }

    data(valor) {
        return dataCurta(valor);
    }

    valorUsado(item) {
        return this.fmt(this.model.valorUsado(item.aml_id) / 100);
    }

    textoReservado(item) {
        return _t("Suggested for the line of %s", dataCurta(item.reservado_por?.data));
    }

    onBusca(ev) {
        this.buscarDepois(ev.target.value);
    }

    onValor(item, ev) {
        const texto = ev.target.value.trim();
        if (!texto) {
            this.model.definirValorUsado(item.aml_id, null);
            return;
        }
        try {
            let valor = parseMonetary(texto, { allowOperation: true });
            if (valor instanceof Operation) {
                valor = valor.compute(this.model.valorUsado(item.aml_id) / 100);
            }
            if (!Number.isNaN(valor)) {
                this.model.definirValorUsado(item.aml_id, valor);
            }
        } catch {
            // Invalid expression: keep the previous value.
        }
        ev.target.value = this.valorUsado(item);
    }

    onPager({ offset }) {
        return this.model.buscarCandidatos(this.model.candidatos.busca, offset);
    }
}
