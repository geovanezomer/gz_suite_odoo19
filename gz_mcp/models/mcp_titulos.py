# -*- coding: utf-8 -*-
"""
Ferramentas MCP de contas a pagar e receber.

Expõem o Odoo pela ótica do **título**, não do lançamento contábil: a unidade
de trabalho é a ``account.move.line`` de conta a receber/pagar, com vencimento
e saldo em aberto — que é o objeto primário nos sistemas financeiros
brasileiros.

``titulo_baixar`` cobre o caso que mais gera atrito no Odoo nativo: dar baixa
com juros, multa, desconto ou tarifa, gerando a contrapartida na conta certa
em vez de deixar diferença pendurada.
"""
import logging
from datetime import timedelta

from odoo import _, fields, models
from odoo.tools import float_compare
from odoo.fields import Command
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)

# Faixas de aging usadas nos relatórios brasileiros de posição de carteira.
FAIXAS_AGING = (
    ('a_vencer', 'A vencer'),
    ('vence_hoje', 'Vence hoje'),
    ('venc_1_15', 'Vencido 1-15 dias'),
    ('venc_16_30', 'Vencido 16-30 dias'),
    ('venc_31_60', 'Vencido 31-60 dias'),
    ('venc_61_90', 'Vencido 61-90 dias'),
    ('venc_90_mais', 'Vencido +90 dias'),
)


