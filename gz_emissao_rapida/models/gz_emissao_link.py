# -*- coding: utf-8 -*-
"""
Link de acesso à tela pública de emissão.

Cada operador recebe um link próprio, com token aleatório na URL. Isso
substitui a ideia de usar o CNPJ como senha: CNPJ não é secreto — está em
toda nota que a empresa já emitiu, no site, no cartão e na Receita. Quem
tivesse a URL poderia gerar documento fiscal em nome da empresa, com ISS a
recolher e prazo de cancelamento.

O token resolve isso sem perder praticidade: não é adivinhável, some da
memória de quem não deve tê-lo, e pode ser revogado individualmente sem
afetar os demais operadores.
"""
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzEmissaoLink(models.Model):
    _name = "gz.emissao.link"
    _description = "Link de Emissão Rápida"
    _order = "company_id, name"

    name = fields.Char(
        string="Operador", required=True,
        help="Quem usa este link. Aparece no registro de cada nota emitida, "
             "para que se saiba quem gerou o quê.")
    # POR QUE ESTE TOKEN FICA EM CLARO — decisão deliberada, não
    # esquecimento. O padrão da casa (gz_base/models/gz_token.py) é
    # gravar SHA-256; as sessões da API do paciente fazem isso. Aqui
    # NÃO, porque este token é RE-EXIBÍVEL por desenho: `_compute_url`
    # reconstrói o link para o operador copiar de novo, o recibo
    # público monta `/emitir/<token>`, e os templates da tela usam
    # `link.token` no action do form. Hash quebraria os três — exigiria
    # o fluxo "mostrar uma vez + rotação", que é decisão de operação.
    #
    # O que compensa o claro: o link não dá acesso a dado algum (só
    # emite, com teto de valor), é revogável por operador
    # (`action_regenerar_token` / arquivar), e a leitura do campo é
    # restrita ao backoffice. Se um dia o fluxo mudar para
    # mostrar-uma-vez, o helper do gz_base já está pronto.
    token = fields.Char(
        string="Token", required=True, readonly=True, copy=False,
        default=lambda s: secrets.token_urlsafe(16),
        help="Parte secreta da URL. Gerado aleatoriamente e nunca reutilizado.")
    url = fields.Char(string="Link", compute="_compute_url")

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company,
        help="A nota sai sempre por esta empresa. O operador de uma filial "
             "não emite pela outra — é o que torna o link seguro de "
             "compartilhar.")
    active = fields.Boolean(string="Ativo", default=True)

    emissoes_count = fields.Integer(
        string="Notas emitidas", compute="_compute_emissoes")
    ultima_emissao = fields.Datetime(
        string="Última emissão", compute="_compute_emissoes")


    @api.constrains("token")
    def _check_token_unico(self):
        for rec in self:
            if self.search_count([("token", "=", rec.token),
                                  ("id", "!=", rec.id)]):
                raise UserError(_("Token duplicado. Gere outro."))

    @api.depends("token")
    def _compute_url(self):
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        for rec in self:
            rec.url = "%s/emitir/%s" % (base or "", rec.token or "")

    def _compute_emissoes(self):
        """Contagem por agregação, não por carga em memória.

        A versão anterior fazia search() + len() por link: cada abertura
        da lista materializava TODOS os registros de emissão de cada
        link. Custo linear num histórico que só cresce — o tipo de
        lentidão que aparece meses depois e ninguém associa à tela.

        Mesmo tratamento aplicado ao _compute_message_count das regras
        de WhatsApp.
        """
        Registro = self.env["gz.emissao.registro"]
        if not self.ids:
            for rec in self:
                rec.emissoes_count = 0
                rec.ultima_emissao = False
            return

        agregado = Registro._read_group(
            domain=[("link_id", "in", self.ids)],
            groupby=["link_id"],
            aggregates=["__count", "create_date:max"],
        )
        por_link = {link.id: (qtd, ultima)
                    for link, qtd, ultima in agregado}
        for rec in self:
            qtd, ultima = por_link.get(rec.id, (0, False))
            rec.emissoes_count = qtd
            rec.ultima_emissao = ultima

    def action_regenerar_token(self):
        """Invalida o link atual e gera outro.

        Serve para quando o link vaza ou o operador sai. Quem tinha o
        endereço antigo perde o acesso imediatamente.
        """
        for rec in self:
            rec.token = secrets.token_urlsafe(16)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Token regenerado"),
                "message": _("O link anterior deixou de funcionar. "
                             "Envie o novo endereço ao operador."),
                "type": "success",
            },
        }

    def action_ver_emissoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Notas emitidas por %s") % self.name,
            "res_model": "gz.emissao.registro",
            "view_mode": "list,form",
            "domain": [("link_id", "=", self.id)],
        }
