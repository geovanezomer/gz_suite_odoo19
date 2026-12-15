# -*- coding: utf-8 -*-
"""Tela do Caminho do Dinheiro v2 (10/10/2026) — para quem não é contador.

De cima para baixo: o resumo em uma frase e quatro números, os alertas,
de onde veio e para onde foi o dinheiro (com os maiores destinatários), o
que circulou entre as empresas, a linha do tempo do saldo, o que conferir
e, recolhido, o bloco do contador. Cada valor tem a lupa, que abre os
lançamentos em outra aba.

A tela só desenha: os números saem do motor (`gz.relatorio.gerencial`,
chave "visao"), o mesmo da porta MCP.
"""
import json

from markupsafe import Markup, escape

from odoo import _, api, fields, models

LUPA = "@@LUPA%s@@"


def _brl(valor, sinal=False):
    """R$ 1.234,56. `sinal`: mostra o − de valor negativo."""
    if valor is None:
        return "—"
    texto = "{:,.2f}".format(abs(valor)).replace(",", "@").replace(".", ",").replace("@", ".")
    return ("−R$ %s" if sinal and valor < -0.004 else "R$ %s") % texto


class GzRelatorioGerencialWizardCaminho(models.TransientModel):
    _inherit = "gz.relatorio.gerencial.wizard"

    resumo_pdf = fields.Html(readonly=True, sanitize=False)

    def action_gerar(self):
        self.ensure_one()
        if self.tipo != "caminho":
            return super().action_gerar()
        permitidas = set(self.env.user.company_ids.ids)
        empresas = [i for i in (self.empresa_ids.ids or self.env.companies.ids)
                    if i in permitidas]
        dados = self.env["gz.relatorio.gerencial"].gz_caminho(
            empresas, self.data_inicio, self.data_fim, visao=True, comparar=True)
        self.linha_ids.unlink()
        lupas = []
        html = self._html_caminho_v2(dados, lupas)
        resumo = self._html_caminho_v2(dados, lupas, resumo=True)
        criadas = self.env["gz.relatorio.gerencial.linha"].create([{
            "wizard_id": self.id, "sequencia": n, "rotulo": rotulo,
            "ids_json": json.dumps(ids), "valor": valor or 0.0}
            for n, (rotulo, ids, valor) in enumerate(lupas)])
        for n, linha in enumerate(criadas):
            ancora = ("<a href='/odoo/gz.relatorio.gerencial.linha/%s' target='_blank' "
                      "title='%s' class='text-decoration-none'>🔍</a>") % (
                          linha.id, escape(_("Abrir os lançamentos")))
            html = html.replace(LUPA % n, ancora)
            resumo = resumo.replace(LUPA % n, "")
        self.resultado = Markup(html)
        self.resumo_pdf = Markup(resumo)
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "current"}

    def action_pdf_caminho(self):
        self.ensure_one()
        return self.env.ref("gz_financeiro_br.action_report_caminho_resumo").report_action(self)

    # ── desenho ─────────────────────────────────────────────────────
    @staticmethod
    def _lupa(lupas, rotulo, ids, valor=0.0):
        ids = [i for i in (ids or []) if i]
        if not ids:
            return ""
        lupas.append((rotulo[:250], ids, valor))
        return LUPA % (len(lupas) - 1)

    def _html_caminho_v2(self, d, lupas, resumo=False):
        v = d.get("visao") or {}
        principal = v.get("grupo") or next(iter((v.get("empresas") or {}).values()), None)
        if not principal:
            return self._html(d)
        comp = v.get("comparacao") or {}
        p = []
        p.append("<div class='gz-caminho' style='max-width:1100px'>")
        if v.get("corte"):
            p.append("<div class='alert alert-info py-2'>%s</div>" % escape(v["corte"]))
        p.append(self._bloco_resumo(principal, v, comp))
        if not resumo:
            p.append(self._bloco_empresas(v))
            p.append(self._bloco_alertas(v, lupas))
        p.append(self._bloco_lado(_("De onde veio o dinheiro"), principal["entradas"],
                                  principal["entrou"], lupas, comp, resumo, barra=False))
        p.append(self._bloco_lado(_("Para onde foi o dinheiro"), principal["saidas"],
                                  principal["saiu"], lupas, comp, resumo, barra=True))
        if principal.get("pares") or abs(principal.get("circulou") or 0.0) >= 0.005:
            p.append(self._bloco_circulou(principal, lupas, resumo))
        if resumo:
            p.append("<p class='small text-muted'>%s</p>" % escape(_(
                "Gerado pelo Caminho do Dinheiro em %s. Os valores batem ao centavo com o "
                "saldo de banco e caixa.") % fields.Date.context_today(self).strftime("%d/%m/%Y")))
            p.append("</div>")
            return "".join(p)
        p.append(self._bloco_tempo(v))
        p.append(self._bloco_destinatarios(v, lupas))
        p.append(self._bloco_conferir(d, lupas))
        p.append(self._bloco_contador(d))
        p.append("</div>")
        return "".join(p)

    def _bloco_resumo(self, b, v, comp):
        def cartao(titulo, valor, extra="", cor=""):
            return ("<div class='col-6 col-md-3'><div class='border rounded p-2 h-100'>"
                    "<div class='small text-muted'>%s</div><div class='fs-4 fw-bold %s'>%s</div>"
                    "<div class='small text-muted'>%s</div></div></div>") % (
                        escape(titulo), cor, _brl(valor, sinal=True), extra)

        ant = b.get("anterior") or {}

        def seta(atual, antes, inverter=False):
            if antes is None or not comp.get("disponivel"):
                return ""
            dif = abs(atual) - abs(antes)
            if abs(dif) < 0.005:
                return escape(_("igual ao período anterior"))
            subiu = dif > 0
            return escape("%s %s %s" % ("↑" if subiu else "↓", _brl(abs(dif)),
                                        _("a mais que o período anterior") if subiu
                                        else _("a menos que o período anterior")))

        var = b.get("variacao_pct")
        final_extra = escape("%s%% no período" % ("%+.1f" % var).replace(".", ",")) if var is not None else ""
        cor_final = "text-danger" if b["final"] < -0.004 else ""
        partes = ["<h4 class='mt-2'>%s</h4>" % escape(_("Resumo")),
                  "<p class='fs-5'>%s</p>" % escape(b["frase"]),
                  "<div class='row g-2 mb-2'>",
                  cartao(_("Saldo inicial"), b["inicial"] + b["implantacao"]),
                  cartao(_("Entrou"), b["entrou"], seta(b["entrou"], ant.get("entrou"))),
                  cartao(_("Saiu"), b["saiu"], seta(b["saiu"], ant.get("saiu"))),
                  cartao(_("Saldo final"), b["final"], final_extra, cor_final),
                  "</div>"]
        if b.get("extrato_diferencas"):
            itens = "; ".join("%s: extrato %s × contábil %s" % (
                x["diario"], _brl(x["extrato"], True), _brl(x["contabil"], True))
                for x in b["extrato_diferencas"])
            partes.append("<div class='alert alert-danger py-1'>%s %s</div>" % (
                escape(_("O saldo não bate com o extrato:")), escape(itens)))
        if not b.get("fecha"):
            partes.append("<div class='alert alert-danger py-1'>%s</div>" % escape(_(
                "A soma das linhas não fecha com o saldo final — erro do relatório, não do "
                "usuário. Avise o suporte.")))
        if comp and not comp.get("disponivel") and comp.get("motivo"):
            partes.append("<p class='small text-muted'>%s</p>" % escape(comp["motivo"]))
        elif comp.get("disponivel"):
            partes.append("<p class='small text-muted'>%s</p>" % escape(
                _("Setas: comparação com %s.") % comp.get("periodo_texto", "")))
        return "".join(partes)

    def _bloco_empresas(self, v):
        empresas = v.get("empresas") or {}
        if len(empresas) < 2:
            return ""
        linhas = []
        for b in empresas.values():
            ok = "✔" if not b.get("extrato_diferencas") else "✖ " + escape(_("confira"))
            linhas.append(
                "<tr><td>%s</td><td class='text-end'>%s</td><td class='text-end'>%s</td>"
                "<td class='text-end'>%s</td><td class='text-end %s'>%s</td>"
                "<td class='text-center'>%s</td></tr>" % (
                    escape(b["nome"]), _brl(b["inicial"] + b["implantacao"], True),
                    _brl(b["entrou"]), _brl(-b["saiu"]),
                    "text-danger" if b["final"] < -0.004 else "", _brl(b["final"], True), ok))
        return ("<table class='table table-sm mb-3'><thead><tr><th>%s</th><th class='text-end'>%s"
                "</th><th class='text-end'>%s</th><th class='text-end'>%s</th><th class='text-end'>"
                "%s</th><th class='text-center'>%s</th></tr></thead><tbody>%s</tbody></table>") % (
                    escape(_("Empresa")), escape(_("Saldo inicial")), escape(_("Entrou")),
                    escape(_("Saiu")), escape(_("Saldo final")), escape(_("Extrato")),
                    "".join(linhas))

    def _bloco_alertas(self, v, lupas):
        alertas = v.get("alertas") or []
        if not alertas:
            return ""
        itens = "".join(
            "<li class='%s'>%s %s %s</li>" % (
                "text-danger" if a.get("nivel") == "perigo" else "",
                "⚠" if a.get("nivel") == "perigo" else "•", escape(a["texto"]),
                self._lupa(lupas, a["texto"], a.get("ids"), a.get("valor")))
            for a in alertas)
        return "<h5>%s</h5><ul class='mb-3'>%s</ul>" % (escape(_("Atenção")), itens)

    def _bloco_lado(self, titulo, linhas, total, lupas, comp, resumo, barra):
        if not linhas:
            return ""
        maior = max((abs(l["valor"]) for l in linhas), default=0.0) or 1.0
        corpo = []
        mostrar = linhas[:9] if resumo else linhas
        for l in mostrar:
            rotulo = escape(l["rotulo"])
            if not resumo and (l.get("detalhe") or l.get("destinatarios")):
                det = "".join("<li>%s — %s %s</li>" % (
                    escape(x["rotulo"]), _brl(abs(x["valor"])),
                    self._lupa(lupas, "%s · %s" % (l["rotulo"], x["rotulo"]), x.get("ids"),
                               x["valor"]))
                    for x in l.get("detalhe", [])[:15])
                quem = "".join("<li>%s — %s %s</li>" % (
                    escape(x["nome"]), _brl(abs(x["valor"])),
                    self._lupa(lupas, "%s · %s" % (l["rotulo"], x["nome"]), x.get("ids"),
                               x["valor"]))
                    for x in l.get("destinatarios", []))
                titulos = {"REC": (_("Por cooperativa"), _("Quem pagou")),
                           "REDE": (_("Por especialidade"), _("Os 10 maiores prestadores")),
                           "IMPOSTOS": (_("Por tipo de imposto"), _("Para quem")),
                           "SOCIO": (_("Quem recebeu o pagamento"), _("Destinatário econômico")),
                           "GRUPO": (_("Por empresa"), _("Parceiro"))}
                t_det, t_quem = titulos.get(l["chave"], (
                    _("Por tipo"), _("Maiores destinatários") if barra else _("Quem pagou")))
                rotulo = ("<details><summary>%s</summary><div class='row small mt-1'>"
                          "<div class='col-md-6'><b>%s</b><ul>%s</ul></div>"
                          "<div class='col-md-6'><b>%s</b><ul>%s</ul></div></div></details>") % (
                              rotulo, escape(t_det), det, escape(t_quem), quem)
            barra_html = ""
            if barra:
                barra_html = ("<div style='background:#3b6ea8;height:8px;border-radius:0 4px 4px 0;"
                              "width:%.1f%%;min-width:2px'></div>") % (abs(l["valor"]) / maior * 100)
            var = ""
            if comp.get("disponivel") and not resumo:
                if l.get("variacao") is None:
                    var = escape(_("novo"))
                elif abs(l["variacao"]) >= 0.005:
                    subiu = abs(l["valor"]) > abs(l.get("anterior") or 0.0)
                    var = "%s %s" % ("↑" if subiu else "↓", _brl(abs(abs(l["valor"]) - abs(
                        l.get("anterior") or 0.0))))
            corpo.append(
                "<tr><td style='width:45%%'>%s%s</td><td class='text-end text-nowrap'>%s</td>"
                "<td class='text-end text-muted'>%s</td><td class='text-end text-muted'>%s</td>"
                "%s<td class='text-end'>%s</td></tr>" % (
                    rotulo, barra_html, _brl(abs(l["valor"])),
                    ("%.1f%%" % abs(l["pct"])).replace(".", ","),
                    l.get("qtd") or "", "<td class='text-end small text-muted'>%s</td>" % var
                    if comp.get("disponivel") and not resumo else "",
                    "" if resumo else self._lupa(lupas, l["rotulo"], l.get("ids"), l["valor"])))
        if resumo and len(linhas) > len(mostrar):
            resto = sum(abs(l["valor"]) for l in linhas[len(mostrar):])
            corpo.append("<tr class='text-muted'><td>%s</td><td class='text-end'>%s</td>"
                         "<td></td><td></td><td></td></tr>" % (escape(_("Demais linhas")), _brl(resto)))
        cab_var = ("<th class='text-end'>%s</th>" % escape(_("vs. anterior"))
                   if comp.get("disponivel") and not resumo else "")
        return ("<h5 class='mt-3'>%s <span class='text-muted fs-6'>%s</span></h5>"
                "<table class='table table-sm align-top'><thead><tr><th></th>"
                "<th class='text-end'>%s</th><th class='text-end'>%s</th>"
                "<th class='text-end'>%s</th>%s<th></th></tr></thead><tbody>%s</tbody>"
                "</table>") % (escape(titulo), _brl(abs(total)), escape(_("Valor")),
                               escape(_("% do total")), escape(_("Lançamentos")), cab_var,
                               "".join(corpo))

    def _bloco_circulou(self, b, lupas, resumo):
        pares = "".join(
            "<tr><td>%s → %s</td><td class='text-end'>%s</td><td class='text-end'>%s</td>"
            "<td class='text-end %s'>%s</td><td>%s</td></tr>" % (
                escape(x["de"]), escape(x["para"]), _brl(x["enviado"]), _brl(x["recebido"]),
                "text-danger" if abs(x["diferenca"]) >= 0.005 else "", _brl(x["diferenca"], True),
                "" if resumo else self._lupa(lupas, "%s → %s" % (x["de"], x["para"]), x.get("ids"),
                                             x["diferenca"]))
            for x in b.get("pares") or [])
        return ("<h5 class='mt-3'>%s</h5><p>%s <b>%s</b>. %s</p>"
                "<table class='table table-sm'><thead><tr><th></th><th class='text-end'>%s</th>"
                "<th class='text-end'>%s</th><th class='text-end'>%s</th><th></th></tr></thead>"
                "<tbody>%s</tbody></table>") % (
                    escape(_("Dinheiro que circulou entre as empresas do grupo")),
                    escape(_("Não é entrada nem saída do grupo. Líquido:")),
                    _brl(b.get("circulou") or 0.0, True),
                    escape(_("Transferência soma zero; no mútuo fica o saldo do par.")),
                    escape(_("Enviado")), escape(_("Recebido")), escape(_("Diferença")), pares)

    def _bloco_tempo(self, v):
        tempo = v.get("linha_do_tempo") or {}
        serie = tempo.get("grupo") or next(iter(tempo.values()), None)
        if not serie or not serie.get("pontos"):
            return ""
        pontos = serie["pontos"]
        larg, alt, mx, my = 1000.0, 180.0, 70.0, 16.0
        valores = [x["saldo"] for x in pontos]
        topo, base = max(valores + [0.0]), min(valores + [0.0])
        faixa = (topo - base) or 1.0
        passo = (larg - mx - 10) / max(len(pontos) - 1, 1)

        def xy(i, val):
            return mx + i * passo, my + (topo - val) / faixa * (alt - 2 * my)

        linha = " ".join("%.1f,%.1f" % xy(i, x["saldo"]) for i, x in enumerate(pontos))
        _x0, zero_y = xy(0, 0.0)
        marcas = []
        for i, x in enumerate(pontos):
            cx, cy = xy(i, x["saldo"])
            negativo = x["saldo"] < -0.004
            marcas.append(
                "<g><circle cx='%.1f' cy='%.1f' r='%s' fill='%s'/><circle cx='%.1f' cy='%.1f' "
                "r='9' fill='transparent'><title>%s/%s: %s%s</title></circle></g>" % (
                    cx, cy, 4 if negativo else 0, "#c62828", cx, cy, x["data"][8:10],
                    x["data"][5:7], _brl(x["saldo"], True),
                    " — " + _("saldo negativo") if negativo else ""))
        svg = ("<svg viewBox='0 0 %d %d' width='100%%' role='img' aria-label='%s' "
               "style='max-height:220px'>"
               "<line x1='%d' x2='%d' y1='%.1f' y2='%.1f' stroke='#adb5bd' stroke-dasharray='4 4'/>"
               "<text x='4' y='%.1f' font-size='12' fill='#6c757d'>%s</text>"
               "<text x='4' y='%.1f' font-size='12' fill='#6c757d'>%s</text>"
               "<text x='4' y='%.1f' font-size='12' fill='#6c757d'>R$ 0</text>"
               "<polyline points='%s' fill='none' stroke='#3b6ea8' stroke-width='2'/>%s"
               "<text x='%d' y='%d' font-size='12' fill='#6c757d'>%s</text>"
               "<text x='%d' y='%d' font-size='12' fill='#6c757d' text-anchor='end'>%s</text>"
               "</svg>") % (
                   larg, alt + 18, escape(_("Saldo diário de banco e caixa")),
                   mx, larg - 10, zero_y, zero_y,
                   my + 4, _brl(topo, True), alt - my + 4, _brl(base, True), zero_y - 4,
                   linha, "".join(marcas),
                   mx, alt + 14, pontos[0]["data"][8:10] + "/" + pontos[0]["data"][5:7],
                   int(larg - 10), alt + 14, pontos[-1]["data"][8:10] + "/" + pontos[-1]["data"][5:7])
        negativos = serie.get("negativos") or []
        nota = (escape(_("Pontos vermelhos: dias com saldo negativo (%s).") % len(negativos))
                if negativos else escape(_("Nenhum dia com saldo negativo.")))
        return "<h5 class='mt-3'>%s</h5>%s<p class='small text-muted'>%s</p>" % (
            escape(_("Saldo dia a dia (banco + caixa)")), svg, nota)

    def _bloco_destinatarios(self, v, lupas):
        itens = v.get("destinatarios") or []
        if not itens:
            return ""
        linhas = "".join(
            "<tr><td>%s. %s</td><td class='text-muted'>%s</td><td class='text-end'>%s</td>"
            "<td>%s</td></tr>" % (n, escape(x["nome"]), escape(x["natureza"]),
                                  _brl(abs(x["valor"])),
                                  self._lupa(lupas, x["nome"], x.get("ids"), x["valor"]))
            for n, x in enumerate(itens, 1))
        return ("<h5 class='mt-3'>%s</h5><table class='table table-sm'><thead><tr><th></th>"
                "<th>%s</th><th class='text-end'>%s</th><th></th></tr></thead><tbody>%s</tbody>"
                "</table>") % (escape(_("Quem mais recebeu o nosso dinheiro")),
                               escape(_("Principalmente")), escape(_("Recebeu")), linhas)

    def _bloco_conferir(self, d, lupas):
        p = ["<h4 class='mt-4'>%s</h4>" % escape(_("Para conferir"))]
        if d.get("sem_extrato"):
            p.append("<h6>%s</h6><ul>%s</ul>" % (escape(_("Movimento contábil sem extrato")), "".join(
                "<li>%s · %s · %s · %s</li>" % (
                    escape(x["empresa"]), escape(x["documento"]), escape(x["data"]),
                    _brl(x["valor"], True)) for x in d["sem_extrato"])))
        ops = d.get("operacoes_entre_empresas") or []
        if ops:
            p.append("<h6>%s</h6><ul>%s</ul>" % (
                escape(_("Operações entre empresas do grupo (as duas pontas)")), "".join(
                    "<li><b>%s</b> <span class='text-muted'>(%s)</span> %s</li>" % (
                        escape(o["texto"]), escape(" × ".join(o["itens"])),
                        self._lupa(lupas, o["texto"], o.get("ids"), o["valor"])) for o in ops)))
        soltos = [x for x in d.get("sem_efeito_caixa") or [] if not x.get("par")]
        if soltos:
            p.append("<h6>%s</h6><ul>%s</ul>" % (escape(_("Movimentos sem efeito em caixa")), "".join(
                "<li><span class='badge text-bg-light border'>%s</span> %s · %s · %s · %s%s %s</li>" % (
                    escape(x.get("tipo") or ""), escape(x.get("empresa_curta") or x["empresa"]),
                    escape(x["documento"]), escape(x["data"]), _brl(x["valor"]),
                    (" · " + escape(x["parceiro"])) if x.get("parceiro") else "",
                    "<div class='small text-muted'>%s %s</div>" % (
                        escape((x.get("ref") or "")[:160]),
                        self._lupa(lupas, x["documento"], x.get("ids"), x["valor"])))
                for x in soltos)))
        for empresa, r in (d.get("registrado_sem_extrato") or {}).items():
            if r.get("itens"):
                p.append("<h6>%s</h6><ul>%s</ul>" % (
                    escape(_("%s — registrado e ainda não conciliado com o extrato") % empresa),
                    "".join("<li>%s · %s · %s · %s</li>" % (
                        escape(x["documento"]), escape(x["data"]), _brl(x["valor"], True),
                        escape(x["ref"])) for x in r["itens"])))
        if len(p) == 1:
            p.append("<p class='text-muted'>%s</p>" % escape(_("Nada a conferir no período.")))
        return "".join(p)

    def _bloco_contador(self, d):
        itens = "".join(
            "<tr><td>%s<div class='small text-muted'>%s</div></td><td class='text-end'>%s</td></tr>"
            % (escape(x["rotulo"]), escape(x.get("explicacao") or ""), _brl(x["valor"], True))
            for x in d.get("do_resultado_ao_caixa") or [])
        return ("<details class='mt-4'><summary class='fs-5'>%s</summary>"
                "<h6 class='mt-2'>%s</h6><table class='table table-sm'>%s</table>"
                "<h6>%s</h6>%s</details>") % (
                    escape(_("Para o contador: do lucro ao caixa")),
                    escape(_("Do resultado ao caixa")), itens,
                    escape(_("Ponte completa por natureza contábil")), self._html(dict(
                        d, avisos=d.get("avisos") or [], relatorio="caminho_ponte")))
