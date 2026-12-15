/** @odoo-module **/

/**
 * Preferências de tamanho: leitura em memória, gravação no banco.
 *
 * SUBSTITUI O `localStorage` do módulo de origem. A preferência
 * guardada no navegador sumia ao trocar de máquina, usar outro
 * navegador ou limpar o cache — e numa operação com cinco unidades e
 * gente que atende em mais de uma, isso acontecia toda semana.
 *
 * DUAS CAMADAS, de propósito:
 *
 * 1. `session_info` traz os valores no CARREGAMENTO da página. Ler do
 *    banco a cada montagem de formulário seria uma chamada RPC por
 *    tela aberta — a alça de arrasto precisa responder na hora, e
 *    esperar rede para saber a largura inicial produziria um salto
 *    visível.
 *
 * 2. A gravação é DEBOUNCED e assíncrona. Arrastar uma alça dispara
 *    dezenas de eventos por segundo; gravar cada um afogaria o
 *    servidor. Meio segundo depois do último movimento, uma chamada só.
 *
 * Falha de gravação NÃO reverte a tela: o tamanho continua o que o
 * usuário escolheu, e a próxima tentativa persiste. Perder a
 * preferência é irritante; a tela pular de volta no meio do arrasto
 * seria pior.
 */

import { rpc } from "@web/core/network/rpc";
import { session } from "@web/session";

// Espelho local do que está no banco. Preenchido do `session_info` e
// mantido em dia pelas gravações desta mesma aba.
const memoria = {
    gz_chatter_extra: null,
    gz_form_extra: null,
    gz_row_padding: null,
    gz_x2many_alturas: null,
};

const pendentes = {};
let temporizador = null;

/** Lê a preferência. Devolve `padrao` se nunca foi definida. */
export function lerPreferencia(campo, padrao = 0) {
    if (memoria[campo] !== null && memoria[campo] !== undefined) {
        return memoria[campo];
    }
    const doServidor = session[campo];
    if (doServidor !== undefined && doServidor !== null) {
        memoria[campo] = doServidor;
        return doServidor;
    }
    return padrao;
}

/**
 * Grava a preferência. Atualiza a memória na hora e o banco depois.
 *
 * O retorno é imediato: quem chama não espera o servidor.
 */
export function gravarPreferencia(campo, valor) {
    // Texto passa direto; número é arredondado. O campo de alturas
    // guarda JSON, e `Math.round` de uma string devolveria NaN.
    const valorFinal = typeof valor === "string"
        ? valor
        : Math.round(Number(valor) || 0);
    memoria[campo] = valorFinal;
    pendentes[campo] = valorFinal;

    if (temporizador) {
        clearTimeout(temporizador);
    }
    temporizador = setTimeout(async () => {
        const lote = { ...pendentes };
        for (const chave of Object.keys(pendentes)) {
            delete pendentes[chave];
        }
        temporizador = null;
        try {
            await rpc("/web/dataset/call_kw", {
                model: "res.users",
                method: "write",
                args: [[session.uid], lote],
                kwargs: {},
            });
        } catch (erro) {
            // Silencioso de propósito: a tela já está do tamanho certo,
            // e um diálogo de erro no meio de um arrasto interromperia
            // o trabalho por algo que a próxima gravação resolve.
            console.warn("GZ Interface: preferência não gravada", erro);
        }
    }, 500);
}


/**
 * Alturas das listas embutidas, POR MODELO E CAMPO.
 *
 * "Itens de diário" numa fatura de 127 linhas quer altura diferente de
 * "Linhas do pedido" numa venda de três. Uniformizar tornaria o recurso
 * inútil justamente onde ele serve.
 *
 * Guardado como JSON num campo de texto: são quatro ou cinco entradas
 * por usuário na prática, e criar um modelo com uma linha por
 * combinação seria peso sem retorno.
 */
export function lerAlturasX2many() {
    if (memoria.gz_x2many_alturas !== null
            && memoria.gz_x2many_alturas !== undefined) {
        return memoria.gz_x2many_alturas;
    }
    let valor = {};
    try {
        valor = JSON.parse(session.gz_x2many_alturas || "{}");
    } catch (erro) {
        // JSON corrompido não pode derrubar a tela: volta ao padrão e
        // a próxima gravação conserta.
        console.warn("GZ Interface: alturas x2many ilegíveis", erro);
        valor = {};
    }
    memoria.gz_x2many_alturas = valor;
    return valor;
}

export function gravarAlturaX2many(chave, altura) {
    const todas = lerAlturasX2many();
    todas[chave] = Math.round(Number(altura) || 0);
    memoria.gz_x2many_alturas = todas;
    gravarPreferencia("gz_x2many_alturas", JSON.stringify(todas));
}
