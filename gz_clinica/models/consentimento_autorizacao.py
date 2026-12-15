# -*- coding: utf-8 -*-
"""Termo de consentimento e pré-autorização de convênio.

Dois vazios que os módulos de referência apontaram — e que uma clínica
com médicos e dentistas precisa cobrir.

## Consentimento

Procedimento sem termo assinado é exposição jurídica, e com **menor de
idade** o problema é maior: o consentimento não é do paciente, é de
quem responde por ele. O `inom.consent` acertou nisso — tem responsável
legal e grau de parentesco —, e é o que se copia aqui.

A validade também importa: termo assinado há três anos para outro
procedimento não cobre o de hoje.

## Pré-autorização

A clínica já tem remessa e faturamento de convênio, mas faltava o passo
**anterior**: pedir a senha, aguardar, receber o número.

Procedimento feito sem autorização vira glosa — o convênio simplesmente
não paga, e a descoberta vem semanas depois, no retorno da remessa.
Registrar a solicitação transforma isso em pendência acompanhada.

O faturamento pode estar desligado na clínica; por isso nada aqui
depende de `account.move`. Quando estiver ligado, o número da
autorização acompanha a fatura.
"""
import base64
import logging

from odoo import _, api, fields, models

# Guarda de papel. Consentimento e autorização são atos administrativos
# com consequência jurídica e financeira — assinar termo ou registrar
# senha de convênio não é tarefa de quem passa pela tela.
from .gz_papeis import exige_papel
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class GzClinicaConsentimento(models.Model):
    _name = "gz.clinica.consentimento"
    _description = "Termo de consentimento do paciente"
    _inherit = ["mail.thread", "mail.activity.mixin",
                "gz.clinica.papeis.mixin"]
    _order = "data_assinatura desc, id desc"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, index=True, help="Número do termo.")
    # `res.partner` com `is_paciente`, não modelo próprio — padrão do
    # módulo, conferido em consulta.py:66. Supus `gz.clinica.paciente`
    # na primeira versão e a instalação falharia.
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)],
        ondelete="restrict", tracking=True, index=True, help="Paciente que consente.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", ondelete="set null", help="Atendimento relacionado.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento", tracking=True, help="Procedimento ao qual o termo se refere — termo específico protege mais que genérico.")
    descricao = fields.Text(
        "Procedimento / finalidade", required=True, tracking=True,
        help="O que exatamente foi consentido. Termo genérico protege "
             "menos que termo específico.")

    data_assinatura = fields.Date(
        "Assinado em", tracking=True,
        default=lambda self: fields.Date.context_today(self), help="Quando o termo foi assinado.")
    valido_ate = fields.Date(
        "Válido até", tracking=True,
        help="Em branco, vale só para o procedimento descrito. Termo "
             "antigo não cobre procedimento novo.")

    estado = fields.Selection(
        [("rascunho", "Rascunho"),
         ("assinado", "Assinado"),
         ("revogado", "Revogado"),
         ("expirado", "Expirado")],
        default="rascunho", required=True, tracking=True, index=True, help="Rascunho, assinado, revogado ou expirado. A revogação preserva o histórico.")

    # ── Responsável legal ────────────────────────────────────────────
    #
    # Para menor de idade ou paciente sem capacidade civil, o
    # consentimento é de quem responde por ele. Sem estes campos, o
    # termo assinado pelo acompanhante não identifica quem assinou nem
    # por que podia.
    exige_responsavel = fields.Boolean(
        "Exige responsável legal", compute="_compute_exige_responsavel",
        store=True, readonly=False,
        help="Calculado pela idade do paciente, e ajustável: há adulto "
             "que também precisa de responsável.")
    responsavel_nome = fields.Char("Responsável legal", tracking=True, help="Obrigatório para menor ou incapaz.")
    responsavel_documento = fields.Char("Documento do responsável", help="Documento do responsável legal.")
    responsavel_parentesco = fields.Selection(
        [("mae", "Mãe"), ("pai", "Pai"), ("tutor", "Tutor legal"),
         ("curador", "Curador"), ("conjuge", "Cônjuge"),
         ("outro", "Outro")],
        string="Parentesco", tracking=True, help="Relação do responsável com o paciente.")

    arquivo = fields.Binary("Termo assinado", attachment=True, help="Termo assinado digitalizado.")
    arquivo_nome = fields.Char("Nome do arquivo", help="Nome do arquivo do termo.")
    observacoes = fields.Text("Observações", help="Observações sobre o consentimento.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company, required=True)

    @api.depends("paciente_id.data_nascimento")
    def _compute_exige_responsavel(self):
        """Menor de 18 exige responsável.

        `store=True, readonly=False` de propósito: o cálculo dá o
        padrão, mas há adulto sob curatela, e o operador precisa poder
        marcar.
        """
        hoje = fields.Date.context_today(self)
        for registro in self:
            nascimento = registro.paciente_id.data_nascimento
            if not nascimento:
                registro.exige_responsavel = False
                continue
            idade = (hoje - nascimento).days // 365
            registro.exige_responsavel = idade < 18

    @api.constrains("estado", "exige_responsavel", "responsavel_nome",
                    "responsavel_parentesco")
    def _check_responsavel(self):
        """Assinar sem identificar o responsável esvazia o termo.

        Um documento que não diz quem assinou nem por que podia assinar
        não protege ninguém — e é justamente no caso de menor que o
        termo mais importa.
        """
        for registro in self:
            if registro.estado != "assinado" or not registro.exige_responsavel:
                continue
            if not (registro.responsavel_nome
                    and registro.responsavel_parentesco):
                raise ValidationError(_(
                    "O consentimento de %(paciente)s exige responsável "
                    "legal.\n\nInforme o nome e o parentesco de quem "
                    "assinou — sem isso o termo não identifica quem "
                    "consentiu nem por que podia."
                ) % {"paciente": registro.paciente_id.display_name})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.consentimento") or "Novo"
        return super().create(vals_list)

    @exige_papel("recepcao", "medico", "dentista", "admin")
    def action_assinar(self):
        self.ensure_one()
        if not self.arquivo:
            raise UserError(_(
                "Anexe o termo assinado antes de marcar como assinado.\n\n"
                "Consentimento sem documento é afirmação sem prova."))
        self.write({
            "estado": "assinado",
            "data_assinatura": self.data_assinatura
            or fields.Date.context_today(self),
        })
        return True

    @exige_papel("recepcao", "admin")
    def action_revogar(self):
        """O paciente pode retirar o consentimento a qualquer momento.

        Revogar não apaga: o histórico de que houve consentimento e de
        que foi retirado importa tanto quanto o termo.
        """
        self.ensure_one()
        self.write({"estado": "revogado"})
        self.message_post(body=_("Consentimento revogado."))
        return True

    @api.model
    def _cron_expirar(self):
        """Marca como expirado o que passou da validade.

        Sem isto, um termo vencido continuaria aparecendo como
        assinado — e a consulta "há consentimento válido?" responderia
        errado.
        """
        # Teto por rodada. Sem ele, uma base com anos de histórico
        # carregaria tudo em memória de madrugada — e cron que estoura
        # memória falha em silêncio, porque ninguém está olhando.
        #
        # Roda todo dia: o que sobrar de hoje sai amanhã. Melhor
        # processar mil por dia sempre que dez mil uma vez e travar.
        hoje = fields.Date.context_today(self)
        vencidos = self.search([
            ("estado", "=", "assinado"),
            ("valido_ate", "!=", False),
            ("valido_ate", "<", hoje),
        ], limit=1000)
        if vencidos:
            vencidos.write({"estado": "expirado"})
            _logger.info("GZ clínica: %s consentimento(s) expirado(s).",
                         len(vencidos))
        return len(vencidos)

    @api.model
    def gz_tem_consentimento_valido(self, paciente, procedimento=None):
        """Há termo assinado e vigente para este paciente?

        Usado antes de um procedimento. Devolve o registro ou vazio —
        não levanta, porque quem chama decide se é impedimento ou aviso.
        """
        hoje = fields.Date.context_today(self)
        dominio = [
            ("paciente_id", "=", paciente.id),
            ("estado", "=", "assinado"),
            "|", ("valido_ate", "=", False), ("valido_ate", ">=", hoje),
        ]
        if procedimento:
            dominio += ["|", ("procedimento_id", "=", procedimento.id),
                        ("procedimento_id", "=", False)]
        return self.search(dominio, order="data_assinatura desc", limit=1)

    # ==================================================================
    # ASSINATURA ELETRÔNICA — ganchos, não herança (07/09/2026)
    # ==================================================================
    # Estes quatro métodos vinham do módulo-ponte `gz_clinica_sign`,
    # que existia só para fazer `_inherit = [..., "gz.sign.mixin"]`.
    # A ponte foi eliminada e o código veio para casa, mas SEM herdar
    # o mixin e SEM `gz_sign` nas dependências.
    #
    # POR QUÊ: a clínica é o módulo que precisa poder ficar de fora —
    # nem toda empresa é clínica, mas toda empresa assina contrato.
    # Amarrar os dois em qualquer direção estava errado: `gz_sign`
    # dependendo daqui impedia assinar contrato de CLT sem ter
    # clínica; a clínica dependendo do `gz_sign` cria amarra onde não
    # precisa haver.
    #
    # COMO FUNCIONA: o `gz.sign.servico` do gz_sign procura estes
    # métodos com `hasattr` em qualquer registro. Sem o gz_sign
    # instalado, são código morto inofensivo — nenhum import, nenhum
    # erro, nenhuma coluna. Com ele, o termo assina com trilha
    # completa.

    def _gz_sign_signatarios(self):
        """O paciente — e o responsável legal, quando exigido.

        `exige_responsavel` é computado da data de nascimento e cobre
        menor de idade. Quando marcado, os DOIS assinam: o responsável
        autoriza e o paciente, se puder, também manifesta.
        """
        self.ensure_one()
        signatarios = []
        paciente = self.paciente_id
        if paciente:
            signatarios.append({
                "partner_id": paciente.id,
                "nome": paciente.name,
                "email": paciente.email or "",
                "telefone": paciente.phone or "",
                "documento": paciente.vat or "",
                "papel": _("Paciente"),
            })
        if self.exige_responsavel and self.responsavel_nome:
            signatarios.append({
                "nome": self.responsavel_nome,
                "documento": self.responsavel_documento or "",
                "papel": _("Responsável legal (%s)") % (
                    dict(self._fields["responsavel_parentesco"].selection
                         ).get(self.responsavel_parentesco, "")
                    or _("responsável")),
            })
        return signatarios

    def _gz_sign_documento(self):
        """O termo já anexado, ou nada.

        Termo de consentimento é texto jurídico específico do
        procedimento — não há como gerá-lo sozinho sem um modelo por
        tipo de intervenção. Anexar o PDF é o caminho, e é o que a
        operação já faz.
        """
        self.ensure_one()
        if self.arquivo:
            return base64.b64decode(self.arquivo), (
                self.arquivo_nome or "termo.pdf")
        return None, None

    def _gz_sign_concluido(self, pedido):
        """Assinado, o termo passa a valer.

        Mudar o estado aqui é seguro porque o consentimento SÓ existe
        para ser assinado — diferente da fatura, cujo estado depende
        de decisão contábil.
        """
        self.ensure_one()
        # Conferido contra o selection acima; a verificação fica
        # porque mudar de estado para um valor inexistente levantaria
        # erro DEPOIS de a assinatura já ter ocorrido.
        if "assinado" in dict(self._fields["estado"].selection or []):
            self.sudo().estado = "assinado"
        if pedido.documento_assinado:
            self.sudo().write({
                "arquivo": pedido.documento_assinado,
                "arquivo_nome": pedido.documento_assinado_nome,
            })
        return True

    def _gz_sign_assunto(self):
        self.ensure_one()
        return _("Termo de consentimento — %s") % (self.name or "")

    gz_assinatura_estado = fields.Selection(
        [("indisponivel", "Assinatura não instalada"),
         ("nenhum", "Sem assinatura"),
         ("rascunho", "Rascunho"),
         ("enviado", "Aguardando assinatura"),
         ("assinado", "Assinado"),
         ("recusado", "Recusado"),
         ("cancelado", "Cancelado")],
        string="Assinatura eletrônica",
        compute="_compute_gz_assinatura_estado", help="Situação da assinatura eletrônica do termo.")

    def _compute_gz_assinatura_estado(self):
        """Badge da assinatura, guardado.

        Non-stored: o estado vive no gz.sign.request e muda lá; um
        stored aqui congelaria (foi o bug do espelho de ponto em
        07/09). O guard permite a clínica rodar sem o gz_sign.
        """
        disponivel = "gz.sign.servico" in self.env
        for termo in self:
            if not disponivel:
                termo.gz_assinatura_estado = "indisponivel"
            else:
                termo.gz_assinatura_estado = self.env[
                    "gz.sign.servico"].gz_situacao(termo)

    def action_gz_assinar(self):
        """Botão: cria o pedido e abre para conferência."""
        self.ensure_one()
        if "gz.sign.servico" not in self.env:
            raise UserError(_(
                "A assinatura eletrônica (gz_sign) não está "
                "instalada nesta base."))
        return self.env["gz.sign.servico"].gz_abrir(self)


class GzClinicaPreAutorizacao(models.Model):
    _name = "gz.clinica.pre.autorizacao"
    _description = "Pré-autorização de procedimento junto ao convênio"
    _inherit = ["mail.thread", "mail.activity.mixin",
                "gz.clinica.papeis.mixin"]
    _order = "data_solicitacao desc, id desc"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, index=True, help="Número do pedido de autorização.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)],
        ondelete="restrict", tracking=True, index=True, help="Paciente do pedido.")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", required=True,
        domain=[("is_convenio", "=", True), ("is_company", "=", True)],
        ondelete="restrict", tracking=True, index=True, help="Convênio a quem se pede a autorização.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", ondelete="set null", help="Atendimento relacionado.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento", tracking=True, help="Procedimento que precisa de autorização.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional solicitante", tracking=True, help="Quem solicitou.")

    descricao = fields.Text("Justificativa clínica", tracking=True, help="Justificativa clínica enviada ao convênio.")
    carteirinha = fields.Char("Carteirinha", tracking=True, help="Número do associado no convênio.")

    data_solicitacao = fields.Date(
        "Solicitado em", default=lambda self: fields.Date.context_today(self),
        required=True, tracking=True, help="Quando foi pedida.")
    data_resposta = fields.Date("Respondido em", tracking=True, help="Quando o convênio respondeu.")
    validade = fields.Date(
        "Autorização válida até", tracking=True,
        help="Senha vencida não paga. Procedimento remarcado para depois "
             "desta data precisa de nova autorização.")

    valor_solicitado = fields.Monetary("Valor solicitado", tracking=True, help="Valor pedido ao convênio.")
    valor_autorizado = fields.Monetary("Valor autorizado", tracking=True, help="Valor liberado. Menor que o pedido = autorização parcial.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id)

    numero_autorizacao = fields.Char(
        "Número / senha", tracking=True, index=True,
        help="O que o convênio devolve. É este número que a fatura leva.")

    estado = fields.Selection(
        [("rascunho", "Rascunho"),
         ("solicitado", "Solicitado"),
         ("autorizado", "Autorizado"),
         ("parcial", "Autorizado parcialmente"),
         ("negado", "Negado"),
         ("expirado", "Expirado")],
        default="rascunho", required=True, tracking=True, index=True, help="Situação do pedido. Autorização expira — confira antes do procedimento.")
    motivo_negativa = fields.Text("Motivo da negativa", tracking=True, help="Motivo informado pelo convênio. Necessário para recorrer.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.pre.autorizacao") or "Novo"
        return super().create(vals_list)

    @exige_papel("recepcao", "medico", "dentista", "admin")
    def action_solicitar(self):
        """Marca como solicitado e agenda o acompanhamento.

        A atividade é o que impede a solicitação de virar pendência
        esquecida: convênio que não responde é o caso comum, e quem
        precisa cobrar é a clínica.
        """
        self.ensure_one()
        self.write({
            "estado": "solicitado",
            "data_solicitacao": self.data_solicitacao
            or fields.Date.context_today(self),
        })
        self.activity_schedule(
            "mail.mail_activity_data_todo",
            date_deadline=fields.Date.add(
                fields.Date.context_today(self), days=5),
            summary=_("Cobrar resposta do convênio"),
            note=_("Autorização %(ref)s solicitada a %(conv)s em "
                   "%(data)s.") % {
                "ref": self.name, "conv": self.convenio_id.display_name,
                "data": self.data_solicitacao},
        )
        return True

    @exige_papel("recepcao", "admin")
    def action_autorizar(self):
        self.ensure_one()
        if not self.numero_autorizacao:
            raise UserError(_(
                "Informe o número da autorização.\n\nÉ ele que a fatura "
                "leva — sem o número, o desconto do convênio não é "
                "aplicado, mesmo com a autorização dada."))
        estado = "autorizado"
        if (self.valor_autorizado and self.valor_solicitado
                and self.valor_autorizado < self.valor_solicitado):
            estado = "parcial"
        self.write({
            "estado": estado,
            "data_resposta": fields.Date.context_today(self),
        })
        if estado == "parcial":
            self.message_post(body=_(
                "⚠ Autorizado <b>parcialmente</b>: %(aut).2f de %(sol).2f "
                "solicitados. A diferença não será paga pelo convênio — "
                "defina com o paciente antes do procedimento."
            ) % {"aut": self.valor_autorizado,
                 "sol": self.valor_solicitado})
        return True

    @exige_papel("recepcao", "admin")
    def action_negar(self):
        self.ensure_one()
        if not self.motivo_negativa:
            raise UserError(_(
                "Registre o motivo da negativa.\n\nÉ o que permite "
                "recorrer, e o que evita solicitar de novo pelo mesmo "
                "caminho."))
        self.write({
            "estado": "negado",
            "data_resposta": fields.Date.context_today(self),
        })
        return True

    @api.model
    def _cron_expirar(self):
        """Autorização vencida não paga.

        Descobrir isso no retorno da remessa, semanas depois, é o
        caminho caro. Aqui vira pendência no dia.
        """
        # Mesmo teto do consentimento, e pela mesma razão.
        hoje = fields.Date.context_today(self)
        vencidas = self.search([
            ("estado", "in", ("autorizado", "parcial")),
            ("validade", "!=", False),
            ("validade", "<", hoje),
        ], limit=1000)
        # `savepoint` POR ITEM: um `message_post` que falhe — anexo
        # corrompido, seguidor removido, o que for — não pode abortar
        # a expiração das outras. O cron roda de madrugada, e falha em
        # cascata só é descoberta quando alguém percebe que nada
        # expirou há semanas.
        #
        # Esta regra é verificada por `TestPadraoCrons`, que existe no
        # módulo desde antes e pegou este código no primeiro `-u`.
        for autorizacao in vencidas:
            try:
                with self.env.cr.savepoint():
                    autorizacao.write({"estado": "expirado"})
                    autorizacao.message_post(body=_(
                        "Autorização vencida em %s. Procedimento "
                        "realizado depois desta data fica sem o desconto "
                        "do convênio — solicite nova senha."
                    ) % autorizacao.validade)
            except Exception:  # noqa: BLE001
                _logger.exception(
                    "GZ clínica: falha ao expirar a autorização %s — "
                    "as demais seguem.", autorizacao.name)
        if vencidas:
            _logger.info("GZ clínica: %s autorização(ões) expirada(s).",
                         len(vencidas))
        return len(vencidas)

    @api.model
    def gz_autorizacao_vigente(self, paciente, convenio, procedimento=None):
        """Autorização válida para este paciente e convênio, se houver."""
        hoje = fields.Date.context_today(self)
        dominio = [
            ("paciente_id", "=", paciente.id),
            ("convenio_id", "=", convenio.id),
            ("estado", "in", ("autorizado", "parcial")),
            "|", ("validade", "=", False), ("validade", ">=", hoje),
        ]
        if procedimento:
            dominio.append(("procedimento_id", "=", procedimento.id))
        return self.search(dominio, order="data_resposta desc", limit=1)


class ResPartnerConsentimento(models.Model):
    """Contadores no cadastro do paciente.

    "Este paciente tem termo assinado?" é pergunta que se faz ANTES do
    procedimento, e quem pergunta está com o cadastro aberto — não numa
    listagem geral. Daí o botão aqui além do menu.

    Os contadores são `compute` sem `store`: só rodam quando alguém abre
    o formulário do paciente. Armazenar dispararia recomputação a cada
    termo criado, para um número que quase ninguém consulta.
    """

    _inherit = "res.partner"

    gz_consentimento_ids = fields.One2many(
        "gz.clinica.consentimento", "paciente_id",
        string="Termos de consentimento", help="Termos de consentimento do paciente.")
    gz_consentimento_count = fields.Integer(
        compute="_compute_gz_clinica_docs", help="Quantidade de termos.")
    gz_consentimento_valido = fields.Boolean(
        "Tem consentimento válido", compute="_compute_gz_clinica_docs",
        help="Assinado e dentro da validade. É a pergunta que se faz "
             "antes do procedimento.")
    gz_autorizacao_ids = fields.One2many(
        "gz.clinica.pre.autorizacao", "paciente_id",
        string="Autorizações de convênio", help="Pedidos de autorização ao convênio.")
    gz_autorizacao_pendente_count = fields.Integer(
        compute="_compute_gz_clinica_docs",
        help="Solicitadas e ainda sem resposta do convênio.")

    @api.depends("gz_consentimento_ids.estado",
                 "gz_autorizacao_ids.estado")
    def _compute_gz_clinica_docs(self):
        for parceiro in self:
            termos = parceiro.gz_consentimento_ids
            parceiro.gz_consentimento_count = len(termos)
            parceiro.gz_consentimento_valido = bool(
                termos.filtered(lambda t: t.estado == "assinado"))
            parceiro.gz_autorizacao_pendente_count = len(
                parceiro.gz_autorizacao_ids.filtered(
                    lambda a: a.estado == "solicitado"))

    def action_gz_ver_consentimentos(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Termos de %s") % self.display_name,
            "res_model": "gz.clinica.consentimento",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.id)],
            "context": {"default_paciente_id": self.id},
        }

    def action_gz_ver_autorizacoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Autorizações de %s") % self.display_name,
            "res_model": "gz.clinica.pre.autorizacao",
            "view_mode": "list,form",
            "domain": [("paciente_id", "=", self.id)],
            "context": {"default_paciente_id": self.id},
        }


