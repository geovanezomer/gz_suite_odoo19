# -*- coding: utf-8 -*-
"""Assistentes da tabela de valores por unidade.

* Reajustar: encerra as linhas vigentes na véspera da data e cria as novas
  com o valor reajustado. Nunca muda o valor de uma linha existente — a
  apuração de um mês passado continua dando o que deu.
* Gerar repasses da competência: mostra o que seria criado, por profissional
  e unidade, e só cria depois de o RH conferir a prévia.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.hoje import hoje

from ..models.gz_pj_valor import gz_moeda, primeiro_dia_do_proximo_mes


class GzPjValorReajuste(models.TransientModel):
    _name = "gz.pj.valor.reajuste"
    _description = "Reajustar valores combinados"

    employee_id = fields.Many2one(
        "hr.employee", string="Profissional", readonly=True,
        help="Aberto do cadastro: as linhas vigentes deste profissional.")
    valor_ids = fields.Many2many(
        "gz.pj.valor", string="Valores a reajustar",
        compute="_compute_valor_ids", store=True, readonly=False,
        help="As linhas que valem na data do reajuste. Tire da lista as que "
             "não mudam.")
    data = fields.Date(
        string="Vale a partir de", required=True,
        default=lambda s: primeiro_dia_do_proximo_mes(hoje(s.env)),
        help="Primeiro dia do valor novo. A linha antiga vale até a véspera.")
    modo = fields.Selection(
        [("percentual", "Percentual"), ("valor", "Valor novo")],
        string="Como reajustar", required=True, default="percentual")
    percentual = fields.Float(
        string="Percentual", digits=(6, 4),
        help="4,77 para 4,77% de aumento. Arredondado ao centavo.")
    valor_novo = fields.Monetary(
        string="Valor novo", currency_field="currency_id",
        help="O mesmo valor para todas as linhas marcadas.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)
    previa = fields.Text(string="Prévia", compute="_compute_previa")

    @api.depends("employee_id", "data")
    def _compute_valor_ids(self):
        for wiz in self:
            if not wiz.employee_id or not wiz.data:
                continue
            # Sugere só o atendimento da especialidade: o reajuste anual é
            # dele. A direção técnica muda por outro acordo; quem quiser,
            # marca na lista.
            wiz.valor_ids = wiz.employee_id.gz_valor_ids.filtered(
                lambda l: l.active and l.tipo == "especialidade"
                and l.vigencia_inicio < wiz.data
                and (not l.vigencia_fim or l.vigencia_fim >= wiz.data))

    def _gz_novo_valor(self, linha):
        if self.modo == "valor":
            return round(self.valor_novo or 0.0, 2)
        return round(linha.valor * (1 + (self.percentual or 0.0) / 100.0), 2)

    @api.depends("valor_ids", "data", "modo", "percentual", "valor_novo")
    def _compute_previa(self):
        for wiz in self:
            linhas = []
            for linha in wiz.valor_ids:
                linhas.append("%s — %s: %s → %s" % (
                    linha.company_id.name, linha._gz_rotulo_funcao(),
                    gz_moeda(linha.valor), gz_moeda(wiz._gz_novo_valor(linha))))
            wiz.previa = "\n".join(linhas) or _("Nenhuma linha marcada.")

    def action_aplicar(self):
        self.ensure_one()
        if not self.valor_ids:
            raise UserError(_("Marque ao menos uma linha para reajustar."))
        if self.modo == "percentual" and not self.percentual:
            raise UserError(_("Informe o percentual do reajuste."))
        if self.modo == "valor" and self.valor_novo <= 0:
            raise UserError(_("Informe o valor novo."))
        if self.modo == "valor" and len(set(
                (l.tipo, l.forma) for l in self.valor_ids)) > 1:
            # Um valor só para um turno e uma direção técnica é engano certo.
            raise UserError(_(
                "\"Valor novo\" põe o mesmo valor em todas as linhas marcadas, "
                "e elas são de funções ou formas diferentes. Reajuste por "
                "percentual, ou uma função de cada vez."))
        fora = self.valor_ids.filtered(
            lambda l: not (l.vigencia_inicio < self.data and (
                not l.vigencia_fim or l.vigencia_fim >= self.data)))
        if fora:
            raise UserError(_(
                "Estas linhas não valem antes de %(dia)s e por isso não têm "
                "o que encerrar: %(linhas)s.\n\nPara corrigir o valor de uma "
                "linha que ainda não pagou repasse, edite a linha.") % {
                    "dia": self.data.strftime("%d/%m/%Y"),
                    "linhas": ", ".join(fora.mapped("display_name"))})
        vespera = self.data - timedelta(days=1)
        novas = self.env["gz.pj.valor"]
        for linha in self.valor_ids:
            fim_antigo = linha.vigencia_fim
            # Encerra antes de criar: senão as duas se sobrepõem por um
            # instante e a trava de sobreposição recusa.
            linha.write({"vigencia_fim": vespera})
            novas |= linha.copy({
                "vigencia_inicio": self.data,
                "vigencia_fim": fim_antigo,
                "valor": self._gz_novo_valor(linha),
                "observacao": _("Reajuste de %(de)s a partir de %(dia)s.") % {
                    "de": gz_moeda(linha.valor),
                    "dia": self.data.strftime("%d/%m/%Y")},
            })
        return {
            "type": "ir.actions.act_window",
            "name": _("Valores reajustados"),
            "res_model": "gz.pj.valor",
            "view_mode": "list,form",
            "domain": [("id", "in", novas.ids)],
        }


class GzRepasseGerar(models.TransientModel):
    _name = "gz.repasse.gerar"
    _description = "Gerar repasses da competência"

    competencia = fields.Date(
        string="Competência", required=True,
        default=lambda s: hoje(s.env).replace(day=1),
        help="O mês do serviço. Qualquer dia do mês serve: vale o mês.")
    linha_ids = fields.One2many(
        "gz.repasse.gerar.linha", "wizard_id", string="Prévia",
        compute="_compute_linha_ids", store=True, readonly=True)
    resumo = fields.Char(compute="_compute_linha_ids", store=True)

    @api.depends("competencia")
    def _compute_linha_ids(self):
        Repasse = self.env["gz.repasse"]
        for wiz in self:
            if not wiz.competencia:
                wiz.linha_ids = [(5, 0, 0)]
                wiz.resumo = False
                continue
            plano = Repasse._gz_plano_competencia(
                wiz.competencia, self.env.companies)
            comandos = [(5, 0, 0)]
            for item in plano:
                resumo = item["resumo"] or {}
                valores = resumo.get("valores", {})
                mensais = resumo.get("mensais") or self.env["gz.pj.valor"]
                # sudo: o profissional pode estar numa unidade fora do
                # seletor (cadastro_fora); só se lê o padrão dele para a prévia.
                emp = item["employee"].sudo()
                comandos.append((0, 0, {
                    "employee_id": emp.id,
                    # Texto: o profissional pode estar numa unidade fora do
                    # seletor, e a tela não abriria o cadastro dele.
                    "profissional": emp.sudo().name,
                    "company_id": item["company"].id,
                    "situacao": item["situacao"],
                    "modelo": item["modelo"],
                    # O mesmo que o create grava: a linha da unidade e, sem
                    # linha para aquela forma, o padrão do cadastro.
                    "valor_turno": valores.get(
                        "valor_turno", emp.gz_valor_turno),
                    "valor_consulta": valores.get(
                        "valor_consulta", emp.gz_valor_consulta),
                    "valor_mensal": valores.get(
                        "valor_mensal", emp.gz_valor_mensal),
                    "valor_acrescimos": sum(mensais.mapped("valor")),
                    "origem_valores": "tabela" if valores or mensais
                    else "cadastro",
                }))
            wiz.linha_ids = comandos
            criar = sum(1 for i in plano if i["situacao"] == "criar")
            wiz.resumo = _("%(c)s a criar de %(t)s linha(s).") % {
                "c": criar, "t": len(plano)}

    def action_gerar(self):
        self.ensure_one()
        Repasse = self.env["gz.repasse"]
        comp = self.competencia.replace(day=1)
        plano = Repasse._gz_plano_competencia(comp, self.env.companies)
        criados = Repasse._gz_criar_do_plano(plano)
        if not criados:
            raise UserError(_(
                "Nada a criar em %s: confira a prévia.") % comp.strftime("%m/%Y"))
        return {
            "type": "ir.actions.act_window",
            "name": _("Repasses de %s") % comp.strftime("%m/%Y"),
            "res_model": "gz.repasse",
            "view_mode": "list,form",
            "domain": [("id", "in", criados.ids)],
        }


class GzRepasseGerarLinha(models.TransientModel):
    _name = "gz.repasse.gerar.linha"
    _description = "Prévia da geração de repasses"
    _order = "employee_id, company_id"

    wizard_id = fields.Many2one(
        "gz.repasse.gerar", required=True, ondelete="cascade")
    employee_id = fields.Many2one("hr.employee", string="Profissional (id)")
    profissional = fields.Char(string="Profissional")
    company_id = fields.Many2one("res.company", string="Unidade")
    situacao = fields.Selection(
        [("criar", "Será criado"),
         ("existe", "Já existe"),
         ("sem_modelo", "Sem modelo no cadastro"),
         ("fora_seletor", "Unidade fora do seletor"),
         ("cadastro_fora", "Cadastro em unidade fora do seletor")],
        string="Situação")
    modelo = fields.Selection(
        [("mensal", "Valor fixo mensal"),
         ("mensal_beneficio", "Mensal + benefício"),
         ("fixo", "Por atendimento"),
         ("fixo_variavel", "Por turno + por atendimento")],
        string="Modelo")
    origem_valores = fields.Selection(
        [("tabela", "Valores por unidade"), ("cadastro", "Padrão do cadastro")],
        string="Valores de")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)
    valor_turno = fields.Monetary(string="Por turno")
    valor_consulta = fields.Monetary(string="Por atendimento")
    valor_mensal = fields.Monetary(string="Mensal")
    valor_acrescimos = fields.Monetary(
        string="Mensais à parte",
        help="Direção técnica e outras funções mensais: entram como "
             "acréscimo.")
