/** @odoo-module **/
/**
 * Caixa da Recepção — um livro caixa: entradas, saídas e saldo.
 *
 * Três botões e nenhuma palavra contábil. A recepção é dona do caixa: abre,
 * lança e fecha; ao fechar, o sistema contabiliza sozinho. Toda regra
 * (saldo, motivo de diferença) está no servidor; aqui só a conversa.
 */
import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useAutofocus, useService } from "@web/core/utils/hooks";

const MODELO = "gz.caixa.dia";

function moeda(valor) {
    return new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(valor || 0);
}

/**
 * O valor em reais do jeito que o balcão digita. UIX-01 (avaliação de 11/11/2026): A MESMA regra
 * da emissão rápida (`gzEmissaoReais.centavos` / `EmissaoRapida._ler_valor`, A3 do 0811m) — antes,
 * `parseFloat("1.500")` lançava R$ 1,50 no livro, sem aviso.
 *   - com vírgula: formato brasileiro, os pontos são milhar ("1.500,00"); até 2 casas;
 *   - sem vírgula e com mais de um ponto: pontos de milhar ("1.500.000");
 *   - sem vírgula e UM ponto seguido de 3 algarismos ("1.500"): AMBÍGUO → NaN (não lança);
 *   - sem vírgula e um ponto com 1–2 casas ("10.50", teclado numérico): decimal.
 * Copiada, não importada: o caixa não depende da emissão. A tabela do teste
 * (`tests/test_caixa_tela.py`) é a mesma do A3.
 */
function lerValor(bruto) {
    let texto = String(bruto || "").replace(/[^0-9,.\-]/g, "");
    if (!texto) {
        return 0;
    }
    const virgula = texto.lastIndexOf(",");
    if (virgula >= 0) {
        const inteiro = texto.slice(0, virgula);
        const casas = texto.slice(virgula + 1);
        if (inteiro.includes(",") || casas.length > 2) {
            return NaN;
        }
        texto = inteiro.replace(/\./g, "") + "." + casas;
    } else if ((texto.match(/\./g) || []).length > 1) {
        texto = texto.replace(/\./g, "");
    } else if (/\.\d{3}$/.test(texto)) {
        return NaN;
    }
    const n = parseFloat(texto);
    return Number.isFinite(n) ? Math.round(n * 100) / 100 : NaN;
}

/** O que a janela diz quando o valor não ficou claro (a frase da emissão). */
const AVISO_VALOR = "Escreva os centavos depois da vírgula (ex.: 1.500,00 ou 1,50).";

