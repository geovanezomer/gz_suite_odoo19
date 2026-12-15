import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { beforeEach, describe, expect, test } from "@odoo/hoot";
import {
    animationFrame,
    click,
    Deferred,
    edit,
    press,
    queryAll,
    queryAllTexts,
    queryOne,
    setInputFiles,
} from "@odoo/hoot-dom";
import {
    contains,
    defineModels,
    fields,
    getService,
    makeServerError,
    models,
    mountWebClient,
    onRpc,
    patchWithCleanup,
    serverState,
} from "@web/../tests/web_test_helpers";
import { user } from "@web/core/user";
import {
    ConciliarModel,
    analiticosDe,
    analiticosFecham,
    centavos,
    distribuicaoDe,
    novaChave,
} from "@gz_conciliacao/conciliar/conciliar_model";
import {
    CANDIDATOS_FULANO,
    FOR,
    MFU,
    detalhes,
    linhasFila,
    respostaAplicar,
    respostaFila,
    respostaSimular,
} from "./fixtures";

describe.current.tags("desktop");

// ---------------------------------------------------------------------------
// Minimal mock models for the core selectors (RecordSelector / searchRead)
// ---------------------------------------------------------------------------

class AccountAccount extends models.Model {
    _name = "account.account";
    name = fields.Char();
    company_ids = fields.Many2many({ relation: "res.company" });
    _records = [
        { id: 77, name: "2.1.01 Suppliers", company_ids: [1] },
        { id: 78, name: "6.1.03 Bank fees", company_ids: [1] },
        { id: 79, name: "3.1.07 Parking", company_ids: [1] },
    ];
}

class AccountJournal extends models.Model {
    _name = "account.journal";
    name = fields.Char();
    type = fields.Char();
    sequence = fields.Integer();
    company_id = fields.Integer();
    _records = [
        { id: 11, name: "Santander FOR", type: "bank", sequence: 1, company_id: 1 },
        { id: 12, name: "Santander MFU", type: "bank", sequence: 2, company_id: 2 },
    ];
}

class AccountAnalyticAccount extends models.Model {
    _name = "account.analytic.account";
    name = fields.Char();
    company_id = fields.Integer();
    _records = [{ id: 1, name: "Clinic A" }];
}

class ProductProduct extends models.Model {
    _name = "product.product";
    name = fields.Char();
    company_id = fields.Integer();
    _records = [{ id: 1, name: "Bank fee" }];
}

defineMailModels();
defineModels([AccountAccount, AccountJournal, AccountAnalyticAccount, ProductProduct]);

// ---------------------------------------------------------------------------
// gzc.api mock (contract §2.4)
// ---------------------------------------------------------------------------

/**
 * Registers the gzc.api handlers. `ajustes` overrides individual methods.
 * Applied lines leave the queue, like the real server would.
 */
function mockApi(ajustes = {}) {
    const estado = { linhas: linhasFila(), detalhes: detalhes(), chamadas: [] };
    const metodos = {
        fila: () => respostaFila(estado.linhas),
        detalhe: ({ args }) => estado.detalhes[args[0]],
        buscar_candidatos: () => ({ candidatos: CANDIDATOS_FULANO, total: CANDIDATOS_FULANO.length }),
        simular: () => respostaSimular(),
        aplicar: ({ args }) => {
            estado.linhas = estado.linhas.filter((l) => l.id !== args[0]);
            return respostaAplicar(args[0]);
        },
        aplicar_lote: ({ args }) => {
            estado.linhas = estado.linhas.filter((l) => !args[0].includes(l.id));
            return { lote_id: 1, feitas: args[0], puladas: [] };
        },
        desfazer: ({ args }) => ({ feitas: args[0], recusadas: [], repetidas: [], decisao_ids: [1] }),
        painel_info: () => ({ aprendizado: { n: 0, meses: 12 }, qualidade: false }),
        ...ajustes,
    };
    onRpc("gzc.api", "*", (params) => {
        estado.chamadas.push({ metodo: params.method, args: params.args, kwargs: params.kwargs });
        const fn = metodos[params.method];
        if (!fn) {
            throw new Error(`gzc.api.${params.method} not mocked`);
        }
        return fn(params, estado);
    });
    return estado;
}

async function abrirTela() {
    await mountWebClient();
    await getService("action").doAction("gz_conciliacao.conciliar");
    await animationFrame();
    await animationFrame();
}

function idAtivo() {
    return queryOne(".o_gzc_lista").getAttribute("aria-activedescendant");
}

function chamadas(estado, metodo) {
    return estado.chamadas.filter((c) => c.metodo === metodo);
}

beforeEach(() => {
    onRpc("has_group", () => false);
});

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

test("the queue renders as an accessible listbox with icon+word badges", async () => {
    mockApi();
    await abrirTela();
    expect(".o_gzc_lista[role=listbox]").toHaveCount(1);
    expect(".o_gzc_item[role=option]").toHaveCount(7);
    // first line focused through aria-activedescendant
    expect(".o_gzc_lista").toHaveAttribute("aria-activedescendant", "gzc_linha_101");
    // badges: icon + word, not only colour
    expect("#gzc_linha_102 .o_gzc_selo_pronto").toHaveText("Ready");
    expect("#gzc_linha_102 .o_gzc_selo_pronto i.fa-check").toHaveCount(1);
    expect("#gzc_linha_105 .o_gzc_selo_atencao").toHaveText("Attention");
    // live regions
    expect(".o_gzc_saldo[aria-live=polite]").toHaveCount(1);
});

