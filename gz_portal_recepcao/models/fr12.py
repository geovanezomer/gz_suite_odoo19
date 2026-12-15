# -*- coding: utf-8 -*-
"""FR12 (retorno do dono, 24/10/2026 14:48):

1. **Roteiro em HTML de verdade**: o editor visual das Definições gravava o HTML colado como
   TEXTO (as marcas escapadas, `&lt;p&gt;`), e a tela "Ligar" mostrava as marcas. O campo virou
   uma caixa de texto simples que aceita HTML (`fr11.py`); a tela continua limpando
   (`roteiro_html`). Aqui, a migração: o valor salvo com marcas escapadas é desescapado UMA vez
   (`_gz_rc_roteiros_desescapar`, marca `MARCA_DESESCAPADO`), e o roteiro colado passa a valer
   sem ninguém refazer.
4. **Substituir as fotos pela ficha** (Esperando e Para conferir): "Upload da conta de luz
   atualizada", "Upload do documento com foto" e "Upload da selfie" (`_gz_substituir_foto`). O
   arquivo passa pela MESMA gravação da captura do balcão (`gz_capturar_foto`: unidade, papel,
   pedido antes da aprovação, campo, tipo e tamanho do arquivo, e o que ainda falta), então o
   pedido segue o fluxo de sempre quando a foto chega. A foto anterior NÃO se perde: vai anexada a
   uma nota do histórico (`_gz_guardar_anterior`, também na captura do balcão), e sai junto com as
   fotos na limpeza da LGPD (`_gz_apagar_fotos`). O pedido não muda de estado por isso, nada vai ao
   associado e o termo não muda. A versão vista da conferência inclui o conteúdo das fotos
   (`_gz_versao`): a conferência aberta antes não aprova, e o checklist volta sem marca.
"""
import base64
import html as html_lib
import re

from lxml import html as lhtml

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.mimetypes import guess_mimetype

from odoo.addons.gz_clinica.models.gz_marcas import MARCA

from .adesao_campos import MARCA_CAPTURA
from .consultas import ROTULO_FOTO
from .fr11 import PARAMETROS

MARCA_DESESCAPADO = "gz_portal_recepcao.roteiros_desescapados"
#: uma marca de texto gravada como texto pelo editor (`&lt;p&gt;`, `&lt;/b&gt;`, `&lt;br/&gt;`…)
MARCA_ESCAPADA = re.compile(
    r"&lt;\s*/?\s*(?:p|br|b|strong|i|em|u|s|ul|ol|li|span|div|blockquote|h[1-6])\b[^<>]*?&gt;",
    re.I)
#: as três fotos que a ficha deixa substituir (o rótulo é o do botão). V6-FICHA Q1 (dono, 10/11):
#: "Enviar …" no lugar de "Upload da …" (a única palavra em inglês da área; cabe numa linha)
SUBSTITUIVEIS = (("foto_conta", "Enviar nova conta de luz"),
                 ("foto_documento", "Enviar documento com foto"),
                 # FR15: o verso do RG (só aparece quando o documento é RG)
                 ("foto_documento_verso", "Enviar verso do RG"),
                 ("foto_selfie", "Enviar selfie"))
#: o que o seletor do aparelho oferece (o servidor confere de novo: PDF só na conta e no documento)
ACEITA = {"foto_conta": "image/*,application/pdf", "foto_documento": "image/*,application/pdf",
          "foto_documento_verso": "image/*", "foto_selfie": "image/*"}
#: a descrição dos anexos das fotos anteriores (a limpeza da LGPD acha por ela)
ANTERIOR = "gz_rc_foto_anterior"
EXTENSAO = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
            "application/pdf": "pdf"}


def desescapar(texto):
    """O HTML que o editor visual gravou como texto, de volta a HTML: o texto de cada bloco do
    editor (as entidades decodificadas UMA vez, a casca `<p>` do editor fora), um por linha. Sem
    marca escapada, igual."""
    texto = texto or ""
    if not MARCA_ESCAPADA.search(texto):
        return texto
    if "<" not in texto:
        return html_lib.unescape(texto)
    raiz = lhtml.fragment_fromstring(texto, create_parent="div")
    linhas = [raiz.text or ""] + ["".join(filho.itertext()) + (filho.tail or "") for filho in raiz]
    return "\n".join(linha for linha in linhas if linha.strip())


class ResCompanyFR12(models.Model):
    _inherit = "res.company"

    @api.model
    def _gz_rc_roteiros_desescapar(self):
        """UMA vez (marca `MARCA_DESESCAPADO`), na instalação/-u (`data/fr12.xml`): o roteiro
        global que o editor visual gravou com as marcas como texto passa a HTML de verdade."""
        Parametro = self.env["ir.config_parameter"].sudo()
        if Parametro.get_param(MARCA_DESESCAPADO):
            return True
        for chave in PARAMETROS.values():
            valor = Parametro.get_param(chave) or ""
            novo = desescapar(valor)
            if novo != valor:
                Parametro.set_param(chave, novo)
        Parametro.set_param(MARCA_DESESCAPADO, "1")
        return True


