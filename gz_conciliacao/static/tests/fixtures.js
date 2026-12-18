/**
 * Fixtures for the `gzc.api` contract (decision §2.4, V9). Shapes as the real
 * API (T10) delivers them: `alvo` always complete (False, never null, for the
 * empty parts), `diferenca` an object, evidences with `dado`/`detalhe`,
 * alternatives with `diferenca`, `detalhe.linha.estado`.
 * T12: "Transfer to MFU" is intercompany → never Ready (V9) — it is "Check".
 */

export const FOR = { id: 1, sigla: "FOR" };
export const MFU = { id: 2, sigla: "MFU" };
export const MOEDA = 1;

function linha(id, data, historico, valor, exibicao, resumo, acao, rotulo, extra = {}) {
    return {
        id,
        data,
        historico,
        valor,
        moeda: MOEDA,
        empresa: FOR,
        estado: "pendente",
        exibicao,
        resumo,
        chips: [],
        acao_principal: { rotulo, acao },
        bloqueios: [],
        ...extra,
    };
}

/** Engine target in the screen shape (apresentacao.Apresentador.alvo). */
export function alvo(valores = {}) {
    return {
        aml_ids: [],
        valores: {},
        linhas_irmas: [],
        rateio: [],
        partner_id: false,
        journal_destino_id: false,
        company_destino_id: false,
        linha_par_id: false,
        descricao: "",
        itens: [],
        ...valores,
    };
}

function ev(codigo, forca, texto, dado = {}, detalhe = "") {
    return { codigo, forca, texto, dado, detalhe: detalhe || texto };
}

export function linhasFila() {
    return [
        linha(101, "2026-09-05", "PIX REC CITY LIMOUSINES", 100.0, "sem", "No suggestion", "lancar", "Post"),
        linha(102, "2026-09-05", "PIX ENV TRUXTON PROP", -1181.25, "pronto", "Payable NF 1236", "casar", "Pay Truxton's bill", {
            chips: [{ codigo: "valor_exato", texto: "exact amount", forca: "forte" }],
        }),
        linha(103, "2026-09-06", "PIX ENV CENTRAL PARKING", -12.0, "confira", "Parking (you, 4×)", "lancar", "Post to Parking"),
        linha(104, "2026-09-06", "TARIFA PACOTE SERVICOS", -59.55, "pronto", "Bank fees (rule)", "lancar", "Post to Bank fees"),
        linha(105, "2026-09-07", "PIX ENV GATEWAY MOTORS", -411.35, "atencao", "2 identical payables", "casar", "Pay the selected bill"),
        linha(106, "2026-09-06", "TED ENV 86533346000170", -20000.0, "confira", "Transfer to Santander MFU · other end found", "transferir", "Reconcile both sides"),
        linha(107, "2026-09-08", "TED REC CLINICA FULANO", 2480.0, "confira", "Receivable NF 1006", "casar", "Receive NF 1006"),
    ];
}

export function respostaFila(linhas = linhasFila(), extra = {}) {
    return {
        linhas,
        total: linhas.length,
        contadores: { pendentes: linhas.length, prontos: 2, aguardando_par: 1, depois: 0, feitas: 0 },
        saldo: {
            banco: 48210.33,
            sistema: 47905.08,
            diferenca: 305.25,
            data_saldo: "2026-09-30",
            journal_id: 11,
            progresso: { feitas: 212, total: 241 },
        },
        config_pendente: [],
        empresas_marcadas: [FOR],
        ...extra,
    };
}

const JOURNAL_FOR = { id: 11, nome: "Santander FOR" };

function cabecalho(l, extra = {}) {
    return {
        id: l.id,
        data: l.data,
        historico: l.historico,
        valor: l.valor,
        moeda: l.moeda,
        empresa: l.empresa,
        journal: JOURNAL_FOR,
        documento: false,
        move_id: 9000 + l.id,
        estado: l.estado,
        ...extra,
    };
}

function sugestao(valores) {
    return {
        acao: "nenhuma",
        alvo: false,
        diferenca: false,
        faixa: "nenhuma",
        exibicao: "sem",
        camada: "nada",
        motivos: [],
        evidencias: [],
        bloqueios: [],
        impressao: "imp",
        ...valores,
    };
}

