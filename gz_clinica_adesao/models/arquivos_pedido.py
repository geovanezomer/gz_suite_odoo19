# -*- coding: utf-8 -*-
"""Os arquivos que a pessoa manda no autoatendimento (2010c, FJ2): conta de luz, documento (frente e
verso) e selfie.

Funções puras (sem modelo): o pedido (`cadastro.py`, `_gz_foto_valida`) chama `conferir_arquivo` e
transforma o motivo da recusa na frase da tela.

* **PDF** só onde ele faz sentido — a conta de luz e o documento (a CNH digital e a identidade
  digital saem em PDF); a selfie e o verso do RG, só foto. O PDF é reconhecido pela ASSINATURA
  (`%PDF-` no início), nunca pela extensão ou pelo tipo que o navegador diz. Ele é só ABERTO pela
  biblioteca de PDF que o Odoo 19 já traz (`odoo.tools.pdf`, pypdf) para contar as páginas e ver se
  pede senha: nada é desenhado nem executado no servidor, e o arquivo é gravado como chegou.
  Protegido por senha de abertura, corrompido, sem página ou com páginas demais: recusado.
  Senha só "de dono" (a que impede editar ou imprimir, comum em documento do governo) abre em
  qualquer leitor sem senha: é aceito.
* **Foto**: JPEG, PNG ou WEBP, sem metadados — sai o EXIF (GPS, aparelho, data), o XMP e os
  textos do PNG, mesmo quando a foto chega pelo "enviar arquivo" da página de documentos (o site já
  reduz no aparelho; a página sem JavaScript, não).
  - JPEG e PNG: conferidos abrindo a imagem de verdade (o cabeçalho sozinho não basta) e
    REGRAVADOS pelo Pillow, com a orientação do EXIF aplicada ANTES (a foto de pé continua de pé).
    O JPEG sem rotação é regravado com as tabelas de qualidade dele (`quality="keep"`): não perde
    nitidez.
  - WEBP: o Odoo 19 desliga no Pillow os formatos fora do básico (`odoo/tools/image.py`,
    `Image._initialized = 2`) e não decodifica WEBP (`ImageProcess`): aqui também não. O arquivo é
    conferido pela estrutura (o contêiner RIFF inteiro, a imagem VP8/VP8L/VP8X, o tamanho pelo
    `get_webp_size` do Odoo) e os blocos `EXIF` e `XMP ` saem, com as marcas do `VP8X`.
* **HEIC/HEIF** (o formato do iPhone): recusado com a frase que diz o que fazer, não com "envie
  como imagem".
"""
import io

from PIL import Image

from odoo.tools.image import IMAGE_MAX_RESOLUTION, get_webp_size, image_fix_orientation
from odoo.tools.pdf import PdfFileReader

#: cabeçalho de todo PDF (ISO 32000, 7.5.2)
ASSINATURA_PDF = b"%PDF-"
#: páginas que um PDF pode ter: a conta de luz tem 1 ou 2, a CNH digital e a CIN 1 ou 2. Mais que
#: isso não é o documento pedido, e contar milhares de páginas pesa no servidor.
PDF_MAX_PAGINAS = 10
#: as marcas ("brands") do contêiner HEIF que o iPhone e o Android gravam (ISO/IEC 23008-12)
MARCAS_HEIF = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs",
                         b"mif1", b"msf1"})
#: os formatos de foto que o Pillow do Odoo abre e que a conferência mostra em qualquer navegador
#: (o WEBP vai por `webp_sem_metadados`)
FORMATOS_FOTO = ("JPEG", "PNG")
#: qualidade do JPEG regravado quando a foto precisa girar (a de pé, deitada no arquivo)
QUALIDADE_JPEG = 92
#: blocos de metadados do WEBP e as marcas deles no `VP8X` (Google, "WebP Container
#: Specification": bit E = 0x08, bit X = 0x04)
BLOCOS_METADADOS_WEBP = (b"EXIF", b"XMP ")
MARCAS_METADADOS_VP8X = 0x08 | 0x04

#: o tipo de arquivo gravado no pedido, para a tela escolher o visualizador
TIPO_IMAGEM = "imagem"
TIPO_PDF = "pdf"


class ArquivoRecusado(ValueError):
    """`motivo`: "pdf_nao_aceito", "heic", "formato", "grande", "pdf_senha", "pdf_corrompido",
    "pdf_paginas"."""

    def __init__(self, motivo):
        super().__init__(motivo)
        self.motivo = motivo


def e_pdf(bruto):
    return bruto[:len(ASSINATURA_PDF)] == ASSINATURA_PDF


def e_heif(bruto):
    """O contêiner HEIF: a caixa `ftyp` no início, com a marca principal ou uma compatível de
    HEIC/HEIF (a AVIF fica de fora: não é a foto do iPhone)."""
    if bruto[4:8] != b"ftyp" or len(bruto) < 16:
        return False
    tamanho = int.from_bytes(bruto[:4], "big")
    caixa = bruto[8:max(16, min(tamanho, 64))]
    marcas = [caixa[:4]] + [caixa[i:i + 4] for i in range(8, len(caixa) - 3, 4)]
    return any(marca in MARCAS_HEIF for marca in marcas)


