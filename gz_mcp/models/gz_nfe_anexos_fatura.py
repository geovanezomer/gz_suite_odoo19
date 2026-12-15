# -*- coding: utf-8 -*-
"""XML e PDF da nota vão junto para a fatura, no lançamento.

O QUE FALTAVA (08/09/2026)
==========================
Ao lançar, a fatura nascia sem o documento fiscal anexado. O
`_baixar_arquivo` existe, funciona e é usado pelo cron de download em
lote — o lançamento simplesmente não o chamava.

Não era limitação técnica: quando o caminho da NFS-e foi escrito para
NÃO passar pelo parse do XML (decisão certa — o layout do Ambiente
Nacional é outro e os dados já vinham prontos no JSON da Focus), o
anexo foi junto sem que ninguém percebesse. Parse e anexo estavam no
mesmo bloco do fluxo da NF-e, e separar um levou o outro.

E o problema era mais amplo do que parecia: mesmo na NF-e, o anexo
nascia com `res_model = 'gz.nfe.recebida'` — ficava na NOTA, não na
FATURA. Quem abrisse o lançamento não achava o documento.

POR QUE IMPORTA
---------------
Guarda: o documento eletrônico precisa ser mantido por cinco anos, e
quem audita pede o arquivo, não o resumo em texto. Com o anexo só na
nota de entrada, o lançamento fica órfão da prova.

E o uso diário: conferir a fatura contra a nota exigia sair do
lançamento, achar a nota correspondente e abrir de lá.

COMO
----
Vincular, não copiar: o MESMO `ir.attachment` passa a apontar também
para a fatura, via `res_model`/`res_id`. Duplicar o arquivo dobraria
bytes no banco por nada.

Três cuidados, e cada um por um motivo:

1. **Falha no download não derruba o lançamento.** A fatura é o
   trabalho real; o anexo é prova documental. Focus fora do ar não
   pode impedir a contabilidade de andar — a fatura nasce e o chatter
   registra o que ficou pendente.
2. **Idempotente.** Relançar não duplica anexo.
3. **Reaproveita o que já existe.** Se a nota já tem `xml_id` (o cron
   noturno costuma ter baixado), não busca de novo.
"""
import logging

from odoo import _, models

_logger = logging.getLogger(__name__)


class GzNfeRecebidaAnexos(models.Model):
    _inherit = "gz.nfe.recebida"

    def _gz_anexar_documentos_na_fatura(self):
        """Leva XML e PDF para a fatura. Nunca levanta."""
        self.ensure_one()
        move = self.move_id
        if not move:
            return 0

        Anexo = self.env["ir.attachment"].sudo()
        # O que já está na fatura, para não duplicar ao relançar.
        ja_tem = set(Anexo.search([
            ("res_model", "=", "account.move"),
            ("res_id", "=", move.id),
        ]).mapped("name"))

        vinculados = []
        pendentes = []
        for tipo in ("xml", "danfe"):
            campo = "xml_id" if tipo == "xml" else "danfe_id"
            anexo = self[campo]
            if not anexo:
                try:
                    anexo = self._baixar_arquivo(tipo)
                except Exception as exc:  # noqa: BLE001
                    # A DANFE de NFS-e nem sempre existe na origem, e
                    # a Focus pode estar fora do ar. Nenhum dos dois
                    # justifica impedir o lançamento.
                    pendentes.append("%s (%s)" % (
                        tipo.upper(), str(exc)[:80]))
                    _logger.info(
                        "GZ: %s da chave %s indisponível no "
                        "lançamento (%s).", tipo, self.chave, exc)
                    continue
            if not anexo or anexo.name in ja_tem:
                continue
            # VINCULAR, não copiar: o mesmo arquivo passa a pertencer
            # à fatura. `copy()` dobraria bytes no banco por nada.
            anexo.write({
                "res_model": "account.move",
                "res_id": move.id,
            })
            self.sudo().write({campo: anexo.id})
            vinculados.append(anexo.name)

        if vinculados:
            move.message_post(
                body=_("Documento fiscal anexado: %s")
                % ", ".join(vinculados),
                attachment_ids=[
                    a.id for a in Anexo.browse(
                        [a for a in (self.xml_id.id, self.danfe_id.id) if a]).exists()  # sem False: 'id IN (n, false)' era recusado pelo banco (26/09/2026)
                    if a.name in vinculados],
            )
        if pendentes:
            move.message_post(body=_(
                "Não foi possível anexar %s. A fatura foi criada "
                "assim mesmo — o arquivo pode ser baixado depois pelo "
                "botão na nota de entrada.") % "; ".join(pendentes))
        return len(vinculados)

    def _lancar_nfse(self):
        """Estende: o documento fiscal vai junto para a fatura."""
        res = super()._lancar_nfse()
        try:
            self._gz_anexar_documentos_na_fatura()
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                "GZ NFS-e %s: anexo no lançamento falhou (%s).",
                self.id, exc)
        return res

    def action_lancar(self):
        """Estende: idem para a NF-e de mercadoria.

        O caminho da NF-e já baixava XML e DANFE, mas o anexo nascia
        com `res_model = 'gz.nfe.recebida'` — ficava na NOTA. A fatura
        seguia sem o documento, e o defeito passava despercebido
        porque o arquivo EXISTIA, só não no lugar onde se procura.
        """
        res = super().action_lancar()
        try:
            self._gz_anexar_documentos_na_fatura()
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                "GZ NF-e %s: anexo no lançamento falhou (%s).",
                self.id, exc)
        return res
