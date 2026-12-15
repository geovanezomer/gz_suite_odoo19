# -*- coding: utf-8 -*-
"""Prestação de contas à cooperativa.

O que este modelo é
-------------------
Um relatório de despesas reembolsáveis, filtrado por **conta analítica** e
período. É referência para conversa com a cooperativa, não documento
fiscal — pode ser corrigido e reemitido quantas vezes for preciso.

A decisão que estrutura tudo: a fonte é ``account.move.line``
------------------------------------------------------------
Não a caixa de NF-e. Isso importa porque as despesas reembolsáveis chegam
por caminhos diferentes:

* NF-e de fornecedor (combustível, material) → fatura → linha
* NFS-e de médico PJ → fatura → linha
* Folha de CLT → lançamento contábil → linha
* Taxa bancária, pedágio, despesa sem nota → linha de extrato conciliada

Se o relatório lesse ``gz.nfe.recebida``, só o primeiro caso entraria — e
os outros continuariam no Excel. Lendo linha contábil, a regra é uma só:
**passou pela contabilidade com a analítica marcada, entra.** Despesa de
natureza nova não quebra o relatório.

Por que analítica e não tag
---------------------------
``account.analytic.tag`` foi removido do Odoo a partir da 17. O que restou
é ``analytic_distribution`` apontando para ``account.analytic.account``.

Além de ser o que existe, é o certo: permite **rateio parcial**. Uma nota
de combustível 70% do carro da cooperativa e 30% do particular se
distribui na linha. Com tag seria tudo ou nada, e a nota inteira entraria
ou ficaria de fora.

Consequência para o relatório: o valor cobrado é o **rateado**, e quando
ele difere do valor do documento os dois aparecem. Sem isso, a cooperativa
soma as notas, não bate com o total, e liga.

Data do documento, não do lançamento
------------------------------------
Uma despesa de julho lançada em agosto entra no relatório de **julho**. É
o que a cooperativa reconhece: ela recebeu o serviço em julho.
"""
import logging
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MESES = [
    ("1", "Janeiro"), ("2", "Fevereiro"), ("3", "Março"),
    ("4", "Abril"), ("5", "Maio"), ("6", "Junho"),
    ("7", "Julho"), ("8", "Agosto"), ("9", "Setembro"),
    ("10", "Outubro"), ("11", "Novembro"), ("12", "Dezembro"),
]


