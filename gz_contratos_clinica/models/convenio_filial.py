# -*- coding: utf-8 -*-
"""A "Filial que atende" do convênio só muda pelo gestor da clínica (FE3, 19/10/2026, E2-2).

O campo é do `gz_clinica` (`res.partner.convenio_company_id`, sem grupo), mas quem passou a
DEPENDER dele para decidir a empresa do documento é esta ponte: o termo nasce na empresa do
convênio (`_gz_termo_criar`), e o aceite antigo do vínculo também (`_gz_sign_empresa`) — o texto e
o selo saem com o certificado dela. Uma recepcionista só da FOR trocava a filial do convênio da
MFU para a FOR, e os termos seguintes desse convênio passavam a ser da FOR: a queixa do dono, por
troca de cadastro. A trava mora aqui, sem tocar o `gz_clinica` (o `-u gz_clinica` arrasta 26
módulos):

* trocar a filial (ou criar o convênio já com ela — conferido no convênio CRIADO, também pelo
  `default_` do contexto, FE3b) fora do `sudo`: só o Administrador da Clínica
  (`gz_clinica.group_gestor`, que o Gestor da Rede e o administrador do sistema herdam);
* e só entre empresas de quem grava — a de antes e a nova;
* cada troca fica no histórico do convênio (quem, de qual para qual).
"""
from odoo import _, api, models
from odoo.exceptions import AccessError

#: quem troca a "Filial que atende" (o gestor da rede e o `base.group_system` herdam o primeiro)
GRUPOS_DA_FILIAL = ("gz_clinica.group_gestor", "base.group_system")


class ResPartnerFilialDoConvenio(models.Model):
    _inherit = "res.partner"

    def _gz_filial_pode_mudar(self, nova):
        """Recusa (AccessError) quem não pode levar estes convênios para a filial `nova`."""
        if self.env.su:
            return
        usuario = self.env.user
        if not any(usuario.has_group(grupo) for grupo in GRUPOS_DA_FILIAL):
            raise AccessError(_(
                "A \"Filial que atende\" do convênio decide qual empresa assina e sela os termos "
                "dele: só o Administrador da Clínica a troca."))
        fora = (self.sudo().mapped("convenio_company_id") | nova) - usuario.company_ids
        if fora:
            raise AccessError(_(
                "Você não é da empresa %s: a \"Filial que atende\" do convênio só muda entre "
                "empresas suas.") % ", ".join(fora.mapped("name")))

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            Empresa = self.env["res.company"]
            for vals in vals_list:
                if vals.get("convenio_company_id"):
                    self.browse()._gz_filial_pode_mudar(
                        Empresa.browse(vals["convenio_company_id"]))
        parceiros = super().create(vals_list)
        if not self.env.su:
            # FE3b (E3-1): a filial que de fato ficou no convênio criado — o
            # `default_convenio_company_id` do contexto (e o `ir.default`) entra depois da conferência
            # do `vals`: a recepção só da FOR criava um convênio "da ICA".
            filiais = parceiros.sudo().mapped("convenio_company_id")
            if filiais:
                self.browse()._gz_filial_pode_mudar(filiais)
        return parceiros

    def write(self, vals):
        antes = {}
        if "convenio_company_id" in vals:
            nova = self.env["res.company"].browse(vals["convenio_company_id"] or [])
            mudam = self.filtered(lambda p: p.sudo().convenio_company_id != nova)
            if mudam:
                mudam._gz_filial_pode_mudar(nova)
                antes = {p.id: p.sudo().convenio_company_id for p in mudam}
        resultado = super().write(vals)
        for parceiro in self.filtered(lambda p: p.id in antes):
            de = antes[parceiro.id].name or _("todas")
            para = parceiro.sudo().convenio_company_id.name or _("todas")
            parceiro.sudo().message_post(
                body=_("Filial que atende: %(de)s → %(para)s (por %(quem)s). Os termos novos "
                       "deste convênio nascem na empresa nova.") % {
                    "de": de, "para": para, "quem": self.env.user.name},
                subtype_xmlid="mail.mt_note")
        return resultado
