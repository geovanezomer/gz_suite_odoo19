#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Anonimiza o corpus real exportado e gera a planilha de rotulagem (T0.1).

Fica em ``tools/`` (fora do módulo carregado).  Python puro: só usa
``motor/normalizar.py`` e ``motor/tipos.py`` (carregados pelo caminho, sem Odoo).

Subcomandos
-----------
``anonimizar ENTRADA.json --saida-json ANON.json --saida-csv ROTULOS.csv [--sal S]``
    Lê o JSON de ``tools/exportar_corpus_real.py`` (formato do corpus, sem
    ``esperado``) e troca, de forma **consistente** (mesma entrada → mesma saída,
    por HMAC-SHA256 com sal):

    * CNPJ → CNPJ fictício **válido** (DV recalculado).  A raiz (8 posições) é
      trocada como um todo e a filial é preservada, de modo que "mesma raiz, filial
      diferente" (FOR/MFU/IMB) continua verdadeiro no corpus anonimizado.  CNPJ
      alfanumérico vira numérico fictício.  CPF → CPF fictício válido.
    * Palavras (nomes de parceiros, pessoas, históricos) → pseudopalavras do mesmo
      tamanho, exceto o vocabulário bancário/genérico (stop-list do motor,
      palavras genéricas de razão social, prefixos e termos de natureza como
      TARIFA, IOF, ALUGUEL).  A mesma palavra vira a mesma pseudopalavra em
      ``texto``, ``texto_bruto``, ``partner_nome``, chaves de padrão e parâmetros de
      regra: identificação por nome (L4) e chaves de texto (L7) continuam valendo.
    * Sequências de ≥5 dígitos (números de nota, conta, boleto) → dígitos fictícios
      do mesmo tamanho, aplicados igualmente em ``nome_move``/``ref``.
    * FITID → identificador fictício.

    Valores, datas, ids e contas são preservados.  O sal vem de ``--sal`` ou da
    variável ``GZC_SAL``; guarde-o fora do repositório (quem tem o sal e o arquivo
    bruto consegue refazer o mapeamento, ninguém mais).  Ao final o script procura
    no resultado todos os documentos e palavras de nome originais e **aborta** se
    algum sobrou.

    A planilha CSV (``;``, UTF-8 com BOM, decimal com vírgula, abre direto no
    Excel) tem uma linha por movimento: ``id`` (``caso:linha``), ``empresa``,
    ``data``, ``historico`` (anonimizado), ``valor``, ``feito`` (o que foi feito
    de verdade, se o exportador gerou o ``.feito.json``), ``candidatos``
    (até 5 itens de valor mais próximo, com o aml_id) e as colunas vazias
    ``acao``, ``alvo``, ``faixa_maxima``, ``observacao``.

``rotular ANON.json ROTULOS.csv --saida tests/corpus/real/<nome>.json``
    Junta os rótulos preenchidos ao JSON anonimizado e grava o corpus real,
    validado por ``CasoCorpus.from_dict``.  Linhas sem ``acao`` ficam sem
    gabarito (continuam no caso como contexto).  Sintaxe:

    * ``acao``: casar | lancar | transferir | intercompany | nenhuma
    * ``faixa_maxima``: verde | azul | laranja | nenhuma (teto; a
      ``exibicao_maxima`` é derivada: verde→pronto, azul→confira,
      laranja→atencao, nenhuma→sem)
    * ``alvo`` (opcional, separado por espaço): ``aml:123,456`` ``conta:5201``
      ``parceiro:9`` ``diario:11`` ``empresa:2`` ``par:8820`` ``irmas:7,8``
