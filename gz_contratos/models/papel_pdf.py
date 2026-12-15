# -*- coding: utf-8 -*-
"""V5-PDF (10/11/2026): o PDF do termo assinado em PAPEL, no mesmo formato do eletrônico.

Eletrônico (gz_sign): o termo inteiro + a página de comprovante no fim. Papel: o termo inteiro (o
`pdf` do contrato, todas as páginas, cláusulas e anexos) + no lugar da folha de assinatura impressa,
o papel assinado anexado — a foto vira a última página (uma página A4 com a imagem inteira, sem
cortar) e o PDF escaneado entra inteiro no fim (nada da prova fica de fora).

Só bytes: sem ORM, sem banco. Quem chama (`gz.contrato._gz_papel_compor`) decide o que fazer quando
não dá para montar (devolve None aqui)."""
import io
import logging

_logger = logging.getLogger(__name__)

#: margens da página do papel (pontos; 1 mm = 2,835 pt)
MARGEM = 34
TOPO = 46
BASE = 44


def pagina_da_imagem(imagem, titulo, rodape):
    """Uma página A4 (deitada quando a foto é mais larga que alta) com `imagem` (bytes JPEG/PNG)
    inteira, centrada e sem distorcer, o `titulo` em cima e o `rodape` embaixo."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfgen import canvas

    leitor = ImageReader(io.BytesIO(imagem))
    largura_img, altura_img = leitor.getSize()
    tamanho = landscape(A4) if largura_img > altura_img else A4
    largura, altura = tamanho
    saida = io.BytesIO()
    folha = canvas.Canvas(saida, pagesize=tamanho)
    folha.setTitle(titulo)
    folha.setFont("Helvetica-Bold", 9)
    folha.drawString(MARGEM, altura - 26, titulo[:140])
    folha.setFont("Helvetica", 8)
    linhas = simpleSplit(rodape, "Helvetica", 8, largura - 2 * MARGEM)[:3]
    y = BASE - 14
    for linha in linhas:
        folha.drawString(MARGEM, y, linha)
        y -= 10
    caixa_l, caixa_a = largura - 2 * MARGEM, altura - TOPO - BASE
    escala = min(caixa_l / largura_img, caixa_a / altura_img)
    desenho_l, desenho_a = largura_img * escala, altura_img * escala
    folha.drawImage(leitor, (largura - desenho_l) / 2, BASE + (caixa_a - desenho_a) / 2,
                    width=desenho_l, height=desenho_a)
    folha.showPage()
    folha.save()
    return saida.getvalue()


def termo_com_papel(termo, papel, mimetype, titulo, rodape):
    """bytes do PDF: as páginas de `termo` (o PDF do termo) e, no fim, o `papel` (foto → uma
    página; PDF → todas as páginas dele). None quando não dá para montar (sem o termo, arquivo
    ilegível, biblioteca ausente) — quem chama fica com o papel como veio."""
    if not termo or not papel:
        return None
    if termo.lstrip()[:5] != b"%PDF-":
        # o "PDF" do termo que não é PDF (nos testes, o Odoo devolve o HTML do relatório)
        _logger.info("GZ Contratos: %s sem o PDF do termo; fica o papel como foi anexado.", titulo)
        return None
    try:
        from odoo.tools.pdf import merge_pdf
        if mimetype == "application/pdf":
            fim = papel
        else:
            fim = pagina_da_imagem(papel, titulo, rodape)
        return merge_pdf([termo, fim])
    except Exception:  # noqa: BLE001 — PDF/foto estranho ou sem reportlab: o papel como veio
        _logger.warning("GZ Contratos: o termo completo em papel (%s) não pôde ser montado; "
                        "fica o papel como foi anexado.", titulo, exc_info=True)
        return None
