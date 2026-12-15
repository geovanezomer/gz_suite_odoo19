# -*- coding: utf-8 -*-
"""Verificações que geram alertas, e o cron que as roda.

Só o que ``account`` oferece
----------------------------
As fontes aqui olham fatura, título e extrato. Módulos que possuem
modelos próprios acrescentam as suas sobrescrevendo ``_gz_fontes()`` —
mesma mecânica das verificações do fechamento, e pelo mesmo motivo: quem
é dono do modelo é quem sabe verificá-lo.

Por que um cron e não gatilhos
------------------------------
Quase tudo o que interessa ao financeiro é **ausência de ação**, não
evento: título que venceu e ninguém cobrou, prazo que está correndo,
extrato que ninguém conciliou. Ausência não dispara gatilho — só se
descobre olhando.

Os poucos casos que são evento de verdade (emissão rejeitada, alçada
excedida) chamam ``gz_emitir`` direto do ponto onde acontecem.

Frequência e silêncio
---------------------
O cron roda de hora em hora, e é a janela de silêncio de cada evento que
evita a repetição. Rodar raro para não incomodar seria resolver o
problema errado: o incômodo vem de repetir, não de verificar.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class GzAlerta(models.Model):
    _inherit = "gz.alerta"

    # ------------------------------------------------------------------
    # Fontes
    # ------------------------------------------------------------------
    @api.model
    def _gz_fontes(self, company):
        """Lista de alertas a emitir para esta empresa, agora.

        Cada item::

            {
                'codigo': 'titulos_vencendo_hoje',
                'titulo': '3 títulos vencem hoje',
                'mensagem': 'texto completo',
                'assinatura': 'chave de deduplicação',   # opcional
                'res_model': 'account.move',             # opcional
                'res_id': 42,                            # opcional
            }
        """
        alertas = []
        hoje = fields.Date.context_today(self)
        Move = self.env["account.move"].sudo()
        base = [("company_id", "=", company.id)]
        moeda = company.currency_id

        # ---- Contas a pagar vencendo hoje -----------------------------
        pagar_hoje = Move.search(base + [
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "=", hoje),
        ])
        if pagar_hoje:
            total = sum(abs(m.amount_residual) for m in pagar_hoje)
            alertas.append({
                "codigo": "contas_pagar_hoje",
                "titulo": _("%s título(s) a pagar vencem hoje") % len(
                    pagar_hoje),
                "mensagem": _(
                    "Vencem hoje %(n)s título(s), somando %(total)s.\n\n"
                    "%(lista)s"
                ) % {
                    "n": len(pagar_hoje),
                    "total": _valor(moeda, total),
                    "lista": "\n".join(
                        "• %s — %s — %s" % (
                            m.partner_id.display_name or "?",
                            m.name or "",
                            _valor(moeda, abs(m.amount_residual)))
                        for m in pagar_hoje[:10]),
                },
                # A assinatura inclui a data: o alerta de amanhã é outro
                # alerta, mesmo que os títulos sejam parecidos.
                "assinatura": "pagar_hoje|%s" % hoje,
            })

        # ---- Contas a pagar vencidas ----------------------------------
        pagar_vencidas = Move.search(base + [
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
        ])
        if pagar_vencidas:
            total = sum(abs(m.amount_residual) for m in pagar_vencidas)
            alertas.append({
                "codigo": "contas_pagar_vencidas",
                "titulo": _("%s título(s) a pagar em atraso") % len(
                    pagar_vencidas),
                "mensagem": _(
                    "Há %(n)s título(s) de fornecedor vencidos, somando "
                    "%(total)s. Atraso com fornecedor gera juros e, em "
                    "alguns casos, protesto."
                ) % {"n": len(pagar_vencidas), "total": _valor(moeda, total)},
                "assinatura": "pagar_vencidas|%s|%s" % (
                    len(pagar_vencidas), round(total, 2)),
            })

        # ---- Extrato sem conciliar por muitos dias --------------------
        limite = fields.Date.subtract(hoje, days=7)
        extrato = self.env["account.bank.statement.line"].sudo().search(
            base + [("is_reconciled", "=", False), ("date", "<=", limite)])
        if extrato:
            alertas.append({
                "codigo": "extrato_parado",
                "titulo": _("%s linha(s) de extrato sem conciliar há mais "
                            "de 7 dias") % len(extrato),
                "mensagem": _(
                    "Movimento bancário parado sem contrapartida. Quanto "
                    "mais tempo passa, mais difícil lembrar do que se "
                    "trata — e o saldo contábil segue divergente do "
                    "bancário."
                ),
                "assinatura": "extrato_parado|%s" % len(extrato),
            })

        # ---- Faturas de cliente paradas em rascunho -------------------
        limite_rascunho = fields.Date.subtract(hoje, days=3)
        rascunhos = Move.search(base + [
            ("move_type", "=", "out_invoice"),
            ("state", "=", "draft"),
            ("invoice_date", "<=", limite_rascunho),
        ])
        if rascunhos:
            total = sum(abs(m.amount_total) for m in rascunhos)
            alertas.append({
                "codigo": "faturamento_parado",
                "titulo": _("%s fatura(s) de cliente em rascunho há mais "
                            "de 3 dias") % len(rascunhos),
                "mensagem": _(
                    "Faturas prontas e não lançadas somando %(total)s. "
                    "Enquanto não são lançadas, não viram título, não "
                    "entram na cobrança e não aparecem no fluxo de caixa."
                ) % {"total": _valor(moeda, total)},
                "assinatura": "faturamento_parado|%s" % len(rascunhos),
            })

        alertas += self._gz_fontes_documentos(company)

        return alertas

    @api.model
    def _gz_fontes_documentos(self, company):
        """Documentos vencidos e a vencer.

        **Por que este alerta existe.** O cron recalcula o status, o
        campo mostra "vencido" e o contador soma — tudo numa tela que
        alguém precisa abrir e lembrar de olhar. Documento vencido
        descoberto na fiscalização é o mesmo que documento não
        controlado.

        **Dois níveis, e a diferença é de consequência.**

        FUNCIONÁRIO ATIVO com documento obrigatório vencido é exposição
        trabalhista: ASO vencido de CLT em atividade é autuação, e a
        multa não espera o próximo fechamento. Vai como CRÍTICO, que no
        `gz.alerta.evento` ignora janela de horário e dia útil.

        CONTATO com documento vencido é pendência de cadastro — importa,
        não é urgente. Vai como atenção, semanal.

        **O destinatário difere por natureza**, e é o que a operação
        pediu: documento de funcionário interessa ao RH e à
        administração; de contato, só à administração. A separação por
        CÓDIGO de evento é o que permite isso — cada `gz.alerta.evento`
        tem seus destinatários.
        """
        alertas = []
        Anexo = self.env["ir.attachment"].sudo()
        if "gz_status_validade" not in Anexo._fields:
            # O gz_addons não está instalado. A fonte simplesmente não
            # existe, em vez de quebrar a varredura inteira.
            return alertas

        hoje = fields.Date.context_today(self)
        limite = fields.Date.add(hoje, days=30)

        # ---- Funcionário: obrigatório vencido = crítico --------------
        if "hr.employee" in self.env:
            vencidos_rh = Anexo.search([
                ("res_model", "=", "hr.employee"),
                ("gz_status_validade", "=", "vencido"),
                ("gz_tipo_documento_id.obrigatorio", "=", True),
                ("company_id", "in", (company.id, False)),
            ])
            # Só de quem está ATIVO. Documento vencido de ex-funcionário
            # é histórico, não pendência — cobrá-lo ensinaria a ignorar
            # o alerta.
            pessoas = self.env["hr.employee"].sudo().browse(
                vencidos_rh.mapped("res_id")).exists().filtered("active")
            if pessoas:
                nomes = ", ".join(pessoas[:5].mapped("name"))
                if len(pessoas) > 5:
                    nomes += _(" e mais %s") % (len(pessoas) - 5)
                alertas.append({
                    "codigo": "documento_funcionario_vencido",
                    "titulo": _("%s funcionário(s) com documento "
                                "obrigatório vencido") % len(pessoas),
                    "mensagem": _(
                        "Documento obrigatório vencido em pessoal ATIVO: "
                        "%(nomes)s.\n\n"
                        "Documentação vencida de quem está em atividade "
                        "é exposição trabalhista — ASO, por exemplo, é "
                        "autuação na hora da fiscalização, não no "
                        "fechamento."
                    ) % {"nomes": nomes},
                    # A assinatura inclui a CONTAGEM: o alerta repete
                    # quando a situação piora, não quando o cron roda.
                    "assinatura": "doc_rh_vencido|%s" % len(pessoas),
                })

        # ---- Funcionário: a vencer em 30 dias = atenção --------------
        if "hr.employee" in self.env:
            a_vencer_rh = Anexo.search([
                ("res_model", "=", "hr.employee"),
                ("gz_data_validade", ">=", hoje),
                ("gz_data_validade", "<=", limite),
                ("gz_tipo_documento_id.obrigatorio", "=", True),
                ("company_id", "in", (company.id, False)),
            ])
            pessoas = self.env["hr.employee"].sudo().browse(
                a_vencer_rh.mapped("res_id")).exists().filtered("active")
            if pessoas:
                alertas.append({
                    "codigo": "documento_funcionario_vencendo",
                    "titulo": _("%s funcionário(s) com documento "
                                "vencendo em 30 dias") % len(pessoas),
                    "mensagem": _(
                        "Renovação a agendar: %(nomes)s.\n\n"
                        "Trinta dias é prazo para marcar exame e receber "
                        "o laudo sem a pessoa ficar irregular no meio."
                    ) % {"nomes": ", ".join(pessoas[:8].mapped("name"))},
                    "assinatura": "doc_rh_vencendo|%s" % len(pessoas),
                })

        # ---- Contato: vencido = atenção ------------------------------
        vencidos_contato = Anexo.search([
            ("res_model", "=", "res.partner"),
            ("gz_status_validade", "=", "vencido"),
            ("gz_tipo_documento_id.obrigatorio", "=", True),
            ("company_id", "in", (company.id, False)),
        ])
        if vencidos_contato:
            contatos = self.env["res.partner"].sudo().browse(
                vencidos_contato.mapped("res_id")).exists()
            if contatos:
                alertas.append({
                    "codigo": "documento_contato_vencido",
                    "titulo": _("%s contato(s) com documento vencido")
                    % len(contatos),
                    "mensagem": _(
                        "Documento obrigatório vencido no cadastro de: "
                        "%(nomes)s."
                    ) % {"nomes": ", ".join(contatos[:8].mapped(
                        "display_name"))},
                    "assinatura": "doc_contato_vencido|%s" % len(contatos),
                })

        return alertas

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    @api.model
    def _gz_cron_verificar(self):
        """Roda as fontes de todas as empresas e emite o que houver.

        Uma empresa que falhe não impede as demais — mesmo tratamento dos
        outros crons do portfólio.
        """
        emitidos = 0
        for company in self.env["res.company"].sudo().search([]):
            try:
                for item in self.with_company(company)._gz_fontes(company):
                    alerta = self.gz_emitir(
                        item["codigo"], item["titulo"], item["mensagem"],
                        assinatura=item.get("assinatura"),
                        company=company,
                        res_model=item.get("res_model"),
                        res_id=item.get("res_id"),
                    )
                    if alerta:
                        emitidos += 1
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ alertas: falha ao verificar %s: %s",
                    company.name, exc)
        if emitidos:
            _logger.info("GZ alertas: %s alerta(s) emitido(s).", emitidos)
        return True

    # ------------------------------------------------------------------
    # Resumo diário
    # ------------------------------------------------------------------
    @api.model
    def _gz_cron_resumo_diario(self):
        """Briefing da manhã: a posição em uma mensagem.

        Diferente dos alertas, o resumo é emitido **mesmo quando não há
        nada de errado** — e é justamente aí que ele vale, porque "tudo em
        ordem" também é informação que alguém precisa ter às oito da
        manhã sem abrir o sistema.

        Por isso não passa por janela de silêncio: a assinatura inclui a
        data, então cada dia é um resumo novo.
        """
        hoje = fields.Date.context_today(self)
        for company in self.env["res.company"].sudo().search([]):
            try:
                corpo = self.with_company(company)._gz_montar_resumo(company)
            except Exception as exc:  # noqa: BLE001
                _logger.warning("GZ alertas: falha no resumo de %s: %s",
                                company.name, exc)
                continue
            self.gz_emitir(
                "resumo_diario",
                _("Resumo financeiro — %s") % hoje.strftime("%d/%m/%Y"),
                corpo,
                assinatura="resumo|%s" % hoje,
                company=company,
            )
        return True

    @api.model
    def _gz_montar_resumo(self, company):
        hoje = fields.Date.context_today(self)
        Move = self.env["account.move"].sudo()
        base = [("company_id", "=", company.id), ("state", "=", "posted"),
                ("payment_state", "in", ("not_paid", "partial"))]
        moeda = company.currency_id

        def soma(dominio):
            registros = Move.search(dominio)
            return len(registros), sum(
                abs(m.amount_residual) for m in registros)

        n_receber_hoje, v_receber_hoje = soma(
            base + [("move_type", "=", "out_invoice"),
                    ("invoice_date_due", "=", hoje)])
        n_pagar_hoje, v_pagar_hoje = soma(
            base + [("move_type", "=", "in_invoice"),
                    ("invoice_date_due", "=", hoje)])
        n_receber_atraso, v_receber_atraso = soma(
            base + [("move_type", "=", "out_invoice"),
                    ("invoice_date_due", "<", hoje)])
        n_pagar_atraso, v_pagar_atraso = soma(
            base + [("move_type", "=", "in_invoice"),
                    ("invoice_date_due", "<", hoje)])

        linhas = [
            _("*%s*") % company.name,
            "",
            _("*Hoje*"),
            _("A receber: %(n)s título(s) — %(v)s") % {
                "n": n_receber_hoje, "v": _valor(moeda, v_receber_hoje)},
            _("A pagar: %(n)s título(s) — %(v)s") % {
                "n": n_pagar_hoje, "v": _valor(moeda, v_pagar_hoje)},
            _("Saldo do dia: %s") % _valor(
                moeda, v_receber_hoje - v_pagar_hoje),
            "",
            _("*Em atraso*"),
            _("A receber: %(n)s — %(v)s") % {
                "n": n_receber_atraso, "v": _valor(moeda, v_receber_atraso)},
            _("A pagar: %(n)s — %(v)s") % {
                "n": n_pagar_atraso, "v": _valor(moeda, v_pagar_atraso)},
        ]

        extras = self._gz_resumo_extras(company)
        if extras:
            linhas += ["", _("*Pendências*")] + extras

        return "\n".join(linhas)

    @api.model
    def _gz_resumo_extras(self, company):
        """Linhas adicionais do resumo, acrescentadas por outros módulos."""
        return []


def _valor(moeda, valor):
    return "%s %s" % (moeda.symbol or "", "{:,.2f}".format(
        float(valor or 0)).replace(",", "X").replace(".", ",").replace(
            "X", "."))
