/**
 * Tour do funil curto (FM2, pacote 2110a, 21/10/2026), no celular (390) e no computador (1280):
 * T1 convênio + CPF (com o cartão de preço) → T2 celular e o código ÚNICO → T3 seus dados (CEP
 * primeiro; cidade e UF editáveis) → T4 dependentes (+ Adicionar, total ao vivo) → T5 revise e
 * assine ("Assinar como <nome> (CPF mascarado)", sem outro código) → T6 as fotos, com a câmera
 * simulada do `gz_clinica` → [Enviar agora] → a tela final.
 *
 * O Python fixa o código (o WhatsApp é simulado) e confere o pedido no fim. O ViaCEP é simulado
 * aqui (nenhum pedido sai para fora). Conta as telas e os toques até assinar (`window.__gzFunil`)
 * e falha se passar de 5 telas ou se pedir um segundo código.
 *
 * FW2 (22/10/2026, decisão do dono): T1 = convênio + CPF; T2 = celular E e-mail na mesma tela (os
 * dois obrigatórios), depois o código na mesma tela, com o aviso de por onde ele chegou ("Enviamos o
 * código para o seu WhatsApp ****4567 e para o seu e-mail c•••@example.com."), "Reenviar código" e
 * "Corrigir celular ou e-mail"; a T3 NÃO pede o e-mail de novo.
 *
 * FN1 (2110b, ajustes do dono): o e-mail do titular é obrigatório (sem "Opcional"); o CPF do
 * dependente fica no bloco principal (obrigatório) e "Mais dados (opcional)" só com o sexo; a T6
 * tem o ALERTA dos documentos e não tem o "Prefiro fazer com ajuda" (nem a tela final); o título
 * "Faltam só 2 fotos"; e o convênio cujo nome já começa com "Convênio" nunca vira "Convênio
 * Convênio …" (o Python dá ao convênio esse nome). Essas conferências se acumulam em
 * `funil.problemas` e o último passo falha com TODAS juntas.
 */
import { registry } from "@web/core/registry";

import { chaveCamera } from "@gz_clinica/js/camera_guiada/camera";
import { criarCena, mediaDevicesSimulado } from "@gz_clinica/../tests/helpers/camera_simulada";

const funil = { telas: [], toques: 0, digitados: 0, codigos: 0, inicio: 0, problemas: [] };
window.__gzFunil = funil;

/** FN1: anota o problema e segue (o último passo falha com todos). */
function conferir(ok, problema) {
    if (!ok && !funil.problemas.includes(problema)) {
        funil.problemas.push(problema);
    }
}
function textoDaPagina() {
    const raiz = document.querySelector(".gz-adesao");
    return raiz ? raiz.textContent.replace(/\s+/g, " ") : "";
}
function semConvenioDuplicado(onde) {
    conferir(!/conv[eê]nio\s+conv[eê]nio/i.test(textoDaPagina()), `"Convênio Convênio" em: ${onde}`);
}
function semAjuda(onde) {
    conferir(!textoDaPagina().includes("Prefiro fazer com ajuda"), `"Prefiro fazer com ajuda" em: ${onde}`);
}

function tela() {
    const h = document.querySelector(".gz-adesao h4");
    const titulo = h ? h.textContent.replace(/\s+/g, " ").trim() : "";
    if (titulo && funil.telas[funil.telas.length - 1] !== titulo) {
        funil.telas.push(titulo);
        semConvenioDuplicado(titulo);
    }
}
function tocar(n) {
    funil.toques += 1;
    tela();
    n.click();
}
function digitar(seletor, valor) {
    const n = document.querySelector(seletor);
    if (!n) {
        throw new Error(`campo não achado: ${seletor}`);
    }
    funil.digitados += 1;
    n.value = valor;
    n.dispatchEvent(new Event("input", { bubbles: true }));
    n.dispatchEvent(new Event("change", { bubbles: true }));
}
function semRolagemHorizontal() {
    const largura = document.documentElement.scrollWidth;
    if (largura > window.innerWidth + 1) {
        throw new Error(`rolagem horizontal: ${largura} > ${window.innerWidth}`);
    }
}
function instalar() {
    funil.inicio = performance.now();
    // O ViaCEP simulado (o endereço continua editável); os códigos contados.
    const original = window.fetch;
    window.fetch = async function (url, opcoes) {
        const texto = String(url);
        if (texto.startsWith("https://viacep.com.br/")) {
            return new Response(JSON.stringify({ logradouro: "Rua das Flores", bairro: "Centro",
                localidade: "Morro da Fumaça", uf: "SC" }), { headers: { "Content-Type": "application/json" } });
        }
        if (texto.includes("/adesao/api/celular") || texto.includes("/adesao/api/assinar_codigo_enviar")
                || texto.includes("/adesao/api/reenviar")) {
            funil.codigos += 1;
        }
        return original.call(this, url, opcoes);
    };
    const cena = criarCena(1280, 720).desenhar("vazio");
    funil.cena = cena;
    funil.sim = mediaDevicesSimulado(cena);
    Object.defineProperty(window.navigator, "mediaDevices", { value: funil.sim.mediaDevices, configurable: true });
    window.ImageCapture = undefined;
    for (const modo of ["rosto", "documento", "fatura"]) {
        localStorage.removeItem(chaveCamera(modo));
    }
}
function nadaParaFora() {
    const fora = performance.getEntriesByType("resource")
        .filter((r) => r.startTime >= funil.inicio)
        .filter((r) => !r.name.startsWith(location.origin) && !r.name.startsWith("data:")
            && !r.name.startsWith("blob:"));
    if (fora.length) {
        throw new Error(`pedido para fora: ${fora.map((r) => r.name).join(", ")}`);
    }
}
const FOTO = (campo) => `.gz-adesao [data-gz-foto=${campo}]`;
const PREVIA = (campo) => `${FOTO(campo)} .gz-cam-previa:not(.d-none) img.gz-cam-miniatura[src]`;

