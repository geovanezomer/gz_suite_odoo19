# -*- coding: utf-8 -*-
"""Caixa da recepção: um livro caixa — entradas, saídas e saldo.

A RECEPÇÃO É DONA DO CAIXA (28/09/2026): abre, lança e fecha. São
trocados, e o financeiro não fecha o caixa de cada unidade. Ao FECHAR, o
sistema contabiliza sozinho — um lançamento com as saídas e entradas do
dia, cada uma na conta da sua categoria. Faltou conta? O dia fecha do
mesmo jeito e a contabilização fica PENDENTE para o financeiro: nunca
trava a recepção, e ela nunca vê erro contábil.

O dinheiro gira na gaveta (repasses, água, café) e o saldo passa de um
dia para o outro. Depósito no banco só existe se a unidade configurar o
banco; em branco, a opção nem aparece.

O saldo é o DINHEIRO QUE DÁ PARA CONTAR. PIX cai no banco: aparece como
informação, sem mexer no saldo da gaveta.

Nada se apaga: um lançamento errado se ESTORNA, com motivo.
"""
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

_logger = logging.getLogger(__name__)

GRUPO_FINANCEIRO = "account.group_account_user"
#: Quem opera o caixa: abre, lança, estorna e fecha (a recepção da clínica implica).
GRUPO_CAIXA = "gz_clinica_caixa.group_caixa_recepcao"


def arredondar(valor):
    return round(float(valor or 0.0), 2)


class GzCaixaCategoria(models.Model):
    _name = "gz.caixa.categoria"
    _description = "Categoria do caixa da recepção"
    _order = "tipo, sequence, id"

    name = fields.Char("Categoria", required=True, translate=True)
    tipo = fields.Selection([("entrada", "Entrada"), ("saida", "Saída")], required=True, default="saida")
    icone = fields.Char("Ícone", default="fa-money",
                        help="Ícone do Odoo (Font Awesome 4.7), mostrado no cartão da recepção: "
                             "fa-tint, fa-coffee, fa-wrench... Outro texto vira fa-money.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    deposito = fields.Boolean(
        "Depósito no banco", help="A saída que leva dinheiro da gaveta ao banco da unidade. "
        "Só aparece se a unidade tiver o banco de depósito configurado.")
    automatica = fields.Boolean(
        "Automática", help="Usada pelos lançamentos que o sistema faz sozinho (ex.: "
        "coparticipação recebida em dinheiro). Não aparece como cartão.")
    account_id = fields.Many2one(
        "account.account", "Conta contábil", company_dependent=True,
        help="Onde o financeiro lança esta categoria na conferência. Cada empresa "
             "tem a sua. Em branco, vale a conta padrão do caixa da unidade.")


    def _gz_icone(self):
        """UIX-08 (avaliação de 11/11/2026): a tela usa o ícone do Odoo, não emoji. O que não for
        uma classe `fa-*` (o emoji de antes desta versão, um texto qualquer) vira o padrão."""
        self.ensure_one()
        return self.icone if re.fullmatch(r"fa-[a-z0-9-]+", self.icone or "") else "fa-money"


class ResCompanyCaixa(models.Model):
    _inherit = "res.company"

    gz_caixa_journal_id = fields.Many2one(
        "account.journal", "Diário do dinheiro da recepção",
        domain="[('type', '=', 'cash'), ('company_id', '=', id)]",
        help="O diário de caixa onde a recepção recebe em DINHEIRO. As coparticipações "
             "recebidas nele entram sozinhas no livro caixa.")
    gz_caixa_fundo_troco = fields.Float(
        "Fundo de troco", default=100.0,
        help="Valor que fica sempre na gaveta para troco.")
    gz_caixa_sugerir_recolher = fields.Boolean(
        "Sugerir depositar o que passar do fundo", default=True,
        help="No fechamento, mostra quanto pode ir ao banco sem mexer no fundo de "
             "troco. Só vale com o banco de depósito configurado.")
    gz_caixa_deposito_journal_id = fields.Many2one(
        "account.journal", "Banco para depósito",
        domain="[('type', '=', 'bank'), ('company_id', '=', id)]",
        help="OPCIONAL. Em branco, a recepção nunca deposita: o dinheiro gira na "
             "gaveta. Configurado, aparece a saída \"Depósito no banco\". O fechamento "
             "lança o depósito na conta de transferência entre contas da empresa; a "
             "linha do extrato do banco casa com ela na conciliação.")
    gz_caixa_conta_despesa_id = fields.Many2one(
        "account.account", "Conta padrão de despesas do caixa",
        help="Usada na conferência para a categoria sem conta própria.")
    gz_caixa_conta_quebra_id = fields.Many2one(
        "account.account", "Conta de quebra de caixa",
        help="Onde vai a diferença entre o contado e o esperado, na contabilização.")
    # CLI-3 (pacote 0811p, 12/11/2026; no 20, `caixa_res_company.py`): a contrapartida do dinheiro
    # que já estava na gaveta no PRIMEIRO dia do livro desta unidade.
    gz_caixa_conta_implantacao_id = fields.Many2one(
        "account.account", "Conta de implantação do caixa",
        help="Contrapartida do saldo de partida: o dinheiro que já estava na gaveta no PRIMEIRO "
             "dia do caixa desta unidade. Em branco, vale a conta de lucros acumulados da "
             "empresa (a do saldo de abertura do Odoo). Se a conta do caixa já tiver o saldo "
             "(o contador lançou o balanço de abertura), nada é lançado de novo.")
    # OBSOLETO (28/09/2026): a foto do comprovante deixou de existir. Fica por
    # UMA versão, para a atualização de quem já instalou não cair; sai na próxima.
    gz_caixa_foto_acima = fields.Float("(obsoleto)")


