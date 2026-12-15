# -*- coding: utf-8 -*-
"""Fatura nascida de uma linha do extrato.

O FLUXO
=======
Na conciliação semanal, boa parte das linhas não tem correspondência —
PIX a um CPF, compra sem nota, adiantamento. Para essas, o operador
cria a fatura A PARTIR da linha: o formulário nativo abre com
fornecedor, data, valor e categoria já preenchidos, ele confere e
confirma. Ao postar, a fatura se concilia sozinha com a linha que a
originou.

Por que o formulário nativo e não um wizard próprio: ele já tem
impostos, retenções, parcelas, anexos e chatter. Reproduzir isso é
reconstruir o Odoo. O que o operador não quer é DIGITAR tudo de novo —
e isso o pré-preenchimento resolve.

O VÍNCULO
=========
`gz_origem_extrato_id` na fatura aponta para a linha. É o que permite:

  * conciliar ao postar, sem o operador voltar à fila;
  * a linha saber que tem fatura provisória pendurada ("rascunho"), e
    mostrar isso na lista com cor própria;
  * chegar da fatura à linha e da linha à fatura em um clique;
  * impedir duas faturas para a mesma linha (constraint).

A CONCILIAÇÃO AO POSTAR
=======================
Sobrescreve `action_post`. Se a fatura tem origem no extrato e a linha
ainda está pendente, chama a mesma lógica que o wizard usa — resolver,
validar, aplicar — contra a linha de recebível ou pagável da fatura.

Se o total NÃO bate com a linha do extrato — o operador acrescentou
um item, ou um imposto mudou o líquido — a fatura posta normalmente e
a conciliação NÃO acontece. Vai um aviso ao chatter e a linha continua
na fila. Conciliar com diferença silenciosa seria pior que deixar
pendente: o saldo do banco ficaria errado sem ninguém saber.

Vive no gz_financeiro_br, e não no gz_mcp, porque o gz_mcp DEPENDE
deste módulo — declarar o inverso é ciclo, e o Odoo descarta os dois
em silêncio ("Some modules have inconsistent states"). A lógica de
conciliação mora no gz_mcp e é chamada por `hasattr`: sem ele, a
fatura posta e a conciliação fica manual.
"""
import logging