"""
import argparse
import csv
import hashlib
import hmac
import importlib.util
import json
import os
import re
import sys
import types

RAIZ_MODULO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _carregar_motor():
    """Load motor/normalizar.py and motor/tipos.py without importing Odoo."""
    if "gzc_motor_puro" in sys.modules:
        pacote = sys.modules["gzc_motor_puro"]
        return pacote.normalizar, pacote.tipos
    pasta = os.path.join(RAIZ_MODULO, "motor")
    pacote = types.ModuleType("gzc_motor_puro")
    pacote.__path__ = [pasta]
    sys.modules["gzc_motor_puro"] = pacote
    with open(os.path.join(pasta, "__init__.py"), encoding="utf-8") as arquivo:
        exec(compile(arquivo.read(), "motor/__init__.py", "exec"), pacote.__dict__)  # noqa: S102
    for nome in ("normalizar", "tipos"):
        spec = importlib.util.spec_from_file_location("gzc_motor_puro." + nome, os.path.join(pasta, nome + ".py"))
        modulo = importlib.util.module_from_spec(spec)
        sys.modules["gzc_motor_puro." + nome] = modulo
        spec.loader.exec_module(modulo)
        setattr(pacote, nome, modulo)
    return pacote.normalizar, pacote.tipos


N, T = _carregar_motor()

#: Words kept as they are: banking vocabulary and the nature of the entry.
VOCABULARIO = frozenset("""
    TARIFA TARIFAS PACOTE SERVICOS SERVICO MANUTENCAO CESTA MENSALIDADE ANUIDADE IOF JUROS MULTA MORA
    RENDIMENTO RENDIMENTOS APLIC APLICACAO RESGATE POUPANCA CDB INVEST INVESTIMENTO ESTORNO DEVOLUCAO
    DEVOLVIDO CHEQUE CHQ COMPENSADO SALDO LIMITE ENCARGOS IMPOSTO IMPOSTOS DARF DAS GPS GRU FGTS INSS ISS
    ISSQN IRRF CSRF PIS COFINS CSLL IPTU IPVA TAXA TAXAS SIMPLES NACIONAL FEDERAL ESTADUAL MUNICIPAL
    ALUGUEL CONDOMINIO ENERGIA LUZ AGUA ESGOTO TELEFONE INTERNET CELULAR GAS FOLHA SALARIO SALARIOS
    FERIAS RESCISAO PROLABORE ADIANTAMENTO VALE TRANSPORTE REFEICAO ALIMENTACAO HONORARIOS CONVENIO
    CONVENIOS PLANO PLANOS COBRANCA REGISTRO LIQUIDACAO CUSTAS EMPRESTIMO FINANCIAMENTO PARCELA PARCELAS
    PRESTACAO SEGURO SEGUROS CONSORCIO CAPITAL GIRO MUTUO SOCIO SOCIOS LUCROS DIVIDENDOS ENTRE CONTAS
    CONTA CORRENTE MESMA TITULARIDADE DINHEIRO ESPECIE CAIXA LOTERICA ATM TERMINAL REF REFERENTE NOTA
    FISCAL NF NFE NFS NFSE FAT FATURA INV BILL BNK MISC RECIBO DUPLICATA PEDIDO CONTRATO SET OUT NOV DEZ
    JAN FEV MAR ABR MAI JUN JUL AGO MES ANO QR CODE CHAVE ESTABELECIMENTO MAQUININHA VENDA VENDAS
    ANTECIPACAO CREDENCIADORA DEBITOS CREDITOS LTDA EIRELI MEI EPP CIA CASOU LANCOU PENDENTE CONCILIADA
