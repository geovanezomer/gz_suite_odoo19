# -*- coding: utf-8 -*-
"""Regra de repasse do profissional (tarefa T9 do upgrade clínico).

Uma regra diz quanto o profissional recebe por procedimento executado:
valor fixo por item × quantidade, ou percentual sobre o cobrado (antes do
voucher) ou sobre a tabela. Regra por procedimento vence a regra geral;
sem regra, nenhum repasse — decisão 2 do dono: negociado profissional a
profissional, por padrão tudo zerado, nada no código.

A vigência por linha de regra é o versionamento (D9): mudar o combinado é
encerrar a regra atual ("Vale até") e criar outra. O que já foi gerado não
muda, porque a linha de repasse COPIA as condições da regra.
"""
from datetime import date

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

MODOS = [("fixo", "Valor fixo por item"), ("percentual", "Percentual")]
BASES_PERCENTUAL = [("cobrado", "Valor cobrado (antes do voucher)"),
                    ("tabela", "Preço de tabela")]


class GzClinicaRepasseRegra(models.Model):
    _name = "gz.clinica.repasse.regra"
    _description = "Regra de repasse ao profissional"
    _order = "profissional_id, procedimento_id, vigencia_inicio desc, id desc"

    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True, index=True,
        help="Quem recebe o repasse por esta regra.")
    # Gravado: a regra global de empresa filtra por ele, e o profissional
    # (`hr.employee`) é sempre de uma empresa só.
    company_id = fields.Many2one(
        "res.company", string="Empresa",
        related="profissional_id.company_id", store=True, index=True,
        help="Empresa do profissional.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento",
        help="Procedimento a que a regra se aplica. Vazio = regra geral do "
             "profissional, para os procedimentos sem regra própria.")
    modo = fields.Selection(
        MODOS, string="Como calcular", required=True,
        help="Valor fixo por item (× quantidade) ou percentual sobre a base "
             "escolhida.")
    valor_fixo = fields.Monetary(
        string="Valor por item", currency_field="currency_id",
        help="Quanto o profissional recebe por item executado, no modo "
             "valor fixo.")
    percentual = fields.Float(
        string="Percentual", digits=(5, 2),
        help="De 0 a 100: a fatia da base que cabe ao profissional, no modo "
             "percentual.")
    base_percentual = fields.Selection(
        BASES_PERCENTUAL, string="Base do percentual", default="cobrado",
        help="Sobre o que o percentual incide: o valor cobrado do paciente "
             "antes do voucher, ou o preço de tabela × quantidade.")
    vigencia_inicio = fields.Date(
        string="Vale a partir de", required=True,
        default=fields.Date.context_today,
        help="Primeiro dia em que a regra vale (data local do atendimento).")
    vigencia_fim = fields.Date(
        string="Vale até",
        help="Último dia em que a regra vale. Vazio = sem prazo. Para mudar "
             "o combinado, encerre esta regra e crie outra a partir do dia "
             "seguinte: o histórico de por que o valor mudou fica.")
    active = fields.Boolean(
        string="Ativa", default=True,
        help="Regra arquivada não gera repasse novo; o que já foi gerado "
             "continua como estava.")
    observacao = fields.Char(
        string="Observação",
        help="Anotação livre sobre o combinado com o profissional.")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda",
        related="company_id.currency_id",
        help="Moeda do valor fixo: a da empresa do profissional.")

    # ------------------------------------------------------------------
    @api.depends("profissional_id", "procedimento_id", "modo", "valor_fixo",
                 "percentual", "base_percentual")
    def _compute_display_name(self):
        for rec in self:
            alvo = rec.procedimento_id.name or self.env._("Regra geral")
            if rec.modo == "percentual":
                valor = self.env._(
                    "%(pct)s%% sobre %(base)s",
                    pct=("%g" % rec.percentual),
                    base=dict(BASES_PERCENTUAL).get(
                        rec.base_percentual, "").lower())
            else:
                valor = self.env._(
                    "%(moeda)s %(valor).2f por item",
                    moeda=rec.currency_id.symbol or "",
                    valor=rec.valor_fixo or 0.0)
            rec.display_name = "%s — %s — %s" % (
                rec.profissional_id.name or "", alvo, valor)

    # ------------------------------------------------------------------
    @api.constrains("modo", "valor_fixo", "percentual", "vigencia_inicio",
                    "vigencia_fim")
    def _check_valores(self):
        for rec in self:
            if rec.modo == "percentual" and not (
                    0.0 <= (rec.percentual or 0.0) <= 100.0):
                raise ValidationError(self.env._(
                    "O percentual do repasse vai de 0 a 100 (regra de "
                    "%(prof)s).", prof=rec.profissional_id.name))
            if (rec.valor_fixo or 0.0) < 0.0:
                raise ValidationError(self.env._(
                    "O valor por item não pode ser negativo (regra de "
                    "%(prof)s). Desconto do profissional não é regra de "
                    "repasse.", prof=rec.profissional_id.name))
            if rec.vigencia_fim and rec.vigencia_fim < rec.vigencia_inicio:
                raise ValidationError(self.env._(
                    "A regra de %(prof)s termina antes de começar.",
                    prof=rec.profissional_id.name))

    @api.constrains("profissional_id", "procedimento_id", "vigencia_inicio",
                    "vigencia_fim", "active")
    def _check_sem_sobreposicao(self):
        """Duas regras valendo no mesmo dia para o mesmo item.

        O padrão de `convenio.py` (`_check_sem_sobreposicao`): com vigência,
        o que não pode é DUAS valendo ao mesmo tempo — o valor do repasse
        dependeria da ordem da busca. A regra geral (sem procedimento) é um
        item à parte: convive com as regras por procedimento, que vencem.

        A busca é `sudo` depois de montado o domínio: a regra de acesso de
        quem edita não pode esconder a regra que colide.
        """
        Regra = self.sudo()
        for rec in self:
            if not rec.active:
                continue
            outras = Regra.search([
                ("id", "!=", rec.id),
                ("profissional_id", "=", rec.profissional_id.id),
                ("procedimento_id", "=", rec.procedimento_id.id),
                ("active", "=", True),
            ])
            for outra in outras:
                if rec._gz_periodos_colidem(outra):
                    raise ValidationError(self.env._(
                        "Já existe regra de repasse vigente para %(prof)s em "
                        "%(alvo)s no mesmo período (a partir de %(ini)s). "
                        "Encerre a anterior (\"Vale até\") antes de criar a "
                        "nova — assim o histórico do combinado fica "
                        "preservado.",
                        prof=rec.profissional_id.name,
                        alvo=rec.procedimento_id.name
                        or self.env._("regra geral"),
                        ini=outra.vigencia_inicio))

    def _gz_periodos_colidem(self, outra):
        """Dois intervalos fechados se cruzam? Fim vazio = para sempre."""
        self.ensure_one()
        a_ini = self.vigencia_inicio or date.min
        a_fim = self.vigencia_fim or date.max
        b_ini = outra.vigencia_inicio or date.min
        b_fim = outra.vigencia_fim or date.max
        return a_ini <= b_fim and b_ini <= a_fim

    # ------------------------------------------------------------------
    @api.model
    def _gz_regra_para(self, profissional, procedimento, data):
        """A regra que vale para o item, ou vazio (contrato §3.4).

        Precedência: a do procedimento > a geral do profissional > nada.
        A data é a local da EXECUÇÃO: mudar o combinado no dia 15 vale para
        o que foi executado a partir do dia 15.

        Respeita o ambiente de quem chama: o gerador chama com `sudo`, já
        com profissional, procedimento e data fixados.
        """
        if not profissional or not data:
            return self.browse()
        base = [
            ("profissional_id", "=", profissional.id),
            ("active", "=", True),
            ("vigencia_inicio", "<=", data),
            "|", ("vigencia_fim", "=", False), ("vigencia_fim", ">=", data),
        ]
        ordem = "vigencia_inicio desc, id desc"
        if procedimento:
            regra = self.search(
                base + [("procedimento_id", "=", procedimento.id)],
                order=ordem, limit=1)
            if regra:
                return regra
        return self.search(base + [("procedimento_id", "=", False)],
                           order=ordem, limit=1)

    def _gz_vals_copia(self, destino):
        """Os valores desta regra para outro profissional."""
        self.ensure_one()
        return {
            "profissional_id": destino.id,
            "procedimento_id": self.procedimento_id.id,
            "modo": self.modo,
            "valor_fixo": self.valor_fixo,
            "percentual": self.percentual,
            "base_percentual": self.base_percentual,
            "vigencia_inicio": self.vigencia_inicio,
            "vigencia_fim": self.vigencia_fim,
            "observacao": self.observacao,
        }


