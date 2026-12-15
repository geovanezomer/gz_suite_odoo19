# -*- coding: utf-8 -*-
"""Controle de frequência do profissional — CÓDIGO NÃO CARREGADO.

Este arquivo NÃO é importado em ``models/__init__.py``, e
``views/frequencia_views.xml`` não consta do manifest. O modelo
``gz.clinica.frequencia`` não existe na base.

Registrado aqui porque a ausência já custou uma falha de carga: na
auditoria de 08/08/2026 identifiquei "modelo com views e sem ACL" e
acrescentei a permissão. O resultado foi
``No matching record found for external id 'model_gz_clinica_frequencia'``
— a ACL referenciava um modelo que o Odoo nunca criou.

**Antes de criar ACL, view ou regra para este modelo, ative-o:** importar
em ``models/__init__.py`` e declarar a view no manifest. Ativar exige
decidir se o controle de frequência entra no escopo, o que é decisão de
produto e não de código — por isso não foi feito.

É o mesmo padrão dos quatro arquivos órfãos encontrados no ``gz_addons``
na Fase 2 da revisão: código escrito, nunca ligado, e invisível porque não
gera erro nenhum enquanto ninguém o referencia.
"""
from odoo import api, fields, models


class Frequencia(models.Model):
    _name = "gz.clinica.frequencia"
    _description = "Controle de Frequência do Profissional"
    _order = "data desc"

    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True, help="Profissional do registro de frequência.")
    data = fields.Date("Data", default=fields.Date.today, required=True, help="Dia trabalhado.")
    hora_entrada = fields.Float("Hora de Entrada", help="Hora de chegada (ex.: 8,5 = 08:30).")
    hora_saida = fields.Float("Hora de Saída", help="Hora de saída.")
    horas_trabalhadas = fields.Float(
        "Horas Trabalhadas", compute="_compute_horas_trabalhadas", store=True, help="Saída menos entrada.")
    pacientes_atendidos = fields.Integer(
        "Pacientes Atendidos", compute="_compute_pacientes_atendidos", store=True, help="Atendimentos do profissional no dia.")
    observacoes = fields.Text("Observações", help="Observações do dia.")

    _profissional_data_uniq = models.Constraint(
        "unique(profissional_id, data)",
        "Já existe um registro de frequência para este profissional nesta data.",
    )

    @api.depends("hora_entrada", "hora_saida")
    def _compute_horas_trabalhadas(self):
        for rec in self:
            if rec.hora_saida and rec.hora_entrada and rec.hora_saida > rec.hora_entrada:
                rec.horas_trabalhadas = rec.hora_saida - rec.hora_entrada
            else:
                rec.horas_trabalhadas = 0.0

    @api.depends("profissional_id", "data")
    def _compute_pacientes_atendidos(self):
        """Atendimentos concluídos por profissional no dia.

        **Uma consulta agregada para o conjunto todo**, não uma por
        registro. A versão anterior fazia `search_count` dentro do laço:
        numa listagem de trinta dias de frequência eram trinta consultas
        ao banco para responder o que uma responde.

        Compute não-store roda a cada leitura — em listagem, a cada
        paginação. É onde o N+1 mais dói, porque o custo é invisível na
        tela e cresce com o histórico.
        """
        self.pacientes_atendidos = 0
        pendentes = self.filtered(lambda r: r.profissional_id and r.data)
        if not pendentes:
            return

        Consulta = self.env["gz.clinica.consulta"]
        inicio = min(
            fields.Datetime.to_datetime(r.data) for r in pendentes)
        fim = max(
            fields.Datetime.to_datetime(r.data) for r in pendentes
        ).replace(hour=23, minute=59, second=59)

        # Assinatura POSICIONAL, conferida no uso existente do
        # portfólio (`gz_financeiro_br/models/fluxo_projetado_report.py`
        # e `gz_mcp/models/mcp_orm.py`). Nomeada funciona na v19, mas
        # posicional é o que já roda aqui há versões.
        grupos = Consulta.sudo()._read_group(
            [("profissional_id", "in", pendentes.profissional_id.ids),
             ("estado", "=", "finalizada"),
             ("hora_finalizacao", ">=", inicio),
             ("hora_finalizacao", "<=", fim)],
            ["profissional_id", "hora_finalizacao:day"],
            ["__count"],
        )
        # Chave (profissional, dia) → contagem. O `_read_group` devolve
        # a data como objeto no v19; normalizamos para `date` porque é
        # com isso que o campo `data` do registro compara.
        contagem = {}
        for profissional, dia, quantos in grupos:
            chave_dia = dia.date() if hasattr(dia, "date") else dia
            contagem[(profissional.id, chave_dia)] = quantos

        for rec in pendentes:
            dia = rec.data
            if hasattr(dia, "date"):
                dia = dia.date()
            rec.pacientes_atendidos = contagem.get(
                (rec.profissional_id.id, dia), 0)
