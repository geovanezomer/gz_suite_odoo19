import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";

/**
 * T12 — the tours of the Reconcile screen (decision §5 T12, UI-X U2–U6), plus the two of the
 * final audit (rubric §6 item 7): 7 "Check with an account change" (≤ 3 interactions) and 8
 * "100 lines (70 Ready / 20 Check / 10 Attention)", timed end to end.
 *
 * Convention: a step whose `content` starts with "[n]" is ONE user interaction
 * (a key, a click, or typing a word); steps without "[n]" only wait for the
 * screen (no interaction). tests/test_tours.py builds the data and checks the
 * accounting result; the interaction count of each flow is the highest "[n]".
 */

const tours = registry.category("web_tour.tours");

/** Panel of the line whose bank text contains `texto`, loaded and ready to act. */
function painelPronto(texto) {
    return {
        content: `panel of "${texto}" loaded`,
        trigger: `.o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(${texto})) .o_gzc_principal:enabled`,
    };
}

function linhaSumiu(texto) {
    return {
        content: `"${texto}" left the queue`,
        trigger: `.o_gzc_fila:not(:has(.o_gzc_item:contains(${texto})))`,
    };
}

function enter(n, texto) {
    return [painelPronto(texto), { content: `[${n}] Enter confirms "${texto}"`, trigger: ".o_gzc_conciliar", run: "press Enter" }];
}

// -----------------------------------------------------------------------------
// 1. Enter confirms a Ready line (U2: 1 interaction, 0 modals)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_1_enter_pronto", {
    steps: () => [
        {
            content: "the first line is Ready, with verb + target on the button",
            trigger: ".o_gzc_item_focada:contains(CLINICA ALFA) .o_gzc_selo_pronto:contains(Ready)",
        },
        painelPronto("CLINICA ALFA"),
        { content: "[1] Enter", trigger: ".o_gzc_conciliar", run: "press Enter" },
        linhaSumiu("CLINICA ALFA"),
        { content: "the focus went to the next Ready line", trigger: ".o_gzc_item_focada:contains(CLINICA BETA)" },
        { content: "no modal on the way", trigger: "body:not(:has(.modal))" },
        { content: "success toast with Undo", trigger: ".o_notification:has(button:contains(Undo))" },
    ],
});

// -----------------------------------------------------------------------------
// 2. Batch of Ready lines (3 interactions; the dialog is the deliberate check)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_2_lote_prontos", {
    steps: () => [
        { content: "queue loaded", trigger: ".o_gzc_aba_prontos .badge:contains(3)" },
        { content: "[1] Ready tab", trigger: ".o_gzc_aba_prontos", run: "click" },
        { content: "the three Ready lines", trigger: ".o_gzc_confirmar_prontos:contains(Confirm all 3 ready)" },
        { content: "[2] Confirm all", trigger: ".o_gzc_confirmar_prontos", run: "click" },
        { content: "[3] confirm the summary", trigger: ".modal .modal-footer .btn-primary", run: "click" },
        { content: "summary toast", trigger: ".o_notification:contains(3 reconciled)" },
        { content: "Ready tab empty", trigger: ".o_gzc_aba_prontos .badge:contains(0)" },
    ],
});

// -----------------------------------------------------------------------------
// 3. 1:N with a difference (U4: ≤ 6 interactions, all in the panel)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_3_um_para_n", {
    steps: () => [
        { content: "line without suggestion", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(CLIENTE 0099)) .o_gzc_selo_grande:contains(No suggestion)" },
        { content: "[1] F: find open items", trigger: ".o_gzc_conciliar", run: "press f" },
        { content: "candidates listed", trigger: "tr.o_gzc_candidato:contains(1,500.00)" },
        { content: "[2] mark the 1,500.00 invoice", trigger: "tr.o_gzc_candidato:contains(1,500.00) .o_gzc_candidato_check", run: "click" },
        { content: "[3] mark the 1,000.00 invoice", trigger: "tr.o_gzc_candidato:contains(1,000.00) .o_gzc_candidato_check", run: "click" },
        { content: "sum shows the difference of 20.00", trigger: ".o_gzc_soma_falta .o_gzc_soma_falta_valor:contains(20.00)" },
        { content: "difference options from simular", trigger: ".o_gzc_dif_opcao[data-modo=baixar]" },
        { content: "[4] D: difference block", trigger: ".o_gzc_conciliar", run: "press d" },
        { content: "[5] post the difference to the fee account", trigger: ".o_gzc_dif_opcao[data-modo=baixar]", run: "click" },
        { content: "sum closed, button enabled", trigger: ".o_gzc_rodape_painel:has(.o_gzc_soma_ok) .o_gzc_principal:enabled" },
        { content: "[6] Enter", trigger: ".o_gzc_conciliar", run: "press Enter" },
        linhaSumiu("CLIENTE 0099"),
    ],
});

