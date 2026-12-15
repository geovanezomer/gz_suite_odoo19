# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Campos de consentimento para envio de WhatsApp clínico.
#
# Dois níveis intencionais:
#   gz_wa_opt_in          — aceita lembretes operacionais (data, hora,
#                           confirmação, reagendamento)
#   gz_wa_clinical_opt_in — aceita conteúdo sensível (resultado de
#                           exame, orientação pós-consulta, NPS)
#
# Regra: opt-out global do Whats MKT (wl.consent) SEMPRE vence.
# Se o paciente fez opt-out no Whats MKT, nenhuma mensagem clínica
# sai, mesmo com os dois campos marcados aqui.
#
# Carimbo (upgrade clínico T6, A4): todo caminho que LIGA o opt-in —
# ficha do paciente, ficha da consulta, extensão da recepção, importação —
# grava junto quando e de onde veio o consentimento. Sem isso o registro
# dizia "aceita" sem dizer desde quando nem como, que é justamente o que
# se pergunta numa contestação (LGPD, art. 8º, §2º: o ônus da prova do
# consentimento é de quem trata o dado).

from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    gz_wa_opt_in = fields.Boolean(
        "Aceita lembretes por WhatsApp",
        default=False,
        tracking=True,
        help=(
            "Se marcado, o paciente aceita receber lembretes de "
            "consulta, confirmações e avisos operacionais por WhatsApp."
        ),
    )
    gz_wa_opt_in_date = fields.Datetime(
        "Data do consentimento",
        help="Quando o consentimento foi registrado. Preenchida sozinha "
             "ao marcar \"Aceita lembretes por WhatsApp\".",
    )
    gz_wa_opt_in_source = fields.Char(
        "Origem do consentimento",
        help=(
            "Como o consentimento foi obtido. Ex: 'recepção', "
            "'ficha de cadastro', 'link', 'autocheckin'. Preenchida "
            "sozinha ao marcar o consentimento (\"Ficha da consulta\", "
            "\"Cadastro do paciente\"...), se não for informada."
        ),
    )
    gz_wa_clinical_opt_in = fields.Boolean(
        "Aceita conteúdo clínico por WhatsApp",
        default=False,
        tracking=True,
        help=(
            "Se marcado, o paciente aceita receber orientações "
            "pós-consulta, resultados de exames e outros conteúdos "
            "sensíveis via WhatsApp. Requer também o opt-in de "
            "lembrete acima."
        ),
    )

    # ── Carimbo do consentimento ─────────────────────────────────────
    def _gz_carimbo_opt_in(self, vals):
        """Data e origem que acompanham um opt-in recém-ligado.

        O que vier nos valores manda (importação com a data original,
        autocheckin que informa a origem). Sem origem: a do contexto
        (`gz_wa_opt_in_source`, posta por quem chama — a ficha da
        consulta, por exemplo); sem contexto, o canal de quem gravou.
        """
        origem = (vals.get("gz_wa_opt_in_source")
                  or self.env.context.get("gz_wa_opt_in_source"))
        if not origem:
            origem = (self.env._("Portal do paciente") if self.env.user.share
                      else self.env._("Cadastro do paciente"))
        return {
            "gz_wa_opt_in_date": (vals.get("gz_wa_opt_in_date")
                                  or fields.Datetime.now()),
            "gz_wa_opt_in_source": origem,
        }

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("gz_wa_opt_in"):
                vals.update(self._gz_carimbo_opt_in(vals))
        return super().create(vals_list)

    def write(self, vals):
        if not vals.get("gz_wa_opt_in"):
            return super().write(vals)
        # Só quem está LIGANDO agora recebe o carimbo: regravar o mesmo
        # consentimento (a extensão manda o cadastro inteiro a cada
        # edição) não pode mudar a data em que ele foi dado.
        novos = self.filtered(lambda p: not p.gz_wa_opt_in)
        if novos:
            super(ResPartner, novos).write(
                dict(vals, **self._gz_carimbo_opt_in(vals)))
        if self - novos:
            super(ResPartner, self - novos).write(vals)
        return True