export const ITEM_TRUXTON = {
    aml_id: 5001,
    data: "2026-08-20",
    vencimento: "2026-09-06",
    documento: "NF 1236",
    parceiro: "Truxton Properties",
    conta: "2.1.01 Suppliers",
    original: 1181.25,
    em_aberto: 1181.25,
    tipo: "titulo",
    reservado_por: null,
};

export const CANDIDATOS_FULANO = [
    { aml_id: 5201, data: "2026-08-12", vencimento: "2026-09-10", documento: "NF 1006", parceiro: "Clinica Fulano", conta: "1.1.03 Customers", original: 1500.0, em_aberto: 1500.0, tipo: "titulo", reservado_por: null },
    { aml_id: 5202, data: "2026-08-20", vencimento: "2026-09-20", documento: "NF 1011", parceiro: "Clinica Fulano", conta: "1.1.03 Customers", original: 1000.0, em_aberto: 1000.0, tipo: "titulo", reservado_por: null },
    { aml_id: 5203, data: "2026-09-02", vencimento: "2026-10-02", documento: "NF 1019", parceiro: "Clinica Fulano", conta: "1.1.03 Customers", original: 520.0, em_aberto: 520.0, tipo: "titulo", reservado_por: null },
];

export function detalhes() {
    const l = Object.fromEntries(linhasFila().map((x) => [x.id, x]));
    const base = { alternativas: [], categorias_habituais: [], par: null, feita: false, acoes_permitidas: ["casar", "lancar", "transferir"] };
    return {
        101: {
            ...base,
            linha: cabecalho(l[101]),
            sugestao: sugestao({}),
            categorias_habituais: [
                { id: 78, nome: "Bank fees", codigo: "6.1.03" },
                { id: 79, nome: "Parking", codigo: "3.1.07" },
            ],
        },
        102: {
            ...base,
            linha: cabecalho(l[102], { documento: "12.345.678/0001-90" }),
            sugestao: sugestao({
                acao: "casar",
                faixa: "verde",
                exibicao: "pronto",
                camada: "L2_documento",
                alvo: alvo({
                    aml_ids: [5001],
                    partner_id: 9,
                    descricao: "Payable · Truxton Properties · NF 1236",
                    itens: [ITEM_TRUXTON],
                }),
                motivos: ["exact amount", "tax ID matches", "1 day(s) from the due date"],
                evidencias: [
                    ev("valor_exato", "forte", "exact amount", {}, "Exact amount"),
                    ev("cnpj_igual", "forte", "tax ID matches", { documento: "12345678000190" }, "CNPJ 12.345.678/0001-90 in the text = partner's CNPJ"),
                    ev("vencimento_proximo", "media", "1 day(s) from the due date", { dias: 1 }),
                ],
                impressao: "imp102",
            }),
        },
        103: {
            ...base,
            linha: cabecalho(l[103]),
            sugestao: sugestao({
                acao: "lancar",
                faixa: "azul",
                exibicao: "confira",
                camada: "L7_padrao",
                alvo: alvo({
                    rateio: [{ account_id: 79, valor: 12.0, partner_id: false, product_id: false, analytic_distribution: {}, rotulo: "PIX ENV CENTRAL PARKING" }],
                    descricao: "Post to Parking (3.1.07)",
                }),
                motivos: ["learned: 4 time(s)"],
                evidencias: [ev("padrao", "media", "learned: 4 time(s)", { n_pos: 4 }, "Learned from 4 earlier postings")],
                impressao: "imp103",
            }),
        },
        104: {
            ...base,
            linha: cabecalho(l[104]),
            sugestao: sugestao({
                acao: "lancar",
                faixa: "verde",
                exibicao: "pronto",
                camada: "L3_regra",
                alvo: alvo({
                    rateio: [{ account_id: 78, valor: 59.55, partner_id: false, product_id: false, analytic_distribution: {}, rotulo: "TARIFA PACOTE SERVICOS" }],
                    descricao: "Post to Bank fees (6.1.03)",
                }),
                evidencias: [ev("regra", "forte", "rule: Santander fees", { regra_id: 3 })],
                impressao: "imp104",
            }),
        },
        105: {
            ...base,
            linha: cabecalho(l[105]),
            sugestao: sugestao({
                acao: "casar",
                faixa: "laranja",
                exibicao: "atencao",
                camada: "L8_valor",
                motivos: ["exact amount", "But: 2 options fit"],
                evidencias: [ev("valor_exato", "media", "exact amount"), ev("unico", "contra", "2 options fit", { opcoes: 2 })],
                impressao: "imp105",
            }),
            alternativas: [
                {
                    acao: "casar",
                    exibicao: "atencao",
                    rotulo: "Gateway Motors · NF 449 · due 12/09",
                    valor: 411.35,
                    alvo: alvo({ aml_ids: [5101], partner_id: 44, itens: [{ aml_id: 5101, documento: "NF 449", parceiro: "Gateway Motors", conta: "2.1.01 Suppliers", em_aberto: 411.35, original: 411.35, data: "2026-08-12", vencimento: "2026-09-12", tipo: "titulo", reservado_por: null }] }),
                    diferenca: false,
                },
                {
                    acao: "casar",
                    exibicao: "atencao",
                    rotulo: "Gateway Motors · NF 452 · due 10/10",
                    valor: 411.35,
                    alvo: alvo({ aml_ids: [5102], partner_id: 44, itens: [{ aml_id: 5102, documento: "NF 452", parceiro: "Gateway Motors", conta: "2.1.01 Suppliers", em_aberto: 400.0, original: 400.0, data: "2026-09-10", vencimento: "2026-10-10", tipo: "titulo", reservado_por: null }] }),
                    diferenca: { valor: -11.35, modo: false, natureza: "tarifa", account_id: 78, material: false },
                },
            ],
        },
        106: {
            ...base,
            linha: cabecalho(l[106]),
            sugestao: sugestao({
                acao: "intercompany",
                faixa: "verde",
                exibicao: "confira",
                camada: "L1_transferencia",
                alvo: alvo({
                    company_destino_id: 2,
                    linha_par_id: 8820,
                    partner_id: 52,
                    rateio: [{ account_id: 90, valor: 20000.0, partner_id: 52, product_id: false, analytic_distribution: {}, rotulo: "" }],
                    descricao: "Transfer to Santander MFU",
                }),
                motivos: ["other end found", "exact amount"],
                evidencias: [
                    ev("par_transferencia", "forte", "other end found", { linha_par_id: 8820, company_id: 2 }),
                    ev("valor_exato", "forte", "exact amount"),
                ],
                bloqueios: ["Involves another company"],
                impressao: "imp106",
            }),
            par: { linha_id: 8820, data: "2026-09-06", valor: 20000.0, historico: "TED REC 65.432.111/0001-00", empresa: MFU, journal: { id: 12, nome: "Santander MFU" } },
        },
        107: {
            ...base,
            linha: cabecalho(l[107]),
            sugestao: sugestao({
                acao: "casar",
                faixa: "azul",
                exibicao: "confira",
                camada: "L4_parceiro",
                alvo: alvo({ aml_ids: [5201], partner_id: 31, descricao: "Receivable · Clinica Fulano · NF 1006", itens: [CANDIDATOS_FULANO[0]] }),
                motivos: ["partner learned", "But: the amount does not close"],
                evidencias: [ev("parceiro_aprendido", "media", "partner learned"), ev("valor_diferenca", "contra", "the amount does not close")],
                impressao: "imp107",
            }),
        },
    };
}

export function respostaSimular({ material = false } = {}) {
    return {
        ok: true,
        linhas_lancamento: [],
        soma: { extrato: 2480.0, selecionado: 2500.0, falta: -20.0 },
        diferenca: {
            valor: -20.0,
            material,
            conta_sugerida: 78,
            opcoes: [{ modo: "baixar", account_id: 78, rotulo: "Bank fees (6.1.03)" }],
        },
        avisos: [],
        bloqueios: [],
    };
}

export function respostaAplicar(linhaId, extra = {}) {
    return {
        ok: true,
        repetida: false,
        decisao_id: 7000 + linhaId,
        move_id: 9000 + linhaId,
        proxima_linha_id: false,
        mensagem: "Reconciled",
        ...extra,
    };
}
