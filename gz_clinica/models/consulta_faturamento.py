# -*- coding: utf-8 -*-
"""O que foi feito no atendimento, quanto custou, e a fatura.

**O buraco que isto fecha.** `gz.clinica.consulta` tinha `fatura_id` e
`isento_fatura` declarados desde sempre, e NADA os preenchia — grep
confirma: só a declaração e a view. O eletrocardiograma de R$ 35 não
tinha onde ser registrado, nem como virar cobrança.

**Os valores são COPIADOS, não relacionados.** Se o convênio trocar o
preço de R$ 35 para R$ 40 amanhã, o atendimento de hoje continua R$ 35.
Um `related` para a regra faria o histórico mudar sozinho — e a
discussão com o associado seria sobre um valor que ninguém consegue
mais reconstituir.

**A fatura sai no nome do TITULAR**, com o nome de quem foi atendido na
descrição da linha. Decidido em 30/08/2026: o titular é quem responde
pelo vínculo e pela cobrança; o dependente aparece para a conta fazer
sentido a quem lê.

**Nada fatura sozinho.** A recepção confere e gera. Cobrança automática
sem alguém olhando é o caminho mais curto para faturar o que não foi
feito — e para o associado descobrir na fatura.

**A linha é a base única** de produção, benefício, teto e repasse (T4,
12/10/2026): guarda a data e o profissional da consulta, o convênio que
deu o preço, a categoria (associado com benefício, associado ainda sem o
benefício, particular) e os totais de tabela e de benefício. Finalizar a
consulta lança o procedimento do serviço (`tipo_consulta.procedimento_id`)
— antes ele não era lido em lugar nenhum, e a consulta incluída ficava
fora da produção e do teto (decisão D6).
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: `payment_state` de fatura quitada: paga ou em pagamento. Parcial não
#: quita (o resto ainda é "a receber").
FATURA_PAGA = ("paid", "in_payment")


class GzClinicaConsultaProcedimento(models.Model):
    """Um procedimento executado num atendimento, com preço congelado."""

    _name = "gz.clinica.consulta.procedimento"
    _description = "Procedimento executado no atendimento"
    _order = "consulta_id, sequence, id"
    _rec_name = "procedimento_id"

    #: Campos do preço congelado: quem os grava junto com o procedimento
    #: (plano de tratamento, import) traz o preço pronto.
    _GZ_CAMPOS_PRECO = frozenset({
        "valor_particular", "valor_associado", "valor_beneficio",
        "tipo_valor", "regra_id"})

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Atendimento", required=True,
        ondelete="cascade", index=True, help="Atendimento em que o procedimento foi executado.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento", required=True,
        ondelete="restrict", help="O que foi feito. O preço é calculado e CONGELADO ao lançar.")
    sequence = fields.Integer(default=10)
    quantidade = fields.Float(default=1.0, required=True, help="Quantas vezes o procedimento foi executado neste atendimento.")

    #: **Congelados na criação.** Ver o docstring do módulo: preço
    #: relacionado faria o histórico mudar quando a tabela mudasse.
    valor_particular = fields.Monetary(
        string="Preço particular", readonly=True,
        help="Quanto custaria sem convênio, na data do atendimento.")
    valor_associado = fields.Monetary(
        string="Valor do associado", readonly=True,
        help="Quanto o associado paga. Zero quando o procedimento está "
             "incluído no convênio.")
    valor_beneficio = fields.Monetary(
        string="Benefício do convênio", readonly=True,
        help="A diferença — quanto o convênio absorveu. Registrado "
             "porque é o número que mostra o valor do programa ao "
             "associado e à cooperativa.")
    tipo_valor = fields.Selection(
        [("incluido", "Incluído"), ("valor_fixo", "Valor fixo"),
         ("percentual", "Percentual"), ("particular", "Particular")],
        string="Como cobrou", readonly=True, help="Como o preço foi calculado: incluído, valor fixo, percentual ou particular (sem benefício ou dentro do prazo).")
    regra_id = fields.Many2one(
        "gz.clinica.convenio.coparticipacao", string="Regra aplicada",
        ondelete="set null", readonly=True,
        help="Qual regra vigia no dia. Rastro: se alguém questionar o "
             "valor, é por aqui que se responde.")

    total = fields.Monetary(
        compute="_compute_total", store=True,
        help="Valor do associado × quantidade.")
    currency_id = fields.Many2one(
        related="consulta_id.company_id.currency_id", readonly=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="consulta_id.company_id", store=True, readonly=True)

    #: O paciente ATENDIDO — que pode não ser o titular da fatura.
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", store=True, readonly=True, help="Paciente atendido.")

    observacao = fields.Char(string="Observação", help="Anotação livre — continua editável mesmo depois de faturado.")
    # EM QUAL FATURA ESTA LINHA ENTROU (22/09/2026).
    #
    # Antes a fatura era da CONSULTA: procedimento acrescentado depois
    # da cobrança — o "já que está aqui, faz a restauração" do
    # odontológico — não entrava em fatura nenhuma, o alerta de
    # pendência não disparava (a consulta "já tinha fatura") e gerar
    # outra era recusado. Executado e nunca cobrado, sem nada apontar.
    # Com a fatura na LINHA, o que ficou de fora é visível e cobrável.
    fatura_id = fields.Many2one(
        "account.move", string="Fatura", readonly=True, copy=False,
        index=True, ondelete="set null", help="Fatura em que esta linha foi cobrada. Vazio = ainda falta cobrar.")
    # "A RECEBER" SEM ATRAVESSAR A FATURA (auditoria A-03, 13/10/2026).
    #
    # O filtro do relatório lia `fatura_id.payment_state`: a busca entrava
    # em `account.move`, e o gestor da clínica sem a contabilidade (e a
    # recepção) recebia AccessError ao clicar em "A receber". Gravado e
    # calculado pelo sistema (`compute_sudo`), o selo acompanha o
    # pagamento pela dependência `fatura_id.payment_state` e qualquer
    # papel que lê a linha filtra por ele.
    gz_a_receber = fields.Boolean(
        string="A receber", compute="_compute_gz_a_receber", store=True,
        compute_sudo=True,
        help="Cobrado do paciente (valor do paciente × quantidade) maior "
             "que zero e ainda sem fatura paga: sem fatura, ou com a "
             "fatura não paga ou paga só em parte. A fatura paga (ou em "
             "pagamento) tira a linha daqui.")

    # ── Base dos relatórios, do teto e do repasse (T4, 12/10/2026) ────
    # Data e profissional ACOMPANHAM a consulta (related gravado: a
    # remarcação move a linha junto). Convênio, categoria e totais são do
    # preço — congelados com ele.
    data_hora = fields.Datetime(
        string="Data do atendimento", related="consulta_id.data_hora",
        store=True, index=True,
        help="Data e hora da consulta em que o procedimento foi feito. "
             "Base do período nos relatórios de produção.")
    profissional_id = fields.Many2one(
        string="Profissional", related="consulta_id.profissional_id",
        store=True, index=True,
        help="Quem atendeu a consulta. Base da produção e do repasse.")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio do preço", readonly=True,
        help="Convênio da carteirinha que deu o preço, congelado no "
             "lançamento — também no prazo para uso do desconto e acima "
             "do teto, quando o preço é o particular. Vazio = particular.")
    categoria = fields.Selection(
        [("associado_beneficio", "Associado com benefício"),
         ("associado_sem_beneficio", "Associado sem benefício"),
         ("particular", "Particular")],
        string="Categoria", compute="_compute_categoria", store=True,
        help="Com benefício: a regra do convênio deu o preço (incluído, "
             "valor fixo ou percentual). Sem benefício: associado pagando "
             "o particular (prazo para uso do desconto, teto do mês ou "
             "procedimento sem regra). Particular: sem convênio.")
    total_particular = fields.Monetary(
        string="Total de tabela", compute="_compute_totais_tabela",
        store=True,
        help="Preço particular × quantidade: quanto custaria sem convênio.")
    total_beneficio = fields.Monetary(
        string="Total do benefício", compute="_compute_totais_tabela",
        store=True,
        help="Benefício do convênio × quantidade: quanto o convênio "
             "absorveu nesta linha.")
    gz_automatica = fields.Boolean(
        string="Lançada na finalização", readonly=True, copy=False,
        help="Linha lançada sozinha ao finalizar a consulta, a partir do "
             "procedimento do serviço. Pode ser removida à mão, como "
             "qualquer outra, enquanto não estiver em fatura.")

    @api.depends("valor_associado", "quantidade")
    def _compute_total(self):
        for rec in self:
            rec.total = (rec.valor_associado or 0.0) * (rec.quantidade or 0.0)

    @api.depends("total", "fatura_id", "fatura_id.payment_state")
    def _compute_gz_a_receber(self):
        for rec in self:
            rec.gz_a_receber = bool(
                (rec.total or 0.0) > 0
                and rec.fatura_id.payment_state not in FATURA_PAGA)

    @api.depends("tipo_valor", "convenio_id")
    def _compute_categoria(self):
        """Com benefício, associado sem benefício ou particular.

        Lê só o que foi CONGELADO na linha (tipo do preço e convênio):
        a categoria não muda quando o vínculo muda depois.
        """
        for rec in self:
            if rec.tipo_valor in ("incluido", "valor_fixo", "percentual"):
                rec.categoria = "associado_beneficio"
            elif rec.convenio_id:
                rec.categoria = "associado_sem_beneficio"
            else:
                rec.categoria = "particular"

    @api.depends("valor_particular", "valor_beneficio", "quantidade")
    def _compute_totais_tabela(self):
        for rec in self:
            quantidade = rec.quantidade or 0.0
            rec.total_particular = (rec.valor_particular or 0.0) * quantidade
            rec.total_beneficio = (rec.valor_beneficio or 0.0) * quantidade

    @api.onchange("procedimento_id")
    def _onchange_procedimento(self):
        """Busca o preço pela FONTE ÚNICA, na data do atendimento.

        Não recalcula nada aqui: chama `gz_preco_para`, que é o mesmo
        método do portal e da API. Um cálculo próprio nesta tela
        divergiria do que o associado viu ao agendar.
        """
        if not self.procedimento_id or not self.consulta_id:
            return
        self._gz_aplicar_preco()

    def _gz_aplicar_preco(self):
        """Copia o preço vigente para os campos congelados.

        Pela CARTEIRINHA da consulta e na data LOCAL do atendimento (T4):
        antes, `data_hora.date()` em UTC dava à consulta das 22h30 o preço
        do dia seguinte, e o vínculo era "um qualquer" do paciente. A
        filial da consulta entra como empresa ativa: ela decide o fuso
        e qual convênio é "da filial" na escolha do vínculo.
        """
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        for rec in self:
            if not rec.procedimento_id:
                continue
            consulta = rec.consulta_id
            data = consulta._gz_data_local() if consulta.data_hora \
                else False
            copart = Copart.with_company(consulta.company_id) \
                if consulta.company_id else Copart
            preco = copart.gz_preco_para(
                consulta.paciente_id, rec.procedimento_id, data,
                vinculo=consulta.gz_carteirinha_id)
            vals = {
                "valor_particular": preco["valor_particular"],
                "valor_associado": preco["valor_associado"],
                "valor_beneficio": preco["valor_beneficio"],
                "tipo_valor": preco["tipo"],
                "regra_id": preco["regra_id"] or False,
                "convenio_id": preco["convenio_id"] or False,
            }
            if isinstance(rec.id, int):
                # Uma gravação só: cada campo gravado à parte dispararia os
                # ganchos de quem acompanha a linha (repasse) uma vez por campo.
                rec.write(vals)
            else:
                rec.update(vals)  # registro novo (onchange da tela): só o cache

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        # Congela na criação, inclusive quando a linha vem da API ou de
        # um import — o `onchange` só roda na tela.
        sem_preco = registros.filtered(lambda r: not r.tipo_valor)
        if sem_preco:
            sem_preco._gz_aplicar_preco()
        # Preço trazido pronto (plano de tratamento, import) com a regra
        # e sem o convênio: o convênio é o da regra que deu o preço.
        for rec in (registros - sem_preco).filtered(
                lambda r: r.regra_id and not r.convenio_id):
            rec.convenio_id = rec.regra_id.convenio_id
        return registros

    def write(self, vals):
        """Linha já faturada não muda mais.

        Alterar o valor depois de a fatura sair criaria divergência
        entre o que o atendimento diz e o que foi cobrado — e o cliente
        tem o documento na mão.
        """
        travadas = self.filtered(
            lambda r: r.fatura_id and r.fatura_id.state == "posted")
        if travadas and set(vals) - {"observacao", "fatura_id"}:
            raise UserError(_(
                "Este procedimento já foi faturado (%s). Para corrigir, "
                "cancele a fatura primeiro — assim o motivo do ajuste "
                "fica registrado."
            ) % travadas[0].fatura_id.name)
        res = super().write(vals)
        # Trocar o procedimento de uma linha existente reprecifica pela
        # FONTE ÚNICA. Na tela os valores são só leitura (o onchange não os
        # envia), então sem isto a linha ficava com o preço do procedimento
        # anterior. Quem grava o preço junto (plano, import) é respeitado.
        if "procedimento_id" in vals and not set(vals) & self._GZ_CAMPOS_PRECO:
            self._gz_aplicar_preco()
        return res

    def unlink(self):
        """Procedimento que está em fatura não se exclui (auditoria 22/09).

        A edição era travada e a exclusão não: apagar a linha de uma
        fatura confirmada fazia sumir o registro do que foi cobrado. Na
        fatura em rascunho a linha também fica — senão a fatura cobraria
        o que o atendimento já não mostra.
        """
        faturadas = self.filtered(
            lambda r: r.fatura_id and r.fatura_id.state in ("draft",
                                                            "posted"))
        if faturadas:
            raise UserError(_(
                "O procedimento %(p)s está na fatura %(f)s. Para removê-lo, "
                "exclua a fatura em rascunho ou cancele a confirmada — o "
                "procedimento volta a ficar pendente."
            ) % {"p": faturadas[0].procedimento_id.display_name,
                 "f": faturadas[0].fatura_id.name or _("(rascunho)")})
        return super().unlink()


class GzClinicaConsulta(models.Model):
    _inherit = "gz.clinica.consulta"

    procedimento_ids = fields.One2many(
        "gz.clinica.consulta.procedimento", "consulta_id",
        string="Procedimentos executados", help="Procedimentos executados. Os com valor entram na fatura; acrescentados depois viram fatura complementar.")
    valor_total = fields.Monetary(
        string="Total do associado", compute="_compute_valores", store=True, help="Soma do que o associado paga neste atendimento.")
    valor_beneficio_total = fields.Monetary(
        string="Benefício do convênio", compute="_compute_valores",
        store=True,
        help="Quanto o convênio absorveu neste atendimento. É o número "
             "que mostra ao associado o valor do programa.")
    currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True)

    #: Quem RECEBE a fatura. Titular quando o atendido é dependente.
    faturar_para_id = fields.Many2one(
        "res.partner", string="Faturar para",
        compute="_compute_faturar_para", store=True, readonly=False,
        help="Por padrão o titular do vínculo. Editável para o caso de "
             "atendimento particular de quem não é dependente de "
             "ninguém.")

    @api.depends("procedimento_ids.total", "procedimento_ids.total_beneficio")
    def _compute_valores(self):
        for rec in self:
            rec.valor_total = sum(rec.procedimento_ids.mapped("total"))
            rec.valor_beneficio_total = sum(
                rec.procedimento_ids.mapped("total_beneficio"))

    # ------------------------------------------------------------------
    # Linha do serviço na finalização (D6)
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        # Registro retroativo: a consulta pode nascer finalizada.
        registros.filtered(
            lambda c: c.estado == "finalizada"
        )._gz_lancar_procedimento_do_servico()
        return registros

    def write(self, vals):
        resultado = super().write(vals)
        if vals.get("estado") == "finalizada":
            self._gz_lancar_procedimento_do_servico()
        return resultado

    def _gz_lancar_procedimento_do_servico(self):
        """Lança o procedimento do serviço nas consultas finalizadas.

        `tipo_consulta.procedimento_id` liga o serviço à tabela de preço
        e não era lido em lugar nenhum: a consulta incluída ficava fora
        da produção, do benefício, do teto de incluídos e do repasse.

        * **Idempotente por procedimento:** se o procedimento do serviço
          já está na consulta (lançado à mão, pelo plano de tratamento ou
          por uma chamada anterior), nada é criado.
        * **Preço congelado** pela fonte única, como qualquer linha
          (`create` → `_gz_aplicar_preco`): carteirinha da consulta e
          data local.
        * **Pelo sistema (`sudo`)**: quem finaliza é o profissional, e a
          dentista não tem acesso de escrita à linha. O domínio é a
          própria consulta que o usuário acabou de finalizar.

        :returns: as linhas criadas, no ambiente de quem chamou (vazio
            quando não havia o que lançar).
        """
        Linha = self.env["gz.clinica.consulta.procedimento"].sudo()
        vals_list = []
        for consulta in self.sudo():
            if consulta.estado != "finalizada":
                continue
            procedimento = consulta.tipo_consulta_id.procedimento_id
            if not procedimento:
                continue
            if procedimento in consulta.procedimento_ids.procedimento_id:
                continue
            vals_list.append({
                "consulta_id": consulta.id,
                "procedimento_id": procedimento.id,
                "quantidade": 1.0,
                "gz_automatica": True,
            })
        if not vals_list:
            return Linha.with_env(self.env)
        linhas = Linha.create(vals_list)
        _logger.info(
            "GZ clínica: %s linha(s) do serviço lançada(s) na finalização "
            "(consultas %s).", len(linhas), linhas.consulta_id.ids)
        return linhas.with_env(self.env)

    @api.depends("paciente_id")
    def _compute_faturar_para(self):
        """O titular, quando o atendido é dependente — pelo VÍNCULO.

        Até 22/09/2026 lia `parent_id`, que nunca ficava preenchido (o
        Odoo 19 arrasta o CPF do pai para o filho, e a trava de CPF único
        recusava). Resultado silencioso: a coparticipação do dependente
        saía no nome do próprio dependente — muitas vezes uma criança sem
        CPF —, fora do portal de quem paga. A decisão de 30/08 é fatura
        no titular; a família é o registro do convênio.

        Armazenado e editável: a recepção pode trocar o pagador num caso
        específico, e a troca fica.
        """
        for rec in self:
            paciente = rec.paciente_id
            rec.faturar_para_id = (
                paciente.gz_titular_familia_id or paciente) \
                if paciente else False

    # ------------------------------------------------------------------
    gz_tem_a_faturar = fields.Boolean(
        compute="_compute_gz_tem_a_faturar",
        help="Há procedimento com valor fora de fatura válida.")

    @api.depends("procedimento_ids", "procedimento_ids.fatura_id",
                 "procedimento_ids.fatura_id.state",
                 "procedimento_ids.valor_associado")
    def _compute_gz_tem_a_faturar(self):
        for rec in self:
            rec.gz_tem_a_faturar = bool(rec._gz_procedimentos_a_faturar())

    def _gz_procedimentos_a_faturar(self):
        """Linhas com valor que não estão numa fatura válida."""
        self.ensure_one()
        return self.procedimento_ids.filtered(
            lambda p: p.valor_associado
            and (not p.fatura_id or p.fatura_id.state == "cancel"))

    def action_gerar_fatura(self):
        """Cria a fatura em RASCUNHO. Não posta.

        **Confirmação humana**, decidido em 30/08/2026: a recepção
        confere e fatura. Postar sozinho é o caminho mais curto para
        cobrar o que não foi feito, e o associado descobrir na fatura.

        Rascunho e não postada: quem confere ainda pode corrigir a
        linha, mudar a data, acrescentar desconto — sem precisar
        estornar nada.
        """
        for consulta in self:
            consulta._gz_conferir_faturavel()
            pendentes = consulta._gz_procedimentos_a_faturar()
            principal = consulta.fatura_id
            # Qualquer rascunho aberto do atendimento — a principal OU uma
            # complementar — recebe a linha nova. Antes, com a principal
            # confirmada, cada procedimento a mais abria outra complementar.
            rascunho = (principal | consulta.procedimento_ids.mapped(
                "fatura_id")).filtered(lambda m: m.state == "draft")[:1]
            if rascunho:
                rascunho.write({"invoice_line_ids": [
                    (0, 0, linha)
                    for linha in consulta._gz_linhas_fatura(pendentes)]})
                fatura, tipo = rascunho, _("atualizada")
            else:
                # Sem fatura, com a anterior cancelada, ou com ela já
                # CONFIRMADA: nasce outra — complementar no último caso,
                # só com o que ficou de fora.
                fatura = self.env["account.move"].create(
                    consulta._gz_vals_fatura(pendentes))
                if principal and principal.state == "posted":
                    tipo = _("complementar criada")
                else:
                    consulta.fatura_id = fatura.id
                    tipo = _("criada")
            pendentes.write({"fatura_id": fatura.id})
            consulta.message_post(body=_(
                "Fatura %(nome)s %(tipo)s em rascunho: %(valor)s. "
                "Confira antes de confirmar."
            ) % {"nome": fatura.name or _("(rascunho)"), "tipo": tipo,
                 "valor": sum(p.valor_associado * (p.quantidade or 0.0)
                              for p in pendentes)})
            _logger.info(
                "GZ clínica: fatura %s criada para o atendimento %s.",
                fatura.id, consulta.name)
        return self.action_abrir_fatura()

    def _gz_conferir_faturavel(self):
        """As recusas que evitam fatura errada.

        Cada uma existe porque o contrário produz um documento que
        alguém vai ter que cancelar depois — e cancelamento de fatura
        deixa rastro no fiscal.
        """
        self.ensure_one()
        if not self.company_id.gz_habilitar_financeiro:
            raise UserError(_(
                "O financeiro não está habilitado nesta unidade. "
                "Ative em Configurações da empresa antes de faturar."))
        if self.isento_fatura:
            raise UserError(_(
                "Este atendimento está marcado como isento de fatura."))
        if self.procedimento_ids and not self._gz_procedimentos_a_faturar() \
                and self.fatura_id:
            raise UserError(_(
                "Todos os procedimentos com valor já estão na fatura %s. "
                "Para refazer, cancele a existente."
            ) % self.fatura_id.name)
        if not self.procedimento_ids:
            raise UserError(_(
                "Nenhum procedimento registrado. Acrescente o que foi "
                "feito antes de faturar."))
        if not self._gz_procedimentos_a_faturar() and not self.valor_total:
            raise UserError(_(
                "O total é zero — tudo incluído no convênio. Não há o "
                "que cobrar do associado. Marque como isento de fatura "
                "se quiser encerrar o atendimento."))
        if not self.faturar_para_id:
            raise UserError(_("Defina para quem faturar."))

    def _gz_vals_fatura(self, procedimentos=None):
        """Os valores da `account.move`.

        Método próprio para a API poder pré-visualizar o que seria
        criado sem criar — e para quem precisar customizar herdar um
        ponto só.
        """
        self.ensure_one()
        return {
            "move_type": "out_invoice",
            "partner_id": self.faturar_para_id.id,
            "invoice_date": fields.Date.context_today(self),
            "company_id": self.company_id.id,
            "invoice_origin": self.name,
            "invoice_line_ids": [
                (0, 0, linha)
                for linha in self._gz_linhas_fatura(procedimentos)],
        }

    def _gz_linhas_fatura(self, procedimentos=None):
        """Uma linha por procedimento, com o atendido na descrição.

        **O nome do paciente vai na descrição** quando ele não é o
        titular. A fatura sai no nome de quem paga, mas a conta precisa
        fazer sentido para quem lê: "Eletrocardiograma — Maria" responde
        a pergunta que "Eletrocardiograma" não responde.
        """
        self.ensure_one()
        linhas = []
        procedimentos = self.procedimento_ids if procedimentos is None \
            else procedimentos
        for proc in procedimentos:
            if not proc.valor_associado:
                # Procedimento incluído não vira linha de zero: linha
                # zerada polui a fatura e confunde quem confere. O que
                # o convênio absorveu está no atendimento, e o portal
                # mostra de lá.
                continue
            nome = proc.procedimento_id.name
            if self.paciente_id != self.faturar_para_id:
                nome = "%s — %s" % (nome, self.paciente_id.name)
            linhas.append({
                "product_id": proc.procedimento_id.product_id.id,
                "name": nome,
                "quantity": proc.quantidade,
                "price_unit": proc.valor_associado,
            })
        return linhas

    def action_abrir_fatura(self):
        """Abre a fatura do atendimento.

        Método no MODELO, e não `active_id` no contexto da view: nome
        que não é campo do modelo aborta a instalação no Odoo 19 —
        aconteceu em 30/08/2026, no botão do sorteio.
        """
        self.ensure_one()
        if not self.fatura_id:
            raise UserError(_("Este atendimento ainda não foi faturado."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": self.fatura_id.id,
            "view_mode": "form",
            "target": "current",
        }

    # ------------------------------------------------------------------
    @api.model
    def gz_preview_faturamento(self, consulta_id):
        """O que seria cobrado, SEM criar nada. Para a API e o portal.

        Existe porque o associado precisa saber o valor ANTES — na tela
        de agendamento e no aplicativo. Valor que só aparece na
        recepção é o que gera a discussão no balcão.
        """
        consulta = self.browse(consulta_id).exists()
        if not consulta:
            return {}
        return {
            "consulta_id": consulta.id,
            "paciente": consulta.paciente_id.name,
            "faturar_para": consulta.faturar_para_id.name,
            "total": consulta.valor_total,
            "beneficio": consulta.valor_beneficio_total,
            "faturada": bool(consulta.fatura_id),
            "fatura_estado": consulta.fatura_id.state or False,
            "procedimentos": [{
                "id": p.id,
                "procedimento": p.procedimento_id.name,
                "quantidade": p.quantidade,
                "valor_particular": p.valor_particular,
                "valor_associado": p.valor_associado,
                "valor_beneficio": p.valor_beneficio,
                "tipo": p.tipo_valor,
                "total": p.total,
            } for p in consulta.procedimento_ids],
        }
