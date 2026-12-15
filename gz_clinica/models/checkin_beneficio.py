# -*- coding: utf-8 -*-
"""O semáforo do benefício, e o que a recepção precisa ver.

**O buraco**, encontrado na varredura de 30/08/2026:
`action_fazer_checkin` mudava o estado, gravava a hora e registrava no
chatter. Não conferia vínculo de convênio, carteirinha nem UC — grep de
`convenio` e `gz_situacao` em `consulta_fluxo.py` voltava vazio.

Consequência: o associado com carteirinha vencida passava pelo
check-in, era triado, atendido — e a divergência aparecia na cobrança,
quando já não dava para resolver. Ou não aparecia, e a clínica atendia
de graça quem saiu da cooperativa.

**O dado sempre existiu.** `paciente_convenio.gz_situacao` computa
`ok` / `vencida` / `inativa` / `sem_validade`, e `gz.clinica.uc`
compara quantas pessoas a cooperativa cobra com quantas estão
cadastradas. Faltava exibir.

**Bloquear é CONFIGURÁVEL, e o padrão é avisar.** Decidido em
30/08/2026. Urgência não pode parar por cadastro, e uma trava rígida
seria contornada por fora do sistema — o que é pior que não ter. Mas a
clínica que quiser travar, trava.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: Quantos dias antes do vencimento a carteirinha já pede conferência.
#:
#: Trinta porque é o mesmo horizonte do aviso no portal — o associado
#: recebe o alerta e a recepção vê o mesmo prazo. Números diferentes nos
#: dois lugares fariam a recepção dizer "aqui está tudo certo" para
#: quem acabou de ler que a carteirinha vence.
DIAS_ALERTA_VALIDADE = 30


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_checkin_bloqueia_sem_beneficio = fields.Boolean(
        string="Bloquear check-in sem benefício",
        default=False,
        help="Quando ativado, o check-in é RECUSADO se o vínculo de "
             "convênio estiver inativo ou a carteirinha vencida.\n\n"
             "Desativado por padrão, e a razão é operacional: urgência "
             "não pode parar por cadastro, e uma trava rígida seria "
             "contornada por fora do sistema — o que é pior que não "
             "ter. Desativado, a recepção VÊ o problema e decide.")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gz_checkin_bloqueia_sem_beneficio = fields.Boolean(
        related="company_id.gz_checkin_bloqueia_sem_beneficio",
        readonly=False, help="Ligado: check-in de quem está sem benefício é RECUSADO. Desligado: a recepção vê o alerta e decide.")


class GzClinicaConsulta(models.Model):
    _inherit = "gz.clinica.consulta"

    #: 🟢 🟡 🔴 — o semáforo que a recepção vê antes de mandar para a
    #: sala de espera.
    gz_beneficio_situacao = fields.Selection(
        [("valido", "Benefício válido"),
         ("conferir", "Conferir"),
         ("sem_beneficio", "Sem benefício"),
         ("particular", "Particular")],
        string="Benefício", compute="_compute_gz_beneficio",
        help="Verde: vínculo ativo e carteirinha na validade. "
             "Amarelo: vence em breve, ou a UC diverge da remessa. "
             "Vermelho: vínculo inativo ou carteirinha vencida.")
    gz_beneficio_motivo = fields.Char(
        string="Por quê", compute="_compute_gz_beneficio",
        help="O motivo, para a recepção saber o que dizer ao associado "
             "— e não só que 'está vermelho'.")

    #: **O vínculo entra no `depends`.**
    #:
    #: Sem ele, o campo não recalculava quando a carteirinha mudava: um
    #: associado que perdeu o benefício continuava verde na fila até
    #: alguém tocar a consulta.
    #:
    #: Encontrado ao rodar a suíte em 30/08/2026 —
    #: `test_com_bloqueio_ativo_recusa` desativava o vínculo e o
    #: check-in passava.
    #:
    #: `convenio_ids` é o One2many de vínculos no paciente; os três
    #: campos citados são os que o julgamento usa.
    @api.depends("paciente_id", "data_hora", "company_id",
                 "gz_carteirinha_id",
                 "paciente_id.convenio_ids",
                 "paciente_id.convenio_ids.ativo",
                 "paciente_id.convenio_ids.data_validade")
    def _compute_gz_beneficio(self):
        """Avalia o vínculo do paciente na data do atendimento.

        **Na data da CONSULTA, não de hoje.** Reprocessar um atendimento
        de ontem tem que devolver a situação de ontem — senão o
        histórico muda quando a carteirinha vence.

        **A data é a LOCAL da filial e o vínculo é o do PREÇO** (upgrade
        clínico, integrador da onda 1, pedido A8). Antes: `data_hora.date()`
        em UTC (a consulta das 22h30 era julgada no dia seguinte) e "o
        primeiro vínculo do paciente" — com duas carteirinhas, o
        semáforo podia ficar verde por uma e o preço sair pela outra. Agora
        o vínculo julgado é o de `_gz_vinculo_para_preco` com a
        carteirinha da consulta, na filial da consulta — a mesma chamada
        de `gz_preco_para` em `_gz_aplicar_preco`. Quando nenhum vale na
        data, julga-se a carteirinha da consulta (ou o melhor vínculo do
        paciente) só para dizer POR QUÊ: inativo ou vencido.
        """
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        Copart = self.env["gz.clinica.convenio.coparticipacao"]

        # **UMA consulta para todos os pacientes**, não uma por
        # registro. Este compute roda na lista de check-in e na fila da
        # recepção: com trinta pacientes eram trinta `search`, e o
        # tempo aparecia como "a tela demora para abrir".
        #
        # A ordenação `ativo desc, data_validade desc` é preservada no
        # próprio recordset — o primeiro de cada paciente é o mesmo que
        # o `limit=1` traria.
        pacientes = self.mapped("paciente_id")
        por_paciente = {}
        if pacientes:
            for v in Vinculo.search(
                    [("paciente_id", "in", pacientes.ids)],
                    order="ativo desc, data_validade desc"):
                por_paciente.setdefault(v.paciente_id.id, v)

        for rec in self:
            rec.gz_beneficio_situacao = "particular"
            rec.gz_beneficio_motivo = False
            if not rec.paciente_id:
                continue

            copart = Copart.with_company(rec.company_id) \
                if rec.company_id else Copart
            data = (rec._gz_data_local() if rec.data_hora
                    else copart._gz_hoje_local())
            carteirinha = rec.gz_carteirinha_id.sudo()
            if carteirinha.paciente_id != rec.paciente_id:
                carteirinha = Vinculo
            # Sem consulta ao banco quando a carteirinha vale na data
            # (o caso comum): `_gz_vinculo_para_preco` a devolve direto.
            vinculo = copart._gz_vinculo_para_preco(
                rec.paciente_id, data, vinculo=carteirinha) \
                or carteirinha or por_paciente.get(rec.paciente_id.id)

            if not vinculo:
                rec.gz_beneficio_motivo = _("Sem convênio cadastrado")
                continue

            situacao, motivo = rec._gz_avaliar_vinculo(vinculo, data)
            rec.gz_beneficio_situacao = situacao
            rec.gz_beneficio_motivo = motivo

    def _gz_avaliar_vinculo(self, vinculo, data):
        """Devolve (situação, motivo) para um vínculo numa data.

        Método separado porque o wizard de check-in e a fila chamam o
        mesmo julgamento. Duas avaliações divergiriam — e a divergência
        apareceria como a fila dizendo verde e o check-in vermelho.
        """
        self.ensure_one()
        if not vinculo.ativo:
            return "sem_beneficio", _("Vínculo inativo com %s") % (
                vinculo.convenio_id.display_name or "")

        if vinculo.data_validade:
            if vinculo.data_validade < data:
                return "sem_beneficio", _(
                    "Carteirinha venceu em %s"
                ) % vinculo.data_validade.strftime("%d/%m/%Y")
            dias = (vinculo.data_validade - data).days
            if dias <= DIAS_ALERTA_VALIDADE:
                return "conferir", _(
                    "Carteirinha vence em %s dia(s)") % dias

        # A UC diz quantas pessoas a cooperativa cobra. Divergência não
        # impede o atendimento — mas é o momento certo de perguntar,
        # porque o associado está na frente.
        uc = getattr(vinculo, "uc_id", False)
        # SITUAÇÃO NA COOPERATIVA (23/09/2026). A remessa informa
        # "suspenso" (conta de energia em aberto) ou "cancelado", e isso
        # não chegava ao check-in: o desconto seguia para quem não estava
        # pagando. Atenção, não bloqueio — o associado está na frente, e
        # é a hora de perguntar.
        if uc and uc.situacao == "suspenso":
            return "conferir", _(
                "A UC %s está SUSPENSA na cooperativa (conta de energia em "
                "aberto). Confirme a situação antes de conceder o desconto."
            ) % uc.numero
        if uc and uc.situacao == "cancelado":
            return "conferir", _(
                "A UC %s veio CANCELADA na última remessa e o vínculo ainda "
                "está ativo. Resolva na remessa da cooperativa."
            ) % uc.numero
        if uc and uc.conferencia == "faltam":
            return "conferir", _(
                "A cooperativa cobra %(cobra)s pessoa(s) na UC %(uc)s e "
                "há %(tem)s cadastrada(s)"
            ) % {"cobra": uc.pessoas_esperadas, "uc": uc.numero,
                 "tem": uc.pessoas_cadastradas}
        # O SENTIDO QUE DÁ PREJUÍZO (22/09/2026): mais gente cadastrada
        # do que a cooperativa cobra — alguém usando sem pagar. Só o
        # contrário era alertado. Alerta, não bloqueio (decidido): o
        # associado está na frente, é a hora de perguntar quem entrou
        # na família e se a cooperativa já foi avisada.
        if uc and uc.conferencia == "sobram":
            return "conferir", _(
                "A UC %(uc)s tem %(tem)s pessoa(s) cadastrada(s) e a "
                "cooperativa cobra %(cobra)s — confirme se o novo "
                "dependente já foi incluído na conta de energia"
            ) % {"cobra": uc.pessoas_esperadas, "uc": uc.numero,
                 "tem": uc.pessoas_cadastradas}

        return "valido", _("Válido em %s") % (
            vinculo.convenio_id.display_name or "")

    # ------------------------------------------------------------------
    def action_fazer_checkin(self, observacao=False):
        """Confere o benefício antes de mandar para a sala de espera.

        `super()` DEPOIS da conferência: se o bloqueio estiver ativo e o
        benefício inválido, o estado não muda. Se estiver desativado, o
        motivo vai para o chatter e o check-in segue — a recepção viu na
        tela antes de clicar.
        """
        for rec in self:
            rec._gz_conferir_beneficio_no_checkin()
        resultado = super().action_fazer_checkin(observacao=observacao)
        for rec in self:
            if rec.gz_beneficio_situacao in ("sem_beneficio", "conferir"):
                # No chatter, sempre: quem revisa depois precisa saber
                # que houve alerta e que alguém decidiu seguir.
                rec.message_post(body=_(
                    "<b>Check-in com alerta de benefício</b> — %s"
                ) % (rec.gz_beneficio_motivo or ""),
                    message_type="comment",
                    subtype_xmlid="mail.mt_note")
        return resultado

    def _gz_conferir_beneficio_no_checkin(self):
        """Recusa o check-in quando a empresa configurou bloqueio.

        Só para `sem_beneficio`. `conferir` é aviso — carteirinha que
        vence em 20 dias ainda é válida hoje, e travar seria recusar
        quem tem direito.
        """
        self.ensure_one()
        if not self.company_id.gz_checkin_bloqueia_sem_beneficio:
            return
        if self.gz_beneficio_situacao != "sem_beneficio":
            return
        raise UserError(_(
            "Check-in bloqueado: %(motivo)s.\n\n"
            "Regularize o cadastro do associado ou registre o "
            "atendimento como particular. O bloqueio pode ser "
            "desativado em Configurações da Clínica."
        ) % {"motivo": self.gz_beneficio_motivo or _("sem benefício")})

    # ------------------------------------------------------------------
    #: A outra metade do achado: atendimento finalizado com valor e sem
    #: fatura. Antes disto, a cobrança dependia de alguém LEMBRAR de
    #: abrir a consulta e clicar em "Gerar fatura" — e procedimento
    #: executado sem cobrança é perda silenciosa: ninguém reclama de
    #: não ter sido cobrado.
    gz_fatura_pendente = fields.Boolean(
        string="Falta faturar", compute="_compute_gz_fatura_pendente",
        store=True,
        help="Atendimento finalizado, com valor a cobrar e sem fatura "
             "gerada.")

    @api.depends("estado", "valor_total", "fatura_id", "isento_fatura",
                 "procedimento_ids.fatura_id",
                 "procedimento_ids.fatura_id.state",
                 "procedimento_ids.valor_associado")
    def _compute_gz_fatura_pendente(self):
        for rec in self:
            # Pela LINHA, não pela consulta (22/09/2026): procedimento
            # acrescentado depois da fatura também é "falta faturar".
            rec.gz_fatura_pendente = bool(
                rec.estado == "finalizada"
                and not rec.isento_fatura
                and rec._gz_procedimentos_a_faturar()
            )

    def action_finalizar_atendimento(self):
        """Avisa no chatter quando fica valor a cobrar.

        **Não fatura sozinho** — a confirmação humana foi decisão de
        30/08 e continua certa. Mas o profissional finaliza e vai
        embora; sem o aviso, a pendência só apareceria se alguém
        procurasse.
        """
        resultado = super().action_finalizar_atendimento()
        for rec in self:
            if rec.gz_fatura_pendente:
                rec.message_post(body=_(
                    "<b>Falta faturar</b> — %(valor)s a receber. "
                    "A recepção precisa gerar a fatura antes de o "
                    "associado ir embora."
                ) % {"valor": rec.valor_total},
                    message_type="comment",
                    subtype_xmlid="mail.mt_note")
                _logger.info(
                    "GZ clínica: atendimento %s finalizado com %s "
                    "pendente de faturamento.", rec.name, rec.valor_total)
        return resultado

    # ------------------------------------------------------------------
    #: Espelhos do estado da fatura, para a view decidir o que mostrar.
    #:
    #: `related` e não expressão na view: `invisible="fatura_id.state"`
    #: não funciona — o validador do Odoo 19 exige que todo nome usado
    #: seja campo do MODELO, e ponto em atributo de view não navega
    #: relação. Foi o que abortou a instalação no botão do sorteio, em
    #: 30/08/2026.
    fatura_id_state = fields.Selection(
        related="fatura_id.state", string="Estado da fatura",
        readonly=True, help="Situação da fatura do atendimento.")
    fatura_paga = fields.Boolean(
        compute="_compute_fatura_paga", string="Fatura paga", help="A fatura do atendimento já foi paga.")

    @api.depends("fatura_id.payment_state")
    def _compute_fatura_paga(self):
        for rec in self:
            rec.fatura_paga = rec.fatura_id.payment_state in (
                "paid", "in_payment")

    def action_gz_receber(self):
        """Abre o registro de pagamento da fatura, já com o valor.

        **Decidido em 30/08/2026:** a recepcionista faz o recebimento
        pelo fluxo normal do `account`, escolhendo dinheiro, PIX ou
        cartão.

        O que este método resolve é o caminho: hoje são três telas —
        gerar fatura, abrir no backend contábil, registrar pagamento.
        Daqui sai direto para a última, com o contexto pronto.

        Usa `account.payment.register`, que é o caminho oficial do Odoo
        e o mesmo que `titulo_baixar` do gz_mcp já usa em produção.
        """
        self.ensure_one()
        if not self.fatura_id:
            raise UserError(_(
                "Gere a fatura antes de receber."))
        if self.fatura_id.state == "draft":
            raise UserError(_(
                "A fatura %s ainda está em rascunho. Confirme-a antes "
                "de registrar o pagamento — assim o documento fiscal "
                "existe quando o dinheiro entra."
            ) % self.fatura_id.name)
        if self.fatura_id.payment_state in ("paid", "in_payment"):
            raise UserError(_(
                "A fatura %s já está paga.") % self.fatura_id.name)

        return {
            "type": "ir.actions.act_window",
            "name": _("Receber %s") % self.fatura_id.name,
            "res_model": "account.payment.register",
            "view_mode": "form",
            "target": "new",
            "context": {
                "active_model": "account.move",
                "active_ids": self.fatura_id.ids,
                "default_partner_id": self.faturar_para_id.id,
            },
        }
