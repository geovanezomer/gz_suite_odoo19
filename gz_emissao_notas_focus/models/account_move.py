# -*- coding: utf-8 -*-
"""
Campos fiscais na fatura e métodos para construir payload da NFS-e.
"""
import json
import logging
import re

import psycopg2
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from odoo import SUPERUSER_ID, _, api, fields, models
from markupsafe import Markup
from odoo.exceptions import UserError
from odoo.tools import date_utils, formatLang

from odoo.addons.gz_base.hoje import hoje as gz_hoje

from .danfse import gerar_danfse_ou_none
from .reforma_calculo import arredondar, dec

_logger = logging.getLogger(__name__)


def _only_digits(value):
    return re.sub(r"\D", "", value or "")


def _fim_do_mes(data):
    """Último dia do mês de ``data`` (a competência é sempre o mês inteiro, decisão Q1)."""
    return date_utils.end_of(fields.Date.to_date(data), "month") if data else data


class AccountMove(models.Model):
    _inherit = "account.move"

    # ------------------------------------------------------------------
    # Estorno pelo wizard nativo — fonte única para focus e emissão rápida
    # ------------------------------------------------------------------
    def _gz_estornar_via_wizard(self, motivo, lancar=False):
        """Nota de crédito pelo `account.move.reversal`, que é o caminho
        que o botão "Estornar" da tela percorre.

        Por que o wizard e não `_reverse_moves` direto — decisão de
        06/09/2026, que fecha a divergência entre este módulo e o
        `gz_financeiro_br`:

        1. `_reverse_moves` IGNORA `invoice_date` do dicionário: o Odoo
           recalcula por dentro. A versão anterior passava a data e
           acreditava que ela valia.
        2. Esta base tem `_check_l10n_latam_documents`: fatura lançada
           em diário "usa documentos" precisa de tipo de documento. O
           wizard herda o tipo do original; o método cru não.
        3. O wizard grava `reversed_entry_id` de forma que a
           conciliação nativa enxerga o par. É o que o fechamento
           mensal lê.

        `lancar=True` posta o estorno e concilia com a fatura — é o
        caso da emissão rápida, em que o atendimento foi desfeito e
        não há o que revisar. `lancar=False` deixa em rascunho para
        quem cancelou a NFS-e revisar antes.

        Devolve o estorno (recordset de um).
        """
        self.ensure_one()
        Reversal = self.env["account.move.reversal"]
        # O dia da UNIDADE (RT27 E7): `context_today` dava o dia do usuário (UTC no cron). A
        # data do estorno de nota de 2027 espera o contador (Q6); os valores espelham a origem.
        # Regra 2027 (grupo B, §13): a competência da origem enquanto a apuração estiver aberta.
        hoje = self._gz_rt_data_estorno()
        valores = {"journal_id": self.journal_id.id}
        # Nomes variam entre versões — só preenche o que existe.
        if "date" in Reversal._fields:
            valores["date"] = hoje
        if "date_mode" in Reversal._fields:
            valores["date_mode"] = "custom"
        if "reason" in Reversal._fields:
            valores["reason"] = (motivo or "")[:200]

        wizard = Reversal.with_context(
            active_model="account.move", active_ids=self.ids,
        ).create(valores)
        resultado = wizard.reverse_moves()

        estorno = self.env["account.move"]
        if isinstance(resultado, dict) and resultado.get("res_id"):
            estorno = self.browse(resultado["res_id"])
        if not estorno:
            # O Odoo sempre grava o vínculo — último recurso confiável.
            estorno = self.search(
                [("reversed_entry_id", "=", self.id)],
                order="id desc", limit=1)
        if not estorno:
            raise UserError(_(
                "O wizard de estorno não devolveu a nota de crédito de "
                "%s. Estorne pela tela e avise o suporte.") % self.display_name)

        if lancar:
            estorno.action_post()
            # Concilia recebível da fatura com o do estorno.
            linhas = (self.line_ids | estorno.line_ids).filtered(
                lambda l: l.account_id.account_type
                in ("asset_receivable", "liability_payable")
                and not l.reconciled)
            if linhas:
                linhas.reconcile()
        return estorno

    # ── Campo achatado — necessário pois o avaliador de expressões do
    #    cliente (JS) não busca relações aninhadas automaticamente
    #    (ex: company_id.country_id.code falha nos invisible das views).
    #
    #    É compute com depends raso, não related="company_id.country_id.code":
    #    a cadeia profunda fazia o ORM exigir que res.company.country_id
    #    fosse pesquisável, para saber quais faturas recomputar se o código
    #    de um país mudasse. Como não é, o registry acusava em toda carga
    #    (13 avisos por upgrade). Mesmo padrão do fiscal_country_codes do
    #    account nativo, que depende só de company_id.
    #
    #    O que se abre mão: recomputo automático se alguém editar o código
    #    ISO de um país existente. Código de país não muda — e se mudar, um
    #    upgrade recalcula.
    l10n_br_company_country_code = fields.Char(
        string="País (Endereço) da Empresa",
        compute="_compute_l10n_br_company_country_code",
    )

    @api.depends("company_id")
    def _compute_l10n_br_company_country_code(self):
        for move in self:
            move.l10n_br_company_country_code = (
                move.company_id.country_id.code or "")

    # ── Status fiscal ──
    l10n_br_fiscal_state = fields.Selection(
        [
            ("not_sent", "Não enviada"),
            ("pending", "Pendente"),
            ("authorized", "Autorizada"),
            ("cancelled", "Cancelada"),
            ("error", "Erro"),
        ],
        string="Status Fiscal",
        default="not_sent",
        copy=False,
        tracking=True,
    )

    # ── Tipo do documento ──
    l10n_br_fiscal_doc_type = fields.Selection(
        [
            ("nfse", "NFS-e (Serviços)"),
            ("nfe", "NF-e (Produtos)"),
        ],
        string="Tipo Doc. Fiscal",
        compute="_compute_fiscal_doc_type",
        store=True,
    )

    # ── Dados retornados pelo provedor ──
    l10n_br_fiscal_number = fields.Char(
        "Número NFS-e", copy=False, readonly=True,
    )
    l10n_br_fiscal_sent_at = fields.Datetime(
        string="Enviada em",
        copy=False,
        readonly=True,
        help="Momento em que a emissão foi transmitida à Focus. Baliza o "
             "corte de idade do cron: pendente demais tempo vira erro em "
             "vez de ser consultada para sempre.",
    )
    l10n_br_fiscal_ref = fields.Char(
        "Referência Focus NFe", copy=False, readonly=True,
        help="Referência única enviada ao Focus NFe (ex: odoo-INV2025-00001).",
    )
    l10n_br_fiscal_verification_code = fields.Char(
        "Código Verificação", copy=False, readonly=True,
    )
    l10n_br_fiscal_url = fields.Char(
        "URL Espelho NFS-e", copy=False, readonly=True,
    )
    l10n_br_fiscal_pdf_id = fields.Many2one(
        "ir.attachment", "PDF Fiscal", copy=False, readonly=True,
    )
    l10n_br_fiscal_xml_id = fields.Many2one(
        "ir.attachment", "XML Fiscal", copy=False, readonly=True,
    )

    # ── Perfil fiscal (template) — padronização automática ──
    l10n_br_fiscal_profile_id = fields.Many2one(
        "l10n_br.fiscal.service.profile",
        string="Perfil Fiscal (Template)",
        compute="_compute_fiscal_profile_id",
        store=True,
        readonly=False,
        precompute=True,
        help="Preenchido automaticamente a partir do primeiro produto/serviço "
             "da fatura que tiver um Perfil Fiscal configurado. Pode ser "
             "trocado manualmente para aplicar outro template.",
    )

    # ── Dados do serviço (NFS-e) ──
    l10n_br_service_code = fields.Char(
        "Código Serviço LC 116",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
        help="Código do item da lista de serviços conforme LC 116/2003 "
             "(ex: 01.07, 17.09). Preenchido pelo Perfil Fiscal selecionado.",
    )
    l10n_br_city_tax_code = fields.Char(
        "Código Tributação Município",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
        help="Código tributário conforme tabela do município.",
    )
    l10n_br_cnae = fields.Char(
        "CNAE",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
        help="Código CNAE de 7 dígitos para esta operação. Se vazio, usa "
             "o CNAE padrão configurado na empresa.",
    )
    l10n_br_iss_retained = fields.Boolean(
        "ISS Retido pelo Tomador",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
    )
    gz_classificacao_tributaria_id = fields.Many2one(
        "gz.classificacao.tributaria",
        string="Classificação tributária (IBS/CBS)",
        help="cClassTrib. Em branco, usa a do perfil de serviço e, na "
             "falta dele, a padrão da empresa.",
    )

    l10n_br_service_description = fields.Text(
        "Discriminação dos Serviços",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
        help="Descrição detalhada dos serviços prestados. "
             "Se vazio, será gerada automaticamente a partir das linhas da fatura.",
    )
    l10n_br_natureza_operacao = fields.Selection(
        [
            ("1", "Tributação no município"),
            ("2", "Tributação fora do município"),
            ("3", "Isenção"),
            ("4", "Imune"),
            ("5", "Exigibilidade suspensa - decisão judicial"),
            ("6", "Exigibilidade suspensa - procedimento adm."),
        ],
        string="Natureza da Operação",
        compute="_compute_fiscal_profile_fields",
        store=True,
        readonly=False,
        precompute=True,
        default="1",
    )

    @api.depends("invoice_line_ids.product_id.type")
    def _compute_fiscal_doc_type(self):
        for move in self:
            if not move.is_invoice():
                move.l10n_br_fiscal_doc_type = False
                continue
            has_service = any(
                line.product_id.type == "service"
                for line in move.invoice_line_ids
                if line.product_id
            )
            move.l10n_br_fiscal_doc_type = "nfse" if has_service else "nfe"

    @api.depends("invoice_line_ids.product_id.l10n_br_fiscal_profile_id")
    def _compute_fiscal_profile_id(self):
        """Puxa o Perfil Fiscal do primeiro produto/serviço da fatura
        que tiver um template configurado."""
        for move in self:
            if not move.is_invoice(include_receipts=False):
                continue
            profile = False
            for line in move.invoice_line_ids.sorted("sequence"):
                if line.display_type != "product":
                    continue
                if line.product_id and line.product_id.l10n_br_fiscal_profile_id:
                    profile = line.product_id.l10n_br_fiscal_profile_id
                    break
            if profile:
                move.l10n_br_fiscal_profile_id = profile

    @api.depends("l10n_br_fiscal_profile_id")
    def _compute_fiscal_profile_fields(self):
        """Aplica os valores do Perfil Fiscal (template) selecionado
        aos campos individuais da fatura. O usuário ainda pode editar
        cada campo manualmente depois — só é recalculado se o perfil
        (ou os produtos da fatura) mudar."""
        for move in self:
            profile = move.l10n_br_fiscal_profile_id
            if not profile:
                continue
            move.l10n_br_service_code = profile.service_code
            move.l10n_br_city_tax_code = profile.city_tax_code
            move.l10n_br_cnae = profile.cnae
            move.l10n_br_natureza_operacao = profile.natureza_operacao
            move.l10n_br_iss_retained = profile.iss_retained_default
            if profile.description_template:
                move.l10n_br_service_description = profile.description_template

    # ------------------------------------------------------------------
    # Payload builder
    # ------------------------------------------------------------------

    def _get_fiscal_emission_timestamp(self):
        """Retorna o timestamp atual convertido corretamente para o
        fuso de Brasília (America/Sao_Paulo), no formato ISO 8601
        esperado pela Focus NFe.

        BUG CORRIGIDO: o Odoo guarda datetime em UTC internamente.
        Apenas colar o sufixo '-03:00' num horário UTC sem converter
        faz o timestamp representar um momento ~3h no futuro (já que
        UTC está à frente de Brasília), causando rejeição da
        prefeitura com erro 'data de emissão posterior ao
        processamento'. Aqui convertemos de verdade.
        """
        utc_now = fields.Datetime.now().replace(tzinfo=ZoneInfo("UTC"))
        br_now = utc_now.astimezone(ZoneInfo("America/Sao_Paulo"))
        return br_now.isoformat(timespec="seconds")

    l10n_br_dps_serie = fields.Integer(
        string="Série da DPS", readonly=True, copy=False,
        help="Congelada no momento da emissão. Reemitir a mesma fatura "
             "reusa série e número — trocá-los criaria uma segunda DPS "
             "para o mesmo serviço.")
    l10n_br_dps_numero = fields.Integer(
        string="Número da DPS", readonly=True, copy=False,
        help="Contador próprio por empresa e por série. Não confundir "
             "com o número da NFS-e, que é dado pelo Ambiente Nacional.")

    l10n_br_fiscal_ref_seq = fields.Char(
        string="Referência Focus", readonly=True, copy=False, index=True,
        help="Identificador enviado à Focus NFe. É gerado uma vez e "
             "preservado: reemitir com referência diferente criaria dois "
             "documentos na Focus para a mesma fatura.")

    def _get_fiscal_ref(self):
        """Referência única desta fatura para a API Focus NFe.

        NÃO deriva do nome da fatura. O Odoo numera faturas **por diário**,
        e cada empresa tem o seu — então ``INV-2026-0001`` pode existir em
        três filiais ao mesmo tempo. Se elas compartilham a conta Focus, a
        referência colide e a segunda emissão é recusada como duplicada ou
        sobrescreve a primeira.

        A sequência é por CNPJ e gerada por ``ir.sequence``, que garante
        unicidade no banco mesmo com duas emissões simultâneas — cenário
        real quando há várias filiais atendendo ao mesmo tempo.

        Uma vez atribuída, a referência é preservada: reemitir com outra
        criaria dois documentos na Focus para a mesma fatura.
        """
        self.ensure_one()
        if self.l10n_br_fiscal_ref_seq:
            return self.l10n_br_fiscal_ref_seq
        # Nova tentativa depois de um rollback (timeout da Focus): a ref
        # reservada na tentativa anterior está na reserva, fora da fatura.
        # Reusá-la é o que impede a 2ª NFS-e para o mesmo serviço (FIX-1).
        reservada = self._gz_reserva_atual()[0]
        if reservada:
            self.sudo().l10n_br_fiscal_ref_seq = reservada
            return reservada

        company = self.company_id
        cnpj = _only_digits(company.vat) or str(company.id)
        codigo = "gz.fiscal.ref.%s" % cnpj

        def _sequencia(env):
            Sequence = env["ir.sequence"].sudo()
            seq = Sequence.search([("code", "=", codigo),
                                   ("company_id", "=", company.id)], limit=1)
            if not seq:
                seq = Sequence.create({
                    "name": "Referência fiscal — %s" % company.name,
                    "code": codigo,
                    "company_id": company.id,
                    "prefix": "NFS%s-" % cnpj[-6:],
                    "padding": 6,
                    "number_next": 1,
                    "implementation": "no_gap",
                })
            return seq

        # Reserva gravada (e confirmada) ANTES de a Focus ser chamada; se
        # não der para gravar, a emissão é recusada aqui (ver
        # `_gz_persistir_ref`). O valor devolvido é o que ficou na reserva.
        ref = self._gz_persistir_ref(self._gz_reservar_numero(_sequencia))
        self.sudo().l10n_br_fiscal_ref_seq = ref

        # ── A REF PRECISA SOBREVIVER AO ROLLBACK ────────────────────
        #
        # **O cenário que isto evita.** A Focus RECEBE o pedido e a
        # resposta não volta (timeout). O `_request` levanta UserError,
        # o Odoo faz rollback da transação inteira, e a gravação acima é
        # desfeita. Como a sequência é `no_gap` — transacional por
        # desenho —, o número volta para a fila.
        #
        # A PRÓXIMA fatura pega o mesmo número. A Focus já o associou à
        # nota anterior: ou recusa por duplicidade, ou o cron de consulta
        # casa o status da fatura A com a fatura B. Nota fiscal de um
        # cliente no documento de outro.
        #
        # A reserva em cursor SEPARADO (tabela `gz_fiscal_reserva`, fora
        # da linha da fatura — FIX-1, 12/11/2026) persiste mesmo se a
        # transação principal morrer, e a retentativa desta mesma fatura
        # reusa a mesma ref — que é o que a deduplicação da Focus espera.
        # Até 6baf1a3 a cópia ia para a própria linha da fatura, que
        # `_gz_travar_fiscal` segura: o UPDATE esperava 3 s, desistia, e o
        # timeout apagava a ref. O NÚMERO sai da fila em
        # `_gz_reservar_numero`, também em cursor próprio.
        #
        # O custo é um "buraco" na sequência quando a emissão falha por
        # motivo legítimo (dado inválido, por exemplo). Aceitável: a ref
        # é controle interno nosso, não numeração fiscal — a numeração
        # oficial da NFS-e quem dá é a prefeitura.
        return re.sub(r"[^a-zA-Z0-9\-]", "", ref)

    def _get_dps_identificacao(self):
        """Série e número da DPS desta fatura.

        A NFS-e nacional distingue dois documentos que o leigo confunde:
        a DPS, que o contribuinte emite e numera, e a NFS-e, que o
        Ambiente Nacional devolve com numeração própria. Só a primeira é
        nossa.

        Numeração por empresa E por série, porque é a combinação que o
        ADN trava: autorizada uma vez, série + número não se reutiliza.
        Séries distintas têm contadores independentes, e é isso que
        permite recomeçar do 1 ao trocar de sistema.

        Uma vez atribuídos, ficam. Reemitir com número novo produziria
        duas DPS para o mesmo serviço.
        """
        self.ensure_one()
        if self.l10n_br_dps_numero:
            return self.l10n_br_dps_serie, self.l10n_br_dps_numero
        _ref, serie_reservada, numero_reservado = self._gz_reserva_atual()
        if numero_reservado:
            # Nova tentativa depois de rollback: a DPS da tentativa anterior.
            self.sudo().write({"l10n_br_dps_serie": serie_reservada,
                               "l10n_br_dps_numero": numero_reservado})
            return serie_reservada, numero_reservado

        company = self.company_id
        serie = company.l10n_br_dps_serie or 1

        # A sequência é definida em res_company, e é a MESMA que a tela
        # de configuração lê e grava. Montar o código aqui também
        # duplicaria a regra em dois arquivos, e bastaria alguém mudar
        # um deles para a tela passar a mostrar um contador que a
        # emissão não usa.
        numero = int(self._gz_reservar_numero(
            lambda env: company.with_env(env).sudo()._gz_dps_sequence(
                serie, criar=True)))

        # Mesmo motivo da ref: se a Focus receber e a resposta se
        # perder, o rollback apagaria a cópia na fatura e a retentativa
        # mandaria OUTRA DPS para o mesmo serviço. A reserva vem antes da
        # gravação na fatura e devolve o que ficou valendo.
        serie, numero = self._gz_persistir_dps(serie, numero)
        self.sudo().write({"l10n_br_dps_serie": serie,
                           "l10n_br_dps_numero": numero})
        return serie, numero

    def _gz_reservar_numero(self, obter_sequencia):
        """Consome o próximo número NUM CURSOR PRÓPRIO, com commit.

        **O furo que isto fecha (22/09/2026).** A versão anterior
        chamava `next_by_id()` na transação PRINCIPAL e só gravava a
        *cópia* da ref na fatura por cursor separado. Sequência `no_gap`
        incrementa `ir_sequence` por SQL na transação corrente — então,
        no timeout, o rollback devolvia o número à fila, embora a fatura
        A guardasse a ref. A fatura B recebia o MESMO número, a Focus
        respondia "ref já utilizada", o `gz_emitir_nota` ADOTAVA a
        emissão, e o cron gravava em B a NFS-e de A: número, PDF e XML
        do cliente A na fatura do cliente B, marcada autorizada — e B
        sem nota nenhuma. O comentário acima dizia que o número "sai da
        fila para sempre"; só a cópia saía.

        Aqui o número sai de verdade: consumido e commitado antes de a
        Focus ser chamada. O preço é um buraco na sequência quando a
        emissão falha — o mesmo preço que o comentário já aceitava, e
        aceitável porque ref é controle nosso, não numeração fiscal. Na
        DPS, número pulado não é problema para o ADN; número REPETIDO é.

        A sequência é buscada (ou criada) dentro do cursor novo porque
        uma criada na transação principal ainda não existe para ele.
        """
        self.ensure_one()
        with self.pool.cursor() as cr_novo:
            env_novo = self.env(cr=cr_novo, su=True)
            return obter_sequencia(env_novo).next_by_id()

    @staticmethod
    def _gz_lock_curto(cr):
        """Espera de trava limitada no cursor separado.

        O cursor separado só grava na tabela de reserva (nunca na linha da
        fatura, que `_gz_travar_fiscal` segura). A única espera possível é
        por outra emissão da MESMA fatura reservando ao mesmo tempo; o teto
        evita o worker preso até o `limit_time_real`.
        """
        cr.execute("SET LOCAL lock_timeout = '3s'")

    def _gz_reserva_atual(self):
        """(ref, serie, numero) já reservados para esta fatura, ou Nones."""
        self.ensure_one()
        return self.env["gz.fiscal.reserva"].sudo()._gz_ler(self.id)

    def _gz_recusar_sem_reserva(self, o_que):
        raise UserError(_(
            "Não foi possível reservar %(o_que)s desta nota agora, e nada foi "
            "enviado à prefeitura. Tente de novo em instantes.\n\n"
            "Enviar sem a reserva gravada é o que gera uma segunda nota para "
            "o mesmo serviço quando a resposta do provedor se perde."
        ) % {"o_que": o_que})

    def _gz_persistir_dps(self, serie, numero):
        """Grava série e número da DPS na reserva, fora da transação corrente.

        Devolve (serie, numero) que ficaram valendo: se outra tentativa desta
        fatura já reservou, vale a dela. Se não der para gravar, RECUSA a
        emissão antes do envio (FIX-1; decisão do dono no 20) — até 6baf1a3
        registrava e seguia.
        """
        self.ensure_one()
        try:
            with self.pool.cursor() as cr_novo:
                self._gz_lock_curto(cr_novo)
                cr_novo.execute(
                    """INSERT INTO gz_fiscal_reserva (move_id, dps_serie, dps_numero, criado_em)
                       VALUES (%s, %s, %s, now() AT TIME ZONE 'UTC')
                       ON CONFLICT (move_id) DO UPDATE SET
                         dps_serie = CASE WHEN COALESCE(gz_fiscal_reserva.dps_numero, 0) = 0
                                          THEN EXCLUDED.dps_serie
                                          ELSE gz_fiscal_reserva.dps_serie END,
                         dps_numero = COALESCE(NULLIF(gz_fiscal_reserva.dps_numero, 0),
                                               EXCLUDED.dps_numero)
                       RETURNING dps_serie, dps_numero""",
                    (self.id, serie, numero))
                return tuple(cr_novo.fetchone())
        except psycopg2.Error:
            _logger.warning(
                "FiscalEmission: a DPS %s/%s da fatura %s não foi reservada; "
                "emissão recusada.", serie, numero, self.id, exc_info=True)
            self._gz_recusar_sem_reserva(_("o número da DPS"))

    def _gz_soltar_ref(self, ref):
        """Desfaz a ref reservada (colisão, reemissão), na reserva e na fatura."""
        self.ensure_one()
        try:
            with self.pool.cursor() as cr_novo:
                self._gz_lock_curto(cr_novo)
                cr_novo.execute(
                    "UPDATE gz_fiscal_reserva SET ref = NULL "
                    "WHERE move_id = %s AND ref = %s",
                    (self.id, ref))
        except psycopg2.Error:
            _logger.warning(
                "FiscalEmission: falha ao soltar a ref %s da fatura %s",
                ref, self.id, exc_info=True)
        # Na transação corrente também: a ref que ficasse na fatura seria
        # "adotada" na próxima tentativa.
        if self.l10n_br_fiscal_ref_seq == ref:
            self.sudo().l10n_br_fiscal_ref_seq = False

    def _gz_persistir_ref(self, ref):
        """Grava a referência na reserva, fora da transação corrente.

        Cursor próprio, commit imediato, numa tabela que a transação
        principal não grava (sem trava, sem conflito de serialização).
        Devolve a ref que ficou valendo. Se não der para gravar, RECUSA a
        emissão antes de chamar a Focus (FIX-1; decisão do dono no 20).
        """
        self.ensure_one()
        try:
            with self.pool.cursor() as cr_novo:
                self._gz_lock_curto(cr_novo)
                cr_novo.execute(
                    """INSERT INTO gz_fiscal_reserva (move_id, ref, criado_em)
                       VALUES (%s, %s, now() AT TIME ZONE 'UTC')
                       ON CONFLICT (move_id) DO UPDATE
                         SET ref = COALESCE(gz_fiscal_reserva.ref, EXCLUDED.ref)
                       RETURNING ref""",
                    (self.id, ref))
                return cr_novo.fetchone()[0]
        except psycopg2.Error:
            _logger.warning(
                "FiscalEmission: a ref %s da fatura %s não foi reservada; "
                "emissão recusada.", ref, self.id, exc_info=True)
            self._gz_recusar_sem_reserva(_("a referência"))

    def _gz_ibge_do_parceiro(self, partner):
        """Código IBGE do município do tomador.

        Ordem de resolução, da mais confiável para a mais tolerante:

        1. ``city_id.ibge_code`` — cidade vinculada no cadastro;
        2. busca por nome + UF, ignorando acento e caixa;
        3. faixa de CEP, quando a localização as fornece — cobre cadastro
           sem cidade vinculada, que é comum em importação.

        Se nada resolver, levanta erro em vez de chutar. Enviar o código de
        outro município faz a administração rejeitar alegando que o CEP não
        pertence ao município informado — mensagem que não aponta a causa
        real e custa tempo para diagnosticar.
        """
        self.ensure_one()
        City = self.env["res.city"]

        cidade = getattr(partner, "city_id", False)
        if cidade and getattr(cidade, "ibge_code", False):
            return cidade.ibge_code

        if partner.city and partner.state_id:
            alvo = City._gz_normalizar(partner.city)
            candidatas = City.search([("state_id", "=", partner.state_id.id)])
            for c in candidatas:
                if c.ibge_code and City._gz_normalizar(c.name) == alvo:
                    return c.ibge_code

        cep = _only_digits(partner.zip)
        if cep and "l10n_br_zip_range_ids" in City._fields:
            for c in City.search([("ibge_code", "!=", False)]):
                for faixa in c.l10n_br_zip_range_ids:
                    inicio = _only_digits(faixa.start or "")
                    fim = _only_digits(faixa.end or "")
                    if inicio and fim and inicio <= cep <= fim:
                        return c.ibge_code

        raise UserError(_(
            "Não foi possível determinar o código IBGE do município de "
            "%(nome)s.\n\n"
            "Cidade cadastrada: %(cidade)s / %(uf)s\n"
            "CEP: %(cep)s\n\n"
            "Vincule a cidade no cadastro do parceiro (campo Município) ou "
            "confira se o código IBGE foi carregado em Configurações → "
            "Técnico → Cidades."
        ) % {
            "nome": partner.display_name,
            "cidade": partner.city or "(vazio)",
            "uf": partner.state_id.code or "(vazio)",
            "cep": partner.zip or "(vazio)",
        })

    # ------------------------------------------------------------------
    # Pré-validação de emissão
    # ------------------------------------------------------------------
    l10n_br_fiscal_pendencias = fields.Text(
        string="Pendências para emissão",
        compute="_compute_fiscal_pendencias",
        help="O que ainda falta para esta fatura poder emitir NFS-e. "
             "Vazio = pronta.",
    )

    l10n_br_fiscal_avisos = fields.Text(
        string="Avisos para emissão",
        compute="_compute_fiscal_pendencias",
        help="Avisos que NÃO impedem a emissão (ex.: fora do prazo de rotina). Vazio = nada.")

    #: Pendências que só fazem sentido na tela: a emissão por código já confere o estado e o
    #: tipo (`gz_emitir_nota`), e o payload de uma fatura em rascunho é montado nos testes.
    _GZ_PENDENCIAS_SO_NA_TELA = ("fatura.rascunho", "fatura.tipo", "fatura.sem_linha")

    def _gz_pendencias_emissao(self):
        """TODAS as pendências da emissão, de uma vez: ``[(codigo, mensagem)]`` — o DONO único
        (PLANO RT27 §2.12, ENG-06). A lista da tela (`_gz_validar_pre_emissao`) e a recusa do
        envio (`_gz_payload_validar`) leem daqui, com o mesmo texto. Antes eram quatro checagens
        em dobro, com textos diferentes, e o envio parava na primeira.

        Textos no padrão do UX §3: o que houve, por quê, como sair."""
        self.ensure_one()
        pendencias = []
        company = self.company_id
        partner = self.partner_id
        perfil = self.l10n_br_fiscal_profile_id

        if not company.vat:
            pendencias.append(("empresa.cnpj", _("CNPJ da empresa não configurado")))
        if not company.l10n_br_city_ibge_code:
            pendencias.append(("empresa.ibge", _(
                "Código IBGE do município da empresa não configurado")))
        if not partner.vat:
            pendencias.append(("cliente.documento", _(
                "Cliente '%s' sem CPF/CNPJ — obrigatório para a emissão fiscal")
                % partner.display_name))
        if not self.l10n_br_service_code:
            pendencias.append(("servico.codigo", _(
                "Código de serviço LC 116 não informado na fatura")))
        if self.state != "posted":
            pendencias.append(("fatura.rascunho", _("Fatura ainda não lançada")))
        if self.move_type != "out_invoice":
            pendencias.append(("fatura.tipo", _("Não é fatura de cliente")))

        produtos = self.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        if not produtos:
            pendencias.append(("fatura.sem_linha", _("Fatura sem linha de serviço")))

        # 4 — perfil arquivado (17.12 e 04.22 foram arquivados).
        if perfil and not perfil.active:
            pendencias.append(("perfil.arquivado", _(
                "O perfil fiscal \"%s\" foi arquivado e não pode mais emitir notas. Troque o "
                "perfil da fatura por um ativo ou peça ao dono para reativá-lo.") % perfil.name))
        # 5 — uma NFS-e, uma natureza de serviço.
        naturezas = produtos.product_id.l10n_br_fiscal_profile_id
        if len(naturezas) > 1:
            pendencias.append(("fatura.naturezas", _(
                "Esta fatura mistura serviços de naturezas diferentes (%s). Cada NFS-e leva uma "
                "só natureza. Separe em uma fatura por natureza. Nada foi emitido.")
                % ", ".join(naturezas.mapped("name"))))
        # 3 — competência em período bloqueado (só antes de lançar: depois, a data já é dela).
        if self.state == "draft":
            bloqueio = self._gz_bloqueio_competencia()
            if bloqueio:
                pendencias.append(("competencia.bloqueada", bloqueio))
        # 1 — IBS/CBS obrigatório e incompleto (perfil sem NBS, cIndOp ou cClassTrib).
        if produtos and self._gz_ibs_cbs_obrigatorio():
            faltam = self._gz_pendencias_ibs_cbs()
            if faltam:
                pendencias.append(("ibs_cbs.obrigatorio", self._gz_mensagem_ibs_cbs(faltam)))
        # Reforma 2027 (grupo B): Q2, regime mudado, vigência, modelo de descrição, embutido —
        # o dono é `_gz_rt_pendencias_nota` (account_move_reforma.py).
        pendencias.extend(self._gz_rt_pendencias_nota())
        # Retenção de PIS/COFINS pela data em que a nota é EMITIDA (RT27 fase 1, item D).
        pendencias.extend(self._gz_pendencia_retencao_extinta())
        pendencias.extend(("descricao", texto) for texto in self._gz_pendencias_descricao())
        return pendencias

    def _gz_validar_pre_emissao(self):
        """As mensagens de `_gz_pendencias_emissao`, para a tela e o MCP, sem levantar."""
        self.ensure_one()
        return [mensagem for _codigo, mensagem in self._gz_pendencias_emissao()]

    def _gz_rt_avisos(self):
        """Avisos que NÃO bloqueiam — o DONO (PLANO RT27 §2.12, UX-9). Hoje: nota tardia para a
        apuração assistida da CBS. Só existe quando a nota está na regra de 2027 e a empresa é do
        regime regular de IBS/CBS (`_gz_rt_cbs_na_fatura`, o dono desse critério): 2026 não tem
        CBS e o Simples não tem apuração assistida. O limite é o dia 15 do mês seguinte à
        competência; emitida depois disso (hoje da unidade), a nota não entrou na apuração
        assistida. O vencimento da CBS é do dono `_gz_rt_vencimento_cbs`. Sai na faixa amarela
        antes de emitir e no chatter depois."""
        self.ensure_one()
        if self.move_type != "out_invoice" or not self._gz_rt_cbs_na_fatura():
            return []
        competencia = self._gz_competencia()
        apuracao = (competencia + timedelta(days=1)).replace(day=15)
        if gz_hoje(self.env, self.company_id) <= apuracao:
            return []
        return [_(
            "Esta nota da competência %(comp)s não entrou na apuração assistida de %(apuracao)s. "
            "Inclua o ajuste na apuração antes de pagar a CBS (vence em %(venc)s). "
            "Nada foi bloqueado.") % {
            "comp": competencia.strftime("%m/%Y"), "apuracao": apuracao.strftime("%d/%m/%Y"),
            "venc": self._gz_rt_vencimento_cbs().strftime("%d/%m/%Y")}]

    @api.depends("company_id.vat", "company_id.l10n_br_city_ibge_code",
                 "partner_id.vat", "partner_id.name", "l10n_br_service_code", "state",
                 "move_type", "invoice_line_ids.display_type", "invoice_line_ids.price_unit",
                 "invoice_line_ids.product_id", "invoice_date", "taxable_supply_date",
                 "l10n_br_fiscal_profile_id", "l10n_br_fiscal_profile_id.active",
                 "l10n_br_service_description", "l10n_br_fiscal_state")
    def _compute_fiscal_pendencias(self):
        for move in self:
            if (move.move_type not in ("out_invoice", "out_refund")
                    or move.l10n_br_fiscal_state in (
                        "authorized", "cancelled")):
                move.l10n_br_fiscal_pendencias = False
                move.l10n_br_fiscal_avisos = False
                continue
            pendencias = move._gz_validar_pre_emissao()
            move.l10n_br_fiscal_pendencias = (
                "\n".join(f"• {pend}" for pend in pendencias)
                if pendencias else False)
            avisos = move._gz_rt_avisos()
            move.l10n_br_fiscal_avisos = "\n".join(avisos) if avisos else False

    def _prepare_nfse_payload(self):
        """Monta o dict de emissão da NFS-e (DPS) para a API Focus NFe
        no formato do Ambiente Nacional (endpoint /nfsen).

        O formato nacional usa campos "achatados" (flat), diferente do
        formato municipal antigo que usava objetos aninhados
        (prestador/tomador/servico).
        Referência: https://doc.focusnfe.com.br/reference/emitir_dps_nacional

        **Dividido em blocos** depois que chegou a 193 linhas com 21
        ramos condicionais. Cada bloco monta uma parte independente do
        DPS e é testável isoladamente — quando um teste falha, ele diz
        qual parte quebrou em vez de apontar o método inteiro.

        A ordem importa num ponto só: o regime é calculado antes do
        tomador porque ``codigo_opcao_simples_nacional`` entra no corpo
        principal, e os ajustes de regime especial dependem dele.
        """
        self.ensure_one()
        self._gz_payload_validar()

        payload = {
            "data_emissao": self._get_fiscal_emission_timestamp(),
            "data_competencia": self._gz_data_competencia_dps().isoformat(),
            "codigo_municipio_emissora": int(
                self.company_id.l10n_br_city_ibge_code),
            "cnpj_prestador": _only_digits(self.company_id.vat),
        }
        # Série e número da DPS. Sem estes dois campos a Focus numera
        # por conta dela, e o emitente perde o controle de uma
        # numeração que é obrigação sua perante o ADN.
        serie, numero = self._get_dps_identificacao()
        payload["serie_dps"] = serie
        payload["numero_dps"] = numero
        payload.update(self._gz_payload_regime())
        payload.update(self._gz_payload_tomador())
        payload.update(self._gz_payload_servico())
        payload.update(self._gz_bloco_tributos())
        bloco_ibs_cbs = self._gz_bloco_ibs_cbs()
        # Obrigatório e incompleto: já recusado em `_gz_payload_validar` (pendência
        # "ibs_cbs.obrigatorio" — a tolerância nacional não torna a nota regular).
        if (not self._gz_ibs_cbs_obrigatorio()
                and self._gz_pendencias_ibs_cbs(so_essenciais=True)):
            # Facultativo (o Simples em 2026): sem o ESSENCIAL — o cClassTrib
            # (a vigência deixou de ser, RT27 E3) — o bloco não sai. NBS e indicador só são
            # exigidos no obrigatório (a bateria de 02/10/2026 pegou a versão
            # que descartava o bloco do Simples por falta deles).
            bloco_ibs_cbs = {}
        payload.update(bloco_ibs_cbs)
        payload.update(self._gz_bloco_reforma(bool(bloco_ibs_cbs)))
        payload.update(self._gz_bloco_exterior())
        return payload

    # ── Uma tela de cada vez na fatura (02/10/2026) ──────────────────
    def _gz_travar_fiscal(self):
        """Trava a fatura ANTES de falar com a Focus (envio e cancelamento).

        O webhook da Focus confirmava o mesmo fato na mesma fatura, ao mesmo
        tempo: as duas gravações colidiam, o Odoo desfazia a da tela e
        REPETIA a requisição — e a repetição dizia "já autorizada" (ou "só
        notas autorizadas podem ser canceladas") sobre uma operação que
        tinha dado certo. Com a trava, o webhook vê a fatura em uso e não
        mexe nela (focus_webhook._gz_processar): quem está na tela aplica o
        resultado.
        """
        if self.ids:
            self.env.cr.execute(
                "SELECT id FROM account_move WHERE id IN %s FOR UPDATE", (tuple(self.ids),))

    def _gz_avisar_na_tela(self, titulo, mensagem, tipo="success"):
        """O balão de aviso do Odoo, para quem fez a ação. Só sai se a
        transação for gravada: a tentativa desfeita não avisa nada."""
        try:
            self.env.user._bus_send("simple_notification", {
                "title": titulo, "message": mensagem, "type": tipo, "sticky": False})
        except Exception:  # noqa: BLE001 — o aviso nunca derruba a operação
            _logger.warning("Aviso na tela não enviado: %s", mensagem, exc_info=True)

    # ── IBS/CBS: obrigatoriedade e completude (02/10/2026) ───────────
    #: Datas de obrigatoriedade (Ato Conjunto RFB/CGIBS nº 4/2026), como
    #: PARÂMETROS: o grupo do serviço pode antecipar ou adiar a data.
    PARAM_IBS_CBS_REGIME_NORMAL = "gz_fiscal.ibs_cbs_desde_regime_normal"
    PARAM_IBS_CBS_SIMPLES = "gz_fiscal.ibs_cbs_desde_simples"

    # ── Competência (RT27 E2, F1) ─────────────────────────────────────
    #
    # Guardada no campo do CORE `taxable_supply_date` (account_move.py:396 do 19.0: armazenado,
    # copy=False, precompute; o `_compute_date` já depende dele, :861), e não num campo novo: um
    # segundo campo obrigaria um write(date) no _post brigando com o core (ENG-01). Nos textos e
    # no MCP, "competência" = este campo. Sempre o ÚLTIMO dia do mês do serviço (decisão Q1).
    taxable_supply_date = fields.Date(
        string="Mês do serviço (competência)",
        help="O mês em que o serviço foi prestado; guardado como o último dia do mês. Padrão: o "
             "mês da data da fatura. Para um serviço de mês anterior (ex.: dezembro faturado em "
             "janeiro), informe aqui o mês do serviço: a nota vai com essa competência e o "
             "lançamento contábil cai no último dia daquele mês — por isso a fatura recebe o "
             "número do ano do serviço (FAT/2026/… para dezembro de 2026).")

    @api.depends("invoice_date", "move_type")
    def _compute_taxable_supply_date(self):
        """Padrão = mês da data da fatura (decisão Q5), só em fatura de cliente: a nota de
        crédito não tem competência própria (T13)."""
        super()._compute_taxable_supply_date()
        for move in self:
            if move.move_type == "out_invoice" and move.invoice_date:
                move.taxable_supply_date = _fim_do_mes(move.invoice_date)

    def _compute_show_taxable_supply_date(self):
        super()._compute_show_taxable_supply_date()
        for move in self:
            if move.move_type == "out_invoice" and move.l10n_br_company_country_code == "BR":
                move.show_taxable_supply_date = True

    @api.onchange("taxable_supply_date")
    def _onchange_gz_competencia(self):
        for move in self:
            if move.taxable_supply_date:
                move.taxable_supply_date = _fim_do_mes(move.taxable_supply_date)

    @api.model
    def _gz_normalizar_competencia_vals(self, vals):
        """O onchange não roda no MCP nem no código: a normalização vale também no create e no
        write (BUG-06). 10/02/2027 → 28/02/2027."""
        if vals.get("taxable_supply_date"):
            vals["taxable_supply_date"] = _fim_do_mes(vals["taxable_supply_date"])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gz_normalizar_competencia_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_normalizar_competencia_vals(vals)
        self._gz_recusar_se_nota_enviada(vals)
        res = super().write(vals)
        if vals.get("l10n_br_fiscal_state") == "cancelled":
            # NFS-e cancelada (tela, consulta, webhook): o complemento de CBS/IBS sai junto (E11).
            self._gz_rt_estornar_complemento()
        return res

    #: Campos da fatura que não mudam com a NFS-e em emissão ou autorizada (SEG-7): a nota já
    #: declarou a competência (dCompet). Na linha: o valor (`AccountMoveLineNfse`).
    _GZ_TRAVADOS_COM_NOTA = ("taxable_supply_date", "gz_rt_total_contratado")

    def _gz_recusar_se_nota_enviada(self, vals, campos=None):
        """Recusa mudar competência/valor de fatura com NFS-e pendente ou autorizada — vale
        para a tela, o código e o `update_record` do MCP (todos passam pelo write)."""
        campos = [c for c in (campos or self._GZ_TRAVADOS_COM_NOTA) if c in vals]
        if not campos:
            return
        enviadas = self.filtered(lambda m: m.l10n_br_fiscal_state in ("pending", "authorized"))
        if enviadas:
            raise UserError(_(
                "A NFS-e de %(f)s já foi enviada à prefeitura (em emissão ou autorizada): a "
                "competência e o valor do serviço não podem mais mudar (%(c)s). Para corrigir, "
                "cancele a NFS-e primeiro.") % {
                "f": ", ".join(enviadas.mapped(lambda m: m.name or str(m.id))),
                "c": ", ".join(campos)})

    def _gz_competencia(self):
        """A competência da nota — o DONO único (PLANO RT27 §3). Sempre o último dia do mês.

        O campo; sem ele, a data da fatura; sem ela, o "hoje" da unidade. A `date` de uma fatura
        em rascunho sem data é só o padrão de criação (no fuso do usuário, ou UTC no cron), por
        isso não entra para fatura; entra para lançamento que não é fatura."""
        self.ensure_one()
        data = self.taxable_supply_date or self.invoice_date
        if not data and not self.is_invoice(include_receipts=True):
            data = self.date
        return _fim_do_mes(data or gz_hoje(self.env, self.company_id))

    def _gz_data_competencia_dps(self):
        """`dCompet` enviado na DPS = min(competência, dia da emissão na unidade).

        A E0015 do Ambiente Nacional recusa competência posterior à emissão: a GPR fatura no dia
        1 do próprio mês, e o último dia do mês seria futuro. O campo continua com o fim do mês
        (Q1); só o envio leva o mínimo."""
        self.ensure_one()
        return min(self._gz_competencia(), gz_hoje(self.env, self.company_id))

    def _gz_rt_aplica(self):
        """Esta fatura é NFS-e? O critério ÚNICO (PLANO RT27 §2.6), que todos os ganchos chamam:
        fatura de cliente num diário de venda, com perfil fiscal e código de serviço. A nota de
        crédito segue a origem. O repasse FATES, no mesmo diário e sem perfil, fica de fora
        (BUG-04)."""
        self.ensure_one()
        if self.move_type == "out_refund":
            return bool(self.reversed_entry_id) and self.reversed_entry_id._gz_rt_aplica()
        return (self.move_type == "out_invoice" and self.journal_id.type == "sale"
                and bool(self.l10n_br_fiscal_profile_id) and bool(self.l10n_br_service_code))

    def _gz_competencia_anterior(self):
        """A competência é de um MÊS anterior ao da data da fatura (o caso da clínica da ICA)?"""
        self.ensure_one()
        comp, data = self.taxable_supply_date, self.invoice_date
        return bool(comp and data and (comp.year, comp.month) < (data.year, data.month))

    def _get_accounting_date_source(self):
        """Override do core (account_move.py:857): NFS-e de competência de mês anterior é
        lançada no último dia do mês da competência. No mesmo mês fica a data da fatura — a
        apuração é a mesma, e o fim do mês seria data futura, que o core transforma em
        lançamento automático (ODO-7)."""
        if self._gz_competencia_anterior() and self._gz_rt_aplica():
            return self.taxable_supply_date
        return super()._get_accounting_date_source()

    @api.depends("l10n_br_fiscal_profile_id", "l10n_br_service_code", "journal_id")
    def _compute_date(self):
        # Só acrescenta as dependências de `_gz_rt_aplica` às do core (que já tem a competência).
        return super()._compute_date()

    def _gz_bloqueio_competencia(self):
        """Texto do bloqueio contábil que a competência viola, ou "" — o DONO da regra 3
        (PLANO RT27 §2.2). O core moveria a data em silêncio para o primeiro dia aberto (:5761),
        e a nota de dezembro iria para janeiro; aqui ela é recusada."""
        self.ensure_one()
        if not (self._gz_competencia_anterior() and self._gz_rt_aplica()):
            return ""
        violadas = self._get_violated_lock_dates(self.taxable_supply_date,
                                                 self._affect_tax_report())
        if not violadas:
            return ""
        return _("A competência %(c)s está em período bloqueado (%(b)s). Reabra o período ou "
                 "confira o mês do serviço.") % {
            "c": self.taxable_supply_date.strftime("%m/%Y"),
            "b": self.env["res.company"]._format_lock_dates(violadas)}

    def _post(self, soft=True):
        for move in self.filtered(lambda m: m.move_type == "out_invoice" and m._gz_rt_aplica()):
            if not move.invoice_date:
                # O core preencheria com o dia do USUÁRIO (UTC no cron) e, ao mudar a data,
                # recalcularia a competência por cima da digitada. Aqui: o dia da UNIDADE, com a
                # competência preservada no mesmo write (o write protege o campo escrito).
                vals = {"invoice_date": gz_hoje(move.env, move.company_id)}
                if move.taxable_supply_date:
                    vals["taxable_supply_date"] = move.taxable_supply_date
                move.write(vals)
            bloqueio = move._gz_bloqueio_competencia()
            if bloqueio:
                raise UserError(bloqueio)
            move._gz_retirar_retencoes_extintas()
            # Grupo B (E9/E10): a regra da nota fica gravada, e a fatura é preparada por ela — o
            # embutido e o centavo são o ÚLTIMO passo antes do core (ODO-2/BUG-03).
            move.write({"gz_rt_regime_aplicado": move._gz_rt_regime_da_nota()})
            move._gz_rt_preparar_fatura()
        for estorno in self.filtered(lambda m: m.move_type == "out_refund"
                                     and m.reversed_entry_id and m.state == "draft"):
            estorno._gz_rt_espelhar_estorno()
        return super()._post(soft=soft)

    def _gz_ibs_cbs_obrigatorio(self):
        """Regime normal: a partir de 01/10/2026 (Grupo 1); Simples: a partir
        de 01/01/2027 — as duas datas em ir.config_parameter."""
        self.ensure_one()
        simples = self.company_id.l10n_br_tax_regime in ("simples", "mei")
        chave, padrao = ((self.PARAM_IBS_CBS_SIMPLES, "2027-01-01") if simples
                         else (self.PARAM_IBS_CBS_REGIME_NORMAL, "2026-10-01"))
        return self._gz_competencia() >= self._gz_param_data(chave, padrao)

    @api.model
    def _gz_param_data(self, chave, padrao):
        """Data de um `ir.config_parameter` fiscal; texto inválido cai no padrão."""
        texto = self.env["ir.config_parameter"].sudo().get_param(chave, padrao)
        try:
            return fields.Date.from_string(texto)
        except (TypeError, ValueError):
            return fields.Date.from_string(padrao)

    # ── Retenções a partir de 2027 (RT27 E7) ─────────────────────────
    #: Último dia de EMISSÃO com PIS/COFINS retidos. A lei (LC 214, art. 509 + 542 + 544, III)
    #: fala em PAGAMENTO a partir de 01/01/2027; a emissão é o proxy (toda nota emitida em 2027
    #: é paga em 2027). Parâmetro, não constante (ENG-15).
    PARAM_RETENCAO_PIS_COFINS_ATE = "gz_fiscal.retencao_pis_cofins_ate"
    #: CST de PIS/COFINS da NFS-e emitida sem PIS/COFINS retidos (só a CSLL). Padrão "00"
    #: (Nenhum), veredito 2 do conselho fiscal; a homologação (E0) testa "00" e "08".
    PARAM_CST_SEM_RETENCAO = "gz_fiscal.cst_pis_cofins_sem_retencao"
    #: Dispensa da CSLL retida de até R$ 10,00 (art. 31 §3º da Lei 10.833, sobre o VALOR
    #: retido). Desligada até o "sim" do contador; o IRRF nunca é dispensado (FISC-09).
    PARAM_DISPENSA_CSLL = "gz_fiscal.dispensa_csll_ate_10"
    _GZ_RETENCOES_EXTINTAS = ("pis_ret", "cofins_ret")

    def _gz_sem_retencao_pis_cofins(self):
        """Esta NFS-e é emitida sem PIS/COFINS retidos? O DONO da regra (PLANO RT27 §2.4).

        Fatura de cliente NFS-e (`_gz_rt_aplica`) com data de EMISSÃO depois do parâmetro
        (padrão 31/12/2026) — independe do botão da reforma (decisão Q4) e da competência: a
        nota de dezembro emitida em janeiro já sai sem eles. Data de emissão (RT27 fase 1): a do
        envio (`l10n_br_fiscal_sent_at`, no fuso da unidade) se a nota já foi enviada; senão a
        maior entre a da fatura e o hoje da unidade (a nota nunca sai antes de hoje). Nota de
        crédito espelha a origem (BUG-09); FATES fica de fora (BUG-04)."""
        self.ensure_one()
        if self.move_type != "out_invoice" or not self._gz_rt_aplica():
            return False
        # RT27 fase 1 (item D): a nota sai no dia em que é EMITIDA, que nunca é antes de hoje.
        # Fatura de 30/12/2026 voltada a rascunho e confirmada em 02/01/2027 (a `invoice_date`
        # fica) é emitida e paga em 2027: sem PIS/COFINS retidos.
        if self.l10n_br_fiscal_sent_at:
            emissao = gz_hoje(self.env, self.company_id, self.l10n_br_fiscal_sent_at)
        else:
            hoje = gz_hoje(self.env, self.company_id)
            emissao = max(self.invoice_date or hoje, hoje)
        return emissao > self._gz_param_data(self.PARAM_RETENCAO_PIS_COFINS_ATE, "2026-12-31")

    def _gz_pendencia_retencao_extinta(self):
        """Fatura LANÇADA com PIS/COFINS retidos que será emitida depois do fim da retenção
        (hoje da unidade > parâmetro) — ex.: lançada em 30/12/2026, emitida em 02/01/2027. O
        `_post` só tira os impostos ao lançar; aqui a emissão para e diz como sair."""
        self.ensure_one()
        if self.state != "posted" or not self._gz_sem_retencao_pis_cofins():
            return []
        retidos = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product").tax_ids.filtered(
            lambda t: t.gz_nfse_tributo in self._GZ_RETENCOES_EXTINTAS)
        if not retidos:
            return []
        return [("retencao.extinta", _(
            "Esta nota é emitida em %(ano)s: PIS/COFINS não são mais retidos. Volte a fatura "
            "para rascunho e confirme de novo para retirá-los.") % {
            "ano": gz_hoje(self.env, self.company_id).year})]

    def _gz_retirar_retencoes_extintas(self):
        """Rede de segurança no `_post` (o onchange não roda no MCP nem no código): tira das
        linhas os impostos de PIS/COFINS retidos — e a CSLL de até R$ 10,00, se a dispensa
        estiver ligada — e registra no chatter o que saiu. Nada a tirar: nada no chatter."""
        dispensa = self.env["ir.config_parameter"].sudo().get_param(self.PARAM_DISPENSA_CSLL)
        for move in self.filtered(lambda m: m.state == "draft"):
            if not move._gz_sem_retencao_pis_cofins():
                continue
            produtos = move.invoice_line_ids.filtered(lambda l: l.display_type == "product")
            impostos = produtos.tax_ids
            tirar = impostos.filtered(lambda t: t.gz_nfse_tributo in self._GZ_RETENCOES_EXTINTAS)
            antes = move._gz_valores_fiscais()
            csll = antes["soma"]["csll_ret"]
            dispensou_csll = bool(dispensa and dispensa not in ("0", "False", "false")
                                  and 0 < csll <= 10.0)
            if dispensou_csll:
                tirar |= impostos.filtered(lambda t: t.gz_nfse_tributo == "csll_ret")
            if not tirar:
                continue
            for linha in produtos.filtered(lambda l: l.tax_ids & tirar):
                linha.tax_ids = [(3, imposto.id) for imposto in linha.tax_ids & tirar]
            corpo = Markup(_(
                "Regra 2027: PIS e COFINS retidos foram retirados desta fatura (LC 214, art. "
                "509). Saíram: PIS retido R$ %(pis).2f e COFINS retida R$ %(cofins).2f. Mantidos: "
                "CSLL e IRRF, calculados sobre o valor do serviço. Líquido a receber: R$ "
                "%(liquido).2f.")) % {
                "pis": antes["soma"]["pis_ret"], "cofins": antes["soma"]["cofins_ret"],
                "liquido": move.amount_total}
            if dispensou_csll:
                corpo += Markup(_(" CSLL retida de R$ %(c).2f dispensada (até R$ 10,00, art. 31 "
                                  "§3º da Lei 10.833).")) % {"c": csll}
            move.message_post(body=corpo)

    #: Itens da LC 116 que EXIGEM o tpOper na NFS-e Nacional (a mensagem da
    #: própria Receita na recusa de 02/10/2026).
    ITENS_EXIGEM_TPOPER = ("25.05", "15.09", "17.12", "10.05")

    @api.model
    def _gz_exige_tipo_operacao(self, codigo_servico):
        """O código de tributação nacional ("171201") cai num dos itens que
        exigem o tpOper ("17.12")?"""
        digitos = "".join(c for c in (codigo_servico or "") if c.isdigit())
        return len(digitos) >= 4 and "%s.%s" % (digitos[:2], digitos[2:4]) in self.ITENS_EXIGEM_TPOPER

    def _gz_pendencias_ibs_cbs(self, so_essenciais=False):
        """O que falta para o bloco de IBS/CBS. ESSENCIAL (sem isto o bloco
        não sai, obrigatório ou não): o envio ligado e a classificação (e o tpOper
        nos itens que o exigem). Só no OBRIGATÓRIO: o NBS e o indicador."""
        self.ensure_one()
        faltam = []
        perfil = self.l10n_br_fiscal_profile_id
        nome_perfil = perfil.name or _("(sem perfil de serviço)")
        if not self.company_id.gz_enviar_ibs_cbs:
            faltam.append(_("o envio de IBS/CBS está desligado na empresa"))
        if not self._gz_classificacao_da_nota():
            faltam.append(_("a classificação tributária (cClassTrib e CST) no perfil \"%s\" "
                            "ou na empresa") % nome_perfil)
        # A vigência de alíquotas NÃO é pendência do payload (RT27 E3): a DPS só leva CST,
        # cClassTrib e indicadores — a Sefin calcula os valores. A falta de vigência só bloqueia
        # no regime 2027 (grupo B, validação 6).
        # O tpOper é ESSENCIAL para os itens que o exigem: sem ele, o bloco
        # sai e a prefeitura recusa a nota inteira.
        if (self._gz_exige_tipo_operacao(self.l10n_br_service_code)
                and not perfil.gz_tipo_operacao):
            faltam.append(_("o tipo da operação (tpOper) no perfil \"%(p)s\" — obrigatório para o "
                            "serviço %(s)s") % {"p": nome_perfil, "s": self.l10n_br_service_code})
        if so_essenciais:
            return faltam
        if not (perfil.gz_codigo_nbs or "").strip():
            faltam.append(_("o código NBS no perfil \"%s\"") % nome_perfil)
        if not (perfil.gz_indicador_operacao or "").strip():
            faltam.append(_("o indicador da operação (cIndOp) no perfil \"%s\"") % nome_perfil)
        return faltam

    def _gz_mensagem_ibs_cbs(self, pendencias):
        return _("A NFS-e de %(e)s com competência %(d)s precisa de IBS/CBS — obrigatório para "
                 "o regime da empresa a partir desta data. Falta: %(f)s. Configure em "
                 "Faturamento → Configuração → Perfis de serviço.") % {
            "e": self.company_id.name, "d": self._gz_competencia().strftime("%d/%m/%Y"),
            "f": "; ".join(pendencias)}

    def _gz_bloco_reforma(self, com_ibs_cbs):
        """NBS, indicador da operação e consumidor final (28/09/2026).

        Nomes conferidos na documentação da Focus (formato nacional, na
        raiz): `codigo_nbs`, `codigo_indicador_operacao`, `consumidor_final`.
        O NBS vai SEMPRE que o perfil o tiver — o Simples já o informa em
        2026, mesmo sem o bloco de IBS/CBS. Indicador e consumidor final só
        fazem sentido com o bloco.
        """
        self.ensure_one()
        perfil = self.l10n_br_fiscal_profile_id
        bloco = {}
        nbs = "".join(c for c in (perfil.gz_codigo_nbs or "") if c.isdigit())
        if nbs:
            bloco["codigo_nbs"] = nbs
        if com_ibs_cbs:
            indicador = "".join(c for c in (perfil.gz_indicador_operacao or "") if c.isdigit())
            if indicador:
                bloco["codigo_indicador_operacao"] = indicador
            # finNFSe (02/10/2026): OBRIGATÓRIO com a reforma, e vem ANTES do
            # indFinal no grupo IBSCBS (NT 004). Sem ele, a Focus recusou a
            # FAT/2026/00003 da GPR: "Element indFinal: This element is not
            # expected. Expected is ( finNFSe )". 0 = NFS-e regular.
            bloco["finalidade_emissao"] = 0
            # Uso ou consumo pessoal (art. 57): o paciente pessoa física.
            bloco["consumidor_final"] = 1 if self._gz_tomador_pessoa_fisica() else 0
            # tpOper (02/10/2026): obrigatório para compra governamental e
            # para os serviços 25.05, 15.09, 17.12 e 10.05 — a GPR (17.12)
            # foi recusada sem ele. Nome na Focus: tipo_operacao_governamental.
            if perfil.gz_tipo_operacao:
                bloco["tipo_operacao_governamental"] = int(perfil.gz_tipo_operacao)
            # indDest, o outro obrigatório do grupo (NT 004), logo depois do
            # cIndOp: 0 = o destinatário é o próprio tomador. Enviado junto
            # para a próxima tentativa não ser recusada por ele.
            bloco["indicador_destinatario"] = 0
        return bloco

    def _gz_tomador_pessoa_fisica(self):
        self.ensure_one()
        parceiro = self.partner_id.commercial_partner_id
        documento = "".join(c for c in (parceiro.vat or "") if c.isdigit())
        if len(documento) == 11:
            return True
        if len(documento) == 14:
            return False
        return not parceiro.is_company

    def _gz_bloco_exterior(self):
        """NIF do tomador, ou o motivo de não informá-lo.

        A documentação da Focus lista `nif_tomador` e
        `motivo_ausencia_nif_tomador`. O segundo costuma ser exigido
        quando o tomador é estrangeiro e não se informa o NIF — omitir
        os dois faz a administração recusar por dado incompleto.

        Numa clínica é caso raro, e por isso o bloco só aparece quando o
        tomador é de fora do Brasil. Enviar `motivo_ausencia` em
        operação interna seria pior que omitir: declara ausência de algo
        que não se aplica.

        Motivos, conforme o layout nacional:
        1 = não informado na legislação do país
        2 = dispensado do NIF
        3 = não exigido na operação
        """
        self.ensure_one()
        partner = self.partner_id
        pais = partner.country_id
        # Sem país no cadastro, assume Brasil — é o caso de 99% dos
        # cadastros e o oposto (assumir exterior) produziria bloco
        # indevido em toda nota.
        if not pais or pais.code == "BR":
            return {}

        # Acesso direto, não `getattr`: o campo é definido em
        # `models/res_partner.py` deste módulo. O `getattr` da primeira
        # versão devolvia vazio para SEMPRE, porque o campo não existia
        # — e a nota declarava ausência de NIF tendo o número.
        nif = (partner.l10n_br_nif or "").strip()
        if nif:
            return {"nif_tomador": nif}
        return {
            "motivo_ausencia_nif_tomador":
                self.company_id.l10n_br_motivo_ausencia_nif or "3",
        }

    # ── Blocos do payload ────────────────────────────────────────────

    def _gz_payload_validar(self):
        """Última linha de defesa: recusa com TODAS as pendências de uma vez, no mesmo texto da
        lista da tela (`_gz_pendencias_emissao`, RT27 E5). Antes eram quatro checagens copiadas,
        que paravam na primeira."""
        self.ensure_one()
        mensagens = [mensagem for codigo, mensagem in self._gz_pendencias_emissao()
                     if codigo not in self._GZ_PENDENCIAS_SO_NA_TELA]
        if mensagens:
            raise UserError(_("A NFS-e não pode ser emitida:\n%s")
                            % "\n".join("• %s" % m for m in mensagens))

    def _gz_payload_regime(self):
        """Regime tributário do prestador e o que ele arrasta.

        Três campos que se condicionam mutuamente, e é por isso que
        ficam juntos: separá-los levaria alguém a mudar um e esquecer a
        regra do outro.

        ``codigo_opcao_simples_nacional``: 1=Não optante, 2=MEI, 3=ME/EPP.

        ``regime_tributario_simples_nacional`` é obrigatório para o
        optante ME/EPP — a administração recusa com "É obrigatório o
        preenchimento do campo de regime de apuração dos tributos do SN".

        ``regime_especial_tributacao`` tem regra explícita: optante do SN
        que apura pelo próprio SN DEVE mandar "Nenhum" (0); qualquer
        outro valor é recusado. Fora desse caso envia-se o cadastrado, e
        na ausência o campo é OMITIDO — mandar "0" para quem não é do
        Simples faz o município recusar alegando incompatibilidade com o
        código de tributação.
        """
        self.ensure_one()
        company = self.company_id
        regime = company.l10n_br_tax_regime
        if regime == "mei":
            cod_simples = "2"
        elif regime == "simples":
            cod_simples = "3"
        else:  # presumido, real, ou não informado
            cod_simples = "1"

        bloco = {"codigo_opcao_simples_nacional": cod_simples}

        # regApTribSN só para o OPTANTE ME/EPP — nunca para quem está fora
        # do Simples, mesmo que o campo de apuração esteja preenchido.
        apuracao = company.l10n_br_regime_apuracao_sn or "1"
        if cod_simples == "3":
            bloco["regime_tributario_simples_nacional"] = apuracao

        # regEspTrib é OBRIGATÓRIO na DPS nacional (02/10/2026: a GPR foi
        # recusada com "Element 'regTrib': Missing child element(s)" porque
        # o campo era omitido fora do Simples). A regra antiga — omitir para
        # não-optante — vinha do padrão MUNICIPAL. Sem regime especial: 0.
        if cod_simples == "3" and apuracao == "1":
            bloco["regime_especial_tributacao"] = "0"
        else:
            bloco["regime_especial_tributacao"] = company.l10n_br_regime_especial or "0"
        return bloco

    def _gz_payload_tomador(self):
        """Identificação e endereço do tomador.

        O município vem SEMPRE de ``_gz_ibge_do_parceiro``, nunca do
        prestador. O fallback que existia enviava o CEP do cliente com o
        IBGE da cidade da empresa, e a administração rejeitava com "o CEP
        não pertence ao município do endereço do tomador" — corretamente.
        A falha era traiçoeira porque só aparecia com cliente de fora:
        funcionava em todo teste local.
        """
        self.ensure_one()
        partner = self.partner_id
        cpf_cnpj = _only_digits(partner.vat)
        numero, complemento = self._gz_payload_endereco(partner)

        bloco = {
            "razao_social_tomador": partner.name or "",
            "email_tomador": partner.email or "",
            "codigo_municipio_tomador": int(
                _only_digits(str(self._gz_ibge_do_parceiro(partner)))),
            "logradouro_tomador": partner.street or "",
            "numero_tomador": numero,
            "bairro_tomador": self._gz_payload_bairro(partner),
            "cep_tomador": _only_digits(partner.zip) if partner.zip else "",
        }
        # CPF tem 11 dígitos; CNPJ, 14. O schema tem campo próprio para
        # cada um e recusa os dois juntos.
        if len(cpf_cnpj) == 11:
            bloco["cpf_tomador"] = cpf_cnpj
        else:
            bloco["cnpj_tomador"] = cpf_cnpj
        if partner.state_id:
            bloco["uf_tomador"] = partner.state_id.code
        if complemento:
            bloco["complemento_tomador"] = complemento
        return bloco

    @api.model
    def _gz_payload_endereco(self, partner):
        """Número e complemento, com a cascata de fallback.

        ``street2`` acumula os dois papéis nos cadastros brasileiros sem
        ``street_number``. Quando ele vira o número, não pode ir também
        como complemento — seria a mesma informação em dois campos.
        """
        street_number = getattr(partner, "street_number", False)
        if street_number:
            return street_number, partner.street2 or ""
        if partner.street2:
            return partner.street2, ""
        return "S/N", ""

    @api.model
    def _gz_payload_bairro(self, partner):
        """Bairro, com fallback para cidade e depois para 'Centro'.

        O campo é obrigatório no schema e boa parte dos cadastros não o
        tem. "Centro" é a convenção usada quando não há informação —
        preferível a recusar a emissão por um campo que a administração
        não confere.
        """
        # gz_bairro é deste módulo — leitura direta, sem getattr.
        # O getattr anterior buscava l10n_br_district, campo que não
        # existe nesta base, e caía no fallback em todas as notas.
        if partner.gz_bairro:
            return partner.gz_bairro.strip()
        return partner.city or "Centro"

    def _gz_payload_servico(self):
        """Descrição, valor e tributação do serviço prestado.

        ``tipo_retencao_iss`` (TpRetIssqn) é OBRIGATÓRIO no schema —
        sempre precisa ser enviado, não só quando há retenção. Omitir
        rejeita a DPS. Valores: 1 = Não retido, 2 = Retido pelo tomador,
        3 = Retido pelo intermediário.
        """
        self.ensure_one()
        discriminacao = self._gz_descricao_servico()

        bloco = {
            "codigo_municipio_prestacao": int(
                self.company_id.l10n_br_city_ibge_code),
            "codigo_tributacao_nacional_iss": self.l10n_br_service_code,
            "descricao_servico": discriminacao,
            # O BRUTO, com os impostos incluídos no preço (02/10/2026): o
            # price_subtotal tira o ISS incluído, e a GPR declararia
            # 28.635,14 em vez de 29.494,19.
            "valor_servico": self._gz_valores_fiscais()["valor_servico"],
            "tributacao_iss": 1,  # 1 = Operação tributável
            "tipo_retencao_iss": 2 if self.l10n_br_iss_retained else 1,
        }
        # Alguns municípios rejeitam a inscrição municipal quando ela não
        # está cadastrada no CNC nacional, por isso o envio é opcional.
        if (self.company_id.l10n_br_fiscal_send_inscricao_municipal
                and self.company_id.l10n_br_inscricao_municipal):
            bloco["inscricao_municipal_prestador"] = (
                self.company_id.l10n_br_inscricao_municipal)
        return bloco

    def _gz_bloco_ibs_cbs(self):
        """Grupo IBS/CBS da DPS: só a situação tributária (CST) e a classificação (cClassTrib).

        **Sem valores (RT27 E3, FOCUS-2).** A NFS-e Nacional não transmite base, alíquota nem
        valor de IBS/CBS: a Sefin calcula (a DPS da NFS-e 14 da GPR só trouxe CST 200 /
        cClassTrib 200029 / cIndOp 030101, e o XML autorizado trouxe os valores calculados por
        ela). Os nomes `cbs_valor`, `ibs_uf_valor`… dos exemplos da Focus são de NF-e/CT-e; aqui
        a Focus os descartava. A previsão dos valores, para conferência, é
        `_gz_ibs_cbs_previsto`.

        **Sem depender da vigência.** Antes o bloco inteiro — CST inclusive — sumia quando não
        havia vigência de alíquotas na competência.

        **A classificação decide o valor** que a Sefin vai calcular: `200029` (saúde humana)
        tem 60% de redução, e `000001` no lugar informa imposto 2,5 vezes maior, sem rejeição.
        """
        self.ensure_one()
        if not self.company_id.gz_enviar_ibs_cbs:
            return {}
        classificacao = self._gz_classificacao_da_nota()
        if not classificacao:
            return {}
        return {
            "ibs_cbs_situacao_tributaria": classificacao._gz_cst(),
            "ibs_cbs_classificacao_tributaria": classificacao.codigo,
        }

    def _gz_ibs_cbs_previsto(self):
        """O IBS/CBS que a Sefin deve calcular para esta nota — previsão para conferência (MCP),
        nunca enviada. A base vem de `_gz_valores_fiscais` (o dono) e as alíquotas da vigência
        na COMPETÊNCIA (`gz_calcular`). ``{}`` sem classificação ou sem vigência."""
        self.ensure_one()
        classificacao = self._gz_classificacao_da_nota()
        if not classificacao:
            return {}
        return classificacao.gz_calcular(self._gz_valores_fiscais()["base_ibs_cbs"],
                                         data=self._gz_competencia(), company=self.company_id)

    def _gz_classificacao_da_nota(self):
        """Do mais específico para o mais geral.

        Fatura → perfil de serviço → empresa. A cascata existe porque a
        clínica pode ter consulta (saúde humana, 60%) e serviço
        administrativo (integral) no mesmo cadastro, e fixar tudo na
        empresa obrigaria a corrigir nota a nota.
        """
        self.ensure_one()
        if self.gz_classificacao_tributaria_id:
            return self.gz_classificacao_tributaria_id

        # `l10n_br_fiscal_profile_id` — nome conferido na definição do
        # campo, linha 108 deste arquivo. Escrevi
        # `l10n_br_service_profile_id` na primeira versão e o `getattr`
        # devolveria False para sempre: a cascata pularia o perfil e
        # cairia direto na empresa, sem erro nenhum.
        perfil = self.l10n_br_fiscal_profile_id
        if perfil and perfil.gz_classificacao_tributaria_id:
            return perfil.gz_classificacao_tributaria_id

        padrao = getattr(
            self.company_id, "gz_classificacao_tributaria_id", False)
        if padrao:
            return padrao

        # Sem classificação em lugar nenhum: o bloco não vai, e o
        # motivo fica no log. Recusar a emissão seria pior — a nota é
        # válida sem IBS/CBS até 2027 para o Simples, e travar o
        # faturamento por causa de um cadastro não configurado é o tipo
        # de rigor que faz o operador desligar a funcionalidade inteira.
        _logger.info(
            "GZ fiscal: nota %s sem classificação tributária — bloco "
            "IBS/CBS não enviado. Configure na empresa, no perfil de "
            "serviço ou na própria nota.", self.name or self.id)
        return False

    def _gz_alerta_classificacao(self):
        """A classificação da nota é SUSPEITA? Texto do alerta, ou "" — o DONO da regra (antes no
        adaptador MCP `nota_conferir_tributos`, RT27 E12). `000001` (tributação integral) numa
        nota de serviço de saúde: a nota é autorizada assim mesmo, com IBS/CBS 2,5x maior."""
        self.ensure_one()
        classificacao = self._gz_classificacao_da_nota()
        if classificacao and classificacao.codigo == "000001":
            return _("Tributação integral. Serviço de saúde humana usa 200029 (Anexo III), com 60% "
                     "de redução — a nota seria autorizada de qualquer forma, com imposto 2,5x "
                     "maior.")
        return ""

    def _gz_bloco_tributos(self):
        """Monta o grupo de tributos exigido pelo schema nacional.

        Prefere os percentuais efetivos quando há impostos configurados nas
        linhas; caso contrário envia zeros, que é resposta válida e evita a
        rejeição por grupo vazio.

        Os percentuais podem ser sobrescritos por empresa quando a
        contabilidade informar a carga real — hoje derivamos do que está
        lançado, que é melhor que inventar.
        """
        self.ensure_one()
        bloco = dict(self._gz_percentuais_12741())
        bloco.update(self._gz_bloco_pis_cofins_retencoes())
        return bloco

    # ── Lei 12.741 (RT27 E4, F3) ─────────────────────────────────────
    #: Os tributos da NFS-e que entram no percentual FEDERAL da Lei 12.741 — os mesmos que o
    #: regex por nome achava (PIS, COFINS, CSLL, IR, INSS), agora pelo campo técnico.
    _GZ_FEDERAIS_12741 = ("pis", "cofins", "pis_ret", "cofins_ret", "csll_ret", "irrf_ret",
                          "cp_ret")

    def _gz_percentuais_12741(self):
        """Os percentuais aproximados de tributos (Lei 12.741) — o DONO (PLANO RT27 §3).

        COMO HOJE (decisão do dono, 17/12): federal = PIS + COFINS + retenções federais sobre o
        valor do serviço; estadual e municipal "0.00" (o ISS é apurado pelo município). Em 2027
        NÃO viram CBS/IBS: a Lei 12.741 é estimativa ao consumidor, e o destaque de CBS/IBS é da
        Receita, nas tags próprias do XML.

        O que muda é a FONTE (F3): os valores vêm de `_gz_valores_fiscais`, pelo campo técnico
        `gz_nfse_tributo`, e não mais por regex no nome do imposto — renomear "CSLL" para
        "Retenção Serviços" tirava 1% do percentual em silêncio."""
        self.ensure_one()
        v = self._gz_valores_fiscais()
        base = dec(v["valor_servico"])
        federais = sum(dec(v["soma"][k]) for k in self._GZ_FEDERAIS_12741)
        percentual = arredondar(federais / base * 100) if base else arredondar(0)
        return {
            "percentual_total_tributos_federais": "%.2f" % percentual,
            "percentual_total_tributos_estaduais": "0.00",
            # O ISS é apurado pelo município a partir do código de
            # tributação. Zero aqui é declaração de carga municipal
            # informada, não de isenção.
            "percentual_total_tributos_municipais": "0.00",
        }

    # ── Descrição da NFS-e (RT27 E4, F4) ─────────────────────────────
    #: Marcadores do modelo de descrição do perfil (`description_template`).
    _GZ_MARCADORES = ("cooperativa", "competencia", "valor")
    #: xDescServ: até 1.000 caracteres. Acima disso a nota é recusada — nunca truncada.
    _GZ_DESCRICAO_MAX = 1000

    @api.model
    def _gz_substituir_marcadores(self, texto, tabela):
        """Troca ``{marcador}`` pelos valores da ``tabela``, numa passada só — o DONO da regra.

        Sem ``str.format`` (SEG-5/BUG-13): ``{0.__class__}`` ou ``{cooperativa.__class__}`` num
        modelo ou num nome de cliente ficam LITERAIS, sem exceção e sem acesso a atributo. O
        valor substituído não é relido (uma passada), e perde os caracteres de controle."""
        if not texto or not tabela:
            return texto or ""
        limpa = {chave: re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", str(valor or ""))
                 for chave, valor in tabela.items()}
        padrao = r"\{(%s)\}" % "|".join(re.escape(chave) for chave in limpa)
        return re.sub(padrao, lambda m: limpa[m.group(1)], texto)

    @api.model
    def _gz_marcadores_desconhecidos(self, texto, conhecidos):
        """Os ``{...}`` do texto que não são marcadores conhecidos (ficam literais)."""
        achados = re.findall(r"\{([^{}\n]{1,60})\}", texto or "")
        return sorted(set(achados) - set(conhecidos))

    def _gz_tabela_marcadores(self):
        """Valores dos marcadores da descrição. ``{valor}`` = valor do serviço; com CBS/IBS
        embutidos (regra 2027), o total contratado (grupo B)."""
        self.ensure_one()
        env_ptbr = self.with_context(lang="pt_BR").env
        valor = self._gz_valores_fiscais()["valor_servico"]
        if self.gz_rt_total_contratado and self._gz_rt_embutida_da_nota():
            valor = self.gz_rt_total_contratado
        return {
            "cooperativa": self.partner_id.commercial_partner_id.name or "",
            "competencia": self._gz_competencia().strftime("%m/%Y"),
            "valor": formatLang(env_ptbr, valor),
        }

    def _gz_descricao_servico(self):
        """A discriminação da NFS-e (xDescServ) — o DONO (PLANO RT27 §3).

        Com texto na fatura (digitado ou vindo do modelo do perfil): os marcadores são trocados
        na emissão. Sem texto: uma linha por produto COM VALOR, pelo NOME do produto — nunca o
        rótulo da linha nem o `display_name`, que trazem o código interno (`[RECN]`); a NFS-e 14
        saiu com "[RECN] ... - R$ 0.00" (F4)."""
        self.ensure_one()
        texto = self.l10n_br_service_description
        if texto:
            return self._gz_substituir_marcadores(texto, self._gz_tabela_marcadores())
        linhas = self.invoice_line_ids.filtered(
            lambda l: l.display_type == "product" and l.price_subtotal > 0)
        return "\n".join("%s - R$ %.2f" % (l.product_id.name or l.name or "", l.price_subtotal)
                         for l in linhas)

    def _gz_pendencias_descricao(self):
        """O que impede a descrição de ir: marcador desconhecido e o teto do xDescServ."""
        self.ensure_one()
        pendencias = []
        desconhecidos = self._gz_marcadores_desconhecidos(
            self.l10n_br_service_description, self._GZ_MARCADORES)
        if desconhecidos:
            pendencias.append(_(
                "A descrição da NFS-e tem marcador desconhecido: %(m)s. Os aceitos são "
                "{cooperativa}, {competencia} e {valor}.") % {
                "m": ", ".join("{%s}" % m for m in desconhecidos)})
        tamanho = len(self._gz_descricao_servico() or "")
        if tamanho > self._GZ_DESCRICAO_MAX:
            pendencias.append(_(
                "A descrição da NFS-e tem %(n)s caracteres; o máximo é %(m)s. Encurte o texto "
                "(ele não é cortado).") % {"n": tamanho, "m": self._GZ_DESCRICAO_MAX})
        return pendencias

    # ── Valores fiscais da nota (02/10/2026) ─────────────────────────
    def _gz_valores_fiscais(self):
        """Todos os valores da NFS-e, UMA vez, das linhas de imposto da
        própria fatura (o cálculo contábil já validado — nada é recalculado),
        com cada imposto identificado pelo campo técnico `gz_nfse_tributo`.

        * valor do serviço = o PREÇO DIGITADO na linha (preço × quantidade −
          desconto). Com imposto incluído no preço, ele já é o bruto; sem,
          ele é o próprio serviço. Nenhuma perna de imposto entra na soma
          (02/10/2026: com o ISS em duas pernas, +100% a recolher e −100%
          de dedução da receita, o serviço saía 4.536 + 136,08 + 136,08);
        * os impostos, SÓ das pernas de repartição com fator POSITIVO: a
          perna negativa é lançamento contábil, não um segundo imposto;
        * retenções = os impostos de retenção, pelo valor absoluto;
        * base do IBS/CBS = serviço − ISS − PIS e COFINS próprios até 2026 (NT 009 §2.3);
          com CBS lançada na fatura (2027), a base da linha de CBS (= serviço − ISS);
        * líquido = serviço − retenções federais − ISS retido;
        * total da nota (``total_nf``) = líquido + CBS + IBS — o que fecha com o total da fatura.
        """
        self.ensure_one()
        produtos = self.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        moeda = self.currency_id
        valor_servico = moeda.round(sum(
            l.price_unit * l.quantity * (1 - (l.discount or 0.0) / 100.0) for l in produtos))
        soma = dict.fromkeys(("iss", "pis", "cofins", "pis_ret", "cofins_ret", "csll_ret",
                              "irrf_ret", "cp_ret", "cbs", "ibs_uf", "ibs_mun"), 0.0)
        aliquota = {}
        base_cbs = None
        for linha in self.line_ids.filtered("tax_line_id"):
            if (linha.tax_repartition_line_id.factor_percent or 0.0) <= 0:
                continue                    # a perna de dedução não é imposto da nota
            imposto = linha.tax_line_id
            tributo = imposto.gz_nfse_tributo
            if tributo in soma:
                soma[tributo] += abs(linha.amount_currency or linha.balance)
                aliquota.setdefault(tributo, abs(imposto.amount))
                if tributo == "cbs" and base_cbs is None:
                    base_cbs = abs(linha.tax_base_amount)
        soma = {k: round(v, 2) for k, v in soma.items()}
        retencoes = sum(soma[k] for k in ("pis_ret", "cofins_ret", "csll_ret", "irrf_ret", "cp_ret"))
        iss_retido = soma["iss"] if self.l10n_br_iss_retained else 0.0
        liquido = round(valor_servico - retencoes - iss_retido, 2)
        cbs_ibs = round(soma["cbs"] + soma["ibs_uf"] + soma["ibs_mun"], 2)
        if base_cbs is None:
            # Sem CBS lançada (2026, Simples): NT 009 §2.3 — serviço − ISS − PIS/COFINS próprios.
            base = round(valor_servico - soma["iss"] - soma["pis"] - soma["cofins"], 2)
        else:
            # CBS lançada (2027): a base é a do motor de impostos (= serviço − ISS).
            base = round(base_cbs, 2)
        return {
            "valor_servico": valor_servico,
            "soma": soma,
            "aliquota": aliquota,
            "base_ibs_cbs": base,
            "retencoes_federais": round(retencoes, 2),
            "liquido": liquido,
            # O que o tomador paga: líquido + CBS/IBS por fora (vTotNF em 2027). Sem CBS/IBS na
            # fatura, é o próprio líquido — idêntico a 2026 (FOCUS-3).
            "cbs_ibs": cbs_ibs,
            "total_nf": round(liquido + cbs_ibs, 2),
        }

    #: tpRetPisCofins da NFS-e Nacional (documentação de campos da Focus):
    #: (PIS retido, COFINS retida, CSLL retida) -> código.
    _GZ_TIPO_RETENCAO = {
        (False, False, False): "0", (True, True, True): "3", (True, True, False): "4",
        (True, False, False): "5", (False, True, False): "6", (False, True, True): "7",
        (False, False, True): "8", (True, False, True): "9",
    }

    def _gz_bloco_pis_cofins_retencoes(self):
        """PIS/COFINS próprios e as retenções federais (NT 007 e a
        documentação da Focus, conferida em 02/10/2026):

        * vPis/vCofins (valor_pis/valor_cofins) = SÓ a apuração própria;
        * vRetCSLL (valor_csll) = a SOMA de PIS + COFINS + CSLL retidos —
          o nome engana;
        * vRetIRRF (valor_irrf) e vRetCP (valor_cp);
        * tpRetPisCofins diz QUAIS foram retidos.

        O CST "00" ("Nenhum") ia em toda nota; com PIS/COFINS próprio ou
        retido, a nota passa a declarar "01" (tributável, alíquota básica),
        ou o CST do perfil de serviço quando configurado.
        """
        self.ensure_one()
        v = self._gz_valores_fiscais()
        soma, aliquota = v["soma"], v["aliquota"]
        sem_retencao = self._gz_sem_retencao_pis_cofins()
        if sem_retencao:
            # Emissão de 2027 (RT27 E7, FOCUS-4): o CST vem do parâmetro do dono (padrão "00"),
            # nunca o "01" do perfil; e o grupo de PIS/COFINS próprios não vai (a contribuição
            # foi extinta). `tpRetPisCofins` sai "8" sozinho da tabela quando só a CSLL fica.
            cst = self.env["ir.config_parameter"].sudo().get_param(
                self.PARAM_CST_SEM_RETENCAO, "00") or "00"
        else:
            tem_pis_cofins = any(soma[k] for k in ("pis", "cofins", "pis_ret", "cofins_ret"))
            cst = (self.l10n_br_fiscal_profile_id.gz_cst_pis_cofins
                   or ("01" if tem_pis_cofins else "00"))
        bloco = {"situacao_tributaria_pis_cofins": cst}
        if (soma["pis"] or soma["cofins"]) and not sem_retencao:
            bloco.update({
                "base_calculo_pis_cofins": "%.2f" % v["valor_servico"],
                "aliquota_pis": "%.2f" % aliquota.get("pis", 0.0),
                "aliquota_cofins": "%.2f" % aliquota.get("cofins", 0.0),
                "valor_pis": "%.2f" % soma["pis"],
                "valor_cofins": "%.2f" % soma["cofins"],
            })
        retidos = (bool(soma["pis_ret"]), bool(soma["cofins_ret"]), bool(soma["csll_ret"]))
        bloco["tipo_retencao_pis_cofins"] = self._GZ_TIPO_RETENCAO[retidos]
        if any(retidos):
            bloco["valor_csll"] = "%.2f" % (soma["pis_ret"] + soma["cofins_ret"] + soma["csll_ret"])
        if soma["irrf_ret"]:
            bloco["valor_irrf"] = "%.2f" % soma["irrf_ret"]
        if soma["cp_ret"]:
            bloco["valor_cp"] = "%.2f" % soma["cp_ret"]
        # O líquido da nota TEM de bater com o total da fatura: se não bate,
        # algum imposto está sem o campo técnico, ou mal mapeado. Parar aqui
        # é melhor que autorizar uma nota que diverge do título.
        # 2027 (RT27 E3, FOCUS-3): a fatura soma também a CBS/IBS por fora, e a conta passa a
        # ser `total_nf` (= líquido + CBS + IBS); sem CBS/IBS é o próprio líquido.
        if ((v["retencoes_federais"] or v["cbs_ibs"])
                and abs(v["total_nf"] - self.amount_total) > 0.015):
            raise UserError(_(
                "A NFS-e não fecha com a fatura: serviço %(s).2f − retenções %(r).2f + CBS/IBS "
                "%(c).2f = %(n).2f, mas a fatura soma %(t).2f. Confira o \"Tributo na NFS-e\" "
                "dos impostos da linha (Contabilidade → Configuração → Impostos).") % {
                "s": v["valor_servico"], "r": v["retencoes_federais"], "c": v["cbs_ibs"],
                "n": v["total_nf"], "t": self.amount_total})
        return bloco

    #: Ordem importa: `csll` antes de `ir`, porque "CSLL" nao contem
    #: "ir" mas "IRRF" contem — e a primeira regra que casar vence.
    _GZ_TRIBUTOS_FEDERAIS = (
        ("valor_pis", ("pis",)),
        ("valor_cofins", ("cofins",)),
        ("valor_csll", ("csll",)),
        ("valor_inss", ("inss",)),
        ("valor_ir", ("irrf", "irpj", "ir")),
    )

    def _get_fiscal_tax_values(self):
        """Extrai valores de impostos federais das linhas da fatura.

        **Dois defeitos que isto corrige, os dois silenciosos.**

        1. **Contagem MULTIPLA.** A versao anterior percorria todos os
           destinos e somava em CADA UM que casasse. Um imposto chamado
           "PIS/COFINS/CSLL 4,65%" — comum no l10n_br — entrava tres
           vezes, e o percentual impresso na nota como "tributos
           aproximados" saia com o triplo do valor.

           Agora cada imposto contribui para NO MAXIMO UM destino: a
           primeira regra que casar vence, e o laco para.

        2. **`"ir"` casava qualquer nome com essas duas letras.**
           "Retencao IRRF" era o alvo, mas "Servico" tambem casa. A
           comparacao passou a exigir LIMITE DE PALAVRA.

        **Limitacao conhecida, e deliberada.** O valor continua sendo
        calculado como `price_subtotal x amount / 100`, e nao por
        `compute_all`. Para imposto do tipo `group`, cujo `amount` e
        zero, isso devolve zero — o grupo nao e percorrido.

        Resolver exigiria percorrer a hierarquia de impostos, e o nome do
        metodo que faz isso varia entre versoes. Preferi um numero que
        erra para MENOS de forma previsivel a arriscar uma API suposta
        neste caminho, que e o que vai impresso na nota fiscal.

        PENDENTE: conferir no container qual metodo de achatamento existe
        e trocar a multiplicacao por ele.
        """
        # F3 em três tempos (PLANO RT27 §3): substituído por `_gz_percentuais_12741`; fica 30
        # dias avisando no log a cada chamada e sai na E13 se ninguém chamar.
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name,
                        "_get_fiscal_tax_values", self.env.uid)
        self.ensure_one()

        result = {chave: 0.0 for chave, _ in self._GZ_TRIBUTOS_FEDERAIS}
        for line in self.invoice_line_ids:
            if line.display_type != "product":
                continue
            for tax in line.tax_ids:
                nome = (tax.name or "").lower()
                # O GRUPO do imposto e o nome mais confiavel quando
                # existe: "PIS" configurado como grupo nao depende de
                # como alguem batizou a aliquota.
                grupo = ""
                if "tax_group_id" in tax._fields and tax.tax_group_id:
                    grupo = (tax.tax_group_id.name or "").lower()
                texto = "%s %s" % (grupo, nome)

                for chave, termos in self._GZ_TRIBUTOS_FEDERAIS:
                    if any(re.search(r"\b" + re.escape(termo) + r"\b", texto)
                           for termo in termos):
                        result[chave] += abs(
                            line.price_subtotal * (tax.amount / 100.0))
                        break      # UM destino por imposto, e so um.
        return result

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    # ==================================================================
    # Emissão — caminho único
    # ==================================================================
    # ------------------------------------------------------------------
    # Integridade: fatura e documento fiscal não podem divergir
    # ------------------------------------------------------------------
    def button_draft(self):
        """Impede reabrir fatura que tem NFS-e autorizada ou em emissão.

        Sem esta guarda a sequência era possível: emitir a nota, a
        prefeitura autorizar, alguém redefinir a fatura para rascunho,
        alterar o valor e relançar. Resultado: documento fiscal na
        prefeitura dizendo uma coisa e a contabilidade dizendo outra —
        e nada no sistema acusava a divergência. Numa fiscalização, é a
        empresa que explica.

        O caminho legítimo continua aberto e é apontado na mensagem:
        cancelar a NFS-e primeiro (wizard próprio, com justificativa),
        e aí sim a fatura se destrava.

        "pending" também bloqueia: a nota está NA FILA da prefeitura;
        alterar a fatura agora descasa o que foi transmitido do que
        ficará gravado. Consulte o status antes.

        Mesma lição das prescrições médicas: proteção de integridade na
        classe certa — e aqui ela não estava em classe nenhuma.
        """
        travadas = self.filtered(
            lambda m: m.l10n_br_fiscal_state in ("authorized", "pending"))
        if travadas:
            raise UserError(_(
                "As faturas a seguir têm NFS-e autorizada ou em emissão e "
                "não podem voltar a rascunho:\n\n%s\n\n"
                "Para corrigir uma fatura com nota autorizada, primeiro "
                "cancele a NFS-e (botão \"Cancelar NFS-e\", com "
                "justificativa). Para nota em emissão, consulte o status "
                "fiscal e aguarde o retorno da prefeitura.",
                "\n".join(f"• {m.name or m.ref or m.id} — nota "
                          f"{m.l10n_br_fiscal_number or 'em processamento'}"
                          for m in travadas),
            ))
        return super().button_draft()

    def button_cancel(self):
        """Mesma proteção do button_draft, para o cancelamento contábil.

        Cancelar a fatura no Odoo NÃO cancela a nota na prefeitura — o
        documento fiscal continuaria válido e cobrável contra uma fatura
        que o sistema diz não existir. O cancelamento fiscal tem de vir
        primeiro, pelo wizard, que fala com a API.
        """
        travadas = self.filtered(
            lambda m: m.l10n_br_fiscal_state in ("authorized", "pending"))
        if travadas:
            raise UserError(_(
                "As faturas a seguir têm NFS-e autorizada ou em emissão. "
                "Cancelar a fatura no sistema não cancela a nota na "
                "prefeitura — ela continuaria válida:\n\n%s\n\n"
                "Cancele primeiro a NFS-e (botão \"Cancelar NFS-e\").",
                "\n".join(f"• {m.name or m.ref or m.id}" for m in travadas),
            ))
        return super().button_cancel()

    def gz_emitir_nota(self, forcar=False):
        """Envia a nota à administração tributária e marca como pendente.

        Extraído do hook ``_call_web_service_before_invoice_pdf_render``
        para que tela e assistente compartilhem o mesmo código. Antes, a
        emissão só existia dentro do wizard "Enviar e Imprimir" — o que
        tornava impossível expô-la sem duplicar a lógica, e duplicação de
        caminho de escrita é o defeito que esta revisão encontrou quatro
        vezes.

        Não espera o resultado: a administração responde de forma
        assíncrona, e o cron de consulta (``_cron_check_fiscal_status``)
        atualiza o estado. Quem chama recebe ``pending``.
        """
        self.ensure_one()
        self._gz_travar_fiscal()
        self.invalidate_recordset(["l10n_br_fiscal_state"])   # o estado DEPOIS da trava
        if self.state != "posted":
            raise UserError(_(
                "A fatura %s precisa estar lançada antes de emitir a nota."
            ) % (self.name or ""))
        if self.move_type != "out_invoice":
            # out_refund passava por aqui e o payload montado era o de
            # PRESTAÇÃO (DPS comum). NFS-e nacional trata estorno por
            # substituição/cancelamento do documento original — emitir a
            # nota de crédito como se fosse serviço novo cria documento
            # fiscal errado na prefeitura. Bloqueado até definirmos o
            # tratamento; o caminho hoje é cancelar a NFS-e original.
            raise UserError(_(
                "Só se emite NFS-e a partir de fatura de cliente.\n\n"
                "Para estornar um serviço já faturado, cancele a NFS-e "
                "original (botão \"Cancelar NFS-e\") — nota de crédito não "
                "gera documento fiscal de serviço."))
        if self.l10n_br_fiscal_state == "authorized" and not forcar:
            raise UserError(_(
                "Esta fatura já tem nota autorizada (número %s).\n\n"
                "Emitir de novo geraria documento fiscal em duplicidade. "
                "Se a nota anterior foi cancelada fora do sistema, repita "
                "com forcar=true."
            ) % (self.l10n_br_fiscal_number or "—"))
        if self.l10n_br_fiscal_state == "pending" and not forcar:
            raise UserError(_(
                "Já existe uma emissão em andamento para esta fatura "
                "(referência %s). Aguarde o retorno da administração "
                "tributária ou consulte o status."
            ) % (self.l10n_br_fiscal_ref or "—"))

        # A ref existia ANTES desta chamada? É o que distingue "reenvio
        # desta fatura após timeout" (adotar) de "número que outra fatura
        # já usou" (colisão — nunca adotar).
        ref_ja_era_desta = bool(self.l10n_br_fiscal_ref_seq
                                or self._gz_reserva_atual()[0])
        ref = self._get_fiscal_ref()
        # `forcar` pula só a guarda de nota autorizada/em emissão; as pendências (bloqueios)
        # valem sempre, no `_gz_payload_validar` do payload (RT27 E5, SEG-8).
        payload = self._prepare_nfse_payload()
        cliente = self.company_id._get_fiscal_api_client()

        # Guarda o que foi ENVIADO antes de saber o resultado. Se a
        # prefeitura rejeitar, é este arquivo que explica o porquê.
        self._anexar_payload_enviado(ref, payload)

        resultado = cliente.emit_nfse(ref, payload)

        # A Focus pode responder que a ref JÁ EXISTE — sinal de que um
        # envio anterior chegou lá mas a resposta se perdeu (timeout +
        # rollback). A nota do outro lado é DESTA fatura: a ref é
        # determinística por CNPJ+sequência. Adota-se a emissão
        # existente em vez de estourar: grava pending e o cron de
        # consulta resolve o estado real no próximo ciclo.
        if resultado.get("status") == "ref_ja_utilizada" \
                and not ref_ja_era_desta:
            # Ref recém-gerada e a Focus já a conhece: pertence a OUTRA
            # fatura. Adotar gravaria aqui a nota de outro cliente.
            # Solta a ref (para a próxima tentativa gerar outra) e para.
            self._gz_soltar_ref(ref)
            raise UserError(_(
                "A referência %s acabou de ser gerada e a Focus informa "
                "que ela já foi usada — pertence a outra emissão. Nada foi "
                "emitido para esta fatura.\n\nTente de novo: uma nova "
                "referência será gerada. Se repetir, a sequência fiscal "
                "da empresa foi reiniciada e precisa ser conferida."
            ) % ref)
        if resultado.get("status") == "ref_ja_utilizada":
            _logger.info(
                "FiscalEmission: ref=%s já existia na Focus — adotando "
                "a emissão anterior (provável timeout no envio passado)",
                ref)

        self.write({
            "l10n_br_fiscal_ref": ref,
            "l10n_br_fiscal_state": "pending",
            "l10n_br_fiscal_sent_at": fields.Datetime.now(),
        })
        avisos = self._gz_rt_avisos()
        if avisos:
            self.message_post(body=Markup("⚠️ %s") % " ".join(avisos))
        _logger.info("FiscalEmission: NFS-e ref=%s status=%s",
                     ref, resultado.get("status", ""))
        return {
            "ref": ref,
            "status": resultado.get("status", ""),
            "estado": self.l10n_br_fiscal_state,
        }

    def action_fiscal_cancel(self):
        """Abre wizard de cancelamento de NFS-e."""
        self.ensure_one()
        if self.l10n_br_fiscal_state != "authorized":
            raise UserError(_("Só é possível cancelar notas autorizadas."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancelar NFS-e"),
            "res_model": "l10n_br.fiscal.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_move_id": self.id},
        }

    def action_fiscal_consult(self):
        """Consulta manual do status fiscal."""
        self.ensure_one()
        if not self.l10n_br_fiscal_ref:
            raise UserError(_("Esta fatura não possui referência fiscal."))

        client = self.company_id._get_fiscal_api_client()
        data = client.consult_nfse(self.l10n_br_fiscal_ref)
        status = data.get("status", "")

        if status == "autorizado":
            self._process_fiscal_authorized(client, data)
        elif status == "erro_autorizacao":
            erros = data.get("erros", [])
            msgs = [e.get("mensagem", str(e)) for e in erros]
            self.write({"l10n_br_fiscal_state": "error"})
            self._gz_avisar_erro_fiscal("; ".join(msgs)[:300])
            self.message_post(
                body=_("❌ Erro na autorização fiscal:\n%s") % "\n".join(msgs),
            )
        elif status == "cancelado":
            self.write({"l10n_br_fiscal_state": "cancelled"})
            self.message_post(body=_("NFS-e cancelada."))
        elif status == "processando_autorizacao":
            self.message_post(body=_("⏳ NFS-e ainda em processamento na prefeitura."))

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Consulta Fiscal"),
                "message": _("Status: %s") % status,
                "type": "info" if status == "autorizado" else "warning",
            },
        }

    # ------------------------------------------------------------------
    # Reemissão após erro
    # ------------------------------------------------------------------

    def action_gz_reemitir(self):
        """Libera a fatura para nova emissão depois de uma recusa.

        **O defeito que isto corrige.** `_get_fiscal_ref` grava a
        referência e a preserva para sempre, e a razão é boa: reemitir
        com outra referência criaria dois documentos na Focus para a
        mesma fatura.

        Mas o estado vira `error` em quatro lugares do módulo e **nada
        limpava a referência**. Corrigido o cadastro, a nova tentativa
        mandava a MESMA ref, a Focus já a tinha com `erro_autorizacao`,
        e devolvia o erro antigo. A nota ficava presa, e não havia
        action de reemissão — o único caminho era mexer no banco.

        A distinção que faltava: preservar a ref protege contra
        duplicidade quando a nota **foi aceita**. Quando foi **recusada**
        não existe documento para duplicar, e insistir na mesma ref
        garante o mesmo erro.

        Por isso confirmamos com a Focus antes de liberar, em vez de
        confiar no estado local: `error` pode ser nosso (timeout de
        rede) enquanto a nota está autorizada lá.
        """
        self.ensure_one()
        if self.l10n_br_fiscal_state not in ("error", "not_sent"):
            raise UserError(_(
                "Só é possível reemitir nota em ERRO.\n\nEstado atual: "
                "%(estado)s.\n\nNota autorizada se cancela (com "
                "justificativa), não se reemite — o documento existe na "
                "prefeitura."
            ) % {"estado": self.l10n_br_fiscal_state})

        anterior = self.l10n_br_fiscal_ref_seq or self._gz_reserva_atual()[0]
        if anterior:
            self._gz_confirmar_que_nao_autorizou(anterior)
            # A reserva também (FIX-1): senão a próxima emissão "adotaria"
            # a ref descartada.
            self._gz_soltar_ref(anterior)

        # Campos conferidos na definição, linhas 53-255 deste arquivo.
        # Escrevi `l10n_br_fiscal_message` na primeira versão — não
        # existe, e o write levantaria só na execução.
        #
        # `l10n_br_fiscal_number` e `verification_code` também são
        # limpos: são da nota que NÃO saiu, e deixá-los faria a próxima
        # emissão parecer já numerada.
        self.sudo().write({
            "l10n_br_fiscal_ref_seq": False,
            "l10n_br_fiscal_ref": False,
            "l10n_br_fiscal_state": "not_sent",
            "l10n_br_fiscal_number": False,
            "l10n_br_fiscal_verification_code": False,
            "l10n_br_fiscal_url": False,
            "l10n_br_fiscal_sent_at": False,
        })
        # `Markup(...) % x` escapa o argumento e preserva a tag
        # nossa (09/09/2026). Mensagem quebrada no chatter NÃO dá
        # erro: some, e o registro fica sem o resumo.
        self.message_post(body=Markup(_(
            "🔄 Fatura liberada para nova emissão.<br/>"
            "Referência anterior: <b>%(ref)s</b> — descartada porque a "
            "nota foi recusada e não existe documento na prefeitura com "
            "ela.<br/>A próxima emissão receberá uma referência nova."
        )) % {"ref": anterior or "—"})
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Pronta para reemitir"),
                "message": _("Corrija o que causou a recusa e emita de "
                             "novo."),
                "type": "success",
            },
        }

    def _gz_confirmar_que_nao_autorizou(self, ref):
        """Recusa a reemissão se a Focus tiver a nota como autorizada.

        O estado local pode dizer `error` por motivo nosso — timeout,
        rede, exceção no processamento — enquanto a prefeitura
        autorizou. Reemitir nesse caso produz DUAS notas para a mesma
        prestação, e a segunda é a que ninguém esperava.

        Falha de comunicação aqui BLOQUEIA em vez de liberar: sem
        resposta, não dá para afirmar que a nota não existe.
        """
        self.ensure_one()
        try:
            client = self.company_id._get_fiscal_api_client()
            dados = client.consult_nfse(ref)
        except Exception as exc:  # noqa: BLE001
            _logger.info(
                "FiscalEmission: consulta de %s falhou na reemissão (%s)",
                ref, exc)
            raise UserError(_(
                "Não foi possível confirmar com a Focus se a referência "
                "%(ref)s gerou nota.\n\n%(erro)s\n\nA reemissão foi "
                "BLOQUEADA: sem resposta não dá para afirmar que a nota "
                "não existe, e reemitir sobre uma nota autorizada cria "
                "duas para a mesma prestação. Tente de novo em alguns "
                "minutos, ou use 'Consultar Status Fiscal' primeiro."
            ) % {"ref": ref, "erro": str(exc)[:200]}) from exc

        status = (dados or {}).get("status", "")
        if status in ("autorizado", "cancelado"):
            # A nota existe lá. Sincroniza o estado local, que estava
            # errado, e recusa — o operador precisa ver o que há de fato.
            if status == "autorizado":
                self._process_fiscal_authorized(
                    self.company_id._get_fiscal_api_client(), dados)
            else:
                self.write({"l10n_br_fiscal_state": "cancelled"})
            raise UserError(_(
                "A referência %(ref)s TEM nota na prefeitura, com status "
                "'%(status)s'.\n\nO estado local estava desatualizado e "
                "acaba de ser corrigido. Reemitir criaria uma segunda "
                "nota para a mesma prestação.\n\nSe a nota está errada, "
                "cancele-a primeiro."
            ) % {"ref": ref, "status": status})

        if status == "processando_autorizacao":
            raise UserError(_(
                "A referência %s ainda está EM PROCESSAMENTO na "
                "prefeitura.\n\nAguarde o desfecho antes de reemitir — "
                "ela pode ser autorizada a qualquer momento, e aí "
                "existiriam duas notas."
            ) % ref)

    def _anexar_payload_enviado(self, ref, payload):
        """Guarda o JSON enviado à prefeitura, antes de saber o resultado.

        Se a emissão for rejeitada, é este arquivo que explica o motivo.
        Sem ele resta adivinhar o que foi transmitido, e num documento
        fiscal essa reconstituição costuma custar caro.
        """
        self.ensure_one()
        try:
            return self.env["ir.attachment"].create({
                "name": f"NFSe_{ref}_enviado.json",
                "raw": json.dumps(payload, ensure_ascii=False,
                                  indent=2).encode("utf-8"),
                "mimetype": "application/json",
                "res_model": "account.move",
                "res_id": self.id,
            })
        except Exception:
            _logger.exception(
                "FiscalEmission: falha ao anexar o payload enviado (ref %s)", ref
            )
            return False

    def _process_fiscal_authorized(self, client, data):
        """Processa resposta de NFS-e autorizada: baixa PDF/XML e posta no chatter.

        **A invariante**: o estado fiscal reflete a administração
        tributária, não o sucesso dos downloads. A nota FOI autorizada;
        o número existe e o tomador já pode consultá-la. Deixar como
        "pendente" porque um PDF não veio leva alguém a reemitir, e aí
        passam a existir duas notas para a mesma prestação.

        A outra metade: falhas de download NÃO são silenciosas. Antes, a
        nota aparecia como autorizada e o usuário só descobria a ausência
        do arquivo quando precisava dele.

        Dividido em blocos depois que chegou a 125 linhas com 8 ramos e
        sete pontos de rede. Cada baixador devolve ``(anexo, falha)`` e
        nunca levanta — quem chama junta as falhas e segue, porque
        nenhuma delas pode impedir a gravação do estado.
        """
        self.ensure_one()
        # A conferência com o XML (E11) só na PRIMEIRA autorização (SEG-3): a consulta manual de
        # nota já autorizada não repete; para isso há o "Reconferir XML".
        ja_autorizada = self.l10n_br_fiscal_state == "authorized"
        numero = data.get("numero", "")
        anexos = []
        falhas = []

        pdf_att, falha = self._gz_baixar_pdf_fiscal(client, data, numero)
        if pdf_att:
            anexos.append(pdf_att.id)
            self.l10n_br_fiscal_pdf_id = pdf_att.id
        if falha:
            falhas.append(falha)

        xml_att, xml_bytes, falha = self._gz_baixar_xml_fiscal(
            client, data, numero)
        if xml_att:
            anexos.append(xml_att.id)
            self.l10n_br_fiscal_xml_id = xml_att.id
        if falha:
            falhas.append(falha)

        if not self.l10n_br_fiscal_pdf_id and xml_bytes:
            local_att, falha = self._gz_danfse_local(xml_bytes, numero)
            if local_att:
                anexos.append(local_att.id)
            if falha:
                falhas.append(falha)

        # A gravação vem DEPOIS dos downloads e ANTES do chatter, mas não
        # depende de nenhum deles: é o registro de um fato que já
        # aconteceu na administração.
        valores = {
            "l10n_br_fiscal_state": "authorized",
            "l10n_br_fiscal_number": numero,
            "l10n_br_fiscal_verification_code": data.get("codigo_verificacao"),
            "l10n_br_fiscal_url": data.get("url"),
        }
        # A referência NUNCA pode faltar numa nota autorizada (02/10/2026):
        # sem ela não há cancelamento nem consulta. A NFS-e 39 da ICARÁ
        # ficou sem — o webhook achou a fatura pela referência RESERVADA e
        # autorizou, e a gravação da referência pelo "Enviar", concorrente,
        # foi desfeita. A reserva é gravada à parte e não se perde.
        if not self.l10n_br_fiscal_ref and self.l10n_br_fiscal_ref_seq:
            valores["l10n_br_fiscal_ref"] = self.l10n_br_fiscal_ref_seq
        self.write(valores)
        if not ja_autorizada and xml_bytes:
            self._gz_rt_conferir_xml_seguro(xml_bytes)
        self._gz_chatter_autorizada(data, numero, falhas, anexos)

    # ── Baixadores: devolvem (resultado, falha) e nunca levantam ──────

    def _gz_baixar_pdf_fiscal(self, client, data, numero):
        """PDF oficial da administração.

        Duas fontes: ``url_danfse`` é o campo documentado, mas em alguns
        municípios o PDF utilizável vem em ``url``. O cliente tenta as
        duas e valida a assinatura de cada uma — resposta 200 com página
        de erro em HTML já foi gravada como DANFSe, e o defeito só
        aparecia quando alguém tentava abrir o anexo.
        """
        self.ensure_one()
        url_danfse = data.get("url_danfse")
        url_alternativa = data.get("url")
        if not (url_danfse or url_alternativa):
            return None, _("a prefeitura não informou a URL do PDF")
        try:
            pdf_bytes = client.download_pdf(url_danfse, url_alternativa)
            if not pdf_bytes:
                # O DANFSe do Odoo continua disponível — o que falta é o
                # PDF da prefeitura, preferido pelo layout oficial.
                return None, _("o PDF da prefeitura não veio ou não é um "
                               "PDF válido; use o DANFSe gerado pelo "
                               "sistema")
            anexo = self._gz_anexar(
                "NFSe_%s.pdf" % numero, pdf_bytes, "application/pdf")
        except Exception as exc:  # noqa: BLE001
            # A criação do anexo fica DENTRO do try de propósito. Deixá-la
            # fora foi uma regressão introduzida ao dividir o método:
            # falha de gravação do anexo (disco cheio, quota) passava a
            # propagar e derrubava o processamento inteiro — o estado
            # fiscal nunca era gravado, e a nota autorizada sumia do
            # sistema. Encontrada comparando 1.728 cenários da versão
            # antiga com a nova antes de subir.
            _logger.exception("Erro ao obter PDF fiscal da NFSe %s", numero)
            return None, _("PDF não baixado (%s)") % exc
        return anexo, None

    def _gz_baixar_xml_fiscal(self, client, data, numero):
        """XML da nota. Devolve também os bytes: a DANFSE local depende deles."""
        self.ensure_one()
        caminho = data.get("caminho_xml_nota_fiscal")
        if not caminho:
            return None, None, _("a administração tributária não informou "
                                 "o caminho do XML")
        try:
            xml_bytes = client.download_xml(caminho)
        except Exception as exc:  # noqa: BLE001
            _logger.exception("Erro ao baixar XML fiscal da NFSe %s", numero)
            return None, None, _("XML não baixado (%s)") % exc
        if not xml_bytes:
            return None, None, _("o XML veio vazio")

        try:
            anexo = self._gz_anexar(
                "NFSe_%s_edi.xml" % numero, xml_bytes, "application/xml")
        except Exception as exc:  # noqa: BLE001
            # Os bytes voltam MESMO com o anexo falhando: o XML está em
            # mãos, e a DANFSE local depende dele. Devolver None aqui
            # tirava a última representação visual da nota por causa de
            # uma falha de gravação de anexo — divergência encontrada
            # comparando 1.728 cenários antes de subir.
            _logger.exception("Erro ao anexar XML fiscal da NFSe %s", numero)
            return None, xml_bytes, _("XML não baixado (%s)") % exc
        return anexo, xml_bytes, None

    def _gz_danfse_local(self, xml_bytes, numero):
        """Representação visual reconstruída do XML.

        Só entra quando o PDF oficial faltou — gerar sempre confundiria
        qual dos dois vale. O nome do arquivo marca que é gerada: o
        documento com validade continua sendo o da administração.
        """
        self.ensure_one()
        pdf_local, motivo = gerar_danfse_ou_none(xml_bytes)
        if not pdf_local:
            if motivo:
                return None, _(
                    "DANFSE não pôde ser gerada localmente (%s)") % motivo
            return None, None
        try:
            anexo = self._gz_anexar(
                "NFSe_%s_DANFSE_gerada.pdf" % numero,
                pdf_local, "application/pdf")
        except Exception:  # noqa: BLE001
            # Anexo é conveniência; o estado fiscal é o dado.
            _logger.exception(
                "FiscalEmission: falha ao anexar DANFSE gerada da NFSe %s",
                numero)
            return None, None
        return anexo, _("uma DANFSE foi gerada localmente a partir do XML "
                        "(representação, não o documento oficial)")

    def _gz_anexar(self, nome, conteudo, mimetype):
        self.ensure_one()
        return self.env["ir.attachment"].create({
            "name": nome,
            "raw": conteudo,
            "mimetype": mimetype,
            "res_model": "account.move",
            "res_id": self.id,
        })

    def _gz_chatter_autorizada(self, data, numero, falhas, anexos):
        """Mensagem única com o resultado e os arquivos.

        Anexar ao registro sem postar deixaria o arquivo fora da linha do
        tempo, onde ninguém procura.
        """
        self.ensure_one()
        body = Markup(_(
            "✅ NFS-e <b>%(numero)s</b> autorizada.<br/>"
            "Código de verificação: %(code)s"
        )) % {"numero": numero,
              # `or` e não `.get(chave, default)`: o default do `.get` só
              # cobre chave AUSENTE. A Focus devolve a chave presente com
              # valor None quando a administração não emite código de
              # verificação, e o chatter saía com "Código de verificação:
              # None". Pego pela suíte na primeira execução.
              "code": data.get("codigo_verificacao") or "—"}
        if falhas:
            # body é Markup: o operando da direita precisa ser Markup
            # também, senão as tags do trecho somado saem escapadas.
            body += Markup(_(
                "<br/><br/><b>Atenção:</b> a nota foi autorizada, mas nem "
                "todos os arquivos foram anexados — %(falhas)s. "
                "Use \"Consultar Status Fiscal\" para tentar de novo."
            )) % {"falhas": "; ".join(falhas)}
        # Postada pelo usuário do SISTEMA (02/10/2026): a autorização chega
        # também pelo webhook da Focus, que roda como USUÁRIO PÚBLICO — e o
        # Odoo, por segurança, desliga da mensagem os anexos postados por
        # usuário externo. A NFS-e 13 da GPR saiu assim: PDF e XML baixados
        # e gravados na fatura, mas a mensagem sem nenhum dos dois.
        self.with_user(SUPERUSER_ID).message_post(body=body, attachment_ids=anexos)

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------

    def _gz_atividade_por_resumo(self, resumo, nota):
        """Uma atividade "a fazer" para esta fatura com este RESUMO, se ainda não houver — o
        auxiliar ÚNICO (RT27 E5, UX-8). A guarda é pelo resumo: a anterior contava qualquer
        atividade "a fazer" da fatura, e uma atividade antiga de outro assunto fazia o aviso
        novo ser pulado em silêncio. Destinatário: o responsável da fatura ou, sem ele, quem a
        lançou. Prazo: hoje da unidade. Devolve a atividade criada (ou vazio)."""
        self.ensure_one()
        Atividade = self.env["mail.activity"].sudo()
        modelo_id = self.env["ir.model"]._get_id("account.move")
        if Atividade.search_count([("res_model_id", "=", modelo_id), ("res_id", "=", self.id),
                                   ("summary", "=", resumo)]):
            return Atividade
        return Atividade.create({
            "res_model_id": modelo_id,
            "res_id": self.id,
            "activity_type_id": self.env.ref("mail.mail_activity_data_todo").id,
            "user_id": (self.invoice_user_id or self.create_uid or self.env.user).id,
            "summary": resumo,
            "note": nota,
            "date_deadline": gz_hoje(self.env, self.company_id),
        })

    def _gz_avisar_erro_fiscal(self, detalhe=""):
        """Rejeição fiscal vira atividade — não só linha de chatter.

        O estado "error" era um beco silencioso: a mensagem ia para o
        chatter da fatura e ficava esperando alguém abrir aquela fatura
        por acaso. Enquanto isso o serviço estava prestado, o cliente
        sem nota e o prazo de competência correndo.

        Uma atividade por fatura e assunto (`_gz_atividade_por_resumo`): o cron roda a cada
        execução e não pode empilhar dez atividades para a mesma nota.
        """
        for move in self:
            move._gz_atividade_por_resumo(
                _("NFS-e rejeitada: %s") % (move.name or ""),
                _(
                    "<p>A emissão da NFS-e desta fatura falhou.</p>"
                    "<p>%(detalhe)s</p>"
                    "<p>Corrija a causa e use <b>Emitir NFS-e</b> "
                    "novamente. Os detalhes completos estão no chatter, "
                    "incluindo o payload enviado.</p>",
                    detalhe=detalhe or _("Veja o retorno no chatter."),
                ))

    @api.private
    def _gz_pedir_cancelamento_nfse(self, motivo=""):
        """O documento contábil desta fatura foi estornado por outro módulo (ex.: a multa da
        saída desfeita, `gz_clinica`), mas a NFS-e dela continua valendo na prefeitura. Este
        módulo é o dono da nota: NADA é cancelado automaticamente — vira uma atividade para o
        financeiro cancelar a NFS-e pelo botão "Cancelar NFS-e" (com a justificativa) ou, com a
        nota ainda em emissão, consultar o status antes. Decisão 8 do dono (15/12, obra ARQ F3
        etapa 3c).

        Só para notas autorizadas ou em emissão; uma atividade por fatura (não empilha), pelo
        auxiliar único `_gz_atividade_por_resumo`. Devolve as atividades criadas."""
        criadas = self.env["mail.activity"].sudo()
        for move in self.sudo().filtered(
                lambda m: m.l10n_br_fiscal_state in ("authorized", "pending")):
            if move.l10n_br_fiscal_state == "authorized":
                passo = Markup(_("Cancele a NFS-e %s pelo botão <b>Cancelar NFS-e</b> desta "
                                 "fatura, com a justificativa.")) % (
                    move.l10n_br_fiscal_number or "")
            else:
                passo = Markup(_("A NFS-e ainda está em emissão: consulte o status fiscal e, "
                                 "autorizada, cancele pelo botão <b>Cancelar NFS-e</b>."))
            criadas |= move._gz_atividade_por_resumo(
                _("Cancelar a NFS-e: %s") % (move.name or move.id),
                Markup("<p>%s</p><p>%s</p>") % (
                    _("O lançamento desta fatura foi estornado (%s), mas a NFS-e continua "
                      "valendo na prefeitura.") % (motivo or _("estorno")), passo))
        return criadas

    @api.model
    def _cron_check_fiscal_status(self):
        """Consulta status de documentos fiscais pendentes."""
        pending = self.search(
            [
                ("l10n_br_fiscal_state", "=", "pending"),
                ("l10n_br_fiscal_ref", "!=", False),
            ],
            limit=50,
            # A MAIS ANTIGA PRIMEIRO. Sem ordenação explícita o Odoo usa
            # o `_order` do modelo, que em `account.move` é por data
            # decrescente — as notas novas passariam à frente e uma
            # pendente antiga poderia nunca ser consultada se o volume
            # diário passasse de 50.
            order="l10n_br_fiscal_sent_at asc, id asc",
        )

        # Corte de idade: NFS-e processa em minutos, horas no pior caso.
        # Pendente há dias é ref órfã (emissão que a Focus nunca recebeu
        # de fato, resposta perdida) — sem o corte, ela seria consultada
        # para sempre, ocupando uma das 50 vagas do lote a cada execução
        # e escondendo o problema no meio do ruído do cron.
        limite = fields.Datetime.subtract(fields.Datetime.now(), days=3)
        expiradas = pending.filtered(
            lambda m: m.l10n_br_fiscal_sent_at
            and m.l10n_br_fiscal_sent_at < limite)
        for move in expiradas:
            move.write({"l10n_br_fiscal_state": "error"})
            move.message_post(body=_(
                "⏰ Emissão pendente há mais de 3 dias sem retorno da "
                "prefeitura (enviada em %s). Marcada como erro para "
                "investigação — verifique na Focus se a referência %s "
                "existe e reemita se necessário.",
                move.l10n_br_fiscal_sent_at, move.l10n_br_fiscal_ref))
            move._gz_avisar_erro_fiscal(
                _("Pendente há mais de 3 dias sem resposta."))
        pending -= expiradas
        for move in pending:
            # savepoint dentro do try: o try já existia e protegia contra
            # erro Python, mas não contra erro de banco — IntegrityError
            # deixa o cursor abortado e derruba as consultas seguintes em
            # cascata, com o log culpando a nota errada.
            try:
                with self.env.cr.savepoint():
                    client = move.company_id._get_fiscal_api_client()
                    data = client.consult_nfse(move.l10n_br_fiscal_ref)
                    status = data.get("status", "")

                    if status == "autorizado":
                        move._process_fiscal_authorized(client, data)
                    elif status == "erro_autorizacao":
                        erros = data.get("erros", [])
                        msgs = [e.get("mensagem", str(e)) for e in erros]
                        move.write({"l10n_br_fiscal_state": "error"})
                        move._gz_avisar_erro_fiscal("; ".join(msgs)[:300])
                        move.message_post(
                            body=_("❌ Erro na autorização fiscal:\n%s") % "\n".join(msgs),
                        )
                    # processando_autorizacao → mantém pending, tenta de novo no próximo cron
            except Exception:
                _logger.exception(
                    "Cron fiscal: erro ao consultar move %s (ref %s)",
                    move.name, move.l10n_br_fiscal_ref,
                )


