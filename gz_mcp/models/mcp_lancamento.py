# -*- coding: utf-8 -*-
"""Lançamento contábil e datas de bloqueio.

As duas peças que faltavam para "feche agosto" ser uma frase executável.

**`lancamento_criar`.** Só existia `fatura_criar`, que produz documento
comercial — nota de cliente ou de fornecedor. Provisão, reclassificação,
apropriação, ajuste de auditoria, zeramento de resultado e saldo de
abertura não têm documento; são partida dobrada pura, e não tinham
caminho pelo gateway.

**`datas_bloqueio_definir`.** `res.company` está em `GZ_NEVER_WRITE` de
propósito — abrir escrita genérica ali seria expor ~200 campos para
resolver quatro. O `account.lock.date` do kit é o caminho suportado:
valida `account.group_account_manager` e escreve com `sudo()` só as
datas.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolLancamento(models.Model):
    _inherit = "ai.tool"

    _GZ_MAX_LINHAS_LANCAMENTO = 100

    # ── Lançamento contábil ──────────────────────────────────────────

    @gz_mcp_tool("lancamento_criar")
    def _gz_lancamento_criar(self, params):
        """Cria lançamento contábil de partida dobrada, em rascunho."""
        empresa = self._gz_company()
        Move = self._gz_env("account.move", "create")

        linhas = params.get("linhas") or []
        if len(linhas) < 2:
            raise UserError(_(
                "Um lançamento contábil precisa de pelo menos duas linhas "
                "— uma a débito e uma a crédito."))
        if len(linhas) > self._GZ_MAX_LINHAS_LANCAMENTO:
            raise UserError(_(
                "Lançamento com %(n)s linhas, acima do teto de %(teto)s.\n\n"
                "Lançamento contábil com centenas de linhas costuma ser "
                "importação disfarçada — e importação tem caminho próprio."
            ) % {"n": len(linhas), "teto": self._GZ_MAX_LINHAS_LANCAMENTO})

        diario = self._gz_diario_do_lancamento(params, empresa)
        data = params.get("date") or fields.Date.context_today(self)
        if isinstance(data, str):
            data = fields.Date.to_date(data)
        self._gz_recusar_periodo_travado(empresa, data)

        preparadas, total_debito, total_credito = self._gz_preparar_linhas(
            linhas, empresa)

        # A conferência do balanceamento acontece ANTES de tocar o ORM.
        # O Odoo também recusa, mas com uma mensagem sobre a linha que
        # sobrou — não sobre a diferença, que é o que se quer saber.
        diferenca = round(total_debito - total_credito, 2)
        if diferenca:
            raise UserError(_(
                "Lançamento não fecha: débito %(deb).2f, crédito "
                "%(cred).2f, diferença de %(dif).2f.\n\nNada foi gravado."
            ) % {"deb": total_debito, "cred": total_credito,
                 "dif": diferenca})

        self._gz_verificar_alcada(
            total_debito,
            _("Lançamento contábil: %s") % (params.get("ref") or _("sem ref")),
            detalhes={
                _("Diário"): diario.name,
                _("Data"): str(data),
                _("Linhas"): str(len(preparadas)),
                _("Valor"): "%.2f" % total_debito,
            },
        )

        move = Move.create({
            "move_type": "entry",
            "journal_id": diario.id,
            "date": data,
            "ref": params.get("ref") or "",
            "company_id": empresa.id,
            "line_ids": [(0, 0, vals) for vals in preparadas],
        })

        if params.get("auto_post"):
            move.action_post()

        return {
            "sucesso": True,
            "move_id": move.id,
            "nome": move.name,
            "estado": move.state,
            "diario": diario.name,
            "data": str(data),
            "total": round(total_debito, 2),
            "linhas": len(preparadas),
            **self._gz_bloco_empresas(),
            "aviso": (_("Lançamento POSTADO.") if params.get("auto_post")
                      else _("Lançamento criado em RASCUNHO. Confira e use "
                             "move_lancar para postar.")),
        }

    def _gz_diario_do_lancamento(self, params, empresa):
        """Diário informado, ou o de tipo 'general' da empresa.

        Cair no diário de vendas ou compras para um lançamento de ajuste
        embaralha a apuração desses diários — por isso o padrão é
        `general` e não "o primeiro que aparecer".
        """
        Diario = self._gz_env("account.journal", "read")
        if params.get("journal_id"):
            diario = Diario.browse(int(params["journal_id"])).exists()
            if not diario:
                raise UserError(_("Diário %s não encontrado.")
                                % params["journal_id"])
            return diario
        if params.get("journal_code"):
            diario = Diario.search([
                ("code", "=", params["journal_code"]),
                ("company_id", "=", empresa.id)], limit=1)
            if diario:
                return diario
        diario = Diario.search([
            ("type", "=", "general"), ("company_id", "=", empresa.id)],
            limit=1)
        if not diario:
            raise UserError(_(
                "A empresa %s não tem diário do tipo 'Diversos'. Informe "
                "journal_id ou journal_code.") % empresa.name)
        return diario

    def _gz_preparar_linhas(self, linhas, empresa):
        """Converte as linhas informadas em vals do ORM.

        Aceita a conta por CÓDIGO, não só por id. É como o plano de
        contas é lido e como o contador fala — exigir id obrigaria a uma
        busca prévia a cada linha, e a tradução código→id é justamente
        onde o assistente erraria em silêncio.
        """
        Conta = self._gz_env("account.account", "read")
        preparadas, total_debito, total_credito = [], 0.0, 0.0

        for i, linha in enumerate(linhas, start=1):
            conta = self._gz_resolver_conta(Conta, linha, empresa, i)
            debito = abs(float(linha.get("debito") or 0.0))
            credito = abs(float(linha.get("credito") or 0.0))
            if bool(debito) == bool(credito):
                raise UserError(_(
                    "Linha %(n)s: informe débito OU crédito, não os dois "
                    "nem nenhum (conta %(conta)s)."
                ) % {"n": i, "conta": conta.code})

            vals = {
                "account_id": conta.id,
                "name": linha.get("descricao") or "",
                "debit": debito,
                "credit": credito,
            }
            if linha.get("partner_id"):
                vals["partner_id"] = int(linha["partner_id"])
            distribuicao = linha.get("analytic_distribution")
            if distribuicao:
                # Chaves em texto: o campo é JSON e o Odoo espera
                # {"id_da_conta_analitica": percentual} com a chave como
                # string. Int silenciosamente não casa.
                vals["analytic_distribution"] = {
                    str(k): float(v) for k, v in distribuicao.items()}
            preparadas.append(vals)
            total_debito += debito
            total_credito += credito

        return preparadas, total_debito, total_credito

    def _gz_resolver_conta(self, Conta, linha, empresa, indice):
        if linha.get("account_id"):
            conta = Conta.browse(int(linha["account_id"])).exists()
            if conta:
                return conta
            raise UserError(_("Linha %(n)s: conta %(id)s não encontrada.")
                            % {"n": indice, "id": linha["account_id"]})

        codigo = (linha.get("conta") or "").strip()
        if not codigo:
            raise UserError(_(
                "Linha %s: informe 'conta' (código) ou 'account_id'.")
                % indice)
        conta = Conta.search([("code", "=", codigo)], limit=1)
        if conta:
            return conta
        # Sem correspondência exata, sugerir vizinhas é mais útil que
        # dizer "não achei": erro de dígito é o caso comum.
        vizinhas = Conta.search(
            [("code", "=like", codigo[:4] + "%")], limit=5)
        raise UserError(_(
            "Linha %(n)s: conta '%(codigo)s' não existe.\n\n"
            "Contas com código parecido: %(sugestoes)s"
        ) % {
            "n": indice, "codigo": codigo,
            "sugestoes": (", ".join(
                "%s (%s)" % (c.code, c.name) for c in vizinhas)
                or _("nenhuma")),
        })

    def _gz_recusar_periodo_travado(self, empresa, data):
        """Barra antes de gravar, com mensagem que aponta a data.

        O Odoo recusa de qualquer forma, mas no meio do `create` e com
        texto sobre a trava — não sobre qual das quatro datas pegou. O
        `_get_lock_date_violations` é a via correta e o
        `gz_financeiro_br` já a usa.
        """
        Move = self.env["account.move"]
        if not hasattr(Move, "_get_lock_date_violations"):
            return
        try:
            violacoes = Move.with_company(empresa)._get_lock_date_violations(
                data, fiscalyear=True, sale=False, purchase=False,
                tax=False, hard=True)
        except Exception:  # noqa: BLE001
            # Assinatura mudou entre versões; deixar o ORM recusar é
            # pior que isto, mas melhor que quebrar a ferramenta.
            _logger.debug("GZ MCP: checagem de lock date indisponível",
                          exc_info=True)
            return
        if violacoes:
            raise UserError(_(
                "A data %(data)s está em período bloqueado.\n\n"
                "Escolha uma data posterior à trava, ou ajuste as datas "
                "de bloqueio com datas_bloqueio_definir. Nada foi gravado."
            ) % {"data": data})

    # ── Datas de bloqueio ────────────────────────────────────────────

    @gz_mcp_tool("datas_bloqueio_definir")
    def _gz_datas_bloqueio_definir(self, params):
        """Define as datas de bloqueio contábil da empresa."""
        if "account.lock.date" not in self.env:
            raise UserError(_(
                "O wizard de datas de bloqueio depende do módulo "
                "base_accounting_kit, que não está instalado."))

        empresa = self._gz_company()
        campos = ("sale_lock_date", "purchase_lock_date", "hard_lock_date")
        vals = {"company_id": empresa.id}
        for campo in campos:
            if params.get(campo):
                vals[campo] = params[campo]
        if len(vals) == 1:
            raise UserError(_(
                "Informe ao menos uma data.\n\nCampos: %s.\n\n"
                "hard_lock_date trava TUDO e é IRREVERSÍVEL — o próprio "
                "Odoo não permite recuar essa data depois de gravada."
            ) % ", ".join(campos))

        antes = {c: getattr(empresa, c, False) for c in campos}

        # hard_lock_date é uma via de mão única: o Odoo recusa recuá-la.
        # Confirmar antes é a diferença entre uma decisão e um acidente.
        if vals.get("hard_lock_date") and not params.get("confirmar_hard"):
            raise UserError(_(
                "hard_lock_date = %(data)s trava TODOS os lançamentos até "
                "essa data, para todos os usuários, e NÃO PODE SER "
                "RECUADA depois.\n\n"
                "Se é isso mesmo, repita com confirmar_hard=true.\n\n"
                "Para uma trava reversível, use sale_lock_date e "
                "purchase_lock_date."
            ) % {"data": vals["hard_lock_date"]})

        wizard = self.env["account.lock.date"].sudo().create(vals)
        wizard.with_user(self._effective_uid()).execute()

        empresa.invalidate_recordset(list(campos))
        depois = {c: getattr(empresa, c, False) for c in campos}
        return {
            "sucesso": True,
            "empresa": empresa.name,
            "antes": {c: str(v) if v else None for c, v in antes.items()},
            "depois": {c: str(v) if v else None for c, v in depois.items()},
            "aviso": _(
                "Datas gravadas. Lançamento com data anterior à trava "
                "passa a ser recusado — inclusive importação de NF-e "
                "antiga."),
        }

    @gz_mcp_tool("datas_bloqueio_consultar")
    def _gz_datas_bloqueio_consultar(self, params):
        """Datas de bloqueio vigentes. Apenas leitura."""
        empresas = self._gz_empresas_da_chamada()
        campos = ("sale_lock_date", "purchase_lock_date",
                  "tax_lock_date", "hard_lock_date")
        return {
            "empresas": [{
                "company_id": e.id,
                "empresa": e.name,
                **{c: (str(getattr(e, c)) if getattr(e, c, False) else None)
                   for c in campos},
            } for e in empresas],
            "observacao": _(
                "hard_lock_date trava todos os usuários e não pode ser "
                "recuada. As demais são reversíveis por quem tem o grupo "
                "de gerente contábil."),
        }
