# -*- coding: utf-8 -*-
"""Linha de repasse da clínica → repasse do RH em que foi apurada (B1).

A linha é congelada (T9): o `write` só aceita os campos de
`_gz_campos_gravaveis()`, e a situação só muda pelos caminhos do sistema
(A-02, `gz_clinica_repasse/models/repasse_linha.py`). A ponte grava
`gz_repasse_id` junto com a situação, por dois caminhos:

* "Trazer produção" apura (`apuracao`: `estado='apurado'`, `apurado_em`,
  `apuracao_ref`, `gz_repasse_id`) — e só apura DENTRO de um repasse;
* soltar libera (`soltar`: `estado='liberado'`, sem repasse).
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.gz_clinica_repasse.models.repasse_linha import (
    CAMINHO_APURACAO, CAMINHO_SOLTAR)


class GzClinicaRepasseLinhaRh(models.Model):
    _inherit = "gz.clinica.repasse.linha"

    gz_repasse_id = fields.Many2one(
        "gz.repasse", string="Repasse do RH", ondelete="set null",
        index=True,
        help="Repasse mensal do RH em que esta linha foi apurada. Voltar o "
             "repasse para rascunho ou apagá-lo solta a linha.")

    def _gz_campos_gravaveis(self):
        """A ponte grava o repasse em que a linha foi apurada."""
        return frozenset(super()._gz_campos_gravaveis()) | {"gz_repasse_id"}

    def _gz_campos_do_caminho(self, caminho):
        """Apurar e soltar gravam também o repasse do RH."""
        campos = frozenset(super()._gz_campos_do_caminho(caminho))
        if caminho in (CAMINHO_APURACAO, CAMINHO_SOLTAR):
            campos |= {"gz_repasse_id"}
        return campos

    def _gz_conferir_transicoes(self, vals, caminho):
        """Apurada só dentro de um repasse do RH (A-02): a linha apurada sem
        repasse não é paga por ninguém e não volta pelo "soltar"."""
        super()._gz_conferir_transicoes(vals, caminho)
        if vals["estado"] != "apurado":
            return
        for rec in self.filtered(lambda r: r.estado != "apurado"):
            repasse = vals["gz_repasse_id"] if "gz_repasse_id" in vals \
                else rec.gz_repasse_id
            if not repasse:
                raise UserError(self.env._(
                    "A linha de repasse %(linha)s só é apurada dentro de um "
                    "repasse do RH, pelo botão \"Trazer produção\".",
                    linha=rec.display_name))

    @api.constrains("estado", "gz_repasse_id")
    def _check_gz_repasse_apurado(self):
        """Presa a um repasse do RH ⇒ apurada: liberada com repasse
        entraria de novo no "Trazer produção" de outro repasse, e
        cancelada com repasse continuaria somando no acréscimo dele."""
        for linha in self:
            if linha.gz_repasse_id and linha.estado != "apurado":
                raise ValidationError(self.env._(
                    "A linha de repasse %(linha)s está presa ao repasse "
                    "%(repasse)s e não está apurada. Para tirá-la, volte o "
                    "repasse ao rascunho.", linha=linha.display_name,
                    repasse=linha.gz_repasse_id.display_name))
