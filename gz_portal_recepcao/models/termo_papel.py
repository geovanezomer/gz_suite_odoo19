# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): a assinatura em papel (offline) no "Novo Contrato de Dependentes".

A pessoa está no balcão sem celular e sem e-mail. A recepcionista marca "A pessoa não tem celular e
e-mail disponível no momento" e aperta "Imprimir PDF para assinatura manual (offline)": o contrato é
salvo SEM enviar nada (`gz.recepcao.contrato._gz_criar(papel=True)`, o pedido com
`assinatura_papel`), o PDF do termo abre para imprimir — com uma folha final de assinatura e data à
mão (`_gz_termo_papel_pdf`: o texto do termo é o do termo eletrônico, que não tem linha de
assinatura) — e o pedido fica em "Esperando o associado" com o selo "Aguardando termo assinado em
papel". Assinado o papel, "Anexar termo assinado (foto ou PDF)" (`_gz_anexar_papel`): o arquivo é
conferido como as fotos da área (`arquivos_pedido.conferir_arquivo`: JPEG/PNG sem metadados ou PDF
sem senha, até 15 MB), o termo vira "assinado em papel" pelo dono do estado do contrato
(`gz.contrato._gz_assinar_em_papel`) e o pedido vai para "Para conferir". A mesma pessoa pode aprovar
(a marca "preenchido e aprovado pela mesma pessoa" já existe).

Quem pode: a recepção da unidade do pedido (a porta da área); nunca num termo já assinado. A prova é
o papel anexado + quem/quando — nada de certificado "eletrônico" para o papel. O pedido não entra no
"Ligar" (não há telefone): `_gz_rc_aguarda_papel()` é o critério (o "Meu dia" da FR8 conta por ele).
"""
import base64
import io
import logging

from odoo import api, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models import arquivos_pedido
from odoo.addons.gz_clinica_adesao.models.cadastro import DOCS_MAX_BYTES
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS

_logger = logging.getLogger(__name__)

#: o selo do "Esperando" (e o filtro)
SELO_PAPEL = "Aguardando termo assinado em papel"
ROTULO_ARQUIVO = "o termo assinado"


class GzContratoPapelOrigem(models.Model):
    _inherit = "gz.contrato"

    @api.private
    def _gz_assinar_em_papel(self, documento, nome_arquivo):
        """20/11 (dono): o termo da recepção que passou a papel (o Plano B) muda a origem do lead
        de "Recepção - Link Assinatura" para "Recepção - Assinatura Presencial". Outra origem (o
        Comercial, um anúncio) não muda."""
        resultado = super()._gz_assinar_em_papel(documento, nome_arquivo)
        link = self.env.ref("gz_portal_recepcao.utm_origem_recepcao", raise_if_not_found=False)
        presencial = self.env.ref("gz_portal_recepcao.utm_origem_recepcao_presencial",
                                  raise_if_not_found=False)
        if link and presencial:
            pedidos = self.env["gz.clinica.adesao"].sudo().search(
                ["|", ("contrato_id", "in", self.ids), ("termo_ids", "in", self.ids)])
            pedidos.lead_id.filtered(lambda lead: lead.source_id == link).sudo().write(
                {"source_id": presencial.id})
        return resultado


class GzClinicaAdesaoPapel(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_rc_aguarda_papel(self):
        """O pedido espera o termo assinado em papel? (salvo pelo caminho offline, aberto, com
        termo ainda sem assinatura). O critério do selo, do "Anexar" e de fora do "Ligar"."""
        self.ensure_one()
        registro = self.sudo()
        return bool(registro.assinatura_papel and registro.estado in ESTADOS_ABERTOS
                    and registro._gz_termos_a_assinar())

    def _gz_rc_plano_b(self):
        """13/11 (dono): o PLANO B do pedido que foi pelo celular — "o link não chegou" ou "o
        celular ficou sem bateria": a recepção imprime o termo, a pessoa assina à mão e o papel
        anexado conclui como no caminho offline. Só enquanto TODOS os termos do pedido ainda
        esperam a assinatura (rascunho, gerado ou em assinatura): o link continua valendo até o
        papel ser anexado, e o que a pessoa assinar antes pelo celular vale (o papel é recusado)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.assinatura_papel or registro.estado != "aguardando_assinatura":
            return False
        termos = registro._gz_termos_a_assinar()
        return bool(termos) and all(
            t.estado in ("rascunho", "gerado", "em_assinatura") for t in termos)

    def _gz_rc_pode_papel(self):
        """Imprimir e anexar o termo em papel: o pedido que nasceu em papel ou o Plano B."""
        self.ensure_one()
        return self._gz_rc_aguarda_papel() or self._gz_rc_plano_b()

    @api.model
    def _gz_rc_dominio_aguarda_papel(self):
        """O mesmo critério de `_gz_rc_aguarda_papel`, como domínio (listas e contadores)."""
        a_assinar = [("estado", "in", ("rascunho", "gerado", "em_assinatura"))]
        return Domain("assinatura_papel", "=", True) & Domain("estado", "in", ESTADOS_ABERTOS) \
            & (Domain("contrato_id", "any", a_assinar) | Domain("termo_ids", "any", a_assinar))


