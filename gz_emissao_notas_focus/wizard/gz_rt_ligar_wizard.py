# -*- coding: utf-8 -*-
"""A prévia de "Ligar a reforma nesta empresa" (RT27 fase 1, item B do PLANO v2).

Só mostra e confirma: o que entra na lista é ``res.company._gz_rt_previa()`` e o que roda ao
confirmar é ``res.company._gz_rt_ligar(assinatura)`` — os donos. Abrir a janela não grava nada
além do próprio registro transitório; a assinatura amarra a confirmação ao que foi mostrado.
"""
from markupsafe import Markup

from odoo import _, api, fields, models


class GzRtLigarWizard(models.TransientModel):
    _name = "gz.rt.ligar.wizard"
    _description = "Prévia: ligar a Reforma Tributária 2027 nesta empresa"

    company_id = fields.Many2one("res.company", string="Empresa", required=True,
                                 readonly=True)
    previa = fields.Html(string="O que será feito", readonly=True)
    assinatura = fields.Char(readonly=True)
    tem_bloqueio = fields.Boolean(readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        empresa = self.env["res.company"].browse(
            vals.get("company_id") or self.env.company.id)
        empresa._gz_rt_exigir_administrador()
        previa = empresa._gz_rt_previa()
        vals.update(company_id=empresa.id, assinatura=previa["assinatura"],
                    tem_bloqueio=bool(previa["bloqueios"]),
                    previa=self._gz_html(empresa, previa))
        return vals

    @api.model
    def _gz_html(self, empresa, previa):
        """Apresentação da prévia (o conteúdo é do dono)."""
        def lista(textos):
            return Markup("<ul>%s</ul>") % Markup("").join(
                Markup("<li>%s</li>") % t for t in textos)
        partes = [Markup("<p><b>%s</b></p>") % empresa.name]
        if previa["bloqueios"]:
            partes += [Markup("<p><b>%s</b></p>") % _("Não dá para ligar ainda. Falta:"),
                       lista(previa["bloqueios"])]
            return Markup("").join(partes)
        titulos = {"conta": _("Contas"), "rotulo": _("Rótulos corrigidos"),
                   "grupo": _("Grupos de imposto"), "imposto": _("Impostos (alíquota da "
                                                                  "vigência)")}
        for tipo, titulo in titulos.items():
            textos = [i["texto"] for i in previa["itens"] if i["tipo"] == tipo]
            if textos:
                partes += [Markup("<p><b>%s</b></p>") % titulo, lista(textos)]
        if not any(i["tipo"] == "imposto" for i in previa["itens"]):
            partes.append(Markup("<p>%s</p>") % _(
                "Simples Nacional: só as contas (a CBS/IBS vai no DAS, sem imposto na fatura)."))
        partes.append(Markup("<p>%s</p>") % _(
            "Nada foi gravado. Ao confirmar, a reforma fica ligada nesta empresa e o que está "
            "acima é feito; o registro vai ao histórico da empresa."))
        return Markup("").join(partes)

    def action_confirmar(self):
        self.ensure_one()
        self.company_id._gz_rt_ligar(assinatura=self.assinatura)
        return {"type": "ir.actions.client", "tag": "reload"}
