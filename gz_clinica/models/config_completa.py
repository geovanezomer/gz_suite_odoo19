# -*- coding: utf-8 -*-
"""As configurações que existiam e não apareciam na tela.

**O achado da varredura de 30/08/2026:** 24 campos `gz_*` em
`res.company`, e apenas 12 na tela de Configurações. Os 12 invisíveis
eram justamente os que governam **o portal e as indicações**.

> A tela mostrava as cores do painel de TV e o som da chamada. Não
> mostrava com quantas horas de antecedência o associado pode cancelar.

E `gz_referral_ativo` **desliga o programa de indicações inteiro** — um
interruptor de produto alcançável só editando o registro da empresa.

Isso já estava apontado na auditoria da especificação mestra:

> "Autonomia do portal já existe e está configurável. Não é para
> construir — é para expor."

Continuava não exposto. **Quem configura é o administrador** (decidido
em 30/08), e a decisão de quanto tempo antes se pode cancelar é
comercial, não técnica — não deveria exigir chamar o desenvolvedor.
"""
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    # ── Autonomia do portal ──────────────────────────────────────────
    #
    # Os oito parâmetros que separam "o associado resolve sozinho" de
    # "o associado liga para a recepção". `gz_portal_pode_cancelar` e
    # `gz_portal_pode_reagendar` já os usam com validação.
    gz_portal_horas_cancelamento = fields.Integer(
        related="company_id.gz_portal_horas_cancelamento", readonly=False)
    gz_portal_horas_reagendamento = fields.Integer(
        related="company_id.gz_portal_horas_reagendamento", readonly=False)
    gz_portal_max_reagendamentos = fields.Integer(
        related="company_id.gz_portal_max_reagendamentos", readonly=False)
    gz_portal_dias_antecedencia_min = fields.Integer(
        related="company_id.gz_portal_dias_antecedencia_min", readonly=False)
    gz_portal_dias_antecedencia_max = fields.Integer(
        related="company_id.gz_portal_dias_antecedencia_max", readonly=False)
    gz_portal_permite_editar_contato = fields.Boolean(
        related="company_id.gz_portal_permite_editar_contato", readonly=False)
    gz_portal_permite_foto = fields.Boolean(
        related="company_id.gz_portal_permite_foto", readonly=False)
    gz_portal_permite_convenio = fields.Boolean(
        related="company_id.gz_portal_permite_convenio", readonly=False)

    # ── Programa de indicações ───────────────────────────────────────
    gz_referral_ativo = fields.Boolean(
        related="company_id.gz_referral_ativo", readonly=False)
    gz_referral_validade_meses = fields.Integer(
        related="company_id.gz_referral_validade_meses", readonly=False)
    gz_referral_teto_mensal_resgates = fields.Integer(
        related="company_id.gz_referral_teto_mensal_resgates",
        readonly=False)
    #: **`Html`, não `Text`** — o tipo tem que casar com o original.
    #: Escrevi `Text` e o Odoo abortou a instalação com "Type of
    #: related field is inconsistent". O verificador `--related` existe
    #: para isso e eu não o rodei depois desta alteração.
    gz_referral_texto_portal = fields.Html(
        related="company_id.gz_referral_texto_portal", readonly=False)

    # ------------------------------------------------------------------
    def action_gz_gerar_token_checkin(self):
        """Token forte e PRÓPRIO do totem (auditoria de 28/09/2026)."""
        import secrets
        self.ensure_one()
        self.company_id.gz_checkin_token = secrets.token_urlsafe(16)
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_gz_gerar_token_painel(self):
        """Gera um token forte para o painel de TV.

        `gz_painel_token` era `Char` preenchido à mão, e quem configura
        escreve qualquer coisa. Um token curto ou previsível esvazia a
        proteção que o `painel_chamada.py` implementou com cuidado —
        a rota devolve 404 sem token válido, por LGPD.

        `token_urlsafe` porque o token vai na URL que alguém cola no
        navegador da TV.
        """
        import secrets
        self.ensure_one()
        self.company_id.gz_painel_token = secrets.token_urlsafe(16)
        return {
            "type": "ir.actions.client",
            "tag": "reload",
        }
