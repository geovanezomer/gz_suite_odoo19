/**
 * Câmera simulada para os testes da câmera guiada (2010c, FK1): o Chrome dos testes não tem
 * câmera, então o vídeo vem de um `canvas.captureStream()` que desenha a cena pedida, e o
 * `navigator.mediaDevices` é trocado por um que lista duas câmeras.
 *
 * Usado pelos testes Hoot (`web.assets_unit_tests`) e pelo tour (`web.assets_tests`).
 */
import { molduraDoModo } from "@gz_clinica/js/camera_guiada/analise";

/** Gerador pseudoaleatório fixo (a mesma "textura" sempre). */
function sorteio(semente) {
    let s = semente >>> 0;
    return () => {
        s = (s * 1664525 + 1013904223) >>> 0;
        return s / 4294967296;
    };
}

/** Mesa de madeira escura com textura fraca (ruído de câmera incluído). */
function desenharMesa(ctx, largura, altura) {
    ctx.fillStyle = "#4a3a2c";
    ctx.fillRect(0, 0, largura, altura);
    const r = sorteio(7);
    for (let i = 0; i < 1400; i++) {
        const tom = 60 + Math.floor(r() * 24);
        ctx.fillStyle = `rgb(${tom + 14},${tom},${tom - 14})`;
        ctx.fillRect(r() * largura, r() * altura, 2 + r() * 10, 1 + r() * 2);
    }
}

/**
 * Um documento (ou a conta) na posição da moldura do modo, `escala` vezes o tamanho dela: fundo
 * claro, faixa vermelha à esquerda e azul à direita (mostram espelho) e linhas de "texto" nítidas.
 */
function desenharDocumento(ctx, largura, altura, modo, escala, reflexo) {
    const m = molduraDoModo(modo, largura, altura);
    const w = m.w * escala;
    const h = m.h * escala;
    const x = m.x + (m.w - w) / 2;
    const y = m.y + (m.h - h) / 2;
    ctx.fillStyle = "#e9e4d6";
    ctx.fillRect(x, y, w, h);
    ctx.fillStyle = "#d01818";
    ctx.fillRect(x + w * 0.06, y + h * 0.14, w * 0.18, h * 0.5);
    ctx.fillStyle = "#1830d0";
    ctx.fillRect(x + w * 0.76, y + h * 0.14, w * 0.18, h * 0.5);
    ctx.fillStyle = "#1a1a1a";
    const linhas = modo === "fatura" ? 22 : 6;
    for (let i = 0; i < linhas; i++) {
        const ly = y + h * (0.12 + (0.76 * i) / linhas);
        for (let j = 0; j < 9; j++) {
            ctx.fillRect(x + w * (0.3 + j * 0.05), ly, w * 0.035, Math.max(2, h * 0.012));
        }
    }
    if (reflexo) {
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(x + w * 0.3, y + h * 0.1, w * 0.4, h * 0.45);
    }
}

/** Um "rosto" no oval: cor de pele, olhos e boca; vermelho à esquerda e azul à direita. */
function desenharRosto(ctx, largura, altura) {
    ctx.fillStyle = "#8aa0b4";
    ctx.fillRect(0, 0, largura, altura);
    const lado = Math.min(largura, altura);
    const x0 = (largura - lado) / 2;
    ctx.fillStyle = "#d01818";
    ctx.fillRect(x0 + lado * 0.03, altura * 0.1, lado * 0.12, altura * 0.8);
    ctx.fillStyle = "#1830d0";
    ctx.fillRect(x0 + lado * 0.85, altura * 0.1, lado * 0.12, altura * 0.8);
    const m = molduraDoModo("rosto", largura, altura);
    ctx.fillStyle = "#e0b393";
    ctx.beginPath();
    ctx.ellipse(m.x + m.w / 2, m.y + m.h / 2, m.w * 0.4, m.h * 0.42, 0, 0, 2 * Math.PI);
    ctx.fill();
    ctx.fillStyle = "#2b1d14";
    ctx.fillRect(m.x + m.w * 0.3, m.y + m.h * 0.4, m.w * 0.12, m.h * 0.04);
    ctx.fillRect(m.x + m.w * 0.58, m.y + m.h * 0.4, m.w * 0.12, m.h * 0.04);
    ctx.fillRect(m.x + m.w * 0.4, m.y + m.h * 0.7, m.w * 0.2, m.h * 0.03);
}

/**
 * A cena que a câmera simulada filma. `desenhar(tipo, opcoes)`: "rosto", "documento",
 * "documento_borrado", "fatura", "vazio" (mesa sem documento), "escuro".
 */
export function criarCena(largura = 1280, altura = 720) {
    const canvas = document.createElement("canvas");
    canvas.width = largura;
    canvas.height = altura;
    const ctx = canvas.getContext("2d");
    const cena = {
        canvas,
        largura,
        altura,
        tipo: "",
        desenhar(tipo, opcoes = {}) {
            cena.tipo = tipo;
            ctx.filter = "none";
            if (tipo === "escuro") {
                ctx.fillStyle = "#080808";
                ctx.fillRect(0, 0, largura, altura);
                return cena;
            }
            if (tipo === "rosto") {
                desenharRosto(ctx, largura, altura);
                return cena;
            }
            // documento / fatura: desenha num canvas à parte e, se for o borrado, aplica o desfoque
            const fonte = document.createElement("canvas");
            fonte.width = largura;
            fonte.height = altura;
            const f = fonte.getContext("2d");
            desenharMesa(f, largura, altura);
            if (tipo !== "vazio") {
                const modo = tipo === "fatura" ? "fatura" : "documento";
                desenharDocumento(f, largura, altura, modo, opcoes.escala || 1, opcoes.reflexo);
            }
            const raio = tipo === "documento_borrado" ? opcoes.raio || Math.round(largura / 160) : 0;
            ctx.filter = raio ? `blur(${raio}px)` : "none";
            ctx.drawImage(fonte, 0, 0);
            ctx.filter = "none";
            return cena;
        },
    };
    return cena;
}

