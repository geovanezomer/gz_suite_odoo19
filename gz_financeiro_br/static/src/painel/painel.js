/** @odoo-module **/

/**
 * Painel financeiro.
 *
 * Segue o padrão do gz_financeiro_br: ir.actions.client, componente
 * OWL, gráficos em SVG puro.
 *
 * Por que SVG e não uma biblioteca de gráficos: são três formas — curva,
 * barra e donut. Uma dependência de Chart.js ou similar para isso é peso
 * que se paga em cada atualização do Odoo, e o SVG dá controle total
 * sobre o resultado visual, que é o ponto deste painel.
 */

import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef,
         useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class PainelFinanceiro extends Component {
    static template = "gz_financeiro_br.Painel";

    // AÇÃO CLIENTE RECEBE PROPS DO ODOO, e `props = {}` as recusa.
    //
    // O OWL valida props em modo debug: com um objeto vazio, qualquer
    // chave passada derruba a tela inteira com "Invalid props for
    // component 'PainelFinanceiro': unknown key 'action'".
    //
    // O Odoo 19 entrega quatro props a toda ação registrada em
    // `registry.category("actions")`:
    //   action              — o registro ir.actions.client
    //   actionId            — o id dele
    //   updateActionState   — callback para persistir estado na URL
    //   className           — classe CSS do container
    //
    // Nenhuma é usada aqui, mas todas precisam ser DECLARADAS. O `*`
    // aceitaria qualquer chave e esconderia um erro de digitação num
    // dia em que passássemos props de verdade; declarar as quatro
    // documenta o contrato e mantém a validação útil.
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        updateActionState: { type: Function, optional: true },
        className: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        // Gráfico do fluxo semanal: Chart.js do próprio Odoo 19.
        this.canvasFluxo = useRef("gFluxo");
        this.graficoFluxo = null;
        this.fluxoDesenhado = null;
        onMounted(() => this.desenharFluxo());
        onPatched(() => this.desenharFluxo());
        onWillUnmount(() => this.graficoFluxo && this.graficoFluxo.destroy());
        this.notification = useService("notification");
        this.state = useState({
            dre: null,
            dreErro: false,
            fcSeries: null,
            fcErro: false,
            carregando: true,
            erro: false,
            meses: 12,
            periodo: null,
            dados: null,
        });
        onWillStart(() => this.carregar());
    }

    async carregar() {
        this.state.carregando = true;
        this.state.erro = false;
        try {
            this.state.dados = await this.orm.call(
                "gz.painel.financeiro",
                "get_painel_data",
                [],
                { meses: this.state.meses, periodo: this.state.periodo }
            );
        } catch (erro) {
            this.state.erro = erro?.message?.data?.message || erro?.message
                || "Não foi possível carregar o painel.";
        } finally {
            this.state.carregando = false;
        }
        // DRE gerencial à parte: se ela demorar ou falhar, o painel já
        // abriu e só o card dela mostra a mensagem.
        this.carregarDre();
        this.carregarFluxoSemanal();
    }

    async carregarFluxoSemanal() {
        // Uma chamada: o servidor descobre as empresas selecionadas e
        // devolve uma série por empresa (o Odoo 19 não tem serviço
        // `company` no navegador).
        try {
            await loadBundle("web.chartjs_lib");
            this.state.fcSeries = await this.orm.call(
                "gz.painel.financeiro", "get_fluxo_semanal_empresas", [], { dias: 60 });
            this.state.fcErro = false;
        } catch (erro) {
            this.state.fcErro = erro?.message?.data?.message || erro?.message
                || "Não foi possível carregar o fluxo semanal.";
        }
    }

    get temFluxo() {
        const s = this.state.fcSeries || [];
        return s.length > 0 && s[0].semanas.length > 0;
    }

    fmtEixo(v) {
        const a = Math.abs(v);
        const txt = a >= 1e6 ? (a / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mi"
            : a >= 1e3 ? (a / 1e3).toLocaleString("pt-BR", { maximumFractionDigits: 0 }) + " mil"
            : a.toLocaleString("pt-BR", { maximumFractionDigits: 0 });
        return (v < 0 ? "−R$ " : "R$ ") + txt;
    }

    desenharFluxo() {
        const canvas = this.canvasFluxo.el;
        const series = this.state.fcSeries;
        if (!canvas || !this.temFluxo || !window.Chart) {
            if (this.graficoFluxo) { this.graficoFluxo.destroy(); this.graficoFluxo = null; }
            return;
        }
        // Só redesenha quando os DADOS mudam — o painel se atualiza por
        // vários motivos (DRE carregando etc.) e recriar o gráfico a cada
        // um faria a tela piscar.
        if (this.graficoFluxo && this.fluxoDesenhado === series
                && this.graficoFluxo.canvas === canvas) {
            return;
        }
        if (this.graficoFluxo) { this.graficoFluxo.destroy(); }
        const soma = (s, a, b) => (s[a] || 0) + (s[b] || 0);
        const entradas = (s) => soma(s, "entradas_realizadas", "entradas_previstas");
        const saidas = (s) => soma(s, "saidas_realizadas", "saidas_previstas");
        const CORES = ["#1f6f78", "#e07a5f", "#3d405b", "#81b29a", "#b56576",
                       "#457b9d", "#e9c46a", "#6d597a"];
        const base = { tension: 0.3, borderWidth: 2.5, pointRadius: 3,
                       pointHoverRadius: 6, fill: false };
        const semanas = series[0].semanas;
        let datasets;
        if (series.length === 1) {
            datasets = [
                { ...base, label: "Entradas", borderColor: "#2f855a", backgroundColor: "#2f855a",
                  data: semanas.map(entradas) },
                { ...base, label: "Saídas", borderColor: "#c05621", backgroundColor: "#c05621",
                  data: semanas.map(saidas) },
                { ...base, label: "Líquido", borderColor: "#495057", backgroundColor: "#495057",
                  borderDash: [6, 4], data: semanas.map((s) => entradas(s) - saidas(s)) },
            ];
        } else {
            datasets = series.map((serie, i) => ({
                ...base, label: serie.nome, borderColor: CORES[i % CORES.length],
                backgroundColor: CORES[i % CORES.length],
                data: serie.semanas.map((s) => entradas(s) - saidas(s)),
            }));
            datasets.push({ ...base, label: "Grupo", borderColor: "#212529",
                backgroundColor: "#212529", borderDash: [6, 4], borderWidth: 2,
                data: semanas.map((_s, i) => series.reduce((t, serie) =>
                    t + (serie.semanas[i] ? entradas(serie.semanas[i]) - saidas(serie.semanas[i]) : 0), 0)) });
        }
        this.graficoFluxo = new window.Chart(canvas, {
            type: "line",
            data: { labels: semanas.map((s) => s.rotulo), datasets },
            options: {
                responsive: true, maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: { position: "top", labels: { usePointStyle: true, boxWidth: 8 } },
                    tooltip: {
                        callbacks: {
                            title: (itens) => semanas[itens[0].dataIndex].periodo || itens[0].label,
                            label: (ctx) => " " + ctx.dataset.label + ": R$ " + this.fmtDre(ctx.parsed.y),
                        },
                    },
                },
                scales: {
                    y: {
                        ticks: { callback: (v) => this.fmtEixo(v), maxTicksLimit: 6 },
                        grid: { color: (ctx) => ctx.tick && ctx.tick.value === 0 ? "#868e96" : "#eef0f2",
                                lineWidth: (ctx) => ctx.tick && ctx.tick.value === 0 ? 1.5 : 1 },
                    },
                    x: { ticks: { maxRotation: 0, autoSkip: true, autoSkipPadding: 12 },
                         grid: { display: false } },
                },
            },
        });
        this.fluxoDesenhado = series;
    }

    fmtMil(valor) {
        const txt = (Math.abs(valor) / 1000).toLocaleString("pt-BR", {
            minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " mil";
        return (valor < 0 ? "−" : "+") + txt;
    }

    async carregarDre() {
        try {
            this.state.dre = await this.orm.call(
                "gz.painel.financeiro", "get_painel_dre", [], { periodo: this.state.periodo });
            this.state.dreErro = false;
        } catch (erro) {
            this.state.dreErro = erro?.message?.data?.message || erro?.message
                || "Não foi possível carregar a DRE gerencial.";
        }
    }

    async abrirDreLancamentos(chave) {
        const acao = await this.orm.call(
            "gz.painel.financeiro", "action_painel_dre_lancamentos", [chave],
            { periodo: this.state.periodo });
        if (acao) {
            await this.action.doAction(acao);
        }
    }

    fmtDre(valor) {
        if (valor === null || valor === undefined) {
            return "—";
        }
        const txt = Math.abs(valor).toLocaleString("pt-BR", {
            minimumFractionDigits: 2, maximumFractionDigits: 2 });
        return valor < -0.004 ? "(" + txt + ")" : txt;
    }

    pctDre(valor) {
        return valor === null || valor === undefined ? "—"
            : valor.toFixed(1).replace(".", ",") + "%";
    }

    /** O seletor do topo (02/10/2026): mês anterior, este mês ou janela. */
    get opcoesPeriodo() {
        return [
            { chave: "anterior", rotulo: "Mês anterior" },
            { chave: "atual", rotulo: "Este mês" },
            { chave: "3", rotulo: "3 meses" },
            { chave: "6", rotulo: "6 meses" },
            { chave: "12", rotulo: "12 meses" },
            { chave: "24", rotulo: "24 meses" },
        ];
    }

    get periodoAtivo() {
        return this.state.dados?.periodo?.chave || this.state.periodo;
    }

    async trocarMes(chave) {
        this.state.periodo = chave || null;
        if (["3", "6", "12", "24"].includes(chave)) {
            this.state.meses = parseInt(chave, 10);
        } else {
            this.state.meses = 12;   // um mês nos cards; o gráfico segue em 12
        }
        await this.carregar();
    }

    async trocarPeriodo(meses) {
        if (meses === this.state.meses) {
            return;
        }
        this.state.meses = meses;
        await this.carregar();
    }

    // ------------------------------------------------------------------
    // Formatação
    // ------------------------------------------------------------------
    get simbolo() {
        return this.state.dados?.moeda || "R$";
    }

    /** Valor no padrão brasileiro, com o símbolo. */
    fmt(valor) {
        const numero = Number(valor || 0);
        return `${this.simbolo} ${numero.toLocaleString("pt-BR", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        })}`;
    }

    /**
     * Forma curta para os cards: 45,2 mil em vez de 45.234,00.
     *
     * Card é para bater o olho. Quem precisa do centavo abre a lista.
     */
    fmtCurto(valor) {
        const numero = Number(valor || 0);
        const absoluto = Math.abs(numero);
        if (absoluto >= 1000000) {
            return `${this.simbolo} ${(numero / 1000000).toLocaleString("pt-BR", {
                maximumFractionDigits: 1,
            })} mi`;
        }
        // Até 100 mil, valor CHEIO com centavos.
        //
        // Uma casa decimal transformava R$ 10.025,00 em "10 mil" — os
        // R$ 25 sumiam, e quem conferia contra o caixa físico achava
        // que faltava dinheiro. Saldo é número que se compara com a
        // gaveta e com o extrato; arredondar esconde justamente a
        // diferença que se procura.
        //
        // Acima de 100 mil o formato curto volta: ali a diferença de
        // centavos não muda decisão nenhuma, e o número inteiro não
        // caberia no card.
        if (absoluto >= 100000) {
            return `${this.simbolo} ${(numero / 1000).toLocaleString("pt-BR", {
                maximumFractionDigits: 1,
            })} mil`;
        }
        return this.fmt(numero);
    }

    fmtVariacao(variacao) {
        if (variacao === null || variacao === undefined) {
            return "";
        }
        const sinal = variacao > 0 ? "+" : "";
        return `${sinal}${variacao.toLocaleString("pt-BR", {
            maximumFractionDigits: 1,
        })}%`;
    }

    /**
     * Classe de cor da variação.
     *
     * `inverter` existe porque despesa subindo é ruim: o mesmo +8% que é
     * verde na receita precisa ser vermelho na despesa. Sem isso, o card
     * de despesa comemoraria o aumento de custo.
     */
    classeVariacao(variacao, inverter) {
        if (!variacao) {
            return "";
        }
        const positivo = inverter ? variacao < 0 : variacao > 0;
        return positivo ? "is-alta" : "is-baixa";
    }

    // ------------------------------------------------------------------
    // Sparkline
    // ------------------------------------------------------------------
    /**
     * Minigráfico de linha para o card.
     *
     * Sem eixo, sem rótulo, sem grade: a leitura é de forma, não de
     * valor. Serve para responder "está subindo ou caindo?" num relance.
     */
    sparkline(serie) {
        const pontos = (serie || []).filter((v) => v !== null);
        if (pontos.length < 2) {
            return null;
        }
        const largura = 120;
        const altura = 34;
        const min = Math.min(...pontos);
        const max = Math.max(...pontos);
        const faixa = max - min || 1;

        const coords = pontos.map((valor, indice) => {
            const x = (indice / (pontos.length - 1)) * largura;
            const y = altura - ((valor - min) / faixa) * (altura - 4) - 2;
            return `${x.toFixed(1)},${y.toFixed(1)}`;
        });

        return {
            largura,
            altura,
            linha: `M ${coords.join(" L ")}`,
            area: `M ${coords.join(" L ")} L ${largura},${altura} L 0,${altura} Z`,
            subindo: pontos[pontos.length - 1] >= pontos[0],
        };
    }

    // ------------------------------------------------------------------
    // Curva de receita x despesa
    // ------------------------------------------------------------------
    get curva() {
        const serie = this.state.dados?.serie || [];
        if (serie.length < 2) {
            return null;
        }
        const largura = 640;
        const altura = 220;
        const margemBaixo = 26;
        const util = altura - margemBaixo - 10;

        const valores = serie.flatMap((m) => [m.receita, m.despesa]);
        const max = Math.max(...valores, 1);

        const caminho = (chave) => {
            const coords = serie.map((mes, indice) => {
                const x = (indice / (serie.length - 1)) * largura;
                const y = altura - margemBaixo - (mes[chave] / max) * util;
                return `${x.toFixed(1)},${y.toFixed(1)}`;
            });
            return {
                linha: `M ${coords.join(" L ")}`,
                area: `M ${coords.join(" L ")} L ${largura},${altura - margemBaixo} L 0,${altura - margemBaixo} Z`,
            };
        };

        return {
            largura,
            altura,
            base: altura - margemBaixo,
            receita: caminho("receita"),
            despesa: caminho("despesa"),
            // Um rótulo a cada dois meses: doze rótulos em 640px se
            // sobrepõem e viram borrão.
            rotulos: serie.map((mes, indice) => ({
                texto: mes.rotulo,
                x: (indice / (serie.length - 1)) * largura,
                mostrar: indice % 2 === 0 || indice === serie.length - 1,
            })),
            pontos: serie.map((mes, indice) => ({
                ...mes,
                x: (indice / (serie.length - 1)) * largura,
                yReceita: altura - margemBaixo - (mes.receita / max) * util,
                yDespesa: altura - margemBaixo - (mes.despesa / max) * util,
            })),
        };
    }

    // ------------------------------------------------------------------
    // Barras de aging
    // ------------------------------------------------------------------
    barras(faixas) {
        const lista = faixas || [];
        const max = Math.max(...lista.map((f) => f.valor), 1);
        return lista.map((faixa) => ({
            ...faixa,
            largura: Math.max((faixa.valor / max) * 100, faixa.valor ? 2 : 0),
        }));
    }

    get agingReceber() {
        return this.barras(this.state.dados?.aging?.receber);
    }

    get agingPagar() {
        return this.barras(this.state.dados?.aging?.pagar);
    }

    // ------------------------------------------------------------------
    // Donut de despesas
    // ------------------------------------------------------------------
    /**
     * Anel em SVG com stroke-dasharray.
     *
     * Mais simples que arcos com `path`: um círculo por fatia, cada um
     * com o traço do tamanho da sua parte e o deslocamento acumulado.
     * Menos matemática, menos chance de erro em ângulo.
     */
    get donut() {
        const dados = this.state.dados?.despesas;
        if (!dados?.itens?.length) {
            return null;
        }
        const raio = 54;
        const circunferencia = 2 * Math.PI * raio;
        let acumulado = 0;

        const fatias = dados.itens.map((item, indice) => {
            const fracao = dados.total ? item.valor / dados.total : 0;
            const fatia = {
                ...item,
                cor: `var(--gz-fatia-${(indice % 6) + 1})`,
                traco: `${(fracao * circunferencia).toFixed(2)} ${circunferencia.toFixed(2)}`,
                deslocamento: (-acumulado * circunferencia).toFixed(2),
            };
            acumulado += fracao;
            return fatia;
        });

        return { raio, circunferencia, fatias, total: dados.total };
    }

    // ------------------------------------------------------------------
    // Navegação
    // ------------------------------------------------------------------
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
     * Abre uma ação por external id, avisando quando ela não existe.
     *
     * O Odoo mostra um diálogo "Ação ausente" que não diz o que fazer.
     * Nomear o botão na mensagem transforma "a ação X não existe" em
     * "este atalho aponta para algo que não está instalado aqui" — que é
     * acionável.
     */
    async abrirAcao(xmlId, contexto, rotulo) {
        try {
            await this.action.doAction(xmlId, {
                additionalContext: contexto || {},
            });
        } catch (erro) {
            this.notification.add(
                `O atalho "${rotulo || xmlId}" aponta para uma tela que não `
                + `está disponível nesta base. O restante do painel continua `
                + `funcionando.`,
                { type: "warning", title: "Atalho indisponível" }
            );
        }
    }

    /**
     * Abre os títulos de uma faixa de vencimento futuro.
     *
     * Acrescenta o corte de "ainda não venceu" para bater com o que a
     * barra mostra — sem isso, o clique traria também os vencidos, e o
     * total da lista não fecharia com o da barra.
     */
    abrirFaixa(codigo, receber) {
        const tipo = receber ? "asset_receivable" : "liability_payable";
        const hoje = new Date().toISOString().slice(0, 10);
        const dominio = [
            ["account_id.account_type", "=", tipo],
            ["parent_state", "=", "posted"],
            ["reconciled", "=", false],
            ["amount_residual", "!=", 0],
            ["date_maturity", ">=", hoje],
        ];
        this.action.doAction({
            type: "ir.actions.act_window",
            name: receber ? "Títulos a receber" : "Títulos a pagar",
            res_model: "account.move.line",
            domain: dominio,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
            context: { create: false },
        });
    }

    /**
     * Abre a lista de títulos vencidos, do lado pedido.
     *
     * O domínio repete o do back-end de propósito: o painel entrega os 8
     * primeiros, e este link precisa levar aos MESMOS critérios. Passar o
     * domínio do servidor para o cliente acoplaria as duas pontas sem
     * ganho — são quatro condições estáveis.
     */
    abrirVencidos(receber) {
        const hoje = new Date().toISOString().slice(0, 10);
        this.action.doAction({
            type: "ir.actions.act_window",
            name: receber ? "A receber vencidos" : "A pagar vencidos",
            res_model: "account.move.line",
            domain: [
                [
                    "account_id.account_type",
                    "=",
                    receber ? "asset_receivable" : "liability_payable",
                ],
                ["parent_state", "=", "posted"],
                ["reconciled", "=", false],
                ["amount_residual", "!=", 0],
                ["date_maturity", "<", hoje],
            ],
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
            context: { create: false },
        });
    }

    /** Abre os lançamentos contábeis. */
    abrirLancamentos() {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: "Lançamentos",
            res_model: "account.move",
            domain: [["state", "=", "posted"]],
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
        });
    }

    /** Abre as despesas de uma conta contábil no mês. */
    abrirConta(accountId) {
        if (!accountId) {
            return;
        }
        const hoje = new Date();
        const inicio = `${hoje.getFullYear()}-${String(hoje.getMonth() + 1).padStart(2, "0")}-01`;
        this.action.doAction({
            type: "ir.actions.act_window",
            name: "Despesas da conta",
            res_model: "account.move.line",
            domain: [
                ["account_id", "=", accountId],
                ["parent_state", "=", "posted"],
                ["date", ">=", inicio],
            ],
            views: [
                [false, "list"],
                [false, "form"],
            ],
            target: "current",
            context: { create: false },
        });
    }
}

registry.category("actions").add("gz_financeiro_br.painel", PainelFinanceiro);
