# -*- coding: utf-8 -*-
"""Valor combinado com o PJ, por unidade, função e vigência.

POR QUE EXISTE
==============
O cadastro do profissional guarda UM valor por turno, UM mensal e UM por
atendimento. Os acordos reais variam por unidade (Jebsen: R$ 1.740,19 por
período na MFU e na GPR, R$ 1.776,32 na ICA e na FOR) e por função (a
direção técnica é um mensal à parte, numa unidade e não noutra), e mudam com
o tempo (1.600,00 → 1.676,32 → 1.740,19). Um campo só obriga alguém a
lembrar, todo mês, de corrigir à mão no repasse de cada unidade.

O QUE FICA DE FORA, E POR QUÊ
=============================
* O VARIÁVEL por procedimento executado é do `gz_clinica_repasse` (regra por
  profissional × procedimento). Decisão D2: a clínica manda no variável; o RH
  segue com o fixo. Aqui ficam turno, mensal e o "por atendimento" que o
  cadastro já tinha.
* A especialidade (`gz.clinica.especialidade`) é do `gz_clinica`, de que o RH
  não depende. O campo vem pela ponte `gz_clinica_repasse_rh`; sem ela, a
  linha de especialidade se identifica pela descrição.

PRECEDÊNCIA
===========
Linha vigente da unidade > campo padrão do cadastro. Quem não tem linha
nenhuma continua exatamente como antes.

HISTÓRICO
=========
A linha usada num repasse apurado ou conferido não muda de valor: o reajuste
encerra a vigente na véspera e cria outra. Assim a apuração de um mês passado
continua dando o que deu.
"""
import unicodedata
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.gz_base.hoje import hoje

TIPOS = [
    ("especialidade", "Atendimento da especialidade"),
    ("direcao_tecnica", "Direção técnica"),
    ("outro", "Outro"),
]

FORMAS = [
    ("turno", "Por período (turno)"),
    ("atendimento", "Por atendimento"),
    ("mensal", "Mensal"),
]

#: Campo do repasse que cada forma preenche (tipo "especialidade").
CAMPO_DO_REPASSE = {
    "turno": "valor_turno",
    "atendimento": "valor_consulta",
    "mensal": "valor_mensal",
}

#: Campo padrão do cadastro que cada forma substitui.
CAMPO_DO_CADASTRO = {
    "turno": "gz_valor_turno",
    "atendimento": "gz_valor_consulta",
    "mensal": "gz_valor_mensal",
}

#: O que não muda numa linha já usada em repasse apurado ou conferido.
CAMPOS_DO_ACORDO = (
    "employee_id", "company_id", "tipo", "descricao", "forma", "valor",
    "vigencia_inicio", "especialidade_id",
)


def gz_moeda(valor):
    """R$ 1.740,19 — o formato que o RH lê na planilha."""
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "_").replace(".", ",").replace("_", ".")


def _normalizar(texto):
    """"Direção  Técnica" e "direcao tecnica" são a mesma função."""
    texto = unicodedata.normalize("NFKD", (texto or "").strip().lower())
    return " ".join("".join(c for c in texto
                            if not unicodedata.combining(c)).split())


