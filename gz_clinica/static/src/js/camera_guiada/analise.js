/** @odoo-module **/
/**
 * Câmera guiada — geometria das molduras e checagens da imagem SEM IA (2010c, FK1).
 *
 * JS puro: nada do Odoo, nada de fora. Tudo no aparelho. Os limites são constantes nomeadas com
 * o porquê; nenhuma tela de configuração. Testado em `static/tests/camera_guiada.test.js`.
 *
 * - **Molduras** (`molduraDoModo`): oval do rosto, retângulo do documento (formato ID-1 da CNH/CIN)
 *   e retângulo em pé da fatura (A4), centralizados no quadro do vídeo.
 * - **Recorte gravado** (`recorteDoModo`): rosto = quadrado central de 1080 px; documento e fatura
 *   = a moldura (com uma folga), de 1600 a 2048 px no lado maior. Nunca espelhado.
 * - **Checagens** (`avaliarDocumento`): luz pelo histograma (média da luminância), reflexo pela
 *   área estourada, nitidez pela variância do Laplaciano e "dentro da moldura" por detecção simples
 *   de bordas nas quatro linhas da moldura (`bordasNaMoldura`).
 * - **Verde por 1 s** (`RelogioVerde`): a captura automática só dispara depois de tudo verde,
 *   seguido, por `VERDE_MS`.
 */

// ── Modos ────────────────────────────────────────────────────────────────────

export const MODOS = ["rosto", "documento", "fatura"];

/** O modo pedido, ou "rosto" (o padrão da ação) quando vier vazio ou desconhecido. */
export function modoValido(modo) {
    return MODOS.includes(modo) ? modo : "rosto";
}

/** A prévia ao vivo só é espelhada no rosto (como um espelho); documento e fatura, nunca. */
export function espelharPrevia(modo) {
    return modo === "rosto";
}

// ── O que é gravado ──────────────────────────────────────────────────────────

/** Lado do quadrado gravado no modo rosto (px): o da foto do cadastro desde a FJ2. */
export const LADO_ROSTO_PX = 1080;
/**
 * Lado maior do recorte de documento/fatura (px). Mínimo de 1600: abaixo disso o texto miúdo do
 * documento (números do RG, data de validade) fica ilegível na conferência. Máximo de 2048: acima,
 * o arquivo passa de ~1 MB sem ganho de leitura, e o buffer de quadros pesa na memória do celular.
 * Fonte menor que o mínimo é ampliada pelo canvas (escala simples, sem "melhoria" por IA).
 */
export const LADO_DOC_MIN_PX = 1600;
export const LADO_DOC_MAX_PX = 2048;
/** Qualidade do JPEG. 0.92 ≈ 250 kB num retrato 1080×1080; ~700 kB num documento de 2048 px. */
export const QUALIDADE_JPEG = 0.92;

// ── Molduras ─────────────────────────────────────────────────────────────────

/** Largura/altura do oval do rosto (rosto humano ≈ 3:4). */
export const PROPORCAO_OVAL = 3 / 4;
/** Largura/altura do documento: ID-1 (85,6 × 54 mm), o formato da CNH e da CIN. */
export const PROPORCAO_DOCUMENTO = 85.6 / 54;
/** Largura/altura da fatura: A4 em pé (210 × 297 mm). */
export const PROPORCAO_FATURA = 210 / 297;
/**
 * Quanto do quadro a moldura ocupa no lado que limita. O oval com 72% da altura deixa ombros e
 * cabelo na foto; o documento com 86% obriga a aproximar (letra legível) sem encostar na borda;
 * a fatura com 90% usa quase tudo (página inteira, letra pequena).
 */
export const OCUPACAO_OVAL = 0.72;
export const OCUPACAO_DOCUMENTO = 0.86;
export const OCUPACAO_FATURA = 0.9;
/** Folga do recorte em volta da moldura (fração de cada lado): não corta a borda do documento. */
export const MARGEM_RECORTE = 0.03;

const PROPORCAO = { rosto: PROPORCAO_OVAL, documento: PROPORCAO_DOCUMENTO, fatura: PROPORCAO_FATURA };
const OCUPACAO = { rosto: OCUPACAO_OVAL, documento: OCUPACAO_DOCUMENTO, fatura: OCUPACAO_FATURA };