class GzClinicaConsultaDocs(models.Model):
    """Atalhos a partir da consulta.

    Durante o atendimento, o contexto já existe — paciente, convênio,
    profissional. Abrir o formulário com tudo preenchido é a diferença
    entre registrar e deixar para depois.
    """

    _inherit = "gz.clinica.consulta"

    gz_consentimento_ids = fields.One2many(
        "gz.clinica.consentimento", "consulta_id",
        string="Consentimentos", help="Termos ligados a este atendimento.")
    gz_autorizacao_ids = fields.One2many(
        "gz.clinica.pre.autorizacao", "consulta_id",
        string="Autorizações", help="Autorizações ligadas a este atendimento.")

    def action_gz_novo_consentimento(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Novo termo de consentimento"),
            "res_model": "gz.clinica.consentimento",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_paciente_id": self.paciente_id.id,
                "default_consulta_id": self.id,
            },
        }

    def action_gz_nova_autorizacao(self):
        self.ensure_one()
        if not self.convenio_id:
            raise UserError(_(
                "Esta consulta é particular — não há convênio a quem "
                "solicitar autorização.\n\nSe o procedimento for por "
                "convênio, informe-o na consulta primeiro."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Nova autorização"),
            "res_model": "gz.clinica.pre.autorizacao",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_paciente_id": self.paciente_id.id,
                "default_consulta_id": self.id,
                "default_convenio_id": self.convenio_id.id,
                "default_profissional_id": self.profissional_id.id,
            },
        }
