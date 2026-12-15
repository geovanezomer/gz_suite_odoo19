# -*- coding: utf-8 -*-
from odoo.exceptions import UserError, ValidationError
from markupsafe import Markup
from odoo import _, api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo
from .gz_marcas import gz_marca
from .gz_rastro import registrar_na_ficha


class Prescricao(models.Model):
    _name = "gz.clinica.prescricao"
    _description = "Prescrição Médica"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "data desc"

    @api.depends("name", "paciente_id", "data")
    def _compute_display_name(self):
        # gz_rotulo (26/09/2026): antes, campo vazio virava "False" no
        # título, e a hora saía em UTC (três horas à frente).
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["name", "paciente_id", "data"])

    name = fields.Char("Referência", default="Novo", readonly=True, copy=False, help="Número da prescrição, gerado automaticamente.")

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)], tracking=True, help="Paciente da prescrição. As alergias dele são conferidas ao prescrever.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True, tracking=True, help="Profissional que prescreve e assina.")
    consulta_id = fields.Many2one("gz.clinica.consulta", string="Consulta", help="Atendimento de origem.")
    data = fields.Datetime("Data", default=fields.Datetime.now, help="Data de emissão da receita.")

    item_ids = fields.One2many(
        "gz.clinica.prescricao.item", "prescricao_id", string="Itens", help="Medicamentos prescritos, com via, posologia e duração.")
    observacoes = fields.Text("Observações Gerais", tracking=True, help="Orientações gerais impressas na receita.")

    # ── Modelo (template) reutilizável ──
    template_id = fields.Many2one(
        "gz.clinica.prescricao.template",
        string="Aplicar Modelo",
        domain="[('profissional_id', 'in', [False, profissional_id])]",
        help="Modelos seus e os compartilhados pela clínica.\n\n"
             "Conduta terapêutica é decisão individual: dois clínicos "
             "tratam a mesma condição de formas diferentes, e ambas "
             "podem estar certas. Ver o modelo do colega na sua lista "
             "só aumenta a chance de aplicar por engano.",
    )

    @api.onchange("template_id")
    def _onchange_template_id(self):
        """Ao selecionar um modelo, copia todos os itens dele para
        a prescrição atual. Não substitui o que já foi digitado —
        adiciona ao final."""
        if not self.template_id:
            return
        novos_itens = []
        for tpl_item in self.template_id.item_ids:
            novos_itens.append((0, 0, {
                "medicamento": tpl_item.medicamento,
                "dosagem": tpl_item.dosagem,
                "via_administracao": tpl_item.via_administracao,
                "posologia": tpl_item.posologia,
                "duracao_dias": tpl_item.duracao_dias,
            }))
        self.item_ids = novos_itens
        if self.template_id.observacoes and not self.observacoes:
            self.observacoes = self.template_id.observacoes
        # Reset do campo pra permitir aplicar outro modelo
        # (mas mantém os itens copiados)

    company_id = fields.Many2one(
        "res.company", string="Filial",
        default=lambda self: self.env.company,
        help="Filial onde esta prescrição foi emitida.",
    )

    @api.constrains("paciente_id", "consulta_id")
    def _check_paciente_da_consulta(self):
        """O documento é do paciente da consulta (I1-B2, 2010b).

        Sem a trava, a receita ligada à consulta do paciente X saía em nome de Y, e o
        rastro ia para a ficha de Y. A consulta de OUTRO profissional continua valendo
        (substituição e plantão): só o paciente é conferido. A consulta é lida em `sudo` só para
        comparar — quem substitui não precisa enxergar a consulta do colega, e a mensagem não diz
        de quem ela é.
        """
        for rec in self.filtered("consulta_id"):
            if rec.consulta_id.sudo().paciente_id != rec.paciente_id:
                raise ValidationError(_(
                    "Esta receita está ligada a uma consulta de outro paciente. Escolha a "
                    "consulta deste paciente ou deixe o campo Consulta em branco."))

    @api.onchange("consulta_id")
    def _onchange_consulta_company(self):
        """Herda a filial da consulta vinculada, se houver."""
        if self.consulta_id and self.consulta_id.company_id:
            self.company_id = self.consulta_id.company_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                company = self.env["res.company"].browse(
                    vals.get("company_id") or self.env.company.id
                )
                vals["name"] = company.gz_gerar_codigo_documento(
                    "gz.clinica.prescricao", "REC"
                )
        records = super().create(vals_list)
        for rec in records:
            med_list = ", ".join(rec.item_ids.mapped("medicamento")) if rec.item_ids else "—"
            # Rastro na ficha sem exigir "Criação de contatos" do médico (OBS-1, 2010b).
            registrar_na_ficha(rec, rec.paciente_id, Markup(
                "💊 <b>Prescrição emitida</b> — {}<br/>Medicamentos: {}").format(rec.name, med_list),
                operacao="create")
        return records

    # ------------------------------------------------------------------
    # Imutabilidade
    #
    # Estes dois métodos estavam na classe PrescricaoItem, não aqui — e a
    # suíte provou o efeito: a prescrição era APAGADA do histórico sem
    # nenhum erro.
    #
    # O texto deles sempre falou de "prescrição" e usava `consulta_id`,
    # campo que o item nem tem: o `filtered` devolvia vazio e a proteção
    # do write nunca disparava. Foram escritos para esta classe e caíram
    # na de baixo.
    #
    # Prescrição é documento médico emitido, com validade legal. Não se
    # apaga nem se altera depois de a consulta ser finalizada — corrige-se
    # emitindo outra, e o histórico mostra as duas.
    # ------------------------------------------------------------------
    def write(self, vals):
        if not gz_marca(self.env, "gz_recompute_interno"):
            protegidas = self.filtered(
                lambda r: r.consulta_id
                and r.consulta_id.estado == "finalizada"
            )
            if protegidas:
                raise UserError(_(
                    "Esta prescrição pertence a uma consulta já finalizada "
                    "e não pode mais ser editada.\n\n"
                    "Se houve erro, emita uma nova prescrição corrigida — "
                    "o histórico do paciente mostrará ambas."
                ))
        return super().write(vals)

    def unlink(self):
        raise UserError(_(
            "Não é possível deletar prescrições. Uma vez emitida, a "
            "prescrição médica é um documento com validade legal e "
            "precisa ser preservada.\n\n"
            "Se houve erro, emita uma nova prescrição corrigida — o "
            "histórico do paciente mostrará ambas."
        ))

    def action_imprimir(self):
        self.ensure_one()
        return self.env.ref(
            "gz_clinica.action_report_receita_medica"
        ).report_action(self)


