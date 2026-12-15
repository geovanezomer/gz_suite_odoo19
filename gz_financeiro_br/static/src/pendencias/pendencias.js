/** @odoo-module **/

/**
 * Pendências do financeiro.
 *
 * O painel responde "como estamos"; esta tela responde "o que preciso
 * fazer". São perguntas diferentes, e misturá-las numa tela só faria as
 * duas piorarem.
 */

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class PendenciasFinanceiro extends Component {
    static template = "gz_financeiro_br.Pendencias";

    // Ação cliente recebe props do Odoo, e `props = {}` as recusa —
    // mesmo defeito que derrubou o PainelFinanceiro. O OWL valida props
    // em modo debug: com objeto vazio, qualquer chave estoura a tela
    // inteira.
    //
    // O Odoo 19 entrega quatro a toda ação em
    // `registry.category("actions")`: action, actionId,
    // updateActionState e className. Nenhuma é usada aqui, mas todas
    // precisam ser declaradas.
    //
    // `*` aceitaria qualquer chave e esconderia erro de digitação no dia
    // em que passássemos props de verdade; declarar as quatro documenta
    // o contrato e mantém a validação útil.
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        updateActionState: { type: Function, optional: true },
        className: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            carregando: true,
            erro: false,
            dados: null,
            aberto: {},
        });
        onWillStart(() => this.carregar());
    }

    async carregar() {
        this.state.carregando = true;
        this.state.erro = false;
        try {
            this.state.dados = await this.orm.call(
                "gz.pendencias.financeiro",
                "get_pendencias",
                []
            );
            // O primeiro bloco abre sozinho: é o de maior volume, e
            // abrir tudo fechado obrigaria um clique antes de qualquer
            // informação útil aparecer.
            const primeiro = this.state.dados?.blocos?.[0];
            if (primeiro) {
                this.state.aberto[primeiro.codigo] = true;
            }
        } catch (erro) {
            this.state.erro =
                erro?.message?.data?.message ||
                erro?.message ||
                "Não foi possível carregar as pendências.";
        } finally {
            this.state.carregando = false;
        }
    }

    alternar(codigo) {
        this.state.aberto[codigo] = !this.state.aberto[codigo];
    }

    get simbolo() {
        return this.state.dados?.moeda || "R$";
    }

    fmt(valor) {
        return `${this.simbolo} ${Number(valor || 0).toLocaleString("pt-BR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        })}`;
    }

    /** Abre o registro específico. */
    abrir(item) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: item.res_model,
            res_id: item.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    }

    /** Abre a lista completa daquele tipo de pendência. */
    async abrirLista(bloco) {
        if (!bloco.acao) {
            return;
        }
        try {
            await this.action.doAction(bloco.acao);
        } catch {
            // Ação de módulo não instalado: silenciar é melhor que um
            // erro técnico para quem só queria ver a lista.
        }
    }
}

registry
    .category("actions")
    .add("gz_financeiro_br.pendencias", PendenciasFinanceiro);
