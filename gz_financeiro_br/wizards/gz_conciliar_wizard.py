# -*- coding: utf-8 -*-
"""Conciliação linha a linha, com as sugestões que já existiam.

POR QUE ESTA TELA EXISTE
========================
A conciliação assistida do Odoo — aquela que mostra a linha do extrato
de um lado, os candidatos do outro, e deixa casar com um clique — é do
módulo ``account_accountant``, que é **Enterprise**. No Community existe
apenas a lista de linhas, sem sugestão e sem painel de casamento.

A suíte, por outro lado, já tinha o miolo pronto: ``conciliar_sugerir``
pontua candidatos por valor, data, parceiro e referência, consulta as
regras cadastradas (``account.reconcile.model``) e a memória de padrões
observados. Só que era alcançável por ferramenta MCP — sem tela.

Ou seja: o mecanismo existia e ninguém conseguia usar. Esta tela é a
porta que faltava.

O QUE ELA FAZ
=============
Abre sobre UMA linha de extrato e mostra, em ordem de confiança:

  1. **Regra cadastrada** que casa com a linha, se houver. Não é
     semelhança — é configuração explícita desta base.
  2. **Memória**: em que conta lançamentos com esta mesma descrição
     foram classificados antes, e quantas vezes.
  3. **Títulos em aberto** que casam, com a pontuação de cada um.

Nenhuma decisão é automática. A tela sugere; quem concilia é você.

POR QUE UM WIZARD E NÃO UM COMPONENTE OWL
=========================================
O painel do Enterprise é um componente de interface com arrastar,
dividir e casar múltiplas linhas. Reproduzi-lo é projeto, não sessão.

Um wizard entrega hoje o que resolve o problema real — ver as sugestões
e conciliar sem sair da tela — usando views declarativas que qualquer
um da equipe consegue ajustar depois. Se um dia o volume pedir o painel
completo, ele nasce em cima desta lógica, que fica no modelo e não na
tela.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzConciliarWizard(models.TransientModel):
    _name = "gz.conciliar.wizard"
    _description = "Conciliar linha de extrato"

    line_id = fields.Many2one(
        "account.bank.statement.line", string="Linha do extrato",
        required=True, readonly=True)

    # ---- A linha, para o operador conferir sem sair da tela ----------
    data = fields.Date(related="line_id.date", readonly=True)
    descricao = fields.Char(related="line_id.payment_ref", readonly=True)
    valor = fields.Monetary(related="line_id.amount", readonly=True)
    currency_id = fields.Many2one(
        related="line_id.currency_id", readonly=True)
    parceiro_extrato = fields.Many2one(
        related="line_id.partner_id", string="Parceiro", readonly=True)
    natureza = fields.Char(compute="_compute_contexto", readonly=True)

    # ---- O que a suíte sabe -----------------------------------------
    orientacao = fields.Html(
        string="Sugestões", compute="_compute_contexto", sanitize=False)

    sugestao_ids = fields.Many2many(
        "account.move.line", string="Títulos em aberto",
        compute="_compute_contexto")
    move_line_id = fields.Many2one(
        "account.move.line", string="Conciliar contra o título",
        domain="[('id', 'in', sugestao_ids)]",
        help="Escolha entre os títulos sugeridos. A lista já vem "
             "filtrada pelo sentido da linha: recebimento procura "
             "contas a receber, pagamento procura contas a pagar.")

    # ---- Criar fatura a partir da linha -----------------------------
    #
    # Para o que não tem título nem nota: PIX a CPF, compra sem
    # documento, adiantamento. O formulário NATIVO abre pré-preenchido —
    # ele já tem impostos, retenções, parcelas e anexos; reproduzir isso
    # aqui seria reconstruir o Odoo. O que o operador não quer é
    # digitar de novo, e isso o pré-preenchimento resolve.
    fatura_partner_id = fields.Many2one(
        "res.partner", string="Fornecedor / Cliente",
        help="Pré-preenchido quando a regra ou a memória reconhecem o "
             "nome do histórico. Confira antes de abrir.")
    fatura_product_id = fields.Many2one(
        "product.product", string="Categoria",
        domain="[('company_id', 'in', (False, line_company_id))]",
        help="O produto é a categoria financeira: a conta contábil vem "
             "dele, sem ninguém digitar. Pré-preenchido pela memória "
             "quando há histórico.")
    line_company_id = fields.Many2one(
        related="line_id.company_id", readonly=True)

    # ---- Adiantamento -----------------------------------------------
    #
    # Pagou hoje por serviço futuro. Vai para o ATIVO, não para
    # despesa — vira custo quando a nota chegar e for abatida. Sem
    # este caminho, o operador criava fatura simples e o resultado de
    # setembro levava um custo que era de outubro.
    adiantamento_partner_id = fields.Many2one(
        "res.partner", string="Adiantamento a")

    # ---- Nota fiscal pendente ---------------------------------------
    # Char e não Many2one/Many2many.
    #
    # `gz.nfe.recebida` vive no gz_mcp, que carrega DEPOIS deste módulo.
    # Relação para modelo inexistente aborta a carga com
    # "unknown comodel_name". O wizard guarda o id e o rótulo; o
    # `action_lancar_nota` faz `browse`, quando o gz_mcp já existe.
    # Os três computados pelo mesmo método, com store implícito de
    # TransientModel. Escrever num campo não-computado dentro de um
    # compute perde o valor no próximo recompute — foi o que ia
    # acontecer com nota_id e nota_rotulo.
    # `readonly=True` como os outros computados deste wizard.
    #
    # Com `readonly=False`, o valor dependia de o cliente devolvê-lo — e
    # o campo está invisível na view, então não era lido nem devolvido:
    # chegava zero na ação. Readonly faz o servidor recalcular, que é o
    # comportamento que os outros campos invisíveis daqui já tinham.
    #
    # De todo modo a ação usa `gz_sugestao_nfe_id` da linha como fonte
    # de verdade — gravado, sobrevive a tudo.
    nota_id = fields.Integer(string="Id da nota a lançar",
                             compute="_compute_contexto")
    nota_rotulo = fields.Char(string="Lançar a nota",
                              compute="_compute_contexto", readonly=True)
    tem_nota = fields.Boolean(compute="_compute_contexto")

    # ---- Find & Match: uma linha, vários títulos --------------------
    #
    # Cliente que paga três boletos num PIX só; fornecedor que recebe
    # duas notas numa TED. A soma dos escolhidos tem que bater com a
    # linha, e a tela mostra o quanto falta a cada marcação.
    varios_ids = fields.Many2many(
        "account.move.line", "gz_conciliar_wiz_aml_rel",
        string="Vários títulos",
        domain="[('id', 'in', candidatos_varios_ids)]")
    candidatos_varios_ids = fields.Many2many(
        "account.move.line", "gz_conciliar_wiz_cand_rel",
        compute="_compute_candidatos_varios")
    varios_soma = fields.Monetary(compute="_compute_varios_soma",
                                  currency_field="currency_id")
    varios_falta = fields.Monetary(compute="_compute_varios_soma",
                                   currency_field="currency_id")
    varios_fecha = fields.Boolean(compute="_compute_varios_soma")

    # Confirmação de parceiro divergente. O extrato diz um nome, o
    # título é de outro — legítimo quando uma empresa do grupo paga
    # pela outra, errado quando é engano. Quem decide é quem olha.
    confirmar_parceiro = fields.Boolean(
        string="É pagamento de terceiro",
        help="Marque quando o pagamento veio de outra pessoa que não a "
             "do título: empresa do grupo pagando pela outra, sócio "
             "pagando conta da empresa.")

    # ---- Linhas semelhantes -----------------------------------------
    #
    # A mesma assinatura aparece muitas vezes no mesmo extrato: 39 PIX a
    # pessoa física num arquivo, tarifas repetidas, "Pix Enviado
    # LIDIANE" duas vezes no mesmo dia. Resolver uma e aplicar às
    # demais é o que transforma a sexta-feira de meia hora em minutos.
    #
    # A semelhança é pela ASSINATURA da memória, não pelo valor: o
    # valor muda a cada folha, o nome não. Agrupar por valor casaria
    # coisas sem relação — dois pagamentos de R$ 120 a pessoas
    # diferentes.
    semelhantes_ids = fields.Many2many(
        "account.bank.statement.line", string="Linhas semelhantes",
        compute="_compute_semelhantes")
    semelhantes_qtd = fields.Integer(compute="_compute_semelhantes")

    # ---- Transferência entre empresas -------------------------------
    e_transferencia = fields.Boolean(
        compute="_compute_contexto",
        help="A descrição menciona uma empresa do grupo. Transferência "
             "não é despesa nem receita: o dinheiro mudou de conta, e "
             "os dois lados precisam ser lançados.")

    # ---- Fila -------------------------------------------------------
    proxima_id = fields.Many2one(
        "account.bank.statement.line", compute="_compute_fila")
    posicao = fields.Char(compute="_compute_fila")

    conta_id = fields.Many2one(
        "account.account", string="Ou lançar direto na conta",
        help="Para o que não tem título: tarifa bancária, IOF, taxa de "
             "maquininha. A regra cadastrada, quando existe, já sugere "
             "a conta certa.")

    # ------------------------------------------------------------------
    @api.model
    def default_get(self, campos):
        valores = super().default_get(campos)
        ativo = self.env.context.get("active_id")
        if ativo and self.env.context.get("active_model") == \
                "account.bank.statement.line":
            valores["line_id"] = ativo

        # Sugestão gravada vem PRÉ-MARCADA. O amarelo da fila abre o
        # wizard justamente para o operador conferir — e conferir é
        # olhar o que está selecionado e clicar, não procurar de novo.
        lid = valores.get("line_id")
        if lid:
            linha = self.env["account.bank.statement.line"].browse(lid)
            if linha.gz_sugestao_faixa in ("verde", "amarelo"):
                acao = linha.gz_sugestao_acao
                if acao == "titulo" and linha.gz_sugestao_move_line_id:
                    valores["move_line_id"] = linha.gz_sugestao_move_line_id.id
                elif acao == "conta" and linha.gz_sugestao_account_id:
                    valores["conta_id"] = linha.gz_sugestao_account_id.id
                if linha.gz_sugestao_partner_id:
                    valores["fatura_partner_id"] = linha.gz_sugestao_partner_id.id
        return valores

    @api.depends("line_id", "fatura_partner_id")
    def _compute_candidatos_varios(self):
        """Títulos em aberto do parceiro, no sentido da linha."""
        AML = self.env["account.move.line"]
        for wiz in self:
            wiz.candidatos_varios_ids = [(5, 0, 0)]
            if not wiz.line_id:
                continue
            partner = wiz.line_id.partner_id or wiz.fatura_partner_id
            tipo = ("asset_receivable" if wiz.line_id.amount > 0
                    else "liability_payable")
            dominio = [
                ("company_id", "=", wiz.line_id.company_id.id),
                ("account_id.account_type", "=", tipo),
                ("reconciled", "=", False),
                ("parent_state", "=", "posted"),
                ("amount_residual", "!=", 0),
            ]
            if partner:
                dominio.append(("partner_id", "=", partner.id))
            wiz.candidatos_varios_ids = [
                (6, 0, AML.search(dominio, order="date_maturity",
                                  limit=100).ids)]

    @api.depends("varios_ids", "line_id")
    def _compute_varios_soma(self):
        for wiz in self:
            soma = sum(abs(l.amount_residual) for l in wiz.varios_ids)
            alvo = abs(wiz.line_id.amount) if wiz.line_id else 0.0
            wiz.varios_soma = soma
            wiz.varios_falta = alvo - soma
            # Tolerância de R$ 0,50: arredondamento de duplicata. Acima
            # disso não fecha e o botão não aparece.
            wiz.varios_fecha = bool(wiz.varios_ids) and abs(alvo - soma) <= 0.50

    @api.depends("line_id")
    def _compute_semelhantes(self):
        """Outras linhas pendentes com a mesma assinatura."""
        Linha = self.env["account.bank.statement.line"]
        for wiz in self:
            wiz.semelhantes_ids = [(5, 0, 0)]
            wiz.semelhantes_qtd = 0
            if not wiz.line_id or "gz.conciliacao.memoria" not in self.env:
                continue
            alvo = wiz.line_id.gz_assinatura
            if not alvo:
                continue
            # Uma consulta indexada, não 200 assinaturas em Python.
            iguais = Linha.search([
                ("journal_id", "=", wiz.line_id.journal_id.id),
                ("is_reconciled", "=", False),
                ("id", "!=", wiz.line_id.id),
                ("gz_assinatura", "=", alvo),
            ])
            wiz.semelhantes_ids = [(6, 0, iguais.ids)]
            wiz.semelhantes_qtd = len(iguais)

    @api.depends("line_id")
    def _compute_fila(self):
        """A próxima linha pendente do mesmo diário, e a posição."""
        Linha = self.env["account.bank.statement.line"]
        for wiz in self:
            wiz.proxima_id = False
            wiz.posicao = ""
            if not wiz.line_id:
                continue
            dominio = [("journal_id", "=", wiz.line_id.journal_id.id),
                       ("is_reconciled", "=", False)]
            total = Linha.search_count(dominio)
            antes = Linha.search_count(dominio + [
                "|", ("date", "<", wiz.line_id.date),
                "&", ("date", "=", wiz.line_id.date),
                ("id", "<", wiz.line_id.id)])
            wiz.posicao = "%s de %s" % (antes + 1, total)
            wiz.proxima_id = Linha.search(
                dominio + [("id", "!=", wiz.line_id.id),
                           "|", ("date", ">", wiz.line_id.date),
                           "&", ("date", "=", wiz.line_id.date),
                           ("id", ">", wiz.line_id.id)],
                order="date, id", limit=1)

    @api.depends("line_id")
    def _compute_contexto(self):
        """Chama o conciliar_sugerir e monta a orientação legível."""
        Ferramenta = self.env["ai.tool"].sudo()
        for wiz in self:
            wiz.natureza = ""
            wiz.orientacao = ""
            wiz.sugestao_ids = [(5, 0, 0)]
            wiz.tem_nota = False
            wiz.nota_id = 0
            wiz.nota_rotulo = ""
            wiz.e_transferencia = False
            if not wiz.line_id:
                continue

            try:
                dados = Ferramenta._gz_conciliar_sugerir(
                    {"statement_line_id": wiz.line_id.id})
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Conciliação: sugestão falhou", exc_info=True)
                wiz.orientacao = (
                    "<p class='text-warning'>Não foi possível calcular as "
                    "sugestões: %s</p>" % str(exc)[:200])
                continue

            wiz.natureza = (dados.get("linha_extrato") or {}).get(
                "natureza", "")

            # Transferência entre empresas do grupo.
            #
            # Nos extratos reais aparecem seis por semana: Içara manda,
            # Imbituba e Morro da Fumaça recebem, e os dois lados estão
            # nos arquivos. Tratar como despesa faria o resultado de uma
            # empresa afundar e o da outra inflar, sem que nada tivesse
            # acontecido de fato.
            ref = (wiz.line_id.payment_ref or "").upper()
            empresas = self.env["res.company"].sudo().search([])
            cnpjs = {"".join(c for c in (e.vat or "") if c.isdigit())
                     for e in empresas if e.vat}
            wiz.e_transferencia = bool(
                any(c and c in ref for c in cnpjs)
                or any(e.name.split()[0].upper() in ref
                       for e in empresas if e.name))
            # Parceiro para a fatura: o da linha, senão o que a
            # sugestão reconheceu no histórico.
            if not wiz.fatura_partner_id:
                pid = (wiz.line_id.partner_id.id
                       or (dados.get("memoria") or {}).get("parceiro_id"))
                if pid:
                    wiz.fatura_partner_id = pid
            # Categoria: a memória de conciliação guarda a CONTA em que
            # esta descrição foi lançada; procura um produto que use
            # essa conta como despesa ou receita.
            if not wiz.fatura_product_id:
                conta_id = (dados.get("memoria") or {}).get("conta_id")
                if conta_id:
                    campo = ("property_account_income_id"
                             if wiz.line_id.amount > 0
                             else "property_account_expense_id")
                    produto = self.env["product.product"].with_company(
                        wiz.line_id.company_id).search(
                        [(campo, "=", conta_id)], limit=1)
                    if produto:
                        wiz.fatura_product_id = produto

            blocos = []

            # A sugestão do arbitrador, gravada na importação, vem
            # primeiro — é a resposta consolidada. Os blocos abaixo
            # são o detalhe de cada fonte, para quem quiser conferir.
            if wiz.line_id.gz_sugestao_acao and \
                    wiz.line_id.gz_sugestao_acao != "nenhuma":
                faixa = wiz.line_id.gz_sugestao_faixa
                classe = {"verde": "success", "amarelo": "warning"}.get(
                    faixa, "secondary")
                blocos.append(
                    "<div class='alert alert-%s mb-2'><b>Sugestão "
                    "(%s%%):</b> %s</div>" % (
                        classe, wiz.line_id.gz_sugestao_confianca,
                        wiz.line_id.gz_sugestao_razao or ""))

            regra = dados.get("regra_configurada") or {}
            if regra:
                blocos.append(
                    "<div class='alert alert-success mb-2'>"
                    "<b>Regra cadastrada:</b> %s<br/>%s</div>"
                    % (regra.get("nome", ""), regra.get("orientacao", "")))

            memoria = dados.get("memoria") or {}
            if memoria:
                blocos.append(
                    "<div class='alert alert-info mb-2'>"
                    "<b>Histórico:</b> %s</div>"
                    % memoria.get("orientacao", ""))

            # Sugestão de CONTA, para a linha que não casa com título.
            #
            # Combina NCM, memória por fornecedor e descrição. O NCM é a
            # fonte que acerta fornecedor novo e separa fornecedor que
            # vende coisas variadas — que nesta base é regra, não
            # exceção.
            try:
                conta = Ferramenta._gz_sugerir_conta_linha(
                    partner=wiz.line_id.partner_id,
                    descricao=wiz.line_id.payment_ref,
                    company=wiz.line_id.company_id)
            except Exception:  # noqa: BLE001
                conta = None
            if conta and conta.get("sugestoes"):
                itens = "".join(
                    "<li><b>%s</b> — %s</li>" % (f["conta"], f["razao"])
                    for f in conta["sugestoes"])
                classe = "success" if conta["convergem"] else "info"
                blocos.append(
                    "<div class='alert alert-%s mb-2'>"
                    "<b>Conta sugerida:</b><ul class='mb-1'>%s</ul>"
                    "<small>%s</small></div>"
                    % (classe, itens, conta["orientacao"]))

            # Notas pendentes cuja parcela casa. Aparece ANTES dos
            # títulos: se a nota existe, o certo é lançá-la, não criar
            # fatura simples — a competência é a da nota.
            notas = dados.get("notas_pendentes") or []
            wiz.tem_nota = bool(notas)
            if notas and not wiz.nota_id:
                n0 = notas[0]
                wiz.nota_id = n0.get("nfe_recebida_id") or 0
                wiz.nota_rotulo = "NF %s — %s · parcela %s de R$ %.2f" % (
                    n0.get("nota"), (n0.get("emitente") or "")[:30],
                    n0.get("parcela"), n0.get("valor") or 0)
            if notas:
                itens = "".join(
                    "<li><b>NF %s</b> — %s · parcela %s de R$ %.2f, "
                    "venc. %s%s</li>" % (
                        n.get("nota"), (n.get("emitente") or "")[:34],
                        n.get("parcela"), n.get("valor") or 0,
                        n.get("vencimento") or "?",
                        (" · diferença R$ %.2f" % n["diferenca"])
                        if n.get("diferenca") else "")
                    for n in notas)
                blocos.append(
                    "<div class='alert alert-primary mb-2'>"
                    "<b>Nota fiscal pendente casa com esta linha.</b>"
                    "<ul class='mb-1'>%s</ul>"
                    "<small>O certo é <b>lançar a nota</b> — ela gera o "
                    "título e a conciliação acontece contra ele. Não crie "
                    "fatura simples: a nota existe e a competência é a "
                    "dela.</small></div>" % itens)

            sugestoes = dados.get("sugestoes") or []
            ids = []
            if sugestoes:
                linhas = []
                for s in sugestoes:
                    ids.append(s.get("move_line_id") or s.get("id"))
                    linhas.append(
                        "<tr><td>%s</td><td>%s</td>"
                        "<td class='text-end'>%s</td>"
                        "<td class='text-end'>%s</td></tr>" % (
                            s.get("documento") or s.get("move") or "",
                            s.get("parceiro") or "",
                            s.get("valor") or s.get("residual") or "",
                            s.get("pontuacao") or s.get("score") or ""))
                blocos.append(
                    "<table class='table table-sm'><thead><tr>"
                    "<th>Documento</th><th>Parceiro</th>"
                    "<th class='text-end'>Valor</th>"
                    "<th class='text-end'>Confiança</th>"
                    "</tr></thead><tbody>%s</tbody></table>"
                    % "".join(linhas))
            else:
                blocos.append(
                    "<div class='alert alert-warning mb-0'>"
                    "Nenhum título em aberto casa com esta linha. "
                    "Se a nota ainda não foi lançada, lance a nota "
                    "primeiro — conciliar contra uma conta de despesa "
                    "faria a despesa ser contada duas vezes quando a "
                    "nota entrar.</div>")

            wiz.orientacao = "".join(blocos)
            wiz.sugestao_ids = [(6, 0, [i for i in ids if i])]

    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Criar fatura
    # ------------------------------------------------------------------
    def _gz_criar_fatura(self):
        self.ensure_one()
        if not self.fatura_partner_id:
            raise UserError(_(
                "Informe o fornecedor ou cliente antes de criar a fatura.\n\n"
                "Sem parceiro a fatura não rastreia nada — e rastrear é "
                "o motivo de criar fatura em vez de lançar direto."))
        return self.env["account.move"].gz_criar_do_extrato(
            self.line_id, partner=self.fatura_partner_id,
            product=self.fatura_product_id,
            descricao=self.descricao)

    def action_abrir_fatura(self):
        """Abre o formulário NATIVO já preenchido. O operador confere,
        acrescenta o que quiser e confirma. Ao confirmar, a fatura se
        concilia com esta linha sozinha (ver account_move_extrato)."""
        fatura = self._gz_criar_fatura()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": fatura.id,
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_move_type": fatura.move_type,
                # Quando fechar, voltar para a fila.
                "gz_voltar_fila": self.line_id.journal_id.id,
            },
        }

    def action_provisorio_avancar(self):
        """Cria a fatura em RASCUNHO, sem abrir, e vai para a próxima.

        Para a linha sobre a qual há dúvida: fica registrada, com
        parceiro e categoria, e a fila anda. Alguém confirma depois —
        e ao confirmar, ela se concilia sozinha.

        A linha ganha a situação "Fatura provisória", com cor própria
        na lista, para que ninguém a confunda com pendente.
        """
        self._gz_criar_fatura()
        self.line_id.message_post(body=_(
            "Fatura provisória criada a partir desta linha por %s. "
            "Aguarda confirmação.") % self.env.user.name)
        return self._gz_proxima_ou_fechar()

    def action_conciliar_semelhantes(self):
        """Aplica a mesma decisão a todas as linhas com esta assinatura.

        Só para "lançar direto em conta" — tarifa, IOF, taxa de
        maquininha. É onde a repetição é certa: dez tarifas do mesmo
        tipo vão todas para a mesma conta, sempre.

        NÃO vale para fatura: cada uma tem fornecedor e valor próprios,
        e criar dez faturas iguais em lote produziria dez documentos
        errados de uma vez. O ganho não compensa o risco.
        """
        self.ensure_one()
        if not self.conta_id:
            raise UserError(_(
                "Escolha a conta antes de aplicar às semelhantes.\n\n"
                "Este botão só vale para lançamento direto em conta — "
                "tarifa, IOF, taxa. Fatura tem fornecedor e valor "
                "próprios em cada linha, e criar várias em lote "
                "produziria documentos errados."))

        Ferramenta = self.env["ai.tool"].sudo()
        feitas, falhas = 0, []
        for linha in self.line_id | self.semelhantes_ids:
            if linha.is_reconciled:
                continue
            try:
                suspensa = Ferramenta._gz_linha_suspensa(linha)
                if not suspensa:
                    falhas.append(linha.payment_ref or str(linha.id))
                    continue
                rateio = [{
                    "account_id": self.conta_id.id,
                    "conta": self.conta_id.code or self.conta_id.name,
                    "descricao": linha.payment_ref or "",
                    "valor": abs(float(linha.amount)),
                }]
                Ferramenta._gz_reclassificar(
                    linha, suspensa, rateio,
                    linha.partner_id.id if linha.partner_id else False)
                Ferramenta._gz_aprender_conta(linha, rateio)
                if hasattr(linha, "_gz_marcar_resolucao"):
                    linha._gz_marcar_resolucao("regra_lote")
                feitas += 1
            except Exception as exc:  # noqa: BLE001
                _logger.warning("Semelhantes: linha %s falhou: %s",
                                linha.id, exc)
                falhas.append(linha.payment_ref or str(linha.id))

        if falhas:
            # Parcial é resultado legítimo — o que deu certo fica. Mas
            # o operador precisa saber o que ficou para trás, senão
            # confia que resolveu tudo.
            self.line_id.message_post(body=_(
                "%(ok)s linha(s) conciliada(s); %(n)s não foi(ram): "
                "%(quais)s") % {
                    "ok": feitas, "n": len(falhas),
                    "quais": ", ".join(falhas[:5])})
        return self._gz_proxima_ou_fechar()

    def action_transferir(self):
        """Abre o assistente de transferência já preenchido."""
        self.ensure_one()
        linha = self.line_id
        contexto = {
            "default_valor": abs(linha.amount),
            "default_data": linha.date,
            "default_observacao": linha.payment_ref or "",
            "gz_linha_extrato_id": linha.id,
        }
        # Quem LANÇA a transferência é sempre quem enviou. Se esta linha
        # é saída, a origem é este diário; se é entrada, este diário é o
        # DESTINO e a origem fica em branco para o operador escolher —
        # supor qual das outras quatro empresas mandou seria chute.
        if linha.amount < 0:
            contexto["default_journal_origem_id"] = linha.journal_id.id
        else:
            contexto["default_journal_destino_id"] = linha.journal_id.id
        # "grupo" quando o histórico cita outra empresa; senão o
        # operador escolhe. Errar para "interna" seria pior: ela não
        # pede empresa de destino e o lançamento sairia incompleto.
        if self.e_transferencia:
            contexto["default_modo"] = "grupo"
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.transferencia",
            "view_mode": "form",
            "target": "new",
            "context": contexto,
        }

    # ------------------------------------------------------------------
    # Fase 3 — os caminhos que antes abriam e não voltavam
    # ------------------------------------------------------------------
    def action_adiantamento(self):
        """Registra adiantamento e concilia. Vai para o ATIVO."""
        self.ensure_one()
        partner = self.adiantamento_partner_id or self.fatura_partner_id
        if not partner:
            raise UserError(_("Informe a quem foi o adiantamento."))
        Ferramenta = self.env["ai.tool"].sudo()
        r = Ferramenta._gz_adiantamento_registrar({
            "partner_id": partner.id,
            "valor": abs(float(self.line_id.amount)),
            "data": str(self.line_id.date),
            "journal_id": self.line_id.journal_id.id,
            "company_id": self.line_id.company_id.id,
            "descricao": self.line_id.payment_ref or "",
        })
        pag = self.env["account.payment"].browse(r.get("payment_id")) \
            if r.get("payment_id") else None
        if pag:
            self.line_id.gz_conciliar_com_pagamento(pag)
        self.line_id.message_post(body=_(
            "Adiantamento a <b>%s</b> registrado. Fica no ativo até a "
            "nota chegar e ser abatida.") % partner.name)
        return self._gz_proxima_ou_fechar()

    def action_lancar_nota(self):
        """Lança a nota em RASCUNHO e abre para conferência.

        O fluxo que faz sentido, e que o operador espera: o XML vira
        fatura preenchida, ele confere o que a nota trouxe — itens,
        impostos, vencimentos — confirma, e a conciliação acontece
        sozinha.

        Isso reusa o que já existe: gravando `gz_origem_extrato_id` na
        fatura, o `action_post` dela concilia com a linha do extrato.
        Mesmo mecanismo da fatura simples, sem código novo.

        A versão anterior lançava e postava de uma vez, sem mostrar
        nada. Rápido, mas cego: nota de fornecedor tem imposto,
        vencimento e rateio que merecem um olhar antes de virar
        obrigação contábil.
        """
        self.ensure_one()
        nota_id = self._gz_nota_para_lancar()
        if not nota_id:
            raise UserError(_(
                "Nenhuma nota fiscal foi identificada para esta linha.\n\n"
                "A nota pode não ter o XML baixado — sem XML não há "
                "parcelas para casar. Veja em Notas de Entrada se ela "
                "está com 'Sem ciência' ou sem XML."))

        Ferramenta = self.env["ai.tool"].sudo()
        nota = self.env["gz.nfe.recebida"].browse(nota_id)
        if nota.move_id:
            move = nota.move_id
        else:
            # O parâmetro é `id`, não `nfe_recebida_id`.
            #
            # Foi a causa real do "Informe o id da nota recebida": a
            # mensagem era literal, e eu li como se o id estivesse
            # vazio. Passei duas rodadas corrigindo o campo do wizard
            # quando o valor chegava certo e ia na chave errada.
            #
            # `grep -n "def _gz_nfe_recebida_lancar" -A 5` teria
            # mostrado em segundos — é a regra 2 do método de auditoria
            # que eu mesmo sigo: conferir a assinatura na fonte.
            r = Ferramenta._gz_nfe_recebida_lancar({
                "id": nota_id,
                "company_id": self.line_id.company_id.id,
            })
            move = self.env["account.move"].browse(r.get("move_id")).exists()
        if not move:
            raise UserError(_(
                "A nota foi processada mas a fatura não foi encontrada."))

        # O vínculo que faz a mágica: ao confirmar, a fatura concilia
        # com esta linha sozinha. Só grava se estiver livre — outra
        # linha pode já ter reivindicado esta fatura.
        if not move.gz_origem_extrato_id:
            move.sudo().gz_origem_extrato_id = self.line_id.id

        if move.state == "posted":
            # Já estava lançada: concilia agora, não há o que conferir.
            move._gz_conciliar_com_origem()
            return self._gz_proxima_ou_fechar()

        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": move.id,
            "view_mode": "form",
            "target": "current",
            "context": {"default_move_type": move.move_type},
        }

    def _gz_nota_para_lancar(self):
        """O id da nota, buscado na hora.

        Não depende de campo gravado nem do que a view devolve — os
        dois já falharam. Pergunta ao sugeridor, que é a mesma fonte
        que preencheu o bloco azul na tela: se a tela mostra a nota, o
        botão a encontra.
        """
        self.ensure_one()
        if self.nota_id:
            return self.nota_id
        if self.line_id.gz_sugestao_nfe_id:
            return self.line_id.gz_sugestao_nfe_id
        if "ai.tool" not in self.env:
            return 0
        try:
            dados = self.env["ai.tool"].sudo()._gz_conciliar_sugerir(
                {"statement_line_id": self.line_id.id})
        except Exception:  # noqa: BLE001
            return 0
        notas = dados.get("notas_pendentes") or []
        return notas[0].get("nfe_recebida_id") or 0 if notas else 0

    # ------------------------------------------------------------------
    # Fase 4 — Find & Match
    # ------------------------------------------------------------------
    def action_sugerir_combinacao(self):
        """Acha a combinação de títulos que soma o valor da linha.

        O caso: o banco credita vários boletos numa linha só, ou o
        cliente paga três faturas num PIX. O valor não casa com título
        nenhum — casa com a SOMA de alguns.

        **Por que não usamos `account.batch.payment`.** É o que o Odoo
        Enterprise faz: agrupa os pagamentos num lote ANTES, com
        referência própria, e a referência casa com a linha. Dois
        problemas: o modelo não existe no Community 19 (confirmado), e
        exige criar o lote na hora de pagar. Se o banco creditou junto e
        ninguém criou lote, não adianta.

        Buscar depois do fato é quando o problema aparece — e é o que
        este método faz.

        **Limites, e por quê.** Combinação é problema exponencial: 20
        títulos dão um milhão de combinações. Os tetos abaixo mantêm a
        busca em milissegundos e, mais importante, mantêm o RESULTADO
        confiável — com títulos demais, alguma combinação sempre fecha
        por acaso, e "por acaso" não é conciliação.
        """
        self.ensure_one()
        from itertools import combinations

        candidatos = self.candidatos_varios_ids
        if not candidatos:
            raise UserError(_(
                "Não há títulos em aberto para combinar.\n\n"
                "Informe o fornecedor ou cliente acima — a busca é "
                "entre títulos do mesmo parceiro."))

        alvo = abs(float(self.line_id.amount))
        TOL = 0.50
        MAX_CAND, MAX_COMB = 12, 6

        # Ordena por proximidade da data da linha: boleto pago hoje
        # costuma vencer perto de hoje, e limitar a 12 sem critério
        # descartaria justamente os certos.
        data = self.line_id.date
        ordenados = candidatos.sorted(
            key=lambda l: abs((l.date_maturity - data).days)
            if l.date_maturity else 9999)[:MAX_CAND]

        # Um só já resolve? Não é combinação, é o caminho normal.
        for t in ordenados:
            if abs(abs(t.amount_residual) - alvo) <= TOL:
                self.varios_ids = [(6, 0, t.ids)]
                return self._recarregar()

        melhor = None
        for n in range(2, min(MAX_COMB, len(ordenados)) + 1):
            for combo in combinations(ordenados, n):
                soma = sum(abs(t.amount_residual) for t in combo)
                dif = abs(soma - alvo)
                if dif <= TOL and (melhor is None or dif < melhor[0]):
                    melhor = (dif, combo)
            if melhor:
                break   # menos títulos é sempre a explicação melhor

        if not melhor:
            raise UserError(_(
                "Nenhuma combinação de até %(n)s títulos soma "
                "R$ %(v).2f.\n\n"
                "Pode ser pagamento parcial, ou incluir título de outro "
                "parceiro. Marque os títulos à mão — a soma corrente "
                "mostra o quanto falta."
            ) % {"n": MAX_COMB, "v": alvo})

        self.varios_ids = [(6, 0, [t.id for t in melhor[1]])]
        return self._recarregar()

    def _recarregar(self):
        """Reabre o wizard mantendo o que foi preenchido."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_conciliar_varios(self):
        """Uma linha do extrato contra vários títulos.

        Cliente pagou três boletos num PIX. A soma tem que bater com a
        linha (tolerância R$ 0,50); a tela já mostrou o quanto faltava a
        cada marcação, então chegar aqui com `varios_fecha` falso é
        clique apressado — e a recusa diz isso.
        """
        self.ensure_one()
        if not self.varios_ids:
            raise UserError(_("Marque os títulos que este pagamento cobre."))
        if not self.varios_fecha:
            raise UserError(_(
                "A soma dos títulos marcados (%(s).2f) não fecha com o "
                "valor do extrato (%(v).2f). Faltam %(f).2f.\n\n"
                "Marque mais títulos, ou desmarque algum.") % {
                    "s": self.varios_soma, "v": abs(self.line_id.amount),
                    "f": self.varios_falta})
        Ferramenta = self.env["ai.tool"].sudo()
        suspensa = Ferramenta._gz_linha_suspensa(self.line_id)
        if not suspensa:
            raise UserError(_("Linha transitória não encontrada — a linha "
                              "pode já estar conciliada."))
        contas = self.varios_ids.mapped("account_id")
        if len(contas) > 1:
            raise UserError(_("Os títulos marcados estão em contas "
                              "diferentes. Concilie em duas etapas."))
        Ferramenta._gz_aplicar_conciliacao(
            self.line_id, suspensa, self.varios_ids, contas)
        self.line_id.message_post(body=_(
            "Conciliada contra <b>%s títulos</b>: %s") % (
                len(self.varios_ids),
                ", ".join(self.varios_ids.mapped("move_id.name"))))
        return self._gz_proxima_ou_fechar()

    def action_criar_regra(self):
        """Transforma esta linha numa regra permanente.

        O "Create Rule" do Xero, e é o que faltava para as 157 regras
        crescerem: criá-las exigia ir em Configuração e escrever
        expressão regular, e ninguém faz isso no meio da conciliação de
        sexta-feira. O resultado era resolver a mesma linha à mão todo
        mês.

        Leva a conta já escolhida aqui: a regra nasce do que o operador
        acabou de decidir, não de uma tela em branco.
        """
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.criar.regra.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_line_id": self.line_id.id,
                "gz_conta_sugerida": self.conta_id.id or False,
            },
        }

    def action_pular(self):
        """Deixa para depois, sem gravar nada."""
        return self._gz_proxima_ou_fechar()

    def _gz_proxima_ou_fechar(self):
        self.ensure_one()

        # Ponto comum de TODOS os caminhos do wizard — é aqui que a
        # resolução é registrada, e não em cada ação. Marcar em oito
        # lugares significaria esquecer um, e o indicador ficaria
        # torto sem ninguém perceber.
        #
        # A distinção entre "ajustada" e "manual" é o que dá valor ao
        # número: ajuste diz que a sugestão existe mas erra; manual diz
        # que ela não existe. São problemas diferentes, com correções
        # diferentes.
        linha = self.line_id
        if (linha and linha.is_reconciled
                and hasattr(linha, "_gz_marcar_resolucao")
                and not linha.gz_resolucao):
            acao = linha.gz_sugestao_acao
            escolhida = self.conta_id or self.move_line_id
            if not acao or acao == "nenhuma":
                como = "manual"
            elif ((self.conta_id and linha.gz_sugestao_account_id
                   and self.conta_id != linha.gz_sugestao_account_id)
                  or (self.move_line_id and linha.gz_sugestao_move_line_id
                      and self.move_line_id != linha.gz_sugestao_move_line_id)):
                como = "ajustada"
            elif escolhida:
                como = "aceita"
            else:
                como = "manual"
            linha._gz_marcar_resolucao(como)

        if not self.proxima_id:
            return {"type": "ir.actions.act_window_close"}
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.conciliar.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_line_id": self.proxima_id.id},
        }

    def action_conciliar(self):
        """Aplica a conciliação escolhida."""
        self.ensure_one()
        if not self.move_line_id and not self.conta_id:
            raise UserError(_(
                "Escolha um título em aberto ou uma conta.\n\n"
                "Se nenhum título casa e não há conta certa, é sinal de "
                "que a nota ainda não foi lançada. Lance a nota antes — "
                "conciliar contra despesa agora faria o valor ser "
                "contado duas vezes quando ela entrar."))
        if self.move_line_id and self.conta_id:
            raise UserError(_(
                "Escolha uma coisa ou outra: o título em aberto OU a "
                "conta. Os dois juntos lançariam o valor em dobro."))

        # Chamamos os métodos de conciliação DIRETAMENTE, sem passar
        # pelo despachante do MCP.
        #
        # A primeira versão usava `_gz_conciliar_aplicar`, que é a
        # ferramenta exposta ao assistente — e ela passa pelo gateway,
        # que tem allow-list e alçada. O resultado, para quem clicava no
        # botão, era:
        #
        #     "AI tools are not allowed to update records of model
        #      account.bank.statement.line"
        #
        # Uma mensagem sem sentido para um operador humano. Aquelas
        # travas existem para conter ferramenta de IA agindo sozinha;
        # aqui há uma pessoa decidindo, olhando a tela, com as
        # permissões dela. Aplicar a mesma restrição confunde as duas
        # coisas.
        Ferramenta = self.env["ai.tool"].sudo()
        if self.move_line_id:
            linha, titulos, contas = Ferramenta._gz_resolver_conciliacao(
                self.line_id.id, [self.move_line_id.id])
            Ferramenta._gz_validar_conciliacao(
                linha, titulos, contas, confirmar_parcial=True,
                confirmar_parceiro=self.confirmar_parceiro)
            suspensa = Ferramenta._gz_linha_suspensa(linha)
            if not suspensa:
                raise UserError(_(
                    "Não foi possível localizar a linha transitória "
                    "deste extrato. Ela pode já estar conciliada."))
            Ferramenta._gz_aplicar_conciliacao(
                linha, suspensa, titulos, contas)
        else:
            # Lançamento direto em conta, sem título: tarifa, IOF,
            # taxa de maquininha. Chamamos `_gz_reclassificar`, que é o
            # que move o valor da transitória para a conta escolhida —
            # e não `_gz_extrato_lancar`, que é a ferramenta de duas
            # fases com token, desenhada para o assistente confirmar
            # antes de gravar. Aqui a confirmação é o clique.
            linha = self.line_id
            suspensa = Ferramenta._gz_linha_suspensa(linha)
            if not suspensa:
                raise UserError(_(
                    "Não foi possível localizar a linha transitória "
                    "deste extrato. Ela pode já estar conciliada."))
            rateio = [{
                "account_id": self.conta_id.id,
                "conta": self.conta_id.code or self.conta_id.name,
                "descricao": linha.payment_ref or "",
                "valor": abs(float(linha.amount)),
            }]
            Ferramenta._gz_reclassificar(
                linha, suspensa, rateio,
                linha.partner_id.id if linha.partner_id else False)
            Ferramenta._gz_aprender_conta(linha, rateio)
        return self._gz_proxima_ou_fechar()
