# -*- coding: utf-8 -*-
"""Modelo de contrato com VERSÃO congelada.

O texto usa `{{ campo }}` (motor nativo de modelos do Odoo, o mesmo dos
e-mails). Versão publicada é IMUTÁVEL: o contrato assinado guarda a versão
e o PDF exatos. Mudar o texto é publicar versão nova — o mesmo princípio
do plano comercial congelado na adesão.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzContratoModelo(models.Model):
    _name = "gz.contrato.modelo"
    _description = "Modelo de contrato"
    _order = "name"

    name = fields.Char(string="Modelo", required=True,
                       help="Ex.: Contrato de Adesão — Cooperativas.")
    tipo_id = fields.Many2one("gz.contrato.tipo", string="Tipo",
                              required=True, help="Tipo que usa este modelo.")
    active = fields.Boolean(default=True)
    versao_ids = fields.One2many("gz.contrato.modelo.versao", "modelo_id",
                                 string="Versões",
                                 help="Histórico do texto. A publicada mais "
                                      "recente é a usada nos novos contratos.")
    versao_atual_id = fields.Many2one(
        "gz.contrato.modelo.versao", compute="_compute_versao_atual",
        string="Versão em uso", help="A publicada mais recente.")

    @api.depends("versao_ids.estado", "versao_ids.numero")
    def _compute_versao_atual(self):
        for modelo in self:
            publicadas = modelo.versao_ids.filtered(
                lambda v: v.estado == "publicada")
            modelo.versao_atual_id = publicadas.sorted(
                "numero", reverse=True)[:1]


class GzContratoModeloVersao(models.Model):
    _name = "gz.contrato.modelo.versao"
    _description = "Versão do modelo de contrato"
    _order = "modelo_id, numero desc"

    modelo_id = fields.Many2one("gz.contrato.modelo", required=True,
                                ondelete="cascade", index=True,
                                help="Modelo desta versão.")
    numero = fields.Integer(string="Versão", required=True, default=1,
                            help="Número da versão.")
    estado = fields.Selection([("rascunho", "Rascunho"),
                               ("publicada", "Publicada")],
                              default="rascunho", required=True,
                              help="Publicada não muda mais.")
    publicada_em = fields.Datetime(string="Publicada em", readonly=True,
                                   help="Quando passou a valer.")
    corpo = fields.Html(
        string="Texto do contrato", sanitize_style=True,
        help="Use {{ campo }} para os dados preenchidos pelo sistema. Ex.: "
             "{{ contratante.nome }}, {{ empresa.cnpj }}, "
             "{{ contrato.numero }}.")
    anexo_ids = fields.One2many("gz.contrato.modelo.anexo", "versao_id",
                                string="Anexos", copy=True,
                                help="Anexos na ordem em que saem no PDF.")
    contrato_count = fields.Integer(
        string="Contratos emitidos", compute="_compute_contrato_count",
        help="Contratos gerados com esta versão.")

    @api.depends("modelo_id.name", "numero")
    def _compute_display_name(self):
        for v in self:
            v.display_name = "%s — v%s" % (v.modelo_id.name or "", v.numero)

    def _compute_contrato_count(self):
        dados = self.env["gz.contrato"]._read_group(
            [("versao_id", "in", self.ids)], ["versao_id"], ["__count"])
        contagem = {v.id: n for v, n in dados}
        for v in self:
            v.contrato_count = contagem.get(v.id, 0)

    def write(self, vals):
        # FE2 (varredura de contextos): "publicando" só vale no servidor (`sudo`) — vinda do RPC,
        # a marca deixava o gerente reescrever uma versão publicada (o texto dos já emitidos).
        if not (self.env.su and self.env.context.get("gz_publicando")) and self.filtered(
                lambda v: v.estado == "publicada"):
            raise UserError(_(
                "Versão publicada não muda — os contratos já emitidos "
                "apontam para ela. Crie uma nova versão."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda v: v.estado == "publicada" or
                         v.contrato_count):
            raise UserError(_("Versão publicada ou já usada não se apaga."))
        return super().unlink()

    def action_publicar(self):
        self.check_access("write")             # FE2: a gravação vai em `sudo`
        for v in self:
            if not v.corpo:
                raise UserError(_("A versão não tem texto."))
            v.sudo().with_context(gz_publicando=True).write(
                {"estado": "publicada", "publicada_em": fields.Datetime.now()})

    def action_nova_versao(self):
        self.ensure_one()
        self.check_access("write")             # FE2: a cópia vai em `sudo`
        maior = max(self.modelo_id.versao_ids.mapped("numero") or [0])
        nova = self.sudo().with_context(gz_publicando=True).copy(
            {"numero": maior + 1, "estado": "rascunho", "publicada_em": False})
        return {"type": "ir.actions.act_window", "res_model": self._name,
                "res_id": nova.id, "view_mode": "form"}


class GzContratoModeloAnexo(models.Model):
    _name = "gz.contrato.modelo.anexo"
    _description = "Anexo do modelo de contrato"
    _order = "sequence, id"

    versao_id = fields.Many2one("gz.contrato.modelo.versao", required=True,
                                ondelete="cascade", index=True,
                                help="Versão a que o anexo pertence.")
    sequence = fields.Integer(default=10)
    titulo = fields.Char(required=True,
                         help="Ex.: Anexo I — Partes e Grupo Familiar.")
    gerador = fields.Selection(
        [("texto", "Texto (com campos)"),
         ("partes", "Gerado: partes e signatários")],
        default="texto", required=True,
        help="Texto: escrito aqui, com {{ campos }}. Gerado: montado pelo "
             "sistema a partir do cadastro — não é digitado. A integração "
             "com a clínica acrescenta grupo familiar e condições do plano.")
    corpo = fields.Html(sanitize_style=True,
                        help="Usado quando o anexo é de texto.")

    def write(self, vals):
        if not (self.env.su and self.env.context.get("gz_publicando")) and self.mapped(
                "versao_id").filtered(lambda v: v.estado == "publicada"):
            raise UserError(_("Anexo de versão publicada não muda."))
        return super().write(vals)
