# -*- coding: utf-8 -*-
"""Caminho do Dinheiro v2 — a visão para quem não é contador (10/10/2026).

O motor (gz_relatorio_gerencial.py) continua sendo o único lugar que
classifica: cada valor de caixa passa por `_gz_ref`, que, com a visão
pedida, guarda o FLUXO (sigla, valor, linha, pagamento, documento). Aqui
esses fluxos são só reagrupados na língua do dono:

* quanto havia, quanto entrou, quanto saiu, quanto sobrou;
* de onde veio (receita por cooperativa, aporte, empréstimo, outra
  empresa do grupo) e para onde foi (rede, salários, impostos, multas,
  custos da unidade, obras, retiradas do sócio...), com os maiores
  destinatários;
* o dinheiro que só circulou entre as empresas do grupo, numa linha
  própria — no Grupo ele se anula;
* alertas em linguagem simples, comparação com o período anterior e a
  linha do tempo do saldo.

Regra que não quebra: inicial + implantação + entrou + saiu + circulou +
ajustes = saldo final, ao centavo, por empresa e no Grupo.
"""
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from .gz_relatorio_gerencial import RE_SIGLA

CORTE_PADRAO = "2026-09-01"
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro")

#: Fora de "entrou" e "saiu": não é dinheiro que entrou ou saiu de verdade.
AJUSTES = ("EST", "PROPRIA")
CUSTOS_UNIDADE = ("OCUP", "TERC", "MANUT", "VEIC", "MKT", "ADM")
ROTULO_UNIDADE = {"OCUP": "Aluguel, energia, água e internet",
                  "TERC": "Serviços de terceiros", "MANUT": "Manutenção e conservação",
                  "VEIC": "Veículos e deslocamento", "MKT": "Marketing e relacionamento",
                  "ADM": "Administrativas gerais"}

#: (chave, rótulo) de cada linha, pelo lado (entrada/saída) e pela sigla.
ENTRADAS = {
    "REC": ("REC", "Receita das cooperativas"),
    "SOC": ("APORTE", "Aportes do sócio"),
    "FINAN": ("EMPRESTIMO", "Empréstimos recebidos"),
    "MUT": ("EMPRESTIMO", "Empréstimos recebidos"),
    "FIN": ("RENDIMENTOS", "Rendimentos e outros"),
    "NOP": ("RENDIMENTOS", "Rendimentos e outros"),
    "TRF": ("TRF_SEM_PAR", "Transferências sem a outra empresa identificada"),
    "ABERTO": ("SEM_DOC", "Recebimentos sem documento conciliado"),
    "CONC": ("CONC", "No extrato, aguardando conciliação"),
    "SEM_EXTRATO": ("SEM_EXTRATO", "Movimento sem extrato (conferir)"),
    "NC": ("NC", "Não classificado"),
}
SAIDAS = {
    "REDE": ("REDE", "Rede credenciada (médicos, dentistas, fisio...)"),
    "CLT": ("PESSOAL", "Salários e encargos"),
    "PLAB": ("PLAB", "Pró-labore e pagamentos fora da folha"),
    "TRIB": ("IMPOSTOS", "Impostos"),
    "CONT": ("MULTAS", "Multas e juros por atraso"),
    "MAT": ("MAT", "Material clínico"),
    "FIN": ("BANCOS", "Tarifas e juros bancários"),
    "INV": ("INV", "Obras e equipamentos (investimento)"),
    "SOC": ("SOCIO", "Retiradas do sócio"),
    "FINAN": ("DIVIDAS", "Pagamentos de dívidas e empréstimos"),
    "MUT": ("DIVIDAS", "Pagamentos de dívidas e empréstimos"),
    "NOP": ("OUTRAS", "Outras saídas"),
    "REC": ("DEVOLUCAO", "Devoluções de receita"),
    "TRF": ("TRF_SEM_PAR", "Transferências sem a outra empresa identificada"),
    "ABERTO": ("SEM_DOC", "Pagamentos sem documento conciliado"),
    "CONC": ("CONC", "No extrato, aguardando conciliação"),
    "SEM_EXTRATO": ("SEM_EXTRATO", "Movimento sem extrato (conferir)"),
    "NC": ("NC", "Não classificado"),
}
for _s in CUSTOS_UNIDADE:
    SAIDAS[_s] = ("UNIDADE", "Aluguel, energia, internet e demais custos da unidade")