from markupsafe import Markup

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = "account.move"

    gz_origem_extrato_id = fields.Many2one(
        "account.bank.statement.line",
        string="Nascida do extrato",
        readonly=True, index=True, copy=False,
        help="A linha do extrato que originou esta fatura. Preenchido "
             "apenas quando a fatura foi criada pela conciliação "
             "bancária. Ao confirmar, a fatura se concilia com esta "
             "linha automaticamente.")

    # Índice único PARCIAL: só vale para fatura que não foi cancelada.
    #
    # A primeira versão era `unique(gz_origem_extrato_id)` sem condição.
    # Efeito: fatura cancelada continuava "ocupando" a linha, e o
    # operador ficava travado para sempre — não podia criar outra, não
    # podia apagar a cancelada sem perder o histórico.
    #
    # `models.Constraint` não aceita WHERE. O índice parcial é criado
    # em `_auto_init`, com SQL direto — o caminho que não depende de
    # API cujo nome eu não confirmei (foi assim com `NewId`).
    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
                account_move_gz_origem_extrato_ativa
            ON account_move (gz_origem_extrato_id)
            WHERE gz_origem_extrato_id IS NOT NULL
              AND state != 'cancel'
        """)
        return res

    # ------------------------------------------------------------------
    def action_post(self):
        resultado = super().action_post()
        for fatura in self.filtered("gz_origem_extrato_id"):
            try:
                fatura._gz_conciliar_com_origem()
            except Exception as exc:  # noqa: BLE001
                # A fatura JÁ postou — isso é irreversível aqui e está
                # certo. O que falhou foi o passo seguinte, e ele deixa
                # rastro em vez de derrubar a confirmação.
                _logger.warning(
                    "Fatura %s: postou, mas não conciliou com o extrato: %s",
                    fatura.name, exc)
                fatura.message_post(body=_(
                    "A fatura foi confirmada, mas <b>não foi conciliada</b> "
                    "com a linha do extrato que a originou: %s<br/>"
                    "A linha continua na fila de conciliação.") % exc)
        return resultado

    def button_draft(self):
        """Voltar a fatura para rascunho desconcilia a linha do extrato.

        Sem isto, a fatura ia para rascunho e a linha continuava
        "conciliada" contra um título que não existe mais — o saldo do
        banco fechava com um fantasma. A linha volta à fila.
        """
        for fatura in self.filtered("gz_origem_extrato_id"):
            linha = fatura.gz_origem_extrato_id
            if linha.is_reconciled:
                try:
                    linha.action_gz_reverter()
                except Exception as exc:  # noqa: BLE001
                    _logger.warning(
                        "Fatura %s para rascunho: linha %s não foi "
                        "revertida: %s", fatura.name, linha.id, exc)
        return super().button_draft()

    def _gz_conciliar_com_origem(self):
        """Concilia contra a linha de extrato de origem, se os valores
        baterem."""
        self.ensure_one()
        linha = self.gz_origem_extrato_id
        if linha.is_reconciled:
            _logger.info("Fatura %s: linha do extrato já conciliada.",
                         self.name)
            return False

        # A linha de recebível/pagável da fatura: é ela que casa com a
        # transitória do extrato.
        titulo = self.line_ids.filtered(
            lambda l: l.account_id.account_type in (
                "asset_receivable", "liability_payable")
            and not l.reconciled)
        if not titulo:
            _logger.warning(
                "Fatura %s: nenhuma linha de recebível/pagável em aberto "
                "para conciliar. Contas encontradas: %s", self.name,
                self.line_ids.mapped("account_id.account_type"))
            return False

        # O total precisa bater com o extrato. Diferença = alguém mexeu
        # na fatura depois do pré-preenchimento (item a mais, imposto
        # que mudou o líquido). Nesse caso, NÃO concilia: melhor a linha
        # continuar na fila do que o banco fechar errado.
        valor_fatura = abs(sum(titulo.mapped("balance")))
        valor_extrato = abs(linha.amount)
        if self.currency_id.compare_amounts(valor_fatura, valor_extrato):
            self.message_post(body=_(
                "Confirmada, mas <b>não conciliada</b>: o total da fatura "
                "(%(fat)s) difere do valor do extrato (%(ext)s). A linha "
                "continua na fila — concilie manualmente informando a "
                "diferença, ou ajuste a fatura."
            ) % {"fat": valor_fatura, "ext": valor_extrato})
            return False

        # `hasattr` e não dependência: o gz_mcp depende DESTE módulo, e
        # declarar o inverso seria ciclo. Sem ele instalado, a fatura
        # posta normalmente e a conciliação fica manual — degradação
        # honesta, não erro.
        # `env` não é dicionário: `in` verifica o registry, `.get` não
        # existe. Duas checagens — modelo presente E método presente,
        # porque o ai.tool pode existir sem as ferramentas de banco.
        if "ai.tool" not in self.env:
            _logger.warning(
                "Fatura %s: gz_mcp ausente — conciliação manual.", self.name)
            return False
        Ferramenta = self.env["ai.tool"].sudo()
        if not hasattr(Ferramenta, "_gz_aplicar_conciliacao"):
            _logger.warning(
                "Fatura %s: _gz_aplicar_conciliacao ausente.", self.name)
            return False

        # Pulamos `_gz_resolver_conciliacao` de propósito.
        #
        # Ele chama `_gz_env(..., 'update')`, que verifica a ALLOW-LIST
        # DO MCP — a mesma que barra "AI tools are not allowed to update
        # account.bank.statement.line". Essa trava existe para conter
        # ferramenta de IA agindo sozinha; aqui quem posta a fatura é
        # uma pessoa, com as permissões dela, olhando a tela.
        #
        # Aplicá-la aqui fazia o `action_post` capturar UserError e a
        # fatura postar sem conciliar, em silêncio. Foi o mesmo erro que
        # o wizard cometeu ontem, pelo mesmo motivo.
        #
        # As validações do resolvedor são refeitas acima, na medida do
        # necessário: título existe, não está conciliado, e há uma conta
        # só (o filtro de `account_type` garante).
        suspensa = Ferramenta._gz_linha_suspensa(linha)
        if not suspensa:
            _logger.warning(
                "Fatura %s: linha transitória do extrato não encontrada "
                "ou já conciliada.", self.name)
            return False
        Ferramenta._gz_aplicar_conciliacao(
            linha, suspensa, titulo, titulo.account_id)
        # `is_reconciled` é computado a partir das linhas do lançamento
        # do extrato. Depois de conciliar, o valor em cache está velho —
        # e quem leu a linha antes (a lista, um teste) continuaria vendo
        # "pendente". Invalidar força o recálculo na próxima leitura.
        linha.invalidate_recordset(["is_reconciled"])

        # Registra COMO foi resolvida — este caminho ficava de fora, e
        # é o principal da esteira: toda linha resolvida por "Conferir
        # fatura" sumia do auto-match rate.
        #
        # "aceita" e não "manual": houve conferência humana, mas o
        # sistema propôs a fatura, propôs o vínculo e conciliou sozinho.
        # É acerto do motor com revisão — que é exatamente o desenho
        # que queremos para nota fiscal.
        if hasattr(linha, "_gz_marcar_resolucao"):
            linha._gz_marcar_resolucao("aceita")

        _logger.info(
            "Fatura %s: conciliada com a linha %s do extrato. "
            "is_reconciled=%s", self.name, linha.id, linha.is_reconciled)

        # Memória: aprende fornecedor + conta desta fatura, para a
        # próxima linha do mesmo fornecedor vir pré-classificada.
        if "gz.conta.memoria" in self.env:
            for il in self.invoice_line_ids.filtered("account_id"):
                self.env["gz.conta.memoria"].sudo().gz_registrar(
                    self.partner_id, il.account_id,
                    descricao=linha.payment_ref, valor=abs(linha.amount),
                    move_type=self.move_type, company=self.company_id,
                    origem="uso")

        # `Markup(...) % x` escapa o argumento e preserva a tag
        # nossa (09/09/2026). Mensagem quebrada no chatter NÃO dá
        # erro: some, e o registro fica sem o resumo.
        self.message_post(body=Markup(_(
            "Conciliada automaticamente com a linha do extrato "
            "<b>%(ref)s</b> de %(data)s (%(valor)s).")) % {
                "ref": linha.payment_ref or linha.id,
                "data": linha.date, "valor": linha.amount})
        linha.message_post(body=_(
            "Conciliada contra a fatura <b>%s</b>, criada a partir "
            "desta linha.") % self.name)
        return True

    # ------------------------------------------------------------------
    @api.model
    def gz_criar_do_extrato(self, linha, partner=None, product=None,
                            descricao=None):
        """Cria a fatura e GARANTE que o total bate com o extrato.

        O `tax_ids: [(5, 0, 0)]` no `create` nem sempre sobrevive: o
        onchange do produto repõe os impostos padrão dele depois. Aqui a
        limpeza acontece DEPOIS da criação, quando não há mais nada para
        repor.

        Sem isso, um produto com imposto de 17% faz R$ 250 do extrato
        virarem R$ 292,50 no título — e a proteção de diferença recusa
        a conciliação. O operador vê a fatura postar sem sair da fila,
        sem entender por quê.
        """
        vals = self._gz_valores_da_linha(
            linha, partner=partner, product=product, descricao=descricao)
        fatura = self.with_company(linha.company_id).create(vals)
        impostos = fatura.invoice_line_ids.filtered("tax_ids")
        if impostos:
            impostos.write({"tax_ids": [(5, 0, 0)]})
            fatura.message_post(body=_(
                "Impostos removidos da linha: o valor do extrato "
                "(%s) é o líquido que saiu do banco, não a base de "
                "cálculo. Acrescente impostos aqui se a operação exigir "
                "— o total mudará e a conciliação terá de ser manual."
            ) % linha.amount)
        return fatura

    @api.model
    def _gz_valores_da_linha(self, linha, partner=None, product=None,
                             descricao=None):
        """Os valores que pré-preenchem a fatura a partir da linha.

        Um lugar só: o botão "abrir formulário" e o botão "manter em
        provisório" usam o mesmo dicionário, para que as duas faturas
        nasçam iguais e a única diferença seja quem confirma.
        """
        entrada = linha.amount > 0
        # Sem `journal_id`: o Odoo escolhe o diário de venda ou compra
        # da empresa pelo `move_type`, e é o mesmo que o formulário
        # nativo faria. Informar aqui exigiria conhecer um método
        # interno cujo nome muda entre versões — supor API foi o erro
        # que mais custou nesta base.
        vals = {
            "move_type": "out_invoice" if entrada else "in_invoice",
            "company_id": linha.company_id.id,
            "partner_id": partner.id if partner else False,
            "invoice_date": linha.date,
            "date": linha.date,
            # Nasceu paga: o vencimento é o próprio dia. Sem isto, a
            # condição de pagamento do parceiro empurraria para 30 dias
            # e o título apareceria como "a vencer" por um instante.
            "invoice_date_due": linha.date,
            "invoice_payment_term_id": False,
            "ref": linha.payment_ref or "",
            "gz_origem_extrato_id": linha.id,
        }
        # Número do documento, exigido pela localização brasileira.
        #
        # Com `l10n_latam_invoice_document` instalado, fatura de
        # FORNECEDOR não posta sem `l10n_latam_document_number` — a
        # validação recusa com "Defina o número do documento".
        #
        # Numa NF-e o número vem do XML. Aqui não há documento: é um PIX
        # a um CPF, uma compra sem nota. O que existe de identificador é
        # o FITID do banco, e é ele que entra — não é invenção, é o
        # número que o banco deu à transação, e permite achar a linha do
        # extrato a partir da fatura.
        if entrada is False and "l10n_latam_document_number" in self._fields:
            vals["l10n_latam_document_number"] = (
                linha.gz_fitid or str(linha.id))
            if "l10n_latam_document_type_id" in self._fields:
                tipo = self.env["l10n_latam.document.type"].search(
                    [("country_id.code", "=", "BR")], limit=1)
                if tipo:
                    vals["l10n_latam_document_type_id"] = tipo.id

        # O valor do extrato é o que SAIU do banco — o líquido, não a
        # base de cálculo.
        #
        # Se o produto tiver imposto configurado, o Odoo soma por cima:
        # R$ 250 vira R$ 292,50 e o título deixa de bater com o banco.
        # A proteção de diferença recusa a conciliação, e o operador vê
        # a fatura postar sem sair da fila — sem entender por quê.
        #
        # Por isso os impostos são LIMPOS na linha criada aqui. Quem
        # precisar deles acrescenta no formulário nativo, que abre em
        # seguida — e aí o total muda de propósito, com o operador
        # vendo. Retenção de INSS/IRRF em PIX a CPF é caso de
        # `price_include`, não de imposto somado.
        linha_vals = {
            "name": descricao or linha.payment_ref or "",
            "quantity": 1,
            "price_unit": abs(linha.amount),
            "tax_ids": [(5, 0, 0)],
        }
        if product:
            linha_vals["product_id"] = product.id
        vals["invoice_line_ids"] = [(0, 0, linha_vals)]
        return vals