class GzPrestacaoContas(models.Model):
    _name = "gz.prestacao.contas"
    _description = "Prestação de contas à cooperativa"
    _order = "data_fim desc, id desc"
    _rec_name = "display_name"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    # ------------------------------------------------------------------
    # Filtro
    # ------------------------------------------------------------------
    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="Conta analítica", required=True,
        tracking=True, ondelete="restrict",
        help="Define o que entra no relatório. É a única diferença entre "
             "esta prestação de contas e o fechamento do mês.")

    tipo_periodo = fields.Selection([
        ("competencia", "Competência"),
        ("livre", "Período livre"),
    ], string="Período", default="competencia", required=True, tracking=True,
        help="Competência é o padrão — casa com o ciclo mensal do acerto. "
             "Período livre serve para recortes fora do mês.")

    ano = fields.Integer(
        string="Ano", default=lambda s: fields.Date.context_today(s).year,
        tracking=True)
    mes = fields.Selection(
        MESES, string="Mês", tracking=True,
        default=lambda s: str(fields.Date.context_today(s).month))
    data_de = fields.Date(string="De", tracking=True)
    data_ate = fields.Date(string="Até", tracking=True)

    data_inicio = fields.Date(
        string="Início", compute="_compute_periodo", store=True)
    data_fim = fields.Date(
        string="Fim", compute="_compute_periodo", store=True)
    periodo_rotulo = fields.Char(
        string="Período apurado", compute="_compute_periodo", store=True)

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company, tracking=True)
    display_name = fields.Char(compute="_compute_display_name", store=False)

    observacao = fields.Text(
        string="Observações",
        help="Entra no rodapé do relatório. É onde se explica o que o "
             "número não explica — um gasto atípico, um rateio combinado, "
             "uma pendência.")

    # ------------------------------------------------------------------
    # Totais
    # ------------------------------------------------------------------
    total = fields.Monetary(
        string="Total", compute="_compute_totais",
        currency_field="currency_id")
    quantidade = fields.Integer(
        string="Lançamentos", compute="_compute_totais")
    sem_documento = fields.Integer(
        string="Sem número de documento", compute="_compute_totais",
        help="Despesas sem nota fiscal — taxa bancária, pedágio, recibo. "
             "Entram no relatório com a descrição no lugar do número.")
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)
    resumo_html = fields.Html(
        string="Prévia", compute="_compute_totais", sanitize=False)
    gerado_em = fields.Datetime(
        string="Gerado em", compute="_compute_gerado_em",
        help="Momento da geração, para o rodapé do PDF. Campo computado e "
             "não context_timestamp() no template: aquela função não tem "
             "precedente nos relatórios que rodam nesta base, e template "
             "quebrado só aparece na hora de imprimir.")

    def _compute_gerado_em(self):
        agora = fields.Datetime.now()
        for rec in self:
            rec.gerado_em = agora

    # ------------------------------------------------------------------
    # Histórico de emissões
    # ------------------------------------------------------------------
    emissao_ids = fields.One2many(
        "gz.prestacao.contas.emissao", "prestacao_id",
        string="Emissões", readonly=True)
    emissao_count = fields.Integer(compute="_compute_emissao_count")

    def _compute_emissao_count(self):
        for rec in self:
            rec.emissao_count = len(rec.emissao_ids)

    # ------------------------------------------------------------------
    # Período
    # ------------------------------------------------------------------
    @api.depends("tipo_periodo", "ano", "mes", "data_de", "data_ate")
    def _compute_periodo(self):
        import calendar
        nomes = dict(MESES)
        for rec in self:
            if rec.tipo_periodo == "livre":
                rec.data_inicio = rec.data_de
                rec.data_fim = rec.data_ate
                rec.periodo_rotulo = (
                    "%s a %s" % (
                        rec.data_de.strftime("%d/%m/%Y") if rec.data_de else "?",
                        rec.data_ate.strftime("%d/%m/%Y") if rec.data_ate else "?")
                )
                continue
            if not (rec.ano and rec.mes):
                rec.data_inicio = rec.data_fim = False
                rec.periodo_rotulo = ""
                continue
            mes = int(rec.mes)
            rec.data_inicio = date(rec.ano, mes, 1)
            rec.data_fim = date(
                rec.ano, mes, calendar.monthrange(rec.ano, mes)[1])
            rec.periodo_rotulo = "%s/%s" % (nomes.get(rec.mes, rec.mes),
                                            rec.ano)

    @api.depends("analytic_account_id", "periodo_rotulo")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s — %s" % (
                rec.analytic_account_id.display_name or "?",
                rec.periodo_rotulo or "?")

    @api.constrains("tipo_periodo", "data_de", "data_ate", "ano", "mes")
    def _check_periodo(self):
        for rec in self:
            if rec.tipo_periodo == "livre":
                if not (rec.data_de and rec.data_ate):
                    raise UserError(_(
                        "Informe as duas datas do período livre."))
                if rec.data_de > rec.data_ate:
                    raise UserError(_(
                        "A data inicial é posterior à final."))
            elif not (rec.ano and rec.mes):
                raise UserError(_("Informe mês e ano da competência."))

    # ------------------------------------------------------------------
    # A consulta
    # ------------------------------------------------------------------
    def _gz_dominio(self):
        """Linhas contábeis de despesa na analítica e no período.

        Filtra por **data do documento**, não do lançamento: uma despesa
        de julho lançada em agosto pertence a julho, que é o mês em que a
        cooperativa recebeu o serviço.
        """
        self.ensure_one()
        if not (self.data_inicio and self.data_fim):
            return []
        return [
            ("move_id.state", "=", "posted"),
            ("company_id", "=", self.company_id.id),
            ("date", ">=", self.data_inicio),
            ("date", "<=", self.data_fim),
            ("analytic_distribution", "!=", False),
            # Só despesa e custo. Sem isto, a contrapartida do fornecedor
            # e as contas de imposto entrariam e dobrariam o total.
            ("account_id.account_type", "in",
             ("expense", "expense_depreciation", "expense_direct_cost")),
        ]

    def _gz_linhas(self):
        """Linhas do relatório, já com o valor rateado."""
        self.ensure_one()
        dominio = self._gz_dominio()
        if not dominio:
            return []

        AML = self.env["account.move.line"].sudo()
        chave = str(self.analytic_account_id.id)
        resultado = []

        for linha in AML.search(dominio, order="date, id"):
            distribuicao = linha.analytic_distribution or {}
            percentual = float(distribuicao.get(chave) or 0)
            if percentual <= 0:
                continue

            valor_linha = abs(float(linha.balance))
            valor_rateado = round(valor_linha * percentual / 100.0, 2)
            move = linha.move_id

            resultado.append({
                "data": move.invoice_date or linha.date,
                "documento": move.name or "",
                # Número do documento do fornecedor quando existe: é o que
                # a cooperativa consegue conferir contra a nota em mãos.
                "numero_fornecedor": (
                    move.ref or getattr(move, "l10n_latam_document_number", "")
                    or ""),
                "fornecedor": move.partner_id.display_name or _("(sem parceiro)"),
                "cnpj": move.partner_id.vat or "",
                # A descrição que o FORNECEDOR escreveu na nota, não o nome
                # do produto no cadastro. É o que aparece no documento que
                # a cooperativa recebe.
                "descricao": linha.name or "",
                # display_name da conta já inclui o código — usar os dois
                # produzia "3.01.01 3.01.01 Custo dos Produtos".
                "conta": linha.account_id.name or "",
                "conta_codigo": linha.account_id.code or "",
                "chave": self._gz_chave_da_fatura(move),
                "valor_documento": valor_linha,
                "percentual": percentual,
                "valor": valor_rateado,
                "rateado": percentual < 100,
                "move_id": move.id,
                "line_id": linha.id,
            })
        return resultado

    def _gz_chave_da_fatura(self, move):
        """Chave de acesso da NF-e, quando houver.

        Permite à cooperativa consultar a nota na Receita sozinha. O
        vínculo vem de gz.nfe.recebida, que pode não existir — despesa sem
        nota e NFS-e não têm chave.
        """
        Recebida = self.env.get("gz.nfe.recebida")
        if Recebida is None:
            return ""
        nota = Recebida.sudo().search(
            [("move_id", "=", move.id)], limit=1)
        return nota.chave or ""

    # ------------------------------------------------------------------
    # Totais e prévia
    # ------------------------------------------------------------------
    @api.depends("analytic_account_id", "data_inicio", "data_fim",
                 "company_id")
    def _compute_totais(self):
        for rec in self:
            try:
                linhas = rec._gz_linhas()
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ prestação: falha ao apurar: %s", exc)
                linhas = []
            rec.quantidade = len(linhas)
            rec.total = sum(l["valor"] for l in linhas)
            rec.sem_documento = len(
                [l for l in linhas if not l["numero_fornecedor"]])
            rec.resumo_html = rec._gz_previa_html(linhas)

    def _gz_agrupar(self, linhas):
        """Agrupa por conta contábil, ordenado pelo código.

        Sessenta linhas soltas geram a pergunta "quanto foi de
        combustível?". Agrupadas, respondem antes de perguntarem.
        """
        grupos = {}
        for linha in linhas:
            chave = (linha["conta_codigo"], linha["conta"])
            grupos.setdefault(chave, []).append(linha)
        return [
            {
                "codigo": codigo,
                "conta": conta,
                "linhas": itens,
                "subtotal": round(sum(i["valor"] for i in itens), 2),
            }
            for (codigo, conta), itens in sorted(grupos.items())
        ]

    def _gz_previa_html(self, linhas):
        """Prévia na tela com as MESMAS colunas do PDF.

        A primeira versão mostrava só data, fornecedor e valor. Isso
        parecia limpo e escondia justamente o que se quer conferir antes
        de enviar: CNPJ, número da nota e chave de acesso. Conferir num
        PDF já gerado é conferir tarde.
        """
        self.ensure_one()
        if not linhas:
            return _(
                "<p>Nenhuma despesa encontrada com esta conta analítica no "
                "período.</p><p>O que entra aqui vem da <b>distribuição "
                "analítica das linhas</b> das faturas — se era esperado "
                "haver, verifique a marcação.</p>")
        moeda = self.currency_id
        html = [
            '<table class="table table-sm" style="font-size:12px;">',
            '<thead><tr>'
            '<th style="width:7%;">Data</th>'
            '<th style="width:12%;">Documento</th>'
            '<th style="width:22%;">Fornecedor</th>'
            '<th>Descrição</th>'
            '<th class="text-end" style="width:13%;">Valor</th>'
            '</tr></thead><tbody>',
        ]
        for grupo in self._gz_agrupar(linhas):
            html.append(
                '<tr style="background-color:#eee;">'
                '<td colspan="4"><b>%s — %s</b></td>'
                '<td class="text-end"><b>%s</b></td></tr>' % (
                    grupo["codigo"], grupo["conta"],
                    _valor(moeda, grupo["subtotal"])))
            for item in grupo["linhas"]:
                documento = item["numero_fornecedor"] or (
                    '<span class="text-muted">%s</span>' % _("sem nota"))
                chave = (
                    '<br/><span class="text-muted" '
                    'style="font-size:9px;">%s</span>' % item["chave"]
                ) if item["chave"] else ""
                cnpj = (
                    '<br/><span class="text-muted" '
                    'style="font-size:10px;">%s</span>' % item["cnpj"]
                ) if item["cnpj"] else ""
                rateio = (
                    '<br/><span class="text-muted" style="font-size:10px;">'
                    '%s de %s</span>' % (
                        "%.0f%%" % item["percentual"],
                        _valor(moeda, item["valor_documento"]))
                ) if item["rateado"] else ""
                html.append(
                    '<tr>'
                    '<td>%s</td>'
                    '<td>%s%s</td>'
                    '<td>%s%s</td>'
                    '<td>%s</td>'
                    '<td class="text-end">%s%s</td>'
                    '</tr>' % (
                        item["data"].strftime("%d/%m/%y") if item["data"] else "",
                        documento, chave,
                        item["fornecedor"], cnpj,
                        item["descricao"],
                        _valor(moeda, item["valor"]), rateio))
        html.append(
            '</tbody><tfoot><tr style="border-top:2px solid #000;">'
            '<td colspan="4" class="text-end"><b>TOTAL GERAL</b></td>'
            '<td class="text-end"><b>%s</b></td></tr></tfoot></table>'
            % _valor(moeda, sum(l["valor"] for l in linhas)))
        return "".join(html)

    def action_imprimir(self):
        """Gera o PDF.

        Botão explícito no cabeçalho, além do binding no menu Imprimir: o
        binding coloca a opção num menu que nem todo operador procura, e
        gerar o relatório é a ação principal desta tela.
        """
        self.ensure_one()
        if not self.quantidade:
            raise UserError(_(
                "Não há despesas no período — o relatório sairia vazio.\n\n"
                "Verifique se as linhas das faturas têm a distribuição "
                "analítica preenchida."))
        return self.env.ref(
            "gz_fechamento.action_report_prestacao_contas"
        ).report_action(self)

    # ------------------------------------------------------------------
    # Ações
    # ------------------------------------------------------------------
    def action_ver_lancamentos(self):
        """Abre as linhas que compõem o relatório.

        A conferência acontece aqui: se o total parece errado, é olhando
        as linhas que se descobre o que está marcado a mais ou a menos.
        """
        self.ensure_one()
        ids = [l["line_id"] for l in self._gz_linhas()]
        return {
            "type": "ir.actions.act_window",
            "name": _("Despesas de %s") % self.display_name,
            "res_model": "account.move.line",
            "view_mode": "list,form",
            "domain": [("id", "in", ids)],
            "context": {"create": False},
        }

    def action_marcar_analitica(self):
        """Abre a marcação em lote já filtrada por esta prestação.

        É aqui que o operador descobre que falta marcar: o relatório vem
        vazio ou incompleto. Obrigá-lo a procurar a tela em outro menu
        interromperia o raciocínio no pior momento.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Marcação Analítica em Lote"),
            "res_model": "gz.marcacao.analitica",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_analytic_account_id": self.analytic_account_id.id,
                "default_data_de": self.data_inicio,
                "default_data_ate": self.data_fim,
                "default_company_id": self.company_id.id,
            },
        }

    def action_ver_emissoes(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Emissões de %s") % self.display_name,
            "res_model": "gz.prestacao.contas.emissao",
            "view_mode": "list",
            "domain": [("prestacao_id", "=", self.id)],
        }

    def action_registrar_emissao(self):
        """Registra que o relatório foi emitido, com o total do momento.

        Não guarda o PDF: ele é sempre gerado do estado atual, que é o
        desejado num relatório corrigível. O que se guarda é a marca —
        quando, por quem, e quanto. Quando a cooperativa disser "o que
        recebi dizia 47 mil", isto responde se o número mudou depois.
        """
        self.ensure_one()
        self.env["gz.prestacao.contas.emissao"].create({
            "prestacao_id": self.id,
            "total": self.total,
            "quantidade": self.quantidade,
        })
        self.message_post(body=_(
            "Relatório emitido — %(qtd)s lançamento(s), total %(total)s."
        ) % {"qtd": self.quantidade,
             "total": _valor(self.currency_id, self.total)})
        return True


    # ------------------------------------------------------------------
    # Downloads
    # ------------------------------------------------------------------
    def _gz_faturas_do_periodo(self, move_types):
        """Faturas com ao menos uma linha na analítica escolhida."""
        self.ensure_one()
        if not (self.data_inicio and self.data_fim):
            return self.env["account.move"]
        chave = str(self.analytic_account_id.id)
        candidatas = self.env["account.move"].sudo().search([
            ("move_type", "in", move_types),
            ("state", "=", "posted"),
            ("company_id", "=", self.company_id.id),
            ("invoice_date", ">=", self.data_inicio),
            ("invoice_date", "<=", self.data_fim),
        ])
        return candidatas.filtered(
            lambda m: any(
                float((l.analytic_distribution or {}).get(chave) or 0) > 0
                for l in m.invoice_line_ids))

    def action_baixar_notas_entrada(self):
        """ZIP com as DANFEs das notas de entrada da analítica no período.

        Só PDF, como combinado: os comprovantes que a cooperativa recebe
        são as DANFEs. O XML é obrigação de guarda da empresa, não da
        prestação de contas.
        """
        self.ensure_one()
        faturas = self._gz_faturas_do_periodo(("in_invoice", "in_refund"))
        return self._gz_zip_de_faturas(
            faturas, _("notas-entrada"), entrada=True)

    def action_baixar_notas_saida(self):
        """ZIP com os PDFs das notas emitidas da analítica no período."""
        self.ensure_one()
        faturas = self._gz_faturas_do_periodo(("out_invoice", "out_refund"))
        return self._gz_zip_de_faturas(
            faturas, _("notas-saida"), entrada=False)

    def _gz_zip_de_faturas(self, faturas, prefixo, entrada):
        """Empacota os PDFs disponíveis.

        Notas sem PDF são reportadas, não silenciadas: um ZIP com menos
        arquivos do que o esperado, sem aviso, faz o operador achar que
        enviou tudo.
        """
        import base64
        import io
        import zipfile

        self.ensure_one()
        if not faturas:
            raise UserError(_(
                "Nenhuma nota de %(tipo)s com esta conta analítica no "
                "período.\n\n"
                "As notas entram aqui pela distribuição analítica das "
                "linhas — se era esperado haver, verifique a marcação."
            ) % {"tipo": _("entrada") if entrada else _("saída")})

        buffer = io.BytesIO()
        incluidas, faltando = 0, []
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for fatura in faturas:
                anexo = self._gz_pdf_da_fatura(fatura, entrada)
                if not anexo:
                    faltando.append(fatura.name or str(fatura.id))
                    continue
                nome = "%s-%s.pdf" % (
                    (fatura.ref or fatura.name or str(fatura.id)
                     ).replace("/", "-"),
                    (fatura.partner_id.name or "")[:30].replace("/", "-"))
                zf.writestr(nome, anexo.raw)
                incluidas += 1

        if not incluidas:
            raise UserError(_(
                "Nenhuma das %(n)s nota(s) do período tem PDF disponível.\n\n"
                "Para notas de entrada, o PDF é baixado da Focus ao "
                "registrar a ciência. Para as de saída, é gerado na "
                "emissão."
            ) % {"n": len(faturas)})

        pacote = self.env["ir.attachment"].sudo().create({
            "name": "%s-%s-%s.zip" % (
                prefixo,
                (self.analytic_account_id.name or "").replace("/", "-")[:30],
                (self.periodo_rotulo or "").replace("/", "-")),
            "type": "binary",
            "datas": base64.b64encode(buffer.getvalue()),
            "res_model": self._name,
            "res_id": self.id,
        })

        if faltando:
            self.message_post(body=_(
                "ZIP de %(tipo)s gerado com %(ok)s de %(total)s nota(s). "
                "Sem PDF disponível: %(lista)s"
            ) % {
                "tipo": _("entrada") if entrada else _("saída"),
                "ok": incluidas, "total": len(faturas),
                "lista": ", ".join(faltando[:20]),
            })

        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % pacote.id,
            "target": "self",
        }

    def _gz_pdf_da_fatura(self, fatura, entrada):
        """Localiza o PDF da nota — DANFE na entrada, DANFSe na saída."""
        self.ensure_one()
        if entrada:
            Recebida = self.env.get("gz.nfe.recebida")
            if Recebida is None:
                return False
            nota = Recebida.sudo().search(
                [("move_id", "=", fatura.id)], limit=1)
            return nota.danfe_id if nota and nota.danfe_id else False
        return (fatura.l10n_br_fiscal_pdf_id
                if hasattr(fatura, "l10n_br_fiscal_pdf_id")
                and fatura.l10n_br_fiscal_pdf_id else False)

class GzPrestacaoContasEmissao(models.Model):
    """Marca de cada emissão do relatório.

    Modelo próprio e não campo, porque a pergunta que ele responde é
    histórica: "o número mudou desde que enviamos?". Um campo guardaria só
    a última emissão, e é justamente a comparação entre elas que importa.
    """

    _name = "gz.prestacao.contas.emissao"
    _description = "Emissão de prestação de contas"
    _order = "create_date desc"

    prestacao_id = fields.Many2one(
        "gz.prestacao.contas", string="Prestação", required=True,
        ondelete="cascade", index=True)
    total = fields.Monetary(
        string="Total emitido", readonly=True, currency_field="currency_id")
    quantidade = fields.Integer(string="Lançamentos", readonly=True)
    currency_id = fields.Many2one(
        "res.currency", related="prestacao_id.currency_id", readonly=True)
    emitido_por = fields.Many2one(
        "res.users", string="Emitido por", readonly=True,
        default=lambda s: s.env.user)


def _valor(moeda, valor):
    return "%s %s" % (moeda.symbol or "", "{:,.2f}".format(
        float(valor or 0)).replace(",", "X").replace(".", ",").replace(
            "X", "."))
