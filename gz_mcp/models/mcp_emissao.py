# -*- coding: utf-8 -*-
"""Ferramentas MCP de emissão de nota fiscal.

A assimetria que este arquivo corrige
-------------------------------------
O assistente tinha nove ferramentas sobre nota que **entra** e nenhuma
sobre nota que **sai** — justamente o lado que gera receita. "Emite a
nota da fatura da Alfa" é o pedido mais natural que existe e não
funcionava.

Todas delegam a ``account.move.gz_emitir_nota``, extraído do wizard de
envio nesta mesma versão. Tela e assistente compartilham o código:
duplicar caminho de escrita foi o defeito que a revisão encontrou quatro
vezes.

Consentimento
-------------
``nota_emitir`` e ``nota_cancelar`` exigem. Emitir cria documento fiscal
com validade jurídica; cancelar tem prazo legal e, passado ele, não há
volta. Consultar e baixar são leitura.
"""
import base64
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

ESTADOS = {
    "not_sent": "não enviada",
    "pending": "aguardando retorno da prefeitura",
    "authorized": "autorizada",
    "cancelled": "cancelada",
    "error": "com erro",
}


class AiToolEmissao(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    @gz_mcp_tool("nota_emitir")
    def _gz_nota_emitir(self, params):
        """Emite a nota fiscal de serviço de uma fatura de cliente."""
        move = self._gz_fatura_de(params, "update")

        self._gz_verificar_alcada(
            abs(float(move.amount_total)),
            _("Emissão de nota fiscal da fatura %s") % move.name,
            documento=move,
            detalhes={
                _("Fatura"): move.name,
                _("Cliente"): move.partner_id.display_name,
                _("Valor"): "%.2f" % move.amount_total,
            },
        )

        resultado = move.gz_emitir_nota(forcar=bool(params.get("forcar")))
        return {
            "sucesso": True,
            "move_id": move.id,
            "fatura": move.name,
            "cliente": move.partner_id.display_name,
            "valor": float(move.amount_total),
            "referencia": resultado["ref"],
            "estado": ESTADOS.get(resultado["estado"], resultado["estado"]),
            "aviso": _(
                "A prefeitura responde de forma assíncrona. O estado ficará "
                "'aguardando retorno' até a consulta automática confirmar. "
                "Use nota_status para verificar."),
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("nota_status")
    def _gz_nota_status(self, params):
        """Consulta a situação fiscal de uma ou mais faturas."""
        Move = self._gz_env("account.move", "read")
        if params.get("move_id") or params.get("move_ids"):
            ids = params.get("move_ids") or [params["move_id"]]
            moves = Move.browse(ids).exists()
        else:
            # Sem ids, devolve o que está pendente ou com erro — que é o
            # que alguém quer saber ao perguntar "como estão as notas?".
            moves = Move.search([
                ("move_type", "in", ("out_invoice", "out_refund")),
                ("company_id", "=", self._gz_company().id),
                ("l10n_br_fiscal_state", "in", ("pending", "error")),
            ], order="invoice_date desc",
                limit=int(params.get("limite") or 30))

        if not moves:
            return {
                "sucesso": True,
                "total": 0,
                "mensagem": _("Nenhuma nota pendente ou com erro."),
            }

        return {
            "sucesso": True,
            "total": len(moves),
            "notas": [{
                "move_id": m.id,
                "fatura": m.name,
                "cliente": m.partner_id.display_name,
                "valor": float(m.amount_total),
                "emissao": str(m.invoice_date or ""),
                "estado": ESTADOS.get(m.l10n_br_fiscal_state,
                                      m.l10n_br_fiscal_state),
                "numero_nota": m.l10n_br_fiscal_number or "",
                "referencia": m.l10n_br_fiscal_ref or "",
                "url": m.l10n_br_fiscal_url or "",
                "tem_pdf": bool(m.l10n_br_fiscal_pdf_id),
                "tem_xml": bool(m.l10n_br_fiscal_xml_id),
            } for m in moves],
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("nota_cancelar")
    def _gz_nota_cancelar(self, params):
        """Cancela uma nota autorizada, com justificativa."""
        move = self._gz_fatura_de(params, "update")
        justificativa = (params.get("justificativa") or "").strip()

        if move.l10n_br_fiscal_state != "authorized":
            raise UserError(_(
                "Só se cancela nota autorizada. A fatura %(fatura)s está "
                "%(estado)s."
            ) % {"fatura": move.name,
                 "estado": ESTADOS.get(move.l10n_br_fiscal_state,
                                       move.l10n_br_fiscal_state)})

        if len(justificativa) < 15:
            raise UserError(_(
                "Informe a justificativa do cancelamento, com pelo menos "
                "15 caracteres.\n\n"
                "A administração tributária exige o motivo, e ele fica "
                "registrado no documento fiscal — 'erro' não explica nada "
                "a quem for auditar depois."))

        self._gz_verificar_alcada(
            abs(float(move.amount_total)),
            _("Cancelamento da nota da fatura %s") % move.name,
            documento=move,
            detalhes={
                _("Nota"): move.l10n_br_fiscal_number or "—",
                _("Valor"): "%.2f" % move.amount_total,
                _("Justificativa"): justificativa,
            },
        )

        # action_fiscal_cancel abre o wizard; quem cancela de fato é
        # action_confirm_cancel. Instanciar o wizard aqui reaproveita a
        # validação e o registro dele, em vez de duplicar a chamada à
        # Focus — mesmo motivo pelo qual gz_emitir_nota foi extraído.
        self.env["l10n_br.fiscal.cancel.wizard"].create({
            "move_id": move.id,
            "justificativa": justificativa,
        }).action_confirm_cancel()
        move.invalidate_recordset(["l10n_br_fiscal_state"])

        return {
            "sucesso": True,
            "move_id": move.id,
            "fatura": move.name,
            "estado": ESTADOS.get(move.l10n_br_fiscal_state,
                                  move.l10n_br_fiscal_state),
            "aviso": _(
                "O cancelamento tem prazo legal que varia por município. "
                "Fora do prazo, a saída é emitir nota de substituição."),
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("nota_baixar")
    def _gz_nota_baixar(self, params):
        """Devolve o PDF ou o XML da nota, em base64."""
        move = self._gz_fatura_de(params, "read")
        tipo = (params.get("tipo") or "pdf").lower()

        anexo = (move.l10n_br_fiscal_pdf_id if tipo == "pdf"
                 else move.l10n_br_fiscal_xml_id)
        if not anexo:
            raise UserError(_(
                "A fatura %(fatura)s não tem %(tipo)s da nota. Estado "
                "fiscal: %(estado)s."
            ) % {"fatura": move.name, "tipo": tipo.upper(),
                 "estado": ESTADOS.get(move.l10n_br_fiscal_state,
                                       move.l10n_br_fiscal_state)})

        conteudo = anexo.sudo().raw
        # Limite deliberado: arquivo grande em base64 estoura o contexto do
        # assistente e não serve para nada na conversa. Acima disso, o
        # caminho é o link.
        if conteudo and len(conteudo) > 2 * 1024 * 1024:
            return {
                "sucesso": True,
                "move_id": move.id,
                "arquivo": anexo.name,
                "tamanho": len(conteudo),
                "conteudo_base64": False,
                "motivo": _(
                    "Arquivo acima de 2 MB. Baixe pela tela da fatura."),
            }

        return {
            "sucesso": True,
            "move_id": move.id,
            "fatura": move.name,
            "arquivo": anexo.name,
            "mimetype": anexo.sudo().mimetype or "",
            "tamanho": len(conteudo or b""),
            "conteudo_base64": base64.b64encode(conteudo or b"").decode(),
        }

    # ------------------------------------------------------------------
    def _gz_fatura_de(self, params, operacao):
        """Localiza a fatura por id, por número ou por cliente + valor."""
        Move = self._gz_env("account.move", operacao)

        if params.get("move_id"):
            move = Move.browse(params["move_id"]).exists()
            if not move:
                raise UserError(_("Fatura %s não encontrada.")
                                % params["move_id"])
            return move

        dominio = [
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("company_id", "=", self._gz_company().id),
        ]
        if params.get("numero"):
            dominio.append(("name", "=", params["numero"]))
        elif params.get("cliente"):
            dominio.append(("partner_id.name", "ilike", params["cliente"]))
        else:
            raise UserError(_(
                "Informe move_id, numero da fatura, ou o nome do cliente."))

        candidatas = Move.search(dominio, order="invoice_date desc", limit=5)
        if not candidatas:
            raise UserError(_("Nenhuma fatura encontrada com esse critério."))
        if len(candidatas) > 1:
            # Escolher a mais recente por conta própria seria adivinhar em
            # cima de documento fiscal. Melhor devolver as opções.
            raise UserError(_(
                "Mais de uma fatura corresponde. Informe o move_id:\n\n%s"
            ) % "\n".join(
                "• %s — %s — %s — %.2f" % (
                    m.id, m.name, m.partner_id.display_name, m.amount_total)
                for m in candidatas))
        return candidatas