test("panel states: Ready, Check, Attention and No suggestion", async () => {
    mockApi();
    await abrirTela();

    // — No suggestion: opens on "Post" with the usual categories
    expect(".o_gzc_selo_grande").toHaveText("No suggestion");
    expect(".o_gzc_aba_painel_lancar").toHaveClass("active");
    expect(".o_gzc_categoria").toHaveCount(2);
    expect(".o_gzc_principal").not.toBeEnabled();
    await click(".o_gzc_categoria:first");
    await animationFrame();
    expect(".o_gzc_principal").toBeEnabled();

    // ✓ Ready: pre-selected, verb + target on the button
    await click("#gzc_linha_102");
    await animationFrame();
    expect(".o_gzc_selo_grande").toHaveText("Ready");
    expect(".o_gzc_aba_painel_casar").toHaveClass("active");
    expect(".o_gzc_chip").toHaveCount(3);
    expect(".o_gzc_principal").toBeEnabled();
    expect(".o_gzc_principal").toHaveText(/Pay Truxton's bill/);

    // ? Check: editable proposal and "why it is not ready"
    await click("#gzc_linha_103");
    await animationFrame();
    expect(".o_gzc_selo_grande").toHaveText("Check");
    expect(".o_gzc_motivos").toHaveText(/Why it is not ready/);
    expect(".o_gzc_aba_painel_lancar").toHaveClass("active");
    expect(".o_gzc_principal").toBeEnabled();

    // ! Attention: nothing pre-selected, disabled until a choice
    await click("#gzc_linha_105");
    await animationFrame();
    expect(".o_gzc_selo_grande").toHaveText("Attention");
    expect(".o_gzc_opcoes input[type=radio]").toHaveCount(2);
    expect(".o_gzc_principal").not.toBeEnabled();
    await click(".o_gzc_opcoes input[type=radio]:first");
    await animationFrame();
    expect(".o_gzc_principal").toBeEnabled();
});

test("BarraSoma enables confirmation only with Missing 0 or a chosen difference", async () => {
    const estado = mockApi();
    await abrirTela();
    await click("#gzc_linha_107");
    await animationFrame();
    await animationFrame();

    // suggestion: NF 1006 (1,500) against +2,480 → missing 980
    expect(".o_gzc_soma").toHaveClass("o_gzc_soma_falta");
    expect(".o_gzc_soma_falta_valor").toHaveText(/980\.00/);
    expect(".o_gzc_principal").not.toBeEnabled();

    // + NF 1011 (1,000) → 2,500 selected, missing −20 → still disabled
    await click(".o_gzc_candidato[data-aml-id='5202'] .o_gzc_candidato_check");
    await animationFrame();
    expect(".o_gzc_soma_falta_valor").toHaveText(/20\.00/);
    expect(".o_gzc_principal").not.toBeEnabled();
    expect(".o_gzc_diferenca").toHaveCount(1);

    // choosing a difference treatment enables it
    await click(".o_gzc_dif_opcao[data-modo='parcial']");
    await animationFrame();
    expect(".o_gzc_principal").toBeEnabled();
    expect(".o_gzc_soma").toHaveClass("o_gzc_soma_ok");

    // un-choose (other account without account) → disabled again
    await click(".o_gzc_dif_outra");
    await animationFrame();
    expect(".o_gzc_principal").not.toBeEnabled();

    // amount to use 980 on NF 1011 → missing 0 → enabled without difference
    await click(".o_gzc_candidato[data-aml-id='5202'] .o_gzc_valor_usar");
    await edit("980");
    await press("Tab");
    await animationFrame();
    expect(".o_gzc_soma_falta_valor").toHaveText(/(^|[^\d.,])0\.00/);
    expect(".o_gzc_principal").toBeEnabled();

    await click(".o_gzc_principal");
    await animationFrame();
    const [aplicar] = chamadas(estado, "aplicar");
    expect(aplicar.args[0]).toBe(107);
    expect(aplicar.args[1]).toMatchObject({ acao: "casar", aml_ids: [5201, 5202], valores: { 5202: 980 } });
    expect(typeof aplicar.args[2]).toBe("string");
});

test("shortcuts do not fire while typing in a field; Escape returns to the queue", async () => {
    const estado = mockApi();
    await abrirTela();
    expect(idAtivo()).toBe("gzc_linha_101");

    await click(".o_gzc_busca_input");
    await press("j");
    await press("k");
    await press("Enter");
    await press("2");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_101");
    expect(chamadas(estado, "aplicar")).toHaveLength(0);

    await press("Escape");
    await animationFrame();
    expect(".o_gzc_lista").toBeFocused();
    await press("j");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_102");
    await press("arrowdown");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_103");
    await press("end");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_107");
    await press("home");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_101");
});

test("after confirming, focus goes to the next line of the same level", async () => {
    const estado = mockApi();
    await abrirTela();
    await press("j"); // 102 (Ready)
    await animationFrame();
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_102");

    await press("Enter");
    await animationFrame();
    await animationFrame();
    expect(chamadas(estado, "aplicar")).toHaveLength(1);
    expect("#gzc_linha_102").toHaveCount(0);
    // 103 is "Check": skipped; the next "Ready" is 104
    expect(idAtivo()).toBe("gzc_linha_104");
    expect(".o_gzc_lista").toBeFocused();
    await animationFrame();
    expect(".o_gzc_selo_grande").toHaveText("Ready");
});

test("double Enter sends a single call with one key", async () => {
    const pendente = new Deferred();
    const estado = mockApi({
        aplicar: async ({ args }, est) => {
            await pendente;
            est.linhas = est.linhas.filter((l) => l.id !== args[0]);
            return respostaAplicar(args[0]);
        },
    });
    await abrirTela();
    await press("j");
    await animationFrame();
    await animationFrame();

    await press("Enter");
    await press("Enter");
    await animationFrame();
    expect(".o_gzc_principal").not.toBeEnabled(); // locked while in flight
    await press("Enter");
    expect(chamadas(estado, "aplicar")).toHaveLength(1);
    expect(".o_gzc_principal").toHaveText(/Reconciling/);
    // the queue stays navigable while in flight
    await press("k");
    await animationFrame();
    expect(idAtivo()).toBe("gzc_linha_101");

    pendente.resolve();
    await animationFrame();
    await animationFrame();
    expect(chamadas(estado, "aplicar")).toHaveLength(1);
    expect("#gzc_linha_102").toHaveCount(0);
});

test("a failed confirmation shows a friendly error and the retry reuses the same key", async () => {
    let falhar = true;
    const estado = mockApi({
        aplicar: ({ args }, est) => {
            if (falhar) {
                falhar = false;
                throw makeServerError({
                    type: "UserError",
                    message: "The date 05/09 is in a locked period (lock date 31/08). Ask the Manager.",
                });
            }
            est.linhas = est.linhas.filter((l) => l.id !== args[0]);
            return respostaAplicar(args[0]);
        },
    });
    await abrirTela();
    await press("j");
    await animationFrame();
    await animationFrame();
    await press("Enter");
    await animationFrame();
    expect(".o_gzc_erro_acao[role=alert]").toHaveText(/locked period/);
    expect(".o_error_dialog").toHaveCount(0);

    await click(".o_gzc_erro_acao .o_gzc_tentar");
    await animationFrame();
    const [primeira, segunda] = chamadas(estado, "aplicar");
    expect(segunda.args[2]).toBe(primeira.args[2]);
    expect("#gzc_linha_102").toHaveCount(0);
});

test("empty queue explained by the company filter", async () => {
    serverState.companies = [
        { id: 1, name: "FOR", currency_id: 1, child_ids: [] },
        { id: 2, name: "MFU", currency_id: 1, child_ids: [] },
    ];
    patchWithCleanup(user, {
        activateCompanies(ids) {
            expect.step(`activate:${ids.join(",")}`);
        },
    });
    mockApi({ fila: () => respostaFila([], { empresas_marcadas: [FOR] }) });
    await abrirTela();
    expect(".o_gzc_vazio_filtro").toHaveCount(1);
    expect(".o_gzc_empresas_marcadas").toHaveText("Companies selected: FOR.");
    await click(".o_gzc_mostrar_todas");
    await animationFrame();
    expect.verifySteps(["activate:1,2"]);
});

test("company badge only when more than one company is in view", async () => {
    mockApi({
        fila: () => {
            const linhas = linhasFila();
            linhas[1].empresa = MFU;
            return respostaFila(linhas, { empresas_marcadas: [FOR, MFU] });
        },
    });
    await abrirTela();
    expect(".o_gzc_selo_empresa").toHaveCount(7);
    expect("#gzc_linha_102 .o_gzc_selo_empresa").toHaveText("MFU");
});

test("server unavailable: friendly state, no traceback", async () => {
    mockApi({
        fila: () => {
            throw makeServerError({ type: "KeyError", errorName: "builtins.KeyError", message: "gzc.api" });
        },
    });
    await abrirTela();
    expect(".o_gzc_vazio_erro").toHaveCount(1);
    expect(".o_gzc_vazio_erro .alert").toHaveText(/did not answer as expected/);
    expect(".o_error_dialog").toHaveCount(0);
});

test("selection with Space and batch confirmation with Shift+Enter", async () => {
    const estado = mockApi();
    await abrirTela();
    await press("j");
    await animationFrame();
    await press("space");
    await press("j");
    await press("j");
    await animationFrame();
    await press("space");
    await animationFrame();
    expect(".o_gzc_lote").toHaveText(/2 selected/);
    await press("shift+Enter");
    await animationFrame();
    expect(".modal .modal-title").toHaveText("Confirm 2 line(s)");
    await contains(".modal .btn-primary").click();
    await animationFrame();
    const [lote] = chamadas(estado, "aplicar_lote");
    expect(lote.args[0]).toEqual([102, 104]);
    expect(typeof lote.args[1]).toBe("string");
    expect("#gzc_linha_102").toHaveCount(0);
    expect("#gzc_linha_104").toHaveCount(0);
    expect(".o_gzc_lote").toHaveCount(0);
});

test("tab shortcuts 1/2/3 and the help sheet (H)", async () => {
    mockApi();
    await abrirTela();
    await press("j");
    await animationFrame();
    await animationFrame();
    await press("2");
    await animationFrame();
    expect(".o_gzc_aba_painel_lancar").toHaveClass("active");
    await press("3");
    await animationFrame();
    expect(".o_gzc_aba_painel_transferir").toHaveClass("active");
    await press("1");
    await animationFrame();
    expect(".o_gzc_aba_painel_casar").toHaveClass("active");
    await press("h");
    await animationFrame();
    expect(".o_gzc_atalhos").toHaveCount(1);
    // no "?" or "/" shortcut is advertised
    expect(queryAll(".o_gzc_atalhos kbd").map((k) => k.textContent)).not.toInclude("?");
});

test("transfer with the other end found builds a transfer decision", async () => {
    const estado = mockApi();
    await abrirTela();
    await click("#gzc_linha_106");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_aba_painel_transferir").toHaveClass("active");
    expect(".o_gzc_par").toHaveText(/Other end found/);
    await press("Enter");
    await animationFrame();
    const [aplicar] = chamadas(estado, "aplicar");
    // Intercompany comes without a destination journal (T10): the company is enough.
    expect(aplicar.args[1]).toMatchObject({
        acao: "transferir",
        company_destino_id: 2,
        linha_par_id: 8820,
        sugestao_impressao: "imp106",
    });
    expect(aplicar.args[1].journal_destino_id).toBe(false);
});

// ---------------------------------------------------------------------------
// T12 — real API shapes (T10 report, 18 differences)
// ---------------------------------------------------------------------------

async function abrirTelaCom(params) {
    await mountWebClient();
    await getService("action").doAction({ type: "ir.actions.client", tag: "gz_conciliacao.conciliar", params });
    await animationFrame();
    await animationFrame();
}

async function focar(id) {
    await click(`#gzc_linha_${id}`);
    await animationFrame();
    await animationFrame();
}

test("T10(1): 'Calculating' only for pending lines without a level", async () => {
    mockApi({
        fila: () => {
            const linhas = linhasFila();
            linhas[0].exibicao = false; // pending, no suggestion yet
            linhas[1].estado = "conciliada";
            linhas[1].exibicao = false;
            linhas[2].estado = "adiada";
            linhas[2].exibicao = false;
            return respostaFila(linhas);
        },
    });
    await abrirTela();
    expect("#gzc_linha_101 .o_gzc_selo_calculando").toHaveCount(1);
    expect("#gzc_linha_102 .o_gzc_selo_calculando").toHaveCount(0);
    expect("#gzc_linha_102 .o_gzc_selo_feita").toHaveText("Reconciled");
    expect("#gzc_linha_103 .o_gzc_selo").toHaveText("Later");
});

/** CONC12: what `detalhe` returns for a reconciled line (Done panel). */
function feitaDetalhe(ajustes = {}) {
    return {
        gravado: {
            parceiro_liquidez: 7,
            liquidez: { conta: "1.1.02 Santander", parceiro: "Energy Co", debito: 0, credito: 80 },
            linhas: [
                { aml_id: 501, account_id: 79, conta: "3.1.07 Parking", product_id: false, produto: "",
                  partner_id: 7, parceiro: "Energy Co", analytic_distribution: {}, name: "CELESC",
                  debito: 80, credito: 0, natureza: true, conciliada_com: [] },
            ],
        },
        quem: "Ana", quando: "2026-12-15 12:00:00", quando_txt: "15/12/2026 09:00", canal: "Screen",
        versao: "manual",
        versoes: [{ id: 1, resultado: "manual", rotulo: "Manual", usuario: "Ana", quando_txt: "15/12/2026 09:00",
                    motivo: "", desfeita: false, vigente: true, canal: "ui", canal_rotulo: "Screen", gravado: [] }],
        pode_corrigir: true, pode_desfazer: true, exige_texto: false, exige_texto_desfazer: false,
        caminho: "no_lugar",
        desfazer_volta_versao: false, falta: [501],
        motivos: [
            { codigo: "conta", rotulo: "Wrong account or product" },
            { codigo: "parceiro", rotulo: "Wrong partner" },
            { codigo: "titulo", rotulo: "Wrong item matched" },
            { codigo: "duplicado", rotulo: "Posted twice" },
        ],
        ...ajustes,
    };
}

function mockFeitas(ajustes = {}, feita = {}) {
    return mockApi({
        fila: ({ args }) => {
            if (args[0].aba !== "feitas") {
                return respostaFila();
            }
            const linha = { ...linhasFila()[1], estado: "conciliada", exibicao: false, resumo: "Reconciled by Ana", acao_principal: { rotulo: "Undo", acao: "desfazer" } };
            return respostaFila([linha], { contadores: { pendentes: 6, prontos: 2, aguardando_par: 1, depois: 0, feitas: 1 } });
        },
        detalhe: ({ args }, est) => ({ ...est.detalhes[args[0]], linha: { ...est.detalhes[args[0]].linha, estado: "conciliada" }, sugestao: { ...est.detalhes[101].sugestao }, acoes_permitidas: [], feita: feitaDetalhe(feita) }),
        ...ajustes,
    });
}

test("T10(2) + CONC12: Done tab — Enter asks the one-tap reason, then undoes", async () => {
    const estado = mockFeitas();
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_estado_feita").toHaveCount(1);
    expect(".o_gzc_principal").toHaveText(/Undo/);
    expect(".o_gzc_depois").toHaveCount(0);
    // What was booked, with who/when/channel and the missing product flagged.
    expect(".o_gzc_feita_quem").toHaveText(/Ana.*15\/12\/2026 09:00.*Screen/);
    expect(".o_gzc_gravado_falta").toHaveCount(1);
    await press("Enter");
    await animationFrame();
    expect(chamadas(estado, "desfazer")).toHaveLength(0);
    expect(".o_gzc_motivo_opcao").toHaveCount(4);
    expect(".o_gzc_principal").not.toBeEnabled();
    await click(".o_gzc_motivo_parceiro");
    await animationFrame();
    await press("Enter");
    await animationFrame();
    const [desfazer] = chamadas(estado, "desfazer");
    expect(desfazer.args[0]).toEqual([102]);
    expect(desfazer.args[1]).toBe("parceiro");
    expect(typeof desfazer.args[2]).toBe("string");
    // A few seconds to Redo.
    expect(".o_notification_buttons button").toHaveText("Redo");
});

test("CONC12: Undo of someone else's work needs the free text", async () => {
    const estado = mockFeitas({}, { exige_texto: true, exige_texto_desfazer: true, quem: "Bia" });
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    await press("Enter");
    await animationFrame();
    await click(".o_gzc_motivo_conta");
    await animationFrame();
    expect(".o_gzc_desfazer_confirmar").not.toBeEnabled();
    await click(".o_gzc_feita_texto");
    await edit("conta da filial errada");
    await animationFrame();
    await click(".o_gzc_desfazer_confirmar");
    await animationFrame();
    const [desfazer] = chamadas(estado, "desfazer");
    expect(desfazer.kwargs.texto).toBe("conta da filial errada");
});

test("CONC12: Correct — the preview says the path, then saves with the reason", async () => {
    const estado = mockFeitas({
        corrigir_previa: () => ({
            ok: true, caminho: "no_lugar", porque: [], avisos: [], bloqueios: [], exige_texto: false,
            depois: { linhas: [{ aml_id: 501, mudou: true, conta: "6.1.03 Bank fees", produto: "Bank fee", parceiro: "Energy Co" }] },
        }),
        corrigir: () => ({ ok: true, repetida: false, decisao_id: 9, caminho: "no_lugar", mensagem: "Corrected." }),
    });
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    await click(".o_gzc_corrigir");
    await animationFrame();
    expect(".o_gzc_corrigir_linha").toHaveCount(1);
    await click(".o_gzc_corrigir_rotulo");
    await edit("CELESC — energia 11/2026");
    await press("Tab");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_corrigir_caminho").toHaveText(/changed in place/);
    await click(".o_gzc_motivo_conta");
    await animationFrame();
    await click(".o_gzc_corrigir_salvar");
    await animationFrame();
    const [corrigir] = chamadas(estado, "corrigir");
    expect(corrigir.args[0]).toBe(102);
    expect(corrigir.args[1]).toEqual([{ aml_id: 501, name: "CELESC — energia 11/2026" }]);
    expect(corrigir.args[2]).toBe("conta");
});

test("CONC12 (owner 15/12): a Manager dismisses a Complete line with a reason", async () => {
    onRpc("has_group", () => true); // Manager
    const estado = mockFeitas({ dispensar_completar: () => ({ feitas: [102], puladas: [] }) });
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    await click(".o_gzc_dispensar");
    await animationFrame();
    expect(".o_gzc_dispensar_confirmar").not.toBeEnabled();
    await click("#o_gzc_dispensa_motivo");
    await edit("999999: rendimento sem parceiro");
    await animationFrame();
    await click(".o_gzc_dispensar_confirmar");
    await animationFrame();
    const [dispensar] = chamadas(estado, "dispensar_completar");
    expect(dispensar.args[0]).toEqual([102]);
    expect(dispensar.args[1]).toBe("999999: rendimento sem parceiro");
    expect(typeof dispensar.args[2]).toBe("string");
    expect("#o_gzc_dispensa_motivo").toHaveCount(0); // recorded: the form closes
});

test("CONC12 N3: a refused dismissal keeps the form open with the reason typed", async () => {
    onRpc("has_group", () => true); // Manager
    const estado = mockFeitas({
        dispensar_completar: () => ({
            feitas: [],
            puladas: [{ id: 102, motivo: "This line is not reconciled." }],
        }),
    });
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    await click(".o_gzc_dispensar");
    await animationFrame();
    await click("#o_gzc_dispensa_motivo");
    await edit("999999: rendimento sem parceiro");
    await animationFrame();
    await click(".o_gzc_dispensar_confirmar");
    await animationFrame();
    expect(chamadas(estado, "dispensar_completar")).toHaveLength(1);
    expect("#o_gzc_dispensa_motivo").toHaveCount(1);
    expect("#o_gzc_dispensa_motivo").toHaveValue("999999: rendimento sem parceiro");
});

test("CONC12 (owner 15/12): an Operator has no dismiss button", async () => {
    mockFeitas();
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_completar").toHaveCount(1);
    expect(".o_gzc_dispensar").toHaveCount(0);
});

test("§4.3 flow 8: Done tab — batch undo (Manager) with a confirmation", async () => {
    onRpc("has_group", () => true); // Manager
    let feitas = linhasFila().slice(1, 3).map((l) => ({ ...l, estado: "conciliada", exibicao: false, acao_principal: { rotulo: "Undo", acao: "desfazer" } }));
    const estado = mockApi({
        fila: ({ args }) => (args[0].aba === "feitas" ? respostaFila(feitas) : respostaFila()),
        desfazer: ({ args }) => {
            feitas = feitas.filter((l) => !args[0].includes(l.id));
            return { feitas: args[0], recusadas: [], repetidas: [], decisao_ids: [1, 2] };
        },
        detalhe: ({ args }, est) => ({ ...est.detalhes[args[0]], linha: { ...est.detalhes[args[0]].linha, estado: "conciliada" }, acoes_permitidas: [] }),
    });
    await abrirTela();
    await click(".o_gzc_aba_feitas");
    await animationFrame();
    await animationFrame();
    await press("space");
    await press("j");
    await press("space");
    await animationFrame();
    expect(".o_gzc_lote_confirmar").toHaveCount(0);
    await click(".o_gzc_lote_desfazer");
    await animationFrame();
    expect(".modal .modal-title").toHaveText("Undo 2 reconciliation(s)");
    await contains(".modal .btn-primary").click();
    await animationFrame();
    expect(chamadas(estado, "desfazer")[0].args[0]).toEqual([102, 103]);
    expect(".o_gzc_item").toHaveCount(0);
});

test("T10(2,3): To review — Manager tab from the counters, Enter marks as reviewed", async () => {
    const estado = mockApi({
        fila: ({ args }) => {
            const contadores = { pendentes: 7, prontos: 2, aguardando_par: 1, depois: 0, feitas: 3, revisar: 1 };
            if (args[0].aba !== "revisar") {
                return respostaFila(linhasFila(), { contadores });
            }
            const l = { ...linhasFila()[3], estado: "conciliada", exibicao: false, decisao_id: 777, motivo_revisar: "Automatic decision above the Ready ceiling" };
            return respostaFila([l], { contadores });
        },
        marcar_revisado: ({ args }) => ({ feitas: args[0] }),
    });
    await abrirTela();
    expect(".o_gzc_aba_revisar").toHaveCount(1);
    await click(".o_gzc_aba_revisar");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_motivo_revisar").toHaveText(/above the Ready ceiling/);
    expect(".o_gzc_principal").toHaveText(/Mark as reviewed/);
    await press("Enter");
    await animationFrame();
    expect(chamadas(estado, "marcar_revisado")[0].args[0]).toEqual([777]);
});

test("T10(3): no counter for To review → no tab for an Operator", async () => {
    mockApi();
    await abrirTela();
    expect(".o_gzc_aba_revisar").toHaveCount(0);
});

test("T10(4): balance unknown without exactly one account → progress and an invitation", async () => {
    mockApi({
        fila: () =>
            respostaFila(linhasFila(), {
                saldo: { banco: false, sistema: false, diferenca: false, data_saldo: false, journal_id: false, progresso: { feitas: 3, total: 10 } },
            }),
    });
    await abrirTela();
    expect(".o_gzc_saldo_diferenca").toHaveCount(0);
    expect(".o_gzc_saldo_convite").toHaveText(/Choose one bank account to see its balance/);
    expect(".o_gzc_progresso_texto").toHaveText(/3 of 10 reconciled/);
});

test("V18: clicking Difference opens the explanation in a popover (not a modal)", async () => {
    const estado = mockApi({
        saldo: () => ({
            banco: 48210.33,
            sistema: 47905.08,
            diferenca: 305.25,
            explicacao: { nao_conciliadas: 0, sem_extrato: 300.0, duplicadas_suspeitas: 5.25, fora_do_razao: 0, saldo_inicial: 0, nao_explicado: 0 },
        }),
    });
    await abrirTela();
    await click(".o_gzc_saldo_diferenca");
    await animationFrame();
    await animationFrame();
    expect(".o_popover .o_gzc_explicacao").toHaveCount(1);
    expect(".modal").toHaveCount(0);
    expect(".o_gzc_exp_sem_extrato").toHaveText(/without a bank line/);
    expect(".o_gzc_exp_duplicadas_suspeitas").toHaveCount(1);
    expect(".o_gzc_exp_nao_conciliadas").toHaveCount(0);
    expect(chamadas(estado, "saldo")[0].args[0]).toBe(11);
});

test("T10(5): configuration pending — link only when the server sends one", async () => {
    mockApi({
        fila: () =>
            respostaFila(linhasFila(), {
                config_pendente: [
                    { codigo: "contas_diferenca", empresa_id: 1, texto: "FOR: difference accounts not configured", link: "account.action_account_config" },
                    { codigo: "conta_transferencia", empresa_id: 2, texto: "MFU: no internal transfer account", link: false },
                ],
            }),
    });
    await abrirTela();
    expect(".o_gzc_config_pendente").toHaveCount(1);
    expect(".o_gzc_config_pendente button").toHaveCount(1);
    expect(".o_gzc_config_pendente").toHaveText(/MFU: no internal transfer account/);
});

test("configuration pending — same code in several companies renders (no duplicate t-key)", async () => {
    // Production (5 companies, none with difference accounts) crashed with
    // "Got duplicate key in t-foreach: contas_diferenca".
    mockApi({
        fila: () =>
            respostaFila(linhasFila(), {
                config_pendente: [1, 7, 8, 3, 9].flatMap((cid) => [
                    { codigo: "contas_diferenca", empresa_id: cid, texto: `C${cid}: difference accounts not configured`, link: false },
                    { codigo: "conta_transferencia", empresa_id: cid, texto: `C${cid}: no internal transfer account`, link: false },
                ]),
            }),
    });
    await abrirTela();
    expect(".o_gzc_config_pendente > span").toHaveCount(10);
    expect(".o_gzc_config_pendente").toHaveText(/C9: difference accounts not configured/);
});

test("T10(9): chips — positives first, the 'but' with an icon; tooltip is the engine sentence", async () => {
    mockApi();
    await abrirTela();
    await focar(107);
    expect(queryAllTexts(".o_gzc_chip")).toEqual(["partner learned", "the amount does not close"]);
    expect(".o_gzc_chip_contra i.fa-exclamation-triangle").toHaveCount(1);
    expect(".o_gzc_motivos").toHaveText(/Why it is not ready:\s*the amount does not close/);
    await focar(102);
    expect(".o_gzc_chip:eq(1)").toHaveAttribute("title", "CNPJ 12.345.678/0001-90 in the text = partner's CNPJ");
});

test("T10(10): alternatives show their difference", async () => {
    mockApi();
    await abrirTela();
    await focar(105);
    expect(".o_gzc_opcao:eq(1)").toHaveText(/difference/);
    expect(".o_gzc_opcao:eq(0)").not.toHaveText(/difference/);
});

test("T10(11): other end in a company without access — no amounts, clear text", async () => {
    mockApi({
        detalhe: ({ args }, est) => {
            const d = est.detalhes[args[0]];
            if (args[0] === 106) {
                return { ...d, par: { linha_id: 8820, data: false, valor: false, historico: "", empresa: MFU, journal: false } };
            }
            return d;
        },
    });
    await abrirTela();
    await focar(106);
    expect(".o_gzc_par").toHaveText(/no access to this company/);
    expect(".o_gzc_destino_empresa").toHaveText(/MFU/);
    expect(".o_gzc_principal").toBeEnabled();
});

test("T10(12): error codes — conflict drops the line, changed reloads the panel, locked asks to retry", async () => {
    let modo = "conflict";
    const estado = mockApi({
        aplicar: ({ args }, est) => {
            if (modo === "conflict") {
                // Reconciled by someone else: the server no longer lists it.
                est.linhas = est.linhas.filter((l) => l.id !== args[0]);
            }
            const msg = {
                conflict: "Already reconciled by Ana at 10:14.",
                changed: "The suggestion changed: check the new proposal.",
                locked: "Another user is reconciling this line.",
            }[modo];
            const error = makeServerError({ type: modo === "locked" ? "LockError" : "UserError", message: msg, context: { gzc: { codigo: modo, linha_id: args[0] } } });
            throw error;
        },
    });
    await abrirTela();
    await focar(102);
    await press("Enter");
    await animationFrame();
    await animationFrame();
    expect("#gzc_linha_102").toHaveCount(0);
    expect(".o_notification").toHaveText(/Already reconciled by Ana/);
    expect(".o_gzc_erro_acao").toHaveCount(0);

    modo = "changed";
    await focar(104);
    const antes = chamadas(estado, "detalhe").length;
    await press("Enter");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_erro_acao").toHaveText(/suggestion changed/);
    expect(chamadas(estado, "detalhe").length).toBe(antes + 1);
    expect("#gzc_linha_104").toHaveCount(1);

    modo = "locked";
    await press("Enter");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_erro_acao").toHaveText(/Another user is reconciling this line\. Try again in a moment\./);
});

test("T10(14): Classify as… splits by percentage (must add up to 100)", async () => {
    const estado = mockApi({ classificar_lote: ({ args }) => ({ lote_id: 1, lote_ids: [1], feitas: args[0], puladas: [], repetida: false }) });
    await abrirTela();
    await press("space"); // 101 (no suggestion)
    await animationFrame();
    await click(".o_gzc_lote .btn-secondary:contains(Classify)");
    await animationFrame();
    await contains(".o_gzc_classificar_linha:eq(0) .o_record_selector input").edit("Bank", { confirm: false });
    await contains(".o-autocomplete--dropdown-item:contains(Bank fees)").click();
    await click(".o_gzc_classificar_dividir");
    await animationFrame();
    await contains(".o_gzc_classificar_linha:eq(1) .o_record_selector input").edit("Park", { confirm: false });
    await contains(".o-autocomplete--dropdown-item:contains(Parking)").click();
    await contains(".o_gzc_classificar_linha:eq(0) .o_gzc_percentual").edit("60");
    await animationFrame();
    expect(".o_gzc_classificar_salvar").not.toBeEnabled(); // 60 + 0
    await contains(".o_gzc_classificar_linha:eq(1) .o_gzc_percentual").edit("40");
    await animationFrame();
    expect(".o_gzc_classificar_salvar").toBeEnabled();
    await click(".o_gzc_classificar_salvar");
    await animationFrame();
    const [cl] = chamadas(estado, "classificar_lote");
    expect(cl.args[0]).toEqual([101]);
    expect(cl.args[1]).toEqual([
        { account_id: 78, partner_id: null, analytic_distribution: {}, percentual: 60 },
        { account_id: 79, partner_id: null, analytic_distribution: {}, percentual: 40 },
    ]);
});

test("T10(15): import — warnings, duplicate codes, rows with errors need the explicit tick (V4)", async () => {
    const estado = mockApi({
        importar_previa: () => ({
            token: "55:abc",
            diario: { id: 11, nome: "Santander FOR" },
            banco: "033",
            periodo: { de: "2026-09-01", ate: "2026-09-30" },
            saldo_inicial: 100,
            saldo_final: 200,
            saldo_confere: null,
            n: { arquivo: 4, novas: 2, dup_fitid: 1, dup_chave: 1, erros: 1 },
            duplicadas: [
                { indice: 2, data: "2026-09-03", valor: -10, historico: "TARIFA", motivo: "fitid", pode_forcar: false },
                { indice: 3, data: "2026-09-04", valor: -20, historico: "PIX ENV", motivo: "chave", pode_forcar: true },
            ],
            erros: [],
            erros_linhas: [{ codigo: "bad_date", mensagem: "Line 5: invalid date.", linha: 5 }],
            exige_confirmacao_erros: true,
            avisos: [{ codigo: "gap", mensagem: "There is a gap of 3 days before this file." }],
            pode_importar: true,
        }),
        importar: () => ({ importacao_id: 9, statement_id: 3, n_novas: 3, cron_disparado: false }),
    });
    await abrirTelaCom({ journal_ids: [11] });
    await click(".o_gzc_btn_importar");
    await animationFrame();
    await click(".o_gzc_arquivo_input");
    await setInputFiles([new File(["OFXHEADER:100"], "extrato.ofx", { type: "application/x-ofx" })]);
    await animationFrame();
    await animationFrame();
    await press("control+Enter"); // Preview
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_avisos_importacao").toHaveText(/gap of 3 days/);
    // Alerts are coloured by severity: the gap is a warning (yellow).
    expect(".o_gzc_avisos_importacao .alert-warning").toHaveText(/Gap between statements/);
    expect(".o_gzc_kpi_novas").toHaveText(/2/);
    // Skipped lines are a table: a FITID duplicate is locked, a date+amount one can be ticked.
    expect(".o_gzc_duplicadas tbody tr:eq(0)").toHaveText(/same bank ID/);
    expect(".o_gzc_duplicadas tbody tr:eq(0) input").toHaveCount(0);
    expect(".o_gzc_duplicadas tbody tr:eq(0) .fa-lock").toHaveCount(1);
    expect(".o_gzc_duplicadas tbody tr:eq(1) input").toHaveCount(1);
    expect(".o_gzc_erros_linhas").toHaveText(/Line 5: invalid date/);
    expect(".o_gzc_importar").not.toBeEnabled();
    await click(".o_gzc_duplicadas tbody tr:eq(1) input");
    await animationFrame();
    expect(".o_gzc_duplicadas tbody tr:eq(1)").toHaveClass("o_gzc_imp_forcada");
    await click(".o_gzc_ignorar_erros");
    await animationFrame();
    expect(".o_gzc_importar").toBeEnabled();
    await press("control+Enter"); // Import
    await animationFrame();
    await animationFrame();
    const [imp] = chamadas(estado, "importar");
    expect(imp.args[0]).toBe("55:abc");
    expect(imp.kwargs).toMatchObject({ forcar_indices: [3], ignorar_linhas_com_erro: true });
    expect(typeof imp.kwargs.chave).toBe("string");
});

test("import preview — alerts coloured red / yellow / green, most critical first", async () => {
    mockApi({
        importar_previa: () => ({
            token: "56:def",
            diario: { id: 11, nome: "Santander FOR" },
            banco: "033",
            periodo: { de: "2026-09-19", ate: "2026-10-11" },
            saldo_inicial: 635.56,
            saldo_final: 1173.85,
            saldo_confere: false,
            n: { arquivo: 36, novas: 14, dup_fitid: 0, dup_chave: 22, erros: 0 },
            novas: [{ indice: 0, data: "2026-10-01", valor: 50, historico: "PIX RECEBIDO", possivel_duplicata: false }],
            duplicadas: [],
            erros: [],
            erros_linhas: [],
            avisos: [
                { codigo: "gap", mensagem: "There is a gap of 3 days before this file." },
                { codigo: "balance_mismatch", mensagem: "After importing, the system balance would be 1106.92." },
            ],
            pode_importar: true,
        }),
    });
    await abrirTelaCom({ journal_ids: [11] });
    await click(".o_gzc_btn_importar");
    await animationFrame();
    await click(".o_gzc_arquivo_input");
    await setInputFiles([new File(["OFXHEADER:100"], "extrato.ofx", { type: "application/x-ofx" })]);
    await animationFrame();
    await animationFrame();
    await press("control+Enter");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_avisos_importacao .alert").toHaveCount(2);
    expect(".o_gzc_avisos_importacao .alert:eq(0)").toHaveClass("alert-danger");
    expect(".o_gzc_avisos_importacao .alert:eq(0)").toHaveText(/Balance does not match/);
    expect(".o_gzc_avisos_importacao .alert:eq(1)").toHaveClass("alert-warning");
    expect(".o_gzc_imp_kpi_alerta").toHaveText(/22/);
    expect(".o_gzc_novas").toHaveCount(0); // new lines list starts collapsed
    await click(".o_gzc_imp_bloco_ok .o_gzc_imp_bloco_titulo");
    await animationFrame();
    expect(".o_gzc_novas tbody tr").toHaveCount(1);
});

test("T10(16): rule — exact §2.4 values, token of the preview, Ctrl+Enter saves", async () => {
    const VALIDAS = ["linha_id", "nome", "condicoes", "acao", "destino", "trigger", "company_ids", "sequence", "previa_token"];
    const estado = mockApi({
        regra_previa: () => ({ historico: { total: 3, iguais: 3, diferentes: [] }, pendentes: { total: 2, amostra: [] }, conflitos: [], generica: false, erros: [], avisos: [], token: "999.tok" }),
        regra_salvar: () => ({ regra_ids: [5], aplicadas: 2, repetida: false }),
    });
    await abrirTela();
    await focar(104); // Ready, Bank fees: account comes from the proposal
    await press("r");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_dialog_regra").toHaveCount(1);
    await animationFrame();
    await press("control+Enter");
    await animationFrame();
    await animationFrame();
    const [previa] = chamadas(estado, "regra_previa");
    const [salvar] = chamadas(estado, "regra_salvar");
    expect(Object.keys(salvar.args[0]).every((k) => VALIDAS.includes(k))).toBe(true);
    expect(Object.keys(salvar.args[0].condicoes).sort()).toEqual(["documento", "journal_ids", "partner_ids", "sentido", "texto", "valor"]);
    expect(salvar.args[0].previa_token).toBe("999.tok");
    const { previa_token, ...semToken } = salvar.args[0];
    expect(semToken).toEqual(previa.args[0]);
    expect(salvar.args[0].condicoes.valor).toEqual({});
    expect(salvar.args[0].acao.linhas[0].account_id).toBe(78);
    expect(salvar.args[1]).toBe(true);
    expect(typeof salvar.args[2]).toBe("string");
});

test("T10(16): 'equal to' amount maps to between min = max", async () => {
    const estado = mockApi({
        regra_previa: () => ({ historico: { total: 0, iguais: 0, diferentes: [] }, pendentes: { total: 0 }, conflitos: [], generica: false, erros: [], avisos: [], token: "t" }),
    });
    await abrirTela();
    await focar(104);
    await press("r");
    await animationFrame();
    await contains(".o_gzc_dialog_regra select").select("igual");
    await contains(".o_gzc_dialog_regra input[aria-label='Minimum amount']").edit("59,55");
    await new Promise((r) => setTimeout(r, 450));
    await animationFrame();
    const ultima = chamadas(estado, "regra_previa").at(-1);
    expect(ultima.args[0].condicoes.valor).toEqual({ op: "between", min: 59.55, max: 59.55 });
});

test("learning strip (closable) and the quality card", async () => {
    mockApi({
        painel_info: () => ({
            aprendizado: { n: 431, meses: 12 },
            qualidade: {
                precisao_verde: 99.2,
                precisao_confira: 88,
                um_clique: 74.5,
                automatico: { pct: 12, desfeitas: 1 },
                pendencias_idade: { p50: 4, mais_30d: 3 },
                disjuntor: { 1: false },
                contagens: { decisoes: 120 },
            },
        }),
    });
    await abrirTela();
    await animationFrame();
    expect(".o_gzc_faixa_aprendizado").toHaveText(/Learned from 431 reconciliations in the last 12 months/);
    expect(".o_gzc_qualidade_verde").toHaveText(/99.2%/);
    expect(".o_gzc_qualidade_antigas").toHaveText(/3/);
    await click(".o_gzc_faixa_fechar");
    await animationFrame();
    expect(".o_gzc_faixa_aprendizado").toHaveCount(0);
});

test("More menu lists the month report, rules and the audit lists", async () => {
    mockApi();
    await abrirTela();
    await click(".o_gzc_btn_mais");
    await animationFrame();
    const itens = queryAllTexts(".o-dropdown-item");
    for (const rotulo of ["Month report", "Rules", "Decisions (audit)", "Imports", "Learned patterns", "Company pairs", "Quality (pivot)"]) {
        expect(itens).toInclude(rotulo);
    }
    expect(itens).not.toInclude("Rebuild learning"); // Manager only
});

test("Attention by keyboard: E goes to the options, Space chooses, Enter confirms", async () => {
    const estado = mockApi();
    await abrirTela();
    await focar(105);
    await press("e");
    await animationFrame();
    expect(".o_gzc_opcoes input[type=radio]:first").toBeFocused();
    expect(".o_gzc_principal").not.toBeEnabled();
    await press("space");
    await animationFrame();
    expect(".o_gzc_opcoes input[type=radio]:first").toBeChecked();
    expect(".o_gzc_principal").toBeEnabled();
    await press("Enter"); // on a radio Enter has no native action: it confirms
    await animationFrame();
    const [aplicar] = chamadas(estado, "aplicar");
    expect(aplicar.args[1]).toMatchObject({ acao: "casar", aml_ids: [5101] });
});

test("U3: Check with a change of account — E, choose, Enter (no Esc, no modal)", async () => {
    const estado = mockApi();
    await abrirTela();
    await focar(103); // Check: Parking, from learned postings
    await press("e");
    await animationFrame();
    expect(".o_gzc_aba_lancar .o_record_selector input:first").toBeFocused();
    await contains(".o_gzc_aba_lancar .o_record_selector input:first").edit("Bank", { confirm: false });
    await animationFrame();
    await contains(".o-autocomplete--dropdown-item:contains(Bank fees)").click(); // choose
    await animationFrame();
    expect(".o_gzc_lista").toBeFocused(); // keyboard back in the queue
    await press("Enter");
    await animationFrame();
    const [aplicar] = chamadas(estado, "aplicar");
    expect(aplicar.args[1].rateio[0].account_id).toBe(78);
    expect(".modal").toHaveCount(0);
});

test("Post: an account different from the product's is flagged; one click uses the product's", async () => {
    const estado = mockApi({
        detalhe: ({ args }, est) => {
            const d = est.detalhes[args[0]];
            if (args[0] === 104) {
                d.sugestao.alvo.rateio[0].product_id = 1; // product comes with the rule
            }
            return d;
        },
        conta_produto: () => ({ id: 79, codigo: "3.1.07", nome: "Parking" }),
    });
    await abrirTela();
    await focar(104); // Ready: post to Bank fees (78) with a product whose account is 79
    await press("2");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_aviso_produto").toHaveCount(1);
    expect(".o_gzc_aviso_produto").toHaveText(/3\.1\.07 Parking/);
    expect(chamadas(estado, "conta_produto")[0].args).toEqual([104, 1]);
    await contains(".o_gzc_usar_conta_produto").click();
    await animationFrame();
    expect(".o_gzc_aviso_produto").toHaveCount(0);
    await contains(".o_gzc_principal").click();
    await animationFrame();
    const [aplicar] = chamadas(estado, "aplicar");
    expect(aplicar.args[1].rateio[0].account_id).toBe(79);
    expect(Object.keys(aplicar.args[1].rateio[0])).not.toInclude("conta_produto");
});

test("after the last line the keyboard stays in the screen (U still undoes)", async () => {
    const estado = mockApi({ fila: (_p, est) => respostaFila(est.linhas.filter((l) => l.id === 102)) });
    await abrirTela();
    await press("Enter");
    await animationFrame();
    await animationFrame();
    expect(".o_gzc_item").toHaveCount(0);
    expect(".o_gzc_conciliar").toBeFocused();
    await press("u");
    await animationFrame();
    expect(chamadas(estado, "desfazer")[0].args[0]).toEqual([102]);
});

test("dashboard params: journal_ids filter the queue", async () => {
    const estado = mockApi();
    await abrirTelaCom({ journal_ids: [11], company_ids: [1] });
    expect(chamadas(estado, "fila")[0].args[0].journal_ids).toEqual([11]);
});

test("V19: statement_line_id of a reconciled line opens Done focused on it", async () => {
    const feita = { ...linhasFila()[2], estado: "conciliada", exibicao: false, resumo: "Reconciled by Ana", acao_principal: { rotulo: "Undo", acao: "desfazer" } };
    const estado = mockApi({
        fila: ({ args }) =>
            args[0].aba === "feitas"
                ? respostaFila([linhasFila()[1], feita], { contadores: { pendentes: 6, prontos: 2, aguardando_par: 1, depois: 0, feitas: 2 } })
                : respostaFila(),
        detalhe: ({ args }, est) => ({ ...est.detalhes[args[0]], linha: { ...est.detalhes[args[0]].linha, estado: "conciliada" }, acoes_permitidas: [] }),
    });
    await abrirTelaCom({ statement_line_id: 103, journal_id: 11, company_ids: [1] });
    await animationFrame();
    const filas = chamadas(estado, "fila");
    expect(filas.map((c) => c.args[0].aba)).toEqual(["feitas"]);
    expect(filas[0].args[0].journal_ids).toEqual([11]);
    expect(".o_gzc_aba_feitas").toHaveClass("active");
    expect(idAtivo()).toBe("gzc_linha_103");
    // the panel shows the requested line, not the first of the queue
    expect(chamadas(estado, "detalhe").map((c) => c.args[0])).toEqual([103]);
});

test("V19: aba names the panel tab (transferir) or a queue tab", async () => {
    const estado = mockApi({
        fila: ({ args }) => (args[0].aba === "depois" ? respostaFila(linhasFila().slice(3, 5)) : respostaFila()),
    });
    await abrirTelaCom({ statement_line_id: 103, aba: "transferir" });
    await animationFrame();
    expect(chamadas(estado, "fila")[0].args[0].aba).toBe("pendentes");
    expect(idAtivo()).toBe("gzc_linha_103");
    // the suggestion would open Post; the bridge asked for Transfer
    expect(".o_gzc_aba_painel_transferir").toHaveClass("active");

    estado.chamadas.length = 0;
    await getService("action").doAction({ type: "ir.actions.client", tag: "gz_conciliacao.conciliar", params: { aba: "depois" } });
    await animationFrame();
    await animationFrame();
    expect(chamadas(estado, "fila")[0].args[0].aba).toBe("depois");
    expect(".o_gzc_aba_depois").toHaveClass("active");
});

test("V19: line beyond the first page is looked up; unknown line opens the queue as usual", async () => {
    const muitas = Array.from({ length: 85 }, (_v, i) => ({ ...linhasFila()[0], id: 1000 + i }));
    const estado = mockApi({
        fila: ({ kwargs }) => {
            const pagina = muitas.slice(kwargs.offset, kwargs.offset + kwargs.limit);
            return { ...respostaFila(pagina), total: muitas.length };
        },
        detalhe: ({ args }, est) => {
            if (args[0] === 9999) {
                throw makeServerError({ message: "Record does not exist" });
            }
            return { ...est.detalhes[101], linha: { ...est.detalhes[101].linha, id: args[0], estado: "pendente" } };
        },
    });
    await abrirTelaCom({ statement_line_id: 1082 });
    await animationFrame();
    expect(chamadas(estado, "fila").map((c) => c.kwargs.offset)).toEqual([0, 80]);
    expect(idAtivo()).toBe("gzc_linha_1082");

    estado.chamadas.length = 0;
    await getService("action").doAction({ type: "ir.actions.client", tag: "gz_conciliacao.conciliar", params: { statement_line_id: 9999 } });
    await animationFrame();
    await animationFrame();
    await animationFrame();
    expect(chamadas(estado, "fila").map((c) => c.kwargs.offset)).toEqual([0]);
    expect(idAtivo()).toBe("gzc_linha_1000");
    expect(".o_notification").toHaveText(/not in this queue/);
});

// ---------------------------------------------------------------------------
// Model unit tests (no DOM)
// ---------------------------------------------------------------------------

test("model: keys are UUIDs and the same intent reuses the same key", async () => {
    expect(novaChave()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/);
    expect(centavos(1181.25)).toBe(118125);
    const model = new ConciliarModel({ orm: {}, notification: { add() {} } });
    const a = model._chavePara("aplicar:1", { acao: "casar", aml_ids: [1] });
    const b = model._chavePara("aplicar:1", { acao: "casar", aml_ids: [1] });
    const c = model._chavePara("aplicar:1", { acao: "casar", aml_ids: [2] });
    expect(a).toBe(b);
    expect(c).not.toBe(a);
});

// ---------------------------------------------------------------------------
// 2611 (owner): cost centers, the difference already chosen, the note
// ---------------------------------------------------------------------------

test("2611: a split line divides among cost centers that add up to 100%", async () => {
    expect(distribuicaoDe([{ id: 5, pct: 30 }])).toEqual({ 5: 100 });
    expect(distribuicaoDe([{ id: 5, pct: 60 }, { id: 9, pct: 40 }])).toEqual({ 5: 60, 9: 40 });
    expect(distribuicaoDe([{ id: false, pct: 50 }])).toEqual({});
    expect(analiticosFecham([])).toBe(true);
    expect(analiticosFecham([{ id: 5, pct: 10 }])).toBe(true);
    expect(analiticosFecham([{ id: 5, pct: 60 }, { id: 9, pct: 40 }])).toBe(true);
    expect(analiticosFecham([{ id: 5, pct: 60 }, { id: 9, pct: 30 }])).toBe(false);
    expect(analiticosFecham([{ id: 5, pct: 33.33 }, { id: 9, pct: 33.33 }, { id: 4, pct: 33.34 }])).toBe(true);
    expect(analiticosDe({ 12: 70, 13: 30 })).toEqual([{ id: 12, pct: 70 }, { id: 13, pct: 30 }]);
});

test("2611: the difference comes pre-chosen with the company's account for the case", async () => {
    const model = new ConciliarModel({ orm: {}, notification: { add() {} } });
    const p = model.propostas.casar;
    const opcoes = [
        { modo: "baixar", account_id: 42, sugerida: true, rotulo: "Interest and late fees paid → 3.99.02" },
        { modo: "baixar", account_id: 43, rotulo: "Bank fees → 3.99.01" },
        { modo: "adiantamento", account_id: null, rotulo: "Keep as an advance" },
    ];
    model._preselecionarDiferenca({ material: false, opcoes });
    expect(p.diferenca).toEqual({ modo: "baixar", account_id: 42, auto: true });
    // above the limit, without the Manager group: the advance (paid more), never the write-off
    model._preselecionarDiferenca({ material: true, opcoes });
    expect(p.diferenca).toEqual({ modo: "adiantamento", account_id: null, auto: true });
    model.isGestor = true;
    model._preselecionarDiferenca({ material: true, opcoes });
    expect(p.diferenca.account_id).toBe(42);
});

test("2611: the note and the cost centers go in the decision", async () => {
    const model = new ConciliarModel({ orm: {}, notification: { add() {} } });
    model.abaPainel = "lancar";
    model.propostas.lancar.acao = "lancar";
    model.propostas.lancar.rateio = [
        { account_id: 7, valor: 100, partner_id: false, product_id: false, rotulo: "Fuel",
          analiticos: [{ id: 5, pct: 60 }, { id: 9, pct: 40 }] },
    ];
    model.nota = "  One Pix, 28 invoices.  ";
    const d = model.decisao();
    expect(d.nota).toBe("One Pix, 28 invoices.");
    expect(d.rateio[0].analytic_distribution).toEqual({ 5: 60, 9: 40 });
});
