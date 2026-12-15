# -*- coding: utf-8 -*-
"""A troca de contato e o aplicativo do paciente (obra 0811, N1b — CD-3 e QC2).

Arquivo próprio, carregado DEPOIS de `contato_troca` (`models/__init__.py`): o gancho
`res.partner._gz_contato_trocado` nasce lá, e a extensão tem de vir depois da base para entrar na
cadeia do `super()` (em `paciente_acesso.py`, carregado antes, a base a encobria).
"""
from odoo import _, models


class ResPartnerAcessoApp(models.Model):
    """A troca de contato e o aplicativo (obra 0811, CD-3 e QC2)."""

    _inherit = "res.partner"

    def _gz_contato_trocado(self, troca):
        """A troca de contato derruba o acesso ao APLICATIVO aberto pelo contato antigo: o código
        pendente (foi ao celular e ao e-mail antigos) e as sessões abertas (180 dias — quem trocou
        de número muitas vezes perdeu o aparelho; o custo é um código novo). As sessões caem pelo
        `action_gz_revogar` de sempre (o "botão de emergência": encerra todas e desliga o acesso,
        que volta sozinho no próximo código confirmado). Gancho da troca (N1a), chamado depois da
        gravação; devolve o que caiu, para o registro da troca."""
        revogados = super()._gz_contato_trocado(troca)
        acessos = self.env["gz.clinica.paciente.acesso"].sudo().search(
            [("paciente_id", "in", self.ids)])
        com_codigo = acessos.filtered("codigo")
        if com_codigo:
            com_codigo.write({"codigo": False, "codigo_validade": False,
                              "codigo_tentativas": 0})
            revogados.append(_("código do app"))
        sessoes = acessos.sessao_ids.filtered("ativo")
        if sessoes:
            sessoes.acesso_id.action_gz_revogar()
            revogados.append(_("sessões do app (%s)", len(sessoes)))
        return revogados
