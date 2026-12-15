# Copyright (C) 2025 GZ Consultoria
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Checkbox simplificado no formulário do usuário para ativar/desativar
# o grupo "Recepção Extensão (Chrome)".
#
# Motivo de existir: o grupo é técnico (sem category_id — decisão
# proposital para não poluir a aba "Direitos de Acesso" simplificada,
# que é pensada para permissões de negócio, não de integração). Só que
# isso torna o grupo praticamente invisível para quem não conhece o
# caminho Configurações → Técnico → Segurança → Grupos — que no Odoo
# Community só aparece com o modo desenvolvedor ativado, e mesmo assim
# não é óbvio de achar.
#
# Este checkbox resolve isso: aparece direto na aba "Direitos de
# Acesso" do formulário do usuário, sem precisar de modo desenvolvedor
# nem navegação técnica.

from odoo import api, fields, models

GROUP_XMLID = "gz_clinica_recepcao.group_recepcao_extensao"


class ResUsers(models.Model):
    _inherit = "res.users"

    gz_recepcao_extensao = fields.Boolean(
        string="Acesso à Extensão de Recepção (WhatsApp)",
        compute="_compute_gz_recepcao_extensao",
        inverse="_inverse_gz_recepcao_extensao",
        help=(
            "Marque para dar a este usuário acesso à extensão Chrome de "
            "recepção: leitura de dados clínicos + criação/edição de "
            "agendamentos + tarefas no paciente + envio de templates de "
            "WhatsApp. Equivale a colocar o usuário no grupo 'Recepção "
            "Extensão (Chrome)'."
        ),
    )

    def _get_recepcao_extensao_group(self):
        return self.env.ref(GROUP_XMLID, raise_if_not_found=False)

    @api.depends("group_ids")
    def _compute_gz_recepcao_extensao(self):
        group = self._get_recepcao_extensao_group()
        for user in self:
            user.gz_recepcao_extensao = bool(group and group in user.group_ids)

    def _inverse_gz_recepcao_extensao(self):
        group = self._get_recepcao_extensao_group()
        if not group:
            return
        for user in self:
            if user.gz_recepcao_extensao:
                user.group_ids = [(4, group.id)]
            else:
                user.group_ids = [(3, group.id)]
