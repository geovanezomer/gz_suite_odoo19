/**
 * FN4 (2110b, `decisao_n4.md` item 5): a tela "situação do pedido", aberta pelo link pessoal.
 * Regra do dono: depois de assinar, sem o "Prefiro fazer com ajuda" (no lugar, a recepção da
 * unidade); antes de assinar, o botão continua. O tour decide pelo título que a página mostra:
 * "Falta a sua assinatura" → o botão aparece; o pedido assinado → não aparece. Os problemas se
 * acumulam e o passo falha com todos.
 */
import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("gz_adesao_situacao_ajuda", {
    steps: () => [
        {
            content: "a situação do pedido pelo link pessoal",
            trigger: ".gz-adesao h4:not(:empty)",
            timeout: 20000,
            run() {
                const raiz = document.querySelector(".gz-adesao");
                const titulo = raiz.querySelector("h4").textContent.replace(/\s+/g, " ").trim();
                const texto = raiz.textContent.replace(/\s+/g, " ");
                const ajuda = [...raiz.querySelectorAll("a")].filter(
                    (a) => a.textContent.includes("Prefiro fazer com ajuda") && !a.classList.contains("d-none"));
                const problemas = [];
                if (/conv[eê]nio\s+conv[eê]nio/i.test(texto)) {
                    problemas.push(`"Convênio Convênio" em: ${titulo}`);
                }
                if (titulo.includes("Falta a sua assinatura")) {
                    if (!ajuda.length) {
                        problemas.push("antes de assinar, sem o \"Prefiro fazer com ajuda\"");
                    }
                } else if (titulo.includes("está na conferência")) {
                    if (texto.includes("Prefiro fazer com ajuda")) {
                        problemas.push(`"Prefiro fazer com ajuda" no pedido assinado (${titulo})`);
                    }
                    if (!texto.includes("Falar com a recepção")) {
                        problemas.push("o pedido assinado sem o contato da recepção");
                    }
                } else {
                    problemas.push(`tela inesperada: ${titulo}`);
                }
                if (problemas.length) {
                    throw new Error(`FN4: ${problemas.join(" | ")}`);
                }
            },
        },
    ],
});
