# -*- coding: utf-8 -*-
"""Voucher de pontos e o desconto que NÃO reduz o repasse.

**Decisões de 30/08/2026, de quem opera:**

**B — o voucher zera a linha, mas só com o código digitado.** Nunca
automático: o paciente pode desistir antes de usar, e desconto aplicado
sozinho exigiria estorno quando ele muda de ideia.

**E o desconto não retira o repasse do profissional.** Cupom,
bonificação e voucher são liberalidade da CLÍNICA — quem executou o
procedimento fez o mesmo trabalho, e reduzir o repasse dele por uma
decisão comercial da casa seria transferir o custo da promoção para
quem não a decidiu.

Isso não é detalhe: um repasse percentual sobre o valor cobrado, sem
intervenção, cairia junto com o desconto — e o profissional descobriria
no fim do mês. Por isso a linha do atendimento guarda a base ANTES do
voucher (`gz_base_comissao`), e é dela que o repasse da clínica
(`gz_clinica_repasse`, base "cobrado") lê.

Upgrade clínico (Q7, 12/10/2026): saiu a sobrescrita de
`_get_commission_amount` em `account.move.line`, feita para a comissão
OCA. Ela nunca rodou — a OCA chama o cálculo na linha do AGENTE
(`account_commission_oca/models/account_move.py:181-184`) — e o
`gz_clinica_comissao` foi aposentado.

**A — indicar dá número extra no sorteio.** Quem traz associado
concorre mais.

---

**Sobre reaproveitar o cupom nativo.** A orientação foi usar o
`loyalty` do Odoo, e ela está certa como princípio. Mas `loyalty` é
desenhado para `sale.order`, não para `account.move` — e a clínica
fatura direto, sem pedido de venda.

Adotá-lo exigiria: depender de `sale` inteiro, criar um `sale.order`
por atendimento só para aplicar o cupom, e mapear de volta para a
fatura. Isso é mais peça móvel do que o problema tem.

O que se aproveita do nativo é o que importa: o **desconto vira linha
de fatura com valor negativo**, que é como o Odoo o representa e como o
contador espera ver. O registro do voucher continua em
`gz.clinica.resgate`, que já existe com estado e validade.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzClinicaResgate(models.Model):
    _inherit = "gz.clinica.resgate"

    #: O código que a recepção digita. Curto e sem ambiguidade visual.
    #:
    #: Sem `0`, `O`, `1`, `I`: o associado lê o código de um papel ou da
    #: tela do celular e dita para a recepção, e essas quatro letras
    #: geram a maior parte dos erros de transcrição.
    codigo = fields.Char(
        string="Código do voucher", index=True, copy=False, readonly=True,
        help="Informado na recepção para aplicar o desconto. Gerado ao "
             "confirmar o resgate.")

    consulta_procedimento_id = fields.Many2one(
        "gz.clinica.consulta.procedimento", string="Aplicado em",
        readonly=True, copy=False, ondelete="set null",
        help="A linha de atendimento em que o voucher foi usado.")

    _codigo_unico = models.Constraint(
        "unique(codigo)",
        "Já existe um voucher com este código.")

    # ------------------------------------------------------------------
    @api.model
    def _gz_gerar_codigo(self):
        """Código de oito caracteres, sem os que se confundem lendo.

        `secrets` e não `random`: o código dá direito a desconto, e um
        gerador previsível permitiria adivinhar o voucher de outro
        associado.
        """
        import secrets
        alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        for _tentativa in range(20):
            codigo = "".join(secrets.choice(alfabeto) for _ in range(8))
            if not self.sudo().search_count([("codigo", "=", codigo)]):
                return codigo
        raise UserError(_(
            "Não foi possível gerar um código único. Tente de novo."))

    @api.model_create_multi
    def create(self, vals_list):
        """O código nasce COM o resgate.

        **A primeira versão sobrescrevia `action_confirmar`, que não
        existe em `gz.clinica.resgate`** — é da indicação. O `super()`
        levantava `AttributeError` em toda criação de voucher, e sete
        casos falhavam.

        Gerar no `create` é melhor que num botão: o resgate já nasce
        com código, e não há janela em que ele exista sem identidade.
        """
        registros = super().create(vals_list)
        for rec in registros:
            if not rec.codigo:
                rec.codigo = rec._gz_gerar_codigo()
        return registros

    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_aplicar_codigo(self, codigo, linha):
        """Aplica o voucher numa linha de atendimento.

        **Manual, e a validação toda acontece aqui.** Devolve o resgate
        aplicado ou levanta com a razão — a recepção precisa saber por
        que não funcionou, não só que não funcionou.
        """
        codigo = (codigo or "").strip().upper()
        if not codigo:
            raise UserError(_("Informe o código do voucher."))

        resgate = self.sudo().search([("codigo", "=", codigo)], limit=1)
        if not resgate:
            raise UserError(_(
                "Voucher %s não encontrado. Confira o código — ele tem "
                "oito caracteres e não usa as letras O e I nem os "
                "números 0 e 1."
            ) % codigo)

        if resgate.estado == "utilizado":
            raise UserError(_(
                "Este voucher já foi usado%s."
            ) % (_(" em %s") % resgate.consulta_procedimento_id
                 .consulta_id.name
                 if resgate.consulta_procedimento_id else ""))
        if resgate.estado == "expirado":
            raise UserError(_("Este voucher expirou."))
        if resgate.estado != "disponivel":
            raise UserError(_(
                "Este voucher não está disponível para uso."))

        # O voucher é do associado — ou de quem ele responde. A família
        # é a mesma do vínculo de convênio, não `child_ids` solto.
        paciente = linha.consulta_id.paciente_id
        familia = paciente.gz_familia_ids()
        if resgate.paciente_id.id not in familia:
            raise UserError(_(
                "Este voucher é de %(dono)s e o atendimento é de "
                "%(paciente)s."
            ) % {"dono": resgate.paciente_id.display_name,
                 "paciente": paciente.display_name})

        if linha.consulta_id.fatura_id:
            raise UserError(_(
                "Este atendimento já foi faturado. Cancele a fatura "
                "antes de aplicar o voucher."))

        resgate._gz_aplicar_na_linha(linha)
        return resgate

    def _gz_aplicar_na_linha(self, linha):
        """Zera o valor do associado e guarda o rastro.

        **O repasse NÃO muda.** O valor anterior fica em
        `gz_valor_antes_voucher`, e é dele que a base do repasse
        (`gz_base_comissao`) é calculada.
        """
        self.ensure_one()
        anterior = linha.valor_associado
        linha.sudo().write({
            "valor_associado": 0.0,
            "gz_voucher_id": self.id,
            "gz_valor_antes_voucher": anterior,
            "observacao": _("Voucher %s") % self.codigo,
        })
        self.write({
            "estado": "utilizado",
            "consulta_procedimento_id": linha.id,
        })
        linha.consulta_id.message_post(body=_(
            "<b>Voucher %(codigo)s aplicado</b> em %(proc)s — "
            "%(valor)s de desconto.<br/>"
            "<small>O repasse do profissional continua sobre o valor "
            "original.</small>"
        ) % {"codigo": self.codigo,
             "proc": linha.procedimento_id.display_name,
             "valor": anterior})
        _logger.info(
            "GZ resgate: voucher %s aplicado em %s (%s de desconto).",
            self.codigo, linha.consulta_id.name, anterior)

    def action_cancelar(self):
        """Devolver o voucher desfaz o desconto, se ainda der."""
        # O papel é conferido no `super()` (@exige_papel) — que roda DEPOIS
        # do sudo abaixo. Conferência antes do sudo (AC7, onda a5).
        self._gz_exigir_papel(("recepcao", "admin"), "action_cancelar")
        for rec in self:
            linha = rec.consulta_procedimento_id
            if linha and linha.consulta_id.fatura_id:
                raise UserError(_(
                    "O atendimento em que este voucher foi usado já "
                    "está faturado (%s). Cancele a fatura primeiro."
                ) % linha.consulta_id.fatura_id.name)
            if linha:
                linha.sudo().write({
                    "valor_associado": linha.gz_valor_antes_voucher or 0.0,
                    "gz_voucher_id": False,
                    "gz_valor_antes_voucher": 0.0,
                })
                rec.consulta_procedimento_id = False
        return super().action_cancelar()


class GzClinicaConsultaProcedimento(models.Model):
    _inherit = "gz.clinica.consulta.procedimento"

    gz_voucher_id = fields.Many2one(
        "gz.clinica.resgate", string="Voucher aplicado",
        readonly=True, copy=False, ondelete="set null", help="Voucher de recompensa aplicado nesta linha. Só da família do associado.")
    gz_valor_antes_voucher = fields.Monetary(
        string="Valor antes do voucher", readonly=True, copy=False,
        help="Guardado para o repasse do profissional continuar sobre "
             "o valor original — e para desfazer, se o voucher for "
             "devolvido.")

    #: **A base do repasse.** É o valor que o associado pagaria sem
    #: desconto da casa (× quantidade). O nome técnico ficou do tempo da
    #: comissão OCA: renomear a coluna exigiria migração sem ganho.
    #:
    #: Existe como campo e não como cálculo na hora porque o repasse é
    #: apurada meses depois, e reconstituir "quanto era antes do
    #: voucher" a partir do resgate exigiria que ele ainda existisse.
    gz_base_comissao = fields.Monetary(
        string="Base do repasse (antes do voucher)",
        compute="_compute_gz_base_comissao", store=True,
        help="Valor do associado antes do voucher × quantidade: a base do "
             "repasse percentual sobre o cobrado. O voucher é liberalidade "
             "da clínica e não reduz o repasse.")

    @api.depends("valor_associado", "gz_valor_antes_voucher", "quantidade")
    def _compute_gz_base_comissao(self):
        for rec in self:
            unitario = rec.gz_valor_antes_voucher or rec.valor_associado
            rec.gz_base_comissao = unitario * (rec.quantidade or 0.0)

    def action_gz_aplicar_voucher(self):
        """Abre o diálogo para digitar o código."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Aplicar voucher"),
            "res_model": "gz.clinica.voucher.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_linha_id": self.id},
        }