class ResConfigSettingsCaixa(models.TransientModel):
    _inherit = "res.config.settings"

    gz_caixa_journal_id = fields.Many2one(related="company_id.gz_caixa_journal_id", readonly=False)
    gz_caixa_fundo_troco = fields.Float(related="company_id.gz_caixa_fundo_troco", readonly=False)
    gz_caixa_sugerir_recolher = fields.Boolean(related="company_id.gz_caixa_sugerir_recolher",
                                               readonly=False)
    gz_caixa_deposito_journal_id = fields.Many2one(related="company_id.gz_caixa_deposito_journal_id",
                                                   readonly=False)
    gz_caixa_foto_acima = fields.Float(related="company_id.gz_caixa_foto_acima")   # obsoleto
    gz_caixa_conta_despesa_id = fields.Many2one(related="company_id.gz_caixa_conta_despesa_id",
                                                readonly=False)
    gz_caixa_conta_quebra_id = fields.Many2one(related="company_id.gz_caixa_conta_quebra_id",
                                               readonly=False)
    gz_caixa_conta_implantacao_id = fields.Many2one(
        related="company_id.gz_caixa_conta_implantacao_id", readonly=False)


class GzCaixaDia(models.Model):
    _name = "gz.caixa.dia"
    _description = "Dia do caixa da recepção"
    _inherit = ["mail.thread"]
    _order = "data desc, id desc"

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one("res.company", "Unidade", required=True, index=True,
                                 default=lambda s: s.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    # ARQ-1 (pacote B3): o dia da UNIDADE, não o do fuso do usuário (gz_base.hoje)
    data = fields.Date(required=True, default=lambda s: hoje_da_unidade(s.env), index=True)
    estado = fields.Selection([("aberto", "Aberto"), ("fechado", "Fechado")], default="aberto",
                              required=True, tracking=True, index=True)
    saldo_anterior = fields.Monetary("Saldo do dia anterior", readonly=True,
                                     help="O que foi contado no fechamento anterior.")
    abertura_contado = fields.Monetary("Contado na abertura", readonly=True)
    abertura_diferenca = fields.Monetary("Diferença na abertura", readonly=True)
    abertura_motivo = fields.Text("Motivo da diferença na abertura", readonly=True)
    movimento_ids = fields.One2many("gz.caixa.movimento", "dia_id", "Movimentos")
    total_entradas = fields.Monetary(compute="_compute_totais", store=True)
    total_saidas = fields.Monetary(compute="_compute_totais", store=True)
    saldo_esperado = fields.Monetary("Saldo esperado", compute="_compute_totais", store=True)
    fechamento_contado = fields.Monetary("Contado no fechamento", readonly=True)
    fechamento_diferenca = fields.Monetary("Diferença no fechamento", readonly=True)
    fechamento_motivo = fields.Text("Motivo da diferença no fechamento", readonly=True)
    aberto_por = fields.Many2one("res.users", readonly=True)
    aberto_em = fields.Datetime(readonly=True)
    fechado_por = fields.Many2one("res.users", readonly=True)
    fechado_em = fields.Datetime(readonly=True)
    move_id = fields.Many2one("account.move", "Lançamento contábil", readonly=True)
    # OBSOLETOS (28/09/2026): não há mais conferência do financeiro. Ficam por
    # UMA versão, para a atualização de quem já instalou não cair.
    conferido_por = fields.Many2one("res.users", "(obsoleto)", readonly=True)
    conferido_em = fields.Datetime("(obsoleto)", readonly=True)
    contabil_pendente = fields.Boolean("Contabilização pendente", readonly=True, index=True)
    contabil_motivo = fields.Char("Por que ficou pendente", readonly=True)
    implantacao = fields.Boolean(
        "Implantação do livro", readonly=True,
        help="Primeiro dia do caixa da unidade: o contado na abertura é o saldo de partida (não "
             "é quebra) e é contabilizado contra a conta de implantação.")

    _um_por_dia = models.Constraint("unique(company_id, data)",
                                    "Já existe um caixa desta unidade neste dia.")

    @api.depends("company_id", "data")
    def _compute_name(self):
        for dia in self:
            dia.name = _("Caixa %(u)s — %(d)s") % {
                "u": dia.company_id.name or "", "d": dia.data.strftime("%d/%m/%Y") if dia.data else ""}

    @api.depends("abertura_contado", "movimento_ids.valor", "movimento_ids.tipo")
    def _compute_totais(self):
        for dia in self:
            ent = sum(m.valor for m in dia.movimento_ids if m.tipo == "entrada")
            sai = sum(m.valor for m in dia.movimento_ids if m.tipo == "saida")
            dia.total_entradas, dia.total_saidas = ent, sai
            dia.saldo_esperado = arredondar(dia.abertura_contado + ent - sai)

    # ── Qual dia ──────────────────────────────────────────────────────
    @api.model
    def _gz_dia_aberto(self, company=None):
        company = company or self.env.company
        return self.sudo().search([("company_id", "=", company.id), ("estado", "=", "aberto")],
                                  order="data desc", limit=1)

    @api.model
    def _gz_ultimo_fechado(self, company=None):
        company = company or self.env.company
        return self.sudo().search([("company_id", "=", company.id),
                                   ("estado", "=", "fechado")],
                                  order="data desc", limit=1)

    # ── Quem opera ────────────────────────────────────────────────────
    @api.model
    def _gz_conferir_operador(self, empresa):
        """Conferência ANTES do `sudo` dos métodos da tela (onda a5, AC8).

        A tela chama `gz_tela`, `gz_abrir`, `gz_lancar`, `gz_fechar` e
        `gz_estornar` por `orm.call`: são públicos, e no Odoo 19 o `call_kw`
        não confere ACL nem ids. Como gravam com `sudo` (a recepção só LÊ o
        caixa pela ACL), o portal e qualquer interno da unidade — a secretária
        do autoatendimento inclusive — operavam o caixa por RPC. Fora de `su`:
        só quem opera o caixa (`GRUPO_CAIXA`) e numa unidade ATIVA dele."""
        if not self.env.su and not self.env.user.has_group(GRUPO_CAIXA):
            raise AccessError(_("Só quem opera o caixa da recepção abre, lança, estorna "
                                "e fecha o caixa."))
        if empresa not in self.env.companies:
            raise UserError(_("Este caixa é de outra unidade."))

    # ── Abrir ─────────────────────────────────────────────────────────
    @api.model
    def gz_abrir(self, contado, motivo=None):
        """Abre o dia com a CONTAGEM da gaveta. A diferença para o que foi
        deixado ontem (sumiu dinheiro de um dia para o outro?) exige motivo.

        CLI-3 (pacote 0811p; no 20, `caixa_dia.py`): no PRIMEIRO dia da unidade não há com o que
        comparar — é a implantação do livro, e o contado é o saldo de partida: sem motivo, sem
        "quebra" (antes, o fundo de troco inteiro virava "Quebra na abertura")."""
        company = self.env.company
        self._gz_conferir_operador(company)
        if self._gz_dia_aberto(company):
            raise UserError(_("O caixa já está aberto."))
        hoje = hoje_da_unidade(self.env, company)
        if self.sudo().search_count([("company_id", "=", company.id), ("data", "=", hoje)]):
            raise UserError(_("O caixa de hoje já foi fechado. Ele reabre amanhã."))
        contado = arredondar(contado)
        if contado < 0:
            raise UserError(_("O valor contado não pode ser negativo."))
        anterior = self._gz_ultimo_fechado(company)
        saldo_anterior = arredondar(anterior.fechamento_contado) if anterior else contado
        diferenca = arredondar(contado - saldo_anterior)
        if diferenca and not (motivo or "").strip():
            raise UserError(_("A gaveta tem %(c)s, mas ficaram %(a)s no último fechamento. "
                              "Explique a diferença para abrir.") % {
                "c": self._gz_moeda(contado), "a": self._gz_moeda(saldo_anterior)})
        dia = self.sudo().create({
            "company_id": company.id, "data": hoje, "saldo_anterior": saldo_anterior,
            "abertura_contado": contado, "abertura_diferenca": diferenca,
            "abertura_motivo": (motivo or "").strip() or False,
            "aberto_por": self.env.uid, "aberto_em": fields.Datetime.now(),
            "implantacao": not anterior and contado > 0,
        })
        dia._gz_sincronizar()
        return dia.id

    def _gz_da_unidade(self):
        """As ações rodam com sudo por dentro: sem esta checagem, uma chamada
        forjada lançaria no caixa de OUTRA unidade — ou quem não opera o
        caixa lançaria no da própria (`_gz_conferir_operador`)."""
        self.ensure_one()
        # Lida com privilégio: sem isso, quem é de outra unidade receberia
        # um erro técnico de acesso em vez desta mensagem.
        self._gz_conferir_operador(self.sudo().company_id)
        return self.sudo()

    # ── Lançar ────────────────────────────────────────────────────────
    def gz_lancar(self, tipo, categoria_id, valor, descricao, foto=None):
        self.ensure_one()
        dia = self._gz_da_unidade()
        if dia.estado != "aberto":
            raise UserError(_("O caixa não está aberto."))
        valor = arredondar(valor)
        if valor <= 0:
            raise UserError(_("Informe um valor maior que zero."))
        categoria = self.env["gz.caixa.categoria"].sudo().browse(int(categoria_id or 0)).exists()
        if not categoria or categoria.tipo != tipo or categoria.automatica:
            raise UserError(_("Escolha uma categoria."))
        descricao = " ".join((descricao or "").split())
        if len(descricao) < 3:
            raise UserError(_("Descreva o lançamento (ex.: 2 galões de água)."))
        if categoria.deposito and not dia.company_id.gz_caixa_deposito_journal_id:
            raise UserError(_("Esta unidade não tem banco de depósito configurado."))
        if tipo == "saida" and valor > dia.saldo_esperado + 0.001:
            raise UserError(_("A gaveta tem %(s)s, e esta saída é de %(v)s.") % {
                "s": self._gz_moeda(dia.saldo_esperado), "v": self._gz_moeda(valor)})
        movimento = self.env["gz.caixa.movimento"].sudo().create({
            "dia_id": dia.id, "tipo": tipo, "categoria_id": categoria.id, "valor": valor,
            "descricao": descricao, "foto": foto.split(",", 1)[-1] if foto else False,
            "usuario_id": self.env.uid,
        })
        return movimento.id

    def gz_estornar(self, movimento_id, motivo):
        """Lançamento errado se ESTORNA (nunca se apaga), no mesmo dia aberto."""
        self.ensure_one()
        dia = self._gz_da_unidade()
        if dia.estado != "aberto":
            raise UserError(_("Só se estorna com o caixa aberto."))
        original = dia.movimento_ids.filtered(lambda m: m.id == int(movimento_id or 0))
        if not original or original.estorno_de_id or original.estornado_por_id:
            raise UserError(_("Este lançamento não pode ser estornado."))
        if original.payment_id:
            raise UserError(_("Este lançamento veio de um recebimento. Cancele o recebimento "
                              "na consulta; o caixa acompanha."))
        motivo = " ".join((motivo or "").split())
        if len(motivo) < 3:
            raise UserError(_("Diga por que está estornando."))
        inverso = "saida" if original.tipo == "entrada" else "entrada"
        if inverso == "saida" and original.valor > dia.saldo_esperado + 0.001:
            raise UserError(_("A gaveta não tem saldo para este estorno."))
        estorno = self.env["gz.caixa.movimento"].sudo().create({
            "dia_id": dia.id, "tipo": inverso, "categoria_id": original.categoria_id.id,
            "valor": original.valor, "descricao": _("Estorno: %(d)s (%(m)s)") % {
                "d": original.descricao, "m": motivo},
            "usuario_id": self.env.uid, "estorno_de_id": original.id,
        })
        original.estornado_por_id = estorno
        return estorno.id

    # ── Recebimentos automáticos ──────────────────────────────────────
    def _gz_sincronizar(self):
        """Traz os pagamentos em DINHEIRO do dia (diário do caixa) que ainda
        não estão no livro. Não duplica: cada pagamento vira um lançamento.

        B5 (levantamento de 11/11/2026): também o recebimento lançado DEPOIS do último
        fechamento com uma data anterior (ontem, o fim de semana) — antes ele não entrava em caixa
        nenhum, e o dinheiro na gaveta virava diferença no fechamento. Entra no caixa aberto com a
        data dele na descrição ("Recebimento de dd/mm/aaaa lançado depois"; a saída, "Pagamento
        de ..."). O que foi lançado
        ANTES do último fechamento não reaparece: aquele dia já o viu (ou explicou a diferença) —
        e isso também segura o acumulado de antes desta versão.

        FIN-2 / BUG-03 (avaliação de 11/11/2026): o recebimento que SAIU de válido depois de
        entrar no livro (cancelado, voltou a rascunho, mudou de valor) ganha o estorno automático
        aqui — `_gz_acompanhar_desfeitos`. O corrigido e lançado de novo volta com o valor novo."""
        Movimento = self.env["gz.caixa.movimento"].sudo()
        for dia in self.sudo().filtered(lambda d: d.estado == "aberto"):
            diario = dia.company_id.gz_caixa_journal_id
            if not diario:
                continue
            anterior = dia.search([("company_id", "=", dia.company_id.id),
                                    ("estado", "=", "fechado"), ("data", "<", dia.data),
                                    ("fechado_em", "!=", False)], order="data desc", limit=1)
            dia._gz_acompanhar_desfeitos(anterior)
            da_unidade = Movimento.search([("payment_id", "!=", False),
                                           ("dia_id.company_id", "=", dia.company_id.id)])
            # no livro AGORA: o estornado (recebimento desfeito) não conta — se o pagamento
            # voltou a valer (corrigido e lançado de novo), entra outra vez
            ja = set(da_unidade.filtered(lambda m: not m.estornado_por_id).payment_id.ids)
            desfeitos = da_unidade.filtered("estornado_por_id").payment_id
            validos = [("journal_id", "=", diario.id),
                       ("state", "not in", ("draft", "canceled", "cancel", "rejected"))]
            Pagamento = self.env["account.payment"].sudo()
            pagamentos = Pagamento.search(validos + [("date", "=", dia.data)])
            if anterior:
                pagamentos |= Pagamento.search(validos + [
                    ("date", "<", dia.data), ("create_date", ">=", anterior.fechado_em)])
            if desfeitos:
                pagamentos |= Pagamento.search(validos + [("id", "in", desfeitos.ids)])
            for pag in pagamentos.filtered(lambda p: p.id not in ja):
                entrada = pag.payment_type == "inbound"
                depois = (_("Recebimento de %s lançado depois · ") if entrada else _(
                    "Pagamento de %s lançado depois · ")) % pag.date.strftime(
                    "%d/%m/%Y") if pag.date != dia.data else ""
                self.env["gz.caixa.movimento"].sudo().create({
                    "dia_id": dia.id, "tipo": "entrada" if entrada else "saida",
                    "categoria_id": pag._gz_caixa_categoria().id,
                    "valor": arredondar(pag.amount),
                    "descricao": depois + (pag.partner_id.name or "") + (
                        (" · " + (pag.memo or "")) if getattr(pag, "memo", False) else ""),
                    "usuario_id": pag.create_uid.id, "payment_id": pag.id, "automatico": True,
                })

    #: o pagamento que não vale mais (o mesmo critério do `_gz_sincronizar`)
    PAGAMENTO_DESFEITO = ("draft", "canceled", "cancel", "rejected")

    def _gz_acompanhar_desfeitos(self, anterior):
        """Estorna, no caixa ABERTO, o lançamento automático cujo recebimento foi desfeito.

        "Desfeito" = o pagamento foi cancelado, voltou a rascunho ou ficou com outro valor/sentido
        do que entrou no livro. O livro é imutável: o estorno é um lançamento contrário
        (`estorno_de_id`), automático (não vai à contabilidade — o cancelamento do pagamento já
        desfez a parte dele). Lançamento de um dia já fechado: o estorno entra no dia aberto, com a
        data do recebimento na descrição (o padrão do B5).

        O que foi desfeito ANTES do último fechamento (`write_date` do pagamento) não reaparece:
        aquele dia já viu a diferença e a explicou — e isso segura o acumulado de antes desta
        versão, que viraria uma pilha de estornos no primeiro caixa depois da atualização.
        Pagamento APAGADO (só rascunho se apaga; quase sempre a tela viu o rascunho antes) fica
        de fora: o vínculo some com ele."""
        self.ensure_one()
        self.env["gz.caixa.movimento"].flush_model()
        self.env["account.payment"].flush_model(["state", "amount", "payment_type", "write_date"])
        self.env.cr.execute("""
            SELECT m.id
              FROM gz_caixa_movimento m
              JOIN account_payment p ON p.id = m.payment_id
             WHERE m.company_id = %(empresa)s
               AND m.automatico AND m.estorno_de_id IS NULL AND m.estornado_por_id IS NULL
               AND (p.state IN %(desfeito)s
                    OR round(p.amount, 2) <> round(m.valor, 2)
                    OR (p.payment_type = 'inbound') <> (m.tipo = 'entrada'))
               AND (m.dia_id = %(dia)s OR p.write_date >= %(desde)s)
             ORDER BY m.id
        """, {"empresa": self.company_id.id, "desfeito": self.PAGAMENTO_DESFEITO, "dia": self.id,
              "desde": anterior.fechado_em if anterior else None})
        Movimento = self.env["gz.caixa.movimento"].sudo()
        for original in Movimento.browse([linha[0] for linha in self.env.cr.fetchall()]):
            pag = original.payment_id
            entrada = original.tipo == "entrada"
            quando = (pag.date or original.dia_id.data).strftime("%d/%m/%Y")
            if pag.state in self.PAGAMENTO_DESFEITO:
                texto = (_("Recebimento de %s cancelado") if entrada
                         else _("Pagamento de %s cancelado")) % quando
            else:
                texto = (_("Recebimento de %(d)s corrigido (era %(v)s)") if entrada
                         else _("Pagamento de %(d)s corrigido (era %(v)s)")) % {
                    "d": quando, "v": self._gz_moeda(original.valor)}
            estorno = Movimento.create({
                "dia_id": self.id, "tipo": "saida" if entrada else "entrada",
                "categoria_id": original.categoria_id.id, "valor": original.valor,
                "descricao": "%s · %s" % (texto, original.descricao),
                "usuario_id": pag.write_uid.id or self.env.uid, "automatico": True,
                "estorno_de_id": original.id,
            })
            original.estornado_por_id = estorno
        # o índice único parcial olha `estornado_por_id` NO BANCO: o lançamento do valor corrigido
        # (mesmo pagamento) vem logo depois, no `_gz_sincronizar`
        Movimento.flush_model(["estornado_por_id"])

    # ── Fechar ────────────────────────────────────────────────────────
    def gz_fechar(self, contado, motivo=None):
        self.ensure_one()
        dia = self._gz_da_unidade()
        if dia.estado != "aberto":
            raise UserError(_("O caixa não está aberto."))
        dia._gz_sincronizar()
        dia.invalidate_recordset(["saldo_esperado"])
        contado = arredondar(contado)
        if contado < 0:
            raise UserError(_("O valor contado não pode ser negativo."))
        diferenca = arredondar(contado - dia.saldo_esperado)
        if diferenca and not (motivo or "").strip():
            raise UserError(_("A gaveta tem %(c)s, mas o livro diz %(e)s (diferença de %(d)s). "
                              "Explique a diferença para fechar.") % {
                "c": self._gz_moeda(contado), "e": self._gz_moeda(dia.saldo_esperado),
                "d": self._gz_moeda(diferenca)})
        dia.write({"estado": "fechado", "fechamento_contado": contado,
                   "fechamento_diferenca": diferenca,
                   "fechamento_motivo": (motivo or "").strip() or False,
                   "fechado_por": self.env.uid, "fechado_em": fields.Datetime.now()})
        dia.message_post(body=_("Caixa fechado por %(u)s: contado %(c)s, esperado %(e)s.") % {
            "u": self.env.user.name, "c": self._gz_moeda(contado),
            "e": self._gz_moeda(dia.saldo_esperado)})
        dia._gz_contabilizar()
        return dia.id

    # ── Contabilizar (sozinho, ao fechar) ─────────────────────────────
    def _gz_contabilizar(self):
        """Um lançamento com as saídas e entradas manuais do dia, cada uma na
        conta da sua categoria, mais a quebra de caixa. Os recebimentos
        automáticos já estão na contabilidade. Faltou conta? Fica PENDENTE
        para o financeiro — o fechamento da recepção nunca depende disto."""
        for dia in self.sudo().filtered(lambda d: d.estado == "fechado" and not d.move_id):
            try:
                with self.env.cr.savepoint():
                    linhas = dia._gz_linhas_contabeis()
                    move = self.env["account.move"]
                    if linhas:
                        move = self.env["account.move"].sudo().create({
                            "move_type": "entry", "date": dia.data,
                            "company_id": dia.company_id.id,
                            "journal_id": dia.company_id.gz_caixa_journal_id.id,
                            "ref": dia.name, "line_ids": [(0, 0, l) for l in linhas]})
                        move.action_post()
                    dia.write({"move_id": move.id or False, "contabil_pendente": False,
                               "contabil_motivo": False})
            except UserError as erro:
                dia.write({"contabil_pendente": True, "contabil_motivo": str(erro)[:250]})
                _logger.info("GZ caixa: %s ficou com contabilização pendente: %s", dia.name, erro)

    def action_contabilizar(self):
        """Para o financeiro: tenta de novo, depois de configurar as contas."""
        if not self.env.user.has_group(GRUPO_FINANCEIRO):
            raise UserError(_("Só o financeiro contabiliza o caixa."))
        # Botão com `sudo` por dentro (onda a5, AC8): o `call_button` não
        # confere os ids — sem isto, o financeiro da unidade A contabilizava
        # o caixa da B. A escrita do dia segue a regra por unidade.
        self.check_access("write")
        self._gz_contabilizar()
        pendentes = self.filtered("contabil_pendente")
        if pendentes:
            raise UserError(pendentes[0].contabil_motivo)

    def _gz_saldo_contabil_antes(self, conta):
        """Saldo lançado na conta até a véspera do dia (empresa do dia) — o do 20."""
        self.ensure_one()
        grupos = self.env["account.move.line"].sudo()._read_group(
            [("account_id", "=", conta.id), ("company_id", "=", self.company_id.id),
             ("parent_state", "=", "posted"), ("date", "<", self.data)],
            [], ["balance:sum"])
        return arredondar(grupos[0][0] or 0.0) if grupos else 0.0

    def _gz_linhas_contabeis(self):
        self.ensure_one()
        empresa = self.company_id
        diario = empresa.gz_caixa_journal_id
        if not diario or not diario.default_account_id:
            raise UserError(_("Configure o diário do dinheiro da recepção desta unidade "
                              "(Configurações → Clínica → Caixa da recepção)."))
        caixa = diario.default_account_id
        linhas, faltando = [], set()
        # Os automáticos (o recebimento e o estorno dele, FIN-2) já estão na contabilidade pelo
        # pagamento — e o cancelamento do pagamento já desfez a parte dele.
        for mov in self.movimento_ids.filtered(lambda m: not m.payment_id and not m.automatico):
            if mov.categoria_id.deposito:
                # FIN-1 (avaliação de 11/11/2026): NUNCA a conta do banco. O extrato traz o mesmo
                # depósito e já debita o banco — lançar aqui também contava o dinheiro duas vezes,
                # e a linha do extrato não tinha com o que casar (só conta conciliável é
                # candidata). A conta de trânsito ("Internal Transfer" do Odoo 19, conciliável)
                # fica em aberto até a linha do extrato casar com ela.
                conta = empresa.transfer_account_id
                if not conta:
                    faltando.add(_("Depósito no banco (a conta de transferência entre contas "
                                   "da empresa, em Contabilidade → Configurações)"))
                    continue
            else:
                conta = (mov.categoria_id.with_company(empresa).account_id
                         or empresa.gz_caixa_conta_despesa_id)
            if not conta:
                faltando.add(mov.categoria_id.name)
                continue
            nome = "%s — %s" % (mov.categoria_id.name, mov.descricao)
            if mov.tipo == "saida":
                linhas += [{"account_id": conta.id, "debit": mov.valor, "credit": 0.0, "name": nome},
                           {"account_id": caixa.id, "debit": 0.0, "credit": mov.valor, "name": nome}]
            else:
                linhas += [{"account_id": caixa.id, "debit": mov.valor, "credit": 0.0, "name": nome},
                           {"account_id": conta.id, "debit": 0.0, "credit": mov.valor, "name": nome}]
        # CLI-3 (no 20, FIN-010 e ADV-A-10): o saldo de partida do primeiro dia.
        # * conta do caixa ZERADA antes do dia → o contado contra a conta de implantação;
        # * conta já com o MESMO valor (o contador lançou o balanço de abertura) → nada, senão
        #   contaria duas vezes;
        # * conta com OUTRO valor → pendente, dizendo os dois números (o sistema não adivinha qual
        #   está certo). A recepção nunca vê isso: o dia fecha do mesmo jeito.
        if self.implantacao and arredondar(self.abertura_contado):
            contado = arredondar(self.abertura_contado)
            saldo_antes = self._gz_saldo_contabil_antes(caixa)
            if not saldo_antes:
                conta_impl = (empresa.gz_caixa_conta_implantacao_id
                              or empresa.get_unaffected_earnings_account())
                rotulo = _("Saldo de partida do livro caixa")
                linhas += [{"account_id": caixa.id, "debit": contado, "credit": 0.0,
                            "name": rotulo},
                           {"account_id": conta_impl.id, "debit": 0.0, "credit": contado,
                            "name": rotulo}]
            elif saldo_antes != contado:
                raise UserError(_(
                    "Saldo de partida: a conta %(conta)s já tinha %(antes)s lançados antes deste "
                    "dia e a gaveta abriu com %(gaveta)s. Lance a diferença (%(dif)s) ou corrija os "
                    "lançamentos anteriores e clique em Contabilizar.") % {
                    "conta": caixa.code or caixa.name, "antes": self._gz_moeda(saldo_antes),
                    "gaveta": self._gz_moeda(contado),
                    "dif": self._gz_moeda(contado - saldo_antes)})
        for rotulo, dif in ((_("Quebra na abertura"), self.abertura_diferenca),
                            (_("Quebra no fechamento"), self.fechamento_diferenca)):
            if not arredondar(dif):
                continue
            quebra = empresa.gz_caixa_conta_quebra_id
            if not quebra:
                faltando.add(_("Quebra de caixa"))
                continue
            valor = abs(dif)
            if dif > 0:   # sobrou dinheiro
                linhas += [{"account_id": caixa.id, "debit": valor, "credit": 0.0, "name": rotulo},
                           {"account_id": quebra.id, "debit": 0.0, "credit": valor, "name": rotulo}]
            else:
                linhas += [{"account_id": quebra.id, "debit": valor, "credit": 0.0, "name": rotulo},
                           {"account_id": caixa.id, "debit": 0.0, "credit": valor, "name": rotulo}]
        if faltando:
            raise UserError(_("Falta a conta contábil de: %s (Categorias do caixa, ou a conta "
                              "padrão e a de quebra nas Configurações).") % ", ".join(sorted(faltando)))
        return linhas

    # ── A tela da recepção ────────────────────────────────────────────
    @api.model
    def _gz_moeda(self, valor):
        texto = "{:,.2f}".format(arredondar(valor)).replace(",", "X").replace(".", ",").replace("X", ".")
        return "R$ " + texto

    @api.model
    def gz_tela(self):
        """Tudo o que a tela da recepção mostra, numa chamada."""
        empresa = self.env.company
        self._gz_conferir_operador(empresa)
        dia = self._gz_dia_aberto(empresa)
        if dia:
            dia._gz_sincronizar()
        hoje = hoje_da_unidade(self.env, empresa)
        anterior = self._gz_ultimo_fechado(empresa)
        deposita = bool(empresa.gz_caixa_deposito_journal_id)
        categorias = self.env["gz.caixa.categoria"].sudo().search([("automatica", "=", False)])
        if not deposita:
            categorias = categorias.filtered(lambda c: not c.deposito)
        cfg = {"fundo_troco": empresa.gz_caixa_fundo_troco,
               "sugerir_recolher": deposita and empresa.gz_caixa_sugerir_recolher,
               "deposito": deposita,
               "configurado": bool(empresa.gz_caixa_journal_id)}
        base = {"unidade": empresa.name, "hoje": hoje.strftime("%d/%m/%Y"), "config": cfg,
                "categorias": {t: [{"id": c.id, "nome": c.name, "icone": c._gz_icone()}
                                   for c in categorias if c.tipo == t] for t in ("entrada", "saida")}}
        if not dia:
            fechado_hoje = self.sudo().search_count([("company_id", "=", empresa.id),
                                                     ("data", "=", hoje)])
            return dict(base, estado="fechado_hoje" if fechado_hoje else "sem_dia",
                        implantacao=not anterior,
                        saldo_anterior=arredondar(anterior.fechamento_contado) if anterior else 0.0,
                        ultimo_id=anterior.id if anterior else False)
        movimentos = []
        saldo = dia.abertura_contado
        for m in dia.movimento_ids.sorted(lambda x: (x.create_date, x.id)):
            saldo += m.valor if m.tipo == "entrada" else -m.valor
            movimentos.append({
                "id": m.id, "hora": fields.Datetime.context_timestamp(self, m.create_date).strftime("%H:%M"),
                "tipo": m.tipo, "categoria": m.categoria_id.name, "icone": m.categoria_id._gz_icone(),
                "descricao": m.descricao, "usuario": (m.usuario_id.name or "").split()[0] if m.usuario_id else "",
                "valor": m.valor, "saldo": arredondar(saldo),
                "automatico": m.automatico, "estornado": bool(m.estornado_por_id),
                "estorno": bool(m.estorno_de_id)})
        pix = 0.0
        if "account.payment" in self.env:
            pix = sum(self.env["account.payment"].sudo().search([
                ("company_id", "=", empresa.id), ("date", "=", dia.data), ("payment_type", "=", "inbound"),
                ("journal_id.type", "=", "bank"),
                ("state", "not in", ("draft", "canceled", "cancel", "rejected"))]).mapped("amount"))
        return dict(base, estado="aberto", dia_id=dia.id, data=dia.data.strftime("%d/%m/%Y"),
                    atrasado=dia.data < hoje, saldo_anterior=dia.saldo_anterior,
                    abertura=dia.abertura_contado, entradas=dia.total_entradas,
                    saidas=dia.total_saidas, saldo=dia.saldo_esperado, pix_banco=arredondar(pix),
                    movimentos=movimentos)


class AccountPaymentCaixa(models.Model):
    _inherit = "account.payment"

    #: CLI-7: em ordem — a primeira categoria que existe e está ativa vale
    CATEGORIAS_DO_ATENDIMENTO = ("gz_clinica_caixa.categoria_coparticipacao",
                                 "gz_clinica_caixa.categoria_atendimento")

    def _gz_caixa_categoria(self):
        """Em qual categoria do livro este pagamento em dinheiro entra (CLI-7, pacote 0811p; no 20,
        `caixa_account_payment.py`). Antes, TODO recebimento entrava como "Coparticipação" — o
        particular e a taxa também, e o relatório por categoria não fechava.

        1. recebimento de atendimento cobrado pela regra do convênio (algum procedimento com
           `regra_id`) → "Coparticipação";
        2. recebimento de outro atendimento → "Atendimento";
        3. outro recebimento → "Recebimento"; pagamento (saída) → "Outros", como antes.
        Categoria apagada ou arquivada cai no passo seguinte."""
        self.ensure_one()
        if self.payment_type != "inbound":
            return self.env.ref("gz_clinica_caixa.categoria_outros").sudo()
        consultas = self._gz_caixa_consultas()
        xmlids = list(self.CATEGORIAS_DO_ATENDIMENTO) if consultas else []
        if consultas and not consultas.procedimento_ids.filtered("regra_id"):
            xmlids = xmlids[1:]
        for xmlid in xmlids + ["gz_clinica_caixa.categoria_recebimento",
                               "gz_clinica_caixa.categoria_coparticipacao"]:
            categoria = self.env.ref(xmlid, raise_if_not_found=False)
            if categoria and categoria.active:
                return categoria.sudo()
        return self.env.ref("gz_clinica_caixa.categoria_entrada_outra").sudo()

    def _gz_caixa_consultas(self):
        """Os atendimentos cujas faturas este pagamento quita — a principal (`consulta.fatura_id`)
        ou uma complementar (`procedimento.fatura_id`)."""
        self.ensure_one()
        faturas = (self.invoice_ids | self.reconciled_invoice_ids).filtered(
            lambda m: m.is_sale_document(True))
        if not faturas:
            return self.env["gz.clinica.consulta"]
        consultas = self.env["gz.clinica.consulta"].sudo().search(
            [("fatura_id", "in", faturas.ids)])
        consultas |= self.env["gz.clinica.consulta.procedimento"].sudo().search(
            [("fatura_id", "in", faturas.ids)]).consulta_id
        return consultas


class GzCaixaMovimento(models.Model):
    _name = "gz.caixa.movimento"
    _description = "Lançamento do caixa da recepção"
    _order = "create_date, id"
    _rec_name = "descricao"

    dia_id = fields.Many2one("gz.caixa.dia", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="dia_id.company_id", store=True)
    currency_id = fields.Many2one(related="dia_id.currency_id")
    tipo = fields.Selection([("entrada", "Entrada"), ("saida", "Saída")], required=True)
    categoria_id = fields.Many2one("gz.caixa.categoria", required=True, ondelete="restrict")
    valor = fields.Monetary(required=True)
    descricao = fields.Char("Descrição", required=True)
    foto = fields.Image("Comprovante", max_width=1600, max_height=1600, attachment=True)
    usuario_id = fields.Many2one("res.users", "Quem lançou", readonly=True)
    automatico = fields.Boolean("Automático", readonly=True,
                                help="Veio de um recebimento em dinheiro (coparticipação).")
    payment_id = fields.Many2one("account.payment", "Recebimento", readonly=True, index=True)
    estorno_de_id = fields.Many2one("gz.caixa.movimento", "Estorno de", readonly=True)
    estornado_por_id = fields.Many2one("gz.caixa.movimento", "Estornado por", readonly=True)

    # FIN-2: um recebimento fica UMA vez no livro ao mesmo tempo. Corrigido e lançado de novo, o
    # lançamento antigo está estornado e o novo traz o mesmo pagamento (antes: unique(payment_id),
    # que a migração 19.0.1.4.0 apaga).
    _payment_vivo_unico = models.UniqueIndex(
        "(payment_id) WHERE payment_id IS NOT NULL AND estornado_por_id IS NULL",
        "Este recebimento já está no caixa.")

    @api.constrains("valor")
    def _check_valor(self):
        if any(m.valor <= 0 for m in self):
            raise ValidationError(_("O valor do lançamento precisa ser maior que zero."))

    def write(self, vals):
        # Livro caixa não se reescreve. Só o vínculo do estorno e, antes da
        # conferência, a categoria (o financeiro reclassifica "Outros").
        livres = {"estornado_por_id"}
        if self.env.user.has_group(GRUPO_FINANCEIRO):
            livres |= {"categoria_id"}
        if set(vals) - livres:
            raise UserError(_("Lançamento do caixa não se altera: faça um estorno."))
        if "categoria_id" in vals and self.filtered(lambda m: m.dia_id.move_id):
            raise UserError(_("Caixa já contabilizado não se altera."))
        return super().write(vals)

    def unlink(self):
        raise UserError(_("Lançamento do caixa não se apaga: faça um estorno."))
