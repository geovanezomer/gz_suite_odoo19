# -*- coding: utf-8 -*-
from odoo import api, fields, models


class FilaAtendimento(models.Model):
    _name = "gz.clinica.fila"
    _description = "Fila de Atendimento"
    _order = "hora_entrada_fila asc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True, ondelete="cascade", help="Consulta que está na fila.")
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente", store=True
    )
    profissional_id = fields.Many2one(
        related="consulta_id.profissional_id", string="Profissional", store=True
    )
    consultorio_id = fields.Many2one(
        related="consulta_id.consultorio_id", string="Consultório", store=True
    )
    company_id = fields.Many2one(
        related="consulta_id.company_id", string="Filial",
        store=True, readonly=True,
    )

    # Distingue se essa entrada na fila é pra chamada de TRIAGEM
    # (enfermagem) ou de ATENDIMENTO (médico/dentista) — o paciente
    # passa pela fila duas vezes, uma pra cada etapa.
    # `index=True` em etapa e estado.
    #
    # A fila recebe uma linha por paciente por etapa — o paciente passa
    # duas vezes — e é consultada o dia todo: o painel de chamada, o
    # wizard de chamar o próximo, e cada mudança de estado da consulta.
    # Todos filtram por `estado` e a maioria por `etapa`.
    #
    # A tabela também não é limpa: fila de ontem continua lá. Em um ano
    # de operação com cinco unidades são dezenas de milhares de linhas
    # para uma consulta que precisa responder em tempo de recepção.
    etapa = fields.Selection(
        [("triagem", "Triagem"), ("atendimento", "Atendimento")],
        string="Etapa",
        required=True,
        default="triagem",
        index=True, help="Triagem ou atendimento — a mesma consulta passa pelas duas filas.")

    hora_entrada_fila = fields.Datetime("Entrada na Fila", default=fields.Datetime.now, help="Quando entrou nesta fila. Base do tempo de espera.")
    hora_chamada = fields.Datetime("Chamado em", help="Quando foi chamado.")

    # ESTADO DERIVADO — não é mais sincronizado manualmente.
    # A fonte única de verdade é consulta.estado; aqui apenas
    # traduzimos pro vocabulário da fila conforme a etapa.
    # Isso elimina a possibilidade de divergência entre os dois
    # modelos (achado A3 da auditoria).
    estado = fields.Selection(
        [
            ("aguardando", "Aguardando"),
            ("chamado", "Chamado"),
            ("em_atendimento", "Em Atendimento"),
            ("atendido", "Atendido"),
        ],
        string="Status",
        compute="_compute_estado",
        store=True,
        # `store=True` cria coluna de verdade, então o índice funciona.
        # Campo computado SEM store não pode ser indexado: não existe
        # coluna, e o Odoo resolveria o filtro em Python.
        index=True, help="Situação na fila, derivada da etapa da consulta.")

    @api.depends("consulta_id.estado", "etapa", "hora_chamada")
    def _compute_estado(self):
        for rec in self:
            ce = rec.consulta_id.estado
            if rec.etapa == "triagem":
                if ce in ("sala_espera", "aguardando_triagem"):
                    rec.estado = "chamado" if rec.hora_chamada else "aguardando"
                elif ce == "em_triagem":
                    rec.estado = "em_atendimento"
                else:
                    rec.estado = "atendido"
            else:  # etapa == atendimento
                if ce == "aguardando_medico":
                    rec.estado = "chamado" if rec.hora_chamada else "aguardando"
                elif ce == "em_atendimento":
                    rec.estado = "em_atendimento"
                else:
                    rec.estado = "atendido"

    def action_chamar(self):
        """Botão técnico da lista de fila — avança a consulta pelo
        método correspondente à etapa. O estado da FILA é derivado
        (computed), então não precisa ser escrito aqui."""
        for rec in self:
            rec.hora_chamada = fields.Datetime.now()
            if rec.etapa == "triagem":
                rec.consulta_id.action_iniciar_triagem()
            else:
                rec.consulta_id.action_chamar_paciente()
