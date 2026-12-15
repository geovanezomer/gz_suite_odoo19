# -*- coding: utf-8 -*-
"""Termos do Programa e Política de Privacidade como páginas do site.

As páginas são editadas no editor nativo. "Publicar revisão" sobe a
versão, guarda uma cópia do conteúdo (com código de integridade) e, se a
mudança for relevante, avisa os titulares com o aviso mínimo. O cabeçalho
com versão e data aparece sozinho nas páginas escolhidas.
"""
import hashlib
from datetime import timedelta

from lxml import html as lxml_html

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .constantes_suite import constante
from .reajuste import AVISO, MENSAGEM_PADRAO

DOCUMENTOS = {"termos": "Termos do Programa",
              "privacidade": "Política de Privacidade"}


def _conteudo_da_pagina(pagina):
    """O HTML editável da página (a área `#wrap` do editor)."""
    arch = pagina.view_id.sudo().arch_db or ""
    try:
        arvore = lxml_html.fromstring(arch)
        wrap = arvore.xpath("//*[@id='wrap']")
        if wrap:
            return "".join(lxml_html.tostring(filho, encoding="unicode")
                           for filho in wrap[0])
    except (ValueError, TypeError):
        pass
    return arch


class GzClinicaDocumentoRevisao(models.Model):
    _name = "gz.clinica.documento.revisao"
    _description = "Revisão de documento público"
    _order = "versao desc"

    page_id = fields.Many2one("website.page", string="Página", required=True,
                              ondelete="cascade", index=True, help='Página do site.')
    versao = fields.Integer(required=True, readonly=True, help='Número da versão.')
    revisado_em = fields.Date(string="Revisado em", required=True,
                              readonly=True, help='Data da revisão.')
    vigencia = fields.Date(string="Vale a partir de", required=True,
                           readonly=True, help='Data em que os valores e regras novos passam a valer.')
    resumo = fields.Text(string="O que mudou", readonly=True, help='O que mudou, em linguagem simples.')
    relevante = fields.Boolean(readonly=True, help='Mudança relevante: avisou os associados.')
    conteudo = fields.Html(sanitize=False, readonly=True,
                           help="Cópia do texto publicado nesta versão.")
    codigo = fields.Char(string="Código de integridade (SHA-256)",
                         readonly=True, help='SHA-256 do texto desta versão: prova do que valia.')
    comunicado_id = fields.Many2one("gz.clinica.comunicado", readonly=True, help='Aviso enviado aos titulares.')

    def write(self, vals):
        if set(vals) - {"comunicado_id"} and not self.env.is_superuser():
            raise UserError(_("Revisão publicada não muda: publique outra."))
        return super().write(vals)

    def unlink(self):
        if not self.env.is_superuser():
            raise UserError(_("Revisão publicada não se apaga."))
        return super().unlink()


class WebsitePageDocumento(models.Model):
    _inherit = "website.page"

    gz_revisao_ids = fields.One2many("gz.clinica.documento.revisao",
                                     "page_id", string="Revisões", help='Revisões publicadas desta página.')

    @api.private
    def gz_documento_tipo(self):
        """'termos', 'privacidade' ou False."""
        icp = self.env["ir.config_parameter"].sudo()
        for tipo in DOCUMENTOS:
            if icp.get_param("gz_clinica.pagina_%s_id" % tipo) == str(self.id):
                return tipo
        return False

    @api.private
    def gz_revisao_vigente(self, data=None):
        data = data or fields.Date.context_today(self)
        # A de MAIOR versão entre as já vigentes. Duas no mesmo dia (uma
        # correção logo após publicar) devolviam a primeira (26/09/2026).
        return self.sudo().gz_revisao_ids.filtered(
            lambda r: r.vigencia <= data).sorted(
                lambda r: (r.vigencia, r.versao), reverse=True)[:1]

    @api.private
    def gz_revisao_futura(self, data=None):
        data = data or fields.Date.context_today(self)
        return self.sudo().gz_revisao_ids.filtered(
            lambda r: r.vigencia > data).sorted("versao")[:1]

    @api.private
    def gz_publicar_revisao(self, resumo="", relevante=False, vigencia=None):
        self.ensure_one()
        if not (self.env.su or self.env.user.has_group(
                "gz_clinica.group_configuracao")):
            raise UserError(_("Publicar revisão dos documentos públicos é "
                              "de quem configura a clínica."))
        hoje = fields.Date.context_today(self)
        vigencia = vigencia or hoje
        if relevante:
            dias = constante(self.env, AVISO)
            if vigencia < hoje + timedelta(days=dias):
                raise UserError(_(
                    "Mudança relevante exige aviso mínimo de %(d)s dias: "
                    "vigência a partir de %(m)s.") % {
                    "d": dias, "m": (hoje + timedelta(days=dias)).strftime(
                        "%d/%m/%Y")})
        conteudo = _conteudo_da_pagina(self)
        ultima = max(self.sudo().gz_revisao_ids.mapped("versao") or [0])
        revisao = self.env["gz.clinica.documento.revisao"].sudo().create({
            "page_id": self.id, "versao": ultima + 1, "revisado_em": hoje,
            "vigencia": vigencia, "resumo": resumo, "relevante": relevante,
            "conteudo": conteudo,
            "codigo": hashlib.sha256(conteudo.encode()).hexdigest()})
        if relevante:
            nome = DOCUMENTOS.get(self.gz_documento_tipo()) or self.name
            base = self.get_base_url()
            texto = _(
                "Olá, {nome}. Atualizamos o documento \"%(doc)s\" (versão "
                "%(v)s), que vale a partir de %(vig)s.\n\nO que mudou: "
                "%(res)s\n\nLeia em: %(url)s\n\nSe não concordar, você pode "
                "cancelar sem multa até a véspera dessa data, pelo telefone "
                "{telefone} ou na clínica.") % {
                "doc": nome, "v": revisao.versao,
                "vig": vigencia.strftime("%d/%m/%Y"), "res": resumo or "-",
                "url": base + self.url}
            vinculos = self.env["gz.clinica.paciente.convenio"].sudo().search(
                [("ativo", "=", True), ("tipo_titularidade", "=", "titular")])
            revisao.comunicado_id = self.env["gz.clinica.comunicado"]._gz_criar(
                _("Atualização: %s") % nome, texto, vinculos)
        return revisao


