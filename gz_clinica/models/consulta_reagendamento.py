# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Reagendamento com histórico, e retorno programado.

REAGENDAMENTO
=============

O assistente "Escolher horário" (wizard/reagendar_wizard.py) lista as
vagas da grade única e chama ``gz_remarcar``. Antes ele editava
``data_hora`` digitada no escuro e registrava no chatter — honesto sobre
o que fez, mas com a informação em TEXTO LIVRE.

Consequência: não dá para contar quantas vezes um paciente remarcou,
nem separar remarcação pedida pelo paciente de remarcação imposta pela
clínica. As duas exigem respostas diferentes — a primeira é perfil de
falta, a segunda é problema de escala — e nenhuma das duas é
consultável hoje.

Este arquivo acrescenta a ESTRUTURA que faltava. O wizard existente
passa a gravá-la.

Por que isso importa
--------------------
Paciente que remarca três vezes seguidas não é o mesmo caso de quem
remarcou uma vez — o primeiro é candidato a falta, e a recepção deveria
saber disso ao confirmar. Com edição direta, essa informação nunca
existiu.

E do lado da clínica: horário liberado tarde demais é receita perdida.
Saber quantas remarcações partem da clínica (médico que faltou) contra
do paciente é o que permite agir sobre a causa.

O que foi decidido, e o que mudou em 12/10/2026 (D15)
----------------------------------------------------
Consulta AGENDADA continua sendo remarcada no próprio registro: o wizard
e o app editam ``data_hora``, somam o contador e registram o motivo. É o
gesto do dia a dia da recepção e não há o que preservar no horário antigo.

FALTA e CANCELADA são outra coisa: são fatos. Remarcar editando o
registro apagava a falta — o limite de faltas do plano
(``limites_uso.py``) e a taxa de no-show ficavam errados — e, desde a
trava do prontuário fechado (``gz_prontuario_imutavel``), nem isso
funcionava: o botão "Reagendar" aparecia e a gravação era recusada.

Agora a remarcação de falta ou cancelada cria uma consulta NOVA, ligada
pela ``gz_remarcada_de_id``. A original fica como estava e continua
contando. ``gz_remarcar`` devolve a consulta agendada (a própria ou a
nova), para quem chama abrir a certa.

O chatter continua contando a história para quem lê; os campos permitem
CONTAR e FILTRAR.


RETORNO PROGRAMADO
==================

O médico finaliza o atendimento e indica "volta em 30 dias". Hoje isso
vive na cabeça do paciente e no papel da receita.

Não criamos modelo próprio de "recall": um retorno É uma consulta
futura. Modelo paralelo duplicaria agenda, conflito, confirmação e
histórico — e a régua de automação precisaria aprender um segundo
vocabulário.

O que existe aqui são três campos, a ação "Agendar retorno" (que abre o
assistente "Escolher horário" com tipo retorno e o profissional da
consulta) e ``gz_agendar_retorno``, que marca o retorno. A cobrança de
quem não voltou fica com o motor de réguas, que já trata canal, horário,
opt-in e não-duplicação.