class AiToolTitulos(models.Model):
    _inherit = 'ai.tool'

    # ==================================================================
    # titulos_listar
    # ==================================================================
    @gz_mcp_tool('titulos_listar')
    def _gz_titulos_listar(self, params):
        """Lista títulos em aberto (a pagar ou a receber) com aging."""
        tipo = (params.get('tipo') or 'receber').lower()
        if tipo not in ('receber', 'pagar', 'ambos'):
            raise UserError(_("tipo deve ser 'receber', 'pagar' ou 'ambos'."))

        tipos_conta = {
            'receber': ['asset_receivable'],
            'pagar': ['liability_payable'],
            'ambos': ['asset_receivable', 'liability_payable'],
        }[tipo]

        hoje = fields.Date.context_today(self)
        # company_id explícito, mesmo com a ir.rule nativa do account.move
        # já filtrando. Motivo: o resultado desta ferramenta vira número
        # numa conversa — "você tem R$ 340 mil a receber" —, e número de
        # empresa errada é pior que erro, porque parece resposta.
        dominio = [
            ('account_id.account_type', 'in', tipos_conta),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('amount_residual', '!=', 0),
            ('company_id', 'in', self._gz_empresas_da_chamada().ids),
        ]

        if params.get('partner_id'):
            dominio.append(('partner_id', '=', params['partner_id']))
        if params.get('vencimento_de'):
            dominio.append(('date_maturity', '>=', params['vencimento_de']))
        if params.get('vencimento_ate'):
            dominio.append(('date_maturity', '<=', params['vencimento_ate']))
        if params.get('somente_vencidos'):
            dominio.append(('date_maturity', '<', hoje))
        if params.get('vence_em_dias') is not None:
            limite = hoje + timedelta(days=int(params['vence_em_dias']))
            dominio += [('date_maturity', '>=', hoje), ('date_maturity', '<=', limite)]

        AML = self._gz_env('account.move.line')
        linhas = AML.search(
            dominio,
            limit=int(params.get('limit') or 100),
            order='date_maturity asc, id asc',
        )

        titulos, resumo_faixas = [], {chave: {'quantidade': 0, 'valor': 0.0}
                                      for chave, _rotulo in FAIXAS_AGING}
        total = 0.0
        for aml in linhas:
            residual = float(aml.amount_residual)
            faixa, dias = self._gz_faixa_aging(aml.date_maturity, hoje)
            resumo_faixas[faixa]['quantidade'] += 1
            resumo_faixas[faixa]['valor'] = round(
                resumo_faixas[faixa]['valor'] + abs(residual), 2
            )
            total += abs(residual)
            titulos.append({
                'move_line_id': aml.id,
                'move_id': aml.move_id.id,
                # A empresa vai em cada linha, não só no cabeçalho: numa
                # lista consolidada, saber que o total é de três empresas
                # não diz de qual é o título que vence amanhã.
                'empresa': aml.company_id.name,
                'company_id': aml.company_id.id,
                'documento': aml.move_id.name,
                'referencia': aml.move_id.ref or '',
                'parceiro': aml.partner_id.display_name or '',
                'partner_id': aml.partner_id.id,
                'emissao': str(aml.move_id.invoice_date or aml.date or ''),
                'vencimento': str(aml.date_maturity) if aml.date_maturity else '',
                'dias_vencido': dias if dias > 0 else 0,
                'dias_a_vencer': -dias if dias < 0 else 0,
                'faixa': faixa,
                'valor_original': abs(float(aml.balance)),
                'valor_aberto': abs(residual),
                'natureza': ('receber'
                             if aml.account_id.account_type == 'asset_receivable'
                             else 'pagar'),
            })

        return {
            # Identificação da empresa no TOPO. Numa base multiempresa,
            # "de qual empresa é este número?" é a primeira pergunta — e
            # resposta sem ela é resposta que o leitor completa sozinho,
            # normalmente com a suposição errada.
            **self._gz_bloco_empresas(),
            'tipo': tipo,
            'data_referencia': str(hoje),
            'quantidade': len(titulos),
            'valor_total_aberto': round(total, 2),
            'aging': {
                chave: dict(resumo_faixas[chave], rotulo=rotulo)
                for chave, rotulo in FAIXAS_AGING
            },
            'titulos': titulos,
        }

    def _gz_faixa_aging(self, vencimento, hoje):
        """Classifica um vencimento numa faixa de aging. Retorna (faixa, dias)."""
        if not vencimento:
            return 'a_vencer', -9999
        dias = (hoje - vencimento).days
        if dias < 0:
            return 'a_vencer', dias
        if dias == 0:
            return 'vence_hoje', 0
        if dias <= 15:
            return 'venc_1_15', dias
        if dias <= 30:
            return 'venc_16_30', dias
        if dias <= 60:
            return 'venc_31_60', dias
        if dias <= 90:
            return 'venc_61_90', dias
        return 'venc_90_mais', dias

    # ==================================================================
    # titulo_baixar
    # ==================================================================
    @gz_mcp_tool('titulo_baixar')
    def _gz_titulo_baixar(self, params):
        """Baixa um título pelo valor de face e lança encargos à parte.

        Arquitetura, e a razão dela:

        O ``account.payment.register`` raciocina sobre a **fatura**, não sobre
        a parcela. Ao receber valor de face + juros ele aplica o excedente na
        parcela seguinte, transformando encargo em pagamento antecipado — o
        que corrompe a carteira de uma nota parcelada.

        Aqui o fluxo é separado, como nos sistemas financeiros brasileiros:

        1. Cria um pagamento pelo **valor de face** da(s) parcela(s) alvo.
        2. Concilia esse pagamento **contra as linhas exatas** indicadas, em
           vez de deixar o Odoo escolher pela ordem de vencimento.
        3. Lança juros/multa/desconto/tarifa num **lançamento contábil
           próprio**, contra a conta de resultado — porque encargo é fato
           novo, não parte do título.
        """
        move_id = params.get('move_id')
        if not move_id:
            raise UserError(_('Informe move_id (a fatura a ser baixada).'))

        Move = self._gz_env('account.move', 'update')
        move = Move.browse(move_id)
        if not move.exists():
            raise UserError(_('Fatura %s não encontrada.') % move_id)
        # #2 (06/09/2026): nota de origem cancelada → não paga.
        if hasattr(move, "_gz_recusar_se_nota_cancelada"):
            move._gz_recusar_se_nota_cancelada()
        if hasattr(move, "_gz_recusar_se_repasse_divergente"):
            move._gz_recusar_se_repasse_divergente()
        if move.state != 'posted':
            raise UserError(_(
                'A fatura %s está em %s. Só é possível baixar faturas lançadas.'
            ) % (move.name, move.state))

        # ---- 1. Determina as parcelas alvo -----------------------------
        abertas = move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term'
            and not l.reconciled and l.amount_residual
        )
        if not abertas:
            raise UserError(_('A fatura %s não tem parcelas em aberto.') % move.name)

        if params.get('move_line_id'):
            alvo = abertas.filtered(lambda l: l.id == params['move_line_id'])
            if not alvo:
                raise UserError(_(
                    'A parcela %s não está entre as parcelas em aberto da '
                    'fatura %s. Em aberto: %s'
                ) % (params['move_line_id'], move.name,
                     ', '.join('%s (id %s)' % (l.name, l.id) for l in abertas)))
        else:
            alvo = abertas

        # amount_residual é expresso na moeda da EMPRESA;
        # amount_residual_currency, na moeda do documento. O pagamento é
        # criado com currency_id = moeda da fatura, então usar o primeiro
        # numa fatura em moeda estrangeira produz um valor errado pelo fator
        # da taxa de câmbio — sem erro, sem aviso.
        moeda_estrangeira = move.currency_id != move.company_id.currency_id
        if moeda_estrangeira:
            base = round(sum(abs(float(l.amount_residual_currency))
                             for l in alvo), 2)
        else:
            base = round(sum(abs(float(l.amount_residual)) for l in alvo), 2)

        juros = float(params.get('juros') or 0.0)
        multa = float(params.get('multa') or 0.0)
        desconto = float(params.get('desconto') or 0.0)
        tarifa = float(params.get('tarifa') or 0.0)
        encargos = round(juros + multa - desconto + tarifa, 2)

        # ---- valor_pago: recusa a divergência, salvo baixa parcial ------
        #
        # Este parâmetro está no input_schema da ferramenta, descrito como
        # "Valor efetivamente pago" — e era atribuído e nunca mais lido. O
        # assistente não inventava o parâmetro: seguia o contrato publicado,
        # e o contrato mentia.
        #
        # Cenário real: "o cliente pagou R$ 950 do boleto de R$ 1.000, com
        # R$ 30 de juros". O título baixava pelos R$ 1.000 integrais e
        # fechava como quitado. R$ 80 sumiam sem erro, sem log e sem
        # sintoma, até aparecerem na conciliação bancária semanas depois.
        #
        # "O cliente pagou menos" e "os números não fecham" são eventos
        # diferentes. Baixa parcial é decisão financeira — deixa residual
        # em aberto, muda o aging, entra no fluxo projetado — e não deve
        # acontecer porque um número foi inferido de uma frase. Então: a
        # divergência é recusada, e o caso legítimo exige ato deliberado.
        esperado = round(base + encargos, 2)
        valor_pago = params.get('valor_pago')
        baixa_parcial = bool(params.get('baixa_parcial'))

        if valor_pago is None:
            valor_pago = esperado
        else:
            valor_pago = round(float(valor_pago), 2)
            # `float_compare` com a precisão da MOEDA, e não `>= 0.01`.
            #
            # O limiar fixo assume duas casas. Funciona no real, mas é
            # uma suposição escrita em código que decide se uma baixa é
            # aceita — e o valor vem de aritmética de ponto flutuante,
            # onde 0.1 + 0.2 não é 0.3. Numa fatura em moeda com três
            # casas, ou numa soma de muitas parcelas, o `>=` cru aceita
            # ou recusa pelo motivo errado.
            #
            # `float_compare` é a ferramenta do Odoo para exatamente
            # isso, e devolve -1, 0 ou 1 — aqui interessa "diferente de
            # zero".
            diferente = float_compare(
                valor_pago, esperado,
                precision_rounding=move.currency_id.rounding or 0.01)
            if diferente and not baixa_parcial:
                raise UserError(_(
                    'O valor pago informado (%(pago).2f) não fecha com o '
                    'título.\n\n'
                    'Valor de face: %(base).2f\n'
                    'Encargos informados: %(encargos).2f\n'
                    'Total esperado: %(esperado).2f\n'
                    'Diferença: %(dif).2f\n\n'
                    'Se faltam encargos (juros, multa, tarifa) ou desconto '
                    'que expliquem a diferença, informe-os.\n'
                    'Se o pagamento foi mesmo parcial e o restante deve '
                    'continuar em aberto, repita com baixa_parcial=true.'
                ) % {'pago': valor_pago, 'base': base, 'encargos': encargos,
                     'esperado': esperado,
                     'dif': round(valor_pago - esperado, 2)})

        # Na baixa parcial, o pagamento cobre apenas o que sobrou depois
        # dos encargos — o restante do título permanece na carteira.
        if baixa_parcial:
            base_pagamento = round(valor_pago - encargos, 2)
            if base_pagamento <= 0:
                raise UserError(_(
                    'O valor pago (%(pago).2f) não cobre nem os encargos '
                    '(%(encargos).2f). Verifique os números.'
                ) % {'pago': valor_pago, 'encargos': encargos})
        else:
            base_pagamento = base

        data = params.get('data') or fields.Date.context_today(self)
        journal = self._gz_diario_pagamento(params.get('journal_id'))

        # ---- 2. Pagamento pelo valor de face ---------------------------
        recebivel = alvo[0].account_id.account_type == 'asset_receivable'
        # ---- Alçada -----------------------------------------------------
        # Verificada aqui, DEPOIS de todos os cálculos e ANTES de gravar
        # qualquer coisa: assim a tarefa de aprovação carrega os números
        # reais (valor de face, encargos, desembolso), e não uma estimativa.
        self._gz_verificar_alcada(
            base_pagamento + encargos,
            _('Baixa do título %s') % move.name,
            documento=move,
            detalhes={
                _('Título'): move.name,
                _('Parceiro'): move.partner_id.display_name,
                _('Valor de face'): '%.2f' % base,
                _('Encargos'): '%.2f' % encargos,
                _('Desembolso'): '%.2f' % (base_pagamento + encargos),
            },
        )

        # ---- 3. Baixa ---------------------------------------------------
        #
        # CAMINHO PRINCIPAL: o assistente nativo, com o encargo como
        # write-off no MESMO lançamento — pela conta transitória, e
        # cancelável de uma vez. Ver `_gz_registrar_pagamento`.
        #
        # `conta_diferenca_id` explícito continua vencendo; sem ele, a
        # conta vem da natureza do encargo.
        conta_wo = params.get('conta_diferenca_id')
        if encargos and not conta_wo:
            componentes = self._gz_componentes_por_natureza(
                juros, multa, desconto, tarifa, recebivel)
            # Uma conta só no write-off: o assistente nativo aceita UM
            # destino. Com mais de uma natureza, o caminho de reserva
            # (lançamento separado) é o único que separa — e é por isso
            # que ele continua existindo.
            if len(componentes) == 1:
                conta_wo, _especifica = self._gz_conta_por_natureza(
                    componentes[0][0], recebivel)
            else:
                conta_wo = None

        # O nativo SÓ quando é seguro (26/09/2026): título com UMA parcela
        # em aberto, baixada INTEIRA. Fora disso ele reintroduzia os dois
        # defeitos que o caminho de reserva existe para evitar:
        #   * baixa parcial com juros QUITAVA o título — o saldo em aberto
        #     sumia como se fosse encargo;
        #   * juros numa parcela AMORTIZAVAM a parcela seguinte, que ficava
        #     paga sem ninguém ter pago.
        # Ele também só recebe `alvo[:1]`: com mais de uma parcela, não
        # enxergaria as demais.
        nativo_seguro = (not baixa_parcial and len(abertas) == 1
                         and alvo == abertas)
        pagamento = usou_nativo = None
        if encargos and conta_wo and nativo_seguro:
            pagamento, usou_nativo = self._gz_registrar_pagamento(
                alvo[:1], journal, base_pagamento, data,
                params.get('historico') or move.name,
                encargos=encargos, conta_encargos=conta_wo,
                rotulo_encargos=self._gz_rotulo_diferenca(
                    juros, multa, desconto, tarifa,
                    params.get('historico')),
            )

        if not usou_nativo:
            # RESERVA: pagamento próprio + encargo em lançamento
            # separado. Continua correto, e é o caminho quando há mais de
            # uma natureza de encargo ou quando o assistente nativo não
            # respondeu.
            pagamento = self._gz_criar_pagamento(
                move, journal, base_pagamento, data, recebivel,
                params.get('historico') or move.name,
            )
        else:
            # O nativo já conciliou e já lançou o encargo. Devolver aqui
            # evita refazer as duas coisas — e refazer a conciliação
            # sobre um título já quitado é o que produziria o erro
            # "linha já conciliada" num fluxo que deu certo.
            move.invalidate_recordset(
                ['amount_residual', 'payment_state', 'line_ids'])
            return self._gz_resultado_baixa(
                move, alvo, pagamento, base, encargos, juros, multa,
                desconto, tarifa, base_pagamento, data,
                baixa_parcial=baixa_parcial,
                lancamento_encargos={'lancado': True,
                                     'no_mesmo_lancamento': True,
                                     'conta': conta_wo},
                via_nativo=True)

        # ---- 4. Concilia contra as linhas exatas -----------------------
        conciliacao = self._gz_conciliar_pagamento(pagamento, alvo)
        if not conciliacao.get('conciliado'):
            # Levantar, e não devolver o motivo aninhado sob sucesso: True.
            #
            # Sem exceção a transação COMMITA o estado parcial — pagamento
            # postado e solto, título ainda aberto — e o retorno afirma
            # sucesso, que o assistente resume ao usuário como "baixa
            # concluída". Levantando, o cursor reverte e não sobra nada.
            raise UserError(_(
                'O pagamento foi criado mas não pôde ser conciliado com o '
                'título, então a operação foi desfeita.\n\n'
                'Motivo: %(motivo)s\n\n'
                'Nada foi gravado. Ajuste a configuração indicada e tente '
                'de novo.'
            ) % {'motivo': conciliacao.get('motivo') or 'não informado'})

        # ---- 4. Encargos em lançamento próprio -------------------------
        lancamento_encargos = False
        if encargos:
            lancamento_encargos = self.with_context(
                gz_conta_explicita=bool(params.get('conta_diferenca_id')),
            )._gz_lancar_encargos(
                move, journal, encargos, data,
                params.get('conta_diferenca_id'),
                self._gz_rotulo_diferenca(juros, multa, desconto, tarifa,
                                          params.get('historico')),
                recebivel=recebivel,
                componentes=self._gz_componentes_por_natureza(
                    juros, multa, desconto, tarifa, recebivel),
            )
            if not lancamento_encargos.get('lancado'):
                # Pior que a falha de conciliação, porque fica consistente
                # na aparência: o título baixou pelo valor de face,
                # payment_state vira 'paid', e o encargo simplesmente não
                # existe na contabilidade. Nada em tela indica que faltou.
                #
                # _gz_conta_encargos já tomou a decisão certa neste mesmo
                # fluxo — recusar em vez de errar em silêncio. Aqui era o
                # oposto.
                raise UserError(_(
                    'A baixa foi desfeita: os encargos de %(valor).2f não '
                    'puderam ser lançados.\n\n'
                    'Motivo: %(motivo)s\n\n'
                    'Baixar o título pelo valor de face e perder o encargo '
                    'deixaria o resultado do período errado sem nenhum '
                    'sintoma. Nada foi gravado.'
                ) % {'valor': encargos,
                     'motivo': lancamento_encargos.get('motivo')
                     or 'não informado'})

        return self._gz_resultado_baixa(
            move, alvo, pagamento, base, encargos, juros, multa,
            desconto, tarifa, base_pagamento, data,
            baixa_parcial=baixa_parcial, conciliacao=conciliacao,
            lancamento_encargos=lancamento_encargos)

    def _gz_resultado_baixa(self, move, alvo, pagamento, base, encargos,
                            juros, multa, desconto, tarifa,
                            base_pagamento, data, baixa_parcial=False,
                            conciliacao=None, lancamento_encargos=False,
                            via_nativo=False):
        """O retorno da baixa, igual pelos dois caminhos.

        Extraído para que o caminho nativo e o de reserva devolvam a
        MESMA estrutura — duas montagens do mesmo dicionário divergiriam
        na primeira alteração, e quem consome a ferramenta veria campos
        aparecerem e sumirem conforme o encargo tivesse uma ou mais
        naturezas.

        `via_nativo` diz por onde passou. Quando é True, o encargo está
        DENTRO do lançamento do pagamento e `pagamento_cancelar` desfaz
        tudo junto; quando é False, há um lançamento separado a estornar.
        A diferença muda o que o operador precisa fazer, então ela vai
        explícita no retorno, e não deduzida.
        """
        move.invalidate_recordset(['amount_residual', 'payment_state', 'line_ids'])
        restantes = move.line_ids.filtered(
            lambda l: l.display_type == 'payment_term'
            and not l.reconciled and l.amount_residual
        )
        return {
            'sucesso': True,
            # Por onde a baixa passou. O assistente nativo resolve o
            # encargo no mesmo lançamento, pela conta transitória; o
            # caminho de reserva lança à parte, direto no banco.
            'via': 'assistente nativo' if via_nativo
            else 'pagamento próprio + lançamento de encargos',
            'fatura': {
                'id': move.id,
                'numero': move.name,
                'saldo_atual': abs(float(move.amount_residual)),
                'situacao': move.payment_state,
            },
            'baixa_parcial': baixa_parcial,
            'pagamento': {
                'id': pagamento.id,
                'numero': pagamento.name,
                'valor_face': base,
                'valor_pago_principal': base_pagamento,
                'data': str(data),
                # No caminho nativo o assistente concilia por dentro; não
                # há um resultado próprio a reportar, e dizer isso é mais
                # honesto que devolver um dicionário vazio.
                'conciliacao': conciliacao if conciliacao is not None
                else {'conciliado': True,
                      'por': 'assistente nativo do Odoo'},
            },
            'encargos': {
                'total': encargos,
                'juros': juros,
                'multa': multa,
                'desconto': desconto,
                'tarifa': tarifa,
                'lancamento_id': lancamento_encargos,
            } if encargos else False,
            'desembolso_total': round(base_pagamento + encargos, 2),
            'parcelas_baixadas': [{
                'move_line_id': l.id, 'parcela': l.name,
                'vencimento': str(l.date_maturity) if l.date_maturity else '',
                'valor': abs(float(l.balance)),
            } for l in alvo],
            'parcelas_ainda_abertas': [{
                'move_line_id': l.id, 'parcela': l.name,
                'vencimento': str(l.date_maturity) if l.date_maturity else '',
                'saldo': abs(float(l.amount_residual)),
            } for l in restantes],
            'observacao': (
                'Se algo saiu errado, use pagamento_cancelar com o id do '
                'pagamento para desfazer.'
                + ('' if via_nativo else
                   ' O lançamento de encargos é separado e precisa ser '
                   'estornado à parte com move_estornar.')
            ),
        }

    def _gz_diario_pagamento(self, journal_id=None):
        Journal = self._gz_env('account.journal')
        if journal_id:
            journal = Journal.browse(journal_id)
            if not journal.exists():
                raise UserError(_('Diário %s não encontrado.') % journal_id)
            return journal
        journal = Journal.search([('type', 'in', ('bank', 'cash'))], limit=1)
        if not journal:
            raise UserError(_('Nenhum diário de banco/caixa encontrado. '
                              'Informe journal_id.'))
        return journal

    def _gz_registrar_pagamento(self, alvo, journal, valor, data, memo,
                                encargos=0.0, conta_encargos=None,
                                rotulo_encargos=None):
        """Baixa pelo assistente NATIVO, com o encargo como write-off.

        **O que isto resolve, e que o caminho anterior não resolvia.**

        A versão anterior criava o `account.payment` à mão, postava, e
        depois conciliava contra as linhas — e lançava o encargo num
        documento SEPARADO, direto na conta contábil do banco. Três
        consequências:

        1. **O encargo pulava a conta transitória.** O pagamento passa
           pela conta pendente do diário (é por isso que fica
           `in_process`); o encargo caía direto no banco. Na conciliação,
           a linha de extrato de R$ 615 encontrava R$ 600 na transitória
           e R$ 15 já contabilizados fora do circuito — e o operador
           fechava com um ajuste manual, todo mês, em cada título com
           juros.

        2. **Os dois registros não tinham vínculo.** `pagamento_cancelar`
           desfazia o pagamento e AVISAVA que o encargo precisava ser
           estornado à parte.

        3. **O sentido do encargo era decidido por nós**, e errou por
           anos no lado do recebível.

        `account.payment.register` é o assistente que o próprio Odoo usa
        no botão "Registrar pagamento". Com
        `payment_difference_handling='reconcile'`, ele baixa o título
        pelo valor de face, manda a diferença para a conta de write-off
        e concilia — **num lançamento só**, pela transitória, cancelável
        de uma vez.

        **Os vals são montados a partir de `_fields`.** É o padrão da
        casa para API que varia entre versões: campo ausente é ignorado
        em vez de derrubar a ferramenta. Aqui isso importa mais que o
        normal, porque este é o caminho por onde passa todo dinheiro.

        Devolve `(pagamento, usou_nativo)`. A segunda informação vai para
        o retorno da ferramenta: quando o caminho nativo não estiver
        disponível, quem lê precisa saber que o encargo foi para um
        lançamento separado — senão procura na conciliação e não acha.
        """
        Registrar = self.env.get('account.payment.register')
        if Registrar is None:
            return None, False

        campos = Registrar._fields
        vals = {}
        candidatos = {
            'amount': abs(valor) + abs(encargos) if encargos else abs(valor),
            'payment_date': data,
            'journal_id': journal.id,
            'communication': memo,
        }
        for chave, valor_campo in candidatos.items():
            if chave in campos:
                vals[chave] = valor_campo

        # WRITE-OFF: a diferença entre o que se paga e o valor de face
        # do título vai para a conta de resultado, no MESMO lançamento.
        if encargos and conta_encargos and 'payment_difference_handling' in campos:
            vals['payment_difference_handling'] = 'reconcile'
            if 'writeoff_account_id' in campos:
                vals['writeoff_account_id'] = conta_encargos
            if 'writeoff_label' in campos:
                vals['writeoff_label'] = (rotulo_encargos or memo or '')[:64]

        assistente = Registrar.with_context(
            active_model='account.move',
            active_ids=alvo.move_id.ids,
            active_id=alvo.move_id[:1].id,
        ).create(vals)

        # `_create_payments()` DEVOLVE o recordset criado — é o que a
        # emissão rápida e os testes da suíte usam. A versão anterior
        # chamava `action_create_payments()` (que devolve uma action,
        # não o registro) e adivinhava o pagamento pelo "maior id
        # depois do meu". Com workers=2 no VPS, dois operadores
        # baixando título ao mesmo tempo podiam trocar de pagamento:
        # A pegava o de B, conciliava o título errado, e o extrato
        # fechava com fantasma. Corrigido em 06/09/2026.
        pagamento = assistente._create_payments()
        return pagamento[:1], bool(pagamento)

    def _gz_criar_pagamento(self, move, journal, valor, data, recebivel, memo):
        """Cria e posta o pagamento pelo valor de face, sem auto-conciliar.

        **Caminho de RESERVA** desde 29/08/2026. O principal é
        `_gz_registrar_pagamento`, que usa o assistente nativo e resolve
        o encargo no mesmo lançamento. Este fica para o caso de o
        `account.payment.register` não responder — base sem o módulo, ou
        assinatura mudada numa versão futura.

        Manter os dois tem custo, e é deliberado: trocar o caminho por
        onde passa todo dinheiro sem rede de segurança seria apostar que
        a API não muda. Ela já mudou três vezes nesta base.
        """
        Payment = self._gz_env('account.payment', 'create')
        vals = {
            'payment_type': 'inbound' if recebivel else 'outbound',
            'partner_type': 'customer' if recebivel else 'supplier',
            'partner_id': move.commercial_partner_id.id,
            'amount': abs(valor),
            'date': data,
            'journal_id': journal.id,
            'memo': memo,
            'currency_id': move.currency_id.id,
        }
        pagamento = Payment.create(vals)
        pagamento.action_post()
        return pagamento

    def _gz_conciliar_pagamento(self, pagamento, linhas_alvo):
        """Concilia o pagamento contra as linhas indicadas, e só contra elas."""
        conta = linhas_alvo[0].account_id
        contrapartida = pagamento.move_id.line_ids.filtered(
            lambda l: l.account_id == conta and not l.reconciled
        )
        if not contrapartida:
            # O pagamento pode usar conta transitória diferente da do título.
            contrapartida = pagamento.move_id.line_ids.filtered(
                lambda l: l.account_id.account_type in
                ('asset_receivable', 'liability_payable') and not l.reconciled
            )
        if not contrapartida:
            return {'conciliado': False,
                    'motivo': 'Linha de contrapartida do pagamento não localizada'}
        if contrapartida[0].account_id != conta:
            return {
                'conciliado': False,
                'motivo': 'O pagamento usa a conta %s e o título a conta %s. '
                          'Concilie manualmente ou ajuste a conta pendente do '
                          'diário.' % (contrapartida[0].account_id.code, conta.code),
            }
        try:
            (contrapartida + linhas_alvo).reconcile()
        except Exception as exc:  # noqa: BLE001
            return {'conciliado': False, 'motivo': str(exc)}
        return {'conciliado': True,
                'linhas': (contrapartida + linhas_alvo).ids}

    def _gz_componentes_por_natureza(self, juros, multa, desconto, tarifa,
                                     recebivel):
        """Cada parcela do encargo com a sua natureza contábil.

        **O defeito que isto fecha.** A ferramenta recebia juros, multa,
        desconto e tarifa separados e somava tudo num número só, que ia
        para UMA conta. Juros RECEBIDOS (receita financeira) e tarifa
        PAGA (despesa bancária) são naturezas opostas: com sinais
        contrários na mesma conta, elas se ANULAVAM, e o lançamento saía
        menor que cada parcela. O resultado do período ficava errado sem
        nenhum sintoma em tela.

        Devolve lista de `(natureza, valor_com_sinal)`, onde o sinal
        segue a convenção do método que lança: positivo é o que aumenta
        o desembolso, negativo o que reduz.

        Tarifa é SEMPRE despesa bancária, dos dois lados — o banco cobra
        de quem paga e de quem recebe.
        """
        componentes = []
        financeiro = (juros or 0.0) + (multa or 0.0)
        if financeiro:
            componentes.append((
                'juros_recebido' if recebivel else 'juros_pago', financeiro))
        if desconto:
            componentes.append((
                'desconto_concedido' if recebivel else 'desconto_obtido',
                -abs(desconto)))
        if tarifa:
            componentes.append(('tarifa', tarifa))
        return componentes

    def _gz_lancar_encargos(self, move, journal, encargos, data, conta_id,
                            rotulo, recebivel=False, componentes=None):
        """Lança juros/multa/desconto num lançamento contábil próprio.

        Encargo não integra o título: é despesa (ou receita) financeira do
        período em que ocorreu. Misturá-lo ao valor do título distorce tanto
        a carteira quanto o resultado.
        """
        conta_banco = journal.default_account_id
        if not conta_banco:
            return {'lancado': False,
                    'motivo': 'O diário %s não tem conta padrão.' % journal.name}
        if not conta_id:
            # Levanta UserError com instrução se não estiver configurado —
            # melhor recusar que lançar na conta errada.
            conta_id = self._gz_conta_encargos(recebivel, journal.company_id)
        Move = self._gz_env('account.move', 'create')

        # ── UMA LINHA POR NATUREZA, quando há conta para ela ───────────
        #
        # `conta_diferenca_id` explícito na chamada vence tudo: quem
        # informou a conta decidiu, e a separação automática não pode
        # sobrepor isso.
        linhas_resultado = []
        naturezas_usadas = {}
        if componentes and not self.env.context.get('gz_conta_explicita'):
            for natureza, parcela in componentes:
                if not parcela:
                    continue
                conta_nat, especifica = self._gz_conta_por_natureza(
                    natureza, recebivel, journal.company_id)
                naturezas_usadas[natureza] = {
                    'conta': conta_nat, 'valor': parcela,
                    'conta_propria': especifica,
                }
                # Cada parcela tem o SEU sentido, derivado do próprio
                # sinal — não do sinal da soma. É o que impede juros
                # recebidos e tarifa paga de se cancelarem.
                despesa_parcela = ((parcela < 0) if recebivel
                                   else (parcela > 0))
                linhas_resultado.append(Command.create({
                    'account_id': conta_nat,
                    'partner_id': move.commercial_partner_id.id,
                    'name': '%s — %s' % (rotulo, natureza.replace('_', ' ')),
                    'debit': abs(parcela) if despesa_parcela else 0.0,
                    'credit': 0.0 if despesa_parcela else abs(parcela),
                }))
        valor = abs(encargos)
        # O SENTIDO depende da natureza do título, não só do sinal do
        # encargo. `recebivel` escolhia apenas a CONTA — o sentido ficava
        # sempre o do pagável, e o banco errava por DUAS VEZES o valor do
        # encargo, em silêncio.
        #
        # PAGÁVEL (nós pagamos):
        #   encargos > 0 → juros/multa PAGOS: despesa, debita resultado e
        #                  credita banco (saiu mais dinheiro).
        #   encargos < 0 → desconto OBTIDO: debita banco, credita resultado.
        #
        # RECEBÍVEL (nos pagam) — o espelho:
        #   encargos > 0 → juros/multa RECEBIDOS: receita, DEBITA banco
        #                  (entrou mais dinheiro) e credita resultado.
        #   encargos < 0 → desconto CONCEDIDO: credita banco, debita
        #                  resultado.
        #
        # Passou despercebido porque o único teste de recebível conferia
        # qual CONTA foi usada, não o débito e o crédito.
        despesa = (encargos < 0) if recebivel else (encargos > 0)
        vals = {
            'journal_id': journal.id,
            'date': data,
            'ref': '%s — %s' % (rotulo, move.name),
            'line_ids': (linhas_resultado or [
                Command.create({
                    'account_id': conta_id,
                    'partner_id': move.commercial_partner_id.id,
                    'name': rotulo,
                    'debit': valor if despesa else 0.0,
                    'credit': 0.0 if despesa else valor,
                }),
            ]) + [
                Command.create({
                    'account_id': conta_banco.id,
                    'partner_id': move.commercial_partner_id.id,
                    'name': rotulo,
                    'debit': 0.0 if despesa else valor,
                    'credit': valor if despesa else 0.0,
                }),
            ],
        }
        try:
            lancamento = Move.create(vals)
            lancamento.action_post()
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ MCP: falha ao lançar encargos: %s', exc)
            return {'lancado': False, 'motivo': str(exc)}
        return {'lancado': True, 'move_id': lancamento.id,
                'numero': lancamento.name, 'valor': encargos,
                'conta': conta_id,
                # `naturezas` vazio significa que tudo caiu na conta
                # genérica — quem lê precisa saber, senão procura a
                # separação no balancete e não encontra.
                'naturezas': naturezas_usadas,
                'separado_por_natureza': bool(naturezas_usadas)}

    @gz_mcp_tool('pagamento_cancelar')
    def _gz_pagamento_cancelar(self, params):
        """Cancela um pagamento, desfazendo a conciliação e reabrindo o título.

        É o caminho correto para desfazer uma baixa errada — estornar o
        lançamento do pagamento cria um crédito solto em vez de devolver a
        parcela à carteira.
        """
        payment_id = params.get('payment_id')
        if not payment_id:
            raise UserError(_('Informe payment_id.'))
        Payment = self._gz_env('account.payment', 'update')
        pagamento = Payment.browse(payment_id)
        if not pagamento.exists():
            raise UserError(_('Pagamento %s não encontrado.') % payment_id)

        faturas = pagamento.reconciled_invoice_ids | pagamento.reconciled_bill_ids
        try:
            if hasattr(pagamento, 'action_draft'):
                pagamento.action_draft()
            if params.get('apagar'):
                pagamento.unlink()
            elif hasattr(pagamento, 'action_cancel'):
                pagamento.action_cancel()
        except Exception as exc:  # noqa: BLE001
            raise UserError(_(
                'Falha ao cancelar o pagamento: %s'
            ) % exc) from exc

        resultado = []
        for fatura in faturas:
            fatura.invalidate_recordset(['amount_residual', 'payment_state'])
            resultado.append({
                'move_id': fatura.id,
                'numero': fatura.name,
                'saldo_atual': abs(float(fatura.amount_residual)),
                'situacao': fatura.payment_state,
            })
        return {
            'sucesso': True,
            'pagamento_id': payment_id,
            'apagado': bool(params.get('apagar')),
            'faturas_reabertas': resultado,
            'observacao': (
                'Baixas feitas pelo assistente nativo trazem o encargo '
                'DENTRO do lançamento do pagamento — cancelar já desfaz '
                'tudo. Baixas pelo caminho de reserva (mais de uma '
                'natureza de encargo) têm lançamento separado, que '
                'precisa ser estornado à parte com move_estornar. O '
                'campo `via` do retorno de titulo_baixar diz qual foi.'
            ),
        }

    # Chaves de ir.config_parameter que guardam as contas de encargos.
    PARAM_ENCARGOS_PAGAR = 'gz_mcp.conta_encargos_pagar'
    PARAM_ENCARGOS_RECEBER = 'gz_mcp.conta_encargos_receber'

    # ENCARGOS POR NATUREZA.
    #
    # **O defeito que dois parâmetros escondiam.** Juros RECEBIDOS e
    # tarifa PAGA são naturezas opostas — receita financeira e despesa
    # bancária — e caíam na MESMA conta com sinais contrários. Numa
    # baixa com os dois, eles se ANULAVAM: o lançamento saía menor que
    # cada parcela, e o resultado do período ficava errado sem nenhum
    # sintoma.
    #
    # Quatro destinos resolvem, e a escolha de qual usar é do CÓDIGO,
    # não do operador: ele informa juros, multa, desconto e tarifa
    # separadamente, e cada um já sabe o que é.
    #
    # Os parâmetros antigos continuam válidos como RESERVA — base que
    # não configurou os novos segue funcionando como antes, e quem
    # configurar ganha a separação. Migrar à força exigiria adivinhar
    # quatro contas do plano, que é decisão da contabilidade.
    PARAM_POR_NATUREZA = {
        'juros_recebido': 'gz_mcp.conta_juros_recebidos',
        'juros_pago': 'gz_mcp.conta_juros_pagos',
        'desconto_concedido': 'gz_mcp.conta_desconto_concedido',
        'desconto_obtido': 'gz_mcp.conta_desconto_obtido',
        'tarifa': 'gz_mcp.conta_tarifa_bancaria',
    }

    def _gz_conta_configurada(self, chave, empresa=None):
        """A conta de um parâmetro, PARA ESTA EMPRESA (B24, 09/10/2026).

        O parâmetro era um id global: a conta configurada servia para a
        empresa dela, e nas outras a baixa com encargos falhava (ou
        lançava numa conta que a empresa não usa). Agora:

        1. ``<chave>.<company_id>`` — a conta própria da empresa;
        2. ``<chave>`` — a global, SÓ se a conta vale para a empresa
           (plano compartilhado, como na Convsul).

        Devolve ``(conta, motivo)``: conta vazia com o motivo que explica
        o que configurar."""
        empresa = empresa or self.env.company
        Param = self.env['ir.config_parameter'].sudo()
        Conta = self.env['account.account'].sudo()
        for chave_usada in ('%s.%s' % (chave, empresa.id), chave):
            valor = Param.get_param(chave_usada)
            if not valor:
                continue
            try:
                conta = Conta.browse(int(valor)).exists()
            except (TypeError, ValueError):
                conta = Conta
            if not conta:
                return Conta, _(
                    'O parâmetro %(c)s aponta para uma conta que não existe '
                    '(%(v)s).') % {'c': chave_usada, 'v': valor}
            if conta.company_ids and empresa not in conta.company_ids:
                if chave_usada == chave:
                    return Conta, _(
                        'A conta %(conta)s, configurada para todas as '
                        'empresas, não pertence a %(emp)s. Configure a '
                        'conta desta empresa (configurar_contas com '
                        'company_id=%(id)s).') % {
                            'conta': conta.display_name, 'emp': empresa.name,
                            'id': empresa.id}
                continue
            return conta, ''
        return Conta, ''

    def _gz_conta_por_natureza(self, natureza, recebivel, empresa=None):
        """Conta específica da natureza, ou a genérica de reserva.

        Devolve `(conta_id, usou_especifica)`. A segunda informação vai
        para o retorno da ferramenta: quando o lançamento cai na conta
        genérica, quem lê precisa saber que juros e tarifa foram para o
        mesmo lugar — senão vai procurar a separação no balancete e não
        encontrar.

        Sem configuração NENHUMA, o comportamento é o de antes:
        `_gz_conta_encargos` levanta com instrução. Não adivinha conta
        em hipótese alguma — a versão que procurava por NOME lançou
        juros pagos a fornecedor em "Descontos Incondicionais", uma
        conta redutora de receita, e distorceu a margem no DRE.
        """
        chave = self.PARAM_POR_NATUREZA.get(natureza)
        if chave:
            conta, motivo = self._gz_conta_configurada(chave, empresa)
            if conta:
                return conta.id, True
            if motivo:
                _logger.warning('GZ MCP: %s — caindo na conta genérica.',
                                motivo)
        return self._gz_conta_encargos(recebivel, empresa), False

    def _gz_conta_encargos(self, recebivel, empresa=None):
        """Conta de contrapartida para juros/multa/desconto/tarifa.

        Lê de ``ir.config_parameter``. **Não adivinha.**

        A versão anterior procurava contas por nome ('juros', 'desconto',
        'despesa financeira') e pegava a primeira que casasse. Num plano de
        centenas de contas isso produziu um erro real: juros pagos a
        fornecedor foram lançados em "Descontos Incondicionais e
        Abatimentos" — conta redutora de receita bruta —, distorcendo a
        margem no DRE em vez de registrar despesa financeira.

        Errar a conta em silêncio é pior que recusar a operação, então aqui
        a ausência de configuração levanta erro com instrução de como
        configurar.
        """
        chave = (self.PARAM_ENCARGOS_RECEBER if recebivel
                 else self.PARAM_ENCARGOS_PAGAR)
        conta, motivo = self._gz_conta_configurada(chave, empresa)
        if conta:
            return conta.id
        raise UserError(motivo or _(
            'Conta de encargos não configurada para %(emp)s.\n\n'
            'Juros, multa, desconto e tarifa precisam de uma conta de '
            'contrapartida definida — adivinhar pelo nome da conta já '
            'produziu lançamento errado antes.\n\n'
            'Use a ferramenta configurar_contas informando %(campo)s '
            '(com company_id para a conta desta empresa), ou passe '
            'conta_diferenca_id nesta chamada.'
        ) % {'emp': (empresa or self.env.company).name,
             'campo': 'conta_encargos_receber' if recebivel
             else 'conta_encargos_pagar'})

    @gz_mcp_tool('configurar_contas')
    def _gz_configurar_contas(self, params):
        """Lê ou define as contas usadas pelas baixas com encargos.

        Sem argumentos, apenas devolve a configuração atual.
        """
        Param = self.env['ir.config_parameter'].sudo()
        Account = self._gz_env('account.account')
        # B24: a configuração é DESTA empresa (a da chamada). A global
        # antiga continua valendo de reserva, se a conta for da empresa.
        empresa = self.env.company

        def _descrever(chave):
            conta, motivo = self._gz_conta_configurada(chave, empresa)
            if not conta:
                return {'configurado': False, 'motivo': motivo or ''}
            return {'configurado': True, 'id': conta.id,
                    'codigo': conta.code, 'nome': conta.name,
                    'tipo': conta.account_type,
                    'propria_da_empresa': bool(Param.get_param(
                        '%s.%s' % (chave, empresa.id)))}

        alteracoes = []
        for campo, chave in (
            ('conta_encargos_pagar', self.PARAM_ENCARGOS_PAGAR),
            ('conta_encargos_receber', self.PARAM_ENCARGOS_RECEBER),
        ):
            if params.get(campo) is None:
                continue
            conta = Account.browse(int(params[campo]))
            if not conta.exists():
                raise UserError(_('Conta %s não encontrada.') % params[campo])
            if conta.account_type not in ('expense', 'income_other', 'income'):
                raise UserError(_(
                    'A conta %s (%s) é do tipo "%s". Encargos financeiros '
                    'devem ir para conta de resultado (despesa ou receita).'
                ) % (conta.code, conta.name, conta.account_type))
            if conta.company_ids and empresa not in conta.company_ids:
                raise UserError(_(
                    'A conta %(c)s não pertence a %(e)s.') % {
                        'c': conta.display_name, 'e': empresa.name})
            Param.set_param('%s.%s' % (chave, empresa.id), str(conta.id))
            alteracoes.append('%s → %s %s (%s)' % (
                campo, conta.code, conta.name, empresa.name))

        return {
            'sucesso': True,
            'alteracoes': alteracoes or ['nenhuma (apenas leitura)'],
            'configuracao_atual': {
                'conta_encargos_pagar': _descrever(self.PARAM_ENCARGOS_PAGAR),
                'conta_encargos_receber': _descrever(self.PARAM_ENCARGOS_RECEBER),
            },
        }

    def _gz_rotulo_diferenca(self, juros, multa, desconto, tarifa, historico):
        partes = []
        if juros:
            partes.append('juros %s' % juros)
        if multa:
            partes.append('multa %s' % multa)
        if desconto:
            partes.append('desconto %s' % desconto)
        if tarifa:
            partes.append('tarifa %s' % tarifa)
        if not partes:
            return historico or 'Diferença de baixa'
        return 'Baixa: ' + ', '.join(partes)

    # ==================================================================
    # posicao_financeira
    # ==================================================================
    @gz_mcp_tool('posicao_financeira')
    def _gz_posicao_financeira(self, params):
        """Resumo consolidado: a receber, a pagar e saldos bancários."""
        hoje = fields.Date.context_today(self)
        AML = self._gz_env('account.move.line')

        empresas = self._gz_empresas_da_chamada()

        def _totalizar(tipo_conta, ids_empresa=None):
            # company_id explícito, sempre. Somar empresas diferentes num
            # número só é o erro mais caro que uma consulta pode cometer,
            # porque o resultado parece correto — e por isso só acontece
            # quando alguém pede consolidado, e mesmo assim vem
            # acompanhado da quebra por empresa.
            linhas = AML.search([
                ('account_id.account_type', '=', tipo_conta),
                ('parent_state', '=', 'posted'),
                ('reconciled', '=', False),
                ('amount_residual', '!=', 0),
                ('company_id', 'in', ids_empresa or empresas.ids),
            ])
            total = sum(abs(float(l.amount_residual)) for l in linhas)
            vencidos = sum(
                abs(float(l.amount_residual)) for l in linhas
                if l.date_maturity and l.date_maturity < hoje
            )
            return {
                'quantidade': len(linhas),
                'total': round(total, 2),
                'vencido': round(vencidos, 2),
                'a_vencer': round(total - vencidos, 2),
            }

        receber = _totalizar('asset_receivable')
        pagar = _totalizar('liability_payable')

        # Quebra por empresa. Quando o usuário pede consolidado, o total
        # sozinho esconde exatamente a informação que importa — qual
        # empresa está com o caixa apertado. Somar é o que ele pediu;
        # perder a segregação, não.
        por_empresa = []
        if len(empresas) > 1:
            for company in empresas:
                por_empresa.append({
                    'empresa': company.name,
                    'company_id': company.id,
                    'receber': _totalizar('asset_receivable', [company.id]),
                    'pagar': _totalizar('liability_payable', [company.id]),
                })

        bancos = []
        Journal = self._gz_env('account.journal')
        for journal in Journal.search([
                ('type', 'in', ('bank', 'cash')),
                ('company_id', 'in', empresas.ids)]):
            conta = journal.default_account_id
            if not conta:
                continue
            saldo = sum(
                float(l.balance) for l in AML.search([
                    ('account_id', '=', conta.id),
                    ('parent_state', '=', 'posted'),
                ])
            )
            bancos.append({
                'diario': journal.name,
                'tipo': journal.type,
                'saldo_contabil': round(saldo, 2),
            })

        saldo_bancos = round(sum(b['saldo_contabil'] for b in bancos), 2)

        # ---- Em trânsito -------------------------------------------
        #
        # Dinheiro que JÁ é seu e ainda não aparece no saldo do banco.
        #
        # O pagamento registrado numa fatura debita uma conta
        # transitória, não a conta bancária. Só quando a linha do
        # extrato é conciliada contra ele o valor migra. É o desenho
        # correto: sem a transitória, importar o OFX debitaria o banco
        # uma segunda vez e o saldo dobraria.
        #
        # O custo é que, entre receber e conciliar, o valor some da
        # tela. Some do SALDO, não do sistema — está em conta de ativo
        # circulante o tempo todo. Mas quem olha o painel não tem como
        # saber disso, e conclui que o dinheiro não entrou.
        #
        # Aqui ele volta a ser visível, sem tocar no mecanismo: as
        # transitórias das linhas de método de pagamento, mais as contas
        # de cheque, somadas à parte.
        contas_transito = self.env['account.payment.method.line'].sudo().search(
            [('journal_id.company_id', 'in', empresas.ids),
             ('payment_account_id', '!=', False)]
        ).mapped('payment_account_id')
        # A conta do próprio diário não é trânsito: é o destino final.
        contas_diario = Journal.search([
            ('company_id', 'in', empresas.ids)]).mapped('default_account_id')
        contas_transito = contas_transito - contas_diario

        transito = []
        for conta in contas_transito:
            saldo = sum(float(l.balance) for l in AML.search([
                ('account_id', '=', conta.id),
                ('company_id', 'in', empresas.ids),
                ('parent_state', '=', 'posted'),
            ]))
            if not round(saldo, 2):
                continue
            transito.append({
                'conta': conta.display_name,
                'codigo': conta.code or '',
                'saldo': round(saldo, 2),
            })
        total_transito = round(sum(t['saldo'] for t in transito), 2)

        resultado = dict(self._gz_bloco_empresas())
        if por_empresa:
            resultado['por_empresa'] = por_empresa
        resultado.update({
            'data_referencia': str(hoje),
            'contas_a_receber': receber,
            'contas_a_pagar': pagar,
            'capital_de_giro_liquido': round(receber['total'] - pagar['total'], 2),
            'bancos': bancos,
            'saldo_bancos': saldo_bancos,
            'em_transito': transito,
            'total_em_transito': total_transito,
            # O que já é seu HOJE: o que está na conta mais o que está a
            # caminho. É este o número que responde "quanto eu tenho",
            # e não o saldo bancário sozinho.
            'saldo_disponivel': round(saldo_bancos + total_transito, 2),
            'disponibilidade_projetada': round(
                saldo_bancos + total_transito
                + receber['total'] - pagar['total'], 2
            ),
            'observacao': (
                'Saldos contábeis, não bancários — só coincidem com o extrato '
                'após a conciliação estar em dia.'
                + (' Há R$ %.2f em trânsito: recebimentos e cheques que já '
                   'são seus e entram no saldo do banco quando a conciliação '
                   'ou a compensação acontecer.' % total_transito
                   if total_transito else '')
            ),
        })
        return resultado
