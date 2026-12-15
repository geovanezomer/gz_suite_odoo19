/**
 * FP1/F7 (P1 da Gestão de Contratos, 22/10/2026): o CPF do dependente POR IDADE na página.
 *
 * T1 → T2 (código fixado pelo Python) → T3 → T4 com um dependente: o nascimento vem ANTES do CPF;
 * maior de 18 anos → CPF obrigatório, rótulo "CPF", sem dica; menor → rótulo "CPF (opcional)",
 * sem `required`, com a dica discreta "Costuma estar na certidão de nascimento."; o menor sem CPF
 * segue para a T5 (o servidor aceita). A idade é contada pela data de HOJE que o servidor manda
 * (a da unidade). O ViaCEP é simulado (nada sai para fora).
 */
import { registry } from "@web/core/registry";

function digitar(seletor, valor) {
    const n = document.querySelector(seletor);
    if (!n) {
        throw new Error(`campo não achado: ${seletor}`);
    }
    n.value = valor;
    n.dispatchEvent(new Event("input", { bubbles: true }));
    n.dispatchEvent(new Event("change", { bubbles: true }));
}
function botao(texto, raiz = ".gz-adesao") {
    const todos = [...document.querySelectorAll(`${raiz} button`)];
    const b = todos.find((x) => x.textContent.trim() === texto) || todos.find((x) => x.textContent.includes(texto));
    if (!b) {
        throw new Error(`botão não achado: ${texto}`);
    }
    return b;
}
function blocoCpf() {
    const bloco = document.querySelector(".gz-adesao fieldset[data-gz-dependente]");
    const cpf = bloco.querySelector("input[data-gz-cpf-dependente]");
    const rotulo = cpf.parentElement.querySelector("label");
    const dica = bloco.querySelector("[data-gz-dica-cpf]");
    const nascimento = bloco.querySelector("input[type=date]");
    return { bloco, cpf, rotulo, dica, nascimento };
}
function dicaVisivel(dica) {
    return dica && !dica.classList.contains("d-none")
        && dica.textContent.trim() === "Costuma estar na certidão de nascimento.";
}

registry.category("web_tour.tours").add("gz_adesao_cpf_idade", {
    steps: () => [
        {
            content: "T1: o convênio",
            trigger: ".gz-adesao select[data-gz-convenio]",
            run() {
                const original = window.fetch;
                window.fetch = async function (url, opcoes) {
                    if (String(url).startsWith("https://viacep.com.br/")) {
                        return new Response(JSON.stringify({ logradouro: "Rua das Flores", bairro: "Centro",
                            localidade: "Morro da Fumaça", uf: "SC" }), { headers: { "Content-Type": "application/json" } });
                    }
                    return original.call(this, url, opcoes);
                };
                const opcao = [...this.anchor.options].find((o) => o.textContent.endsWith("Coop Auto"));
                if (!opcao) {
                    throw new Error("o convênio não está na lista");
                }
                this.anchor.value = opcao.value;
                this.anchor.dispatchEvent(new Event("change"));
            },
        },
        {
            content: "o CPF do titular (sempre obrigatório) e Começar",
            trigger: ".gz-adesao [data-gz-cartao]:not(.d-none)",
            run() {
                digitar("#gz_adesao_cpf", "390.533.447-05");
                botao("Começar").click();
            },
        },
        {
            content: "T2: o celular e o e-mail (FW2)",
            trigger: ".gz-adesao #gz_adesao_celular",
            run() {
                digitar("#gz_adesao_celular", "(48) 99123-4567");
                digitar("#gz_adesao_email", "carlos.dias@example.com");
                botao("Receber o código").click();
            },
        },
        {
            content: "o código",
            trigger: ".gz-adesao [data-gz-codigo]:not(.d-none) input[autocomplete=one-time-code]",
            run() {
                digitar(".gz-adesao [data-gz-codigo] input", "123456");
                botao("Confirmar", ".gz-adesao [data-gz-codigo]").click();
            },
        },
        {
            content: "T3: os dados do titular",
            trigger: ".gz-adesao h4:contains(Seus dados)",
            run() {
                digitar("#gz_t_nome", "Carlos Pereira Dias");
                digitar("#gz_t_nascimento", "1985-04-12");
                const sexo = document.querySelector("#gz_t_sexo");
                sexo.value = "M";
                sexo.dispatchEvent(new Event("change", { bubbles: true }));
                digitar("#gz_t_cep", "88830000");
            },
        },
        {
            content: "o CEP preencheu; número, UC e Continuar",
            trigger: ".gz-adesao [data-gz-cep]:not(.d-none):contains(Morro da Fumaça/SC)",
            run() {
                digitar("#gz_t_numero", "120");
                digitar("#gz_t_uc", "123456789");
                botao("Continuar").click();
            },
        },
        {
            content: "T4: + Adicionar dependente",
            trigger: ".gz-adesao button:contains(Só eu: continuar)",
            run() { botao("+ Adicionar dependente").click(); },
        },
        {
            content: "o nascimento vem antes do CPF; maior de 18: CPF obrigatório, sem dica",
            trigger: ".gz-adesao fieldset[data-gz-dependente] input[data-gz-cpf-dependente]",
            run() {
                const { bloco, cpf, rotulo, dica, nascimento } = blocoCpf();
                const ordem = [...bloco.querySelectorAll("input")];
                if (ordem.indexOf(nascimento) < 0 || ordem.indexOf(nascimento) > ordem.indexOf(cpf)) {
                    throw new Error("o nascimento não vem antes do CPF");
                }
                const nome = bloco.querySelector("input");
                nome.value = "Lia Pereira Dias";
                nome.dispatchEvent(new Event("input", { bubbles: true }));
                nascimento.value = "1990-01-01";
                nascimento.dispatchEvent(new Event("change", { bubbles: true }));
                if (!cpf.required || rotulo.textContent.trim() !== "CPF" || dicaVisivel(dica)) {
                    throw new Error(`maior de 18: required=${cpf.required}, rótulo="${rotulo.textContent}", `
                        + `dica=${dicaVisivel(dica)}`);
                }
                // o mesmo bloco vira de um MENOR: o CPF fica opcional, com a dica
                nascimento.value = "2016-05-10";
                nascimento.dispatchEvent(new Event("change", { bubbles: true }));
            },
        },
        {
            content: "menor de 18: \"CPF (opcional)\" e a dica discreta",
            trigger: ".gz-adesao fieldset[data-gz-dependente] [data-gz-dica-cpf]:not(.d-none)",
            run() {
                const { bloco, cpf, rotulo, dica } = blocoCpf();
                if (cpf.required || rotulo.textContent.trim() !== "CPF (opcional)" || !dicaVisivel(dica)) {
                    throw new Error(`menor de 18: required=${cpf.required}, rótulo="${rotulo.textContent}", `
                        + `dica=${dica && dica.textContent}`);
                }
                const textos = bloco.querySelectorAll("input[autocapitalize=words]");
                textos[0].value = "Rosa Pereira Dias";
                textos[1].value = "Não declarado";
                botao("Continuar").click();
            },
        },
        {
            content: "o menor sem CPF passou no servidor: a T5 (Revise e assine)",
            trigger: ".gz-adesao button[data-gz-assinar]",
            timeout: 30000,
            run() {},
        },
    ],
});