/**
 * A moldura do modo, centralizada num quadro `largura`×`altura` (px do vídeo).
 * @returns {{forma: "oval"|"retangulo", x: number, y: number, w: number, h: number}}
 */
export function molduraDoModo(modo, largura, altura) {
    const m = modoValido(modo);
    const razao = PROPORCAO[m];
    const ocupa = OCUPACAO[m];
    // o maior retângulo de proporção `razao` que cabe em `ocupa` do quadro
    let w = largura * ocupa;
    let h = w / razao;
    if (h > altura * ocupa) {
        h = altura * ocupa;
        w = h * razao;
    }
    return {
        forma: m === "rosto" ? "oval" : "retangulo",
        x: (largura - w) / 2,
        y: (altura - h) / 2,
        w,
        h,
    };
}

/** O lado maior de saída do documento/fatura: o da fonte, entre o mínimo e o máximo. */
export function ladoDeSaida(ladoMaiorFonte) {
    return Math.round(Math.min(LADO_DOC_MAX_PX, Math.max(LADO_DOC_MIN_PX, ladoMaiorFonte)));
}

/**
 * O pedaço da fonte que é gravado e o tamanho do arquivo.
 * Rosto: o quadrado central (o oval fica no centro dele), 1080×1080. Documento/fatura: a moldura
 * com `MARGEM_RECORTE`, sem sair do quadro, com o lado maior entre 1600 e 2048 px.
 * @returns {{sx: number, sy: number, sw: number, sh: number, saidaW: number, saidaH: number}}
 */
export function recorteDoModo(modo, largura, altura) {
    const m = modoValido(modo);
    if (m === "rosto") {
        const lado = Math.min(largura, altura);
        return {
            sx: (largura - lado) / 2,
            sy: (altura - lado) / 2,
            sw: lado,
            sh: lado,
            saidaW: LADO_ROSTO_PX,
            saidaH: LADO_ROSTO_PX,
        };
    }
    const mol = molduraDoModo(m, largura, altura);
    const mx = mol.w * MARGEM_RECORTE;
    const my = mol.h * MARGEM_RECORTE;
    const sx = Math.max(0, mol.x - mx);
    const sy = Math.max(0, mol.y - my);
    const sw = Math.min(largura, mol.x + mol.w + mx) - sx;
    const sh = Math.min(altura, mol.y + mol.h + my) - sy;
    const maior = ladoDeSaida(Math.max(sw, sh));
    const saidaW = sw >= sh ? maior : Math.round((maior * sw) / sh);
    const saidaH = sw >= sh ? Math.round((maior * sh) / sw) : maior;
    return { sx, sy, sw, sh, saidaW, saidaH };
}

/**
 * A região da FOTO (`ImageCapture.takePhoto`) que corresponde ao quadro do VÍDEO. A câmera entrega
 * o vídeo recortado do centro do sensor; quando a foto tem outra proporção (4:3 contra 16:9),
 * recorta-se o centro da foto na proporção do vídeo, e a moldura cai no mesmo lugar.
 * Foto em pé com vídeo deitado (ou o contrário): null — a foto não serve, fica o quadro do vídeo.
 */
export function regiaoDoVideoNaFoto(fotoW, fotoH, videoW, videoH) {
    if (!fotoW || !fotoH || !videoW || !videoH) {
        return null;
    }
    if ((fotoW > fotoH) !== (videoW > videoH) && fotoW !== fotoH && videoW !== videoH) {
        return null;
    }
    const razaoVideo = videoW / videoH;
    let sw = fotoW;
    let sh = fotoW / razaoVideo;
    if (sh > fotoH) {
        sh = fotoH;
        sw = fotoH * razaoVideo;
    }
    return { sx: (fotoW - sw) / 2, sy: (fotoH - sh) / 2, sw, sh };
}

/**
 * O recorte do modo dentro da foto em resolução cheia (`regiaoDoVideoNaFoto` + `recorteDoModo`
 * sobre essa região). Null quando a foto não corresponde ao vídeo.
 */
export function recorteNaFoto(modo, fotoW, fotoH, videoW, videoH) {
    const regiao = regiaoDoVideoNaFoto(fotoW, fotoH, videoW, videoH);
    if (!regiao) {
        return null;
    }
    const r = recorteDoModo(modo, regiao.sw, regiao.sh);
    return { ...r, sx: regiao.sx + r.sx, sy: regiao.sy + r.sy };
}

