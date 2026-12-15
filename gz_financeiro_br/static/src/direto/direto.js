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

export class FluxoDiretoDashboard extends Component {
    static template = "gz_financeiro_br.FluxoDireto";
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        className: { type: String, optional: true },
        updateActionState: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            ano: new Date().getFullYear(),
            granularidade: "mensal",
            incluirPrevisto: true,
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
                "gz.fluxo.direto.report",
                "get_dashboard_data",
                [],
                {
                    ano: this.state.ano,
                    granularidade: this.state.granularidade,
                    incluir_previsto: this.state.incluirPrevisto,
                }
            );
        } catch (erro) {
            this.state.erro =
                erro?.data?.message ||
                erro?.message ||
                "Não foi possível calcular a demonstração. Verifique se há lançamentos publicados no período.";
        } finally {
            this.state.carregando = false;
        }
    }

    async trocarGranularidade(valor) {
        if (valor === this.state.granularidade) {
            return;
        }
        this.state.granularidade = valor;
        await this.carregar();
    }

    async trocarAno(ev) {
        this.state.ano = parseInt(ev.target.value, 10);
        await this.carregar();
    }

    async alternarPrevisto() {
        this.state.incluirPrevisto = !this.state.incluirPrevisto;
        await this.carregar();
    }

    // ------------------------------------------------------------------
    // Formatação
    // ------------------------------------------------------------------
    get simbolo() {
        return this.state.dados?.moeda || "R$";
    }

    fmt(valor) {
        if (!valor) {
            return "–";
        }
        const sinal = valor < 0 ? "-" : "";
        return `${sinal}${this.simbolo} ${MOEDA.format(Math.abs(valor))}`;
    }

    fmtCurto(valor) {
        return `${this.simbolo} ${COMPACTO.format(valor || 0)}`;
    }

    classe(valor) {
        if (!valor) {
            return "is-zero";
        }
        return valor > 0 ? "is-entrada" : "is-saida";
    }

    // ------------------------------------------------------------------
    // Curva do saldo de caixa
    // ------------------------------------------------------------------
    get curva() {
        const pontos = this.state.dados?.curva || [];
        if (pontos.length < 2) {
            return null;
        }
        if (this._cache && this._cache.origem === pontos) {
            return this._cache.valor;
        }

        const largura = 1000;
        const altura = 300;
        const pad = { topo: 18, direita: 20, base: 34, esquerda: 82 };
        const areaL = largura - pad.esquerda - pad.direita;
        const areaA = altura - pad.topo - pad.base;

        const valores = pontos.map((p) => p.saldo);
        let min = Math.min(...valores, 0);
        let max = Math.max(...valores, 0);
        if (max === min) {
            max = min + 1;
        }
        const folga = (max - min) * 0.14;
        min -= folga;
        max += folga;

        const x = (i) => pad.esquerda + (i / (pontos.length - 1)) * areaL;
        const y = (v) => pad.topo + areaA - ((v - min) / (max - min)) * areaA;

        const linha = pontos
            .map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(2)},${y(p.saldo).toFixed(2)}`)
            .join(" ");
        const base = (pad.topo + areaA).toFixed(2);
        const area = `${linha} L${x(pontos.length - 1).toFixed(2)},${base} L${x(0).toFixed(2)},${base} Z`;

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

        const marcadores = pontos.map((p, i) => ({
            cx: x(i).toFixed(2),
            cy: y(p.saldo).toFixed(2),
            negativo: p.saldo < 0,
            futuro: p.futuro,
            rotulo: `${p.rotulo}: ${this.fmt(p.saldo)}`,
        }));

        const datas = pontos.map((p, i) => ({
            x: x(i).toFixed(2),
            rotulo: p.rotulo,
        }));

        const valor = {
            largura,
            altura,
            linha,
            area,
            grade,
            marcadores,
            datas,
            base,
            zeroY: min < 0 && max > 0 ? y(0).toFixed(2) : null,
            temNegativo: valores.some((v) => v < 0),
        };
        this._cache = { origem: pontos, valor };
        return valor;
    }
}

registry
    .category("actions")
    .add("gz_financeiro_br.fluxo_direto", FluxoDiretoDashboard);
