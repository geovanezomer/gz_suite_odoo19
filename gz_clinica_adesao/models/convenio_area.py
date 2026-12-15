# -*- coding: utf-8 -*-
"""O convênio no autoatendimento (27/09/2026; FM2, 21/10/2026).

Até a 2110a a página perguntava a CIDADE e só oferecia os convênios com "Cidade atendida". O dono
(21/10/2026): "Ao invés de perguntar a cidade da pessoa, pergunte o convênio... Porque alguns
convênios pegam um 'pedacinho' de outras cidades. Nem sempre a cidade toda." Desde a FM2:

* a página pergunta o CONVÊNIO (os que têm o autoatendimento ligado, pelo "Nome para o público");
  a cidade não filtra nada — nem a lista, nem o titular, nem a UC, nem o endereço (livre);
* quem decide a unidade, o plano, as mensagens e os responsáveis continua sendo o convênio
  ("Unidade que atende");
* `gz_adesao_cidade_id` fica (compatibilidade, a variável {cidade} das mensagens de captação e o
  relatório), mas deixa de ser obrigatório e de filtrar. Nenhum dado é apagado.
"""
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class ResPartnerConvenioArea(models.Model):
    _inherit = "res.partner"

    gz_adesao_ativo = fields.Boolean(
        "Aceita autoatendimento",
        help="O convênio aparece na página de autoatendimento.")
    gz_adesao_cidade_id = fields.Many2one(
        "gz.clinica.cidade", "Cidade (informativa)",
        help="A cidade principal da cooperativa, só para informação (a variável {cidade} das "
             "mensagens). Desde 21/10/2026 a página pergunta o convênio, e a cidade não restringe "
             "nada: o convênio pode atender pedaços de outras cidades.")
    gz_adesao_nome = fields.Char(
        "Nome para o público",
        help="Como o convênio aparece na página (ex.: Cermoful). Em branco: o "
             "nome do cadastro.")
    gz_adesao_slug = fields.Char(
        "Endereço curto",
        help="Para o endereço /adesao/<endereço curto> e o link ?convenio=: "
             "só letras minúsculas, números e hífen (ex.: cermoful).")
    #: 14/11 (dono): a frase principal da landing muda com o convênio ("a mensagem da
    #: Cooperaliança não pode incluir dentista"). O bloco troca o trecho da página marcado com
    #: `data-gz-chamada` por esta frase quando o convênio é escolhido; em branco, fica o texto da
    #: página. Mesma fonte do preço (`valor_dependente`): o convênio.
    gz_adesao_chamada = fields.Char(
        "Chamada no site",
        help="A frase principal da página quando este convênio está escolhido "
             "(ex.: Consultas médicas para família). Troca o trecho marcado com "
             "data-gz-chamada no HTML. Em branco: fica o texto da página.")
    #: Configuração do SITE (FF2, OBS-1 da auditoria funcional da 1910b): na ficha, só para
    #: "Site › Editor e Designer" (`convenio_views.xml`). `copy=False`: duplicar um contato
    #: copiava o many2many (vazio, mas gravado — `BaseModel.copy_data`), e a gravação confere a
    #: leitura de `website.page`: a recepção não duplicava cadastro nenhum. E a página fixa de um
    #: convênio não passa a outro por cópia.
    gz_adesao_pagina_ids = fields.Many2many(
        "website.page", string="Páginas com este convênio fixo", copy=False,
        help="Nestas páginas, o bloco de autoatendimento já vem com este "
             "convênio marcado. Nas demais, a pessoa escolhe o convênio.")

    @api.constrains("gz_adesao_slug")
    def _check_gz_adesao_slug(self):
        for rec in self.filtered("gz_adesao_slug"):
            if not _SLUG.match(rec.gz_adesao_slug):
                raise ValidationError(_("Endereço curto inválido: use só letras "
                                        "minúsculas, números e hífen (ex.: cermoful)."))
            if self.search_count([("gz_adesao_slug", "=", rec.gz_adesao_slug),
                                  ("id", "!=", rec.id)]):
                raise ValidationError(_("O endereço curto '%s' já é de outro "
                                        "convênio.") % rec.gz_adesao_slug)

    def _gz_adesao_nome_publico(self):
        self.ensure_one()
        return self.gz_adesao_nome or self.name

    @api.model
    def _gz_adesao_convenios(self):
        """Os convênios que a página oferece: os com o autoatendimento ligado (FM2: a cidade não
        filtra mais)."""
        return self.sudo().search([
            ("is_convenio", "=", True), ("gz_adesao_ativo", "=", True)])

    @api.model
    def _gz_adesao_resolver(self, referencia=None, pagina=None):
        """O convênio FIXO desta visita, se houver: pelo endereço curto
        (?convenio= ou /adesao/<slug>) ou pela página marcada no convênio."""
        convenios = self._gz_adesao_convenios()
        if referencia:
            referencia = str(referencia).strip().lower()
            achado = convenios.filtered(lambda c: c.gz_adesao_slug == referencia
                                        or str(c.id) == referencia)
            if achado:
                return achado[:1]
        if pagina:
            caminho = "/" + str(pagina).strip("/").split("?")[0]
            # Site com idioma no endereço (/pt_BR/pagina): tira o prefixo.
            partes = caminho.split("/")
            codigos = {l.url_code for l in self.env["res.lang"].sudo().search([])}
            if len(partes) > 2 and partes[1] in codigos:
                caminho = "/" + "/".join(partes[2:])
            achado = convenios.filtered(lambda c: caminho in c.gz_adesao_pagina_ids.mapped("url"))
            if achado:
                return achado[:1]
        return self.browse()


class GzClinicaAdesaoInteresse(models.Model):
    _name = "gz.clinica.adesao.interesse"
    _description = "Interesse de cidade ainda não atendida"
    _order = "id desc"

    nome = fields.Char(required=True)
    telefone = fields.Char("WhatsApp", required=True)
    cidade = fields.Char("Cidade informada", required=True, index=True)
    website_id = fields.Many2one("website", readonly=True)
    ip = fields.Char(readonly=True)