// ── Canvas ───────────────────────────────────────────────────────────────────

/** Um canvas novo (fora da página). */
export function criarCanvas(largura, altura) {
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(largura));
    canvas.height = Math.max(1, Math.round(altura));
    return canvas;
}

/**
 * Desenha `recorte` de `fonte` em `destino` (`saidaW`×`saidaH`), SEM espelho, nunca: o arquivo é
 * o que a câmera vê. O espelho da prévia do rosto é só CSS no vídeo.
 * @returns {HTMLCanvasElement} o próprio destino
 */
export function desenharRecorte(destino, fonte, recorte) {
    destino.width = recorte.saidaW;
    destino.height = recorte.saidaH;
    const ctx = destino.getContext("2d");
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, recorte.saidaW, recorte.saidaH);
    ctx.drawImage(fonte, recorte.sx, recorte.sy, recorte.sw, recorte.sh, 0, 0, recorte.saidaW,
        recorte.saidaH);
    return destino;
}

/**
 * O recorte quadrado central (FJ2) — `desenharRecorte` com o recorte do rosto, no `lado` pedido.
 * Mantido para o "Enviar arquivo" do rosto e para quem já usava.
 */
export function desenharSemEspelho(destino, fonte, largura, altura, lado = LADO_ROSTO_PX) {
    const r = recorteDoModo("rosto", largura, altura);
    return desenharRecorte(destino, fonte, { ...r, saidaW: lado, saidaH: lado });
}

// ── Luminância, nitidez, luz e reflexo ───────────────────────────────────────

/** Luminância (0–255) de pixels RGBA, um valor por pixel. */
export function luminancia(dados, largura, altura) {
    const cinza = new Float32Array(largura * altura);
    for (let i = 0, p = 0; i < cinza.length; i++, p += 4) {
        cinza[i] = 0.299 * dados[p] + 0.587 * dados[p + 1] + 0.114 * dados[p + 2];
    }
    return cinza;
}

/**
 * Nitidez de uma imagem em tons de cinza: variância do Laplaciano (4 vizinhos). Quadro borrado →
 * bordas suaves → variância baixa.
 */
export function nitidezDoCinza(cinza, largura, altura) {
    if (largura < 3 || altura < 3) {
        return 0;
    }
    let soma = 0;
    let somaQuadrados = 0;
    let n = 0;
    for (let y = 1; y < altura - 1; y++) {
        for (let x = 1; x < largura - 1; x++) {
            const i = y * largura + x;
            const lap = cinza[i - 1] + cinza[i + 1] + cinza[i - largura] + cinza[i + largura]
                - 4 * cinza[i];
            soma += lap;
            somaQuadrados += lap * lap;
            n++;
        }
    }
    const media = soma / n;
    return somaQuadrados / n - media * media;
}

/** Nitidez de pixels RGBA (FJ2): `nitidezDoCinza` da luminância. */
export function nitidezDe(dados, largura, altura) {
    if (largura < 3 || altura < 3) {
        return 0;
    }
    return nitidezDoCinza(luminancia(dados, largura, altura), largura, altura);
}

/**
 * Lado da cópia reduzida em que a nitidez de um QUADRO do buffer é medida (px): pequena o
 * bastante para medir 8 quadros em poucos milissegundos, grande o bastante para o borrado de mão
 * aparecer. Serve para comparar quadros entre si.
 */
export const NITIDEZ_LADO = 128;

/** Nitidez de um canvas/imagem/vídeo, medida numa cópia `NITIDEZ_LADO`×`NITIDEZ_LADO`. */
export function nitidezDaFonte(fonte, largura, altura, opcoes = {}) {
    const lado = NITIDEZ_LADO;
    const canvas = (opcoes.criarCanvas || criarCanvas)(lado, lado);
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(fonte, 0, 0, largura, altura, 0, 0, lado, lado);
    return nitidezDe(ctx.getImageData(0, 0, lado, lado).data, lado, lado);
}

/** O candidato mais nítido (`{nitidez}`); no empate, o primeiro. Vazio → null. */
export function maisNitido(candidatos) {
    let melhor = null;
    for (const candidato of candidatos) {
        if (candidato && (melhor === null || candidato.nitidez > melhor.nitidez)) {
            melhor = candidato;
        }
    }
    return melhor;
}