// -----------------------------------------------------------------------------
// 4. Transfer between companies with its pair (U5: ≤ 2 interactions)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_4_entre_empresas", {
    steps: () => [
        { content: "both companies in view: company badges", trigger: ".o_gzc_item:contains(TED ENV) .o_gzc_selo_empresa:contains(FOR)" },
        { content: "[1] open the FOR line", trigger: ".o_gzc_item:contains(TED ENV)", run: "click" },
        {
            content: "Transfer tab, other end found in MFU, Check (never Ready)",
            trigger: ".o_gzc_painel:has(.o_gzc_aba_painel_transferir.active):has(.o_gzc_selo_grande:contains(Check)) .o_gzc_par:contains(MFU)",
        },
        painelPronto("TED ENV"),
        { content: "[2] Enter", trigger: ".o_gzc_conciliar", run: "press Enter" },
        linhaSumiu("TED ENV"),
        linhaSumiu("TED REC FORTALEZA"),
    ],
});

// -----------------------------------------------------------------------------
// 5. Rule from the line (preview mandatory; Ctrl+Enter saves and applies)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_5_regra", {
    steps: () => [
        { content: "fee line without suggestion", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(SERVICOS 09/2026)) .o_gzc_selo_grande:contains(No suggestion)" },
        { content: "[1] R: rule from the line", trigger: ".o_gzc_conciliar", run: "press r" },
        { content: "fixed part of the text suggested", trigger: ".o_gzc_regra_texto:value(TARIFA PACOTE SERVICOS)" },
        { content: "[2] type the account", trigger: ".o_gzc_dialog_regra .o_record_selector input", run: "edit 3.99.01" },
        { content: "account found", trigger: ".o-autocomplete--dropdown-item:contains(Bank fees)" },
        { content: "[3] Enter picks it", trigger: ".o_gzc_dialog_regra .o_record_selector input", run: "press Enter" },
        { content: "preview: 2 pending lines", trigger: ".o_gzc_previa:contains(2 pending line)" },
        { content: "save enabled after the preview", trigger: ".o_gzc_regra_salvar:enabled" },
        { content: "[4] Ctrl+Enter saves and applies", trigger: ".o_gzc_dialog_regra", run: "press control+Enter" },
        { content: "saved", trigger: ".o_notification:contains(Rule saved)" },
        { content: "the line now follows the rule", trigger: ".o_gzc_item:contains(SERVICOS 10/2026) .o_gzc_selo_confira" },
    ],
});

// -----------------------------------------------------------------------------
// 6. Keyboard-only session: import → 20 mixed lines → 1 rule → undo 1 (U6)
// -----------------------------------------------------------------------------
const PRONTOS = [
    "CLINICA ALFA",
    "CLINICA BETA",
    "CLINICA GAMA",
    "CLINICA DELTA",
    "CLINICA EPSILON",
    "CLINICA ZETA",
    "CLINICA ETA",
    "CLINICA TETA",
    "CLINICA IOTA",
    "CLINICA KAPA",
];
const TARIFAS = ["SERVICOS 11", "SERVICOS 12", "SERVICOS 13", "SERVICOS 14", "SERVICOS 15"];
const LANCAR = ["CENTRAL PARKING", "PADARIA SAO JOSE", "AR CONDICIONADO", "FARMACIA POPULAR"];

