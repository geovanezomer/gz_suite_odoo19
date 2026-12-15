# -*- coding: utf-8 -*-
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResPartnerConvenio(models.Model):
    """Extensão de res.partner para transformar qualquer empresa (is_company=True)
    em convênio de desconto. O cadastro reaproveita nome, CNPJ (vat),
    telefone e endereço nativos do Odoo — só acrescenta os campos clínicos."""
    _inherit = "res.partner"

    is_convenio = fields.Boolean(
        "É Convênio",
        default=False,
        help="Marque para indicar que esta empresa é um convênio de "
             "desconto: os associados dela têm preço próprio na clínica.",
    )
    registro_orgao_supervisor = fields.Char(
        "Registro no Órgão Supervisor",
        help="Ex: Registro ANS (planos de saúde), Registro CFC, etc.",
    )
    is_cooperativa = fields.Boolean(
        "É Cooperativa",
        default=False,
        help="Quando marcado, o número de identificação do beneficiário "
             "passa a se chamar 'Número da UC'.",
    )
    # ── Comercial ─────────────────────────────────────────────────
    #
    # Tudo CONFIGURÁVEL, nada em código. "Convsul" e "ConvMais" são
    # dois registros deste modelo, não duas classes — e o dia em que a
    # clínica criar um terceiro plano, ninguém precisa de programador.
    valor_mensalidade = fields.Monetary(
        string="Mensalidade",
        help="Quanto o associado paga por mês. Cada cooperativa "
             "parceira pode ter o seu valor.")
    valor_dependente = fields.Monetary(
        string="Mensalidade por dependente",
        help="Zero quando os dependentes estão incluídos.")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda",
        default=lambda self: self.env.company.currency_id)

    forma_cobranca = fields.Selection(
        [("energia", "Desconto na conta de energia"),
         ("folha", "Desconto em folha"),
         ("boleto", "Boleto"),
         ("debito", "Débito automático"),
         ("outro", "Outra")],
        string="Como é cobrada",
        help="Muda o texto que o associado vê no portal — inclusive "
             "como cancelar.")

    #: **A decisão jurídica mais importante deste modelo.**
    #:
    #: Pesquisa de 30/08/2026: a ANS afirma que convênio de desconto não
    #: se enquadra no regime dos planos privados, por não haver
    #: cobertura de risco. Mas o STJ manteve a competência dela para
    #: regulá-los, porque oferecem rede credenciada. A fronteira não é
    #: o nome — é o RISCO.
    #:
    #: `incluso`: o associado consulta quando quiser pela mensalidade.
    #: Quem consulta dez vezes custa mais do que paga, e a diferença é
    #: da clínica. Isso é assunção de risco, e é a modalidade sob
    #: escrutínio.
    #:
    #: `desconto`: cada atendimento tem preço reduzido. O risco fica com
    #: o associado, e o produto é claramente cartão de desconto.
    #:
    #: Migrar de uma para outra é trocar esta seleção e preencher o
    #: valor da consulta. Nenhum registro histórico muda — é o que faz
    #: a adequação contratual não virar migração de dados.
    modalidade = fields.Selection(
        [("incluso", "Atendimento incluído na mensalidade"),
         ("desconto", "Preço reduzido por atendimento")],
        string="Modalidade", default="desconto",
        help="Define se o atendimento está incluído ou tem preço "
             "reduzido. Muda o enquadramento do produto — consulte o "
             "jurídico antes de alterar.")

    coparticipacao_ids = fields.One2many(
        "gz.clinica.convenio.coparticipacao", "convenio_id",
        string="Coparticipações",
        help="Quanto o associado paga por procedimento, além da "
             "mensalidade.")
    beneficio_ids = fields.One2many(
        "gz.clinica.convenio.beneficio", "convenio_id",
        string="Benefícios",
        help="O que está incluído. Aparece no portal, na comparação "
             "entre convênios.")

    # ── Texto que o associado vê ──────────────────────────────────
    #
    # Configurável porque muda com a revisão dos contratos, e porque
    # cada convênio tem redação própria. Deixar em código obrigaria
    # deploy para corrigir uma palavra de um texto JURÍDICO.
    aviso_legal = fields.Html(
        string="Aviso ao associado", translate=True,
        help="Exibido em DESTAQUE no portal, acima da comparação. A "
             "decisão federal sobre cartões de desconto exige alerta "
             "EXPRESSO de que não é plano de saúde — nota de rodapé em "
             "cinza não cumpre isso. O portal NÃO cancela o convênio (o "
             "cancelamento é na recepção da unidade ou com a distribuidora): "
             "não escreva que se cancela \"aqui no portal\" (J2, onda 2).")
    como_cancelar = fields.Html(
        string="Como cancelar", translate=True,
        help="Some do portal se vazio. Na cobrança em conta de energia, "
             "a Resolução ANEEL 581/13 assegura cancelamento direto com "
             "a distribuidora — e esconder isso foi o que gerou ação "
             "judicial contra outra empresa do setor.")

    logo = fields.Image(
        string="Logo", max_width=512, max_height=512,
        help="Aparece na carteirinha do portal.")
    telefone_autorizacao = fields.Char(
        string="Telefone de autorização",
        help="O que a recepção liga para autorizar procedimento.")
    site = fields.Char(string="Site", help="Site do convênio, exibido no portal.")

    convenio_company_id = fields.Many2one(
        "res.company",
        string="Filial que Atende",
        help="Filial/unidade que opera este convênio. Deixe vazio se válido em todas.",
    )

    @api.onchange("is_company")
    def _onchange_is_company_convenio(self):
        """Quando muda para Pessoa Física, desliga o flag de convênio."""
        if not self.is_company:
            self.is_convenio = False