/** Luminância a partir da qual o pixel conta como estourado (branco sem detalhe). */
export const ESTOURADO = 250;

/** Uma região inteira dentro do quadro (`x`, `y`, `w`, `h` arredondados e limitados). */
export function regiaoNoQuadro(regiao, largura, altura) {
    const r = regiao || { x: 0, y: 0, w: largura, h: altura };
    const x0 = Math.max(0, Math.floor(r.x));
    const y0 = Math.max(0, Math.floor(r.y));
    const x1 = Math.min(largura, Math.ceil(r.x + r.w));
    const y1 = Math.min(altura, Math.ceil(r.y + r.h));
    return { x: x0, y: y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0) };
}

/**
 * Luz de uma região (histograma resumido): a média da luminância e a fração de pixels estourados
 * (≥ `ESTOURADO`). Região vazia → média 0.
 * @returns {{media: number, estourados: number}}
 */
export function luzDe(cinza, largura, altura, regiao) {
    const r = regiaoNoQuadro(regiao, largura, altura);
    let soma = 0;
    let estourados = 0;
    const n = r.w * r.h;
    if (!n) {
        return { media: 0, estourados: 0 };
    }
    for (let y = r.y; y < r.y + r.h; y++) {
        for (let x = r.x; x < r.x + r.w; x++) {
            const v = cinza[y * largura + x];
            soma += v;
            if (v >= ESTOURADO) {
                estourados++;
            }
        }
    }
    return { media: soma / n, estourados: estourados / n };
}

// ── Bordas: o documento está na moldura? ─────────────────────────────────────

/**
 * Largura da faixa procurada em volta de cada linha da moldura, em fração do lado menor da
 * moldura: o documento até ~16% maior ou menor que a moldura ainda tem a borda achada (e a
 * mensagem diz "aproxime"/"afaste"); fora disso, "encaixe o documento".
 */
export const BANDA_BORDA = 0.16;
/**
 * Diferença mínima de luminância (0–255) entre os dois lados de um pixel para contar como borda.
 * O documento contra a mesa dá 60–200; o ruído de uma webcam fica abaixo de ~15.
 */
export const LIMIAR_BORDA = 28;
/**
 * Entre as bordas fortes da faixa, a mais de fora que tenha pelo menos esta fração da mais forte:
 * a borda do documento (e não o texto impresso perto dela, nem a textura da mesa).
 */
export const BORDA_RELATIVA = 0.5;
/** Fração da linha em que a borda tem de aparecer para o lado contar (o dedo segurando cobre um pedaço). */
export const COBERTURA_MIN = 0.55;
/** Quantos dos 4 lados precisam aparecer (um pode estar sob a mão). */
export const LADOS_MIN = 3;
/**
 * Quanto a borda achada pode estar fora da linha da moldura (fração da faixa) e o documento
 * ainda contar como "dentro": documento ~7% maior ou menor que a moldura passa.
 */
export const TOLERANCIA_BORDA = 0.45;
/**
 * Na fatura a tolerância é maior (~10%): o que importa é a página inteira caber, e uma folha A4
 * raramente fica exatamente do tamanho da moldura.
 */
export const TOLERANCIA_FATURA = 0.65;

function mediana(valores) {
    const v = [...valores].sort((a, b) => a - b);
    const meio = Math.floor(v.length / 2);
    return v.length % 2 ? v[meio] : (v[meio - 1] + v[meio]) / 2;
}

/**
 * Procura a borda ao longo de um lado da moldura. Para cada posição da linha (amostra a cada 2 px,
 * nos 70% do meio — os cantos arredondados do documento ficam de fora), varre a faixa de fora
 * para dentro e fica com a borda mais de fora entre as fortes.
 * @returns {{lado: string, cobertura: number, deslocamento: number}} deslocamento em fração da
 *   faixa: < 0 = a borda está FORA da moldura (documento maior), > 0 = DENTRO (menor)
 */
