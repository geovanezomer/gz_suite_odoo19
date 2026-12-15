# -*- coding: utf-8 -*-
"""As janelas do backend chamam o MOTOR DE FAMÍLIA (obra ARQ, F3; o primeiro canal migrado: as
janelas "o que vai acontecer" do backend — `05_desenho_motor.md` §3, linha "Backend").

O mixin das janelas: a prévia vem de `gz.clinica.familia.previa` (o mesmo dicionário do balcão, do
site e do MCP), e "Sim, prosseguir" chama `efetivar` com a VERSÃO que a pessoa viu e a CHAVE do
clique (D4): a família que mudou entre a janela e o "Sim" é recusada (`contrato_mudou`), o duplo
clique faz uma vez só e a família ocupada responde "tente de novo" (D1). A recusa vira a mensagem
da janela (`UserError`) com o texto do motor — nada é gravado.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

from ..models.familia_ator import Ator


class GzClinicaFamiliaJanela(models.AbstractModel):
    _name = "gz.clinica.familia.janela"
    _description = "Janela do backend que chama o motor de família"

    gz_versao = fields.Char(compute="_compute_gz_motor_chave", store=True, readonly=False)
    gz_chave = fields.Char(compute="_compute_gz_motor_chave", store=True, readonly=False)

    def _gz_motor_pedido(self):
        """(acao, vínculo, dados) desta janela, ou (None, None, None) quando não vai ao motor."""
        return None, None, None

    def _gz_motor_previa(self):
        acao, vinculo, dados = self._gz_motor_pedido()
        if not acao:
            return None
        return self.env["gz.clinica.familia"].previa(acao, vinculo, Ator.interno(self.env.user),
                                                     dados)

    @api.depends(lambda self: self._gz_motor_dependencias())
    def _compute_gz_motor_chave(self):
        for janela in self:
            previa = janela._gz_motor_previa()
            janela.gz_versao = previa["versao"] if previa else False
            janela.gz_chave = previa["chave"] if previa else False

    @api.model
    def _gz_motor_dependencias(self):
        return ["vinculo_id"]

    def _gz_motor_efetivar(self):
        """"Sim, prosseguir": `efetivar` com a versão e a chave da janela. Recusa → `UserError`
        com o texto do motor. Devolve o resultado."""
        self.ensure_one()
        acao, vinculo, dados = self._gz_motor_pedido()
        resultado = self.env["gz.clinica.familia"].efetivar(
            acao, vinculo, Ator.interno(self.env.user), dados,
            versao=self.gz_versao, chave=self.gz_chave)
        if not resultado["ok"]:
            raise UserError(resultado["recusa"]["texto"])
        return resultado
