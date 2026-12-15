# -*- coding: utf-8 -*-
"""Parser de holerite em PDF da Domínio Sistemas.

POR QUE POR COORDENADA, E NÃO POR ORDEM DE TEXTO
================================================
A extração de texto corrida devolve os blocos fora de ordem: os
rótulos das rubricas vêm num bloco e os valores noutro. Um parser que
case por ordem de aparição associa a rubrica errada ao valor errado —
e o resultado é PLAUSÍVEL, que é o pior defeito possível num valor a
pagar.

Trabalhando com x/y, cada rubrica se recompõe inteira:

    y=159   16 | INSALUBRIDADE | 20% | 20,00@321 | 324,20@391

E a COLUNA diz o sinal: 321 é "Referência", 391 é "Vencimentos",
447+ é "Descontos". É a posição horizontal que determina se o valor
soma ou subtrai — não a descrição, que é texto livre da contabilidade.

`pdfminer` E NÃO `pdfplumber`
=============================
O `pdfplumber` faria a extração com uma chamada, mas NÃO está no
container do VPS; o `pdfminer`, que é a base dele, está.

Instalar biblioteca dentro do contêiner não sobrevive à recriação da
imagem: um `docker compose up --build` apaga, e o parser passa a
falhar num dia em que ninguém mexeu no código. Vinte linhas a mais
aqui compram independência de deploy.

VALIDAÇÃO DE TOTAL — a rede que já se pagou
===========================================
Depois de ler as rubricas, o parser SOMA e confere contra os totais
impressos. Não batendo, ele devolve `total_confere = False`, e o
registro nasce como **não interpretado** — nunca como convergente ou
divergente.

Isto não é zelo teórico. Na primeira versão o parser dobrou todos os
valores, porque cada página traz o holerite DUAS vezes (via da empresa
e via do funcionário). A Aline apareceu com R$ 8.518,00 no lugar de
R$ 4.259,00 — e foi a validação que apanhou, não inspeção humana.

Errar dizendo "não entendi" manda alguém olhar. Errar dizendo
"confere" deixa o número errado chegar à fatura.
"""
import collections
import io
import logging
import re

_logger = logging.getLogger(__name__)

try:
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTChar, LTTextContainer
    PDFMINER = True
except ImportError:  # pragma: no cover
    PDFMINER = False

#: Faixas de coluna, medidas nos recibos reais de 08/2026.
#: Constantes nomeadas e não números soltos: quando o layout mudar,
#: o ajuste é aqui e em nenhum outro lugar.
COL_REFERENCIA = (300, 360)
COL_VENCIMENTO = (360, 430)
COL_DESCONTO = (430, 520)

#: Um valor monetário brasileiro. O `fullmatch` é deliberado — sem
#: ele, "29.979.661/0002-73" casaria parcialmente e viraria número.
MOEDA = re.compile(r"^-?[\d.]{1,12},\d{2}$")
CNPJ = re.compile(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}")
DATA = re.compile(r"(\d{2}/\d{2}/\d{4})")


def _num(txt):
    """'3.643,47' -> 3643.47. Devolve None no que não for número."""
    try:
        return float(txt.replace(".", "").replace(",", "."))
    except (ValueError, AttributeError):
        return None


def _palavras(pagina):
    """Palavras com x/y.

    O `pdfminer` entrega CARACTERES, não palavras: o corte é no espaço
    em branco. E o eixo vertical dele cresce de baixo para cima — daí
    o `altura - y1`, para a leitura seguir a ordem em que a página é
    lida.
    """
    saida = []
    for el in pagina:
        if not isinstance(el, LTTextContainer):
            continue
        for linha in el:
            if not hasattr(linha, "__iter__"):
                continue
            buf, x0 = "", None
            for ch in linha:
                if not isinstance(ch, LTChar):
                    continue
                if ch.get_text().strip():
                    if x0 is None:
                        x0 = ch.x0
                    buf += ch.get_text()
                elif buf:
                    saida.append({"x0": x0,
                                  "top": pagina.height - linha.y1,
                                  "text": buf})
                    buf, x0 = "", None
            if buf:
                saida.append({"x0": x0, "top": pagina.height - linha.y1,
                              "text": buf})
    return saida


def _linhas(pagina):
    """Agrupa por coordenada vertical, com 2pt de tolerância.

    A mesma linha visual às vezes tem palavras com `top` diferindo em
    1pt — fonte, acento, sobrescrito. Separá-las quebraria a rubrica
    ao meio e o valor ficaria órfão do código.
    """
    bruto = collections.defaultdict(list)
    for w in _palavras(pagina):
        bruto[round(w["top"])].append(w)
    agrupado, atual = {}, None
    for y in sorted(bruto):
        if atual is not None and y - atual <= 2:
            agrupado[atual].extend(bruto[y])
        else:
            atual = y
            agrupado[y] = list(bruto[y])
    return {y: sorted(ws, key=lambda w: w["x0"])
            for y, ws in agrupado.items()}