class GzPjValor(models.Model):
    _name = "gz.pj.valor"
    _description = "Valor combinado com o PJ"
    _order = "employee_id, company_id, tipo, forma, vigencia_inicio desc, id desc"

    employee_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True,
        ondelete="cascade", index=True,
        domain="[('gz_vinculo', '=', 'pj')]",
        help="O prestador PJ com quem o valor foi combinado.")
    company_id = fields.Many2one(
        "res.company", string="Unidade", required=True, index=True,
        default=lambda s: s.env.company,
        help="A unidade onde o acordo vale. O profissional pode estar "
             "cadastrado numa unidade (a FOR) e atender em outras: cada "
             "unidade tem a sua linha.")
    tipo = fields.Selection(
        TIPOS, string="Função", required=True, default="especialidade",
        help="ATENDIMENTO DA ESPECIALIDADE: o que se paga pelo trabalho na "
             "agenda (por período, por atendimento ou mensal).\n\n"
             "DIREÇÃO TÉCNICA: o mensal de quem responde tecnicamente pela "
             "unidade. Entra no repasse como acréscimo \"Direção técnica\".\n\n"
             "OUTRO: outra função paga por mês (coordenação, por exemplo). "
             "Entra como acréscimo com a descrição.")
    descricao = fields.Char(
        string="Descrição",
        help="Obrigatória em \"Outro\": é o nome que aparece no acréscimo "
             "do repasse. Na especialidade, sem o módulo da clínica, é o "
             "nome da especialidade.")
    forma = fields.Selection(
        FORMAS, string="Como paga", required=True, default="turno",
        help="POR PERÍODO: valor de cada turno trabalhado.\n\n"
             "POR ATENDIMENTO: valor de cada atendimento informado na "
             "apuração.\n\n"
             "MENSAL: valor fechado do mês. Direção técnica e \"Outro\" "
             "são sempre mensais.")
    valor = fields.Monetary(
        string="Valor", required=True, currency_field="currency_id",
        help="Valor bruto combinado. As retenções são da fatura.")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda", related="company_id.currency_id",
        readonly=True)
    vigencia_inicio = fields.Date(
        string="Vale a partir de", required=True,
        default=lambda s: hoje(s.env).replace(day=1),
        help="Primeiro dia em que o valor vale. O repasse de um mês usa a "
             "linha que vale no dia 1º desse mês.")
    vigencia_fim = fields.Date(
        string="Vale até",
        help="Último dia em que o valor vale. Vazio: sem prazo. Para mudar "
             "o valor, use \"Reajustar\": ele encerra esta linha na véspera "
             "e cria outra, e o histórico fica.")
    active = fields.Boolean(
        string="Ativa", default=True,
        help="Linha arquivada não entra em repasse novo. Use para o que foi "
             "lançado errado; para mudar de valor, use \"Reajustar\".")
    observacao = fields.Text(
        string="Observação",
        help="De onde veio o acordo: \"e-mail do Dr. Jebsen de 03/02\", "
             "\"aditivo assinado em março\".")
    vigente_hoje = fields.Boolean(
        string="Vigente hoje", compute="_compute_vigente_hoje",
        search="_search_vigente_hoje")

    # ------------------------------------------------------------------
    @api.depends("employee_id", "company_id", "tipo", "forma", "valor",
                 "descricao")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s · %s · %s · %s" % (
                rec.employee_id.name or "?",
                rec.company_id.name or "?",
                rec._gz_rotulo_funcao(),
                gz_moeda(rec.valor))

    def _compute_vigente_hoje(self):
        for rec in self:
            rec.vigente_hoje = rec._gz_vale_em(hoje(self.env, rec.company_id))

    def _search_vigente_hoje(self, operator, value):
        """`= True`/`= False` chegam aqui como `in` no Odoo 19 (o mesmo
        padrão de `gz_clinica/models/plano_tratamento.py`); `!=` o Odoo
        resolve negando este domínio."""
        if operator != "in":
            return NotImplemented
        valores = set(value)
        if valores >= {True, False}:
            return Domain.TRUE
        dia = hoje(self.env)
        vigentes = Domain([("vigencia_inicio", "<=", dia),
                           "|", ("vigencia_fim", "=", False),
                           ("vigencia_fim", ">=", dia)])
        if True in valores:
            return vigentes
        if False in valores:
            return ~vigentes
        return Domain.FALSE

    def _gz_vale_em(self, dia):
        self.ensure_one()
        return bool(self.vigencia_inicio and self.vigencia_inicio <= dia
                    and (not self.vigencia_fim or self.vigencia_fim >= dia))

    def _gz_rotulo_funcao(self):
        """O nome da função como aparece no acréscimo e na tela."""
        self.ensure_one()
        if self.tipo == "direcao_tecnica":
            return _("Direção técnica")
        return self.descricao or dict(TIPOS).get(self.tipo, "")

    # ------------------------------------------------------------------
    # Regras do registro
    # ------------------------------------------------------------------
    def _gz_funcao_informada(self):
        """A especialidade está identificada?

        Sem a ponte da clínica, pela descrição. A ponte sobrescreve para
        exigir a especialidade do cadastro da clínica.
        """
        self.ensure_one()
        return bool((self.descricao or "").strip())

    def _gz_chave(self):
        """O que não pode valer duas vezes ao mesmo tempo.

        Especialidade: UMA linha por forma em cada unidade. O repasse tem um
        só "valor por turno", um só "por atendimento" e um só "mensal" — duas
        especialidades por turno na mesma unidade não teriam onde entrar, e
        uma delas deixaria de ser paga sem aviso.
        Direção técnica: uma por unidade. Outro: uma por descrição.
        """
        self.ensure_one()
        base = (self.employee_id.id, self.company_id.id, self.tipo)
        if self.tipo == "especialidade":
            return base + (self.forma,)
        if self.tipo == "outro":
            return base + (_normalizar(self.descricao),)
        return base

    @api.constrains("employee_id", "tipo", "forma", "valor", "descricao",
                    "vigencia_inicio", "vigencia_fim")
    def _check_gz_valor(self):
        for rec in self:
            if rec.valor <= 0:
                raise ValidationError(_(
                    "O valor combinado precisa ser maior que zero (%s).")
                    % rec.display_name)
            if rec.vigencia_fim and rec.vigencia_fim < rec.vigencia_inicio:
                raise ValidationError(_(
                    "\"Vale até\" (%(fim)s) é antes de \"Vale a partir de\" "
                    "(%(ini)s).") % {
                        "fim": rec.vigencia_fim.strftime("%d/%m/%Y"),
                        "ini": rec.vigencia_inicio.strftime("%d/%m/%Y")})
            if rec.employee_id.sudo().gz_vinculo != "pj":
                raise ValidationError(_(
                    "%s não é prestador PJ. Valor combinado por unidade é só "
                    "para PJ: o CLT recebe pela folha.")
                    % rec.employee_id.name)
            if rec.tipo in ("direcao_tecnica", "outro") \
                    and rec.forma != "mensal":
                raise ValidationError(_(
                    "%s é paga por mês. O repasse leva essa função como "
                    "acréscimo mensal; por período ou por atendimento ela não "
                    "teria onde entrar.") % rec._gz_rotulo_funcao())
            if rec.tipo == "outro" and not (rec.descricao or "").strip():
                raise ValidationError(_(
                    "Em \"Outro\", informe a descrição: é o nome que aparece "
                    "no acréscimo do repasse."))
            if rec.tipo == "especialidade" and not rec._gz_funcao_informada():
                raise ValidationError(_(
                    "Informe a especialidade da linha de %s.")
                    % rec.employee_id.name)

    @api.constrains("employee_id", "company_id", "tipo", "forma",
                    "descricao", "vigencia_inicio", "vigencia_fim", "active")
    def _check_gz_sobreposicao(self):
        """Duas linhas da mesma chave com vigência sobreposta: qual vale?

        Ninguém sabe — e o repasse pegaria uma delas em silêncio.
        """
        for rec in self.filtered("active"):
            irmas = self.search([
                ("id", "!=", rec.id),
                ("employee_id", "=", rec.employee_id.id),
                ("company_id", "=", rec.company_id.id),
                ("tipo", "=", rec.tipo),
            ])
            fim = rec.vigencia_fim or date.max
            for outra in irmas:
                if outra._gz_chave() != rec._gz_chave():
                    continue
                if outra.vigencia_inicio <= fim and \
                        (outra.vigencia_fim or date.max) >= rec.vigencia_inicio:
                    raise ValidationError(_(
                        "Já existe um valor para %(funcao)s (%(forma)s) de "
                        "%(nome)s na %(unidade)s com vigência que se "
                        "sobrepõe: %(outra)s, de %(ini)s %(fim)s.\n\nPara "
                        "mudar o valor, use \"Reajustar\" na linha vigente.")
                        % {"funcao": rec._gz_rotulo_funcao(),
                           "forma": dict(FORMAS)[rec.forma].lower(),
                           "nome": rec.employee_id.name,
                           "unidade": rec.company_id.name,
                           "outra": gz_moeda(outra.valor),
                           "ini": outra.vigencia_inicio.strftime("%d/%m/%Y"),
                           "fim": (_("até %s")
                                   % outra.vigencia_fim.strftime("%d/%m/%Y"))
                           if outra.vigencia_fim else _("sem prazo")})

    # ------------------------------------------------------------------
    # Linha já usada não muda
    # ------------------------------------------------------------------
    def _gz_repasses_fechados(self):
        """Repasses apurados ou conferidos que usaram estas linhas."""
        if not self.ids:
            return self.env["gz.repasse"]
        return self.env["gz.repasse"].sudo().search([
            ("gz_valor_ids", "in", self.ids),
            "|", ("state", "!=", "rascunho"), ("gz_ja_apurado", "=", True),
        ])

    def write(self, vals):
        acordo = [c for c in CAMPOS_DO_ACORDO if c in vals]
        if acordo or "vigencia_fim" in vals or vals.get("active") is False:
            for rec in self:
                fechados = rec._gz_repasses_fechados()
                if not fechados:
                    continue
                mudou = [c for c in acordo if not rec._gz_igual(c, vals[c])]
                if mudou:
                    raise UserError(_(
                        "O valor %(linha)s já foi usado no repasse "
                        "%(repasse)s, já apurado. Ele não muda (nem com o repasse reaberto): "
                        "use \"Reajustar\" para encerrá-lo e criar o valor "
                        "novo a partir de uma data.") % {
                            "linha": rec.display_name,
                            "repasse": fechados[:1].display_name})
                if "vigencia_fim" in vals:
                    ultima = max(fechados.mapped("competencia"))
                    novo_fim = fields.Date.to_date(vals["vigencia_fim"])
                    if novo_fim and novo_fim < ultima:
                        raise UserError(_(
                            "O valor %(linha)s pagou o repasse de %(mes)s, "
                            "já apurado. Ele não pode terminar antes de "
                            "%(dia)s.") % {
                                "linha": rec.display_name,
                                "mes": ultima.strftime("%m/%Y"),
                                "dia": ultima.strftime("%d/%m/%Y")})
                if vals.get("active") is False:
                    raise UserError(_(
                        "O valor %s já pagou repasse apurado: não se arquiva. "
                        "Para parar de usar, informe \"Vale até\".")
                        % rec.display_name)
        return super().write(vals)

    def _gz_igual(self, campo, novo):
        """O valor gravado é igual ao que se quer gravar?

        Gravar o mesmo valor de novo (a tela manda o registro inteiro) não é
        mudança, e não pode ser recusado como se fosse.
        """
        self.ensure_one()
        atual = self[campo]
        tipo = self._fields[campo].type
        if tipo == "many2one":
            return atual.id == (getattr(novo, "id", novo) or False)
        if tipo == "date":
            return atual == fields.Date.to_date(novo)
        if tipo == "monetary":
            return not round((atual or 0.0) - (novo or 0.0), 2)
        if tipo == "char":
            return (atual or "") == (novo or "")
        return atual == novo

    @api.ondelete(at_uninstall=False)
    def _unlink_gz_usado(self):
        fechados = self._gz_repasses_fechados()
        if fechados:
            raise UserError(_(
                "Há valor combinado usado em repasse já apurado "
                "(%s). Ele não se apaga: informe \"Vale até\".")
                % fechados[:1].display_name)
        # O acréscimo da linha (num rascunho) sai pelo ORM, que recalcula o
        # líquido e a conferência da nota; o cascade do banco é só a rede.
        self.env["gz.repasse.acrescimo"].sudo().search(
            [("gz_valor_id", "in", self.ids)]).unlink()

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    @api.model
    def valor_vigente(self, employee, company, competencia, tipo,
                      especialidade=None, forma=None):
        """A linha que vale no 1º dia da competência, ou `False`.

        `employee`, `company` e `especialidade` aceitam registro ou id.
        `forma` restringe a uma forma; sem ela, e com mais de uma linha
        vigente (turno e atendimento da mesma especialidade, por exemplo),
        volta a de vigência mais recente.
        """
        competencia = fields.Date.to_date(competencia)
        if not (employee and company and competencia):
            return False
        dia = competencia.replace(day=1)
        dominio = [
            ("employee_id", "=", getattr(employee, "id", employee)),
            ("company_id", "=", getattr(company, "id", company)),
            ("tipo", "=", tipo),
            ("vigencia_inicio", "<=", dia),
            "|", ("vigencia_fim", "=", False), ("vigencia_fim", ">=", dia),
        ]
        if forma:
            dominio.append(("forma", "=", forma))
        if especialidade and "especialidade_id" in self._fields:
            dominio.append(("especialidade_id", "=",
                            getattr(especialidade, "id", especialidade)))
        return self.search(dominio, order="vigencia_inicio desc, id desc",
                           limit=1) or False

    @api.model
    def _gz_vigentes(self, employee, company, competencia):
        """Todas as linhas que valem no 1º dia da competência."""
        dia = fields.Date.to_date(competencia).replace(day=1)
        return self.search([
            ("employee_id", "=", employee.id),
            ("company_id", "=", company.id),
            ("vigencia_inicio", "<=", dia),
            "|", ("vigencia_fim", "=", False), ("vigencia_fim", ">=", dia),
        ])

    @api.model
    def _gz_resumo(self, employee, company, competencia):
        """O que as linhas dizem do repasse de uma unidade num mês.

        Volta `False` quando o profissional não tem linha nenhuma (ativa)
        — aí vale o cadastro, como sempre valeu. Com linhas, volta:

        * `valores`: {campo do repasse: valor} das linhas de especialidade;
        * `modelo`: o modelo de repasse que essas linhas pedem (turno →
          "por turno + atendimento"; só atendimento → "por atendimento";
          só mensal → "mensal"), ou `False` se a unidade só tem mensais à
          parte (direção técnica) — então fica o modelo do cadastro;
        * `mensais`: as linhas que viram acréscimo (direção técnica, outro);
        * `linhas`: todas as linhas usadas.
        """
        if not self.search_count([("employee_id", "=", employee.id)]):
            return False
        linhas = self._gz_vigentes(employee, company, competencia)
        especialidade = linhas.filtered(lambda l: l.tipo == "especialidade")
        valores = {CAMPO_DO_REPASSE[l.forma]: l.valor for l in especialidade}
        formas = set(especialidade.mapped("forma"))
        if "turno" in formas:
            modelo = "fixo_variavel"
        elif "atendimento" in formas:
            modelo = "fixo"
        elif "mensal" in formas:
            modelo = "mensal"
        else:
            modelo = False
        return {
            "valores": valores,
            "modelo": modelo,
            "mensais": linhas - especialidade,
            "linhas": linhas,
        }

    def _gz_vals_acrescimo(self):
        """O acréscimo que esta linha mensal vira no repasse."""
        self.ensure_one()
        return {
            "tipo": ("direcao_tecnica" if self.tipo == "direcao_tecnica"
                     else "outro_acrescimo"),
            "descricao": self._gz_rotulo_funcao(),
            "valor": self.valor,
            "gz_valor_id": self.id,
        }

    def action_gz_reajustar(self):
        """Abre o reajuste para as linhas selecionadas."""
        return {
            "type": "ir.actions.act_window",
            "name": _("Reajustar valores combinados"),
            "res_model": "gz.pj.valor.reajuste",
            "view_mode": "form",
            "target": "new",
            "context": {"default_valor_ids": [(6, 0, self.ids)]},
        }