class GzClinicaRepasseCopiarWizard(models.TransientModel):
    """Copiar as regras ATIVAS de um profissional para outro.

    O caso real: o dentista novo entra com o mesmo combinado de um colega.
    Copiar e ajustar o que difere é mais seguro que redigitar dez regras.
    """

    _name = "gz.clinica.repasse.copiar.wizard"
    _description = "Copiar regras de repasse entre profissionais"

    origem_id = fields.Many2one(
        "hr.employee", string="Copiar de", required=True,
        domain="[('is_profissional_saude', '=', True)]",
        help="Profissional cujas regras ATIVAS serão copiadas.")
    destino_id = fields.Many2one(
        "hr.employee", string="Para", required=True,
        domain="[('is_profissional_saude', '=', True)]",
        help="Profissional que recebe a cópia das regras. Uma regra que "
             "colida com outra já cadastrada para ele é recusada.")
    quantidade = fields.Integer(
        string="Regras a copiar", compute="_compute_quantidade",
        help="Quantas regras ativas o profissional de origem tem.")

    @api.depends("origem_id")
    def _compute_quantidade(self):
        for rec in self:
            rec.quantidade = len(rec.origem_id.gz_repasse_regra_ids)

    def action_copiar(self):
        self.ensure_one()
        if self.origem_id == self.destino_id:
            raise UserError(self.env._(
                "Origem e destino são o mesmo profissional."))
        # One2many com `active_test`: só as regras ativas.
        regras = self.origem_id.gz_repasse_regra_ids
        if not regras:
            raise UserError(self.env._(
                "%(prof)s não tem regra de repasse ativa para copiar.",
                prof=self.origem_id.name))
        novas = self.env["gz.clinica.repasse.regra"].create(
            [regra._gz_vals_copia(self.destino_id) for regra in regras])
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Regras de repasse"),
            "res_model": "gz.clinica.repasse.regra",
            "view_mode": "list,form",
            "domain": [("id", "in", novas.ids)],
            "target": "current",
        }
