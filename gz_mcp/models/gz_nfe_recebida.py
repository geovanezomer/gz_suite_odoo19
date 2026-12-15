# -*- coding: utf-8 -*-
"""
Espelho local das NF-e emitidas contra a empresa.

Fluxo, e por que ele tem esta ordem:

1. **Sincronizar** — a Focus entrega um *resumo* de cada nota que a Receita
   informou. O resumo traz emitente, chave, data e valor, mas **não traz os
   itens nem as duplicatas**.
2. **Manifestar ciência** — só depois disso a Receita libera o XML completo.
   É o passo que destrava o cronograma de vencimentos.
3. **Lançar** — baixa o XML completo e delega a
   ``account.move.gz_aplicar_nfe``, o mesmo código do botão Importar XML.

A sincronização é incremental: a Focus mantém um campo ``versao`` único e
crescente por CNPJ, e guardamos o maior já visto. Isso evita reprocessar
tudo e faz notas alteradas (carta de correção, cancelamento) reaparecerem
naturalmente, já que a alteração eleva a versão.
"""
import json
import logging
import unicodedata

from markupsafe import Markup, escape as esc_html


from odoo import _, api, fields, models

from odoo.exceptions import UserError

from .nfe_parser import NFeParseError, parse_nfe

_logger = logging.getLogger(__name__)


def _sem_acento(texto):
    return ''.join(
        c for c in unicodedata.normalize('NFD', texto or '')
        if unicodedata.category(c) != 'Mn')


def digitos(valor):
    return ''.join(c for c in (valor or '') if c.isdigit())

def dados_da_chave(chave):
    """Extrai número, série e CNPJ do emitente da chave de acesso.

    A chave da NF-e tem 44 dígitos com posições fixas definidas pelo Manual
    de Orientação do Contribuinte::

        cUF(2) AAMM(4) CNPJ(14) mod(2) série(3) nNF(9) tpEmis(1) cNF(8) DV(1)

    Existe porque o resumo devolvido pela Focus **não traz número nem
    série** — as telas ficavam com "NF-e ?/?" e sem como localizar a nota
    pelo número que o fornecedor cita ao telefone.

    A chave é a fonte mais confiável desses dados: é assinada e validada
    pela Receita, enquanto os campos do resumo variam de nome conforme a
    situação da nota.
    """
    chave = digitos(chave or '')
    # 44 é a NF-e. A chave da NFS-e Nacional tem 50 dígitos e outro
    # layout — número e série vêm do JSON da Focus, não da chave.
    if len(chave) != 44:
        return {}
    try:
        return {
            'emitente_cnpj': chave[6:20],
            'serie': str(int(chave[22:25])),
            'numero': str(int(chave[25:34])),
        }
    except ValueError:
        return {}