/**
 * Os 478 pontos do Face Landmarker (normalizados 0–1) de um rosto no oval do quadro: `escala` do
 * tamanho certo (1 = 75% da altura do oval), deslocado por `dx`/`dy` (fração do oval) e com os
 * olhos abertos (EAR ≈ 0,3) ou fechados (≈ 0,05).
 */
export function pontosDoRosto(largura, altura, opcoes = {}) {
    const m = molduraDoModo("rosto", largura, altura);
    const escala = opcoes.escala ?? 1;
    const cx = m.x + m.w / 2 + (opcoes.dx || 0) * m.w;
    const cy = m.y + m.h / 2 + (opcoes.dy || 0) * m.h;
    const h = m.h * 0.75 * escala;
    const w = h * 0.72;
    const p = (x, y) => ({ x: x / largura, y: y / altura, z: 0 });
    const pontos = Array.from({ length: 478 }, () => p(cx, cy));
    pontos[10] = p(cx, cy - h / 2); // testa
    pontos[152] = p(cx, cy + h / 2); // queixo
    pontos[234] = p(cx - w / 2, cy); // lado
    pontos[454] = p(cx + w / 2, cy);
    const abertura = opcoes.olhosFechados ? 0.05 : 0.3;
    const olho = (centro, indices) => {
        const largo = w * 0.16;
        const alto = largo * abertura;
        const [p1, p2, p3, p4, p5, p6] = indices;
        pontos[p1] = p(centro - largo / 2, cy - h * 0.1);
        pontos[p4] = p(centro + largo / 2, cy - h * 0.1);
        pontos[p2] = p(centro - largo / 6, cy - h * 0.1 - alto / 2);
        pontos[p3] = p(centro + largo / 6, cy - h * 0.1 - alto / 2);
        pontos[p6] = p(centro - largo / 6, cy - h * 0.1 + alto / 2);
        pontos[p5] = p(centro + largo / 6, cy - h * 0.1 + alto / 2);
    };
    // OLHO_DIREITO (da pessoa) fica à esquerda na imagem
    olho(cx - w * 0.2, [33, 160, 158, 133, 153, 144]);
    olho(cx + w * 0.2, [362, 385, 387, 263, 373, 380]);
    return pontos;
}

/**
 * Um `navigator.mediaDevices` falso: `cameras` na lista; o vídeo é a `cena`. `pedidos` guarda as
 * restrições de cada `getUserMedia`; os ids em `sumir` recusam (câmera desligada).
 */
export function mediaDevicesSimulado(cena, opcoes = {}) {
    const cameras = opcoes.cameras || [
        { deviceId: "cam-a", label: "Webcam integrada" },
        { deviceId: "cam-b", label: "Câmera USB de documentos" },
    ];
    const sumir = opcoes.sumir || [];
    const pedidos = [];
    const streams = [];
    // o captureStream só manda quadro quando o canvas muda: um pixel no canto, sempre
    let alterna = false;
    const timer = setInterval(() => {
        const ctx = cena.canvas.getContext("2d");
        alterna = !alterna;
        ctx.fillStyle = alterna ? "#000001" : "#000000";
        ctx.fillRect(0, 0, 1, 1);
    }, 30);
    const mediaDevices = {
        async getUserMedia(restricoes) {
            pedidos.push(restricoes);
            const id = restricoes.video.deviceId && restricoes.video.deviceId.exact;
            if (id && sumir.includes(id)) {
                const erro = new Error("câmera não encontrada");
                erro.name = "OverconstrainedError";
                throw erro;
            }
            const stream = cena.canvas.captureStream(30);
            const faixa = stream.getVideoTracks()[0];
            const original = faixa.getSettings.bind(faixa);
            faixa.getSettings = () => ({ ...original(), deviceId: id || cameras[0].deviceId });
            streams.push(stream);
            return stream;
        },
        async enumerateDevices() {
            return cameras.map((c) => ({ kind: "videoinput", groupId: "", ...c }));
        },
    };
    return {
        mediaDevices,
        pedidos,
        parar() {
            clearInterval(timer);
            streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
        },
    };
}

/** Cor predominante de um pixel de uma fonte desenhável. */
export function corEm(fonte, x, y) {
    const canvas = document.createElement("canvas");
    canvas.width = fonte.width || fonte.naturalWidth;
    canvas.height = fonte.height || fonte.naturalHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(fonte, 0, 0);
    const [r, g, b] = ctx.getImageData(Math.round(x), Math.round(y), 1, 1).data;
    if (r > 150 && g < 100 && b < 100) {
        return "vermelho";
    }
    if (b > 150 && r < 100 && g < 100) {
        return "azul";
    }
    if (g > 150 && r < 100 && b < 100) {
        return "verde";
    }
    return `outro(${r},${g},${b})`;
}

/** Uma imagem (JPEG/PNG em base64 ou data URL), decodificada. */
export async function imagemDe(base64ouUrl) {
    const img = new Image();
    await new Promise((ok, falha) => {
        img.onload = ok;
        img.onerror = falha;
        img.src = base64ouUrl.startsWith("data:") ? base64ouUrl : `data:image/jpeg;base64,${base64ouUrl}`;
    });
    return img;
}
