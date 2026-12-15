# -*- coding: utf-8 -*-
"""Indicadores de Resultado e Indicadores de Caixa (21/09/2026).

Estende o MESMO motor da DRE gerencial e do Caminho do Dinheiro. Nenhum
número é recalculado por fora: cada indicador é uma razão entre linhas
que os dois relatórios já produzem — por isso a tela e o MCP sempre
concordam, e o clique leva aos mesmos lançamentos.

POR QUE DOIS RELATÓRIOS
=======================
Uma empresa pode ter lucro e não gerar caixa. O DRE diz quanto a
empresa GANHOU; o caixa diz para onde o dinheiro FOI. Na GPR de
setembro/2026: resultado de R$ 28 mil, saldo de R$ 2,7 mil — a operação
converteu 98% do lucro em caixa, e o dinheiro saiu depois, para outras
unidades e para o sócio.

COLUNAS
=======
Razão não se soma. Cada coluna (uma por empresa, mais o Grupo) roda o
motor com o seu próprio conjunto de empresas e calcula as razões a
partir dos valores absolutos daquela coluna. No Grupo, mútuos e
transferências entre as empresas selecionadas se anulam por soma.
"""
import json

from odoo import _, api, models

#: Semáforo — PONTO DE PARTIDA, não padrão de setor. Ajustável pelo
#: parâmetro `gz_fin.semaforo` (JSON com o mesmo formato).
#: (verde, amarelo, sentido): "maior" = quanto maior, melhor.
SEMAFORO_PADRAO = {
    "conversao_caixa": [0.80, 0.50, "maior"],
    "receita_sem_nota": [0.05, 0.15, "menor"],
    "autonomia_caixa": [30, 15, "maior"],
    "retiradas_resultado": [0.50, 0.80, "menor"],
    "margem_caixa_livre": [0.20, 0.05, "maior"],
    # Custo assistencial ÷ receita. Menor é melhor; ponto de partida.
    "sinistralidade": [0.60, 0.75, "menor"],
}

CONTAS_TRIB_RECUPERAR = ("1.01.02.03.90,1.01.02.03.93,1.01.02.03.94,"
                         "1.01.02.03.95,1.01.02.03.96,1.01.02.03.97")


def _div(a, b):
    return (a / b) if b else None