class AccountMoveLineNfse(models.Model):
    _inherit = "account.move.line"

    def _get_computed_taxes(self):
        """Os impostos sugeridos pelo produto, sem PIS/COFINS retidos na NFS-e emitida a partir
        de 2027 (dono: `account.move._gz_sem_retencao_pis_cofins`, RT27 E7). Vale para a tela;
        o código e o MCP passam pela rede do `_post`."""
        impostos = super()._get_computed_taxes()
        move = self.move_id
        if move and move.move_type == "out_invoice" and move._gz_sem_retencao_pis_cofins():
            impostos = impostos.filtered(
                lambda t: t.gz_nfse_tributo not in move._GZ_RETENCOES_EXTINTAS)
        # Grupo B (E9, ODO-6): os impostos da reforma DA EMPRESA entram na regra 2027 regular e
        # saem fora dela. Com o botão nunca ligado não há impostos da reforma: nada muda.
        if move and move.move_type == "out_invoice" and self.display_type == "product":
            reforma = move._gz_rt_impostos_empresa()
            if reforma:
                impostos = impostos or self.env["account.tax"]
                impostos = (impostos | reforma) if move._gz_rt_cbs_na_fatura() \
                    else (impostos - reforma)
        return impostos

    #: O valor do serviço na linha: travado com a NFS-e enviada (RT27 E6, SEG-7).
    _GZ_TRAVADOS_COM_NOTA = ("price_unit", "quantity", "discount")

    def write(self, vals):
        if any(campo in vals for campo in self._GZ_TRAVADOS_COM_NOTA):
            produtos = self.filtered(lambda l: l.display_type == "product")
            produtos.move_id._gz_recusar_se_nota_enviada(vals, self._GZ_TRAVADOS_COM_NOTA)
        return super().write(vals)
