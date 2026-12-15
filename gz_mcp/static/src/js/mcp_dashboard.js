/** @odoo-module **/

/**
 * Client action do painel do MCP Gateway.
 *
 * O XML (views/ai_hub_dashboard_views.xml) declara uma ir.actions.client
 * com tag "mcp_gateway_dashboard". Sem o registro abaixo o webclient
 * levanta KeyNotFoundError ao abrir o menu — foi exatamente o que
 * acontecia enquanto o modulo nao tinha pasta static/.
 *
 * Os dados vem de ai.dashboard.get_dashboard_data(), que nao itera self
 * e por isso aceita ser chamado sobre recordset vazio.
 */

import { Component, onWillUnmount, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

// Intervalo de atualizacao automatica. get_dashboard_data faz varios
// search_count e uma consulta crua; 30s e o menor intervalo que nao
// transforma o painel aberto numa carga constante no banco.
const INTERVALO_MS = 30000;

export class McpDashboard extends Component {
    static template = "gz_mcp.McpDashboard";
    // Aceita qualquer prop: o action_service injeta um conjunto que varia
    // entre versoes, e declarar a lista fixa quebraria na proxima.
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");

        this.state = useState({
            carregando: true,
            erro: null,
            dados: null,
            atualizadoEm: null,
        });

        onWillStart(() => this.carregar());

        // Pausa quando a aba perde o foco: painel esquecido aberto numa
        // aba de fundo faria a consulta rodar a noite inteira.
        this.aoTrocarVisibilidade = () => {
            if (document.hidden) {
                this.pararRelogio();
            } else {
                this.iniciarRelogio();
                this.carregar(true);
            }
        };
        document.addEventListener("visibilitychange", this.aoTrocarVisibilidade);
        this.iniciarRelogio();

        onWillUnmount(() => {
            this.pararRelogio();
            document.removeEventListener("visibilitychange", this.aoTrocarVisibilidade);
        });
    }

    iniciarRelogio() {
        this.pararRelogio();
        this.temporizador = setInterval(() => this.carregar(true), INTERVALO_MS);
    }

    pararRelogio() {
        if (this.temporizador) {
            clearInterval(this.temporizador);
            this.temporizador = null;
        }
    }

    /**
     * @param {boolean} silencioso true no refresh automatico: mantem os
     *   numeros antigos na tela em vez de piscar o esqueleto de carga.
     */
    async carregar(silencioso = false) {
        if (!silencioso) {
            this.state.carregando = true;
        }
        try {
            const dados = await this.orm.call("ai.dashboard", "get_dashboard_data", [[]]);
            this.state.dados = dados;
            this.state.erro = null;
            this.state.atualizadoEm = new Date().toLocaleTimeString();
        } catch (erro) {
            // Falha no refresh automatico nao apaga os dados ja exibidos.
            this.state.erro =
                erro?.data?.message || erro?.message || String(erro);
        } finally {
            this.state.carregando = false;
        }
    }

    get dados() {
        return this.state.dados || {};
    }

    // ── Navegacao ────────────────────────────────────────────────────────

    abrirLista(model, nome, domain = []) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: nome,
            res_model: model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain,
            target: "current",
        });
    }

    abrirProvedores() {
        this.abrirLista("ai.provider", _t("Provedores"), [["active", "=", true]]);
    }

    abrirFerramentas() {
        this.abrirLista("ai.tool", _t("Ferramentas"), [["active", "=", true]]);
    }

    abrirLogs() {
        this.abrirLista("ai.tool.log", _t("Chamadas de ferramenta"));
    }

    abrirSessoes() {
        this.abrirLista("ai.session", _t("Sessoes MCP"), [
            ["state", "=", "initialized"],
        ]);
    }

    abrirConsentimentos() {
        this.abrirLista("ai.consent", _t("Consentimentos pendentes"), [
            ["state", "=", "pending"],
        ]);
    }

    // ── Apresentacao ─────────────────────────────────────────────────────

    classeStatus(status) {
        const mapa = {
            success: "text-success",
            ok: "text-success",
            connected: "text-success",
            error: "text-danger",
            failed: "text-danger",
            pending: "text-warning",
            unchecked: "text-muted",
        };
        return mapa[status] || "text-muted";
    }
}

registry.category("actions").add("mcp_gateway_dashboard", McpDashboard);
