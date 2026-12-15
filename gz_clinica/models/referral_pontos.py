# -*- coding: utf-8 -*-
"""Programa de indicação — configuração, eventos e extrato de pontos.

Transforma o titular em quem traz dependentes, premiando com pontos que
voltam para dentro da clínica em forma de exame ou desconto.

## Por que pontos e não comissão

Os quatro módulos de afiliados examinados pagam **dinheiro**. Isso muda
a natureza da coisa em três frentes de uma vez: comissão a pessoa física
é rendimento tributável (IRRF, informe, fonte pagadora); remunerar
paciente por captação toca em terreno da ANS e do CFM; e sai do caixa.

Ponto trocado por exame fica dentro da clínica, consome capacidade
ociosa em vez de dinheiro, e o prêmio **traz o paciente de volta** em
vez de tirá-lo.

## Nada de número no código

Quanto vale cadastrar um dependente, quantos pontos custa um hemograma,
quanto tempo o ponto dura — **tudo em tabela**. A clínica muda na tela,
sem deploy.

O mesmo desenho das alíquotas fiscais: regra em registro com vigência,
e o que foi emitido sob a regra antiga **mantém o que tinha**. Mudar a
validade de 12 para 6 meses não pode cancelar retroativamente o ponto de
ninguém — por isso a validade é gravada no movimento, não calculada na
leitura.

## Extrato, não saldo

Saldo é campo que alguém edita e ninguém audita. O extrato responde de
onde veio cada ponto e para onde foi — e num programa que vira dinheiro
em serviço, essa é a pergunta que aparece quando o titular reclama.

Saldo é `compute`, derivado do extrato. Nunca gravado à mão.

## A chave geral

`gz_referral_ativo` na empresa. Desligado, nada credita e o portal não
mostra o programa. É a resposta operacional enquanto o jurídico não se
pronuncia sobre premiar indicação numa clínica que atende convênio.
"""
import logging
import secrets
import string

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

#: Alfabeto do código de indicação. Sem 0/O e 1/I/L: o código é ditado
#: por telefone e escrito em papel, e essas confusões geram indicação
#: perdida — que é a pior falha possível num programa de indicação,
#: porque quem indicou culpa a clínica.
ALFABETO_CODIGO = "".join(
    c for c in string.ascii_uppercase + string.digits
    if c not in "OI L01")


