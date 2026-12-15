# -*- coding: utf-8 -*-
"""2611f (05/11/2026): a página do autoatendimento quando a resposta NÃO é do servidor.

Caso real (AUT/2026/00323, Jean): o "Continuar" da tela dos dependentes não chegou ao VPS (nem o
nginx nem o Odoo registraram); a rede dele devolveu uma página HTML e a página mostrou
"Unexpected token '<', "<!DOCTYPE "... is not valid JSON". Agora (`gz_adesao_rede.js`, usado pelo
`chamar` de `gz_adesao.js`):

* resposta que não é JSON (HTML da rede, página de erro do proxy) e internet caída viram a frase
  clara, dizendo que nada se perdeu;
* a resposta do servidor segue igual: o `result`, ou a mensagem do erro.

Vermelho contra `19.0.5.33.0`: o módulo `@gz_clinica_adesao/js/gz_adesao_rede` não existia e o
`chamar` fazia `r.json()` em qualquer resposta."""
import pathlib

from odoo.tests import HttpCase, tagged

JS = pathlib.Path(__file__).parents[1] / "static" / "src" / "js" / "gz_adesao.js"

CODIGO = """
(async () => {
    const rede = odoo.loader.modules.get("@gz_clinica_adesao/js/gz_adesao_rede");
    const falha = (m) => { console.error("FALHOU: " + m); };
    const erroDe = async (p) => { try { await p; return null; } catch (e) { return e.message; } };
    const html = () => Promise.resolve(new Response(
        "<!DOCTYPE html><html><body>Acesso bloqueado</body></html>",
        {status: 200, headers: {"Content-Type": "text/html; charset=utf-8"}}));
    const caiu = () => Promise.reject(new TypeError("Failed to fetch"));
    const proxy = () => Promise.resolve(new Response("<html>502 Bad Gateway</html>",
        {status: 502, headers: {"Content-Type": "text/html"}}));
    const jsonQuebrado = () => Promise.resolve(new Response("{quebrado",
        {status: 200, headers: {"Content-Type": "application/json"}}));
    for (const [nome, buscar] of [["html", html], ["caiu", caiu], ["proxy", proxy],
                                  ["json quebrado", jsonQuebrado]]) {
        const msg = await erroDe(rede.chamarServidor("/adesao/api/enviar", {}, buscar));
        if (msg !== rede.FRASE_SEM_SERVIDOR) { return falha(nome + ": " + msg); }
    }
    const erro = () => Promise.resolve(new Response(JSON.stringify(
        {jsonrpc: "2.0", error: {data: {message: "Informe o CPF de Karla."}}}),
        {headers: {"Content-Type": "application/json"}}));
    if (await erroDe(rede.chamarServidor("/x", {}, erro)) !== "Informe o CPF de Karla.") {
        return falha("o erro do servidor mudou");
    }
    // a rota de verdade, pelo fetch do navegador
    const r = await rede.chamarServidor("/adesao/api/opcoes", {pagina: "/adesao"});
    if (!r || typeof r !== "object") { return falha("a rota de verdade não respondeu"); }
    console.log("test successful");
})();
"""


@tagged("post_install", "-at_install", "gz_adesao", "gz_up_2611f")
class Test2611fRespostaHtml(HttpCase):

    def test_resposta_que_nao_e_do_servidor_vira_frase_clara(self):
        self.browser_js("/adesao", CODIGO,
                        ready="odoo.loader.modules.has('@gz_clinica_adesao/js/gz_adesao_rede')",
                        timeout=240)   # banco novo: o 1º acesso monta o bundle do site

    def test_a_pagina_usa_a_conversa_nova(self):
        fonte = JS.read_text()
        self.assertIn('from "@gz_clinica_adesao/js/gz_adesao_rede"', fonte)
        self.assertNotIn("r.json()", fonte, "nenhuma chamada lê JSON sem conferir a resposta")
