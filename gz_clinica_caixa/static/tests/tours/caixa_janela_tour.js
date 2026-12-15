/**
 * Tour da janela do caixa (pacote 0811n, avaliação de 11/11/2026). O Python
 * (`tests/test_caixa_tela.py`, TestCaixaJanelaTour) abre o dia antes e confere o livro depois.
 *
 * UIX-06: "+ Entrada" abre um diálogo com o foco no valor; Enter confirma; Esc fecha.
 * UIX-01: "1.500" sem vírgula mostra o aviso e NÃO lança; "1.500,00" mostra o eco
 *         ("Vai lançar R$ 1.500,00") e lança R$ 1.500,00 (antes: R$ 1,50, em silêncio).
 */
import { registry } from "@web/core/registry";

function focoEm(id) {
    if (document.activeElement?.id !== id) {
        throw new Error(`o foco devia estar em #${id}, está em ${document.activeElement?.outerHTML}`);
    }
}

registry.category("web_tour.tours").add("gz_caixa_janela", {
    steps: () => [
        { trigger: ".o_gz_caixa .gz-cx-botao.btn-success", run: "click" },
        {
            trigger: ".gz-cx-janela[role=dialog][aria-modal=true] #gz-cx-valor",
            run: () => focoEm("gz-cx-valor"),
        },
        { trigger: ".gz-cx-cartao:contains(Outra entrada)", run: "click" },
        { trigger: "#gz-cx-descricao", run: "edit troco devolvido pelo banco" },
        { trigger: "#gz-cx-valor", run: "edit 1.500" },
        { trigger: ".gz-cx-eco.gz-cx-eco-erro:contains(centavos depois da vírgula)" },
        { trigger: "#gz-cx-valor", run: "press Enter" },
        { trigger: ".gz-cx-janela .alert-danger:contains(centavos depois da vírgula)" },
        { trigger: "#gz-cx-valor", run: "edit 1.500,00" },
        { trigger: ".gz-cx-eco:not(.gz-cx-eco-erro):contains(Vai lançar):contains(1.500,00)" },
        { trigger: "#gz-cx-valor", run: "press Enter" },
        { trigger: ".o_gz_caixa:not(:has(.gz-cx-janela)) .gz-cx-linha:contains(troco devolvido pelo banco)" },
        { trigger: ".o_gz_caixa .gz-cx-botao.btn-danger", run: "click" },
        { trigger: ".gz-cx-janela #gz-cx-valor", run: "press Escape" },
        { trigger: ".o_gz_caixa:not(:has(.gz-cx-janela))" },
    ],
});
