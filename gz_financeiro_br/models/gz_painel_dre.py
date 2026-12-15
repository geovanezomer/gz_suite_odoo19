# -*- coding: utf-8 -*-
"""Card "DRE Gerencial" no Visão Financeira (21/09/2026).

Mesmo motor e mesmas linhas da DRE gerencial — de "Receita de serviços"
até "= Resultado do período" —, com Grupo, % da receita e a lupa que
abre os lançamentos de cada linha.

AbstractModel, como o `gz.painel.financeiro` original: estender com
`models.Model` derruba o registro inteiro (erro de 21/09/2026).
"""
from dateutil.relativedelta import relativedelta

from odoo import api, models

#: Custo total = custo direto + despesas operacionais.
CUSTOS = ("REDE", "MAT", "CLT", "PLAB", "OCUP", "TERC",
          "MANUT", "VEIC", "MKT", "ADM", "CONT")


class GzPainelDre(models.AbstractModel):
    _inherit = "gz.painel.financeiro"

    def _gz_dre_parametros(self, periodo=None):
        """O MESMO período dos cards (01/10/2026): até o dia de corte, o mês
        anterior; depois, o atual — nas empresas selecionadas que o usuário
        vê. Devolve também se o mês está em andamento."""
        per = self._gz_periodo(periodo)
        permitidas = set(self.env.user.company_ids.ids)
        ids = [i for i in self.env.companies.ids if i in permitidas]
        return ids, per["inicio"], per["fim"], per

    @api.model
    def get_painel_dre(self, periodo=None):
        ids, di, df, per = self._gz_dre_parametros(periodo)
        Motor = self.env["gz.relatorio.gerencial"]
        atual = Motor.gz_dre(ids, di, df)
        # A regra dos cards: janela contra janela, mês em andamento contra o
        # mesmo intervalo, mês fechado contra o anterior inteiro.
        ant_di, ant_df = self._gz_periodo_comparacao(per)
        anterior = {l["chave"]: l["grupo"]
                    for l in Motor.gz_dre(ids, ant_di, ant_df)["linhas"]}
        custo_total = sum(-l["grupo"] for l in atual["linhas"]
                          if l["chave"] in CUSTOS and l["grupo"] < 0)
        linhas = []
        for l in atual["linhas"]:
            valor, antes = l["grupo"], anterior.get(l["chave"], 0.0)
            linhas.append({
                "chave": l["chave"], "rotulo": l["rotulo"], "grupo": valor,
                "pct": l.get("pct_receita"),
                "pct_custo": (round(-valor / custo_total * 100, 1)
                              if l["chave"] in CUSTOS and custo_total
                              else None),
                "anterior": antes,
                # Efeito no RESULTADO: (atual − anterior) ÷ |anterior|.
                # Receita que sobe e custo que cai dão ambos positivo.
                "delta": (round((valor - antes) / abs(antes) * 100, 1)
                          if abs(antes) >= 0.005 else None),
                "subtotal": l.get("subtotal", False),
                "lancamentos": len(l.get("ids") or []),
            })
        return {
            "periodo": {"inicio": di.strftime("%d/%m/%Y"),
                        "fim": df.strftime("%d/%m/%Y")},
            "anterior": {"inicio": ant_di.strftime("%d/%m/%Y"),
                         "fim": ant_df.strftime("%d/%m/%Y")},
            "linhas": linhas,
        }

    @staticmethod
    def _gz_dre_mes_anterior(di, df):
        """Mesmo intervalo de dias no mês anterior — comparação justa.

        Dia 21 compara com 1 a 21 do mês anterior; comparar o mês parcial
        com o anterior inteiro mostraria tudo "caindo" no meio do mês. Em
        mês mais curto, o dia final é o último dia dele.
        """
        ini = (di - relativedelta(months=1)).replace(day=1)
        ultimo = (ini + relativedelta(months=1, days=-1)).day
        return ini, ini.replace(day=min(df.day, ultimo))

    @api.model
    def action_painel_dre_lancamentos(self, chave, periodo=None):
        """Lançamentos de uma linha — recalculados no clique, no mesmo
        período e nas mesmas empresas do card."""
        ids, di, df, _per = self._gz_dre_parametros(periodo)
        d = self.env["gz.relatorio.gerencial"].gz_dre(ids, di, df)
        linha = next((l for l in d["linhas"] if l["chave"] == chave), None)
        if not linha:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": linha["rotulo"],
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "views": [[False, "list"], [False, "form"]],
            "domain": [("id", "in", linha.get("ids") or [])],
            "context": {"create": False},
        }

    @api.model
    def get_fluxo_semanal_empresas(self, dias=60):
        """Semanas do FC Projetado, UMA SÉRIE POR EMPRESA ativa (22/09/2026).

        Feito no servidor de propósito: a primeira versão pedia as empresas
        a um serviço `company` do navegador que não existe no Odoo 19, e o
        painel inteiro deixava de abrir. Aqui cada empresa é consultada com
        o contexto restrito a ela, e a tela recebe tudo numa chamada.
        """
        permitidas = set(self.env.user.company_ids.ids)
        ids = [i for i in self.env.companies.ids if i in permitidas]
        Fluxo = self.env["gz.fluxo.projetado.report"]
        series = []
        for emp in self.env["res.company"].browse(ids):
            d = Fluxo.with_company(emp).with_context(
                allowed_company_ids=[emp.id]).get_dashboard_data(dias=dias)
            nome = emp.name or ""
            sigla = (nome[nome.rfind("(") + 1:nome.rfind(")")]
                     if "(" in nome else nome)
            series.append({"id": emp.id, "nome": sigla,
                           "semanas": d.get("semanas") or []})
        return series