class GzClinicaConvenioCoparticipacao(models.Model):
    """Quanto o associado paga por procedimento, além da mensalidade.

    **Por procedimento, e variável** — foi a regra definida em
    30/08/2026. Eletrocardiograma e odontologia mais profunda têm
    valores próprios, na casa de R$ 30 a 40, pagos na recepção depois
    do atendimento.

    **Por que não um percentual só no convênio.** Percentual único
    obrigaria o mesmo tratamento para consulta e para exame de imagem,
    e a operação não funciona assim. Uma linha por procedimento é mais
    trabalho de cadastro e é o que corresponde à realidade.

    `valor_associado`, e não `coparticipacao`, como nome do campo: o
    segundo pressupõe que alguém dividiu o custo — ou seja, assumiu
    risco. O RÓTULO na tela é "Coparticipação", que é como o mercado
    fala. O dado descreve o que é; a tela fala a língua de quem usa.
    """

    _name = "gz.clinica.convenio.coparticipacao"
    _description = "Coparticipação por procedimento"
    _order = "convenio_id, procedimento_id"

    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", required=True,
        ondelete="cascade", index=True,
        domain=[("is_convenio", "=", True)], help="Convênio ao qual a regra de preço pertence.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento", required=True,
        ondelete="restrict", help="Procedimento que recebe o preço do convênio.")
    #: O TIPO decide como o valor é calculado — e sem ele "incluído" e
    #: "zero reais" eram indistinguíveis, o que impede dizer ao
    #: associado se o procedimento é um benefício ou apenas barato.
    tipo_valor = fields.Selection(
        [("incluido", "Incluído no convênio"),
         ("valor_fixo", "Valor fixo para o associado"),
         ("percentual", "Percentual de desconto"),
         ("particular", "Preço particular — sem benefício")],
        string="Como cobra", default="valor_fixo", required=True, help="Incluído: sem custo. Valor fixo: preço do associado. Percentual: desconto sobre o particular.")
    valor_associado = fields.Monetary(
        string="Valor para o associado",
        help="Quanto o associado paga na recepção. Só para o tipo "
             "'Valor fixo'.")
    percentual_desconto = fields.Float(
        string="Desconto (%)",
        help="Aplicado sobre o preço particular do procedimento. Só "
             "para o tipo 'Percentual'.")

    #: Vigência: é ela que permite trocar o preço sem perder o histórico.
    #:
    #: A regra vale para atendimentos DENTRO do período. Consulta de
    #: ontem continua com o preço de ontem porque o valor é COPIADO
    #: para o atendimento — a vigência serve para o que ainda não
    #: aconteceu.
    vigencia_inicio = fields.Date(string="Vigente a partir de", help="A regra vale a partir desta data. Duas regras não podem valer no mesmo dia.")
    vigencia_fim = fields.Date(
        string="Vigente até",
        help="Em branco, sem prazo. Para mudar o preço, encerre a regra "
             "atual e crie outra — não edite o valor, senão o histórico "
             "de por que ele mudou se perde.")
    currency_id = fields.Many2one(
        related="convenio_id.currency_id", readonly=True)
    observacao = fields.Char(
        string="Observação",
        help="Aparece no portal ao lado do valor. Ex: 'até 2 por ano'.")
    active = fields.Boolean(default=True)

    @api.constrains("convenio_id", "procedimento_id", "vigencia_inicio",
                    "vigencia_fim", "active")
    def _check_sem_sobreposicao(self):
        """Duas regras vigentes ao mesmo tempo para o mesmo procedimento.

        A unicidade simples (`unique(convenio, procedimento)`) impedia
        trocar o preço mantendo o histórico — era preciso apagar a regra
        velha. Com vigência, o que não pode é DUAS valendo no mesmo dia:
        aí o valor cobrado dependeria da ordem da busca, e a divergência
        só apareceria na recepção, discutindo com o associado.
        """
        for rec in self:
            if not rec.active:
                continue
            outras = self.search([
                ("id", "!=", rec.id),
                ("convenio_id", "=", rec.convenio_id.id),
                ("procedimento_id", "=", rec.procedimento_id.id),
                ("active", "=", True),
            ])
            for outra in outras:
                if rec._gz_periodos_colidem(outra):
                    raise ValidationError(_(
                        "Já existe regra vigente para %(proc)s em "
                        "%(conv)s no mesmo período. Encerre a anterior "
                        "antes de criar a nova — assim o histórico de "
                        "preços fica preservado."
                    ) % {"proc": rec.procedimento_id.name,
                         "conv": rec.convenio_id.display_name})

    def _gz_periodos_colidem(self, outra):
        """Dois intervalos abertos nas pontas se cruzam?

        Data vazia significa infinito: início vazio é "desde sempre",
        fim vazio é "para sempre". Tratar vazio como hoje faria duas
        regras sem prazo parecerem não colidir.
        """
        self.ensure_one()
        a_ini = self.vigencia_inicio or date.min
        a_fim = self.vigencia_fim or date.max
        b_ini = outra.vigencia_inicio or date.min
        b_fim = outra.vigencia_fim or date.max
        return a_ini <= b_fim and b_ini <= a_fim

    # ------------------------------------------------------------------
    # FONTE ÚNICA DE PREÇO
    # ------------------------------------------------------------------
    @api.model
    def _gz_hoje_local(self):
        """Hoje no fuso da filial ativa — a data padrão do preço.

        O fuso do USUÁRIO (`context_today`) não serve: o portal e a API
        rodam como usuário público, e duas pessoas da mesma filial com
        navegadores em fusos diferentes veriam preços de dias diferentes.
        """
        return self.env.company._gz_hoje()

    @api.model
    def _gz_vinculo_para_preco(self, paciente, data, vinculo=None):
        """O vínculo (carteirinha) que dá o preço do paciente na data.

        Antes eram três buscas com `limit=1` e a ordem do modelo (`ativo
        desc, id desc`), uma em cada camada do preço: quem tem dois
        convênios pagava pelo vínculo mais RECENTE, qualquer que fosse a
        carteirinha apresentada — e o prazo e o teto podiam olhar um
        vínculo diferente do que deu a regra.

        Ordem determinística:

        1. o vínculo INFORMADO (a carteirinha da consulta), se é do
           paciente e vale na data;
        2. senão, entre os que valem na data: o do convênio que esta
           filial opera (`convenio_company_id`), depois o válido em todas
           (vazio), depois os demais;
        3. no empate, a adesão mais recente e, por fim, o maior `id`.

        "Vale na data" = `_gz_dominio_valido_em` (ativo e na validade).
        """
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if not paciente:
            return Vinculo
        data = fields.Date.to_date(data) or self._gz_hoje_local()
        if vinculo:
            vinculo = vinculo.sudo()
            if vinculo.paciente_id == paciente \
                    and vinculo.gz_disponivel_em(data):
                return vinculo
        validos = Vinculo.search(
            [("paciente_id", "=", paciente.id)]
            + Vinculo._gz_dominio_valido_em(data))
        if not validos:
            return Vinculo
        empresa = self.env.company

        def ordem(v):
            filial = v.convenio_id.convenio_company_id
            return (0 if filial == empresa else 1 if not filial else 2,
                    -(v.data_adesao or date.min).toordinal(), -v.id)

        return validos.sorted(ordem)[:1]

    @api.private
    @api.model
    def gz_preco_para(self, paciente, procedimento, data=None, vinculo=None):
        """Quanto ESTE paciente paga por ESTE procedimento nesta data.

        **Fonte única, e é o ponto do método.** Backend, portal e API
        chamam daqui. Três implementações do mesmo cálculo divergiriam
        na primeira alteração — e a divergência apareceria como o portal
        prometendo R$ 35 e a recepção cobrando R$ 40.

        Devolve um dicionário, e não um número, porque quem chama
        precisa de mais do que o total: o preço particular para mostrar
        o benefício, o tipo para escrever "sem custo adicional" em vez
        de "R$ 0,00", o id da regra para congelar no atendimento e o
        `vinculo_id` — a carteirinha que deu o preço, que o prazo para
        uso e o teto de incluídos reaproveitam.

        `data` é a data LOCAL do ATENDIMENTO, não de hoje: reprocessar um
        atendimento de ontem tem que devolver o preço de ontem. Sem ela,
        vale hoje no fuso da filial.

        `vinculo` é a carteirinha apresentada (a da consulta): manda
        quando é do paciente e vale na data. Ver `_gz_vinculo_para_preco`.

        Sem convênio ativo ou sem regra vigente, devolve o preço
        PARTICULAR. É a resposta correta — o procedimento existe e tem
        preço; o que não há é benefício. O `convenio_id` vem preenchido
        sempre que há vínculo válido, com ou sem regra: é o que separa o
        associado sem benefício (prazo, teto, sem regra) do particular.
        """
        data = fields.Date.to_date(data) or self._gz_hoje_local()
        particular = procedimento.valor or 0.0
        resultado = {
            "procedimento_id": procedimento.id,
            "procedimento": procedimento.name,
            "tipo": "particular",
            "valor_particular": particular,
            "valor_associado": particular,
            "valor_beneficio": 0.0,
            "regra_id": False,
            "convenio_id": False,
            "vinculo_id": False,
            "texto": _("Preço particular"),
        }
        if not paciente or not procedimento:
            return resultado

        vinculo = self._gz_vinculo_para_preco(paciente, data, vinculo)
        if not vinculo:
            return resultado

        regra = self.sudo().search([
            ("convenio_id", "=", vinculo.convenio_id.id),
            ("procedimento_id", "=", procedimento.id),
            ("active", "=", True),
            "|", ("vigencia_inicio", "=", False),
            ("vigencia_inicio", "<=", data),
            "|", ("vigencia_fim", "=", False),
            ("vigencia_fim", ">=", data),
        ], limit=1)
        resultado["convenio_id"] = vinculo.convenio_id.id
        resultado["vinculo_id"] = vinculo.id
        if not regra:
            return resultado

        resultado["regra_id"] = regra.id
        resultado["tipo"] = regra.tipo_valor
        if regra.tipo_valor == "incluido":
            resultado["valor_associado"] = 0.0
            resultado["texto"] = _("Sem custo adicional")
        elif regra.tipo_valor == "valor_fixo":
            resultado["valor_associado"] = regra.valor_associado or 0.0
            resultado["texto"] = (_("Sem custo adicional")
                                  if not regra.valor_associado
                                  else _("Valor para associado"))
        elif regra.tipo_valor == "percentual":
            desconto = (regra.percentual_desconto or 0.0) / 100.0
            resultado["valor_associado"] = round(
                particular * (1.0 - desconto), 2)
            resultado["texto"] = _("%s%% de desconto") % (
                int(regra.percentual_desconto)
                if regra.percentual_desconto == int(regra.percentual_desconto)
                else regra.percentual_desconto)
        else:
            resultado["texto"] = _("Preço particular")

        resultado["valor_beneficio"] = round(
            particular - resultado["valor_associado"], 2)
        if regra.observacao:
            resultado["observacao"] = regra.observacao
        return resultado


class GzClinicaConvenioBeneficio(models.Model):
    """O que está incluído no convênio. Texto livre, ordenável.

    Livre de propósito: benefício é argumento comercial, muda com a
    campanha, e uma lista fixa em código obrigaria deploy para
    acrescentar "odontologia preventiva".

    `destaque` marca o que diferencia este convênio dos outros na
    comparação do portal — sem isso os dois planos apareceriam com
    listas parecidas e ninguém veria o que muda.
    """

    _name = "gz.clinica.convenio.beneficio"
    _description = "Benefício do convênio"
    _order = "convenio_id, sequence, id"

    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", required=True,
        ondelete="cascade", index=True,
        domain=[("is_convenio", "=", True)], help="Convênio que oferece o benefício.")
    name = fields.Char(string="Benefício", required=True, translate=True, help="Texto do benefício na vitrine do portal. Prefira 'X% de desconto' a promessas de entrega.")
    detalhe = fields.Char(
        string="Detalhe", translate=True,
        help="A linha menor embaixo. Ex: 'Coparticipação de R$ 38,00'.")
    destaque = fields.Boolean(
        string="Diferencial",
        help="Marque o que este convênio tem e os outros não. No portal "
             "aparece com sinal de mais, em vez de check.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
