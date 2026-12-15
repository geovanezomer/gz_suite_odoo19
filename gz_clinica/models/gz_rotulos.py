# -*- coding: utf-8 -*-
"""Nome de exibição dos modelos sem campo `name` (26/09/2026).

Sem isto o Odoo mostrava o nome TÉCNICO ("modelo,id") em todo campo
que apontava para o registro, no breadcrumb e no chatter.
"""
from odoo import api, models

from odoo.addons.gz_base.rotulo import gz_rotulo


class GzRotuloGzClinicaPacienteConvenio(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.depends("numero_identificacao", "convenio_id", "paciente_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["numero_identificacao", "convenio_id", "paciente_id"])


class GzRotuloGzClinicaTriagem(models.Model):
    _inherit = "gz.clinica.triagem"

    @api.depends("paciente_id", "data_hora")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id", "data_hora"])


class GzRotuloGzClinicaEstiloVida(models.Model):
    _inherit = "gz.clinica.estilo.vida"

    @api.depends("paciente_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id"], prefixo="Estilo de vida")


class GzRotuloGzClinicaSocioeconomico(models.Model):
    _inherit = "gz.clinica.socioeconomico"

    @api.depends("paciente_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id"], prefixo="Pesquisa")


class GzRotuloGzClinicaComunicadoDestinatario(models.Model):
    _inherit = "gz.clinica.comunicado.destinatario"

    @api.depends("paciente_id", "comunicado_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id", "comunicado_id"])


class GzRotuloGzClinicaConsultaReabertura(models.Model):
    _inherit = "gz.clinica.consulta.reabertura"

    @api.depends("consulta_id", "user_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["consulta_id", "user_id"], prefixo="Reabertura")


class GzRotuloGzClinicaConsultaVersao(models.Model):
    _inherit = "gz.clinica.consulta.versao"

    @api.depends("consulta_id", "user_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["consulta_id", "user_id"], prefixo="Versão")


class GzRotuloGzClinicaConvenioCoparticipacao(models.Model):
    _inherit = "gz.clinica.convenio.coparticipacao"

    @api.depends("procedimento_id", "convenio_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["procedimento_id", "convenio_id"])


class GzRotuloGzClinicaDocumentoRevisao(models.Model):
    _inherit = "gz.clinica.documento.revisao"

    @api.depends("codigo", "versao", "revisado_em")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["codigo", ('versao', 'v%s'), "revisado_em"])


class GzRotuloGzClinicaExameItem(models.Model):
    _inherit = "gz.clinica.exame.item"

    @api.depends("catalogo_id", "descricao", "paciente_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["catalogo_id", "descricao", "paciente_id"])


class GzRotuloGzClinicaFila(models.Model):
    _inherit = "gz.clinica.fila"

    @api.depends("paciente_id", "etapa")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id", "etapa"])


class GzRotuloGzClinicaFrequencia(models.Model):
    _inherit = "gz.clinica.frequencia"

    @api.depends("profissional_id", "data")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["profissional_id", "data"])


class GzRotuloGzClinicaOdontograma(models.Model):
    _inherit = "gz.clinica.odontograma"

    @api.depends("paciente_id", "data")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["paciente_id", "data"], prefixo="Odontograma")


class GzRotuloGzClinicaPacienteDoenca(models.Model):
    _inherit = "gz.clinica.paciente.doenca"

    @api.depends("cid_id", "nome_doenca")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["cid_id", "nome_doenca"])


class GzRotuloGzClinicaPacienteVacina(models.Model):
    _inherit = "gz.clinica.paciente.vacina"

    @api.depends("nome_vacina", "dose", "data_aplicacao")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["nome_vacina", "dose", "data_aplicacao"])


class GzRotuloGzClinicaPlanoPrazo(models.Model):
    _inherit = "gz.clinica.plano.prazo"

    @api.depends("descricao", "dias", "plano_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["descricao", ('dias', '%s dias'), "plano_id"])


class GzRotuloGzClinicaPlanoTratamentoLinha(models.Model):
    _inherit = "gz.clinica.plano.tratamento.linha"

    @api.depends("procedimento_id", "descricao", "dente_numero")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["procedimento_id", "descricao", ('dente_numero', 'dente %s')])


class GzRotuloGzClinicaPrescricaoItem(models.Model):
    _inherit = "gz.clinica.prescricao.item"

    @api.depends("medicamento", "dosagem")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["medicamento", "dosagem"])


class GzRotuloGzClinicaPrescricaoTemplateItem(models.Model):
    _inherit = "gz.clinica.prescricao.template.item"

    @api.depends("medicamento", "dosagem")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["medicamento", "dosagem"])


class GzRotuloGzClinicaProfissionalDisponibilidade(models.Model):
    _inherit = "gz.clinica.profissional.disponibilidade"

    @api.depends("profissional_id", "dia_semana", "hora_inicio", "hora_fim")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["profissional_id", "dia_semana", ('hora_inicio', 'hora'), ('hora_fim', 'hora')])


class GzRotuloGzClinicaReajuste(models.Model):
    _inherit = "gz.clinica.reajuste"

    @api.depends("convenio_id", "vigencia")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["convenio_id", "vigencia"], prefixo="Reajuste")


class GzRotuloGzClinicaVinculoEvento(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    @api.depends("tipo", "paciente_id", "data")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["tipo", "paciente_id", "data"])
