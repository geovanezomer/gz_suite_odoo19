# -*- coding: utf-8 -*-
"""O orçamento conhece o convênio, e executar gera a cobrança.

**Dois problemas que eram o mesmo.**

O primeiro: `plano.tratamento.linha` preenchia `valor_unitario` pela
lista de preços do paciente ou pelo preço do produto — nunca pela regra
do convênio. O dentista lançava R$ 250 e o associado, que pagaria R$ 80,
não ficava sabendo. Isso apaga o argumento comercial do programa
exatamente no instante em que a pessoa decide se faz.

O segundo: `linha.executado` e `gz.clinica.consulta.procedimento` eram
DUAS fontes do que foi feito, sem ligação. Marcar executado no orçamento
não gerava cobrança; alguém teria que digitar de novo no atendimento — e
as duas listas divergiriam na primeira semana.

**Por que numa fase só.** Ligar o preço sem ligar a execução deixaria o
orçamento certo e a cobrança manual. Ligar a execução sem o preço faria
a cobrança nascer com o valor errado. As duas metades são o mesmo ciclo:

    profissional INDICA  →  paciente DECIDE  →  executa  →  cobra

**Serve ao médico também.** Hoje só o odontológico tem orçamento; o
clínico indica exame e não há onde registrar valor. O
`plano.tratamento` já aceita `consulta_id` sem odontograma — é o mesmo
modelo, sem odontograma preenchido.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzClinicaPlanoTratamentoLinha(models.Model):
    _inherit = "gz.clinica.plano.tratamento.linha"

    #: Congelados quando a linha é criada, como no atendimento.
    #:
    #: O orçamento tem VALIDADE — o paciente pode aprovar semanas
    #: depois. Sem congelar, o valor aprovado seria o de hoje, e não o
    #: que ele viu e aceitou.
    valor_particular = fields.Monetary(
        string="Preço particular", readonly=True,
        help="Quanto custaria sem convênio. Mostrado ao lado do valor "
             "do associado — é o contraste que revela o benefício.")
    valor_beneficio = fields.Monetary(
        string="Benefício do convênio", readonly=True,
        help="Quanto o convênio absorve. Zero quando não há vínculo "
             "ativo ou regra para o procedimento.")
    tipo_valor = fields.Selection(
        [("incluido", "Incluído"), ("valor_fixo", "Valor fixo"),
         ("percentual", "Percentual"), ("particular", "Particular")],
        string="Como cobra", readonly=True, help="Como o convênio cobra este procedimento: incluído, valor fixo, percentual ou particular.")
    regra_id = fields.Many2one(
        "gz.clinica.convenio.coparticipacao", string="Regra aplicada",
        ondelete="set null", readonly=True,
        help="Qual regra vigia quando o orçamento foi montado. Se "
             "alguém questionar o valor, é por aqui que se responde.")

    #: A cobrança que esta linha gerou ao ser executada.
    consulta_procedimento_id = fields.Many2one(
        "gz.clinica.consulta.procedimento", string="Cobrança gerada",
        ondelete="set null", readonly=True, copy=False,
        help="Criada ao marcar como executado. É o que liga o orçamento "
             "à fatura, sem ninguém redigitar.")

    # ------------------------------------------------------------------
    @api.onchange("procedimento_id")
    def _onchange_procedimento_id(self):
        """A regra do convênio manda; a lista de preços é a reserva.

        `super()` primeiro para herdar o preenchimento da descrição e o
        preço de lista — depois sobrescrevemos o valor quando há regra.

        Sem convênio ou sem regra, `gz_preco_para` devolve o particular,
        que é o mesmo que o comportamento anterior produzia. Ou seja: o
        caminho antigo continua valendo onde não há benefício.
        """
        resultado = super()._onchange_procedimento_id()
        if self.procedimento_id:
            self._gz_aplicar_preco_convenio()
        return resultado

    def _gz_aplicar_preco_convenio(self):
        """Copia o preço vigente da regra para os campos da linha.

        Chama `gz_preco_para` — a MESMA função do atendimento, do portal
        e da API. Um cálculo próprio aqui faria o orçamento prometer um
        valor e a recepção cobrar outro, que é o pior lugar para
        divergir.
        """
        for rec in self:
            if not rec.procedimento_id:
                continue
            plano = rec.plano_id
            # Mesma carteirinha e mesma filial que a consulta usaria (T4,
            # 12/10/2026): o orçamento de quem tem dois convênios não
            # pode prometer a tabela de um e a recepção cobrar a do outro.
            preco = rec._gz_copart().gz_preco_para(
                plano.paciente_id, rec.procedimento_id, plano.data or False,
                vinculo=plano.consulta_id.gz_carteirinha_id)
            rec.valor_particular = preco["valor_particular"]
            rec.valor_beneficio = preco["valor_beneficio"]
            rec.tipo_valor = preco["tipo"]
            rec.regra_id = preco["regra_id"] or False
            # `valor_unitario` é o que o paciente paga. Editável de
            # propósito: negociação existe, e travar obrigaria a
            # recepção a burlar o sistema por fora.
            rec.valor_unitario = preco["valor_associado"]

    def _gz_copart(self):
        """A fonte única de preço com a filial do plano como empresa ativa."""
        self.ensure_one()
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        empresa = self.plano_id.company_id
        return Copart.with_company(empresa) if empresa else Copart

    def _gz_convenio_do_orcamento(self):
        """O convênio que deu (ou daria) o preço do orçamento.

        A regra aplicada diz o convênio; sem regra — prazo para uso do
        desconto, teto, procedimento sem regra — vale o vínculo do
        paciente na data do plano, como no `gz_preco_para`. É o que a
        cobrança congela em `consulta.procedimento.convenio_id`.
        """
        self.ensure_one()
        if self.regra_id:
            return self.regra_id.convenio_id
        plano = self.plano_id
        return self._gz_copart()._gz_vinculo_para_preco(
            plano.paciente_id, plano.data or False,
            vinculo=plano.consulta_id.gz_carteirinha_id).convenio_id

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        # Congela também quando a linha vem de import, da API ou do
        # `action_gerar_do_odontograma` — o `onchange` só roda na tela.
        sem_preco = registros.filtered(
            lambda r: r.procedimento_id and not r.tipo_valor)
        if sem_preco:
            sem_preco._gz_aplicar_preco_convenio()
        return registros

    # ------------------------------------------------------------------
    def write(self, vals):
        """Executar gera a cobrança; reverter a desfaz.

        `super()` primeiro: ele já detecta a transição de `executado` e
        registra no chatter do plano e do paciente. Duplicar essa
        detecção criaria duas leituras do mesmo evento.

        A criação vem DEPOIS do super porque precisa do estado final —
        e porque se o super recusar a alteração, nenhuma cobrança nasce.
        """
        antes = ({r.id: r.executado for r in self}
                 if "executado" in vals else {})
        resultado = super().write(vals)

        if "executado" in vals:
            for rec in self:
                virou = antes.get(rec.id, False) != rec.executado
                if not virou:
                    continue
                if rec.executado:
                    rec._gz_gerar_cobranca()
                else:
                    rec._gz_desfazer_cobranca()
        return resultado

    def _gz_gerar_cobranca(self):
        """Cria a linha de cobrança no atendimento de execução.

        **Sem consulta de execução, não há cobrança** — e isso é
        deliberado: cobrança precisa estar presa a um atendimento, senão
        ninguém sabe quando o procedimento foi feito nem quem fez. O
        aviso vai para o chatter em vez de levantar, porque marcar
        executado é um ato clínico e travá-lo por causa do financeiro
        inverteria a prioridade.

        Os valores são COPIADOS do orçamento, não recalculados: é o
        preço que o paciente aprovou. Recalcular na execução faria o
        aprovado em março ser cobrado pelo preço de maio.
        """
        self.ensure_one()
        if self.consulta_procedimento_id:
            return self.consulta_procedimento_id

        consulta = self.consulta_execucao_id or self.plano_id.consulta_id
        if not consulta:
            self.plano_id.message_post(body=_(
                "Procedimento %s marcado como executado sem atendimento "
                "vinculado — nenhuma cobrança foi gerada. Informe a "
                "consulta de execução na linha para que ela apareça na "
                "fatura."
            ) % (self.descricao or ""), message_type="comment",
                subtype_xmlid="mail.mt_note")
            _logger.info(
                "GZ clínica: linha %s executada sem consulta de execução; "
                "cobrança não gerada.", self.id)
            return False

        cobranca = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id,
            "procedimento_id": self.procedimento_id.id,
            "quantidade": self.quantidade or 1.0,
            # Valores do ORÇAMENTO, não da tabela de hoje.
            "valor_particular": self.valor_particular,
            "valor_associado": self.valor_unitario,
            "valor_beneficio": self.valor_beneficio,
            "tipo_valor": self.tipo_valor or "particular",
            "regra_id": self.regra_id.id or False,
            "convenio_id": self._gz_convenio_do_orcamento().id or False,
            "observacao": _("Plano de tratamento %s") % (
                self.plano_id.name or ""),
        })
        self.consulta_procedimento_id = cobranca.id
        return cobranca

    def _gz_desfazer_cobranca(self):
        """Desmarcar executado remove a cobrança — se ainda der.

        Depois de faturado não dá: o cliente tem o documento na mão. Aí
        o caminho é cancelar a fatura, e o erro diz isso em vez de
        deixar orçamento e cobrança divergirem em silêncio.
        """
        self.ensure_one()
        cobranca = self.consulta_procedimento_id
        if not cobranca:
            return
        fatura = cobranca.consulta_id.fatura_id
        if fatura and fatura.state != "draft":
            raise UserError(_(
                "Este procedimento já foi faturado em %s. Cancele a "
                "fatura antes de desmarcar a execução — assim o motivo "
                "do ajuste fica registrado."
            ) % fatura.name)
        self.consulta_procedimento_id = False
        cobranca.unlink()


class GzClinicaPlanoTratamento(models.Model):
    _inherit = "gz.clinica.plano.tratamento"

    valor_particular_total = fields.Monetary(
        string="Total particular", compute="_compute_gz_beneficio",
        store=True,
        help="Quanto custaria sem convênio.")
    valor_beneficio_total = fields.Monetary(
        string="Benefício do convênio", compute="_compute_gz_beneficio",
        store=True,
        help="Quanto o convênio absorve neste plano. É o número que "
             "sustenta a mensalidade aos olhos do associado.")

    @api.depends("linha_ids.valor_particular", "linha_ids.valor_beneficio",
                 "linha_ids.quantidade")
    def _compute_gz_beneficio(self):
        for rec in self:
            rec.valor_particular_total = sum(
                (l.valor_particular or 0.0) * (l.quantidade or 0.0)
                for l in rec.linha_ids)
            rec.valor_beneficio_total = sum(
                (l.valor_beneficio or 0.0) * (l.quantidade or 0.0)
                for l in rec.linha_ids)

    def action_atualizar_precos_convenio(self):
        """Reaplica a regra vigente às linhas ainda não executadas.

        Para o orçamento montado antes de o convênio ser cadastrado, ou
        antes de a regra existir. **Não toca no que já foi executado**:
        aquilo já virou cobrança, e mudar o valor faria o atendimento
        divergir da fatura.

        Só em rascunho ou apresentado: depois de aprovado, o valor é o
        que o paciente aceitou.
        """
        for plano in self:
            if plano.estado not in ("rascunho", "apresentado"):
                raise UserError(_(
                    "Só é possível atualizar preços em plano de "
                    "tratamento em rascunho ou apresentado. Este está "
                    "como %s — o valor é o que o paciente aceitou."
                ) % dict(plano._fields["estado"].selection).get(
                    plano.estado, plano.estado))
            linhas = plano.linha_ids.filtered(lambda l: not l.executado)
            if not linhas:
                continue
            linhas._gz_aplicar_preco_convenio()
            plano.message_post(body=_(
                "Preços atualizados pela regra vigente do convênio em "
                "%s linha(s)."
            ) % len(linhas))
        return True
