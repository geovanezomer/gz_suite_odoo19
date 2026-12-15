# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

import pytz
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo
from odoo.exceptions import UserError
from .gz_marcas import MARCA, gz_marca
from .gz_rastro import registrar_na_ficha


_logger = logging.getLogger(__name__)


def _odoo_http_request():
    """Import tardio: request só existe em contexto HTTP."""
    from odoo.http import request as _r
    return _r


# Campos gravaveis depois de finalizar. A imutabilidade da CFM 1.821
# protege o registro CLINICO; estes sao posteriores ao atendimento por
# natureza — avaliacao chega horas depois, retorno e agendado pela
# recepcao.
CAMPOS_POS_ATENDIMENTO = {
    "gz_nps", "gz_nps_comentario", "gz_nps_em", "gz_nps_faixa",
    "gz_nps_tratado",
    "gz_retorno_previsto", "gz_retorno_motivo", "gz_retorno_agendado_id",
    "gz_retorno_pendente",
    "gz_sobreposicao_ok", "gz_sobreposicao_por",
    "fatura_id", "isento_fatura",
}


class Consulta(models.Model):
    _name = "gz.clinica.consulta"
    _description = "Consulta"
    _inherit = ["mail.thread", "mail.activity.mixin", "gz.clinica.papeis.mixin"]
    _order = "data_hora desc"
    _check_company_auto = True

    # ── Índices da agenda (upgrade clínico, T1a) ──
    # Listas, painel e relatórios filtram por filial e período; a busca de
    # conflito, por profissional e período; a situação do paciente (ativo,
    # em risco) e o "novo × recorrente" pela última consulta FINALIZADA do
    # paciente em cada filial.
    _company_data_hora_idx = models.Index("(company_id, data_hora)")
    _profissional_data_hora_idx = models.Index("(profissional_id, data_hora)")
    _paciente_finalizada_idx = models.Index(
        "(paciente_id, company_id, data_hora DESC) WHERE estado = 'finalizada'")

    # ── Constantes de estado (fonte única — usadas pelo controller
    #    do painel, pelo mapa de voltar_etapa e por domains) ──
    ESTADOS_ATIVOS = (
        "sala_espera", "aguardando_triagem", "em_triagem",
        "aguardando_medico", "em_atendimento",
    )
    ESTADOS_ENCERRADOS = ("finalizada", "cancelada", "falta")

    @api.depends("name", "paciente_id", "data_hora")
    def _compute_display_name(self):
        # gz_rotulo (26/09/2026): antes, campo vazio virava "False" no
        # título, e a hora saía em UTC (três horas à frente).
        for rec in self:
            rec.display_name = gz_rotulo(rec, ["name", "paciente_id", "data_hora"])

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, help="Código da consulta, gerado automaticamente.")

    # Movidos na onda 0 do upgrade clínico (12/10/2026), sem mudar o
    # comportamento: `calendar_event_id` e a sincronização com o
    # calendário → `consulta_espelho.py`; `tipo_visita`, `is_encaixe`,
    # `tipo_consulta_id` (com o padrão) e `duracao_minutos` →
    # `consulta_tipo.py`; `convenio_id` → `consulta_convenio.py`.

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True, tracking=True,
        domain=[("is_paciente", "=", True)],
        # Histórico do paciente e busca de conflito de horário.
        index=True, help="Quem será atendido. A fatura sai no nome do titular da família, quando houver.")
    paciente_idade = fields.Char(
        related="paciente_id.idade", string="Idade",
    )
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True, tracking=True,
        # A agenda do profissional é a tela mais aberta.
        index=True, help="Quem atende. Define a agenda, o conflito de horário e o comissionamento.")
    tipo_profissional = fields.Selection(
        [
            ("medico", "Médico"),
            ("dentista", "Dentista"),
            ("enfermeiro", "Enfermeiro(a)"),
            ("tecnico", "Técnico(a)"),
        ],
        string="Tipo de Profissional",
        compute="_compute_tipo_profissional",
        store=True, help="Vem do cadastro do profissional. Define campos clínicos (ex.: odontograma).")
    consultorio_id = fields.Many2one(
        "gz.clinica.consultorio", string="Consultório", check_company=True, help="Sala do atendimento. Duas consultas na mesma sala e horário são recusadas, salvo sala coletiva ou sobreposição autorizada.")

    # ── Sobreposição consciente ──────────────────────────────────────
    #
    # Registra que alguém VIU o conflito e decidiu agendar mesmo assim.
    # Sem este campo, a única saída seria bloquear (empurrando a
    # recepção a agendar por fora) ou só avisar (e o aviso vira ruído
    # que ninguém lê depois da terceira vez).
    #
    # Com ele o sistema pergunta UMA vez, registra a resposta e não
    # insiste — e o chatter fica com quem autorizou e quando, que é o
    # que interessa quando alguém pergunta por que dois pacientes
    # estavam na mesma sala.
    gz_sobreposicao_ok = fields.Boolean(
        string="Sala compartilhada autorizada", copy=False,
        help="Permite agendar num consultório já ocupado no horário.\n\n"
             "Vale só para a SALA. Dois atendimentos do mesmo "
             "profissional no mesmo instante continuam bloqueados por "
             "regra separada — encaixe flexibiliza o horário de quem "
             "está na clínica, não clona o médico.")
    gz_sobreposicao_por = fields.Many2one(
        "res.users", string="Autorizada por", readonly=True, copy=False, help="Quem autorizou usar a sala já ocupada. Fica registrado.")
    endereco_consultorio_display = fields.Char(
        "Endereço",
        compute="_compute_endereco_consultorio_display",
        help="Endereço da filial onde este consultório está localizado, "
             "somado ao andar/localização interna, quando preenchido.",
    )

    @api.depends("consultorio_id", "consultorio_id.andar",
                 "consultorio_id.company_id", "company_id")
    def _compute_endereco_consultorio_display(self):
        for rec in self:
            empresa = rec.consultorio_id.company_id or rec.company_id
            partes = []
            if empresa:
                if empresa.street:
                    partes.append(empresa.street)
                if empresa.city:
                    partes.append(empresa.city)
                if empresa.state_id:
                    partes.append(empresa.state_id.code or empresa.state_id.name)
            endereco = ", ".join(partes)
            if rec.consultorio_id.andar:
                endereco = (
                    f"{rec.consultorio_id.andar} — {endereco}"
                    if endereco else rec.consultorio_id.andar
                )
            rec.endereco_consultorio_display = endereco or ""
    is_odontologica = fields.Boolean(
        "É Odontológica",
        compute="_compute_is_odontologica",
        store=True,
        help="Verdadeiro quando o tipo de consulta é odontológico OU o "
             "profissional responsável é dentista. Usado para exibir "
             "odontograma e anamnese odontológica.",
    )

    @api.depends("tipo_consulta_id", "tipo_consulta_id.tipo",
                 "profissional_id", "profissional_id.tipo_profissional")
    def _compute_is_odontologica(self):
        """Detecta se é consulta odontológica.
        Fonte primária: Tipo de Consulta selecionado no agendamento.
        Fallback: tipo do profissional (dentista)."""
        for rec in self:
            por_tipo = (
                rec.tipo_consulta_id.tipo == "odontologica"
                if rec.tipo_consulta_id else False
            )
            por_profissional = (
                rec.profissional_id.tipo_profissional == "dentista"
                if rec.profissional_id else False
            )
            rec.is_odontologica = por_tipo or por_profissional

    @api.private
    def action_recompute_is_odontologica(self):
        """Força recálculo de is_odontologica em todas as consultas.
        Chamado via <function> no data XML a cada -u gz_clinica.
        Usa contexto especial pra bypass da imutabilidade — isso é
        um recálculo técnico, não uma edição clínica.

        Privado por RPC (FH2, 2010a): nenhuma tela nem JS o chama, e um interno recalculava TODAS
        as consultas pela `/web/dataset/call_kw`. O `<function>` de `data/recompute_data.xml`
        continua chamando: o `convert.py` busca o método por `getattr`, sem `get_public_method`."""
        todos = self.with_context(gz_recompute_interno=MARCA).search([])
        todos._compute_is_odontologica()

    data_hora = fields.Datetime(
        "Data e Hora Agendada", default=fields.Datetime.now, required=True,
        index=True,  # painel TV filtra por data a cada poll
        help="Início agendado, no horário da clínica.")
    data_hora_fim = fields.Datetime(
        "Data e Hora Fim", compute="_compute_data_hora_fim", store=True, help="Início + duração. É o intervalo usado na checagem de conflito.")
    estado = fields.Selection(
        [
            ("agendada", "Agendada"),
            ("sala_espera", "Sala de Espera"),
            ("aguardando_triagem", "Aguardando Triagem"),
            ("em_triagem", "Em Triagem"),
            ("aguardando_medico", "Aguardando Médico"),
            ("em_atendimento", "Em Atendimento"),
            ("finalizada", "Finalizada"),
            ("cancelada", "Cancelada"),
            ("falta", "Falta"),
        ],
        string="Status",
        default="agendada",
        tracking=True,
        copy=False,
        index=True,  # painel TV + listas filtram por estado constantemente
        help="Etapa do atendimento. As passagens seguem uma ordem; consulta finalizada não volta atrás (CFM 1.821).")

    hora_checkin = fields.Datetime("Check-in", readonly=True, copy=False, help="Quando o paciente chegou. Base do tempo de espera.")
    hora_chamada = fields.Datetime("Hora da Chamada", readonly=True, copy=False, help="Quando o profissional chamou para o consultório.")
    hora_finalizacao = fields.Datetime("Hora de Finalização", readonly=True, copy=False, help="Quando o atendimento foi encerrado.")
    triagem_responsavel_id = fields.Many2one(
        "hr.employee",
        string="Responsável pela Triagem",
        domain=[("is_profissional_saude", "=", True)],
        tracking=True,
        copy=False, help="Quem fez a triagem.")

    # ── Triagem (related, somente leitura aqui — preenchido no modelo triagem) ──
    triagem_id = fields.One2many(
        "gz.clinica.triagem", "consulta_id", string="Triagem", help="Registro da triagem desta consulta.")
    tem_triagem = fields.Boolean(compute="_compute_tem_triagem", help="A consulta tem triagem registrada.")

    # ── SOAP (preenchido pelo profissional) ──
    queixa_principal = fields.Text("Queixa Principal", help="O motivo da consulta nas palavras do paciente.")
    soap_s = fields.Text("Subjetivo (S)",
                         help="Sintomas relatados pelo paciente.")
    soap_o = fields.Text("Objetivo (O)",
                         help="Exame físico, achados observados.")
    soap_a = fields.Text("Avaliação (A)",
                         help="Diagnóstico, hipóteses diagnósticas.")
    soap_p = fields.Text("Plano (P)",
                         help="Conduta, tratamento, orientações, retorno.")
    relato_paciente = fields.Text(
        "Relato do Paciente",
        help="Campo de texto livre para registros, observações e relato do atendimento. "
             "Cada alteração é registrada no chatter com data/hora e IP.",
        tracking=True,
    )

    # ── Dados clínicos relevantes do paciente (readonly, herdados) ──
    # Aparecem no formulário do médico pra evitar navegar entre telas
    paciente_alergias = fields.Text(
        related="paciente_id.alergias",
        string="Alergias do Paciente",
        readonly=True,
    )
    paciente_medicacoes = fields.Text(
        related="paciente_id.medicacoes_uso_regular",
        string="Medicações em Uso",
        readonly=True,
    )
    paciente_info_criticas = fields.Text(
        related="paciente_id.informacoes_criticas",
        string="Informações Críticas",
        readonly=True,
    )

    # ── Alertas da triagem (do registro de triagem vinculado) ──
    triagem_alertas = fields.Html(
        "Alertas da Triagem",
        compute="_compute_dados_triagem",
        readonly=True, help="Alertas calculados na triagem: pressão, temperatura, frequência cardíaca, saturação e observação da enfermagem.")
    triagem_tem_alerta = fields.Boolean(
        "Triagem com Alertas",
        compute="_compute_dados_triagem",
        readonly=True, help="A triagem gerou algum alerta clínico.")
    triagem_pa_sistolica = fields.Integer(
        "PA Sistólica (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Pressão sistólica medida na triagem.")
    triagem_pa_diastolica = fields.Integer(
        "PA Diastólica (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Pressão diastólica medida na triagem.")
    triagem_temperatura = fields.Float(
        "Temperatura (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Temperatura medida na triagem.")
    triagem_freq_cardiaca = fields.Integer(
        "Freq. Cardíaca (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Frequência cardíaca medida na triagem.")
    triagem_saturacao = fields.Integer(
        "SpO2 (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Saturação de oxigênio medida na triagem.")
    triagem_queixa = fields.Text(
        "Queixa Inicial (Triagem)", compute="_compute_dados_triagem", readonly=True, help="Queixa registrada pela enfermagem na triagem.")
    is_preferencial = fields.Boolean(
        "Preferencial", compute="_compute_is_preferencial", store=True, help="Atendimento preferencial por lei: idoso, gestante, lactante ou PCD (conforme a triagem).")

    @api.depends("triagem_id.is_preferencial")
    def _compute_is_preferencial(self):
        """Compute SEPARADO dos campos non-stored — misturar stored e
        non-stored no mesmo método já causou erro 500 no registro
        (ordem de setup do registry). Nunca misturar."""
        for rec in self:
            t = rec.triagem_id[:1]
            rec.is_preferencial = bool(t and t.is_preferencial)

    @api.depends(
        "triagem_id", "triagem_id.alertas_computados",
        "triagem_id.tem_alerta", "triagem_id.pressao_sistolica",
        "triagem_id.pressao_diastolica", "triagem_id.temperatura",
        "triagem_id.frequencia_cardiaca", "triagem_id.saturacao_o2",
        "triagem_id.queixa_inicial",
    )
    def _compute_dados_triagem(self):
        for rec in self:
            t = rec.triagem_id[:1]
            rec.triagem_alertas       = t.alertas_computados if t else False
            rec.triagem_tem_alerta    = bool(t and t.tem_alerta)
            rec.triagem_pa_sistolica  = t.pressao_sistolica if t else 0
            rec.triagem_pa_diastolica = t.pressao_diastolica if t else 0
            rec.triagem_temperatura   = t.temperatura if t else 0.0
            rec.triagem_freq_cardiaca = t.frequencia_cardiaca if t else 0
            rec.triagem_saturacao     = t.saturacao_o2 if t else 0
            rec.triagem_queixa        = t.queixa_inicial if t else False

    # ── Diagnóstico ──
    cid_ids = fields.Many2many("gz.clinica.cid10", string="CID-10", help="Diagnósticos (CID-10) do atendimento. Aparecem no resumo ao finalizar.")

    # ── Relacionamentos ──
    prescricao_ids = fields.One2many(
        "gz.clinica.prescricao", "consulta_id", string="Prescrições", help="Receitas emitidas neste atendimento.")
    exame_ids = fields.One2many("gz.clinica.exame", "consulta_id", string="Exames", help="Exames solicitados neste atendimento.")

    # ── Faturamento ──
    fatura_id = fields.Many2one("account.move", string="Fatura", copy=False, help="Fatura principal do atendimento. Procedimentos acrescentados depois podem gerar fatura complementar.")
    isento_fatura = fields.Boolean("Isento de Fatura", help="Encerra o atendimento sem cobrança. Use só quando não há o que cobrar do associado.")
    financeiro_habilitado = fields.Boolean(
        related="company_id.gz_habilitar_financeiro",
        string="Financeiro Habilitado",
    )

    company_id = fields.Many2one(
        "res.company", string="Filial", required=True,
        default=lambda self: self.env.company,
        index=True,  # todo search do painel e das listas filtra por filial
        help="Filial onde este atendimento é realizado. Definida "
             "automaticamente pela empresa ativa do usuário.",
    )

    @api.depends("profissional_id", "profissional_id.tipo_profissional")
    def _compute_tipo_profissional(self):
        for rec in self:
            rec.tipo_profissional = rec.profissional_id.tipo_profissional if rec.profissional_id else False

    @api.depends("data_hora", "duracao_minutos")
    def _compute_data_hora_fim(self):
        for rec in self:
            if rec.data_hora and rec.duracao_minutos:
                rec.data_hora_fim = rec.data_hora + timedelta(minutes=rec.duracao_minutos)
            else:
                rec.data_hora_fim = rec.data_hora

    @api.depends("triagem_id")
    def _compute_tem_triagem(self):
        for rec in self:
            rec.tem_triagem = bool(rec.triagem_id)

    # ── Fuso da filial (primitivas comuns, onda 0 do upgrade clínico) ──
    #
    # Toda conta de agenda, régua, MCP e .ics usa o fuso da EMPRESA da
    # consulta (`res.company._gz_fuso()`), nunca o do usuário logado: a
    # recepção com o navegador em UTC e o médico em São Paulo precisam ver
    # a mesma hora.
    def _gz_local(self, dt_utc, company=None):
        """`dt_utc` (UTC, ingênuo ou não) no fuso da filial, com tzinfo.

        A filial é, nesta ordem: `company` → a da consulta → a ativa.
        Devolve False quando não há data.
        """
        if not dt_utc:
            return False
        empresa = company or self[:1].company_id or self.env.company
        valor = fields.Datetime.to_datetime(dt_utc)
        if valor.tzinfo is None:
            valor = pytz.UTC.localize(valor)
        return valor.astimezone(empresa._gz_fuso())

    def _gz_data_local(self):
        """Data (`date`) de `data_hora` no fuso da filial da consulta."""
        self.ensure_one()
        local = self._gz_local(self.data_hora)
        return local.date() if local else False

    def _gz_janela(self, data_hora=None, duracao_minutos=None):
        """Início e fim do intervalo a verificar."""
        inicio = data_hora or self.data_hora
        if not inicio:
            return None, None
        inicio = fields.Datetime.to_datetime(inicio)
        dur = duracao_minutos or self.duracao_minutos or 30
        return inicio, inicio + timedelta(minutes=dur)

    # As duas buscas abaixo são DELEGAÇÕES ao motor único da agenda
    # (`_gz_conflitos`, em `consulta_agenda.py`), mantidas pelo nome antigo
    # porque o onchange, o chatter e os testes as chamam. A regra — estados
    # livres (só cancelada e falta), limpeza da sala nos dois sentidos,
    # sala coletiva — mora lá (upgrade clínico, T1a).
    def _verificar_conflitos(self, data_hora=None, profissional_id=None,
                             duracao_minutos=None):
        """Consultas do mesmo PROFISSIONAL no mesmo intervalo (até 3).

        Reutilizado pelo onchange (aviso na UI) e pelo create (log no
        chatter — pega import, API e edição em lista, que não disparam
        onchange).
        """
        inicio, fim = self._gz_janela(data_hora, duracao_minutos)
        prof_id = profissional_id or self[:1].profissional_id.id
        return self._gz_conflitos(inicio, fim, profissional_id=prof_id,
                                  excluir_ids=self.ids, limite=3)

    def _gz_conflitos_consultorio(self, data_hora=None, consultorio_id=None,
                                  duracao_minutos=None):
        """Consultas no mesmo CONSULTÓRIO no mesmo intervalo (até 3).

        Profissional sobreposto é decisão clínica corriqueira: encaixe,
        retorno rápido, avaliação de dois minutos entre atendimentos.
        Consultório sobreposto é fato FÍSICO — ninguém encaixa dois
        pacientes na mesma cadeira ao mesmo tempo. Por isso o aviso aqui
        é mais forte, e volta no salvamento.
        """
        inicio, fim = self._gz_janela(data_hora, duracao_minutos)
        sala_id = consultorio_id or self[:1].consultorio_id.id
        return self._gz_conflitos(inicio, fim, consultorio_id=sala_id,
                                  excluir_ids=self.ids, limite=3)

    @api.onchange("data_hora", "profissional_id", "consultorio_id",
                  "duracao_minutos")
    def _onchange_verificar_conflito_agenda(self):
        """PRIMEIRO aviso: na hora de escolher, antes de salvar.

        Chega enquanto ainda é barato mudar — o operador está com o
        seletor aberto e troca o horário sem refazer nada. É o momento
        em que o aviso custa menos e vale mais.

        Não bloqueia. Encaixe e overbooking são prática de clínica, e
        travar aqui empurraria a recepção a agendar por fora do sistema
        — que é como um sistema perde a agenda de verdade.

        A mensagem distingue os dois recursos porque a decisão é
        diferente: profissional sobreposto pode ser intencional;
        consultório sobreposto quase nunca é.
        """
        conflito_prof = self._verificar_conflitos()
        conflito_sala = self._gz_conflitos_consultorio()
        if not conflito_prof and not conflito_sala:
            return

        def _lista(consultas):
            # Hora no fuso da FILIAL (era o do usuário) e sem expor o
            # paciente de consulta que quem agenda não lê.
            return ", ".join(
                "%(paciente)s às %(hora)s" % self._gz_descrever_conflito(c)
                for c in consultas)

        partes = []
        if conflito_sala:
            partes.append(
                "🚪 O consultório %s já está ocupado neste horário:\n"
                "     %s\n"
                "     Sala é espaço físico — os dois pacientes vão se "
                "encontrar na porta." % (
                    self.consultorio_id.name, _lista(conflito_sala)))
        if conflito_prof:
            partes.append(
                "👤 %s já atende neste horário:\n"
                "     %s" % (self.profissional_id.name,
                             _lista(conflito_prof)))

        return {
            "warning": {
                "title": "Horário já ocupado",
                "message": "\n\n".join(partes) + (
                    "\n\nVocê ainda pode agendar — o sistema pedirá "
                    "confirmação ao salvar."),
            }
        }

    # ------------------------------------------------------------------
    # Segundo aviso: confirmação ao salvar
    # ------------------------------------------------------------------
    # A constraint _check_gz_sobreposicao vivia aqui e foi REMOVIDA.
    #
    # Ela duplicava _check_conflito_consultorio, do consulta_agenda.py,
    # que já existia e roda antes. Duas validações para a mesma regra: a
    # antiga vencia e não conhecia gz_sobreposicao_ok, então marcar
    # "Autorizar sobreposição" não adiantava — a tela oferecia uma saída
    # que o sistema recusava.
    #
    # A regra agora está num lugar só, e as exceções (autorização
    # consciente, sala que comporta vários) foram levadas para lá.

    @api.model
    def _gz_empresa_do_profissional(self, vals):
        """Empresa da consulta quando o chamador não a informa: a do
        profissional (upgrade clínico, T1a).

        O padrão do campo é a empresa ATIVA de quem cria. No portal e no
        app (que criam com `sudo()`), essa é a empresa do usuário do
        PORTAL — e a consulta com o profissional da filial B caía na
        filial A: fora da agenda dele, da fila da recepção certa e do
        feriado certo. Quem informa a empresa continua mandando; o
        `check_company` no profissional fica para depois de conferir os
        dados de produção (decisao_admin §7.1-16e).
        """
        if vals.get("company_id") or not vals.get("profissional_id"):
            return False
        profissional = self.env["hr.employee"].sudo().browse(
            int(vals["profissional_id"])).exists()
        return profissional.company_id.id or False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            empresa_id = self._gz_empresa_do_profissional(vals)
            if empresa_id:
                vals["company_id"] = empresa_id
            if vals.get("name", "Novo") == "Novo":
                company = self.env["res.company"].browse(
                    vals.get("company_id") or self.env.company.id
                )
                # Prefixo: MED para médica, ODO para odontológica
                prefixo = "MED"
                tipo_consulta_id = vals.get("tipo_consulta_id")
                if tipo_consulta_id:
                    tipo_obj = self.env["gz.clinica.tipo.consulta"].browse(tipo_consulta_id)
                    if tipo_obj.exists() and tipo_obj.tipo == "odontologica":
                        prefixo = "ODO"
                vals["name"] = company.gz_gerar_codigo_documento(
                    "gz.clinica.consulta", prefixo
                )

        records = super().create(vals_list)

        # O evento de calendário de cada consulta é criado em
        # `consulta_espelho.py` (movido na onda 0 do upgrade clínico).

        # Registro de conflito de agenda no chatter (não-bloqueante) —
        # cobre criações via import/API/lista, onde o onchange não roda.
        # O encaixe é permitido, mas fica auditável.
        for record in records:
            conflitos = record._verificar_conflitos()
            if conflitos:
                nomes = ", ".join(
                    "%(codigo)s (%(quando)s)"
                    % record._gz_descrever_conflito(c)
                    for c in conflitos)
                record.message_post(
                    body=Markup(
                        "⚠ <b>Agendado com conflito de horário</b> (encaixe) — "
                        "colide com: {}").format(nomes),
                    message_type="comment",
                    subtype_xmlid="mail.mt_note",
                )

        return records
    
    def write(self, vals):
        """Bloqueia edição de consultas já finalizadas — imutabilidade
        clínico-legal (CFM 1.821/2007 e LGPD).

        Exceção: recálculos internos (contexto `gz_recompute_interno` com a
        sentinela do servidor, `gz_marcas.MARCA`) passam direto — não são
        edições do usuário. FH1 (2010a): `True` vindo do cliente não vale
        (antes, a recepção reabria a consulta finalizada gravando o estado
        com a chave no contexto, sem motivo nem versão).

        Registra também quem autorizou sobreposição de consultório.
        Aqui e não num write próprio: dois write na mesma classe se
        anulam — o segundo sobrescreve o primeiro, e a proteção de
        imutabilidade acima sumiria sem aviso.
        """
        if vals.get("gz_sobreposicao_ok"):
            vals["gz_sobreposicao_por"] = self.env.user.id
        if not gz_marca(self.env, "gz_recompute_interno"):
            protegidas = self.filtered(lambda r: r.estado == "finalizada")
            # Campos que NÃO são prontuário podem ser escritos depois de
            # finalizar. A CFM 1.821 protege o registro CLÍNICO — o que
            # o profissional observou, prescreveu e concluiu.
            #
            # Avaliação do paciente e programação de retorno são
            # posteriores ao atendimento por natureza: a pesquisa de
            # satisfação chega horas depois, e o retorno é agendado pela
            # recepção. Bloqueá-los tornaria as duas funcionalidades
            # impossíveis — foi o que 15 testes de avaliação mostraram.
            # A REABERTURA é a via controlada de corrigir prontuário:
            # exige motivo com 15+ caracteres, preserva o conteúdo
            # anterior como versão e registra quem e quando. Passa por
            # `action_confirmar` do wizard, que marca o contexto.
            #
            # Sem esta exceção, a proteção — escrita antes de a
            # reabertura existir — bloqueia a única saída legítima, e
            # a correção de erro de registro volta a exigir o banco.
            if gz_marca(self.env, "gz_reabertura_autorizada"):
                protegidas = self.browse()

            if protegidas and set(vals) - CAMPOS_POS_ATENDIMENTO:
                _logger.warning(
                    "Tentativa de edição de consulta finalizada bloqueada: "
                    "%s por usuário %s (id %s)",
                    protegidas.mapped("name"), self.env.user.name, self.env.user.id,
                )
                raise UserError(_(
                    "Esta consulta já foi finalizada e não pode mais ser editada.\n\n"
                    "Consultas finalizadas são registros imutáveis, conforme exige "
                    "a legislação (CFM 1.821/2007 e LGPD).\n\n"
                    "Se for necessário corrigir o registro, o Administrador da "
                    "Clínica usa o botão \"Reabrir com justificativa\" (pede o "
                    "motivo e guarda a versão anterior). Para um novo atendimento, "
                    "registre uma nova consulta — o histórico permanece íntegro."
                ))
        result = super().write(vals)

        # Chatter da autorização: o que interessa quando alguém pergunta
        # por que dois pacientes estavam na mesma sala.
        if vals.get("gz_sobreposicao_ok"):
            for rec in self:
                conflitos = rec._gz_conflitos_consultorio()
                if conflitos:
                    rec.message_post(body=_(
                        "⚠ Sobreposição de consultório autorizada por "
                        "%(user)s — %(sala)s dividido com %(qtd)s outro(s) "
                        "atendimento(s) neste horário.",
                        user=self.env.user.name,
                        sala=rec.consultorio_id.name or "?",
                        qtd=len(conflitos)))
        # A sincronização com o calendário vive em `consulta_espelho.py`.
        if 'relato_paciente' in vals:
            try:
                ip = (
                    _odoo_http_request().httprequest.environ.get("HTTP_X_FORWARDED_FOR", "")
                    or _odoo_http_request().httprequest.environ.get("REMOTE_ADDR", "IP desconhecido")
                ).split(",")[0].strip()
            except Exception:
                ip = "registrado offline"
            for rec in self:
                rec.message_post(
                    body=Markup("📝 <b>Relato editado</b> por {} | IP: {}").format(rec.env.user.name, ip),
                    message_type="comment",
                    subtype_xmlid="mail.mt_note",
                )
                # O rastro na ficha sem exigir escrita no contato (OBS-1, 2010b; ver o SOAP abaixo).
                registrar_na_ficha(rec, rec.paciente_id, Markup(
                    "📝 <b>Relato editado</b> na consulta {} | IP: {}").format(rec.name, ip))

        # Registrar alterações SOAP no chatter da CONSULTA e do PACIENTE
        campos_soap = {
            "queixa_principal": "Queixa Principal",
            "soap_s": "Subjetivo (S)",
            "soap_o": "Objetivo (O)",
            "soap_a": "Avaliação (A)",
            "soap_p": "Plano (P)",
        }
        soap_alterados = {
            campo: label for campo, label in campos_soap.items()
            if campo in vals
        }
        if soap_alterados:
            for rec in self:
                detalhes = []
                for campo, label in soap_alterados.items():
                    valor = vals.get(campo, "") or ""
                    resumo = valor[:120] + "..." if len(valor) > 120 else valor
                    detalhes.append(
                        Markup("<b>{}:</b> {}").format(label, resumo))
                # Renderizava certo, mas por acidente: Markup() em volta
                # de f-string marca como seguro o texto JÁ interpolado —
                # o conteúdo do prontuário podia injetar marcação. O
                # template é que é seguro; os valores são escapados.
                corpo = (Markup("📋 <b>Prontuário atualizado</b> — {}<br/>")
                         .format(rec.name) + Markup("<br/>").join(detalhes))
                rec.message_post(
                    body=corpo,
                    message_type="comment",
                    subtype_xmlid="mail.mt_note",
                )
                # OBS-1 (2010b): postado COMO o usuário, o aviso na ficha exigia escrita no
                # contato (`mail`: `_mail_post_access = 'write'`) — o médico sem "Criação de
                # contatos" recebia AccessError e não gravava a evolução. O acesso que importa já
                # foi conferido: o `super().write` acima gravou ESTA consulta como o usuário
                # (ACL + regra "profissional vê apenas as próprias"), e `registrar_na_ficha` o
                # confere de novo antes do `sudo`; autor = o usuário, registro clínico
                # (`gz_registro_clinico`). A ficha continua fechada para ele.
                registrar_na_ficha(rec, rec.paciente_id, corpo)

        return result
    
    def unlink(self):
        """Proteção contra deleção — regras clínico-legais (CFM 1.821/2007
        e LGPD): uma consulta que já teve check-in é um evento real que
        precisa ficar registrado. Só consulta ainda 'Agendada' pode ser
        deletada, e mesmo assim apenas por gestores. Cancelamento é a
        via correta para outros estados."""
        for rec in self:
            # Só gestores podem deletar, e só se ainda 'Agendada'
            # Recepção também (decisão de 23/09/2026): desmarcar o que
            # ainda não aconteceu é rotina dela, e fica registrado.
            is_gestor = (self.env.user.has_group("gz_clinica.group_gestor")
                         or self.env.user.has_group(
                             "gz_clinica.group_recepcao"))
            is_admin = self.env.user._is_admin()
            if not (is_gestor or is_admin):
                raise UserError(_(
                    "Você não tem permissão para deletar consultas. "
                    "Use o botão 'Cancelar Atendimento' — o registro fica "
                    "preservado no histórico, como exige a legislação."
                ))
            if rec.estado != "agendada":
                estado_label = dict(rec._fields['estado'].selection).get(rec.estado, rec.estado)
                raise UserError(_(
                    "Não é possível deletar esta consulta (%s).\n\n"
                    "Consultas que já passaram do estado 'Agendada' contêm "
                    "dados clínicos ou atos do paciente (check-in, triagem, "
                    "atendimento) que precisam ser preservados por lei (CFM "
                    "1.821/2007 e LGPD).\n\n"
                    "Use 'Cancelar Atendimento' — o registro fica preservado "
                    "no histórico com o motivo do cancelamento."
                ) % estado_label)
            # Log da deleção autorizada
            rec.paciente_id.with_context(gz_registro_clinico=True).message_post(
                body=Markup("🗑️ <b>Consulta {} deletada</b> por {} — estado era 'Agendada'.").format(rec.name, self.env.user.name),
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )
        # Os eventos de calendário associados saem em `consulta_espelho.py`.
        return super().unlink()

