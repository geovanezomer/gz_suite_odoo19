# -*- coding: utf-8 -*-
"""O "Registrar falecimento" do backend (obra 0811, lote N1a — correção 2, Minor 3).

Com `falecido` só leitura na ficha (SEG-10), o gestor (ou o administrador) precisa marcar o
falecimento sem depender da tela do balcão: a data e, se houver, a certidão — registra e confirma
de uma vez (`res.partner._gz_registrar_e_confirmar_falecimento`, com a marca). O balcão continua
com o "falecimento informado" (`_gz_registrar_falecimento`), que o gestor confirma depois.
"""
from odoo import fields, models


class GzClinicaFalecimentoWizard(models.TransientModel):
    _name = "gz.clinica.falecimento.wizard"
    _description = "Registrar falecimento (gestor)"

    partner_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                 ondelete="cascade")
    data_falecimento = fields.Date("Data do falecimento", required=True)
    certidao = fields.Binary("Certidão de óbito", attachment=False,
                             help="Opcional: a foto ou o PDF da certidão.")
    certidao_nome = fields.Char("Nome do arquivo")

    def action_registrar(self):
        """Registra e confirma (gestor ou administrador; o contato visível a quem confirma)."""
        self.ensure_one()
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(("admin",), "Registrar falecimento")
        self.partner_id.check_access("read")
        self.partner_id._gz_registrar_e_confirmar_falecimento(
            self.data_falecimento, self.env.user, self.env.company,
            certidao=self.certidao or None)
        return {"type": "ir.actions.act_window_close"}
