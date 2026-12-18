import { Component, useEffect, useState } from "@odoo/owl";
import { RecordSelector } from "@web/core/record_selectors/record_selector";
import { parseMonetary } from "@web/views/fields/parsers";
import { useFocoCampo } from "./foco_campo";
import { analiticosFecham } from "./conciliar_model";
import { dinheiro } from "./formatos";
import { _t } from "@web/core/l10n/translation";

/**
 * Post to an account: account / partner / product / analytic (one analytic
 * account at 100 %, Phase 1) / description, with "Split (S)".
 */
export class AbaLancar extends Component {
    static template = "gz_conciliacao.AbaLancar";
    static components = { RecordSelector };
    static props = { model: Object };

    setup() {
        this.model = useState(this.props.model);
        this.contaRef = useFocoCampo(() => this.model, "editar", "conta");
        // Rows that arrive with a product (rule, learned pattern): learn the product's account
        // once, so a different account is flagged like when the user picks the product.
        useEffect(
            () => {
                this.proposta.rateio.forEach((r, i) => {
                    if (r.product_id && r.conta_produto === undefined) {
                        this.carregarContaDoProduto(i, r.product_id, false);
                    }
                });
            },
            () => [this.model.linhaAtual?.id, this.proposta.rateio.map((r) => r.product_id || 0).join(",")]
        );
    }

    get proposta() {
        return this.model.propostas.lancar;
    }

    /** CONC12: the dry run of the current posting ("What will be booked"), if any. */
    get previa() {
        const p = this.model.previaLancar;
        return p && (p.linhas_lancamento || []).length ? p : null;
    }

    get companyId() {
        return this.model.linhaAtual?.empresa?.id;
    }

    get dominioConta() {
        return this.companyId ? [["company_ids", "in", [this.companyId]]] : [];
    }

    get dominioEmpresa() {
        return this.companyId ? [["company_id", "in", [this.companyId, false]]] : [];
    }

    /**
     * Usual categories as one-click chips: on a line without suggestion, and also on a
     * "Check" posting, to swap the proposed account in one click (rubric item 7, "Check with
     * an account change" in ≤ 3 interactions). The account already proposed is left out.
     */
    get categorias() {
        const todas = this.model.detalhe?.categorias_habituais || [];
        if (this.semSugestao) {
            return todas;
        }
        if (this.proposta.rateio.length !== 1) {
            return [];
        }
        const atual = this.proposta.rateio[0].account_id;
        return todas.filter((cat) => cat.id !== atual);
    }

    get semSugestao() {
        return this.model.nivel === "sem";
    }

    get moeda() {
        return this.model.linhaAtual?.moeda;
    }

    fmt(valor) {
        return dinheiro(valor, this.moeda);
    }

    atualizar(indice, campo, valor) {
        this.model.atualizarRateio(indice, { [campo]: valor || false });
        if (campo === "product_id") {
            // The product defines the account (as on an invoice): fill it in.
            this.carregarContaDoProduto(indice, valor, true);
            return;
        }
        if (campo === "account_id" && valor && this.proposta.rateio.length === 1) {
            // Account chosen (U3 "E, choose, Enter"): the keyboard goes back to the queue,
            // so the next Enter confirms instead of being swallowed by the field.
            this.model.focoPedido++;
        }
    }

    /**
     * Account of the product on this line (expense out, income in). With ``preencher`` the
     * row's account becomes the product's; ``conta_produto`` stays on the row (screen only,
     * never sent) to flag a different account. ``false`` = the product has no account.
     */
    async carregarContaDoProduto(indice, productId, preencher) {
        const r = this.proposta.rateio[indice];
        if (!r) {
            return;
        }
        if (!productId) {
            r.conta_produto = undefined;
            return;
        }
        r.conta_produto = null; // loading
        const conta = await this.model.contaDoProduto(productId);
        const atual = this.proposta.rateio[indice];
        if (!atual || atual.product_id !== productId) {
            return; // the product changed meanwhile
        }
        atual.conta_produto = conta || false;
        if (conta && preencher && atual.account_id !== conta.id) {
            this.model.atualizarRateio(indice, { account_id: conta.id });
        }
    }

    divergente(r) {
        return Boolean(r.conta_produto && r.account_id && r.account_id !== r.conta_produto.id);
    }

    rotuloConta(conta) {
        return conta ? [conta.codigo, conta.nome].filter(Boolean).join(" ") : "";
    }

    usarContaDoProduto(indice) {
        const r = this.proposta.rateio[indice];
        if (r?.conta_produto) {
            this.model.atualizarRateio(indice, { account_id: r.conta_produto.id });
        }
    }

    usarCategoria(categoria) {
        this.model.atualizarRateio(0, { account_id: categoria.id });
        // Like picking the account in the field: the next Enter confirms the line.
        this.model.focoPedido++;
    }

    // 2611: cost centers with percentages
    onPct(indice, pos, ev) {
        const valor = parseFloat(String(ev.target.value).replace(",", "."));
        this.model.atualizarAnalitico(indice, pos, { pct: Number.isNaN(valor) ? 0 : Math.max(valor, 0) });
    }

    fechaAnalitico(r) {
        return analiticosFecham(r.analiticos);
    }

    textoAnalitico(r) {
        const soma = (r.analiticos || []).filter((a) => a.id)
            .reduce((s, a) => s + (Number(a.pct) || 0), 0);
        const total = Math.round(soma * 100) / 100;
        return this.fechaAnalitico(r)
            ? _t("Total %s%% — each cost center gets its share of the amount.", total)
            : _t("Total %s%%: the cost centers must add up to 100%% to confirm.", total);
    }

    onValor(indice, ev) {
        const valor = parseMonetary(ev.target.value || "0");
        if (!Number.isNaN(valor)) {
            this.model.atualizarRateio(indice, { valor: Math.abs(valor) });
        }
        ev.target.value = this.fmt(this.proposta.rateio[indice].valor);
    }

    onRotulo(indice, ev) {
        this.model.atualizarRateio(indice, { rotulo: ev.target.value });
    }

    procurarConta() {
        this.model.trocarAbaPainel("casar");
        this.model.pedirFocoCampo("busca");
    }
}