class GzClinicaVoucherWizard(models.TransientModel):
    """O diálogo em que a recepção digita o código.

    Wizard e não campo na linha: aplicar voucher é um ato, com
    validação e mensagem própria. Campo editável convidaria a colar um
    código e salvar sem conferir.
    """

    _name = "gz.clinica.voucher.wizard"
    _description = "Aplicar voucher no atendimento"

    linha_id = fields.Many2one(
        "gz.clinica.consulta.procedimento", required=True, readonly=True)
    #: `string` explícito: sem ele o campo herda a label do
    #: `display_name` de origem e o Odoo avisa "Two fields have the
    #: same label". Cosmético, mas confunde quem monta view.
    procedimento = fields.Char(
        string="Procedimento",
        related="linha_id.procedimento_id.display_name", readonly=True)
    valor_atual = fields.Monetary(
        related="linha_id.valor_associado", readonly=True)
    currency_id = fields.Many2one(
        related="linha_id.currency_id", readonly=True)
    codigo = fields.Char(string="Código do voucher", required=True, help="Código do voucher apresentado pelo associado.")

    def action_aplicar(self):
        self.ensure_one()
        self.env["gz.clinica.resgate"].gz_aplicar_codigo(
            self.codigo, self.linha_id)
        return {"type": "ir.actions.act_window_close"}


