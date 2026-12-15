# -*- coding: utf-8 -*-
"""Campos fiscais na empresa para configuração do provedor de emissão."""
import logging
import re
import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .focus_nfe_client import FocusNFeClient

_logger = logging.getLogger(__name__)


def _only_digits(value):
    return re.sub(r"\D", "", value or "")


class ResCompany(models.Model):
    _inherit = "res.company"

    # ── Provedor fiscal ──
    # ------------------------------------------------------------------
    # Lançamento automático de notas recebidas
    # ------------------------------------------------------------------
    #
    # Nota fiscal exige rastreio, e rastreio é fatura. Mas gerar fatura
    # para TODAS as notas da base criaria centenas de rascunhos que
    # ninguém revisou — e rascunho não aparece em Contas a Pagar, não
    # entra no fluxo projetado, não cobra atenção. É lixo com aparência
    # de organização.
    #
    # A data de corte resolve duas coisas ao mesmo tempo: limita o
    # volume ao que a pessoa vai realmente conferir, e protege quem
    # assume o financeiro de herdar período que não é seu. Nota anterior
    # à data fica na lista, visível, sem virar documento contábil.
    gz_nfe_lancar_auto = fields.Boolean(
        string="Criar faturas em rascunho automaticamente",
        help="Quando ligado, um cron diário cria fatura em RASCUNHO "
             "para cada nota recebida a partir da data abaixo. A fatura "
             "não é postada — alguém confere e confirma.\n\n"
             "Com a fatura existindo, a conciliação bancária acha o "
             "TÍTULO em vez da parcela, e o operador só confirma.")
    gz_nfe_lancar_auto_desde = fields.Date(
        string="Lançar notas recebidas a partir de",
        help="Notas emitidas antes desta data NÃO viram fatura "
             "automaticamente. Ficam na lista de Notas de Entrada para "
             "lançamento manual, se alguém quiser.\n\n"
             "Serve para quem assume o financeiro e não quer trazer "
             "período anterior.")

    @api.constrains("gz_nfe_lancar_auto", "gz_nfe_lancar_auto_desde")
    def _check_gz_nfe_lancar_auto(self):
        """Ligado sem data lançaria a base inteira."""
        for c in self:
            if c.gz_nfe_lancar_auto and not c.gz_nfe_lancar_auto_desde:
                raise ValidationError(_(
                    "Informe a data a partir da qual as notas devem "
                    "virar fatura.\n\n"
                    "Sem data, o cron lançaria TODAS as notas da base — "
                    "inclusive as de períodos que já foram fechados por "
                    "outra pessoa."))

    l10n_br_fiscal_api_token = fields.Char(
        string="Token API Focus NFe",
        help="Token de autenticação da API Focus NFe (sandbox ou produção).",
    )
    l10n_br_fiscal_environment = fields.Selection(
        [
            ("sandbox", "Homologação (Sandbox)"),
            ("production", "Produção"),
        ],
        string="Ambiente Fiscal",
        default="sandbox",
        required=True,
    )

    # ── Dados fiscais do prestador ──
    l10n_br_inscricao_municipal = fields.Char(
        string="Inscrição Municipal",
        help="Inscrição municipal do prestador de serviços.",
    )
    l10n_br_fiscal_send_inscricao_municipal = fields.Boolean(
        string="Enviar Inscrição Municipal na NFS-e",
        default=True,
        help="Alguns municípios (aderentes ao Sistema Nacional de NFS-e) "
             "rejeitam a nota se a Inscrição Municipal do prestador for "
             "enviada, quando ela não está cadastrada no CNC do "
             "ambiente nacional. Se sua prefeitura devolver o erro 'IM "
             "do prestador não deve ser informado', desmarque esta opção.",
    )
    l10n_br_customize_other_info_tab = fields.Boolean(
        string='Personalizar aba "Outras Informações" no faturamento',
        default=True,
        help="Renomeia a aba para 'Fatura & Financeiro', esconde campos "
             "não usados (Incoterm, Localização do Incoterm, Posição "
             "Fiscal, Marketing) e mostra os dados da NFS-e emitida "
             "(número, URL, referência). Desmarque para manter a aba "
             "no layout padrão do Odoo.",
    )
    l10n_br_cnae_default = fields.Char(
        string="CNAE Padrão",
        help="Código CNAE principal da empresa (7 dígitos).",
    )
    l10n_br_tax_regime = fields.Selection(
        [
            ("simples", "Simples Nacional"),
            ("presumido", "Lucro Presumido"),
            ("real", "Lucro Real"),
            ("mei", "MEI"),
        ],
        string="Regime Tributário",
        default="simples",
    )
    l10n_br_city_ibge_code = fields.Char(
        string="Código IBGE Município",
        help="Código IBGE de 7 dígitos do município do prestador.",
    )
    l10n_br_focus_webhook_token = fields.Char(
        string="Token do gatilho Focus", copy=False, groups="base.group_system",
        help="Autentica as notificações que a Focus envia. A rota é "
             "pública por necessidade — quem chama é a Focus, não um "
             "usuário logado —, então o token na URL é o que impede que "
             "qualquer um marque notas como autorizadas.",
    )

    l10n_br_focus_gatilho_id = fields.Char(
        string="Aviso da Focus", copy=False, readonly=True,
        groups="base.group_system",
        help="Identificador do gatilho cadastrado na Focus. Vazio: a Focus "
             "não avisa o Odoo, e a autorização da nota só chega pela "
             "consulta periódica, com atraso. Use \"Registrar aviso na "
             "Focus\".")

    # Rota do recebedor (controllers/focus_webhook.py) e o evento da
    # NFS-e Nacional: o cliente é sempre montado com nacional=True.
    _GZ_ROTA_GATILHO = "/gz/focus/webhook/"
    _GZ_EVENTO_GATILHO = "nfsen"

    def action_gz_registrar_gatilho_focus(self):
        """Cadastra na Focus o aviso de autorização desta empresa.

        26/09/2026. O módulo tinha o RECEBEDOR e um gerador de token, mas
        não cadastrava o endereço na Focus — e o cadastro não existe no
        painel dela, só na API (/v2/hooks). Sem ele a Focus nunca avisava.

        Idempotente: se o mesmo endereço já está cadastrado, não duplica.
        Aviso NOSSO antigo (outro token) para o mesmo CNPJ é substituído
        — o novo é criado ANTES de apagar o antigo, para a empresa nunca
        ficar sem aviso. Gatilho de outro sistema nunca é tocado.
        """
        self.ensure_one()
        if not (self.env.su or self.env.user.has_group("base.group_system")):
            raise UserError(_("Só o administrador registra o aviso da Focus."))
        base = (self.env["ir.config_parameter"].sudo().get_param(
            "web.base.url") or "").rstrip("/")
        if not base.startswith("https://"):
            raise UserError(_(
                "O endereço público do Odoo está como \"%s\". A Focus só "
                "consegue avisar um endereço HTTPS acessível pela internet. "
                "Ajuste o parâmetro web.base.url e tente de novo.") % (
                    base or _("vazio")))
        cnpj = re.sub(r"\D", "", self.vat or "")
        if len(cnpj) != 14:
            raise UserError(_("A empresa %s não tem CNPJ válido cadastrado.")
                            % self.name)
        cliente = self._get_fiscal_api_client()
        if not self.sudo().l10n_br_focus_webhook_token:
            self.sudo().l10n_br_focus_webhook_token = secrets.token_urlsafe(32)
        url = "%s%s%s" % (base, self._GZ_ROTA_GATILHO,
                          self.sudo().l10n_br_focus_webhook_token)
        evento = self._GZ_EVENTO_GATILHO

        def do_cnpj(g):
            return re.sub(r"\D", "", str(g.get("cnpj") or "")) == cnpj

        existentes = cliente.listar_gatilhos()
        igual = [g for g in existentes if g.get("url") == url
                 and g.get("event") == evento and do_cnpj(g)]
        if igual:
            gatilho_id = igual[0].get("id")
            resultado = _("O aviso já estava registrado na Focus.")
        else:
            antigos = [g for g in existentes
                       if self._GZ_ROTA_GATILHO in (g.get("url") or "")
                       and g.get("event") == evento and do_cnpj(g)]
            criado = cliente.criar_gatilho(cnpj, evento, url)
            gatilho_id = criado.get("id") if isinstance(criado, dict) else None
            for antigo in antigos:
                try:
                    cliente.excluir_gatilho(antigo.get("id"))
                except UserError:
                    _logger.warning(
                        "Focus: gatilho antigo %s não pôde ser excluído.",
                        antigo.get("id"))
            resultado = _("Aviso registrado na Focus.")
            if antigos:
                resultado += " " + _("Substituiu %s aviso(s) antigo(s).") % len(
                    antigos)
        self.sudo().l10n_br_focus_gatilho_id = str(gatilho_id or "registrado")
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Aviso da Focus — %s") % self.name,
                "message": resultado,
                "type": "success",
                "sticky": False,
            },
        }

    def action_gz_gerar_token_webhook(self):
        """Gera o token e devolve a URL a cadastrar na Focus.

        `secrets.token_urlsafe(32)`: 256 bits, seguro para URL. Derivar
        de id ou CNPJ seria adivinhável, e a rota é pública.
        """
        self.ensure_one()
        self.sudo().l10n_br_focus_webhook_token = secrets.token_urlsafe(32)
        # Token novo = endereço novo: o aviso registrado deixa de valer.
        self.sudo().l10n_br_focus_gatilho_id = False
        base = self.env["ir.config_parameter"].sudo().get_param(
            "web.base.url", "")
        url = "%s/gz/focus/webhook/%s" % (
            base.rstrip("/"), self.l10n_br_focus_webhook_token)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Token gerado"),
                "message": url,
                "type": "success",
                "sticky": True,
            },
        }

    l10n_br_motivo_ausencia_nif = fields.Selection(
        [("1", "1 — Não informado na legislação do país"),
         ("2", "2 — Dispensado do NIF"),
         ("3", "3 — Não exigido na operação")],
        string="Motivo de ausência de NIF (padrão)",
        default="3",
        help="Usado quando o tomador é estrangeiro e não tem NIF "
             "cadastrado. Só entra no payload em operação com o "
             "exterior — enviar em nota interna declararia ausência de "
             "algo que não se aplica.",
    )

    l10n_br_dps_serie = fields.Integer(
        string="Série da DPS",
        default=2,
        help="Série sob a qual esta empresa emite a DPS. O número da "
             "NFS-e NÃO é escolhido aqui — quem o atribui é o Ambiente "
             "Nacional. O que se controla é a DPS, e é por isso que "
             "trocar de série é o procedimento de quem muda de sistema: "
             "o manual nacional proíbe reutilizar a combinação série + "
             "número já autorizada, e uma série nova devolve a "
             "numeração ao 1 sem colidir com o que o sistema anterior "
             "já gastou.\n\n"
             "Cada série tem contador próprio. Trocar a série aqui "
             "recomeça a numeração da DPS no 1 para esta empresa.")

    l10n_br_dps_proximo_numero = fields.Integer(
        string="Número da próxima DPS",
        compute="_compute_l10n_br_dps_proximo_numero",
        inverse="_inverse_l10n_br_dps_proximo_numero",
        help="O contador da série atual. Editar aqui mexe na sequência "
             "de verdade — é o campo que se usa ao migrar de sistema, "
             "para continuar de onde o anterior parou.\n\n"
             "Cuidado ao REDUZIR: o Ambiente Nacional não aceita série "
             "e número já autorizados, e a emissão passa a ser recusada "
             "até o contador voltar a passar do último usado.")

    def _gz_dps_sequence_code(self, serie=None):
        """Código da sequência de DPS desta empresa nesta série.

        Um por empresa E por série, porque é a combinação que o ADN
        trava. Fica aqui, e não no account.move, para que a tela de
        configuração e a emissão leiam o MESMO contador — duas fórmulas
        parecidas em arquivos diferentes divergem no primeiro ajuste.
        """
        self.ensure_one()
        cnpj = _only_digits(self.vat) or str(self.id)
        return "gz.fiscal.dps.%s.s%s" % (
            cnpj, serie or self.l10n_br_dps_serie or 1)

    def _gz_dps_sequence(self, serie=None, criar=False):
        """A sequência da série, criando-a apenas se pedido.

        O compute NÃO cria: abrir a tela de configuração não deveria
        semear registro no banco, e uma série digitada por engano
        deixaria sequência órfã para trás.
        """
        self.ensure_one()
        serie = serie or self.l10n_br_dps_serie or 1
        codigo = self._gz_dps_sequence_code(serie)
        Sequence = self.env["ir.sequence"].sudo()
        seq = Sequence.search([("code", "=", codigo),
                               ("company_id", "=", self.id)], limit=1)
        if seq or not criar:
            return seq
        return Sequence.create({
            "name": "DPS série %s — %s" % (serie, self.name),
            "code": codigo,
            "company_id": self.id,
            "prefix": "",
            "padding": 1,
            "number_next": 1,
            # no_gap: numeração fiscal não pode ter buraco, e o custo
            # (bloqueio de linha por emissão) é irrelevante no volume
            # de uma clínica.
            "implementation": "no_gap",
        })

    @api.depends("l10n_br_dps_serie", "vat")
    def _compute_l10n_br_dps_proximo_numero(self):
        for company in self:
            seq = company._gz_dps_sequence()
            company.l10n_br_dps_proximo_numero = (
                seq.number_next_actual if seq else 1)

    def _inverse_l10n_br_dps_proximo_numero(self):
        for company in self:
            valor = company.l10n_br_dps_proximo_numero or 1
            if valor < 1:
                raise UserError(_(
                    "O número da próxima DPS não pode ser menor que 1."))
            company._gz_dps_sequence(criar=True).sudo().write({
                "number_next_actual": valor})

    # Códigos da NFS-e NACIONAL (regEspTrib), conferidos na documentação de
    # campos da Focus em 02/10/2026. A lista anterior era a do padrão
    # municipal ABRASF: os MESMOS números com outro significado ("Cooperativa"
    # era o 4, que no nacional é "Notário ou Registrador"). A migração
    # 19.0.18.6.0 converte os valores antigos pelo significado.
    l10n_br_regime_especial = fields.Selection(
        [
            ("0", "Nenhum"),
            ("1", "Ato Cooperado (Cooperativa)"),
            ("2", "Estimativa"),
            ("3", "Microempresa Municipal"),
            ("4", "Notário ou Registrador"),
            ("5", "Profissional Autônomo"),
            ("6", "Sociedade de Profissionais"),
            ("9", "Outros"),
        ],
        string="Regime Especial Tributação", default="0",
        help="regEspTrib da NFS-e Nacional — OBRIGATÓRIO na DPS. Empresa sem regime "
             "especial: 0 — Nenhum.",
    )

    def _get_fiscal_api_client(self):
        """Cliente da Focus configurado para esta empresa.

        Houve uma versão com dois provedores — Focus e Qive —, removida
        por decisão comercial: manter as duas assinaturas não se justifica,
        e a Focus faz o que o Qive faz MAIS a emissão, que o Qive não faz.

        O ``_get_emissao_client`` foi mantido como alias, porque o botão de
        teste da tela passou a usá-lo e separar emissão de recepção
        continua sendo uma distinção correta.
        """
        self.ensure_one()
        return FocusNFeClient(
            api_token=self.l10n_br_fiscal_api_token,
            environment=self.l10n_br_fiscal_environment,
            nacional=True,
        )

    def _get_emissao_client(self):
        """Cliente de emissão. Hoje idêntico ao de recepção.

        Mantido separado de propósito: emissão e recepção são decisões
        independentes, e já houve uma versão em que a recepção podia usar
        outro provedor. Se isso voltar, o ponto de divergência já existe.
        """
        self.ensure_one()
        return self._get_fiscal_api_client()

    def _get_fiscal_prestador_data(self):
        """Retorna dict do prestador para a API Focus NFe."""
        self.ensure_one()
        data = {
            "cnpj": _only_digits(self.vat),
        }
        # Alguns municípios (aderentes ao Sistema Nacional de NFS-e)
        # rejeitam a nota se a IM for enviada sem estar cadastrada no
        # CNC do ambiente nacional. Toggle configurável por empresa.
        if self.l10n_br_fiscal_send_inscricao_municipal:
            data["inscricao_municipal"] = self.l10n_br_inscricao_municipal or ""
        if self.l10n_br_city_ibge_code:
            data["codigo_municipio"] = self.l10n_br_city_ibge_code
        return data

    # ------------------------------------------------------------------
    # Toggle: personalização da aba "Outras Informações"
    # ------------------------------------------------------------------

    _OTHER_INFO_VIEW_XMLIDS = [
        "gz_emissao_notas_focus.view_move_form_inherit_fiscal_br_other_info",
        "gz_emissao_notas_focus.view_move_form_inherit_fiscal_br_hide_marketing",
    ]

    def write(self, vals):
        res = super().write(vals)
        if "l10n_br_customize_other_info_tab" in vals:
            self._sync_other_info_tab_views()
        return res

    def _sync_other_info_tab_views(self):
        """Ativa/desativa as views que personalizam a aba 'Outras
        Informações' conforme o toggle da empresa atual.

        Nota: views do Odoo não são segmentadas por empresa, então
        este toggle é efetivamente global — reflete a configuração
        salva por último (normalmente relevante só em ambientes de
        empresa única, como é o caso típico deste módulo).
        """
        active = bool(self.env.company.l10n_br_customize_other_info_tab)
        for xmlid in self._OTHER_INFO_VIEW_XMLIDS:
            view = self.env.ref(xmlid, raise_if_not_found=False)
            if view:
                view.sudo().write({"active": active})

    # ------------------------------------------------------------------
    # Diagnóstico da configuração
    # ------------------------------------------------------------------
    l10n_br_regime_apuracao_sn = fields.Selection(
        selection=[
            ("1", "Tributos federais e ISSQN pelo Simples Nacional"),
            ("2", "Federais pelo SN, ISSQN por fora"),
            ("3", "Federais e ISSQN por fora do SN"),
        ],
        string="Regime de apuração (Simples Nacional)",
        default="1",
        help="Obrigatório para optantes ME/EPP na NFS-e nacional. O caso "
             "usual é o primeiro: tudo recolhido no DAS. Os demais valem "
             "para empresas com ISSQN apurado fora do Simples.",
    )

    l10n_br_fiscal_configurado = fields.Boolean(
        string="Focus NFe configurada",
        compute="_compute_l10n_br_fiscal_configurado",
        help="Indica se esta empresa tem token e CNPJ preenchidos. Útil na "
             "lista de empresas para ver de relance quais filiais ainda "
             "faltam configurar.",
    )

    @api.depends("l10n_br_fiscal_api_token", "vat")
    def _compute_l10n_br_fiscal_configurado(self):
        for company in self:
            company.l10n_br_fiscal_configurado = bool(
                company.l10n_br_fiscal_api_token and company.vat
            )

    def action_testar_conexao_focus(self):
        """Verifica se o token e o ambiente desta empresa funcionam.

        Usa a consulta de NF-e recebidas do próprio CNPJ: é somente leitura,
        não altera nada e exercita exatamente o caminho que o módulo usa.

        A escolha do endpoint importa. O /empresas parecia natural, mas é
        administrativo — um token de empresa recebe 401 nele, o que daria
        falso negativo mesmo com a credencial correta. Já /nfes_recebidas
        distingue bem os casos: 401 é token inválido; 400 com "CNPJ não
        autorizado" é token certo e CNPJ não habilitado.
        """
        self.ensure_one()
        if not self.l10n_br_fiscal_api_token:
            raise UserError(_(
                "A empresa %s não tem token da Focus configurado."
            ) % self.name)

        cnpj = _only_digits(self.vat)
        if not cnpj:
            raise UserError(_(
                "A empresa %s não tem CNPJ preenchido. Sem ele não é possível "
                "consultar nem emitir."
            ) % self.name)

        # _get_emissao_client, e não _get_fiscal_api_client.
        #
        # Hoje devolvem o mesmo cliente, mas a distinção é intencional:
        # este botão testa a EMISSÃO. Numa versão anterior a recepção podia
        # usar outro provedor, e a chamada errada quebrava.
        cliente = self._get_emissao_client()
        ambiente = dict(
            self._fields["l10n_br_fiscal_environment"]._description_selection(self.env)
        ).get(self.l10n_br_fiscal_environment, self.l10n_br_fiscal_environment)

        try:
            _lista, total, _versao = cliente.listar_nfes_recebidas(cnpj)
        except UserError as exc:
            texto = str(exc)
            if "401" in texto or "Access denied" in texto:
                dica = _(
                    "O token foi recusado. Confira se ele corresponde ao "
                    "ambiente selecionado — token de produção não funciona "
                    "em homologação, e vice-versa."
                )
            elif "não autorizado" in texto or "nao autorizado" in texto:
                dica = _(
                    "O token é válido, mas o CNPJ %s não está habilitado "
                    "nesta conta da Focus. Cadastre-o no painel deles."
                ) % cnpj
            else:
                dica = _("Verifique a configuração e tente novamente.")
            raise UserError(_(
                "Falha ao conectar com a Focus NFe.\n\n"
                "Empresa: %(empresa)s\n"
                "CNPJ: %(cnpj)s\n"
                "Ambiente: %(ambiente)s\n"
                "Erro: %(erro)s\n\n"
                "%(dica)s"
            ) % {"empresa": self.name, "cnpj": cnpj, "ambiente": ambiente,
                 "erro": texto, "dica": dica}) from exc

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Teste de conexão — %s") % self.name,
                "message": _(
                    "Conexão estabelecida. Ambiente: %(ambiente)s. "
                    "CNPJ %(cnpj)s habilitado. "
                    "%(total)s nota(s) recebida(s) disponível(is) na Receita."
                ) % {"ambiente": ambiente, "cnpj": cnpj, "total": total},
                "type": "success",
                "sticky": False,
            },
        }