class ResCompanyReferral(models.Model):
    _inherit = "res.company"

    gz_referral_ativo = fields.Boolean(
        "Programa de indicação ativo", default=False,
        help="Desligado, nada credita pontos e o portal não mostra o "
             "programa. Os pontos já emitidos permanecem — desligar "
             "pausa, não apaga.")
    gz_referral_validade_meses = fields.Integer(
        "Validade dos pontos (meses)", default=12,
        help="Gravada em CADA ponto no momento da emissão. Mudar aqui "
             "vale para os próximos, nunca para os já emitidos — "
             "encurtar a validade retroativamente cancelaria o ponto de "
             "quem já indicou.")
    gz_referral_teto_mensal_resgates = fields.Integer(
        "Teto de resgates por mês", default=0,
        help="Zero = sem teto. Se todo mundo resgatar no mesmo mês, a "
             "agenda trava — e a clínica precisa honrar o que prometeu.")
    gz_referral_texto_portal = fields.Html(
        "Texto do programa no portal",
        help="Explicação que o paciente lê. Programa que ninguém "
             "entende ninguém usa.")

    def write(self, vals):
        """Liga e desliga o menu junto com o programa.

        **Por que grupo técnico e não `t-if` no menu.**

        `menuitem` só aceita `groups=`, que é estático. Não há como
        dizer "aparece se o campo X da empresa for verdadeiro".

        O padrão do Odoo para isso é um grupo que ninguém atribui à
        mão — a configuração o marca e desmarca. É como o próprio Odoo
        esconde funcionalidades opcionais.

        **Multiempresa:** o grupo é do USUÁRIO, não da empresa. Numa
        base com várias empresas, o menu aparece se QUALQUER uma tiver
        o programa ligado — e a guarda de verdade continua sendo o
        `gz_referral_ativo` da empresa ativa, que já barra o crédito e
        o portal.

        Menu a mais é ruído; crédito indevido seria erro. O segundo
        está protegido no lugar certo.
        """
        resultado = super().write(vals)
        if "gz_referral_ativo" in vals:
            self._gz_sincronizar_grupo_referral()
        return resultado

    @api.model_create_multi
    def create(self, vals_list):
        empresas = super().create(vals_list)
        if any("gz_referral_ativo" in v for v in vals_list):
            empresas._gz_sincronizar_grupo_referral()
        return empresas

    def _gz_sincronizar_grupo_referral(self):
        """Marca o grupo para todo usuário interno, ou tira de todos."""
        grupo = self.env.ref(
            "gz_clinica.group_referral_ativo", raise_if_not_found=False)
        if not grupo:
            return

        ativo = bool(self.env["res.company"].sudo().search_count(
            [("gz_referral_ativo", "=", True)]))

        # `(4)` acrescenta, `(3)` remove — sem tocar em nenhum outro
        # grupo do usuário.
        #
        # `share=False` exclui usuários de portal: o menu do backoffice
        # não é deles, e o portal decide o que mostrar pelo
        # `gz_referral_ativo` da empresa.
        #
        # `active in (True, False)` inclui os arquivados: quem voltar
        # já vem com o grupo certo, em vez de precisar de nova sincronia.
        comando = (4, grupo.id) if ativo else (3, grupo.id)
        usuarios = self.env["res.users"].sudo().search([
            ("share", "=", False), ("active", "in", (True, False)),
        ])
        usuarios.write({"group_ids": [comando]})
        _logger.info(
            "GZ referral: menu %s para %s usuário(s).",
            "ligado" if ativo else "desligado", len(usuarios))