class GzRelatorioGerencialIndicadores(models.AbstractModel):
    _inherit = "gz.relatorio.gerencial"

    # ── utilidades ──────────────────────────────────────────────────
    @staticmethod
    def _gz_v(dados, chave):
        for l in dados["linhas"]:
            if l["chave"] == chave:
                return l["grupo"]
        return 0.0

    # `_gz_ids`, NUNCA `_ids` (21/09/2026). `_ids` é atributo reservado
    # do BaseModel — guarda os ids do recordset. Um método com esse nome
    # derrubou a atualização com "attribute '_ids' is read-only", e com o
    # código no disco o servidor nem sobe. Todo auxiliar leva `_gz_`.
    @staticmethod
    def _gz_ids(dados, *chaves):
        out = []
        for l in dados["linhas"]:
            if l["chave"] in chaves:
                out += l.get("ids") or []
        return out

    @staticmethod
    def _gz_det(dados, chave, trecho):
        for l in dados["linhas"]:
            if l["chave"] == chave:
                return sum(d["grupo"] for d in l.get("detalhe", [])
                           if trecho in d["rotulo"])
        return 0.0

    def _colunas(self, empresa_ids):
        cols = [(eid, [eid]) for eid in empresa_ids]
        if len(empresa_ids) > 1:
            cols.append(("grupo", list(empresa_ids)))
        return cols

    def _semaforo(self, chave, valor):
        if valor is None:
            return None
        regras = dict(SEMAFORO_PADRAO)
        try:
            regras.update(json.loads(self.env["ir.config_parameter"].sudo()
                                     .get_param("gz_fin.semaforo", "{}")))
        except ValueError:
            pass
        if chave not in regras:
            return None
        verde, amarelo, sentido = regras[chave]
        if sentido == "maior":
            return ("verde" if valor >= verde else
                    "amarelo" if valor >= amarelo else "vermelho")
        return ("verde" if valor <= verde else
                "amarelo" if valor <= amarelo else "vermelho")

    def _saldo_prefixos(self, empresa_ids, df, prefixos):
        total = 0.0
        AML = self.env["account.move.line"].sudo()
        for emp in self.env["res.company"].sudo().browse(empresa_ids):
            contas = self._contas_por_prefixo(emp, prefixos)
            total += sum(AML.search([
                ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id", "in", contas.ids),
                ("date", "<=", df)]).mapped("balance"))
        return total

    def _saldo_sigla(self, empresa_ids, df, sigla):
        return sum(self.env["account.move.line"].sudo().search([
            ("company_id", "in", empresa_ids), ("parent_state", "=", "posted"),
            ("account_id.gz_sigla_gerencial", "=", sigla),
            ("date", "<=", df)]).mapped("balance"))

    def _retiradas(self, empresa_ids, di, df):
        """Retiradas do sócio no período: débitos em conta [SOC] de PL."""
        return sum(self.env["account.move.line"].sudo().search([
            ("company_id", "in", empresa_ids), ("parent_state", "=", "posted"),
            ("account_id.gz_sigla_gerencial", "=", "SOC"),
            ("account_id.account_type", "=", "equity"),
            ("date", ">=", di), ("date", "<=", df)]).mapped("debit"))

    def _montar(self, relatorio, empresa_ids, di, df, colunas, indicadores,
                alertas, extra=None):
        nomes = {eid: n for eid, n in
                 self.env["res.company"].sudo().browse(empresa_ids)
                 .mapped(lambda c: (c.id, c.display_name))}
        out = {"relatorio": relatorio,
               "periodo": {"inicio": str(di), "fim": str(df)},
               "empresas": nomes, "indicadores": [], "alertas": alertas}
        for chave, rotulo, formula, unidade in indicadores:
            item = {"chave": chave, "rotulo": rotulo, "formula": formula,
                    "unidade": unidade, "por_empresa": {}, "grupo": None,
                    "semaforo": {}, "ids": []}
            for col, valores in colunas.items():
                v, ids = valores[chave]
                if col == "grupo":
                    item["grupo"] = v
                    item["semaforo"]["grupo"] = self._semaforo(chave, v)
                    item["ids"] = ids
                else:
                    item["por_empresa"][col] = v
                    item["semaforo"][col] = self._semaforo(chave, v)
                    if "grupo" not in colunas:
                        item["grupo"] = v
                        item["ids"] = ids
            out["indicadores"].append(item)
        if extra:
            out.update(extra)
        return out

    def _alertas_comuns(self, empresa_ids, di, df, dre, retiradas,
                        mut_liquido=0.0, caixa_gerado=0.0):
        """Os três alertas: qualidade do dado, sócio, unidade × grupo."""
        al = []
        for a in dre.get("avisos", []):
            al.append({"tipo": "qualidade", "texto": a})
        if any("Lucro Real sem tributo" in a or "Simples sem DAS" in a
               for a in dre.get("avisos", [])):
            al.append({"tipo": "qualidade", "texto": _(
                "A margem líquida está superestimada: o resultado está "
                "antes dos tributos do período.")})
        plab = self._gz_v(dre, "PLAB")
        if retiradas > 0 and not plab:
            al.append({"tipo": "socio", "texto": _(
                "Remuneração do sócio só por distribuição: R$ %.2f de "
                "retiradas e nenhum pró-labore no período. Distribuição "
                "de lucro é isenta, mas o sócio que trabalha na empresa "
                "deve ter pró-labore, com INSS — vale validar com a "
                "contabilidade.") % retiradas})
        if len(empresa_ids) == 1 and mut_liquido:
            pct = _div(abs(mut_liquido), caixa_gerado)
            al.append({"tipo": "grupo", "texto": _(
                "Nesta unidade, o mútuo movimentou R$ %(v).2f%(p)s. No "
                "consolidado do grupo ele se anula — selecione todas as "
                "empresas para o retrato do grupo.") % {
                    "v": abs(mut_liquido),
                    "p": (_(" (%.0f%% do caixa gerado)") % (pct * 100))
                    if pct else ""}})
        return al

    # ── Indicadores de Resultado ────────────────────────────────────
    @api.model
    def gz_indicadores_resultado(self, empresa_ids, di, df):
        # A10: só as empresas do próprio usuário (09/10/2026).
        self._gz_conferir_empresas(empresa_ids)
        definicoes = [
            ("margem_contribuicao", _("Margem de contribuição"),
             _("Margem de contribuição ÷ receita líquida"), "%"),
            ("margem_operacional", _("Margem operacional"),
             _("Resultado operacional ÷ receita líquida"), "%"),
            ("margem_liquida", _("Margem líquida"),
             _("Resultado do período ÷ receita líquida"), "%"),
            ("peso_rede", _("Peso da rede credenciada"),
             _("Rede credenciada ÷ receita de serviços"), "%"),
            ("estrutura_fixa", _("Estrutura fixa"),
             _("Despesas operacionais (pessoal, ocupação, terceiros, "
               "manutenção, veículos, marketing, administrativas, "
               "contingências) ÷ receita de serviços"), "%"),
            ("ponto_equilibrio", _("Ponto de equilíbrio"),
             _("Estrutura fixa ÷ margem de contribuição %"), "R$"),
            ("receita_sem_nota", _("Receita sem nota fiscal"),
             _("Receita [RECR] ÷ receita de serviços"), "%"),
            ("tributos_receita", _("Tributos sobre a receita"),
             _("Impostos sobre a receita ÷ receita de serviços"), "%"),
        ]
        colunas, dre_grupo = {}, None
        for col, ids in self._colunas(empresa_ids):
            d = self.gz_dre(ids, di, df)
            if col == "grupo" or len(empresa_ids) == 1:
                dre_grupo = d
            rec, rl = self._gz_v(d, "REC"), self._gz_v(d, "=RL")
            mc, ro, rp = self._gz_v(d, "=MC"), self._gz_v(d, "=RO"), self._gz_v(d, "=RP")
            estrutura = abs(ro - mc)
            mc_pct = _div(mc, rl)
            colunas[col] = {
                "margem_contribuicao": (_div(mc, rl), self._gz_ids(
                    d, "REC", "DED", "REDE", "MAT")),
                "margem_operacional": (_div(ro, rl), []),
                "margem_liquida": (_div(rp, rl), []),
                "peso_rede": (_div(abs(self._gz_v(d, "REDE")), rec),
                              self._gz_ids(d, "REDE")),
                "estrutura_fixa": (_div(estrutura, rec), self._gz_ids(
                    d, "CLT", "PLAB", "OCUP", "TERC", "MANUT", "VEIC",
                    "MKT", "ADM", "CONT")),
                "ponto_equilibrio": (_div(estrutura, mc_pct) if mc_pct
                                     else None, []),
                "receita_sem_nota": (_div(self._gz_det(d, "REC", "RECR"), rec),
                                     self._gz_ids(d, "REC")),
                "tributos_receita": (_div(abs(self._gz_v(d, "DED")), rec),
                                     self._gz_ids(d, "DED")),
            }
        retiradas = self._retiradas(empresa_ids, di, df)
        alertas = self._alertas_comuns(empresa_ids, di, df, dre_grupo,
                                       retiradas)
        return self._montar("indicadores_resultado", empresa_ids, di, df,
                            colunas, definicoes, alertas)

    # ── Indicadores de Caixa ────────────────────────────────────────
    @api.model
    def gz_indicadores_caixa(self, empresa_ids, di, df):
        # A10: só as empresas do próprio usuário (09/10/2026).
        self._gz_conferir_empresas(empresa_ids)
        definicoes = [
            ("conversao_caixa", _("Conversão do resultado em caixa "
                                  "operacional"),
             _("Caixa gerado pela operação ÷ resultado do período"), "%"),
            ("recebida_faturada", _("Receita recebida × faturada"),
             _("Receita recebida ÷ receita de serviços do DRE"), "%"),
            ("retiradas_resultado", _("Retiradas do sócio ÷ resultado"),
             _("Retiradas do sócio no período ÷ resultado do período"),
             "%"),
            ("autonomia_caixa", _("Autonomia de caixa"),
             _("Saldo final ÷ (saídas operacionais e tributos pagos ÷ "
               "dias do período)"), "dias"),
            ("caixa_preso", _("Caixa preso em tributos a recuperar"),
             _("Retenções a compensar + pagos a maior + municipais a "
               "recuperar, na data final"), "R$"),
            ("caixa_preso_saldo", _("Caixa preso ÷ saldo em conta"),
             _("Tributos a recuperar ÷ saldo final em banco e caixa"),
             "x"),
            ("exposicao_grupo", _("Exposição intragrupo (mútuo líquido)"),
             _("Saldo das contas de mútuo na data final (concedido − "
               "recebido)"), "R$"),
            ("exposicao_saldo", _("Exposição intragrupo ÷ saldo em conta"),
             _("Mútuo líquido ÷ saldo final em banco e caixa"), "x"),
            ("margem_caixa_livre", _("Margem de caixa livre"),
             _("Caixa livre após tributos, sócio e mútuos ÷ receita "
               "recebida"), "%"),
        ]
        dias = (df - di).days + 1
        prefixos = [p.strip() for p in self.env["ir.config_parameter"].sudo()
                    .get_param("gz_fin.contas_tributos_recuperar",
                               CONTAS_TRIB_RECUPERAR).split(",")
                    if p.strip()]
        colunas, cascatas, base_grupo = {}, {}, None
        for col, ids in self._colunas(empresa_ids):
            c = self.gz_caminho(ids, di, df)
            if col == "grupo" or len(empresa_ids) == 1:
                base_grupo = c
            resultado = c["resultado_dre"]
            op = self._gz_v(c, "=OP")
            rec = self._gz_v(c, "REC")
            trib = self._gz_v(c, "TRIB")
            soc = self._gz_v(c, "SOC")
            mut = self._gz_v(c, "MUT")
            fim = c["conferencias"]["saldo_final_calculado"]
            saidas = -sum(self._gz_v(c, k) for k in
                          ("REDE", "MAT", "CLT", "PLAB", "OCUP", "TERC",
                           "MANUT", "VEIC", "MKT", "ADM", "CONT", "FIN",
                           "NOP") if self._gz_v(c, k) < 0)
            saidas += -self._gz_det(c, "TRIB", _("pagos"))
            preso = self._saldo_prefixos(ids, df, prefixos)
            exposicao = self._saldo_sigla(ids, df, "MUT")
            retiradas = -self._gz_det(c, "SOC", _("retiradas"))
            apos_trib = op + trib
            apos_soc = apos_trib + soc
            livre = apos_soc + mut
            demais = (fim - c["linhas"][0]["grupo"]) - livre
            cascatas[col] = [
                ("rec", _("Receita recebida"), rec, self._gz_ids(c, "REC")),
                ("=op", _("= Margem de caixa operacional"), op, []),
                ("trib", _("(−) Tributos pagos, inclusive a maior"), trib,
                 self._gz_ids(c, "TRIB")),
                ("=trib", _("= Margem após tributos"), apos_trib, []),
                ("soc", _("(−) Retiradas do sócio (líquidas de aportes)"),
                 soc, self._gz_ids(c, "SOC")),
                ("=soc", _("= Margem após o sócio — o que ficou na "
                           "empresa"), apos_soc, []),
                ("mut", _("(±) Mútuo líquido com outras unidades — "
                          "continua sendo da empresa, a receber"), mut,
                 self._gz_ids(c, "MUT")),
                ("=livre", _("= Margem de caixa livre"), livre, []),
                ("demais", _("(±) Demais movimentos (investimentos, "
                             "financiamentos, transferências, sem extrato, "
                             "não classificado)"), demais,
                 self._gz_ids(c, "IMPL", "INV", "FINAN", "TRF", "PROPRIA",
                           "EST", "SEM_EXTRATO", "CONC", "NC")),
                ("=var", _("= Variação do caixa no período"), livre + demais,
                 []),
            ]
            colunas[col] = {
                "conversao_caixa": (_div(op, resultado), []),
                "recebida_faturada": (_div(rec, c["receita_dre"]),
                                      self._gz_ids(c, "REC")),
                "retiradas_resultado": (_div(retiradas, resultado),
                                        self._gz_ids(c, "SOC")),
                "autonomia_caixa": (_div(fim, _div(saidas, dias))
                                    if saidas else None, []),
                "caixa_preso": (preso, []),
                "caixa_preso_saldo": (_div(preso, fim), []),
                "exposicao_grupo": (exposicao, self._gz_ids(c, "MUT")),
                "exposicao_saldo": (_div(exposicao, fim), []),
                "margem_caixa_livre": (_div(livre, rec), []),
            }
        dre = self.gz_dre(empresa_ids, di, df)
        alertas = self._alertas_comuns(
            empresa_ids, di, df, dre, self._retiradas(empresa_ids, di, df),
            mut_liquido=self._gz_v(base_grupo, "MUT"),
            caixa_gerado=self._gz_v(base_grupo, "=OP"))
        # Versão de competência do degrau do sócio: quanto do LUCRO fica
        # na empresa depois da distribuição. O mútuo fica fora — não
        # consome lucro.
        rp, rl = self._gz_v(dre, "=RP"), self._gz_v(dre, "=RL")
        ret = self._retiradas(empresa_ids, di, df)
        chave_cascata = "grupo" if "grupo" in cascatas else empresa_ids[0]
        cascata = []
        for i, (ch, rot, _valor, ids) in enumerate(cascatas[chave_cascata]):
            item = {"chave": ch, "rotulo": rot,
                    "subtotal": ch.startswith("="), "ids": ids,
                    "por_empresa": {}, "pct_por_empresa": {}}
            for col, passos in cascatas.items():
                valor, base = passos[i][2], passos[0][2]
                if col == "grupo":
                    item["grupo"], item["pct_grupo"] = valor, _div(valor, base)
                else:
                    item["por_empresa"][col] = valor
                    item["pct_por_empresa"][col] = _div(valor, base)
            if "grupo" not in cascatas:
                item["grupo"] = item["por_empresa"][empresa_ids[0]]
                item["pct_grupo"] = item["pct_por_empresa"][empresa_ids[0]]
            cascata.append(item)
        return self._montar(
            "indicadores_caixa", empresa_ids, di, df, colunas, definicoes,
            alertas, extra={
                "cascata": cascata,
                "margem_apos_socio_competencia": {
                    "rotulo": _("Margem após o sócio, em competência"),
                    "formula": _("(Resultado − retiradas) ÷ receita "
                                 "líquida"),
                    "valor": _div(rp - ret, rl)},
            })
