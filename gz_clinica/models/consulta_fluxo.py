# -*- coding: utf-8 -*-
"""Fluxo de atendimento: as ações que movem a consulta pelos estados.

Separado de ``consulta.py`` porque são responsabilidades distintas — lá
ficam os dados e o que se calcula a partir deles; aqui, o que acontece com
o paciente ao longo do atendimento.

O arquivo original tinha 947 linhas e 37 métodos: o tipo de arquivo que
todo mundo abre e ninguém lê inteiro. A divisão é o mesmo modelo via
``_inherit`` — nenhuma mudança de comportamento, e a suíte de 71 testes
existia justamente para provar isso.

A validação de cada transição vive em ``consulta_estados``; todas as
ações passam por ``_gz_mudar_estado``.

Cancelamento: uma porta só (upgrade clínico, 12/10/2026)
-------------------------------------------------------
``gz_cancelar(motivo, observacao=None, canal=None, quem=None)`` é o ÚNICO
lugar que leva a consulta a "cancelada". Assistente, triagem, portal,
aplicativo, extensão, MCP, ausência do profissional e rotina de falta
chegam por ele. Antes eram três caminhos: o assistente gravava o estado
direto (furava a máquina e cancelava quem estava no consultório), o
portal mandava o motivo para um contexto que ninguém lia, e o motivo só
existia como texto no histórico — o relatório não tinha o que agrupar.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Guarda de papel nas ações do fluxo. Os métodos são públicos:
# qualquer usuário autenticado os chama por RPC, com ou sem botão
# na tela. Esconder o botão é UX; recusar no método é o que
# protege.
from .gz_papeis import exige_papel

from .consulta_estados import (
    anterior as estado_anterior_de,
    pode_marcar_falta,
    validar as validar_transicao,
)
from .gz_selecoes import (
    CANAIS, MOTIVOS_CANCELAMENTO, QUEM_CANCELOU, QUEM_POR_MOTIVO,
)

#: Códigos que o assistente da v83, o MCP (`mcp_agenda.py:28`) e a
#: extensão da recepção (`api.py:868-872`) mandam → código novo. Os quatro
#: continuam na lista nova com o mesmo nome; o mapa existe para que
#: renomear um código novo amanhã não quebre quem ainda manda o antigo.
MOTIVOS_LEGADOS = {
    "paciente_desmarcou": "paciente_desmarcou",
    "clinica_desmarcou": "clinica_desmarcou",
    "erro_agendamento": "erro_agendamento",
    "outro": "outro",
}

#: Canais em que quem fala é o próprio paciente: o motivo "outro" que
#: chega por eles é do paciente (QUEM_POR_MOTIVO, comentário do "outro").
CANAIS_DO_PACIENTE = ("portal", "app", "whatsapp")

#: Campos do cancelamento — gravados juntos por `gz_cancelar`, limpos
#: juntos por `action_reabrir`.
CAMPOS_CANCELAMENTO = (
    "gz_cancelamento_motivo", "gz_cancelamento_quem", "gz_cancelamento_canal",
    "gz_cancelamento_obs", "gz_cancelado_em", "gz_cancelamento_antecedencia_h",
)


class ConsultaFluxo(models.Model):
    _inherit = "gz.clinica.consulta"

    # ------------------------------------------------------------------
    # Cancelamento estruturado (upgrade clínico)
    # ------------------------------------------------------------------
    # Onda 0 (12/10/2026): só a declaração. Quem grava é o
    # `gz_cancelar(motivo, observacao, canal, quem)` da tarefa T2 — a
    # porta única do cancelamento para assistente, triagem, portal,
    # aplicativo, extensão, MCP e rotina de falta.
    gz_cancelamento_motivo = fields.Selection(
        MOTIVOS_CANCELAMENTO, string="Motivo do cancelamento",
        readonly=True, copy=False, index=True,
        help="Por que a consulta foi cancelada. Alimenta a taxa de "
             "cancelamento e o relatório de faltas e cancelamentos.")
    gz_cancelamento_quem = fields.Selection(
        QUEM_CANCELOU, string="Quem cancelou", readonly=True, copy=False,
        help="De quem partiu o cancelamento: paciente, clínica ou "
             "profissional. Separa perfil de falta de problema de escala.")
    gz_cancelamento_canal = fields.Selection(
        CANAIS, string="Canal do cancelamento", readonly=True, copy=False,
        help="Por onde o cancelamento chegou: recepção, telefone, "
             "WhatsApp, portal, aplicativo, assistente ou lista de espera.")
    gz_cancelamento_obs = fields.Char(
        string="Detalhe do cancelamento", readonly=True, copy=False,
        help="Observação livre registrada no cancelamento.")
    gz_cancelado_em = fields.Datetime(
        string="Cancelada em", readonly=True, copy=False,
        help="Quando a consulta foi cancelada.")
    gz_cancelamento_antecedencia_h = fields.Float(
        string="Antecedência do cancelamento (h)", readonly=True,
        copy=False,
        help="Horas entre o cancelamento e o horário marcado. Pouca "
             "antecedência é vaga que não dá mais para preencher.")

    # Não gravado: depende de "agora". Só controla o botão — a regra que
    # recusa a falta antes do horário está em `consulta_estados.validar`.
    gz_pode_marcar_falta = fields.Boolean(
        string="Pode marcar falta", compute="_compute_gz_pode_marcar_falta",
        help="Verdadeiro quando o horário da consulta já passou e o "
             "paciente não começou a ser atendido. Antes do horário, quem "
             "avisou que não vem é cancelamento, não falta.")

    @api.depends("estado", "data_hora")
    def _compute_gz_pode_marcar_falta(self):
        for rec in self:
            rec.gz_pode_marcar_falta = pode_marcar_falta(rec)

    # ------------------------------------------------------------------
    # Cancelamento: a porta única
    # ------------------------------------------------------------------
    # Mesma guarda do `action_confirmar_cancelamento`: o método é público
    # por RPC. Portal, aplicativo e rotinas chamam com `sudo()` (o
    # `_gz_exigir_papel` deixa passar o superusuário técnico).
    @api.private
    @exige_papel("recepcao", "medico", "dentista", "admin")
    def gz_cancelar(self, motivo, observacao=None, canal=None, quem=None):
        """Cancela a consulta com motivo estruturado.

        :param motivo: código de MOTIVOS_CANCELAMENTO, ou um dos quatro
            códigos antigos (MOTIVOS_LEGADOS).
        :param observacao: detalhe livre (vai escapado para o histórico).
        :param canal: código de CANAIS. ``None`` (padrão) = deduzido do
            contexto ``gz_canal``, depois do usuário (share = portal),
            senão recepção. ``False`` = não informado (histórico).
        :param quem: paciente, clínica ou profissional. Para os motivos
            com dono (QUEM_POR_MOTIVO) é deduzido e, se informado, tem de
            casar; no "outro", vem do canal quando não informado.
        :returns: True. ``UserError`` se a transição for inválida
            (``consulta_estados.TRANSICOES``) ou um código for desconhecido.

        Repetir sobre consulta já cancelada não é erro (duplo clique) e
        não reescreve o motivo registrado.
        """
        motivo = self._gz_motivo_cancelamento(motivo)
        if canal is None:
            canal = self._gz_canal_cancelamento()
        elif canal and canal not in dict(CANAIS):
            raise UserError(self.env._(
                "Canal de cancelamento desconhecido: %(canal)s.\n\n"
                "Use um destes: %(lista)s."
            ) % {"canal": canal, "lista": ", ".join(dict(CANAIS))})
        quem = self._gz_quem_cancelou(motivo, canal, quem)
        observacao = (observacao or "").strip() or False
        agora = fields.Datetime.now()
        rotulo_motivo = dict(MOTIVOS_CANCELAMENTO)[motivo]
        rotulo_quem = dict(QUEM_CANCELOU)[quem]
        for rec in self:
            antecedencia = 0.0
            if rec.data_hora:
                antecedencia = round(
                    (rec.data_hora - agora).total_seconds() / 3600.0, 2)
            if not rec._gz_mudar_estado("cancelada", {
                    "gz_cancelamento_motivo": motivo,
                    "gz_cancelamento_quem": quem,
                    "gz_cancelamento_canal": canal or False,
                    "gz_cancelamento_obs": observacao,
                    "gz_cancelado_em": agora,
                    "gz_cancelamento_antecedencia_h": antecedencia}):
                continue
            # `.format()` escapa cada valor: a observação é texto do
            # usuário (ou do paciente, pelo portal) e não vira HTML.
            corpo = Markup(
                "❌ <b>Consulta cancelada</b> — {}<br/>Motivo: {}<br/>"
                "Quem cancelou: {}").format(rec.name, rotulo_motivo,
                                            rotulo_quem)
            if canal:
                corpo += Markup(" · Canal: {}").format(dict(CANAIS)[canal])
            if observacao:
                corpo += Markup("<br/>Obs: {}").format(observacao)
            if quem != "paciente" and motivo != "erro_agendamento":
                corpo += Markup("<br/>{}").format(self.env._(
                    "Não conta como falta do paciente; remarque com ele."))
            rec.message_post(body=corpo, message_type="comment",
                             subtype_xmlid="mail.mt_note")
            rec._gz_registrar_no_paciente(corpo)
        return True

    def _gz_motivo_cancelamento(self, motivo):
        """Código novo do motivo; recusa o desconhecido com a lista."""
        codigo = MOTIVOS_LEGADOS.get(motivo, motivo)
        if codigo not in dict(MOTIVOS_CANCELAMENTO):
            raise UserError(self.env._(
                "Motivo de cancelamento desconhecido: %(motivo)s.\n\n"
                "Use um destes: %(lista)s."
            ) % {"motivo": motivo,
                 "lista": ", ".join(dict(MOTIVOS_CANCELAMENTO))})
        return codigo

    def _gz_canal_cancelamento(self):
        """Por onde o cancelamento chegou, quando quem chama não diz.

        A MESMA regra do canal do agendamento (`_default_gz_canal`,
        consulta_tipo.py): contexto ``gz_canal`` (assistente,
        aplicativo…) → usuário share (portal; com ``sudo()`` o usuário
        continua o paciente) → recepção. Uma regra só (integrador da
        onda 1, A14): eram duas cópias, e a próxima porta de entrada
        acrescentada a uma ficaria fora da outra.
        """
        return self._default_gz_canal()

    def _gz_quem_cancelou(self, motivo, canal, quem=None):
        """Quem cancelou: do motivo, ou (no "outro") informado ou do canal."""
        if quem and quem not in dict(QUEM_CANCELOU):
            raise UserError(self.env._(
                "Quem cancelou deve ser um destes: %s."
            ) % ", ".join(dict(QUEM_CANCELOU)))
        dono = QUEM_POR_MOTIVO.get(motivo)
        if dono:
            if quem and quem != dono:
                raise UserError(self.env._(
                    "O motivo \"%(motivo)s\" é sempre de %(dono)s — não de "
                    "%(quem)s. Escolha outro motivo ou \"Outro\"."
                ) % {"motivo": dict(MOTIVOS_CANCELAMENTO)[motivo],
                     "dono": dict(QUEM_CANCELOU)[dono],
                     "quem": dict(QUEM_CANCELOU)[quem]})
            return dono
        if quem:
            return quem
        return "paciente" if canal in CANAIS_DO_PACIENTE else "clinica"

    def _gz_motivo_do_contexto(self):
        """(motivo, observação) a partir do contexto ``gz_motivo_cancelamento``.

        O portal manda ali o texto do paciente (ou "Cancelado pelo
        portal"); a triagem não mandava nada. Código conhecido vira motivo;
        texto livre vira "outro", com o texto como detalhe.
        """
        texto = (self.env.context.get("gz_motivo_cancelamento") or "").strip()
        codigo = MOTIVOS_LEGADOS.get(texto, texto)
        if codigo in dict(MOTIVOS_CANCELAMENTO):
            return codigo, None
        return "outro", texto or None

    # ------------------------------------------------------------------
    # Máquina de estados
    # ------------------------------------------------------------------
    def _gz_registrar_no_paciente(self, texto):
        """Anota o evento no histórico do paciente.

        As dez ações de fluxo repetiam este bloco quase idêntico —
        ``message_post`` com ``message_type`` e ``subtype_xmlid`` fixos.
        Além da repetição, cada cópia era uma chance de alguém esquecer o
        subtipo e o registro virar notificação para os seguidores em vez
        de nota interna.

        Recebe ``Markup`` já montado: a construção varia demais entre as
        ações para caber num parâmetro só.
        """
        self.ensure_one()
        if not self.paciente_id:
            return
        # `sudo()` — o rastro no prontuário é registro de SISTEMA.
        #
        # Sem ele, quem move o fluxo precisa de permissão de escrita em
        # `res.partner`. A enfermagem não tem, e iniciar uma triagem
        # estourava `AccessError` — a mensagem genérica de segurança,
        # que não diz qual modelo.
        #
        # O paciente não é dado do usuário aqui: é o destino do rastro.
        # Quem decide o que se registra é o fluxo, não quem clicou.
        #
        # Mesmo caso do `gz_clinica_whatsapp`, corrigido na rodada
        # anterior — e a coerência é o que faltava nos dois.
        self.paciente_id.sudo().with_context(
            gz_registro_clinico=True
        ).message_post(
            body=texto,
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )

    def _gz_mudar_estado(self, destino, extra=None):
        """Muda a situação validando a origem.

        A regra fica em ``consulta_estados.TRANSICOES``, não espalhada
        pelas ações — ver a docstring daquele módulo.

        :returns: True quando mudou; False quando já estava no destino
            (duplo clique, ou dois usuários na mesma tela — não é erro).
        """
        self.ensure_one()
        if not validar_transicao(self, destino):
            return False
        vals = {"estado": destino}
        if extra:
            vals.update(extra)
        self.write(vals)
        return True

    # Check-in é da recepção — é quem recebe o paciente.
    @exige_papel("recepcao", "admin")
    def action_fazer_checkin(self, observacao=False):
        for rec in self:
            if not rec._gz_mudar_estado(
                    "sala_espera",
                    {"hora_checkin": fields.Datetime.now()}):
                continue
            msg = Markup("✅ <b>Check-in realizado</b> — Consulta {}").format(rec.name)
            if observacao:
                msg += Markup("<br/>Observação: {}").format(observacao)
            rec._gz_registrar_no_paciente(msg)

    # Recepção ou enfermagem chamam: as duas veem a fila.
    @exige_papel("recepcao", "enfermagem", "admin")
    def action_chamar_para_triagem(self):
        """Chama o paciente da Sala de Espera pra Triagem.
        Pode ser acionado pela triagem quando há vaga."""
        for rec in self:
            if not rec._gz_mudar_estado("aguardando_triagem"):
                continue
            # Entra na fila de chamada de TRIAGEM (1ª chamada no painel)
            self.env["gz.clinica.fila"].sudo().create(
                {"consulta_id": rec.id, "etapa": "triagem"}
            )
            rec._gz_registrar_no_paciente(Markup("🔔 <b>Chamado para Triagem</b> — {}").format(rec.name))

    # Quem faz a triagem inicia. Recepção não afere sinais vitais.
    @api.private
    @exige_papel("enfermagem", "admin")
    def action_iniciar_triagem(self):
        for rec in self:
            if not rec._gz_mudar_estado("em_triagem"):
                continue
            # (fila.estado é derivado de consulta.estado — sem sync manual)
            rec._gz_registrar_no_paciente(Markup("🩺 <b>Triagem iniciada</b> — {}").format(rec.name))

    @exige_papel("enfermagem", "admin")
    def action_iniciar_triagem_e_abrir(self):
        self.ensure_one()
        if self.estado == "aguardando_triagem":
            self.action_iniciar_triagem()
        triagem = self.triagem_id
        if not triagem:
            triagem = self.env["gz.clinica.triagem"].create(
                {
                    "consulta_id": self.id,
                    "responsavel_id": self.triagem_responsavel_id.id or False,
                }
            )
        return {
            "type": "ir.actions.act_window",
            "name": _("Triagem"),
            "res_model": "gz.clinica.triagem",
            "view_mode": "form",
            "res_id": triagem.id,
            "target": "current",
        }

    # Concluir triagem é assinar o que foi aferido.
    @exige_papel("enfermagem", "admin")
    def action_concluir_triagem(self, triagem_data=None):
        """Chamado pelo modelo de Triagem quando o registro é concluído.

        triagem_data deixou de ser usado aqui — os sinais vitais saíram
        da mensagem na ficha do paciente (ver o comentário abaixo). O
        parâmetro permanece na assinatura de propósito: removê-lo
        quebraria o chamador em triagem.py e qualquer integração que
        venha a passar o dado, sem nenhum ganho.
        """
        for rec in self:
            if not rec._gz_mudar_estado("aguardando_medico"):
                continue
            # Entrada na fila de ATENDIMENTO é um evento (registro criado);
            # o estado da fila é derivado de consulta.estado — sem sync.
            self.env["gz.clinica.fila"].sudo().create(
                {"consulta_id": rec.id, "etapa": "atendimento"}
            )
            # Só a ETAPA na ficha do paciente — sem sinais vitais.
            #
            # A mensagem trazia PA, temperatura, peso e SpO2. Isso
            # duplicava o dado clínico: o valor real vive na triagem, e
            # a cópia no chatter do contato podia divergir dele.
            #
            # Foi o que aconteceu em uso — alguém editou a mensagem e
            # trocou "SpO2: 50%" por "100%". A triagem seguiu correta, e
            # a ficha do paciente passou a contar outra história.
            #
            # Tornar a mensagem imutável resolve metade: impede a
            # edição, mas mantém a duplicação — e dado duplicado sempre
            # acha um jeito de divergir (correção retroativa na triagem,
            # por exemplo, que a mensagem antiga não acompanharia).
            #
            # A ficha do contato precisa saber O QUE aconteceu e quando.
            # Os números estão a um clique, na triagem, onde são
            # imutáveis por natureza.
            rec._gz_registrar_no_paciente(
                Markup("📋 <b>Triagem concluída</b> — {}").format(rec.name))

    # Chamar para o consultório é do profissional que vai atender.
    @exige_papel("medico", "dentista", "admin")
    def action_chamar_paciente(self):
        for rec in self:
            if not rec._gz_mudar_estado(
                    "em_atendimento",
                    {"hora_chamada": fields.Datetime.now()}):
                continue
            # Registrar hora da chamada na fila (estado é derivado)
            fila = self.env["gz.clinica.fila"].sudo().search(
                [("consulta_id", "=", rec.id), ("etapa", "=", "atendimento"),
                 ("hora_chamada", "=", False)], limit=1
            )
            if fila:
                fila.hora_chamada = fields.Datetime.now()
            rec._gz_registrar_no_paciente(Markup("👨‍⚕️ <b>Chamado para atendimento</b> — {} com {}").format(rec.name, rec.profissional_id.name))

    @exige_papel("medico", "dentista", "admin")
    def action_chamar_e_abrir(self):
        self.ensure_one()
        self.action_chamar_paciente()
        return {
            "type": "ir.actions.act_window",
            "name": _("Atendimento"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "form",
            "res_id": self.id,
            "target": "current",
        }

    # O administrador entra aqui.
    #
    # A versão anterior o deixava de fora, com o argumento de que
    # "prontuário se assina quem atendeu". O argumento continua válido
    # em tese, mas travava o caso real: o dono que também atende, o
    # gestor que fecha um atendimento que o profissional esqueceu de
    # finalizar antes de sair.
    #
    # Quem finaliza fica registrado no chatter de qualquer forma — o
    # rastro responde a pergunta sem precisar de bloqueio.
    @exige_papel("medico", "dentista", "admin")
    def action_finalizar_atendimento(self):
        for rec in self:
            if not rec._gz_mudar_estado(
                    "finalizada",
                    {"hora_finalizacao": fields.Datetime.now()}):
                continue
            # (fila.estado é derivado — vira 'atendido' automaticamente)
            msg = Markup("✅ <b>Atendimento finalizado</b> — {}").format(rec.name)
            if rec.cid_ids:
                msg += Markup("<br/>CID-10: {}").format(', '.join(rec.cid_ids.mapped('codigo')))
            if rec.prescricao_ids:
                msg += Markup("<br/>Prescrições emitidas: {}").format(len(rec.prescricao_ids))
            if rec.exame_ids:
                msg += Markup("<br/>Exames solicitados: {}").format(len(rec.exame_ids))
            rec._gz_registrar_no_paciente(msg)

    # Cancelamento pode partir de qualquer ponto do fluxo ANTES do
    # atendimento começar (consulta_estados.TRANSICOES["cancelada"]).
    @api.private
    @exige_papel("recepcao", "medico", "dentista", "admin")
    def action_confirmar_cancelamento(self):
        """Cancelamento confirmado pelo usuário após o aviso.

        Contrato mantido para quem já chama (portal, com o contexto
        ``gz_motivo_cancelamento``): delega a ``gz_cancelar``, com o motivo
        do contexto ou "outro". Finalizada e em atendimento são recusadas
        pela máquina de estados.
        """
        motivo, observacao = self._gz_motivo_do_contexto()
        return self.gz_cancelar(motivo, observacao=observacao)

    # Corrigir engano de clique é de quem clicou.
    @exige_papel("recepcao", "enfermagem", "medico", "dentista", "admin")
    def action_voltar_etapa(self):
        """Retorna o paciente para a etapa anterior na máquina de estados.
        NUNCA permite voltar a partir de 'finalizada' — uma vez finalizada,
        a consulta é imutável (só pode ser vista ou, se necessário, uma
        nova consulta cadastrada)."""
        for rec in self:
            # O mapa de retrocesso vive em consulta_estados.RETROCESSO,
            # separado do fluxo normal: "desfazer o último passo" é outra
            # regra que "de onde se chega aqui".
            estado_anterior = estado_anterior_de(rec)
            rec.write({"estado": estado_anterior})
            rec._gz_registrar_no_paciente(Markup("↩️ <b>Etapa revertida</b> — {}: voltou para '{}'").format(rec.name, dict(rec._fields['estado'].selection).get(estado_anterior, estado_anterior)))

    # Quem vê que o paciente não chegou é a recepção.
    @exige_papel("recepcao", "admin")
    def action_marcar_falta(self):
        """Marca ausência.

        Antes eram duas linhas sem validação: dava para marcar falta de
        paciente já atendido, e o prontuário registrava ausência num
        atendimento que aconteceu. Falta antes do horário também é
        recusada (``consulta_estados.validar``).
        """
        for rec in self:
            rec._gz_mudar_estado("falta")

    # `consulta_agenda.py` SOBRESCREVE este método e bloqueia consulta
    # finalizada — a guarda de papel aqui cobre o caso de cancelada e
    # falta, que continuam reabríveis pelo caminho normal.
    #
    # Consulta FINALIZADA só se reabre pelo assistente
    # (`action_gz_reabrir_com_registro`), que exige motivo e preserva a
    # versão. Os dois caminhos são deliberadamente diferentes.
    @exige_papel("recepcao", "admin")
    def action_reabrir(self):
        """Devolve a consulta para agendada.

        Antes ressuscitava até consulta FINALIZADA — que o próprio
        cancelamento declarava imutável por CFM 1.821/2007. Agora só sai
        de "cancelada" ou "falta".

        Reabrir um cancelamento desfaz o cancelamento: motivo, quem, canal
        e data saem dos campos (o histórico guarda o que houve). Senão a
        consulta atendida depois continuaria contando como cancelada no
        relatório.
        """
        for rec in self:
            extra = None
            if rec.estado == "cancelada":
                extra = dict.fromkeys(CAMPOS_CANCELAMENTO, False)
            rec._gz_mudar_estado("agendada", extra)

    # A rotina de falta é UMA só: `_cron_gz_marcar_faltas`
    # (operacao_diaria.py), de hora em hora, por filial, com tolerância e
    # ausência do profissional. O cron diário `cron_marcar_faltas_automaticas`
    # (24 h, todas as filiais, inclusive as que desligaram a opção) saiu no
    # upgrade clínico — o registro noupdate sai pela migração post-45 e pelo
    # `<delete>` de cron_data.xml.
