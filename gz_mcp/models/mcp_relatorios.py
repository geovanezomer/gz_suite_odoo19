# -*- coding: utf-8 -*-
"""Relatórios contábeis pelo MCP.

**A maior lacuna do gateway até aqui.** Havia ferramenta para lançar,
baixar, conciliar e emitir — e nenhuma para ler o resultado disso.
Balancete, DRE, balanço, razão, aging e DFC não tinham caminho, e sem
eles o assistente conhece movimentos mas não conhece a contabilidade.

**Por que sobre o `base_accounting_kit` e não sobre `account.report`.**
O modelo `account.report` vive no `account` desde a v17, mas é só a
estrutura de dados: o motor de cálculo (`_get_lines`, construção de
`options`, handlers) está no `account_reports`, que é Enterprise e não
existe nesta base. Liberá-lo na allow-list devolveria a *definição* do
relatório, não os números — engano fácil de cometer e difícil de
perceber.

Os wizards do kit já entregam o que falta, e os `_get_report_values` /
`_get_accounts` devolvem `dict` Python. O JSON sai direto, sem passar
por PDF.

**Volume é o risco real aqui.** Um razão de oito meses tem dezenas de
milhares de linhas e não cabe em contexto nenhum. Por isso
`somente_com_movimento` vem ligado por padrão, existe `nivel` para cortar
a árvore de contas, e o retorno declara truncagem em vez de cortar em
silêncio — mesmo princípio do envelope do `search_records`.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolRelatorios(models.Model):
    _inherit = "ai.tool"

    # Teto de linhas por relatório. Acima disso a resposta não cabe no
    # contexto do assistente e, pior, o que "não cabe" costuma ser
    # cortado por alguma camada intermediária sem avisar.
    _GZ_RELATORIO_MAX_LINHAS = 400

    #: relatório → (modelo do wizard, rótulo)
    _GZ_RELATORIOS = {
        "balancete": ("account.balance.report", "Balancete de verificação"),
        "razao": ("account.report.general.ledger", "Razão"),
        "razao_parceiro": ("account.report.partner.ledger",
                           "Razão por parceiro"),
        "aging": ("account.aged.trial.balance", "Aging de recebíveis"),
        "dre": ("financial.report", "DRE"),
        "balanco": ("financial.report", "Balanço patrimonial"),
        "dfc": ("cash.flow.report", "Demonstração do fluxo de caixa"),
        "livro_diario": ("account.print.journal", "Livro diário"),
    }

    @gz_mcp_tool("relatorio_contabil")
    def _gz_relatorio_contabil(self, params):
        """Balancete, DRE, balanço, razão, aging, DFC e livro diário."""
        nome = (params.get("relatorio") or "").strip().lower()
        if nome not in self._GZ_RELATORIOS:
            raise UserError(_(
                "Relatório desconhecido: %(pedido)s.\n\nDisponíveis: "
                "%(lista)s."
            ) % {"pedido": params.get("relatorio") or "(vazio)",
                 "lista": ", ".join(sorted(self._GZ_RELATORIOS))})

        modelo, rotulo = self._GZ_RELATORIOS[nome]
        if modelo not in self.env:
            raise UserError(_(
                "O relatório '%(rotulo)s' depende do módulo "
                "base_accounting_kit, que não está instalado nesta base."
            ) % {"rotulo": rotulo})

        periodo = self._gz_periodo_do_relatorio(params)
        empresa = self._gz_company()

        if nome == "balancete":
            dados = self._gz_relatorio_balancete(params, periodo, empresa)
        elif nome in ("dre", "balanco"):
            dados = self._gz_relatorio_financeiro(nome, params, periodo,
                                                  empresa)
        elif nome == "aging":
            dados = self._gz_relatorio_aging(params, periodo, empresa)
        else:
            dados = self._gz_relatorio_generico(modelo, params, periodo,
                                                empresa)

        resultado = {
            "relatorio": nome,
            "titulo": rotulo,
            "data_inicio": periodo["date_from"],
            "data_fim": periodo["date_to"],
            "somente_lancado": periodo["target_move"] == "posted",
            "moeda": empresa.currency_id.name,
        }
        resultado.update(self._gz_bloco_empresas())
        resultado.update(self._gz_truncar(dados))
        return resultado

    # ── Período e escopo ─────────────────────────────────────────────

    @api.model
    def _gz_periodo_do_relatorio(self, params):
        """Datas e escopo, com padrão no exercício corrente.

        `target_move='posted'` por padrão: rascunho não é contabilidade,
        e um balancete que soma lançamento não postado mostra um número
        que ninguém encontra no razão.
        """
        hoje = fields.Date.context_today(self)
        inicio = params.get("data_inicio") or hoje.replace(month=1, day=1)
        fim = params.get("data_fim") or hoje
        if isinstance(inicio, str):
            inicio = fields.Date.to_date(inicio)
        if isinstance(fim, str):
            fim = fields.Date.to_date(fim)
        if inicio > fim:
            raise UserError(_(
                "data_inicio (%(ini)s) é posterior a data_fim (%(fim)s)."
            ) % {"ini": inicio, "fim": fim})
        return {
            "date_from": inicio,
            "date_to": fim,
            "target_move": ("all" if params.get("incluir_rascunhos")
                            else "posted"),
            "journal_ids": params.get("journal_ids") or [],
        }

    def _gz_contexto_do_periodo(self, periodo, empresa):
        """Contexto que os `_get_accounts` do kit esperam."""
        ctx = {
            "date_from": periodo["date_from"],
            "date_to": periodo["date_to"],
            "state": periodo["target_move"],
            "company_id": empresa.id,
            "allowed_company_ids": [empresa.id],
        }
        if periodo["journal_ids"]:
            ctx["journal_ids"] = periodo["journal_ids"]
        return ctx

    # ── Balancete ────────────────────────────────────────────────────

    def _gz_relatorio_balancete(self, params, periodo, empresa):
        """Saldos por conta, do `report_trial_balance` do kit.

        `display_account='movement'` por padrão — só contas com
        movimento no período. Um plano de 1.093 contas devolvido inteiro
        é ruído: as que não se moveram não dizem nada sobre o período.
        """
        Relatorio = self.env["report.base_accounting_kit."
                             "report_trial_balance"].sudo()
        Conta = self._gz_env("account.account", "read")

        dominio = [("company_ids", "in", empresa.ids)] \
            if "company_ids" in Conta._fields \
            else [("company_id", "=", empresa.id)]
        if params.get("codigo_como"):
            dominio.append(("code", "=like", params["codigo_como"]))
        contas = Conta.search(dominio, order="code")

        exibir = ("all" if params.get("incluir_sem_movimento")
                  else "movement")
        linhas = Relatorio.with_context(
            **self._gz_contexto_do_periodo(periodo, empresa)
        )._get_accounts(contas, exibir)

        nivel = params.get("nivel")
        saida = []
        for linha in linhas:
            codigo = linha.get("code") or ""
            if nivel and codigo.count(".") >= int(nivel):
                continue
            saida.append({
                "codigo": codigo,
                "conta": linha.get("name"),
                "debito": round(linha.get("debit") or 0.0, 2),
                "credito": round(linha.get("credit") or 0.0, 2),
                "saldo": round(linha.get("balance") or 0.0, 2),
            })
        return saida

    # ── DRE e balanço ────────────────────────────────────────────────

    def _gz_relatorio_financeiro(self, nome, params, periodo, empresa):
        """Estrutura hierárquica do `account.financial.report`.

        Depende de haver uma definição cadastrada — o kit traz as
        padrão, mas a estrutura é editável e cada contabilidade ajusta a
        sua. Sem definição, dizer isso é mais útil que devolver vazio.
        """
        Definicao = self.env["account.financial.report"].sudo()
        definicao_id = params.get("account_report_id")
        if definicao_id:
            definicao = Definicao.browse(int(definicao_id)).exists()
        elif nome == "balanco" and self.env.ref(
                "gz_financeiro_br.gz_balanco_raiz",
                raise_if_not_found=False):
            # PELO IDENTIFICADOR, nunca pelo nome (21/09/2026). A busca
            # por "Balance Sheet" parou de achar quando a raiz foi
            # traduzida para "Balanço Patrimonial", e caía no primeiro
            # registro da lista — a DRE antiga. O MCP entregava DRE a
            # quem pedia balanço, sem erro nenhum.
            definicao = self.env.ref("gz_financeiro_br.gz_balanco_raiz").sudo()
            # Balanço é POSIÇÃO: acumulado até a data final. Com data
            # inicial, sairia só o movimento do período e não fecharia.
            periodo = dict(periodo, date_from=False)
        elif nome == "dre" and self.env.ref(
                "gz_financeiro_br.gz_dre_ifrs18_raiz",
                raise_if_not_found=False):
            # SINAL EMBARALHADO (21/09/2026): a busca por "Profit and
            # Loss" achava a árvore ANTIGA do kit, com sinal invertido
            # entre níveis — receita positiva num nível e negativa no
            # filho. A árvore IFRS 18 tem sinal uniforme: receita
            # positiva, custo e despesa negativos em todo nível.
            definicao = self.env.ref(
                "gz_financeiro_br.gz_dre_ifrs18_raiz").sudo()
        else:
            termo = "Profit and Loss" if nome == "dre" else "Balance Sheet"
            definicao = Definicao.search(
                [("parent_id", "=", False), ("name", "ilike", termo)],
                limit=1) or Definicao.search(
                [("parent_id", "=", False)], limit=1)
        if not definicao:
            raise UserError(_(
                "Não há estrutura de relatório financeiro cadastrada.\n\n"
                "Configure em Contabilidade → Configuração → Relatórios "
                "financeiros, ou informe account_report_id."))

        wizard = self.env["financial.report"].sudo().create({
            "date_from": periodo["date_from"],
            "date_to": periodo["date_to"],
            "target_move": periodo["target_move"],
            "account_report_id": definicao.id,
            "company_id": empresa.id,
        })
        dados = {
            "form": {
                "date_from": periodo["date_from"],
                "date_to": periodo["date_to"],
                "target_move": periodo["target_move"],
                "account_report_id": [definicao.id, definicao.name],
                "used_context": self._gz_contexto_do_periodo(
                    periodo, empresa),
                "enable_filter": False,
                "debit_credit": bool(params.get("debito_credito")),
                "view_format": "vertical",
            },
        }
        linhas = wizard.with_context(
            **self._gz_contexto_do_periodo(periodo, empresa)
        ).get_account_lines(dados["form"])

        return [{
            "nivel": linha.get("level"),
            "conta": linha.get("name"),
            "saldo": round(linha.get("balance") or 0.0, 2),
            "tipo": linha.get("type"),
        } for linha in linhas
            if not params.get("nivel")
            or (linha.get("level") or 0) <= int(params["nivel"])]

    # ── Aging ────────────────────────────────────────────────────────

    def _gz_relatorio_aging(self, params, periodo, empresa):
        """Faixas de vencimento por parceiro.

        `account_type` decide o lado: `receivable` para clientes,
        `payable` para fornecedores. Misturar os dois num relatório só
        soma o que a empresa tem a receber com o que deve — número sem
        significado.
        """
        Relatorio = self.env["report.base_accounting_kit."
                             "report_agedpartnerbalance"].sudo()
        tipo = (params.get("tipo") or "receber").lower()
        account_type = "payable" if tipo.startswith("pag") else "receivable"

        linhas, total, _dummy = Relatorio.with_context(
            **self._gz_contexto_do_periodo(periodo, empresa)
        )._get_partner_move_lines(
            [account_type], periodo["date_to"], periodo["target_move"],
            int(params.get("intervalo_dias") or 30))

        return [{
            "parceiro": linha.get("name"),
            "nao_vencido": round(linha.get("direction") or 0.0, 2),
            "ate_30": round(linha.get("4") or 0.0, 2),
            "de_31_a_60": round(linha.get("3") or 0.0, 2),
            "de_61_a_90": round(linha.get("2") or 0.0, 2),
            "de_91_a_120": round(linha.get("1") or 0.0, 2),
            "acima_de_120": round(linha.get("0") or 0.0, 2),
            "total": round(linha.get("total") or 0.0, 2),
        } for linha in linhas]

    # ── Demais ───────────────────────────────────────────────────────

    def _gz_relatorio_generico(self, modelo, params, periodo, empresa):
        """Razão, razão por parceiro, DFC e livro diário.

        Estes wizards produzem o dado durante a renderização do QWeb, e
        cada um com um contrato próprio de `data['form']`. Em vez de
        replicar quatro contratos aqui — e ficar devendo manutenção a
        cada atualização do kit — a ferramenta devolve o que já é
        estável e diz como obter o resto.
        """
        raise UserError(_(
            "O relatório '%(modelo)s' ainda não tem extração direta pelo "
            "assistente.\n\n"
            "Por enquanto: use search_records em account.move.line com os "
            "filtros de conta e período, ou agrupe com agrupar_registros "
            "— o razão é exatamente isso. Para o documento formatado, "
            "Contabilidade → Relatórios no Odoo.\n\n"
            "Disponíveis com extração completa: balancete, dre, balanco, "
            "aging."
        ) % {"modelo": modelo})

    # ── Truncagem ────────────────────────────────────────────────────

    def _gz_truncar(self, linhas):
        """Corta declarando, nunca em silêncio.

        Mesmo princípio do envelope do `search_records`: quem recebe 400
        de 3.000 linhas e não sabe disso conclui sobre o conjunto todo.
        """
        total = len(linhas)
        if total <= self._GZ_RELATORIO_MAX_LINHAS:
            return {"total_linhas": total, "linhas": linhas,
                    "truncado": False}
        return {
            "total_linhas": total,
            "retornadas": self._GZ_RELATORIO_MAX_LINHAS,
            "linhas": linhas[:self._GZ_RELATORIO_MAX_LINHAS],
            "truncado": True,
            "aviso": _(
                "Relatório com %(total)s linhas, devolvidas as primeiras "
                "%(n)s. Restrinja o período, use 'nivel' para cortar a "
                "árvore de contas, ou 'codigo_como' para uma raiz "
                "específica. NÃO trate este recorte como o relatório "
                "completo."
            ) % {"total": total, "n": self._GZ_RELATORIO_MAX_LINHAS},
        }
