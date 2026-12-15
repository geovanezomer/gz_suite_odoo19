# -*- coding: utf-8 -*-
"""FR11 (pedidos do dono, 24/10/2026 13:31):

2. **Roteiros da tela "Ligar" GLOBAIS e em HTML** ("pedido atrasado" e "retenção"): um texto só
   para as cinco empresas, em `ir.config_parameter` (`PARAMETROS`), editado nas Definições (campo
   Html com editor; só o administrador grava as Definições). Na tela "Ligar" ele sai SANITIZADO
   (`html_sanitize` do Odoo e, por cima, só as marcas de texto de `MARCAS`, sem atributo nenhum):
   sem script/style/iframe/imagem nem atributo de evento. As variáveis {nome}, {unidade},
   {convenio} e {pedido} são trocadas pelo valor ESCAPADO (o nome do associado nunca vira HTML) e
   o resultado passa de novo pela limpeza. Os textos por unidade da FR8 (`gz_rc_roteiro_*` da
   unidade) ficam sem uso: na instalação, UMA vez (marca `MARCA_MIGRADO`), o texto da unidade ativa
   (ou, vazia, o da primeira unidade que tinha texto) vira o valor inicial do global.
3. ~~Auditoria só dos ENVIADOS, por período da data de envio~~ — obra 0811 (O5): a Auditoria
   virou "quem fez o quê" da unidade (`models/auditoria.py`); daqui fica só o PDF (`_gz_aud_pdf`,
   o "Exportar" da tela).
"""
import re

from lxml import etree, html as lhtml
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import html_sanitize, plaintext2html

from .fr8 import ROTEIRO_ATRASADO_PADRAO, ROTEIRO_RETENCAO_PADRAO, VARIAVEIS_ROTEIRO

PARAMETROS = {"atrasado": "gz_portal_recepcao.roteiro_atrasado",
              "retencao": "gz_portal_recepcao.roteiro_retencao"}
MARCA_MIGRADO = "gz_portal_recepcao.roteiros_globais_migrados"
PADROES = {"atrasado": ROTEIRO_ATRASADO_PADRAO, "retencao": ROTEIRO_RETENCAO_PADRAO}
#: o HTML do roteiro (com as marcas) — o texto visível continua curto
ROTEIRO_HTML_MAX = 6000
#: as marcas que o roteiro pode ter (negrito, itálico, quebras, listas, parágrafos); o resto vira
#: texto (a marca sai, o conteúdo fica) e nenhum atributo passa
MARCAS = frozenset(("p", "br", "b", "strong", "i", "em", "u", "s", "ul", "ol", "li", "span",
                    "div", "blockquote", "h3", "h4", "h5", "h6"))
#: estas saem com o conteúdo (nunca viram texto na tela)
FORA_COM_CONTEUDO = frozenset(("script", "style", "iframe", "object", "embed", "img", "svg",
                               "math", "video", "audio", "template", "noscript", "head", "title",
                               "form", "input", "button", "select", "textarea", "link", "meta"))
VARIAVEL = re.compile(r"\{(%s)\}" % "|".join(VARIAVEIS_ROTEIRO))


def limpar_html(texto):
    """O HTML do roteiro só com as `MARCAS`, sem atributo nenhum (Markup)."""
    texto = html_sanitize(texto or "", sanitize_attributes=True, sanitize_style=True,
                          strip_style=True, strip_classes=True) or ""
    if not str(texto).strip():
        return Markup("")
    raiz = lhtml.fragment_fromstring(str(texto), create_parent="div")
    for elemento in list(raiz.iter()):
        if elemento is raiz:
            continue
        if not isinstance(elemento.tag, str):
            # comentário / instrução de processamento
            elemento.drop_tree()
            continue
        tag = elemento.tag.lower()
        if tag in FORA_COM_CONTEUDO:
            elemento.drop_tree()
        elif tag not in MARCAS:
            elemento.drop_tag()
        else:
            elemento.attrib.clear()
    raiz.attrib.clear()
    saida = (raiz.text and escape(raiz.text)) or ""
    saida = str(saida) + "".join(etree.tostring(filho, encoding="unicode", method="html")
                                 for filho in raiz)
    return Markup(saida)


def roteiro_html(env, contexto, valores):
    """O roteiro GLOBAL `contexto` ("atrasado"/"retencao") pronto para a tela: limpo, com as
    variáveis trocadas pelo valor escapado, e limpo de novo (Markup)."""
    contexto = "retencao" if contexto == "retencao" else "atrasado"
    bruto = env["ir.config_parameter"].sudo().get_param(PARAMETROS[contexto]) or ""
    modelo = limpar_html(bruto[:ROTEIRO_HTML_MAX])
    if not _tem_texto(modelo):
        modelo = plaintext2html(PADROES[contexto])
    trocado = VARIAVEL.sub(lambda achado: str(escape(valores.get(achado.group(1)) or "")),
                           str(modelo))
    return limpar_html(trocado)


def _tem_texto(html):
    return bool(re.sub(r"<[^>]+>|&nbsp;|\s", "", str(html or "")))


