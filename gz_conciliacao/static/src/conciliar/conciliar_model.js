import { markRaw, reactive } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { debounce } from "@web/core/utils/timing";

/**
 * Reactive state of the reconciliation workspace.
 *
 * The model is the only place that talks to the server (`gzc.api`, decision
 * §2.4).  Components receive it as a prop and subscribe with `useState`.
 * Every write sends a `chave` (idempotency key) generated once per *intent*:
 * a second Enter while the first call is in flight is ignored (in-flight
 * lock) and a retry of the same decision reuses the same key.
 */

export const API = "gzc.api";
export const LIMITE_FILA = 80;
export const LIMITE_CANDIDATOS = 20;
export const ABAS = ["pendentes", "prontos", "aguardando_par", "depois", "feitas", "revisar", "completar"];
/** CONC12: one-tap state of the Done panel (Correct / Undo), reset for every line. */
export function feitaVazia() {
    return { modo: null, alteracoes: {}, previa: null, motivo: null, texto: "", enviando: false, erro: null };
}
export const ABAS_PAINEL = ["casar", "lancar", "transferir"];
/** Queue tab of a line by its `gzc_estado` (opening the screen on one line, V19). */
export const ABA_DO_ESTADO = {
    pendente: "pendentes",
    aguardando_par: "aguardando_par",
    adiada: "depois",
    conciliada: "feitas",
};
/** Pages looked up when the line to open is not on the first one. */
const PAGINAS_BUSCA_LINHA = 5;

/** Level badges: icon + word, never colour alone (§2.10). */
export const NIVEIS = {
    pronto: { icone: "fa-check", rotulo: _t("Ready"), cor: "success" },
    confira: { icone: "fa-question", rotulo: _t("Check"), cor: "info" },
    atencao: { icone: "fa-exclamation", rotulo: _t("Attention"), cor: "warning" },
    sem: { icone: "fa-minus", rotulo: _t("No suggestion"), cor: "secondary" },
};

const ERROS_DE_NEGOCIO = new Set([
    "odoo.exceptions.UserError",
    "odoo.exceptions.AccessError",
    "odoo.exceptions.ValidationError",
    "odoo.exceptions.MissingError",
    "odoo.exceptions.RedirectWarning",
    "odoo.exceptions.LockError",
]);