#: Linhas que aparecem mesmo zeradas: nunca escondidas em "outros".
SEMPRE_SAIDAS = ("SOCIO",)
#: Quantos destinatários mostrar por linha.
TOP_LINHA = {"REDE": 10}
TOP_GERAL = 15
#: Os impostos em quatro grupos (pelo produto do catálogo).
IMP_MES = "do mês"
IMP_ATRASO = "atrasados (com multa ou juros)"
IMP_PARCEL = "parcelamentos de dívida antiga"
IMP_RETIDO = "retidos de terceiros (só repassados)"
IMP_MAIOR = "pagos a maior (a compensar)"


def _nome_produto(produto):
    return RE_SIGLA.sub("", produto.name or "").strip() if produto else ""


def _prefixo(produto):
    m = RE_SIGLA.match(produto.name or "") if produto else None
    return m.group(1) if m else ""


def _brl(valor):
    texto = "{:,.2f}".format(abs(valor)).replace(",", "@").replace(".", ",").replace("@", ".")
    return ("−R$ %s" if valor < -0.004 else "R$ %s") % texto


class GzCaminhoVisao(models.AbstractModel):
    _inherit = "gz.relatorio.gerencial"

    # ── porta ───────────────────────────────────────────────────────
    @api.model
    def gz_caminho(self, empresa_ids, data_inicio, data_fim, visao=False,
                   comparar=False):
        """`visao`: acrescenta a visão para leigo (chave "visao").
        `comparar`: e a comparação com o período anterior (roda o motor
        de novo para ele — só quando a tela pede)."""
        if not visao:
            return super().gz_caminho(empresa_ids, data_inicio, data_fim)
        return self.with_context(gz_caminho_visao=True,
                                 gz_caminho_comparar=comparar).gz_caminho(
            empresa_ids, data_inicio, data_fim)

    def _caminho_empresa(self, emp, di, df):
        """Com a visão pedida, liga o registro de fluxos do `_gz_ref` e
        devolve a visão desta empresa junto (chave privada `_visao`)."""
        if not self.env.context.get("gz_caminho_visao"):
            return super()._caminho_empresa(emp, di, df)
        fluxos = []
        res = super(GzCaminhoVisao, self.with_context(gz_caminho_fluxos=fluxos)
                    )._caminho_empresa(emp, di, df)
        res["_fluxos"] = fluxos
        return res

    def _montar_caminho(self, por_empresa, empresa_ids, di, df):
        fluxos = {eid: d.pop("_fluxos", None) for eid, d in por_empresa.items()}
        resultado = super()._montar_caminho(por_empresa, empresa_ids, di, df)
        resultado["do_resultado_ao_caixa"] = self._gz_explicar_contador(
            resultado.get("do_resultado_ao_caixa") or [])
        resultado["sem_efeito_caixa"], resultado["operacoes_entre_empresas"] = \
            self._gz_sem_efeito_explicado(resultado.get("sem_efeito_caixa") or [],
                                          por_empresa)
        if not self.env.context.get("gz_caminho_visao") or None in fluxos.values():
            return resultado
        resultado["visao"] = self._gz_visao(por_empresa, fluxos, di, df,
                                            resultado)
        return resultado

    # ── registro dos fluxos ─────────────────────────────────────────
    def _gz_ref(self, ctx, sigla, valor, linha=None, empresa_par=None):
        fluxos = self.env.context.get("gz_caminho_fluxos")
        if fluxos is not None and ctx.get("fluxos") is None and "refs" in ctx:
            ctx["fluxos"] = fluxos
        return super()._gz_ref(ctx, sigla, valor, linha=linha,
                               empresa_par=empresa_par)

    # ── visão ───────────────────────────────────────────────────────
    def _gz_visao(self, por_empresa, fluxos, di, df, resultado):
        empresas = self.env["res.company"].sudo().browse(list(por_empresa))
        selecionadas = set(empresas.ids)
        por_parceiro = {c.partner_id.commercial_partner_id.id: c
                        for c in self.env["res.company"].sudo().search([])}
        curto = {c.id: self._gz_nome_curto(c) for c in self.env["res.company"].sudo().search([])}
        fluxos_ok = {eid: [self._gz_fluxo(f, eid, por_parceiro) for f in lista]
                     for eid, lista in fluxos.items()}
        tempo = self._gz_linha_do_tempo(empresas, di, df)
        blocos = {}
        for eid, d in por_empresa.items():
            blocos[eid] = self._gz_bloco(
                fluxos_ok[eid], d, curto, di, df, nome=curto.get(eid),
                extrato=d.get("extrato_x_contabil") or [], tempo=tempo.get(eid))
        grupo = None
        if len(por_empresa) > 1:
            todos = [f for lista in fluxos_ok.values() for f in lista]
            soma = {"saldo_inicial": sum(d["saldo_inicial"] for d in por_empresa.values()),
                    "saldo_final_calculado": sum(d["saldo_final_calculado"]
                                                 for d in por_empresa.values()),
                    "saldo_final_real": sum(d["saldo_final_real"]
                                            for d in por_empresa.values())}
            extrato = [x for d in por_empresa.values() for x in (d.get("extrato_x_contabil") or [])]
            grupo = self._gz_bloco(todos, soma, curto, di, df, nome=_("o grupo"),
                                   selecionadas=selecionadas, extrato=extrato,
                                   tempo=tempo.get("grupo"))
        alvo = grupo or blocos[next(iter(blocos))]
        todos = [f for lista in fluxos_ok.values() for f in lista]
        visao = {
            "empresas": {eid: b for eid, b in blocos.items()},
            "grupo": grupo,
            "destinatarios": self._gz_destinatarios(
                todos, selecionadas if grupo else set()),
            "alertas": self._gz_alertas(todos, alvo, blocos, por_empresa, curto),
            "linha_do_tempo": tempo,
            "corte": self._gz_aviso_corte(di),
            "periodo_texto": self._gz_periodo_texto(di, df),
        }
        if self.env.context.get("gz_caminho_comparar"):
            visao["comparacao"] = self._gz_comparar(por_empresa, di, df, visao)
        return visao

    def _gz_nome_curto(self, empresa):
        """"CONVSUL ... (FOR)" → "FOR"; sem sigla, o nome."""
        nome = empresa.name or ""
        if nome.endswith(")") and "(" in nome:
            return nome[nome.rindex("(") + 1:-1]
        return nome

    def _gz_fluxo(self, f, eid, por_parceiro):
        """O fluxo com o que a visão precisa: lado, parceiro, empresa do
        outro lado (intragrupo), produto, documento."""
        linha, doc, pag = f["linha"], f["documento"], f["pagamento"]
        parceiro = self.env["res.partner"]
        for origem in (linha, doc, pag):
            if origem and origem.partner_id:
                parceiro = origem.partner_id.commercial_partner_id
                break
        pagador = (pag.partner_id.commercial_partner_id
                   if pag and pag.partner_id else parceiro)
        outra = f["empresa_par"]
        if f["sigla"] in ("MUT", "TRF") and not outra and parceiro:
            outra = por_parceiro.get(parceiro.id)
        if outra and outra.id == eid:
            outra = None
        # Quem recebeu (ou pagou) de verdade é a contraparte do EXTRATO
        # (10/10/2026, setembro real): o PIX do lote em Içara foi para o
        # vendedor, o salário da filial para a empregada, a CERMOFUL pagou
        # na conta da matriz. Isso não circulou entre as empresas: saiu do
        # grupo (ou entrou nele) por conta de uma delas.
        por_conta = bool(f["sigla"] in ("MUT", "TRF") and pag and pag.partner_id
                         and pagador.id not in por_parceiro)
        produto = linha.product_id if linha else self.env["product.product"]
        return {
            "sigla": f["sigla"], "valor": f["valor"], "empresa": eid,
            "linha_id": linha.id if linha else False,
            "pagamento_id": pag.id if pag else False,
            "documento": doc, "pagamento": pag,
            "parceiro": parceiro, "pagador": pagador, "produto": produto,
            "outra": outra if f["sigla"] in ("MUT", "TRF") and not por_conta else None,
            "por_conta": por_conta,
            "empresa_ref": outra if f["sigla"] in ("MUT", "TRF") else None,
            "em_nome_de": f.get("em_nome_de"),
        }

    def _gz_chave(self, f, curto):
        """(lado, chave, rótulo, detalhe) da linha deste fluxo."""
        lado = "entradas" if f["valor"] > 0 else "saidas"
        sigla = f["sigla"]
        if f.get("por_conta"):
            ref = f.get("empresa_ref")
            nome = curto.get(ref.id, ref.name) if ref else _("outra empresa")
            quem = f["pagador"].name if f["pagador"] else _("sem parceiro")
            if lado == "entradas":
                return lado, "EM_NOME", _("Recebido em nome de outra empresa do grupo"), \
                    _("de %(q)s, em nome da %(e)s") % {"q": quem, "e": nome}
            return lado, "POR_CONTA", _("Pago por conta de outra empresa do grupo"), \
                _("pago a %(q)s, por conta da %(e)s") % {"q": quem, "e": nome}
        if f["outra"]:
            nome = curto.get(f["outra"].id, f["outra"].name)
            if lado == "entradas":
                return lado, "GRUPO", _("Recebido de outras empresas do grupo"), \
                    _("Recebido de %s") % nome
            return lado, "GRUPO", _("Enviado para outras empresas do grupo"), \
                _("Enviado para %s") % nome
        tabela = ENTRADAS if lado == "entradas" else SAIDAS
        chave, rotulo = tabela.get(sigla, ("OUTRAS", _("Outras entradas") if lado == "entradas"
                                           else _("Outras saídas")))
        return lado, chave, rotulo, self._gz_detalhe(f, chave)

    def _gz_detalhe(self, f, chave):
        produto, parceiro = f["produto"], f["parceiro"]
        if chave == "REC":
            selo = {"RECN": _("com nota"), "RECR": _("sem nota")}.get(
                _prefixo(produto), _("sem produto"))
            nome = parceiro.name if parceiro else _("sem cooperativa")
            if f["em_nome_de"]:
                nome += _(" (recebido em nome da %s)") % self._gz_nome_curto(f["em_nome_de"])
            return "%s · %s" % (nome, selo)
        if chave == "IMPOSTOS":
            return self._gz_grupo_imposto(f)
        if chave == "UNIDADE":
            return ROTULO_UNIDADE.get(f["sigla"], f["sigla"])
        if chave == "SOCIO":
            return _("pago a %s") % (f["pagador"].name if f["pagador"] else _("sem destinatário"))
        if chave in ("SEM_DOC", "CONC", "NC", "SEM_EXTRATO", "TRF_SEM_PAR"):
            return parceiro.name if parceiro else _("sem parceiro")
        return _nome_produto(produto) or (parceiro.name if parceiro else _("sem produto"))

    def _gz_grupo_imposto(self, f):
        nome = _nome_produto(f["produto"]).lower()
        if "parcelamento" in nome:
            return IMP_PARCEL
        if "reten" in nome or "irrf da folha" in nome:
            return IMP_RETIDO
        if "pago a maior" in nome:
            return IMP_MAIOR
        doc = f["documento"] or f["pagamento"]
        if doc and doc.line_ids.filtered(lambda l: _prefixo(l.product_id) == "CONT"):
            return IMP_ATRASO
        return IMP_MES

    def _gz_bloco(self, fluxos, d, curto, di, df, nome, selecionadas=None,
                  extrato=None, tempo=None):
        """Os quatro números, a frase e as linhas de entradas e saídas.
        `selecionadas` (só no Grupo): o que vai e volta entre elas sai de
        "entrou/saiu" e vai para "circulou"."""
        selecionadas = selecionadas or set()
        acum = {"entradas": {}, "saidas": {}}
        implantacao = ajustes = circulou = 0.0
        pares = defaultdict(lambda: {"enviado": 0.0, "recebido": 0.0, "ids": []})
        for f in fluxos:
            if f["sigla"] == "IMPL":
                implantacao += f["valor"]
                continue
            if f["sigla"] in AJUSTES:
                ajustes += f["valor"]
                continue
            if f["outra"] and f["outra"].id in selecionadas:
                circulou += f["valor"]
                de, para = ((f["outra"].id, f["empresa"]) if f["valor"] > 0
                            else (f["empresa"], f["outra"].id))
                par = pares[(de, para)]
                par["recebido" if f["valor"] > 0 else "enviado"] += abs(f["valor"])
                if f["linha_id"]:
                    par["ids"].append(f["linha_id"])
                continue
            lado, chave, rotulo, detalhe = self._gz_chave(f, curto)
            item = acum[lado].setdefault(chave, {
                "chave": chave, "rotulo": rotulo, "valor": 0.0, "ids": set(),
                "pagamentos": set(), "detalhe": defaultdict(lambda: [0.0, set()]),
                "parceiros": defaultdict(lambda: [0.0, set()])})
            item["valor"] += f["valor"]
            if f["linha_id"]:
                item["ids"].add(f["linha_id"])
            if f["pagamento_id"]:
                item["pagamentos"].add(f["pagamento_id"])
            det = item["detalhe"][detalhe]
            det[0] += f["valor"]
            if f["linha_id"]:
                det[1].add(f["linha_id"])
            # Na retirada do sócio, o destinatário é o SÓCIO (quem leva o
            # dinheiro); quem recebeu o PIX ou o cheque fica no detalhe.
            quem = f["pagador"] if f.get("por_conta") else f["parceiro"]
            nome_p = quem.name if quem else _("(sem parceiro)")
            par_p = item["parceiros"][nome_p]
            par_p[0] += f["valor"]
            if f["linha_id"]:
                par_p[1].add(f["linha_id"])
        for chave in SEMPRE_SAIDAS:
            if chave not in acum["saidas"]:
                acum["saidas"][chave] = {
                    "chave": chave, "rotulo": dict(SAIDAS.values())[chave],
                    "valor": 0.0, "ids": set(), "pagamentos": set(),
                    "detalhe": {}, "parceiros": {}}
        entrou = sum(i["valor"] for i in acum["entradas"].values())
        saiu = sum(i["valor"] for i in acum["saidas"].values())
        inicial = d["saldo_inicial"]
        final = d["saldo_final_calculado"]
        diffs = [x for x in (extrato or []) if abs(x.get("diferenca") or 0.0) >= 0.005]
        bloco = {
            "nome": nome, "inicial": round(inicial, 2),
            "implantacao": round(implantacao, 2), "entrou": round(entrou, 2),
            "saiu": round(saiu, 2), "circulou": round(circulou, 2),
            "ajustes": round(ajustes, 2), "final": round(final, 2),
            "final_real": round(d["saldo_final_real"], 2),
            "variacao_pct": (round((final - inicial) / abs(inicial) * 100, 1)
                             if abs(inicial) >= 0.01 else None),
            "fecha": abs(inicial + implantacao + entrou + saiu + circulou + ajustes
                         - final) < 0.01,
            "extrato_diferencas": diffs,
            "entradas": self._gz_linhas(acum["entradas"], entrou),
            "saidas": self._gz_linhas(acum["saidas"], saiu),
            "pares": [{"de": curto.get(de, de), "para": curto.get(para, para),
                       "enviado": round(p["enviado"], 2),
                       "recebido": round(p["recebido"], 2),
                       "diferenca": round(p["recebido"] - p["enviado"], 2),
                       "ids": sorted(set(p["ids"]))}
                      for (de, para), p in sorted(pares.items())],
            "negativo": (tempo or {}).get("negativos") or [],
        }
        bloco["frase"] = _(
            "%(p)s %(n)s começou com %(i)s, recebeu %(e)s, pagou %(s)s e "
            "terminou com %(f)s.") % {
                "p": self._gz_periodo_texto(di, df), "n": nome,
                "i": _brl(inicial + implantacao), "e": _brl(entrou),
                "s": _brl(-saiu), "f": _brl(final)}
        if abs(circulou) >= 0.005 or bloco["pares"]:
            bloco["frase"] += " " + _(
                "Entre as empresas do grupo circularam %s (líquido).") % _brl(circulou)
        return bloco

    def _gz_linhas(self, itens, total):
        """Linhas ordenadas do maior para o menor, com % do total, a
        quantidade de lançamentos e os maiores destinatários."""
        linhas = []
        for item in itens.values():
            top = TOP_LINHA.get(item["chave"], 5)
            parceiros = sorted(item["parceiros"].items(), key=lambda kv: -abs(kv[1][0]))
            detalhe = sorted(item["detalhe"].items(), key=lambda kv: -abs(kv[1][0]))
            linhas.append({
                "chave": item["chave"], "rotulo": item["rotulo"],
                "valor": round(item["valor"], 2),
                "pct": round(item["valor"] / total * 100, 1) if abs(total) >= 0.01 else 0.0,
                "qtd": len(item["pagamentos"]) or len(item["ids"]),
                "ids": sorted(item["ids"]),
                "detalhe": [{"rotulo": r, "valor": round(v[0], 2), "ids": sorted(v[1])}
                            for r, v in detalhe if abs(v[0]) >= 0.005],
                "destinatarios": [{"nome": n, "valor": round(v[0], 2), "ids": sorted(v[1])}
                                  for n, v in parceiros[:top] if abs(v[0]) >= 0.005],
            })
        linhas.sort(key=lambda l: -abs(l["valor"]))
        return linhas

    def _gz_destinatarios(self, fluxos, selecionadas):
        """Os parceiros que mais receberam dinheiro, somando as naturezas,
        com a natureza principal de cada um. Fora: o que circulou dentro
        do grupo, os ajustes e a implantação."""
        acum = {}
        rotulos = dict((k, r) for k, r in SAIDAS.values())
        for f in fluxos:
            if f["valor"] >= 0 or f["sigla"] in AJUSTES + ("IMPL",):
                continue
            if f["outra"] and f["outra"].id in selecionadas:
                continue
            quem = f["pagador"] if f.get("por_conta") else f["parceiro"]
            if not quem:
                continue
            item = acum.setdefault(quem.id, {"nome": quem.name, "valor": 0.0,
                                             "naturezas": defaultdict(float), "ids": set()})
            item["valor"] += f["valor"]
            chave = SAIDAS.get(f["sigla"], ("OUTRAS", _("Outras saídas")))[0]
            if f["outra"]:
                chave = "GRUPO"
            elif f.get("por_conta"):
                chave = "POR_CONTA"
            item["naturezas"][chave] += f["valor"]
            if f["linha_id"]:
                item["ids"].add(f["linha_id"])
        saida = []
        for item in sorted(acum.values(), key=lambda i: i["valor"])[:TOP_GERAL]:
            principal = min(item["naturezas"].items(), key=lambda kv: kv[1])[0]
            saida.append({"nome": item["nome"], "valor": round(item["valor"], 2),
                          "natureza": rotulos.get(principal, {
                              "GRUPO": _("Enviado para outras empresas do grupo"),
                              "POR_CONTA": _("Pago por conta de outra empresa do grupo"),
                          }.get(principal, principal)),
                          "ids": sorted(item["ids"])})
        return saida

    # ── alertas em linguagem simples ────────────────────────────────
    def _gz_alertas(self, fluxos, alvo, blocos, por_empresa, curto):
        alertas = []

        def somar(filtro):
            itens = [f for f in fluxos if filtro(f)]
            return (sum(f["valor"] for f in itens),
                    sorted({f["linha_id"] for f in itens if f["linha_id"]}))

        def add(valor, ids, texto, nivel="aviso"):
            if abs(valor) >= 0.005:
                alertas.append({"texto": texto % _brl(abs(valor)),
                                "valor": round(valor, 2), "ids": ids, "nivel": nivel})

        v, ids = somar(lambda f: f["sigla"] == "INV" and f["valor"] < 0 and not (
            f["documento"] and f["documento"].is_invoice(include_receipts=True)))
        add(v, ids, _("%s saíram para obras e equipamentos sem nota fiscal."), "perigo")
        v, ids = somar(lambda f: f["sigla"] == "CONT" and f["valor"] < 0)
        add(v, ids, _("%s pagos em multas e juros por atraso — dinheiro perdido."), "perigo")
        v, ids = somar(lambda f: f["sigla"] == "PLAB" and f["valor"] < 0
                       and "fora da folha" in _nome_produto(f["produto"]).lower())
        add(v, ids, _("%s pagos a empregados fora da folha."), "perigo")
        v, ids = somar(lambda f: f["sigla"] == "REC" and f["valor"] > 0
                       and _prefixo(f["produto"]) == "RECR")
        add(v, ids, _("%s de receita sem nota fiscal."))
        v, ids = somar(lambda f: f["sigla"] == "ABERTO" and f["valor"] < 0)
        add(v, ids, _("%s pagos sem a nota conciliada — falta ligar o pagamento à nota."))
        v, ids = somar(lambda f: f["sigla"] == "NC")
        add(v, ids, _("%s sem categoria (não classificado)."))
        for eid, bloco in blocos.items():
            negativos = bloco.get("negativo") or []
            if negativos:
                pior = min(negativos, key=lambda n: n["saldo"])
                alertas.append({
                    "texto": _("%(e)s ficou com saldo negativo em %(n)s dia(s); o pior "
                               "foi %(v)s em %(d)s.") % {
                                   "e": curto.get(eid), "n": len(negativos),
                                   "v": _brl(pior["saldo"]), "d": pior["data_br"]},
                    "valor": round(pior["saldo"], 2), "ids": [], "nivel": "perigo"})
            for x in bloco.get("extrato_diferencas") or []:
                alertas.append({
                    "texto": _("%(e)s — %(j)s: extrato %(x)s × contábil %(c)s.") % {
                        "e": curto.get(eid), "j": x["diario"], "x": _brl(x["extrato"]),
                        "c": _brl(x["contabil"])},
                    "valor": x["diferenca"], "ids": [], "nivel": "perigo"})
        return alertas

    # ── linha do tempo do saldo ─────────────────────────────────────
    def _gz_linha_do_tempo(self, empresas, di, df):
        """Saldo diário de banco + caixa por empresa (e do Grupo), com os
        dias de saldo negativo."""
        AML = self.env["account.move.line"].sudo()
        liq = self.env["account.account"].sudo().search([("account_type", "=", "asset_cash")])
        saida, soma_grupo = {}, defaultdict(float)
        dias = [di + timedelta(days=n) for n in range((df - di).days + 1)]
        for emp in empresas:
            base = [("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                    ("account_id", "in", liq.ids)]
            inicial = sum(AML.search(base + [("date", "<", di)]).mapped("balance"))
            por_dia = defaultdict(float)
            for data, valor in AML._read_group(
                    base + [("date", ">=", di), ("date", "<=", df)],
                    ["date:day"], ["balance:sum"]):
                por_dia[fields.Date.to_date(data)] += valor or 0.0
            saldo, pontos = inicial, []
            for dia in dias:
                saldo += por_dia.get(dia, 0.0)
                pontos.append({"data": str(dia), "saldo": round(saldo, 2)})
                soma_grupo[dia] += saldo
            saida[emp.id] = self._gz_tempo(pontos)
        if len(empresas) > 1:
            saida["grupo"] = self._gz_tempo([{"data": str(d), "saldo": round(soma_grupo[d], 2)}
                                             for d in dias])
        return saida

    @staticmethod
    def _gz_tempo(pontos):
        negativos = [dict(p, data_br="%s/%s" % (p["data"][8:10], p["data"][5:7]))
                     for p in pontos if p["saldo"] < -0.004]
        return {"pontos": pontos, "negativos": negativos}

    # ── corte, período, comparação ──────────────────────────────────
    def _gz_corte(self):
        valor = self.env["ir.config_parameter"].sudo().get_param(
            "gz_fin.data_corte", CORTE_PADRAO)
        return fields.Date.to_date(valor or CORTE_PADRAO)

    def _gz_aviso_corte(self, di):
        corte = self._gz_corte()
        if di >= corte:
            return False
        anterior = corte - timedelta(days=1)
        return _("%(m)s é mês de abertura: os números anteriores a %(c)s entram pela "
                 "conta 999999 (saldos de implantação).") % {
                     "m": MESES[anterior.month - 1].capitalize(),
                     "c": corte.strftime("%d/%m/%Y")}

    @staticmethod
    def _gz_mes_inteiro(di, df):
        return di.day == 1 and (df + timedelta(days=1)).day == 1

    def _gz_periodo_texto(self, di, df):
        if self._gz_mes_inteiro(di, df) and di.month == df.month and di.year == df.year:
            return _("Em %(m)s de %(a)s") % {"m": MESES[di.month - 1], "a": di.year}
        return _("De %(i)s a %(f)s") % {"i": di.strftime("%d/%m/%Y"),
                                        "f": df.strftime("%d/%m/%Y")}

    def _gz_periodo_nome(self, di, df):
        """"setembro de 2026" ou "01/08/2026 a 31/08/2026"."""
        if self._gz_mes_inteiro(di, df) and di.month == df.month and di.year == df.year:
            return "%s de %s" % (MESES[di.month - 1], di.year)
        return "%s a %s" % (di.strftime("%d/%m/%Y"), df.strftime("%d/%m/%Y"))

    def _gz_periodo_anterior(self, di, df):
        if self._gz_mes_inteiro(di, df):
            meses = (df.year - di.year) * 12 + df.month - di.month + 1
            ini = di - relativedelta(months=meses)
            return ini, di - timedelta(days=1)
        dias = (df - di).days + 1
        return di - timedelta(days=dias), di - timedelta(days=1)

    def _gz_comparar(self, por_empresa, di, df, visao):
        ini, fim = self._gz_periodo_anterior(di, df)
        corte = self._gz_corte()
        if ini < corte:
            return {"disponivel": False, "inicio": str(ini), "fim": str(fim),
                    "motivo": _("Sem base de comparação: o período anterior começa antes "
                                "do corte de %s.") % corte.strftime("%d/%m/%Y")}
        anterior = self.with_context(gz_caminho_comparar=False).gz_caminho(
            list(por_empresa), ini, fim, visao=True)
        ant = anterior.get("visao") or {}

        def mapa(bloco):
            if not bloco:
                return {}
            out = {"entrou": bloco["entrou"], "saiu": bloco["saiu"], "final": bloco["final"]}
            for lado in ("entradas", "saidas"):
                for l in bloco[lado]:
                    out["%s:%s" % (lado, l["chave"])] = l["valor"]
            return out

        def marcar(bloco, bloco_ant):
            antes = mapa(bloco_ant)
            for lado in ("entradas", "saidas"):
                for l in bloco[lado]:
                    v = antes.get("%s:%s" % (lado, l["chave"]))
                    l["anterior"] = v
                    l["variacao"] = round(l["valor"] - v, 2) if v is not None else None
            bloco["anterior"] = {k: antes.get(k) for k in ("entrou", "saiu", "final")}

        if visao.get("grupo") and ant.get("grupo"):
            marcar(visao["grupo"], ant["grupo"])
        for eid, bloco in visao["empresas"].items():
            marcar(bloco, (ant.get("empresas") or {}).get(eid))
        return {"disponivel": True, "inicio": str(ini), "fim": str(fim),
                "periodo_texto": self._gz_periodo_nome(ini, fim)}

    # ── sem efeito em caixa, explicado (item 3.3) ───────────────────
    TIPOS_SEM_EFEITO = (("MUT", "mútuo"), ("TRF", "transferência"), ("SOC", "sócio"),
                        ("TRIB", "tributo"), ("FINAN", "financiamento"),
                        ("INV", "investimento"))

    def _gz_sem_efeito_explicado(self, itens, por_empresa):
        """Cada item ganha parceiro, tipo e lupa; as duas pontas da mesma
        operação entre empresas do grupo saem lado a lado."""
        Move = self.env["account.move"].sudo()
        por_nome = {d["empresa"]: eid for eid, d in por_empresa.items()}
        Move = Move.with_context(active_test=False)
        empresas = self.env["res.company"].sudo().browse(list(por_empresa))
        curto = {c.id: self._gz_nome_curto(c) for c in empresas}
        por_parceiro = {c.partner_id.commercial_partner_id.id: c
                        for c in self.env["res.company"].sudo().search([])}
        saida = []
        for x in itens:
            eid = por_nome.get(x.get("empresa"))
            mov = Move.browse(x["move_id"]).exists() if x.get("move_id") else Move
            parceiros = mov.line_ids.mapped("partner_id.commercial_partner_id")
            siglas = set()
            for l in mov.line_ids:
                sig = l.account_id.gz_sigla_gerencial or _prefixo(l.product_id)
                if sig:
                    siglas.add(sig)
            tipo = " + ".join(r for s, r in self.TIPOS_SEM_EFEITO if s in siglas) or \
                _("reclassificação")
            if mov.reversed_entry_id or "estorno" in (mov.ref or "").lower():
                tipo = _("estorno")
            elif "compensa" in (mov.ref or "").lower():
                tipo = _("compensação") + (" (%s)" % tipo if tipo else "")
            outra = next((por_parceiro[p.id] for p in parceiros
                          if p.id in por_parceiro and por_parceiro[p.id].id != eid), None)
            credor = bool(mov.line_ids.filtered(
                lambda l: l.debit and (l.account_id.with_company(eid).code or "").startswith("1")
                and l.partner_id.commercial_partner_id.id in por_parceiro))
            saida.append(dict(
                x, empresa_curta=curto.get(eid, x.get("empresa")),
                parceiro=", ".join(p.name for p in parceiros[:3]) if parceiros else "",
                tipo=tipo, move_id=mov.id or False, ids=mov.line_ids.ids,
                outra=outra.id if outra else False, credor=credor, eid=eid))
        operacoes, usados = [], set()
        for i, a in enumerate(saida):
            if i in usados or not a["outra"]:
                continue
            for j in range(i + 1, len(saida)):
                b = saida[j]
                if j in usados or b["eid"] != a["outra"] or b["outra"] != a["eid"]:
                    continue
                if abs(a["valor"] - b["valor"]) >= 0.005:
                    continue
                if abs((fields.Date.to_date(a["data"]) - fields.Date.to_date(b["data"])).days) > 5:
                    continue
                de, para = (a, b) if a["credor"] or not b["credor"] else (b, a)
                usados |= {i, j}
                a["par"] = b["documento"]
                b["par"] = a["documento"]
                operacoes.append({
                    "de": de["empresa_curta"], "para": para["empresa_curta"],
                    "valor": a["valor"], "texto": _("%(d)s → %(p)s, %(v)s — %(r)s") % {
                        "d": de["empresa_curta"], "p": para["empresa_curta"],
                        "v": _brl(a["valor"]), "r": (de.get("ref") or para.get("ref") or "")[:120]},
                    "itens": [de["documento"], para["documento"]],
                    "ids": de["ids"] + para["ids"]})
                break
        return saida, operacoes

    # ── para o contador ─────────────────────────────────────────────
    EXPLICA = (
        ("Resultado do período", "O lucro (ou prejuízo) da DRE gerencial: receitas menos "
         "custos e despesas do período, recebidos ou não."),
        ("Competência x caixa", "Diferença entre o que foi vendido ou gasto no período e o "
         "que de fato entrou ou saiu do banco: notas a receber, contas a pagar, retenções."),
        ("dos quais", "Pagamentos e recebimentos que saíram do banco sem a nota ligada a eles."),
        ("Variação do caixa", "Quanto o saldo de banco e caixa mudou do início ao fim do "
         "período."),
    )

    def _gz_explicar_contador(self, linhas):
        saida = []
        for item in linhas:
            explicacao = next((t for chave, t in self.EXPLICA
                               if chave.lower() in (item.get("rotulo") or "").lower()), "")
            saida.append(dict(item, explicacao=explicacao))
        return saida
