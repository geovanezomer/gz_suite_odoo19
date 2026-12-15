# -*- coding: utf-8 -*-
"""Marcação analítica em lote.

Por que esta tela existe
------------------------
A prestação de contas lê despesas pela distribuição analítica. A marcação
acontece no lançamento, e a memória aprende — mas isso resolve o futuro.

O passado fica: as notas já lançadas não têm analítica nenhuma. Sem uma
tela de marcação em lote, o primeiro relatório exige abrir noventa e tantas
faturas uma a uma, e a automação que deveria substituir o Excel começa
custando mais que ele.

Também serve à rotina: mesmo com a memória preenchendo, sempre haverá o
que corrigir depois — e corrigir de dentro da fatura é lento.

Linha, não fatura
-----------------
A marcação é por **linha**, não por documento. Uma nota do posto com
gasolina do carro da cooperativa e lanche do frentista precisa das duas
classificações; marcar a nota inteira forçaria escolher uma.

Na prática a maioria das notas tem todas as linhas iguais, e por isso
existe o botão de aplicar a tudo. Mas o caso misto precisa ser possível,
senão o operador marca errado para conseguir seguir.

O que a memória acrescenta
--------------------------
Cada linha vem com a sugestão do histórico e a razão dela. Depois de três
lançamentos do mesmo fornecedor, a coluna já vem preenchida — e o trabalho
vira conferir em vez de decidir.

Inclusive a ausência: fornecedor que nunca é reembolsável aparece
explicitamente como "não costuma ser", em vez de deixar o operador na
dúvida a cada nota.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzMarcacaoAnalitica(models.TransientModel):
    _name = "gz.marcacao.analitica"
    _description = "Marcação analítica em lote"

    analytic_account_id = fields.Many2one(
        "account.analytic.account", string="Conta analítica", required=True,
        help="Conta que será aplicada às linhas selecionadas.")
    percentual = fields.Float(
        string="Percentual", default=100.0,
        help="Quanto da linha vai para esta conta. Menos de 100% para "
             "rateio — o restante fica sem analítica e não entra na "
             "prestação de contas.")

    data_de = fields.Date(string="De", required=True)
    data_ate = fields.Date(string="Até", required=True)
    partner_id = fields.Many2one(
        "res.partner", string="Fornecedor",
        help="Em branco, traz todos. Filtrar por fornecedor é o caminho "
             "mais rápido: as notas de um mesmo fornecedor costumam ter a "
             "mesma classificação.")
    apenas_sem_analitica = fields.Boolean(
        string="Só as não marcadas", default=True,
        help="Desmarque para revisar também o que já foi classificado.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company)

    linha_ids = fields.One2many(
        "gz.marcacao.analitica.linha", "wizard_id", string="Despesas")
    total_selecionado = fields.Monetary(
        string="Selecionado", compute="_compute_totais",
        currency_field="currency_id")
    quantidade_selecionada = fields.Integer(compute="_compute_totais")
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)

    @api.model
    def default_get(self, fields_list):
        """Período padrão: mês anterior.

        É o recorte do acerto mensal, e evita que a primeira abertura da
        tela carregue a base inteira.
        """
        valores = super().default_get(fields_list)
        hoje = fields.Date.context_today(self)
        primeiro_deste = hoje.replace(day=1)
        ultimo_anterior = fields.Date.subtract(primeiro_deste, days=1)
        valores.setdefault("data_de", ultimo_anterior.replace(day=1))
        valores.setdefault("data_ate", ultimo_anterior)
        return valores

    @api.depends("linha_ids.marcar", "linha_ids.valor")
    def _compute_totais(self):
        for rec in self:
            marcadas = rec.linha_ids.filtered("marcar")
            rec.quantidade_selecionada = len(marcadas)
            rec.total_selecionado = sum(marcadas.mapped("valor"))

    # ------------------------------------------------------------------
    # Carga
    # ------------------------------------------------------------------
    def action_buscar(self):
        """Carrega as despesas do período com a sugestão da memória."""
        self.ensure_one()
        if self.data_de > self.data_ate:
            raise UserError(_("A data inicial é posterior à final."))

        dominio = [
            ("move_id.state", "=", "posted"),
            ("move_id.move_type", "in", ("in_invoice", "in_refund")),
            ("company_id", "=", self.company_id.id),
            ("date", ">=", self.data_de),
            ("date", "<=", self.data_ate),
            ("display_type", "=", "product"),
            ("account_id.account_type", "in",
             ("expense", "expense_depreciation", "expense_direct_cost")),
        ]
        if self.partner_id:
            dominio.append(("partner_id", "=", self.partner_id.id))
        if self.apenas_sem_analitica:
            dominio.append(("analytic_distribution", "=", False))

        linhas = self.env["account.move.line"].sudo().search(
            dominio, order="partner_id, date, id", limit=500)

        self.linha_ids.unlink()
        # env.get, não env[]: gz.analitica.memoria vive no
        # gz_importacao_mcp_notas, que DEPENDE deste módulo. Declarar a
        # dependência inversa fecharia um ciclo.
        #
        # Sem a memória a tela funciona igual, apenas sem sugestões — que
        # é o comportamento certo: marcar em lote é útil por si, e a
        # sugestão é conveniência.
        Memoria = self.env.get("gz.analitica.memoria")
        chave = str(self.analytic_account_id.id)
        novas = []
        for linha in linhas:
            sugestao = Memoria.gz_sugerir(
                linha.move_id.partner_id,
                descricao=linha.name,
                company=self.company_id,
            ) if Memoria is not None else {}
            distribuicao = sugestao.get("distribuicao") or {}
            sugere_esta = float(distribuicao.get(chave) or 0) > 0
            novas.append((0, 0, {
                "move_line_id": linha.id,
                # Pré-marcado quando a memória sugere ESTA conta. Marcar
                # tudo por padrão faria o operador desmarcar em vez de
                # marcar, e desmarcar por engano é mais fácil de não notar.
                "marcar": sugere_esta,
                "sugestao": sugestao.get("razao") or (
                    _("Sem histórico para este fornecedor.")
                    if Memoria is not None else ""),
                "sugere_outra": bool(
                    distribuicao and not sugere_esta),
                "sem_analitica_habitual": bool(sugestao.get("sem_analitica")),
            }))
        self.linha_ids = novas

        if not linhas:
            raise UserError(_(
                "Nenhuma despesa encontrada com esses filtros.\n\n"
                "Se esperava encontrar, verifique: o período, se as faturas "
                "estão lançadas, e se 'Só as não marcadas' está excluindo o "
                "que você procura."))
        return self._recarregar()

    def _recarregar(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "context": self.env.context,
        }

    # ------------------------------------------------------------------
    # Seleção em massa
    # ------------------------------------------------------------------
    def action_marcar_todas(self):
        self.ensure_one()
        self.linha_ids.marcar = True
        return self._recarregar()

    def action_desmarcar_todas(self):
        self.ensure_one()
        self.linha_ids.marcar = False
        return self._recarregar()

    def action_marcar_sugeridas(self):
        """Marca apenas onde a memória sugere esta conta.

        É o caminho rápido depois que a memória amadurece: conferir a
        seleção do sistema em vez de montá-la.
        """
        self.ensure_one()
        for linha in self.linha_ids:
            linha.marcar = not linha.sugere_outra and not (
                linha.sem_analitica_habitual)
        return self._recarregar()

    # ------------------------------------------------------------------
    # Aplicação
    # ------------------------------------------------------------------
    def action_aplicar(self):
        """Grava a distribuição nas linhas marcadas."""
        self.ensure_one()
        marcadas = self.linha_ids.filtered("marcar")
        if not marcadas:
            raise UserError(_("Nenhuma linha selecionada."))
        if not 0 < self.percentual <= 100:
            raise UserError(_(
                "O percentual deve estar entre 0 e 100."))

        chave = str(self.analytic_account_id.id)
        alteradas, recusadas = 0, []
        for item in marcadas:
            linha = item.move_line_id
            if not linha.exists():
                continue
            distribuicao = dict(linha.analytic_distribution or {})
            # Preserva rateio para outras contas: o operador pode estar
            # acrescentando a segunda cooperativa a uma nota já marcada.
            distribuicao[chave] = self.percentual
            total = sum(float(v) for v in distribuicao.values())
            if total > 100.01:
                recusadas.append(_(
                    "%(doc)s: a soma passaria de 100%% (%(total).0f%%)."
                ) % {"doc": linha.move_id.name or linha.move_id.id,
                     "total": total})
                continue
            try:
                linha.sudo().write({"analytic_distribution": distribuicao})
                alteradas += 1
            except Exception as exc:  # noqa: BLE001
                recusadas.append("%s: %s" % (
                    linha.move_id.name or linha.move_id.id, str(exc)[:120]))

        if recusadas:
            _logger.info(
                "GZ marcação: %s linha(s) recusada(s) — %s",
                len(recusadas), "; ".join(recusadas[:5]))

        # A memória aprende a marcação feita aqui, como aprenderia se
        # tivesse sido feita no lançamento. Sem isto, marcar 90 notas à
        # mão não ensinaria nada e a nota 91 continuaria manual.
        self._gz_ensinar_memoria(marcadas)

        mensagem = _("%s linha(s) marcada(s) com %s.") % (
            alteradas, self.analytic_account_id.display_name)
        if recusadas:
            mensagem += _(" %s recusada(s) — veja o log.") % len(recusadas)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Marcação aplicada"),
                "message": mensagem,
                "type": "warning" if recusadas else "success",
                "sticky": bool(recusadas),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _gz_ensinar_memoria(self, marcadas):
        """A memória aprende o que foi marcado aqui.

        Sem isto, marcar 90 notas à mão não ensinaria nada e a nota 91
        continuaria manual — a tela resolveria o passado e não ajudaria o
        futuro.
        """
        self.ensure_one()
        Memoria = self.env.get("gz.analitica.memoria")
        if Memoria is None:
            return
        for item in marcadas:
            linha = item.move_line_id
            if not linha.exists() or not linha.move_id.partner_id:
                continue
            try:
                Memoria.gz_registrar(
                    linha.move_id.partner_id,
                    linha.analytic_distribution or {},
                    descricao=linha.name,
                    company=self.company_id,
                    origem="uso",
                )
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ marcação: falha ao ensinar a memória: %s", exc)


class GzMarcacaoAnaliticaLinha(models.TransientModel):
    _name = "gz.marcacao.analitica.linha"
    _description = "Linha da marcação analítica"
    _order = "partner_id, data, id"

    wizard_id = fields.Many2one(
        "gz.marcacao.analitica", required=True, ondelete="cascade")
    move_line_id = fields.Many2one(
        "account.move.line", string="Linha", required=True,
        ondelete="cascade")

    marcar = fields.Boolean(string="Marcar")
    data = fields.Date(related="move_line_id.date", string="Data")
    documento = fields.Char(
        related="move_line_id.move_id.name", string="Documento")
    partner_id = fields.Many2one(
        related="move_line_id.move_id.partner_id", string="Fornecedor")
    descricao = fields.Char(related="move_line_id.name", string="Descrição")
    conta_id = fields.Many2one(
        related="move_line_id.account_id", string="Conta contábil")
    valor = fields.Monetary(
        string="Valor", compute="_compute_valor",
        currency_field="currency_id")
    currency_id = fields.Many2one(
        related="move_line_id.company_currency_id", readonly=True)

    analitica_atual = fields.Char(
        string="Analítica atual", compute="_compute_analitica_atual")
    sugestao = fields.Char(string="Sugestão do histórico", readonly=True)
    sugere_outra = fields.Boolean(
        string="Histórico aponta outra conta", readonly=True)
    sem_analitica_habitual = fields.Boolean(
        string="Não costuma ser reembolsável", readonly=True)

    def _compute_valor(self):
        for rec in self:
            rec.valor = abs(float(rec.move_line_id.balance or 0))

    @api.depends("move_line_id.analytic_distribution")
    def _compute_analitica_atual(self):
        Analitica = self.env["account.analytic.account"]
        for rec in self:
            distribuicao = rec.move_line_id.analytic_distribution or {}
            if not distribuicao:
                rec.analitica_atual = ""
                continue
            partes = []
            for conta_id, pct in distribuicao.items():
                conta = Analitica.browse(int(conta_id)).exists()
                partes.append("%s %.0f%%" % (
                    conta.name if conta else conta_id, float(pct)))
            rec.analitica_atual = ", ".join(partes)
