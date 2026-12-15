# -*- coding: utf-8 -*-
"""Ferramentas MCP de cobrança e contratos recorrentes."""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_mcp.models.ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolCobranca(models.Model):
    _inherit = "ai.tool"

    # cobranca_situacao e contratos_listar já constam de
    # _GZ_TOOLS_MULTIEMPRESA no gz_mcp, que é o dono do
    # dispatch. cobranca_enviar e cobranca_suspender ficam fora: a régua é
    # da empresa e o cliente receberia cobrança de quem não reconhece.

    # ==================================================================
    # Cobrança
    # ==================================================================
    @gz_mcp_tool("cobranca_situacao")
    def _gz_cobranca_situacao(self, params):
        """Quem está em atraso, em que degrau da régua, e há quanto tempo.

        Responde a pergunta que o gestor faz olhando o aging: "como está a
        cobrança do fulano?" — com o histórico do que foi enviado, não só
        com o valor devido.
        """
        Move = self._gz_env("account.move", "read")
        company = self._gz_company()
        hoje = fields.Date.context_today(self)

        empresas = self._gz_empresas_da_chamada()
        dominio = [
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("company_id", "in", empresas.ids),
        ]
        if params.get("partner_id"):
            dominio.append(("partner_id", "=", params["partner_id"]))
        elif params.get("cliente"):
            dominio.append(("partner_id.name", "ilike", params["cliente"]))
        if not params.get("incluir_a_vencer"):
            dominio.append(("invoice_date_due", "<", hoje))

        faturas = Move.search(dominio, order="invoice_date_due")
        if not faturas:
            return {
                "sucesso": True,
                "total": 0,
                "mensagem": _("Nenhum título nessa situação."),
            }

        por_cliente = {}
        for fatura in faturas:
            item = por_cliente.setdefault(fatura.partner_id, {
                "faturas": [], "total": 0.0, "suspensas": 0,
            })
            item["faturas"].append(fatura)
            item["total"] += abs(fatura.amount_residual)
            if fatura.gz_cobranca_suspensa_hoje():
                item["suspensas"] += 1

        clientes = []
        for parceiro, dados in sorted(
                por_cliente.items(), key=lambda i: -i[1]["total"]):
            atrasos = [
                (hoje - (f.invoice_date_due or f.date)).days
                for f in dados["faturas"]
                if (f.invoice_date_due or f.date)
                and (f.invoice_date_due or f.date) < hoje
            ]
            niveis = dados["faturas"].mapped("gz_followup_level_id")
            clientes.append({
                "partner_id": parceiro.id,
                "cliente": parceiro.display_name,
                "empresas": sorted(set(
                    dados["faturas"].mapped("company_id.name"))),
                "titulos": len(dados["faturas"]),
                "total": round(dados["total"], 2),
                "maior_atraso_dias": max(atrasos) if atrasos else 0,
                "suspensos": dados["suspensas"],
                "niveis_enviados": niveis.mapped("name"),
                "ultima_cobranca": str(max(
                    dados["faturas"].mapped("gz_followup_data") or [""]
                ) or ""),
                "proximo_nivel": (
                    parceiro.with_company(company)
                    ._get_next_followup_line().name or ""),
            })

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "total": len(faturas),
            "clientes": clientes[:int(params.get("limite") or 30)],
            "observacao": _(
                "Título com cobrança suspensa não entra na régua — o "
                "motivo fica registrado na fatura."),
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("cobranca_enviar")
    def _gz_cobranca_enviar(self, params):
        """Dispara o próximo degrau da régua para um cliente.

        Envia **um** degrau, o menor pendente — não a régua inteira. É a
        mesma regra do cron: a escalada é gradual, e mandar três níveis de
        uma vez transforma cobrança em constrangimento.
        """
        Partner = self._gz_env("res.partner", "update")
        if not params.get("partner_id"):
            raise UserError(_("Informe o partner_id do cliente."))

        parceiro = Partner.browse(params["partner_id"]).exists()
        if not parceiro:
            raise UserError(_("Cliente não encontrado."))

        alvo = parceiro.with_company(self._gz_company())
        nivel = alvo._get_next_followup_line()
        if not nivel:
            return {
                "sucesso": False,
                "cliente": parceiro.display_name,
                "motivo": _(
                    "Não há degrau de cobrança vencido para este cliente. "
                    "Dívidas dentro do primeiro prazo e faturas com "
                    "cobrança suspensa não são cobradas."),
            }

        alvo._send_followup()
        return {
            "sucesso": True,
            "cliente": parceiro.display_name,
            "nivel_enviado": nivel.name,
            "canais": _("e-mail%s") % (
                _(" e WhatsApp") if nivel.gz_send_whatsapp else ""),
            "observacao": _(
                "Enviado apenas este degrau. O próximo só é disparado "
                "quando o prazo dele vencer."),
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("cobranca_suspender")
    def _gz_cobranca_suspender(self, params):
        """Tira faturas da régua enquanto durar uma negociação.

        Motivo é obrigatório: suspensão sem motivo registrado vira
        suspensão esquecida, e a dívida some da cobrança sem que ninguém
        tenha decidido isso.
        """
        Move = self._gz_env("account.move", "update")
        motivo = (params.get("motivo") or "").strip()
        if len(motivo) < 10:
            raise UserError(_(
                "Informe o motivo da suspensão, com pelo menos 10 "
                "caracteres. Ele fica registrado na fatura e é o que "
                "permite revisar a decisão depois."))

        ids = params.get("move_ids") or (
            [params["move_id"]] if params.get("move_id") else [])
        if ids:
            faturas = Move.browse(ids).exists()
        elif params.get("partner_id"):
            faturas = Move.search([
                ("move_type", "=", "out_invoice"),
                ("state", "=", "posted"),
                ("payment_state", "in", ("not_paid", "partial")),
                ("partner_id", "=", params["partner_id"]),
                ("company_id", "=", self._gz_company().id),
            ])
        else:
            raise UserError(_(
                "Informe move_id, move_ids ou partner_id."))

        if not faturas:
            raise UserError(_("Nenhuma fatura em aberto encontrada."))

        # Suspender faturas de clientes diferentes num comando só quase
        # sempre é engano — o motivo informado vale para uma negociação,
        # não para várias. Recusar aqui é mais barato que descobrir depois
        # que a cobrança de meio cadastro foi desligada.
        parceiros = faturas.mapped("partner_id")
        if len(parceiros) > 1:
            raise UserError(_(
                "As faturas informadas são de %(n)s clientes diferentes "
                "(%(nomes)s).\n\n"
                "Suspenda por cliente: o motivo registrado vale para uma "
                "negociação, e um motivo só para vários clientes não "
                "explica nada depois."
            ) % {"n": len(parceiros),
                 "nomes": ", ".join(parceiros.mapped("display_name")[:5])})

        retomar = params.get("retomar_em")
        faturas.write({
            "gz_cobranca_bloqueada": True,
            "gz_cobranca_motivo": motivo,
            "gz_cobranca_ate": retomar or False,
        })

        return {
            "sucesso": True,
            "suspensas": len(faturas),
            "faturas": faturas.mapped("name"),
            "cliente": faturas[0].partner_id.display_name,
            "motivo": motivo,
            "retomar_em": str(retomar or ""),
            "observacao": (
                _("A cobrança volta sozinha em %s.") % retomar if retomar
                else _("Sem data de retomada: será preciso retirar a "
                       "suspensão à mão. Vale definir uma data.")),
        }


class AiToolContratos(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("contratos_listar")
    def _gz_contratos_listar(self, params):
        """Contratos recorrentes, com reajustes vencidos e suspensões."""
        Contrato = self._gz_env("account.recurring.invoice", "read")
        dominio = [("company_id", "in", self._gz_empresas_da_chamada().ids)]
        if params.get("partner_id"):
            dominio.append(("partner_id", "=", params["partner_id"]))
        if params.get("somente_reajuste_vencido"):
            dominio.append(("gz_reajuste_pendente", "=", True))
        if params.get("somente_suspensos"):
            dominio.append(("gz_suspenso", "=", True))
        if not params.get("incluir_encerrados"):
            dominio.append(("state", "!=", "done"))

        contratos = Contrato.search(dominio, limit=int(
            params.get("limite") or 50))
        if not contratos:
            return {"sucesso": True, "total": 0,
                    "mensagem": _("Nenhum contrato nessa situação.")}

        return {
            "sucesso": True,
            **self._gz_bloco_empresas(),
            "total": len(contratos),
            "reajustes_vencidos": len(
                contratos.filtered("gz_reajuste_pendente")),
            "suspensos": len(contratos.filtered("gz_suspenso")),
            "contratos": [{
                "id": c.id,
                "nome": c.name,
                "empresa": c.company_id.name,
                "cliente": c.partner_id.display_name,
                "situacao": c.state,
                "valor": sum(l.quantity * l.price_unit for l in c.line_ids),
                "proxima_fatura": str(c.date_next or ""),
                "dia_faturamento": c.gz_dia_faturamento or None,
                "suspenso": c.gz_suspenso,
                "motivo_suspensao": c.gz_suspenso_motivo or "",
                "indice_reajuste": c.gz_reajuste_indice or "",
                "proximo_reajuste": str(c.gz_proximo_reajuste or ""),
                "reajuste_vencido": c.gz_reajuste_pendente,
            } for c in contratos],
            "observacao": _(
                "Reajuste vencido não é aplicado automaticamente: o "
                "acumulado do índice é publicado pela FGV e pelo IBGE, e "
                "aplicar com número desatualizado vira cobrança indevida. "
                "Use a tela do contrato, que mostra o valor antes e "
                "depois."),
        }

    @gz_mcp_tool("contrato_previa")
    def _gz_contrato_previa(self, params):
        """O que sairá no próximo ciclo de um contrato, sem gerar nada."""
        Contrato = self._gz_env("account.recurring.invoice", "read")
        if not params.get("contrato_id"):
            raise UserError(_("Informe o contrato_id."))
        contrato = Contrato.browse(params["contrato_id"]).exists()
        if not contrato:
            raise UserError(_("Contrato não encontrado."))

        previa = contrato.gz_previa()
        previa["sucesso"] = True
        previa["observacao"] = _(
            "Prévia: nada foi gerado. Faturamento recorrente errado "
            "costuma ser descoberto pelo cliente, não pelo sistema.")
        return previa
