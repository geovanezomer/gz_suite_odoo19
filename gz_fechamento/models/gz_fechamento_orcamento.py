# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Orçado vs realizado como verificação do fechamento.

A pergunta que decide as coisas numa empresa deste porte é uma só:
"gastamos mais que o combinado — onde?". O base_account_budget guarda o
combinado, mas vive ilhado: ninguém abre a tela de orçamento por
espontânea vontade. O fechamento mensal é o único ritual que acontece
todo mês de qualquer jeito — então a comparação vem até ele, pelo ponto
de extensão que o _gz_verificacoes já oferece.

Plugável, não dependente: env.get("budget.lines") devolve None sem o
módulo de orçamento e a verificação simplesmente não aparece. Mesmo
padrão da nota cancelada no fluxo projetado. Orçamento sem linhas no
período também fica mudo — verificação que dispara sempre vira ruído.

Por que o realizado é calculado AQUI e não lido de practical_amount
--------------------------------------------------------------------
O _compute_practical_amount do base_account_budget tem um `if
line.analytic_account_id.id:` sem else: linha de orçamento SEM conta
analítica fica com realizado eternamente zero. Num orçamento simples
por posição orçamentária — que é como uma PME orça — a comparação
inteira viraria ficção: tudo "dentro do orçado" porque nada é medido.

Não corrigimos lá (módulo de terceiro; atualização engoliria o patch).
Calculamos dos dois jeitos aqui:

  - linha COM analítica: soma de account.analytic.line, como o módulo
    faz — mantém consistência com o que a tela dele mostra;
  - linha SEM analítica: soma de -balance em account.move.line lançadas
    nas contas da posição, que é o realizado de verdade.

