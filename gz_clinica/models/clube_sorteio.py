# -*- coding: utf-8 -*-
"""Clube de descontos e sorteio mensal.

**O clube NÃO faz intermediação.** Regra definida em 30/08/2026: o
portal mostra o parceiro, o endereço, o telefone e o benefício. O
associado vai lá e apresenta a carteirinha. A clínica não agenda, não
cobra, não garante nada — e é essa ausência que mantém o produto
distante do regime de plano de saúde, onde a promessa de entrega é o
que caracteriza assunção de risco.

Por isso não há reserva, cupom nem repasse aqui. Ter esses campos
convidaria alguém a construí-los, e a intermediação é justamente o que
não queremos.

**O parceiro é um `res.partner`**, não um cadastro paralelo. Endereço,
telefone e site já existem lá, com validação e formatação prontas —
recriá-los daria dois lugares para atualizar quando a ótica mudar de
esquina.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class GzClinicaParceiroDesconto(models.Model):
    """O benefício que um parceiro oferece ao associado.

    Modelo separado do `res.partner` porque um mesmo parceiro pode ter
    benefícios diferentes por convênio — a ótica dá 25% ao Convsul e
    40% ao ConvMais. Campos no parceiro obrigariam um cadastro por
    convênio, duplicando endereço e telefone.
    """

    _name = "gz.clinica.parceiro.desconto"
    _description = "Parceiro do clube de descontos"
    _order = "sequence, categoria, id"
    _rec_name = "partner_id"

    partner_id = fields.Many2one(
        "res.partner", string="Parceiro", required=True,
        ondelete="cascade", index=True,
        help="O contato ou empresa. Endereço, telefone e site vêm do "
             "cadastro dele — atualize lá e o portal acompanha.")
    categoria = fields.Char(
        string="Categoria", required=True, translate=True,
        help="Farmácia, Óptica, Academia... Aparece acima do nome no "
             "portal e é como o associado procura.")

    #: Percentual OU descrição — e a escolha é do parceiro, não nossa.
    #:
    #: "15%" e "primeira sessão gratuita" são benefícios igualmente
    #: válidos, e forçar tudo em percentual excluiria metade dos
    #: parceiros ou geraria números inventados.
    tipo_beneficio = fields.Selection(
        [("percentual", "Percentual de desconto"),
         ("descricao", "Benefício descrito")],
        string="Tipo do benefício", default="percentual", required=True, help="Desconto em % ou benefício descrito em texto.")
    desconto_percentual = fields.Float(
        string="Desconto (%)",
        help="Só para benefício em percentual.")
    descricao_beneficio = fields.Char(
        string="Benefício", translate=True,
        help="Ex: 'Primeira sessão gratuita', 'Leve 3 pague 2'.")

    observacao = fields.Text(
        string="Observação", translate=True,
        help="Condições e limites. Aparece no portal abaixo do "
             "benefício — é onde 'não cumulativo com outras promoções' "
             "precisa estar, para o associado não descobrir no balcão.")

    convenio_ids = fields.Many2many(
        "res.partner", "gz_parceiro_desconto_convenio_rel",
        "desconto_id", "convenio_id", string="Convênios",
        domain=[("is_convenio", "=", True)],
        help="Quais convênios têm este benefício. VAZIO vale para "
             "todos — é o caso comum, e exigir preenchimento faria o "
             "cadastro travar por um campo que quase nunca importa.")

    vigencia_inicio = fields.Date(string="Válido a partir de", help="O benefício aparece no portal a partir desta data.")
    vigencia_fim = fields.Date(
        string="Válido até",
        help="Em branco, sem prazo. Parceria vencida some do portal "
             "sozinha — melhor que o associado descobrir no balcão.")

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", string="Unidade",
        help="Vazio vale para todas. Usado para mostrar ao associado os "
             "parceiros da cidade dele.")

    # ------------------------------------------------------------------
    @api.constrains("tipo_beneficio", "desconto_percentual",
                    "descricao_beneficio")
    def _check_beneficio(self):
        """Benefício vazio é linha que não diz nada ao associado."""
        for rec in self:
            if rec.tipo_beneficio == "percentual" and \
                    not rec.desconto_percentual:
                raise ValidationError(_(
                    "Informe o percentual de desconto de %s, ou mude o "
                    "tipo para 'Benefício descrito'."
                ) % rec.partner_id.display_name)
            if rec.tipo_beneficio == "descricao" and \
                    not (rec.descricao_beneficio or "").strip():
                raise ValidationError(_(
                    "Descreva o benefício de %s."
                ) % rec.partner_id.display_name)

    @api.constrains("vigencia_inicio", "vigencia_fim")
    def _check_vigencia(self):
        for rec in self:
            if rec.vigencia_inicio and rec.vigencia_fim and \
                    rec.vigencia_fim < rec.vigencia_inicio:
                raise ValidationError(_(
                    "A parceria com %s terminaria antes de começar."
                ) % rec.partner_id.display_name)

    def gz_beneficio_texto(self):
        """O que o portal mostra em destaque."""
        self.ensure_one()
        if self.tipo_beneficio == "percentual":
            # Sem casas decimais quando é inteiro: "15%" lê melhor que
            # "15,0%", e desconto quebrado é raro.
            valor = self.desconto_percentual or 0.0
            return ("%d%%" % valor if valor == int(valor)
                    else "%.1f%%" % valor)
        return self.descricao_beneficio or ""

    @api.private
    @api.model
    def gz_vigentes(self, convenio=None, company=None):
        """Os parceiros que o associado vê hoje.

        Filtra por vigência AQUI, e não por cron que desativa: parceria
        vencida ontem tem que sumir hoje, e um cron diário deixaria a
        janela aberta até a próxima madrugada.
        """
        hoje = fields.Date.context_today(self.env.user)
        dominio = [
            "|", ("vigencia_inicio", "=", False),
            ("vigencia_inicio", "<=", hoje),
            "|", ("vigencia_fim", "=", False),
            ("vigencia_fim", ">=", hoje),
        ]
        if convenio:
            dominio += ["|", ("convenio_ids", "=", False),
                        ("convenio_ids", "in", convenio.ids)]
        if company:
            dominio += ["|", ("company_id", "=", False),
                        ("company_id", "=", company.id)]
        return self.sudo().search(dominio)


class GzClinicaSorteio(models.Model):
    """O sorteio mensal entre os associados ativos.

    **A apuração é MANUAL, e isso é decisão.** Sorteio automático sem
    testemunha gera desconfiança justamente em quem ganha — e a
    pergunta "como sei que não foi combinado?" não tem resposta quando
    o sistema sorteia sozinho de madrugada.

    O sistema guarda o número sorteado, quem apurou e quando. Quem
    apura é gente, e o canal de divulgação é onde isso acontece à
    vista.
    """

    _name = "gz.clinica.sorteio"
    _description = "Sorteio mensal do clube"
    _order = "data_sorteio desc, id desc"
    _inherit = ["mail.thread"]

    name = fields.Char(
        string="Sorteio", required=True, tracking=True,
        help="Ex: 'Sorteio de setembro/2026'.")
    premio = fields.Char(
        string="Prêmio", required=True, tracking=True, translate=True,
        help="O que o ganhador leva. Aparece no portal antes e depois "
             "da apuração.")
    premio_detalhe = fields.Text(
        string="Detalhe do prêmio", translate=True,
        help="Condições, validade, onde retirar.")

    data_sorteio = fields.Datetime(
        string="Data e hora do sorteio", required=True, tracking=True,
        help="Quando acontece. O associado vê isso no portal — anunciar "
             "e não cumprir custa mais que não anunciar.")
    canal_divulgacao = fields.Char(
        string="Canal de divulgação", translate=True,
        help="Onde acontece à vista: 'Instagram @convsul', 'ao vivo na "
             "unidade Morro da Fumaça'. Sorteio sem testemunha gera "
             "desconfiança em quem ganha.")

    estado = fields.Selection(
        [("rascunho", "Rascunho"),
         ("aberto", "Aberto"),
         ("apurado", "Apurado"),
         ("entregue", "Entregue"),
         ("cancelado", "Cancelado")],
        default="rascunho", required=True, tracking=True, help="Rascunho, aberto, apurado, entregue ou cancelado.")

    #: Seis dígitos, novo a cada mês — decidido em 30/08/2026.
    numero_sorteado = fields.Char(
        string="Número sorteado", tracking=True, size=6,
        help="Seis dígitos. Preenchido DEPOIS do sorteio, à mão.")
    ganhador_id = fields.Many2one(
        "res.partner", string="Ganhador", tracking=True,
        domain=[("is_paciente", "=", True)], help="Associado sorteado.")
    apurado_por_id = fields.Many2one(
        "res.users", string="Apurado por", readonly=True, copy=False, help="Quem fez a apuração — fica registrado.")
    apurado_em = fields.Datetime(readonly=True, copy=False, help="Quando foi apurado.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True,
        default=lambda self: self.env.company)
    active = fields.Boolean(default=True)

    numero_ids = fields.One2many(
        "gz.clinica.sorteio.numero", "sorteio_id", string="Números", help="Números da sorte distribuídos.")
    numero_count = fields.Integer(
        string="Participantes", compute="_compute_numero_count", help="Quantos números participam.")

    @api.depends("numero_ids")
    def _compute_numero_count(self):
        # `_read_group` e não `len()` por registro: a lista de sorteios
        # mostra a contagem, e carregar todos os números de cada um
        # traria milhares de linhas para exibir um número.
        contagem = {}
        if self.ids:
            dados = self.env["gz.clinica.sorteio.numero"].sudo()._read_group(
                [("sorteio_id", "in", self.ids)],
                groupby=["sorteio_id"], aggregates=["__count"])
            contagem = {s.id: n for s, n in dados}
        for rec in self:
            rec.numero_count = contagem.get(rec.id, 0)

    # ------------------------------------------------------------------
    @api.constrains("numero_sorteado")
    def _check_numero(self):
        for rec in self:
            n = (rec.numero_sorteado or "").strip()
            if n and (len(n) != 6 or not n.isdigit()):
                raise ValidationError(_(
                    "O número sorteado tem seis dígitos. Recebido: %r"
                ) % rec.numero_sorteado)

    def action_abrir(self):
        """Gera um número para cada associado ativo e abre o sorteio.

        **Todo associado ativo ganha um número, novo a cada mês** —
        decidido em 30/08/2026. Gerar na abertura, e não continuamente,
        dá um instante único em que a lista de participantes fica
        congelada: quem se associar depois entra no próximo.
        """
        # Conferência ANTES do sudo (AC7, onda a5): o portal e a recepção
        # LEEM sorteio, e o `call_button` não confere acesso aos ids.
        self.check_access("write")
        for sorteio in self:
            if sorteio.estado != "rascunho":
                raise ValidationError(_(
                    "Só sorteio em rascunho pode ser aberto."))
            sorteio._gz_gerar_numeros()
            sorteio.estado = "aberto"
        return True

    def _gz_gerar_numeros(self):
        """Um número de seis dígitos por associado ativo.

        Aleatório, e não sequencial: número sequencial deixaria óbvio
        quem entrou primeiro, e o associado 000001 se sentiria marcado.

        A unicidade é garantida pela constraint; a colisão é tratada
        aqui com nova tentativa, porque em seis dígitos há um milhão de
        combinações e algumas centenas de participantes — colisão é
        rara, mas não impossível.
        """
        import random
        self.ensure_one()
        Numero = self.env["gz.clinica.sorteio.numero"].sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()

        # Associado ATIVO: com vínculo de convênio em vigor. Sem esse
        # filtro o sorteio incluiria quem já saiu, e o ganhador poderia
        # não ser mais associado — que é o pior desfecho possível.
        hoje = fields.Date.context_today(self.env.user)
        vinculos = Vinculo.search([
            ("ativo", "=", True),
            "|", ("data_validade", "=", False),
            ("data_validade", ">=", hoje),
        ])
        pacientes = vinculos.mapped("paciente_id")
        usados = set(Numero.search([
            ("sorteio_id", "=", self.id)]).mapped("numero"))

        criados = 0
        for paciente in pacientes:
            for _tentativa in range(10):
                numero = "%06d" % random.randint(0, 999999)
                if numero not in usados:
                    usados.add(numero)
                    Numero.create({
                        "sorteio_id": self.id,
                        "paciente_id": paciente.id,
                        "numero": numero,
                    })
                    criados += 1
                    break
            else:
                _logger.warning(
                    "GZ sorteio: não foi possível gerar número único "
                    "para %s em %s.", paciente.display_name, self.name)
        _logger.info("GZ sorteio %s: %s número(s) gerado(s).",
                     self.name, criados)
        return criados

    def action_apurar(self):
        """Registra o resultado. O número vem de fora, digitado.

        Não sorteamos aqui de propósito: a apuração acontece no canal
        de divulgação, à vista. O sistema registra quem digitou e
        quando — que é o que responde "como sei que não foi combinado".
        """
        for sorteio in self:
            if not sorteio.numero_sorteado:
                raise ValidationError(_(
                    "Informe o número sorteado antes de apurar."))
            ganhador = sorteio.numero_ids.filtered(
                lambda n: n.numero == sorteio.numero_sorteado)
            sorteio.write({
                "ganhador_id": ganhador[:1].paciente_id.id
                if ganhador else False,
                "estado": "apurado",
                "apurado_por_id": self.env.user.id,
                "apurado_em": fields.Datetime.now(),
            })
            if not ganhador:
                # Número sem dono acontece: o sorteio pode usar uma
                # faixa maior que a de participantes. Registrar em vez
                # de recusar — a decisão de sortear de novo é de quem
                # organiza.
                sorteio.message_post(body=_(
                    "Número %s não corresponde a nenhum participante. "
                    "Confira o número ou realize novo sorteio."
                ) % sorteio.numero_sorteado)
        return True

    def action_entregue(self):
        for sorteio in self:
            if sorteio.estado != "apurado":
                raise ValidationError(_(
                    "Só sorteio apurado pode ser marcado como entregue."))
        return self.write({"estado": "entregue"})

    # ------------------------------------------------------------------
    @api.private
    @api.model
    def gz_do_associado(self, parceiro, limite=6):
        """Sorteios que o associado vê: o aberto e os últimos apurados."""
        return self.sudo().search([
            ("estado", "in", ("aberto", "apurado", "entregue")),
        ], limit=limite)

    @api.private
    @api.model
    def gz_numero_do_associado(self, parceiro):
        """O número dele no sorteio aberto, se houver."""
        return self.env["gz.clinica.sorteio.numero"].sudo().search([
            ("paciente_id", "=", parceiro.id),
            ("sorteio_id.estado", "=", "aberto"),
        ], limit=1)


class GzClinicaSorteioNumero(models.Model):
    """Um número de seis dígitos, de um associado, num sorteio."""

    _name = "gz.clinica.sorteio.numero"
    _description = "Número da sorte"
    _order = "sorteio_id, numero"
    _rec_name = "numero"

    sorteio_id = fields.Many2one(
        "gz.clinica.sorteio", required=True, ondelete="cascade", index=True)
    paciente_id = fields.Many2one(
        "res.partner", string="Associado", required=True,
        ondelete="cascade", index=True, help="Associado dono do número.")
    numero = fields.Char(required=True, size=6, index=True, help="Número da sorte, com 6 dígitos.")
    #: Ganho por indicação, além do número de associado ativo.
    #: Definido AQUI e não no módulo do voucher: a constraint acima
    #: depende dele, e campo usado por constraint precisa existir no
    #: mesmo arquivo que a declara.
    gz_extra = fields.Boolean(
        string="Número extra", default=False,
        help="Ganho por indicação confirmada.")

    # Duas garantias distintas, e as duas importam:
    #
    # - número único no sorteio: senão dois associados ganhariam com o
    #   mesmo número, e a clínica teria que escolher entre eles;
    # - um número por associado: senão quem tem dois vínculos de
    #   convênio concorreria em dobro, sem ter feito nada para isso.
    _numero_unico = models.Constraint(
        "unique(sorteio_id, numero)",
        "Este número já foi sorteado a outro associado.")
    #: **Sem `unique(sorteio_id, paciente_id)`** — alterado em
    #: 30/08/2026, quando indicar passou a dar número EXTRA.
    #:
    #: A constraint existia para quem tem dois vínculos de convênio não
    #: concorrer em dobro sem ter feito nada. Mas indicar É fazer algo,
    #: e o extra é legítimo.
    #:
    #: A regra que resta está em `_check_um_base_por_associado`: um
    #: número BASE por associado, e quantos extras ele merecer.
    @api.constrains("sorteio_id", "paciente_id", "gz_extra")
    def _check_um_base_por_associado(self):
        """Um número base por associado; extras são livres.

        Constraint Python porque a regra é condicional — SQL parcial
        (`WHERE NOT gz_extra`) seria índice único parcial, que o
        `models.Constraint` do Odoo 19 não expressa.
        """
        for rec in self:
            if rec.gz_extra:
                continue
            outros = self.search_count([
                ("id", "!=", rec.id),
                ("sorteio_id", "=", rec.sorteio_id.id),
                ("paciente_id", "=", rec.paciente_id.id),
                ("gz_extra", "=", False),
            ])
            if outros:
                raise ValidationError(_(
                    "%s já tem número neste sorteio. Números extras "
                    "por indicação são permitidos; o número base, não."
                ) % rec.paciente_id.display_name)
