import { Component, onMounted, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { useDropzone } from "@web/core/dropzone/dropzone_hook";
import { useHotkey } from "@web/core/hotkeys/hotkey_hook";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { ResizablePanel } from "@web/core/resizable_panel/resizable_panel";
import { SIZES } from "@web/core/ui/ui_service";
import { user } from "@web/core/user";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { AbasFila } from "./abas_fila";
import { BarraFiltros } from "./barra_filtros";
import { BarraLote } from "./barra_lote";
import { BarraSaldo } from "./barra_saldo";
import { CartaoQualidade } from "./cartao_qualidade";
import { ConciliarModel } from "./conciliar_model";
import { DialogAtalhos } from "./dialog_atalhos";
import { DialogDepois } from "./dialog_depois";
import { DialogImportar } from "./dialog_importar";
import { DialogRegra } from "./dialog_regra";
import { Fila } from "./fila";
import { dinheiro } from "./formatos";
import { PainelLinha } from "./painel_linha";

const CHAVE_DENSIDADE = "gz_conciliacao.compacta";
const CHAVE_FAIXA_APRENDIZADO = "gz_conciliacao.faixa_aprendizado";

/** Targets that keep their native Enter behaviour (a radio or checkbox has none: Enter confirms). */
const NATIVOS_ENTER = "button, a[href], select";
/** Targets that keep their native Space behaviour (toggle a checkbox / radio). */
const NATIVOS = "button, a[href], select, input[type=checkbox], input[type=radio], [role=radio]";
/** Inside these, arrows move between options instead of queue lines. */
const GRUPOS = "[role=radiogroup], .o_gzc_grade";

function lerPreferencia(chave) {
    try {
        return browser.localStorage.getItem(chave) === "1";
    } catch {
        return false;
    }
}

function lerDensidade() {
    try {
        return browser.localStorage.getItem(CHAVE_DENSIDADE) === "1";
    } catch {
        return false;
    }
}

/**
 * Client action `gz_conciliacao.conciliar` (decision §2.5 / §4): queue on the
 * left, panel on the right, batch bar at the bottom.
 */
export class ConciliarAction extends Component {
    static template = "gz_conciliacao.ConciliarAction";
    static components = {
        AbasFila,
        BarraFiltros,
        BarraLote,
        BarraSaldo,
        CartaoQualidade,
        Dropdown,
        Fila,
        Layout,
        PainelLinha,
        ResizablePanel,
    };
    static props = { ...standardActionServiceProps };
    static path = "conciliar";
    static displayName = _t("Reconcile");

    setup() {
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.actionService = useService("action");
        this.ui = useState(useService("ui"));
        this.rootRef = useRef("root");
        const params = this.props.action?.params || {};
        const filtros = {};
        // Dashboard button (`account.journal.action_gzc_conciliar`) sends `journal_ids`;
        // `journal_id` kept for links built by hand.
        const journalIds = params.journal_ids || (params.journal_id ? [params.journal_id] : []);
        if (journalIds.length) {
            filtros.journal_ids = journalIds.map((id) => parseInt(id, 10)).filter(Boolean);
        }
        this.model = useState(
            new ConciliarModel({ orm: useService("orm"), notification: this.notification, filtros })
        );
        this.orm = useService("orm");
        this.state = useState({
            compacta: lerDensidade(),
            faixaAprendizadoFechada: lerPreferencia(CHAVE_FAIXA_APRENDIZADO),
        });
        this.env.config?.setDisplayName?.(this.props.action?.name || _t("Reconcile"));

        onWillStart(async () => {
            this.model.companhiasPermitidas = (user.allowedCompanies || []).map((c) => ({
                id: c.id,
                name: c.name,
            }));
            try {
                this.model.isGestor = Boolean(await user.hasGroup("gz_conciliacao.group_gzc_gestor"));
            } catch {
                this.model.isGestor = false;
            }
            // Not awaited: the skeleton shows while the queue loads.
            // V19: the bridges open the screen on one line / tab
            // (`statement_line_id`, `aba` = queue tab or casar/lancar/transferir).
            if (params.statement_line_id || params.aba) {
                this.model.abrirNaLinha(params.statement_line_id, { aba: params.aba });
            } else {
                this.model.carregar();
            }
        });
        onMounted(() => {
            this.rootRef.el?.focus({ preventScroll: true });
        });
        // Focus requests when the queue has no list (empty / error state): keep the
        // keyboard inside the screen so U, H, G, Alt+I… still work.
        useEffect(
            () => {
                const raiz = this.rootRef.el;
                const ativo = document.activeElement;
                if (raiz && (!ativo || ativo === document.body || !raiz.contains(ativo))) {
                    raiz.focus({ preventScroll: true });
                }
            },
            () => [this.model.focoPedido]
        );
        onWillUnmount(() => this.model.destruir());
        useDropzone(this.rootRef, (ev) => this.abrirImportar(ev.dataTransfer?.files?.[0]), "o_gzc_dropzone", () =>
            Boolean(this.rootRef.el)
        );
        this.registrarAtalhos();
    }

    // -------------------------------------------------------------------------
    // Layout
    // -------------------------------------------------------------------------

    get display() {
        return { controlPanel: {} };
    }

    get duasColunas() {
        return this.ui.size >= SIZES.LG;
    }

    get redimensionavel() {
        return this.ui.size >= SIZES.XL;
    }

    get telaCheia() {
        return this.ui.size <= SIZES.SM;
    }

    get mostrarPainel() {
        return this.duasColunas || this.model.painelAberto;
    }

    get classeTamanho() {
        if (this.duasColunas) {
            return "o_gzc_duas_colunas";
        }
        return this.telaCheia ? "o_gzc_celular" : "o_gzc_gaveta";
    }

    get larguraFila() {
        return Math.max(Math.round((browser.innerWidth || 1280) * 0.45), 380);
    }

    /**
     * "⋯ More" (decision §4.1, V8 item 7, V14): the month report, rules and the
     * audit lists, reachable by an Operator/Manager without the accounting menus.
     */
    get itensMais() {
        const itens = [
            { label: _t("Month report"), onSelected: () => this.abrirRelatorioMes() },
            { label: _t("Rules"), onSelected: () => this.abrirAcao("account.action_account_reconcile_model") },
            { label: _t("Decisions (audit)"), onSelected: () => this.abrirAcao("gz_conciliacao.action_gzc_decisao") },
            { label: _t("Imports"), onSelected: () => this.abrirAcao("gz_conciliacao.action_gzc_importacao") },
            { label: _t("Learned patterns"), onSelected: () => this.abrirAcao("gz_conciliacao.action_gzc_padrao") },
            { label: _t("Company pairs"), onSelected: () => this.abrirAcao("gz_conciliacao.action_gzc_par_empresa") },
            { label: _t("Quality (pivot)"), onSelected: () => this.abrirAcao("gz_conciliacao.action_gzc_decisao_qualidade") },
        ];
        if (this.model.isGestor) {
            itens.push({ label: _t("Rebuild learning"), onSelected: () => this.reconstruirAprendizado() });
        }
        itens.push(
            { label: _t("Keyboard shortcuts (H)"), onSelected: () => this.abrirAtalhos() },
            {
                label: this.state.compacta ? _t("Comfortable view") : _t("Compact view"),
                onSelected: () => this.alternarDensidade(),
            },
            { label: _t("Undo last action (U)"), onSelected: () => this.model.desfazerUltima() }
        );
        return itens;
    }

    // -------------------------------------------------------------------------
    // Keyboard (§4.2) — all through useHotkey with an area; single keys never
    // fire inside editable fields (hotkey service protection).
    // -------------------------------------------------------------------------

    registrarAtalhos() {
        const area = () => this.rootRef.el;
        const fora = (alvo) => !alvo?.closest?.(NATIVOS);
        // CONC12: a one-tap reason is a button, but Enter on it confirms (choose, then Enter).
        const foraEnter = (alvo) => !alvo?.closest?.(NATIVOS_ENTER) || Boolean(alvo?.closest?.(".o_gzc_motivo_opcao"));
        const foraDeGrupo = (alvo) => !alvo?.closest?.(GRUPOS);
        const m = this.model;
        const comPainel = (cb) => () => {
            if (m.linhaAtual && m.detalhe) {
                cb();
            }
        };
        const add = (tecla, cb, opcoes = {}) => useHotkey(tecla, cb, { area, ...opcoes });

        add("arrowdown", () => m.mover(1), { allowRepeat: true, isAvailable: foraDeGrupo });
        add("j", () => m.mover(1), { allowRepeat: true });
        add("arrowup", () => m.mover(-1), { allowRepeat: true, isAvailable: foraDeGrupo });
        add("k", () => m.mover(-1), { allowRepeat: true });
        add("home", () => m.primeira());
        add("end", () => m.ultima());
        add("pagedown", () => m.paginar(1));
        add(">", () => m.paginar(1));
        add("pageup", () => m.paginar(-1));
        add("<", () => m.paginar(-1));
        add("enter", () => this.acaoPrincipal(), { isAvailable: foraEnter });
        add("shift+enter", () => this.confirmarSelecionadas());
        // Space: select the line for a batch; on an Attention option, choose it (same as
        // the native radio toggle, but explicit so it never depends on the browser).
        const opcao = (alvo) => alvo?.closest?.(".o_gzc_opcoes input[type=radio]");
        add(
            "space",
            ({ target }) => {
                const radio = opcao(target);
                if (radio) {
                    m.escolherOpcao(parseInt(radio.dataset.indice, 10));
                } else {
                    m.alternarSelecao();
                }
            },
            { isAvailable: (alvo) => fora(alvo) || Boolean(opcao(alvo)) }
        );
        add("shift+arrowdown", () => m.estenderSelecao(1), { allowRepeat: true });
        add("shift+arrowup", () => m.estenderSelecao(-1), { allowRepeat: true });
        add("1", comPainel(() => m.trocarAbaPainel("casar")));
        add("2", comPainel(() => m.trocarAbaPainel("lancar")));
        add("3", comPainel(() => m.trocarAbaPainel("transferir")));
        add(
            "f",
            comPainel(() => {
                m.trocarAbaPainel("casar");
                m.pedirFocoCampo("busca");
            })
        );
        add(
            "e",
            comPainel(() => {
                // Attention: the options (↑↓ + Space); Match: the search; else the first field.
                if (m.nivel === "atencao" && m.opcoesAtencao.length) {
                    m.pedirFocoCampo("opcoes");
                } else {
                    m.pedirFocoCampo(m.abaPainel === "casar" ? "busca" : "editar");
                }
            })
        );
        add(
            "d",
            comPainel(() => {
                m.trocarAbaPainel("casar");
                m.pedirFocoCampo("diferenca");
            })
        );
        add(
            "s",
            comPainel(() => {
                m.dividir();
            })
        );
        add("arrowright", () => m.alternarAlternativas(true), { isAvailable: foraDeGrupo });
        add("arrowleft", () => m.alternarAlternativas(false), { isAvailable: foraDeGrupo });
        add("r", comPainel(() => this.abrirRegra()));
        add("a", () => this.abrirDepois({}));
        add("u", () => m.desfazerUltima());
        add("o", () => this.abrirLancamento());
        add("g", () => m.pedirFocoCampo("filtros"));
        add("h", () => this.abrirAtalhos());
        add("escape", ({ target }) => this.escape(target));
    }

    acaoPrincipal() {
        if (!this.duasColunas && !this.model.painelAberto) {
            if (this.model.linhaAtual) {
                this.model.painelAberto = true;
            }
            return;
        }
        if (this.model.modoPainel === "feita" && !this.model.podeAcaoPrincipal) {
            return;
        }
        return this.confirmarOuRegra();
    }

    /**
     * 2611 (owner): "Create rule" checked next to the button — the rule dialog opens first,
     * filled from THIS line (text, account, the split and its cost centers); saving it confirms
     * the line too. Closing the dialog confirms nothing.
     */
    confirmarOuRegra() {
        const m = this.model;
        if (m.criarRegra && m.modoPainel === "normal" && m.abaPainel === "lancar" && m.podeAcaoPrincipal) {
            return this.abrirRegra({ aoSalvar: () => m.executarPrincipal() });
        }
        return m.executarPrincipal();
    }

    escape(alvo) {
        const editavel = alvo && /input|textarea/i.test(alvo.tagName || "");
        if (editavel) {
            alvo.blur();
            this.model.focoPedido++;
            return;
        }
        if (this.model.selecionadas.length) {
            this.model.limparSelecao();
        } else if (!this.duasColunas && this.model.painelAberto) {
            this.fecharPainel();
        }
    }

    // -------------------------------------------------------------------------
    // Actions
    // -------------------------------------------------------------------------

    abrirLinha() {
        if (!this.duasColunas) {
            this.model.painelAberto = true;
        }
    }

    fecharPainel() {
        this.model.painelAberto = false;
        this.model.focoPedido++;
    }

    confirmarSelecionadas(ids = [...this.model.selecionadas]) {
        if (!ids.length || this.model.loteEmVoo || this.model.filtros.aba === "feitas") {
            return;
        }
        const linhas = this.model.linhas.filter((l) => ids.includes(l.id));
        const total = dinheiro(
            linhas.reduce((s, l) => s + Math.round((Number(l.valor) || 0) * 100), 0) / 100,
            linhas[0]?.moeda
        );
        this.dialog.add(ConfirmationDialog, {
            title: _t("Confirm %s line(s)", ids.length),
            body: _t(
                "%(n)s line(s), total %(total)s. Only lines whose proposal is still valid are reconciled; the others are skipped with the reason.",
                { n: ids.length, total }
            ),
            confirmLabel: _t("Confirm"),
            confirm: () => this.model.aplicarLote(ids),
            cancel: () => {},
        });
    }

    abrirDepois({ lote = false, motivoFixo } = {}) {
        const foco = this.model.focoId ? [this.model.focoId] : [];
        let ids = foco;
        if (!motivoFixo && (lote || this.model.selecionadas.length)) {
            ids = [...this.model.selecionadas];
        }
        if (!ids.length) {
            return;
        }
        const props = { model: this.model, ids };
        if (motivoFixo) {
            props.motivoFixo = motivoFixo;
        }
        this.dialog.add(DialogDepois, props);
    }

    abrirRegra({ aoSalvar } = {}) {
        const linha = this.model.linhaAtual;
        if (linha) {
            this.dialog.add(DialogRegra, aoSalvar ? { model: this.model, linha, aoSalvar } : { model: this.model, linha });
        }
    }

    abrirImportar(arquivo) {
        const journalId = this.model.filtros.journal_ids.length === 1 ? this.model.filtros.journal_ids[0] : false;
        const props = {
            model: this.model,
            journalId,
            onImportado: (journal, res) => this.aposImportar(journal, res),
        };
        if (arquivo) {
            props.arquivo = arquivo;
        }
        this.dialog.add(DialogImportar, props);
    }

    async aposImportar(journalId, res) {
        this.notification.add(_t("%s new line(s) imported.", res?.n_novas ?? 0), { type: "success" });
        await this.model.definirFiltros({ journal_ids: journalId ? [journalId] : [], aba: "pendentes" });
        if (res?.cron_disparado) {
            this.model.acompanharSugestoes();
        }
        // The dialog gives the focus back to the button that opened it: the keyboard
        // goes back to the queue instead (Enter must confirm, not re-open the import).
        this.model.focoPedido++;
    }

    abrirAtalhos() {
        this.dialog.add(DialogAtalhos, {});
    }

    abrirAcao(xmlid) {
        return this.actionService.doAction(xmlid);
    }

    /** Month report of the account in scope (`account.journal.action_gzc_relatorio_mes`). */
    async abrirRelatorioMes() {
        const journalId = this.model.diarioUnico;
        if (journalId) {
            const acao = await this.orm.call("account.journal", "action_gzc_relatorio_mes", [[journalId]]);
            return this.actionService.doAction(acao);
        }
        return this.actionService.doAction("gz_conciliacao.action_gzc_relatorio_mes");
    }

    /** Manager: queue the learning rebuild (V14 → `aprendizado.agendar_reconstrucao`). */
    reconstruirAprendizado() {
        this.dialog.add(ConfirmationDialog, {
            title: _t("Rebuild learning"),
            body: _t(
                "The learned patterns of the selected companies are rebuilt from the last 12 months in the background. Suggestions keep working meanwhile."
            ),
            confirmLabel: _t("Rebuild"),
            confirm: async () => {
                await this.orm.call("gzc.api", "reconstruir_aprendizado", [], {
                    company_ids: [...this.model.filtros.company_ids],
                });
                this.notification.add(_t("Learning rebuild queued."), { type: "success" });
            },
            cancel: () => {},
        });
    }

    fecharFaixaAprendizado() {
        this.state.faixaAprendizadoFechada = true;
        try {
            browser.localStorage.setItem(CHAVE_FAIXA_APRENDIZADO, "1");
        } catch {
            // Preference only.
        }
    }

    get mostrarFaixaAprendizado() {
        const n = this.model.painelInfo?.aprendizado?.n || 0;
        return n > 0 && !this.state.faixaAprendizadoFechada;
    }

    get textoAprendizado() {
        const a = this.model.painelInfo.aprendizado;
        return _t("Learned from %(n)s reconciliations in the last %(meses)s months.", {
            n: a.n,
            meses: a.meses || 12,
        });
    }

    abrirLancamento() {
        const moveId = this.model.detalhe?.linha?.move_id;
        if (this.model.modoPainel === "normal" || !moveId) {
            return;
        }
        return this.abrirMove(moveId);
    }

    abrirMove(moveId) {
        return this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "account.move",
            res_id: moveId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    abrirLink(item) {
        if (!item.link) {
            return;
        }
        if (typeof item.link === "string" && item.link.startsWith("/")) {
            browser.location.assign(item.link);
        } else {
            this.actionService.doAction(item.link);
        }
    }

    alternarDensidade() {
        this.state.compacta = !this.state.compacta;
        try {
            browser.localStorage.setItem(CHAVE_DENSIDADE, this.state.compacta ? "1" : "0");
        } catch {
            // Preference only; ignore storage errors.
        }
    }
}

registry.category("actions").add("gz_conciliacao.conciliar", ConciliarAction);