class GzNfeRecebida(models.Model):
    _name = 'gz.nfe.recebida'
    _description = 'NF-e Recebida'
    # CHATTER (08/09/2026): o modelo não herdava `mail.thread`, mas
    # TRÊS pontos do código chamavam `message_post` nele — e cada um
    # levantava AttributeError ao ser alcançado:
    #
    #   AttributeError: 'gz.nfe.recebida' object has no attribute
    #                   'message_post'
    #
    # O caso que apareceu em produção foi o pior: editar o total de
    # uma fatura vinda de nota derrubava a GRAVAÇÃO da fatura. O
    # rastro da edição — que existe justamente para a conferência não
    # se perder — impedia a edição de acontecer.
    #
    # Passou despercebido porque os três caminhos são condicionais:
    # só disparam com nota de origem vinculada, com auto-post ligado,
    # ou ao manifestar. Nenhum roda no fluxo comum.
    #
    # A correção certa é dar chatter à nota, não tirar as chamadas:
    # documento fiscal precisa de trilha própria. Manifestação,
    # tentativa de download, divergência de valor e edição da fatura
    # são fatos que se pergunta depois, e hoje ficavam só no log do
    # servidor.
    _inherit = ['mail.thread']
    _order = 'data_emissao desc, id desc'
    _rec_name = 'display_name'

    # ---- identificação ----
    tipo_documento = fields.Selection([
        ('nfe', 'Produtos (NF-e)'),
        ('nfse', 'Serviços (NFS-e)'),
    ], string='Tipo', required=True, default='nfe', index=True,
        help='NF-e é mercadoria, competência estadual. NFS-e é serviço, '
             'competência municipal.\n\n'
             'A separação importa além da origem: serviço tem retenção '
             'federal e ISS, mercadoria tem ICMS e IPI — e o crédito '
             'fiscal segue regras diferentes.')

    # ── Campos específicos de NFS-e ──
    #
    # Ficam neste mesmo modelo, e não num modelo à parte, porque tudo o
    # que se faz com a nota depois é igual: triagem, lançamento, memória
    # de conta, distribuição analítica, prestação de contas. Um modelo
    # separado obrigaria a duplicar todos esses fluxos.
    servico_descricao = fields.Char(
        string='Serviço prestado', readonly=True,
        help='Descrição que o prestador informou na nota.')
    iss_valor = fields.Monetary(
        string='ISS', readonly=True, currency_field='currency_id')
    iss_aliquota = fields.Float(string='Alíquota ISS (%)', readonly=True)
    valor_liquido = fields.Monetary(
        string='Valor líquido', readonly=True, currency_field='currency_id',
        help='Valor do serviço menos as retenções.')

    # Retenções federais, discriminadas pela própria nota.
    retencao_irrf = fields.Monetary(
        string='IRRF retido', readonly=True, currency_field='currency_id')
    retencao_csll = fields.Monetary(
        string='CSLL retida', readonly=True, currency_field='currency_id')
    retencao_pis = fields.Monetary(
        string='PIS retido', readonly=True, currency_field='currency_id')
    retencao_cofins = fields.Monetary(
        string='COFINS retida', readonly=True, currency_field='currency_id')
    retencao_inss = fields.Monetary(
        string='INSS retido', readonly=True, currency_field='currency_id')
    tem_retencao = fields.Boolean(
        string='Com retenção', compute='_compute_tem_retencao', store=True,
        help='Alguma retenção federal foi destacada na nota.')

    prestador_simples = fields.Boolean(
        string='Prestador no Simples', readonly=True,
        help='Optante pelo Simples Nacional, conforme informado na '
             'própria nota.\n\n'
             'Importa para a decisão de retenção: pagamento a optante do '
             'Simples em regra não sofre retenção de IRRF, CSLL, PIS e '
             'COFINS — o art. 30 da Lei 10.833/2003 dispensa, para evitar '
             'bitributação com o DAS. Confirme com a contabilidade: o '
             'enquadramento depende do serviço.')
    municipio_prestacao = fields.Char(
        string='Município da prestação', readonly=True)
    # ── Reforma tributária ──
    #
    # IBS e CBS já vêm destacados nas notas do Ambiente Nacional, mesmo
    # antes de a cobrança começar. Guardar desde agora evita reprocessar o
    # histórico quando virar obrigatório — e permite acompanhar o impacto
    # antes que ele chegue.
    ibs_valor = fields.Monetary(
        string='IBS', readonly=True, currency_field='currency_id',
        help='Imposto sobre Bens e Serviços. Destacado na nota para '
             'acompanhamento durante a transição.')
    cbs_valor = fields.Monetary(
        string='CBS', readonly=True, currency_field='currency_id',
        help='Contribuição sobre Bens e Serviços.')
    ibs_cbs_base = fields.Monetary(
        string='Base IBS/CBS', readonly=True, currency_field='currency_id')
    tributos_federais = fields.Monetary(
        string='Tributos federais', readonly=True,
        currency_field='currency_id',
        help='Carga federal estimada, conforme a Lei da Transparência '
             '(12.741/2012). É informativo — não é retenção.')
    tributos_municipais = fields.Monetary(
        string='Tributos municipais', readonly=True,
        currency_field='currency_id')
    codigo_servico = fields.Char(
        string='Código do serviço', readonly=True,
        help='Código de tributação nacional do ISS. Serve para classificar '
             'a despesa e para conferir a alíquota aplicada.')

    data_competencia = fields.Date(
        string='Competência', readonly=True,
        help='Mês a que o serviço se refere, informado pelo prestador.\n\n'
             'Pode diferir da emissão: serviço de dezembro faturado em '
             'janeiro tem competência dezembro. É esta data que a '
             'prestação de contas usa.')

    def _gz_retencao_efetiva(self):
        """O que a prefeitura REALMENTE reteve, conferido no líquido.

        O DEFEITO QUE ISTO CORRIGE (12/09/2026)
        =======================================
        A rotina somava todo campo de retenção que viesse preenchido.
        Mas a NFS-e INFORMA valores que nem sempre são retidos — são
        demonstrativos do tributo embutido no preço.

        Levantamento de onze notas reais:

            TRENTINO 4639   bruto 350,00  líquido 350,00
                            PIS 5,78 e COFINS 26,60 INFORMADOS
                            -> nada foi retido; lançar descontaria
                               R$ 32,38 que ninguém reteve

            RESMED 84       bruto 5.605,74  líquido 5.260,98
                            -> diferença = IRRF + CSLL, exatamente

            COLIX           bruto 82,69  líquido 80,21
                            -> diferença = o ISS, único caso em onze

        E a Trentino é SIMPLES NACIONAL: prestador do Simples não
        sofre retenção de PIS/COFINS/CSLL (Lei 10.833/2003, art. 30,
        §1º). O campo `prestador_simples` já dizia isso e ninguém
        olhava.

        O ISS MERECE NOTA
        =================
        Ele é ônus do PRESTADOR, embutido no preço. Só vira retenção
        do tomador sob substituição tributária — e aí o líquido
        denuncia, como no caso da COLIX. Em nove das onze notas o ISS
        existia e o líquido NÃO o descontava.

        O CRITÉRIO
        ==========
        O `valor_liquido` é o número que a prefeitura calculou e que o
        prestador espera receber. A diferença contra o bruto é a
        retenção REAL. Montamos a combinação que fecha com ela; não
        fechando nenhuma, não inventamos — devolvemos a divergência
        para quem confere.

        :returns: (dicionário de retenções a lançar, aviso ou None)
        """
        self.ensure_one()
        bruto = self.valor_total or 0.0
        liquido = self.valor_liquido or 0.0
        csll, pis, cofins, composto = self._gz_retencao_pcc()
        irrf = self.retencao_irrf or 0.0
        inss = self.retencao_inss or 0.0
        iss = self.iss_valor or 0.0

        vazio = {'irrf': 0.0, 'csll': 0.0, 'pis': 0.0, 'cofins': 0.0,
                 'inss': 0.0, 'iss': 0.0}

        # Sem líquido no documento não há como conferir. Caímos no
        # comportamento antigo e avisamos — é o único caso em que
        # somamos o que veio sem prova.
        if not liquido or not bruto:
            fora = dict(vazio, irrf=irrf, csll=csll, pis=pis,
                        cofins=cofins, inss=inss)
            return fora, (_(
                "A nota não trouxe valor líquido: as retenções foram "
                "lançadas como informadas, sem conferência.")
                if any(fora.values()) else None)

        diferenca = round(bruto - liquido, 2)

        # Nada retido: o líquido é o bruto. Acontece com Simples
        # Nacional e com nota que apenas DEMONSTRA o tributo.
        if abs(diferenca) < 0.01:
            aviso = None
            if any((irrf, csll, pis, cofins, inss, iss)):
                aviso = _(
                    "A nota informa tributos mas o líquido é igual ao "
                    "bruto — nada foi retido. Os valores informados "
                    "NÃO foram lançados como dedução.")
            return dict(vazio), aviso

        # As combinações plausíveis, da mais comum para a menos.
        # Ordem importa: a primeira que fecha é a que vale.
        candidatas = [
            ('IRRF e CSLL', {'irrf': irrf, 'csll': csll}),
            ('IRRF, CSLL, PIS e COFINS',
             {'irrf': irrf, 'csll': csll, 'pis': pis, 'cofins': cofins}),
            ('IRRF, CSLL e INSS',
             {'irrf': irrf, 'csll': csll, 'inss': inss}),
            ('ISS retido na fonte', {'iss': iss}),
            ('IRRF, CSLL e ISS',
             {'irrf': irrf, 'csll': csll, 'iss': iss}),
            ('todas as retenções informadas',
             {'irrf': irrf, 'csll': csll, 'pis': pis, 'cofins': cofins,
              'inss': inss}),
            ('todas, mais o ISS',
             {'irrf': irrf, 'csll': csll, 'pis': pis, 'cofins': cofins,
              'inss': inss, 'iss': iss}),
        ]
        for rotulo, combo in candidatas:
            if abs(round(sum(combo.values()), 2) - diferenca) < 0.02:
                return dict(vazio, **combo), None

        # Nenhuma fecha. NÃO inventamos: devolvemos zero e o aviso,
        # como no composto de 4,65%. Errar dizendo "não confere" manda
        # alguém olhar; errar somando deixa o número errado passar.
        return dict(vazio), _(
            "As retenções informadas não explicam a diferença entre "
            "bruto (%(b).2f) e líquido (%(l).2f), que é %(d).2f. "
            "Nada foi lançado como dedução — confira a nota.") % {
                'b': bruto, 'l': liquido, 'd': diferenca}

    def _gz_retencao_pcc(self):
        """Resolve a dupla contagem de PIS e COFINS.

        O DEFEITO (09/09/2026, em produção)
        ===================================
        Muitas prefeituras gravam no campo "CSLL" da NFS-e o valor
        COMPOSTO da CSRF — 4,65%, que é CSLL 1% + PIS 0,65% +
        COFINS 3% juntos (Lei 10.833/2003, art. 30). Algumas gravam
        ALÉM disso o PIS e a COFINS separados, nos campos próprios.

        A rotina somava os quatro campos. Quando o composto vinha
        junto das parcelas, PIS e COFINS eram descontados DUAS vezes.

        Na nota 14 da FERRI: retinha R$ 481,54 onde o correto é
        R$ 269,78 — R$ 211,76 a menos no bolso do prestador.

        POR QUE NINGUÉM PEGAVA
        ======================
        O número saía plausível. Ninguém confere 8,3% contra 4,65% de
        cabeça, e a fatura fechava certo — só o líquido do prestador
        é que vinha menor. É o defeito que a auditoria chama de pior:
        o que não dá erro.

        COMO DISTINGUIMOS
        =================
        Pela MATEMÁTICA, não pelo rótulo. O campo se chama "CSLL" nos
        dois casos; o que muda é a proporção:

            csll ≈ 4,65% da base  ->  é o COMPOSTO, engloba PIS/COFINS
            csll ≈ 1,00% da base  ->  é a CSLL isolada, some normal

        Levantamento das 147 notas com retenção: 8 tinham o composto
        E as parcelas (o defeito), 22 tinham CSLL isolada (corretas).

        A TOLERÂNCIA É ESTREITA DE PROPÓSITO
        ====================================
        0,03 ponto percentual. Fora das duas faixas, NÃO adivinhamos:
        somamos como está e registramos no chatter para alguém olhar.
        Duas notas da base caem aí — uma com CSLL de 0,01% e outra de
        0,13%, ambas com erro do emitente. Chutar a interpretação
        delas seria trocar um erro conhecido por um invisível.

        :returns: (csll, pis, cofins, é_composto)
        """
        self.ensure_one()
        csll = self.retencao_csll or 0.0
        pis = self.retencao_pis or 0.0
        cofins = self.retencao_cofins or 0.0
        base = self.valor_total or 0.0
        if not csll or not base:
            return csll, pis, cofins, False

        proporcao = csll / base * 100
        composto = abs(proporcao - 4.65) <= 0.03
        if composto and (pis or cofins):
            # O composto JÁ contém as duas. Zeramos as parcelas em vez
            # de subtrair do composto: o valor de 4,65% é o que a
            # prefeitura calculou e é ele que a guia recolhe.
            return csll, 0.0, 0.0, True
        return csll, pis, cofins, composto

    @api.depends('retencao_irrf', 'retencao_csll', 'retencao_pis',
                 'retencao_cofins', 'retencao_inss')
    def _compute_tem_retencao(self):
        for nota in self:
            nota.tem_retencao = bool(
                nota.retencao_irrf or nota.retencao_csll or nota.retencao_pis
                or nota.retencao_cofins or nota.retencao_inss)

    chave = fields.Char(string='Chave de acesso', required=True, index=True,
                        readonly=True)
    numero = fields.Char(string='Número', readonly=True)
    serie = fields.Char(string='Série', readonly=True)
    data_emissao = fields.Date(string='Emissão', readonly=True)
    valor_total = fields.Monetary(string='Valor', readonly=True,
                                  currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', readonly=True,
                                  default=lambda s: s.env.company.currency_id)

    # ---- emitente ----
    # `index=True` (08/09/2026): desde o revínculo automático, este
    # campo é buscado a cada cadastro ou alteração de CNPJ de
    # fornecedor. Sem índice é varredura completa da tabela de
    # notas — que só cresce — a cada save de parceiro.
    emitente_cnpj = fields.Char(string='CNPJ do emitente',
                                readonly=True, index=True)

    # O CNPJ de QUEM RECEBEU a nota — guardado para poder ser conferido
    # contra a empresa no momento do lançamento. Ver
    # `_gz_conferir_destinatario`: sem este campo, a única defesa contra
    # lançar nota de uma empresa em outra era a atenção do operador, e
    # numa base com cinco CNPJs isso falha por estatística.
    destinatario_cnpj = fields.Char(
        string='CNPJ do destinatário', readonly=True,
        help='Para quem a nota foi emitida. Precisa bater com o CNPJ '
             'da empresa onde ela for lançada.')
    emitente_nome = fields.Char(string='Emitente', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Parceiro',
                                 compute='_compute_partner_id', store=True)

    # ---- controle ----
    company_id = fields.Many2one('res.company', string='Empresa',
                                 required=True, readonly=True,
                                 default=lambda s: s.env.company)
    versao = fields.Integer(string='Versão Focus', readonly=True, index=True,
                            help='Cursor de sincronização da Focus. Cresce a '
                                 'cada alteração da nota.')
    situacao = fields.Char(string='Situação na Receita', readonly=True)
    cancelada_apos_lancamento = fields.Boolean(
        string='Cancelada após lançamento',
        compute='_compute_cancelada_apos_lancamento', store=True,
        help='A nota foi lançada e o emitente a cancelou depois. A fatura '
             'no Odoo continua existindo e o pagamento pode estar '
             'programado — mas o documento fiscal não existe mais.')

    situacao_tipo = fields.Selection([
        ('autorizada', 'Autorizada'),
        ('cancelada', 'Cancelada'),
        ('denegada', 'Denegada'),
        ('inutilizada', 'Inutilizada'),
        ('outra', 'Outra'),
    ], string='Situação', compute='_compute_situacao_tipo', store=True,
        help='Normalização do texto que a Receita devolve, para permitir '
             'filtro e decoração na lista. O texto original fica em '
             '"Situação na Receita".')
    aproveitavel = fields.Boolean(
        string='Pode ser lançada', compute='_compute_situacao_tipo',
        store=True,
        help='Falso para nota cancelada, denegada ou inutilizada. Lançar '
             'uma dessas cria conta a pagar de documento que não existe '
             'mais — e o erro não aparece até a conciliação bancária não '
             'fechar.')
    manifestacao = fields.Selection([
        ('pendente', 'Sem manifestação'),
        ('ciencia', 'Ciência da operação'),
        ('confirmacao', 'Confirmação da operação'),
        ('desconhecimento', 'Desconhecimento'),
        ('nao_realizada', 'Operação não realizada'),
    ], string='Manifestação', default='pendente', readonly=True)
    manifestado_em = fields.Datetime(string='Manifestado em', readonly=True)

    # ---- prazo legal ----
    # A manifestação do destinatário tem prazo de 90 dias contados da
    # autorização da NF-e. Deixar vencer expõe a empresa a glosa de crédito
    # e autuação — por isso o prazo é coluna de primeira classe, não
    # detalhe escondido no formulário.
    prazo_dias = fields.Integer(
        string='Dias restantes', compute='_compute_prazo', store=True,
        help='Dias até o fim do prazo de 90 dias para manifestação, '
             'contados da emissão da nota.')
    prazo_situacao = fields.Selection([
        ('manifestada', 'Manifestada'),
        ('em_dia', 'Em dia'),
        ('atencao', 'Atenção'),
        ('urgente', 'Urgente'),
        ('vencido', 'Prazo vencido'),
    ], string='Prazo', compute='_compute_prazo', store=True)

    move_id = fields.Many2one('account.move', string='Fatura', readonly=True,
                              ondelete='set null')

    # ── POR QUE `estado_lancamento` FICAVA DESATUALIZADO ─────────────
    #
    # `ondelete='set null'` é uma restrição do POSTGRES: ao excluir a
    # fatura, o banco zera a coluna direto, por SQL. O ORM não participa
    # — e o `@api.depends('move_id')` nunca dispara.
    #
    # Resultado: `move_id` vazio e `estado_lancamento` ainda 'lancada'.
    # A nota fica num limbo, marcada como lançada sem fatura nenhuma, e
    # a trava do `action_lancar` impede refazer.
    #
    # Tornar o campo computado NÃO resolveu, e a primeira correção parou
    # aí. O compute está certo; o gatilho é que não existe.
    #
    # `unlink` no `account.move` é o gatilho que faltava: recalcula as
    # notas afetadas ANTES de a fatura sumir, quando o vínculo ainda
    # pode ser lido.
    #
    # COMPUTADO A PARTIR DO `move_id`, e não gravado uma vez.
    #
    # **O defeito que isto corrige.** O campo era armazenado e escrito
    # no momento do lançamento. Quando alguém voltava a fatura a
    # provisório e a EXCLUÍA, o `ondelete='set null'` limpava o
    # `move_id` corretamente — mas o estado continuava 'lancada'.
    #
    # A nota ficava num limbo: sem fatura, marcada como lançada, e a
    # trava do `action_lancar` impedia refazer. O operador via "Lançada"
    # numa nota que não existia em lugar nenhum da contabilidade.
    #
    # `store=True` para poder filtrar e agrupar na lista; o `compute`
    # com `depends` no `move_id` é o que mantém em dia. A ÚNICA parte
    # que continua sendo decisão humana é 'ignorada', preservada pelo
    # campo `gz_ignorada` — sem ele, marcar como ignorada seria desfeito
    # no próximo recompute.
    gz_ignorada = fields.Boolean(
        string='Ignorada', readonly=True, copy=False,
        help='Marcada manualmente como não aproveitável. Diferente de '
             'apenas não lançada.')

    estado_lancamento = fields.Selection([
        ('pendente', 'A lançar'),
        ('lancada', 'Lançada'),
        ('ignorada', 'Ignorada'),
    ], string='Lançamento', compute='_compute_estado_lancamento',
        store=True, readonly=True)

    @api.depends('move_id', 'gz_ignorada')
    def _compute_estado_lancamento(self):
        for rec in self:
            if rec.gz_ignorada:
                rec.estado_lancamento = 'ignorada'
            elif rec.move_id:
                rec.estado_lancamento = 'lancada'
            else:
                rec.estado_lancamento = 'pendente' 
    observacao = fields.Text(string='Observação')

    # ── TRIAGEM NA LISTA ────────────────────────────────────────────
    #
    # A inteligência de triagem existia só no gateway MCP: eu conseguia
    # separar rotina de exceção, o operador na tela não. Com 177 notas
    # idênticas em "A lançar", a pergunta dele — *por onde começo?* —
    # não tinha resposta.
    #
    # Campo COMPUTADO e não armazenado: a avaliação depende do histórico
    # do fornecedor e do estado da nota, que mudam. Armazenar exigiria
    # invalidar a cada ciência, cada lançamento, cada nota nova do mesmo
    # emitente — e um valor desatualizado aqui é pior que nenhum, porque
    # sugere confiança que não existe.
    #
    # O custo é não poder ordenar nem filtrar por ele no banco. Aceito:
    # a triagem serve para LER a lista, não para consultá-la.
    gz_triagem = fields.Char(
        string='Sugestão', compute='_compute_gz_triagem',
        help='Rotina significa: fornecedor conhecido, valor dentro do '
             'padrão, nada impede lançar. Revisar significa que algo '
             'foge do habitual — o motivo vem junto.')

    gz_triagem_e_rotina = fields.Boolean(
        compute='_compute_gz_triagem',
        help='Para a decoração da linha na lista.')

    @api.depends('estado_lancamento', 'manifestacao', 'valor_total',
                 'partner_id', 'aproveitavel', 'move_id')
    def _compute_gz_triagem(self):
        """Chama a mesma avaliação que a ferramenta MCP usa.

        Reaproveitar em vez de reescrever: se o critério de rotina mudar
        (o teto de valor, os sinais de anomalia), tela e gateway mudam
        juntos. Duas implementações divergiriam no primeiro ajuste.
        """
        Tool = self.env['ai.tool']
        avaliar = getattr(Tool, '_gz_avaliar_nota', None)
        teto = 5000.0
        try:
            from .gz_triagem import TETO_ROTINA
            teto = TETO_ROTINA
        except ImportError:  # pragma: no cover
            pass

        for rec in self:
            if rec.move_id:
                rec.gz_triagem = _('Lançada')
                rec.gz_triagem_e_rotina = True
                continue
            if rec.estado_lancamento == 'ignorada':
                rec.gz_triagem = _('Ignorada')
                rec.gz_triagem_e_rotina = True
                continue
            if not avaliar:  # pragma: no cover
                rec.gz_triagem = ''
                rec.gz_triagem_e_rotina = False
                continue
            try:
                razoes, impeditivos = avaliar(rec, teto)
            except Exception:
                # Triagem é apoio: se falhar, a lista continua usável.
                _logger.debug('Triagem falhou na nota %s', rec.id,
                              exc_info=True)
                rec.gz_triagem = ''
                rec.gz_triagem_e_rotina = False
                continue
            if impeditivos:
                rec.gz_triagem = _('Revisar: %s') % impeditivos[0]
                rec.gz_triagem_e_rotina = False
            else:
                rec.gz_triagem = (
                    _('Rotina: %s') % razoes[0] if razoes else _('Rotina'))
                rec.gz_triagem_e_rotina = True

    nfe_completa = fields.Boolean(
        string='XML completo disponível', readonly=True,
        help='A Receita só libera o XML integral depois da ciência. Antes '
             'disso existe apenas o resumo.')
    gz_xml_tentativas = fields.Integer(
        string='Tentativas de XML', default=0, readonly=True,
        help='Quantas vezes o cron tentou baixar o XML e falhou. Aos '
             'cinco, para de tentar. Zere para recolocar na fila.')
    xml_id = fields.Many2one('ir.attachment', string='XML', readonly=True,
                             ondelete='set null')
    danfe_id = fields.Many2one('ir.attachment', string='DANFE', readonly=True,
                               ondelete='set null')

    dados_json = fields.Text(string='Retorno da Focus (bruto)',
                             readonly=True,
                             help='Resumo bruto devolvido pela API, guardado '
                                  'para diagnóstico.')

    # ==================================================================
    # Cronograma de vencimentos, ANTES de importar
    #
    # O XML já traz as duplicatas desde a ciência, mas até aqui só o
    # valor total aparecia na tela. Quem conferia o extrato comparava
    # pagamento contra o TOTAL da nota — e nota parcelada nunca bate
    # assim. Uma NF-e de R$ 1.555,94 em três parcelas de R$ 518,64 e
    # R$ 518,65 parecia não ter pagamento nenhum, quando na verdade
    # tinha um por mês.
    #
    # O dado estava a um parse de distância e ninguém o via.
    # ==================================================================
    gz_parcelas_qtd = fields.Integer(
        string='Parcelas', compute='_compute_gz_parcelas', store=True,
        help='Quantas duplicatas o XML declara. Zero significa à vista '
             'ou sem cobrança declarada.')
    gz_parcelado = fields.Boolean(
        string='Parcelada', compute='_compute_gz_parcelas', store=True,
        help='Mais de uma duplicata. Serve de filtro: parcelada exige '
             'conferir o extrato contra a PARCELA, não contra o total.')
    # Selection para a LISTA: checkbox em lista parece algo a marcar, e
    # o operador não sabia o que significava. "Sim" em badge diz de
    # cara que o extrato vai casar com a parcela, não com o total.
    gz_parcelado_badge = fields.Selection(
        [('sim', 'Sim'), ('nao', 'Não')], string='Parcelada',
        compute='_compute_gz_parcelado_badge', store=True)

    @api.depends('gz_parcelado')
    def _compute_gz_parcelado_badge(self):
        for nota in self:
            nota.gz_parcelado_badge = 'sim' if nota.gz_parcelado else 'nao'
    gz_primeiro_vencimento = fields.Date(
        string='1º vencimento', compute='_compute_gz_parcelas', store=True)
    gz_ultimo_vencimento = fields.Date(
        string='Último vencimento', compute='_compute_gz_parcelas',
        store=True)
    gz_parcelas_html = fields.Html(
        string='Cronograma', compute='_compute_gz_parcelas_html',
        sanitize=False,
        help='As duplicatas do XML, sem precisar importar a nota.')

    @api.depends('xml_id', 'nfe_completa')
    def _compute_gz_parcelas(self):
        for nota in self:
            duplicatas = nota._gz_duplicatas()
            vencimentos = sorted(
                d['vencimento'] for d in duplicatas if d.get('vencimento'))
            nota.gz_parcelas_qtd = len(duplicatas)
            nota.gz_parcelado = len(duplicatas) > 1
            nota.gz_primeiro_vencimento = vencimentos[0] if vencimentos else False
            nota.gz_ultimo_vencimento = vencimentos[-1] if vencimentos else False
            # Grava as parcelas como registros. O resumo acima serve
            # para a ficha; os registros servem para PROCURAR — é o que
            # faz um boleto de R$ 518,64 achar a nota de R$ 1.555,94.
            nota._gz_gravar_parcelas(duplicatas)

    def _gz_vincular_parcelas(self, move):
        """Liga cada parcela ao título que a fatura gerou.

        A fatura com condição de pagamento em N parcelas cria N linhas
        de contas a pagar, uma por vencimento. Casar parcela e título
        pelo VENCIMENTO — e, empatando, pelo valor — é o que permite
        ir da linha do extrato à parcela, e da parcela ao título que
        ela quita.

        Sem este vínculo a busca por parcela acha a nota mas não sabe
        contra o que conciliar.
        """
        self.ensure_one()
        if not move:
            return
        parcelas = self.env['gz.nfe.parcela'].sudo().search(
            [('nfe_id', '=', self.id), ('move_line_id', '=', False)])
        if not parcelas:
            return
        titulos = move.line_ids.filtered(
            lambda l: l.account_id.account_type in (
                'liability_payable', 'asset_receivable'))
        usados = set()
        for p in parcelas:
            # mesmo vencimento primeiro; senão, mesmo valor; senão, o
            # próximo livre em ordem de vencimento
            cand = titulos.filtered(
                lambda l: l.id not in usados
                and l.date_maturity == p.vencimento)
            if not cand:
                cand = titulos.filtered(
                    lambda l: l.id not in usados
                    and abs(abs(l.balance) - p.valor) < 0.01)
            if not cand:
                cand = titulos.filtered(lambda l: l.id not in usados)
            if cand:
                escolhido = cand.sorted('date_maturity')[0]
                p.move_line_id = escolhido.id
                usados.add(escolhido.id)

    def _gz_gravar_parcelas(self, duplicatas):
        """Sincroniza gz.nfe.parcela com o que o XML diz.

        Apaga e recria em vez de casar uma a uma: as duplicatas de uma
        nota não mudam depois de autorizada, e o XML é a fonte. Se a
        nota já foi lançada, o vínculo `move_line_id` das parcelas
        antigas seria perdido — por isso, nesse caso, só preenche o
        que falta e não recria.
        """
        self.ensure_one()
        # `isinstance(id, int)` e não `models.NewId`: o Odoo 19 moveu
        # NewId de odoo.models, e a referência levanta AttributeError.
        # Isso já estava documentado em gz_clinica/consulta_agenda.py e
        # em gz_fechamento — e eu reintroduzi o erro assim mesmo, o que
        # derrubou a gravação das 203 notas na migração.
        #
        # `and not isinstance(bool)` porque False É instância de int em
        # Python; sem isso, registro sem id passaria no teste.
        if not (isinstance(self.id, int) and not isinstance(self.id, bool)):
            return
        Parcela = self.env['gz.nfe.parcela'].sudo()
        existentes = Parcela.search([('nfe_id', '=', self.id)])
        if existentes and any(existentes.mapped('move_line_id')):
            return  # nota lançada: preserva os vínculos
        existentes.unlink()
        if not duplicatas:
            return
        Parcela.create([{
            'nfe_id': self.id,
            'numero': d.get('numero') or '',
            'vencimento': d.get('vencimento') or False,
            'valor': float(d.get('valor') or 0.0),
        } for d in duplicatas])

    def _gz_duplicatas(self):
        """As duplicatas do XML, ou lista vazia.

        Falha de leitura NÃO propaga: a tela precisa abrir mesmo com XML
        truncado ou de layout inesperado. O cronograma ausente é um
        incômodo; a ficha que não abre impede de trabalhar.
        """
        self.ensure_one()
        if not self.xml_id or self.tipo_documento != 'nfe':
            return []
        # Salvaguarda além do tipo: houve nota marcada como 'nfe' cujo
        # XML era de serviço, e o parser levantava NFeParseError 68
        # vezes na migração. O conteúdo manda mais que o rótulo.
        try:
            cabeca = (self.xml_id.sudo().raw or b'')[:4000]
            if b'infNFe' not in cabeca:
                return []
        except Exception:  # noqa: BLE001
            return []
        try:
            bruto = self.xml_id.sudo().raw
            if not bruto:
                return []
            from .nfe_parser import parse_nfe
            dados = parse_nfe(bruto.decode('utf-8', errors='replace'))
            return dados.get('duplicatas') or []
        except Exception:  # noqa: BLE001
            _logger.warning(
                'Notas recebidas: duplicatas da nota %s não puderam ser '
                'lidas do XML.', self.id, exc_info=True)
            return []

    @api.depends('xml_id', 'nfe_completa')
    def _compute_gz_parcelas_html(self):
        for nota in self:
            duplicatas = nota._gz_duplicatas()
            if not duplicatas:
                if nota.tipo_documento != 'nfe':
                    nota.gz_parcelas_html = (
                        '<p class="text-muted">NFS-e não traz cronograma '
                        'de duplicatas.</p>')
                elif not nota.nfe_completa:
                    nota.gz_parcelas_html = (
                        '<p class="text-muted">O XML completo só é '
                        'liberado após a ciência. Manifeste para ver as '
                        'parcelas.</p>')
                else:
                    nota.gz_parcelas_html = (
                        '<p class="text-muted">Sem duplicatas declaradas '
                        '— pagamento à vista.</p>')
                continue

            moeda = nota.currency_id
            linhas = []
            total = 0.0
            for dup in duplicatas:
                valor = dup.get('valor') or 0.0
                total += valor
                vencimento = dup.get('vencimento')
                linhas.append(
                    '<tr><td>%s</td><td>%s</td>'
                    '<td class="text-end">%s %.2f</td></tr>' % (
                        dup.get('numero') or '—',
                        vencimento.strftime('%d/%m/%Y') if vencimento else '—',
                        moeda.symbol or 'R$', valor))

            # A soma das duplicatas contra o total da nota. Divergência
            # aqui costuma ser desconto ou acréscimo que o emitente
            # lançou fora do cronograma — e vira diferença na baixa.
            aviso = ''
            if moeda.compare_amounts(total, nota.valor_total or 0.0) != 0:
                aviso = (
                    '<p class="text-warning mb-0"><b>Atenção:</b> as '
                    'parcelas somam %s %.2f e a nota é de %s %.2f.</p>' % (
                        moeda.symbol or 'R$', total,
                        moeda.symbol or 'R$', nota.valor_total or 0.0))

            nota.gz_parcelas_html = (
                '<table class="table table-sm">'
                '<thead><tr><th>Parcela</th><th>Vencimento</th>'
                '<th class="text-end">Valor</th></tr></thead>'
                '<tbody>%s</tbody></table>%s' % (''.join(linhas), aviso))

    dados_html = fields.Html(
        string='Retorno da Focus', compute='_compute_dados_html',
        sanitize=False,
        help='O mesmo retorno, em tabela legível.')

    @api.depends('dados_json')
    def _compute_dados_html(self):
        """Transforma o JSON cru numa tabela.

        **Por que isto existe.** O campo `dados_json` mostrava o JSON
        indentado num Text: chaves em inglês misturado com português,
        aspas, vírgulas e valores nulos, tudo em fonte monoespaçada. O
        operador vê aquilo e conclui, com razão, que a tela está
        inacabada.

        O dado é o mesmo — o que muda é ele ser legível sem que alguém
        precise saber ler JSON. Campos técnicos (digest_value, tipo_nfe)
        ficam por último, e os vazios não aparecem: linha com "—" ocupa
        espaço e não informa nada.

        O JSON cru continua no campo ao lado, que é o que serve para
        diagnóstico quando um campo não foi lido.
        """
        # Rótulos em português para o que a API devolve. O que não
        # estiver aqui aparece com o nome técnico — melhor mostrar do
        # que esconder um campo novo que a Focus passe a mandar.
        ROTULOS = {
            'nome_emitente': 'Emitente',
            'documento_emitente': 'CNPJ do emitente',
            'nome_prestador': 'Prestador',
            'cnpj_prestador': 'CNPJ do prestador',
            'razao_social_emitente': 'Emitente',
            'chave_nfe': 'Chave de acesso',
            'chave_nfse': 'Chave da NFS-e',
            'numero': 'Número',
            'serie': 'Série',
            'valor_total': 'Valor total',
            'valor_servico': 'Valor do serviço',
            'data_emissao': 'Emissão',
            'data_competencia': 'Competência',
            'situacao': 'Situação',
            'cnpj_destinatario': 'CNPJ do destinatário',
            'cpf_destinatario': 'CPF do destinatário',
            'cnpj_tomador': 'CNPJ do tomador',
            'nome_tomador': 'Tomador',
            'descricao_servico': 'Serviço prestado',
            'codigo_tributacao_nacional_iss': 'Código do serviço',
            'valor_iss': 'ISS',
            'valor_irrf': 'IRRF retido',
            'valor_csll': 'CSLL retida',
            'valor_pis': 'PIS retido',
            'valor_cofins': 'COFINS retida',
            'versao': 'Versão (cursor da Focus)',
            'nfe_completa': 'XML completo disponível',
            'tipo_nfe': 'Tipo',
            'digest_value': 'Digest',
            'protocolo': 'Protocolo',
        }
        # Aparecem no fim: interessam a quem depura, não a quem lança.
        TECNICOS = {'digest_value', 'tipo_nfe', 'versao', 'protocolo',
                    'nfe_completa'}

        for rec in self:
            if not rec.dados_json:
                rec.dados_html = False
                continue
            try:
                dados = json.loads(rec.dados_json)
            except (ValueError, TypeError):
                # JSON inválido: mostra o texto cru em vez de sumir com
                # ele. Diagnóstico feio é melhor que diagnóstico ausente.
                rec.dados_html = Markup('<pre>%s</pre>') % rec.dados_json
                continue
            if not isinstance(dados, dict):
                rec.dados_html = Markup('<pre>%s</pre>') % rec.dados_json
                continue

            principais, tecnicos = [], []
            for chave, valor in dados.items():
                # Vazio não vira linha: "—" ocupa espaço e não informa.
                if valor in (None, '', [], {}):
                    continue
                if isinstance(valor, (dict, list)):
                    valor = json.dumps(valor, ensure_ascii=False)
                rotulo = ROTULOS.get(chave, chave.replace('_', ' '))
                destino = tecnicos if chave in TECNICOS else principais
                destino.append((rotulo, str(valor)))

            linhas = Markup('').join(
                Markup(
                    '<tr>'
                    '<td style="padding:4px 12px 4px 0;color:#6b7280;'
                    'white-space:nowrap;vertical-align:top;">%s</td>'
                    '<td style="padding:4px 0;">%s</td>'
                    '</tr>'
                ) % (rotulo, valor)
                for rotulo, valor in principais + tecnicos)

            rec.dados_html = Markup(
                '<table style="width:100%%;border-collapse:collapse;'
                'font-size:13px;">%s</table>') % linhas


    def init(self):
        super().init()
        # Sustenta o _compute_partner_id. CREATE INDEX IF NOT EXISTS é
        # idempotente, então conviver com o índice equivalente do
        # gz_emissao_rapida não custa nada — e este módulo não depende
        # daquele, então não pode contar com ele.
        self.env.cr.execute("""
            CREATE INDEX IF NOT EXISTS res_partner_gz_vat_digits_idx
            ON res_partner (regexp_replace(vat, '\\D', '', 'g'))
            WHERE vat IS NOT NULL
        """)

    # UNICIDADE NO BANCO, não só em Python — 06/09/2026.
    #
    # O @api.constrains abaixo faz search_count e recusa. Mas com
    # workers=2 no VPS, dois crons sincronizando a mesma empresa podem
    # ambos ver zero e criar a mesma chave — o constrains de cada um
    # roda na própria transação, sem enxergar a outra. Só um índice
    # único no PostgreSQL fecha essa janela. O constrains fica para dar
    # mensagem legível quando o operador tenta cadastrar à mão.
    _chave_unica_por_empresa = models.Constraint(
        'unique(chave, company_id)',
        'Já existe uma nota com esta chave nesta empresa.',
    )

    @api.constrains('chave', 'company_id')
    def _unique_chave(self):
        for rec in self:
            if not rec.chave:
                continue
            existe = self.search_count([
                ('chave', '=', rec.chave),
                ('company_id', '=', rec.company_id.id),
                ('id', '!=', rec.id),
            ])
            if existe:
                raise UserError(_(
                    'Já existe um registro para a chave %s nesta empresa.'
                ) % rec.chave)

    @api.depends('situacao_tipo', 'move_id', 'move_id.state')
    def _compute_cancelada_apos_lancamento(self):
        """O caso mais caro deste modelo.

        A nota foi sincronizada, manifestada, lançada — e depois o
        emitente a cancelou. No Odoo a fatura continua lá, com o
        vencimento programado; na Receita o documento não existe mais.

        Ninguém percebe: o cancelamento acontece do lado do fornecedor, a
        sincronização atualiza a situação em silêncio, e a fatura segue
        para pagamento. O dinheiro sai contra documento inexistente, e o
        crédito fiscal aproveitado é glosável.

        Por isso é campo armazenado e não só um aviso na tela: entra no
        checklist de fechamento e na detecção de anomalia.
        """
        for rec in self:
            rec.cancelada_apos_lancamento = bool(
                not rec.aproveitavel
                and rec.move_id
                and rec.move_id.state != 'cancel')

    @api.depends('situacao')
    def _compute_situacao_tipo(self):
        """Normaliza o texto da Receita e decide se a nota é aproveitável.

        A Focus devolve texto livre em ``situacao`` ("autorizada",
        "cancelada", às vezes com variação de caixa ou acento). Comparar
        string na view e no domínio de filtro seria frágil; um campo
        normalizado permite decoração, filtro e guarda de método.

        **Aproveitável** significa: existe como documento fiscal válido e
        pode virar fatura. Cancelada, denegada e inutilizada não podem —
        lançar uma delas cria obrigação a pagar de documento que não
        existe, e o erro só aparece quando a conciliação bancária não
        fecha.
        """
        for rec in self:
            texto = _sem_acento(rec.situacao or '').strip().lower()
            if 'cancel' in texto:
                tipo = 'cancelada'
            elif 'deneg' in texto:
                tipo = 'denegada'
            elif 'inutil' in texto:
                tipo = 'inutilizada'
            elif 'autoriz' in texto:
                tipo = 'autorizada'
            else:
                tipo = 'outra'
            rec.situacao_tipo = tipo
            # 'outra' fica aproveitável: situação desconhecida pode ser
            # texto novo da Focus, e bloquear o lançamento por não
            # reconhecer uma palavra travaria a operação sem motivo.
            rec.aproveitavel = tipo in ('autorizada', 'outra')

    @api.depends('data_emissao', 'manifestacao', 'tipo_documento')
    def _compute_prazo(self):
        """Dias restantes para manifestar, e a faixa correspondente.

        O prazo legal é de 90 dias a contar da autorização. Usamos a data
        de emissão como aproximação: a diferença entre as duas é de horas,
        e o resumo da Focus nem sempre traz a data de autorização.

        A manifestação de ciência NÃO encerra a obrigação — é preciso uma
        manifestação conclusiva (confirmação, desconhecimento ou operação
        não realizada). Por isso 'ciencia' continua contando prazo.
        """
        hoje = fields.Date.context_today(self)
        conclusivas = ('confirmacao', 'desconhecimento', 'nao_realizada')
        for rec in self:
            # Serviço não tem prazo de manifestação: o instituto é do
            # modelo 55. Marcar como 'manifestada' evita que a NFS-e
            # apareça em "prazo vencido" e polua a triagem com uma
            # cobrança que não existe.
            if rec.tipo_documento == 'nfse':
                rec.prazo_dias = 0
                rec.prazo_situacao = 'manifestada'
                continue
            if rec.manifestacao in conclusivas:
                rec.prazo_dias = 0
                rec.prazo_situacao = 'manifestada'
                continue
            if not rec.data_emissao:
                rec.prazo_dias = 0
                rec.prazo_situacao = 'em_dia'
                continue
            restantes = 90 - (hoje - rec.data_emissao).days
            rec.prazo_dias = restantes
            if restantes < 0:
                rec.prazo_situacao = 'vencido'
            elif restantes <= 10:
                rec.prazo_situacao = 'urgente'
            elif restantes <= 30:
                rec.prazo_situacao = 'atencao'
            else:
                rec.prazo_situacao = 'em_dia'

    @api.depends('emitente_cnpj')
    def _compute_partner_id(self):
        """Casa o CNPJ do emitente com um parceiro cadastrado.

        A comparação acontece no banco, com regexp_replace e índice
        funcional. A versão anterior carregava até 5.000 parceiros e
        comparava um a um **por nota** — numa sincronização de 93 notas,
        eram 465 mil comparações em Python, e qualquer parceiro além do
        limite simplesmente não era encontrado.

        É o mesmo defeito que existia na busca do balcão
        (``gz_emissao_rapida``) e o mesmo remédio que o ``gz_clinica`` já
        usava no totem de auto check-in.
        """
        cnpjs = [rec.emitente_cnpj for rec in self if rec.emitente_cnpj]
        mapa = {}
        if cnpjs:
            self.env.cr.execute(
                """
                SELECT regexp_replace(vat, '\\D', '', 'g') AS doc,
                       MIN(id) AS pid
                  FROM res_partner
                 WHERE vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = ANY(%s)
                 GROUP BY 1
                """,
                (list(set(cnpjs)),),
            )
            mapa = dict(self.env.cr.fetchall())

        for rec in self:
            rec.partner_id = mapa.get(rec.emitente_cnpj, False)

    @api.depends('numero', 'serie', 'emitente_nome', 'tipo_documento')
    def _compute_display_name(self):
        for rec in self:
            if rec.tipo_documento == 'nfse':
                # Serviço não tem série no sentido da NF-e, e o número é
                # o da nota municipal. "NFS-e 115 — STICK" diz mais que
                # "NF-e ?/? — STICK", que era o que aparecia.
                rec.display_name = 'NFS-e %s — %s' % (
                    rec.numero or '?', rec.emitente_nome or '?')
            else:
                rec.display_name = 'NF-e %s/%s — %s' % (
                    rec.numero or '?', rec.serie or '?',
                    rec.emitente_nome or '?')

    def action_atualizar_dados(self):
        """Rebusca o detalhe da nota na Focus.

        Serve para as notas que entraram só com o resumo — número, serviço
        e impostos em branco. Acontecia quando a consulta ao detalhe
        falhava em silêncio; o defeito foi corrigido, mas as notas já
        gravadas continuam incompletas até alguém pedir de novo.

        Também é útil quando a Focus disponibiliza o detalhe depois: a
        listagem às vezes chega antes do processamento completo.
        """
        atualizadas, falhas = 0, []
        for rec in self:
            if rec.tipo_documento != 'nfse':
                falhas.append(_('%s: só vale para notas de serviço.')
                              % rec.display_name)
                continue
            cliente = rec.company_id._get_fiscal_api_client()
            try:
                detalhe = cliente.consultar_nfse_recebida(rec.chave) or {}
            except Exception as exc:  # noqa: BLE001
                falhas.append('%s: %s' % (rec.display_name, str(exc)[:80]))
                continue
            if detalhe.get('status') == 'nao_encontrado':
                falhas.append(_('%s: a Focus não encontrou esta nota.')
                              % rec.display_name)
                continue
            resumo = {
                'chave_nfse': rec.chave,
                'valor_total': rec.valor_total,
                'data_emissao': str(rec.data_emissao or ''),
                'situacao': rec.situacao,
                'versao': rec.versao,
                'nome_prestador': rec.emitente_nome,
                'documento_prestador': rec.emitente_cnpj,
            }
            vals = rec._vals_nfse(resumo, detalhe, rec.company_id)
            # A chave não muda, e reescrevê-la dispararia o índice à toa.
            vals.pop('chave', None)
            vals.pop('company_id', None)
            rec.sudo().write(vals)
            atualizadas += 1

        mensagem = _('%s nota(s) atualizada(s).') % atualizadas
        if falhas:
            mensagem += '\n\n' + '\n'.join(falhas[:5])
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Dados da nota'),
                'message': mensagem,
                'type': 'warning' if falhas else 'success',
                'sticky': bool(falhas),
            },
        }

    # ==================================================================
    # Sincronização
    # ==================================================================
    # Tamanho da página da API de recebidas. Página cheia significa que
    # provavelmente há mais; página incompleta, que acabou.
    _GZ_PAGINA_FOCUS = 100

    @api.model
    def gz_sincronizar_empresas(self, companies=None, paginas=5):
        """Sincroniza TODAS as empresas ativas no seletor, não só uma.

        **O defeito que isto corrige.** `sincronizar()` usa
        `self.env.company` — a empresa ATIVA, uma só. Com as cinco
        marcadas no seletor, o botão da tela trazia as notas de uma
        delas e não dizia qual. O operador via "sincronizado" e concluía
        que as cinco tinham sido; as outras quatro seguiam desatualizadas
        até alguém trocar de empresa e repetir.

        Numa base com cinco CNPJs, nota que não chega é crédito que não
        se aproveita e prazo de manifestação que corre em silêncio.

        Empresa sem token da Focus é PULADA, não derruba o lote: na
        implantação é normal ter algumas ainda sem configurar, e falhar
        na primeira impediria as demais de sincronizar.
        """
        companies = companies or self.env.companies
        resultados, erros = [], []
        for empresa in companies:
            try:
                r = self.sincronizar(company=empresa, paginas=paginas)
                r['empresa'] = empresa.name
                resultados.append(r)
            except Exception as erro:
                _logger.warning(
                    'Sincronização falhou em %s: %s', empresa.name, erro)
                erros.append({'empresa': empresa.name,
                              'erro': str(erro)[:200]})

        criadas = sum(r.get('criadas', 0) for r in resultados)
        atualizadas = sum(r.get('atualizadas', 0) for r in resultados)
        incompletas = [r['empresa'] for r in resultados
                       if r.get('parou_no_teto_de_paginas')]
        return {
            'empresas': len(companies),
            'sincronizadas': len(resultados),
            'criadas': criadas,
            'atualizadas': atualizadas,
            'por_empresa': resultados,
            'erros': erros,
            'incompletas': incompletas,
        }

    def sincronizar(self, company=None, paginas=5):
        """Busca na Focus as notas ainda desconhecidas desta empresa.

        O cursor avança pela maior ``versao`` **dos registros efetivamente
        gravados**, nunca pelo cabeçalho ``X-Max-Version``.

        A distinção não é cosmética — foi o bug que fez a sincronização
        trazer só as 100 notas mais recentes e perder todo o histórico:

        ``X-Max-Version`` e ``X-Total-Count`` descrevem a COLEÇÃO, não a
        página. O código anterior movia o cursor para o ``X-Max-Version``
        logo após a primeira página; a volta seguinte pedia ``versao=<topo
        da coleção>``, recebia lista vazia, e o laço encerrava. Resultado:
        uma página de 100 notas importada, cursor gravado no topo, e tudo
        entre a 101ª e a última perdido para sempre — porque dali em diante
        toda sincronização pedia apenas o que fosse maior que o topo.

        A função irmã ``_sincronizar_nfse`` já fazia certo, usando a
        ``versao`` de cada registro. A assimetria entre as duas é o que
        denuncia o descuido.

        Cada resumo de NF-e traz ``versao`` (ver ``_gravar_resumo``), e o
        campo é indexado no modelo — o dado sempre esteve disponível.
        """
        company = company or self.env.company
        cnpj = digitos(company.vat)
        if not cnpj:
            raise UserError(self.env._(
                'A empresa %s não tem CNPJ cadastrado. Preencha em '
                'Configurações → Empresas antes de sincronizar.'
            ) % company.name)

        cliente = company._get_fiscal_api_client()
        cursor = company.gz_nfe_recebida_versao or 0
        criadas, atualizadas, paginas_lidas = 0, 0, 0
        total_colecao = 0
        topo_da_colecao = 0
        parou_no_teto = False
        ordenacao = None
        pagina_traz_o_topo = None

        while paginas_lidas < paginas:
            lista, total, versao_max = cliente.listar_nfes_recebidas(
                cnpj, versao=cursor or None)
            paginas_lidas += 1
            total_colecao = total or total_colecao
            topo_da_colecao = max(topo_da_colecao, versao_max or 0)
            if not lista:
                break

            maior_lida = cursor
            for resumo in lista:
                novo, existente = self._gravar_resumo(resumo, company)
                criadas += novo
                atualizadas += existente
                maior_lida = max(maior_lida, self._gz_versao_do_resumo(resumo))

            # Ordenação da API — registrada porque decide se a paginação
            # por cursor é sequer possível.
            #
            # O parâmetro ``versao`` filtra por "maior que". Isso só
            # pagina se a listagem vier CRESCENTE: aí cada página termina
            # antes do topo da coleção e a volta seguinte continua dali.
            # Se vier DECRESCENTE, a primeira página já traz o topo, o
            # cursor vai para o fim e não há segunda página possível —
            # nenhum ajuste no laço resolveria, seria preciso outro
            # parâmetro na API.
            #
            # Não dá para inferir isso da documentação, e o retorno da
            # Focus é a única fonte confiável. Por isso a detecção mora
            # aqui e não numa constante.
            if ordenacao is None and len(lista) > 1:
                versoes = [self._gz_versao_do_resumo(r) for r in lista]
                ordenacao = ('crescente' if versoes == sorted(versoes)
                             else 'decrescente' if versoes == sorted(
                                 versoes, reverse=True)
                             else 'indefinida')
                pagina_traz_o_topo = bool(
                    topo_da_colecao and max(versoes) >= topo_da_colecao)
                _logger.info(
                    'GZ NF-e recebidas: listagem em ordem %s. Maior da '
                    'página %s, topo da coleção %s. Paginação por cursor: '
                    '%s.',
                    ordenacao, max(versoes), topo_da_colecao or '?',
                    'INVIÁVEL — a página já traz o topo, e avançar o '
                    'cursor encerra a varredura' if pagina_traz_o_topo
                    else 'viável')

            if maior_lida <= cursor:
                # Nenhum registro da página trouxe versão acima do cursor.
                # Avançar seria arriscar pular o que não foi lido, e não
                # avançar repetiria a mesma página para sempre — então
                # paramos e deixamos o alerta no log.
                _logger.warning(
                    'GZ NF-e recebidas: página sem versão acima do cursor '
                    '%s (empresa %s). Sincronização interrompida para não '
                    'pular registros; verifique o campo "versao" no retorno '
                    'da Focus.', cursor, company.name)
                break
            cursor = maior_lida

            if len(lista) < self._GZ_PAGINA_FOCUS:
                break

        company.sudo().gz_nfe_recebida_versao = cursor
        faltam = max(0, (topo_da_colecao or cursor) - cursor)
        parou_no_teto = bool(faltam) and paginas_lidas >= paginas
        # O X-Total-Count era lido e descartado. Sem ele, "criadas: 100"
        # parecia conclusão tanto quando acabou quanto quando parou no meio,
        # e foi esse silêncio que segurou o bug do cursor por meses.
        _logger.info(
            'GZ NF-e recebidas: %s criadas, %s atualizadas em %s página(s). '
            'Cursor %s de %s na coleção (%s nota(s) no CNPJ). %s',
            criadas, atualizadas, paginas_lidas, cursor,
            topo_da_colecao or '?', total_colecao or '?',
            'HÁ MAIS A BUSCAR — rode de novo.' if faltam
            else 'Coleção percorrida.',
            )

        # NFS-e na mesma passada: quem clica em "Sincronizar" quer as notas
        # de entrada, não um tipo delas. Separar em dois botões faria o
        # operador precisar saber que existem dois documentos diferentes.
        servicos = self._sincronizar_nfse(company, cliente)

        return {
            'criadas': criadas + servicos['criadas'],
            'atualizadas': atualizadas + servicos['atualizadas'],
            'cursor': cursor,
            'paginas': paginas_lidas,
            'total_no_cnpj': total_colecao,
            'topo_da_colecao': topo_da_colecao,
            'ha_mais': bool(faltam),
            'parou_no_teto_de_paginas': parou_no_teto,
            'ordenacao_da_api': ordenacao,
            'paginacao_por_cursor_inviavel': pagina_traz_o_topo,
            'produtos': {'criadas': criadas, 'atualizadas': atualizadas},
            'servicos': servicos,
        }

    @api.model
    def _gz_versao_do_resumo(self, resumo):
        """Versão de um resumo da Focus, tolerante a tipo.

        O campo chega como string em parte das respostas — foi assim com
        ``valor_total`` na NFS-e. ``int()`` cru derrubaria a sincronização
        inteira por causa de um registro.
        """
        try:
            return int(resumo.get('versao') or 0)
        except (TypeError, ValueError):
            return 0

    _GZ_PAGINA_NFSE = 200

    def _sincronizar_nfse(self, company, cliente, paginas=5):
        """Busca as NFS-e Nacional emitidas contra o CNPJ.

        Cursor PRÓPRIO: a ``versao`` da NFS-e é numerada em série separada
        da NF-e, e usar o mesmo campo faria um tipo esconder o outro —
        sincronizar 200 NF-e levaria o cursor para 200 e as NFS-e de
        versão 1 a 199 nunca mais apareceriam.

        Falha em silêncio por desenho: o produto de NFS-e recebidas é
        contratado à parte na Focus, e uma conta sem ele responde 403. Isso
        não pode derrubar a sincronização de NF-e, que é a principal.

        Pagina desde a revisão do cursor. Antes era UMA chamada de 200
        registros, sem laço: o cursor avançava certo, então nada se perdia,
        mas o histórico entrava a 200 por execução do cron — a cada quatro
        horas — sem que nada no log dissesse que faltava.
        """
        cursor = company.gz_nfse_recebida_versao or 0
        criadas = atualizadas = paginas_lidas = 0
        ha_mais = False

        while paginas_lidas < paginas:
            try:
                # O CNPJ vai junto. A `listar_nfes_recebidas` sempre o
                # exigiu; esta apostava que o token bastaria. Numa base
                # com cinco CNPJs, a aposta errada traz nota da empresa
                # errada — e isso só apareceria no balancete.
                lista = cliente.listar_nfse_recebidas(
                    versao_minima=cursor, limite=self._GZ_PAGINA_NFSE,
                    cnpj=digitos(company.vat))
            except Exception as exc:  # noqa: BLE001
                if paginas_lidas:
                    # Já trouxe alguma coisa: falha de rede no meio não
                    # invalida o que entrou, e o cursor gravado abaixo faz
                    # a próxima execução continuar daqui.
                    _logger.warning(
                        'GZ NFS-e: falha na página %s para %s (%s). '
                        'O que já entrou foi mantido.',
                        paginas_lidas + 1, company.name, exc)
                    break
                _logger.info(
                    'GZ NFS-e recebidas: indisponível para %s (%s). '
                    'O produto é contratado à parte na Focus.',
                    company.name, exc)
                return {'criadas': 0, 'atualizadas': 0, 'cursor': cursor,
                        'indisponivel': True}

            paginas_lidas += 1
            if not lista:
                break

            maior_lida = cursor
            for resumo in lista:
                try:
                    novo, existente = self._gravar_nfse(
                        resumo, company, cliente)
                    criadas += novo
                    atualizadas += existente
                    maior_lida = max(
                        maior_lida, self._gz_versao_do_resumo(resumo))
                except Exception as exc:  # noqa: BLE001
                    _logger.warning(
                        'GZ NFS-e: falha ao gravar a chave %s: %s',
                        resumo.get('chave_nfse'), exc)

            if maior_lida <= cursor:
                _logger.warning(
                    'GZ NFS-e: página sem versão acima do cursor %s '
                    '(empresa %s). Interrompido para não pular registros.',
                    cursor, company.name)
                break
            cursor = maior_lida

            if len(lista) < self._GZ_PAGINA_NFSE:
                break
            ha_mais = paginas_lidas >= paginas

        company.sudo().gz_nfse_recebida_versao = cursor
        _logger.info(
            'GZ NFS-e recebidas: %s criadas, %s atualizadas em %s '
            'página(s), cursor=%s (empresa %s).%s',
            criadas, atualizadas, paginas_lidas, cursor, company.name,
            ' HÁ MAIS A BUSCAR — rode de novo.' if ha_mais else '')
        return {'criadas': criadas, 'atualizadas': atualizadas,
                'cursor': cursor, 'paginas': paginas_lidas,
                'ha_mais': ha_mais}

    # ==================================================================
    # Recuperação de histórico
    # ==================================================================
    @api.model
    def gz_diagnosticar_cursor(self, company=None):
        """Compara o cursor gravado com a maior versão realmente importada.

        É o exame que revela o estrago do bug do ``X-Max-Version``: se o
        cursor está muito acima da maior versão que existe na base, ele
        pulou para um ponto onde nenhuma nota foi lida, e tudo no meio
        ficou inalcançável pela sincronização incremental.

        Não altera nada — pode rodar em produção a qualquer momento.
        """
        # `self.env._` e não `_`: a tradução procura o idioma pelas variáveis
        # locais do chamador, e a variável `cursor` (da sincronização) era
        # tomada pelo cursor de banco — a função quebrava (26/09/2026).
        company = company or self.env.company
        resultado = {'empresa': company.name, 'company_id': company.id}
        for rotulo, campo, tipo in (
                ('nfe', 'gz_nfe_recebida_versao', 'nfe'),
                ('nfse', 'gz_nfse_recebida_versao', 'nfse')):
            cursor = getattr(company, campo) or 0
            notas = self.search([('company_id', '=', company.id),
                                 ('tipo_documento', '=', tipo)])
            maior = max(notas.mapped('versao') or [0])
            # Folga: a última sincronização pode ter avançado o cursor
            # legitimamente até o topo da coleção quando ela foi percorrida
            # até o fim. O que denuncia o salto é uma distância grande.
            resultado[rotulo] = {
                'cursor_gravado': cursor,
                'maior_versao_importada': maior,
                'notas_importadas': len(notas),
                'distancia': cursor - maior,
                'suspeito': bool(cursor and maior and cursor - maior > 100),
            }
        resultado['diagnostico'] = self.env._(
            'Cursor muito acima da maior versão importada indica que a '
            'sincronização pulou registros. Use gz_recuperar_historico '
            'para zerar o cursor e percorrer a coleção de novo.'
        ) if any(resultado[r]['suspeito'] for r in ('nfe', 'nfse')) else self.env._(
            'Cursores coerentes com o que está importado.')
        return resultado

    @api.model
    def gz_recuperar_historico(self, company=None, paginas=50, tipos=None):
        """Zera o cursor e percorre a coleção do início.

        Necessária porque corrigir o laço não desfaz o dano: o cursor já
        está no topo, e a sincronização incremental — por definição — não
        volta atrás. Alguém precisa mandá-la voltar.

        **É segura para rodar sobre base povoada.** ``_gravar_resumo`` e
        ``_gravar_nfse`` procuram por chave antes de criar, então nota já
        existente é atualizada, não duplicada. O que muda no registro
        existente é o resumo da Focus; o vínculo com a fatura
        (``move_id``) não é tocado.

        O teto de páginas sobe para 50 (≈5.000 notas) porque aqui a
        intenção é justamente varrer o histórico, não fazer a passada
        incremental de rotina.

        :param tipos: ('nfe',), ('nfse',) ou None para ambos.
        """
        company = company or self.env.company
        tipos = tuple(tipos or ('nfe', 'nfse'))
        antes = self.gz_diagnosticar_cursor(company)

        if 'nfe' in tipos:
            company.sudo().gz_nfe_recebida_versao = 0
        if 'nfse' in tipos:
            company.sudo().gz_nfse_recebida_versao = 0
        _logger.info(
            'GZ recuperação: cursores zerados para %s na empresa %s '
            '(estado anterior: %s).', ', '.join(tipos), company.name, antes)

        resultado = self.sincronizar(company=company, paginas=paginas)
        resultado['antes'] = antes
        resultado['depois'] = self.gz_diagnosticar_cursor(company)

        if resultado.get('paginacao_por_cursor_inviavel'):
            # Descoberto na hora, contra a API real: a listagem vem da
            # nota mais nova para a mais antiga, então a primeira página
            # já contém o topo da coleção. O parâmetro `versao` filtra
            # por "maior que" — não existe cursor que caminhe para trás.
            resultado['aviso'] = _(
                'A Focus devolve a listagem em ordem %(ordem)s e a '
                'primeira página já traz o topo da coleção. Com isso, o '
                'parâmetro "versao" não pagina: só as %(n)s notas mais '
                'recentes são alcançáveis por este endpoint, e nenhum '
                'ajuste no cursor muda isso. O histórico anterior precisa '
                'de outro caminho — fale com o suporte da Focus sobre '
                'paginação por página/offset ou exportação em lote.'
            ) % {'ordem': resultado.get('ordenacao_da_api') or '?',
                 'n': resultado.get('criadas', 0) + resultado.get(
                     'atualizadas', 0)}
        elif resultado.get('ha_mais'):
            resultado['aviso'] = _(
                'A coleção não foi percorrida por inteiro: %(lidas)s '
                'página(s) e ainda há registros acima do cursor %(cursor)s. '
                'Rode de novo — o cursor agora avança corretamente e cada '
                'execução continua de onde parou.'
            ) % {'lidas': resultado['paginas'], 'cursor': resultado['cursor']}
        else:
            resultado['aviso'] = _(
                'Coleção percorrida. O que não voltou não está mais '
                'disponível na distribuição da Receita — a janela de '
                'retenção é limitada e independe do cursor.')
        return resultado

    def action_gz_recuperar_historico(self):
        """Botão de recuperação, na ficha da empresa e na lista de notas."""
        resultado = self.gz_recuperar_historico()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Recuperação de histórico'),
                'message': _(
                    '%(criadas)s nota(s) nova(s), %(atualizadas)s '
                    'atualizada(s).\n\n%(aviso)s'
                ) % {
                    'criadas': resultado['criadas'],
                    'atualizadas': resultado['atualizadas'],
                    'aviso': resultado['aviso'],
                },
                'type': 'success' if not resultado.get('ha_mais')
                        else 'warning',
                'sticky': True,
            },
        }

    def _gravar_nfse(self, resumo, company, cliente):
        """Grava uma NFS-e a partir do resumo, buscando o detalhe.

        Duas chamadas por nota — listagem e ``.json`` — porque o resumo não
        traz descrição do serviço, ISS nem retenções. Vale o custo: sem
        esses campos a nota entraria como um valor sem contexto, e a
        classificação contábil ficaria impossível.
        """
        chave = digitos(resumo.get('chave_nfse') or '')
        if not chave:
            return 0, 0

        # REDE DE SEGURANÇA: a nota é mesmo desta empresa?
        #
        # A listagem passou a mandar o `cnpj`, mas não há garantia
        # documentada de que a Focus o respeite nesta rota — a irmã de
        # NF-e sempre o exigiu, esta nasceu sem. Se a API ignorar o
        # filtro, uma conta com cinco CNPJs receberia aqui as notas das
        # cinco, e cada empresa gravaria as das outras.
        #
        # O sintoma seria silencioso e caro: nota da Içara no balancete
        # da Forquilhinha, crédito aproveitado no lugar errado, e a
        # descoberta só na conferência do contador.
        #
        # Descartar aqui é barato e não tem falso positivo: se o resumo
        # não traz o tomador, não descarta — falta de dado da origem não
        # pode virar nota perdida.
        cnpj_empresa = digitos(company.vat)
        cnpj_tomador = digitos(
            resumo.get('cnpj_tomador')
            or resumo.get('documento_tomador') or '')
        if cnpj_empresa and cnpj_tomador and cnpj_tomador != cnpj_empresa:
            _logger.warning(
                'GZ NFS-e: chave %s tem tomador %s e foi devolvida na '
                'sincronização de %s (%s) — DESCARTADA. Se isto se '
                'repetir, a Focus está ignorando o filtro de CNPJ nesta '
                'rota.', chave, cnpj_tomador, company.name, cnpj_empresa)
            return 0, 0

        existente = self.sudo().search([
            ('chave', '=', chave),
            ('company_id', '=', company.id),
        ], limit=1)

        detalhe = {}
        try:
            resposta = cliente.consultar_nfse_recebida(chave) or {}
            # O _request devolve {"status": "nao_encontrado"} em 404 SEM
            # levantar exceção — então o try/except não pega, e a nota
            # entrava com todos os campos vazios sem nenhum aviso.
            #
            # Foi exatamente o que aconteceu: número, série, descrição do
            # serviço e ISS em branco numa nota que a API entrega
            # completa.
            if resposta.get('status') == 'nao_encontrado':
                _logger.warning(
                    'GZ NFS-e: a Focus não encontrou o detalhe da chave '
                    '%s. A nota fica só com o resumo — use "Atualizar '
                    'dados" para tentar de novo.', chave)
            elif not resposta.get('numero') and not resposta.get('numero_dps'):
                _logger.warning(
                    'GZ NFS-e: detalhe da chave %s veio sem número. '
                    'Resposta: %s', chave, str(resposta)[:200])
                detalhe = resposta
            else:
                detalhe = resposta
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                'GZ NFS-e: falha ao consultar o detalhe de %s (%s). '
                'A nota entra com o que veio no resumo.', chave, exc)

        vals = self._vals_nfse(resumo, detalhe, company)
        if existente:
            existente.sudo().write(vals)
            return 0, 1
        self.sudo().create(vals)
        return 1, 0

    def _vals_nfse(self, resumo, detalhe, company):
        """Converte a resposta da Focus nos campos do modelo.

        Escrito contra a resposta REAL da API, não de memória — foi o que
        revelou que todo valor vem como string ("9.90", "3.00") e que
        ``cnpj_emitente`` e ``cnpj_prestador`` são campos distintos.
        """
        def numero(chave_dado, origem=None):
            bruto = (origem or detalhe).get(chave_dado)
            try:
                return float(bruto or 0)
            except (TypeError, ValueError):
                return 0.0

        # O PRESTADOR é o parceiro, não o emitente: o modelo nacional
        # permite que um terceiro emita pelo prestador, e quem prestou o
        # serviço é quem recebe o pagamento.
        cnpj_prestador = digitos(
            detalhe.get('cnpj_prestador')
            or resumo.get('documento_prestador') or '')
        nome_prestador = (
            detalhe.get('razao_social_prestador')
            or resumo.get('nome_prestador') or '')

        data_emissao = (resumo.get('data_emissao')
                        or detalhe.get('data_emissao') or '')

        vals = {
            'tipo_documento': 'nfse',
            'chave': digitos(resumo.get('chave_nfse') or ''),
            'company_id': company.id,
            'emitente_cnpj': cnpj_prestador,
            'emitente_nome': nome_prestador,
            # Para conferir contra a empresa no lançamento. A Focus usa
            # nomes diferentes conforme o endpoint, daí a cascata.
            'destinatario_cnpj': digitos(
                resumo.get('cnpj_tomador')
                or detalhe.get('cnpj_tomador')
                or detalhe.get('documento_tomador') or ''),
            'valor_total': numero('valor_total', resumo),
            'data_emissao': data_emissao[:10] or False,
            'situacao': resumo.get('situacao') or '',
            'versao': int(resumo.get('versao') or 0),
            # Serviço não tem número de série na chave: vem do JSON.
            'numero': detalhe.get('numero') or detalhe.get('numero_dps') or '',
            'serie': detalhe.get('serie_dps') or '',
            'servico_descricao': (
                detalhe.get('descricao_servico')
                or detalhe.get('descricao_tributacao_nacional') or '')[:200],
            'iss_valor': numero('iss_valor'),
            'iss_aliquota': numero('iss_aliquota'),
            'valor_liquido': numero('valor_liquido'),
            'retencao_irrf': numero('valor_irrf'),
            'retencao_csll': numero('valor_csll'),
            'retencao_pis': numero('valor_pis'),
            'retencao_cofins': numero('valor_cofins'),
            'retencao_inss': numero('valor_cp'),
            'prestador_simples': (
                str(detalhe.get('codigo_opcao_simples_nacional') or '') == '1'),
            'municipio_prestacao': (
                detalhe.get('descricao_municipio_prestacao') or ''),
            # IBS e CBS: a reforma tributária já vem destacada nas notas
            # do Ambiente Nacional. Guardar desde agora evita ter de
            # reprocessar o histórico quando virar obrigatório.
            'ibs_valor': numero('ibs_valor_total'),
            'cbs_valor': numero('cbs_valor'),
            'ibs_cbs_base': numero('ibs_cbs_base_calculo'),
            'tributos_federais': numero('valor_total_tributos_federais'),
            'tributos_municipais': numero('valor_total_tributos_municipais'),
            'codigo_servico': detalhe.get('codigo_tributacao_nacional_iss') or '',
        }
        # A competência da NFS-e é campo próprio e pode diferir da emissão
        # — é ela que a prestação de contas usa.
        competencia = detalhe.get('data_competencia')
        if competencia and 'data_competencia' in self._fields:
            vals['data_competencia'] = competencia[:10]
        return vals

    @api.model
    def _cron_sincronizar(self):
        """Sincroniza todas as empresas com token configurado.

        Uma empresa que falhe não impede as demais: num cenário com matriz
        e filiais, o token de uma pode expirar sem que isso justifique
        parar a sincronização das outras.
        """
        # SEM `limit`, e é decisão: são EMPRESAS com token fiscal, não
        # documentos. Cinco nesta base. O volume mora na coleção da
        # Focus, que já é paginada por cursor dentro de
        # `_gz_sincronizar_empresa`.
        empresas = self.env['res.company'].sudo().search([
            ('l10n_br_fiscal_api_token', '!=', False),
            ('vat', '!=', False),
        ])
        for company in empresas:
            # savepoint por empresa: o try sozinho protege contra erro
            # Python, mas não contra erro de banco. Se o PostgreSQL
            # rejeitar algo (IntegrityError, constraint), o cursor fica
            # abortado e TODA operação seguinte falha — a empresa 2 não
            # roda e o log culpa a empresa 1 por um erro que não é dela.
            # O savepoint devolve o cursor a um estado utilizável.
            try:
                with self.env.cr.savepoint():
                    resultado = self.with_company(company).sincronizar(
                        company=company)
                _logger.info('GZ NF-e cron: %s -> %s novas, %s atualizadas',
                             company.name, resultado['criadas'],
                             resultado['atualizadas'])
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NF-e cron: falha em %s: %s',
                                company.name, exc)
        return True

    # ==================================================================
    # Ciência e XML automáticos
    # ==================================================================
    @api.model
    def _cron_ciencia_e_xml(self, carencia_horas=None, limite=None):
        """Registra ciência e baixa o XML das notas que chegaram.

        POR QUE EXISTE
        --------------
        O XML é o que alimenta as parcelas, o cronograma, o NCM para
        classificação e o cadastro do emitente. Sem ele, a nota é um
        resumo — valor e CNPJ — e a conciliação não tem com o que
        trabalhar. Até aqui o download só acontecia ao LANÇAR, ou
        manualmente. Na sexta-feira da conciliação, o operador achava
        as notas sem XML e sem parcelas.

        Agora o XML está lá esperando.

        POR QUE COM CARÊNCIA
        --------------------
        A ciência é declaração à Receita — inócua, mas é declaração.
        Registrar no segundo em que a nota aparece não dá tempo de
        ninguém reagir a uma nota estranha (emitida por engano contra
        o CNPJ, ou fraudulenta). Algumas horas depois, se ninguém
        desconheceu, a ciência é segura.

        NF-e x NFS-e
        ------------
        Só a NF-e exige ciência para liberar o XML. A NFS-e não passa
        pela Receita Federal — o XML já vem disponível, e `manifestar`
        nela seria erro. O filtro por `tipo_documento` cuida disso.

        Nota já lançada ou já com XML é pulada. Nota cancelada também:
        não há o que baixar.

        Um `limit` por execução, como todo cron que toca documento.
        Quinhentos por hora esvazia qualquer atraso em poucas rodadas
        sem segurar a conexão com a Focus por minutos.
        """
        Param = self.env['ir.config_parameter'].sudo()
        carencia = int(carencia_horas or Param.get_param(
            'gz_mcp.ciencia_carencia_horas', 6))
        limite = int(limite or Param.get_param(
            'gz_mcp.ciencia_limite_por_execucao', 500))
        corte = fields.Datetime.subtract(
            fields.Datetime.now(), hours=carencia)

        # Nota DESCONHECIDA ou com operação não realizada: alguém disse
        # à Receita que ela não é nossa. Não se dá ciência e não se
        # baixa — a Receita nem liberaria, e a tentativa falharia toda
        # hora para sempre.
        #
        # E `gz_xml_tentativas < 5`: nota cujo XML nunca vem (chave
        # inválida, Focus sem acesso) sai da fila depois de cinco
        # rodadas, em vez de ser retentada a cada hora indefinidamente.
        # Zerar o contador na ficha recoloca.
        candidatas = self.sudo().search([
            ('xml_id', '=', False),
            ('estado_lancamento', '=', 'pendente'),
            ('situacao_tipo', '=', 'autorizada'),
            ('manifestacao', 'not in', ('desconhecimento', 'nao_realizada')),
            ('gz_xml_tentativas', '<', 5),
            ('create_date', '<=', corte),
        ], order='create_date', limit=limite)

        ciencias = baixados = falhas = 0
        for nota in candidatas:
            try:
                with self.env.cr.savepoint():
                    if (nota.tipo_documento == 'nfe'
                            and nota.manifestacao == 'pendente'):
                        nota.manifestar('ciencia')
                        ciencias += 1
                    nota._baixar_arquivo('xml')
                    baixados += 1
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                # ROLLBACK antes de escrever.
                #
                # O savepoint do `with` já foi desfeito quando a exceção
                # subiu, mas se o erro veio do BANCO a transação inteira
                # fica abortada — e qualquer write levanta
                # InternalError, que aqui NÃO estava protegido e
                # derrubaria o cron inteiro na primeira nota problema.
                #
                # O rollback devolve a transação a um estado utilizável;
                # o contador de tentativas é o que impede a mesma nota
                # de ser retentada para sempre, então precisa ser
                # gravado mesmo quando tudo mais falhou.
                try:
                    self.env.cr.rollback()
                    nota.sudo().gz_xml_tentativas += 1
                    self.env.cr.commit()
                except Exception:  # noqa: BLE001
                    _logger.warning(
                        'GZ NF-e ciência: contador de tentativas da nota '
                        '%s não pôde ser gravado.', nota.id)
                _logger.info(
                    'GZ NF-e ciência automática: nota %s pulada: %s',
                    nota.chave[-8:] if nota.chave else nota.id,
                    str(exc)[:120])
                continue
            # commit por nota: a Focus e a Receita são lentas, e uma
            # execução longa que falha no fim perderia tudo
            self.env.cr.commit()

        _logger.info(
            'GZ NF-e ciência automática: %s ciência(s), %s XML(s) baixado(s), '
            '%s pulada(s) de %s candidata(s).',
            ciencias, baixados, falhas, len(candidatas))
        return True

    def _gravar_resumo(self, resumo, company):
        """Cria ou atualiza o registro a partir do resumo da Focus.

        Os nomes de campo do retorno variam conforme a situação da nota, por
        isso a leitura é tolerante: tenta as variantes conhecidas e cai para
        vazio em vez de quebrar a sincronização inteira por causa de uma nota.
        """
        def pega(*nomes):
            for n in nomes:
                if resumo.get(n):
                    return resumo[n]
            return False

        chave = digitos(pega('chave_nfe', 'chave', 'chave_acesso') or '')
        if not chave:
            return 0, 0

        # A Focus devolve o CNPJ do emitente em 'documento_emitente' — nome
        # que não estava na lista de variantes, então o campo ficava vazio e
        # o parceiro nunca era encontrado. Número e série não vêm no resumo
        # de forma alguma; saem da chave, ver dados_da_chave().
        da_chave = dados_da_chave(chave)

        vals = {
            'chave': chave,
            'numero': pega('numero', 'nNF') or da_chave.get('numero'),
            'serie': pega('serie', 'serie_nfe') or da_chave.get('serie'),
            'data_emissao': (pega('data_emissao', 'dhEmi') or '')[:10] or False,
            'valor_total': pega('valor_total', 'valor_nota', 'vNF') or 0.0,
            'emitente_cnpj': digitos(
                pega('documento_emitente', 'cnpj_emitente', 'cnpj',
                     'emitente_cnpj') or '') or da_chave.get('emitente_cnpj'),
            'emitente_nome': pega('nome_emitente', 'razao_social_emitente',
                                  'emitente_nome'),
            'destinatario_cnpj': digitos(
                pega('documento_destinatario', 'cnpj_destinatario',
                     'destinatario_cnpj', 'CNPJ_dest') or ''),
            'versao': pega('versao') or 0,
            'situacao': pega('situacao', 'status'),
            'company_id': company.id,
            'dados_json': json.dumps(resumo, ensure_ascii=False, indent=1),
            'nfe_completa': bool(resumo.get('nfe_completa')),
        }
        manifesto = (pega('manifestacao', 'tipo_manifestacao') or '').lower()
        if manifesto in dict(self._fields['manifestacao'].selection):
            vals['manifestacao'] = manifesto

        existente = self.search([('chave', '=', chave),
                                 ('company_id', '=', company.id)], limit=1)
        if existente:
            existente.write(vals)
            return 0, 1
        self.create(vals)
        return 1, 0

    # ==================================================================
    # Manifestação
    # ==================================================================
    def manifestar(self, tipo, justificativa=None):
        """Registra a manifestação do destinatário na Receita.

        Não é marcação interna: é declaração com efeito jurídico. A ciência
        é inócua e serve para liberar o XML completo; as demais afirmam algo
        sobre a operação.
        """
        for rec in self:
            # Manifestação é instituto do modelo 55: a Receita a usa para
            # o destinatário confirmar operação com mercadoria. Serviço
            # não tem — a nota já vem completa, e a API responderia 404
            # com uma mensagem que não explica nada.
            if rec.tipo_documento == 'nfse':
                raise UserError(_(
                    'Nota de serviço não tem manifestação do '
                    'destinatário.\n\n'
                    'A manifestação existe para operações com mercadoria '
                    '(NF-e modelo 55), onde ela libera o XML completo. Na '
                    'NFS-e o documento já vem inteiro.'))
            cliente = rec.company_id._get_fiscal_api_client()
            cliente.manifestar_nfe(rec.chave, tipo, justificativa)
            rec.write({'manifestacao': tipo,
                       'manifestado_em': fields.Datetime.now()})
            # O `hasattr` era a única defesa contra a ausência do
            # chatter — o modelo agora herda `mail.thread` e a guarda
            # deixou de ser necessária. Mantida assim mesmo: custa
            # nada e protege se alguém remover o mixin um dia.
            rec.message_post(body=_('Manifestação registrada: %s') % tipo) \
                if hasattr(rec, 'message_post') else None
        return True

    def action_ciencia(self):
        """Ciência da operação — libera o XML completo.

        Funciona em lote: a ciência é inócua (apenas declara que a empresa
        tomou conhecimento) e é o passo que destrava o XML, então aplicá-la
        a várias notas de uma vez é seguro e necessário em volume.

        Confirmação e desconhecimento NÃO têm versão em lote de propósito:
        são declarações sobre operações distintas, e afirmar em massa que
        50 compras ocorreram sem olhar uma a uma é assumir risco fiscal.
        """
        falhas = []
        for rec in self:
            if rec.manifestacao != 'pendente':
                continue
            try:
                rec.manifestar('ciencia')
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NF-e: falha na ciência de %s: %s',
                                rec.chave, exc)
                falhas.append('%s (%s)' % (rec.numero or rec.chave[-8:], exc))
        if falhas and len(self) > 1:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Ciência registrada com falhas'),
                    'message': _('%(ok)s de %(total)s notas. Falharam: %(f)s')
                               % {'ok': len(self) - len(falhas),
                                  'total': len(self),
                                  'f': '; '.join(falhas[:5])},
                    'type': 'warning',
                    'sticky': True,
                },
            }
        return True

    def _gz_exigir_aproveitavel(self, operacao):
        """Recusa a operação quando a nota não é documento fiscal válido.

        Cancelada, denegada e inutilizada não geram obrigação. Permitir o
        lançamento produziria conta a pagar de documento que não existe, e
        o erro só apareceria na conciliação bancária — semanas depois, sem
        nada apontando a causa.
        """
        for rec in self.filtered(lambda r: not r.aproveitavel):
            rotulo = dict(
                rec._fields['situacao_tipo'].selection
            ).get(rec.situacao_tipo, rec.situacao_tipo)
            raise UserError(_(
                'A nota %(numero)s de %(emitente)s está %(situacao)s na '
                'Receita Federal.\n\n'
                'Não é possível %(operacao)s: nota %(situacao)s não é '
                'documento fiscal válido e não gera obrigação a pagar nem '
                'direito a crédito.\n\n'
                'Se o fornecedor cancelou por engano, ele precisa emitir '
                'nota nova — o cancelamento não se desfaz.'
            ) % {
                'numero': rec.numero or rec.chave,
                'emitente': rec.emitente_nome or '',
                'situacao': (rotulo or '').lower(),
                'operacao': operacao,
            })
        return True

    def action_confirmacao(self):
        """Confirma que a operação ocorreu.

        Recusada em nota cancelada, e o motivo é lógico antes de ser
        técnico: confirmar que a compra aconteceu numa nota que o próprio
        emitente cancelou é afirmar o contrário do que ele declarou à
        Receita. Se a mercadoria ou o serviço realmente veio, o caminho é
        cobrar nota nova do fornecedor — não confirmar a cancelada.
        """
        self._gz_exigir_aproveitavel(_('confirmar a operação'))
        return self.manifestar('confirmacao')

    def action_desconhecimento(self):
        return self.manifestar('desconhecimento')

    # ==================================================================
    # Lançamento
    # ==================================================================
    def _lancar_nfse(self):
        """Cria a fatura de uma nota de serviço.

        Não passa pelo parse do XML: o layout do Ambiente Nacional é outro,
        e o ``parse_nfe`` foi escrito para o modelo 55. Também não
        precisaria — o JSON da Focus já deu tudo o que a fatura exige, e
        está gravado nos campos da nota.

        Uma linha só, e é o certo: NFS-e não tem itens no sentido da NF-e.
        O que existe é um serviço prestado, com sua descrição e seu valor.

        A conta contábil vem da memória, como em qualquer despesa: o mesmo
        prestador com a mesma descrição cai na mesma conta que caiu antes.
        """
        self.ensure_one()

        Journal = self.env['account.journal']
        journal = Journal.search([
            ('type', '=', 'purchase'),
            ('company_id', '=', self.company_id.id),
        ], limit=1)
        if not journal:
            raise UserError(_('Nenhum diário de compras encontrado.'))

        # A MESMA GUARDA do wizard e do MCP (22/09/2026). Este caminho
        # criava a fatura direto, sem perguntar se a nota já existia por
        # outra porta — e o prestador que manda o XML por e-mail, somado
        # à nota que a Focus sincroniza, dava conta a pagar em dobro.
        # A trava do `move_id` só enxerga ESTE registro; a chave enxerga
        # todos.
        duplicado = self.env['account.move'].with_company(
            self.company_id).gz_nfe_ja_lancada({
                'chave': self.chave,
                'numero': self.numero,
                'tipo_documento': 'NFSe',
                'emitente': {'documento': self.emitente_cnpj},
            })
        if duplicado:
            raise UserError(_(
                'Esta NFS-e já foi lançada por outro caminho: %(name)s '
                '(id %(id)s), situação %(estado)s, valor %(valor).2f.\n\n'
                'Vincule a nota àquela fatura em vez de lançar de novo.'
            ) % duplicado)

        parceiro = self.partner_id or self._gz_parceiro_do_prestador()
        descricao = (self.servico_descricao
                     or _('Serviço tomado — NFS-e %s') % (self.numero or ''))

        # Conta contábil pela memória, quando houver. Sem ela, o Odoo usa a
        # padrão de despesa do diário — e a marcação manual alimenta a
        # memória para a próxima.
        conta = self._gz_conta_sugerida(parceiro, descricao)

        linha = {
            'name': descricao,
            'quantity': 1,
            'price_unit': self.valor_total,
            'tax_ids': [(5, 0, 0)],
        }
        # PRODUTO PADRÃO (08/09/2026) — o campo existia e ninguém o
        # lia: configuração que não faz nada é pior que configuração
        # nenhuma, porque o operador confia nela.
        #
        # O produto entra pelo nome e pela CONTA, não pelos impostos.
        # O `tax_ids: [(5, 0, 0)]` acima zera as retenções de
        # propósito, porque elas viram LINHAS NEGATIVAS logo abaixo —
        # com os valores que a PREFEITURA calculou e mandou na nota,
        # não com os que o cadastro do produto suporia.
        #
        # Deixar o produto trazer os impostos criaria retenção em
        # DOBRO: a do produto mais a linha negativa. E o valor da
        # prefeitura é o que vale: é ele que o prestador recebe a
        # menos, e é contra ele que a guia é recolhida.
        produto = self.company_id.sudo().gz_produto_padrao_nfse_id
        if produto:
            linha['product_id'] = produto.id
            if not conta:
                conta = produto.product_tmpl_id.with_company(
                    self.company_id).property_account_expense_id
        if conta:
            linha['account_id'] = conta.id
        linhas = [(0, 0, linha)]

        # RETENÇÕES COMO LINHAS NEGATIVAS — corrigido em 06/09/2026.
        #
        # Antes, a fatura nascia pelo valor BRUTO e as retenções (IRRF,
        # INSS, PIS/COFINS/CSLL) iam só para o chatter, como texto. O
        # que sai do banco é o LÍQUIDO. Resultado: fatura de R$10.000,
        # pagamento de R$8.750, e R$1.250 ficavam em aberto na conta a
        # pagar do prestador — ou o financeiro ajustava na mão toda vez.
        #
        # Agora cada retenção é uma linha negativa na conta configurada
        # em `gz.rh.conta.config` (finalidades *_retido_pj). O total da
        # fatura = líquido = o que o extrato vai conciliar. A conta de
        # retenção registra a obrigação que a clínica recolhe via DARF.
        #
        # Sem o gz_rh_clts_pjs instalado, as retenções vão para a MESMA
        # conta do serviço — o total ainda fecha no líquido, e a
        # separação por conta fica para quem configurar.
        linhas.extend(self._gz_linhas_retencao(conta))

        vals = {
            'move_type': 'in_invoice',
            'journal_id': journal.id,
            'company_id': self.company_id.id,
            'partner_id': parceiro.id if parceiro else False,
            # Fatura de fornecedor só posta com a data da fatura.
            'invoice_date': self.data_emissao or self.data_competencia
            or fields.Date.context_today(self),
            # Sem competência e sem emissão, a data VAZIA explícita anulava o
            # padrão do Odoo e derrubava a criação com erro de banco
            # (26/09/2026): cai na data de hoje, como o Odoo faria.
            'date': self.data_competencia or self.data_emissao
            or fields.Date.context_today(self),
            'ref': _('NFS-e %(numero)s — %(prestador)s') % {
                'numero': self.numero or self.chave[:12],
                'prestador': self.emitente_nome or '',
            },
            'invoice_line_ids': linhas,
            # A chave na narração é o que a guarda de duplicidade
            # procura. Sem ela, esta fatura era invisível para o wizard e
            # para o MCP — que gravam "Chave: ..." e buscam por ela.
            'narration': _('Chave: %s') % (self.chave or '—'),
        }
        # Número do documento pela localização.
        #
        # O l10n_br exige l10n_latam_document_number em fatura de
        # fornecedor, e sem ele a tela abre com o campo em vermelho
        # pedindo preenchimento manual — de um número que a nota já
        # informa.
        vals.update(self._gz_numero_latam())

        move = self.env['account.move'].create(vals)

        self.write({'move_id': move.id})
        self._gz_vincular_parcelas(move)

        # O que a nota informa e a fatura não carrega vai para o chatter:
        # ISS, retenções e competência precisam ficar rastreáveis mesmo sem
        # virarem imposto no lançamento.
        move.message_post(body=self._gz_resumo_nfse())

        return {
            'type': 'ir.actions.act_window',
            'name': _('Fatura de serviço'),
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _gz_linhas_retencao(self, conta_servico):
        """Linhas negativas de retenção, uma por tributo com valor.

        Devolve lista de comandos (0, 0, vals) prontos para
        `invoice_line_ids`. Vazia se a nota não tem retenção.
        """
        self.ensure_one()
        if not self.tem_retencao:
            return []

        # Conta por finalidade, se o módulo de RH estiver instalado.
        Config = self.env.get('gz.rh.conta.config')

        def conta_de(finalidade):
            if Config is not None and hasattr(Config, 'gz_conta_da_finalidade'):
                try:
                    acc = Config.gz_conta_da_finalidade(finalidade)
                    if acc:
                        return acc
                except Exception:  # noqa: BLE001
                    pass
            return conta_servico

        # CONFERIDO CONTRA O LÍQUIDO DA PREFEITURA (12/09/2026).
        # A nota INFORMA tributos que nem sempre retém — a Trentino
        # trouxe PIS e COFINS com líquido igual ao bruto. Lançar o que
        # vem preenchido descontaria do prestador o que ninguém reteve.
        efetiva, aviso_ret = self._gz_retencao_efetiva()
        # NUNCA desempacotar em "_": sobrescrevia a função de tradução, e o
        # _('CSLL retida') logo abaixo quebrava — toda NFS-e com retenção de
        # CSLL falhava ao ser lançada (26/09/2026).
        _ignorado, _pis_x, _cof_x, composto = self._gz_retencao_pcc()
        mapa = (
            ('IRRF retido', efetiva['irrf'], 'irrf_retido_pj'),
            ('INSS retido', efetiva['inss'], 'inss_retido_pj'),
            (_('CSLL/PIS/COFINS retidos (4,65%)') if composto
             else _('CSLL retida'), efetiva['csll'],
             'pis_cofins_csll_pj'),
            ('PIS retido', efetiva['pis'], 'pis_cofins_csll_pj'),
            ('COFINS retido', efetiva['cofins'], 'pis_cofins_csll_pj'),
            # O ISS entra SÓ quando o líquido prova que foi retido na
            # fonte. É ônus do prestador, embutido no preço — só vira
            # dedução sob substituição tributária.
            #
            # Finalidade PRÓPRIA (22/09/2026). Usava `pis_cofins_csll_pj`,
            # e o ISS — tributo municipal, recolhido por guia da
            # prefeitura — ia parar em "Tributos Retidos" junto dos
            # federais, que se pagam por DARF. A conferência da guia do
            # ISS contra o passivo nunca fechava. `iss_retido_pj` já
            # existia na configuração; só não era lida.
            (_('ISS retido na fonte'), efetiva['iss'], 'iss_retido_pj'),
        )
        linhas = []
        for rotulo, valor, finalidade in mapa:
            if not valor or valor <= 0:
                continue
            conta = conta_de(finalidade)
            vals = {
                'name': _('(-) %s · NFS-e %s') % (rotulo, self.numero or ''),
                'quantity': 1,
                'price_unit': -abs(valor),
                'tax_ids': [(5, 0, 0)],
            }
            if conta:
                vals['account_id'] = conta.id
            linhas.append((0, 0, vals))
        return linhas

    def _gz_numero_latam(self):
        """Número e tipo de documento no formato da localização brasileira.

        Sem isto, a fatura nasce com "Número do documento" vazio e em
        vermelho — pedindo à mão um dado que a nota já traz.

        O tipo é procurado pelo código do modelo. Não achando, deixamos o
        Odoo escolher: número certo com tipo padrão é melhor que recusar o
        lançamento por causa de uma tabela de apoio incompleta.
        """
        self.ensure_one()
        Move = self.env['account.move']
        if 'l10n_latam_document_number' not in Move._fields:
            return {}

        valores = {'l10n_latam_document_number': self.numero or '0'}

        Tipo = self.env.get('l10n_latam.document.type')
        if Tipo is None:
            return valores

        # NFS-e não é modelo 55. Procura pelo código do serviço e, na
        # falta, por nome — as bases variam no cadastro desta tabela.
        dominio_base = [('country_id.code', '=', 'BR')]
        if self.tipo_documento == 'nfse':
            candidatos = [
                dominio_base + [('code', 'in', ('SE', '99', 'NFSE'))],
                dominio_base + [('name', 'ilike', 'NFS')],
                dominio_base + [('name', 'ilike', 'servi')],
            ]
        else:
            candidatos = [dominio_base + [('code', '=', '55')]]

        for dominio in candidatos:
            tipo = Tipo.sudo().search(dominio, limit=1)
            if tipo:
                valores['l10n_latam_document_type_id'] = tipo.id
                break
        else:
            _logger.info(
                'GZ NFS-e: nenhum tipo de documento latam encontrado para '
                '%s. A fatura usa o padrão do diário.', self.tipo_documento)
        return valores

    @api.model
    def _gz_parceiros_prestadores_pj(self):
        """Ids dos parceiros que são a PJ de um funcionário.

        Nota desses parceiros NÃO é despesa de fornecedor comum: é o
        documento fiscal que VALIDA um repasse já apurado pelo RH. A
        fatura nasce do repasse (produto do serviço + retenções de
        IRRF/INSS/ISS); a nota se vincula a ela. Lançar a nota direto
        daria fatura sem retenção — o médico recebe bruto e a clínica
        fica com o passivo fiscal.

        Guard em vez de dependência: gz_mcp não depende de gz_addons.
        Sem o campo, devolve vazio e nada muda.
        """
        if "hr.employee" not in self.env:
            return []
        Emp = self.env["hr.employee"].sudo()
        if "gz_pj_partner_id" not in Emp._fields:
            return []
        return Emp.with_context(active_test=False).search([
            ("gz_pj_partner_id", "!=", False)]).mapped("gz_pj_partner_id").ids

    def _gz_eh_prestador_pj(self):
        self.ensure_one()
        return bool(self.partner_id) and \
            self.partner_id.id in self._gz_parceiros_prestadores_pj()

    def _gz_parceiro_do_prestador(self):
        """Localiza ou cria o parceiro do prestador pelo CNPJ."""
        self.ensure_one()
        if not self.emitente_cnpj:
            return self.env['res.partner']
        Partner = self.env['res.partner'].sudo()
        self.env.cr.execute(
            """
            SELECT id FROM res_partner
             WHERE regexp_replace(COALESCE(vat, ''), '\\D', '', 'g') = %s
             LIMIT 1
            """,
            (self.emitente_cnpj,),
        )
        achado = self.env.cr.fetchone()
        if achado:
            parceiro = Partner.browse(achado[0])
            self.partner_id = parceiro
            return parceiro
        parceiro = Partner.create({
            'name': self.emitente_nome or self.emitente_cnpj,
            'vat': self.emitente_cnpj,
            'is_company': True,
            'supplier_rank': 1,
        })
        self.partner_id = parceiro
        return parceiro

    def _gz_conta_sugerida(self, parceiro, descricao):
        """Conta contábil: primeiro a memória, depois o código do serviço.

        **A ordem importa e é deliberada.**

        A MEMÓRIA vem primeiro porque é específica: se as últimas seis
        notas deste fornecedor foram para uma conta, essa é a resposta —
        mesmo que o código de serviço sugira outra. Quem cadastrou sabia
        de algo que o código genérico não sabe.

        O CÓDIGO DE SERVIÇO entra quando a memória não tem resposta, e
        resolve o caso que ela nunca resolve: a PRIMEIRA nota de um
        fornecedor novo. A memória exige três ocorrências; o código
        acerta na primeira, porque classifica o que foi prestado e não
        quem prestou.

        Numa leitura das 87 notas da Grão Pará, nove códigos cobriam
        tudo — de serviço médico (040101, 24 notas) a streaming
        (010901). Esse dado sempre esteve no `codigo_servico` e não
        estava sendo usado.
        """
        self.ensure_one()
        # Modelo do PRÓPRIO módulo: o env.get com verificação de
        # ausência era plugabilidade de quando isto vivia em módulos
        # separados. Depois da consolidação o modelo sempre existe, e
        # a verificação virava código morto que mentia sobre a
        # arquitetura.
        Memoria = self.env['gz.conta.memoria']
        if not parceiro:
            return None
        try:
            sugestao = Memoria.gz_sugerir(
                parceiro, descricao=descricao, company=self.company_id)
            if not sugestao or not sugestao.get('account_id'):
                return self._gz_conta_do_codigo_servico()
            return self.env['account.account'].browse(
                sugestao['account_id']).exists()
        except Exception as exc:  # noqa: BLE001
            _logger.info(
                'GZ NFS-e: memória de conta indisponível (%s).', exc)
            return self._gz_conta_do_codigo_servico()

    def _gz_conta_do_codigo_servico(self):
        """Conta pelo código de tributação do ISS.

        Rede de segurança do `_gz_conta_sugerida`: falha aqui devolve
        vazio, e o operador escolhe — nunca derruba o lançamento.
        """
        self.ensure_one()
        if not self.codigo_servico:
            return None
        try:
            conta = self.env['gz.codigo.servico.conta'].gz_conta_do_codigo(
                self.codigo_servico, company=self.company_id)
            return conta or None
        except Exception as exc:  # noqa: BLE001
            _logger.info(
                'GZ: mapa de código de serviço indisponível (%s).', exc)
            return None

    def _gz_resumo_nfse(self):
        """Texto do chatter com o que a nota informa e a fatura não mostra."""
        self.ensure_one()
        moeda = self.currency_id.symbol or 'R$'
        # ESCAPE (09/09/2026): `emitente_nome`, `servico_descricao` e
        # `municipio_prestacao` vêm do XML da PREFEITURA — texto de
        # terceiro, que ninguém aqui controla. Um "&" ou "<" na
        # descrição do serviço quebraria a mensagem inteira.
        #
        # E mensagem quebrada no chatter não dá erro: some. O
        # lançamento fica sem o resumo que a conferência usa, e
        # ninguém descobre porque não há o que descobrir na tela.
        esc = esc_html
        linhas = [
            _('<b>NFS-e %s</b> lançada a partir da nota recebida.')
            % (self.numero or self.chave[:12]),
        ]
        if self.servico_descricao:
            linhas.append(_('Serviço: %s') % esc(self.servico_descricao))
        if self.municipio_prestacao:
            linhas.append(_('Município da prestação: %s')
                          % esc(self.municipio_prestacao))
        if self.data_competencia:
            linhas.append(_('Competência: %s')
                          % self.data_competencia.strftime('%d/%m/%Y'))
        if self.iss_valor:
            linhas.append(_('ISS: %(moeda)s %(valor).2f (%(aliq).2f%%)') % {
                'moeda': moeda, 'valor': self.iss_valor,
                'aliq': self.iss_aliquota})
        if self.tem_retencao:
            # Mesma fonte que monta as LINHAS da fatura
            # (`_gz_retencao_pcc`), e não os campos crus: um resumo que
            # mostre PIS e COFINS enquanto a fatura os ignora faz quem
            # confere procurar um erro que não existe.
            csll_r, pis_r, cofins_r, composto_r = self._gz_retencao_pcc()
            # A EFETIVA, conferida contra o líquido (12/09/2026): o
            # resumo tem de mostrar o que foi lançado, não o que a
            # nota informou. Mostrar o informado enquanto a fatura
            # ignora faz quem confere procurar um erro que não existe.
            efetiva_r, aviso_efetiva = self._gz_retencao_efetiva()
            retidos = []
            for rotulo, valor in (
                    ('IRRF', efetiva_r['irrf']),
                    (_('CSLL/PIS/COFINS (4,65%)') if composto_r
                     else 'CSLL', efetiva_r['csll']),
                    ('PIS', efetiva_r['pis']),
                    ('COFINS', efetiva_r['cofins']),
                    ('INSS', efetiva_r['inss']),
                    (_('ISS retido na fonte'), efetiva_r['iss'])):
                if valor:
                    retidos.append('%s %s %.2f' % (rotulo, moeda, valor))
            if retidos:
                linhas.append(
                    _('<b>Retenções lançadas:</b> %s') % ', '.join(retidos))
            if aviso_efetiva:
                # O aviso é o resultado da conferência contra o
                # líquido da prefeitura. Calculá-lo e descartar seria
                # pior que não conferir: daria a impressão de que
                # confere.
                linhas.append(
                    Markup('<i style="color:#a60">%s</i>')
                    % aviso_efetiva)
            if composto_r and (self.retencao_pis or self.retencao_cofins):
                linhas.append(_(
                    '<i>A nota trouxe o valor COMPOSTO de 4,65% no campo '
                    'CSLL e AINDA repetiu PIS e COFINS nos campos '
                    'próprios. As parcelas foram desprezadas para não '
                    'reter em dobro.</i>'))
            elif self.retencao_csll and self.valor_total:
                prop = self.retencao_csll / self.valor_total * 100
                if not composto_r and abs(prop - 1.0) > 0.03:
                    linhas.append(_(
                        '<i>Atenção: a CSLL informada é %.3f%% do valor '
                        'da nota — não é 1%% (CSLL isolada) nem 4,65%% '
                        '(composto). O sistema somou como veio; confira '
                        'com a contabilidade.</i>') % prop)
            linhas.append(_(
                '<i>Os valores acima estão informados na nota mas NÃO foram '
                'lançados como imposto nesta fatura. Confira com a '
                'contabilidade antes de pagar.</i>'))
        if self.prestador_simples:
            linhas.append(_(
                'Prestador optante do Simples Nacional — em regra, sem '
                'retenção de IRRF, CSLL, PIS e COFINS.'))
        if self.ibs_valor or self.cbs_valor:
            linhas.append(_(
                'IBS %(moeda)s %(ibs).2f · CBS %(moeda)s %(cbs).2f '
                '(informativos, fase de transição)') % {
                    'moeda': moeda, 'ibs': self.ibs_valor,
                    'cbs': self.cbs_valor})
        return Markup('<br/>').join(Markup(l) for l in linhas)

    def _gz_conferir_destinatario(self):
        """A nota é MESMO desta empresa — e deste lado da operação?

        A REGRA vive em `gz.titularidade.mixin`, compartilhada com o
        wizard de importação. A primeira versão daqui só conferia o
        destinatário; a do wizard já conferia também o LADO (nota
        emitida pela empresa sendo lançada como conta a pagar), que é o
        caso em que a contraparte sai trocada em silêncio.

        Unificar preservou a versão mais completa. Aqui fica só a
        extração dos dados da nota.
        """
        self.ensure_one()
        # Nota RECEBIDA é sempre entrada — o modelo existe para a caixa
        # de entrada fiscal. Se um dia entrar saída aqui, este é o ponto
        # a revisar.
        return self.env['gz.titularidade.mixin']._gz_validar_titularidade(
            empresa=self.company_id,
            doc_emit=self.emitente_cnpj or '',
            doc_dest=self.destinatario_cnpj or '',
            entrada=True,
            nome_emit=self.emitente_nome,
            nome_dest=self.company_id.name,
        )

    def action_lancar_selecionadas(self):
        """Lança as notas marcadas na lista, uma a uma, sem parar na 1ª falha.

        **Por que existe.** A caixa de entrada chega a 177 notas. Cada
        uma exigia abrir o formulário e clicar — 177 vezes. A ferramenta
        de lote existia no gateway MCP, alcançável só por mim; o
        operador na tela não tinha equivalente.

        **Savepoint por nota.** Uma nota que falha (fornecedor sem
        cadastro, XML indisponível) não pode desfazer as anteriores.
        Sem isolamento, a 50ª derrubaria as 49 já lançadas e o operador
        recomeçaria sem saber onde parou.

        O relatório final diz o que entrou e o que ficou, com o motivo —
        e o que ficou continua na lista, com o filtro "A lançar".
        """
        lancadas, falhas = 0, []
        for nota in self:
            if nota.move_id:
                continue
            try:
                with self.env.cr.savepoint():
                    nota.action_lancar()
                lancadas += 1
            except Exception as erro:
                falhas.append('%s — %s' % (
                    nota.display_name, str(erro).strip()[:150]))

        if not falhas:
            titulo, tipo = _('Notas lançadas'), 'success'
            msg = _('%s nota(s) lançada(s).') % lancadas
        else:
            titulo, tipo = _('Lançamento parcial'), 'warning'
            msg = _('%(ok)s lançada(s), %(erro)s com problema:\n\n%(lista)s') % {
                'ok': lancadas, 'erro': len(falhas),
                'lista': '\n'.join(falhas[:10]),
            }
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': titulo, 'message': msg, 'type': tipo,
                'sticky': bool(falhas),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_lancar(self):
        """Baixa o XML completo e cria a fatura em rascunho."""
        self.ensure_one()
        # ANTES de qualquer coisa: a nota é desta empresa?
        # Vem primeiro de propósito — não faz sentido checar
        # aproveitamento ou baixar XML de uma nota que nem deveria ser
        # lançada aqui.
        self._gz_conferir_destinatario()
        self._gz_exigir_aproveitavel(_('lançar a fatura'))
        if self.move_id:
            # A fatura pode ter sido EXCLUÍDA e o vínculo ficado órfão —
            # `ondelete='set null'` cuida disso, mas conferir `exists()`
            # protege contra o caso em que o registro sumiu por outro
            # caminho (SQL direto, restauração parcial).
            #
            # A mensagem diz o CAMINHO: sem ela, o operador que precisa
            # relançar não sabe que basta excluir a fatura.
            if self.move_id.exists():
                raise UserError(_(
                    'Esta nota já está vinculada à fatura %(fatura)s '
                    '(%(estado)s).\n\n'
                    'Para lançar de novo, volte aquela fatura a '
                    'provisório e exclua-a: o vínculo se desfaz sozinho '
                    'e esta nota volta para "A lançar".'
                ) % {
                    'fatura': self.move_id.display_name,
                    'estado': dict(
                        self.move_id._fields['state'].selection).get(
                            self.move_id.state, self.move_id.state),
                })
            # Vínculo órfão: limpa e segue. Bloquear aqui seria travar a
            # nota por causa de uma fatura que não existe mais.
            self.sudo().move_id = False
        # NFS-e tem caminho próprio: não há manifestação, e o XML segue o
        # layout do Ambiente Nacional, que o parse_nfe (feito para o modelo
        # 55) não entende. Os dados de que precisamos já estão na nota.
        if self.tipo_documento == 'nfse':
            return self._lancar_nfse()

        if self.manifestacao == 'pendente':
            raise UserError(_(
                'Registre a ciência antes de lançar.\n\n'
                'Sem manifestação a Receita fornece apenas o resumo da nota, '
                'sem os itens e sem as duplicatas — o lançamento ficaria '
                'incompleto.'
            ))

        cliente = self.company_id._get_fiscal_api_client()
        xml = (cliente.baixar_xml_nfse_recebida(self.chave)
               if self.tipo_documento == 'nfse'
               else cliente.baixar_xml_nfe_recebida(self.chave))
        if not xml:
            raise UserError(_('A Focus não devolveu o XML desta nota.'))
        if isinstance(xml, bytes):
            for cod in ('utf-8', 'latin-1', 'cp1252'):
                try:
                    xml = xml.decode(cod)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                xml = xml.decode('utf-8', errors='replace')

        try:
            nfe = parse_nfe(xml)
        except NFeParseError as exc:
            raise UserError(_('XML inválido: %s') % exc) from exc
        nfe['_xml_original'] = xml

        Journal = self.env['account.journal']
        journal = Journal.search([('type', '=', 'purchase'),
                                  ('company_id', '=', self.company_id.id)],
                                 limit=1)
        if not journal:
            raise UserError(_('Nenhum diário de compras encontrado.'))

        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'journal_id': journal.id,
            'company_id': self.company_id.id,
        })
        resultado = move.gz_aplicar_nfe(nfe)
        # `estado_lancamento` é computado do `move_id` — gravar os
        # dois seria escrever a mesma informação duas vezes, e a cópia
        # é justamente o que se desatualizava.
        self.write({'move_id': move.id})
        conferencia = (resultado.get('conferencia') or {})
        if not conferencia.get('confere'):
            _logger.warning(
                'GZ NF-e recebida %s: total divergente (%s)',
                self.chave, conferencia.get('diferenca'))

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
            'target': 'current',
        }

    # ==================================================================
    # Arquivos: XML e DANFE
    # ==================================================================
    def _baixar_arquivo(self, tipo):
        """Busca XML ou DANFE na Focus e guarda como anexo.

        Guardar em vez de baixar toda vez tem dois motivos: a Receita
        limita consultas repetidas, e o XML é o documento que precisa ser
        arquivado por cinco anos — deixá-lo só na Focus é depender de um
        fornecedor para cumprir obrigação fiscal própria.
        """
        self.ensure_one()
        campo = 'xml_id' if tipo == 'xml' else 'danfe_id'
        if self[campo]:
            return self[campo]

        # A ciência é exigência de NF-e (modelo 55), NÃO de NFS-e.
        #
        # 08/09/2026: esta trava valia para os dois tipos, e travava o
        # download do XML de nota de SERVIÇO — que não tem manifestação
        # do destinatário. O instituto é do Ambiente Nacional da NF-e:
        # a Receita entrega só o resumo até o destinatário declarar
        # ciência, e o XML completo vem depois. A NFS-e segue outro
        # caminho (Ambiente Nacional próprio) e o XML já vem inteiro.
        #
        # O lançamento (`_lancar_nfse`) já desviava antes da trava
        # equivalente; o download não tinha o mesmo desvio, e a
        # incoerência só aparecia ao clicar em "Baixar XML".
        if (tipo == 'xml' and self.tipo_documento != 'nfse'
                and self.manifestacao == 'pendente'):
            raise UserError(_(
                'O XML completo só é liberado pela Receita depois da '
                'ciência da operação.\n\n'
                'Registre a ciência nesta nota primeiro — é declaração '
                'inócua, apenas informa que a empresa tomou conhecimento, '
                'e é o passo que destrava o arquivo.'))

        cliente = self.company_id._get_fiscal_api_client()

        # Endpoint por TIPO de documento: /nfes_recebidas para mercadoria,
        # /nfsens_recebidas para serviço. Chamar o errado devolve 404 —
        # a chave existe, mas não naquele acervo.
        servico = self.tipo_documento == 'nfse'
        if tipo == 'xml':
            conteudo = (cliente.baixar_xml_nfse_recebida(self.chave)
                        if servico
                        else cliente.baixar_xml_nfe_recebida(self.chave))
            nome = '%s_%s.xml' % ('NFSe' if servico else 'NFe', self.chave)
            mime = 'application/xml'
        else:
            conteudo = (cliente.baixar_danfse_recebida(self.chave)
                        if servico
                        else cliente.baixar_danfe_recebida(self.chave))
            nome = '%s_%s.pdf' % ('DANFSe' if servico else 'DANFE', self.chave)
            mime = 'application/pdf'

        if not conteudo:
            raise UserError(_(
                'A Focus não devolveu o arquivo para esta nota. Isso pode '
                'acontecer com notas muito antigas ou canceladas.'))

        # Confere a assinatura antes de gravar.
        #
        # Resposta HTTP 200 com página de erro em HTML era salva como XML
        # ou DANFE — e aqui o dano é maior que na emissão: o XML da nota
        # de fornecedor é o que alimenta a escrituração e tem guarda
        # obrigatória de cinco anos. O defeito só apareceria numa
        # fiscalização, ou quando alguém tentasse abrir o anexo.
        #
        # Técnica trazida do l10n_br_nfse_focus da OCA, que valida o PDF
        # pelos bytes.
        valido = (cliente._e_xml(conteudo) if tipo == 'xml'
                  else cliente._e_pdf(conteudo))
        if not valido:
            _logger.info(
                'GZ NF-e: conteúdo de %s da chave %s não é %s (%s bytes).',
                tipo, self.chave, tipo.upper(), len(conteudo))
            raise UserError(_(
                'A Focus devolveu algo que não é um %(tipo)s válido para '
                'esta nota — provavelmente uma página de erro.\n\n'
                'Tente de novo em alguns minutos. Persistindo, o arquivo '
                'pode não estar disponível na origem.'
            ) % {'tipo': tipo.upper()})

        anexo = self.env['ir.attachment'].create({
            'name': nome,
            'raw': conteudo,
            'mimetype': mime,
            'res_model': self._name,
            'res_id': self.id,
        })
        self.sudo().write({campo: anexo.id})
        return anexo

    def action_baixar_xml(self):
        anexo = self._baixar_arquivo('xml')
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % anexo.id,
            'target': 'self',
        }

    def action_baixar_danfe(self):
        anexo = self._baixar_arquivo('danfe')
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % anexo.id,
            'target': 'self',
        }

    def action_baixar_zip(self):
        """Pacote com XML e DANFE das notas selecionadas.

        É o formato que o contador pede: um arquivo por competência, em vez
        de dezenas de downloads individuais. Notas sem ciência entram só
        com a DANFE, e o relatório final diz quais ficaram incompletas.
        """
        import base64
        import io
        import zipfile

        buffer = io.BytesIO()
        incluidas, faltando, sem_xml = 0, [], []
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            for rec in self:
                algum, tem_xml = False, False
                for tipo in ('xml', 'danfe'):
                    try:
                        anexo = rec._baixar_arquivo(tipo)
                    except UserError:
                        continue
                    except Exception as exc:  # noqa: BLE001
                        _logger.warning(
                            'GZ NF-e: falha ao baixar %s de %s: %s',
                            tipo, rec.chave, exc)
                        continue
                    zf.writestr(anexo.name, anexo.raw)
                    algum = True
                    tem_xml = tem_xml or tipo == 'xml'
                if algum:
                    incluidas += 1
                    # NOTA COM PDF E SEM XML CONTAVA COMO COMPLETA.
                    #
                    # O botão diz "XML + DANFE" e entregava só a DANFE,
                    # sem explicar. A Receita só libera o XML depois da
                    # ciência, e quem baixa para o contador descobre a
                    # falta quando ele reclama — não na hora.
                    if not tem_xml:
                        sem_xml.append(rec)
                else:
                    faltando.append(rec.chave)

        if not incluidas:
            raise UserError(_(
                'Nenhum arquivo pôde ser baixado para as notas '
                'selecionadas. Registre a ciência para liberar os XMLs.'))

        # O NOME DO ARQUIVO CARREGA O AVISO.
        #
        # A ação devolve `act_url` e o navegador baixa direto — não há
        # onde exibir notificação. Pôr "SEM_XML" no nome faz a falta
        # aparecer no momento em que o arquivo é salvo, e de novo quando
        # alguém o abre para mandar ao contador.
        #
        # Alternativa seria devolver notificação e o download num
        # segundo passo, mas isso troca um clique por dois em todo
        # download que está completo — a maioria, depois da ciência.
        sufixo = ''
        if sem_xml:
            sufixo = _('_%s_SEM_XML') % len(sem_xml)
        nome = _('NFe_recebidas_%(data)s%(sufixo)s.zip') % {
            'data': fields.Date.today().strftime('%Y%m%d'),
            'sufixo': sufixo,
        }
        pacote = self.env['ir.attachment'].create({
            'name': nome,
            'datas': base64.b64encode(buffer.getvalue()),
            'mimetype': 'application/zip',
        })
        if faltando:
            _logger.info('GZ NF-e: %s nota(s) sem arquivo no ZIP: %s',
                         len(faltando), ', '.join(faltando[:10]))
        if sem_xml:
            _logger.info(
                'GZ NF-e: %s nota(s) entraram só com a DANFE (sem ciência).',
                len(sem_xml))
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % pacote.id,
            'target': 'self',
        }

    def action_importar_xml(self):
        """Abre o wizard de importação já existente, com o XML desta nota.

        Recusado em nota cancelada: a prévia levaria a um lançamento que
        não deve existir, e o operador só descobriria ao confirmar.

        Reaproveita ``gz.nfe.import.wizard`` inteiro — prévia, conferência
        de titularidade, divergências de cadastro, alertas. O que muda é
        só a origem do arquivo: em vez de o usuário procurar o XML no
        disco, ele vem da Focus.
        """
        self.ensure_one()
        self._gz_exigir_aproveitavel(_('importar o XML'))

        # NFS-e não passa pela prévia: o wizard foi feito para o XML do
        # modelo 55 — conferência de itens, duplicatas, CFOP. Nada disso
        # existe numa nota de serviço, que tem um serviço e um valor.
        #
        # O lançamento direto já traz tudo o que a nota informa, e a
        # conferência que importa (conta contábil, valor) acontece na
        # fatura em rascunho.
        #
        # PELO `action_lancar`, NÃO DIRETO (22/09/2026). O desvio chamava
        # `_lancar_nfse` antes da checagem de `move_id` logo abaixo — e
        # sem as duas travas que o `action_lancar` faz antes: nota desta
        # empresa (`_gz_conferir_destinatario`) e vínculo existente.
        # Clicar "Importar XML" duas vezes numa NFS-e criava DUAS
        # faturas; numa nota de outra filial, criava a fatura na errada.
        if self.tipo_documento == 'nfse':
            return self.action_lancar()
        if self.move_id:
            raise UserError(_(
                'Esta nota já foi lançada na fatura %s.'
            ) % self.move_id.display_name)

        import base64
        anexo = self._baixar_arquivo('xml')

        move = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'company_id': self.company_id.id,
        })
        wizard = self.env['gz.nfe.import.wizard'].create({
            'move_id': move.id,
            'arquivo': base64.b64encode(anexo.raw),
            'arquivo_nome': anexo.name,
            'gz_nfe_recebida_id': self.id,
            'gz_move_provisorio': True,
        })
        wizard.action_analisar()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Importar NF-e %s') % (self.numero or self.chave),
            'res_model': 'gz.nfe.import.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_ignorar(self):
        self.write({'gz_ignorada': True})
        return True

    def action_abrir_fatura(self):
        self.ensure_one()
        if not self.move_id:
            raise UserError(_('Esta nota ainda não foi lançada.'))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
            'target': 'current',
        }