function sessao() {
    let n = 0;
    const i = () => ++n;
    const passos = [
        { content: "empty account", trigger: ".o_gzc_vazio_sem_extrato, .o_gzc_vazio" },
        { content: `[${i()}] Alt+I: import`, trigger: ".o_gzc_conciliar", run: "press alt+i" },
        {
            content: `[${i()}] choose the OFX file (the browser file chooser, simulated)`,
            trigger: ".o_gzc_dialog_importar .o_gzc_arquivo_input",
            async run() {
                const [anexo] = await rpc("/web/dataset/call_kw/ir.attachment/search_read", {
                    model: "ir.attachment",
                    method: "search_read",
                    args: [[["name", "=", "t12_sessao_teclado.ofx"]], ["id"]],
                    kwargs: {},
                });
                const resposta = await fetch(`/web/content/${anexo.id}?download=true`);
                const arquivo = new File([await resposta.blob()], "t12_sessao_teclado.ofx");
                const dt = new DataTransfer();
                dt.items.add(arquivo);
                this.anchor.files = dt.files;
                this.anchor.dispatchEvent(new Event("change", { bubbles: true }));
            },
        },
        { content: "file read", trigger: ".o_gzc_zona_arquivo:contains(t12_sessao_teclado.ofx)" },
        { content: "account chosen by default", trigger: ".o_gzc_importar_previa:enabled" },
        { content: `[${i()}] Ctrl+Enter: preview`, trigger: ".o_gzc_dialog_importar", run: "press control+Enter" },
        { content: "20 new lines", trigger: ".o_gzc_kpi_novas .o_gzc_imp_kpi_n:contains(20)" },
        { content: "import enabled", trigger: ".o_gzc_importar:enabled" },
        { content: `[${i()}] Ctrl+Enter: import`, trigger: ".o_gzc_dialog_importar", run: "press control+Enter" },
        { content: "queue with the 20 lines", trigger: ".o_gzc_aba_pendentes .badge:contains(20)" },
    ];
    for (const nome of PRONTOS) {
        passos.push(...enter(i(), nome));
    }
    // The first fee line has no suggestion: teach a rule (R → account → Ctrl+Enter).
    passos.push(
        { content: "first fee line, no suggestion", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(SERVICOS 11)) .o_gzc_selo_grande:contains(No suggestion)" },
        { content: `[${i()}] R`, trigger: ".o_gzc_conciliar", run: "press r" },
        { content: `[${i()}] type the account`, trigger: ".o_gzc_dialog_regra .o_record_selector input", run: "edit 3.99.01" },
        { content: "account found", trigger: ".o-autocomplete--dropdown-item:contains(Bank fees)" },
        { content: `[${i()}] Enter picks it`, trigger: ".o_gzc_dialog_regra .o_record_selector input", run: "press Enter" },
        { content: "preview: 5 pending lines", trigger: ".o_gzc_previa:contains(5 pending line)" },
        { content: "save enabled", trigger: ".o_gzc_regra_salvar:enabled" },
        { content: `[${i()}] Ctrl+Enter`, trigger: ".o_gzc_dialog_regra", run: "press control+Enter" },
        { content: "the fee line follows the rule", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(SERVICOS 11)) .o_gzc_selo_grande:contains(Check)" }
    );
    for (const nome of TARIFAS) {
        passos.push(...enter(i(), nome));
    }
    // Attention: two bills with the same amount — E, Space on the first option, Enter.
    passos.push(
        { content: "two bills with the same amount", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(GATEWAY)) .o_gzc_selo_grande:contains(Attention)" },
        { content: `[${i()}] E: go to the options`, trigger: ".o_gzc_conciliar", run: "press e" },
        { content: "first option focused", trigger: ".o_gzc_opcoes input[type=radio]:focus" },
        { content: `[${i()}] Space chooses it`, trigger: ".o_gzc_opcoes input[type=radio]:focus", run: "press space" },
        ...enter(i(), "GATEWAY")
    );
    // No suggestion: E (account field), type, Enter (pick: the focus goes back to the queue), Enter.
    for (const nome of LANCAR) {
        passos.push(
            { content: `"${nome}" without suggestion`, trigger: `.o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(${nome})) .o_gzc_selo_grande:contains(No suggestion)` },
            { content: `[${i()}] E: account field`, trigger: ".o_gzc_conciliar", run: "press e" },
            { content: `[${i()}] type the account`, trigger: ".o_gzc_aba_lancar .o_record_selector input:focus", run: "edit Expenses" },
            { content: "account found", trigger: ".o-autocomplete--dropdown-item:contains(Expenses)" },
            { content: `[${i()}] Enter picks it`, trigger: ".o_gzc_aba_lancar .o_record_selector input", run: "press Enter" },
            { content: "button enabled, keyboard back in the queue", trigger: ".o_gzc_lista:focus" },
            ...enter(i(), nome)
        );
    }
    passos.push(
        { content: "all 20 reconciled", trigger: ".o_gzc_aba_pendentes .badge:contains(0)" },
        { content: `[${i()}] U: undo the last one`, trigger: ".o_gzc_conciliar", run: "press u" },
        { content: "undone", trigger: ".o_notification:contains(Undone)" },
        { content: "the undone line is pending again", trigger: ".o_gzc_aba_pendentes .badge:contains(1)" },
        {
            content: `session done: ${n} interactions`,
            trigger: ".o_gzc_conciliar",
            run() {
                console.info(`GZC_INTERACOES tour=6 n=${n}`);
            },
        }
    );
    return passos;
}