def conferir_pdf(bruto):
    """Abre o PDF (sem desenhar nem executar nada) e confere senha e páginas."""
    try:
        leitor = PdfFileReader(io.BytesIO(bruto), strict=False)
    except Exception:  # noqa: BLE001 — qualquer falha de leitura é arquivo corrompido
        raise ArquivoRecusado("pdf_corrompido") from None
    try:
        protegido = leitor.is_encrypted
    except Exception:  # noqa: BLE001
        raise ArquivoRecusado("pdf_corrompido") from None
    if protegido:
        try:
            aberto = leitor.decrypt("")
        except Exception:  # noqa: BLE001 — cifra que não abre sem senha
            aberto = False
        if not aberto:
            raise ArquivoRecusado("pdf_senha")
    try:
        paginas = len(leitor.pages)
    except Exception:  # noqa: BLE001
        raise ArquivoRecusado("pdf_corrompido") from None
    if paginas < 1:
        raise ArquivoRecusado("pdf_corrompido")
    if paginas > PDF_MAX_PAGINAS:
        raise ArquivoRecusado("pdf_paginas")
    return bruto


def webp_sem_metadados(bruto):
    """O WEBP conferido pela estrutura e sem os blocos de metadados (sem decodificar a imagem)."""
    if not (bruto[:4] == b"RIFF" and bruto[8:12] == b"WEBP"):
        raise ArquivoRecusado("formato")
    tamanho = int.from_bytes(bruto[4:8], "little")
    if tamanho < 4 + 8 or 8 + tamanho > len(bruto):
        raise ArquivoRecusado("formato")             # cortado no meio
    corpo = bruto[12:8 + tamanho]
    blocos, pos = [], 0
    while pos < len(corpo):
        if pos + 8 > len(corpo):
            raise ArquivoRecusado("formato")
        nome, n = corpo[pos:pos + 4], int.from_bytes(corpo[pos + 4:pos + 8], "little")
        if pos + 8 + n > len(corpo):
            raise ArquivoRecusado("formato")
        blocos.append([nome, corpo[pos + 8:pos + 8 + n]])
        pos += 8 + n + (n & 1)
    if not blocos or blocos[0][0] not in (b"VP8 ", b"VP8L", b"VP8X"):
        raise ArquivoRecusado("formato")
    try:
        medida = get_webp_size(bruto)
    except Exception:  # noqa: BLE001
        raise ArquivoRecusado("formato") from None
    if not medida:
        raise ArquivoRecusado("formato")
    if medida[0] * medida[1] > IMAGE_MAX_RESOLUTION:
        raise ArquivoRecusado("grande")
    if blocos[0][0] == b"VP8X" and blocos[0][1]:
        dados = bytearray(blocos[0][1])
        dados[0] &= ~MARCAS_METADADOS_VP8X & 0xFF
        blocos[0][1] = bytes(dados)
    partes = [b"WEBP"]
    for nome, dados in blocos:
        if nome in BLOCOS_METADADOS_WEBP:
            continue
        partes += [nome, len(dados).to_bytes(4, "little"), dados, b"\0" if len(dados) & 1 else b""]
    novo = b"".join(partes)
    return b"RIFF" + len(novo).to_bytes(4, "little") + novo


def foto_sem_metadados(bruto):
    """A foto conferida e gravada sem metadados, na orientação certa. Recusa o que não é JPEG, PNG
    nem WEBP de verdade."""
    if e_heif(bruto):
        raise ArquivoRecusado("heic")
    if bruto[:4] == b"RIFF":
        return webp_sem_metadados(bruto)
    try:
        imagem = Image.open(io.BytesIO(bruto))
        formato = (imagem.format or "").upper()
        if formato not in FORMATOS_FOTO:
            raise ArquivoRecusado("formato")
        largura, altura = imagem.size
        if largura * altura > IMAGE_MAX_RESOLUTION:
            raise ArquivoRecusado("grande")
        imagem.load()
    except ArquivoRecusado:
        raise
    except Image.DecompressionBombError:
        raise ArquivoRecusado("grande") from None
    except Exception:  # noqa: BLE001 — truncada, falsa
        raise ArquivoRecusado("formato") from None
    girada = image_fix_orientation(imagem)
    saida = io.BytesIO()
    if formato == "JPEG":
        if girada is imagem:
            # Sem rotação: as tabelas de qualidade da própria foto (não perde nitidez); `exif`,
            # `icc_profile` e `xmp` só iriam se fossem pedidos aqui.
            imagem.save(saida, format="JPEG", quality="keep", subsampling="keep", optimize=True)
        else:
            if girada.mode not in ("L", "RGB", "CMYK"):
                girada = girada.convert("RGB")
            girada.save(saida, format="JPEG", quality=QUALIDADE_JPEG, optimize=True)
    else:
        girada.save(saida, format="PNG", optimize=True)
    return saida.getvalue()


def conferir_arquivo(bruto, aceita_pdf=False, limite=None):
    """(arquivo a gravar, tipo) — `TIPO_PDF` (o PDF como chegou) ou `TIPO_IMAGEM` (a foto sem
    metadados). Levanta `ArquivoRecusado`."""
    if limite and len(bruto) > limite:
        raise ArquivoRecusado("grande")
    if e_pdf(bruto):
        if not aceita_pdf:
            raise ArquivoRecusado("pdf_nao_aceito")
        return conferir_pdf(bruto), TIPO_PDF
    return foto_sem_metadados(bruto), TIPO_IMAGEM