class AccountMoveNfeRecebida(models.Model):
    """Gatilho que faltava para o estado da nota recebida.

    `ondelete='set null'` no `move_id` é restrição do Postgres: ao
    excluir a fatura, o banco zera a coluna por SQL e o ORM não
    participa. O `@api.depends('move_id')` nunca dispara, e o
    `estado_lancamento` fica 'lancada' com `move_id` vazio.

    Foi exatamente o que aconteceu com a nota 22892 depois da primeira
    correção: o compute estava certo, e faltava quem o chamasse.
    """

    _inherit = 'account.move'

    def unlink(self):
        # Guarda as notas ANTES de apagar: depois do unlink o vínculo já
        # foi zerado e não há como descobrir quais recalcular.
        Recebida = self.env.get('gz.nfe.recebida')
        notas = Recebida.sudo().search(
            [('move_id', 'in', self.ids)]) if Recebida is not None else None

        resultado = super().unlink()

        if notas:
            # `move_id` já está NULL no banco; invalidar força o ORM a
            # reler e o compute a rodar com o valor real.
            notas.invalidate_recordset(['move_id', 'estado_lancamento'])
            notas.modified(['move_id'])
            _logger.info(
                'GZ NF-e recebida: %s nota(s) liberada(s) pela exclusão '
                'da fatura.', len(notas))
        return resultado
