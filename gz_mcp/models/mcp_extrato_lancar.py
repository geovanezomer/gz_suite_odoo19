# -*- coding: utf-8 -*-
"""Lançar a contrapartida a partir da linha do extrato.

**O caso de uso, nas palavras de quem opera:** você está conciliando o
extrato, e no meio aparece uma linha que não corresponde a lançamento
nenhum — o sócio sacou dinheiro, alguém antecipou um pagamento, houve um
adiantamento que ninguém avisou.

O caminho "certo" seria sair, criar o lançamento manual, voltar e
reconciliar. Na prática ninguém faz isso: interrompe a conciliação
inteira por causa de uma linha, e quando se volta já se perdeu o fio.

Aqui a linha vira lançamento **no lugar**, já conciliada, e a resposta
devolve as próximas pendentes para continuar de onde parou.

## Como funciona, e uma premissa que precisei corrigir

A primeira versão tentava **reclassificar** a linha transitória do
lançamento que o extrato já cria, sem gerar `account.move` novo.
Parecia elegante — e não funciona: `_synchronize_from_moves` reconstrói
as linhas a partir da `account.bank.statement.line` e recria a
transitória. Duas execuções da suíte mostraram isso.

A premissa também estava errada quanto ao mercado. O Xero cria uma
transação **Spend Money** no "Create"; o QuickBooks cria uma **Expense**
no "Categorize". Os dois criam registro. Eu tinha inventado um caminho
mais esperto que o de todo mundo, e o Odoo resistiu pela mesma razão que
eles não fazem assim.

O caminho adotado espelha o `_gz_aplicar_conciliacao`, que funciona e
tem testes passando: cria um lançamento com a conta escolhida de um lado
e a **mesma conta transitória** do outro, posta, e concilia as duas
transitórias.

É a operação normal de conciliação — só que contra um lançamento que
acabamos de criar, em vez de um título preexistente. A duplicidade
continua impossível, agora por outro motivo: a conciliação casa as duas
pernas, e uma linha já conciliada é recusada na fase de aplicação.

## Rateio

A mesma linha pode virar mais de uma conta — um saque que foi parte
retirada de sócio, parte despesa. A transitória é dividida em N linhas
cujo total precisa bater com o valor do extrato, conferido antes de
gravar.
"""
import logging

