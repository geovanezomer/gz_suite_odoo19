# -*- coding: utf-8 -*-
"""O que o R2 da Gestão de Contratos acrescenta ao pedido do autoatendimento — por herança, sem
mexer no `gz_clinica_adesao` (guia §3, item 3):

* **versão conferida** na aprovação (`gz_rc_versao_aprovada`): a impressão do pedido que a
  recepcionista viu na conferência, conferida de novo no ato (o pedido não mudou desde que ela
  abriu) e guardada com a aprovação;
* **"Não fui eu"** (`gz_rc_suspeita_em`/`_por_id`): quando e quem bloqueou o pedido porque o
  associado diz que não o fez;
* **contrato preenchido pela recepção** (`gz_rc_preenchido`): o Contrato de Dependentes (F14);
* **o gancho H1** (`_gz_pode_capturar`, FP1): a recepcionista da área captura as fotos no balcão
  SÓ pela rota da área (a porta conferiu a unidade e o grupo, e o servidor põe a marca); por RPC o
  `check_access("write")` da captura continua barrando o portal antes daqui.

Os campos novos são do SERVIDOR: fora de `sudo` ninguém os grava (nem a equipe por RPC), nem por
`default_*` de contexto.
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.gz_clinica.models.gz_marcas import gz_marca

#: a marca do servidor que a rota de captura da área põe (nunca vem do cliente: `gz_marca`)
MARCA_CAPTURA = "gz_rc_captura"
CAMPOS_DA_AREA = ("gz_rc_versao_aprovada", "gz_rc_suspeita_em", "gz_rc_suspeita_por_id",
                  "gz_rc_preenchido",
                  # R3 (FR3): devolvido, aditivo e quem preencheu/aprovou (correcao.py)
                  "gz_rc_devolvido_em", "gz_rc_devolvido_por_id", "gz_rc_devolvido_motivo",
                  "gz_rc_aditivo", "gz_rc_preenchido_por_id", "gz_rc_mesma_pessoa",
                  # R4 (FR4): a exclusão de dependente pelo Editar contrato (editar_r4.py)
                  "gz_rc_exclusao",
                  # R4c: o lembrete manual de avisar a cooperativa
                  "gz_rc_coop_lembrete", "gz_rc_coop_avisado_em", "gz_rc_coop_avisado_por_id",
                  # FR8: a ligação de hoje registrada (sai de "Ligar" até esta data)
                  "gz_rc_ligar_depois")


class GzClinicaAdesaoRecepcao(models.Model):
    _inherit = "gz.clinica.adesao"

    gz_rc_versao_aprovada = fields.Char(
        "Versão conferida (Gestão de Contratos)", readonly=True, copy=False,
        help="A impressão do pedido que a recepcionista conferiu na Gestão de Contratos ao "
             "aprovar: o pedido não mudou entre abrir a conferência e aprovar.")
    gz_rc_suspeita_em = fields.Datetime(
        "\"Não fui eu\" em", readonly=True, copy=False,
        help="Quando a recepção bloqueou o pedido porque o associado diz que não o fez.")
    gz_rc_suspeita_por_id = fields.Many2one(
        "res.users", "\"Não fui eu\" registrado por", readonly=True, copy=False)
    gz_rc_preenchido = fields.Boolean(
        "Contrato preenchido pela recepção", readonly=True, copy=False,
        help="O Contrato de Dependentes foi preenchido na Gestão de Contratos; a pessoa assinou "
             "no celular dela, com o código.")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DA_AREA) & set(vals) for vals in vals_list):
            raise AccessError(self.env._("Estes campos são da Gestão de Contratos (servidor)."))
        return super().create(vals_list)

    def write(self, vals):
        if self and not self.env.su and set(CAMPOS_DA_AREA) & set(vals):
            raise AccessError(self.env._("Estes campos são da Gestão de Contratos (servidor)."))
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([campo for campo in campos if campo not in CAMPOS_DA_AREA])

    def _gz_pode_capturar(self):
        """H1 (FP1): a recepcionista da área, só com a marca da rota da área e em `sudo`."""
        if self.env.su and gz_marca(self.env, MARCA_CAPTURA) \
                and self.env.user._gz_rc_eh_recepcao():
            return True
        return super()._gz_pode_capturar()
