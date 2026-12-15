# -*- coding: utf-8 -*-
"""Check-in pelo portal, com janela de horário.

**Decidido em 30/08/2026: apenas horário, sem cerca geográfica.**

O totem resolve a presença por estar fisicamente na clínica. O portal
não tem esse âncora, e sem regra alguém faria check-in de casa às 6h da
manhã — a fila da recepção mostraria um paciente que não está lá, e a
recepcionista chamaria alguém que não veio.

**Por que horário e não geolocalização.** Cerca geográfica exige
permissão de localização no navegador, falha em prédio com sinal ruim,
e o associado que estacionou a duas quadras seria recusado sem
entender. A janela de horário não pede permissão nenhuma e resolve o
mesmo problema: quem faz check-in trinta minutos antes está a caminho.

A janela é configurável porque a distância que os associados percorrem
varia entre as unidades.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_portal_checkin_ativo = fields.Boolean(
        string="Check-in pelo portal", default=True,
        help="Permite ao associado avisar que chegou, pelo celular. "
             "É a função que mais tira fila do balcão.")
    gz_portal_checkin_antes_min = fields.Integer(
        string="Check-in a partir de (min antes)", default=30,
        help="Quantos minutos antes do horário marcado o associado "
             "pode avisar que chegou. Trinta cobre quem já está a "
             "caminho sem permitir check-in de casa na véspera.")
    gz_portal_checkin_depois_min = fields.Integer(
        string="Check-in até (min depois)", default=60,
        help="Até quando aceitar o check-in de quem atrasou. Passado "
             "isso, a recepção precisa avaliar se ainda dá para "
             "atender — e essa decisão é dela, não do sistema.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_portal_checkin_ativo = fields.Boolean(
        related="company_id.gz_portal_checkin_ativo", readonly=False)
    gz_portal_checkin_antes_min = fields.Integer(
        related="company_id.gz_portal_checkin_antes_min", readonly=False)
    gz_portal_checkin_depois_min = fields.Integer(
        related="company_id.gz_portal_checkin_depois_min", readonly=False)


class GzClinicaConsulta(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_portal_pode_checkin = fields.Boolean(
        string="Pode fazer check-in", compute="_compute_gz_pode_checkin",
        help="Se o botão aparece no portal agora.")
    gz_portal_checkin_motivo = fields.Char(
        string="Por que não", compute="_compute_gz_pode_checkin",
        help="O que dizer ao associado quando o botão não aparece — "
             "botão ausente sem explicação faz ele ligar.")

    @api.depends("estado", "data_hora", "company_id")
    def _compute_gz_pode_checkin(self):
        agora = fields.Datetime.now()
        for rec in self:
            rec.gz_portal_pode_checkin = False
            rec.gz_portal_checkin_motivo = False
            empresa = rec.company_id or self.env.company

            if not empresa.gz_portal_checkin_ativo:
                continue
            if rec.estado != "agendada":
                # Silêncio de propósito: consulta já em sala de espera
                # ou finalizada não precisa de explicação — o associado
                # sabe que já passou pela recepção.
                continue
            if not rec.data_hora:
                continue

            minutos = (rec.data_hora - agora).total_seconds() / 60.0
            antes = empresa.gz_portal_checkin_antes_min or 30
            depois = empresa.gz_portal_checkin_depois_min or 60

            if minutos > antes:
                rec.gz_portal_checkin_motivo = _(
                    "O check-in abre %s minutos antes do horário "
                    "marcado."
                ) % antes
            elif minutos < -depois:
                rec.gz_portal_checkin_motivo = _(
                    "Passou do horário para o check-in pelo celular. "
                    "Fale com a recepção.")
            else:
                rec.gz_portal_pode_checkin = True

    @api.private
    def gz_portal_fazer_checkin(self):
        """Check-in a pedido do associado.

        **Reusa `action_fazer_checkin`**, que já valida o benefício e
        respeita o bloqueio configurável. Escrever um caminho próprio
        aqui faria o portal ter regras diferentes das da recepção — e a
        divergência apareceria como o associado entrando na fila com
        carteirinha vencida.

        `sudo()` DEPOIS da validação de janela: o portal roda como
        usuário público, e a mudança de estado precisa de privilégio.
        Validar antes é o que impede o `sudo()` de virar buraco.
        """
        self.ensure_one()
        if not self.gz_portal_pode_checkin:
            raise UserError(
                self.gz_portal_checkin_motivo
                or _("Não é possível fazer check-in agora."))
        self.sudo().action_fazer_checkin(
            observacao=_("Check-in pelo portal"))
        _logger.info(
            "GZ portal: check-in de %s na consulta %s.",
            self.paciente_id.display_name, self.name)
        return True
