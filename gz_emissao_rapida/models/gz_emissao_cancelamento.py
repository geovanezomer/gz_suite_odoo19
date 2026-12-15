# -*- coding: utf-8 -*-
"""Cancelamento do atendimento pela própria recepção.

A situação que isto resolve acontece em minutos, não em dias: o paciente
desiste, o operador digitou R$ 150 em vez de R$ 15, ou emitiu no CPF do
acompanhante. Sem um botão, cada um desses vira telefonema para o
financeiro com o cliente esperando no balcão.

As travas, e o porquê de cada uma:

**Só o próprio link.** O operador desfaz o que ele fez, não o do colega
da outra unidade. Mesma regra que já protege o recibo.

**Só no mesmo dia.** Erro de digitação aparece em minutos. Pedido de
cancelamento de três dias atrás é outra conversa — pode ser devolução,
pode ser disputa — e essa conversa pertence ao financeiro, que tem o
contexto que a recepção não tem.

**Motivo obrigatório, com tamanho mínimo.** "erro" não é motivo; é o que
se digita para o campo parar de reclamar. Quem for auditar isso em
janeiro precisa entender o que aconteceu sem ligar para ninguém.

**Nota autorizada não se apaga.** Documento fiscal na prefeitura tem
prazo e rito próprios. A recepção cancela o financeiro e o registro
fica marcado como pendente de cancelamento fiscal — que alguém com
acesso ao `nota_cancelar` resolve. Fingir que a nota sumiu porque o
atendimento foi cancelado seria o pior desfecho possível.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MOTIVO_MINIMO = 10


class GzEmissaoRegistroCancelamento(models.Model):
    _inherit = "gz.emissao.registro"

    cancelado = fields.Boolean(
        string="Cancelado", readonly=True, copy=False, index=True)
    cancelado_em = fields.Datetime(
        string="Cancelado em", readonly=True, copy=False)
    cancelado_motivo = fields.Char(
        string="Motivo do cancelamento", readonly=True, copy=False)
    cancelamento_fiscal_pendente = fields.Boolean(
        string="Falta cancelar a NFS-e", readonly=True, copy=False,
        help="O atendimento foi cancelado, mas a nota continua "
             "autorizada na prefeitura. Cancelar documento fiscal tem "
             "prazo e rito próprios e não é atribuição da recepção.")

    # ------------------------------------------------------------------
    def gz_pode_cancelar(self):
        """(pode, motivo). Uma função só, usada pela tela e pela rota.

        A tela precisa saber se mostra o botão; a rota precisa saber se
        aceita o pedido. Duas cópias da mesma regra divergiriam, e a
        divergência apareceria como botão que existe e não funciona.
        """
        self.ensure_one()
        if self.cancelado:
            return False, _("Este atendimento já foi cancelado.")
        # "Hoje" no MESMO fuso da empresa em que a criação é lida. Com o
        # fuso do usuário (o técnico estava em Europe/Brussels), depois das
        # 19h de Brasília o atendimento de hoje virava "de ontem" e o
        # cancelamento era recusado (26/09/2026).
        hoje = self._gz_hoje()
        if self.create_date and self._gz_para_fuso(
                self.create_date).date() != hoje:
            return False, _(
                "Só é possível cancelar atendimentos do mesmo dia. Para "
                "os anteriores, procure o financeiro.")
        if self._gz_nfse_em_emissao():
            return False, _(
                "A NFS-e ainda está em emissão na prefeitura. Aguarde o "
                "retorno (costuma levar poucos minutos) para cancelar.")
        return True, ""

    def _gz_nfse_em_emissao(self):
        """A NFS-e do atendimento está na fila da prefeitura (`pending`).

        Enquanto a prefeitura não responde, a fatura não volta a rascunho
        nem é cancelada (`account.move.button_draft`/`button_cancel` do
        `gz_emissao_notas_focus` recusam) — FIX-4, pacote 0811p.
        """
        self.ensure_one()
        move = self.move_id
        return bool(move and "l10n_br_fiscal_state" in move._fields
                    and move.l10n_br_fiscal_state == "pending")

    def gz_cancelar(self, motivo, link=None, ignorar_prazo=False):
        """Desfaz o financeiro do atendimento.

        ``ignorar_prazo`` existe para o backoffice. A trava de mesmo dia
        protege a RECEPÇÃO de desfazer atendimento antigo sem ter o
        contexto — o pedido de terça sobre a sexta pode ser devolução ou
        disputa, e essa conversa não é do balcão. Quem cancela pelo
        backoffice tem esse contexto, e travá-lo pelo mesmo motivo seria
        deixar o caso sem nenhum lugar para ir.

        O que NÃO muda: nada é apagado, e a nota autorizada continua de
        pé esperando cancelamento próprio.
        """
        self.ensure_one()

        if self.cancelado:
            raise UserError(_("Este atendimento já foi cancelado."))
        if not ignorar_prazo:
            pode, impedimento = self.gz_pode_cancelar()
            if not pode:
                raise UserError(impedimento)
        if link and self.link_id != link:
            raise UserError(_(
                "Este atendimento pertence a outro canal de emissão."))

        motivo = (motivo or "").strip()
        if len(motivo) < MOTIVO_MINIMO:
            raise UserError(_(
                "Descreva o motivo do cancelamento com pelo menos "
                "%s caracteres. Quem for conferir isto daqui a meses "
                "precisa entender o que aconteceu.") % MOTIVO_MINIMO)

        # FIX-4 (pacote 0811p; no 20, BUG-01): NFS-e EM EMISSÃO recusa
        # ANTES de mexer em qualquer coisa — também no backoffice, que só
        # atravessa a trava do dia. A fatura não pode ser cancelada nem
        # estornada enquanto a prefeitura não responde, e é justamente
        # nesses minutos que a recepção percebe o erro de digitação. Antes,
        # o pagamento era desfeito primeiro e a recusa vinha depois — a rota
        # pública capturava o UserError e comitava a metade.
        if self._gz_nfse_em_emissao():
            raise UserError(_(
                "A NFS-e deste atendimento ainda está em emissão na "
                "prefeitura. Aguarde o retorno (costuma levar poucos "
                "minutos) e cancele de novo — nada foi alterado."))

        # Tudo ou nada: qualquer recusa depois do primeiro pagamento
        # desfeito volta TUDO. Sem o savepoint, a rota pública captura o
        # UserError, responde e a transação comita o pagamento cancelado
        # com a fatura em aberto.
        with self.env.cr.savepoint():
            fiscal_pendente = self._gz_desfazer_financeiro(motivo)

        self.sudo().write({
            "cancelado": True,
            "cancelado_em": fields.Datetime.now(),
            "cancelado_motivo": motivo,
            "cancelamento_fiscal_pendente": fiscal_pendente,
            "situacao": "cancelado",
        })
        _logger.info("Emissão rápida: atendimento %s cancelado — %s",
                     self.id, motivo)
        return fiscal_pendente

    def _gz_desfazer_financeiro(self, motivo):
        """Pagamentos e fatura do atendimento. Chamado dentro de um
        savepoint por ``gz_cancelar``: levantar aqui desfaz o que já foi
        feito. Devolve se a NFS-e autorizada ficou pendente de
        cancelamento fiscal."""
        self.ensure_one()
        # A ordem importa e é a mesma da limpeza: pagamento primeiro,
        # porque a conciliação viva impede mexer na fatura.
        for linha in self.pagamento_ids:
            pagamento = linha.payment_id
            if not pagamento:
                continue
            try:
                if pagamento.state != "draft":
                    pagamento.sudo().action_draft()
                pagamento.sudo().action_cancel()
            except Exception as exc:  # noqa: BLE001
                raise UserError(_(
                    "Não foi possível desfazer o pagamento %(nome)s: "
                    "%(erro)s\n\nO atendimento NÃO foi cancelado. "
                    "Procure o financeiro."
                ) % {"nome": pagamento.name or pagamento.id,
                     "erro": str(exc)[:160]})

        move = self.move_id
        fiscal_pendente = False
        if move:
            autorizada = (move.l10n_br_fiscal_state == "authorized"
                          if "l10n_br_fiscal_state" in move._fields else False)
            if autorizada:
                # A nota fica de pé. O estorno da fatura zera o efeito
                # contábil sem apagar o documento fiscal, que precisa de
                # cancelamento próprio junto à prefeitura.
                fiscal_pendente = True
                try:
                    # Wizard nativo, lançado e conciliado: o atendimento
                    # foi desfeito, não há o que revisar. Ver
                    # account.move._gz_estornar_via_wizard (focus).
                    move.sudo()._gz_estornar_via_wizard(
                        motivo=_("Cancelamento do atendimento %s — %s")
                        % (self.numero_documento, motivo),
                        lancar=True)
                except Exception as exc:  # noqa: BLE001
                    _logger.exception("Emissão rápida: estorno falhou")
                    raise UserError(_(
                        "A fatura não pôde ser estornada: %s\n\nO atendimento "
                        "NÃO foi cancelado e o pagamento continua de pé. "
                        "Procure o financeiro.") % str(exc)[:160])
            else:
                try:
                    if move.state == "posted":
                        move.sudo().button_draft()
                    move.sudo().button_cancel()
                except Exception as exc:  # noqa: BLE001
                    _logger.exception("Emissão rápida: cancelamento da fatura")
                    raise UserError(_(
                        "A fatura não pôde ser cancelada: %s\n\nO atendimento "
                        "NÃO foi cancelado e o pagamento continua de pé."
                    ) % str(exc)[:160])
        return fiscal_pendente

    # ------------------------------------------------------------------
    @api.model
    def gz_pendencias_fiscais(self, company=None):
        """Atendimentos cancelados cuja NFS-e continua autorizada.

        Alimenta a lista que o financeiro precisa olhar. Sem isso, a
        pendência fica invisível num campo booleano que ninguém filtra.
        """
        dominio = [("cancelamento_fiscal_pendente", "=", True)]
        if company:
            dominio.append(("company_id", "=", company.id))
        return self.sudo().search(dominio, order="cancelado_em desc")
