# -*- coding: utf-8 -*-
"""Classificação do agendamento (upgrade clínico, 12/10/2026).

Duas perguntas diferentes, dois campos diferentes (decisões D1 e D1b):

* **Tipo de agendamento** (`tipo_visita`) — COMO a consulta foi marcada:
  consulta, retorno, urgência, encaixe, teleatendimento ou sessão de
  procedimento. Mantém o nome técnico antigo: ele já é parâmetro da
  ferramenta do MCP, filtro da régua do WhatsApp e campo da API da
  recepção, e trocar o nome obrigaria a migrar coluna e contratos.
* **Serviço** (`tipo_consulta_id`) — O QUE será feito: guarda duração,
  preço e área (médica ou odontológica).

E três dados que acompanham a marcação, gravados no MODELO para valerem em
toda porta de entrada (tela, portal, app, extensão, assistente, lista de
espera), e não só no `onchange` da tela:

* **Encaixe** (`is_encaixe`) é DERIVADO do tipo (D1c): uma verdade só. Fica
  gravado e editável porque as APIs da recepção e do MCP mandam
  `is_encaixe=True` — o inverso troca o tipo para "encaixe".
* **Origem** (`gz_canal`) — por onde a consulta entrou. O padrão vem do
  contexto `gz_canal`; sem ele, usuário share (portal e as APIs públicas,
  que operam como público) é "portal" e os demais, "recepção". As
  consultas anteriores ao upgrade ficam vazias ("não informado").
* **Especialidade do atendimento** (`gz_especialidade_id`) — congelada:
  depende SÓ de `profissional_id`, então trocar a especialidade no cadastro
  do profissional não reescreve o histórico.

Serviço e duração:

* o serviço não informado vem do **serviço padrão do profissional**; sem
  ele, do primeiro serviço da área dele (dentista → odontológico). Portal,
  app e assistente não precisam conhecer id de serviço, e a consulta do
  dentista deixa de sair "MED" (A10). É aqui, no `create` deste arquivo,
  porque o prefixo MED/ODO é decidido no `create` de `consulta.py`, que
  roda DEPOIS deste (este arquivo é importado logo após `consulta`);
* a duração vem do serviço (A11): a grade oferece a vaga pela duração do
  serviço, e gravar 30 minutos vendia uma vaga de 45 como 30.

Teleatendimento não ocupa sala: a sala é limpa no `create`/`write`, e por
isso não há conflito de consultório. O link da sala virtual é da clínica,
nunca gerado pelo Google Meet.

ORDEM DE IMPORT: logo depois de `consulta` (faz `_inherit` dela). Os
campos são lidos por computes e constraints de arquivos que carregam
depois (`consulta_agenda`, `consulta_faturamento`...); o Odoo resolve os
`@api.depends` só no fim da montagem do registry, então basta que o campo
exista no modelo final.
"""
from odoo import api, fields, models

from .gz_selecoes import CANAIS, TIPOS_AGENDAMENTO


