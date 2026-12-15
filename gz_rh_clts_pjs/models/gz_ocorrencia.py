# -*- coding: utf-8 -*-
"""Ocorrências: o que acontece no mês e vai parar na folha ou no ponto.

POR QUE UM MODELO SÓ
====================
Atestado e bonificação parecem coisas diferentes, e são. Mas têm o
mesmo ciclo: acontecem num dia, referem-se a um funcionário, e alguém
precisa decidir se afetam o pagamento.

Separar em dois modelos duplicaria a tela, o cadastro e a busca — e
quem procura "o que aconteceu com a Maria em setembro" teria que olhar
em dois lugares.

O `tipo` diz o que cada uma faz. É um campo, não uma tabela.

O QUE ELAS NÃO FAZEM
====================
Não calculam nada. Os valores da folha vêm prontos da contabilidade —
a ocorrência registra o FATO para quem apura saber que ele existiu.

Atestado de três dias não vira desconto automático: a lei manda abonar
os quinze primeiros, e o que é abonado ou descontado depende de regra
que a contabilidade aplica. Aqui fica o registro, com o documento
anexado.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class GzRhOcorrencia(models.Model):
    _name = "gz.rh.ocorrencia"
    _description = "Ocorrência de RH"
    _order = "data desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True,
        tracking=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True)

    tipo = fields.Selection(
        [("atestado", "Atestado médico"),
         # Férias e afastamento entram pela importação do PontoWeb e
         # ABONAM o dia — sem eles, férias virava falta e o banco de
         # horas fechava devendo o mês inteiro.
         ("ferias", "Férias"),
         ("afastamento", "Afastamento / Licença"),
         ("falta", "Falta"),
         ("atraso", "Atraso"),
         ("advertencia", "Advertência"),
         ("suspensao", "Suspensão"),
         ("bonificacao", "Bonificação"),
         ("adiantamento", "Adiantamento"),
         ("outro", "Outro")],
        string="Tipo", required=True, tracking=True)

    data = fields.Date(
        string="Data", required=True, tracking=True,
        default=lambda s: fields.Date.today())
    data_fim = fields.Date(
        string="Até",
        help="Só quando a ocorrência cobre mais de um dia — atestado "
             "de três dias, suspensão de dois.")
    dias = fields.Integer(
        string="Dias", compute="_compute_dias", store=True)
    horas = fields.Float(
        string="Horas",
        help="Para atraso e saída antecipada, que não são dia inteiro.")

    valor = fields.Monetary(
        string="Valor", tracking=True,
        help="Bonificação e adiantamento têm valor. Atestado e falta "
             "normalmente não — o desconto, quando há, é calculado na "
             "folha pela contabilidade.")

    descricao = fields.Char(string="Descrição", required=True)
    cid = fields.Char(
        string="CID",
        groups="hr.group_hr_manager",
        help="Só quando o atestado informa. É dado sensível de saúde "
             "(LGPD art. 11) — preencha apenas se necessário para o "
             "afastamento, e visível só para o gerente de RH.")
    anexo_ids = fields.Many2many(
        "ir.attachment", string="Documento",
        help="O atestado, a advertência assinada, o comprovante. "
             "Ocorrência sem documento é palavra contra palavra.")

    afeta_folha = fields.Boolean(
        string="Afeta a folha", compute="_compute_afeta", store=True,
        readonly=False,
        help="Marcado automaticamente pelo tipo, e editável: atestado "
             "acima de 15 dias vira INSS e sai da folha da empresa; "
             "falta justificada não desconta.")
    competencia = fields.Date(
        string="Competência", compute="_compute_competencia", store=True,
        readonly=False,
        help="O mês da folha em que entra. Vem da data e pode ser "
             "movido — ocorrência do dia 30 que chegou depois do "
             "fechamento entra no mês seguinte.")

    display_name = fields.Char(compute="_compute_display_name")

    # ------------------------------------------------------------------
    @api.depends("data", "data_fim")
    def _compute_dias(self):
        for o in self:
            if o.data and o.data_fim:
                o.dias = (o.data_fim - o.data).days + 1
            else:
                o.dias = 1 if o.data else 0

    @api.depends("tipo")
    def _compute_afeta(self):
        """O padrão por tipo, editável.

        Falta e atraso descontam; bonificação e adiantamento entram na
        folha. Atestado NÃO desconta por padrão — a lei manda abonar os
        primeiros quinze dias, e quem apura decide o resto.

        Advertência não afeta pagamento: é registro disciplinar.
        """
        for o in self:
            o.afeta_folha = o.tipo in (
                "falta", "atraso", "bonificacao", "adiantamento",
                "suspensao")

    @api.depends("data")
    def _compute_competencia(self):
        for o in self:
            o.competencia = o.data.replace(day=1) if o.data else False

    @api.depends("employee_id", "tipo", "data")
    def _compute_display_name(self):
        rotulos = dict(self._fields["tipo"].selection)
        for o in self:
            o.display_name = "%s · %s · %s" % (
                o.employee_id.name or "?",
                rotulos.get(o.tipo, o.tipo or "?"),
                o.data.strftime("%d/%m/%Y") if o.data else "?")

    @api.constrains("data", "data_fim")
    def _check_periodo(self):
        for o in self:
            if o.data_fim and o.data and o.data_fim < o.data:
                raise ValidationError(_(
                    "A data final é anterior à inicial."))

    @api.model_create_multi
    def create(self, vals_list):
        """Avisa no chatter quando a ocorrência nasce sem documento.

        Antes estava em `@api.constrains`, que disparava a cada write —
        então toda edição postava o aviso de novo. No create é uma vez.
        Quem anexar depois, o campo `gz_sem_documento` some.
        """
        recs = super().create(vals_list)
        tipos_com_doc = ("atestado", "advertencia", "suspensao")
        rotulos = dict(self._fields["tipo"].selection)
        for o in recs:
            if o.tipo in tipos_com_doc and not o.anexo_ids:
                o.message_post(body=_(
                    "<b>Sem documento anexado.</b> %s sem o papel é "
                    "palavra contra palavra se for questionado."
                ) % rotulos.get(o.tipo, o.tipo))
        return recs

    gz_sem_documento = fields.Boolean(
        string="Falta documento", compute="_compute_sem_documento",
        store=True)

    @api.depends("tipo", "anexo_ids")
    def _compute_sem_documento(self):
        for o in self:
            o.gz_sem_documento = bool(
                o.tipo in ("atestado", "advertencia", "suspensao")
                and not o.anexo_ids)
