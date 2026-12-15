# -*- coding: utf-8 -*-
"""Esteira de notas de fornecedor — quatro melhorias de 06/09/2026.

1. CONFIANÇA POR FORNECEDOR → auto-postagem.
   Contador em res.partner: quantas faturas provisórias o operador
   confirmou sem editar nada. Atingido o limiar (padrão 5), a próxima
   fatura provisória desse fornecedor posta sozinha. Editar uma zera.
   É a "aprendizagem baseada em decisões anteriores" onde ela vale:
   o laboratório que manda a mesma nota todo mês.

2. NOTA CANCELADA → bloqueia pagamento.
   Fatura cuja NFS-e/NF-e foi cancelada na Receita não pode ser paga.
   Registrar pagamento (tela) e titulo_baixar (MCP) recusam.

3. VENCIMENTO POR FORNECEDOR.
   NFS-e não traz vencimento. A fatura provisória usa o prazo de
   pagamento nativo do parceiro (property_supplier_payment_term_id).

4. EDIÇÃO DA FATURA → rastreio.
   Alterar o total de uma fatura nascida de nota grava no chatter da
   nota e marca a conferência como divergente.

Tudo acessível pela tela, pelo Odoo e por ferramenta MCP.
"""
import logging

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


# ======================================================================
# res.partner — confiança
# ======================================================================
class ResPartnerEsteira(models.Model):
    _inherit = "res.partner"

    gz_confirmacoes_sem_edicao = fields.Integer(
        string="Confirmações sem edição", default=0, copy=False,
        help="Quantas faturas provisórias deste fornecedor foram "
             "confirmadas sem o operador alterar conta, valor ou "
             "vencimento. Ao atingir o limiar, a próxima posta sozinha.")
    gz_auto_postar = fields.Boolean(
        string="Postar fatura automaticamente",
        compute="_compute_gz_auto_postar", store=True,
        help="Ligado quando o fornecedor atingiu o limiar de "
             "confiança. Desligue manualmente para voltar à "
             "conferência.")
    gz_auto_postar_bloqueado = fields.Boolean(
        string="Nunca postar automaticamente", default=False,
        help="Trava manual: este fornecedor SEMPRE passa por "
             "conferência, independente do histórico. Use para "
             "fornecedor com nota variável ou de valor alto.")

    @api.depends("gz_confirmacoes_sem_edicao", "gz_auto_postar_bloqueado")
    def _compute_gz_auto_postar(self):
        limiar = self._gz_limiar_confianca()
        for p in self:
            p.gz_auto_postar = (
                not p.gz_auto_postar_bloqueado
                and p.gz_confirmacoes_sem_edicao >= limiar)

    @api.model
    def _gz_limiar_confianca(self):
        try:
            return int(self.env["ir.config_parameter"].sudo().get_param(
                "gz_mcp.confianca_limiar", 5))
        except (TypeError, ValueError):
            return 5

    def action_gz_zerar_confianca(self):
        self.write({"gz_confirmacoes_sem_edicao": 0})
        for p in self:
            p.message_post(body=_(
                "Confiança zerada por %s. Próximas faturas passam "
                "por conferência.") % self.env.user.name)
        return True


