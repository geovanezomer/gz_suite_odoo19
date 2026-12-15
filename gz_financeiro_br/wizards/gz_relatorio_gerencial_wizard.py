# -*- coding: utf-8 -*-
"""Tela dos relatórios gerenciais — a mesma conta do MCP.

Renderiza o resultado em HTML dentro do próprio formulário, sem
relatório QWeb nem URL: o DRE contábil já mostrou o que acontece
quando o dado viaja pela URL (414, depois quadro vazio). Aqui nada
viaja — o motor roda no clique e a tela só desenha.
"""
import json
from datetime import date

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import _, api, fields, models


def _fmt(v):
    """1234.5 → '1.234,50'; negativo entre parênteses."""
    if v is None:
        return "—"
    txt = "{:,.2f}".format(abs(v)).replace(",", "@").replace(
        ".", ",").replace("@", ".")
    return "(%s)" % txt if v < -0.004 else txt


class GzRelatorioGerencialWizard(models.TransientModel):
    _name = "gz.relatorio.gerencial.wizard"
    _description = "Relatórios gerenciais — DRE e Caminho do Dinheiro"

    tipo = fields.Selection(
        [("dre", "DRE gerencial"),
         ("caminho", "Caminho do Dinheiro"),
         ("ind_resultado", "Indicadores de Resultado"),
         ("ind_caixa", "Indicadores de Caixa"),
         ("matriz", "Matriz Intragrupo"),
         ("sinistralidade", "Sinistralidade")],
        required=True, default="dre")
    atalho = fields.Selection(
        [("mes_anterior", "Mês anterior fechado"),
         ("mes_atual", "Mês atual até hoje"),
         ("ano", "Ano até hoje"),
         ("livre", "Período livre")],
        default="mes_anterior", string="Período")
    data_inicio = fields.Date(required=True)
    data_fim = fields.Date(required=True)
    empresa_ids = fields.Many2many(
        "res.company", string="Empresas",
        default=lambda s: s.env.companies,
        help="Uma, várias ou todas. Com mais de uma, aparece a coluna "
             "Grupo — mútuos e transferências entre elas se anulam na "
             "soma.")
    resultado = fields.Html(readonly=True, sanitize=False)
    linha_ids = fields.One2many("gz.relatorio.gerencial.linha", "wizard_id")

    @api.onchange("atalho")
    def _onchange_atalho(self):
        hoje = fields.Date.context_today(self)
        ini = hoje.replace(day=1)
        if self.atalho == "mes_anterior":
            self.data_inicio = ini - relativedelta(months=1)
            self.data_fim = ini - relativedelta(days=1)
        elif self.atalho == "mes_atual":
            self.data_inicio, self.data_fim = ini, hoje
        elif self.atalho == "ano":
            self.data_inicio, self.data_fim = date(hoje.year, 1, 1), hoje

    @api.model
    def default_get(self, campos):
        res = super().default_get(campos)
        hoje = fields.Date.context_today(self)
        ini = hoje.replace(day=1)
        res.setdefault("data_inicio", ini - relativedelta(months=1))
        res.setdefault("data_fim", ini - relativedelta(days=1))
        return res

    def action_gerar(self):
        self.ensure_one()
        Motor = self.env["gz.relatorio.gerencial"]
        # O motor roda em sudo. A tela só apura empresas a que o
        # usuário tem acesso — o seletor de empresas deixaria escolher
        # qualquer uma, e o sudo leria a contabilidade dela. A porta
        # MCP faz a mesma checagem.
        permitidas = set(self.env.user.company_ids.ids)
        empresas = [i for i in (self.empresa_ids.ids
                                or self.env.companies.ids)
                    if i in permitidas]
        if self.tipo in ("matriz", "sinistralidade"):
            if self.tipo == "matriz":
                dados = Motor.gz_matriz_intragrupo(
                    empresas, self.data_inicio, self.data_fim)
                linhas = [{"rotulo": "%s → %s" % (p["credor"], p["devedor"]),
                           "valor": p["saldo"] or 0.0, "ids": p["ids"]}
                          for p in dados["pares"]]
                html = self._html_matriz(dados)
            else:
                dados = Motor.gz_sinistralidade(
                    empresas, self.data_inicio, self.data_fim)
                linhas = [{"rotulo": l["empresa"],
                           "valor": (l["indice"] or 0.0) * 100,
                           "ids": l["ids"]} for l in dados["linhas"]]
                html = self._html_sinistralidade(dados)
            self.linha_ids.unlink()
            self.linha_ids = [(0, 0, {
                "sequencia": n, "rotulo": l["rotulo"], "valor": l["valor"],
                "ids_json": json.dumps(l["ids"] or [])})
                for n, l in enumerate(linhas)]
            self.resultado = html
            return {"type": "ir.actions.act_window", "res_model": self._name,
                    "res_id": self.id, "view_mode": "form",
                    "target": "current"}
        if self.tipo in ("ind_resultado", "ind_caixa"):
            metodo = (Motor.gz_indicadores_resultado
                      if self.tipo == "ind_resultado"
                      else Motor.gz_indicadores_caixa)
            dados = metodo(empresas, self.data_inicio, self.data_fim)
            self.linha_ids.unlink()
            linhas = [{"rotulo": i["rotulo"],
                       "valor": (i["grupo"] or 0.0) * (
                           100 if i["unidade"] == "%" else 1),
                       "ids": i["ids"]} for i in dados["indicadores"]]
            linhas += [{"rotulo": x["rotulo"], "valor": x["grupo"] or 0.0,
                        "ids": x["ids"], "subtotal": x["subtotal"]}
                       for x in dados.get("cascata", [])]
            self.linha_ids = [(0, 0, {
                "sequencia": n, "rotulo": l["rotulo"],
                "subtotal": l.get("subtotal", False), "valor": l["valor"],
                "ids_json": json.dumps(l["ids"] or [])})
                for n, l in enumerate(linhas)]
            self.resultado = self._html_indicadores(dados)
            return {"type": "ir.actions.act_window", "res_model": self._name,
                    "res_id": self.id, "view_mode": "form",
                    "target": "current"}
        if self.tipo == "dre":
            dados = Motor.gz_dre(empresas, self.data_inicio, self.data_fim)
        else:
            dados = Motor.gz_caminho(empresas, self.data_inicio,
                                     self.data_fim)
        self.linha_ids.unlink()
        self.linha_ids = [(0, 0, {
            "sequencia": i, "rotulo": l["rotulo"],
            "subtotal": l.get("subtotal", False),
            "valor": l["grupo"], "pct_receita": l.get("pct_receita") or 0.0,
            "ids_json": json.dumps(l.get("ids") or []),
        }) for i, l in enumerate(dados["linhas"])]
        self.resultado = self._html(dados)
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "current"}

    # ── desenho ─────────────────────────────────────────────────────
    def _html(self, d):
        emp = d["empresas"]
        varias = len(emp) > 1
        cab = "".join("<th class='text-end'>%s</th>" % escape(n)
                      for n in emp.values())
        if varias:
            cab += "<th class='text-end'>Grupo</th>"
        if d["relatorio"] == "dre_gerencial":
            cab += "<th class='text-end'>% receita</th>"
        partes = []
        for av in d.get("avisos", []):
            partes.append("<div class='alert alert-warning py-1 mb-1'>%s</div>"
                          % escape(av))
        corpo = []
        for l in d["linhas"]:
            estilo = "fw-bold border-top" if l.get("subtotal") else ""
            cels = "".join("<td class='text-end'>%s</td>" % _fmt(
                l["por_empresa"].get(eid, 0.0)) for eid in emp)
            if varias:
                cels += "<td class='text-end'>%s</td>" % _fmt(l["grupo"])
            if d["relatorio"] == "dre_gerencial":
                pct = l.get("pct_receita")
                cels += "<td class='text-end text-muted'>%s</td>" % (
                    "%.1f%%" % pct if pct is not None else "")
            corpo.append("<tr class='%s'><td>%s</td>%s</tr>" % (
                estilo, escape(l["rotulo"]), cels))
            for det in l.get("detalhe", []):
                corpo.append(
                    "<tr class='text-muted small'><td class='ps-4'>%s</td>"
                    "%s<td class='text-end'>%s</td></tr>" % (
                        escape(det["rotulo"]),
                        "<td></td>" * (len(emp) - (0 if varias else 1)),
                        _fmt(det["grupo"])))
            # Referências (01/10/2026): por pagamento e documento, com o
            # valor proporcional — a soma bate com o total do degrau.
            for ref in l.get("referencias", []):
                corpo.append(
                    "<tr class='small' style='color:#6c757d'><td class='ps-5'>%s</td>"
                    "%s<td class='text-end'>%s</td></tr>" % (
                        escape(ref["rotulo"]),
                        "<td></td>" * (len(emp) - (0 if varias else 1)),
                        _fmt(ref["valor"])))
            if l.get("aviso"):
                corpo.append("<tr class='text-warning small'><td colspan='9'"
                             " class='ps-4'>%s</td></tr>" % escape(l["aviso"]))
        partes.append("<table class='table table-sm'><thead><tr><th></th>%s"
                      "</tr></thead><tbody>%s</tbody></table>"
                      % (cab, "".join(corpo)))
        if d["relatorio"] == "dre_gerencial" and d["maior_custo"]:
            itens = "".join("<li>%s — %s (%s%% da receita)</li>" % (
                escape(c["rotulo"]), _fmt(c["valor"]), c["pct_receita"])
                for c in d["maior_custo"][:5])
            partes.append("<h5>Onde está o maior custo</h5><ol>%s</ol>" % itens)
        if d["relatorio"] == "caminho_do_dinheiro":
            partes.append(self._html_caminho_extra(d))
        return Markup("".join(partes))

    def _html_matriz(self, d):
        partes = ["<div class='alert alert-warning py-1 mb-1'>%s</div>"
                  % escape(a) for a in d["alertas"]]
        if not d["pares"]:
            partes.append("<p class='text-muted'>Nenhum mútuo em aberto na "
                          "data final.</p>")
            return Markup("".join(partes))
        linhas = []
        for p in d["pares"]:
            idade = ("%s dias" % p["idade_dias"]
                     if p["idade_dias"] is not None else "—")
            div = p["divergencia"]
            linhas.append(
                "<tr><td>%s</td><td>%s</td><td class='text-end'>%s</td>"
                "<td class='text-end'>%s</td><td class='text-end'>%s</td>"
                "<td>%s</td><td class='text-end %s'>%s</td></tr>" % (
                    escape(p["credor"]), escape(p["devedor"]),
                    _fmt(p["saldo"]), escape(p["desde"] or "—"), idade,
                    "externo ao grupo selecionado" if p["externo"] else "",
                    "text-danger fw-bold" if div else "",
                    _fmt(div) if div is not None else "—"))
        partes.append(
            "<h5>Quem financia quem</h5><table class='table table-sm'>"
            "<thead><tr><th>Credor</th><th>Devedor</th>"
            "<th class='text-end'>Saldo</th><th>Desde</th>"
            "<th class='text-end'>Idade</th><th></th>"
            "<th class='text-end'>Divergência entre as partes</th>"
            "</tr></thead><tbody>%s</tbody></table>" % "".join(linhas))
        pos = "".join("<tr><td>%s</td><td class='text-end'>%s</td><td>%s</td>"
                      "</tr>" % (escape(x["empresa"]), _fmt(x["saldo"]),
                                 escape(x["papel"]))
                      for x in d["posicao_liquida"])
        partes.append("<h5>Posição líquida de cada unidade</h5>"
                      "<table class='table table-sm'>%s</table>" % pos)
        return Markup("".join(partes))

    def _html_sinistralidade(self, d):
        cores = {"verde": "#2e7d32", "amarelo": "#f9a825",
                 "vermelho": "#c62828"}
        pct = lambda v: "%.1f%%" % (v * 100) if v is not None else "—"  # noqa
        cab = "".join("<th class='text-end'>%s</th>" % escape(m)
                      for m in d["meses"])
        linhas = []
        for l in d["linhas"]:
            cels = "".join("<td class='text-end'>%s</td>" % pct(m["indice"])
                           for m in l["meses"])
            ponto = ("<span style='color:%s'>●</span> " % cores[l["semaforo"]]
                     if l["semaforo"] else "")
            linhas.append("<tr><td>%s</td>%s<td class='text-end fw-bold'>%s%s"
                          "</td><td class='text-end text-muted'>%s de %s</td>"
                          "</tr>" % (escape(l["empresa"]), cels, ponto,
                                     pct(l["indice"]), _fmt(l["custo"]),
                                     _fmt(l["receita"])))
        partes = ["<p class='text-muted small'>%s</p>" % escape(d["formula"]),
                  "<table class='table table-sm'><thead><tr><th></th>%s"
                  "<th class='text-end'>Período</th><th></th></tr></thead>"
                  "<tbody>%s</tbody></table>" % (cab, "".join(linhas))]
        for empresa, itens in d["por_especialidade"].items():
            if not itens:
                continue
            li = "".join("<li>%s — %s (%s da receita)</li>" % (
                escape(x["rotulo"]), _fmt(x["custo"]), pct(x["pct_receita"]))
                for x in itens)
            partes.append("<h6>%s — por especialidade</h6><ul>%s</ul>"
                          % (escape(empresa), li))
        return Markup("".join(partes))

    def _html_indicadores(self, d):
        """Indicadores com semáforo e fórmula; cascata; alertas no topo."""
        cores = {"verde": "#2e7d32", "amarelo": "#f9a825",
                 "vermelho": "#c62828"}
        titulos = {"qualidade": "Qualidade do dado", "socio": "Sócio",
                   "grupo": "Unidade × grupo"}

        def fmt(v, un):
            if v is None:
                return "—"
            if un == "%":
                return "%.1f%%" % (v * 100)
            if un == "dias":
                return "%.1f dias" % v
            if un == "x":
                return "%.1f×" % v
            return _fmt(v)

        def ponto(cor):
            return ("<span style='color:%s'>●</span> " % cores[cor]
                    if cor else "")

        emp = d["empresas"]
        varias = len(emp) > 1
        partes = []
        for a in d["alertas"]:
            partes.append("<div class='alert alert-warning py-1 mb-1'>"
                          "<b>%s:</b> %s</div>" % (
                              titulos.get(a["tipo"], ""), escape(a["texto"])))
        cab = "".join("<th class='text-end'>%s</th>" % escape(n)
                      for n in emp.values())
        if varias:
            cab += "<th class='text-end'>Grupo</th>"
        corpo = []
        for i in d["indicadores"]:
            cels = "".join("<td class='text-end'>%s%s</td>" % (
                ponto(i["semaforo"].get(eid)),
                fmt(i["por_empresa"].get(eid), i["unidade"])) for eid in emp)
            if varias:
                cels += "<td class='text-end fw-bold'>%s%s</td>" % (
                    ponto(i["semaforo"].get("grupo")),
                    fmt(i["grupo"], i["unidade"]))
            corpo.append("<tr><td>%s<div class='text-muted small'>%s</div>"
                         "</td>%s</tr>" % (escape(i["rotulo"]),
                                           escape(i["formula"]), cels))
        partes.append("<table class='table table-sm'><thead><tr><th></th>%s"
                      "</tr></thead><tbody>%s</tbody></table>"
                      % (cab, "".join(corpo)))
        if d.get("cascata"):
            linhas = []
            for x in d["cascata"]:
                cels = "".join("<td class='text-end'>%s <span class='text-muted"
                               " small'>%s</span></td>" % (
                                   _fmt(x["por_empresa"].get(eid, 0.0)),
                                   fmt(x["pct_por_empresa"].get(eid), "%"))
                               for eid in emp)
                if varias:
                    cels += ("<td class='text-end'>%s <span class='text-muted"
                             " small'>%s</span></td>" % (
                                 _fmt(x["grupo"]), fmt(x["pct_grupo"], "%")))
                linhas.append("<tr class='%s'><td>%s</td>%s</tr>" % (
                    "fw-bold border-top" if x["subtotal"] else "",
                    escape(x["rotulo"]), cels))
            partes.append("<h5>Cascata de margem de caixa</h5>"
                          "<p class='text-muted small'>Percentuais sobre a "
                          "receita recebida. O mútuo continua sendo da "
                          "empresa: é dinheiro a receber de outra unidade, "
                          "não perda.</p><table class='table table-sm'>"
                          "<thead><tr><th></th>%s</tr></thead><tbody>%s"
                          "</tbody></table>" % (cab, "".join(linhas)))
            comp = d.get("margem_apos_socio_competencia")
            if comp:
                partes.append("<p><b>%s:</b> %s <span class='text-muted "
                              "small'>(%s)</span></p>" % (
                                  escape(comp["rotulo"]),
                                  fmt(comp["valor"], "%"),
                                  escape(comp["formula"])))
        return Markup("".join(partes))

    def _html_caminho_extra(self, d):
        c = d["conferencias"]
        cor = "success" if c["fecha"] else "danger"
        out = ["<div class='alert alert-%s'>Conferência: saldo calculado "
               "%s × saldo real %s — diferença %s%s</div>" % (
                   cor, _fmt(c["saldo_final_calculado"]),
                   _fmt(c["saldo_final_real"]), _fmt(c["diferenca"]),
                   "" if c["fecha"] else
                   " — ERRO DO RELATÓRIO, não do usuário")]
        for empresa, diarios in c["extrato_x_contabil"].items():
            for j in diarios:
                if abs(j["diferenca"]) >= 0.005:
                    out.append("<div class='alert alert-warning py-1'>%s — %s:"
                               " extrato %s × contábil %s (diferença %s)</div>"
                               % (escape(empresa), escape(j["diario"]),
                                  _fmt(j["extrato"]), _fmt(j["contabil"]),
                                  _fmt(j["diferenca"])))
        for titulo, chave in (("Movimento contábil sem extrato",
                               "sem_extrato"),
                              ("Movimentos sem efeito em caixa",
                               "sem_efeito_caixa")):
            if d[chave]:
                itens = "".join("<li>%s · %s · %s · %s</li>" % (
                    escape(x["empresa"]), escape(x["documento"]),
                    escape(x["data"]), _fmt(x["valor"])) for x in d[chave])
                out.append("<h5>%s</h5><ul>%s</ul>" % (titulo, itens))
        # A12 (09/10/2026): registrado e ainda não no extrato.
        for empresa, r in (d.get("registrado_sem_extrato") or {}).items():
            if not r["itens"]:
                continue
            itens = "".join("<li>%s · %s · %s · %s</li>" % (
                escape(x["documento"]), escape(x["data"]), _fmt(x["valor"]),
                escape(x["ref"])) for x in r["itens"])
            out.append("<h5>%s — registrado e ainda não conciliado com o "
                       "extrato (%s)</h5><ul>%s</ul>" % (
                           escape(empresa), _fmt(r["valor"]), itens))
        itens = "".join("<tr><td>%s</td><td class='text-end'>%s</td></tr>" % (
            escape(x["rotulo"]), _fmt(x["valor"]))
            for x in d["do_resultado_ao_caixa"])
        out.append("<h5>Do resultado ao caixa</h5>"
                   "<table class='table table-sm'>%s</table>" % itens)
        return "".join(out)


