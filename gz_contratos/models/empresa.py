# -*- coding: utf-8 -*-
"""Quem assina pela empresa: a EMPRESA DO CONTRATO (19/10/2026, entrega 1910a).

Pedido do dono: "'Quem assina' pela empresa não pode ser 1 só pelas 5 empresas — é individual de
cada empresa, até porque temos 2 fora do grupo matriz e filial". Revoga a decisão de 24/09/2026
(um representante global, parâmetro `gz_contratos.representante_id`).

* **Representante e cargo** são campos da empresa, na aba "Certificado Digital" do cadastro
  (a mesma do certificado que sela os documentos, do `gz_sign`). Sem representante, quem assina
  é a própria empresa (o contato dela).
* **Canal do encarregado de dados** citado no contrato: o telefone do cadastro da empresa do
  contrato (sem telefone, o e-mail). Nada a configurar em Contratos.

Só o administrador (`base.group_system`) lê e grava os dois campos pela tela e pelo RPC; o
contrato os lê em `sudo`, nos ajudantes privados abaixo.
"""
from odoo import api, fields, models

from odoo.addons.gz_sign.models.gz_sign_seguranca import gz_sign_fone_legivel


class ResCompanyContratos(models.Model):
    _inherit = "res.company"

    gz_contratos_representante_id = fields.Many2one(
        "res.partner", string="Representante legal", groups="base.group_system",
        help="Pessoa que assina pela empresa nos contratos que exigem a assinatura da empresa "
             "(entra como Contratada). Em branco, quem assina é a própria empresa. Os termos da "
             "clínica não pedem: neles, a empresa autentica o documento com o selo digital.")
    gz_contratos_representante_cargo = fields.Char(
        string="Cargo do representante", groups="base.group_system",
        help="Ex.: Sócio-administrador. Sai no texto do contrato ({{ representante.cargo }}). "
             "Sem representante, {{ representante.nome }} é a própria empresa e o cargo sai "
             "como estiver aqui (em branco, vazio).")
    gz_contratos_encarregado_canal = fields.Char(
        string="Canal do encarregado (LGPD)", compute="_compute_gz_contratos_encarregado_canal",
        help="O que o contrato cita como canal para os direitos do titular dos dados: o "
             "telefone do cadastro desta empresa (sem telefone, o e-mail).")

    @api.depends("phone", "email")
    def _compute_gz_contratos_encarregado_canal(self):
        for empresa in self:
            empresa.gz_contratos_encarregado_canal = empresa._gz_contratos_canal_encarregado()

    def _gz_contratos_quem_assina(self):
        """`(contato, cargo)` de quem assina por esta empresa: o representante dela ou, sem ele,
        o contato da própria empresa. Em `sudo` (os campos são do administrador; quem gera o
        contrato é a recepção)."""
        self.ensure_one()
        empresa = self.sudo()
        return (empresa.gz_contratos_representante_id or empresa.partner_id,
                empresa.gz_contratos_representante_cargo or "")

    def _gz_contratos_canal_encarregado(self):
        """O telefone do cadastro como as pessoas o leem; sem telefone, o e-mail; sem os dois,
        vazio (e o contrato que cita o canal não é gerado)."""
        self.ensure_one()
        empresa = self.sudo()
        if (empresa.phone or "").strip():
            return gz_sign_fone_legivel(empresa.phone)
        return (empresa.email or "").strip()

    def _gz_contratos_sem_certificado(self):
        """As empresas ativas (deste conjunto) que hoje não selam: sem certificado válido."""
        return self.sudo().filtered(lambda e: not e._gz_certificado_valido())
