# -*- coding: utf-8 -*-
"""Retorno por procedimento: "volta em N meses" (CLI-4, pacote 0811p, 12/11/2026; no 20,
`gz_clinica/models/recall.py`).

A profilaxia de seis meses e a revisão anual dependiam de alguém preencher "Retorno previsto para"
em cada consulta. Agora o PROCEDIMENTO diz em quantos meses o paciente volta, e finalizar o
atendimento preenche a data sozinho — "Contatos a fazer" (motivo "retorno") passa a trabalhar sem
ninguém lembrar. Nenhuma mensagem nova ao paciente.

* a data que o profissional escreveu vale: só se preenche o que está vazio;
* com mais de um procedimento com retorno, vale o menor prazo;
* meses de calendário, a partir do dia do atendimento no fuso da filial.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

#: Mais que isto é erro de digitação (10 anos).
RETORNO_MESES_MAXIMO = 120


class ProcedimentoRetorno(models.Model):
    _inherit = "gz.clinica.procedimento"

    gz_retorno_meses = fields.Integer(
        "Retorno em (meses)", default=0,
        help="Em quantos meses o paciente deve voltar depois deste procedimento (ex.: 6 para a "
             "limpeza). Ao finalizar o atendimento, o \"Retorno previsto para\" é preenchido "
             "sozinho (se o profissional não escreveu outra data). Zero: sem retorno automático.")

    @api.constrains("gz_retorno_meses")
    def _check_gz_retorno_meses(self):
        for procedimento in self:
            if not 0 <= procedimento.gz_retorno_meses <= RETORNO_MESES_MAXIMO:
                raise ValidationError(_(
                    "O retorno de \"%(nome)s\" precisa ficar entre 0 e %(maximo)s meses. Use 0 "
                    "para não prever retorno.") % {"nome": procedimento.name or "",
                                                   "maximo": RETORNO_MESES_MAXIMO})


class ConsultaRetornoPorProcedimento(models.Model):
    _inherit = "gz.clinica.consulta"

    def write(self, vals):
        resultado = super().write(vals)
        if vals.get("estado") == "finalizada":
            self._gz_prever_retorno()
        return resultado

    @api.model_create_multi
    def create(self, vals_list):
        consultas = super().create(vals_list)
        # registro retroativo: a consulta pode nascer finalizada
        consultas.filtered(lambda c: c.estado == "finalizada")._gz_prever_retorno()
        return consultas

    def _gz_prever_retorno(self):
        """Preenche "Retorno previsto para" das finalizadas sem data, pelo menor prazo entre os
        procedimentos executados. Os dois campos são de depois do atendimento
        (`CAMPOS_POS_ATENDIMENTO`): a consulta finalizada aceita."""
        for consulta in self.sudo().filtered(
                lambda c: c.estado == "finalizada" and not c.gz_retorno_previsto):
            procedimentos = consulta.procedimento_ids.procedimento_id.filtered(
                lambda p: p.gz_retorno_meses > 0)
            if not procedimentos:
                continue
            escolhido = procedimentos.sorted("gz_retorno_meses")[:1]
            dia = consulta._gz_data_local() if consulta.data_hora \
                else consulta.company_id._gz_hoje()
            valores = {"gz_retorno_previsto": dia + relativedelta(
                months=escolhido.gz_retorno_meses)}
            if not consulta.gz_retorno_motivo:
                valores["gz_retorno_motivo"] = escolhido.name
            consulta.write(valores)