class GzRelatorioGerencialLinha(models.TransientModel):
    _name = "gz.relatorio.gerencial.linha"
    _description = "Linha do relatório gerencial (drill-down)"
    _order = "sequencia"

    wizard_id = fields.Many2one("gz.relatorio.gerencial.wizard",
                                ondelete="cascade")
    sequencia = fields.Integer()
    rotulo = fields.Char()
    subtotal = fields.Boolean()
    valor = fields.Float(digits=(16, 2))
    pct_receita = fields.Float(digits=(16, 1), string="% receita")
    ids_json = fields.Text()
    # A lupa da tela do Caminho (10/10/2026) abre esta linha em outra aba:
    # os lançamentos aparecem aqui, cada um clicável.
    aml_ids = fields.Many2many("account.move.line", compute="_compute_aml_ids",
                               string="Lançamentos")

    def _compute_aml_ids(self):
        AML = self.env["account.move.line"]
        for linha in self:
            try:
                ids = [int(i) for i in json.loads(linha.ids_json or "[]")]
            except (TypeError, ValueError):
                ids = []
            linha.aml_ids = AML.browse(ids).exists()

    def action_ver_lancamentos(self):
        """Do número ao lançamento — o drill-down que a lista pede."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.rotulo,
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "domain": [("id", "in", json.loads(self.ids_json or "[]"))],
            "context": {"create": False},
        }
