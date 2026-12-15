# -*- coding: utf-8 -*-
"""Cancelar e limpar lançamentos, decidindo o caminho sozinho.

O problema
----------
Corrigir um lançamento errado no Odoo são quatro passos: estornar, achar
o estorno, cancelar os dois, e aí sim refazer. Em outros sistemas é um
clique. A diferença não é capricho do Odoo — é escrituração contábil.

Mas o operador não deveria precisar saber disso.

O que esta ação faz
-------------------
Uma única opção no menu Ações que decide pelo estado de cada documento:

**Rascunho** — apaga de verdade. Nunca foi escriturado, some sem rastro,
e está tudo certo.

**Postado** — estorna e cancela os dois. O saldo fica zerado e o
documento some das listas de aberto.

Por que postado não pode simplesmente sumir
-------------------------------------------
A numeração sequencial dos diários não pode ter buracos. Um diário com
lançamentos 1, 2, 4, 5 é indício de fraude, e é a primeira coisa que uma
auditoria procura.

O estorno resolve: o valor zera, mas a trilha permanece — mostrando que
houve um lançamento e que foi anulado. É o mais próximo de "nunca
existiu" que a contabilidade permite, e a mensagem final diz isso ao
operador em vez de deixá-lo achar que sumiu.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_gz_cancelar_e_limpar(self):
        """Remove os documentos selecionados pelo caminho possível.

        Não pergunta ao operador se deve apagar ou estornar: essa é uma
        distinção contábil, e quem está corrigindo um erro de digitação
        não deveria precisar conhecê-la.
        """
        if not self:
            raise UserError(_("Selecione ao menos um documento."))

        impedidos = self._gz_verificar_impedimentos()
        if impedidos:
            raise UserError(_(
                "Não é possível limpar estes documentos:\n\n%s\n\n"
                "Resolva os pontos acima e tente de novo."
            ) % "\n".join("• %s" % i for i in impedidos))

        rascunhos = self.filtered(lambda m: m.state == "draft")
        postados = self.filtered(lambda m: m.state == "posted")
        cancelados = self.filtered(lambda m: m.state == "cancel")

        apagados = estornados = 0
        falhas = []

        # Postados primeiro: o estorno cria documentos novos, e fazer isso
        # depois de apagar rascunhos evita que a contagem se confunda.
        hoje = fields.Date.context_today(self)
        for move in postados:
            # savepoint por documento.
            #
            # O except abaixo isola a falha de UM lançamento para os
            # demais seguirem — desenho correto. Mas sem savepoint, um
            # erro de BANCO (aqui: nome duplicado violando
            # account_move_unique_name_latam) deixa a transação em estado
            # abortado, e TODA operação seguinte falha com
            #
            #   InFailedSqlTransaction: current transaction is aborted
            #
            # O sintoma engana: o log culpa o segundo documento, o
            # terceiro, o quarto — quando o problema foi só no primeiro.
            # Foi o que quatro testes deste arquivo mostraram.
            try:
                with self.env.cr.savepoint():
                    estorno = self._gz_estornar_pelo_wizard(move, hoje)
                    if not estorno:
                        falhas.append(_("%s: o estorno não foi criado.")
                                      % (move.name or move.id))
                        continue

                    self._gz_completar_documento_fiscal(move, estorno)
                    if estorno.state == "draft":
                        estorno.action_post()

                    # Conciliar o par: sem isso os dois ficam em aberto e
                    # continuam nas listas de a pagar e a receber, que é
                    # o oposto do que a ação promete.
                    self._gz_conciliar_par(move, estorno)
                    estornados += 1
            except Exception as exc:  # noqa: BLE001
                falhas.append("%s: %s" % (move.name or move.id, str(exc)[:110]))
                _logger.warning(
                    "GZ limpar: falha ao estornar %s — %s", move.name, exc)

        # Cancelados e rascunhos podem ser apagados de verdade.
        removiveis = rascunhos | cancelados
        for move in removiveis:
            nome = move.name or str(move.id)
            try:
                if move.state == "posted":
                    continue
                move.with_context(force_delete=True).unlink()
                apagados += 1
            except Exception as exc:  # noqa: BLE001
                falhas.append("%s: %s" % (nome, str(exc)[:90]))
                _logger.warning(
                    "GZ limpar: falha ao apagar %s — %s", nome, exc)

        return self._gz_resultado_limpeza(apagados, estornados, falhas)

    def _gz_estornar_pelo_wizard(self, move, hoje):
        """Estorna usando o wizard nativo do Odoo.

        Três tentativas anteriores chamaram ``_reverse_moves`` direto e
        falharam com "A data da Conta/Reembolso é obrigatória". A razão:
        esse método é a camada de baixo, e não preenche o que uma nota de
        crédito precisa — o ``invoice_date`` passado no dicionário é
        ignorado, porque o Odoo o recalcula internamente.

        O caminho oficial é o wizard ``account.move.reversal``, que é o
        mesmo que roda quando alguém clica em "Estornar" no formulário.
        Ele monta os valores corretos para cada tipo de documento.

        Confirmado no código do Odoo 19 (addons/account/tests/common.py,
        método _reverse_invoice), que usa exatamente este padrão.
        """
        valores = {"journal_id": move.journal_id.id}

        Reversal = self.env["account.move.reversal"]
        # date e reason nem sempre existem com esses nomes entre versões.
        if "date" in Reversal._fields:
            valores["date"] = move.date or move.invoice_date or hoje
        if "reason" in Reversal._fields:
            valores["reason"] = _("Cancelado e limpo")
        if "date_mode" in Reversal._fields:
            valores["date_mode"] = "custom"

        wizard = Reversal.with_context(
            active_model="account.move",
            active_ids=move.ids,
        ).create(valores)

        resultado = wizard.reverse_moves()

        # O wizard devolve uma ação com res_id, ou res_ids em lote.
        ids = []
        if isinstance(resultado, dict):
            if resultado.get("res_id"):
                ids = [resultado["res_id"]]
            elif resultado.get("domain"):
                for condicao in resultado["domain"]:
                    if (isinstance(condicao, (list, tuple))
                            and condicao[0] == "id"):
                        ids = condicao[2]
                        break
        if not ids:
            # Último recurso: procura pelo vínculo, que o Odoo sempre grava.
            return self.search(
                [("reversed_entry_id", "=", move.id)], limit=1)
        return self.browse(ids)

    def _gz_completar_documento_fiscal(self, move, estorno):
        """Herda o número/tipo de documento do original para o estorno.

        Sem isto o estorno de fatura de FORNECEDOR não postava em base
        brasileira: o l10n_latam_invoice_document exige
        l10n_latam_document_number nas compras — a nota vem de terceiro
        e o Odoo não pode numerá-la —, e o wizard de reversão não
        preenche esse campo.

        O sintoma era pior que a falha: o except de cima registrava
        "falha ao estornar", a fatura permanecia postada e em aberto, e
        a ação relatava sucesso parcial. Encontrado pela suíte —
        test_postado_fica_zerado acusou saldo de 500,00 onde deveria
        haver zero.

        O número recebe sufixo "-E" (ver o comentário abaixo): a
        primeira versão copiava o número igual, por entender que a nota
        de crédito referencia o mesmo documento do fornecedor. É
        defensável em contabilidade, mas viola a unicidade que o
        l10n_latam impõe sobre (name, parceiro, tipo, empresa) — e o
        estorno simplesmente não era criado.

        Guardado por hasattr: sem a localização latino-americana os
        campos não existem e o método não faz nada.
        """
        if "l10n_latam_document_number" not in estorno._fields:
            return
        vals = {}
        if not estorno.l10n_latam_document_number \
                and move.l10n_latam_document_number:
            # Sufixo "-E": o número do estorno NÃO pode ser igual ao da
            # original.
            #
            # l10n_latam_document_number é campo COMPUTADO com inverse —
            # escrever nele grava em `name`. Copiar o número da nota
            # fazia o estorno nascer com o mesmo name, mesmo parceiro e
            # mesmo tipo, violando
            #
            #   account_move_unique_name_latam
            #     (name, commercial_partner_id,
            #      l10n_latam_document_type_id, company_id)
            #
            # O estorno falhava, a fatura permanecia postada e em aberto,
            # e a ação relatava sucesso parcial — o mesmo sintoma que
            # este método veio corrigir, por outro caminho.
            #
            # O sufixo mantém a rastreabilidade (dá para ver de que nota
            # veio) sem fingir que a nota de crédito É o documento do
            # fornecedor. O vínculo formal continua em
            # reversed_entry_id, que é onde o Odoo o guarda.
            vals["l10n_latam_document_number"] = "%s-E" % (
                move.l10n_latam_document_number)
        if "l10n_latam_document_type_id" in estorno._fields \
                and not estorno.l10n_latam_document_type_id \
                and move.l10n_latam_document_type_id:
            vals["l10n_latam_document_type_id"] = \
                move.l10n_latam_document_type_id.id
        if vals:
            estorno.write(vals)

    def _gz_conciliar_par(self, original, estorno):
        """Casa as linhas do documento com as do seu estorno.

        Sem isso os dois ficam em aberto e continuam aparecendo nas listas
        de a pagar e a receber — exatamente o que a ação promete resolver.

        Agrupa por conta porque é assim que a conciliação funciona: só se
        concilia débito com crédito da MESMA conta, e um documento pode
        ter linhas em várias.
        """
        contas = {}
        for linha in (original.line_ids | estorno.line_ids):
            if linha.reconciled or not linha.account_id.reconcile:
                continue
            contas.setdefault(linha.account_id.id, self.env["account.move.line"])
            contas[linha.account_id.id] |= linha

        for linhas in contas.values():
            if len(linhas) < 2:
                continue
            try:
                linhas.reconcile()
            except Exception as exc:  # noqa: BLE001
                _logger.info(
                    "GZ limpar: não foi possível conciliar o par de %s "
                    "(%s). O estorno existe e o efeito contábil está "
                    "correto; só a baixa não ocorreu.",
                    original.name, exc)

    # ------------------------------------------------------------------
    # Proteções
    # ------------------------------------------------------------------
    def _gz_verificar_impedimentos(self):
        """O que precisa ser resolvido antes.

        Recusar com a razão é melhor que estornar pela metade e deixar o
        operador com um estado que ele não sabe desfazer.
        """
        impedimentos = []

        for move in self:
            nome = move.name or _("(rascunho)")

            # Conciliação bancária: desfazer aqui deixaria a linha do
            # extrato órfã, e a conciliação teria de ser refeita sem que
            # ninguém soubesse por quê.
            linhas_conciliadas = move.line_ids.filtered(
                lambda l: l.reconciled or l.matched_debit_ids
                or l.matched_credit_ids)
            if linhas_conciliadas and move.state == "posted":
                impedimentos.append(_(
                    "%s: tem lançamento conciliado. Desfaça a conciliação "
                    "antes."
                ) % nome)
                continue

            # Documento fiscal autorizado não se apaga: existe na
            # prefeitura, e o lançamento é o espelho dele.
            #
            # **Esta proteção nunca funcionou.** O campo se chama
            # `l10n_br_fiscal_state`, não `l10n_br_fiscal_doc_status`, e
            # os valores são `authorized`/`cancelled` — não
            # `autorizado`. O `getattr` devolvia False para sempre, a
            # comparação nunca batia, e **notas autorizadas passavam
            # pela limpeza sem impedimento**.
            #
            # Sem erro, sem aviso: exatamente o defeito que um
            # `getattr` com default esconde quando o nome está errado.
            situacao = move.l10n_br_fiscal_state \
                if "l10n_br_fiscal_state" in move._fields else False
            if situacao in ("authorized", "cancelled"):
                impedimentos.append(_(
                    "%(nome)s: tem nota fiscal com status '%(sit)s'. O "
                    "documento existe na prefeitura e o lançamento é o "
                    "espelho dele — apagar aqui deixaria a nota órfã na "
                    "contabilidade.\n\nCancele a nota primeiro, se for "
                    "o caso."
                ) % {"nome": nome, "sit": situacao})
                continue

            # Datas de bloqueio pelo método NATIVO.
            #
            # A primeira versão olhava um campo só — fiscalyear_lock_date —
            # e teria deixado passar quatro outros: bloqueio de venda, de
            # compra, de imposto e o hard lock.
            #
            # _get_lock_date_violations verifica todos de uma vez, e é o
            # mesmo que o _check_fiscal_lock_dates do account usa. Herdar
            # dele significa que uma trava nova do Odoo passa a valer aqui
            # sem ninguém precisar lembrar.
            violacoes = self._gz_bloqueios(move)
            if violacoes:
                impedimentos.append(_(
                    "%s: a data %s está em período bloqueado (%s)."
                ) % (nome, move.date, violacoes))
                continue

            # getattr, não acesso direto: `payment_id` não existe em
            # account.move no Odoo 19 — o vínculo mudou de lado, e o
            # campo só aparece quando o módulo de pagamentos o declara.
            #
            # Foi o que quebrou a primeira versão desta ação. A linha
            # acima, do l10n_br_fiscal_doc_status, já usava getattr pelo
            # mesmo motivo; esta não usava por descuido.
            pagamento = getattr(move, "payment_id", False) or getattr(
                move, "origin_payment_id", False)
            if pagamento and getattr(pagamento, "state", "") in (
                    "paid", "in_process"):
                impedimentos.append(_(
                    "%s: pagamento já registrado. Cancele o pagamento "
                    "primeiro."
                ) % nome)

        return impedimentos

    def _gz_bloqueios(self, move):
        """Datas de bloqueio que impedem mexer neste documento.

        Delega ao ``_get_lock_date_violations`` do account, que cobre os
        cinco tipos de trava. Se o método não existir na versão, cai para
        a verificação simples — melhor uma trava conferida que nenhuma.
        """
        empresa = move.company_id
        if hasattr(empresa, "_get_lock_date_violations"):
            try:
                journal = move.journal_id
                violacoes = empresa._get_lock_date_violations(
                    move.date,
                    fiscalyear=True,
                    sale=bool(journal) and journal.type == "sale",
                    purchase=bool(journal) and journal.type == "purchase",
                    tax=False,
                    hard=True,
                )
                if violacoes:
                    formatador = getattr(
                        self.env["res.company"], "_format_lock_dates", None)
                    return (formatador(violacoes) if formatador
                            else _("trava de período"))
                return ""
            except Exception as exc:  # noqa: BLE001
                _logger.info(
                    "GZ limpar: _get_lock_date_violations indisponível "
                    "(%s). Usando a verificação simples.", exc)

        bloqueio = (getattr(empresa, "fiscalyear_lock_date", False)
                    or getattr(empresa, "hard_lock_date", False))
        if bloqueio and move.date and move.date <= bloqueio:
            return _("bloqueado até %s") % bloqueio
        return ""

    # ------------------------------------------------------------------
    # Retorno
    # ------------------------------------------------------------------
    def _gz_resultado_limpeza(self, apagados, estornados, falhas):
        """Diz o que aconteceu, sem esconder a diferença entre os dois.

        "3 apagados e 2 estornados" é mais honesto que "5 removidos": o
        operador precisa saber que os estornados continuam aparecendo na
        contabilidade, senão vai procurá-los depois achando que sumiram.
        """
        partes = []
        if apagados:
            partes.append(_("%s apagado(s) definitivamente") % apagados)
        if estornados:
            partes.append(_("%s estornado(s) e cancelado(s)") % estornados)
        if not partes:
            partes.append(_("nenhum documento foi alterado"))

        mensagem = _("Resultado: %s.") % ", ".join(partes)

        if estornados:
            mensagem += _(
                "\n\nOs estornados continuam visíveis na contabilidade, com "
                "saldo zero. Documento postado não pode ser apagado: a "
                "numeração dos diários não pode ter buracos, e isso é o que "
                "uma auditoria procura primeiro."
            )
        if falhas:
            mensagem += _("\n\nNão foi possível processar:\n%s") % "\n".join(
                "• %s" % f for f in falhas[:5])

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Cancelar e limpar"),
                "message": mensagem,
                "type": "warning" if falhas else "success",
                "sticky": bool(falhas or estornados),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
