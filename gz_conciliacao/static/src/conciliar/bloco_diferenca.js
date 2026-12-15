import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { useFocoCampo } from "./foco_campo";
import { dinheiro } from "./formatos";

/**
 * "The difference of X is:" options come from `simular` (§2.4). A material
 * difference pre-selects "Leave open on the item"; writing it off needs the
 * Manager group and a justification.
 */
export class BlocoDiferenca extends Component {
    static template = "gz_conciliacao.BlocoDiferenca";
    static components = { RecordSelector };
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.blocoRef = useFocoCampo(() => this.model, "diferenca", "bloco");
        this.state = useState({ outra: false });
    }

    get proposta() {
        return this.model.propostas.casar;
    }

    get falta() {
        return dinheiro(Math.abs(this.model.soma.falta), this.model.linhaAtual?.moeda);
    }

    get material() {
        return this.model.diferencaMaterial;
    }

    /** Options from the server; "leave open" is always offered. */
    get opcoes() {
        const servidor = this.model.simulacao?.diferenca?.opcoes || [];
        const opcoes = servidor.map((o, i) => ({
            chave: `s${i}`,
            modo: o.modo || "baixar",
            account_id: o.account_id || null,
            rotulo: o.rotulo,
            sugerida: Boolean(o.sugerida),
            natureza: o.natureza || null,
        }));
        if (!opcoes.some((o) => o.modo === "parcial")) {
            opcoes.push({ chave: "parcial", modo: "parcial", account_id: null, rotulo: _t("Leave open on the item") });
        }
        return opcoes;
    }

    /** The option the company's settings point to for this case (one card, pre-chosen). */
    get sugerida() {
        return this.opcoes.find((o) => o.sugerida) || null;
    }

    get outras() {
        const s = this.sugerida;
        return this.opcoes.filter((o) => !s || o.chave !== s.chave);
    }

    /** "paid more" / "received less"… — the direction says what kind of difference it is. */
    get sentido() {
        const soma = this.model.soma;
        const mais = Math.abs(soma.extrato) > Math.abs(soma.selecionado);
        const saida = soma.sinal < 0;
        if (saida) {
            return mais ? _t("paid more") : _t("paid less");
        }
        return mais ? _t("received more") : _t("received less");
    }

    /** Short name of an option (the nature); the full text stays in the tooltip. */
    nome(opcao) {
        if (opcao.modo === "adiantamento") {
            return _t("Advance");
        }
        if (opcao.modo === "parcial") {
            return _t("Leave open");
        }
        return (opcao.rotulo || "").split(" → ")[0];
    }

    conta(opcao) {
        const partes = (opcao.rotulo || "").split(" → ");
        return partes.length > 1 ? partes.slice(1).join(" → ") : "";
    }

    icone(opcao) {
        if (opcao.modo === "adiantamento") {
            return "fa-forward";
        }
        if (opcao.modo === "parcial") {
            return "fa-hourglass-half";
        }
        return {
            juros_pagos: "fa-clock-o",
            juros_recebidos: "fa-clock-o",
            tarifa: "fa-university",
            desconto_obtido: "fa-tag",
            desconto_concedido: "fa-tag",
            arredondamento: "fa-dot-circle-o",
        }[opcao.natureza] || "fa-book";
    }

    get companyId() {
        return this.model.linhaAtual?.empresa?.id;
    }

    get dominioConta() {
        return this.companyId ? [["company_ids", "in", [this.companyId]]] : [];
    }

    marcada(opcao) {
        const d = this.proposta.diferenca;
        return !this.state.outra && d.modo === opcao.modo && (d.account_id || null) === opcao.account_id;
    }

    bloqueada(opcao) {
        return opcao.modo === "baixar" && this.material && !this.model.isGestor;
    }

    escolher(opcao) {
        this.state.outra = false;
        this.model.definirDiferenca(opcao.modo, opcao.account_id);
    }

    escolherOutra() {
        this.state.outra = true;
        this.model.definirDiferenca("baixar", null);
    }

    onOutraConta(id) {
        this.model.definirDiferenca("baixar", id || null);
    }
}