class HrEmployeePjValor(models.Model):
    _inherit = "hr.employee"

    gz_valor_ids = fields.One2many(
        "gz.pj.valor", "employee_id", string="Valores por unidade",
        groups="hr.group_hr_user",
        help="Valores combinados por unidade, função e vigência. Onde houver "
             "linha vigente, ela vale no repasse daquela unidade; onde não "
             "houver, vale o valor padrão desta aba.")
    gz_valores_aviso = fields.Text(
        string="Diferença entre a tabela e o padrão",
        compute="_compute_gz_valores_aviso", groups="hr.group_hr_user")

    @api.depends("gz_valor_ids.valor", "gz_valor_ids.vigencia_inicio",
                 "gz_valor_ids.vigencia_fim", "gz_valor_ids.active",
                 "gz_valor_turno", "gz_valor_consulta", "gz_valor_mensal")
    def _compute_gz_valores_aviso(self):
        """Só informa: o repasse da unidade usa a linha, não o padrão."""
        for emp in self:
            avisos = []
            dia = hoje(self.env, emp.company_id)
            for linha in emp.gz_valor_ids.filtered(
                    lambda l: l.active and l.tipo == "especialidade"
                    and l._gz_vale_em(dia)).sorted(
                        lambda l: (l.company_id.name or "", l.forma)):
                padrao = emp[CAMPO_DO_CADASTRO[linha.forma]]
                if padrao and round(padrao - linha.valor, 2):
                    avisos.append(_(
                        "%(unidade)s: %(valor)s %(forma)s (padrão do "
                        "cadastro: %(padrao)s)") % {
                            "unidade": linha.company_id.name,
                            "valor": gz_moeda(linha.valor),
                            "forma": dict(FORMAS)[linha.forma].lower(),
                            "padrao": gz_moeda(padrao)})
            emp.gz_valores_aviso = "\n".join(avisos) or False

    def action_gz_ver_valores(self):
        """A tabela do profissional, vigentes e agrupada por unidade."""
        self.ensure_one()
        acao = self.env["ir.actions.act_window"]._for_xml_id(
            "gz_rh_clts_pjs.action_gz_pj_valor")
        acao["domain"] = [("employee_id", "=", self.id)]
        acao["context"] = {"default_employee_id": self.id,
                           "search_default_f_vigentes": 1,
                           "search_default_g_unidade": 1}
        acao["name"] = _("Valores de %s") % self.name
        return acao

    def action_gz_reajustar_valores(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reajustar valores de %s") % self.name,
            "res_model": "gz.pj.valor.reajuste",
            "view_mode": "form",
            "target": "new",
            "context": {"default_employee_id": self.id},
        }


def primeiro_dia_do_proximo_mes(hoje):
    return hoje.replace(day=1) + relativedelta(months=1)
