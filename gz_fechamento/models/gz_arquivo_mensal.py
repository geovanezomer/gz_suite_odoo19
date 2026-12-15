# -*- coding: utf-8 -*-
"""Arquivo mensal: o pacote que o contador recebe, montado sozinho.

**De onde veio.** A rotina existia à mão — uma pasta por mês e empresa,
com notas de entrada e saída, livro-caixa, extrato, conciliação e atas.
Montá-la exigia baixar item por item, e ninguém sabia se o pacote estava
completo até alguém do outro lado reclamar.

**O que muda.** Cinco dos seis itens JÁ existem no sistema — são
gerados, não coletados. O que faltava era juntá-los por empresa e
competência, e dizer o que ficou de fora.

**O ÍNDICE é a peça central**, e não uma lista de arquivos: ele compara
o que foi encontrado com o que era esperado. Um ZIP com 44 notas quando
havia 47 é indistinguível de um ZIP completo — até a fiscalização.
"""
import base64
import io
import logging
import zipfile

from markupsafe import Markup

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class GzArquivoMensal(models.Model):
    _name = "gz.arquivo.mensal"
    _description = "Arquivo mensal de documentos"
    _order = "ano desc, mes desc, company_id"
    _inherit = ["mail.thread"]

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company, tracking=True)
    ano = fields.Integer(
        string="Ano", required=True,
        default=lambda s: fields.Date.context_today(s).year, tracking=True)
    mes = fields.Selection(
        [("1", "Janeiro"), ("2", "Fevereiro"), ("3", "Março"),
         ("4", "Abril"), ("5", "Maio"), ("6", "Junho"),
         ("7", "Julho"), ("8", "Agosto"), ("9", "Setembro"),
         ("10", "Outubro"), ("11", "Novembro"), ("12", "Dezembro")],
        string="Mês", required=True,
        default=lambda s: str(fields.Date.context_today(s).month),
        tracking=True)

    competencia = fields.Char(
        string="Competência", compute="_compute_competencia", store=True)
    display_name = fields.Char(compute="_compute_display_name", store=True)

    # LIGAÇÃO COM O FECHAMENTO, nos dois sentidos.
    #
    # O arquivo é consequência do fechamento, não tarefa separada: montar
    # o pacote antes de conferir produz um ZIP que vai precisar ser
    # refeito. O campo é computado para não exigir que alguém ligue os
    # dois à mão — a chave é (empresa, ano, mês) dos dois lados.
    fechamento_id = fields.Many2one(
        "gz.fechamento.mes", string="Fechamento do mês",
        compute="_compute_fechamento_id", store=True)
    fechamento_state = fields.Selection(
        related="fechamento_id.state", string="Situação do fechamento")
    pendencias_bloqueantes = fields.Integer(
        related="fechamento_id.pendencias_bloqueantes",
        string="Pendências que impedem")

    zip_id = fields.Many2one(
        "ir.attachment", string="Pacote", readonly=True, copy=False)
    montado_em = fields.Datetime(string="Montado em", readonly=True)
    montado_por = fields.Many2one(
        "res.users", string="Montado por", readonly=True)
    indice = fields.Text(
        string="Índice do pacote", readonly=True,
        help="O que entrou, o que faltou e por quê.")

    # As atas não são geradas — alguém as escreve. É o único item da
    # lista que precisa de upload, e por isso tem campo próprio em vez
    # de ser buscado.
    ata_ids = fields.Many2many(
        "ir.attachment", "gz_arquivo_mensal_ata_rel",
        "arquivo_id", "attachment_id",
        string="Atas de reunião",
        domain="[('mimetype', '!=', False)]",
        help="Atas, contratos e outros documentos do mês que não nascem "
             "no sistema. Entram na pasta 07_atas do pacote.")

    observacao = fields.Text(string="Observação")

    _competencia_unica = models.Constraint(
        "unique(company_id, ano, mes)",
        "Já existe um arquivo mensal desta empresa nesta competência.",
    )

    # ------------------------------------------------------------------
    @api.depends("ano", "mes")
    def _compute_competencia(self):
        for rec in self:
            rec.competencia = ("%s/%s" % (rec.mes, rec.ano)
                               if rec.ano and rec.mes else "")

    @api.depends("company_id", "ano", "mes")
    def _compute_display_name(self):
        for rec in self:
            rotulo = dict(rec._fields["mes"].selection).get(rec.mes, "")
            rec.display_name = "%s — %s/%s" % (
                rec.company_id.name or "?", rotulo, rec.ano or "?")

    # UMA busca para o conjunto, e distribuição em memória.
    #
    # A versão anterior fazia `search` DENTRO do laço: uma consulta por
    # registro. Compute roda a cada leitura — em listagem, a cada
    # paginação —, então trinta linhas na tela eram trinta consultas, e
    # o custo cresce com o histórico sem aparecer em lugar nenhum.
    #
    # A chave é (empresa, ano, mês), que é a mesma combinação que a
    # constraint de unicidade garante ser única.
    @api.depends("company_id", "ano", "mes")
    def _compute_fechamento_id(self):
        Fechamento = self.env["gz.fechamento.mes"]
        candidatos = Fechamento.search([
            ("company_id", "in", self.company_id.ids),
            ("ano", "in", self.mapped("ano")),
            ("mes", "in", self.mapped("mes")),
        ])
        por_chave = {}
        for fechamento in candidatos:
            por_chave.setdefault(
                (fechamento.company_id.id, fechamento.ano, fechamento.mes),
                fechamento)
        for rec in self:
            rec.fechamento_id = por_chave.get(
                (rec.company_id.id, rec.ano, rec.mes), Fechamento)

    def _gz_periodo(self):
        """Primeiro e último dia da competência."""
        import calendar
        from datetime import date
        self.ensure_one()
        mes = int(self.mes)
        return (date(self.ano, mes, 1),
                date(self.ano, mes, calendar.monthrange(self.ano, mes)[1]))

    # ==================================================================
    # Montagem do pacote
    # ==================================================================
    def action_montar(self):
        """Monta o ZIP da competência e anexa ao registro.

        **Substitui o anterior**, decisão do operador: guardar versões
        acumularia pacotes de 50 MB por mês sem que ninguém compare os
        dois. O que muda entre uma montagem e outra fica registrado no
        chatter, que é onde a auditoria olha.

        **Não bloqueia por pendência**, também por decisão: às vezes o
        pacote é necessário antes de resolver tudo. Mas o aviso vai para
        o índice — dentro do ZIP, onde quem recebe lê.
        """
        self.ensure_one()
        inicio, fim = self._gz_periodo()
        linhas_indice = self._gz_cabecalho_indice(inicio, fim)

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            linhas_indice += self._gz_secao_notas(
                zf, inicio, fim, entrada=True)
            linhas_indice += self._gz_secao_notas(
                zf, inicio, fim, entrada=False)
            linhas_indice += self._gz_secao_relatorios(zf, inicio, fim)
            linhas_indice += self._gz_secao_atas(zf)

        indice = "\n".join(linhas_indice)
        # O índice entra no ZIP e também fica no registro: dentro, para
        # quem recebe; fora, para quem monta conferir sem descompactar.
        with zipfile.ZipFile(buffer, "a", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("INDICE.txt", indice.encode("utf-8"))

        nome = "arquivo_%s_%s-%02d.zip" % (
            (self.company_id.name or "empresa").split()[-1].strip("()"),
            self.ano, int(self.mes))

        # SUBSTITUI: apaga o anexo anterior antes de criar o novo.
        if self.zip_id:
            self.zip_id.sudo().unlink()

        anexo = self.env["ir.attachment"].sudo().create({
            "name": nome,
            "datas": base64.b64encode(buffer.getvalue()),
            "mimetype": "application/zip",
            "res_model": self._name,
            "res_id": self.id,
        })
        self.write({
            "zip_id": anexo.id,
            "montado_em": fields.Datetime.now(),
            "montado_por": self.env.user.id,
            "indice": indice,
        })
        # O índice lista NOMES DE ARQUIVO, que vêm de fora (anexo de
        # e-mail, upload). Dentro de `<pre>`, um "<" cru quebraria o
        # bloco inteiro (09/09/2026).
        self.message_post(body=Markup(_(
            "Pacote montado por %(quem)s.<br/><pre>%(indice)s</pre>"
        )) % {"quem": self.env.user.name, "indice": indice[:2000]})
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % anexo.id,
            "target": "self",
        }

    # ------------------------------------------------------------------
    def _gz_cabecalho_indice(self, inicio, fim):
        """Abre o índice com o estado do fechamento.

        Vem primeiro de propósito: quem abre o pacote precisa saber, na
        primeira linha, se ele foi montado sobre um mês conferido ou
        sobre um mês com pendências.
        """
        self.ensure_one()
        rotulo = dict(self._fields["mes"].selection).get(self.mes, "")
        linhas = [
            "ARQUIVO MENSAL — %s — %s/%s" % (
                self.company_id.name, rotulo, self.ano),
            "Período: %s a %s" % (
                inicio.strftime("%d/%m/%Y"), fim.strftime("%d/%m/%Y")),
            "Montado em %s por %s" % (
                fields.Datetime.now().strftime("%d/%m/%Y %H:%M"),
                self.env.user.name),
            "",
        ]
        fechamento = self.fechamento_id
        if not fechamento:
            linhas += [
                "FECHAMENTO",
                "  ATENÇÃO: não há registro de fechamento desta",
                "  competência. O pacote foi montado sem a conferência",
                "  que valida se todo o movimento do mês está lançado.",
                "",
            ]
        else:
            linhas.append("FECHAMENTO")
            linhas.append("  situação: %s" % dict(
                fechamento._fields["state"].selection).get(
                    fechamento.state, fechamento.state))
            if fechamento.pendencias_bloqueantes:
                linhas += [
                    "  ATENÇÃO: %s pendência(s) IMPEDEM o fechamento."
                    % fechamento.pendencias_bloqueantes,
                    "  O pacote foi montado assim mesmo, a pedido — mas",
                    "  o conteúdo pode estar incompleto. Confira a tela",
                    "  de Fechamento do Mês antes de enviar ao contador.",
                ]
            elif fechamento.pendencias_totais:
                linhas.append(
                    "  %s pendência(s) não bloqueante(s)."
                    % fechamento.pendencias_totais)
            else:
                linhas.append("  sem pendências.")
            linhas.append("")
        return linhas

    # ------------------------------------------------------------------
    def _gz_secao_notas(self, zf, inicio, fim, entrada=True):
        """XML e PDF das notas do período, e o que faltou.

        **A contagem é o ponto.** Um ZIP com 44 notas quando havia 47 é
        indistinguível de um completo — até a fiscalização. Aqui o
        índice diz quantas eram esperadas, quantas entraram, e nomeia as
        que ficaram com o motivo.

        O motivo mais comum tem solução conhecida: o XML só é liberado
        pela Receita depois da ciência, e a ação de lote resolve na tela
        de Notas de Entrada.
        """
        self.ensure_one()
        pasta = "01_notas_entrada" if entrada else "02_notas_saida"
        rotulo = _("NOTAS DE ENTRADA") if entrada else _("NOTAS DE SAÍDA")
        tipos = (("in_invoice", "in_refund") if entrada
                 else ("out_invoice", "out_refund"))

        faturas = self.env["account.move"].sudo().search([
            ("company_id", "=", self.company_id.id),
            ("move_type", "in", tipos),
            ("state", "=", "posted"),
            ("invoice_date", ">=", inicio),
            ("invoice_date", "<=", fim),
        ], order="invoice_date, name")

        incluidas, faltando = 0, []
        for fatura in faturas:
            arquivos = self._gz_arquivos_da_fatura(fatura, entrada)
            if not arquivos:
                faltando.append((fatura, _("sem XML nem PDF disponível")))
                continue
            for nome, conteudo in arquivos:
                zf.writestr("%s/%s" % (pasta, nome), conteudo)
            incluidas += 1
            # XML ausente numa nota de entrada tem causa conhecida e
            # solução conhecida — vale dizer as duas.
            if entrada and not any(n.endswith(".xml") for n, _c in arquivos):
                faltando.append(
                    (fatura, _("só PDF — XML pende de ciência na Receita")))

        linhas = [rotulo,
                  "  esperadas: %s    no pacote: %s" % (
                      len(faturas), incluidas)]
        if faltando:
            linhas.append("  RESSALVAS (%s):" % len(faltando))
            for fatura, motivo in faltando[:20]:
                linhas.append("    %-18s %-28s %s" % (
                    (fatura.name or "?")[:18],
                    (fatura.partner_id.display_name or "?")[:28],
                    motivo))
            if len(faltando) > 20:
                linhas.append("    ... e mais %s" % (len(faltando) - 20))
        elif faturas:
            linhas.append("  todas as notas entraram completas.")
        else:
            linhas.append("  nenhuma nota no período.")
        linhas.append("")
        return linhas

    def _gz_arquivos_da_fatura(self, fatura, entrada):
        """(nome, bytes) dos anexos fiscais de uma fatura.

        Busca em dois lugares porque as origens são diferentes: nota de
        SAÍDA guarda PDF e XML em campos próprios, preenchidos na
        emissão; nota de ENTRADA tem os arquivos vindos da Focus,
        anexados ao registro de nota recebida.
        """
        self.ensure_one()
        arquivos = []
        prefixo = (fatura.name or str(fatura.id)).replace("/", "-")

        # Saída: campos do gz_emissao_notas_focus.
        for campo, extensao in (("l10n_br_fiscal_pdf_id", "pdf"),
                                ("l10n_br_fiscal_xml_id", "xml")):
            anexo = getattr(fatura, campo, False)
            if anexo and anexo.raw:
                arquivos.append(("%s.%s" % (prefixo, extensao), anexo.raw))

        # Entrada: anexos do gz.nfe.recebida ligado a esta fatura.
        Recebida = self.env.get("gz.nfe.recebida")
        if entrada and Recebida is not None and not arquivos:
            nota = Recebida.sudo().search(
                [("move_id", "=", fatura.id)], limit=1)
            for campo, extensao in (("xml_id", "xml"), ("danfe_id", "pdf")):
                anexo = getattr(nota, campo, False) if nota else False
                if anexo and anexo.raw:
                    arquivos.append(
                        ("%s.%s" % (prefixo, extensao), anexo.raw))

        # Último recurso: qualquer anexo pendurado na própria fatura.
        if not arquivos:
            for anexo in self.env["ir.attachment"].sudo().search([
                    ("res_model", "=", "account.move"),
                    ("res_id", "=", fatura.id),
                    ("mimetype", "in", ("application/pdf", "text/xml",
                                        "application/xml")),
            ], limit=4):
                arquivos.append((anexo.name, anexo.raw))
        return arquivos

    # ------------------------------------------------------------------
    def _gz_secao_relatorios(self, zf, inicio, fim):
        """Livro-caixa, extrato, conciliação e balancete.

        Todos os quatro saem de dados que já existem — o razão das
        contas de caixa e banco, as linhas de extrato, o estado de
        conciliação e os saldos. Nenhum é coletado; todos são gerados.

        Vão como TEXTO e não PDF: o relatório em PDF do Odoo depende do
        wkhtmltopdf configurado e de um template por relatório, e um
        arquivo de texto que o contador abre em qualquer lugar resolve o
        mesmo problema. Se um dia precisar de PDF assinado, o caminho é
        gerar do mesmo dado.
        """
        self.ensure_one()
        linhas_indice = ["RELATÓRIOS"]

        for nome, gerador in (
                ("03_livro_caixa.txt", self._gz_livro_caixa),
                ("04_extrato_bancario.txt", self._gz_extrato),
                ("05_conciliacao.txt", self._gz_conciliacao),
                ("06_balancete.txt", self._gz_balancete),
        ):
            try:
                conteudo = gerador(inicio, fim)
                zf.writestr(nome, conteudo.encode("utf-8"))
                linhas_indice.append("  %s" % nome)
            except Exception as erro:
                # Um relatório que falha não pode derrubar o pacote: os
                # outros três e as notas continuam valendo, e a falta
                # fica registrada onde quem recebe vê.
                _logger.warning(
                    "Arquivo mensal: falha em %s (%s): %s",
                    nome, self.display_name, erro)
                linhas_indice.append(
                    "  %s — NÃO GERADO: %s" % (nome, str(erro)[:80]))
        linhas_indice.append("")
        return linhas_indice

    def _gz_livro_caixa(self, inicio, fim):
        """Razão das contas de caixa e banco no período.

        É o registro de entradas e saídas em dinheiro: cada movimento,
        com data, histórico, contrapartida e saldo corrente.
        """
        self.ensure_one()
        contas = self.env["account.account"].sudo().search([
            ("company_ids", "in", [self.company_id.id]),
            ("account_type", "=", "asset_cash"),
        ])
        linhas = ["LIVRO-CAIXA — %s" % self.company_id.name,
                  "Período: %s a %s" % (inicio, fim), ""]
        if not contas:
            return "\n".join(linhas + ["Nenhuma conta de caixa ou banco."])

        Item = self.env["account.move.line"].sudo()
        for conta in contas:
            itens = Item.search([
                ("account_id", "=", conta.id),
                ("date", ">=", inicio),
                ("date", "<=", fim),
                ("parent_state", "=", "posted"),
            ], order="date, id")
            saldo_inicial = sum(Item.search([
                ("account_id", "=", conta.id),
                ("date", "<", inicio),
                ("parent_state", "=", "posted"),
            ]).mapped("balance"))

            linhas += ["=" * 78,
                       "%s — %s" % (conta.code or "", conta.name),
                       "Saldo inicial: %s" % self._gz_moeda_txt(saldo_inicial),
                       "-" * 78,
                       "%-11s %-40s %13s %13s" % (
                           "DATA", "HISTÓRICO", "ENTRADA", "SAÍDA")]
            saldo = saldo_inicial
            for item in itens:
                saldo += item.balance
                linhas.append("%-11s %-40s %13s %13s" % (
                    item.date.strftime("%d/%m/%Y"),
                    (item.name or item.move_id.name or "")[:40],
                    self._gz_moeda_txt(item.debit) if item.debit else "",
                    self._gz_moeda_txt(item.credit) if item.credit else ""))
            linhas += ["-" * 78,
                       "Saldo final: %s" % self._gz_moeda_txt(saldo),
                       "Movimentos: %s" % len(itens), ""]
        return "\n".join(linhas)

    def _gz_extrato(self, inicio, fim):
        """Linhas de extrato bancário importadas no período."""
        self.ensure_one()
        Linha = self.env["account.bank.statement.line"].sudo()
        linhas_extrato = Linha.search([
            ("company_id", "=", self.company_id.id),
            ("date", ">=", inicio),
            ("date", "<=", fim),
        ], order="date, id")
        saida = ["EXTRATO BANCÁRIO — %s" % self.company_id.name,
                 "Período: %s a %s" % (inicio, fim),
                 "Linhas: %s" % len(linhas_extrato), "",
                 "%-11s %-46s %14s" % ("DATA", "HISTÓRICO", "VALOR"),
                 "-" * 78]
        for linha in linhas_extrato:
            saida.append("%-11s %-46s %14s" % (
                linha.date.strftime("%d/%m/%Y"),
                (linha.payment_ref or "")[:46],
                self._gz_moeda_txt(linha.amount)))
        return "\n".join(saida)

    def _gz_conciliacao(self, inicio, fim):
        """O que foi conciliado e o que ficou.

        A linha não conciliada é a informação útil: ela representa
        movimento bancário sem contrapartida contábil, e o mês não
        deveria fechar assim.
        """
        self.ensure_one()
        Linha = self.env["account.bank.statement.line"].sudo()
        base = [("company_id", "=", self.company_id.id),
                ("date", ">=", inicio), ("date", "<=", fim)]
        todas = Linha.search(base)
        pendentes = todas.filtered(lambda l: not l.is_reconciled)

        saida = ["RELATÓRIO DE CONCILIAÇÃO — %s" % self.company_id.name,
                 "Período: %s a %s" % (inicio, fim), "",
                 "Linhas no período:     %s" % len(todas),
                 "Conciliadas:           %s" % (len(todas) - len(pendentes)),
                 "NÃO conciliadas:       %s" % len(pendentes), ""]
        if pendentes:
            saida += ["Movimento bancário sem contrapartida contábil:",
                      "-" * 78]
            for linha in pendentes:
                saida.append("%-11s %-46s %14s" % (
                    linha.date.strftime("%d/%m/%Y"),
                    (linha.payment_ref or "")[:46],
                    self._gz_moeda_txt(linha.amount)))
        else:
            saida.append("Todo o movimento do período está conciliado.")
        return "\n".join(saida)

    def _gz_balancete(self, inicio, fim):
        """Saldo de cada conta com movimento no período."""
        self.ensure_one()
        Item = self.env["account.move.line"].sudo()
        itens = Item.search([
            ("company_id", "=", self.company_id.id),
            ("date", ">=", inicio), ("date", "<=", fim),
            ("parent_state", "=", "posted"),
        ])
        por_conta = {}
        for item in itens:
            chave = item.account_id
            atual = por_conta.setdefault(chave, [0.0, 0.0])
            atual[0] += item.debit
            atual[1] += item.credit

        saida = ["BALANCETE — %s" % self.company_id.name,
                 "Período: %s a %s" % (inicio, fim), "",
                 "%-18s %-34s %12s %12s" % (
                     "CÓDIGO", "CONTA", "DÉBITO", "CRÉDITO"),
                 "-" * 78]
        total_debito = total_credito = 0.0
        for conta in sorted(por_conta, key=lambda c: c.code or ""):
            debito, credito = por_conta[conta]
            total_debito += debito
            total_credito += credito
            saida.append("%-18s %-34s %12s %12s" % (
                (conta.code or "")[:18], (conta.name or "")[:34],
                self._gz_moeda_txt(debito), self._gz_moeda_txt(credito)))
        saida += ["-" * 78,
                  "%-53s %12s %12s" % (
                      "TOTAL", self._gz_moeda_txt(total_debito),
                      self._gz_moeda_txt(total_credito))]
        # Débito diferente de crédito num balancete significa lançamento
        # desbalanceado — que o Odoo não deveria permitir, mas conferir
        # custa uma linha e o silêncio custaria uma auditoria.
        if abs(total_debito - total_credito) > 0.01:
            saida.append("")
            saida.append("ATENÇÃO: débito e crédito não fecham. "
                         "Diferença de %s." % self._gz_moeda_txt(
                             total_debito - total_credito))
        return "\n".join(saida)

    def _gz_secao_atas(self, zf):
        """Atas e documentos que não nascem no sistema."""
        self.ensure_one()
        linhas = ["ATAS E DOCUMENTOS ANEXADOS"]
        if not self.ata_ids:
            linhas += ["  nenhum documento anexado a esta competência.",
                       ""]
            return linhas
        for anexo in self.ata_ids:
            if not anexo.raw:
                continue
            zf.writestr("07_atas/%s" % anexo.name, anexo.raw)
            linhas.append("  %s" % anexo.name)
        linhas.append("")
        return linhas

    @api.model
    def _gz_moeda_txt(self, valor):
        """Formato brasileiro, para leitura sem esforço."""
        # `{:,.2f}` e não `%,.2f`: o operador `%` do Python não aceita
        # vírgula como separador de milhar — isso é sintaxe de format().
        return "{:,.2f}".format(valor or 0.0).replace(
            ",", "@").replace(".", ",").replace("@", ".")