registry.category("web_tour.tours").add("gz_adesao_fluxo_curto", {
    steps: () => [
        // ── T1: convênio + CPF ───────────────────────────────────────────
        {
            content: "T1: o convênio (não a cidade); o cartão aparece ao escolher",
            trigger: ".gz-adesao select[data-gz-convenio]",
            run() {
                instalar();
                if (document.querySelector(".gz-adesao select[aria-label='Sua cidade']")) {
                    throw new Error("a tela ainda pergunta a cidade");
                }
                // FN1: o nome do convênio já começa com "Convênio" (o Python o renomeia)
                const opcao = [...this.anchor.options].find((o) => o.textContent.endsWith("Coop Auto"));
                if (!opcao) {
                    throw new Error("o convênio não está na lista");
                }
                funil.toques += 1;
                tela();
                this.anchor.value = opcao.value;
                this.anchor.dispatchEvent(new Event("change"));
            },
        },
        {
            content: "o cartão de preço da unidade do convênio",
            trigger: ".gz-adesao [data-gz-cartao]:not(.d-none):contains(R$ 18/mês na conta de luz por dependente)",
            run() {
                semRolagemHorizontal();
                digitar("#gz_adesao_cpf", "390.533.447-05");
            },
        },
        {
            content: "Começar",
            trigger: ".gz-adesao button:contains(Começar)",
            run() { tocar(this.anchor); },
        },
        // ── T2: celular E e-mail, e o código único (FW2) ─────────────────
        {
            content: "T2: o celular e o e-mail na mesma tela, os dois obrigatórios",
            trigger: ".gz-adesao #gz_adesao_celular",
            run() {
                semRolagemHorizontal();
                const email = document.querySelector(".gz-adesao #gz_adesao_email");
                conferir(email && email.required && email.type === "email",
                    "T2: sem o campo de e-mail obrigatório ao lado do celular");
                conferir(document.querySelector(".gz-adesao #gz_adesao_celular").required,
                    "T2: o celular não é obrigatório");
                digitar("#gz_adesao_celular", "(48) 99123-4567");
                tocar([...document.querySelectorAll(".gz-adesao button")]
                    .find((b) => b.textContent.includes("Receber o código")));
            },
        },
        {
            content: "sem o e-mail, a tela pede (e não manda nada)",
            trigger: ".gz-adesao .alert-danger:contains(Informe o seu e-mail)",
            run() {
                conferir(document.querySelector(".gz-adesao [data-gz-codigo].d-none"),
                    "T2: o código apareceu sem o e-mail");
                digitar("#gz_adesao_email", "carlos.dias@example.com");
                tocar([...document.querySelectorAll(".gz-adesao button")]
                    .find((b) => b.textContent.includes("Receber o código")));
            },
        },
        {
            content: "o código aparece na mesma tela, com o aviso dos dois canais",
            trigger: ".gz-adesao [data-gz-codigo]:not(.d-none) [data-gz-aviso-codigo=ambos]",
            run() {
                const aviso = this.anchor.textContent.trim();
                conferir(aviso === "Enviamos o código para o seu WhatsApp ****4567 e para o seu e-mail "
                    + "c•••@example.com.", `T2: o aviso do código é "${aviso}"`);
                const botoes = [...document.querySelectorAll(".gz-adesao [data-gz-codigo] button")]
                    .map((b) => b.textContent.trim());
                conferir(botoes.includes("Reenviar código") && botoes.includes("Corrigir celular ou e-mail"),
                    `T2: os botões do código são ${botoes.join(" | ")}`);
                semRolagemHorizontal();
                digitar(".gz-adesao [data-gz-codigo] input", "123456");
                tocar([...document.querySelectorAll(".gz-adesao [data-gz-codigo] button")]
                    .find((b) => b.textContent === "Confirmar"));
            },
        },
        // ── T3: seus dados, CEP primeiro ─────────────────────────────────
        {
            content: "T3: seus dados; o CEP preenche e a cidade continua editável",
            trigger: ".gz-adesao h4:contains(Seus dados)",
            run() {
                semRolagemHorizontal();
                if (document.querySelector(".gz-adesao [data-gz-foto]")) {
                    throw new Error("as fotos apareceram antes da assinatura");
                }
                digitar("#gz_t_nome", "Carlos Pereira Dias");
                digitar("#gz_t_nascimento", "1985-04-12");
                // FW2: o e-mail foi pedido na T2 (obrigatório lá) — a T3 não pede de novo
                conferir(!document.querySelector("#gz_t_email"), "T3: o e-mail é pedido de novo");
                funil.toques += 1;
                const sexo = document.querySelector("#gz_t_sexo");
                sexo.value = "M";
                sexo.dispatchEvent(new Event("change", { bubbles: true }));
                digitar("#gz_t_cep", "88830000");
            },
        },
        {
            content: "o ViaCEP preencheu rua, bairro, cidade e UF (editáveis)",
            trigger: ".gz-adesao [data-gz-cep]:not(.d-none):contains(Morro da Fumaça/SC)",
            run() {
                const cidade = document.querySelector("#gz_t_cidade");
                if (cidade.value !== "Morro da Fumaça" || cidade.readOnly || cidade.disabled) {
                    throw new Error("a cidade não veio do CEP ou ficou travada");
                }
                digitar("#gz_t_numero", "120");
                digitar("#gz_t_uc", "123456789");
                tocar([...document.querySelectorAll(".gz-adesao button")].find((b) => b.textContent === "Continuar"));
            },
        },
        // ── T4: dependentes ──────────────────────────────────────────────
        {
            content: "T4: [Só eu] ou [+ Adicionar]",
            trigger: ".gz-adesao button:contains(Só eu: continuar)",
            run() {
                semRolagemHorizontal();
                tocar([...document.querySelectorAll(".gz-adesao button")].find((b) => b.textContent === "+ Adicionar dependente"));
            },
        },
        {
            content: "o dependente: nome, nascimento, parentesco e os pais; o total ao vivo",
            trigger: ".gz-adesao fieldset[data-gz-dependente] input",
            run() {
                const bloco = document.querySelector(".gz-adesao fieldset[data-gz-dependente]");
                const [nome, nascimento] = bloco.querySelectorAll("input");
                funil.digitados += 2;
                nome.value = "Lia Pereira Dias";
                nascimento.value = "2016-05-10";
                // FN1: o CPF do dependente no bloco principal (fora do "Mais dados"), obrigatório
                const rotuloCpf = [...bloco.querySelectorAll("label")].find((l) => l.textContent.trim() === "CPF");
                const cpf = rotuloCpf && rotuloCpf.parentElement.querySelector("input");
                if (!cpf) {
                    throw new Error("o dependente não tem o campo CPF");
                }
                conferir(!cpf.closest("details"), "T4: o CPF do dependente está em \"Mais dados (opcional)\"");
                conferir(cpf.required && cpf.getAttribute("placeholder") !== "Opcional",
                    "T4: o CPF do dependente ainda é opcional");
                const mais = bloco.querySelector("details summary");
                conferir(!mais || mais.textContent.trim() === "Mais dados (opcional): sexo",
                    `T4: "Mais dados" com outra coisa além do sexo: ${mais && mais.textContent}`);
                cpf.value = "137.972.620-43";
                funil.digitados += 1;
                const textos = bloco.querySelectorAll("input[autocapitalize=words]");
                textos[0].value = "Rosa Pereira Dias";
                textos[1].value = "Não declarado";
                funil.digitados += 2;
                const total = document.querySelector(".gz-adesao .alert-light");
                if (!total || !total.textContent.includes("R$ 54,00")) {
                    throw new Error(`total errado: ${total && total.textContent}`);
                }
                semRolagemHorizontal();
                tocar([...document.querySelectorAll(".gz-adesao button")].find((b) => b.textContent === "Continuar"));
            },
        },
        // ── T5: revise e assine ──────────────────────────────────────────
        {
            content: "T5: o resumo em 3 linhas, o contrato completo e 'Assinar como'",
            trigger: ".gz-adesao button[data-gz-assinar]:contains(Assinar como Carlos Pereira Dias (CPF ***.533.447-**))",
            timeout: 30000,
            run() {
                semRolagemHorizontal();
                const linhas = document.querySelectorAll(".gz-adesao [data-gz-resumo] li");
                if (linhas.length !== 3) {
                    throw new Error(`o resumo não tem 3 linhas: ${linhas.length}`);
                }
                const contrato = document.querySelector(".gz-adesao a[data-gz-contrato]");
                if (!contrato || contrato.getAttribute("href") !== "/adesao/termo") {
                    throw new Error("sem o contrato completo antes de assinar");
                }
                tocar(document.querySelector("#gz_adesao_li"));
                tocar(this.anchor);
            },
        },
        // ── T6: as fotos ─────────────────────────────────────────────────
        {
            content: "assinado sem outro código: a tela das fotos",
            trigger: ".gz-adesao [data-gz-assinado]",
            timeout: 30000,
            run() {
                tela();
                // FN1: "Faltam só 2 fotos", o alerta dos documentos e sem o "Prefiro fazer com ajuda"
                const titulo = document.querySelector(".gz-adesao h4").textContent.trim();
                conferir(titulo === "Faltam só 2 fotos", `T6: o título é "${titulo}"`);
                const alerta = document.querySelector(".gz-adesao [data-gz-alerta-documentos][role=alert].alert-warning");
                conferir(alerta && alerta.textContent.includes("Atenção: a liberação do seu cadastro para agendar "
                    + "consultas e exames depende do recebimento destes documentos. Envie agora, depois pelo link "
                    + "que chega no seu WhatsApp, ou leve à recepção da "), "T6: sem o alerta dos documentos");
                semAjuda("T6");
                funil.telasAteAssinar = funil.telas.length - 1;
                funil.toquesAteAssinar = funil.toques;
                if (funil.codigos !== 1) {
                    throw new Error(`códigos pedidos: ${funil.codigos} (era para ser 1)`);
                }
                if (funil.telasAteAssinar > 5) {
                    throw new Error(`telas até assinar: ${funil.telas.join(" > ")}`);
                }
                if (document.querySelector(FOTO("foto_selfie"))) {
                    throw new Error("a selfie apareceu com a chave desligada");
                }
                semRolagemHorizontal();
                console.info("GZ_FUNIL " + JSON.stringify({ telas: funil.telas, toques: funil.toques,
                    digitados: funil.digitados, codigos: funil.codigos, largura: window.innerWidth }));
                tocar(document.querySelector(`${FOTO("foto_conta")} [data-gz-abrir-camera]`));
            },
        },
        {
            content: "a conta de luz na moldura A4",
            trigger: ".gzcg[data-modo=fatura][data-estado=camera] .gzcg-mensagem:contains(Encaixe a página inteira na moldura)",
            timeout: 15000,
            run() { funil.cena.desenhar("fatura"); },
        },
        {
            content: "captura automática da conta; escolhe CNH",
            trigger: PREVIA("foto_conta"),
            timeout: 15000,
            run() { tocar(document.querySelector(".gz-adesao [data-gz-tipo-documento] input[value=cnh]")); },
        },
        {
            content: "abre a câmera da CNH",
            trigger: `${FOTO("foto_documento")}:not(.d-none) [data-gz-abrir-camera]:contains(Foto da CNH)`,
            run() { funil.cena.desenhar("vazio"); tocar(this.anchor); },
        },
        {
            content: "'Encaixe a frente da CNH na moldura'",
            trigger: ".gzcg[data-modo=documento][data-estado=camera] .gzcg-mensagem:contains(Encaixe a frente da CNH na moldura)",
            timeout: 15000,
            run() { funil.cena.desenhar("documento"); },
        },
        {
            content: "captura automática da CNH; [Enviar agora]",
            trigger: PREVIA("foto_documento"),
            timeout: 15000,
            run() {
                nadaParaFora();
                funil.sim.parar();
            },
        },
        {
            content: "[Enviar agora] (as duas fotos salvas)",
            trigger: ".gz-adesao button.btn-primary:contains(Enviar agora)",
            timeout: 15000,
            run() { tocar(this.anchor); },
        },
        {
            content: "a tela final: na conferência",
            trigger: ".gz-adesao h4:contains(enviado para aprovação)",
            timeout: 20000,
            run() {
                semRolagemHorizontal();
                if (document.querySelector(".gzcg")) {
                    throw new Error("a câmera ficou aberta");
                }
                tela();
                semAjuda("tela final");
                if (funil.problemas.length) {
                    throw new Error(`FN1: ${funil.problemas.join(" | ")}`);
                }
            },
        },
    ],
});
