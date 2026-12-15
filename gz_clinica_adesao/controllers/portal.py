# -*- coding: utf-8 -*-
"""O portal também passa pela aprovação humana (28/09/2026).

O portal incluía o dependente ATIVO na hora. Com o OK final sempre humano,
o botão do portal leva ao formulário do autoatendimento — já identificado,
porque a pessoa está logada — com o mesmo termo e a mesma aprovação.
"""
import secrets

from odoo import fields
from odoo.http import request, route

from odoo.addons.gz_clinica.controllers.portal_paciente import GzClinicaPortal

from .main import gravar_antes_da_sessao


class GzClinicaPortalAutoatendimento(GzClinicaPortal):

    @route()
    @gravar_antes_da_sessao    # FN7: a sessão aponta o pedido só com ele gravado
    def portal_dependente_novo(self, nome=None, **kw):
        parceiro = request.env.user.partner_id
        vinculo = request.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", parceiro.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True)], limit=1)
        if not vinculo:
            return request.redirect("/my/dependentes?erro=sem_convenio")
        convenio = vinculo.convenio_id
        Adesao = request.env["gz.clinica.adesao"].sudo()
        # Pedido em andamento (10/10/2026): o portal abre ESSE pedido para
        # alterar, em vez de começar um segundo para a mesma família.
        em_curso = Adesao._gz_em_curso(titular=parceiro)
        if em_curso:
            request.session["gz_adesao"] = {"id": em_curso.id,
                                            "token": em_curso._gz_abrir_para_editar()}
            return request.redirect("/adesao")
        adesao = Adesao.create({
            "titular_id": parceiro.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": convenio.id,
            "company_id": (convenio.convenio_company_id or request.website.company_id).id,
            "cpf": "".join(c for c in (parceiro.vat or "") if c.isdigit()),
            "estado": "identificada", "identificada_em": fields.Datetime.now(),
            "website_id": request.website.id, "pagina": "/my/dependentes",
            "ip": request.httprequest.remote_addr,
        })
        token = secrets.token_urlsafe(24)
        adesao.acesso_hash = adesao._gz_hash(token)
        request.session["gz_adesao"] = {"id": adesao.id, "token": token}
        return request.redirect("/adesao")
