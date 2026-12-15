# -*- coding: utf-8 -*-
"""Operação diária da recepção — fechamento da agenda e tipo de receita.

Lacunas da auditoria de processo de 23/09/2026, todas no "fim do
dia" — onde clínica pequena perde dinheiro ou fica exposta sem perceber.

FECHAMENTO DA AGENDA
====================
Ninguém marcava falta: a consulta cujo horário passou ficava "agendada"
para sempre. A agenda acumulava pendência falsa, o absenteísmo saía
errado e o LIMITE DE FALTAS do plano nunca disparava. A rotina usa a
MESMA ação da recepção (`action_marcar_falta`), com a mesma validação de
estado — não uma escrita direta.

Upgrade clínico (12/10/2026): esta passou a ser a ÚNICA rotina de falta
(o cron diário de 24 h saiu). Vencida a tolerância, cada consulta ainda
agendada tem um de três destinos:

* profissional ausente no horário → cancelada pela clínica
  (`profissional_ausente`), nunca falta do paciente;
* paciente avisou que não vem (`gz_confirmada = 'desmarcou'`) →
  cancelada pelo paciente (`paciente_desmarcou`): falta é quem não avisa;
* os demais → falta, marcada como automática.

Os dois cancelamentos passam por `gz_cancelar`, a porta única.

O fechamento de caixa que também morava aqui saiu no upgrade clínico de
12/10/2026: o caixa do dia é o do módulo de caixa das unidades.

TIPO DE RECEITA
===============
Imprimir de novo sempre gerou outra via. O que faltava era a FORMA que a
norma exige: antimicrobiano (RDC 471/2021) e controle especial (Portaria
344/98) saem com as duas vias identificadas, e o controle especial com os
campos de comprador e fornecedor que a farmácia preenche.
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from .gz_marcas import MARCA

_logger = logging.getLogger(__name__)

#: Canal da resposta à confirmação (CONFIRMACAO_CANAL) → canal do
#: cancelamento (CANAIS). "presencial" é o balcão.
CANAL_DA_CONFIRMACAO = {
    "whatsapp": "whatsapp", "portal": "portal", "app": "app",
    "telefone": "telefone", "presencial": "recepcao",
    "assistente": "assistente",
}


# ══════════════════════════════════════════════════════════════════════
# Fechamento da agenda
# ══════════════════════════════════════════════════════════════════════
class ResCompanyOperacao(models.Model):
    _inherit = "res.company"

    gz_falta_automatica = fields.Boolean(
        string="Marcar falta automaticamente", default=True,
        help="Consulta ainda agendada, sem check-in, passada a tolerância "
             "depois do horário marcado, vira falta — com nota no "
             "histórico. Quem avisou que não vem vira cancelamento pelo "
             "paciente, e profissional ausente vira cancelamento pela "
             "clínica. Desligado, a recepção marca à mão.")
    gz_falta_tolerancia_horas = fields.Integer(
        string="Tolerância para falta (horas)", default=2,
        help="Horas depois do horário marcado até a consulta sem check-in "
             "virar falta.")


class ResConfigSettingsOperacao(models.TransientModel):
    _inherit = "res.config.settings"

    gz_falta_automatica = fields.Boolean(
        related="company_id.gz_falta_automatica", readonly=False)
    gz_falta_tolerancia_horas = fields.Integer(
        related="company_id.gz_falta_tolerancia_horas", readonly=False)


class ConsultaFechamentoAgenda(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_falta_automatica = fields.Boolean(
        readonly=True, copy=False,
        help="A falta foi marcada pela rotina, não pela recepção. Se depois "
             "for registrada ausência do profissional nesse horário, a "
             "falta é revertida para cancelamento pela clínica.")

    def _gz_cancelar_pela_clinica(self, motivo):
        """Profissional ausente: a consulta é CANCELADA PELA CLÍNICA.

        Nunca falta do paciente — falta pesa no limite do plano, suspende
        o agendamento pelo portal e dispara a mensagem de falta. Punir o
        paciente pela ausência do dentista seria o pior efeito possível
        da rotina automática.

        :param motivo: texto do detalhe ("Dra. X ausente").
        """
        for consulta in self:
            # A máquina de estados não aceita falta → cancelada direto; o
            # caminho passa por "agendada". A consulta está no PASSADO
            # porque o tempo passou — a situação que a válvula
            # `gz_recompute_interno` da regra de data passada prevê.
            consulta = consulta.with_context(gz_recompute_interno=MARCA)
            if consulta.estado == "falta":
                consulta._gz_mudar_estado("agendada")
            consulta.gz_cancelar("profissional_ausente", observacao=motivo,
                                 quem="profissional")
            if consulta.estado == "cancelada":
                consulta.sudo().gz_falta_automatica = False

    def _gz_cancelar_desmarcou(self):
        """Paciente avisou que não vem e o horário passou: cancelada pelo
        paciente, não falta.

        A antecedência é a do AVISO (`gz_confirmada_em`), não a da rodada
        da rotina: o que o indicador mede é com quanto tempo a clínica
        soube — e podia ter oferecido a vaga.
        """
        self.ensure_one()
        canal = CANAL_DA_CONFIRMACAO.get(self.gz_confirmada_canal, False)
        self.gz_cancelar(
            "paciente_desmarcou", canal=canal, quem="paciente",
            observacao=self.env._(
                "Avisou que não vem; cancelada pela rotina depois do horário."))
        if self.estado == "cancelada" and self.gz_confirmada_em:
            self.sudo().gz_cancelamento_antecedencia_h = round(
                (self.data_hora - self.gz_confirmada_em).total_seconds()
                / 3600.0, 2)

    def _gz_fechar_vencida(self, empresa, ausencias):
        """Destino da consulta agendada que passou da tolerância.

        :param ausencias: `gz.clinica.profissional.ausencia` (sudo), para
            conferir se o profissional estava ausente no horário.
        """
        self.ensure_one()
        if ausencias.conflita_com(self.profissional_id, self.data_hora,
                                 self.data_hora_fim or self.data_hora):
            # O profissional não veio: não é o paciente quem faltou.
            self._gz_cancelar_pela_clinica(self.env._(
                "%s ausente") % self.profissional_id.name)
        elif self.gz_confirmada == "desmarcou":
            self._gz_cancelar_desmarcou()
        else:
            self.action_marcar_falta()
            self.gz_falta_automatica = True
            self.message_post(body=Markup(
                "📵 Falta registrada <b>automaticamente</b>: sem check-in "
                "até {} hora(s) depois do horário.").format(
                    empresa.gz_falta_tolerancia_horas),
                subtype_xmlid="mail.mt_note")

    @api.model
    def _cron_gz_marcar_faltas(self, limite=500):
        """Rotina ÚNICA de falta: filiais com a opção ligada, por empresa,
        com teto e savepoint por consulta.

        :returns: quantas consultas foram fechadas (falta ou cancelamento).
        """
        agora = fields.Datetime.now()
        feitas = 0
        ausencias = self.env["gz.clinica.profissional.ausencia"].sudo()
        for empresa in self.env["res.company"].sudo().search(
                [("gz_falta_automatica", "=", True)], limit=50):
            if feitas >= limite:
                break
            corte = agora - timedelta(
                hours=max(empresa.gz_falta_tolerancia_horas, 0))
            consultas = self.sudo().search([
                ("company_id", "=", empresa.id),
                ("estado", "=", "agendada"),
                ("data_hora", "<", corte),
            ], limit=limite - feitas, order="data_hora asc")
            for consulta in consultas:
                try:
                    with self.env.cr.savepoint():
                        consulta._gz_fechar_vencida(empresa, ausencias)
                    feitas += 1
                except Exception:  # noqa: BLE001 — uma não derruba as demais
                    _logger.exception("Falta automática falhou na consulta "
                                      "%s", consulta.id)
        return feitas


# ══════════════════════════════════════════════════════════════════════
# Tipo de receita
# ══════════════════════════════════════════════════════════════════════
class PrescricaoTipo(models.Model):
    _inherit = "gz.clinica.prescricao"

    tipo_receita = fields.Selection([
        ("comum", "Comum"),
        ("antimicrobiano", "Antimicrobiano (2 vias)"),
        ("controle_especial", "Controle especial (2 vias)"),
    ], string="Tipo de receita", default="comum", required=True,
        help="Antimicrobiano (RDC 471/2021) e controle especial (Portaria "
             "344/98) saem com as duas vias identificadas; o controle "
             "especial traz os campos de comprador e fornecedor que a "
             "farmácia preenche. Pode imprimir quantas vezes quiser.")

    def _gz_vias_receita(self):
        """Rótulo de cada via impressa. Comum: uma, sem rótulo."""
        self.ensure_one()
        if self.tipo_receita == "comum":
            return [False]
        return [_("1ª via — retenção da farmácia"), _("2ª via — paciente")]
