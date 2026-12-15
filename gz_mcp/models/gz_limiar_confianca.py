# -*- coding: utf-8 -*-
"""Mudar o limiar de confiança recomputa quem já estava liberado.

AUDITORIA DA SUÍTE (07/09/2026) — P1.

`res.partner.gz_auto_postar` é `store=True` e depende de
`gz_confirmacoes_sem_edicao` e `gz_auto_postar_bloqueado`. Mas o
cálculo também lê `gz_mcp.confianca_limiar`, que é um PARÂMETRO — e
parâmetro não entra em `@api.depends`.

O QUE ISSO CAUSAVA: o operador sobe o limiar de 5 para 10, querendo
ser mais criterioso. Os fornecedores que já estavam com
`gz_auto_postar = True` **continuam True** — porque nada os
recomputa. As faturas deles seguem postando sozinhas, sob uma regra
que o operador acredita ter apertado.

É dinheiro se movendo por uma configuração que só existe na cabeça de
quem a salvou. Se o limiar for BAIXADO, o efeito é o inverso e mais
inofensivo: fornecedores que deveriam ganhar auto-post não ganham até
a próxima nota.

QUARTA VEZ do mesmo padrão hoje — badge de assinatura congelado,
acumulado do banco de horas ignorando o razão, totais do ponto sem
gatilho da configuração, e agora este. A pergunta que os quatro
teriam evitado: **quem recomputa este número quando a origem dele
muda?**
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

_CHAVE = "gz_mcp.confianca_limiar"


class IrConfigParameterLimiar(models.Model):
    _inherit = "ir.config_parameter"

    def _gz_recomputar_confianca(self):
        """Recomputa o auto-post de todos os fornecedores.

        Sem `active_test`: fornecedor arquivado que volte à ativa
        precisa do valor correto, e recomputar depois seria lembrar de
        algo que ninguém lembra.
        """
        Partner = self.env["res.partner"].sudo()
        if "gz_auto_postar" not in Partner._fields:
            return 0
        alvo = Partner.with_context(active_test=False).search(
            [("gz_confirmacoes_sem_edicao", ">", 0)])
        if alvo:
            alvo._compute_gz_auto_postar()
            _logger.info(
                "GZ MCP: limiar de confiança mudou — auto-post "
                "recomputado em %s fornecedor(es).", len(alvo))
        return len(alvo)

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        if any(v.get("key") == _CHAVE for v in vals_list):
            self._gz_recomputar_confianca()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if any(r.key == _CHAVE for r in self):
            self._gz_recomputar_confianca()
        return res

    def unlink(self):
        # Apagar o parâmetro volta ao padrão 5 — que também muda o
        # resultado para quem estava entre 5 e o limiar antigo.
        atinge = any(r.key == _CHAVE for r in self)
        res = super().unlink()
        if atinge:
            self._gz_recomputar_confianca()
        return res