class ConsultaTipo(models.Model):
    _inherit = "gz.clinica.consulta"

    # ── Tipo de agendamento (movido de consulta.py) ─────────────────────
    tipo_visita = fields.Selection(
        TIPOS_AGENDAMENTO,
        string="Tipo de agendamento",
        default="consulta",
        required=True,
        help="Como a consulta foi marcada: consulta, retorno, urgência, "
             "encaixe, teleatendimento ou sessão de procedimento. O "
             "serviço (o que será feito) é outro campo.")

    # ── Encaixe: derivado do tipo (D1c) ─────────────────────────────────
    is_encaixe = fields.Boolean(
        "Encaixe (fora da agenda)",
        compute="_compute_is_encaixe",
        inverse="_inverse_is_encaixe",
        store=True,
        readonly=False,
        copy=False,
        tracking=True,
        help=(
            "Igual a escolher o tipo de agendamento \"Encaixe\": marcar "
            "aqui troca o tipo, e desmarcar volta para \"Consulta\". "
            "Permite agendar fora da disponibilidade semanal do "
            "profissional (ex.: urgência, retorno rápido no fim do "
            "expediente), com o motivo registrado.\n\n"
            "O encaixe NÃO libera: profissional ausente (férias/licença), "
            "conflito de horário com outra consulta do mesmo profissional, "
            "nem consultório ocupado. Essas continuam bloqueadas."
        ),
    )

    # ── Serviço (movido de consulta.py, com o padrão) ───────────────────
    tipo_consulta_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Serviço", required=True,
        default=lambda self: self._gz_tipo_consulta_padrao(),
        help="O que será feito: define a duração, o preço de referência e "
             "a área (médica ou odontológica). Sem informar, vale o serviço "
             "padrão do profissional; sem ele, o primeiro serviço da área "
             "do profissional.",
    )

    # ── Duração: vem do serviço (A11) ───────────────────────────────────
    duracao_minutos = fields.Integer(
        "Duração (minutos)",
        compute="_compute_duracao_minutos",
        store=True,
        precompute=True,
        readonly=False,
        copy=True,
        help="Tempo reservado na agenda. Vem da duração padrão do serviço "
             "(ou do serviço padrão do profissional; sem nenhum dos dois, "
             "30 minutos). Pode ser ajustada: o valor informado vale, e "
             "trocar o serviço traz a duração dele.")

    # ── Origem, especialidade e sala virtual ────────────────────────────
    gz_canal = fields.Selection(
        CANAIS, string="Origem", index=True,
        default=lambda self: self._default_gz_canal(),
        help="Por onde a consulta foi marcada: recepção, telefone, "
             "WhatsApp (extensão), portal, aplicativo, assistente (MCP) ou "
             "lista de espera. Preenchida sozinha pela porta de entrada. "
             "Vazia nas consultas anteriores a 12/10/2026 (não informado).")
    gz_especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade do atendimento",
        compute="_compute_gz_especialidade_id", store=True, readonly=False,
        help="Especialidade do profissional no momento do agendamento. "
             "Fica congelada: trocar a especialidade no cadastro do "
             "profissional não muda o histórico. Trocar o profissional da "
             "consulta traz a especialidade dele.")
    gz_teleatendimento_link = fields.Char(
        string="Link do teleatendimento",
        help="Endereço da sala virtual do teleatendimento, enviado ao "
             "paciente. Nunca é gerado pelo Google Meet: a sala é da "
             "clínica.")

    # ── Padrões ─────────────────────────────────────────────────────────
    @api.model
    def _gz_tipo_consulta_padrao(self):
        """Primeiro serviço cadastrado: o padrão da TELA, antes de haver
        profissional escolhido.

        O campo é required=True e não tinha default. Consequências que
        só apareceram quando a API e os testes passaram a criar consulta
        por código:

        * a API do app quebrava com NotNullViolation se o cliente não
          mandasse o id — um dado de tabela interna que ele não deveria
          precisar conhecer;
        * treze fixtures de teste morriam antes de chegar à verificação;
        * e na recepção, toda consulta exigia escolher o tipo à mão,
          mesmo quando a clínica só usa um.

        Quando o profissional é conhecido, quem manda é
        `_gz_servico_padrao` (no `create` e no `onchange`): o "primeiro
        por id" é médico e fazia a consulta do dentista sair "MED".
        """
        return self.env["gz.clinica.tipo.consulta"].search(
            [], order="id", limit=1)

    @api.model
    def _gz_servico_padrao(self, profissional):
        """Serviço de quem atende: o padrão da ficha → o primeiro da área
        do profissional (dentista → odontológico; os demais → médico) → o
        primeiro cadastrado.

        Lido com `sudo()`: é configuração do profissional que a pessoa já
        está agendando, e o portal cria consulta como usuário público.
        """
        profissional = profissional.sudo()
        if not profissional:
            return self.env["gz.clinica.tipo.consulta"]
        servico = profissional.gz_tipo_consulta_padrao_id
        if servico and servico.active:
            return servico.with_env(self.env)
        area = ("odontologica" if profissional.tipo_profissional == "dentista"
                else "medica")
        return (self.env["gz.clinica.tipo.consulta"].search(
            [("tipo", "=", area)], order="id", limit=1)
            or self._gz_tipo_consulta_padrao())

    @api.model
    def _default_gz_canal(self):
        """Canal pela porta de entrada.

        Contexto `gz_canal` (o portal, o app, a extensão e o assistente
        dizem quem são) → usuário share (portal e APIs públicas) =
        "portal" → "recepção". Valor de contexto fora da lista é ignorado:
        um canal desconhecido não pode derrubar o agendamento.
        """
        canal = self.env.context.get("gz_canal")
        if canal in dict(CANAIS):
            return canal
        if self.env.user.share:
            return "portal"
        return "recepcao"

    # ── Computes e inverso ──────────────────────────────────────────────
    @api.depends("tipo_visita")
    def _compute_is_encaixe(self):
        for rec in self:
            rec.is_encaixe = rec.tipo_visita == "encaixe"

    def _inverse_is_encaixe(self):
        """Gravar o encaixe troca o tipo (D1c).

        `is_encaixe=True` (APIs da recepção e do MCP, que mandam também
        `tipo_visita`) vence: urgência fora da grade vira encaixe, com o
        motivo. Desmarcar um encaixe volta para "consulta".
        """
        for rec in self:
            if rec.is_encaixe and rec.tipo_visita != "encaixe":
                rec.tipo_visita = "encaixe"
            elif not rec.is_encaixe and rec.tipo_visita == "encaixe":
                rec.tipo_visita = "consulta"

    @api.depends("tipo_consulta_id")
    def _compute_duracao_minutos(self):
        """Serviço → serviço padrão do profissional → 30 minutos.

        Depende só do serviço: trocar o profissional ou mudar a duração
        padrão no cadastro do serviço não reescreve consultas já marcadas
        (nem as finalizadas, que o recálculo alcançaria sem passar pela
        trava do `write`).
        """
        for rec in self:
            rec.duracao_minutos = rec._gz_duracao_do_servico()

    def _gz_duracao_do_servico(self):
        """Mesma cascata da grade, pelo mesmo helper (`_gz_duracao_padrao`,
        motor da agenda; integrador da onda 1, A16): grade e consulta não
        podem divergir na duração da vaga."""
        self.ensure_one()
        return self._gz_duracao_padrao(self.profissional_id,
                                       self.tipo_consulta_id)

    @api.depends("profissional_id")
    def _compute_gz_especialidade_id(self):
        """Congela a especialidade do profissional na marcação.

        Depende SÓ de `profissional_id` — de propósito, e não de
        `profissional_id.especialidade_id`: o cadastro muda com o tempo e o
        histórico do relatório por especialidade não pode mudar junto.
        """
        for rec in self:
            rec.gz_especialidade_id = rec.profissional_id.especialidade_id

    # ── Tela ────────────────────────────────────────────────────────────
    @api.onchange("profissional_id")
    def _onchange_gz_servico_do_profissional(self):
        """Na marcação nova, o serviço acompanha o profissional enquanto
        ninguém escolheu outro: vazio, o padrão genérico da tela ou um
        serviço da outra área (médico × odontológico)."""
        if self._origin.id or not self.profissional_id:
            return
        servico = self._gz_servico_padrao(self.profissional_id)
        atual = self.tipo_consulta_id
        if not servico or servico == atual:
            return
        if (not atual or atual == self._gz_tipo_consulta_padrao()
                or atual.tipo != servico.tipo):
            self.tipo_consulta_id = servico

    @api.onchange("is_encaixe")
    def _onchange_gz_encaixe_tipo(self):
        """Marcar o encaixe na tela já mostra o tipo "Encaixe" (o inverso
        só roda ao salvar)."""
        if self.is_encaixe and self.tipo_visita != "encaixe":
            self.tipo_visita = "encaixe"
        elif not self.is_encaixe and self.tipo_visita == "encaixe":
            self.tipo_visita = "consulta"

    @api.onchange("tipo_visita")
    def _onchange_gz_teleatendimento_sem_sala(self):
        if self.tipo_visita == "teleatendimento":
            self.consultorio_id = False

    # ── Normalização no modelo (vale para toda porta de entrada) ────────
    @api.model
    def _gz_normalizar_classificacao(self, vals):
        """Completa `vals` antes do `create` de `consulta.py`.

        Os padrões do contexto (`default_*`) contam como informados: o
        botão "Agendar retorno", por exemplo, manda o profissional por
        contexto.
        """
        contexto = self.env.context

        def valor(campo):
            return (vals[campo] if campo in vals
                    else contexto.get("default_" + campo))

        if not valor("tipo_consulta_id") and valor("profissional_id"):
            servico = self._gz_servico_padrao(
                self.env["hr.employee"].browse(int(valor("profissional_id"))))
            if servico:
                vals["tipo_consulta_id"] = servico.id
        if valor("tipo_visita") == "teleatendimento":
            vals["consultorio_id"] = False
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gz_normalizar_classificacao(vals)
        return super().create(vals_list)

    def write(self, vals):
        """Teleatendimento não guarda sala, também na edição."""
        if vals.get("tipo_visita") == "teleatendimento":
            vals = dict(vals, consultorio_id=False)
        elif (vals.get("consultorio_id") and "tipo_visita" not in vals
              and self and all(rec.tipo_visita == "teleatendimento"
                               for rec in self)):
            vals = dict(vals, consultorio_id=False)
        return super().write(vals)


class HrEmployeeServicoPadrao(models.Model):
    _inherit = "hr.employee"

    gz_tipo_consulta_padrao_id = fields.Many2one(
        "gz.clinica.tipo.consulta", string="Serviço padrão",
        help="Serviço usado quando a consulta deste profissional é marcada "
             "sem serviço (portal, aplicativo, assistente) e o que a tela "
             "sugere ao escolhê-lo. Sem ele, vale o primeiro serviço da área "
             "do profissional (odontológico para dentista, médico para os "
             "demais).")


class HrEmployeePublicServicoPadrao(models.Model):
    """Espelho na ficha pública: quem não é do RH lê o profissional por ela,
    e a leitura é recusada se um campo pré-carregável do `hr.employee` não
    existir aqui (ver `HrEmployeePublicClinica`, em `hr_employee.py`)."""
    _inherit = "hr.employee.public"

    gz_tipo_consulta_padrao_id = fields.Many2one(
        related="employee_id.gz_tipo_consulta_padrao_id", readonly=True)