class GzRecepcaoContratoPapel(models.AbstractModel):
    _inherit = "gz.recepcao.contrato"

    @api.model
    def _gz_termo_do_papel(self, pedido):
        """O termo que espera a assinatura em papel (um só: o do contrato salvo). 13/11: também o
        do Plano B (pedido pelo celular cujo link não chegou)."""
        if not pedido._gz_rc_pode_papel():
            return self.env["gz.contrato"]
        return pedido._gz_termos_a_assinar().sorted("id")[:1]

    # ── imprimir ───────────────────────────────────────────────────────
    @api.model
    def _gz_termo_papel_pdf(self, ator, pedido):
        """(bytes, nome) do termo para imprimir — o PDF do termo + a folha de assinatura à mão —
        ou (False, False). Registrado (`imprimiu_termo_papel`)."""
        termo = self._gz_termo_do_papel(pedido).sudo()
        if not termo:
            return False, False
        # FR15: TODOS os termos que esperam o papel (o Editar pode ter aditivo, inclusão e
        # exclusão), cada um com a sua folha de assinatura — um PDF só para imprimir
        partes = []
        for item in pedido._gz_termos_a_assinar().sorted("id").sudo():
            if not item.pdf:
                item.action_gerar_documento()
            original = base64.b64decode(item.pdf) if item.pdf else b""
            if original:
                partes += [original, self._gz_folha_assinatura(pedido, item)]
        if not partes:
            return False, False
        try:
            from odoo.tools.pdf import merge_pdf
            conteudo = merge_pdf(partes)
        except Exception:  # noqa: BLE001 — sem juntar (PDF estranho): nada pela metade
            _logger.warning("GZ recepção: o PDF dos termos de %s não pôde ser montado",
                            pedido.name, exc_info=True)
            if len(partes) > 2:
                return False, False
            conteudo = partes[0]
        self.env["gz.recepcao.log"]._gz_registrar("imprimiu_termo_papel", empresa=ator.unidade,
                                                  pedido=pedido, campo=termo.name or "")
        return conteudo, "%s-para-assinar.pdf" % (termo.name or "termo").replace("/", "-")

    @api.model
    def _gz_folha_assinatura(self, pedido, termo):
        """A folha final do termo impresso: nome, CPF, a linha da assinatura e a data à mão."""
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas

        from .consultas import cpf_formatado
        titular = pedido.t_nome or pedido.titular_id.name or ""
        cpf = cpf_formatado(pedido.cpf or pedido.titular_id.vat or "")
        unidade = pedido.company_id._gz_adesao_nome_unidade() or pedido.company_id.name or ""
        saida = io.BytesIO()
        folha = canvas.Canvas(saida, pagesize=A4, pageCompression=0)
        largura, altura = A4
        x, y = 22 * mm, altura - 30 * mm
        folha.setTitle("Assinatura do termo %s" % (termo.name or ""))
        folha.setFont("Helvetica-Bold", 14)
        folha.drawString(x, y, "ASSINATURA DO TERMO %s" % (termo.name or ""))
        folha.setFont("Helvetica", 10.5)
        linhas = (
            "Via impressa para assinatura em papel, na unidade, com documento com foto conferido.",
            "Para esta via vale a assinatura à mão abaixo, no lugar da assinatura eletrônica.",
            "",
            "Declaro que li este termo, que os dados estão corretos e que o assino de próprio punho.",
        )
        y -= 12 * mm
        for texto in linhas:
            folha.drawString(x, y, texto)
            y -= 6 * mm
        y -= 6 * mm
        folha.drawString(x, y, "Titular: %s" % titular)
        y -= 7 * mm
        folha.drawString(x, y, "CPF: %s" % (cpf or "—"))
        y -= 7 * mm
        folha.drawString(x, y, "Pedido: %s · %s" % (pedido.name or "", unidade))
        y -= 26 * mm
        folha.line(x, y, largura - 22 * mm, y)
        folha.drawString(x, y - 5 * mm, "Assinatura do titular")
        y -= 24 * mm
        folha.drawString(x, y, "Data: ______ / ______ / __________")
        folha.drawString(x + 95 * mm, y, "Local: ______________________________")
        y -= 20 * mm
        folha.setFont("Helvetica", 9)
        folha.drawString(x, y, "Depois de assinado, a recepção anexa a foto ou o PDF deste papel no "
                               "pedido %s." % (pedido.name or ""))
        folha.showPage()
        folha.save()
        return saida.getvalue()

    # ── anexar o papel assinado ────────────────────────────────────────
    @api.model
    def _gz_anexar_papel(self, ator, pedido, bruto, nome, codigo):
        """{"ok", "repetido", "erro"} — "Anexar termo assinado (foto ou PDF)": o arquivo conferido
        como as fotos da área e o termo assinado em papel pelo `gz_contratos`."""
        Adesao = self.env["gz.clinica.adesao"]

        def fazer():
            termo = self._gz_termo_do_papel(pedido)
            if not termo:
                raise UserError(self.env._(
                    "Este pedido não está esperando o termo assinado em papel."))
            if not bruto:
                raise UserError(self.env._(
                    "O arquivo não chegou. Tire a foto do termo assinado (ou escolha o PDF) de novo."))
            try:
                arquivo, _tipo = arquivos_pedido.conferir_arquivo(bruto, True, DOCS_MAX_BYTES)
            except arquivos_pedido.ArquivoRecusado as recusa:
                raise UserError(Adesao._gz_frase_arquivo_recusado(
                    recusa.motivo, ROTULO_ARQUIVO, True)) from None
            # FR15: o PDF impresso traz TODOS os termos (cada um com a sua folha): o papel assinado
            # anexado (foto ou PDF) é a prova de todos — um anexo só, na ordem em que foram gerados
            termos = pedido._gz_termos_a_assinar().sorted("id")
            for item in termos:
                # 13/11 (Plano B): o termo cujo link não saiu não volta à fila do envio
                if item.sudo().envio_pendente:
                    item.sudo().write({"envio_pendente": False, "envio_erro": False})
                item._gz_assinar_em_papel(arquivo, nome or "")
            return {"campo": ", ".join(t.name or "" for t in termos)}
        return self.env["gz.recepcao.acao"]._gz_fazer(ator, pedido, "anexou_termo_papel", codigo,
                                                      fazer)
