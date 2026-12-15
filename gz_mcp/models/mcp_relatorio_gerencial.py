# -*- coding: utf-8 -*-
"""Porta MCP da DRE gerencial e do Caminho do Dinheiro.

Chama o MESMO motor da tela (`gz.relatorio.gerencial`, no
gz_financeiro_br). Não recalcula nada aqui: uma lógica só, para a tela
e a IA nunca divergirem.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool


class AiToolRelatorioGerencial(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("relatorio_gerencial")
    def _gz_relatorio_gerencial(self, params):
        tipo = params.get("tipo") or "dre"
        if tipo not in ("dre", "caminho", "ind_resultado", "ind_caixa",
                        "matriz", "sinistralidade"):
            raise UserError(_("tipo deve ser dre, caminho, ind_resultado "
                              "ou ind_caixa."))
        di = fields.Date.to_date(params.get("data_inicio"))
        df = fields.Date.to_date(params.get("data_fim"))
        if not (di and df):
            raise UserError(_("Informe data_inicio e data_fim (AAAA-MM-DD)."))
        ids = params.get("company_ids") or (
            [params["company_id"]] if params.get("company_id") else [])
        # Laço por empresa é do motor; aqui só validamos acesso a cada
        # uma — o MCP não pode ler empresa que o usuário não vê.
        permitidas = self.env.user.company_ids.ids
        ids = [int(i) for i in ids] or [self.env.company.id]
        negadas = [i for i in ids if i not in permitidas]
        if negadas:
            raise UserError(_("Sem acesso às empresas %s.") % negadas)
        self._gz_env("account.move.line", "read")
        Motor = self.env["gz.relatorio.gerencial"]
        if tipo == "caminho" and params.get("visao"):
            # A leitura para leigo (Caminho v2, 10/10/2026): a mesma da tela.
            return Motor.gz_caminho(ids, di, df, visao=True)
        return {"dre": Motor.gz_dre, "caminho": Motor.gz_caminho,
                "ind_resultado": Motor.gz_indicadores_resultado,
                "ind_caixa": Motor.gz_indicadores_caixa,
                "matriz": Motor.gz_matriz_intragrupo,
                "sinistralidade": Motor.gz_sinistralidade}[tipo](ids, di, df)