def _so_primeira_via(linhas):
    """Descarta a segunda via impressa na mesma página.

    Cada página traz o holerite duas vezes, idênticas. O corte é no
    SEGUNDO cabeçalho, não num `y` fixo: página com mais rubricas
    empurra a segunda via para baixo, e número mágico quebraria
    justamente no holerite mais complexo — o que tem férias,
    afastamento e consignado.
    """
    marcas = [y for y in sorted(linhas)
              if CNPJ.search(" ".join(w["text"] for w in linhas[y]))]
    if len(marcas) < 2:
        return linhas
    return {y: ws for y, ws in linhas.items() if y < marcas[1]}


def _ler_pagina(linhas, num_pagina):
    cab = {"pagina": num_pagina}
    rubricas = []

    for y in sorted(linhas):
        palavras = linhas[y]
        texto = " ".join(w["text"] for w in palavras)

        m = CNPJ.search(texto)
        if m and "cnpj_empresa" not in cab:
            cab["cnpj_empresa"] = m.group(0)
        if "Admissão" in texto:
            d = DATA.search(texto)
            if d:
                cab["admissao"] = d.group(1)

        # A linha do funcionário é a única com um CBO — seis dígitos
        # à direita de x=340. À esquerda dele ficam código e nome.
        cbo = [w for w in palavras
               if re.fullmatch(r"\d{6}", w["text"]) and w["x0"] > 340]
        if cbo and "nome" not in cab:
            cab["cbo"] = cbo[0]["text"]
            esq = [w["text"] for w in palavras if w["x0"] < 340]
            if esq and re.fullmatch(r"\d{1,4}", esq[0]):
                cab["codigo"] = esq[0]
                cab["nome"] = " ".join(esq[1:]).strip()

        if not palavras:
            continue
        p0 = palavras[0]
        # Rubrica: código numérico colado à esquerda.
        if not (re.fullmatch(r"\d{1,4}", p0["text"]) and p0["x0"] < 60):
            continue

        venc = desc = ref = None
        descricao = []
        for w in palavras[1:]:
            if MOEDA.fullmatch(w["text"]):
                v = _num(w["text"])
                if COL_REFERENCIA[0] <= w["x0"] < COL_REFERENCIA[1]:
                    ref = v
                elif COL_VENCIMENTO[0] <= w["x0"] < COL_VENCIMENTO[1]:
                    venc = v
                elif COL_DESCONTO[0] <= w["x0"] < COL_DESCONTO[1]:
                    desc = v
            elif w["x0"] < 300:
                descricao.append(w["text"])

        if venc is None and desc is None:
            continue
        rubricas.append({
            "codigo": p0["text"],
            "descricao": " ".join(descricao),
            "referencia": ref,
            "vencimento": venc,
            "desconto": desc,
        })

    if not rubricas or "nome" not in cab:
        return None

    soma_v = round(sum(r["vencimento"] or 0 for r in rubricas), 2)
    soma_d = round(sum(r["desconto"] or 0 for r in rubricas), 2)

    # A validação: as somas calculadas têm de APARECER impressas na
    # página. Comparar contra um rótulo seria mais direto, mas os
    # totais ficam soltos no layout, sem rótulo na mesma linha.
    impressos = {
        _num(w["text"])
        for ws in linhas.values() for w in ws
        if MOEDA.fullmatch(w["text"])
    }
    cab.update({
        "rubricas": rubricas,
        "soma_vencimentos": soma_v,
        "soma_descontos": soma_d,
        "liquido": round(soma_v - soma_d, 2),
        "total_confere": soma_v in impressos and soma_d in impressos,
    })
    return cab


def ler_holerites(conteudo):
    """Lê um PDF (bytes) e devolve uma lista de holerites.

    Nunca levanta por PDF ruim: página ilegível é pulada e registrada
    no log. Um arquivo com uma página corrompida ainda importa as
    outras vinte — recusar tudo por causa de uma seria pior para quem
    opera.
    """
    if not PDFMINER:
        raise RuntimeError(
            "A biblioteca pdfminer não está disponível neste servidor. "
            "Sem ela não há como ler o PDF do holerite.")
    saida = []
    fluxo = io.BytesIO(conteudo)
    for n, pagina in enumerate(
            extract_pages(fluxo, laparams=LAParams()), start=1):
        try:
            h = _ler_pagina(_so_primeira_via(_linhas(pagina)), n)
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                "Holerite: página %s ilegível (%s).", n, exc)
            continue
        if h:
            saida.append(h)
    return saida
