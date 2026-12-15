# -*- coding: utf-8 -*-
"""Matriz Intragrupo e Sinistralidade (21/09/2026).

Mesmo motor dos relatórios gerenciais. Todo método auxiliar leva o
prefixo `_gz_`: um auxiliar chamado `_ids` colidiu com atributo
reservado do BaseModel e derrubou uma atualização neste mesmo dia.
"""
from collections import defaultdict
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, models

MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set",
         "out", "nov", "dez")


class GzRelatorioGerencialMatriz(models.AbstractModel):
    _inherit = "gz.relatorio.gerencial"

    # ── Matriz Intragrupo ───────────────────────────────────────────
    @api.model
    def gz_matriz_intragrupo(self, empresa_ids, di, df):
        """Quem financia quem: saldo de mútuo por par, na data final.

        Cada empresa informa dois lados — o que emprestou (conta [MUT] de
        ativo) e o que tomou (conta [MUT] de passivo) —, com a outra
        parte identificada pelo PARCEIRO da linha. Quando credor e
        devedor estão ambos na seleção, o relatório confronta a visão
        dos dois: o que a GPR diz que a Içara deve tem de ser o que a
        Içara diz que deve à GPR. Diferença é lançamento de um lado só.

        Sem prazo, um mútuo que nunca volta vira transferência de lucro
        entre CNPJs sem ninguém ter decidido isso — por isso a idade.
        """
        # A10: só as empresas do próprio usuário (09/10/2026).
        self._gz_conferir_empresas(empresa_ids)
        Emp = self.env["res.company"].sudo()
        empresas = Emp.browse(empresa_ids).exists()
        todas = Emp.search([])
        emp_do_parceiro = {c.partner_id.commercial_partner_id.id: c
                           for c in todas}
        AML = self.env["account.move.line"].sudo()
        pares, sem_parceiro = {}, []

        def par(credor, devedor):
            chave = (credor, devedor)
            if chave not in pares:
                pares[chave] = {
                    "credor": credor, "devedor": devedor,
                    "visao_credor": None, "visao_devedor": None,
                    "desde": None, "ultimo": None, "ids": []}
            return pares[chave]

        for emp in empresas:
            linhas = AML.search([
                ("company_id", "=", emp.id), ("parent_state", "=", "posted"),
                ("account_id.gz_sigla_gerencial", "=", "MUT"),
                ("date", "<=", df)])
            por_contraparte = defaultdict(lambda: {"ativo": 0.0,
                                                   "passivo": 0.0,
                                                   "datas": [], "ids": []})
            sem = linhas.filtered(lambda x: not x.partner_id)
            if sem:
                # Achado real (21/09/2026): na Içara, 15 de 16 linhas de
                # mútuo estavam sem parceiro. Sem ele não se sabe quem é
                # o credor — e a matriz perde o sentido. Aviso explícito,
                # nunca um "(sem parceiro)" discreto na tabela.
                sem_parceiro.append(_(
                    "%(e)s: %(q)s linha(s) de mútuo sem parceiro, somando "
                    "%(v).2f em movimento — não dá para saber com qual "
                    "unidade é o empréstimo. Preencha o parceiro nos "
                    "lançamentos (%(docs)s).") % {
                        "e": emp.display_name, "q": len(sem),
                        "v": sum(abs(x.balance) for x in sem),
                        "docs": ", ".join(sorted(set(
                            sem.mapped("move_id.name")))[:6])})
            for l in linhas:
                parc = l.partner_id.commercial_partner_id
                outra = emp_do_parceiro.get(parc.id)
                nome = (outra.display_name if outra else
                        parc.display_name or _("(sem parceiro na linha)"))
                lado = ("ativo" if l.account_id.account_type.startswith(
                    "asset") else "passivo")
                d = por_contraparte[nome]
                d[lado] += l.balance
                d["datas"].append(l.date)
                d["ids"].append(l.id)
            for nome, d in por_contraparte.items():
                if abs(d["ativo"]) >= 0.005:
                    p = par(emp.display_name, nome)
                    p["visao_credor"] = round(d["ativo"], 2)
                    self._gz_datas_par(p, d)
                if abs(d["passivo"]) >= 0.005:
                    p = par(nome, emp.display_name)
                    p["visao_devedor"] = round(-d["passivo"], 2)
                    self._gz_datas_par(p, d)

        nomes_sel = {e.display_name for e in empresas}
        linhas_out, alertas = [], list(sem_parceiro)
        for p in sorted(pares.values(),
                        key=lambda x: -abs(x["visao_credor"]
                                           or x["visao_devedor"] or 0)):
            ambos = p["credor"] in nomes_sel and p["devedor"] in nomes_sel
            saldo = (p["visao_credor"] if p["visao_credor"] is not None
                     else p["visao_devedor"])
            p["saldo"] = saldo
            p["idade_dias"] = (df - p["desde"]).days if p["desde"] else None
            p["divergencia"] = (round((p["visao_credor"] or 0.0)
                                      - (p["visao_devedor"] or 0.0), 2)
                                if ambos else None)
            p["externo"] = not ambos
            if p["divergencia"]:
                alertas.append(_(
                    "%(c)s → %(d)s: o credor registra %(vc).2f e o devedor "
                    "%(vd).2f. Diferença de %(x).2f — lançamento de um lado "
                    "só.") % {"c": p["credor"], "d": p["devedor"],
                              "vc": p["visao_credor"] or 0.0,
                              "vd": p["visao_devedor"] or 0.0,
                              "x": p["divergencia"]})
            p["desde"] = str(p["desde"]) if p["desde"] else None
            p["ultimo"] = str(p["ultimo"]) if p["ultimo"] else None
            linhas_out.append(p)

        posicao = defaultdict(float)
        for p in linhas_out:
            posicao[p["credor"]] += p["saldo"] or 0.0
            posicao[p["devedor"]] -= p["saldo"] or 0.0
        if linhas_out:
            alertas.append(_(
                "Mútuo entre pessoas jurídicas sofre IOF-crédito (Decreto "
                "6.306/2007, art. 7º). Vale confirmar com a contabilidade "
                "se está sendo recolhido."))
        return {
            "relatorio": "matriz_intragrupo",
            "periodo": {"inicio": str(di), "fim": str(df)},
            "empresas": {e.id: e.display_name for e in empresas},
            "pares": linhas_out,
            "posicao_liquida": [
                {"empresa": n, "saldo": round(v, 2),
                 "papel": _("financia o grupo") if v > 0.005
                 else _("é financiada") if v < -0.005 else _("neutra")}
                for n, v in sorted(posicao.items(), key=lambda kv: -kv[1])
                if n in nomes_sel],
            "alertas": alertas,
        }

    @staticmethod
    def _gz_datas_par(p, d):
        if d["datas"]:
            ini, fim = min(d["datas"]), max(d["datas"])
            p["desde"] = min(p["desde"], ini) if p["desde"] else ini
            p["ultimo"] = max(p["ultimo"], fim) if p["ultimo"] else fim
        p["ids"] += d["ids"]

    # ── Sinistralidade ──────────────────────────────────────────────
    @api.model
    def gz_sinistralidade(self, empresa_ids, di, df):
        """Custo assistencial ÷ receita, por unidade e por mês.

        Num modelo de convênio é O indicador: quanto da receita volta
        para a rede credenciada e o material clínico. Por unidade e mês
        a mês, mostra qual clínica consome a margem antes de ela
        aparecer no resultado.
        """
        # A10: só as empresas do próprio usuário (09/10/2026).
        self._gz_conferir_empresas(empresa_ids)
        meses = []
        m = di.replace(day=1)
        while m <= df:
            fim_m = m + relativedelta(months=1, days=-1)
            meses.append((max(m, di), min(fim_m, df),
                          "%s/%s" % (MESES[m.month - 1], str(m.year)[2:])))
            m += relativedelta(months=1)
        colunas = [(eid, [eid]) for eid in empresa_ids]
        if len(empresa_ids) > 1:
            colunas.append(("grupo", list(empresa_ids)))
        nomes = {e.id: e.display_name for e in
                 self.env["res.company"].sudo().browse(empresa_ids)}
        nomes["grupo"] = _("Grupo")
        linhas, especialidades = [], {}
        for col, ids in colunas:
            valores, ids_rede = [], []
            rec_t = cust_t = 0.0
            for ini, fim, rot in meses:
                d = self.gz_dre(ids, ini, fim)
                rec = self._gz_v(d, "REC")
                custo = -(self._gz_v(d, "REDE") + self._gz_v(d, "MAT"))
                rec_t += rec
                cust_t += custo
                ids_rede += self._gz_ids(d, "REDE", "MAT")
                valores.append({"mes": rot, "receita": round(rec, 2),
                                "custo": round(custo, 2),
                                "indice": (custo / rec) if rec else None})
            indice = (cust_t / rec_t) if rec_t else None
            linhas.append({
                "chave": str(col), "empresa": nomes[col],
                "meses": valores, "receita": round(rec_t, 2),
                "custo": round(cust_t, 2), "indice": indice,
                "semaforo": self._semaforo("sinistralidade", indice),
                "ids": ids_rede})
            d_total = self.gz_dre(ids, di, df)
            for l in d_total["linhas"]:
                if l["chave"] == "REDE":
                    especialidades[nomes[col]] = [
                        {"rotulo": x["rotulo"], "custo": -x["grupo"],
                         "pct_receita": (-x["grupo"] / rec_t) if rec_t
                         else None}
                        for x in l.get("detalhe", [])]
        return {
            "relatorio": "sinistralidade",
            "periodo": {"inicio": str(di), "fim": str(df)},
            "meses": [r for _i, _f, r in meses],
            "linhas": linhas,
            "por_especialidade": especialidades,
            "formula": _("(Rede credenciada + material clínico) ÷ receita "
                         "de serviços"),
            "alertas": [],
        }