Convenção de sinal (a mesma das linhas analíticas): despesa negativa,
receita positiva. planned_amount negativo é orçamento de gasto.
"""
from datetime import timedelta

from odoo import _, api, fields, models

# Estouro menor que isto não vira item: apontar R$ 3,50 de desvio
# ensina o operador a ignorar a verificação inteira.
TOLERANCIA_PCT = 5.0
PISO_ABSOLUTO = 100.0


class GzFechamentoMes(models.Model):
    _inherit = "gz.fechamento.mes"

    def _gz_verificacoes(self):
        verificacoes = super()._gz_verificacoes()
        item = self._gz_verificar_orcamento()
        if item:
            verificacoes.append(item)
        return verificacoes

    # ------------------------------------------------------------------
    # Cálculo
    # ------------------------------------------------------------------
    @api.model
    def _gz_realizado_linha(self, linha, ate, company_id):
        """Realizado acumulado da linha, do início dela até ``ate``.

        Acumulado e não só o mês: consumir em março o orçamento de abril
        é exatamente o que o controle orçamentário existe para pegar, e
        o recorte mensal esconderia isso.

        ``company_id`` explícito, e @api.model, para o método servir a
        dois chamadores sem registro: o fechamento (que passa a própria
        empresa) e o painel financeiro (que passa a da linha). A
        alternativa — instanciar um fechamento efêmero com new() só para
        carregar company_id — esbarra nas incompatibilidades já
        conhecidas de models.NewId no Odoo 19.
        """
        contas = linha.general_budget_id.account_ids.ids
        if not contas:
            return 0.0
        fim = min(ate, linha.date_to)

        if linha.analytic_account_id:
            self.env.cr.execute(
                """
                SELECT COALESCE(SUM(amount), 0)
                  FROM account_analytic_line
                 WHERE account_id = %s
                   AND date BETWEEN %s AND %s
                   AND general_account_id = ANY(%s)
                """,
                (linha.analytic_account_id.id, linha.date_from, fim, contas),
            )
            return float(self.env.cr.fetchone()[0] or 0.0)

        # Sem analítica: direto das linhas contábeis lançadas.
        # -SUM(balance) converte para a convenção analítica: crédito de
        # receita (balance negativo) vira positivo; débito de despesa
        # vira negativo.
        self.env.cr.execute(
            """
            SELECT COALESCE(-SUM(aml.balance), 0)
              FROM account_move_line aml
              JOIN account_move am ON am.id = aml.move_id
             WHERE am.state = 'posted'
               AND am.company_id = %s
               AND aml.account_id = ANY(%s)
               AND aml.date BETWEEN %s AND %s
            """,
            (company_id, contas, linha.date_from, fim),
        )
        return float(self.env.cr.fetchone()[0] or 0.0)

    @api.model
    def _gz_teorico_linha(self, linha, ate):
        """Orçado proporcional ao tempo decorrido até ``ate``.

        Orçamento anual de 120 mil avaliado em março compara com 30 mil,
        não com 120: comparar o acumulado de 3 meses com o planejado de
        12 diria que está tudo bem até outubro — e aí seria tarde.
        """
        fim = min(ate, linha.date_to)
        if fim < linha.date_from:
            return 0.0
        total = (linha.date_to - linha.date_from).days + 1
        decorrido = (fim - linha.date_from).days + 1
        return linha.planned_amount * decorrido / max(1, total)

    def _gz_verificar_orcamento(self):
        """Item do checklist com as linhas fora do combinado.

        Dois sentidos, uma mensagem cada:
          - despesa estourada: |realizado| > |teórico| além da tolerância
          - receita abaixo:     realizado  <  teórico além da tolerância

        bloqueante=False de propósito: estouro de orçamento é informação
        de decisão, não impedimento contábil — o mês fecha, a conversa
        sobre o gasto acontece com o número na mesa.
        """
        self.ensure_one()
        Linhas = self.env.get("budget.lines")
        if Linhas is None:
            return None

        inicio, fim = self._gz_periodo()
        linhas = Linhas.sudo().search([
            ("company_id", "=", self.company_id.id),
            ("budget_id.state", "in", ("confirm", "validate", "done")),
            ("date_from", "<=", fim),
            ("date_to", ">=", inicio),
        ])
        if not linhas:
            return None

        fora, valor_total = [], 0.0
        for linha in linhas:
            teorico = self._gz_teorico_linha(linha, fim)
            realizado = self._gz_realizado_linha(
                linha, fim, self.company_id.id)

            if linha.planned_amount < 0:  # despesa
                desvio = abs(realizado) - abs(teorico)
                rotulo = _("estouro")
            elif linha.planned_amount > 0:  # receita
                desvio = teorico - realizado
                rotulo = _("abaixo do previsto")
            else:
                continue

            limite = max(abs(teorico) * TOLERANCIA_PCT / 100.0, PISO_ABSOLUTO)
            if desvio > limite:
                fora.append((linha, desvio, rotulo))
                valor_total += desvio

        if not fora:
            return {
                "codigo": "orcamento",
                "titulo": _("Orçado vs realizado"),
                "quantidade": 0,
                "bloqueante": False,
                "detalhe": _(
                    "Todas as %s linha(s) orçamentária(s) do período estão "
                    "dentro do combinado (tolerância de %s%%).")
                % (len(linhas), int(TOLERANCIA_PCT)),
            }

        fora.sort(key=lambda f: -f[1])
        piores = "; ".join(
            _("%(pos)s: %(rot)s de %(val).0f",
              pos=l.general_budget_id.name, rot=r, val=d)
            for l, d, r in fora[:3])
        return {
            "codigo": "orcamento",
            "titulo": _("Orçamento: %s linha(s) fora do combinado")
            % len(fora),
            "quantidade": len(fora),
            "bloqueante": False,
            "detalhe": _(
                "Comparação acumulada até o fim da competência, contra o "
                "orçado proporcional ao tempo decorrido. Piores desvios: "
                "%s.") % piores,
            "action": self._gz_action(
                "budget.lines", [l.id for l, _d, _r in fora],
                _("Linhas orçamentárias fora do combinado")),
        }