class GzClinicaAdesaoFR12(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_apagar_fotos(self):
        """LGPD: as fotos anteriores guardadas no histórico saem junto com as fotos do pedido."""
        self.env["ir.attachment"].sudo().search([
            ("res_model", "=", self._name), ("res_id", "in", self.ids),
            ("res_field", "=", False), ("description", "=like", ANTERIOR + ":%")]).unlink()
        return super()._gz_apagar_fotos()


class GzRecepcaoAcaoFR12(models.AbstractModel):
    _inherit = "gz.recepcao.acao"

    @api.model
    def _gz_guardar_anterior(self, pedido, campo, anterior, texto):
        """A foto que acabou de ser trocada, anexada a uma nota do histórico do pedido (autora: a
        recepcionista). Só o servidor chama, depois da porta e da gravação conferida."""
        bruto = anterior if isinstance(anterior, bytes) else (anterior or "").encode()
        if not bruto:
            return False
        tipo = guess_mimetype(base64.b64decode(bruto))
        rotulo = ROTULO_FOTO.get(campo, campo)
        quando = pedido._gz_hora_local(fields.Datetime.now(), "%d-%m-%Y %H%M")
        anexo = self.env["ir.attachment"].sudo().create({
            "name": "Anterior - %s - %s.%s" % (rotulo, quando, EXTENSAO.get(tipo, "bin")),
            "res_model": pedido._name, "res_id": pedido.id, "datas": bruto,
            "mimetype": tipo, "description": "%s:%s" % (ANTERIOR, campo)})
        pedido._message_log(body=texto, message_type="notification", attachment_ids=anexo.ids)
        return anexo

    @api.model
    def _gz_capturar(self, ator, pedido, campo, bruto, codigo):
        """A captura do balcão também guarda a foto que ela troca (nunca apaga um documento)."""
        anterior = pedido.sudo()[campo] if campo in ROTULO_FOTO else False
        faltava = pedido.sudo()._gz_rc_foto_faltava(campo)
        resultado = super()._gz_capturar(ator, pedido, campo, bruto, codigo)
        if resultado.get("ok") and not resultado.get("repetido") and anterior:
            self._gz_guardar_anterior(pedido, campo, anterior, self.env._(
                "Foto trocada pela captura no balcão (%(u)s): %(o)s. A anterior fica anexada a "
                "esta nota.", u=self.env.user.name, o=ROTULO_FOTO[campo]))
        if resultado.get("ok") and not resultado.get("repetido") and faltava:
            pedido.sudo()._gz_rc_reiniciar_prazo(ROTULO_FOTO.get(campo, campo))
        return resultado

    @api.model
    def _gz_substituir_foto(self, ator, pedido, campo, bruto, codigo):
        """"Upload da … " da ficha: grava a foto nova pela captura conferida e guarda a anterior.
        Não muda o estado do pedido por conta própria, não manda nada ao associado, não mexe no
        termo."""
        rotulos = dict(SUBSTITUIVEIS)

        def fazer():
            if campo not in rotulos:
                raise UserError(self.env._("Escolha qual foto vai substituir."))
            if not bruto:
                raise UserError(self.env._("O arquivo não chegou. Escolha de novo."))
            if campo == "foto_documento_verso" and pedido.sudo().tipo_documento != "rg":
                raise UserError(self.env._("O verso só é pedido quando o documento é RG."))
            anterior = pedido.sudo()[campo]
            faltava = pedido.sudo()._gz_rc_foto_faltava(campo)
            pedido.with_context(**{MARCA_CAPTURA: MARCA}).gz_capturar_foto(
                campo, base64.b64encode(bruto).decode())
            rotulo = ROTULO_FOTO[campo]
            if faltava:
                # FR15: a foto que faltava chegou pela recepção — o prazo de conferir recomeça
                pedido.sudo()._gz_rc_reiniciar_prazo(rotulo)
            if anterior:
                self._gz_guardar_anterior(pedido, campo, anterior, self.env._(
                    "Foto substituída na Gestão de Contratos por %(u)s: %(o)s. A anterior fica "
                    "anexada a esta nota. Confira de novo os itens desta foto.",
                    u=self.env.user.name, o=rotulo))
            return {"campo": rotulo + (" (substituída)" if anterior else " (nova)")}
        return self._gz_fazer(ator, pedido, "substituiu_foto", codigo, fazer)


class GzClinicaAdesaoFR15Prazo(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_rc_foto_faltava(self, campo):
        """A foto `campo` faltava (exigida e vazia) ou tinha sido pedida de novo pela equipe?"""
        self.ensure_one()
        return campo in self._gz_fotos_faltando() or (
            self.documentos_pendentes and campo in self._gz_docs_pedidos_lista())

    def _gz_rc_reiniciar_prazo(self, rotulo):
        """FR15 (dono): a foto que faltava chegou pela RECEPÇÃO (upload na ficha ou captura) — o
        prazo de conferir recomeça, como quando chega pelo link (`_gz_avisar_documentos_recebidos`),
        sem atraso nem escalonamento pendurados no prazo velho."""
        self.ensure_one()
        if self.estado != "pendente":
            return False
        prazo = self._gz_prazo(fields.Datetime.now())
        self.write({"prazo_em": prazo, "atrasada": False, "escalada_em": False})
        self.message_post(body=self.env._(
            "Foto recebida pela recepção (%(f)s): o prazo para conferir recomeçou, até %(p)s.",
            f=rotulo, p=self._gz_hora_local(prazo)), subtype_xmlid="mail.mt_note")
        return True

