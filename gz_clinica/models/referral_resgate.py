# -*- coding: utf-8 -*-
"""Indicação, catálogo de recompensas e resgate.

O ciclo completo: alguém indica → o indicado vira paciente → pontos
creditados → trocados por exame ou desconto → voucher que a recepção
baixa no atendimento.

## O que os módulos de mercado erram aqui

Os quatro examinados creditam **no cadastro**. Cadastro que não vira
paciente é custo, não resultado — e é exatamente o que alguém explora
quando descobre que ganha ponto por cadastrar nomes.

Aqui o crédito é configurável em **dois momentos**: cadastro e primeira
consulta. A clínica decide se paga na promessa, na entrega, ou em ambas
com valores diferentes. Nenhum dos módulos de referência oferece essa
distinção.

## Voucher, não desconto automático

Resgate gera um **voucher com validade**, que a recepção baixa no
atendimento. Não aplica desconto sozinho.

Três razões: a agenda tem capacidade finita e resgate automático não
consulta; o paciente precisa poder desistir antes de usar; e desconto
que aparece sozinho na fatura é o tipo de coisa que ninguém consegue
explicar seis meses depois.
"""
import logging
import secrets
import string

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .gz_papeis import exige_papel

_logger = logging.getLogger(__name__)

ALFABETO_VOUCHER = "".join(
    c for c in string.ascii_uppercase + string.digits
    if c not in "OI L01")


