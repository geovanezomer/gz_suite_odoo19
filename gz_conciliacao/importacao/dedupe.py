# -*- coding: utf-8 -*-
"""Anti-duplicidade da importação (D9), pura.

Três níveis, do mais certo ao mais geral:

1. **sha256 do arquivo** — o mesmo arquivo no mesmo diário é recusado
   inteiro. Fica com o importador (consulta ``gzc.importacao``); aqui só
   ``sha256_arquivo``.
2. **FITID igual** a uma linha do diário = duplicata certa.
3. **Chave composta por contagem** (data, centavos): se o arquivo traz
   *k* transações com a chave e a base tem *m* na janela, entram
   *k − m*. É a regra geral.

POR QUE O FITID NÃO BASTA (caso de produção de 11/09/2026)
==========================================================
O Santander monta o FITID com o carimbo do momento em que o ARQUIVO foi
gerado (agência + conta + AAAAMMDDhhmmss + sequência). Reexportando o
mesmo período às 11h12, os catorze FITIDs mudaram: nenhum batia com a
base, a prévia anunciava "14 novas" quando treze já existiam, e importar
teria duplicado o extrato inteiro. O FITID identifica a exportação, não
a transação.

POR QUE A DESCRIÇÃO FICA FORA DA CHAVE
======================================
O mesmo lançamento veio "PIX ENVIADO     ORTHOPHYSIO" numa exportação e
"Pix Enviado ORTHOPHYSIO" na outra. ``usar_historico=True`` existe para
quem quiser apertar a chave (histórico normalizado), mas o padrão é
desligado: comparar texto reintroduz o problema. O histórico ainda é
usado para (a) parear preferencialmente transações de mesmo texto dentro
da mesma chave e (b) marcar ``possivel_duplicata`` na nova que tem a
mesma data/valor e texto DIFERENTE de uma existente (vira Atenção no
motor, L0).

POR QUE CONTAGEM (multiconjunto)
================================
Dois PIX de R$ 50 para o mesmo fornecedor no mesmo dia são legítimos e
têm a mesma chave. Arquivo com dois e base com um → um é novo. Uma chave
"existe/não existe" marcaria os dois como duplicados e o segundo nunca
entraria.
"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date

__all__ = ['Existente', 'Item', 'Classificacao', 'classificar',
           'normalizar_historico', 'sha256_arquivo']


def sha256_arquivo(conteudo):
    """sha256 hexadecimal dos bytes do arquivo (str é codificada em utf-8)."""
    if isinstance(conteudo, str):
        conteudo = conteudo.encode('utf-8')
    return hashlib.sha256(conteudo).hexdigest()


def normalizar_historico(texto):
    """NFKD sem acento, maiúsculas, só [A-Z0-9], espaços colapsados.

    Mesma regra de ``motor/normalizar.py`` (§3.1), implementada aqui de
    propósito para não acoplar a importação ao motor.
    """
    texto = unicodedata.normalize('NFKD', texto or '')
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).upper()
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', texto).split())


def _para_data(valor):
    if isinstance(valor, date):
        return valor
    if isinstance(valor, str) and valor:
        return date.fromisoformat(valor[:10])
    raise ValueError('Invalid date: %r' % (valor,))


@dataclass(frozen=True)
class Existente:
    """Linha já gravada no diário (na janela de datas do arquivo).

    ``ref`` é livre (id da ``account.bank.statement.line``) e volta no
    resultado para a prévia mostrar "igual à linha X".
    """
    fitid: str
    data: date
    centavos: int
    historico_norm: str = ''
    ref: object = None


@dataclass(frozen=True)
class Item:
    """Uma transação do arquivo, já classificada.

    ``indice`` é a posição na lista recebida por ``classificar``.
    ``motivo``: ``nova`` | ``fitid`` | ``fitid_repetido_no_arquivo`` | ``chave``.
    ``existente``: a linha da base que a tornou duplicata (None se nova ou
    repetida no próprio arquivo).
    ``possivel_duplicata`` (só em novas): há na base linha com a mesma
    data e valor e histórico diferente.
    """
    indice: int
    transacao: object
    motivo: str
    existente: Existente = None
    possivel_duplicata: bool = False


@dataclass(frozen=True)
class Classificacao:
    novas: tuple
    dup_fitid: tuple
    dup_chave: tuple

    @property
    def contagens(self):
        return {
            'arquivo': len(self.novas) + len(self.dup_fitid) + len(self.dup_chave),
            'novas': len(self.novas),
            'dup_fitid': len(self.dup_fitid),
            'dup_chave': len(self.dup_chave),
        }


def _campo(obj, nome, *alternativos):
    """Lê de dataclass/objeto ou de dict (formato legado: id_unico/valor/descricao)."""
    for n in (nome,) + alternativos:
        if isinstance(obj, dict):
            if n in obj:
                return obj[n]
        elif hasattr(obj, n):
            return getattr(obj, n)
    return None


def _centavos_de(obj):
    c = _campo(obj, 'centavos')
    if c is not None:
        return int(c)
    valor = _campo(obj, 'valor')
    if valor is None:
        raise ValueError('Transaction without amount: %r' % (obj,))
    # dict legado em reais (float): round, nunca int() — int(0.29*100) == 28.
    return int(round(float(valor) * 100))


def _como_existente(e):
    if isinstance(e, Existente):
        return e
    if isinstance(e, (tuple, list)):
        if len(e) not in (4, 5):
            raise ValueError('Existing line must be (fitid, data, centavos, historico_norm[, ref]): %r' % (e,))
        fitid, data, centavos, hist = e[:4]
        ref = e[4] if len(e) == 5 else None
    else:
        fitid = _campo(e, 'fitid')
        data = _campo(e, 'data')
        centavos = _centavos_de(e)
        hist = _campo(e, 'historico_norm') or ''
        ref = _campo(e, 'ref')
    return Existente(fitid=(fitid or '').strip(), data=_para_data(data),
                     centavos=int(centavos), historico_norm=hist or '', ref=ref)


def classificar(transacoes_arquivo, existentes, usar_historico=False):
    """Separa as transações do arquivo em novas, duplicadas por FITID e por chave.

    Args:
        transacoes_arquivo: sequência de ``Transacao`` (ou objetos/dicts com
            ``fitid``, ``data``, ``centavos`` e ``historico``; aceita também o
            dict legado ``id_unico``/``valor``/``descricao``).
        existentes: linhas do MESMO diário na janela de datas do arquivo:
            ``Existente``, tuplas ``(fitid, data, centavos, historico_norm[, ref])``
            ou dicts com essas chaves. ``historico_norm`` deve vir de
            ``normalizar_historico`` (pode ser '').
        usar_historico: inclui o histórico normalizado na chave composta.

    Returns:
        ``Classificacao`` com tuplas de ``Item`` em ordem de ``indice``.
        Toda transação do arquivo aparece em exatamente uma das três.

    Regras:
        * FITID igual a um existente → ``dup_fitid`` e consome AQUELE
          existente (ele não serve mais para casar por chave).
        * FITID repetido dentro do próprio arquivo (e não na base) → a
          segunda em diante é ``dup_fitid`` com motivo
          ``fitid_repetido_no_arquivo`` (o índice único do diário a
          recusaria de qualquer forma).
        * O resto casa por chave contra os existentes NÃO consumidos, por
          contagem; dentro da chave, pareia primeiro os de mesmo histórico.
        * Determinístico: mesma entrada → mesma saída.
    """
    transacoes = list(transacoes_arquivo)
    base = [_como_existente(e) for e in existentes]

    def chave(data, centavos, hist):
        return (data, centavos, hist) if usar_historico else (data, centavos)

    # ---- nível 2: FITID -------------------------------------------------
    por_fitid = {}
    for i, e in enumerate(base):
        if e.fitid:
            por_fitid.setdefault(e.fitid, []).append(i)

    consumidos = set()
    resultado = {}
    vistos_no_arquivo = set()
    pendentes = []        # (indice, transacao, data, centavos, hist_norm)
    for idx, t in enumerate(transacoes):
        fitid = (_campo(t, 'fitid', 'id_unico') or '').strip()
        data = _para_data(_campo(t, 'data'))
        centavos = _centavos_de(t)
        hist = normalizar_historico(_campo(t, 'historico', 'descricao') or '')
        if fitid and fitid in por_fitid:
            livres = [i for i in por_fitid[fitid] if i not in consumidos]
            alvo = livres[0] if livres else por_fitid[fitid][0]
            consumidos.add(alvo)
            resultado[idx] = Item(idx, t, 'fitid', base[alvo])
            vistos_no_arquivo.add(fitid)
            continue
        if fitid and fitid in vistos_no_arquivo:
            resultado[idx] = Item(idx, t, 'fitid_repetido_no_arquivo')
            continue
        if fitid:
            vistos_no_arquivo.add(fitid)
        pendentes.append((idx, t, data, centavos, hist))

    # ---- nível 3: chave composta por contagem ---------------------------
    livres_por_chave = {}
    datas_valores = {}    # (data, centavos) -> históricos de TODA a base
    for i, e in enumerate(base):
        datas_valores.setdefault((e.data, e.centavos), set()).add(e.historico_norm)
        if i not in consumidos:
            livres_por_chave.setdefault(
                chave(e.data, e.centavos, e.historico_norm), []).append(i)

    grupos = {}
    for p in pendentes:
        grupos.setdefault(chave(p[2], p[3], p[4]), []).append(p)

    for k in sorted(grupos, key=lambda k: grupos[k][0][0]):
        grupo = grupos[k]
        livres = list(livres_por_chave.get(k, []))
        casados = {}
        # 1ª passada: mesmo histórico (só refina QUAL pareia, não QUANTOS).
        for p in grupo:
            for i in livres:
                if base[i].historico_norm and base[i].historico_norm == p[4]:
                    casados[p[0]] = i
                    livres.remove(i)
                    break
        # 2ª passada: o que sobrou, na ordem.
        for p in grupo:
            if p[0] in casados or not livres:
                continue
            casados[p[0]] = livres.pop(0)
        for idx, t, data, centavos, hist in grupo:
            if idx in casados:
                resultado[idx] = Item(idx, t, 'chave', base[casados[idx]])
                continue
            historicos = datas_valores.get((data, centavos), set())
            suspeita = any(h != hist for h in historicos if h) if hist else bool(historicos)
            resultado[idx] = Item(idx, t, 'nova', possivel_duplicata=suspeita)

    itens = [resultado[i] for i in range(len(transacoes))]
    return Classificacao(
        novas=tuple(i for i in itens if i.motivo == 'nova'),
        dup_fitid=tuple(i for i in itens if i.motivo in ('fitid', 'fitid_repetido_no_arquivo')),
        dup_chave=tuple(i for i in itens if i.motivo == 'chave'),
    )
