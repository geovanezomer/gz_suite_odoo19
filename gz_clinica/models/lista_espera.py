# -*- coding: utf-8 -*-
"""Lista de espera — aproveitar a vaga que cancelou.

**O buraco que isto fecha.** Quando uma consulta é cancelada, a vaga
simplesmente desaparece: ninguém é avisado, ninguém a ocupa, e o horário
fica vazio na agenda de um profissional que está na clínica de qualquer
forma.

Numa clínica pequena isso é a perda mais silenciosa que existe. O custo
já foi pago — sala, recepção, o profissional presente — e a receita
some. E há paciente querendo aquele horário: quem ouviu "só tem vaga em
três semanas" e foi embora.

O ganho aparece na hora: cancelamento com dois dias de antecedência é
tempo de sobra para preencher, desde que alguém saiba a quem ligar.

## Por que não avisar automaticamente

A tentação é disparar WhatsApp para todo mundo da lista assim que a vaga
abre. Não faz isso aqui, e por três razões:

1. **Quem responde primeiro nem sempre é quem deveria ser atendido
   primeiro** — há caso urgente e há quem só quer antecipar.
2. **Dez pessoas avisadas, uma vaga**: nove ficam frustradas e a clínica
   parece desorganizada.
3. **A recepção conhece o contexto.** Ela sabe quem mora perto, quem
   pode vir correndo, quem já remarcou duas vezes.

A ferramenta ordena e apresenta. **Quem decide é a recepção**, com um
clique para registrar o contato e outro para converter em consulta.

## Prioridade

Ordena por, nesta ordem:

1. **urgência** declarada por quem cadastrou;
2. **preferência legal** — idoso, gestante, PcD (Lei 10.048/2000);
3. **espera** — quem está na lista há mais tempo.

Espera sozinha seria injusta com o caso urgente; urgência sozinha faria
a lista virar fila de quem grita mais. A combinação é o que a recepção
faria de cabeça, escrita.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gz_papeis import exige_papel

_logger = logging.getLogger(__name__)

#: Teto de filiais por rodada da rotina de expiração (a rede tem cinco).
MAX_FILIAIS = 100


class GzClinicaListaEspera(models.Model):
    _name = "gz.clinica.lista.espera"
    _description = "Lista de espera por vaga"
    _inherit = ["mail.thread", "mail.activity.mixin",
                "gz.clinica.papeis.mixin"]
    _order = "urgencia desc, preferencial desc, create_date"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, index=True, help="Código do pedido na lista de espera.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)],
        ondelete="cascade", tracking=True, index=True, help="Quem aguarda vaga.")
    telefone = fields.Char(
        related="paciente_id.phone", string="Telefone", readonly=True,
        help="Sem telefone não há como avisar — é o dado que faz a "
             "lista funcionar.")

    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional desejado", tracking=True,
        index=True,
        help="Em branco, aceita qualquer profissional da especialidade — "
             "o que aumenta muito a chance de conseguir vaga.")
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade", index=True, help="Especialidade desejada. Vagas que abrirem nela podem ser oferecidas a quem está na lista.")
    tipo_consulta_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Serviço",
        help="O que será feito. Vai para a consulta criada a partir da "
             "vaga; em branco, vale o serviço da consulta que liberou a "
             "vaga.")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio",
        domain=[("is_convenio", "=", True), ("is_company", "=", True)], help="Convênio do paciente, para oferecer vaga compatível.")

    urgencia = fields.Selection(
        [("0", "Normal"),
         ("1", "Prioritário"),
         ("2", "Urgente")],
        string="Urgência", default="0", required=True, tracking=True,
        help="Prioritário: piora do quadro, retorno atrasado. Urgente: "
             "quadro que não pode esperar a próxima vaga regular.")
    preferencial = fields.Boolean(
        "Atendimento preferencial", compute="_compute_preferencial",
        store=True, readonly=False,
        help="Idoso, gestante ou PcD (Lei 10.048/2000). Calculado pela "
             "idade e ajustável — gestação e deficiência não estão no "
             "cadastro.")

    disponibilidade = fields.Selection(
        [("qualquer", "Qualquer horário"),
         ("manha", "Só manhã"),
         ("tarde", "Só tarde"),
         ("especifico", "Dias específicos")],
        string="Disponibilidade", default="qualquer", required=True,
        help="Restringir reduz a chance de conseguir vaga. A recepção "
             "precisa saber disso na hora de oferecer.")
    observacao_disponibilidade = fields.Char(
        "Detalhe da disponibilidade",
        help="Ex.: 'só depois das 15h', 'não pode às terças'.")

    aceita_qualquer_profissional = fields.Boolean(
        "Aceita outro profissional", default=False,
        help="Quem aceita substituto consegue vaga muito mais rápido.")

    estado = fields.Selection(
        [("aguardando", "Aguardando vaga"),
         ("contatado", "Contatado"),
         ("agendado", "Agendado"),
         ("desistiu", "Desistiu"),
         ("expirado", "Expirado")],
        default="aguardando", required=True, tracking=True, index=True, help="Aguardando, contatado, agendado, desistiu ou expirado.")

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta agendada", readonly=True,
        help="Preenchido quando a espera vira atendimento — é o que "
             "permite medir se a lista funciona.")
    data_limite = fields.Date(
        "Aguardar até", tracking=True,
        help="Depois desta data a espera expira. Sem prazo, a lista "
             "acumula gente que já resolveu em outro lugar e a recepção "
             "liga à toa.")
    tentativas_contato = fields.Integer(
        "Tentativas de contato", default=0, readonly=True, help="Quantas vezes a recepção tentou falar com o paciente.")
    dias_esperando = fields.Integer(
        "Dias esperando", compute="_compute_dias_esperando", help="Dias desde a entrada na lista.")

    observacoes = fields.Text("Observações", help="Preferências de horário e outras informações úteis ao oferecer a vaga.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    @api.depends("paciente_id.data_nascimento")
    def _compute_preferencial(self):
        """60 anos ou mais — Lei 10.048/2000.

        `store=True, readonly=False`: o cálculo dá o padrão, mas
        gestação e deficiência não estão no cadastro e a recepção
        precisa poder marcar.

        "Hoje" é o da filial da espera (`_gz_hoje`), não o do usuário
        (auditoria A-09): no fuso UTC, depois das 21h de Brasília já seria
        amanhã.
        """
        hojes = {}
        for rec in self:
            empresa = rec.company_id
            if empresa.id not in hojes:
                hojes[empresa.id] = empresa._gz_hoje()
            nascimento = rec.paciente_id.data_nascimento
            rec.preferencial = bool(
                nascimento
                and (hojes[empresa.id] - nascimento).days >= 60 * 365)

    @api.depends("create_date")
    def _compute_dias_esperando(self):
        agora = fields.Datetime.now()
        for rec in self:
            rec.dias_esperando = (
                (agora - rec.create_date).days if rec.create_date else 0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.lista.espera") or "Novo"
        return super().create(vals_list)

    # ── Encontrar candidatos para uma vaga ───────────────────────────

    @api.model
    def gz_candidatos_para_vaga(self, consulta, limite=10):
        """Quem pode ocupar a vaga que acabou de abrir.

        Devolve **ordenado por prioridade**, não filtrado a um só: a
        recepção conhece o contexto que o sistema não tem — quem mora
        perto, quem pode vir correndo, quem já remarcou duas vezes.

        O casamento é deliberadamente **frouxo**: melhor oferecer a
        alguém que talvez não sirva do que deixar a vaga morrer. Quem
        recusa custa um telefonema; vaga vazia custa a consulta.
        """
        if not consulta or not consulta.data_hora:
            return self.browse()

        # "Hoje" da filial da vaga, não o do usuário (auditoria A-09).
        hoje = consulta.company_id._gz_hoje()
        dominio = [
            ("estado", "=", "aguardando"),
            ("company_id", "=", consulta.company_id.id),
            "|", ("data_limite", "=", False), ("data_limite", ">=", hoje),
        ]

        # Profissional: quem pediu este, quem não pediu nenhum, ou quem
        # aceita substituto.
        if consulta.profissional_id:
            dominio += [
                "|", "|",
                ("profissional_id", "=", consulta.profissional_id.id),
                ("profissional_id", "=", False),
                ("aceita_qualquer_profissional", "=", True),
            ]

        candidatos = self.search(dominio, limit=limite * 3)
        return candidatos.filtered(
            lambda c: c._gz_horario_serve(consulta.data_hora)
        )[:limite]

    def _gz_horario_serve(self, quando):
        """A disponibilidade declarada comporta este horário?

        `especifico` sempre passa: o detalhe está em texto livre, que o
        sistema não interpreta. Deixar passar e a recepção conferir é
        melhor que filtrar por adivinhação.
        """
        self.ensure_one()
        if self.disponibilidade in ("qualquer", "especifico"):
            return True
        # Hora no fuso da FILIAL, não no do usuário: a recepção com o
        # navegador em UTC veria a vaga das 9h como "tarde".
        hora = self.env["gz.clinica.consulta"]._gz_local(
            quando, self.company_id).hour
        if self.disponibilidade == "manha":
            return hora < 12
        return hora >= 12

    # ── Ações ────────────────────────────────────────────────────────

    @exige_papel("recepcao", "enfermagem", "admin")
    def action_registrar_contato(self):
        """Marca que ligou, sem prometer resultado.

        Contar tentativas importa: três ligações sem resposta é sinal
        de que o telefone mudou ou o paciente resolveu em outro lugar —
        e continuar tentando gasta a recepção.
        """
        self.ensure_one()
        self.write({
            "estado": "contatado",
            "tentativas_contato": self.tentativas_contato + 1,
        })
        self.message_post(body=_(
            "📞 Contato registrado (%(n)sª tentativa) por %(user)s."
        ) % {"n": self.tentativas_contato, "user": self.env.user.name})
        if self.tentativas_contato >= 3:
            self.message_post(body=_(
                "⚠ Três tentativas sem sucesso. Confira o telefone ou "
                "considere encerrar a espera — continuar tentando "
                "consome a recepção sem retorno."))
        return True

    @exige_papel("recepcao", "admin")
    def action_agendar_nesta_vaga(self):
        """Converte a espera em consulta, na vaga informada.

        O id da consulta cancelada vem no contexto. Reagendar aqui em
        vez de mandar a recepção abrir a agenda é o ponto da
        ferramenta: dois cliques em vez de sair, procurar e voltar.
        """
        self.ensure_one()
        consulta_id = self.env.context.get("gz_vaga_consulta_id")
        if not consulta_id:
            raise UserError(_(
                "Nenhuma vaga informada.\n\nUse esta ação a partir da "
                "consulta cancelada, pelo botão 'Oferecer vaga'."))

        vaga = self.env["gz.clinica.consulta"].browse(consulta_id).exists()
        if not vaga:
            raise UserError(_("A vaga informada já não existe."))

        vals = {
            "paciente_id": self.paciente_id.id,
            "profissional_id": vaga.profissional_id.id,
            "consultorio_id": vaga.consultorio_id.id,
            "data_hora": vaga.data_hora,
            "duracao_minutos": vaga.duracao_minutos,
            "tipo_consulta_id": (self.tipo_consulta_id.id
                                 or vaga.tipo_consulta_id.id),
            "estado": "agendada",
            "company_id": self.company_id.id,
            # Canal próprio: é o que mede quantas vagas a lista salva.
            "gz_canal": "lista_espera",
        }
        # Só quando a espera traz o convênio. `convenio_id: False`
        # explícito quer dizer "particular" no modelo da consulta, e
        # impediria o convênio do paciente de ser achado sozinho.
        if self.convenio_id:
            vals["convenio_id"] = self.convenio_id.id
        nova = self.env["gz.clinica.consulta"].create(vals)
        self.write({"estado": "agendado", "consulta_id": nova.id})
        self.message_post(body=_(
            "✅ Agendado em %(quando)s, na vaga liberada por "
            "cancelamento. Espera de %(dias)s dia(s)."
        ) % {"quando": nova._gz_quando_texto(vaga.data_hora),
             "dias": self.dias_esperando})
        nova.message_post(body=_(
            "Vaga preenchida pela lista de espera (%s)."
        ) % self.name)
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.clinica.consulta",
            "res_id": nova.id,
            "view_mode": "form",
        }

    @exige_papel("recepcao", "admin")
    def action_desistiu(self):
        self.ensure_one()
        self.write({"estado": "desistiu"})
        return True

    @api.model
    def _cron_expirar(self, limite=500):
        """Espera vencida sai da lista.

        Sem isto a lista acumula quem já resolveu em outro lugar, e a
        recepção liga à toa — o que faz ela parar de usar a lista.

        Laço por filial, com o "hoje" DELA (`_gz_hoje`, auditoria A-09):
        a rotina roda sem fuso de usuário, e `context_today` dava a data
        UTC — depois das 21h de Brasília, a espera com prazo até hoje
        expirava um dia antes. Teto `limite` por filial e savepoint por
        filial: uma com problema não trava as demais.
        """
        expiradas = 0
        empresas = self.env["res.company"].sudo().search(
            [], order="id", limit=MAX_FILIAIS)
        for empresa in empresas:
            vencidas = self.search([
                ("company_id", "=", empresa.id),
                ("estado", "in", ("aguardando", "contatado")),
                ("data_limite", "!=", False),
                ("data_limite", "<", empresa._gz_hoje()),
            ], limit=limite)
            if not vencidas:
                continue
            try:
                with self.env.cr.savepoint():
                    vencidas.write({"estado": "expirado"})
                expiradas += len(vencidas)
            except Exception:  # noqa: BLE001 — uma filial não trava as demais
                _logger.exception(
                    "GZ clínica: falha ao expirar a lista de espera da "
                    "filial %s", empresa.id)
        if expiradas:
            _logger.info("GZ clínica: %s espera(s) expirada(s).", expiradas)
        return expiradas


class GzClinicaConsultaVaga(models.Model):
    """Oferecer a vaga quando a consulta é cancelada."""

    _inherit = "gz.clinica.consulta"

    gz_espera_ids = fields.One2many(
        "gz.clinica.lista.espera", "consulta_id",
        string="Origem na lista de espera", readonly=True, help="Pedidos da lista de espera atendidos com esta vaga.")
    gz_candidatos_espera = fields.Integer(
        "Candidatos na espera", compute="_compute_gz_candidatos_espera",
        help="Quantos pacientes da lista poderiam ocupar este horário.")

    @api.depends("estado", "data_hora", "profissional_id")
    def _compute_gz_candidatos_espera(self):
        """Só calcula para consulta cancelada — é quando a vaga existe.

        Calcular para toda consulta faria uma busca por linha em
        listagem de agenda, que é a tela mais aberta do módulo.
        """
        self.gz_candidatos_espera = 0
        canceladas = self.filtered(
            lambda c: c.estado in ("cancelada", "falta") and c.data_hora)
        if not canceladas:
            return
        Espera = self.env["gz.clinica.lista.espera"]
        for consulta in canceladas:
            consulta.gz_candidatos_espera = len(
                Espera.gz_candidatos_para_vaga(consulta))

    @exige_papel("recepcao", "admin")
    def action_gz_oferecer_vaga(self):
        """Abre a lista de espera ordenada, para esta vaga.

        Não avisa ninguém automaticamente. Dez pessoas avisadas para uma
        vaga produz nove frustradas e uma clínica que parece
        desorganizada — e quem responde primeiro nem sempre é quem
        deveria ser atendido primeiro.
        """
        self.ensure_one()
        if self.estado not in ("cancelada", "falta"):
            raise UserError(_(
                "Só faz sentido oferecer vaga de consulta cancelada ou "
                "com falta.\n\nEsta está em '%s'."
            ) % dict(self._fields["estado"].selection).get(
                self.estado, self.estado))

        candidatos = self.env["gz.clinica.lista.espera"] \
            .gz_candidatos_para_vaga(self)
        if not candidatos:
            raise UserError(_(
                "Não há ninguém na lista de espera para este horário.\n\n"
                "Vale conferir se há pacientes aguardando com "
                "disponibilidade mais restrita — quem aceita qualquer "
                "horário e qualquer profissional aparece aqui primeiro."))

        return {
            "type": "ir.actions.act_window",
            "name": _("Oferecer vaga de %s") % self._gz_quando_texto(
                self.data_hora),
            "res_model": "gz.clinica.lista.espera",
            "view_mode": "list,form",
            "domain": [("id", "in", candidatos.ids)],
            "context": {"gz_vaga_consulta_id": self.id},
        }
