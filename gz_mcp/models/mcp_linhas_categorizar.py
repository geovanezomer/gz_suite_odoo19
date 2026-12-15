# -*- coding: utf-8 -*-
"""linhas_categorizar — produto do catálogo em várias linhas de uma vez.

POR QUE EXISTE (21/09/2026)
===========================
Para categorizar uma linha postada basta gravar `product_id` — mas o
Odoo recalcula, a partir do produto, a DESCRIÇÃO e o PREÇO UNITÁRIO da
linha (`_compute_name` e `_compute_price_unit`, sem condição). Numa
fatura, preço recalculado muda o valor; descrição recalculada apaga
"Aluguel — Fernando Inácio Gonçalves, competência 09/2026" e deixa só o
nome do produto.

A proteção é do próprio ORM: campo gravado NA MESMA operação que o
produto não é recalculado. Então cada linha precisa levar a SUA
descrição e o SEU preço — o que, pelo `gravar_lote` (valores iguais
para todas), obrigava uma chamada por linha. A Imbituba teve 91; a
Forquilhinha, 228.

Esta ferramenta faz a gravação linha a linha por dentro, numa chamada
só, e CONFERE: débito, crédito, conta e impostos de cada linha antes e
depois. Qualquer diferença desfaz a operação inteira — ou todas as
linhas ficam categorizadas sem mudar um centavo, ou nenhuma muda.
"""
from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool


class AiToolLinhasCategorizar(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("linhas_categorizar")
    def _gz_linhas_categorizar(self, params):
        token = params.get("token")
        Linha = self._gz_env("account.move.line", "update")
        if not token:
            return self._gz_categorizar_plano(Linha, params)
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="linhas_categorizar")
        linhas = Linha.browse(plano.gz_ids).exists()
        produto = self.env["product.product"].browse(
            plano.gz_valores.get("product_id")).exists()
        if not produto:
            raise UserError(_("O produto do plano não existe mais."))
        try:
            gravadas = self._gz_categorizar_aplicar(linhas, produto)
        except Exception as erro:  # noqa: BLE001
            plano.gz_marcar_falha(str(erro))
            raise
        plano.gz_marcar_aplicado({"gravadas": gravadas})
        return {"aplicado": True, "gravadas": gravadas,
                "produto": produto.display_name,
                "conferencia": _("débito, crédito, conta e impostos "
                                 "idênticos em todas as linhas")}

    def _gz_categorizar_plano(self, Linha, params):
        ids = params.get("ids") or []
        produto = self.env["product.product"].browse(
            int(params.get("product_id") or 0)).exists()
        if not ids or not produto:
            raise UserError(_("Informe ids (linhas) e product_id."))
        linhas = Linha.browse([int(i) for i in ids]).exists()
        recusas = []
        for l in linhas:
            if l.move_id.inalterable_hash:
                recusas.append(_("%s: diário com hash de inalterabilidade")
                               % l.move_id.name)
            if l.display_type not in ("product", False):
                recusas.append(_("%(m)s: linha do tipo %(t)s não é de "
                                 "natureza") % {"m": l.move_id.name,
                                                "t": l.display_type})
        empresas = set(linhas.mapped("company_id").ids)
        if len(empresas) > 1:
            recusas.append(_("As linhas são de mais de uma empresa — "
                             "categorize uma empresa por vez."))
        if recusas:
            raise UserError(_("Nada foi planejado:\n%s") % "\n".join(recusas))
        plano = self.env["gz.mcp.plano"].gz_criar(
            "linhas_categorizar", "account.move.line", linhas.ids,
            valores={"product_id": produto.id},
            resumo=_("Categorizar %(n)s linha(s) como %(p)s") % {
                "n": len(linhas), "p": produto.display_name})
        return {
            "plano": True, "nada_foi_gravado": True,
            "afetados": len(linhas), "produto": produto.display_name,
            "total": round(sum(linhas.mapped("balance")), 2),
            "amostra": [{"id": l.id, "documento": l.move_id.name,
                         "descricao": (l.name or "")[:80],
                         "valor": l.balance} for l in linhas[:8]],
            "token": plano.token, "expira_em": str(plano.expira_em),
        }

    def _gz_categorizar_aplicar(self, linhas, produto):
        antes = {l.id: (l.debit, l.credit, l.account_id.id,
                        tuple(sorted(l.tax_ids.ids))) for l in linhas}
        # SAVEPOINT explícito: o gateway captura o erro para devolver
        # mensagem, e não se pode contar com ele para desfazer a
        # transação. Sem isto, uma divergência na 50ª linha deixaria as
        # 49 anteriores gravadas — o contrário de "tudo ou nada".
        try:
            with self.env.cr.savepoint():
                return self._gz_categorizar_gravar(linhas, produto, antes)
        except Exception:
            self.env.invalidate_all()
            raise

    def _gz_categorizar_gravar(self, linhas, produto, antes):
        for l in linhas:
            # Descrição e preço DA PRÓPRIA LINHA, na mesma gravação: o
            # ORM não recalcula campo que está sendo gravado.
            l.write({"product_id": produto.id, "name": l.name,
                     "price_unit": l.price_unit})
        linhas.invalidate_recordset()
        divergentes = [
            l.move_id.name for l in linhas
            if (l.debit, l.credit, l.account_id.id,
                tuple(sorted(l.tax_ids.ids))) != antes[l.id]]
        if divergentes:
            # UserError dentro da transação do MCP: nada fica gravado.
            raise UserError(_(
                "Operação desfeita: o valor, a conta ou os impostos "
                "mudariam em %s. Nenhuma linha foi alterada.")
                % ", ".join(sorted(set(divergentes))[:10]))
        return len(linhas)