export function perfilDoLado(cinza, largura, altura, moldura, lado, banda) {
    const vertical = lado === "esquerda" || lado === "direita";
    const inicio = vertical ? moldura.y + moldura.h * 0.15 : moldura.x + moldura.w * 0.15;
    const fim = vertical ? moldura.y + moldura.h * 0.85 : moldura.x + moldura.w * 0.85;
    const linha = {
        esquerda: moldura.x,
        direita: moldura.x + moldura.w,
        topo: moldura.y,
        base: moldura.y + moldura.h,
    }[lado];
    // de fora para dentro: esquerda e topo crescem; direita e base diminuem
    const sentido = lado === "esquerda" || lado === "topo" ? 1 : -1;
    const achados = [];
    let total = 0;
    const forcas = new Float32Array(2 * banda + 1);
    for (let t = Math.round(inicio); t <= fim; t += 2) {
        if (t < 1 || t >= (vertical ? altura - 1 : largura - 1)) {
            continue;
        }
        total++;
        let maior = 0;
        for (let k = -banda; k <= banda; k++) {
            const p = Math.round(linha + sentido * k);
            let g = 0;
            if (vertical && p >= 1 && p < largura - 1) {
                // diferença horizontal, média de 3 linhas (menos ruído)
                for (let d = -1; d <= 1; d++) {
                    const i = (t + d) * largura + p;
                    g += cinza[i + 1] - cinza[i - 1];
                }
            } else if (!vertical && p >= 1 && p < altura - 1) {
                for (let d = -1; d <= 1; d++) {
                    const i = p * largura + t + d;
                    g += cinza[i + largura] - cinza[i - largura];
                }
            }
            g = Math.abs(g) / 3;
            forcas[k + banda] = g;
            if (g > maior) {
                maior = g;
            }
        }
        if (maior < LIMIAR_BORDA) {
            continue;
        }
        const minimo = Math.max(LIMIAR_BORDA, maior * BORDA_RELATIVA);
        for (let k = -banda; k <= banda; k++) {
            if (forcas[k + banda] >= minimo) {
                achados.push(k / banda);
                break;
            }
        }
    }
    return {
        lado,
        cobertura: total ? achados.length / total : 0,
        deslocamento: achados.length ? mediana(achados) : 0,
    };
}

/**
 * O documento (ou a página) está na moldura? Detecção simples de bordas nas quatro linhas.
 * @param {Float32Array} cinza luminância do quadro de análise
 * @param {{x,y,w,h}} moldura em px do quadro de análise
 * @returns {{situacao: "dentro"|"aproxime"|"afaste"|"fora", lados: object[]}}
 */
export function bordasNaMoldura(cinza, largura, altura, moldura, opcoes = {}) {
    const tolerancia = opcoes.tolerancia ?? TOLERANCIA_BORDA;
    const banda = Math.max(3, Math.round(BANDA_BORDA * Math.min(moldura.w, moldura.h)));
    const lados = ["esquerda", "direita", "topo", "base"].map((lado) =>
        perfilDoLado(cinza, largura, altura, moldura, lado, banda)
    );
    const achados = lados.filter((l) => l.cobertura >= COBERTURA_MIN);
    if (achados.length < LADOS_MIN) {
        return { situacao: "fora", lados };
    }
    const desalinhados = achados.filter((l) => Math.abs(l.deslocamento) > tolerancia);
    if (!desalinhados.length) {
        return { situacao: "dentro", lados };
    }
    // todos os lados que passaram da tolerância para o mesmo lado: o documento só está menor
    // (bordas por dentro) ou maior (por fora); para lados diferentes, está torto ou deslocado
    if (desalinhados.every((l) => l.deslocamento > 0)) {
        return { situacao: "aproxime", lados };
    }
    if (desalinhados.every((l) => l.deslocamento < 0)) {
        return { situacao: "afaste", lados };
    }
    return { situacao: "fora", lados };
}

// ── Avaliação do documento e da fatura ───────────────────────────────────────

/**
 * Média de luminância abaixo da qual o quadro inteiro está escuro demais (lente tapada, sala
 * apagada): "mais luz" antes de qualquer outra coisa.
 */
export const LUZ_MUITO_ESCURA = 35;
/**
 * Média de luminância mínima na moldura (documento/fatura) ou no rosto: abaixo disso a câmera
 * aumenta o ganho, a imagem fica granulada e o texto some. O papel branco bem iluminado fica em
 * 150–220; o rosto, em 90–180.
 */