""".split())

_RE_PALAVRA = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+")
_RE_DIGITOS = re.compile(r"\d{5,}")
_RE_PARAM = re.compile(r"\\.|[A-Za-zÀ-ÖØ-öø-ÿ]+")
_CONSOANTES = "BCDFGKLMNPRSTVZ"
_VOGAIS = "AEIOU"


def _palavras_mantidas():
    prefixos = {p for tupla in N.PREFIXOS_BANCARIOS for p in tupla}
    return VOCABULARIO | N.STOP_TOKENS | N.PALAVRAS_GENERICAS_NOME | N.CONECTORES | prefixos


class Anonimizador:
    """Consistent pseudonymization keyed by an HMAC salt."""

    def __init__(self, sal):
        if not sal:
            raise SystemExit("salt required: --sal or GZC_SAL (keep it outside the repository)")
        self.sal = sal.encode("utf-8")
        self.mantidas = _palavras_mantidas()
        self.raizes = {}
        self.cpfs = {}
        self.palavras = {}
        self.numeros = {}
        self.originais_docs = set()
        self.originais_palavras = set()

    # -- primitives ------------------------------------------------------------
    def _hash(self, espaco, valor, tentativa=0):
        msg = ("%s|%s|%d" % (espaco, valor, tentativa)).encode("utf-8")
        return hmac.new(self.sal, msg, hashlib.sha256).hexdigest()

    def _digitos(self, espaco, valor, n, tentativa=0):
        bruto = int(self._hash(espaco, valor, tentativa), 16)
        return str(bruto % (10 ** n)).zfill(n)

    @staticmethod
    def _dv(nums, pesos):
        resto = sum(a * b for a, b in zip(nums, pesos)) % 11
        return 0 if resto < 2 else 11 - resto

    def _cnpj(self, doc):
        raiz, filial = doc[:8], doc[8:12]
        if raiz not in self.raizes:
            usados = set(self.raizes.values())
            tentativa = 0
            while True:
                nova = self._digitos("raiz", raiz, 8, tentativa)
                if nova not in usados and nova != raiz and len(set(nova)) > 1:
                    break
                tentativa += 1
            self.raizes[raiz] = nova
        filial = filial if filial.isdigit() else self._digitos("filial", filial, 4)
        base = [int(c) for c in self.raizes[raiz] + filial]
        d1 = self._dv(base, (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))
        d2 = self._dv(base + [d1], (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2))
        novo = self.raizes[raiz] + filial + str(d1) + str(d2)
        assert N.cnpj_valido(novo)
        return novo

    def _cpf(self, doc):
        if doc not in self.cpfs:
            usados = set(self.cpfs.values())
            tentativa = 0
            while True:
                nums = [int(c) for c in self._digitos("cpf", doc, 9, tentativa)]
                for n in (9, 10):
                    soma = sum(v * p for v, p in zip(nums[:n], range(n + 1, 1, -1)))
                    nums.append((soma * 10 % 11) % 10)
                novo = "".join(map(str, nums))
                if N.cpf_valido(novo) and novo not in usados and novo != doc:
                    break
                tentativa += 1
            self.cpfs[doc] = novo
        return self.cpfs[doc]

    def documento(self, doc):
        """Fake valid document for a CNPJ/CPF (any mask); other strings pass through."""
        if not doc:
            return doc
        limpo = N.limpar_documento(doc)
        if len(limpo) == 14 and N.cnpj_valido(limpo):
            self.originais_docs.add(limpo)
            return self._cnpj(limpo)
        if len(limpo) == 11 and N.cpf_valido(limpo):
            self.originais_docs.add(limpo)
            return self._cpf(limpo)
        return self.texto(doc)

    def palavra(self, original):
        chave = N.sem_acento(original).upper()
        if len(chave) <= 2 or chave in self.mantidas:
            return chave
        if chave not in self.palavras:
            usados = set(self.palavras.values()) | self.mantidas
            tentativa = 0
            while True:
                h = int(self._hash("palavra", chave, tentativa), 16)
                letras = []
                for i in range(len(chave)):
                    alfabeto = _CONSOANTES if i % 2 == 0 else _VOGAIS
                    letras.append(alfabeto[h % len(alfabeto)])
                    h //= len(alfabeto)
                nova = "".join(letras)
                if nova not in usados and nova != chave:
                    break
                tentativa += 1
            self.palavras[chave] = nova
            if len(chave) >= 4:
                self.originais_palavras.add(chave)
        return self.palavras[chave]

    def numero(self, original):
        if original not in self.numeros:
            self.numeros[original] = self._digitos("numero", original, len(original))
        return self.numeros[original]

    def texto(self, texto):
        """Anonymize free text: documents first (kept masked as found), then words, then long digit runs."""
        if not texto:
            return texto
        bruto = N.sem_acento(texto)
        trocas = []
        for regex in (N._RE_CNPJ_NUM, N._RE_CNPJ_ALNUM, N._RE_CPF):
            for m in regex.finditer(bruto.upper()):
                if N.documento_valido(m.group()) and not any(a < m.end() and m.start() < b for a, b, _ in trocas):
                    novo = self.documento(m.group())
                    trocas.append((m.start(), m.end(), self._mascarar_como(m.group(), novo)))
        partes, pos = [], 0
        for ini, fim, novo in sorted(trocas):
            partes.append(self._texto_simples(bruto[pos:ini]))
            partes.append(novo)
            pos = fim
        partes.append(self._texto_simples(bruto[pos:]))
        return "".join(partes)

    def _texto_simples(self, trecho):
        trecho = _RE_DIGITOS.sub(lambda m: self.numero(m.group()), trecho)
        return _RE_PALAVRA.sub(lambda m: self.palavra(m.group()), trecho)

    def parametro(self, texto):
        """Rule label parameter (also regex): escapes such as ``\\d``/``\\b`` are kept, words mapped.

        Rules compare case-insensitively, so the upper-case pseudo-words still match
        the anonymized statement text.
        """
        if not texto:
            return texto
        texto = _RE_DIGITOS.sub(lambda m: self.numero(m.group()), texto)
        return _RE_PARAM.sub(lambda m: m.group() if m.group().startswith("\\") else self.palavra(m.group()), texto)

    @staticmethod
    def _mascarar_como(original, novo):
        if len(N.limpar_documento(original)) == len(original):
            return novo
        return Anonimizador.mascarar(novo)

    @staticmethod
    def mascarar(novo):
        if len(novo) == 14:
            return "%s.%s.%s/%s-%s" % (novo[:2], novo[2:5], novo[5:8], novo[8:12], novo[12:])
        return "%s.%s.%s-%s" % (novo[:3], novo[3:6], novo[6:9], novo[9:])

    def fitid(self, valor):
        return ("F" + self._hash("fitid", valor)[:20].upper()) if valor else valor

    # -- corpus structures ------------------------------------------------------
    def linha(self, d):
        d = dict(d)
        d["texto"] = self.texto(d.get("texto", ""))
        d["texto_bruto"] = self.texto(d.get("texto_bruto", ""))
        if d.get("fitid"):
            d["fitid"] = self.fitid(d["fitid"])
        return d

    def candidato(self, d):
        d = dict(d)
        d["partner_nome"] = self.texto(d.get("partner_nome", ""))
        if d.get("partner_vat"):
            d["partner_vat"] = self.documento(d["partner_vat"])
        d["nome_move"] = self.texto(d.get("nome_move", ""))
        d["ref"] = self.texto(d.get("ref", ""))
        return d

    def caso(self, d):
        d = dict(d)
        cfg = dict(d["config"])
        for nome in ("documentos_empresa", "documentos_com_historico"):
            cfg[nome] = [self.documento(x) for x in cfg.get(nome, [])]
        d["config"] = cfg
        d["linhas"] = [self.linha(x) for x in d.get("linhas", [])]
        d["linhas_contraparte"] = [self.linha(x) for x in d.get("linhas_contraparte", [])]
        d["candidatos"] = [self.candidato(x) for x in d.get("candidatos", [])]
        regras = []
        for r in d.get("regras", []):
            r = dict(r)
            r["nome"] = self.texto(r.get("nome", ""))
            r["match_label_param"] = self.parametro(r.get("match_label_param", ""))
            if r.get("documento"):
                r["documento"] = self.documento(r["documento"])
            r["linhas"] = [dict(x, rotulo=self.texto(x.get("rotulo", ""))) for x in r.get("linhas", [])]
            regras.append(r)
        d["regras"] = regras
        padroes = []
        for p in d.get("padroes", []):
            p = dict(p)
            if p["tipo_chave"] == "documento":
                p["chave"] = self.documento(p["chave"])
            elif p["tipo_chave"] == "texto":
                p["chave"] = " ".join(self.palavra(x) for x in p["chave"].split())
            padroes.append(p)
        d["padroes"] = padroes
        d["pares"] = [dict(p, documento=self.documento(p.get("documento", ""))) for p in d.get("pares", [])]
        d["descricao"] = self.texto(d.get("descricao", ""))
        d.pop("esperado", None)
        return d


def _carregar_lista(caminho):
    with open(caminho, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    return [dados] if isinstance(dados, dict) else dados


def _reais(centavos):
    sinal = "-" if centavos < 0 else ""
    inteiro, cent = divmod(abs(centavos), 100)
    return "%s%s,%02d" % (sinal, "{:,}".format(inteiro).replace(",", "."), cent)


def _resumo_candidatos(caso, linha, limite=5):
    proximos = sorted(
        (c for c in caso.get("candidatos", [])
         if c["company_id"] == linha["company_id"] and (c["residual"] > 0) == (linha["valor"] > 0)),
        key=lambda c: (abs(abs(c["residual"]) - abs(linha["valor"])), c["aml_id"]))[:limite]
    return " | ".join("aml %s %s %s venc %s" % (c["aml_id"], _reais(c["residual"]), c.get("partner_nome") or "-",
                                                 c.get("vencimento") or "-") for c in proximos)


COLUNAS = ("id", "empresa", "data", "historico", "valor", "feito", "candidatos",
           "acao", "alvo", "faixa_maxima", "observacao")


#: Keys whose values are vocabulary (enums, ids), not free text.
_CHAVES_ENUM = frozenset("""id tipo acao account_type tipo_chave sentido estado trigger destino match_amount
    match_label amount_type amount_string tags data vencimento hoje write_date ultimo_negativo_em
    ultima_vez duplicata_de adiada_ate""".split())


def _textos(no, chave=None):
    if isinstance(no, dict):
        for k, v in no.items():
            yield from _textos(v, k)
    elif isinstance(no, list):
        for v in no:
            yield from _textos(v, chave)
    elif isinstance(no, str) and chave not in _CHAVES_ENUM:
        yield no


def _verificar_sobras(anon, saida):
    """Original documents or name words that survived in the free-text values of ``saida``."""
    valores = list(_textos(saida))
    conteudo = "\n".join(valores)
    palavras = set(N.normalizar(conteudo).split())
    sobras = [d for d in anon.originais_docs if d in conteudo or Anonimizador.mascarar(d) in conteudo]
    sobras += sorted(p for p in anon.originais_palavras if p in palavras)
    return sobras


def cmd_anonimizar(args):
    casos = _carregar_lista(args.entrada)
    feito = {}
    caminho_feito = args.feito or args.entrada + ".feito.json"
    if os.path.exists(caminho_feito):
        with open(caminho_feito, encoding="utf-8") as arquivo:
            feito = json.load(arquivo)
    anon = Anonimizador(args.sal or os.environ.get("GZC_SAL"))
    saida = []
    for caso in casos:
        novo = anon.caso(caso)
        T.CasoCorpus.from_dict(novo)  # still valid after anonymization
        saida.append(novo)
    sobras = _verificar_sobras(anon, saida)
    if sobras:
        raise SystemExit("ABORTED: %d original value(s) survived anonymization; nothing written" % len(sobras))
    with open(args.saida_json, "w", encoding="utf-8") as arquivo:
        json.dump(saida, arquivo, ensure_ascii=False, indent=1)
    with open(args.saida_csv, "w", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow(COLUNAS)
        for caso_orig, caso in zip(casos, saida):
            for linha in caso["linhas"]:
                chave = "%s:%s" % (caso["id"], linha["id"])
                historico = " ".join(x for x in (linha.get("texto"), linha.get("texto_bruto")) if x)
                escritor.writerow([chave, linha["company_id"], linha["data"], historico, _reais(linha["valor"]),
                                   anon.texto(feito.get(chave, "")), _resumo_candidatos(caso, linha),
                                   "", "", "", ""])
    total = sum(len(c["linhas"]) for c in saida)
    print("anonimizados %d casos / %d linhas -> %s ; planilha -> %s" % (len(saida), total, args.saida_json,
                                                                       args.saida_csv))


EXIBICAO_DA_FAIXA = {"verde": "pronto", "azul": "confira", "laranja": "atencao", "nenhuma": "sem"}
_ALVO_CHAVES = {"aml": "aml_ids", "conta": "account_id", "parceiro": "partner_id", "diario": "journal_destino_id",
                "empresa": "company_destino_id", "par": "linha_par_id", "irmas": "linhas_irmas"}


def interpretar_alvo(texto):
    alvo = {}
    for parte in (texto or "").split():
        if ":" not in parte:
            raise ValueError("alvo %r: use chave:valor" % parte)
        chave, valor = parte.split(":", 1)
        if chave not in _ALVO_CHAVES:
            raise ValueError("alvo %r: chave desconhecida (use %s)" % (parte, ", ".join(_ALVO_CHAVES)))
        nome = _ALVO_CHAVES[chave]
        numeros = [int(x) for x in valor.split(",") if x.strip()]
        alvo[nome] = numeros if nome in ("aml_ids", "linhas_irmas") else numeros[0]
    return alvo or None


def cmd_rotular(args):
    casos = {c["id"]: c for c in _carregar_lista(args.anonimizado)}
    rotulados = 0
    with open(args.rotulos, encoding="utf-8-sig", newline="") as arquivo:
        for numero, linha in enumerate(csv.DictReader(arquivo, delimiter=";"), start=2):
            acao = (linha.get("acao") or "").strip().lower()
            if not acao:
                continue
            caso_id, linha_id = linha["id"].rsplit(":", 1)
            faixa = (linha.get("faixa_maxima") or "").strip().lower()
            if faixa not in EXIBICAO_DA_FAIXA:
                raise SystemExit("linha %d: faixa_maxima %r inválida" % (numero, faixa))
            esperado = {"acao": acao, "faixa_maxima": faixa, "exibicao_maxima": EXIBICAO_DA_FAIXA[faixa]}
            try:
                alvo = interpretar_alvo(linha.get("alvo"))
            except ValueError as exc:
                raise SystemExit("linha %d: %s" % (numero, exc)) from None
            if alvo:
                esperado["alvo"] = alvo
            elif faixa == "verde":
                raise SystemExit("linha %d: faixa verde exige alvo (aml:/conta:/diario:/empresa:)" % numero)
            caso = casos[caso_id]
            caso.setdefault("esperado", {})[linha_id] = esperado
            if (linha.get("observacao") or "").strip():
                caso["descricao"] = (caso.get("descricao", "") + " | %s: %s" % (
                    linha_id, linha["observacao"].strip())).strip(" |")
            rotulados += 1
    saida = []
    for caso in casos.values():
        T.CasoCorpus.from_dict(caso)
        saida.append(caso)
    os.makedirs(os.path.dirname(os.path.abspath(args.saida)), exist_ok=True)
    with open(args.saida, "w", encoding="utf-8") as arquivo:
        json.dump(saida, arquivo, ensure_ascii=False, indent=1)
        arquivo.write("\n")
    print("%d linhas rotuladas em %d casos -> %s" % (rotulados, len(saida), args.saida))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="comando", required=True)
    p = sub.add_parser("anonimizar", help="anonimiza o JSON exportado e gera a planilha de rotulagem")
    p.add_argument("entrada")
    p.add_argument("--saida-json", required=True)
    p.add_argument("--saida-csv", required=True)
    p.add_argument("--feito", help="arquivo lateral do exportador (padrão: <entrada>.feito.json)")
    p.add_argument("--sal", help="sal do HMAC (ou variável GZC_SAL)")
    p.set_defaults(func=cmd_anonimizar)
    r = sub.add_parser("rotular", help="junta a planilha rotulada ao JSON anonimizado")
    r.add_argument("anonimizado")
    r.add_argument("rotulos")
    r.add_argument("--saida", required=True)
    r.set_defaults(func=cmd_rotular)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