class GzClinicaDocumentoPublicar(models.TransientModel):
    _name = "gz.clinica.documento.publicar"
    _description = "Publicar revisão de documento"

    page_id = fields.Many2one("website.page", required=True, readonly=True, help='Página do site.')
    versao_atual = fields.Integer(compute="_compute_versao", help='Última versão publicada.')
    resumo = fields.Text(string="O que mudou",
                         help="Resumo em linguagem simples, enviado aos "
                              "associados quando a mudança é relevante.")
    relevante = fields.Boolean(
        string="Mudança relevante: avisar os associados", default=True,
        help="Desmarcado (correção de digitação, telefone): vale na hora, "
             "sem aviso, mas a versão sobe do mesmo jeito.")
    vigencia = fields.Date(
        string="Vale a partir de", required=True,
        default=lambda s: fields.Date.context_today(s) + timedelta(
            days=constante(s.env, AVISO)), help='Data em que os valores e regras novos passam a valer.')

    @api.depends("page_id")
    def _compute_versao(self):
        for wiz in self:
            wiz.versao_atual = max(wiz.page_id.sudo().gz_revisao_ids.mapped(
                "versao") or [0])

    @api.onchange("relevante")
    def _onchange_relevante(self):
        if not self.relevante:
            self.vigencia = fields.Date.context_today(self)

    def action_publicar(self):
        self.ensure_one()
        self.page_id.gz_publicar_revisao(
            self.resumo, self.relevante,
            self.vigencia if self.relevante else None)
        return {"type": "ir.actions.act_window_close"}


class ResConfigSettingsDocumentos(models.TransientModel):
    _inherit = "res.config.settings"

    gz_pagina_termos_id = fields.Many2one(
        "website.page", string="Página dos Termos do Programa",
        config_parameter="gz_clinica.pagina_termos_id",
        help="Página do site com os Termos. O cabeçalho com versão e data "
             "aparece sozinho nela.")
    gz_pagina_privacidade_id = fields.Many2one(
        "website.page", string="Página da Política de Privacidade",
        config_parameter="gz_clinica.pagina_privacidade_id",
        help="Página do site com a Política de Privacidade.")
    gz_reajuste_aviso_dias = fields.Integer(
        string="Aviso mínimo (dias)",
        config_parameter="gz_clinica.reajuste_aviso_dias",
        help="Antecedência mínima de reajustes e mudanças relevantes nos "
             "documentos. Obra 2811 (F4.2): constante da suíte, 30 dias "
             "(`constantes_suite.REAJUSTE_AVISO_DIAS`); o valor gravado aqui "
             "fica no banco e é ignorado.")
    gz_reajuste_janela_extra_dias = fields.Integer(
        string="Saída sem multa: dias depois da vigência",
        config_parameter="gz_clinica.reajuste_janela_extra_dias",
        help="0: sem multa do aviso até a véspera da vigência. 10: até dez "
             "dias depois da vigência.")
    # Já preenchido com o padrão do sistema (26/09/2026): antes aparecia
    # vazio, e escrever do zero é mais difícil do que ajustar um exemplo.
    # Apagar tudo e salvar volta ao padrão.
    #
    # CHAR, e não Text (27/09/2026): o Odoo 19 só aceita boolean, integer,
    # float, char, selection, many2one e datetime em campo de configuração
    # com `config_parameter` — com Text, a tela de Configurações INTEIRA
    # falhava ao abrir e ao salvar. Char não tem limite de tamanho; as
    # várias linhas ficam por conta do widget="text" na tela.
    gz_reajuste_mensagem = fields.Char(
        string="Mensagem padrão do reajuste",
        config_parameter="gz_clinica.reajuste_mensagem",
        default=lambda self: MENSAGEM_PADRAO,
        help="Ponto de partida de cada reajuste; editável em cada um.")

    def _gz_abrir_publicacao(self, campo):
        self.ensure_one()
        pagina = self[campo]
        if not pagina:
            raise UserError(_("Escolha a página antes."))
        self.set_values()  # a página escolhida passa a valer já
        return {"type": "ir.actions.act_window",
                "res_model": "gz.clinica.documento.publicar",
                "view_mode": "form", "target": "new",
                "name": _("Publicar revisão — %s") % pagina.name,
                "context": {"default_page_id": pagina.id}}

    def action_gz_publicar_termos(self):
        return self._gz_abrir_publicacao("gz_pagina_termos_id")

    def action_gz_publicar_privacidade(self):
        return self._gz_abrir_publicacao("gz_pagina_privacidade_id")

    def set_values(self):
        super().set_values()
        for pagina in (self.gz_pagina_termos_id | self.gz_pagina_privacidade_id):
            if not pagina.sudo().gz_revisao_ids:
                pagina.sudo().gz_publicar_revisao(_("Primeira versão"))
