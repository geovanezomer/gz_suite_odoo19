# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Contador de pacientes aguardando, por profissional.

O que este arquivo TINHA e não tem mais
----------------------------------------
Nasceu com um campo ``gz_minha_consulta`` e um filtro "Meus pacientes",
para o médico não chamar por engano o paciente de outro consultório —
risco real com 3 a 4 salas atendendo ao mesmo tempo.

Só que a proteção JÁ EXISTIA, e é mais forte::

    <record id="rule_consulta_profissional" model="ir.rule">
      domain_force: [('profissional_id.user_id', '=', user.id),
                     ('company_id', 'in', company_ids)]
      groups: group_medico, group_dentista

O médico não VÊ a consulta do colega — não é filtro, é regra de acesso.
Um filtro em cima disso não acrescentava nada: restringia um conjunto
que já vinha restringido.

Pior, criou três testes que verificavam o OPOSTO do comportamento
vigente — ver a consulta alheia pelo filtro negativo — e falhavam
justamente porque a regra fazia o certo.

Por que não afrouxar a regra
-----------------------------
A alternativa seria trocar a ir.rule por filtro, permitindo que um
colega assumisse o paciente sem reatribuição. Descartado por decisão da
clínica, e a razão é sólida: o registro precisa refletir quem de fato
atendeu.

Em saúde isso tem peso jurídico — a assinatura no prontuário é de quem
esteve na sala. Substituição passa pela recepção, que reatribui a
consulta antes; o atrito é pequeno e o registro fica correto.

O que permanece
---------------
O contador de pacientes aguardando por profissional, que a ir.rule não
oferece: é informação de coordenação — quantos esperam por cada um — e
quem a consulta é a recepção, que enxerga tudo.
"""
import logging

from odoo import fields, models

_logger = logging.getLogger(__name__)


class ProfissionalFila(models.Model):
    _inherit = "hr.employee"

    gz_aguardando_count = fields.Integer(
        string="Aguardando atendimento",
        compute="_compute_gz_aguardando_count",
        help="Quantos pacientes deste profissional estão na sala de "
             "espera ou aguardando ser chamados.")

    def _compute_gz_aguardando_count(self):
        """Contagem com sudo, de propósito.

        Quem lê isto é a recepção, coordenando a fila — precisa ver o
        número de todos os consultórios. A ir.rule que restringe o
        médico às próprias consultas tornaria a contagem dos colegas
        sempre zero para ele, e um zero errado parece informação.
        """
        Consulta = self.env["gz.clinica.consulta"]
        if not self.ids:
            return
        dados = dict(Consulta.sudo()._read_group(
            domain=[("profissional_id", "in", self.ids),
                    ("estado", "in", ("sala_espera", "aguardando_triagem",
                                      "aguardando_medico"))],
            groupby=["profissional_id"], aggregates=["__count"]))
        for prof in self:
            prof.gz_aguardando_count = dados.get(prof, 0)