class GzClinicaIndicacao(models.Model):
    """Vínculo entre quem indicou e quem foi indicado.

    Modelo próprio em vez de campo no parceiro porque a indicação tem
    **estado e história**: foi cadastrada, virou paciente, fez a
    primeira consulta, ou desistiu. Campo guardaria só o último passo.
    """

    _name = "gz.clinica.indicacao"
    _description = "Indicação de paciente"
    _inherit = ["mail.thread", "gz.clinica.papeis.mixin"]
    _order = "create_date desc"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, index=True, help="Número da indicação.")
    indicador_id = fields.Many2one(
        "res.partner", string="Quem indicou", required=True, index=True,
        ondelete="restrict", tracking=True, help="Associado que fez a indicação e recebe os pontos.")
    indicado_id = fields.Many2one(
        "res.partner", string="Indicado", index=True, ondelete="set null",
        tracking=True,
        help="Preenchido quando o indicado vira cadastro. Em branco "
             "significa indicação registrada e ainda não concretizada.")
    indicado_nome = fields.Char(
        "Nome do indicado", tracking=True,
        help="Quando ainda não há cadastro. É o que a recepção tem para "
             "reconhecer a pessoa quando ela aparecer.")
    indicado_telefone = fields.Char("Telefone do indicado", help="Contato do indicado para a recepção.")

    tipo = fields.Selection(
        [("dependente", "Dependente do titular"),
         ("externo", "Indicação externa")],
        string="Tipo", required=True, default="dependente", index=True,
        tracking=True,
        help="Dependente entra no plano do titular. Externo é gente de "
             "fora que virou paciente por indicação dele.")

    estado = fields.Selection(
        [("registrada", "Registrada"),
         ("confirmada", "Confirmada"),
         ("atendida", "Primeira consulta feita"),
         ("cancelada", "Cancelada")],
        default="registrada", required=True, index=True, tracking=True,
        help="Registrada: alguém informou. Confirmada: virou cadastro. "
             "Atendida: fez a primeira consulta.")

    origem = fields.Selection(
        [("portal", "Portal do paciente"),
         ("link", "Link de indicação"),
         ("recepcao", "Informado na recepção"),
         ("importacao", "Importação"),
         ("autoatendimento", "Autoatendimento (página do site)")],
        string="Origem", default="recepcao", required=True,
        help="Onde a indicação nasceu. Permite saber qual canal funciona.")

    pontos_creditados = fields.Integer(
        "Pontos creditados", compute="_compute_pontos_creditados",
        help="Somado dos movimentos ligados a esta indicação.")
    movimento_ids = fields.One2many(
        "gz.clinica.ponto.movimento", "indicacao_id",
        string="Movimentos gerados", readonly=True, help="Pontos gerados por esta indicação.")

    observacoes = fields.Text("Observações", help="Observações da indicação.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    _indicado_unico = models.Constraint(
        "unique(indicado_id, company_id)",
        "Este paciente já foi registrado como indicado. Cada pessoa "
        "conta uma vez — senão dois titulares reivindicariam a mesma.")

    @api.depends("movimento_ids.pontos")
    def _compute_pontos_creditados(self):
        for rec in self:
            rec.pontos_creditados = sum(
                m.pontos for m in rec.movimento_ids if m.pontos > 0)

    @api.constrains("indicador_id", "indicado_id")
    def _check_nao_indica_a_si_mesmo(self):
        """Ninguém se indica.

        Parece óbvio, e é o primeiro teste que alguém faz num programa
        de pontos.
        """
        for rec in self:
            if rec.indicado_id and rec.indicado_id == rec.indicador_id:
                raise ValidationError(_(
                    "Um paciente não pode indicar a si mesmo."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.indicacao") or "Novo"
        return super().create(vals_list)

    # ── Fluxo ────────────────────────────────────────────────────────

    @exige_papel("recepcao", "admin")
    def action_confirmar(self):
        """O indicado virou cadastro — credita o evento de cadastro."""
        for rec in self:
            if not rec.indicado_id:
                raise UserError(_(
                    "Informe o cadastro do indicado antes de "
                    "confirmar.\n\nSem o vínculo, não há como saber se "
                    "a pessoa realmente veio — e o ponto viraria "
                    "crédito por promessa."))
            rec.estado = "confirmada"
            codigo = ("dependente" if rec.tipo == "dependente"
                      else "indicacao")
            movimento = rec.indicador_id.gz_creditar_pontos(
                codigo,
                _("Indicação de %s") % rec.indicado_id.display_name,
                indicacao=rec)
            if movimento:
                rec.message_post(body=_(
                    "✅ %(pontos)s ponto(s) creditados a %(quem)s."
                ) % {"pontos": movimento.pontos,
                     "quem": rec.indicador_id.display_name})
            else:
                rec.message_post(body=_(
                    "Indicação confirmada, sem crédito de pontos — o "
                    "programa pode estar desligado, sem regra vigente, "
                    "ou o indicador atingiu o limite."))
        return True

    @api.private
    def gz_marcar_atendida(self):
        """Primeira consulta do indicado — pode gerar crédito extra.

        Chamado pelo gatilho da consulta, não pela recepção: é o sistema
        que sabe quando a primeira consulta aconteceu.
        """
        for rec in self.filtered(lambda r: r.estado == "confirmada"):
            rec.estado = "atendida"
            movimento = rec.indicador_id.gz_creditar_pontos(
                "primeira_consulta",
                _("Primeira consulta de %s")
                % rec.indicado_id.display_name,
                indicacao=rec)
            if movimento:
                rec.message_post(body=_(
                    "🎯 %s ponto(s) extras — o indicado foi atendido."
                ) % movimento.pontos)
        return True

    @exige_papel("recepcao", "admin")
    def action_cancelar(self):
        """Cancela e ESTORNA o que foi creditado.

        Estorno, não exclusão: some o efeito, permanece o registro de
        que houve. Se o dependente saiu do plano no mês seguinte, o
        ponto volta — mas o histórico explica.
        """
        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        for rec in self:
            creditos = rec.movimento_ids.filtered(
                lambda m: m.tipo == "credito" and m.saldo_restante > 0)
            for credito in creditos:
                Mov.create({
                    "indicador_id": credito.indicador_id.id,
                    "pontos": -credito.saldo_restante,
                    "tipo": "estorno",
                    "descricao": _("Estorno — indicação %s cancelada")
                    % rec.name,
                    "indicacao_id": rec.id,
                    "company_id": credito.company_id.id,
                })
                credito.write({"saldo_restante": 0})
            rec.estado = "cancelada"
            if creditos:
                rec.message_post(body=_(
                    "↩ Pontos estornados: a indicação foi cancelada."))
        return True


class GzClinicaRecompensa(models.Model):
    """Catálogo do que o ponto compra.

    Tabela, não constante: quanto vale um hemograma em pontos é decisão
    da clínica, e decisão que muda quando o programa não estiver dando
    o resultado esperado.
    """

    _name = "gz.clinica.recompensa"
    _description = "Recompensa resgatável com pontos"
    _order = "sequence, pontos"

    name = fields.Char("Recompensa", required=True, translate=True, help="Nome da recompensa no catálogo do portal.")
    tipo = fields.Selection(
        [("procedimento", "Procedimento ou exame"),
         ("desconto_percentual", "Desconto percentual"),
         ("desconto_valor", "Desconto em valor"),
         ("outro", "Outro")],
        string="Tipo", required=True, default="procedimento", help="Procedimento, desconto em % ou em R$, ou outro.")
    pontos = fields.Integer(
        "Custa (pontos)", required=True,
        help="Quantos pontos o paciente troca por isto.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento",
        help="Qual exame ou procedimento o voucher dá direito.")
    desconto_percentual = fields.Float(
        "Desconto (%)", digits=(5, 2), help="Desconto aplicado ao usar o voucher.")
    desconto_valor = fields.Monetary("Desconto (R$)", help="Desconto em reais ao usar o voucher.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id)

    validade_dias = fields.Integer(
        "Voucher válido por (dias)", default=90,
        help="Voucher sem prazo vira passivo eterno — e a clínica "
             "descobre em dois anos que deve trezentos exames.")
    limite_mensal = fields.Integer(
        "Máximo por mês", default=0,
        help="Zero = sem limite. A agenda tem capacidade finita, e "
             "resgate não a consulta.")
    limite_por_paciente = fields.Integer(
        "Máximo por paciente", default=0,
        help="Zero = sem limite. Evita que uma pessoa esgote o mês.")

    descricao = fields.Html(
        "Descrição", translate=True,
        help="O que o paciente lê no portal. Diga o que está incluído e "
             "o que não está — voucher que decepciona custa mais que o "
             "exame que ele daria.")
    imagem = fields.Image("Imagem", max_width=512, max_height=512, help="Imagem exibida no catálogo.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    disponivel_portal = fields.Boolean(
        "Visível no portal", default=True,
        help="Desmarque para recompensa que só a recepção oferece.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    @api.constrains("pontos")
    def _check_pontos(self):
        for rec in self:
            if rec.pontos <= 0:
                raise ValidationError(_(
                    "A recompensa '%s' precisa custar pelo menos 1 "
                    "ponto. Recompensa grátis não é recompensa — é "
                    "cortesia, e cortesia se dá pela recepção."
                ) % rec.name)

    @api.private
    def gz_disponivel_para(self, paciente):
        """Este paciente pode resgatar isto agora?

        Devolve ``(pode, motivo)``. O motivo é o que aparece no portal —
        "indisponível" sem explicação faz o paciente ligar para a
        recepção, que é o custo que o portal deveria evitar.
        """
        self.ensure_one()
        if paciente.gz_pontos_saldo < self.pontos:
            return False, _(
                "Faltam %s ponto(s)."
            ) % (self.pontos - paciente.gz_pontos_saldo)

        Resgate = self.env["gz.clinica.resgate"].sudo()
        hoje = fields.Date.context_today(self)
        inicio_mes = hoje.replace(day=1)

        if self.limite_mensal:
            no_mes = Resgate.search_count([
                ("recompensa_id", "=", self.id),
                ("estado", "!=", "cancelado"),
                ("data", ">=", inicio_mes)])
            if no_mes >= self.limite_mensal:
                return False, _(
                    "Esgotado neste mês. Volte no dia 1º.")

        if self.limite_por_paciente:
            do_paciente = Resgate.search_count([
                ("recompensa_id", "=", self.id),
                ("paciente_id", "=", paciente.id),
                ("estado", "!=", "cancelado")])
            if do_paciente >= self.limite_por_paciente:
                return False, _(
                    "Você já resgatou esta recompensa o máximo de vezes "
                    "permitido.")

        return True, ""


class GzClinicaResgate(models.Model):
    """Voucher gerado ao trocar pontos.

    **Não aplica desconto sozinho.** A recepção baixa no atendimento, e
    isso é deliberado: a agenda tem capacidade finita e resgate
    automático não a consulta; o paciente precisa poder desistir antes
    de usar; e desconto que aparece sozinho na fatura é o tipo de coisa
    que ninguém explica seis meses depois.
    """

    _name = "gz.clinica.resgate"
    _description = "Resgate de pontos"
    _inherit = ["mail.thread", "gz.clinica.papeis.mixin"]
    _order = "data desc"

    name = fields.Char(
        "Voucher", default="Novo", readonly=True, copy=False, index=True,
        help="Código que o paciente apresenta na recepção.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True, index=True,
        ondelete="restrict", tracking=True, help="Associado que resgatou.")
    recompensa_id = fields.Many2one(
        "gz.clinica.recompensa", string="Recompensa", required=True,
        ondelete="restrict", tracking=True, help="Recompensa resgatada.")
    pontos = fields.Integer(
        "Pontos gastos", required=True, readonly=True,
        help="Gravado no resgate: se a recompensa mudar de preço "
             "depois, o voucher mantém o que custou.")

    data = fields.Datetime(
        "Resgatado em", default=fields.Datetime.now, required=True,
        readonly=True, help="Quando foi resgatada.")
    valido_ate = fields.Date("Válido até", readonly=True, index=True, help="O voucher vence nesta data.")
    utilizado_em = fields.Datetime("Utilizado em", readonly=True, help="Quando o voucher foi usado.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Usado na consulta", readonly=True, help="Atendimento em que o voucher foi usado.")

    estado = fields.Selection(
        [("disponivel", "Disponível"),
         ("utilizado", "Utilizado"),
         ("expirado", "Expirado"),
         ("cancelado", "Cancelado")],
        default="disponivel", required=True, index=True, tracking=True, help="Disponível, utilizado, expirado ou cancelado.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    @api.private
    @api.model
    def gz_resgatar(self, paciente, recompensa):
        """Troca pontos por voucher.

        Consome os créditos em **FIFO** — o mais antigo primeiro. Sem
        isso, o paciente perderia por vencimento pontos que poderia ter
        gasto, e a culpa seria do sistema.
        """
        pode, motivo = recompensa.gz_disponivel_para(paciente)
        if not pode:
            raise UserError(motivo)

        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        resgate = self.sudo().create({
            "paciente_id": paciente.id,
            "recompensa_id": recompensa.id,
            "pontos": recompensa.pontos,
            "valido_ate": fields.Date.add(
                fields.Date.context_today(self),
                days=recompensa.validade_dias or 90),
            "company_id": (paciente.company_id or self.env.company).id,
        })

        Mov.create({
            "indicador_id": paciente.id,
            "pontos": -recompensa.pontos,
            "tipo": "resgate",
            "descricao": _("Resgate: %s") % recompensa.name,
            "resgate_id": resgate.id,
            "company_id": resgate.company_id.id,
        })

        self._gz_consumir_fifo(paciente, recompensa.pontos)

        resgate.message_post(body=_(
            "🎁 Voucher gerado. Apresente o código <b>%(codigo)s</b> na "
            "recepção até %(prazo)s."
        ) % {"codigo": resgate.name, "prazo": resgate.valido_ate})
        return resgate

    @api.model
    def _gz_consumir_fifo(self, paciente, pontos):
        """Consome os créditos mais próximos de vencer, primeiro.

        **Dois defeitos que a primeira versão tinha:**

        1. *`order="valido_ate asc"` põe NULL na frente.* No PostgreSQL,
           `NULL` ordena ANTES em `ASC` — e crédito sem validade (o caso
           do estorno de voucher cancelado) seria consumido antes de um
           que vence amanhã. O paciente perderia por vencimento pontos
           que o sistema poderia ter gasto, que é exatamente o que o
           FIFO existe para evitar.

           `valido_ate IS NULL` na ordenação empurra os sem prazo para
           o fim, onde devem estar: quem não vence pode esperar.

        2. *Uma escrita por crédito.* `gz_pontos_saldo` é `store=True` e
           recomputa em cascata — oito créditos parciais eram oito
           recomputações do mesmo saldo. Agora as escritas são agrupadas
           por valor consumido.
        """
        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        creditos = Mov.search([
            ("indicador_id", "=", paciente.id),
            ("tipo", "=", "credito"),
            ("expirado", "=", False),
            ("saldo_restante", ">", 0),
        ])

        # Ordenação em PYTHON, não no `order` do `search`.
        #
        # Tentei `order="valido_ate IS NULL, valido_ate asc"` — o ORM
        # recusa: `"Pedido" inválido especificado`. O `order` do Odoo
        # aceita nomes de campo com asc/desc, não expressão SQL.
        #
        # E a ordenação importa: no PostgreSQL `NULL` vem ANTES em
        # `ASC`, então um crédito sem validade (o estorno de voucher
        # cancelado) seria consumido antes de um que vence amanhã — e o
        # que vence amanhã expiraria sem uso, que é exatamente o que o
        # FIFO existe para evitar.
        #
        # `(valido_ate is None, valido_ate)` põe os sem prazo no fim:
        # `False < True` em Python, então quem TEM prazo vem primeiro.
        creditos = creditos.sorted(
            key=lambda c: (c.valido_ate is False, c.valido_ate or "",
                           c.data))

        restante = pontos
        por_novo_saldo = {}
        for credito in creditos:
            if restante <= 0:
                break
            usa = min(credito.saldo_restante, restante)
            por_novo_saldo.setdefault(
                credito.saldo_restante - usa, Mov)
            por_novo_saldo[credito.saldo_restante - usa] |= credito
            restante -= usa

        for novo_saldo, conjunto in por_novo_saldo.items():
            conjunto.write({"saldo_restante": novo_saldo})

        if restante > 0:
            # Não deveria acontecer: `gz_disponivel_para` já conferiu o
            # saldo. Se acontecer, o extrato e o saldo divergiram — e
            # seguir em silêncio deixaria o paciente com voucher que os
            # pontos não cobrem.
            raise UserError(_(
                "Saldo insuficiente ao consumir os pontos: faltaram "
                "%(faltou)s de %(total)s.\n\nIsto indica divergência "
                "entre o saldo e o extrato — avise o suporte, e não "
                "repita a operação."
            ) % {"faltou": restante, "total": pontos})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self._gz_novo_voucher()
        return super().create(vals_list)

    @api.model
    def _gz_novo_voucher(self, tamanho=8):
        """Código ditável, como o de indicação — sem 0/O e 1/I/L."""
        for _tentativa in range(10):
            codigo = "GZ" + "".join(
                secrets.choice(ALFABETO_VOUCHER) for _i in range(tamanho))
            if not self.sudo().search_count([("name", "=", codigo)]):
                return codigo
        raise UserError(_("Não foi possível gerar um voucher único."))

    @exige_papel("recepcao", "medico", "dentista", "admin")
    def action_utilizar(self):
        """Baixa o voucher no atendimento."""
        self.ensure_one()
        if self.estado != "disponivel":
            raise UserError(_(
                "Este voucher está '%s' e não pode ser utilizado."
            ) % dict(self._fields["estado"].selection).get(
                self.estado, self.estado))
        hoje = fields.Date.context_today(self)
        if self.valido_ate and self.valido_ate < hoje:
            raise UserError(_(
                "Voucher vencido em %s.\n\nOs pontos NÃO voltam "
                "automaticamente — se for caso de exceção, a recepção "
                "pode lançar um crédito manual explicando o motivo."
            ) % self.valido_ate)
        self.write({
            "estado": "utilizado",
            "utilizado_em": fields.Datetime.now(),
            "consulta_id": self.env.context.get("gz_consulta_id", False),
        })
        return True

    @exige_papel("recepcao", "admin")
    def action_cancelar(self):
        """Cancela e devolve os pontos.

        Devolve como crédito NOVO, com validade nova — não ressuscita os
        créditos consumidos. Ressuscitar exigiria reconstituir o FIFO, e
        o resultado seria pontos com validades misturadas que ninguém
        consegue explicar.
        """
        self.ensure_one()
        if self.estado == "utilizado":
            raise UserError(_(
                "Voucher já utilizado não pode ser cancelado. O serviço "
                "foi prestado."))
        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        company = self.company_id
        Mov.create({
            "indicador_id": self.paciente_id.id,
            "pontos": self.pontos,
            "tipo": "estorno",
            "descricao": _("Devolução — voucher %s cancelado") % self.name,
            "resgate_id": self.id,
            "valido_ate": fields.Date.add(
                fields.Date.context_today(self),
                months=company.gz_referral_validade_meses or 12),
            "saldo_restante": self.pontos,
            "company_id": company.id,
        })
        self.estado = "cancelado"
        self.message_post(body=_(
            "↩ Voucher cancelado. %s ponto(s) devolvidos com nova "
            "validade.") % self.pontos)
        return True

    @api.model
    def _cron_expirar(self):
        """Voucher vencido sai de disponível.

        Sem isto, o paciente aparece com voucher velho e a recepção
        descobre na hora — que é o pior momento.
        """
        hoje = fields.Date.context_today(self)
        vencidos = self.search([
            ("estado", "=", "disponivel"),
            ("valido_ate", "!=", False),
            ("valido_ate", "<", hoje),
        ], limit=500)
        if vencidos:
            vencidos.write({"estado": "expirado"})
            _logger.info("GZ referral: %s voucher(s) expirado(s).",
                         len(vencidos))
        return len(vencidos)
