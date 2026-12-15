# -*- coding: utf-8 -*-
"""Moldura do comprovante de assinatura — cabeçalho, rodapé e fundo.

A página de trilha saía em branco, sem identidade. Três modelos, escolhidos
nas Configurações da Assinatura (24/09/2026):

* **Layout da empresa** (padrão) — o LAYOUT DE DOCUMENTO NATIVO do Odoo, o
  mesmo das faturas: logo, cor primária e secundária, textos de cabeçalho
  e rodapé e imagem de fundo da empresa. Configura-se num lugar só
  (Configurações → Layout do documento), e comprovante e fatura ficam com
  a mesma cara. Sem textos cadastrados, usa nome, CNPJ, endereço e
  contatos.
* **Papel timbrado em PDF** — cada empresa envia o seu (uma página); o
  comprovante é impresso SOBRE ele, com margens configuráveis.
* **Simples** — a página de antes, sem moldura.

A moldura é redesenhada em CADA página: com muitos signatários o
comprovante quebra, e a segunda folha não pode sair sem timbre.
"""
import base64
import io
import logging

from odoo import api, fields, models
from odoo.tools import html2plaintext

from ..isolamento import gz_sign_isolado

_logger = logging.getLogger(__name__)

COR_PADRAO = "#1F4E5A"
#: O fuso padrão da clínica (o mesmo de `res.company._gz_sign_fuso`).
FUSO_PADRAO = "America/Sao_Paulo"


def _cnpj(vat):
    digitos = "".join(ch for ch in (vat or "") if ch.isalnum())
    if len(digitos) == 14:
        return "%s.%s.%s/%s-%s" % (digitos[:2], digitos[2:5], digitos[5:8],
                                   digitos[8:12], digitos[12:])
    return vat or ""


def _linhas_texto(html, maximo=3):
    texto = html2plaintext(html or "").strip()
    return [l.strip() for l in texto.splitlines() if l.strip()][:maximo]


class ResCompanyTimbrado(models.Model):
    _inherit = "res.company"

    gz_sign_timbrado = fields.Binary(
        string="Papel timbrado (PDF)", attachment=True,
        help="PDF de uma página, tamanho A4. Usado quando o modelo do "
             "comprovante é \"Papel timbrado em PDF\": o comprovante é "
             "impresso sobre ele.")
    gz_sign_timbrado_nome = fields.Char()

    def gz_rodape_documento(self):
        """Linha de dados da empresa do rodapé padrão dos documentos."""
        self.ensure_one()
        site = (self.website or "").replace("https://", "").replace(
            "http://", "").rstrip("/")
        return " · ".join(x for x in [
            self.name,
            ("CNPJ %s" % self.gz_cnpj_formatado()) if self.vat else "",
            self.phone, site, self.email] if x)

    def gz_cnpj_formatado(self):
        """CNPJ com pontuação, para a faixa dos documentos."""
        self.ensure_one()
        d = "".join(ch for ch in (self.vat or "") if ch.isalnum())
        if len(d) == 14:
            return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])
        return self.vat or ""