class PrescricaoItem(models.Model):
    _name = "gz.clinica.prescricao.item"
    _description = "Item da Prescrição"
    _order = "sequence, id"

    prescricao_id = fields.Many2one(
        "gz.clinica.prescricao", required=True, ondelete="cascade"
    )
    sequence = fields.Integer("Sequência", default=10)
    medicamento = fields.Char("Medicamento", required=True, help="Nome e apresentação do medicamento.")
    dosagem = fields.Char("Dosagem", help="Ex: 500mg, 1 comprimido")
    via_administracao = fields.Selection(
        [
            ("oral", "Oral"),
            ("topica", "Tópica"),
            ("intramuscular", "Intramuscular"),
            ("intravenosa", "Intravenosa"),
            ("subcutanea", "Subcutânea"),
            ("outra", "Outra"),
        ],
        string="Via",
        default="oral", help="Como o medicamento é administrado.")
    posologia = fields.Char(
        "Posologia", help="Ex: 1 comprimido a cada 8 horas por 7 dias"
    )
    duracao_dias = fields.Integer("Duração (dias)", help="Por quantos dias usar.")
    observacoes = fields.Char("Observações", help="Orientação específica deste medicamento.")

    def write(self, vals):
        """Item de prescrição de consulta finalizada é imutável.

        Delega ao pai: quem sabe se a consulta foi finalizada é a
        prescrição, não o item — o item não tem consulta_id.
        """
        if not gz_marca(self.env, "gz_recompute_interno"):
            travadas = self.mapped("prescricao_id").filtered(
                lambda p: p.consulta_id
                and p.consulta_id.estado == "finalizada"
            )
            if travadas:
                raise UserError(_(
                    "Esta prescrição pertence a uma consulta já finalizada "
                    "e não pode mais ser editada.\n\n"
                    "Se houve erro, emita uma nova prescrição corrigida — "
                    "o histórico do paciente mostrará ambas."
                ))
        return super().write(vals)

    def unlink(self):
        """Item de prescrição emitida não se apaga."""
        travadas = self.mapped("prescricao_id").filtered(
            lambda p: p.consulta_id
            and p.consulta_id.estado == "finalizada"
        )
        if travadas:
            raise UserError(_(
                "Esta prescrição pertence a uma consulta finalizada e não "
                "pode ter itens removidos."
            ))
        return super().unlink()