tours.add("gzc_tour_6_sessao_teclado", { steps: sessao });


// -----------------------------------------------------------------------------
// 7. Check with an account change (rubric item 7: ≤ 3 interactions)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_7_confira_troca_conta", {
    steps: () => [
        {
            content: "the rule proposes Expenses, shown as Check",
            trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(ESTACIONAMENTO SHOPPING)) .o_gzc_selo_grande:contains(Check)",
        },
        { content: "usual category offered as a chip", trigger: ".o_gzc_aba_lancar .o_gzc_categoria:contains(Bank fees)" },
        { content: "[1] swap the account in one click", trigger: ".o_gzc_aba_lancar .o_gzc_categoria:contains(Bank fees)", run: "click" },
        { content: "the account changed", trigger: ".o_gzc_aba_lancar .o_record_selector input:value(Bank fees)" },
        painelPronto("ESTACIONAMENTO SHOPPING"),
        { content: "[2] Enter confirms", trigger: ".o_gzc_conciliar", run: "press Enter" },
        linhaSumiu("ESTACIONAMENTO SHOPPING"),
        {
            content: "flow done: 2 interactions",
            trigger: ".o_gzc_conciliar",
            run() {
                console.info("GZC_INTERACOES tour=7 n=2");
            },
        },
    ],
});

// -----------------------------------------------------------------------------
// 8. 100 lines: 70 Ready (batch) + 20 Check (Enter) + 10 Attention (E, Space, Enter)
// -----------------------------------------------------------------------------
const CONFIRA_100 = Array.from({ length: 20 }, (_v, k) => `REF ${101 + k}`);
const ATENCAO_100 = [
    "GATEWAY MOTORS",
    "TRUXTON PROPERTIES",
    "WAYNE LOGISTICS",
    "STARK TOOLING",
    "ACME ROCKETS",
    "UMBRELLA PHARMA",
    "INITECH SYSTEMS",
    "HOOLI CLOUD",
    "GLOBEX ENERGY",
    "SOYLENT FOODS",
];

