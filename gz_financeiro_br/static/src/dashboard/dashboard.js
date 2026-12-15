/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const MOEDA = new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
});

const COMPACTO = new Intl.NumberFormat("pt-BR", {
    notation: "compact",
    maximumFractionDigits: 1,
});

export class FluxoProjetadoDashboard extends Component {
    static template = "gz_financeiro_br.Dashboard";
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        className: { type: String, optional: true },
        updateActionState: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({
            periodo: 60,
            carregando: true,
            erro: null,
            dados: null,
        });
        onWillStart(() => this.carregar());
    }

    async carregar() {
        this.state.carregando = true;
        this.state.erro = null;
        try {
            this.state.dados = await this.orm.call(
                "gz.fluxo.projetado.report",
                "get_dashboard_data",
                [],
                { dias: this.state.periodo }
            );
        } catch (erro) {
            this.state.erro =
                erro?.data?.message ||
                erro?.message ||
                "Não foi possível carregar os dados. Verifique se há lançamentos publicados.";
        } finally {
            this.state.carregando = false;
        }
    }

    async trocarPeriodo(dias) {
        if (dias === this.state.periodo) {
            return;
        }
        this.state.periodo = dias;
        await this.carregar();
    }

    abrirLancamento(moveId) {
        if (!moveId) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "account.move",
            res_id: moveId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    /**
     * Abre a lista por trás de uma pendência de prontidão.
     *
     * O domínio vem do servidor junto com o item. Sem ele, o operador
     * saberia que há 12 títulos sem vencimento e não teria como chegar
     * neles — que é a diferença entre um aviso e uma tarefa.
     */
    abrirPendencia(item) {
        if (!item || !item.model) {
            return;
        }
        this.action.doAction({
            type: "ir.actions.act_window",
            name: item.titulo,
            res_model: item.model,
            domain: item.domain || [],
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
            context: { create: false },
        });
    }

    // ------------------------------------------------------------------
    // Formatação
    // ------------------------------------------------------------------
    get simbolo() {
        return this.state.dados?.moeda || "R$";
    }

    fmt(valor) {
        return `${this.simbolo} ${MOEDA.format(valor || 0)}`;
    }

    fmtCurto(valor) {
        return `${this.simbolo} ${COMPACTO.format(valor || 0)}`;
    }

    classeValor(valor) {
        if (!valor) {
            return "is-zero";
        }
        return valor > 0 ? "is-entrada" : "is-saida";
    }

    // ------------------------------------------------------------------
    // Barras semanais — altura relativa ao maior movimento do período
    // ------------------------------------------------------------------
    get barras() {
        const semanas = this.state.dados?.semanas || [];
        const teto = Math.max(
            1,
            ...semanas.map((s) => Math.max(s.total_entradas, s.total_saidas))
        );
        return semanas.map((semana) => ({
            rotulo: `S${semana.indice}`,
            periodo: semana.periodo,
            entradas: semana.total_entradas,
            saidas: semana.total_saidas,
            alturaEntrada: (semana.total_entradas / teto) * 100,
            alturaSaida: (semana.total_saidas / teto) * 100,
        }));
    }

    get tetoBarras() {
        const semanas = this.state.dados?.semanas || [];
        return Math.max(
            0,
            ...semanas.map((s) => Math.max(s.total_entradas, s.total_saidas))
        );
    }

    // ------------------------------------------------------------------
    // Curva de projeção em SVG puro
    // ------------------------------------------------------------------
    get curva() {
        const pontos = this.state.dados?.projecao || [];
        if (pontos.length < 2) {
            return null;
        }
        // O template lê este getter várias vezes por render; sem cache o
        // cálculo inteiro rodaria a cada acesso.
        if (this._curvaCache && this._curvaCache.origem === pontos) {
            return this._curvaCache.valor;
        }

        const largura = 1000;
        const altura = 280;
        const pad = { topo: 16, direita: 16, base: 30, esquerda: 78 };
        const areaL = largura - pad.esquerda - pad.direita;
        const areaA = altura - pad.topo - pad.base;

        const valores = pontos.map((p) => p.saldo);
        let min = Math.min(...valores, 0);
        let max = Math.max(...valores);
        if (max === min) {
            max = min + 1;
        }
        const folga = (max - min) * 0.12;
        min -= folga;
        max += folga;

        const x = (i) => pad.esquerda + (i / (pontos.length - 1)) * areaL;
        const y = (v) => pad.topo + areaA - ((v - min) / (max - min)) * areaA;

        const linha = pontos.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(2)},${y(p.saldo).toFixed(2)}`).join(" ");
        const area = `${linha} L${x(pontos.length - 1).toFixed(2)},${(pad.topo + areaA).toFixed(2)} L${x(0).toFixed(2)},${(pad.topo + areaA).toFixed(2)} Z`;

        // grade horizontal
        const grade = [];
        for (let i = 0; i <= 4; i++) {
            const valor = min + ((max - min) / 4) * i;
            grade.push({
                y: y(valor).toFixed(2),
                x1: pad.esquerda,
                x2: largura - pad.direita,
                rotulo: this.fmtCurto(valor),
            });
        }

        // marcações de data a cada ~ 1/6 do período
        const passo = Math.max(1, Math.floor(pontos.length / 6));
        const marcas = [];
        for (let i = 0; i < pontos.length; i += passo) {
            const [, mes, dia] = pontos[i].data.split("-");
            marcas.push({ x: x(i).toFixed(2), rotulo: `${dia}/${mes}` });
        }

        // linha do zero, se o saldo chegar a ficar negativo
        const linhaZero = min < 0 && max > 0 ? y(0).toFixed(2) : null;

        const valor = {
            largura,
            altura,
            linha,
            area,
            grade,
            marcas,
            linhaZero,
            baseY: (pad.topo + areaA).toFixed(2),
            hojeX: x(0).toFixed(2),
            hojeY: y(pontos[0].saldo).toFixed(2),
            fimX: x(pontos.length - 1).toFixed(2),
            fimY: y(pontos[pontos.length - 1].saldo).toFixed(2),
            pontoMinimo: Math.min(...valores),
        };
        this._curvaCache = { origem: pontos, valor };
        return valor;
    }

    // O getter alertaSaldoNegativo foi removido: o servidor passou a
    // devolver ponto_minimo, que traz o primeiro dia negativo E o quanto
    // o caixa afunda. Calcular no cliente duplicaria a regra, e as duas
    // cópias divergiriam na primeira mudança.
}

registry.category("actions").add("gz_financeiro_br.dashboard", FluxoProjetadoDashboard);
