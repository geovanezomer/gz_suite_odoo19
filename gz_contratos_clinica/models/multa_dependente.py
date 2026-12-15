# -*- coding: utf-8 -*-
"""S9 (sabatina do dono, 06/12/2026; obra ARQ F3): a multa PRÓPRIA do dependente só vale para quem
entrou por um termo cuja VERSÃO tem a cláusula (o texto é do advogado — não é escrito aqui).

* A versão do modelo do termo ganha a marca "Tem a cláusula da multa do dependente"
  (`gz_multa_dependente`), posta ao criar a versão nova (a publicada não muda).
* O vínculo do dependente responde ao núcleo (`_gz_tem_clausula_multa_dependente`, o despacho de
  `gz_clinica`): tem a cláusula quem entrou (termo de ADESÃO ou de INCLUSÃO, assinado) por uma
  versão marcada. Quem já estava dentro, não — o comportamento de hoje.
"""
from odoo import fields, models

from odoo.addons.gz_base.models.gz_extensao import gz_despacho

#: os termos pelos quais alguém ENTRA na família
EFEITOS_DE_ENTRADA = ("adesao", "inclusao")


class GzContratoModeloVersaoMultaDependente(models.Model):
    _inherit = "gz.contrato.modelo.versao"

    gz_multa_dependente = fields.Boolean(
        "Tem a cláusula da multa do dependente", copy=True,
        help="S9: marque na versão NOVA do termo (adesão ou inclusão) que traz a cláusula da multa "
             "própria do dependente. Quem entrar por esta versão tem permanência própria: sair "
             "antes cobra a mensalidade dele pelos meses que faltam. Quem já estava dentro não "
             "tem multa própria.")


class VinculoClausulaMultaDependente(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @gz_despacho
    def _gz_tem_clausula_multa_dependente(self):
        self.ensure_one()
        if super()._gz_tem_clausula_multa_dependente():
            return True
        return bool(self.env["gz.contrato"].sudo().search_count([
            ("dependente_vinculo_ids", "in", self.ids), ("estado", "=", "assinado"),
            ("tipo_id.efeito", "in", EFEITOS_DE_ENTRADA),
            ("versao_id.gz_multa_dependente", "=", True)], limit=1))
