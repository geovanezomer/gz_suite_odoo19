# -*- coding: utf-8 -*-
import base64

from odoo import _, api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo
from markupsafe import Markup
from odoo.exceptions import UserError, ValidationError
from .gz_marcas import gz_marca
from .gz_rastro import registrar_na_ficha


class Exame(models.Model):
    _name = "gz.clinica.exame"
    _description = "Solicitação de Exame"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "data_solicitacao desc"

    @api.depends("name", "tipo_exame", "paciente_id")
    def _compute_display_name(self):
        # gz_rotulo (26/09/2026): antes, campo vazio virava "False" no
        # título, e a hora saía em UTC (três horas à frente).
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["name", "tipo_exame", "paciente_id"])

    name = fields.Char("Referência", default="Novo", readonly=True, copy=False, help="Número do pedido de exame.")

    # ── Identificação ──
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)], tracking=True, help="Paciente do exame.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Solicitado por", tracking=True, help="Profissional que solicitou.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta de Origem", tracking=True, help="Atendimento em que o exame foi pedido.")

    # ── Dados do Exame ──
    tipo_exame = fields.Char("Tipo de Exame", required=True, tracking=True, help="Nome do exame solicitado.")
    #: O ELO com a tabela de preços. Convive com o `tipo_exame` livre
    #: em vez de substituí-lo: a base tem exames cadastrados como texto
    #: há anos, e trocar o campo obrigaria migrar tudo de uma vez.
    #:
    #: Quem preencher ganha a coparticipação automática; quem não
    #: preencher continua como está. A migração acontece por uso, não
    #: por decreto.
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento",
        ondelete="set null",
        help="Liga o exame à tabela de coparticipação do convênio. Em "
             "branco, o valor é definido na recepção.")
    #: Onde o exame FOI feito — registro, não indicação.
    #:
    #: **Alterado em 30/08/2026.** O help dizia "onde o exame SERÁ
    #: realizado", no futuro: era campo de indicação prévia, e a
    #: clínica não pode indicar laboratório.
    #:
    #: Não é só desnecessário. Indicar laboratório aproxima o produto de
    #: INTERMEDIAÇÃO — e o convênio de desconto existe justamente por
    #: não intermediar. É a mesma razão pela qual o clube de descontos
    #: mostra o parceiro e um botão de rota, sem nunca rotear a
    #: transação.
    #:
    #: O paciente escolhe o laboratório que quiser. Este campo registra
    #: qual foi, DEPOIS, quando ele traz o resultado — serve para o
    #: médico saber de onde veio o laudo que está lendo.
    laboratorio = fields.Char(
        "Laboratório de origem",
        tracking=True,
        help="Preenchido ao receber o resultado, para registrar de onde "
             "veio o laudo. A clínica NÃO indica laboratório: o "
             "paciente escolhe o que preferir.",
    )
    categoria = fields.Selection(
        [
            ("laboratorial", "Laboratorial"),
            ("imagem", "Imagem"),
            ("outro", "Outro"),
        ],
        string="Categoria",
        default="laboratorial",
        tracking=True, help="Laboratorial, imagem ou outro.")
    indicacao_clinica = fields.Text(
        "Indicação Clínica",
        help="Justificativa clínica pra solicitação do exame.",
        tracking=True,
    )
    data_solicitacao = fields.Datetime(
        "Data da Solicitação", default=fields.Datetime.now, tracking=True, help="Quando o exame foi pedido.")

    # ── Fluxo simplificado: a clínica solicita e insere resultado ──
    # Sem etapas de "agendado" e "realizado" — não são feitos aqui.
    estado = fields.Selection(
        [
            ("solicitado", "Solicitado"),
            ("resultado_disponivel", "Resultado Disponível"),
            ("cancelado", "Cancelado"),
        ],
        string="Status",
        default="solicitado",
        tracking=True,
        copy=False, help="Solicitado, com resultado disponível ou cancelado.")

    data_resultado = fields.Datetime("Data do Resultado", tracking=True, help="Quando o resultado chegou.")

    # ── Resultado ──
    resultado_texto = fields.Text("Resultado / Laudo", tracking=True, help="Laudo ou valores do resultado.")


    observacoes = fields.Text("Observações", tracking=True, help="Orientações de preparo ou observações do pedido.")

    company_id = fields.Many2one(
        "res.company", string="Filial",
        default=lambda self: self.env.company,
        help="Filial onde este exame foi solicitado.",
    )

    @api.constrains("paciente_id", "consulta_id")
    def _check_paciente_da_consulta(self):
        """O documento é do paciente da consulta (I1-B2, 2010b).

        Sem a trava, o pedido de exame ligado à consulta do paciente X saía em nome de Y, e o
        rastro ia para a ficha de Y. A consulta de OUTRO profissional continua valendo
        (substituição e plantão): só o paciente é conferido. A consulta é lida em `sudo` só para
        comparar — quem substitui não precisa enxergar a consulta do colega, e a mensagem não diz
        de quem ela é.
        """
        for rec in self.filtered("consulta_id"):
            if rec.consulta_id.sudo().paciente_id != rec.paciente_id:
                raise ValidationError(_(
                    "Este pedido de exame está ligado a uma consulta de outro paciente. Escolha a "
                    "consulta deste paciente ou deixe o campo Consulta em branco."))

    @api.onchange("consulta_id")
    def _onchange_consulta_company(self):
        if self.consulta_id and self.consulta_id.company_id:
            self.company_id = self.consulta_id.company_id

    # ── Sequência ──

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                company = self.env["res.company"].browse(
                    vals.get("company_id") or self.env.company.id
                )
                vals["name"] = company.gz_gerar_codigo_documento(
                    "gz.clinica.exame", "EXA"
                )
        records = super().create(vals_list)
        for rec in records:
            rec.message_post(
                body=Markup(
                    f"🔬 <b>Exame solicitado</b><br/>"
                    f"Tipo: {rec.tipo_exame}<br/>"
                    f"Categoria: {dict(rec._fields['categoria'].selection).get(rec.categoria, '')}<br/>"
                    f"Solicitado por: {rec.profissional_id.name or '—'}"
                ),
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )
            # Rastro na ficha sem exigir "Criação de contatos" do médico (OBS-1, 2010b).
            registrar_na_ficha(rec, rec.paciente_id, Markup(
                "🔬 <b>Exame solicitado</b> — {} ({})").format(rec.name, rec.tipo_exame),
                operacao="create")
        return records

    # ── Ações de estado ──

    def action_confirmar_resultado(self):
        """Confirma o resultado, muda o estado e posta no chatter."""
        for rec in self:
            if not rec.resultado_texto:
                raise UserError(
                    _("Informe o resultado em texto ou anexe um documento antes de confirmar.")
                )
            rec.write({
                "estado": "resultado_disponivel",
                "data_resultado": fields.Datetime.now(),
            })
            # Log no chatter do exame
            body = Markup("📋 <b>Resultado inserido</b>")
            if rec.resultado_texto:
                body += Markup("<br/><i>{}{}</i>").format(rec.resultado_texto[:200], '...' if len(rec.resultado_texto) > 200 else '')
            rec.message_post(
                body=body,
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )
            # Log no chatter do paciente
            registrar_na_ficha(rec, rec.paciente_id, Markup(
                "📋 <b>Resultado disponível</b> — Exame {} ({})").format(rec.name, rec.tipo_exame))

    def action_cancelar(self):
        for rec in self:
            rec.estado = "cancelado"
            rec.message_post(
                body=Markup("❌ <b>Exame cancelado</b>"),
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )

    # Campos que continuam editáveis após a consulta finalizar — o
    # resultado do exame chega DIAS depois da consulta (paciente vai ao
    # laboratório), então bloquear tudo quebraria o fluxo real.
    _CAMPOS_POS_FINALIZACAO = {
        "estado", "resultado_texto", "data_resultado",
    }

    def write(self, vals):
        """Solicitação de exame de consulta finalizada é imutável (tipo,
        categoria, justificativa), mas o RESULTADO pode ser inserido a
        qualquer momento — ele chega naturalmente após a consulta."""
        if not gz_marca(self.env, "gz_recompute_interno"):
            campos_bloqueados = set(vals.keys()) - self._CAMPOS_POS_FINALIZACAO
            if campos_bloqueados:
                protegidas = self.filtered(
                    lambda r: r.consulta_id and r.consulta_id.estado == "finalizada"
                )
                if protegidas:
                    raise UserError(_(
                        "A solicitação deste exame pertence a uma consulta "
                        "já finalizada e não pode mais ser alterada.\n\n"
                        "Somente o resultado pode ser inserido/atualizado. "
                        "Se a solicitação está errada, crie uma nova."
                    ))
        return super().write(vals)

    def unlink(self):
        """Solicitação de exame é documento médico — não pode ser deletada.
        Use 'Cancelar Exame' se necessário (preserva o histórico)."""
        raise UserError(_(
            "Não é possível deletar solicitações de exame. "
            "Use o botão 'Cancelar Exame' — a solicitação fica preservada "
            "no histórico do paciente com o motivo do cancelamento."
        ))