# ======================================================================
# account.move — vencimento, rastreio de edição, bloqueio, auto-post
# ======================================================================
class AccountMoveEsteira(models.Model):
    _inherit = "account.move"

    gz_nota_cancelada = fields.Boolean(
        string="Nota fiscal cancelada", compute="_compute_gz_nota_cancelada",
        help="A NFS-e/NF-e que originou esta fatura foi cancelada "
             "pelo emitente. A fatura não pode ser paga.")
    gz_total_original = fields.Monetary(
        string="Total ao nascer", readonly=True, copy=False,
        currency_field="currency_id",
        help="Total da fatura quando foi criada a partir da nota. "
             "Se o total atual diverge, alguém editou.")
    gz_editada_apos_nota = fields.Boolean(
        string="Editada após a nota", readonly=True, copy=False,
        help="O total foi alterado depois que a fatura nasceu da nota.")

    def _gz_nota_origem(self):
        """A nota recebida que gerou esta fatura, se houver."""
        self.ensure_one()
        if "gz.nfe.recebida" not in self.env:
            return None
        return self.env["gz.nfe.recebida"].sudo().search(
            [("move_id", "=", self.id)], limit=1)

    def _compute_gz_nota_cancelada(self):
        for m in self:
            nota = m._gz_nota_origem()
            m.gz_nota_cancelada = bool(
                nota and getattr(nota, "cancelada_apos_lancamento", False))

    # ---- #2: bloqueio de pagamento ----
    def _gz_recusar_se_nota_cancelada(self):
        for m in self:
            nota = m._gz_nota_origem()
            if nota and getattr(nota, "cancelada_apos_lancamento", False):
                raise UserError(_(
                    "A nota fiscal %(n)s que originou a fatura %(f)s foi "
                    "CANCELADA pelo emitente. Não pague: estorne a fatura "
                    "e peça nova nota ao fornecedor.") % {
                        "n": nota.numero or nota.chave[-8:],
                        "f": m.display_name})

    def _gz_recusar_se_repasse_divergente(self):
        """Melhoria PJ #3 — o elo RH→financeiro que faltava.

        A nota do médico chega errada, o fornecedor tem confiança e a
        fatura auto-posta; a divergência fica no badge do RH, que o
        financeiro não olha. Aqui o pagamento para: fatura de PJ cujo
        repasse do mês está DIVERGENTE (e a diferença não foi aceita)
        não se paga.
        """
        if "gz.repasse" not in self.env:
            return
        Rep = self.env["gz.repasse"].sudo()
        for m in self:
            if m.move_type != "in_invoice" or not m.partner_id:
                continue
            nota = m._gz_nota_origem()
            if not nota:
                continue
            comp = (nota.data_emissao or m.invoice_date)
            if not comp:
                continue
            rep = Rep.search([
                ("partner_id", "=", m.partner_id.id),
                ("company_id", "=", m.company_id.id),
                ("competencia", ">=", comp.replace(day=1)),
                ("competencia", "<",
                 comp.replace(day=1) + relativedelta(months=1)),
                ("gz_valor_status", "=", "divergente"),
                ("gz_diferenca_aceita", "=", False),
            ], limit=1)
            if rep:
                raise UserError(_(
                    "O repasse de %(c)s deste prestador está "
                    "DIVERGENTE da nota (apurado R$ %(a).2f × nota "
                    "R$ %(n).2f). Resolva a conferência no RH — ou "
                    "aceite a diferença lá — antes de pagar.") % {
                        "c": rep.competencia.strftime("%m/%Y"),
                        "a": rep.valor_total,
                        "n": rep.gz_nfe_valor})

    def action_register_payment(self):
        """Botão 'Registrar pagamento' da tela."""
        self._gz_recusar_se_nota_cancelada()
        self._gz_recusar_se_repasse_divergente()
        return super().action_register_payment()

    # ---- #4: rastreio de edição ----
    def write(self, vals):
        # Guarda o total antes, só para faturas que vieram de nota.
        antes = {}
        if any(k in vals for k in ("invoice_line_ids", "line_ids")):
            for m in self:
                if m.gz_total_original and m.state == "draft":
                    antes[m.id] = m.amount_total
        res = super().write(vals)
        for m in self:
            if m.id not in antes:
                continue
            m.invalidate_recordset(["amount_total"])
            if float_compare(m.amount_total, m.gz_total_original,
                             precision_digits=2) != 0 \
                    and not m.gz_editada_apos_nota:
                nota = m._gz_nota_origem()
                super(AccountMoveEsteira, m).write(
                    {"gz_editada_apos_nota": True})
                msg = _(
                    "Fatura editada por %(u)s: total R$ %(a).2f → "
                    "R$ %(d).2f. A conferência com a nota fica "
                    "divergente.") % {
                        "u": self.env.user.name,
                        "a": m.gz_total_original, "d": m.amount_total}
                m.message_post(body=msg)
                if nota:
                    nota.message_post(body=msg)
                    # Zera confiança do fornecedor: ele mandou algo
                    # que precisou de ajuste.
                    if m.partner_id:
                        m.partner_id.sudo().write(
                            {"gz_confirmacoes_sem_edicao": 0})
        return res

    # ---- #1: contador de confiança ao postar ----
    def action_post(self):
        # Antes de postar, decide se conta como "confirmada sem edição".
        candidatas = self.filtered(
            lambda m: m.move_type == "in_invoice"
            and m.gz_total_original
            and not m.gz_editada_apos_nota
            and m.partner_id)
        res = super().action_post()
        for m in candidatas:
            p = m.partner_id.sudo()
            p.gz_confirmacoes_sem_edicao += 1
            if p.gz_auto_postar and p.gz_confirmacoes_sem_edicao == int(
                    self.env["ir.config_parameter"].sudo().get_param(
                        "gz_mcp.confianca_limiar", 5)):
                p.message_post(body=_(
                    "Fornecedor atingiu %s confirmações sem edição. "
                    "Próximas faturas provisórias postam sozinhas. "
                    "Desligue em 'Nunca postar automaticamente' se "
                    "preferir conferir.") % p.gz_confirmacoes_sem_edicao)
        return res