def _validar_roteiro(rotulo, texto):
    texto = str(texto or "")
    if len(texto) > ROTEIRO_HTML_MAX:
        raise ValidationError("O \"%s\" passou do tamanho (%d de %d caracteres com a formatação)."
                              % (rotulo, len(texto), ROTEIRO_HTML_MAX))
    desconhecidas = set(re.findall(r"\{(\w+)\}", re.sub(r"<[^>]+>", "", texto))) \
        - set(VARIAVEIS_ROTEIRO)
    if desconhecidas:
        raise ValidationError(
            "Variável desconhecida no \"%s\": %s. Use {nome}, {unidade}, {convenio} ou {pedido}."
            % (rotulo, ", ".join("{%s}" % v for v in sorted(desconhecidas))))


class ResConfigSettingsFR11(models.TransientModel):
    _inherit = "res.config.settings"

    # `config_parameter` no res.config.settings só aceita boolean/integer/float/char/selection/
    # many2one/datetime: o parâmetro é lido em `get_values` e gravado em `set_values`.
    # FR12: caixa de texto simples que ACEITA HTML (o editor visual gravava o HTML colado como
    # texto, `&lt;p&gt;`). O que vai para a tela é limpo em `roteiro_html` (só marcas de texto).
    gz_rc_roteiro_atrasado = fields.Text(
        "Roteiro — pedido atrasado",
        help="Um texto para TODAS as empresas. Aceita HTML: <b>, <i>, <br>, <p>, <ul>/<li>. "
             "Variáveis: {nome}, {unidade}, {convenio}, {pedido}.")
    gz_rc_roteiro_retencao = fields.Text(
        "Roteiro de retenção — cancelamento",
        help="Um texto para TODAS as empresas. Aceita HTML: <b>, <i>, <br>, <p>, <ul>/<li>. "
             "Variáveis: {nome}, {unidade}, {convenio}, {pedido}.")

    @api.model
    def get_values(self):
        valores = super().get_values()
        Parametro = self.env["ir.config_parameter"].sudo()
        for contexto, campo in (("atrasado", "gz_rc_roteiro_atrasado"),
                                ("retencao", "gz_rc_roteiro_retencao")):
            valores[campo] = Parametro.get_param(PARAMETROS[contexto]) \
                or str(plaintext2html(PADROES[contexto]))
        return valores

    def set_values(self):
        super().set_values()
        Parametro = self.env["ir.config_parameter"].sudo()
        for contexto, campo in (("atrasado", "gz_rc_roteiro_atrasado"),
                                ("retencao", "gz_rc_roteiro_retencao")):
            # FR12: a caixa é de texto simples (aceita HTML); grava já LIMPO (só marcas de texto,
            # sem atributo) — a tela limpa de novo (`roteiro_html`)
            texto = str(limpar_html(self[campo] or ""))
            # o padrão (sem mudança) não precisa ser gravado; em branco = o padrão
            valor = texto if _tem_texto(texto) and texto != str(limpar_html(plaintext2html(
                PADROES[contexto]))) else False
            if (Parametro.get_param(PARAMETROS[contexto]) or False) != valor:
                Parametro.set_param(PARAMETROS[contexto], valor)

    @api.constrains("gz_rc_roteiro_atrasado", "gz_rc_roteiro_retencao")
    def _check_gz_rc_roteiros_globais(self):
        for definicoes in self:
            for campo in ("gz_rc_roteiro_atrasado", "gz_rc_roteiro_retencao"):
                _validar_roteiro(definicoes._fields[campo].string, definicoes[campo])


class ResCompanyFR11(models.Model):
    _inherit = "res.company"

    @api.model
    def _gz_rc_roteiros_migrar(self):
        """UMA vez (marca `MARCA_MIGRADO`), na instalação/-u (`data/fr11.xml`): o roteiro global
        nasce do texto por unidade da FR8, se houver — o da unidade ativa; vazia, o da primeira
        unidade que tinha texto. Sem texto em nenhuma: fica o padrão."""
        Parametro = self.env["ir.config_parameter"].sudo()
        if Parametro.get_param(MARCA_MIGRADO):
            return True
        ativa = self.env.company
        empresas = ativa | self.sudo().search([("id", "!=", ativa.id)], order="id")
        for contexto, campo in (("atrasado", "gz_rc_roteiro_atrasado"),
                                ("retencao", "gz_rc_roteiro_retencao")):
            if Parametro.get_param(PARAMETROS[contexto]):
                continue
            for empresa in empresas:
                texto = (empresa.sudo()[campo] or "").strip()
                if texto:
                    Parametro.set_param(PARAMETROS[contexto], str(plaintext2html(texto)))
                    break
        Parametro.set_param(MARCA_MIGRADO, "1")
        return True


class GzRecepcaoRelatorioFR11(models.AbstractModel):
    _inherit = "gz.recepcao.relatorio"

    @api.model
    def _gz_aud_pdf(self, unidade, dados):
        """(conteúdo, tipo) da Auditoria "quem fez o quê" (O5; A4 em pé); nos testes, o HTML."""
        conteudo, tipo = self.env["ir.actions.report"].with_context(
            report_pdf_no_attachment=True)._render_qweb_pdf(
            "gz_portal_recepcao.action_auditoria_envios", res_ids=[unidade.id], data=dados)
        return conteudo, tipo