class GzSignRequestComprovante(models.Model):
    _inherit = "gz.sign.request"

    # ── a hora que as pessoas leem (FM1b, 21/10/2026) ───────────────
    @api.private
    def gz_hora_local(self, momento, segundos=True):
        """"21/10/2026 08:41:12 (horário de Brasília, UTC-3)": um instante gravado (UTC, como todo
        `Datetime` do Odoo) no fuso da empresa do pedido (`res.company._gz_sign_fuso`: o fuso do
        contato da empresa; sem ele, America/Sao_Paulo), SEMPRE com a indicação do fuso.

        Coordenador, 21/10/2026: o comprovante imprimia `data_assinatura.strftime(...)` — a hora
        UTC, sem dizer — e a pessoa lia 3 h a mais num documento jurídico. Ponto único da hora do
        comprovante do PDF, da verificação pública, do e-mail de conclusão e do relatório do Cofre;
        o valor gravado continua em UTC. Privado para o RPC (é ajudante do QWeb e do Python)."""
        if not momento:
            return ""
        empresa = (self[:1].company_id or self.env.company).sudo()
        fuso = empresa._gz_sign_fuso()
        local = empresa._gz_sign_data_local(fields.Datetime.to_datetime(momento))
        minutos = int(local.utcoffset().total_seconds() // 60)
        horas, resto = divmod(abs(minutos), 60)
        utc = "UTC%s%d%s" % ("-" if minutos < 0 else "+", horas,
                             ":%02d" % resto if resto else "") if minutos else "UTC"
        nome = self.env._("horário de Brasília") if str(fuso) == FUSO_PADRAO else str(fuso)
        return "%s (%s, %s)" % (local.strftime("%d/%m/%Y %H:%M:%S" if segundos
                                               else "%d/%m/%Y %H:%M"), nome, utc)

    @staticmethod
    def _gz_cor(valor, padrao):
        from reportlab.lib.colors import HexColor
        try:
            return HexColor(valor or padrao)
        except (ValueError, TypeError):
            return HexColor(padrao)

    def _gz_dados_empresa(self, empresa):
        """Três linhas de identificação, quando a empresa não tem texto."""
        cidade = " / ".join(filter(None, [empresa.city,
                                          empresa.state_id.code]))
        endereco = " · ".join(filter(None, [
            ", ".join(filter(None, [empresa.street, empresa.street2])),
            cidade, empresa.zip and "CEP %s" % empresa.zip]))
        contatos = " · ".join(filter(None, [empresa.phone, empresa.email,
                                            empresa.website]))
        return [l for l in [
            " · ".join(filter(None, [empresa.name, empresa.vat and
                                     "CNPJ %s" % _cnpj(empresa.vat)])),
            endereco, contatos] if l]

    def _gz_moldura(self, c, largura, altura, pagina):
        """Desenha a moldura da página. Devolve (topo, base) do conteúdo."""
        from reportlab.lib.units import mm
        cfg = self.env["gz.sign.config"].gz_ler()
        modelo = cfg["comprovante_modelo"]
        empresa = self.company_id.sudo()
        if modelo == "timbrado" and empresa.gz_sign_timbrado:
            # O timbrado é mesclado por baixo depois; aqui, só as margens.
            return (altura - cfg["timbrado_topo_mm"] * mm,
                    cfg["timbrado_base_mm"] * mm)
        if modelo != "layout":
            return altura - 30 * mm, self._gz_rodape(c, largura, pagina,
                                                     empresa)
        # moldura é enfeite, nunca bloqueia. FN6: `gz_sign_isolado` (erro de banco ao ler a
        # empresa/logo desfaz só a moldura; concorrência sobe).
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: moldura do comprovante falhou; seguindo sem ela"):
            return self._gz_moldura_layout(c, largura, altura, pagina,
                                           empresa)
        return altura - 30 * mm, 20 * mm

    def _gz_moldura_layout(self, c, largura, altura, pagina, empresa):
        """Faixa escura com o nome e o CNPJ da empresa, em texto; rodapé com
        referência e página. Sem logo e sem endereço (26/09/2026): o
        cabeçalho antigo disputava espaço com o conteúdo."""
        from reportlab.lib.colors import HexColor
        from reportlab.lib.units import mm
        margem = 16 * mm
        topo_faixa = altura - 12 * mm
        alto = 19 * mm
        c.setFillColor(HexColor("#111418"))
        c.rect(margem, topo_faixa - alto, largura - 2 * margem, alto,
               stroke=0, fill=1)
        c.setFillColor(HexColor("#FFC20E"))
        c.rect(margem, topo_faixa - alto - 1.2 * mm, largura - 2 * margem,
               1.2 * mm, stroke=0, fill=1)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(margem + 5 * mm, topo_faixa - 5.5 * mm,
                     "COMPROVANTE DE ASSINATURA ELETRÔNICA")
        c.setFillColor(HexColor("#FFFFFF"))
        c.setFont("Helvetica-Bold", 12)
        c.drawString(margem + 5 * mm, topo_faixa - 11 * mm,
                     (empresa.name or "")[:80])
        if empresa.vat:
            c.setFillColor(HexColor("#C9CDD3"))
            c.setFont("Helvetica", 9)
            c.drawString(margem + 5 * mm, topo_faixa - 15.5 * mm,
                         "CNPJ %s" % empresa.gz_cnpj_formatado())
        base = self._gz_rodape(c, largura, pagina, empresa)
        return topo_faixa - alto - 10 * mm, base

    def _gz_rodape(self, c, largura, pagina, empresa):
        """Rodapé padrão de todo documento (o mesmo do contrato): dados da
        empresa abaixo da linha, discretos; o número do CONTRATO (origem)
        em todas as páginas. Devolve a altura livre acima dele."""
        from reportlab.lib.colors import HexColor
        from reportlab.lib.units import mm
        from reportlab.lib.utils import simpleSplit
        margem = 16 * mm
        util = largura - 2 * margem
        referencia = ("%s (%s)" % (self.origem_nome, self.name)
                      if self.origem_nome else self.name or "")
        # Tudo em sequência: dados da empresa, depois o número do contrato;
        # a paginação à direita da primeira linha.
        pagina_txt = "Comprovante · página %d" % pagina
        c.setFont("Helvetica", 10)
        livre = util - c.stringWidth(pagina_txt, "Helvetica", 10) - 4 * mm
        texto = "%s · %s" % (empresa.gz_rodape_documento(), referencia)
        # Só a PRIMEIRA linha divide espaço com a paginação.
        primeira = simpleSplit(texto, "Helvetica", 10, livre)[:1]
        resto = texto[len(primeira[0]):].strip() if primeira else texto
        linhas = (primeira + simpleSplit(resto, "Helvetica", 10, util))[:3]
        passo = 4.8 * mm
        y = 9 * mm + passo * (len(linhas) - 1)
        c.setStrokeColor(HexColor("#9CA3AF"))
        c.setLineWidth(0.6)
        c.line(margem, y + 4 * mm, largura - margem, y + 4 * mm)
        c.setFillColor(HexColor("#6B7280"))
        c.drawRightString(largura - margem, y, pagina_txt)
        for linha in linhas:
            c.drawString(margem, y, linha)
            y -= passo
        c.setFillColor(HexColor("#000000"))
        return 9 * mm + passo * len(linhas) + 8 * mm

    def _gz_paginas_com_timbrado(self, leitor_cls, trilha):
        """Páginas do comprovante; no modelo timbrado, mescladas SOBRE ele."""
        paginas = list(leitor_cls(io.BytesIO(trilha)).pages)
        cfg = self.env["gz.sign.config"].gz_ler()
        empresa = self.company_id.sudo()
        if cfg["comprovante_modelo"] != "timbrado" or \
                not empresa.gz_sign_timbrado:
            return paginas
        # sem timbrado, o comprovante sai. FN6: `gz_sign_isolado` (concorrência sobe).
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: papel timbrado ilegível; comprovante sem ele"):
            timbrado = base64.b64decode(empresa.gz_sign_timbrado)
            saida = []
            for pagina in paginas:
                # Uma cópia NOVA do timbrado por página: `merge_page`
                # altera a página de destino.
                fundo = leitor_cls(io.BytesIO(timbrado)).pages[0]
                fundo.merge_page(pagina)
                saida.append(fundo)
            return saida
        return paginas