export class CaixaRecepcao extends Component {
    static template = "gz_clinica_caixa.CaixaRecepcao";
    static props = { "*": true };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            carregando: true, dados: null, modal: null, erro: null, ocupado: false,
            form: {}, ultimoFechado: null,
        });
        this.moeda = moeda;
        // UIX-06: a janela abre com o foco no campo de valor (ou no motivo, no "desfazer")
        useAutofocus();
        onWillStart(() => this.carregar());
    }

    async carregar() {
        this.state.carregando = true;
        try {
            this.state.dados = await this.orm.call(MODELO, "gz_tela", []);
        } finally {
            this.state.carregando = false;
        }
    }

    // ── Janelas ───────────────────────────────────────────────────────
    abrir(modal, extra = {}) {
        this.state.erro = null;
        this.state.form = Object.assign({ valor: "", descricao: "", motivo: "", categoria: null }, extra);
        this.state.modal = modal;
    }
    fecharJanela() {
        if (!this.state.ocupado) {
            this.state.modal = null;
        }
    }
    get categorias() {
        const d = this.state.dados;
        return d ? d.categorias[this.state.modal === "entrada" ? "entrada" : "saida"] : [];
    }
    get diferencaAbertura() {
        // CLI-3: no primeiro dia da unidade o contado é o saldo de partida — não há diferença
        if (this.state.dados.implantacao) {
            return 0;
        }
        const v = lerValor(this.state.form.valor);
        return Number.isFinite(v) ? Math.round((v - (this.state.dados.saldo_anterior || 0)) * 100) / 100 : 0;
    }
    get diferencaFechamento() {
        const v = lerValor(this.state.form.valor);
        return Number.isFinite(v) ? Math.round((v - (this.state.dados.saldo || 0)) * 100) / 100 : 0;
    }
    get sugestaoRecolher() {
        const d = this.state.dados;
        if (!d || !d.config.sugerir_recolher) {
            return 0;
        }
        const v = lerValor(this.state.form.valor);
        const base = Number.isFinite(v) ? v : d.saldo;
        return Math.max(0, Math.round((base - (d.config.fundo_troco || 0)) * 100) / 100);
    }


    /** UIX-01: o eco do que vai ser gravado, ou por que não grava — antes de clicar. */
    get ecoValor() {
        const texto = String(this.state.form.valor || "").trim();
        if (!texto) {
            return null;
        }
        const v = lerValor(texto);
        if (!Number.isFinite(v)) {
            return { erro: true, texto: AVISO_VALOR };
        }
        const verbo = ["entrada", "saida"].includes(this.state.modal) ? "Vai lançar" : "Vai registrar na gaveta";
        return { erro: false, texto: `${verbo} ${moeda(v)}` };
    }

    /** UIX-06: Esc fecha; Enter confirma (menos no campo de várias linhas, onde é quebra). */
    teclaNaJanela(ev) {
        if (ev.key === "Escape") {
            ev.preventDefault();
            this.fecharJanela();
        } else if (ev.key === "Enter" && ev.target.tagName !== "TEXTAREA" && ev.target.tagName !== "BUTTON"
                   && !this.state.ocupado) {
            ev.preventDefault();
            this.confirmar();
        }
    }

    get rotuloConfirmar() {
        return { abrir: "Abrir o dia", entrada: "Lançar", saida: "Lançar",
                 fechar: "Fechar o dia", estornar: "Desfazer" }[this.state.modal] || "Salvar";
    }
    confirmar() {
        const acao = { abrir: "salvarAbertura", entrada: "salvarLancamento", saida: "salvarLancamento",
                       fechar: "salvarFechamento", estornar: "salvarEstorno" }[this.state.modal];
        if (acao) {
            this[acao]();
        }
    }

    // ── Ações ─────────────────────────────────────────────────────────
    async executar(chamada) {
        this.state.ocupado = true;
        this.state.erro = null;
        try {
            const resultado = await chamada();
            this.state.modal = null;
            await this.carregar();
            return resultado;
        } catch (erro) {
            this.state.erro = (erro.data && erro.data.message) || erro.message || "Não foi possível salvar.";
            return null;
        } finally {
            this.state.ocupado = false;
        }
    }
    /** O valor da janela, ou `null` com o erro já na tela (vazio, ou não ficou claro). */
    valorDaJanela(vazio) {
        const texto = String(this.state.form.valor || "").trim();
        const valor = lerValor(texto);
        if (!texto) {
            this.state.erro = vazio;
            return null;
        }
        if (!Number.isFinite(valor)) {
            this.state.erro = AVISO_VALOR;
            return null;
        }
        return valor;
    }
    salvarAbertura() {
        const valor = this.valorDaJanela("Digite quanto dinheiro há na gaveta.");
        if (!Number.isFinite(valor)) {
            return;
        }
        this.executar(() => this.orm.call(MODELO, "gz_abrir", [valor, this.state.form.motivo]));
    }
    salvarLancamento() {
        const f = this.state.form;
        if (!f.categoria) {
            this.state.erro = "Escolha o tipo.";
            return;
        }
        const valor = this.valorDaJanela("Digite o valor.");
        if (!Number.isFinite(valor)) {
            return;
        }
        if (valor <= 0) {
            this.state.erro = "Digite o valor.";
            return;
        }
        this.executar(() => this.orm.call(MODELO, "gz_lancar", [
            [this.state.dados.dia_id], this.state.modal, f.categoria, valor, f.descricao]));
    }
    async salvarFechamento() {
        const valor = this.valorDaJanela("Digite quanto dinheiro há na gaveta.");
        if (!Number.isFinite(valor)) {
            return;
        }
        const id = this.state.dados.dia_id;
        const ok = await this.executar(() => this.orm.call(MODELO, "gz_fechar", [[id], valor, this.state.form.motivo]));
        if (ok) {
            this.state.ultimoFechado = id;
        }
    }
    salvarEstorno() {
        this.executar(() => this.orm.call(MODELO, "gz_estornar", [
            [this.state.dados.dia_id], this.state.form.movimento, this.state.form.motivo]));
    }
    imprimir(id) {
        const alvo = id || this.state.ultimoFechado || (this.state.dados && this.state.dados.ultimo_id);
        if (alvo) {
            window.open(`/report/pdf/gz_clinica_caixa.report_caixa_dia_documento/${alvo}`, "_blank");
        }
    }
}

registry.category("actions").add("gz_caixa_recepcao", CaixaRecepcao);