from odoo import Command, _, api, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolExtratoLancar(models.Model):
    _inherit = "ai.tool"

    @gz_mcp_tool("extrato_lancar")
    def _gz_extrato_lancar(self, params):
        """Transforma a linha do extrato em lançamento, já conciliado."""
        token = params.get("token")
        if token:
            return self._gz_extrato_lancar_aplicar(token)
        return self._gz_extrato_lancar_planejar(params)

    # ── Fase 1: planejar ─────────────────────────────────────────────

    def _gz_extrato_lancar_planejar(self, params):
        """Mostra o que será gravado e sugere a conta.

        A sugestão vem da `gz.conta.memoria`, a mesma que alimenta o
        `conta_sugerir`. Tarifa com a descrição do mês passado já chega
        com a conta preenchida — e é o tipo de linha que mais aparece.
        """
        linha = self._gz_linha_do_extrato(params)
        suspensa = self._gz_linha_suspensa(linha)
        if not suspensa:
            raise UserError(_(
                "A linha '%s' não tem valor pendente — pode já estar "
                "conciliada."
            ) % (linha.payment_ref or linha.id))

        valor = abs(float(linha.amount))
        sentido = _("entrada") if linha.amount > 0 else _("saída")

        rateio = self._gz_normalizar_rateio(params, valor)
        sugestao = self._gz_sugerir_conta(linha) if not rateio else {}

        plano = self.env["gz.mcp.plano"].gz_criar(
            operacao="extrato_lancar",
            modelo="account.bank.statement.line",
            res_ids=[linha.id],
            valores={"rateio": rateio,
                     "partner_id": params.get("partner_id"),
                     "descricao": params.get("descricao") or ""},
            resumo=_("lançar linha de extrato %s") % linha.id,
        )

        resultado = {
            "plano": True,
            "statement_line_id": linha.id,
            "data": str(linha.date),
            "descricao_extrato": linha.payment_ref or "",
            "valor": round(valor, 2),
            "sentido": sentido,
            "diario": linha.journal_id.name,
            "lancamento": rateio or None,
            "token": plano.token,
            "expira_em": plano.expira_em,
            "nada_foi_gravado": True,
            "explicacao": _(
                "Isto NÃO cria lançamento novo. A linha do extrato já tem "
                "um, com uma conta transitória à espera de classificação — "
                "o que muda é para onde essa transitória aponta. Por isso "
                "a partida dobrada fecha por construção e não há "
                "duplicidade possível."),
        }
        if sugestao:
            resultado["conta_sugerida"] = sugestao
            resultado["aviso"] = _(
                "Conta sugerida pela memória (%(n)s ocorrência[s]): %(c)s. "
                "Confirme antes de aplicar — sugestão é palpite informado, "
                "não decisão."
            ) % {"n": sugestao.get("ocorrencias", 0),
                 "c": sugestao.get("conta", "")}
        if not rateio:
            resultado["falta_informar"] = _(
                "Informe 'conta' (código) ou 'linhas' para rateio, e "
                "chame de novo para obter o token.")
            resultado.pop("token", None)
            resultado.pop("expira_em", None)
            plano.gz_marcar_falha(_("plano sem conta informada"))
        return resultado

    def _gz_normalizar_rateio(self, params, valor_extrato):
        """Uma conta, ou várias, com o total conferido antes de gravar.

        Divergência de centavos aqui vira lançamento desbalanceado que o
        Odoo recusa no meio da gravação, com mensagem sobre a linha que
        sobrou. Conferir antes permite dizer a diferença exata.
        """
        linhas = params.get("linhas")
        if not linhas:
            conta = params.get("conta") or params.get("account_id")
            if not conta:
                return []
            linhas = [{"conta": params.get("conta"),
                       "account_id": params.get("account_id"),
                       "valor": valor_extrato,
                       "descricao": params.get("descricao") or ""}]

        saida, total = [], 0.0
        for i, item in enumerate(linhas, start=1):
            conta = self._gz_conta_do_rateio(item, i)
            parcela = abs(float(item.get("valor") or 0.0)) or valor_extrato
            total += parcela
            saida.append({
                "account_id": conta.id,
                "conta": conta.code,
                "nome_conta": conta.name,
                "valor": round(parcela, 2),
                "descricao": item.get("descricao") or "",
                "partner_id": item.get("partner_id"),
                "analytic_distribution": item.get("analytic_distribution"),
            })

        if round(total, 2) != round(valor_extrato, 2):
            raise UserError(_(
                "O rateio soma %(t).2f e a linha do extrato é de "
                "%(v).2f — diferença de %(d).2f.\n\nNada foi gravado."
            ) % {"t": total, "v": valor_extrato,
                 "d": round(total - valor_extrato, 2)})
        return saida

    def _gz_conta_do_rateio(self, item, indice):
        Conta = self._gz_env("account.account", "read")
        if item.get("account_id"):
            conta = Conta.browse(int(item["account_id"])).exists()
            if conta:
                return conta
        codigo = (item.get("conta") or "").strip()
        if not codigo:
            raise UserError(_(
                "Linha %s do rateio: informe 'conta' (código) ou "
                "'account_id'.") % indice)
        conta = Conta.search([("code", "=", codigo)], limit=1)
        if conta:
            return conta
        vizinhas = Conta.search([("code", "=like", codigo[:3] + "%")], limit=5)
        raise UserError(_(
            "Conta '%(c)s' não existe.\n\nCódigos parecidos: %(v)s"
        ) % {"c": codigo,
             "v": ", ".join("%s (%s)" % (x.code, x.name) for x in vizinhas)
                  or _("nenhum")})

    def _gz_sugerir_conta(self, linha):
        """Palpite da memória, pela descrição do extrato."""
        if "gz.conta.memoria" not in self.env:
            return {}
        try:
            parceiro = linha.partner_id or self._gz_adivinhar_parceiro(linha)
            return self.env["gz.conta.memoria"].sudo().gz_sugerir(
                parceiro,
                descricao=linha.payment_ref or "",
                move_type=("in_invoice" if linha.amount < 0
                           else "out_invoice"),
                company=linha.company_id,
            ) or {}
        except Exception:  # noqa: BLE001
            _logger.debug("GZ extrato: memória de contas indisponível",
                          exc_info=True)
            return {}

    # ── Fase 2: aplicar ──────────────────────────────────────────────

    def _gz_extrato_lancar_aplicar(self, token):
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="extrato_lancar")
        # Contexto de empresa DO PLANO, nao da sessao — ver
        # `_gz_modelo_do_plano` em mcp_lote.py. Linha de extrato e
        # sempre de uma empresa; sem isto o aplicar falha por acesso
        # quando o token foi emitido para uma filial.
        StLine = self._gz_env("account.bank.statement.line", "update")
        if plano.company_id:
            StLine = StLine.with_context(
                allowed_company_ids=[plano.company_id.id],
            ).with_company(plano.company_id)
        linha = StLine.browse(plano.gz_ids[0]).exists()
        if not linha:
            plano.gz_marcar_falha("linha sumiu")
            raise UserError(_("A linha de extrato já não existe."))

        suspensa = self._gz_linha_suspensa(linha)
        if not suspensa:
            plano.gz_marcar_falha("já conciliada")
            raise UserError(_(
                "A linha já foi conciliada entre o planejamento e agora. "
                "Nada foi gravado."))

        valores = plano.gz_valores
        rateio = valores.get("rateio") or []
        if not rateio:
            plano.gz_marcar_falha("sem rateio")
            raise UserError(_("O plano não tem conta informada."))

        self._gz_verificar_alcada(
            abs(float(linha.amount)),
            _("Lançamento a partir do extrato: %s") % (
                linha.payment_ref or linha.id),
            documento=linha.move_id or linha,
            detalhes={_("Data"): str(linha.date),
                      _("Valor"): "%.2f" % abs(float(linha.amount)),
                      _("Contas"): ", ".join(r["conta"] for r in rateio)},
        )

        try:
            self._gz_reclassificar(linha, suspensa, rateio,
                                   valores.get("partner_id"))
        except Exception as exc:  # noqa: BLE001
            plano.gz_marcar_falha(exc)
            raise UserError(_(
                "Falha ao lançar: %s\n\nA operação foi revertida inteira "
                "— nada foi gravado."
            ) % str(exc)[:400]) from exc

        self._gz_aprender_conta(linha, rateio)
        resultado = {
            "aplicado": True,
            "statement_line_id": linha.id,
            "move_id": linha.move_id.id,
            "lancamento": linha.move_id.name,
            "contas": [r["conta"] for r in rateio],
            "valor": round(abs(float(linha.amount)), 2),
            "conciliado": True,
            **self._gz_bloco_empresas(),
            "proximas_pendentes": self._gz_proximas_pendentes(linha),
            "aviso": _(
                "Linha classificada e conciliada. Siga com as próximas "
                "listadas acima — a conciliação não foi interrompida."),
        }
        plano.gz_marcar_aplicado(resultado)
        return resultado

    def _gz_reclassificar(self, linha, suspensa, rateio, partner_id):
        """Classifica a linha DENTRO do próprio lançamento do extrato.

        B21 (09/10/2026). A ferramenta dizia "não cria lançamento novo" —
        e criava: uma contrapartida em Diversos, casada pela transitória.
        Eram dois lançamentos para um fato só, e o Caminho do Dinheiro
        tinha de seguir a conciliação para achar a natureza.

        A tentativa antiga de editar o lançamento do extrato falhou porque
        `_synchronize_from_moves` recriava a transitória. O caminho que o
        Odoo 19 aceita — o mesmo do widget de conciliação — é trocar a
        linha transitória pela contrapartida com `Command.update` no
        lançamento, sob `skip_readonly_check`: a linha de liquidez não
        muda, e a sincronização aceita as "outras linhas". Conferido
        numa base Odoo 19 antes de escrever.
        """
        sinal = 1 if linha.amount > 0 else -1
        total = round(sum(float(item["valor"]) for item in rateio), 2)
        if abs(total - round(abs(float(linha.amount)), 2)) >= 0.005:
            raise UserError(_(
                "O rateio soma %(t).2f e a linha do extrato vale %(v).2f. "
                "Ajuste os valores para fecharem."
            ) % {"t": total, "v": abs(float(linha.amount))})

        comandos = []
        for n, item in enumerate(rateio):
            base = linha._prepare_move_line_default_vals(
                counterpart_account_id=int(item["account_id"]))[1]
            fracao = float(item["valor"]) / total if total else 1.0
            valor = float(item["valor"])
            vals = dict(base)
            vals.update({
                "account_id": int(item["account_id"]),
                "name": item.get("descricao") or linha.payment_ref or "",
                # Entrada no banco: a contrapartida é CRÉDITO (receita,
                # ou redução de um direito). Saída: débito.
                "debit": valor if sinal < 0 else 0.0,
                "credit": valor if sinal > 0 else 0.0,
                "amount_currency": base.get("amount_currency", 0.0) * fracao,
            })
            vals.pop("balance", None)
            if item.get("partner_id") or partner_id:
                vals["partner_id"] = int(item.get("partner_id") or partner_id)
            if item.get("analytic_distribution"):
                vals["analytic_distribution"] = {
                    str(k): float(v)
                    for k, v in item["analytic_distribution"].items()}
            comandos.append(Command.update(suspensa.id, vals) if n == 0
                            else Command.create(vals))

        linha.move_id.with_context(skip_readonly_check=True).write(
            {"line_ids": comandos})
        linha.invalidate_recordset(["is_reconciled"])
        if not linha.is_reconciled:
            raise UserError(_(
                "A linha não ficou conciliada depois de classificada. "
                "Nada foi gravado."))
        return linha.move_id

    def _gz_diario_do_lancamento_extrato(self, linha):
        """Diário da contrapartida.

        O de tipo 'general' da empresa, não o do banco: a contrapartida
        é um lançamento de ajuste, e misturá-la ao diário bancário
        embaralharia a apuração daquele diário.
        """
        diario = self.env["account.journal"].search([
            ("type", "=", "general"),
            ("company_id", "=", linha.company_id.id)], limit=1)
        if not diario:
            raise UserError(_(
                "A empresa %s não tem diário do tipo 'Diversos', "
                "necessário para o lançamento de contrapartida."
            ) % linha.company_id.name)
        return diario

    def _gz_aprender_conta(self, linha, rateio):
        """Registra a classificação para sugerir da próxima vez.

        Só aprende de rateio simples: uma linha dividida entre três
        contas não descreve um padrão repetível, e gravá-la ensinaria o
        sistema a sugerir a primeira conta para tudo.
        """
        if len(rateio) != 1 or "gz.conta.memoria" not in self.env:
            return
        try:
            parceiro = linha.partner_id or self._gz_adivinhar_parceiro(linha)
            if not parceiro:
                return
            self.env["gz.conta.memoria"].sudo().gz_registrar(
                parceiro,
                self.env["account.account"].browse(rateio[0]["account_id"]),
                descricao=linha.payment_ref or "",
                valor=abs(float(linha.amount)),
            )
        except Exception:  # noqa: BLE001
            _logger.debug("GZ extrato: falha ao registrar a memória",
                          exc_info=True)

    def _gz_proximas_pendentes(self, linha, limite=5):
        """As próximas linhas do mesmo extrato a conciliar.

        É o que permite continuar de onde parou. Sem isto, cada
        lançamento avulso obrigaria a listar tudo de novo — e é
        justamente a interrupção que a ferramenta existe para evitar.
        """
        StLine = self.env["account.bank.statement.line"].sudo()
        pendentes = StLine.search([
            ("journal_id", "=", linha.journal_id.id),
            ("company_id", "=", linha.company_id.id),
            ("is_reconciled", "=", False),
            ("id", "!=", linha.id),
        ], order="date, id", limit=limite)
        return [{
            "statement_line_id": p.id,
            "data": str(p.date),
            "descricao": p.payment_ref or "",
            "valor": round(float(p.amount), 2),
        } for p in pendentes]

    # ── Utilitário ───────────────────────────────────────────────────

    @api.model
    def _gz_linha_do_extrato(self, params):
        linha_id = params.get("statement_line_id")
        if not linha_id:
            raise UserError(_("Informe statement_line_id."))
        linha = self._gz_env(
            "account.bank.statement.line", "update").browse(
                int(linha_id)).exists()
        if not linha:
            raise UserError(
                _("Linha de extrato %s não encontrada.") % linha_id)
        return linha
