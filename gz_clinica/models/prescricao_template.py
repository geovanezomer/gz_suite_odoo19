# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PrescricaoTemplate(models.Model):
    """Modelos salvos de prescrição. Ex: 'Receita para hipertensão',
    'Antibiótico padrão'. O médico seleciona um modelo e o sistema
    copia os itens automaticamente pra nova prescrição."""
    _name = "gz.clinica.prescricao.template"
    # mail.thread: as ações de compartilhar e recolher registram no
    # chatter QUEM tomou a decisão. Compartilhar uma conduta terapêutica
    # tem consequência — outro profissional vai aplicá-la em paciente
    # dele —, e sem o chatter o message_post quebrava com AttributeError.
    _description = "Modelo de Prescrição"
    _inherit = ["mail.thread"]
    _order = "name"

    name = fields.Char("Nome do Modelo", required=True,
                       help="Ex: 'Hipertensão leve', 'Antibiótico padrão'")
    descricao = fields.Text("Descrição / Uso Recomendado", help="Quando usar este modelo de receita.")
    profissional_id = fields.Many2one(
        "hr.employee",
        string="Profissional (dono)",
        default=lambda self: self._gz_profissional_do_usuario(),
        help="Modelos com dono só aparecem para ele. Deixe vazio para "
             "compartilhar com a clínica inteira.\n\n"
             "Nasce preenchido com o SEU cadastro: conduta terapêutica é "
             "decisão individual, e o padrão seguro é o modelo ser seu "
             "até que você decida compartilhá-lo. O caminho inverso — "
             "nascer compartilhado e alguém perceber depois — espalha o "
             "modelo do colega pela clínica antes de qualquer revisão.",
    )

    @api.model
    def _gz_profissional_do_usuario(self):
        """O funcionário ligado ao usuário atual, se for profissional.

        Quem não é profissional de saúde (recepção, administração) cria
        modelo sem dono — compartilhado —, que é o comportamento certo:
        modelo cadastrado pela secretária costuma ser protocolo da casa.

        sudo() é necessário, não conveniência
        -------------------------------------
        Sem ele, o Odoo redireciona a busca em hr.employee para
        hr.employee.public quando o usuário não tem permissão de RH — e
        lá o campo is_profissional_saude não existe. O erro que sai é
        "Invalid field hr.employee.public.is_profissional_saude", que
        não sugere problema de permissão nenhum.

        E o médico comum NÃO tem permissão de RH: ele consegue prescrever
        e não consegue ver a ficha de funcionário de ninguém. Ou seja, o
        caminho que quebra é o principal.

        Ler o próprio vínculo com sudo é seguro: a busca é limitada ao
        env.uid, então ninguém descobre nada sobre outro funcionário.
        """
        empregado = self.env["hr.employee"].sudo().search([
            ("user_id", "=", self.env.uid),
            ("is_profissional_saude", "=", True),
        ], limit=1)
        return empregado.id or False
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade",
        string="Especialidade",
        help="Filtra o modelo por especialidade quando aplicável.",
    )
    item_ids = fields.One2many(
        "gz.clinica.prescricao.template.item", "template_id", string="Itens", help="Medicamentos que o modelo preenche.")
    gz_escopo = fields.Selection(
        [("pessoal", "Pessoal"), ("clinica", "Clínica")],
        string="Escopo", compute="_compute_gz_escopo", store=True,
        help="Derivado do dono. Existe para filtrar e agrupar sem "
             "depender de 'profissional_id vazio', que é a mesma coisa "
             "escrita de forma que ninguém entende de primeira.")

    @api.depends("profissional_id")
    def _compute_gz_escopo(self):
        for rec in self:
            rec.gz_escopo = "pessoal" if rec.profissional_id else "clinica"

    def action_gz_compartilhar(self):
        """Torna o modelo disponível para toda a clínica.

        Ação explícita, e não edição do campo: compartilhar uma conduta
        terapêutica é decisão com consequência — outro profissional vai
        aplicá-la em paciente dele. O registro no chatter diz quem
        compartilhou e quando.
        """
        for rec in self:
            if not rec.profissional_id:
                continue
            dono = rec.profissional_id.name
            rec.profissional_id = False
            rec.message_post(body=_(
                "Modelo compartilhado com a clínica por %(user)s "
                "(era pessoal de %(dono)s).",
                user=self.env.user.name, dono=dono))
        return True

    def action_gz_tornar_pessoal(self):
        """Recolhe um modelo compartilhado de volta para o dono."""
        empregado = self._gz_profissional_do_usuario()
        if not empregado:
            raise UserError(_(
                "Só um profissional de saúde pode assumir um modelo como "
                "pessoal — o seu usuário não está ligado a um cadastro de "
                "profissional."))
        for rec in self:
            rec.profissional_id = empregado
            rec.message_post(body=_(
                "Modelo recolhido como pessoal por %s.", self.env.user.name))
        return True

    observacoes = fields.Text("Observações Padrão", help="Orientações que o modelo traz para a receita.")
    active = fields.Boolean("Ativo", default=True)


class PrescricaoTemplateItem(models.Model):
    _name = "gz.clinica.prescricao.template.item"
    _description = "Item do Modelo de Prescrição"

    template_id = fields.Many2one(
        "gz.clinica.prescricao.template", ondelete="cascade"
    )
    medicamento = fields.Char("Medicamento", required=True, help="Medicamento do modelo.")
    dosagem = fields.Char("Dosagem", help="Dosagem (ex.: 500 mg).")
    via_administracao = fields.Char("Via", help="Via de administração.")
    posologia = fields.Char("Posologia", help="Como tomar (ex.: 1 comprimido de 8 em 8 horas).")
    duracao_dias = fields.Integer("Duração (dias)", help="Duração do tratamento em dias.")
