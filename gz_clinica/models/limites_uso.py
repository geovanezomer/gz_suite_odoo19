# -*- coding: utf-8 -*-
"""Limites de uso do plano — teto de incluídos, agenda e faltas (22/09/2026).

Todos vêm do plano CONGELADO na família (`vinculo.plano_id`) e todos são
configuráveis: zero desliga.

Onde cada um age, e por quê
===========================
**Teto de incluídos** — na fonte única de preço (`gz_preco_para`). Acima
do teto o procedimento sai pelo preço particular: a pessoa é atendida, o
que muda é o preço. É o mesmo mecanismo do prazo para uso do desconto, e
reduz a promessa de entrega da modalidade "incluso" — a que está sob
escrutínio jurídico (ver gz-clinica-dev, fronteira jurídica).

**Consultas futuras e faltas** — só no AUTOATENDIMENTO (portal e app). A
recepção fala com o paciente, conhece o caso e pode marcar além; o que o
sistema faz para ela é mostrar o aviso no cadastro. No autoatendimento
não há ninguém para julgar, então a regra recusa com a explicação.
"""
from datetime import datetime, time

import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _mes(data, fuso):
    """(início, fim) do mês civil LOCAL da data, em UTC ingênuo.

    `data_hora` da consulta é gravado em UTC. Comparar com a meia-noite
    "ingênua" do dia 1 punha a consulta das 22h30 do último dia do mês
    (01h30 UTC do dia 1) no teto do mês SEGUINTE (T4, 12/10/2026).
    """
    primeiro = data.replace(day=1)

    def utc(dia):
        local = fuso.localize(datetime.combine(dia, time.min))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    return utc(primeiro), utc(primeiro + relativedelta(months=1))


class ConsultaLimitesUso(models.Model):
    _inherit = "gz.clinica.consulta"

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        # `share`: usuário do portal e o usuário público das APIs (que
        # operam como público com sudo). A recepção é interna.
        if self.env.user.share:
            for consulta in registros:
                consulta._gz_conferir_limites_autoatendimento()
        return registros

    def _gz_conferir_limites_autoatendimento(self):
        """Recusa, com a explicação, o que o plano limita.

        Chamado DEPOIS de gravar: a recusa desfaz a marcação inteira.
        """
        self.ensure_one()
        paciente = self.paciente_id
        plano = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", paciente.id), ("ativo", "=", True),
            ("plano_id", "!=", False),
        ], limit=1).plano_id
        if not plano:
            return
        Consulta = self.sudo()
        if plano.faltas_max:
            desde = fields.Datetime.now() - relativedelta(
                days=plano.faltas_periodo_dias)
            faltas = Consulta.search_count([
                ("paciente_id", "=", paciente.id), ("estado", "=", "falta"),
                ("data_hora", ">=", desde)])
            if faltas >= plano.faltas_max:
                raise UserError(_(
                    "O agendamento pelo portal está suspenso: %(n)s falta(s) "
                    "nos últimos %(d)s dias. Fale com a recepção para marcar."
                ) % {"n": faltas, "d": plano.faltas_periodo_dias})
        if plano.consultas_futuras_max:
            futuras = Consulta.search_count([
                ("paciente_id", "=", paciente.id), ("estado", "=", "agendada"),
                ("data_hora", ">=", fields.Datetime.now())])
            if futuras > plano.consultas_futuras_max:
                raise UserError(_(
                    "Você já tem %(n)s consulta(s) marcada(s), o limite do "
                    "seu plano. Conclua ou cancele uma antes de marcar outra."
                ) % {"n": plano.consultas_futuras_max})


class ConvenioPrecoComTeto(models.Model):
    """Teto de incluídos na FONTE ÚNICA de preço."""

    _inherit = "gz.clinica.convenio.coparticipacao"

    @api.private
    @api.model
    def gz_preco_para(self, paciente, procedimento, data=None, vinculo=None):
        resultado = super().gz_preco_para(
            paciente, procedimento, data, vinculo=vinculo)
        if resultado.get("tipo") != "incluido" or not paciente:
            return resultado
        data = fields.Date.to_date(data) or self._gz_hoje_local()
        # O plano do MESMO vínculo que deu a regra (T4): antes, uma busca
        # própria com `limit=1` podia ler o plano de outra carteirinha.
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().browse(
            resultado.get("vinculo_id"))
        plano = vinculo.plano_id
        if not plano or not plano.teto_incluidos_mes:
            return resultado
        if plano.teto_procedimento_ids and \
                procedimento not in plano.teto_procedimento_ids:
            return resultado
        usados = self.env["gz.clinica.paciente.convenio"]._gz_incluidos_no_mes(
            paciente, plano, data)
        if usados >= plano.teto_incluidos_mes:
            particular = resultado["valor_particular"]
            resultado.update({
                "tipo": "particular", "valor_associado": particular,
                "valor_beneficio": 0.0, "regra_id": False,
                "texto": _("Teto de %s incluído(s) no mês atingido — "
                           "preço particular") % plano.teto_incluidos_mes,
            })
        return resultado


class PacienteConvenioLimites(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model
    def _gz_incluidos_no_mes(self, paciente, plano, data):
        """Quantos incluídos que contam no teto a pessoa já usou no mês.

        Mês LOCAL (fuso da filial ativa). Conta a linha lançada na
        finalização (D6): a consulta incluída é o uso mais comum do teto.
        """
        inicio, fim = _mes(data, self.env.company._gz_fuso())
        dominio = [
            ("consulta_id.paciente_id", "=", paciente.id),
            ("consulta_id.data_hora", ">=", inicio),
            ("consulta_id.data_hora", "<", fim),
            ("consulta_id.estado", "!=", "cancelada"),
            ("tipo_valor", "=", "incluido"),
        ]
        if plano.teto_procedimento_ids:
            dominio.append(("procedimento_id", "in",
                            plano.teto_procedimento_ids.ids))
        linhas = self.env["gz.clinica.consulta.procedimento"].sudo().search(
            dominio)
        return int(sum(linhas.mapped("quantidade")))