# ======================================================================
# gz.nfe.recebida — vencimento (#3), total original (#4), auto-post (#1)
# ======================================================================
class GzNfeRecebidaEsteira(models.Model):
    _inherit = "gz.nfe.recebida"

    # ---- Avisa o Fechamento PJ quando a nota chega ou muda ----
    def _gz_avisar_repasse(self):
        """Recalcula a conferência do repasse PJ deste parceiro/mês.

        Sem isto, o RH via "Pendente" até o cron das 06:00 mesmo com
        a nota já no sistema. Guard: gz_rh_clts_pjs é opcional.
        """
        if "gz.repasse" not in self.env:
            return
        Rep = self.env["gz.repasse"].sudo()
        if not hasattr(Rep, "gz_reconferir_por_nota"):
            return
        for n in self:
            if not (n.partner_id and n.data_emissao and n.company_id):
                continue
            try:
                Rep.gz_reconferir_por_nota(
                    n.partner_id.id, n.company_id.id, n.data_emissao)
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "Nota %s: reconferência do repasse falhou: %s",
                    n.id, exc)

    @api.model_create_multi
    def create(self, vals_list):
        notas = super().create(vals_list)
        notas._gz_avisar_repasse()
        return notas

    def write(self, vals):
        res = super().write(vals)
        # Só o que muda a conferência: parceiro, valor, situação, data.
        if any(k in vals for k in (
                "partner_id", "valor_total", "valor_liquido",
                "situacao_tipo", "data_emissao", "move_id")):
            self._gz_avisar_repasse()
        return res

    def _lancar_nfse(self):
        """Estende: vencimento do parceiro, total original, auto-post."""
        res = super()._lancar_nfse()
        move = self.move_id
        if not move:
            return res
        vals = {"gz_total_original": move.amount_total}
        # #3 — vencimento pelo prazo do fornecedor.
        parceiro = move.partner_id
        prazo = parceiro.property_supplier_payment_term_id if parceiro else False
        if prazo:
            vals["invoice_payment_term_id"] = prazo.id
        move.sudo().write(vals)

        # #1 — auto-post se o fornecedor é de confiança.
        if parceiro and parceiro.gz_auto_postar and move.state == "draft":
            try:
                move.action_post()
                move.message_post(body=_(
                    "Postada automaticamente: fornecedor com %s "
                    "confirmações sem edição.")
                    % parceiro.gz_confirmacoes_sem_edicao)
                self.message_post(body=_(
                    "Fatura %s postada automaticamente (fornecedor "
                    "de confiança).") % move.display_name)
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "Auto-post da fatura %s falhou: %s", move.id, exc)
                move.message_post(body=_(
                    "Auto-post falhou (%s). Fatura fica em rascunho "
                    "para conferência.") % str(exc)[:120])
        return res