O elo fecha por QUALQUER canal (12/10/2026): a consulta marcada para quem
tem retorno pendente com o mesmo profissional, até o previsto + 30 dias,
liga-se sozinha à original e vira tipo "Retorno". Antes só o botão
preenchia ``gz_retorno_de_id``, e um retorno marcado pelo portal, pelo
WhatsApp ou pelo assistente ficava "pendente" para sempre.
"""
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gz_selecoes import QUEM_CANCELOU

_logger = logging.getLogger(__name__)

#: Até quantos dias depois do retorno previsto uma consulta nova com o
#: mesmo profissional ainda é considerada o retorno.
JANELA_RETORNO_DIAS = 30

#: Tipos de agendamento que podem ser o retorno. Urgência e sessão de
#: procedimento não são: não se ligam sozinhas.
TIPOS_QUE_PODEM_SER_RETORNO = ("consulta", "retorno", "encaixe",
                               "teleatendimento")

MOTIVOS_REAGENDAMENTO = [
    ("paciente", "Paciente pediu"),
    ("clinica", "Clínica precisou remarcar"),
    ("profissional", "Profissional indisponível"),
    ("outro", "Outro"),
]

#: "Quem pediu" do assistente "Escolher horário": as três respostas que a
#: recepção sabe dar sem pensar. Mesmas chaves de MOTIVOS_REAGENDAMENTO
#: (o "outro" continua aceito pela API do app) e o mesmo vocabulário de
#: quem cancelou (`gz_selecoes.QUEM_CANCELOU`).
QUEM_PEDIU_REMARCACAO = QUEM_CANCELOU


class ConsultaReagendamento(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_remarcacao_motivo = fields.Selection(
        MOTIVOS_REAGENDAMENTO, string="Motivo da remarcação",
        readonly=True, copy=False, help="Por que a consulta foi remarcada. Alimenta o relatório de remarcações.")
    gz_remarcacao_obs = fields.Char(
        string="Detalhe da remarcação", readonly=True, copy=False, help="Detalhe livre da remarcação.")

    gz_remarcacoes = fields.Integer(
        string="Vezes remarcada", default=0, readonly=True, copy=False,
        help="Quantas vezes esta consulta já foi remarcada. Três "
             "remarcações seguidas é perfil de falta — a recepção "
             "deveria saber isso ao confirmar.\n\n"
             "Campo simples e não computado: a consulta agendada é "
             "remarcada no próprio registro (soma 1), e a que nasce da "
             "remarcação de uma falta ou cancelada já vem com o número da "
             "original + 1.")

    # D15 (upgrade clínico, tarefa T3): remarcar uma falta ou uma
    # cancelada cria consulta NOVA apontando para a original — a falta
    # continua contando no limite do plano.
    gz_remarcada_de_id = fields.Many2one(
        "gz.clinica.consulta", string="Remarcada de",
        index="btree_not_null", readonly=True, copy=False,
        help="Consulta original (falta ou cancelada) de que esta é a "
             "remarcação. A original continua no histórico e conta no "
             "limite de faltas.")

    @api.private
    def gz_remarcar(self, nova_data, motivo_tipo="paciente", observacao="",
                    profissional_id=None, tipo_consulta_id=None,
                    encaixe_motivo=None):
        """Reagenda a consulta. Usado pelo wizard E pela API do app.

        Devolve a consulta AGENDADA: a própria (origem agendada, editada
        no lugar) ou a nova (origem falta ou cancelada, D15). Quem chama
        deve abrir/serializar o retorno, não a origem.

        A lógica vivia dentro do action_reagendar do wizard. Extraída
        porque o app precisa da MESMA regra — estados permitidos,
        contador, motivo estruturado, chatter da consulta e do paciente.

        Duplicar no controller significaria duas versões divergindo no
        primeiro ajuste, e a do app seria a que ninguém revisa.

        Opcionais do assistente "Escolher horário" (A5), no fim da
        assinatura para não mudar quem já chama:

        * ``tipo_consulta_id`` — o serviço da marcação, quando muda (a
          duração vem dele, a mesma da vaga oferecida);
        * ``encaixe_motivo`` — remarcação fora da agenda: a consulta
          agendada vira tipo "Encaixe" com o motivo. Vai na MESMA escrita
          da data, porque a validação da agenda lê o encaixe nela; e, na
          falta ou cancelada, vai só na consulta nova (a original é fato
          e não muda).

        A confirmação dada para o horário antigo cai aqui, para TODOS os
        canais (integrador da onda 2): o horário novo pede resposta nova.
        Antes só o portal limpava, à mão; a recepção, o app, a extensão e
        o MCP remarcavam e a consulta seguia "Confirmada" para um horário
        que o paciente nunca confirmou — e a régua de confirmação não a
        cobrava. A consulta nova (falta/cancelada) já nasce sem
        confirmação (`copy=False` e os valores explícitos abaixo).
        """
        self.ensure_one()
        if self.estado not in ("agendada", "cancelada", "falta"):
            raise UserError(_(
                "Só é possível reagendar consultas nos estados 'Agendada', "
                "'Cancelada' ou 'Falta'. A consulta atual está em '%s'."
            ) % dict(self._fields["estado"].selection).get(
                self.estado, self.estado))

        data_antiga = self.data_hora
        if self.estado == "agendada":
            consulta = self
            vals = {
                "data_hora": nova_data,
                "gz_remarcacao_motivo": motivo_tipo,
                "gz_remarcacao_obs": observacao or False,
                "gz_remarcacoes": (self.gz_remarcacoes or 0) + 1,
                # Horário novo, resposta nova (uma regra só, todo canal).
                "gz_confirmada": False,
                "gz_confirmada_canal": False,
                "gz_confirmada_em": False,
            }
            if profissional_id:
                vals["profissional_id"] = profissional_id
            if tipo_consulta_id and tipo_consulta_id != self.tipo_consulta_id.id:
                vals["tipo_consulta_id"] = tipo_consulta_id
            if encaixe_motivo:
                vals.update(tipo_visita="encaixe", encaixe_motivo=encaixe_motivo)
            self.write(vals)
        else:
            consulta = self._gz_remarcar_em_nova(
                nova_data, motivo_tipo, observacao, profissional_id,
                tipo_consulta_id=tipo_consulta_id,
                encaixe_motivo=encaixe_motivo)

        msg = Markup(
            "🔄 <b>Consulta reagendada</b><br/>"
            "De: {}<br/>Para: {}<br/>Motivo: {}"
        ).format(
            self._gz_quando_texto(data_antiga),
            consulta._gz_quando_texto(consulta.data_hora),
            observacao or dict(MOTIVOS_REAGENDAMENTO).get(motivo_tipo, "—"))
        if consulta != self:
            msg += Markup("<br/>Remarcação da consulta {} ({}).").format(
                self.name or "?",
                dict(self._fields["estado"].selection).get(self.estado))
        consulta.message_post(body=msg, message_type="comment",
                              subtype_xmlid="mail.mt_note")
        # `sudo()` pela mesma razão do `_gz_registrar_no_paciente`: o
        # rastro no prontuário é registro de sistema, e sem ele quem
        # reagenda precisa de escrita em `res.partner`.
        #
        # Aqui pesa mais: o PORTAL chama este caminho quando o paciente
        # remarca sozinho. Um usuário de portal não tem permissão em
        # `res.partner` nem deveria ter — e a remarcação estouraria com
        # a mensagem genérica de segurança.
        consulta.paciente_id.sudo().with_context(
            gz_registro_clinico=True
        ).message_post(
            body=msg + Markup(" — Consulta {}").format(consulta.name or "?"),
            message_type="comment", subtype_xmlid="mail.mt_note")

        if consulta.gz_remarcacoes >= 3:
            consulta.message_post(body=Markup(
                "⚠ <b>{}ª remarcação</b> desta consulta. "
                "Vale confirmar presença por telefone."
            ).format(consulta.gz_remarcacoes))
        return consulta

    def _gz_remarcar_em_nova(self, nova_data, motivo_tipo, observacao,
                             profissional_id, tipo_consulta_id=None,
                             encaixe_motivo=None):
        """Falta ou cancelada: nasce a consulta nova, a original fica (D15).

        Copia o que define a marcação (paciente, profissional, sala, tipo,
        serviço, duração, motivo do encaixe, sala virtual, elo do
        retorno), e só isso: SOAP, CID e triagem são do atendimento que
        não aconteceu. Convênio e carteirinha não são copiados — são
        avaliados de novo na data nova pelo próprio modelo. O canal é o
        de quem remarca (padrão de `gz_canal`).

        Serviço trocado no assistente: vale o novo, com a duração dele (a
        da vaga oferecida), não a da original. Encaixe pedido: a nova nasce
        tipo "Encaixe" com o motivo informado.
        """
        self.ensure_one()
        vals = {
            "paciente_id": self.paciente_id.id,
            "profissional_id": profissional_id or self.profissional_id.id,
            "company_id": self.company_id.id,
            "data_hora": nova_data,
            "tipo_visita": self.tipo_visita,
            "tipo_consulta_id": self.tipo_consulta_id.id,
            "duracao_minutos": self.duracao_minutos,
            "gz_remarcada_de_id": self.id,
            "gz_remarcacao_motivo": motivo_tipo,
            "gz_remarcacao_obs": observacao or False,
            "gz_remarcacoes": (self.gz_remarcacoes or 0) + 1,
        }
        if tipo_consulta_id and tipo_consulta_id != self.tipo_consulta_id.id:
            vals["tipo_consulta_id"] = tipo_consulta_id
            del vals["duracao_minutos"]
        if self.consultorio_id:
            vals["consultorio_id"] = self.consultorio_id.id
        if encaixe_motivo:
            vals.update(tipo_visita="encaixe", encaixe_motivo=encaixe_motivo)
        elif self.encaixe_motivo:
            vals["encaixe_motivo"] = self.encaixe_motivo
        if self.gz_teleatendimento_link:
            vals["gz_teleatendimento_link"] = self.gz_teleatendimento_link
        origem_retorno = self.gz_retorno_de_id
        if origem_retorno:
            vals["gz_retorno_de_id"] = origem_retorno.id
        nova = self.create(vals)

        # O retorno que faltou foi remarcado: a origem passa a apontar a
        # nova. Senão ela fica "agendada" apontando uma falta — o retorno
        # nunca é cobrado nem aparece como feito. `sudo()`: a origem é
        # finalizada e o campo é de sistema (`CAMPOS_POS_ATENDIMENTO`).
        if origem_retorno and origem_retorno.gz_retorno_agendado_id == self:
            origem_retorno.sudo().gz_retorno_agendado_id = nova.id

        self.message_post(body=Markup(
            "🔄 <b>Remarcada</b>: nova consulta {} para {}. Esta continua "
            "no histórico como {}."
        ).format(nova.name or "?", nova._gz_quando_texto(nova.data_hora),
                 dict(self._fields["estado"].selection).get(self.estado)),
            message_type="comment", subtype_xmlid="mail.mt_note")
        return nova

    def _gz_quando_texto(self, quando):
        """Data e hora no fuso da FILIAL (nunca em UTC, nem no do usuário)."""
        if not quando:
            return "—"
        return self._gz_local(quando).strftime("%d/%m/%Y %H:%M")

    def action_gz_ver_remarcacoes(self):
        """Consultas do paciente que já foram remarcadas.

        É o histórico do paciente, que é a pergunta que a recepção
        realmente faz: "esse aqui costuma remarcar?". Inclui as que
        nasceram da remarcação de uma falta ou cancelada.
        """
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_gz_ver_remarcacoes", self.env.uid)
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Remarcações de %s") % self.paciente_id.name,
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.paciente_id.id),
                       "|", ("gz_remarcacoes", ">", 0),
                       ("gz_remarcada_de_id", "!=", False)],
        }


class ConsultaRetorno(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_retorno_previsto = fields.Date(
        string="Retorno previsto para", tracking=True,
        help="Preenchido ao finalizar o atendimento. É o que alimenta a "
             "régua de retorno — sem data, ninguém é lembrado.")
    gz_retorno_motivo = fields.Char(
        string="Motivo do retorno",
        help="Aparece na mensagem enviada ao paciente. 'Reavaliação da "
             "pressão' funciona melhor que 'retorno'.")
    gz_retorno_de_id = fields.Many2one(
        "gz.clinica.consulta", string="Retorno de", readonly=True,
        copy=False, index="btree_not_null", help="Consulta original da qual esta é retorno.")
    gz_retorno_agendado_id = fields.Many2one(
        "gz.clinica.consulta", string="Retorno agendado", readonly=True,
        copy=False, help="Retorno já marcado a partir desta consulta.")
    gz_retorno_pendente = fields.Boolean(
        string="Retorno não agendado", compute="_compute_gz_retorno_pendente",
        store=True,
        help="Tem retorno previsto e ninguém marcou. É a lista de "
             "trabalho da recepção — e a receita que se perde em "
             "silêncio quando ninguém olha.")

    @api.depends("gz_retorno_previsto", "gz_retorno_agendado_id", "estado")
    def _compute_gz_retorno_pendente(self):
        for rec in self:
            rec.gz_retorno_pendente = bool(
                rec.gz_retorno_previsto
                and not rec.gz_retorno_agendado_id
                and rec.estado == "finalizada")

    def _gz_checar_retorno_previsto(self):
        self.ensure_one()
        if not self.gz_retorno_previsto:
            raise UserError(self.env._(
                "Esta consulta não tem retorno previsto.\n\n"
                "Informe a data em «Retorno previsto para» antes de "
                "agendar."))

    def action_gz_agendar_retorno(self):
        """Abre o assistente "Escolher horário" para marcar o retorno.

        O assistente nasce com tipo "Retorno", o MESMO profissional e as
        vagas a partir da semana da data prevista — retorno com outro
        médico é exceção, e a recepção troca se precisar (A5).

        Antes abria o formulário da consulta às 08:00 da data prevista,
        sem mostrar vaga nenhuma: a recepção digitava a hora no escuro e
        esbarrava no conflito (parecer_ux A12).

        Retorno já marcado: abre ele, em vez de marcar outro.
        """
        self._gz_checar_retorno_previsto()
        if self.gz_retorno_agendado_id:
            return {
                "type": "ir.actions.act_window",
                "res_model": "gz.clinica.consulta",
                "res_id": self.gz_retorno_agendado_id.id,
                "view_mode": "form",
            }
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Agendar retorno"),
            "res_model": "gz.clinica.reagendar.wizard",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_consulta_id": self.id,
                "default_modo": "retorno",
            },
        }

    def gz_agendar_retorno(self, data_hora, profissional_id=None,
                           tipo_consulta_id=None, consultorio_id=None,
                           encaixe_motivo=None):
        """Marca o retorno desta consulta e devolve a consulta nova.

        Mesmo paciente, tipo "Retorno" e o elo `gz_retorno_de_id` (o
        `create` deste arquivo fecha o elo na origem). Profissional e
        serviço: os informados, ou o profissional desta consulta e o
        serviço padrão dele (o mesmo que a grade usou para a duração).
        A sala é a da vaga escolhida.

        A empresa é a do profissional, e convênio e carteirinha são
        avaliados pelo próprio modelo na data do retorno (T4) — não são
        copiados desta consulta.

        Encaixe (fora da agenda): tipo "Encaixe", com o motivo; o elo do
        retorno continua.
        """
        self._gz_checar_retorno_previsto()
        if self.gz_retorno_agendado_id:
            raise UserError(self.env._(
                "O retorno desta consulta já está agendado (%(consulta)s, "
                "%(quando)s).",
                consulta=self.gz_retorno_agendado_id.name or "?",
                quando=self._gz_quando_texto(
                    self.gz_retorno_agendado_id.data_hora)))
        vals = {
            "paciente_id": self.paciente_id.id,
            "profissional_id": profissional_id or self.profissional_id.id,
            "data_hora": data_hora,
            "tipo_visita": "retorno",
            "gz_retorno_de_id": self.id,
        }
        if tipo_consulta_id:
            vals["tipo_consulta_id"] = tipo_consulta_id
        if consultorio_id:
            vals["consultorio_id"] = consultorio_id
        if encaixe_motivo:
            vals.update(tipo_visita="encaixe", encaixe_motivo=encaixe_motivo)
        return self.create(vals)

    @api.model
    def _gz_retorno_pendente_para(self, vals):
        """Consulta finalizada de que a marcação em `vals` é o retorno.

        Mesmo paciente e mesmo profissional, retorno pendente, consulta
        original anterior à nova, e a nova até o previsto + 30 dias (data
        local da filial). Só para marcação AGENDADA de um tipo que pode
        ser retorno; quem já informou o elo não é procurado.

        Busca com `sudo()` restrita ao paciente e ao profissional da
        própria marcação: o portal cria como usuário público.
        """
        contexto = self.env.context

        def valor(campo):
            return (vals[campo] if campo in vals
                    else contexto.get("default_" + campo))

        if valor("gz_retorno_de_id"):
            return self.browse()
        if (valor("estado") or "agendada") != "agendada":
            return self.browse()
        if (valor("tipo_visita") or "consulta") not in \
                TIPOS_QUE_PODEM_SER_RETORNO:
            return self.browse()
        paciente_id, profissional_id = (valor("paciente_id"),
                                        valor("profissional_id"))
        if not (paciente_id and profissional_id):
            return self.browse()
        quando = (fields.Datetime.to_datetime(valor("data_hora"))
                  or fields.Datetime.now())
        empresa = self.env["res.company"].browse(
            valor("company_id") or self.env.company.id)
        dia_local = self._gz_local(quando, empresa).date()
        return self.sudo().search([
            ("paciente_id", "=", int(paciente_id)),
            ("profissional_id", "=", int(profissional_id)),
            ("gz_retorno_pendente", "=", True),
            ("data_hora", "<", quando),
            ("gz_retorno_previsto", ">=",
             dia_local - timedelta(days=JANELA_RETORNO_DIAS)),
        ], order="data_hora desc", limit=1).with_env(self.env)

    @api.model_create_multi
    def create(self, vals_list):
        """Liga e fecha o elo do retorno, por qualquer canal.

        No create e não no agendar: o retorno pode ser criado direto na
        agenda, pelo portal, pelo app, pela extensão ou pelo assistente —
        e aí o elo ficaria aberto, com a consulta original constando como
        pendente para sempre.

        Consulta com elo de retorno (informado ou achado) e tipo
        "consulta" passa a ser do tipo "Retorno".
        """
        contexto = self.env.context
        for vals in vals_list:
            origem = self._gz_retorno_pendente_para(vals)
            if origem:
                vals["gz_retorno_de_id"] = origem.id
            tem_elo = vals.get("gz_retorno_de_id") or (
                "gz_retorno_de_id" not in vals
                and contexto.get("default_gz_retorno_de_id"))
            tipo = vals.get("tipo_visita",
                            contexto.get("default_tipo_visita")) or "consulta"
            if tem_elo and tipo == "consulta":
                vals["tipo_visita"] = "retorno"
        registros = super().create(vals_list)
        for rec in registros:
            # `sudo()`: a origem é finalizada (o campo é pós-atendimento)
            # e quem marca pode ser o usuário público do portal.
            origem = rec.gz_retorno_de_id.sudo()
            if origem and not origem.gz_retorno_agendado_id:
                origem.gz_retorno_agendado_id = rec.id
                origem.message_post(body=Markup(
                    "📅 Retorno agendado para <b>{}</b>"
                ).format(rec._gz_quando_texto(rec.data_hora)))
        return registros
