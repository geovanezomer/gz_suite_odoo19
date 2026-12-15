# -*- coding: utf-8 -*-
"""Arquivar o paciente = sair do convênio (auditoria de 24/09/2026).

Paciente não se apaga (CFM 1.821): quem sai do convênio é ARQUIVADO, e
quem volta é DESARQUIVADO. Antes, os dois caminhos não se falavam:

* arquivar o paciente na tela deixava o VÍNCULO ATIVO — a família seguia
  contando na mensalidade e na conferência da cooperativa, sem aviso;
* sair do convênio (exclusão, cancelamento, remessa) não arquivava.

A regra agora é simétrica:

    vínculo inativo  ──▶ paciente arquivado (sem outro vínculo ativo)
    vínculo ativo    ──▶ paciente desarquivado
    arquivar na tela com vínculo ativo ──▶ RECUSADO, com orientação
    desarquivar na tela ──▶ só desarquiva (volta como particular)

Arquivar na tela é recusado, e não convertido em cancelamento, porque
cancelar o titular cobra multa e derruba a família: um clique por engano
não pode ter essas consequências. O caminho é o botão próprio.

Paciente ligado a usuário ATIVO (portal) não é arquivado — o Odoo
recusa, e a recusa derrubaria a remessa inteira. Fica registrado no
cadastro por que continuou ativo.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError

from .gz_marcas import MARCA, gz_marca


class ResCompanyArquivo(models.Model):
    _inherit = "res.company"

    gz_arquivar_ao_sair = fields.Boolean(
        string="Arquivar o paciente ao sair do convênio", default=True,
        help="Quem sai do convênio (exclusão, cancelamento ou remessa da "
             "cooperativa) e não tem outro convênio ativo é arquivado; ao "
             "voltar, é desarquivado. O histórico clínico fica preservado.")


class ResConfigSettingsArquivo(models.TransientModel):
    _inherit = "res.config.settings"

    gz_arquivar_ao_sair = fields.Boolean(
        related="company_id.gz_arquivar_ao_sair", readonly=False)


class ResPartnerArquivo(models.Model):
    _inherit = "res.partner"

    def write(self, vals):
        # A marca `gz_arquivar_pelo_vinculo` é do servidor (FF3c, 19/10/2026: a sentinela,
        # `gz_marcas.py`): posta só por `_gz_arquivar_quem_saiu`. Vinda do cliente, ela arquivava o
        # paciente com convênio ativo — o vínculo seguia na mensalidade e na conferência.
        if "active" in vals and not vals["active"] and \
                not gz_marca(self.env, "gz_arquivar_pelo_vinculo"):
            ativos = self.env["gz.clinica.paciente.convenio"].sudo().search([
                ("paciente_id", "in", self.ids), ("ativo", "=", True)])
            if ativos:
                v = ativos[0]
                caminho = _("\"Cancelar contrato\"") \
                    if v.tipo_titularidade == "titular" else \
                    _("desmarcar \"Ativo\" no convênio (exclusão do "
                      "dependente)")
                raise UserError(_(
                    "%(nome)s tem convênio ativo com %(conv)s. Arquivar não "
                    "encerra o convênio: use %(caminho)s. Ao sair do "
                    "convênio, o paciente é arquivado automaticamente."
                ) % {"nome": v.paciente_id.name,
                     "conv": v.convenio_id.display_name, "caminho": caminho})
        return super().write(vals)


class PacienteConvenioArquivo(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_arquivar_quem_saiu(self):
        Vinculo = self.sudo()
        for paciente in self.mapped("paciente_id"):
            empresa = paciente.company_id or self.env.company
            if not empresa.gz_arquivar_ao_sair or not paciente.active:
                continue
            if Vinculo.search_count([("paciente_id", "=", paciente.id),
                                     ("ativo", "=", True)]):
                continue  # outro convênio ativo: continua paciente ativo
            if paciente.user_ids.filtered("active"):
                paciente.message_post(body=_(
                    "Saiu do convênio, mas não foi arquivado: tem acesso "
                    "ativo ao portal. Arquive o usuário antes, se for o "
                    "caso."), subtype_xmlid="mail.mt_note")
                continue
            paciente.sudo().with_context(gz_arquivar_pelo_vinculo=MARCA).write(
                {"active": False})
            paciente.message_post(body=_(
                "Arquivado ao sair do convênio. O histórico clínico fica "
                "preservado; ao voltar ao convênio, é desarquivado."),
                subtype_xmlid="mail.mt_note")

    def _gz_desarquivar_quem_voltou(self):
        voltando = self.mapped("paciente_id").filtered(lambda p: not p.active)
        if voltando:
            voltando.sudo().write({"active": True})
            for paciente in voltando:
                paciente.message_post(body=_(
                    "Desarquivado ao voltar ao convênio."),
                    subtype_xmlid="mail.mt_note")

    def write(self, vals):
        saindo = entrando = self.browse()
        if "ativo" in vals:
            saindo = self.filtered("ativo") if not vals["ativo"] \
                else self.browse()
            entrando = self.filtered(lambda v: not v.ativo) \
                if vals["ativo"] else self.browse()
        # Desarquivar ANTES: a reinclusão e a readesão leem o cadastro.
        entrando._gz_desarquivar_quem_voltou()
        resultado = super().write(vals)
        saindo._gz_arquivar_quem_saiu()
        return resultado
