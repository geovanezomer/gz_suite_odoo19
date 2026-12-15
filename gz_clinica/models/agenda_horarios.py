# -*- coding: utf-8 -*-
"""Horários livres do profissional para a extensão e o MCP — ADAPTADOR.

Até o upgrade clínico (T1a, 12/10/2026) este método tinha cálculo próprio:
ignorava feriado, sala e limpeza, fatiava pela duração em vez do passo da
grade e usava o fuso do usuário. A extensão da recepção e o assistente
ofereciam horários que o portal não oferecia — e que o salvamento recusava.

Agora é uma camada fina sobre a grade única
(`gz.clinica.consulta.gz_horarios_disponiveis`), mantendo o formato que a
extensão (`gz_clinica_recepcao/controllers/api.py`) e o MCP
(`gz_mcp_clinica/models/mcp_agenda.py`) já leem.
"""
from odoo import _, api, models


class HrEmployeeHorariosLivres(models.Model):
    _inherit = "hr.employee"

    @api.private
    def gz_horarios_livres(self, dia, duracao_minutos=30, tz_nome=None):
        """{'slots': [{'data_hora': 'AAAA-MM-DDTHH:MM:SS' (UTC),
        'label': 'HH:MM' (local da filial)}], 'motivo': str}.

        `tz_nome` fica IGNORADO (mantido na assinatura para os chamadores
        atuais): o fuso é sempre o da empresa do profissional. `motivo` vem
        vazio quando há horário; sem horário, explica (dia fechado,
        ausência, dia sem agenda) ou diz que a agenda está cheia.

        `sudo()` na grade pelo mesmo motivo de lá: a vaga depende de toda a
        agenda, e a resposta não traz dado de paciente.
        """
        self.ensure_one()
        Consulta = self.env["gz.clinica.consulta"].sudo()
        vagas = Consulta.gz_horarios_disponiveis(
            self.id, dia, duracao_minutos=max(5, int(duracao_minutos or 30)))
        slots = [{"data_hora": vaga["inicio"].replace(" ", "T"),
                  "label": vaga["hora_local"]} for vaga in vagas]
        motivo = ""
        if not slots:
            motivo = Consulta._gz_motivo_sem_vaga(self, dia) or _(
                "Nenhum horário livre nesta data para %s.") % self.sudo().name
        return {"slots": slots, "motivo": motivo}
