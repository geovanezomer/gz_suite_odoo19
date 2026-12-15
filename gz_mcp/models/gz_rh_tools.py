# -*- coding: utf-8 -*-
"""Ferramentas MCP do RH — operar daqui como o financeiro (item 5).

Guards em tudo: gz_rh_clts_pjs é opcional. Sem ele, as tools
respondem que o módulo não está instalado, sem quebrar.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool


class AiToolRh(models.Model):
    _inherit = "ai.tool"

    def _gz_rh_guard(self, modelo):
        if modelo not in self.env:
            raise UserError(_(
                "O módulo de RH (gz_rh_clts_pjs) não está instalado."))

    @gz_mcp_tool("rh_situacao")
    def _gz_rh_situacao(self, params):
        """O que falta no RH da competência — o painel, em números."""
        self._gz_rh_guard("gz.rh.painel")
        comp = params.get("competencia")
        vals = {}
        if comp:
            vals["competencia"] = fields.Date.to_date(
                comp + "-01" if len(comp) == 7 else comp)
        cid = params.get("company_id")
        if cid:
            vals["company_ids"] = [(6, 0, [int(cid)])]
        painel = self.env["gz.rh.painel"].create(vals)
        return painel.gz_mapa()

    @gz_mcp_tool("rh_assinaturas_pendentes")
    def _gz_rh_assinaturas_pendentes(self, params):
        """Quem ainda não assinou o espelho, e há quantos dias."""
        self._gz_rh_guard("gz.ponto.fechamento")
        Ponto = self._gz_env("gz.ponto.fechamento", "read")
        fechados = Ponto.search([("state", "=", "fechado")], limit=300)
        hoje = fields.Date.context_today(self)
        pendentes = []
        for f in fechados:
            if f.gz_assinatura_status != "pendente":
                continue
            # write_date ≈ quando fechou/enviou (o ponto não guarda
            # data de fechamento própria; suficiente para ordenar a
            # cobrança).
            dias = (hoje - f.write_date.date()).days \
                if f.write_date else 0
            pendentes.append({
                "fechamento_id": f.id,
                "funcionario": f.employee_id.name,
                "competencia": f.competencia.strftime("%m/%Y"),
                "empresa": f.company_id.name,
                "dias_aguardando": dias,
            })
        pendentes.sort(key=lambda x: -x["dias_aguardando"])
        return {"total": len(pendentes), "pendentes": pendentes[:50]}

    @gz_mcp_tool("rh_ponto_apurar")
    def _gz_rh_ponto_apurar(self, params):
        """Apura o ponto de um funcionário/competência (importa do
        Secullum primeiro, como o botão)."""
        self._gz_rh_guard("gz.ponto.fechamento")
        fid = params.get("fechamento_id")
        if not fid:
            raise UserError(_("Informe fechamento_id."))
        Ponto = self._gz_env("gz.ponto.fechamento", "update")
        f = Ponto.browse(int(fid)).exists()
        if not f:
            raise UserError(_("Fechamento %s não encontrado.") % fid)
        f.action_apurar()
        f.invalidate_recordset()
        return {
            "fechamento": f.display_name,
            "estado": f.state,
            "horas_trabalhadas": round(f.horas_trabalhadas, 2),
            "horas_faltantes": round(f.horas_faltantes, 2),
            "dias_impares": f.dias_impares,
            "saldo_banco": round(f.saldo_banco, 2),
        }

    @gz_mcp_tool("pj_custo_profissional")
    def _gz_pj_custo(self, params):
        """Custo de um profissional PJ: faturas pagas nos últimos 12
        meses (repasses + comissões), agrupado por mês."""
        self._gz_rh_guard("gz.repasse")
        eid = params.get("employee_id")
        if not eid:
            raise UserError(_("Informe employee_id."))
        emp = self._gz_env("hr.employee", "read").browse(
            int(eid)).exists()
        if not emp or not emp.gz_pj_partner_id:
            raise UserError(_("Profissional sem PJ vinculada."))
        Move = self.env["account.move"].sudo()
        hoje = fields.Date.context_today(self)
        moves = Move.search([
            ("move_type", "=", "in_invoice"),
            ("partner_id", "=", emp.gz_pj_partner_id.id),
            ("payment_state", "in", ("paid", "in_payment")),
            ("invoice_date", ">=", hoje.replace(day=1)
             - relativedelta(months=12)),
        ], order="invoice_date")
        por_mes = {}
        for m in moves:
            chave = m.invoice_date.strftime("%m/%Y")
            por_mes[chave] = round(
                por_mes.get(chave, 0.0) + m.amount_total, 2)
        return {
            "profissional": emp.name,
            "pj": emp.gz_pj_partner_id.display_name,
            "total_12m": round(sum(por_mes.values()), 2),
            "por_mes": por_mes,
            "qtd_faturas": len(moves),
        }

    @gz_mcp_tool("rh_folha_conferir")
    def _gz_rh_folha_conferir(self, params):
        """Marca folha(s) como Conferida — mesmas travas da tela:
        Divergente/Férias/Afastado não passam."""
        self._gz_rh_guard("gz.rh.folha")
        ids = params.get("folha_ids") or []
        if not ids:
            raise UserError(_("Informe folha_ids (lista)."))
        Folha = self._gz_env("gz.rh.folha", "update")
        folhas = Folha.browse([int(i) for i in ids]).exists()
        folhas.action_gz_conferir()
        return {
            "conferidas": len(folhas),
            "folhas": [{"id": f.id, "nome": f.display_name,
                        "situacao": f.situacao} for f in folhas],
        }
