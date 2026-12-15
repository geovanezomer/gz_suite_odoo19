# -*- coding: utf-8 -*-
"""Configurações de Contratos.

**Quem assina pela empresa é a empresa do contrato (19/10/2026, entrega 1910a).** Até a
19.0.1.7.0, um representante legal e um "Contato do Encarregado" valiam para as cinco empresas
(parâmetros `gz_contratos.representante_id`, `representante_cargo` e `encarregado_contato`,
decisão de 24/09/2026 — revogada pelo dono). Agora: representante e cargo são campos de cada
empresa (`models/empresa.py`), o canal do encarregado é o telefone do cadastro dela, e o selo
digital usa o certificado dela (`gz_sign`). A migração 19.0.1.8.0 leva o que havia e apaga os
parâmetros. Esta tela só mostra a situação das empresas e leva à lista delas.
"""
from odoo import api, fields, models

PREFIXO = "gz_contratos."


class GzContratoConfig(models.AbstractModel):
    """Leitura das configurações para o código.

    `@api.private` (varredura de RPC da auditoria de 16/10/2026): lê em `sudo` (parâmetro do
    sistema), e o `call_kw` do Odoo 19 não confere acesso — qualquer usuário logado, até o
    portal, lia. Só Python chama."""

    _name = "gz.contrato.config"
    _description = "Configurações de contratos"

    @api.private
    @api.model
    def gz_param(self, chave):
        return self.env["ir.config_parameter"].sudo().get_param(
            PREFIXO + chave) or ""


class ResConfigSettingsContratos(models.TransientModel):
    _inherit = "res.config.settings"

    gz_contratos_sem_certificado = fields.Char(
        string="Empresas sem certificado válido",
        compute="_compute_gz_contratos_sem_certificado",
        help="Empresas ativas cujos documentos saem sem o selo digital, por não terem "
             "certificado válido.")

    gz_contratos_sem_canal = fields.Char(
        string="Empresas sem telefone nem e-mail",
        compute="_compute_gz_contratos_sem_certificado",
        help="Empresas ativas sem telefone nem e-mail no cadastro: o contrato ou termo que cita o "
             "canal do encarregado de dados não é gerado nelas.")

    def _compute_gz_contratos_sem_certificado(self):
        empresas = self.env["res.company"].sudo().search([], order="sequence, id")
        sem = empresas._gz_contratos_sem_certificado()
        texto = ""
        if sem:
            texto = self.env._(
                "Sem certificado: %s — os documentos delas saem sem selo.",
                ", ".join(sem.mapped("name")))
        # FE2 (E1-M1): ao lado, as que não têm o canal do encarregado no cadastro.
        sem_canal = empresas.filtered(lambda e: not e._gz_contratos_canal_encarregado())
        texto_canal = ""
        if sem_canal:
            texto_canal = self.env._(
                "Sem telefone nem e-mail no cadastro: %s — o contrato ou termo que cita o canal "
                "do encarregado de dados não é gerado nelas.", ", ".join(sem_canal.mapped("name")))
        for config in self:
            config.gz_contratos_sem_certificado = texto
            config.gz_contratos_sem_canal = texto_canal
