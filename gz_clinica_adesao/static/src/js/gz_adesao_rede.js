/* GZ Autoatendimento — a conversa com o servidor quando a resposta NÃO é dele (2611f, 05/11/2026).
 *
 * Caso real (AUT/2026/00323): o "Continuar" da tela dos dependentes nem chegou ao VPS (nada no
 * nginx nem no Odoo); a rede da pessoa (Wi-Fi de empresa, filtro, portal de login) devolveu uma
 * página HTML, o `r.json()` quebrou e a página mostrou "Unexpected token '<', "<!DOCTYPE "... is
 * not valid JSON". O mesmo vale para a internet que cai no meio ("Failed to fetch") e para a
 * página de erro do proxy (502/504).
 *
 * Aqui: só é resposta do servidor o que vem como JSON; o resto vira a frase que a pessoa entende,
 * dizendo que nada se perdeu (o que ela preencheu já está salvo no pedido, etapa a etapa).
 */
export const FRASE_SEM_SERVIDOR =
    "Não conseguimos falar com o servidor agora. Confira a sua internet (num Wi-Fi de empresa " +
    "ou de hotel, tente pelos dados móveis do celular) e toque de novo: o que você já preencheu " +
    "não se perdeu.";

function semServidor() {
    return new Error(FRASE_SEM_SERVIDOR);
}

/** O corpo JSON-RPC da resposta, ou a frase clara quando a resposta não é do servidor. */
export function lerResposta(resposta) {
    var tipo = (resposta && resposta.headers && resposta.headers.get("Content-Type")) || "";
    if (tipo.toLowerCase().indexOf("json") === -1) {
        return Promise.reject(semServidor());
    }
    return resposta.json().catch(function () { throw semServidor(); });
}

/** POST JSON-RPC em `url`: o `result`, ou um Error com a mensagem para a pessoa. */
export function chamarServidor(url, params, buscar) {
    buscar = buscar || window.fetch.bind(window);
    return buscar(url, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({jsonrpc: "2.0", method: "call", params: params || {}})})
        .catch(function () { throw semServidor(); })
        .then(lerResposta)
        .then(function (r) {
            if (r.error) { throw new Error((r.error.data && r.error.data.message) || "Erro no servidor."); }
            return r.result;
        });
}