export const LUZ_MIN = 70;
/**
 * Fração da moldura estourada (≥ `ESTOURADO`) a partir da qual há reflexo forte: o brilho do
 * plástico da CNH/RG cobre dados. Só no documento — a fatura é papel branco e pode ter áreas claras.
 */
export const REFLEXO_MAX = 0.04;
/**
 * Lado maior da cópia do recorte onde a nitidez do documento é medida (px): o texto do documento
 * ainda tem traço nessa escala, e o borrado de mão (ou do foco de webcam perto demais) derruba a
 * variância do Laplaciano para menos de um terço.
 */
export const NITIDEZ_DOC_LADO = 480;
/**
 * Variância do Laplaciano mínima na cópia de `NITIDEZ_DOC_LADO` px: documento com texto nítido
 * fica muito acima (centenas a milhares); tremido/fora de foco, abaixo.
 */
export const NITIDEZ_MIN_DOC = 120;
/** Na fatura (texto mais miúdo e mais espaço em branco) o limite é menor. */
export const NITIDEZ_MIN_FATURA = 80;

/**
 * As checagens do documento/fatura, na ordem em que a pessoa deve corrigir: luz, moldura,
 * nitidez, reflexo.
 * @param {{cinza: Float32Array, largura: number, altura: number, moldura: {x,y,w,h},
 *          nitidez: number, modo: string}} p
 * @returns {{chave: string, verde: boolean, medidas: object}}
 */
export function avaliarDocumento(p) {
    const modo = p.modo === "fatura" ? "fatura" : "documento";
    const geral = luzDe(p.cinza, p.largura, p.altura);
    const medidas = { luzGeral: geral.media, nitidez: p.nitidez };
    if (geral.media < LUZ_MUITO_ESCURA) {
        return { chave: "mais_luz", verde: false, medidas };
    }
    const bordas = bordasNaMoldura(p.cinza, p.largura, p.altura, p.moldura, {
        tolerancia: modo === "fatura" ? TOLERANCIA_FATURA : TOLERANCIA_BORDA,
    });
    medidas.bordas = bordas.situacao;
    if (bordas.situacao === "fora") {
        return { chave: `encaixe_${modo}`, verde: false, medidas };
    }
    if (bordas.situacao === "aproxime") {
        return { chave: `aproxime_${modo}`, verde: false, medidas };
    }
    if (bordas.situacao === "afaste") {
        return { chave: `afaste_${modo}`, verde: false, medidas };
    }
    const luz = luzDe(p.cinza, p.largura, p.altura, p.moldura);
    medidas.luz = luz.media;
    medidas.estourados = luz.estourados;
    if (luz.media < LUZ_MIN) {
        return { chave: "mais_luz", verde: false, medidas };
    }
    const minimo = modo === "fatura" ? NITIDEZ_MIN_FATURA : NITIDEZ_MIN_DOC;
    if (p.nitidez < minimo) {
        return { chave: "segure_firme", verde: false, medidas };
    }
    if (modo === "documento" && luz.estourados > REFLEXO_MAX) {
        return { chave: "reflexo", verde: false, medidas };
    }
    return { chave: "pronto", verde: true, medidas };
}

// ── Verde por 1 s ────────────────────────────────────────────────────────────

/**
 * Tempo com tudo verde, seguido, para a captura automática (ms): ~1 s dá tempo de a pessoa ver o
 * verde e não tirar a foto no meio de um movimento, sem parecer que travou.
 */
export const VERDE_MS = 1000;

/**
 * Conta há quanto tempo está tudo verde. `atualizar(verde, agora)` devolve true quando o verde
 * dura `duracao` ms sem interrupção; qualquer vermelho zera.
 */
export class RelogioVerde {
    constructor(duracao = VERDE_MS) {
        this.duracao = duracao;
        this.desde = null;
    }

    atualizar(verde, agora) {
        if (!verde) {
            this.desde = null;
            return false;
        }
        if (this.desde === null) {
            this.desde = agora;
        }
        return agora - this.desde >= this.duracao;
    }

    /** Fração (0–1) do tempo verde já cumprido. */
    progresso(agora) {
        if (this.desde === null) {
            return 0;
        }
        return Math.min(1, (agora - this.desde) / this.duracao);
    }

    zerar() {
        this.desde = null;
    }
}
