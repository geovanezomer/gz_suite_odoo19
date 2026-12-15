# -*- coding: utf-8 -*-
"""Transferência entre contas, em linguagem de caixa.

O que este wizard NÃO faz
-------------------------
Não cria contabilidade própria. O Odoo 19 já tem transferência interna
nativa: ``account.payment`` com ``paired_internal_transfer_payment_id``
gera **dois pagamentos emparelhados**, um em cada diário.

O que faltava era caminho e linguagem — não havia menu para chegar lá, e a
tela nativa pede tipo de pagamento, conta de destino e método, vocabulário
que quem vem de sistema de escritório não reconhece.

Este wizard preenche o nativo. Se um dia o Odoo mudar como monta a
transferência, a mudança vem de graça.

Por que não há conta de trânsito
--------------------------------
O módulo de referência que estudamos usa uma conta intermediária, e o
raciocínio é correto **quando há defasagem**: TED que cai amanhã deixa o
dinheiro "em viagem", e sem conta de trânsito os dois extratos ficam
incoerentes no meio do caminho.

Aqui a transferência é instantânea — sai e entra no mesmo dia. Conta de
trânsito nesse caso é um saldo que nasce e morre no mesmo instante:
complexidade sem informação.

Se surgir transferência com defasagem, o campo ``outstanding_account_id``
do diário é onde isso se resolve, e o wizard ganharia uma data por perna.

O que o operador vê
-------------------
Saldo de cada lado **antes** de confirmar. Ver que o caixa tem R$ 3.200 na
hora de transferir R$ 5.000 evita o erro na origem, em vez de descobri-lo
na conciliação.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzTransferencia(models.TransientModel):
    _name = "gz.transferencia"
    _description = "Transferência entre contas"

    # ------------------------------------------------------------------
    # De
    # ------------------------------------------------------------------
    # ── MODO ────────────────────────────────────────────────────────
    #
    # Campo em vez de abas: saldo, valor, data e observação são idênticos
    # nos dois casos, e duplicá-los em duas abas criaria dois lugares
    # para manter a mesma coisa.
    #
    # Só DOIS modos, e não três. Transferência para empresa de outra raiz
    # de CNPJ é MÚTUO — operação de crédito, com contrato e IOF, que
    # constitui direito e obrigação no balanço. Oferecê-la aqui ensinaria
    # que é a mesma coisa que mover dinheiro entre gavetas, e alguém
    # constituiria um empréstimo sem contrato achando que estava fazendo
    # uma transferência.
    modo = fields.Selection([
        ("interna", "Entre contas desta empresa"),
        ("grupo", "Entre estabelecimentos do grupo"),
    ], string="Tipo", default="interna", required=True)

    empresa_destino_id = fields.Many2one(
        "res.company", string="Empresa de destino",
        help="Só estabelecimentos que compartilham a raiz do CNPJ. "
             "Empresa de outra raiz é operação de crédito, não "
             "transferência.")
    journal_origem_id = fields.Many2one(
        "account.journal", string="Sai de", required=True,
        domain="[('type', 'in', ('bank', 'cash')), "
               "('company_id', '=', company_id)]",
        help="Conta de onde o dinheiro sai. Aparecem apenas as contas de "
             "banco e caixa da empresa atual — transferência entre "
             "empresas diferentes não existe.")
    saldo_origem = fields.Monetary(
        string="Saldo disponível", compute="_compute_saldos",
        currency_field="currency_id",
        help="Saldo contábil do diário. Pode diferir do extrato se a "
             "conciliação não estiver em dia.")

    # ------------------------------------------------------------------
    # Para
    # ------------------------------------------------------------------
    # C26 (09/10/2026): sem `required` no campo e com o domínio pela
    # empresa de DESTINO no modo grupo. Antes o campo era obrigatório,
    # ficava escondido no modo grupo e só oferecia diários da empresa de
    # origem: a transferência entre estabelecimentos não salvava pela tela.
    # A obrigatoriedade do modo interno fica na view e na validação.
    journal_destino_id = fields.Many2one(
        "account.journal", string="Entra em",
        domain="[('type', 'in', ('bank', 'cash')), "
               "('company_id', '=', empresa_destino_id "
               "if modo == 'grupo' else company_id)]",
        help="Conta para onde o dinheiro vai. No modo interno, da mesma "
             "empresa; no modo grupo, do estabelecimento de destino (vazio "
             "= o banco principal dele).")
    saldo_destino = fields.Monetary(
        string="Saldo atual", compute="_compute_saldos",
        currency_field="currency_id")

    # ------------------------------------------------------------------
    # Quanto e quando
    # ------------------------------------------------------------------
    valor = fields.Monetary(
        string="Valor", required=True, currency_field="currency_id")
    data = fields.Date(
        string="Data", required=True,
        default=lambda s: fields.Date.context_today(s))
    observacao = fields.Char(
        string="Observação",
        help="Aparece no histórico das duas contas. Ex: reforço de caixa, "
             "recolhimento do dia.")

    # A empresa NÃO é escolha nesta tela.
    #
    # Transferência interna acontece dentro de um CNPJ — movimento entre
    # empresas é operação entre entidades, e a validação recusa. Oferecer
    # o campo daria a entender que a escolha existe, e o operador
    # descobriria que não pela mensagem de erro.
    #
    # Vem do seletor de empresa do Odoo, que é onde essa decisão já é
    # tomada e onde ela vale para o sistema inteiro.
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, readonly=True,
        default=lambda s: s.env.company)
    empresa_nome = fields.Char(
        string="Nome da empresa", related="company_id.name", readonly=True,
        help="Empresa em que a transferência acontece, vinda do seletor "
             "no topo da tela. Para transferir em outra empresa, troque "
             "o seletor.")
    multiempresa = fields.Boolean(
        compute="_compute_multiempresa",
        help="Verdadeiro quando o usuário tem acesso a mais de uma "
             "empresa — só então vale mostrar de qual delas são as contas.")

    def _compute_multiempresa(self):
        varias = len(self.env.user.company_ids) > 1
        for rec in self:
            rec.multiempresa = varias

    @api.model
    def default_get(self, fields_list):
        """Fixa a empresa do seletor, uma só.

        Com duas empresas ativas no seletor, ``env.company`` é a principal
        e ``env.companies`` são todas. Usar a primeira e não todas é
        deliberado: o domínio dos diários filtra por ``company_id``, e se
        ele apontasse para várias apareceriam contas de CNPJs diferentes
        na mesma lista — que a validação depois recusaria.

        Melhor não oferecer do que oferecer e recusar.
        """
        valores = super().default_get(fields_list)
        valores.setdefault("company_id", self.env.company.id)
        return valores
    currency_id = fields.Many2one(
        "res.currency", related="company_id.currency_id", readonly=True)

    # ------------------------------------------------------------------
    # O que vai acontecer
    # ------------------------------------------------------------------
    previa = fields.Html(
        string="Resumo", compute="_compute_previa",
        help="O efeito da operação em português, antes de confirmar.")
    alerta = fields.Char(string="Atenção", compute="_compute_previa")

    @api.depends("journal_origem_id", "journal_destino_id", "company_id")
    def _compute_saldos(self):
        for rec in self:
            rec.saldo_origem = rec._gz_saldo(rec.journal_origem_id)
            rec.saldo_destino = rec._gz_saldo(rec.journal_destino_id)

    def _gz_saldo(self, journal):
        """Saldo contábil da conta padrão do diário.

        Contábil, não bancário — e o help do campo diz isso. Prometer
        "saldo disponível" quando a conciliação está atrasada seria pior
        que não mostrar nada.
        """
        self.ensure_one()
        if not journal or not journal.default_account_id:
            return 0.0
        self.env.cr.execute(
            """
            SELECT COALESCE(SUM(l.balance), 0.0)
              FROM account_move_line l
              JOIN account_move m ON m.id = l.move_id
             WHERE l.account_id = %s
               AND l.company_id = %s
               AND m.state = 'posted'
            """,
            (journal.default_account_id.id, self.company_id.id),
        )
        return self.env.cr.fetchone()[0] or 0.0

    @api.depends("journal_origem_id", "journal_destino_id", "valor",
                 "saldo_origem")
    def _compute_previa(self):
        for rec in self:
            rec.previa = rec._gz_texto_previa()
            rec.alerta = rec._gz_texto_alerta()
            rec.gravidade_alerta = rec._gz_gravidade()
            rec.saldo_origem_depois = (
                rec.saldo_origem - rec.valor if rec.journal_origem_id else 0.0)

    def _gz_texto_previa(self):
        self.ensure_one()
        if not (self.journal_origem_id and self.journal_destino_id
                and self.valor):
            return _(
                "<p class='text-muted'>Escolha de onde sai, para onde vai "
                "e o valor. O resumo da operação aparece aqui.</p>")

        moeda = self.currency_id.symbol or "R$"
        fmt = lambda v: "%s %s" % (moeda, _brl(v))  # noqa: E731
        sobra = self.saldo_origem - self.valor
        # Saldo negativo em vermelho no próprio resumo: o operador lê a
        # prévia, não o alerta ao lado. Repetir a informação onde ele está
        # olhando é o que faz a diferença entre ver e não ver.
        classe_sobra = "text-danger fw-bold" if sobra < 0 else ""
        return _(
            "<p><b>Sairão %(valor)s de %(origem)s</b>, que ficará com "
            "<span class='%(classe)s'>%(origem_depois)s</span>.</p>"
            "<p><b>Entrarão %(valor)s em %(destino)s</b>, que ficará com "
            "%(destino_depois)s.</p>"
            "<p class='text-muted'>São dois lançamentos, um em cada conta, "
            "vinculados entre si — é assim que cada extrato fecha na "
            "conciliação. Nada é criado até você confirmar.</p>"
        ) % {
            "valor": fmt(self.valor),
            "origem": self.journal_origem_id.name,
            "origem_depois": fmt(sobra),
            "classe": classe_sobra,
            "destino": self.journal_destino_id.name,
            "destino_depois": fmt(self.saldo_destino + self.valor),
        }

    saldo_origem_depois = fields.Monetary(
        string="Saldo após a transferência", compute="_compute_previa",
        currency_field="currency_id",
        help="Quanto sobra na conta de origem. É o número que decide se a "
             "transferência é segura.")
    gravidade_alerta = fields.Selection([
        ("nenhuma", "Sem ressalva"),
        ("atencao", "Atenção"),
        ("grave", "Deixa a conta negativa"),
    ], compute="_compute_previa", default="nenhuma")

    def _gz_texto_alerta(self):
        """Avisa, não impede — em três níveis.

        A versão anterior só falava quando o valor EXCEDIA o saldo. Com
        R$ 5.000 na conta e transferência de R$ 5.000, o saldo ia a zero em
        silêncio — e a diferença entre zerar e ficar negativo é justamente
        o que o operador precisa saber antes de confirmar.

        Três níveis, porque as situações são diferentes:

        * **grave** — a conta fica negativa. Em conta bancária isso é
          juros de cheque especial; em caixa, é impossível (dinheiro
          físico não fica negativo) e portanto indica erro de lançamento
          em algum lugar.
        * **atenção** — sobra menos de 10% do saldo, ou a conta zera. Não
          é erro, mas costuma ser transferência calculada errado.
        * **nenhuma** — segue.

        Nenhum dos três bloqueia. Saldo contábil divergente do bancário é
        rotina quando a conciliação atrasa, e travar a operação empurraria
        o operador a resolver por fora do sistema — onde nada é
        registrado.
        """
        self.ensure_one()
        if not (self.journal_origem_id and self.valor):
            return ""

        sobra = self.saldo_origem - self.valor
        moeda = self.currency_id.symbol or "R$"
        fmt = lambda v: "%s %s" % (moeda, _brl(v))  # noqa: E731

        if sobra < 0:
            extra = (_(
                " Em conta de caixa isso não deveria acontecer — dinheiro "
                "físico não fica negativo, então há lançamento faltando ou "
                "errado em algum lugar."
            ) if self.journal_origem_id.type == "cash" else _(
                " A conta entra em saldo negativo, o que costuma significar "
                "juros de cheque especial."
            ))
            return _(
                "ATENÇÃO: %(origem)s ficaria com %(sobra)s — saldo "
                "NEGATIVO.%(extra)s\n\n"
                "Saldo atual: %(saldo)s. Se a conciliação estiver "
                "atrasada, o saldo real pode ser maior — confira antes de "
                "confirmar."
            ) % {
                "origem": self.journal_origem_id.name,
                "sobra": fmt(sobra),
                "extra": extra,
                "saldo": fmt(self.saldo_origem),
            }

        if self.saldo_origem and sobra == 0:
            return _(
                "%(origem)s ficaria com saldo ZERO. Confirme se é essa a "
                "intenção — transferir o saldo inteiro é comum em "
                "recolhimento de caixa, e incomum entre bancos."
            ) % {"origem": self.journal_origem_id.name}

        if self.saldo_origem > 0 and sobra < self.saldo_origem * 0.10:
            return _(
                "%(origem)s ficaria com %(sobra)s — menos de 10%% do saldo "
                "atual. Confira se o valor está certo."
            ) % {
                "origem": self.journal_origem_id.name,
                "sobra": fmt(sobra),
            }

        return ""

    def _gz_gravidade(self):
        """Nível do alerta, para a tela escolher a cor."""
        self.ensure_one()
        if not (self.journal_origem_id and self.valor):
            return "nenhuma"
        sobra = self.saldo_origem - self.valor
        if sobra < 0:
            return "grave"
        if self.saldo_origem and (
                sobra == 0 or sobra < self.saldo_origem * 0.10):
            return "atencao"
        return "nenhuma"

    # ------------------------------------------------------------------
    # Validação
    # ------------------------------------------------------------------
    @api.constrains("journal_origem_id", "journal_destino_id", "valor",
                    "company_id")
    def _check_transferencia(self):
        for rec in self:
            if rec.modo == "grupo":
                if not rec.empresa_destino_id:
                    raise UserError(_(
                        "Escolha a empresa de destino."))
                if rec.empresa_destino_id == rec.company_id:
                    raise UserError(_(
                        "A empresa de destino é a mesma de origem. Para "
                        "mover entre contas da mesma empresa, use o tipo "
                        "\"Entre contas desta empresa\"."))
                raiz_origem = rec._gz_raiz_cnpj(rec.company_id)
                raiz_destino = rec._gz_raiz_cnpj(rec.empresa_destino_id)
                if not raiz_origem or not raiz_destino:
                    raise UserError(_(
                        "Uma das empresas está sem CNPJ, e a raiz é o "
                        "que distingue estabelecimento de pessoa "
                        "jurídica diferente."))
                if raiz_origem != raiz_destino:
                    # A RECUSA QUE PROTEGE. Dinheiro entre pessoas
                    # jurídicas distintas é MÚTUO: constitui direito de
                    # um lado e obrigação do outro, exige contrato e tem
                    # IOF. Sem contrato, a Receita reclassifica como
                    # receita da recebedora ou distribuição disfarçada
                    # de lucros na pagadora.
                    raise UserError(_(
                        "%(origem)s (CNPJ %(r1)s) e %(destino)s (CNPJ "
                        "%(r2)s) são pessoas jurídicas DIFERENTES.\n\n"
                        "Mover dinheiro entre elas não é transferência: "
                        "é MÚTUO — operação de crédito que constitui "
                        "direito e obrigação no balanço, exige contrato "
                        "e tem IOF.\n\n"
                        "Esta tela move dinheiro entre estabelecimentos "
                        "do mesmo CNPJ. Para o mútuo, lance pelo extrato "
                        "nas contas 1.02.01.01.03 (quem empresta) e "
                        "2.01.01.17.03 (quem recebe), com o contrato "
                        "anexado."
                    ) % {
                        "origem": rec.company_id.name,
                        "r1": raiz_origem,
                        "destino": rec.empresa_destino_id.name,
                        "r2": raiz_destino,
                    })
                if rec.valor <= 0:
                    raise UserError(_(
                        "O valor precisa ser maior que zero."))
                if rec.journal_destino_id and \
                        rec.journal_destino_id.company_id != rec.empresa_destino_id:
                    raise UserError(_(
                        "O diário %(d)s não é de %(e)s.") % {
                            "d": rec.journal_destino_id.display_name,
                            "e": rec.empresa_destino_id.name})
                continue

            if not rec.journal_destino_id:
                raise UserError(_("Escolha a conta de destino."))
            if rec.journal_origem_id == rec.journal_destino_id:
                raise UserError(_(
                    "A conta de saída e a de entrada são a mesma "
                    "(%s).\n\nUma transferência precisa de dois lugares "
                    "diferentes."
                ) % rec.journal_origem_id.name)
            if rec.valor <= 0:
                raise UserError(_(
                    "Informe um valor maior que zero."))
            # Empresas diferentes: transferência entre CNPJs distintos não
            # é movimento interno, é operação entre entidades — precisa de
            # documento e conta corrente de coligada.
            empresas = {rec.journal_origem_id.company_id,
                        rec.journal_destino_id.company_id}
            if len(empresas) > 1:
                raise UserError(_(
                    "As contas são de empresas diferentes.\n\n"
                    "Movimento entre CNPJs distintos não é transferência "
                    "interna: é operação entre entidades, e precisa de "
                    "documento e conta corrente de coligada."))

    def action_ver_historico(self):
        """Lista das transferências já feitas.

        Fica no rodapé do wizard, e não num segundo item de menu: quem
        clica em "Transferências" quer fazer uma; consultar o histórico é
        o caso secundário e cabe a um clique de distância.
        """
        return self.env.ref(
            "gz_financeiro_br.action_gz_transferencias_lista"
        ).read()[0]

    # ------------------------------------------------------------------
    # Execução
    # ------------------------------------------------------------------
    # ------------------------------------------------------------------
    # Modo grupo
    # ------------------------------------------------------------------
    @api.model
    def _gz_raiz_cnpj(self, empresa):
        """Os oito primeiros dígitos do CNPJ — a raiz.

        `29.979.661/0001-92` e `29.979.661/0002-73` compartilham a raiz
        `29979661`: são a MESMA pessoa jurídica, em estabelecimentos
        diferentes. Mover dinheiro entre elas não cria direito nem
        obrigação — é o mesmo patrimônio mudando de conta.
        """
        digitos = "".join(c for c in (empresa.vat or "") if c.isdigit())
        return digitos[:8] if len(digitos) >= 8 else ""

    @api.onchange("modo", "empresa_destino_id")
    def _onchange_gz_modo(self):
        """Restringe o destino às empresas da mesma raiz."""
        if self.modo != "grupo":
            self.empresa_destino_id = False
            return {}
        raiz = self._gz_raiz_cnpj(self.company_id)
        if not raiz:
            return {"warning": {
                "title": _("Empresa sem CNPJ"),
                "message": _(
                    "A empresa %s não tem CNPJ cadastrado, e a raiz é o "
                    "que distingue estabelecimento de pessoa jurídica "
                    "diferente. Preencha em Configurações → Empresas."
                ) % self.company_id.name,
            }}
        irmas = self.env["res.company"].sudo().search([
            ("id", "!=", self.company_id.id),
        ]).filtered(lambda c: self._gz_raiz_cnpj(c) == raiz)
        return {"domain": {"empresa_destino_id": [("id", "in", irmas.ids)]}}

    def _gz_conta_liquidez(self, empresa):
        """Conta de trânsito entre estabelecimentos.

        Compartilhada pelas cinco empresas — é o que faz as duas pernas
        se anularem na consolidação. Se o saldo dela não zerar no
        fechamento, um dos lados não foi lançado, e é essa a verificação
        que o `gz_fechamento` faz.
        """
        # BUSCA POR `with_company`, não por `code` direto.
        #
        # No Odoo 19 o código da conta é POR EMPRESA — vive em
        # `code_mapping_ids`, e o campo `code` é computado a partir da
        # empresa do contexto. Um `search([("code", "=", ...)])` sem
        # contexto não encontra nada, em silêncio.
        #
        # Foi o que aconteceu ao testar: a conta existia e a busca
        # devolvia vazio.
        Conta = self.env["account.account"].sudo().with_company(empresa)
        conta = Conta.search([
            ("code", "=", "1.01.01.12.00"),
            ("company_ids", "in", [empresa.id]),
        ], limit=1)
        if not conta:
            # Rede de segurança: em base onde o código foi cadastrado
            # diferente, o nome resolve.
            conta = Conta.search([
                ("name", "=", "Transferência de liquidez"),
                ("company_ids", "in", [empresa.id]),
            ], limit=1)
        if not conta:
            raise UserError(_(
                "A conta 1.01.01.12.00 (Transferência de liquidez) não "
                "está disponível em %s.\n\n"
                "Ela é a conta de trânsito entre estabelecimentos, e "
                "precisa estar ativa e compartilhada nas empresas do "
                "grupo."
            ) % empresa.name)
        return conta

    def _gz_conta_transferencia(self, empresa):
        """Conta de transferências internas da empresa (D-9, T15).

        É a nativa do Odoo (`res.company.transfer_account_id`, em
        Configurações › Contabilidade › Contas padrão). Cada perna da
        transferência de grupo deixa nela um item aberto, que a linha do
        extrato daquela empresa concilia depois. Precisa aceitar
        conciliação — sem isso o item nunca fecha.
        """
        conta = empresa.sudo().transfer_account_id
        if not conta or not conta.reconcile:
            raise UserError(_(
                "Configure a conta de transferências internas da empresa "
                "%s em Configurações › Contabilidade (Contas padrão › "
                "Transferência interna), marcada para permitir "
                "conciliação.\n\n"
                "É nela que cada lado da transferência fica aberto até a "
                "linha do extrato chegar e ser conciliada."
            ) % empresa.name)
        return conta

    def _gz_transferir_grupo(self):
        """Duas pernas, uma em cada empresa, ambas POSTADAS.

        **Por que não usa `account.payment` com par interno.** O
        mecanismo nativo trabalha dentro de uma empresa: ele não sabe
        criar a perna oposta noutra `res.company`, com outro diário e
        outro plano. Aqui são dois lançamentos independentes, ligados
        pela referência e pela conta compartilhada.

        **Por que nascem postadas.** O item aberto na conta de
        transferências de cada empresa tem de existir no momento da
        transferência, para a linha do extrato achar contra o que casar.
        Rascunho não gera item conciliável. O saldo do BANCO só muda
        quando a linha do extrato entra (D-9): é o extrato que prova que
        o dinheiro saiu e chegou.

        **Sobre a reconciliação.** Entre as empresas, não há: as linhas
        estão em empresas distintas e o Odoo não as liga. As pernas na
        conta de trânsito compartilhada se ANULAM na consolidação — e o
        fechamento verifica isso. Dentro de cada empresa, a perna deixa um
        item aberto na conta de transferências internas
        (`transfer_account_id`), e é a linha do extrato que o concilia: o
        banco só é movimentado pelo extrato (D-9).
        """
        self.ensure_one()
        origem = self.company_id
        destino = self.empresa_destino_id
        Move = self.env["account.move"].sudo()

        # O DIÁRIO ESCOLHIDO, ou o banco da empresa de destino.
        #
        # A primeira versão usava `order="type desc"` para "preferir
        # banco" — e escolhia CAIXA. `bank` e `cash` ordenam
        # alfabeticamente, e em ordem decrescente `cash` vem primeiro.
        # Uma transferência via PIX cairia no caixa, e o erro só
        # apareceria na conciliação do extrato, semanas depois.
        #
        # Ordenar por texto para expressar preferência de negócio é
        # frágil por natureza. Aqui o filtro é explícito: banco, porque
        # transferência entre estabelecimentos é PIX ou TED.
        if self.journal_destino_id:
            diario_destino = self.journal_destino_id
        else:
            Diario = self.env["account.journal"].sudo()
            diario_destino = Diario.search([
                ("company_id", "=", destino.id),
                ("type", "=", "bank"),
            ], order="sequence, id", limit=1)
            if not diario_destino:
                # Sem banco, o caixa serve — mas é decisão consciente,
                # não resultado de ordenação alfabética.
                diario_destino = Diario.search([
                    ("company_id", "=", destino.id),
                    ("type", "=", "cash"),
                ], order="sequence, id", limit=1)
        if not diario_destino:
            raise UserError(_(
                "%s não tem diário de banco nem de caixa. Sem ele não há "
                "onde registrar a entrada."
            ) % destino.name)
        if diario_destino.company_id != destino:
            raise UserError(_(
                "O diário %(diario)s pertence a %(dono)s, não a "
                "%(destino)s."
            ) % {"diario": diario_destino.display_name,
                 "dono": diario_destino.company_id.name,
                 "destino": destino.name})

        referencia = _("Transferência %(de)s → %(para)s") % {
            "de": origem.name, "para": destino.name}
        memo = self.observacao or referencia

        # D-9 (T15, 11/10/2026): as pernas NÃO tocam a conta do banco.
        #
        # A versão anterior lançava cada perna na `default_account_id` do
        # diário. Quando a linha do extrato chegava — e ela já movimenta o
        # banco por definição — o banco era movimentado DUAS vezes, e a
        # tentativa de casar a linha com a perna do banco criava uma
        # segunda linha de liquidez no move do extrato (erro engolido por
        # `except Exception`, move do extrato largado em rascunho).
        #
        # Agora: em A, débito na conta de trânsito entre estabelecimentos
        # (`_gz_conta_liquidez`) e crédito na conta de transferências
        # internas de A (`res.company.transfer_account_id`); em B, débito
        # na de B e crédito na de trânsito. Cada empresa fica com um item
        # aberto na sua conta de transferências, e a linha do extrato de
        # cada lado casa contra ele. O banco é movimentado só pelo extrato.
        transf_origem = self._gz_conta_transferencia(origem)
        transf_destino = self._gz_conta_transferencia(destino)
        liquidez_origem = self._gz_conta_liquidez(origem)
        liquidez_destino = self._gz_conta_liquidez(destino)

        saida = Move.with_company(origem).create({
            "move_type": "entry",
            "date": self.data,
            "ref": referencia,
            "company_id": origem.id,
            "journal_id": self.journal_origem_id.id,
            "line_ids": [
                (0, 0, {
                    "name": memo,
                    "account_id": liquidez_origem.id,
                    "debit": self.valor,
                    "credit": 0.0,
                }),
                (0, 0, {
                    "name": memo,
                    "account_id": transf_origem.id,
                    "debit": 0.0,
                    "credit": self.valor,
                }),
            ],
        })

        entrada = Move.with_company(destino).create({
            "move_type": "entry",
            "date": self.data,
            "ref": referencia,
            "company_id": destino.id,
            "journal_id": diario_destino.id,
            "line_ids": [
                (0, 0, {
                    "name": memo,
                    "account_id": transf_destino.id,
                    "debit": self.valor,
                    "credit": 0.0,
                }),
                (0, 0, {
                    "name": memo,
                    "account_id": liquidez_destino.id,
                    "debit": 0.0,
                    "credit": self.valor,
                }),
            ],
        })

        (saida | entrada).action_post()
        # C27: cada perna conhece a outra — estorno e cancelamento valem
        # para as duas (account_move_transferencia.py).
        saida.gz_transferencia_par_id = entrada
        entrada.gz_transferencia_par_id = saida
        # Aberto a partir de uma linha de extrato (`gz_linha_extrato_id`
        # no contexto), o wizard só registra as pernas: NUNCA altera o
        # move do extrato. A conciliação da linha com o item aberto na
        # conta de transferências é da tela de conciliação.

        # RASTRO NAS DUAS. O `sudo` grava em empresa onde o usuário pode
        # não entrar; sem registrar quem foi, o lançamento fica sem autor
        # visível — e é a primeira pergunta de qualquer auditoria.
        for lancamento, outro, papel in (
                (saida, entrada, _("saída")),
                (entrada, saida, _("entrada"))):
            lancamento.message_post(body=_(
                "%(papel)s de %(valor)s registrada por %(quem)s. "
                "Contrapartida: %(outro)s em %(empresa)s."
            ) % {
                "papel": papel.capitalize(),
                "valor": self._brl_moeda(self.valor),
                "quem": self.env.user.name,
                "outro": outro.name,
                "empresa": outro.company_id.name,
            })

        _logger.info(
            "GZ transferência de grupo: %s de %s para %s (%s / %s).",
            self.valor, origem.name, destino.name, saida.name, entrada.name)

        return {
            "type": "ir.actions.act_window",
            "name": _("Transferência registrada"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", (saida | entrada).ids)],
            "context": {"create": False, "allowed_company_ids":
                        [origem.id, destino.id]},
        }

    # ------------------------------------------------------------------
    # Integração com a conciliação bancária
    # ------------------------------------------------------------------
    def _gz_linha_do_contexto(self):
        """A linha de extrato que abriu este wizard, se houver."""
        lid = self.env.context.get("gz_linha_extrato_id")
        if not lid:
            return self.env["account.bank.statement.line"]
        return self.env["account.bank.statement.line"].browse(lid).exists()

    def _gz_conciliar_extrato_interna(self, pernas):
        """Transferência interna: o payment usa transitória, então o
        caminho é o padrão — casar com o pagamento."""
        linha = self._gz_linha_do_contexto()
        if not linha or not hasattr(linha, "gz_conciliar_com_pagamento"):
            return
        for pag in pernas:
            if pag.journal_id == linha.journal_id:
                try:
                    linha.gz_conciliar_com_pagamento(pag)
                except Exception as exc:  # noqa: BLE001
                    _logger.warning("Transferência interna: linha %s não "
                                    "conciliada: %s", linha.id, exc)
                break

    def _brl_moeda(self, valor):
        return _brl(valor)

    def action_transferir(self):
        """Cria a transferência.

        Um único pagamento com ``is_internal_transfer``: a perna oposta,
        a conciliação na conta de trânsito e o método de pagamento são
        tratados em ``account_payment_transferencia``.

        A primeira versão criava os DOIS pagamentos aqui e os ligava
        depois. Funcionava aparentemente, e deixava a conta de
        transferência com saldo aberto crescendo a cada operação — porque
        ninguém conciliava as pernas. Passar pelo mecanismo estendido
        resolve isso e o método de pagamento de uma vez.
        """
        self.ensure_one()
        self._check_transferencia()

        # O modo GRUPO tem caminho próprio: o `account.payment` com par
        # interno trabalha dentro de UMA empresa e não sabe criar a
        # perna oposta noutra `res.company`.
        if self.modo == "grupo":
            return self._gz_transferir_grupo()

        pagamento = self.env["account.payment"].create({
            "is_internal_transfer": True,
            "payment_type": "outbound",
            "partner_type": "customer",
            "partner_id": self.company_id.partner_id.id,
            "journal_id": self.journal_origem_id.id,
            "destination_journal_id": self.journal_destino_id.id,
            "amount": self.valor,
            "date": self.data,
            "memo": self.observacao or _("Transferência entre contas"),
            "company_id": self.company_id.id,
        })
        pagamento.action_post()

        pernas = pagamento | pagamento.paired_internal_transfer_payment_id
        self._gz_conciliar_extrato_interna(pernas)

        _logger.info(
            "GZ transferência: %s de %s para %s (%s).",
            self.valor, self.journal_origem_id.name,
            self.journal_destino_id.name, pagamento.name)

        return {
            "type": "ir.actions.act_window",
            "name": _("Transferência registrada"),
            "res_model": "account.payment",
            "view_mode": "list,form",
            "domain": [("id", "in", pernas.ids)],
            "context": {"create": False},
        }


def _brl(valor):
    """Formata no padrão brasileiro: 1.234,56."""
    return "{:,.2f}".format(float(valor or 0)).replace(
        ",", "X").replace(".", ",").replace("X", ".")
