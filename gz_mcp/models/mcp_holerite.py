# -*- coding: utf-8 -*-
"""Ferramentas MCP do holerite — para a dupla conferência.

O parser roda dentro do Odoo, mas o assistente precisa enxergar o que
ele leu para conferir por fora. São três ferramentas, e a divisão
importa:

* `holerite_analisar` — lê o PDF e devolve o parse SEM GRAVAR NADA.
  É a dupla conferência de verdade: o operador manda o arquivo, o
  assistente confere contra o que o sistema apurou, e só então
  importa. Nenhum registro nasce de uma leitura não revisada.

* `holerite_situacao` — o retrato da competência: quantos verdes,
  vermelhos e pretos, e quem é quem.

* `holerite_divergencias` — só as divergências, rubrica a rubrica.
  Responde "o que houve com a Rosiane" sem ninguém abrir a tela.

A separação entre analisar (não grava) e importar (grava) é o mesmo
princípio do `gravar_lote`: plano primeiro, aplicação depois.
"""
import base64
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolHolerite(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("holerite_analisar")
    def _gz_holerite_analisar(self, params):
        """Lê o PDF e devolve o que entendeu. NÃO grava."""
        conteudo = params.get("pdf_base64")
        if not conteudo:
            raise UserError(_("Informe o PDF em base64."))
        try:
            from odoo.addons.gz_rh_clts_pjs.models.gz_holerite_parser \
                import ler_holerites
        except ImportError as exc:
            raise UserError(_(
                "O módulo de RH não está instalado nesta base.")) from exc

        holerites = ler_holerites(base64.b64decode(conteudo))
        nao_lidos = [h["nome"] for h in holerites
                     if not h.get("total_confere")]
        return {
            "total": len(holerites),
            "validados": len(holerites) - len(nao_lidos),
            "nao_interpretados": nao_lidos,
            "aviso": (_(
                "Os não interpretados têm soma de rubricas diferente "
                "do total impresso — o PARSER errou, não a folha. Não "
                "devem ser importados sem revisão.") if nao_lidos
                else None),
            "holerites": [
                {
                    "nome": h.get("nome"),
                    "codigo": h.get("codigo"),
                    "cnpj_empresa": h.get("cnpj_empresa"),
                    "cbo": h.get("cbo"),
                    "vencimentos": h.get("soma_vencimentos"),
                    "descontos": h.get("soma_descontos"),
                    "liquido": h.get("liquido"),
                    "interpretado": h.get("total_confere"),
                    "rubricas": h.get("rubricas"),
                }
                for h in holerites
            ],
        }

    @gz_mcp_tool("holerite_situacao")
    def _gz_holerite_situacao(self, params):
        """Retrato da competência: verdes, vermelhos e pretos."""
        Holerite = self._gz_env("gz.holerite.importado", "read")
        dominio = []
        if params.get("competencia"):
            dominio.append(("competencia", "=", params["competencia"]))
        if params.get("company_id"):
            dominio.append(("company_id", "=",
                            int(params["company_id"])))
        registros = Holerite.search(dominio, limit=300)
        por_situacao = {}
        for r in registros:
            por_situacao.setdefault(r.situacao, []).append(r.nome)
        return {
            "total": len(registros),
            "convergentes": len(por_situacao.get("convergente", [])),
            "divergentes": len(por_situacao.get("divergente", [])),
            "ausentes": len(por_situacao.get("ausente", [])),
            "nao_interpretados": len(
                por_situacao.get("nao_interpretado", [])),
            "pronto_para_faturar": not any(
                por_situacao.get(s) for s in
                ("divergente", "ausente", "nao_interpretado")),
            "detalhe": por_situacao,
        }

    @gz_mcp_tool("holerite_divergencias")
    def _gz_holerite_divergencias(self, params):
        """Só as divergências, com as rubricas de cada uma."""
        Holerite = self._gz_env("gz.holerite.importado", "read")
        dominio = [("situacao", "in",
                    ("divergente", "ausente", "nao_interpretado"))]
        if params.get("competencia"):
            dominio.append(("competencia", "=", params["competencia"]))
        registros = Holerite.search(dominio, limit=100)
        return {
            "total": len(registros),
            "linhas": [
                {
                    "nome": r.nome,
                    "situacao": r.situacao,
                    "diferenca": r.diferenca,
                    "explicacao": r.explicacao,
                    "liquido_holerite": r.liquido,
                    "liquido_apurado": (r.folha_id.salario_liquido
                                        if r.folha_id else None),
                    "rubricas": [
                        {"codigo": x.codigo, "descricao": x.descricao,
                         "vencimento": x.vencimento,
                         "desconto": x.desconto}
                        for x in r.rubrica_ids
                    ],
                }
                for r in registros
            ],
        }
