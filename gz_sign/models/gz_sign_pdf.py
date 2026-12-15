# -*- coding: utf-8 -*-
"""Carimbo da assinatura no PDF e página de trilha.

**Degradável de propósito.** Sem `pypdf` ou `reportlab`, a assinatura é
registrada e o documento fica sem carimbo — o que preserva o valor
probatório, que está na trilha e não na imagem.

Declarar as bibliotecas em `external_dependencies` impediria a
instalação do módulo inteiro onde elas faltassem, o que seria trocar um
recurso visual pela funcionalidade toda.
"""
import base64
import io
import logging

from odoo import _, models

from ..isolamento import gz_sign_isolado

_logger = logging.getLogger(__name__)


class GzSignRequestPdf(models.Model):
    _inherit = "gz.sign.request"

    def _gz_montar_documento_assinado(self):
        """Gera o PDF com o carimbo e a página de trilha."""
        self.ensure_one()
        # `pypdf` é o nome ATUAL; `PyPDF2` é o antigo, descontinuado e
        # renomeado. A imagem oficial do Odoo 19 traz o PyPDF2 — está no
        # cabeçalho do requirements.txt como "já vem na imagem".
        #
        # Tentar os dois evita acrescentar uma biblioteca ao build para
        # fazer o que a existente já faz. A API que usamos aqui — ler
        # páginas e escrever um novo PDF — é idêntica nas duas.
        PdfReader = PdfWriter = None
        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError:
            try:
                from PyPDF2 import PdfReader, PdfWriter
            except ImportError:
                pass
        if PdfReader is None:
            _logger.warning(
                "GZ Sign: nem pypdf nem PyPDF2 disponíveis — o pedido "
                "%s fica com o documento original, sem a página de "
                "comprovante. A trilha de auditoria continua íntegra: "
                "ela vive no banco, não no PDF.", self.name)
            self.sudo().write({
                "documento_assinado": self.documento,
                "documento_assinado_nome": self.documento_nome,
            })
            return False

        # FN6: `gz_sign_isolado` — a montagem que falha (inclusive por erro de banco ao ler a
        # trilha) desfaz só ela e o pedido fica com o original; concorrência sobe (o Odoo repete).
        with gz_sign_isolado(self.env.cr, _logger, "GZ Sign: falha ao montar o assinado de %s",
                             self.name):
            original = io.BytesIO(base64.b64decode(self.documento))
            leitor = PdfReader(original)
            escritor = PdfWriter()
            for pagina in leitor.pages:
                escritor.add_page(pagina)

            # A PÁGINA DE TRILHA é acrescentada ao FIM, e não sobreposta
            # ao conteúdo. Carimbar por cima corre o risco de tapar uma
            # cláusula — e um contrato com texto encoberto pela própria
            # assinatura é pior que um sem carimbo.
            trilha = self._gz_pagina_trilha()
            if trilha:
                # Papel timbrado em PDF, quando configurado: cada página
                # do comprovante vai SOBRE ele.
                for pagina in self._gz_paginas_com_timbrado(PdfReader,
                                                            trilha):
                    escritor.add_page(pagina)

            saida = io.BytesIO()
            escritor.write(saida)
            self.sudo().write({
                "documento_assinado": base64.b64encode(saida.getvalue()),
                "documento_assinado_nome": "assinado_%s" % (
                    self.documento_nome or "documento.pdf"),
            })
            return True
        self.sudo().write({
            "documento_assinado": self.documento,
            "documento_assinado_nome": self.documento_nome,
        })
        return False

    def _gz_pagina_trilha(self):
        """Página final com quem assinou, quando, de onde e o hash.

        É esta página que faz o PDF assinado se sustentar sozinho: quem
        o receber por e-mail, sem acesso ao Odoo, tem a trilha na mão.

        26/09/2026: fontes de leitura (10 pt no texto), quebra de linha
        dentro da margem em todo texto longo e nada em posição fixa no
        rodapé — a nota final sobrepunha o rodapé da moldura.
        """
        self.ensure_one()
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.units import mm
            from reportlab.lib.utils import simpleSplit
            from reportlab.pdfgen import canvas as rl_canvas
        except ImportError:
            return None

        buffer = io.BytesIO()
        largura, altura = A4
        c = rl_canvas.Canvas(buffer, pagesize=A4)
        esquerda = 16 * mm
        util = largura - 32 * mm
        estado = {"pagina": 1}
        topo, base = self._gz_moldura(c, largura, altura, 1)
        estado["y"] = topo

        def nova_pagina():
            c.showPage()
            estado["pagina"] += 1
            t, b = self._gz_moldura(c, largura, altura, estado["pagina"])
            estado["y"] = t
            return b

        def escrever(texto, fonte="Helvetica", tamanho=10, recuo=0,
                     largura_max=None, depois=1.5):
            """Escreve com quebra de linha; muda de página se precisar."""
            nonlocal base
            # FW2: a fonte padrão do PDF (Helvetica) não desenha o "•" das máscaras (sai um
            # quadrado): no comprovante, "m•••@gmail.com" vira "m***@gmail.com".
            texto = str(texto or "").replace("•", "*")
            linhas = simpleSplit(texto, fonte, tamanho,
                                 (largura_max or util) - recuo)
            passo = tamanho * 0.3528 * mm * 1.45
            for linha in linhas or [""]:
                if estado["y"] - passo < base:
                    base = nova_pagina()
                c.setFont(fonte, tamanho)
                c.drawString(esquerda + recuo, estado["y"] - tamanho * 0.3528 * mm,
                             linha)
                estado["y"] -= passo
            estado["y"] -= depois * mm

        # ── Identificação (coluna estreitada para o QR à direita) ───────
        lado_qr = 30 * mm
        coluna = util - lado_qr - 6 * mm if self.codigo_verificacao else util
        y_qr = estado["y"]
        escrever("Comprovante de assinatura eletrônica", "Helvetica-Bold", 16,
                 largura_max=coluna, depois=3)
        for rotulo, valor in (
                ("Documento", self.documento_nome),
                ("Referência", self.name),
                ("Origem", self.origem_nome),
                ("Empresa", self.company_id.name),
        ):
            if valor:
                escrever("%s: %s" % (rotulo, valor), largura_max=coluna,
                         depois=0.5)
        if self.documento_hash:
            estado["y"] -= 2 * mm
            escrever("Impressão digital do documento (SHA-256):",
                     "Helvetica-Bold", 10, largura_max=coluna, depois=0)
            escrever(self.documento_hash, "Courier", 8.5, largura_max=coluna)
        if self.codigo_verificacao:
            url = self.gz_url_verificacao()
            escrever("Verifique a autenticidade:", "Helvetica-Bold", 10,
                     largura_max=coluna, depois=0)
            escrever(url, "Courier", 8.5, largura_max=coluna)
            try:
                from reportlab.graphics import renderPDF
                from reportlab.graphics.barcode.qr import QrCodeWidget
                from reportlab.graphics.shapes import Drawing
                qr = QrCodeWidget(url)
                x0, y0, x1, y1 = qr.getBounds()
                desenho = Drawing(lado_qr, lado_qr, transform=[
                    lado_qr / (x1 - x0), 0, 0, lado_qr / (y1 - y0), 0, 0])
                desenho.add(qr)
                renderPDF.draw(desenho, c, largura - 16 * mm - lado_qr,
                               y_qr - lado_qr)
                estado["y"] = min(estado["y"], y_qr - lado_qr - 4 * mm)
            except Exception:  # noqa: BLE001 — sem QR, o endereço basta
                _logger.warning("GZ Sign: QR de verificação não gerado")

        # ── Signatários ─────────────────────────────────────────────────
        estado["y"] -= 3 * mm
        escrever("Signatários", "Helvetica-Bold", 13, depois=2)
        rotulo_funcao = {"aprovar": " (aprovação)",
                         "testemunha": " (testemunha)"}
        for signatario in self.signatario_ids.filtered(
                lambda s: s.funcao != "copia"):
            # Nome e ao menos duas linhas juntos: nunca um nome sozinho no
            # pé da página.
            if estado["y"] - 30 * mm < base:
                base = nova_pagina()
            escrever((signatario.nome or "") +
                     rotulo_funcao.get(signatario.funcao, ""),
                     "Helvetica-Bold", 11, depois=0.5)
            detalhes = [d for d in (
                signatario.papel,
                ("Doc.: %s" % signatario.documento) if signatario.documento
                else "",
                signatario.email,
                # O telefone do cadastro, quando o código NÃO foi a ele (se
                # foi, sai abaixo, junto da confirmação — 06/10/2026).
                ("Tel.: %s" % signatario.gz_fone_legivel(signatario.telefone))
                # FM1: com a autenticação prévia, o número sai na linha da
                # identidade (inteiro desde 27/10/2026 — política única de máscara).
                if signatario.telefone and not signatario.confirmado_telefone
                and not signatario.autenticacao_previa_destino
                else "") if d]
            if detalhes:
                escrever("  ·  ".join(detalhes), recuo=3 * mm, depois=0.3)
            # FM1 (21/10/2026): assinou com a autenticação do início do
            # atendimento — as linhas da decisão m (condição 3) no lugar das
            # de sempre: o código ao WhatsApp ****NNNN e quando, "assinado na
            # mesma sessão", IP, o ato e o aparelho/navegador.
            previa = signatario._gz_linhas_autenticacao_previa()
            for texto, tamanho in previa:
                escrever(texto, tamanho=tamanho, recuo=3 * mm, depois=0.3)
            if signatario.data_assinatura and not previa:
                # FM1b: no fuso da empresa, com a indicação do fuso (era a hora UTC, sem dizer).
                escrever("Assinado em %s — IP %s" % (
                    self.gz_hora_local(signatario.data_assinatura),
                    signatario.ip_assinatura or "não registrado"),
                    recuo=3 * mm, depois=0.3)
            if signatario.aceite_texto and not previa:
                escrever('Aceite digitado: "%s"' % signatario.aceite_texto,
                         recuo=3 * mm, depois=0.3)
            if signatario.codigo_confirmado and not previa:
                escrever(signatario.gz_texto_confirmacao(),
                         recuo=3 * mm, depois=0.3)
                if signatario.confirmado_canais:
                    # FW2: o resultado de cada canal do código; 27/10/2026 (dono): inteiros
                    escrever("Envio do código: %s"
                             % signatario.gz_sem_mascara(signatario.confirmado_canais),
                             tamanho=8.5, recuo=3 * mm, depois=0.3)
            if signatario.user_agent and not previa:
                escrever("Navegador: %s" % signatario.user_agent,
                         tamanho=8.5, recuo=3 * mm, depois=0.3)
            if signatario.assinatura:
                if estado["y"] - 20 * mm < base:
                    base = nova_pagina()
                try:
                    from reportlab.lib.utils import ImageReader
                    imagem = ImageReader(io.BytesIO(
                        base64.b64decode(signatario.assinatura)))
                    c.drawImage(imagem, esquerda + 3 * mm,
                                estado["y"] - 17 * mm, width=50 * mm,
                                height=16 * mm, preserveAspectRatio=True,
                                mask="auto")
                    estado["y"] -= 19 * mm
                except Exception:  # noqa: BLE001
                    estado["y"] -= 2 * mm
            if signatario.state == "recusado":
                escrever(_("RECUSOU: %s") % (signatario.motivo_recusa or ""),
                         "Helvetica-Bold", 10, recuo=3 * mm)
            estado["y"] -= 4 * mm

        # 27/10/2026 (dono): a assinatura digital da EMPRESA, por extenso. Só quando o selo vai
        # sair (`gz_sign_selo_previsto`, decidido em `_gz_montar_documento_assinado`); se ele
        # falhar, a página é refeita sem este bloco — nunca "assinado pela empresa" sem selo.
        if self.env.context.get("gz_sign_selo_previsto"):
            if estado["y"] - 40 * mm < base:
                base = nova_pagina()
            escrever("Assinatura digital da empresa", "Helvetica-Bold", 13, depois=2)
            for texto, negrito in self._gz_linhas_selo_empresa():
                escrever(texto, "Helvetica-Bold" if negrito else "Helvetica", 10,
                         recuo=3 * mm, depois=0.3)
            estado["y"] -= 4 * mm

        # A nota entra DEPOIS do conteúdo, nunca em posição fixa.
        escrever("Documento assinado eletronicamente. A validade se apoia na "
                 "trilha de auditoria registrada no sistema de origem.",
                 "Helvetica-Oblique", 9)
        c.save()
        return buffer.getvalue()
