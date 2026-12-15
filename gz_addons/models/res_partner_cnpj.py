# -*- coding: utf-8 -*-
"""Consulta de CNPJ no cadastro do parceiro.

Três decisões de comportamento
------------------------------
**Nunca sobrescreve dado preenchido.** A consulta completa campos vazios e
devolve as divergências para o operador decidir — o mesmo padrão que o
wizard de importação de XML já usa. Cadastro corrigido à mão não pode ser
desfeito por uma API: quem digitou tinha um motivo, e a Receita nem sempre
está mais certa que a nota fiscal na mão do operador.

**Falha nunca bloqueia o cadastro.** Se o serviço não responde, o operador
digita como digita hoje. Automação que impede trabalho quando cai é pior
que automação que não existe — especialmente no balcão, com o cliente de
pé esperando.

**Situação cadastral vale mais que o endereço.** Endereço errado gera
rejeição na prefeitura, que é chato e reversível. Fornecedor com inscrição
suspensa ou baixada é crédito fiscal que pode ser glosado — e é por isso
que o campo entra na detecção de anomalia, não só na ficha.
"""
import logging

from odoo import _, api, fields, models
from markupsafe import Markup
from odoo.exceptions import UserError

from .gz_cnpj_api import (
    SITUACOES_DE_RISCO,
    CnpjIndisponivel,
    consultar,
    digitos,
    normalizar,
)

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    gz_nome_fantasia = fields.Char(
        string="Nome fantasia",
        help="Preenchido pela consulta ao CNPJ quando difere da razão "
             "social. Quando a Receita repete o mesmo texto nos dois "
             "campos, este fica vazio — repetir não informa nada.")

    gz_cnpj_situacao = fields.Selection([
        ("ativa", "Ativa"),
        ("suspensa", "Suspensa"),
        ("inapta", "Inapta"),
        ("baixada", "Baixada"),
        ("nula", "Nula"),
        ("desconhecida", "Não consultada"),
    ], string="Situação cadastral", readonly=True, tracking=True,
        help="Situação na Receita Federal na data da última consulta. "
             "Emitir nota contra CNPJ sem inscrição ativa pode ser "
             "recusado, e crédito de fornecedor nessa situação pode ser "
             "glosado.")
    gz_cnpj_situacao_data = fields.Date(
        string="Situação desde", readonly=True)
    gz_cnpj_situacao_motivo = fields.Char(
        string="Motivo da situação", readonly=True)
    gz_cnpj_consultado_em = fields.Datetime(
        string="Consultado em", readonly=True,
        help="A situação cadastral muda com o tempo. Consulta antiga é "
             "informação histórica, não estado atual.")

    gz_cnae = fields.Char(string="CNAE principal", readonly=True)
    gz_cnae_descricao = fields.Char(string="Atividade", readonly=True)
    gz_natureza_juridica = fields.Char(
        string="Natureza jurídica", readonly=True)
    gz_porte = fields.Char(string="Porte", readonly=True)
    gz_regime_tributario = fields.Char(
        string="Regime tributário", readonly=True,
        help="Forma de tributação do ano mais recente informado pela "
             "Receita. Importa para o tratamento de retenção na fonte.")
    gz_matriz_filial = fields.Char(string="Matriz/Filial", readonly=True)
    gz_cnae_secundarios = fields.Text(
        string="Atividades secundárias", readonly=True,
        help="O que a empresa também está autorizada a fazer. Explica nota "
             "de fornecedor que foge da atividade principal — antes de "
             "virar suspeita de erro.")
    gz_capital_social = fields.Monetary(
        string="Capital social", readonly=True,
        currency_field="gz_capital_currency_id")
    gz_capital_currency_id = fields.Many2one(
        "res.currency", compute="_compute_gz_capital_currency",
        help="Sempre BRL: a Receita informa capital social em reais.")

    def _compute_gz_capital_currency(self):
        brl = self.env.ref("base.BRL", raise_if_not_found=False)
        for parceiro in self:
            parceiro.gz_capital_currency_id = brl or parceiro.env.company.currency_id

    gz_cnpj_risco = fields.Boolean(
        string="CNPJ em situação de risco", compute="_compute_gz_cnpj_risco",
        store=True)

    @api.depends("gz_cnpj_situacao")
    def _compute_gz_cnpj_risco(self):
        for parceiro in self:
            parceiro.gz_cnpj_risco = (
                parceiro.gz_cnpj_situacao in SITUACOES_DE_RISCO)

    # ------------------------------------------------------------------
    # Consulta
    # ------------------------------------------------------------------
    def action_gz_consultar_cnpj(self):
        """Botão da ficha: abre a confirmação, não grava nada ainda.

        Antes gravava direto e registrava as divergências no chatter. O
        wizard veio do estudo do l10n_br_crm_cnpj_search da OCA, e a
        diferença aparece no caso ruim: com endereço desatualizado na
        Receita — e acontece —, o cadastro já teria sido alterado e alguém
        precisaria descobrir e desfazer.

        ``gz_consultar_cnpj`` continua existindo para o caminho
        programático, onde não há ninguém para confirmar.
        """
        self.ensure_one()
        return self.env["gz.cnpj.confirmacao"].gz_abrir(self)

    def gz_consultar_cnpj(self, sobrescrever=False):
        """Consulta a Receita e completa o cadastro.

        :param sobrescrever: quando True, substitui também o que já estava
            preenchido. Falso por padrão — ver docstring do módulo.
        :returns: dicionário com ``preenchidos``, ``divergencias``,
            ``avisos`` e ``mensagem``.
        """
        self.ensure_one()
        documento = digitos(self.vat)
        if len(documento) != 14:
            raise UserError(_(
                "Informe um CNPJ válido no campo de identificação fiscal "
                "antes de consultar.\n\n"
                "A consulta só existe para pessoa jurídica: CPF não tem "
                "base pública de consulta com estes dados."))

        try:
            dados = normalizar(consultar(documento))
        except CnpjIndisponivel as exc:
            # Não levanta: o cadastro continua editável à mão. Automação
            # que impede trabalho quando cai é pior que não existir.
            _logger.info("GZ CNPJ: consulta de %s falhou — %s", documento, exc)
            raise UserError(_(
                "%s\n\nO cadastro continua editável normalmente — preencha "
                "à mão e siga."
            ) % exc)

        vals, preenchidos, divergencias = {}, [], []

        # ---- Cadastro ---------------------------------------------------
        for campo, valor in dados["cadastro"].items():
            if not valor or campo not in self._fields:
                continue
            atual = self[campo]
            if not atual or sobrescrever:
                vals[campo] = valor
                preenchidos.append(self._fields[campo].string or campo)
            elif isinstance(atual, str) and atual.strip() != str(valor).strip():
                divergencias.append("%s: cadastro tem '%s', Receita informa "
                                    "'%s'" % (self._fields[campo].string,
                                              atual, valor))

        # ---- Número e bairro, quando os campos existirem ---------------
        # street_number e l10n_br_district vêm de base_address_extended e
        # do l10n_br. Podem não existir; nesse caso o número já foi para
        # street pelo endereço completo da Receita.
        if dados["numero"] and "street_number" in self._fields:
            if not self.street_number or sobrescrever:
                vals["street_number"] = dados["numero"]
                preenchidos.append(_("Número"))
        # gz_bairro é do gz_emissao_notas_focus, opcional daqui — o
        # guard `in self._fields` fica. O nome anterior (l10n_br_district)
        # nunca existiu nesta base: a Receita mandava o bairro e ele
        # era descartado em todo cadastro por CNPJ.
        if dados["bairro"] and "gz_bairro" in self._fields:
            if not self.gz_bairro or sobrescrever:
                vals["gz_bairro"] = dados["bairro"]
                preenchidos.append(_("Bairro"))

        # ---- Estado e cidade -------------------------------------------
        # Resolvidos pelo CEP, que é a fonte que a base já usa e que traz
        # o city_id do l10n_br. A UF da Receita entra só como conferência.
        if dados["cadastro"].get("zip"):
            endereco = self._gz_lookup_cep(dados["cadastro"]["zip"])
            for campo in ("state_id", "country_id", "city_id"):
                if endereco.get(campo) and campo in self._fields:
                    if not self[campo] or sobrescrever:
                        vals[campo] = endereco[campo]

        # ---- Fiscal: sempre atualizado ---------------------------------
        # Situação cadastral e CNAE não são "dado do cadastro" que alguém
        # digitou — são o estado na Receita naquele instante. Preservar o
        # valor antigo aqui seria preservar informação vencida.
        vals.update(dados["fiscal"])
        vals["gz_cnpj_consultado_em"] = fields.Datetime.now()

        self.write(vals)
        self._gz_registrar_consulta(dados, preenchidos, divergencias)

        partes = []
        if preenchidos:
            partes.append(_("Preenchidos: %s.") % ", ".join(preenchidos))
        else:
            partes.append(_("Nenhum campo estava vazio."))
        if divergencias:
            partes.append(_("%s divergência(s) — o cadastro NÃO foi "
                            "alterado nesses campos.") % len(divergencias))
        if dados["avisos"]:
            partes.append(dados["avisos"][0])

        return {
            "sucesso": True,
            "situacao": dados["situacao"],
            "preenchidos": preenchidos,
            "divergencias": divergencias,
            "avisos": dados["avisos"],
            "mensagem": " ".join(partes),
        }

    def _gz_registrar_consulta_wizard(self, wizard):
        """Histórico do que foi aplicado e do que foi recusado.

        Recusa é informação: quando alguém decide manter o endereço do
        cadastro contra o da Receita, isso precisa ficar registrado — é a
        resposta para "por que este dado está diferente?" seis meses
        depois.
        """
        self.ensure_one()
        aplicados = wizard.linha_ids.filtered("aplicar")
        recusados = wizard.linha_ids.filtered(
            lambda l: l.diverge and not l.aplicar)

        # Cada item da lista é Markup, e o join também: assim o <b> do
        # template sobrevive e os valores vindos da Receita são escapados.
        # Com str puro o chatter mostrava as tags literais.
        linhas = [Markup(_("<b>Consulta ao CNPJ</b> — situação: %s"))
                  % (wizard.situacao or "—")]
        if aplicados:
            linhas.append(Markup(_("Campos atualizados:")))
            linhas += [Markup("• %s: %s") % (l.rotulo, l.valor_receita)
                       for l in aplicados]
        if recusados:
            linhas.append(Markup(_("<b>Divergências mantidas como estavam:</b>")))
            linhas += [Markup(_("• %s: cadastro tem '%s', Receita informa '%s'"))
                       % (l.rotulo, l.valor_atual, l.valor_receita)
                       for l in recusados]
        if wizard.aviso:
            linhas.append(Markup(_("<b>Atenção:</b>")))
            linhas.append(wizard.aviso)
        self.message_post(body=Markup("<br/>").join(linhas))

    def _gz_registrar_consulta(self, dados, preenchidos, divergencias):
        """Deixa no histórico o que a Receita informou.

        Sem isto, ninguém consegue responder depois "de onde veio este
        endereço?" — e numa divergência com o cliente essa é a pergunta.
        """
        self.ensure_one()
        linhas = [
            Markup(_("<b>Consulta ao CNPJ</b> — situação: %s")) % (
                dados["situacao_rotulo"] or "—"),
        ]
        if dados["fiscal"].get("gz_cnae"):
            linhas.append(Markup(_("CNAE %(cnae)s — %(desc)s")) % {
                "cnae": dados["fiscal"]["gz_cnae"],
                "desc": dados["fiscal"]["gz_cnae_descricao"]})
        if preenchidos:
            linhas.append(Markup(_("Campos preenchidos: %s"))
                          % ", ".join(preenchidos))
        if divergencias:
            linhas.append(Markup(_("<b>Divergências (não alteradas):</b>")))
            linhas += [Markup("• %s") % d for d in divergencias]
        if dados["avisos"]:
            linhas.append(Markup(_("<b>Atenção:</b>")))
            linhas += [Markup("• %s") % a for a in dados["avisos"]]
        self.message_post(body=Markup("<br/>").join(linhas))

    # ------------------------------------------------------------------
    # Criação a partir do CNPJ
    # ------------------------------------------------------------------
    @api.model
    def gz_criar_por_cnpj(self, cnpj, company=None):
        """Cria o parceiro já preenchido, ou devolve o existente.

        É o caminho que o balcão precisa: hoje, cliente novo obriga o
        operador a cadastrar no meio do atendimento.
        """
        documento = digitos(cnpj)
        self.env.cr.execute(
            """
            SELECT id FROM res_partner
             WHERE vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY id LIMIT 1
            """, (documento,))
        achado = self.env.cr.fetchone()
        if achado:
            return self.browse(achado[0])

        parceiro = self.create({"name": documento, "vat": documento,
                                "is_company": True})
        try:
            parceiro.gz_consultar_cnpj()
        except UserError:
            # Cadastro fica com o CNPJ e o nome provisório. Melhor um
            # parceiro incompleto que o operador completa do que nenhum
            # parceiro e o atendimento travado.
            _logger.info(
                "GZ CNPJ: parceiro %s criado sem consulta.", documento)
        return parceiro