function cemLinhas() {
    let n = 0;
    const i = () => ++n;
    const passos = [
        { content: "queue loaded: 70 Ready", trigger: ".o_gzc_aba_prontos .badge:contains(70)" },
        {
            content: "start the clock",
            trigger: ".o_gzc_conciliar",
            run() {
                window.__gzcInicio = performance.now();
            },
        },
        { content: `[${i()}] Ready tab`, trigger: ".o_gzc_aba_prontos", run: "click" },
        { content: "the 70 Ready lines", trigger: ".o_gzc_confirmar_prontos:contains(Confirm all 70 ready)" },
        { content: `[${i()}] Confirm all`, trigger: ".o_gzc_confirmar_prontos", run: "click" },
        { content: `[${i()}] confirm the summary`, trigger: ".modal .modal-footer .btn-primary", run: "click" },
        // 70 bookings in one request (~0.2 s each): machine time, measured by the clock.
        { content: "summary toast", trigger: ".o_notification:contains(70 reconciled)", timeout: 60000 },
        { content: "Ready tab empty", trigger: ".o_gzc_aba_prontos .badge:contains(0)" },
        { content: `[${i()}] Pending tab`, trigger: ".o_gzc_aba_pendentes", run: "click" },
        { content: "30 lines left", trigger: ".o_gzc_aba_pendentes .badge:contains(30)" },
    ];
    for (const ref of CONFIRA_100) {
        passos.push(...enter(i(), ref));
    }
    for (const nome of ATENCAO_100) {
        passos.push(
            { content: `"${nome}": two bills with the same amount`, trigger: `.o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(${nome})) .o_gzc_selo_grande:contains(Attention)` },
            { content: `[${i()}] E: go to the options`, trigger: ".o_gzc_conciliar", run: "press e" },
            { content: "first option focused", trigger: ".o_gzc_opcoes input[type=radio]:focus" },
            { content: `[${i()}] Space chooses it`, trigger: ".o_gzc_opcoes input[type=radio]:focus", run: "press space" },
            ...enter(i(), nome)
        );
    }
    passos.push(
        { content: "all 100 reconciled", trigger: ".o_gzc_aba_pendentes .badge:contains(0)" },
        {
            content: "stop the clock",
            trigger: ".o_gzc_conciliar",
            run() {
                const ms = Math.round(performance.now() - window.__gzcInicio);
                console.info(`GZC_BENCH tour=8 linhas=100 interacoes=${n} ms_maquina=${ms}`);
            },
        }
    );
    return passos;
}

tours.add("gzc_tour_8_cem_linhas", { steps: cemLinhas });

// -----------------------------------------------------------------------------
// 9. CONC12 — Correct in place, then Undo with one button (back to the previous version)
// -----------------------------------------------------------------------------
tours.add("gzc_tour_9_corrigir_desfazer", {
    steps: () => [
        { content: "[1] Done tab", trigger: ".o_gzc_aba_feitas", run: "click" },
        { content: "what was booked is shown", trigger: ".o_gzc_painel:has(.o_gzc_cabecalho_historico:contains(TARIFA CORRIGIR)) .o_gzc_gravado_tabela" },
        { content: "[2] Correct", trigger: ".o_gzc_corrigir", run: "click" },
        { content: "[3] new description", trigger: ".o_gzc_corrigir_rotulo", run: "edit Tarifa de pacote 12/2026 && press Tab" },
        { content: "the preview says the path", trigger: ".o_gzc_corrigir_caminho:contains(changed in place)" },
        { content: "[4] reason: wrong account or product", trigger: ".o_gzc_motivo_conta", run: "click" },
        { content: "[5] save", trigger: ".o_gzc_corrigir_salvar:enabled", run: "click" },
        { content: "corrected", trigger: ".o_gzc_selo_feita:contains(Corrected)" },
        { content: "two versions", trigger: ".o_gzc_versoes .o_gzc_versao:nth-child(2)" },
        { content: "[6] Enter: undo", trigger: ".o_gzc_conciliar", run: "press Enter" },
        { content: "[7] reason", trigger: ".o_gzc_motivo_conta", run: "click" },
        { content: "[8] Enter confirms", trigger: ".o_gzc_principal:enabled", run: "click" },
        { content: "a few seconds to Redo", trigger: ".o_notification:has(button:contains(Redo))" },
        { content: "the correction is struck", trigger: ".o_gzc_versao_desfeita s" },
        { content: "still reconciled", trigger: ".o_gzc_selo_feita:contains(Reconciled)" },
    ],
});