class GzClinicaIndicacao(models.Model):
    """Indicação confirmada dá número extra no sorteio.

    Decidido em 30/08/2026: quem traz associado concorre mais.

    **Um número por indicação CONFIRMADA**, não por registrada: indicar
    nomes sem que ninguém se associe daria números por preencher
    formulário.
    """

    _inherit = "gz.clinica.indicacao"

    gz_numero_sorteio_id = fields.Many2one(
        "gz.clinica.sorteio.numero", string="Número extra gerado",
        readonly=True, copy=False, ondelete="set null", help="Número extra no sorteio ganho com esta indicação.")

    def write(self, vals):
        resultado = super().write(vals)
        if vals.get("estado") in ("confirmada", "atendida"):
            for rec in self:
                rec._gz_gerar_numero_extra()
        return resultado

    def _gz_gerar_numero_extra(self):
        """Cria um número no sorteio ABERTO, se houver.

        Não levanta quando não há sorteio: indicar é o ato principal, e
        travá-lo porque o sorteio do mês ainda não foi aberto inverteria
        a prioridade. O aviso vai para o log.
        """
        self.ensure_one()
        if self.gz_numero_sorteio_id or not self.indicador_id:
            return
        Sorteio = self.env["gz.clinica.sorteio"].sudo()
        aberto = Sorteio.search([("estado", "=", "aberto")], limit=1)
        if not aberto:
            _logger.info(
                "GZ indicação: sem sorteio aberto; %s não recebeu "
                "número extra agora.", self.indicador_id.display_name)
            return
        # Savepoint: um erro de banco aqui (número repetido, por exemplo)
        # deixaria o cursor abortado e derrubaria a indicação junto.
        try:
            with self.env.cr.savepoint():
                numero = aberto._gz_criar_numero(self.indicador_id)
                if numero:
                    self.gz_numero_sorteio_id = numero.id
                    self.indicador_id.sudo().message_post(body=_(
                        "Número extra no sorteio de %(mes)s por indicar "
                        "%(quem)s: <b>%(num)s</b>"
                    ) % {"mes": aberto.name,
                         "quem": self.indicado_nome or
                         self.indicado_id.display_name or "",
                         "num": numero.numero})
        except Exception:  # noqa: BLE001
            _logger.exception(
                "GZ indicação: falha ao gerar número extra para %s.",
                self.indicador_id.display_name)


class GzClinicaSorteio(models.Model):
    _inherit = "gz.clinica.sorteio"

    def _gz_criar_numero(self, paciente):
        """Um número a mais para quem já tem — usado pela indicação.

        Separado de `_gz_gerar_numeros` porque aquele é a carga
        inicial, com a constraint de um por associado. Aqui a
        duplicidade é o ponto: indicar dá número EXTRA.
        """
        import secrets
        self.ensure_one()
        Numero = self.env["gz.clinica.sorteio.numero"].sudo()
        usados = set(Numero.search(
            [("sorteio_id", "=", self.id)]).mapped("numero"))
        for _tentativa in range(20):
            numero = "%06d" % secrets.randbelow(1000000)
            if numero in usados:
                continue
            return Numero.create({
                "sorteio_id": self.id,
                "paciente_id": paciente.id,
                "numero": numero,
                "gz_extra": True,
            })
        return Numero.browse()