class GzClinicaReferralEvento(models.Model):
    """Tipo de evento que gera pontos, e quanto vale.

    Tabela em vez de constante porque a clínica decide, e decide de novo
    quando o programa não estiver dando o resultado esperado.

    Vigência por data: alterar o valor não muda o que já foi creditado,
    e o histórico continua explicando por que fulano ganhou 50 e
    sicrano 80 pelo mesmo tipo de evento.
    """

    _name = "gz.clinica.referral.evento"
    _description = "Evento que gera pontos de indicação"
    _order = "sequence, id"

    name = fields.Char("Evento", required=True, translate=True, help="O que gera pontos (ex.: indicação que virou associado).")
    codigo = fields.Selection(
        [("dependente", "Cadastrou dependente"),
         ("indicacao", "Indicou alguém de fora"),
         ("primeira_consulta", "Indicado fez a primeira consulta"),
         ("manual", "Lançamento manual")],
        string="Tipo", required=True, index=True,
        help="O tipo liga o evento ao gatilho no sistema. 'Manual' é "
             "para o que não tem gatilho — campanha, cortesia, "
             "correção.")
    pontos = fields.Integer(
        "Pontos", required=True, default=0,
        help="Quanto o indicador ganha quando o evento acontece.")
    sequence = fields.Integer(default=10)

    vigencia_inicio = fields.Date(
        "Vigente desde", required=True,
        default=fields.Date.context_today, help="A regra de pontos vale a partir desta data.")
    vigencia_fim = fields.Date(
        "Vigente até",
        help="Em branco = por prazo indeterminado.")
    active = fields.Boolean(default=True)

    limite_por_indicador = fields.Integer(
        "Máximo por indicador", default=0,
        help="Zero = sem limite. Protege contra quem cadastra vinte "
             "'dependentes' que nunca aparecem — e o limite é mais "
             "honesto que auditar depois.")
    descricao = fields.Text("Descrição", help="Explicação da regra para o associado.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    @api.constrains("vigencia_inicio", "vigencia_fim")
    def _check_vigencia(self):
        for rec in self:
            if rec.vigencia_fim and rec.vigencia_fim < rec.vigencia_inicio:
                raise ValidationError(_(
                    "A vigência de '%s' termina antes de começar."
                ) % rec.name)

    @api.model
    def gz_vigente(self, codigo, data=None, company=None):
        """Evento aplicável a uma data.

        Devolve vazio quando não há — e quem chama decide. Não inventa
        valor padrão: creditar ponto que ninguém configurou é criar
        passivo sem decisão.
        """
        data = data or fields.Date.context_today(self)
        company = company or self.env.company
        return self.search([
            ("codigo", "=", codigo),
            ("company_id", "=", company.id),
            ("vigencia_inicio", "<=", data),
            "|", ("vigencia_fim", "=", False), ("vigencia_fim", ">=", data),
        ], order="vigencia_inicio desc", limit=1)


class GzClinicaPontoMovimento(models.Model):
    """Extrato de pontos. Uma linha por evento, nunca editada.

    **Por que extrato e não saldo.** Saldo é campo que alguém edita e
    ninguém audita. Aqui cada ponto tem origem — "dependente Fulano
    cadastrado", "trocado por hemograma", "expirado" — e a soma é
    derivada.

    Quando o titular reclamar que tinha mais pontos, a resposta está na
    tela dele, não numa investigação.

    **A validade fica no movimento**, gravada na emissão. Se a clínica
    encurtar o prazo depois, quem já ganhou mantém o que tinha — mudar
    regra não pode confiscar retroativamente.
    """

    _name = "gz.clinica.ponto.movimento"
    _description = "Movimento de pontos"
    _order = "data desc, id desc"
    _rec_name = "descricao"

    indicador_id = fields.Many2one(
        "res.partner", string="Titular", required=True, index=True,
        ondelete="restrict",
        help="Quem ganha ou gasta. `restrict` de propósito: apagar "
             "alguém com extrato apagaria o histórico.")
    pontos = fields.Integer(
        "Pontos", required=True,
        help="Positivo credita, negativo debita. Zero não existe — "
             "movimento sem efeito é ruído no extrato.")
    tipo = fields.Selection(
        [("credito", "Crédito"),
         ("resgate", "Resgate"),
         ("expiracao", "Expiração"),
         ("estorno", "Estorno")],
        string="Tipo", required=True, index=True, help="Crédito, resgate, expiração ou estorno.")
    descricao = fields.Char(
        "Descrição", required=True,
        help="O que o titular lê no extrato. 'Ajuste' não explica nada.")
    data = fields.Datetime(
        "Data", required=True, default=fields.Datetime.now, index=True, help="Quando o movimento aconteceu.")

    evento_id = fields.Many2one(
        "gz.clinica.referral.evento", string="Regra aplicada",
        ondelete="restrict",
        help="Qual regra gerou. Permite explicar por que o valor mudou "
             "entre um crédito e outro.")
    indicacao_id = fields.Many2one(
        "gz.clinica.indicacao", string="Indicação", index=True,
        ondelete="set null", help="Indicação que gerou os pontos.")
    resgate_id = fields.Many2one(
        "gz.clinica.resgate", string="Resgate", index=True,
        ondelete="set null", help="Resgate que consumiu os pontos.")

    valido_ate = fields.Date(
        "Válido até", index=True,
        help="Só em créditos. Gravado na emissão — mudar a política "
             "depois não altera o que já foi dado.")
    expirado = fields.Boolean(
        "Já expirado", default=False, index=True, readonly=True, help="Os pontos deste crédito já venceram.")
    saldo_restante = fields.Integer(
        "Ainda disponível", default=0,
        help="Quanto deste crédito ainda não foi consumido. O consumo é "
             "FIFO: o ponto mais antigo sai primeiro, para que ninguém "
             "perca por vencimento tendo pontos novos guardados.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    _pontos_nao_zero = models.Constraint(
        "CHECK(pontos != 0)",
        "Movimento com zero ponto não tem efeito — é ruído no extrato.")

    def write(self, vals):
        """Extrato não se reescreve.

        **Inclusive para o administrador.** Não é restrição de papel —
        ele tem acesso a tudo o mais. É que extrato editável não vale
        como extrato: quando o titular reclamar do saldo, a resposta
        precisa estar na tela dele, não numa investigação.

        Corrigir lançamento errado se faz com ESTORNO, que é o que o
        `perm_unlink=0` do ACL sustenta.

        Só os campos de controle de consumo mudam depois da criação. O
        resto — valor, tipo, descrição, data — é histórico, e histórico
        editável não vale como extrato.

        Corrigir um lançamento errado se faz com **estorno**: some o
        efeito, permanece o registro de que houve.
        """
        livres = {"saldo_restante", "expirado", "resgate_id"}
        travados = set(vals) - livres
        if travados:
            raise UserError(_(
                "O extrato de pontos não pode ser alterado.\n\n"
                "Campos recusados: %(campos)s\n\nPara corrigir um "
                "lançamento, use ESTORNO — o efeito some e o registro "
                "de que houve permanece. Extrato editável não vale como "
                "extrato."
            ) % {"campos": ", ".join(sorted(travados))})
        return super().write(vals)

    def unlink(self):
        raise UserError(_(
            "Movimentos de pontos não podem ser excluídos. Use estorno."))


class ResPartnerPontos(models.Model):
    """Saldo e código de indicação no cadastro do paciente."""

    _inherit = "res.partner"

    gz_referral_codigo = fields.Char(
        "Código de indicação", copy=False, index=True,
        help="O que o titular passa a quem quer indicar. Gerado sem "
             "0/O e 1/I/L — o código é ditado por telefone, e essas "
             "confusões geram indicação perdida.")
    gz_pontos_movimento_ids = fields.One2many(
        "gz.clinica.ponto.movimento", "indicador_id",
        string="Extrato de pontos", help="Extrato de pontos do associado.")
    gz_pontos_saldo = fields.Integer(
        "Saldo de pontos", compute="_compute_gz_pontos_saldo", store=True,
        help="Derivado do extrato, nunca gravado à mão.")
    # `store=True` porque o saldo precisa ser PESQUISÁVEL e AGRUPÁVEL —
    # "quem tem mais de 100 pontos" é a consulta de qualquer campanha, e
    # compute não armazenado não responde a domínio.
    #
    # O custo é recomputação em cascata a cada movimento. Isso é aceito
    # aqui, e mitigado onde dói: o resgate FIFO e o cron de expiração
    # agrupam as escritas em vez de gravar uma a uma (ver
    # `_gz_consumir_fifo` e `_cron_gz_expirar_pontos`).
    gz_pontos_a_expirar = fields.Integer(
        "Vencem em 30 dias", compute="_compute_gz_pontos_avulsos",
        help="O número que faz o titular usar o programa. Sem aviso, o "
             "ponto vence e a clínica ganha um cliente ressentido em "
             "vez de um resgate.")
    gz_indicacao_ids = fields.One2many(
        "gz.clinica.indicacao", "indicador_id", string="Indicações", help="Pessoas que o associado indicou.")
    gz_indicacao_count = fields.Integer(compute="_compute_gz_pontos_avulsos", help="Quantidade de indicações.")

    _referral_codigo_unico = models.Constraint(
        "unique(gz_referral_codigo)",
        "Já existe um paciente com este código de indicação.")

    # ══════════════════════════════════════════════════════════════════
    # **DOIS computes, não um.**
    #
    # `gz_pontos_saldo` é `store=True`; os outros dois não. Um método
    # para os três produzia 22 avisos por carregamento, desde antes
    # desta sessão:
    #
    #   accessing gz_pontos_a_expirar, gz_indicacao_count may
    #   recompute and update gz_pontos_saldo
    #
    # Ou seja: **o portal lia "pontos a expirar" e o SALDO era
    # regravado** — com privilégio de `sudo`, porque campo armazenado
    # recebe `compute_sudo=True` por padrão e os outros não.
    #
    # Separado em 31/08/2026. Mesmo defeito do `gz.clinica.fila`,
    # corrigido junto.
    # ══════════════════════════════════════════════════════════════════


    # ══════════════════════════════════════════════════════════════════
    # **RESTAURADOS em 31/08/2026.**
    #
    # Um recorte meu, ao separar os computes de `store` divergente,
    # apagou estes dois métodos junto. Treze testes de `TestPontos`
    # falharam com `AttributeError` — e em produção o programa de
    # indicação pararia: nenhum ponto seria creditado.
    #
    # Reconstruídos a partir das chamadas em `referral_resgate.py` e
    # dos casos de teste, não de memória.
    # ══════════════════════════════════════════════════════════════════

    @api.private
    def gz_creditar_pontos(self, codigo_evento, descricao,
                           indicacao=None, resgate=None):
        """Credita pontos ao indicador, pela regra vigente.

        Devolve o movimento criado, ou vazio quando não há regra vigente
        para o evento — **e não levanta**: indicar é o ato principal, e
        travá-lo porque ninguém configurou a regra do mês inverteria a
        prioridade. O chamador decide o que fazer com o vazio.

        `valido_ate` nasce da validade configurada na empresa. Sem
        validade, o ponto não expira — que é o que a clínica escolhe ao
        deixar o campo em zero.
        """
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_creditar_pontos")
        self.ensure_one()
        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        empresa = self.env.company

        # ── As TRÊS guardas ─────────────────────────────────────────
        #
        # Reconstruídas em 31/08/2026: minha primeira reconstrução
        # tinha só a regra vigente, e três testes mostraram o que
        # faltava. Cada uma protege contra uma fraude diferente.

        # 1. Programa desligado não credita.
        #    `gz_referral_ativo` é o interruptor do produto inteiro —
        #    desligado, nada deve pingar.
        if not empresa.gz_referral_ativo:
            _logger.info(
                "GZ referral: programa desligado; nenhum ponto a %s.",
                self.display_name)
            return Mov

        # 2. A MESMA indicação não credita duas vezes.
        #    Confirmar de novo é acidente comum — dois cliques, ou o
        #    fluxo reaberto. Sem isto, cada confirmação soma.
        if indicacao and Mov.search_count([
                ("indicacao_id", "=", indicacao.id),
                ("tipo", "=", "credito")]):
            _logger.info(
                "GZ referral: indicação %s já creditada.", indicacao.id)
            return Mov

        Evento = self.env["gz.clinica.referral.evento"].sudo()
        regra = Evento.gz_vigente(codigo_evento)
        if not regra or not regra.pontos:
            _logger.info(
                "GZ referral: sem regra vigente para '%s'; nenhum "
                "ponto creditado a %s.", codigo_evento,
                self.display_name)
            return self.env["gz.clinica.ponto.movimento"]

        # 3. Teto por indicador, quando o evento define.
        #    Protege contra quem cadastra vinte "dependentes" que nunca
        #    aparecem — o limite é mais honesto que auditar depois.
        if regra.limite_por_indicador:
            ja_tem = Mov.search_count([
                ("indicador_id", "=", self.id),
                ("evento_id", "=", regra.id),
                ("tipo", "=", "credito")])
            if ja_tem >= regra.limite_por_indicador:
                _logger.info(
                    "GZ referral: %s atingiu o limite de %s para '%s'.",
                    self.display_name, regra.limite_por_indicador,
                    codigo_evento)
                return Mov

        meses = empresa.gz_referral_validade_meses or 0
        valido_ate = (
            fields.Date.add(fields.Date.context_today(self),
                            months=meses)
            if meses else False)

        return Mov.create({
            "indicador_id": self.id,
            "pontos": regra.pontos,
            "tipo": "credito",
            "descricao": descricao,
            "evento_id": regra.id,
            "indicacao_id": indicacao.id if indicacao else False,
            "resgate_id": resgate.id if resgate else False,
            "valido_ate": valido_ate,
            # Nasce com o saldo cheio: o consumo FIFO o reduz a cada
            # resgate, e é por ele que a expiração sabe quanto ainda
            # há para perder.
            "saldo_restante": regra.pontos,
        })

    @api.private
    def action_gz_gerar_codigo(self):
        """Gera o código de indicação do titular.

        **Sem 0/O e 1/I/L.** O código é ditado por telefone, e essas
        cinco geram a maior parte das indicações perdidas — o indicado
        digita errado e o crédito não sai.

        Idempotente: quem já tem código não recebe outro. Trocar o
        código invalidaria os que já circulam impressos ou no WhatsApp.
        """
        # `secrets` e `string` já vêm importados no topo — eram deste
        # método, e ficaram órfãos quando o recorte o apagou.
        alfabeto = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
        for rec in self:
            if rec.gz_referral_codigo:
                continue
            for _tentativa in range(20):
                codigo = "".join(
                    secrets.choice(alfabeto) for _ in range(8))
                if not rec.sudo().search_count(
                        [("gz_referral_codigo", "=", codigo)]):
                    rec.gz_referral_codigo = codigo
                    break
            else:
                raise UserError(_(
                    "Não foi possível gerar um código único. Tente de "
                    "novo."))
        return True

    @api.depends("gz_pontos_movimento_ids.pontos")
    def _compute_gz_pontos_saldo(self):
        """O ARMAZENADO: a soma do extrato.

        Soma TODOS os movimentos, sem filtrar por `expirado`.

        A versão anterior excluía os expirados — e contava duas vezes:
        o crédito de +50 saía da soma ao ser marcado, e o movimento de
        expiração de −50 continuava nela. Saldo negativo onde deveria
        ser zero.

        `expirado` é marca de CONTROLE do consumo FIFO, não filtro de
        saldo. O extrato se equilibra sozinho: cada expiração tem seu
        débito, cada resgate o seu.
        """
        for parceiro in self:
            parceiro.gz_pontos_saldo = sum(
                m.pontos for m in parceiro.gz_pontos_movimento_ids)

    @api.depends("gz_pontos_movimento_ids.expirado",
                 "gz_pontos_movimento_ids.saldo_restante",
                 "gz_pontos_movimento_ids.valido_ate",
                 "gz_indicacao_ids.estado")
    def _compute_gz_pontos_avulsos(self):
        """Os NÃO armazenados: o que vence e quantas indicações."""
        limite = fields.Date.add(fields.Date.context_today(self), days=30)
        for parceiro in self:
            parceiro.gz_pontos_a_expirar = sum(
                m.saldo_restante for m in parceiro.gz_pontos_movimento_ids
                if m.tipo == "credito" and not m.expirado
                and m.valido_ate and m.valido_ate <= limite)
            parceiro.gz_indicacao_count = len(
                parceiro.gz_indicacao_ids.filtered(
                    lambda i: i.estado == "confirmada"))

    @api.model
    def _cron_gz_expirar_pontos(self):
        """Vence o que passou da validade.

        Debita o **saldo restante**, não o valor original: quem já
        gastou parte do crédito não pode perder duas vezes.
        """
        hoje = fields.Date.context_today(self)
        Mov = self.env["gz.clinica.ponto.movimento"].sudo()
        vencidos = Mov.search([
            ("tipo", "=", "credito"),
            ("expirado", "=", False),
            ("saldo_restante", ">", 0),
            ("valido_ate", "!=", False),
            ("valido_ate", "<", hoje),
        ], limit=1000)

        # UM `create` em lote e UM `write` no conjunto, em vez de um par
        # por crédito.
        #
        # `gz_pontos_saldo` é `store=True` e recomputa em cascata: com
        # mil créditos vencidos, gravar um a um dispararia até duas mil
        # recomputações, cada uma somando o extrato inteiro do paciente.
        # Num programa de três anos isso são centenas de milhares de
        # leituras para expirar um único dia de pontos — de madrugada,
        # quando ninguém está olhando.
        if vencidos:
            Mov.create([{
                "indicador_id": c.indicador_id.id,
                "pontos": -c.saldo_restante,
                "tipo": "expiracao",
                "descricao": _("Expiração de pontos de %s") % c.data,
                "company_id": c.company_id.id,
            } for c in vencidos])
            vencidos.write({"expirado": True, "saldo_restante": 0})

        if vencidos:
            _logger.info("GZ referral: %s crédito(s) expirado(s).",
                         len(vencidos))
        return len(vencidos)
