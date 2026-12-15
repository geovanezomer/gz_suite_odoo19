/** @odoo-module **/

/**
 * Painel por perfil da clínica (upgrade clínico, tarefa R1).
 *
 * Ação cliente `gz_clinica.painel`. A tela só APRESENTA: abas, cartões,
 * semáforo, fórmula e o domínio do clique vêm prontos de
 * `gz.clinica.indicadores.gz_painel` (backend decide, frontend
 * apresenta). Sem gráfico, de propósito: cada cartão abre a lista que
 * resolve o problema.
 */

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

const COR_SEMAFORO = { verde: "Verde", amarelo: "Amarelo", vermelho: "Vermelho" };

export class PainelClinica extends Component {
    static template = "gz_clinica.Painel";

    // Ação cliente recebe estas quatro props do Odoo 19; declarar todas
    // mantém a validação do OWL útil (padrão do gz_financeiro_br).
    static props = {
        action: { type: Object, optional: true },
        actionId: { type: [Number, Boolean], optional: true },
        updateActionState: { type: Function, optional: true },
        className: { type: String, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = useState({
            carregando: true,
            erro: false,
            dados: null,
            perfil: null,
            referencia: null,
        });
        // Resposta atrasada de um clique anterior não sobrescreve a atual.
        this.pedido = 0;
        onWillStart(() => this.carregar());
    }

    async carregar() {
        const meu = ++this.pedido;
        this.state.carregando = true;
        this.state.erro = false;
        try {
            const dados = await this.orm.call("gz.clinica.indicadores", "gz_painel", [], {
                perfil: this.state.perfil,
                referencia: this.state.referencia,
            });
            if (meu !== this.pedido) {
                return;
            }
            this.state.dados = dados;
            this.state.perfil = dados.perfil;
        } catch (erro) {
            if (meu === this.pedido) {
                this.state.erro =
                    erro?.data?.message || erro?.message || "Não foi possível carregar o painel.";
            }
        } finally {
            if (meu === this.pedido) {
                this.state.carregando = false;
            }
        }
    }

    trocarPerfil(perfil) {
        if (perfil !== this.state.perfil) {
            this.state.perfil = perfil;
            this.carregar();
        }
    }

    // ── Seletor de mês ────────────────────────────────────────────────
    get mostraMes() {
        // A recepção olha o dia; o mês vale para gestão e consultório.
        return Boolean(this.state.dados?.perfil && this.state.dados.perfil !== "recepcao");
    }

    get podeAvancar() {
        const periodo = this.state.dados?.periodo;
        return Boolean(periodo) && periodo.inicio.slice(0, 7) < periodo.hoje.slice(0, 7);
    }

    mudarMes(delta) {
        const [ano, mes] = this.state.dados.periodo.inicio.split("-").map(Number);
        const alvo = new Date(ano, mes - 1 + delta, 1);
        const mm = String(alvo.getMonth() + 1).padStart(2, "0");
        this.state.referencia = `${alvo.getFullYear()}-${mm}-01`;
        this.carregar();
    }

    // ── Cartões ───────────────────────────────────────────────────────
    abrir(item) {
        if (item.acao) {
            this.actionService.doAction(item.acao);
        }
    }

    teclaAbrir(ev, item) {
        if (ev.key === "Enter") {
            this.abrir(item);
        }
    }

    numero(valor, casas = 0) {
        return Number(valor).toLocaleString("pt-BR", {
            minimumFractionDigits: casas,
            maximumFractionDigits: casas,
        });
    }

    valorCartao(cartao) {
        if (cartao.valor_texto) {
            return cartao.valor_texto;
        }
        const valor = cartao.valor;
        if (valor === null || valor === undefined || valor === false) {
            return "—";
        }
        switch (cartao.formato) {
            case "pct":
                return `${this.numero(valor, 1)}%`;
            case "brl":
                return `R$ ${this.numero(valor, 2)}`;
            case "min":
                return `${this.numero(valor)} min`;
            case "int":
                return this.numero(valor);
            default:
                return String(valor);
        }
    }

    comparacaoTexto(cartao) {
        const variacao = cartao.comparacao;
        const seta = variacao > 0 ? "▲" : variacao < 0 ? "▼" : "=";
        return `${seta} ${this.numero(Math.abs(variacao), 1)}% vs. mês anterior`;
    }

    temComparacao(cartao) {
        return cartao.comparacao !== null && cartao.comparacao !== undefined;
    }

    classeCartao(cartao) {
        const classes = [];
        if (cartao.semaforo) {
            classes.push(`o_gz_painel_sem_${cartao.semaforo}`);
        }
        if (cartao.acao) {
            classes.push("o_gz_painel_clicavel");
        }
        return classes.join(" ");
    }

    rotuloSemaforo(cartao) {
        return cartao.semaforo ? `Semáforo: ${COR_SEMAFORO[cartao.semaforo] || cartao.semaforo}` : "";
    }
}

registry.category("actions").add("gz_clinica.painel", PainelClinica);