# ======================================================================
# Ferramentas MCP
# ======================================================================
class AiToolEsteira(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("fornecedor_confianca")
    def _gz_fornecedor_confianca(self, params):
        """Consulta ou ajusta a confiança de um fornecedor.

        params:
          partner_id (obrigatório)
          acao: 'consultar' (padrão) | 'zerar' | 'bloquear' | 'desbloquear'
        """
        pid = params.get("partner_id")
        if not pid:
            raise UserError(_("Informe partner_id."))
        Partner = self._gz_env("res.partner", "update")
        p = Partner.browse(int(pid)).exists()
        if not p:
            raise UserError(_("Parceiro %s não encontrado.") % pid)
        acao = params.get("acao", "consultar")
        if acao == "zerar":
            p.action_gz_zerar_confianca()
        elif acao == "bloquear":
            p.write({"gz_auto_postar_bloqueado": True})
        elif acao == "desbloquear":
            p.write({"gz_auto_postar_bloqueado": False})
        p.invalidate_recordset()
        limiar = int(self.env["ir.config_parameter"].sudo().get_param(
            "gz_mcp.confianca_limiar", 5))
        return {
            "parceiro": p.display_name,
            "confirmacoes_sem_edicao": p.gz_confirmacoes_sem_edicao,
            "limiar": limiar,
            "auto_postar": p.gz_auto_postar,
            "bloqueado": p.gz_auto_postar_bloqueado,
            "acao_aplicada": acao,
        }

    @gz_mcp_tool("fornecedores_confianca_listar")
    def _gz_fornecedores_confianca_listar(self, params):
        """Lista fornecedores por nível de confiança.

        params: somente_auto (bool) — só os que já postam sozinhos
        """
        Partner = self._gz_env("res.partner", "read")
        dominio = [("gz_confirmacoes_sem_edicao", ">", 0)]
        if params.get("somente_auto"):
            dominio.append(("gz_auto_postar", "=", True))
        ps = Partner.search(dominio, order="gz_confirmacoes_sem_edicao desc",
                            limit=100)
        limiar = int(self.env["ir.config_parameter"].sudo().get_param(
            "gz_mcp.confianca_limiar", 5))
        return {
            "limiar": limiar,
            "total": len(ps),
            "fornecedores": [{
                "id": p.id, "nome": p.display_name,
                "confirmacoes": p.gz_confirmacoes_sem_edicao,
                "auto_postar": p.gz_auto_postar,
                "bloqueado": p.gz_auto_postar_bloqueado,
            } for p in ps],
        }

    @gz_mcp_tool("faturas_nota_cancelada")
    def _gz_faturas_nota_cancelada(self, params):
        """Faturas cuja nota de origem foi cancelada — não pague."""
        if "gz.nfe.recebida" not in self.env:
            return {"total": 0, "faturas": []}
        Nota = self._gz_env("gz.nfe.recebida", "read")
        notas = Nota.search([
            ("cancelada_apos_lancamento", "=", True),
            ("move_id", "!=", False),
            ("move_id.payment_state", "!=", "paid"),
        ], limit=200)
        return {
            "total": len(notas),
            "aviso": _("Estorne estas faturas. Pagar documento cancelado "
                       "é prejuízo sem recurso.") if notas else "",
            "faturas": [{
                "nota_id": n.id, "numero": n.numero,
                "emitente": n.emitente_nome,
                "move_id": n.move_id.id, "fatura": n.move_id.display_name,
                "valor": float(n.move_id.amount_total),
                "estado_fatura": n.move_id.state,
                "pagamento": n.move_id.payment_state,
            } for n in notas],
        }

    @gz_mcp_tool("faturas_editadas_apos_nota")
    def _gz_faturas_editadas_apos_nota(self, params):
        """Faturas provisórias cujo total foi alterado após nascer da nota."""
        Move = self._gz_env("account.move", "read")
        moves = Move.search([
            ("gz_editada_apos_nota", "=", True),
            ("move_type", "=", "in_invoice"),
        ], order="write_date desc", limit=100)
        return {
            "total": len(moves),
            "faturas": [{
                "move_id": m.id, "fatura": m.display_name,
                "fornecedor": m.partner_id.display_name,
                "total_original": float(m.gz_total_original),
                "total_atual": float(m.amount_total),
                "diferenca": round(float(m.amount_total - m.gz_total_original), 2),
                "estado": m.state,
            } for m in moves],
        }
