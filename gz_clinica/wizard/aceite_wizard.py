# -*- coding: utf-8 -*-
"""Assistente único do aceite — três meios, um registro (23/09/2026).

Obra 2811 (F3.1, ENG-1/ODO-3/PRD-2): o assistente fica só com o termo impresso e assinado. O
código (0 uso) e a assinatura antiga saem da tela; o servidor recusa o código
(`aceite_contrato.ACEITE_POR_CODIGO_CONGELADO`). Os valores de `metodo` ficam (quem já chama pela
API não quebra), e os campos do código ficam no modelo até a remoção do código congelado."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzClinicaAceiteWizard(models.TransientModel):
    _name = "gz.clinica.aceite.wizard"
    _description = "Registrar aceite do contrato"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, readonly=True,
        help="Contrato do titular que está aceitando.")
    metodo = fields.Selection([
        ("whatsapp", "Código por WhatsApp e e-mail"),
        ("assinatura", "Assinatura eletrônica"),
        ("presencial", "Termo impresso e assinado"),
    ], required=True, default="presencial",
        help="O termo impresso e assinado é digitalizado e anexado. (O código e a assinatura pelo "
             "vínculo estão desativados: o termo eletrônico é assinado pelo termo.)")
    # Obra 0811 (ENG-CONTATO-8): só LEITURA — o celular do cadastro. O código vai ao contato do
    # cadastro (`gz_enviar_codigo_aceite`), nunca a um número digitado aqui: quem digitava o
    # próprio celular recebia o código e registrava o aceite no lugar do titular.
    telefone = fields.Char(
        string="Celular do cadastro", compute="_compute_telefone",
        help="O código vai a este celular e ao e-mail do cadastro do titular. Está errado? Use "
             "\"Atualizar contato\" antes.")
    codigo_enviado = fields.Boolean(readonly=True)
    # FW2b: por onde o código chegou (WhatsApp e/ou e-mail), para a recepção
    aviso_codigo = fields.Char(readonly=True)
    codigo = fields.Char(help="Os 6 dígitos que o titular recebeu.")
    arquivo = fields.Binary(string="Termo assinado",
                            help="O termo impresso, assinado e digitalizado.")
    arquivo_nome = fields.Char()

    @api.depends("vinculo_id")
    def _compute_telefone(self):
        for assistente in self:
            # no ambiente de quem abriu: o vínculo e o contato que ele já pode ler
            assistente.telefone = assistente.vinculo_id.paciente_id.phone or ""

    def _reabrir(self):
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": self.id, "view_mode": "form", "target": "new",
                "name": _("Registrar aceite do contrato")}

    def action_enviar_codigo(self):
        self.ensure_one()
        aviso = self.vinculo_id.gz_enviar_codigo_aceite()
        self.write({"codigo_enviado": True,
                    "aviso_codigo": aviso if isinstance(aviso, str) else False})
        return self._reabrir()

    def action_confirmar(self):
        self.ensure_one()
        vinculo = self.vinculo_id
        if self.metodo == "assinatura":
            return vinculo.action_gz_aceite_assinatura()
        if self.metodo == "whatsapp":
            vinculo.gz_confirmar_codigo_aceite(self.codigo)
        else:
            if not self.arquivo:
                raise UserError(_("Anexe o termo assinado."))
            vinculo.gz_registrar_aceite(
                "presencial",
                _("Termo impresso anexado por %s") % self.env.user.name,
                documento=self.arquivo, nome_documento=self.arquivo_nome)
        return {"type": "ir.actions.act_window_close"}