/** RFC 4122 v4 key; `crypto.randomUUID` only exists in secure contexts. */
export function novaChave() {
    if (globalThis.crypto?.randomUUID) {
        return globalThis.crypto.randomUUID();
    }
    const b = globalThis.crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
    return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

export function centavos(valor) {
    return Math.round((Number(valor) || 0) * 100);
}

/**
 * Turns any RPC failure into a message for the operator (§4.1 "erro de ação").
 * Business errors carry the server text ("what happened + what to do");
 * anything else gets a generic text and the technical details are only
 * available through "Copy details" (never a traceback on screen).
 */
export function mensagemErro(error) {
    const nome = error?.exceptionName || error?.data?.name;
    if (nome && ERROS_DE_NEGOCIO.has(nome)) {
        return {
            tipo: "negocio",
            mensagem: error.data?.message || error.message,
            detalhes: error.data?.message || "",
        };
    }
    if (error?.name === "RPC_ERROR") {
        return {
            tipo: "servidor",
            mensagem: _t(
                "The reconciliation service did not answer as expected. Try again; if it persists, ask your administrator to check that the module is up to date."
            ),
            detalhes: [error.data?.name, error.data?.message, error.data?.debug]
                .filter(Boolean)
                .join("\n"),
        };
    }
    if (error?.constructor?.name === "ConnectionLostError" || error?.url) {
        return {
            tipo: "rede",
            mensagem: _t("Connection lost. Check your network and try again."),
            detalhes: String(error?.message || ""),
        };
    }
    return {
        tipo: "cliente",
        mensagem: _t("Something went wrong on this screen. Try again."),
        detalhes: String(error?.stack || error?.message || error || ""),
    };
}

/**
 * Stable code of a business error (``error.data.context.gzc.codigo``, T10):
 * ``conflict`` (line reconciled elsewhere / gone), ``changed`` (suggestion
 * changed: reload the panel) or ``locked`` (another user is booking it).
 */
export function codigoErro(error) {
    return error?.data?.context?.gzc?.codigo || null;
}

/** A queue line still waiting for its first suggestion (T10: only pending lines). */
export function linhaCalculando(linha) {
    return linha?.estado === "pendente" && !linha.exibicao;
}

function propostaVazia(acao) {
    return {
        acao,
        itens: {},
        aml_ids: [],
        valores: {},
        linhas_irmas: [],
        rateio: [],
        diferenca: { modo: null, account_id: null },
        journal_destino_id: false,
        company_destino_id: false,
        linha_par_id: false,
        partner_id: false,
        justificativa: "",
        origem: "manual",
    };
}

function abaDaAcao(acao) {
    if (acao === "lancar") {
        return "lancar";
    }
    if (acao === "transferir" || acao === "intercompany") {
        return "transferir";
    }
    return "casar";
}

/**
 * 2611 (owner): a split line may divide its amount among several cost centers (analytic
 * accounts), each with its percentage. `[{ id, pct }]` from an Odoo analytic distribution.
 */
export function analiticosDe(distribuicao) {
    return Object.entries(distribuicao || {})
        .map(([chave, pct]) => ({ id: parseInt(chave, 10), pct: Number(pct) || 0 }))
        .filter((a) => a.id);
}

/** `{ "<id>": pct }` for the server; one cost center without a percentage counts as 100%. */
export function distribuicaoDe(analiticos) {
    const validos = (analiticos || []).filter((a) => a.id);
    const distribuicao = {};
    for (const a of validos) {
        const pct = validos.length === 1 ? 100 : Number(a.pct) || 0;
        distribuicao[String(a.id)] = (distribuicao[String(a.id)] || 0) + pct;
    }
    return distribuicao;
}

/** The cost centers of a line add up to 100% (or there are none). */
export function analiticosFecham(analiticos) {
    const validos = (analiticos || []).filter((a) => a.id);
    if (validos.length <= 1) {
        return true;
    }
    const soma = validos.reduce((s, a) => s + Math.round((Number(a.pct) || 0) * 100), 0);
    return soma === 10000;
}

export class ConciliarModel {
    /**
     * @param {Object} params
     * @param {Object} params.orm orm service
     * @param {Object} params.notification notification service
     * @param {Function} [params.gerarChave] key factory (tests may inject one)
     * @param {Object} [params.filtros] initial filters (e.g. journal from the dashboard)
     */
    constructor({ orm, notification, gerarChave = novaChave, filtros = {} }) {
        this._svc = markRaw({ orm, notification, gerarChave });
        this.filtros = {
            company_ids: [],
            journal_ids: [],
            periodo: { de: false, ate: false },
            aba: "pendentes",
            busca: "",
            ...filtros,
        };
        this.offset = 0;
        this.limit = LIMITE_FILA;
        // queue
        this.linhas = [];
        this.total = 0;
        this.contadores = {};
        this.saldo = null;
        this.configPendente = [];
        this.empresasMarcadas = [];
        this.carregando = false;
        this.carregou = false;
        this.erroFila = null;
        this.calculando = false;
        // focus and selection
        this.focoId = false;
        this.focoPedido = 0;
        // focus requests for fields inside the panel / filters (F, E, D, G)
        this.focoCampo = { alvo: null, n: 0 };
        this.selecionadas = [];
        // panel
        this.detalhe = null;
        this.detalheCarregando = false;
        this.erroDetalhe = null;
        this.abaPainel = "casar";
        this.propostas = {
            casar: propostaVazia("casar"),
            lancar: propostaVazia("lancar"),
            transferir: propostaVazia("transferir"),
        };
        this.escolhaAtencao = null;
        this.alternativasAbertas = false;
        this.candidatos = { busca: "", lista: [], total: 0, offset: 0, carregando: false, erro: null };
        // 2611: "note for the record / tracking" — goes to the chatter when the line is confirmed
        this.nota = "";
        this.marcandoTodos = false;
        this.criarRegra = false;
        this.simulacao = null;
        // CONC12: "what will be booked" of the Post tab (gzc.api.simular)
        this.previaLancar = null;
        // CONC12: Done panel — Correct / Undo with a one-tap reason
        this.feita = feitaVazia();
        this.painelAberto = false;
        // writes
        this.emVoo = {};
        this.erroAcao = null;
        this.loteEmVoo = false;
        this.pilhaDesfazer = [];
        // user context
        this.isGestor = false;
        this.companhiasPermitidas = [];
        // strips: learning summary and quality card (painel_info)
        this.painelInfo = null;
        // private bookkeeping (not rendered)
        this._interno = markRaw({
            chaves: {},
            seqFila: 0,
            seqDetalhe: 0,
            seqCandidatos: 0,
            seqSimulacao: 0,
            acompanhamento: null,
            destruido: false,
        });
        // Methods run through the reactive proxy so that async continuations
        // (debounce, timers) also notify the components.
        const proxy = reactive(this);
        this._simularDepois = markRaw(debounce(() => proxy.simular(), 300));
        return proxy;
    }

    // -------------------------------------------------------------------------
    // Getters
    // -------------------------------------------------------------------------

    get linhaAtual() {
        return this.linhas.find((l) => l.id === this.focoId) || null;
    }

    get proposta() {
        return this.propostas[this.abaPainel];
    }

    /** Display level of the panel: Pronto / Confira / Atenção / Sem. */
    get nivel() {
        const exib = this.detalhe?.sugestao?.exibicao || this.linhaAtual?.exibicao;
        return NIVEIS[exib] ? exib : "sem";
    }

    /**
     * What the panel is for: ``normal`` (resolve the line), ``feita`` (already
     * reconciled: undo / open the entry) or ``revisar`` (Manager review queue).
     */
    get modoPainel() {
        const linha = this.linhaAtual;
        if (!linha) {
            return "normal";
        }
        if (this.filtros.aba === "revisar" && linha.decisao_id) {
            return "revisar";
        }
        const estado = this.detalhe?.linha?.id === linha.id ? this.detalhe.linha.estado : linha.estado;
        if (estado === "conciliada") {
            return "feita";
        }
        return "normal";
    }

    /** Balance known only when the scope has exactly one bank account (T10 item 4). */
    get saldoConhecido() {
        const s = this.saldo;
        return Boolean(s && s.banco !== false && s.banco !== null && s.banco !== undefined);
    }

    /** The single journal in scope (balance explanation, month report). */
    get diarioUnico() {
        return this.filtros.journal_ids.length === 1 ? this.filtros.journal_ids[0] : false;
    }

    get opcoesAtencao() {
        return this.detalhe?.alternativas || [];
    }

    get multiEmpresa() {
        if (this.filtros.company_ids.length) {
            return this.filtros.company_ids.length > 1;
        }
        if (this.empresasMarcadas.length) {
            return this.empresasMarcadas.length > 1;
        }
        return new Set(this.linhas.map((l) => l.empresa?.id)).size > 1;
    }

    get filtroAtivo() {
        const f = this.filtros;
        return Boolean(
            f.busca ||
                f.journal_ids.length ||
                f.company_ids.length ||
                f.periodo.de ||
                f.periodo.ate
        );
    }

    get empresasRestritas() {
        return (
            this.empresasMarcadas.length > 0 &&
            this.companhiasPermitidas.length > this.empresasMarcadas.length
        );
    }

    /** Which empty state the queue shows (null when there are lines). */
    get estadoVazio() {
        if (this.linhas.length) {
            return null;
        }
        if (this.erroFila) {
            return "erro";
        }
        if (!this.carregou) {
            return "carregando";
        }
        if (this.filtroAtivo || this.empresasRestritas) {
            return "filtro";
        }
        if (this.filtros.aba !== "pendentes") {
            return "aba_vazia";
        }
        const progresso = this.saldo?.progresso;
        if (progresso && !progresso.total) {
            return "sem_extrato";
        }
        if (this.saldo && centavos(this.saldo.diferenca) !== 0) {
            return "diferenca";
        }
        return "tudo";
    }

    get linhasSelecionadas() {
        const ids = new Set(this.selecionadas);
        return this.linhas.filter((l) => ids.has(l.id));
    }

    get somaSelecionadas() {
        return this.linhasSelecionadas.reduce((s, l) => s + centavos(l.valor), 0) / 100;
    }

    /**
     * Extrato − Selecionado = Falta (all in cents, absolute, signed for display
     * with the sign of the statement line).
     */
    get soma() {
        const linha = this.linhaAtual;
        const p = this.proposta;
        if (!linha) {
            return { extrato: 0, selecionado: 0, falta: 0, ok: false, sinal: 1 };
        }
        const sinal = centavos(linha.valor) < 0 ? -1 : 1;
        let extrato = Math.abs(centavos(linha.valor));
        let selecionado = 0;
        if (p.acao === "casar") {
            for (const id of p.linhas_irmas) {
                const irma = this.linhas.find((l) => l.id === id);
                extrato += irma ? Math.abs(centavos(irma.valor)) : 0;
            }
            for (const amlId of p.aml_ids) {
                selecionado += this.valorUsado(amlId);
            }
        } else if (p.acao === "lancar") {
            for (const r of p.rateio) {
                selecionado += Math.abs(centavos(r.valor));
            }
        } else {
            selecionado = extrato;
        }
        const falta = extrato - selecionado;
        const ok = falta === 0 || (p.acao === "casar" && p.aml_ids.length > 0 && this.diferencaResolvida);
        return {
            extrato: (sinal * extrato) / 100,
            selecionado: (sinal * selecionado) / 100,
            falta: (sinal * falta) / 100,
            ok,
            sinal,
        };
    }

    /** The note is required: a write-off above the company tolerance is explained there. */
    get notaObrigatoria() {
        const d = this.propostas.casar.diferenca;
        return this.abaPainel === "casar" && this.diferencaMaterial && d?.modo === "baixar"
            && centavos(this.soma.falta) !== 0;
    }

    get diferencaMaterial() {
        return Boolean(this.simulacao?.diferenca?.material);
    }

    /** A difference counts as handled only when explicitly chosen (§2.1 item 4). */
    get diferencaResolvida() {
        const d = this.proposta.diferenca;
        if (!d?.modo) {
            return false;
        }
        if (d.modo === "baixar") {
            if (!d.account_id) {
                return false;
            }
            if (this.diferencaMaterial) {
                // 2611 (owner): the note for the record IS the justification (one field, not two)
                return this.isGestor && Boolean((this.nota || "").trim());
            }
        }
        return true;
    }

    get emVooAtual() {
        return Boolean(this.focoId && this.emVoo[this.focoId]);
    }

    get podeConfirmar() {
        const linha = this.linhaAtual;
        if (!linha || !this.detalhe || this.detalhe.linha?.id !== linha.id) {
            return false;
        }
        if (this.emVoo[linha.id] || this.detalheCarregando) {
            return false;
        }
        const p = this.proposta;
        const permitidas = this.detalhe.acoes_permitidas;
        if (Array.isArray(permitidas) && permitidas.length && !permitidas.includes(p.acao)) {
            return false;
        }
        if (p.acao === "casar") {
            return p.aml_ids.length > 0 && this.soma.ok;
        }
        if (p.acao === "lancar") {
            return p.rateio.length > 0 && p.rateio.every((r) => r.account_id && analiticosFecham(r.analiticos))
                && this.soma.ok;
        }
        if (p.acao === "transferir") {
            // Same company: a destination account. Between companies (T10): the paired
            // company is enough (the other end is optional, "waiting for the pair").
            return Boolean(p.journal_destino_id || p.company_destino_id || p.linha_par_id);
        }
        return false;
    }

    /** Main button enabled, whatever the panel mode (Enter / click). */
    get podeAcaoPrincipal() {
        const modo = this.modoPainel;
        const linha = this.linhaAtual;
        if (modo === "revisar") {
            return Boolean(linha && !this.loteEmVoo);
        }
        if (modo === "feita") {
            if (this.feita.modo) {
                return Boolean(linha) && this.podeEnviarFeita;
            }
            return Boolean(linha && !this.loteEmVoo);
        }
        return this.podeConfirmar;
    }

    // -------------------------------------------------------------------------
    // Queue
    // -------------------------------------------------------------------------

    async carregar({ silencioso = false } = {}) {
        const seq = ++this._interno.seqFila;
        if (!silencioso) {
            this.carregando = true;
        }
        try {
            const res = await this._svc.orm.call(API, "fila", [this._filtrosServidor()], {
                offset: this.offset,
                limit: this.limit,
            });
            if (seq !== this._interno.seqFila || this._interno.destruido) {
                return;
            }
            this.erroFila = null;
            this.linhas = res.linhas || [];
            this.total = res.total || 0;
            this.contadores = res.contadores || {};
            this.saldo = res.saldo || null;
            this.configPendente = res.config_pendente || [];
            this.empresasMarcadas = res.empresas_marcadas || [];
            if (!this.painelInfo) {
                this.carregarPainelInfo();
            }
            const ids = new Set(this.linhas.map((l) => l.id));
            this.selecionadas = this.selecionadas.filter((id) => ids.has(id));
            if (!ids.has(this.focoId)) {
                this.focoId = false;
                this.detalhe = null;
                if (this.linhas.length) {
                    this.focar(this.linhas[0].id, { pedirFoco: false });
                }
            }
        } catch (error) {
            if (seq === this._interno.seqFila) {
                this.erroFila = mensagemErro(error);
                if (!silencioso) {
                    this.linhas = [];
                    this.total = 0;
                }
            }
        } finally {
            if (seq === this._interno.seqFila) {
                this.carregando = false;
                this.carregou = true;
            }
        }
    }

    /** Queue and focused panel again (after a rule or an import changed the suggestions). */
    async recarregar() {
        await this.carregar({ silencioso: true });
        if (this.focoId) {
            await this.carregarDetalhe(this.focoId);
        }
    }

    /**
     * First load opened on one line (V19: `params.statement_line_id` / `params.aba`
     * sent by the bridges): the queue tab is the one the line is in (Done when it is
     * reconciled…) unless `aba` names a queue tab; `aba` naming a panel tab
     * (casar/lancar/transferir) opens the panel there. Lines beyond the first page are
     * looked up for a few pages; when the line cannot be shown the queue opens as usual.
     *
     * @param {number} linhaId statement line id
     * @param {Object} [opcoes]
     * @param {string} [opcoes.aba] queue tab or panel tab
     */
    async abrirNaLinha(linhaId, { aba } = {}) {
        linhaId = parseInt(linhaId, 10) || false;
        const abaPainel = ABAS_PAINEL.includes(aba) ? aba : false;
        let abaFila = ABAS.includes(aba) && (aba !== "revisar" || this.isGestor) ? aba : false;
        if (!linhaId) {
            if (abaFila) {
                this.filtros.aba = abaFila;
            }
            return this.carregar();
        }
        let detalhe = null;
        try {
            detalhe = await this._svc.orm.call(API, "detalhe", [linhaId]);
        } catch {
            detalhe = null;
        }
        if (this._interno.destruido) {
            return;
        }
        abaFila = abaFila || ABA_DO_ESTADO[detalhe?.linha?.estado] || false;
        if (abaFila) {
            this.filtros.aba = abaFila;
        }
        const fixar = () => {
            if (!detalhe) {
                return;
            }
            // Cancels a panel load in flight (first line of a page without the target).
            ++this._interno.seqDetalhe;
            this.focoId = linhaId;
            this.detalhe = detalhe;
            this.detalheCarregando = false;
            this.erroDetalhe = null;
            this._propostaDaSugestao(detalhe);
        };
        fixar();
        await this.carregar();
        let paginas = 1;
        while (
            detalhe &&
            !this.erroFila &&
            !this.linhas.some((l) => l.id === linhaId) &&
            this.offset + this.limit < this.total &&
            paginas < PAGINAS_BUSCA_LINHA
        ) {
            this.offset += this.limit;
            paginas++;
            fixar();
            await this.carregar();
        }
        if (this._interno.destruido) {
            return;
        }
        if (this.focoId !== linhaId) {
            if (this.offset) {
                this.offset = 0;
                await this.carregar();
            }
            this._svc.notification.add(_t("The requested statement line is not in this queue."), {
                type: "warning",
            });
            return;
        }
        if (abaPainel) {
            this.trocarAbaPainel(abaPainel);
        }
        this.painelAberto = true;
    }

    /** Learning strip + quality card; never blocks the queue (errors are ignored). */
    async carregarPainelInfo() {
        try {
            const info = await this._svc.orm.call(API, "painel_info", [], {
                company_ids: [...this.filtros.company_ids],
            });
            if (!this._interno.destruido) {
                this.painelInfo = info || { aprendizado: { n: 0, meses: 12 }, qualidade: false };
            }
        } catch {
            this.painelInfo = { aprendizado: { n: 0, meses: 12 }, qualidade: false };
        }
    }

    /** Explanation of the balance difference (V18) for the journal in scope. */
    explicarSaldo() {
        const journalId = this.saldo?.journal_id || this.diarioUnico;
        if (!journalId) {
            return Promise.resolve(null);
        }
        const ate = this.filtros.periodo.ate || this.saldo?.data_saldo || false;
        return this._svc.orm.call(API, "saldo", [journalId], { data_ate: ate || null });
    }

    _filtrosServidor() {
        const f = this.filtros;
        return {
            company_ids: [...f.company_ids],
            journal_ids: [...f.journal_ids],
            periodo: { de: f.periodo.de || false, ate: f.periodo.ate || false },
            aba: f.aba,
            busca: f.busca || "",
        };
    }

    async definirFiltros(valores) {
        Object.assign(this.filtros, valores);
        this.offset = 0;
        this.selecionadas = [];
        await this.carregar();
    }

    async trocarAba(aba) {
        // Keyboard keeps working after a click on a tab: focus back to the queue.
        this.focoPedido++;
        if (aba === this.filtros.aba) {
            return;
        }
        await this.definirFiltros({ aba });
        this.focoPedido++;
    }

    async paginar(delta) {
        const novo = this.offset + delta * this.limit;
        if (novo < 0 || novo >= this.total) {
            return;
        }
        this.offset = novo;
        await this.carregar();
    }

    async definirPagina(offset, limit) {
        this.offset = offset;
        this.limit = limit;
        await this.carregar();
    }

    /** "Show all companies": drop the company filter, then widen the switcher. */
    async mostrarTodasEmpresas() {
        if (this.filtros.company_ids.length || this.filtros.busca || this.filtros.journal_ids.length) {
            Object.assign(this.filtros, { company_ids: [], journal_ids: [], busca: "" });
            this.filtros.periodo = { de: false, ate: false };
            this.offset = 0;
            await this.carregar();
            if (!this.empresasRestritas) {
                return;
            }
        }
        if (this.empresasRestritas) {
            await user.activateCompanies(this.companhiasPermitidas.map((c) => c.id), {
                includeChildCompanies: true,
                reload: true,
            });
        }
    }

    // -------------------------------------------------------------------------
    // Focus, navigation and selection
    // -------------------------------------------------------------------------

    focar(id, { pedirFoco = true } = {}) {
        if (pedirFoco) {
            this.focoPedido++;
        }
        if (id === this.focoId) {
            return;
        }
        this.focoId = id;
        this.erroAcao = null;
        this.alternativasAbertas = false;
        this.escolhaAtencao = null;
        this.simulacao = null;
        this.candidatos = { busca: "", lista: [], total: 0, offset: 0, carregando: false, erro: null };
        // 2611: "note for the record / tracking" — goes to the chatter when the line is confirmed
        this.nota = "";
        this.marcandoTodos = false;
        this.criarRegra = false;
        if (id) {
            this.carregarDetalhe(id);
        }
    }

    mover(delta) {
        if (!this.linhas.length) {
            return;
        }
        const idx = this.linhas.findIndex((l) => l.id === this.focoId);
        const novo = Math.min(Math.max((idx < 0 ? 0 : idx) + delta, 0), this.linhas.length - 1);
        this.focar(this.linhas[novo].id);
    }

    primeira() {
        if (this.linhas.length) {
            this.focar(this.linhas[0].id);
        }
    }

    ultima() {
        if (this.linhas.length) {
            this.focar(this.linhas[this.linhas.length - 1].id);
        }
    }

    alternarSelecao(id = this.focoId) {
        if (!id) {
            return;
        }
        if (this.selecionadas.includes(id)) {
            this.selecionadas = this.selecionadas.filter((x) => x !== id);
        } else {
            this.selecionadas = [...this.selecionadas, id];
        }
    }

    estenderSelecao(delta) {
        if (!this.focoId) {
            return;
        }
        if (!this.selecionadas.includes(this.focoId)) {
            this.selecionadas = [...this.selecionadas, this.focoId];
        }
        this.mover(delta);
        if (this.focoId && !this.selecionadas.includes(this.focoId)) {
            this.selecionadas = [...this.selecionadas, this.focoId];
        }
    }

    limparSelecao() {
        this.selecionadas = [];
    }

    /** Asks a component to move the DOM focus to one of its fields. */
    pedirFocoCampo(alvo) {
        this.focoCampo = { alvo, n: this.focoCampo.n + 1 };
    }

    // -------------------------------------------------------------------------
    // Panel
    // -------------------------------------------------------------------------

    async carregarDetalhe(id) {
        const seq = ++this._interno.seqDetalhe;
        this.detalheCarregando = true;
        this.erroDetalhe = null;
        try {
            const detalhe = await this._svc.orm.call(API, "detalhe", [id]);
            if (seq !== this._interno.seqDetalhe || this._interno.destruido) {
                return;
            }
            this.detalhe = detalhe;
            this._propostaDaSugestao(detalhe);
        } catch (error) {
            if (seq === this._interno.seqDetalhe) {
                this.detalhe = null;
                this.erroDetalhe = mensagemErro(error);
            }
        } finally {
            if (seq === this._interno.seqDetalhe) {
                this.detalheCarregando = false;
            }
        }
    }

    _propostaDaSugestao(detalhe) {
        if (this.feita?.linhaId !== detalhe?.linha?.id) {
            this.feita = { ...feitaVazia(), linhaId: detalhe?.linha?.id };
        }
        this.previaLancar = null;
        const linha = detalhe.linha || this.linhaAtual || {};
        const sug = detalhe.sugestao || {};
        const exib = sug.exibicao || "sem";
        this.propostas = {
            casar: propostaVazia("casar"),
            lancar: this._lancarInicial(linha, sug),
            transferir: propostaVazia("transferir"),
        };
        if (detalhe.par) {
            this.propostas.transferir.linha_par_id = detalhe.par.linha_id || false;
        }
        if (exib === "sem") {
            this.abaPainel = "lancar";
            return;
        }
        const aba = abaDaAcao(sug.acao);
        this.abaPainel = aba;
        if (exib !== "atencao" && sug.alvo) {
            // Pronto/Confira come pre-selected; Atenção never does (§4.1).
            this.propostas[aba] = this._propostaDeAlvo(sug.acao, sug.alvo, sug.diferenca, "sugestao");
        }
    }

    _lancarInicial(linha, sug) {
        const p = propostaVazia("lancar");
        p.rateio = [
            {
                account_id: false,
                valor: Math.abs(centavos(linha.valor)) / 100,
                partner_id: sug?.alvo?.partner_id || false,
                product_id: false,
                analiticos: [],
                rotulo: linha.historico || "",
            },
        ];
        return p;
    }

    _propostaDeAlvo(acao, alvo, diferenca, origem) {
        const aba = abaDaAcao(acao);
        const p = propostaVazia(aba);
        p.origem = origem;
        p.partner_id = alvo.partner_id || false;
        if (aba === "casar") {
            for (const item of alvo.itens || []) {
                p.itens[item.aml_id] = item;
            }
            p.aml_ids = [...(alvo.aml_ids || [])];
            p.valores = { ...(alvo.valores || {}) };
            p.linhas_irmas = [...(alvo.linhas_irmas || [])];
            if (diferenca?.modo) {
                p.diferenca = { modo: diferenca.modo, account_id: diferenca.account_id || null };
            }
        } else if (aba === "lancar") {
            p.rateio = (alvo.rateio || []).map((r) => ({
                account_id: r.account_id || false,
                valor: Math.abs(Number(r.valor) || 0),
                partner_id: r.partner_id || false,
                product_id: r.product_id || false,
                analiticos: analiticosDe(r.analytic_distribution),
                rotulo: r.rotulo || "",
            }));
            if (!p.rateio.length) {
                return this._lancarInicial(this.linhaAtual || {}, { alvo });
            }
        } else {
            p.journal_destino_id = alvo.journal_destino_id || false;
            p.company_destino_id = alvo.company_destino_id || false;
            p.linha_par_id = alvo.linha_par_id || this.detalhe?.par?.linha_id || false;
        }
        return p;
    }

    trocarAbaPainel(aba) {
        if (!ABAS_PAINEL.includes(aba)) {
            return;
        }
        this.abaPainel = aba;
        this.erroAcao = null;
        if (aba === "lancar") {
            this._simularDepois();
        }
    }

    /** Atenção options and "Other possibilities" share the same mechanism. */
    escolherOpcao(indice) {
        const opcao = this.opcoesAtencao[indice];
        if (!opcao) {
            return;
        }
        const aba = abaDaAcao(opcao.acao);
        this.propostas[aba] = this._propostaDeAlvo(opcao.acao, opcao.alvo || {}, opcao.diferenca, "alternativa");
        this.abaPainel = aba;
        this.escolhaAtencao = indice;
        this.erroAcao = null;
        if (aba === "casar") {
            this._simularDepois();
        }
    }

    alternarAlternativas(abrir = !this.alternativasAbertas) {
        this.alternativasAbertas = abrir;
    }

    // --- Casar ---------------------------------------------------------------

    valorUsado(amlId) {
        const p = this.propostas.casar;
        if (p.valores[amlId] !== undefined && p.valores[amlId] !== null) {
            return Math.abs(centavos(p.valores[amlId]));
        }
        const item = p.itens[amlId];
        return item ? Math.abs(centavos(item.em_aberto)) : 0;
    }

    async buscarCandidatos(busca = this.candidatos.busca, offset = 0) {
        const linha = this.linhaAtual;
        if (!linha) {
            return;
        }
        const seq = ++this._interno.seqCandidatos;
        Object.assign(this.candidatos, { busca, offset, carregando: true, erro: null });
        try {
            const res = await this._svc.orm.call(API, "buscar_candidatos", [linha.id], {
                busca,
                filtros: {},
                offset,
                limit: LIMITE_CANDIDATOS,
            });
            if (seq !== this._interno.seqCandidatos) {
                return;
            }
            this.candidatos.lista = res.candidatos || [];
            this.candidatos.total = res.total || 0;
        } catch (error) {
            if (seq === this._interno.seqCandidatos) {
                this.candidatos.erro = mensagemErro(error);
            }
        } finally {
            if (seq === this._interno.seqCandidatos) {
                this.candidatos.carregando = false;
            }
        }
    }

    /**
     * 2611 (owner): the difference comes with an option already chosen. The account the
     * company configured for this case (interest paid on a late boleto, discount obtained…)
     * when the person may write it off; above the company limit without the Manager group,
     * "leave open" (paid less) or "advance" (paid more). Nothing is confirmed by itself.
     */
    _preselecionarDiferenca(d) {
        const p = this.propostas.casar;
        const opcoes = d?.opcoes || [];
        const sugerida = opcoes.find((o) => o.sugerida && o.modo === "baixar");
        if (sugerida && (!d.material || this.isGestor)) {
            // `auto`: chosen by the screen — redone when the marks change; a click keeps it
            p.diferenca = { modo: "baixar", account_id: sugerida.account_id, auto: true };
            return;
        }
        const resto = opcoes.find((o) => o.modo === "parcial" || o.modo === "adiantamento");
        if (resto) {
            p.diferenca = { modo: resto.modo, account_id: null, auto: true };
        } else {
            p.diferenca = { modo: null, account_id: null };
        }
    }

    /** All items of the current search (up to the server limit), oldest due date first. */
    async _todosDaBusca() {
        const linha = this.linhaAtual;
        if (!linha) {
            return { lista: [], total: 0 };
        }
        const res = await this._svc.orm.call(API, "buscar_candidatos", [linha.id], {
            busca: this.candidatos.busca, filtros: {}, todos: true,
        });
        return { lista: res.candidatos || [], total: res.total || 0 };
    }

    /** 2611: "Mark all" — every item of the search, across pages (one Pix, many invoices). */
    async marcarTodos() {
        if (this.marcandoTodos) {
            return;
        }
        this.marcandoTodos = true;
        try {
            const { lista, total } = await this._todosDaBusca();
            const p = this.propostas.casar;
            p.origem = "manual";
            const ids = [...p.aml_ids];
            for (const item of lista) {
                if (!ids.includes(item.aml_id)) {
                    p.itens[item.aml_id] = item;
                    ids.push(item.aml_id);
                }
            }
            p.aml_ids = ids;
            this.candidatos.avisoTodos = total > lista.length
                ? _t("Only the first %(n)s of %(total)s items were marked: narrow the search.",
                     { n: lista.length, total })
                : "";
            this._simularDepois();
        } catch (error) {
            this.candidatos.erro = mensagemErro(error);
        } finally {
            this.marcandoTodos = false;
        }
    }

    /**
     * 2611: "Cover the amount, oldest first" — clears the marks and takes the items of the
     * search by due date until the bank amount is covered; the last one gets only what is
     * left (the rest stays open on it).
     */
    async cobrirPorVencimento() {
        const linha = this.linhaAtual;
        if (!linha || this.marcandoTodos) {
            return;
        }
        this.marcandoTodos = true;
        try {
            const { lista } = await this._todosDaBusca();
            const p = this.propostas.casar;
            p.origem = "manual";
            p.aml_ids = [];
            p.valores = {};
            let resta = Math.abs(centavos(linha.valor));
            for (const id of p.linhas_irmas) {
                const irma = this.linhas.find((l) => l.id === id);
                resta += irma ? Math.abs(centavos(irma.valor)) : 0;
            }
            for (const item of lista) {
                if (resta <= 0) {
                    break;
                }
                const aberto = Math.abs(centavos(item.em_aberto));
                p.itens[item.aml_id] = item;
                p.aml_ids = [...p.aml_ids, item.aml_id];
                if (aberto > resta) {
                    p.valores[item.aml_id] = resta / 100;
                }
                resta -= Math.min(aberto, resta);
            }
            this.candidatos.avisoTodos = "";
            this._simularDepois();
        } catch (error) {
            this.candidatos.erro = mensagemErro(error);
        } finally {
            this.marcandoTodos = false;
        }
    }

    /** 2611: clears every mark of the "Match" tab. */
    desmarcarTodos() {
        const p = this.propostas.casar;
        p.aml_ids = [];
        p.valores = {};
        p.diferenca = { modo: null, account_id: null };
        p.origem = "manual";
        this.candidatos.avisoTodos = "";
        this._simularDepois();
    }

    alternarCandidato(item) {
        const p = this.propostas.casar;
        p.origem = "manual";
        if (p.aml_ids.includes(item.aml_id)) {
            p.aml_ids = p.aml_ids.filter((id) => id !== item.aml_id);
            delete p.valores[item.aml_id];
        } else {
            p.itens[item.aml_id] = item;
            p.aml_ids = [...p.aml_ids, item.aml_id];
        }
        this._simularDepois();
    }

    definirValorUsado(amlId, valor) {
        const p = this.propostas.casar;
        if (valor === null || valor === undefined || Number.isNaN(valor)) {
            delete p.valores[amlId];
        } else {
            p.valores[amlId] = Math.abs(valor);
        }
        p.origem = "manual";
        this._simularDepois();
    }

    definirLinhasIrmas(ids) {
        this.propostas.casar.linhas_irmas = ids.filter((id) => id !== this.focoId);
        this.abaPainel = "casar";
        this._simularDepois();
    }

    definirDiferenca(modo, accountId = null) {
        this.propostas.casar.diferenca = { modo, account_id: accountId };
    }

    async simular() {
        const linha = this.linhaAtual;
        if (linha && this.abaPainel === "lancar") {
            return this._simularLancar(linha);
        }
        const p = this.propostas.casar;
        if (!linha || this.abaPainel !== "casar" || !p.aml_ids.length) {
            this.simulacao = null;
            return;
        }
        const seq = ++this._interno.seqSimulacao;
        try {
            const res = await this._svc.orm.call(API, "simular", [linha.id, this.decisao()]);
            if (seq === this._interno.seqSimulacao && !this._interno.destruido) {
                this.simulacao = res;
                const d = res?.diferenca;
                const falta = centavos(this.soma.falta);
                if (falta !== 0 && (!p.diferenca.modo || p.diferenca.auto)) {
                    this._preselecionarDiferenca(d);
                } else if (falta === 0 && p.diferenca.auto) {
                    p.diferenca = { modo: null, account_id: null };
                }
            }
        } catch {
            if (seq === this._interno.seqSimulacao) {
                this.simulacao = null;
            }
        }
    }

    // --- Lançar --------------------------------------------------------------

    atualizarRateio(indice, valores) {
        const r = this.propostas.lancar.rateio[indice];
        if (r) {
            Object.assign(r, valores);
            this.propostas.lancar.origem = "manual";
        }
        this._simularDepois();
    }

    /**
     * CONC12: "What will be booked" before Post — the server's dry run (`simular`, the same
     * planning as `aplicar`): debit/credit, account, product and partner of every line, with
     * the common case already filled (product from the account, the bank on fees/interest).
     */
    async _simularLancar(linha) {
        const p = this.propostas.lancar;
        if (!p.rateio.length || !p.rateio.every((r) => r.account_id)) {
            this.previaLancar = null;
            return;
        }
        const seq = ++this._interno.seqSimulacao;
        try {
            const res = await this._svc.orm.call(API, "simular", [linha.id, this.decisao()]);
            if (seq === this._interno.seqSimulacao && !this._interno.destruido) {
                this.previaLancar = res;
            }
        } catch {
            if (seq === this._interno.seqSimulacao) {
                this.previaLancar = null;
            }
        }
    }

    // --- Done: Correct / Undo / Redo / Complete (CONC12) ---------------------

    abrirFeita(modo) {
        this.feita = { ...feitaVazia(), linhaId: this.focoId, modo };
    }

    fecharFeita() {
        this.feita = { ...feitaVazia(), linhaId: this.focoId };
        // The form's buttons leave the page: give the keyboard back to the queue (Enter, U, O).
        this.focoPedido++;
    }

    escolherMotivo(codigo) {
        this.feita.motivo = codigo;
    }

    /** Field of a nature line in the correction form; refreshes the preview. */
    alterarCorrecao(amlId, campo, valor) {
        const atual = this.feita.alteracoes[amlId] || { aml_id: amlId };
        this.feita.alteracoes = { ...this.feita.alteracoes, [amlId]: { ...atual, [campo]: valor } };
        this.previaCorrecao();
    }

    get alteracoesCorrecao() {
        return Object.values(this.feita.alteracoes);
    }

    get exigeTextoFeita() {
        const feita = this.detalhe?.feita;
        // SEG-1: Correct is judged by the author of the booking, Undo by the current version.
        const desfazer = this.feita.modo === "desfazer" && feita?.exige_texto_desfazer !== undefined;
        return Boolean(desfazer ? feita.exige_texto_desfazer : feita?.exige_texto);
    }

    get podeEnviarFeita() {
        const f = this.feita;
        if (!f.modo || f.enviando || !f.motivo) {
            return false;
        }
        if (this.exigeTextoFeita && !(f.texto || "").trim()) {
            return false;
        }
        return f.modo === "desfazer" || Boolean(f.previa?.ok);
    }

    async previaCorrecao() {
        const linha = this.linhaAtual;
        const alteracoes = this.alteracoesCorrecao;
        if (!linha || !alteracoes.length) {
            this.feita.previa = null;
            return;
        }
        const seq = ++this._interno.seqSimulacao;
        try {
            const res = await this._svc.orm.call(API, "corrigir_previa", [linha.id, alteracoes]);
            if (seq === this._interno.seqSimulacao && !this._interno.destruido) {
                this.feita.previa = res;
            }
        } catch (error) {
            this.feita.previa = { ok: false, bloqueios: [mensagemErro(error).mensagem] };
        }
    }

    async salvarCorrecao() {
        const linha = this.linhaAtual;
        if (!linha || !this.podeEnviarFeita || this.feita.modo !== "corrigir") {
            return null;
        }
        const alteracoes = this.alteracoesCorrecao;
        const escopo = `corrigir:${linha.id}`;
        const chave = this._chavePara(escopo, { alteracoes, motivo: this.feita.motivo, texto: this.feita.texto });
        this.feita.enviando = true;
        this.feita.erro = null;
        try {
            const res = await this._svc.orm.call(API, "corrigir", [linha.id, alteracoes, this.feita.motivo, chave], {
                texto: this.feita.texto || null,
            });
            this._liberarChave(escopo);
            this._svc.notification.add(res.mensagem || _t("Corrected."), { type: "success" });
            this.fecharFeita();
            await this.carregarDetalhe(linha.id);
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this.feita.erro = mensagemErro(error).mensagem;
            return null;
        } finally {
            this.feita.enviando = false;
        }
    }

    /** One button: back to the previous version after a correction, else back to Pending. */
    async confirmarDesfazer() {
        const linha = this.linhaAtual;
        if (!linha || !this.podeEnviarFeita || this.feita.modo !== "desfazer") {
            return null;
        }
        const voltaVersao = Boolean(this.detalhe?.feita?.desfazer_volta_versao);
        const escopo = `desfazer:${linha.id}`;
        const chave = this._chavePara(escopo, { motivo: this.feita.motivo, texto: this.feita.texto });
        this.feita.enviando = true;
        this.feita.erro = null;
        try {
            const res = await this._svc.orm.call(API, "desfazer", [[linha.id], this.feita.motivo, chave], {
                texto: this.feita.texto || null,
            });
            this._liberarChave(escopo);
            const recusadas = res.recusadas || [];
            if (recusadas.length) {
                this.feita.erro = recusadas.map((r) => r.motivo).join("\n");
                return res;
            }
            const decisaoId = (res.decisao_ids || [])[0];
            this.pilhaDesfazer = this.pilhaDesfazer.filter((x) => x.linhaId !== linha.id);
            this._svc.notification.add(
                voltaVersao ? _t("Back to the previous version.") : _t("Undone: the line is back in Pending."),
                {
                    type: "info",
                    buttons: decisaoId
                        ? [{ name: _t("Redo"), primary: true, onClick: () => this.refazer(decisaoId) }]
                        : [],
                }
            );
            this.fecharFeita();
            if (voltaVersao) {
                await this.carregarDetalhe(linha.id);
            } else if (this.filtros.aba === "feitas" || this.filtros.aba === "completar") {
                this._focarDepoisDeRemover([linha.id]);
                this._removerLinhas([linha.id]);
            }
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this.feita.erro = mensagemErro(error).mensagem;
            return null;
        } finally {
            this.feita.enviando = false;
        }
    }

    async refazer(decisaoId) {
        try {
            const chave = this._svc.gerarChave();
            const res = await this._svc.orm.call(API, "refazer", [decisaoId, chave]);
            this._svc.notification.add(res.mensagem || _t("Redone."), { type: "success" });
            if (this.focoId) {
                this.carregarDetalhe(this.focoId);
            }
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        }
    }

    /** Complete queue: fill the blank product/partner (common case, or the chosen ones). */
    async completarLote(ids, { productId = null, partnerId = null } = {}) {
        if (this.loteEmVoo || !ids.length) {
            return null;
        }
        const escopo = "lote:completar";
        const chave = this._chavePara(escopo, { ids: [...ids].sort((a, b) => a - b), productId, partnerId });
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "completar_lote", [ids, chave], {
                product_id: productId,
                partner_id: partnerId,
            });
            this._liberarChave(escopo);
            const puladas = res.puladas || [];
            if (puladas.length) {
                this._svc.notification.add(puladas.map((p) => p.motivo).join("\n"), {
                    type: "warning",
                    title: _t("%s line(s) not completed", puladas.length),
                });
            }
            if ((res.feitas || []).length) {
                this._svc.notification.add(_t("%s line(s) completed.", res.feitas.length), { type: "success" });
            }
            if (this.focoId) {
                this.carregarDetalhe(this.focoId);
            }
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    /** Complete queue: dismiss lines with a reason (Manager; recorded in the trail). */
    async dispensarCompletar(ids, motivo) {
        if (this.loteEmVoo || !ids.length || !(motivo || "").trim()) {
            return null;
        }
        const escopo = "lote:dispensar";
        const chave = this._chavePara(escopo, { ids: [...ids].sort((a, b) => a - b), motivo });
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "dispensar_completar", [ids, motivo, chave]);
            this._liberarChave(escopo);
            const puladas = res.puladas || [];
            if (puladas.length) {
                this._svc.notification.add(puladas.map((p) => p.motivo).join("\n"), { type: "warning" });
            }
            if ((res.feitas || []).length) {
                this._svc.notification.add(_t("%s line(s) dismissed from Complete.", res.feitas.length), {
                    type: "success",
                });
            }
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    /** Account of a product on the current line (`gzc.api.conta_produto`), or `false`. */
    async contaDoProduto(productId) {
        const linha = this.linhaAtual;
        if (!linha || !productId) {
            return false;
        }
        try {
            return await this._svc.orm.call(API, "conta_produto", [linha.id, productId]);
        } catch {
            return false; // the account stays as the user chose it
        }
    }

    dividir() {
        const p = this.propostas.lancar;
        const falta = Math.max(Math.abs(centavos(this.abaPainel === "lancar" ? this.soma.falta : 0)), 0);
        const base = p.rateio[0] || {};
        p.rateio = [
            ...p.rateio,
            {
                account_id: false,
                valor: falta / 100,
                partner_id: base.partner_id || false,
                product_id: false,
                analiticos: [],
                rotulo: base.rotulo || "",
            },
        ];
        this.abaPainel = "lancar";
    }

    // 2611: cost centers of a split line
    adicionarAnalitico(indice) {
        const r = this.propostas.lancar.rateio[indice];
        if (!r) {
            return;
        }
        const lista = [...(r.analiticos || [])];
        if (!lista.length) {
            lista.push({ id: false, pct: 100 });
        } else {
            const usado = lista.reduce((s, a) => s + (Number(a.pct) || 0), 0);
            lista.push({ id: false, pct: Math.max(Math.round((100 - usado) * 100) / 100, 0) });
        }
        r.analiticos = lista;
        this.propostas.lancar.origem = "manual";
    }

    atualizarAnalitico(indice, pos, valores) {
        const r = this.propostas.lancar.rateio[indice];
        if (r && r.analiticos?.[pos]) {
            r.analiticos = r.analiticos.map((a, i) => (i === pos ? { ...a, ...valores } : a));
            this.propostas.lancar.origem = "manual";
        }
    }

    removerAnalitico(indice, pos) {
        const r = this.propostas.lancar.rateio[indice];
        if (r) {
            r.analiticos = (r.analiticos || []).filter((_, i) => i !== pos);
            if (r.analiticos.length === 1) {
                r.analiticos = [{ ...r.analiticos[0], pct: 100 }];
            }
            this.propostas.lancar.origem = "manual";
        }
    }

    removerRateio(indice) {
        const p = this.propostas.lancar;
        if (p.rateio.length > 1) {
            p.rateio = p.rateio.filter((_, i) => i !== indice);
        }
        this._simularDepois();
    }

    // --- Transferir ----------------------------------------------------------

    /**
     * Destination account of a transfer. A journal of another company turns it
     * into a transfer between companies (``company_destino_id``); the server
     * converts ``transferir`` + another company into ``intercompany``.
     */
    definirDestino(journalId, companyId = false) {
        const p = this.propostas.transferir;
        const minha = this.linhaAtual?.empresa?.id;
        p.journal_destino_id = journalId || false;
        p.company_destino_id = companyId && companyId !== minha ? companyId : false;
        const par = this.detalhe?.par;
        const casaPar =
            par &&
            ((par.journal && par.journal.id === p.journal_destino_id) ||
                (p.company_destino_id && par.empresa?.id === p.company_destino_id));
        p.linha_par_id = casaPar ? par.linha_id : false;
        p.origem = "manual";
    }

    // -------------------------------------------------------------------------
    // Decision (§2.4 "Esquema decisao")
    // -------------------------------------------------------------------------

    decisao() {
        const p = this.proposta;
        const d = {
            acao: p.acao,
            // 2611: the note doubles as the justification of a write-off above the tolerance
            justificativa: (p.justificativa || this.nota || "").trim(),
            sugestao_impressao: this.detalhe?.sugestao?.impressao || "",
            nota: (this.nota || "").trim(),
        };
        if (p.partner_id) {
            d.partner_id = p.partner_id;
        }
        if (p.acao === "casar") {
            d.aml_ids = [...p.aml_ids];
            const valores = {};
            for (const id of p.aml_ids) {
                if (p.valores[id] !== undefined && p.valores[id] !== null) {
                    valores[String(id)] = Math.abs(centavos(p.valores[id])) / 100;
                }
            }
            d.valores = valores;
            d.linhas_irmas = [...p.linhas_irmas];
            d.diferenca = p.diferenca?.modo
                ? { modo: p.diferenca.modo, account_id: p.diferenca.account_id || null }
                : { modo: null, account_id: null };
        } else if (p.acao === "lancar") {
            d.rateio = p.rateio.map((r) => ({
                account_id: r.account_id,
                valor: Math.abs(centavos(r.valor)) / 100,
                partner_id: r.partner_id || null,
                product_id: r.product_id || null,
                analytic_distribution: distribuicaoDe(r.analiticos),
                rotulo: r.rotulo || "",
            }));
        } else if (p.acao === "transferir") {
            d.journal_destino_id = p.journal_destino_id;
            if (p.company_destino_id) {
                d.company_destino_id = p.company_destino_id;
            }
            if (p.linha_par_id) {
                d.linha_par_id = p.linha_par_id;
            }
        }
        return d;
    }

    /** One key per intent: same line + same decision → same key (retry-safe). */
    _chavePara(escopo, conteudo) {
        const assinatura = JSON.stringify(conteudo);
        const atual = this._interno.chaves[escopo];
        if (atual && atual.assinatura === assinatura) {
            return atual.chave;
        }
        const chave = this._svc.gerarChave();
        this._interno.chaves[escopo] = { assinatura, chave };
        return chave;
    }

    _liberarChave(escopo) {
        delete this._interno.chaves[escopo];
    }

    // -------------------------------------------------------------------------
    // Writes
    // -------------------------------------------------------------------------

    async confirmar() {
        const linha = this.linhaAtual;
        if (!linha || this.emVoo[linha.id] || !this.podeConfirmar) {
            return null;
        }
        const decisao = this.decisao();
        const escopo = `aplicar:${linha.id}`;
        const chave = this._chavePara(escopo, decisao);
        this.emVoo[linha.id] = true; // lock before the first await
        this.erroAcao = null;
        // The button gets disabled: keep the keyboard in the queue meanwhile.
        this.focoPedido++;
        try {
            const res = await this._svc.orm.call(API, "aplicar", [linha.id, decisao, chave]);
            this._liberarChave(escopo);
            this._aposConciliar(linha, res || {});
            return res;
        } catch (error) {
            this._tratarErroAplicar(linha, error, escopo);
            return null;
        } finally {
            delete this.emVoo[linha.id];
        }
    }

    /** Reaction to the stable error codes of ``aplicar`` (T10 item 12). */
    _tratarErroAplicar(linha, error, escopo) {
        const erro = mensagemErro(error);
        const codigo = codigoErro(error);
        if (codigo === "conflict") {
            // Reconciled by someone else (or deleted): the line leaves the queue.
            this._liberarChave(escopo);
            const proxima = this._proximaMesmoNivel(linha, false);
            const tinhaFoco = this.focoId === linha.id;
            this._removerLinhas([linha.id]);
            if (tinhaFoco) {
                this.focoId = false;
                this.detalhe = null;
                if (proxima) {
                    this.focar(proxima.id);
                }
            }
            this._svc.notification.add(erro.mensagem, { type: "warning" });
            this.carregar({ silencioso: true });
            return;
        }
        if (codigo === "changed") {
            // The suggestion changed under the user: show why and reload the panel.
            this._liberarChave(escopo);
            if (this.focoId === linha.id) {
                this.erroAcao = { ...erro, codigo };
                this.carregarDetalhe(linha.id);
            } else {
                this._svc.notification.add(erro.mensagem, { type: "warning" });
            }
            return;
        }
        if (codigo === "locked") {
            erro.mensagem = _t("%s Try again in a moment.", erro.mensagem);
        }
        if (this.focoId === linha.id) {
            this.erroAcao = { ...erro, codigo };
        } else {
            this._svc.notification.add(erro.mensagem, { type: "danger" });
        }
    }

    /** Enter / main button: resolve, undo (Done) or mark as reviewed (To review). */
    executarPrincipal() {
        const linha = this.linhaAtual;
        if (!linha) {
            return null;
        }
        const modo = this.modoPainel;
        if (modo === "revisar") {
            return this.marcarRevisado([linha.decisao_id], linha.id);
        }
        if (modo === "feita") {
            // CONC12: Undo asks the one-tap reason first; Enter again confirms it.
            if (this.feita.modo === "desfazer") {
                return this.confirmarDesfazer();
            }
            if (this.feita.modo === "corrigir") {
                return this.salvarCorrecao();
            }
            this.abrirFeita("desfazer");
            return null;
        }
        return this.confirmar();
    }

    async desfazerLinha(linhaId) {
        const res = await this.desfazer([linhaId], _t("Undone from the reconciliation screen"));
        if (res && (res.feitas || []).includes(linhaId)) {
            this.pilhaDesfazer = this.pilhaDesfazer.filter((x) => x.linhaId !== linhaId);
        }
        return res;
    }

    async marcarRevisado(decisaoIds, linhaId = false) {
        const ids = decisaoIds.filter(Boolean);
        if (!ids.length || this.loteEmVoo) {
            return null;
        }
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "marcar_revisado", [ids]);
            if (linhaId) {
                this._focarDepoisDeRemover([linhaId]);
                this._removerLinhas([linhaId]);
            }
            this._svc.notification.add(_t("Marked as reviewed."), { type: "success" });
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    /** Removes the line, moves focus to the next line of the same level (§2.5). */
    _aposConciliar(linha, res) {
        const proxima = this._proximaMesmoNivel(linha, res.proxima_linha_id);
        const tinhaFoco = this.focoId === linha.id;
        this._removerLinhas([linha.id]);
        if (res.decisao_id || res.ok !== false) {
            this.pilhaDesfazer.push({
                linhaId: linha.id,
                decisaoId: res.decisao_id || false,
                rotulo: linha.historico,
            });
        }
        if (tinhaFoco) {
            this.focoId = false;
            this.detalhe = null;
            if (proxima) {
                this.focar(proxima.id);
            } else {
                this.focoPedido++;
            }
        }
        this._svc.notification.add(res.mensagem || _t("Reconciled"), {
            type: "success",
            autocloseDelay: 6000,
            buttons: [{ name: _t("Undo (U)"), onClick: () => this.desfazerUltima() }],
        });
        this.carregar({ silencioso: true });
    }

    _proximaMesmoNivel(linha, proximaServidor) {
        const idx = this.linhas.findIndex((l) => l.id === linha.id);
        const depois = this.linhas.slice(idx + 1).filter((l) => !this.emVoo[l.id]);
        const antes = this.linhas.slice(0, idx).filter((l) => !this.emVoo[l.id]);
        return (
            depois.find((l) => l.exibicao === linha.exibicao) ||
            this.linhas.find((l) => l.id === proximaServidor && l.id !== linha.id) ||
            depois[0] ||
            antes[antes.length - 1] ||
            null
        );
    }

    _removerLinhas(ids) {
        const fora = new Set(ids);
        const antes = this.linhas.length;
        this.linhas = this.linhas.filter((l) => !fora.has(l.id));
        const removidas = antes - this.linhas.length;
        this.total = Math.max(this.total - removidas, 0);
        const aba = this.filtros.aba;
        if (this.contadores[aba] !== undefined) {
            this.contadores[aba] = Math.max(this.contadores[aba] - removidas, 0);
        }
        this.selecionadas = this.selecionadas.filter((id) => !fora.has(id));
    }

    _focarDepoisDeRemover(ids) {
        if (!ids.includes(this.focoId)) {
            return;
        }
        const restante = this.linhas.find((l) => !ids.includes(l.id));
        this.focoId = false;
        this.detalhe = null;
        if (restante) {
            this.focar(restante.id);
        }
    }

    async aplicarLote(ids) {
        if (this.loteEmVoo || !ids.length) {
            return null;
        }
        const escopo = "lote:aplicar";
        const chave = this._chavePara(escopo, [...ids].sort((a, b) => a - b));
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "aplicar_lote", [ids, chave]);
            this._liberarChave(escopo);
            const feitas = res.feitas || [];
            const puladas = res.puladas || [];
            const proxima = this.linhas.find((l) => !feitas.includes(l.id) && l.id !== this.focoId);
            const focoSaiu = feitas.includes(this.focoId);
            this._removerLinhas(feitas);
            for (const p of puladas) {
                const linha = this.linhas.find((l) => l.id === p.id);
                if (linha) {
                    linha.motivo_pulada = p.motivo;
                }
            }
            if (focoSaiu) {
                this.focoId = false;
                this.detalhe = null;
                const alvo = this.linhas.find((l) => l.id === proxima?.id) || this.linhas[0];
                if (alvo) {
                    this.focar(alvo.id);
                }
            }
            this._svc.notification.add(
                puladas.length
                    ? _t("%(feitas)s reconciled, %(puladas)s skipped (changed since the suggestion).", {
                          feitas: feitas.length,
                          puladas: puladas.length,
                      })
                    : _t("%s reconciled.", feitas.length),
                { type: puladas.length ? "warning" : "success" }
            );
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    async classificarLote(ids, rateio) {
        if (this.loteEmVoo || !ids.length) {
            return null;
        }
        const escopo = "lote:classificar";
        const chave = this._chavePara(escopo, { ids: [...ids].sort((a, b) => a - b), rateio });
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "classificar_lote", [ids, rateio, chave]);
            this._liberarChave(escopo);
            const feitas = res.feitas || [];
            this._focarDepoisDeRemover(feitas);
            this._removerLinhas(feitas);
            const puladas = res.puladas || [];
            this._svc.notification.add(
                puladas.length
                    ? _t("%(feitas)s classified, %(puladas)s skipped.", {
                          feitas: feitas.length,
                          puladas: puladas.length,
                      })
                    : _t("%s classified.", feitas.length),
                { type: puladas.length ? "warning" : "success" }
            );
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    async adiar(ids, ate, motivo, responsavelId = false) {
        if (this.loteEmVoo || !ids.length) {
            return null;
        }
        const escopo = "lote:adiar";
        const chave = this._chavePara(escopo, { ids: [...ids].sort((a, b) => a - b), ate, motivo, responsavelId });
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "adiar", [ids, ate, motivo], {
                responsavel_id: responsavelId || null,
                chave,
            });
            this._liberarChave(escopo);
            const feitas = res.feitas || ids;
            this._focarDepoisDeRemover(feitas);
            this._removerLinhas(feitas);
            this._svc.notification.add(_t("Left for later: %s line(s).", feitas.length), {
                type: "success",
            });
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    async desfazer(ids, motivo) {
        if (this.loteEmVoo || !ids.length) {
            return null;
        }
        const escopo = "lote:desfazer";
        const chave = this._chavePara(escopo, { ids: [...ids].sort((a, b) => a - b), motivo });
        this.loteEmVoo = true;
        try {
            const res = await this._svc.orm.call(API, "desfazer", [ids, motivo, chave]);
            this._liberarChave(escopo);
            const recusadas = res.recusadas || [];
            if (this.filtros.aba === "feitas") {
                const feitas = res.feitas || [];
                this._focarDepoisDeRemover(feitas);
                this._removerLinhas(feitas);
            }
            if (recusadas.length) {
                this._svc.notification.add(recusadas.map((r) => r.motivo).join("\n"), {
                    type: "warning",
                    title: _t("Could not undo %s line(s)", recusadas.length),
                });
            } else {
                this._svc.notification.add(_t("Undone."), { type: "info" });
            }
            this.carregar({ silencioso: true });
            return res;
        } catch (error) {
            this._svc.notification.add(mensagemErro(error).mensagem, { type: "danger" });
            return null;
        } finally {
            this.loteEmVoo = false;
        }
    }

    async desfazerUltima() {
        const ultima = this.pilhaDesfazer[this.pilhaDesfazer.length - 1];
        if (!ultima) {
            this._svc.notification.add(_t("Nothing to undo in this session."), { type: "info" });
            return null;
        }
        const res = await this.desfazer([ultima.linhaId], _t("Undone from the reconciliation screen"));
        if (res && (res.feitas || []).includes(ultima.linhaId)) {
            this.pilhaDesfazer = this.pilhaDesfazer.filter((x) => x !== ultima);
        }
        return res;
    }

    // --- Import and rules (dialogs call these) --------------------------------

    importarPrevia(journalId, nome, arquivoB64, mapeamento = null) {
        return this._svc.orm.call(API, "importar_previa", [journalId, nome, arquivoB64], { mapeamento });
    }

    importar(token, forcarIndices, ignorarLinhasComErro = false) {
        const escopo = "importar";
        const chave = this._chavePara(escopo, { token, forcarIndices, ignorarLinhasComErro });
        return this._svc.orm
            .call(API, "importar", [token], {
                forcar_indices: forcarIndices,
                chave,
                ignorar_linhas_com_erro: Boolean(ignorarLinhasComErro),
            })
            .then((res) => {
                this._liberarChave(escopo);
                return res;
            });
    }

    notificar(mensagem, type = "info") {
        this._svc.notification.add(mensagem, { type });
    }

    regraPrevia(vals) {
        return this._svc.orm.call(API, "regra_previa", [vals]);
    }

    /** ``vals`` exactly as previewed, plus ``previa_token`` (§2.4; T11 refuses unknown keys). */
    regraSalvar(vals, aplicarPendentes) {
        const escopo = "regra";
        const chave = this._chavePara(escopo, { vals, aplicarPendentes });
        return this._svc.orm.call(API, "regra_salvar", [vals, aplicarPendentes, chave]).then((res) => {
            this._liberarChave(escopo);
            return res;
        });
    }

    /** After an import the cron computes suggestions; poll every 3 s, max 60 s (§4.3). */
    acompanharSugestoes({ intervalo = 3000, maximo = 20 } = {}) {
        this.pararAcompanhamento();
        let rodadas = 0;
        this.calculando = true;
        const passo = async () => {
            if (this._interno.destruido) {
                return;
            }
            rodadas++;
            await this.carregar({ silencioso: true });
            const pendente = this.linhas.some(linhaCalculando);
            if (pendente && rodadas < maximo) {
                this._interno.acompanhamento = browser.setTimeout(passo, intervalo);
            } else {
                this.calculando = false;
                this._interno.acompanhamento = null;
            }
        };
        this._interno.acompanhamento = browser.setTimeout(passo, intervalo);
    }

    pararAcompanhamento() {
        if (this._interno.acompanhamento) {
            browser.clearTimeout(this._interno.acompanhamento);
            this._interno.acompanhamento = null;
        }
        this.calculando = false;
    }

    destruir() {
        this._interno.destruido = true;
        this._simularDepois.cancel();
        this.pararAcompanhamento();
    }
}
