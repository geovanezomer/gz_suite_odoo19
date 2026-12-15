# -*- coding: utf-8 -*-
"""A **transição dos links por token** da página de termos (parecer 07 §11; parecer 08 §5.12) —
por herança, sem tocar o `gz_contratos_clinica`.

Chave por unidade **"Links por token da página de termos desligados"** (padrão DESLIGADA: os links e
a Gestão de Contratos convivem, a fase 2 do §11.2). Ligada numa unidade:

* a página por token deixa de mostrar QUALQUER dado daquela unidade (termos, contratos parados,
  WhatsApp, notas, PDF): `_gz_unidades` do link não a inclui mais. O link que só tinha unidades
  desligadas deixa de valer (`_gz_por_token`, `_gz_valido`): quem abre vê "Esta página foi
  substituída pela Gestão de Contratos", sem dado nenhum; a sessão aberta pelo link cai na
  requisição seguinte, com a mesma página;
* o link que tem OUTRA unidade ainda ligada continua, só com ela;
* nada se apaga: o link, as unidades dele e o registro de acessos (`gz.termo.link.log`) ficam como
  estavam (a retenção de sempre). Desligar a chave de novo devolve o link (reversível);
* gerar ou prorrogar o link de uma unidade desligada é recusado (fase 1, "congelar": no servidor,
  não só o menu).

O token inexistente, revogado ou vencido continua com a página neutra de sempre (a substituição só
aparece para o link que valeria): não revela nada a quem tenta adivinhar.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

#: a marca da requisição: o link desta requisição foi substituído (a página certa, não a neutra)
MARCA_REQUISICAO = "gz_rc_link_substituido"


def marcar_substituido():
    if request:
        setattr(request, MARCA_REQUISICAO, True)


class ResCompanyLinksToken(models.Model):
    _inherit = "res.company"

    gz_rc_links_desligados = fields.Boolean(
        "Links por token da página de termos desligados", default=False,
        help="Desligada (o padrão): os links por token da página de termos e a Gestão de "
             "Contratos convivem. Ligada: a página por token não mostra mais nada desta unidade "
             "(\"Esta página foi substituída pela Gestão de Contratos\") e os links só desta "
             "unidade deixam de valer. Nada é apagado (links e registro de acessos ficam); "
             "desligar de novo devolve os links. Antes de ligar: a recepção já usa a Gestão de "
             "Contratos e os \"Contratos parados\" estão no CRM.")


class GzTermoLinkTransicao(models.Model):
    _inherit = "gz.termo.link"

    def _gz_rc_substituido(self):
        """O link só tem unidades com os links desligados (nada mais a mostrar)."""
        self.ensure_one()
        unidades = self.sudo().company_ids
        return bool(unidades) and all(unidades.mapped("gz_rc_links_desligados"))

    def _gz_unidades(self):
        """As unidades do link que ainda valem pela página por token."""
        return super()._gz_unidades().filtered(lambda empresa: not empresa.gz_rc_links_desligados)

    def _gz_valido(self):
        valido = super()._gz_valido()
        if valido and self._gz_rc_substituido():
            marcar_substituido()
            return False
        return valido

    @api.model
    def _gz_por_token(self, token):
        link = super()._gz_por_token(token)
        if link and link._gz_rc_substituido():
            marcar_substituido()
            return self.browse()
        return link

    def action_gerar(self):
        self._gz_rc_recusar_desligado()
        return super().action_gerar()

    def action_prorrogar(self):
        self._gz_rc_recusar_desligado()
        return super().action_prorrogar()

    def _gz_rc_recusar_desligado(self):
        for link in self:
            if link._gz_rc_substituido():
                raise UserError(self.env._(
                    "Os links por token de %(u)s estão desligados (a recepção usa a Gestão de "
                    "Contratos). Para gerar ou prorrogar, desligue antes a chave \"Links por token "
                    "da página de termos desligados\" da unidade.",
                    u=", ".join(link.sudo().company_ids.mapped("name"))))
