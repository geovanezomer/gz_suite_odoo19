import { Component, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { AbaCasar } from "./aba_casar";
import { AbaLancar } from "./aba_lancar";
import { AbaTransferir } from "./aba_transferir";
import { BarraSoma } from "./barra_soma";
import { PainelFeita } from "./painel_feita";
import { NIVEIS } from "./conciliar_model";
import { useFocoCampo } from "./foco_campo";
import { dataCurta, dataLonga, dinheiro, dinheiroComSinal } from "./formatos";

/**
 * Right-hand panel: header, tabs 1/2/3, state (Ready / Check / Attention /
 * No suggestion), main button (verb + target) and secondary actions.
 */
export class PainelLinha extends Component {
    static template = "gz_conciliacao.PainelLinha";
    static components = { AbaCasar, AbaLancar, AbaTransferir, BarraSoma, PainelFeita };
    static props = {
        model: Object,
        telaCheia: { type: Boolean, optional: true },
        onAdiar: Function,
        onRegra: Function,
        onConfirmar: { type: Function, optional: true },
        onFechar: { type: Function, optional: true },
        onAbrirLancamento: { type: Function, optional: true },
    };

    setup() {
        this.model = useState(this.props.model);
        this.abas = [
            { codigo: "casar", rotulo: _t("Match"), tecla: "1" },
            { codigo: "lancar", rotulo: _t("Post"), tecla: "2" },
            { codigo: "transferir", rotulo: _t("Transfer"), tecla: "3" },
        ];
        this.opcoesRef = useFocoCampo(() => this.model, "opcoes", "opcoes");
        this.textoEntrada = _t("Incoming");
        this.textoSaida = _t("Outgoing");
    }

    get linha() {
        return this.model.linhaAtual;
    }

    get detalhe() {
        return this.model.detalhe;
    }

    get sugestao() {
        return this.detalhe?.sugestao || {};
    }

    get nivel() {
        return NIVEIS[this.model.nivel];
    }

    get chaveAba() {
        return `${this.linha?.id}_${this.model.abaPainel}`;
    }

    get moeda() {
        return this.linha?.moeda;
    }

    get valorLinha() {
        return dinheiroComSinal(this.linha.valor, this.moeda);
    }

    get dataLinha() {
        return dataLonga(this.linha.data);
    }

    get entrada() {
        return Number(this.linha.valor) > 0;
    }

    /** Chips: up to 3 positive evidences (strong first) + the first "but" (§3.4). */
    get evidencias() {
        const todas = this.sugestao.evidencias || [];
        const peso = { forte: 0, media: 1, fraca: 2 };
        const positivas = todas
            .filter((e) => e.forca !== "contra")
            .map((e, i) => [e, i])
            .sort((a, b) => (peso[a[0].forca] ?? 3) - (peso[b[0].forca] ?? 3) || a[1] - b[1])
            .map(([e]) => e)
            .slice(0, 3);
        const contra = todas.find((e) => e.forca === "contra");
        return contra ? [...positivas, contra] : positivas;
    }

    get motivos() {
        return this.sugestao.motivos || [];
    }

    /**
     * "Why it is not ready": the "but" evidences and the blocks; when the
     * suggestion has neither, its evidence is just not strong enough.
     */
    get porQueNaoPronto() {
        const contra = (this.sugestao.evidencias || []).filter((e) => e.forca === "contra").map((e) => e.texto);
        const textos = [...contra, ...this.bloqueios];
        if (!textos.length && this.model.nivel === "confira") {
            textos.push(_t("the evidence is not strong enough for Ready"));
        }
        return textos;
    }

    get modo() {
        return this.model.modoPainel;
    }

    get bloqueios() {
        const proprios = this.sugestao.bloqueios || [];
        return proprios.length ? proprios : this.linha?.bloqueios || [];
    }

    get descricaoAlvo() {
        const alvo = this.sugestao.alvo;
        if (alvo?.descricao) {
            return alvo.descricao;
        }
        return this.linha?.resumo || "";
    }

    get itensAlvo() {
        return this.sugestao.alvo?.itens || [];
    }

    get alternativas() {
        return this.model.opcoesAtencao;
    }

    /** The sum bar stays visible above the main button (§2.1 item 4). */
    get mostrarSoma() {
        const p = this.model.proposta;
        if (!this.detalhe) {
            return false;
        }
        if (p.acao === "casar") {
            return p.aml_ids.length > 0;
        }
        return p.acao === "lancar" && p.rateio.length > 1;
    }

    get atencao() {
        return this.model.nivel === "atencao";
    }

    get temDuplicata() {
        return (this.sugestao.evidencias || []).some((e) => e.codigo === "possivel_duplicata");
    }

    get linhaDisputada() {
        const ev = (this.sugestao.evidencias || []).find((e) => e.codigo === "disputado");
        const id = ev?.dado?.linha_id;
        return id && this.model.linhas.some((l) => l.id === id) ? id : false;
    }

    get rotuloBotao() {
        const m = this.model;
        const p = m.proposta;
        if (m.emVooAtual) {
            return _t("Reconciling…");
        }
        if (this.modo === "revisar") {
            return _t("Mark as reviewed");
        }
        if (this.modo === "feita") {
            if (m.feita.modo === "corrigir") {
                return _t("Save the correction");
            }
            if (m.feita.modo === "desfazer") {
                return _t("Confirm the undo");
            }
            return _t("Undo");
        }
        if (p.origem === "sugestao" && this.linha?.acao_principal?.rotulo) {
            return this.linha.acao_principal.rotulo;
        }
        if (p.acao === "casar") {
            const n = p.aml_ids.length;
            if (p.diferenca?.modo === "baixar" && Math.round(m.soma.falta * 100) !== 0) {
                return _t("Match %(n)s item(s) and post the difference of %(dif)s", {
                    n,
                    dif: dinheiro(Math.abs(m.soma.falta), this.moeda),
                });
            }
            if (p.diferenca?.modo === "parcial" && Math.round(m.soma.falta * 100) !== 0) {
                return _t("Match %s item(s), leaving the rest open", n);
            }
            return n ? _t("Match %s item(s)", n) : _t("Choose what to match");
        }
        if (p.acao === "lancar") {
            return p.rateio.length > 1 ? _t("Post %s split lines", p.rateio.length) : _t("Post entry");
        }
        if (p.company_destino_id && !p.linha_par_id) {
            return _t("Register the transfer (waiting for the other end)");
        }
        return p.linha_par_id ? _t("Reconcile both sides") : _t("Register the transfer");
    }

    /** "difference R$ x" of an alternative (T10 item 10). */
    difOpcao(opcao) {
        const v = opcao.diferenca?.valor;
        return v && Math.round(v * 100) !== 0 ? _t("difference %s", dinheiro(Math.abs(v), this.moeda)) : "";
    }

    get motivoRevisar() {
        return this.linha?.motivo_revisar || "";
    }

    /** CONC12: the Done panel opens the entry through the same callback. */
    abrirMove(moveId) {
        this.props.onAbrirLancamento?.(moveId);
    }

    abrirLancamento() {
        const moveId = this.detalhe?.linha?.move_id;
        if (moveId) {
            this.props.onAbrirLancamento?.(moveId);
        }
    }

    data(valor) {
        return dataCurta(valor);
    }

    fmt(valor) {
        return dinheiro(valor, this.moeda);
    }

    rotuloOpcao(opcao) {
        return opcao.rotulo || opcao.alvo?.descricao || "";
    }

    textoChip(ev) {
        return ev.texto || ev.codigo;
    }

    /** Tooltip: the engine's own sentence (`detalhe`, T10 item 9), else the short text. */
    tituloChip(ev) {
        return ev.detalhe || this.textoChip(ev);
    }

    confirmar() {
        return this.props.onConfirmar ? this.props.onConfirmar() : this.model.executarPrincipal();
    }

    copiarDetalhes() {
        const texto = this.model.erroAcao?.detalhes || this.model.erroAcao?.mensagem || "";
        browser.navigator.clipboard?.writeText(texto);
    }

    ignorarDuplicata() {
        this.props.onAdiar({ motivoFixo: _t("duplicate") });
    }
}
