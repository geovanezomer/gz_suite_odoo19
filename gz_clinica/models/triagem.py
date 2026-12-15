# -*- coding: utf-8 -*-
import logging
from datetime import date
from odoo.exceptions import UserError
from markupsafe import Markup
from odoo import _, api, fields, models

from .consulta_estados import validar as validar_transicao


class Triagem(models.Model):
    _name = "gz.clinica.triagem"
    _description = "Triagem"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", required=True, ondelete="cascade", help="Consulta à qual esta triagem pertence.")
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente", store=True
    )
    profissional_destino_id = fields.Many2one(
        related="consulta_id.profissional_id",
        string="Profissional (destino)",
        store=True,
    )
    # Estado da consulta — usado no statusbar do formulário de triagem
    # pra mostrar em qual etapa do fluxo geral estamos
    consulta_estado = fields.Selection(
        related="consulta_id.estado",
        string="Etapa",
        store=False,
    )
    responsavel_id = fields.Many2one(
        "hr.employee",
        string="Responsável pela Triagem",
        domain=[("is_profissional_saude", "=", True), ("faz_triagem", "=", True)],
        tracking=True, help="Profissional de enfermagem que fez a triagem.")
    data_hora = fields.Datetime(
        "Data e Hora da Triagem",
        default=fields.Datetime.now,
        tracking=True, help="Quando a triagem foi feita.")

    # ── Sinais Vitais — tracking=True em TODOS pra que qualquer
    #    mudança apareça automaticamente no chatter da triagem ──
    pressao_sistolica = fields.Integer(
        "PA Sistólica (mmHg)", tracking=True, help="Pressão máxima, em mmHg. Alerta: 🔴 a partir de 180 (ou mínima 110), 🟡 a partir de 140 (ou mínima 90), hipotensão abaixo de 90.")
    pressao_diastolica = fields.Integer(
        "PA Diastólica (mmHg)", tracking=True, help="Pressão mínima, em mmHg. Entra no alerta junto com a máxima (110 crítico, 90 atenção).")
    frequencia_cardiaca = fields.Integer(
        "Freq. Cardíaca (bpm)", tracking=True, help="Batimentos por minuto. Alerta de taquicardia a partir de 120 e de bradicardia abaixo de 50.")
    frequencia_respiratoria = fields.Integer(
        "Freq. Respiratória (irpm)", tracking=True, help="Incursões respiratórias por minuto.")
    temperatura = fields.Float(
        "Temperatura (°C)", tracking=True, help="Temperatura em °C. Alerta: febre alta a partir de 39,0, febre a partir de 37,8, hipotermia abaixo de 35,5.")
    saturacao_o2 = fields.Integer(
        "Saturação O2 (%)", tracking=True, help="Saturação de oxigênio em %. Alerta: 🔴 dessaturação abaixo de 90, 🟡 limítrofe abaixo de 94.")
    peso = fields.Float("Peso (kg)", tracking=True, help="Peso em quilos. Usado no cálculo do IMC.")
    altura = fields.Float("Altura (cm)", tracking=True, help="Altura em centímetros. Usada no cálculo do IMC.")
    imc = fields.Float("IMC", compute="_compute_imc", store=True, help="Índice de massa corporal, calculado por peso e altura.")

    # ── Atendimento Preferencial (Lei 10.048/2000) ──
    # Aplicável em TODAS as triagens (médica e odontológica)
    is_gestante = fields.Boolean("Gestante", tracking=True, help="Paciente gestante — torna o atendimento preferencial.")
    gestante_semanas = fields.Integer("Semanas de gestação", help="Idade gestacional em semanas.")
    is_amamentando = fields.Boolean("Amamentando", tracking=True, help="Paciente lactante — torna o atendimento preferencial.")
    is_pcd = fields.Boolean("PCD (Pessoa com Deficiência)", tracking=True, help="Pessoa com deficiência — atendimento preferencial.")
    is_idoso = fields.Boolean(
        "Idoso (60+)", compute="_compute_is_idoso", store=True,
        help="Calculado automaticamente a partir da data de nascimento "
             "do paciente (≥ 60 anos, conforme Estatuto do Idoso).",
    )
    is_preferencial = fields.Boolean(
        "Atendimento Preferencial",
        compute="_compute_is_preferencial", store=True,
        help="Verdadeiro quando o paciente se enquadra em qualquer "
             "critério de atendimento preferencial: gestante, "
             "amamentando, PCD ou idoso (60+).",
    )

    @api.depends("paciente_id", "paciente_id.idade_num")
    def _compute_is_idoso(self):
        for rec in self:
            rec.is_idoso = bool(
                rec.paciente_id and rec.paciente_id.idade_num >= 60
            )

    @api.depends("is_gestante", "is_amamentando", "is_pcd", "is_idoso")
    def _compute_is_preferencial(self):
        for rec in self:
            rec.is_preferencial = (
                rec.is_gestante or rec.is_amamentando
                or rec.is_pcd or rec.is_idoso
            )

    # ── Observações ──
    queixa_inicial = fields.Text("Queixa Inicial", tracking=True, help="O que o paciente relata na triagem, com as palavras dele.")
    observacoes = fields.Text("Observações da Triagem", tracking=True, help="Observações da enfermagem para o profissional.")

    # ══════════════════════════════════════════════════════════════
    # ANAMNESE ESTRUTURADA ODONTOLÓGICA
    # Exigida pelo CFO no prontuário odontológico. Cada campo aqui
    # tem impacto direto na conduta clínica do dentista — não é
    # burocracia: anticoagulante muda protocolo de extração,
    # bifosfonato contraindica cirurgia, cardiopatia exige
    # profilaxia antibiótica, etc.
    # ══════════════════════════════════════════════════════════════
    is_odontologica = fields.Boolean(
        related="consulta_id.is_odontologica", store=True, readonly=True,
        string="Consulta Odontológica",
    )
    anamnese_preenchida = fields.Boolean(
        "Anamnese Preenchida", default=False, copy=False,
        help="Marcado automaticamente quando a anamnese odontológica "
             "é respondida. Usado para alertar o dentista se estiver "
             "faltando.",
    )

    # ── Risco cardiovascular ──
    anam_cardiopatia = fields.Boolean("Problema cardíaco", help="Problema cardíaco declarado. Relevante para anestesia e procedimentos odontológicos.")
    anam_endocardite = fields.Boolean("Histórico de endocardite", help="Histórico de endocardite — pode exigir profilaxia antibiótica antes de procedimentos.")
    anam_marcapasso = fields.Boolean("Usa marca-passo", help="Usa marca-passo — atenção a equipamentos elétricos no consultório.")
    anam_hipertensao = fields.Selection(
        [("nao", "Não"), ("controlada", "Sim — controlada"),
         ("nao_controlada", "Sim — NÃO controlada")],
        string="Hipertensão", default="nao", help="Hipertensão e se está controlada.")

    # ── Risco hemorrágico ──
    anam_anticoagulante = fields.Boolean("Usa anticoagulante", help="Usa anticoagulante — risco de sangramento em procedimentos.")
    anam_anticoagulante_qual = fields.Char("Qual anticoagulante", help="Nome do anticoagulante em uso.")
    anam_disturbio_coagulacao = fields.Boolean("Distúrbio de coagulação", help="Distúrbio de coagulação declarado.")

    # ── Metabólico / cicatrização ──
    anam_diabetes = fields.Selection(
        [("nao", "Não"), ("controlada", "Sim — controlada"),
         ("nao_controlada", "Sim — NÃO controlada")],
        string="Diabetes", default="nao", help="Diabetes e se está controlada — afeta cicatrização.")
    anam_bifosfonato = fields.Boolean(
        "Usa/usou bifosfonato",
        help="Risco de osteonecrose de mandíbula em procedimentos "
             "cirúrgicos. Ex: alendronato, ácido zoledrônico.",
    )
    anam_imunossupressao = fields.Boolean("Imunossupressão / quimioterapia", help="Imunossupressão ou quimioterapia — risco de infecção.")
    anam_radioterapia_cabeca = fields.Boolean("Radioterapia em cabeça/pescoço", help="Radioterapia em cabeça ou pescoço — risco em extrações.")

    # ── Alergias específicas ──
    anam_alergia_latex = fields.Boolean("Alergia a látex", help="Alergia a látex — usar luvas sem látex.")
    anam_alergia_anestesico = fields.Boolean("Alergia a anestésico local", help="Alergia a anestésico local.")
    anam_alergia_penicilina = fields.Boolean("Alergia a penicilina", help="Alergia a penicilina.")
    anam_alergia_dipirona = fields.Boolean("Alergia a dipirona/AINEs", help="Alergia a dipirona ou anti-inflamatórios.")
    anam_alergia_outras = fields.Char("Outras alergias", help="Outras alergias relatadas.")

    # ── Situação especial ──
    #
    # Duplicam is_gestante / gestante_semanas / is_amamentando, que são o
    # que a view da triagem usa. Estes três são preenchidos pela ficha de
    # anamnese; _gerar_alertas_clinicos lê os dois pares (is_* primeiro,
    # anam_* como reserva), então nenhum dos dois pode sumir sem revisar
    # aquele método e migrar os dados já gravados.
    #
    # Rótulo sufixado com "(anamnese)" para o registry parar de acusar
    # rótulo duplicado e, principalmente, para quem exporta ou filtra
    # saber de qual origem veio o dado — antes apareciam dois "Gestante"
    # idênticos na lista de campos.
    anam_gestante = fields.Boolean("Gestante (anamnese)", help="Gestante, segundo a anamnese odontológica.")
    anam_gestante_semanas = fields.Integer("Semanas de gestação (anamnese)", help="Semanas de gestação informadas na anamnese.")
    anam_amamentando = fields.Boolean("Amamentando (anamnese)", help="Amamentando, segundo a anamnese.")

    # ── Hábitos ──
    anam_tabagismo = fields.Selection(
        [("nao", "Não"), ("sim", "Sim"), ("ex", "Ex-fumante")],
        string="Tabagismo", default="nao", help="Uso de tabaco — afeta a saúde bucal e a cicatrização.")
    anam_etilismo = fields.Selection(
        [("nao", "Não"), ("social", "Social"), ("frequente", "Frequente")],
        string="Etilismo", default="nao", help="Consumo de álcool.")
    anam_bruxismo = fields.Boolean("Bruxismo / apertamento", help="Range ou aperta os dentes.")

    # ── Histórico odontológico ──
    anam_ultima_visita = fields.Selection(
        [("menos_6m", "Menos de 6 meses"), ("6m_1a", "6 meses a 1 ano"),
         ("1a_2a", "1 a 2 anos"), ("mais_2a", "Mais de 2 anos"),
         ("nunca", "Nunca foi ao dentista")],
        string="Última visita ao dentista", help="Há quanto tempo foi ao dentista pela última vez.")
    anam_higiene_escovacao = fields.Selection(
        [("1x", "1x ao dia"), ("2x", "2x ao dia"), ("3x", "3x ou mais"),
         ("irregular", "Irregular")],
        string="Escovação", help="Frequência de escovação.")
    anam_usa_fio_dental = fields.Boolean("Usa fio dental", help="Usa fio dental regularmente.")
    anam_fobia_dental = fields.Boolean(
        "Ansiedade / fobia dental",
        help="Influencia o protocolo de atendimento — pode exigir "
             "sessões mais curtas ou sedação consciente.",
    )
    anam_complicacao_anterior = fields.Text(
        "Complicações em tratamentos anteriores",
        help="Ex: sangramento prolongado, reação ao anestésico.",
    )
    anam_observacoes = fields.Text(
        "Observações da Anamnese",
        help="Qualquer informação adicional relevante.",
    )

    # ── Alerta consolidado da anamnese ──
    anam_alertas = fields.Html(
        "Alertas da Anamnese",
        compute="_compute_anam_alertas",
        store=False, help="Alertas calculados a partir da anamnese.")
    anam_tem_alerta = fields.Boolean(
        compute="_compute_anam_tem_alerta", store=True, help="A anamnese gerou algum alerta.")

    _ANAM_DEPENDS = [
        "anam_cardiopatia", "anam_endocardite", "anam_marcapasso",
        "anam_hipertensao", "anam_anticoagulante", "anam_disturbio_coagulacao",
        "anam_diabetes", "anam_bifosfonato", "anam_imunossupressao",
        "anam_radioterapia_cabeca", "anam_alergia_latex",
        "anam_alergia_anestesico", "anam_alergia_penicilina",
        "anam_alergia_dipirona", "anam_gestante", "anam_fobia_dental",
    ]

    def _gerar_anam_alertas(self):
        """Lógica compartilhada — gera a lista de alertas a partir
        dos campos da anamnese odontológica. Retorna dict {rec: [alertas]}."""
        resultado = {}
        for rec in self:
            alertas = []

            if rec.anam_endocardite:
                alertas.append(
                    "🔴 <b>HISTÓRICO DE ENDOCARDITE</b> — profilaxia "
                    "antibiótica obrigatória antes de procedimento invasivo"
                )
            if rec.anam_cardiopatia:
                alertas.append(
                    "🔴 <b>CARDIOPATIA</b> — cuidado com anestésico com "
                    "vasoconstritor; limitar dose"
                )
            if rec.anam_marcapasso:
                alertas.append(
                    "🟠 <b>MARCA-PASSO</b> — evitar bisturi elétrico e "
                    "ultrassom piezoelétrico"
                )
            if rec.anam_hipertensao == "nao_controlada":
                alertas.append(
                    "🔴 <b>HIPERTENSÃO NÃO CONTROLADA</b> — aferir PA antes; "
                    "adiar procedimento eletivo se PA ≥ 180/110"
                )
            if rec.anam_anticoagulante or rec.anam_disturbio_coagulacao:
                qual = f" ({rec.anam_anticoagulante_qual})" if rec.anam_anticoagulante_qual else ""
                alertas.append(
                    f"🔴 <b>RISCO HEMORRÁGICO</b>{qual} — avaliar INR antes "
                    "de exodontia; ter hemostático local disponível"
                )
            if rec.anam_diabetes == "nao_controlada":
                alertas.append(
                    "🔴 <b>DIABETES NÃO CONTROLADA</b> — cicatrização "
                    "comprometida; risco de infecção pós-operatória"
                )
            elif rec.anam_diabetes == "controlada":
                alertas.append(
                    "🟡 <b>Diabetes controlada</b> — agendar preferencialmente "
                    "pela manhã, após alimentação"
                )
            if rec.anam_bifosfonato:
                alertas.append(
                    "🔴 <b>BIFOSFONATO</b> — risco de osteonecrose "
                    "mandibular; evitar exodontia, avaliar alternativas"
                )
            if rec.anam_radioterapia_cabeca:
                alertas.append(
                    "🔴 <b>RADIOTERAPIA CABEÇA/PESCOÇO</b> — risco de "
                    "osteorradionecrose; procedimento cirúrgico com cautela"
                )
            if rec.anam_imunossupressao:
                alertas.append(
                    "🟠 <b>IMUNOSSUPRESSÃO</b> — considerar profilaxia "
                    "antibiótica; risco infeccioso aumentado"
                )

            alergias = []
            if rec.anam_alergia_latex:
                alergias.append("látex")
            if rec.anam_alergia_anestesico:
                alergias.append("ANESTÉSICO LOCAL")
            if rec.anam_alergia_penicilina:
                alergias.append("penicilina")
            if rec.anam_alergia_dipirona:
                alergias.append("dipirona/AINEs")
            if rec.anam_alergia_outras:
                alergias.append(rec.anam_alergia_outras)
            if alergias:
                alertas.append(
                    f"🔴 <b>ALERGIAS:</b> {', '.join(alergias)}"
                )

            if rec.is_gestante or rec.anam_gestante:
                sem = ""
                if rec.gestante_semanas:
                    sem = f" — {rec.gestante_semanas}ª semana"
                elif rec.anam_gestante_semanas:
                    sem = f" — {rec.anam_gestante_semanas}ª semana"
                alertas.append(
                    f"🟠 <b>GESTANTE</b>{sem} — evitar radiografia; 2º "
                    "trimestre é o período mais seguro para procedimentos"
                )
            if rec.anam_fobia_dental:
                alertas.append(
                    "🟡 <b>Ansiedade/fobia dental</b> — considerar sessões "
                    "curtas, abordagem gradual ou sedação consciente"
                )

            resultado[rec.id] = alertas
        return resultado

    @api.depends(*_ANAM_DEPENDS)
    def _compute_anam_alertas(self):
        mapa = self._gerar_anam_alertas()
        for rec in self:
            alertas = mapa.get(rec.id, [])
            rec.anam_alertas = (
                "<ul style='margin:0;padding-left:18px'>"
                + "".join(f"<li>{a}</li>" for a in alertas)
                + "</ul>"
            ) if alertas else False

    @api.depends(*_ANAM_DEPENDS)
    def _compute_anam_tem_alerta(self):
        mapa = self._gerar_anam_alertas()
        for rec in self:
            rec.anam_tem_alerta = bool(mapa.get(rec.id))

    concluida = fields.Boolean("Concluída", default=False, copy=False, tracking=True, help="Triagem encerrada — o paciente passa a aguardar o profissional.")

    # Empresa/filial — herdada da consulta pra manter unicidade de referência
    company_id = fields.Many2one(
        related="consulta_id.company_id", store=True, readonly=True,
        string="Filial",
    )

    # ── Alertas clínicos ──
    alerta_manual = fields.Text(
        "Alerta Adicional (manual)",
        tracking=True,
        help="Observações críticas que o médico precisa ver. "
             "Ex: paciente relatou dor forte no peito, alergia recente...",
    )
    alertas_computados = fields.Html(
        "Alertas Clínicos Automáticos",
        compute="_compute_alertas_computados",
        store=False, help="Alertas calculados dos sinais vitais (pressão, temperatura, frequência cardíaca, saturação) e da observação da triagem.")
    tem_alerta = fields.Boolean(
        "Tem Alerta",
        compute="_compute_tem_alerta",
        store=True, help="Há alerta clínico nesta triagem.")

    _ALERTA_DEPENDS = [
        "pressao_sistolica", "pressao_diastolica", "temperatura",
        "frequencia_cardiaca", "saturacao_o2", "alerta_manual",
    ]

    def _gerar_alertas_clinicos(self):
        """Lógica compartilhada — gera a lista de alertas de sinais vitais.
        Retorna dict {rec_id: [alertas]}."""
        resultado = {}
        for rec in self:
            alertas = []
            # Pressão arterial
            if rec.pressao_sistolica:
                if rec.pressao_sistolica >= 180 or (rec.pressao_diastolica and rec.pressao_diastolica >= 110):
                    alertas.append("🔴 <b>PA MUITO ALTA</b> — considerar urgência hipertensiva")
                elif rec.pressao_sistolica >= 140 or (rec.pressao_diastolica and rec.pressao_diastolica >= 90):
                    alertas.append("🟡 PA elevada")
                elif rec.pressao_sistolica < 90:
                    alertas.append("🔴 <b>PA BAIXA</b> — possível hipotensão")
            # Temperatura
            if rec.temperatura:
                if rec.temperatura >= 39.0:
                    alertas.append(f"🔴 <b>FEBRE ALTA</b> ({rec.temperatura}°C)")
                elif rec.temperatura >= 37.8:
                    alertas.append(f"🟡 Febre ({rec.temperatura}°C)")
                elif rec.temperatura > 0 and rec.temperatura < 35.5:
                    alertas.append(f"🔴 <b>HIPOTERMIA</b> ({rec.temperatura}°C)")
            # Frequência cardíaca
            if rec.frequencia_cardiaca:
                if rec.frequencia_cardiaca >= 120:
                    alertas.append(f"🟡 Taquicardia ({rec.frequencia_cardiaca} bpm)")
                elif 0 < rec.frequencia_cardiaca < 50:
                    alertas.append(f"🟡 Bradicardia ({rec.frequencia_cardiaca} bpm)")
            # Saturação
            if rec.saturacao_o2:
                if rec.saturacao_o2 < 90:
                    alertas.append(f"🔴 <b>DESSATURAÇÃO</b> ({rec.saturacao_o2}%)")
                elif rec.saturacao_o2 < 94:
                    alertas.append(f"🟡 SpO2 limítrofe ({rec.saturacao_o2}%)")
            # Alerta manual
            if rec.alerta_manual:
                alertas.append(f"⚠️ <b>Observação da triagem:</b> {rec.alerta_manual}")

            resultado[rec.id] = alertas
        return resultado

    @api.depends(*_ALERTA_DEPENDS)
    def _compute_alertas_computados(self):
        mapa = self._gerar_alertas_clinicos()
        for rec in self:
            alertas = mapa.get(rec.id, [])
            rec.alertas_computados = "<br/>".join(alertas) if alertas else False

    @api.depends(*_ALERTA_DEPENDS)
    def _compute_tem_alerta(self):
        mapa = self._gerar_alertas_clinicos()
        for rec in self:
            rec.tem_alerta = bool(mapa.get(rec.id))

    @api.depends("peso", "altura")
    def _compute_imc(self):
        for rec in self:
            if rec.peso and rec.altura:
                altura_m = rec.altura / 100.0
                rec.imc = round(rec.peso / (altura_m**2), 2) if altura_m else 0.0
            else:
                rec.imc = 0.0

    def action_concluir_triagem(self):
        for rec in self:
            rec.concluida = True
            triagem_data = {
                "pressao_sistolica": rec.pressao_sistolica,
                "pressao_diastolica": rec.pressao_diastolica,
                "temperatura": rec.temperatura,
                "peso": rec.peso,
                "saturacao_o2": rec.saturacao_o2,
            }
            rec.consulta_id.action_concluir_triagem(triagem_data=triagem_data)
        return {"type": "ir.actions.act_window_close"}

    def action_voltar_etapa(self):
        """Delega pra consulta, que tem a máquina de estados completa.
        Bloqueia se a consulta já estiver finalizada — imutabilidade."""
        self.ensure_one()
        if self.consulta_id.estado == "finalizada":
            raise UserError(_(
                "A consulta vinculada a esta triagem já foi finalizada. "
                "Não é mais possível voltar etapa — o registro é imutável."
            ))
        self.concluida = False
        self.consulta_id.action_voltar_etapa()

    def action_cancelar_atendimento(self):
        """Abre o assistente de cancelamento da consulta.

        Cancelava direto, sem motivo — o relatório recebia um "outro" que
        ninguém escolheu. Agora vai ao MESMO assistente da consulta, que
        delega a `gz_cancelar` (a porta única). A transição é conferida
        antes de abrir: consulta em atendimento recusa aqui, com a
        explicação da máquina de estados, em vez de depois do formulário
        preenchido.
        """
        self.ensure_one()
        if not validar_transicao(self.consulta_id, "cancelada"):
            return False   # já cancelada: duplo clique
        acao = self.env["ir.actions.act_window"]._for_xml_id(
            "gz_clinica.action_cancelar_consulta_wizard")
        acao["context"] = {"active_id": self.consulta_id.id}
        return acao

    def write(self, vals):
        """Bloqueia edição de triagem cuja consulta já foi finalizada —
        mesma regra de imutabilidade clínico-legal da consulta.
        Log via logger (message_post seria desfeito pelo raise)."""
        protegidas = self.filtered(lambda r: r.consulta_id.estado == "finalizada")
        if protegidas:
            _logger = logging.getLogger(__name__)
            _logger.warning(
                "Tentativa de edição de triagem de consulta finalizada: "
                "%s por usuário %s",
                protegidas.mapped("consulta_id.name"), self.env.user.name,
            )
            raise UserError(_(
                "A consulta vinculada a esta triagem já foi finalizada. "
                "A triagem não pode mais ser editada — o registro é imutável, "
                "conforme exige a legislação (CFM 1.821/2007 e LGPD)."
            ))
        resultado = super().write(vals)
        if any(k.startswith("anam_alergia") for k in vals) or \
                "paciente_id" in vals:
            self._gz_levar_alergias_ao_paciente()
        return resultado

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        registros._gz_levar_alergias_ao_paciente()
        return registros

    # A alergia da triagem chega à ficha do paciente (26/09/2026).
    # Antes, "penicilina" marcada na triagem gerava o alerta SÓ naquela
    # triagem: a ficha continuava sem alergia, o alerta do topo não
    # aparecia na consulta seguinte e o cruzamento com a prescrição não
    # tinha o que cruzar. Só ACRESCENTA (nunca apaga o que o paciente
    # já tinha), com a origem anotada, e não repete o que já consta.
    _GZ_ALERGIAS_TRIAGEM = (
        ("anam_alergia_latex", "látex"),
        ("anam_alergia_anestesico", "anestésico local"),
        ("anam_alergia_penicilina", "penicilina"),
        ("anam_alergia_dipirona", "dipirona/AINEs"),
    )

    def _gz_levar_alergias_ao_paciente(self):
        for rec in self:
            paciente = rec.paciente_id.sudo()
            if not paciente:
                continue
            relatadas = [rotulo for campo, rotulo in self._GZ_ALERGIAS_TRIAGEM
                         if rec[campo]]
            if rec.anam_alergia_outras:
                relatadas += [a.strip() for a in
                              rec.anam_alergia_outras.replace(";", ",").split(",")
                              if a.strip()]
            atuais = paciente.alergias or ""
            novas = [a for a in relatadas
                     if a.lower().split("/")[0] not in atuais.lower()]
            if not novas:
                continue
            data = fields.Date.context_today(rec).strftime("%d/%m/%Y")
            linhas = ["• %s (informada na triagem de %s)" % (a, data)
                      for a in novas]
            paciente.alergias = (atuais.rstrip() + "\n" if atuais.strip()
                                 else "") + "\n".join(linhas)

    def unlink(self):
        """Triagem contém sinais vitais registrados — dados clínicos
        do paciente. Nunca pode ser deletada, mesmo por gestores."""
        raise UserError(_(
            "Não é possível deletar registros de triagem. Os sinais vitais "
            "e observações registrados são dados clínicos do paciente e "
            "precisam ser preservados por lei.\n\n"
            "Se a triagem foi feita por engano, use 'Voltar Etapa' no "
            "formulário — o registro fica marcado como revertido no histórico."
        ))

