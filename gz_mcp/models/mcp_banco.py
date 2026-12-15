# -*- coding: utf-8 -*-
"""
Ferramentas MCP para extrato bancário e conciliação.

Mesmo padrão de duas etapas usado no fiscal: ``ofx_analisar`` lê e diagnostica
sem gravar; ``ofx_importar`` efetiva. A detecção de duplicidade usa o FITID do
próprio arquivo, que os bancos garantem único por conta — é o que permite
reimportar um extrato sobreposto sem duplicar lançamentos.
"""
import base64
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool
from .conciliacao_revisao import RevisaoConciliacao
from .ofx_parser import OFXParseError, parse_ofx

_logger = logging.getLogger(__name__)


class AiToolBanco(models.Model):
    _inherit = 'ai.tool'

    # ==================================================================
    # ofx_analisar
    # ==================================================================
    @gz_mcp_tool('ofx_analisar')
    def _gz_ofx_analisar(self, params):
        """Lê o extrato OFX e diagnostica antes de importar."""
        conteudo = self._gz_extrair_ofx(params)
        try:
            extrato = parse_ofx(conteudo)
        except OFXParseError as exc:
            raise UserError(_('Falha ao ler o OFX: %s') % exc) from exc

        diario = self._gz_buscar_diario_banco(extrato, params.get('journal_id'))
        duplicadas = self._gz_detectar_duplicadas(extrato, diario.get('id'))
        # Por ÍNDICE, não por `id_unico` (11/09/2026). É esta linha
        # que produzia a mensagem "14 novas transações serão
        # importadas" quando treze já estavam na base: o FITID do
        # Santander muda a cada exportação, então nenhuma batia.
        indices_duplicados = {d['indice'] for d in duplicadas
                              if d.get('indice') is not None}

        novas = [t for i, t in enumerate(extrato['transacoes'])
                 if i not in indices_duplicados]

        alertas = []
        if not diario['encontrado']:
            alertas.append(
                'Diário bancário não identificado automaticamente pela conta %s. '
                'Informe journal_id ao importar.' % extrato.get('conta')
            )
        if duplicadas:
            alertas.append(
                '%s de %s transações já existem na base (mesmo FITID) e serão '
                'puladas na importação.' % (len(duplicadas), len(extrato['transacoes']))
            )
        sem_id = [t for t in extrato['transacoes'] if not t['id_unico']]
        if sem_id:
            alertas.append(
                '%s transações sem FITID — não é possível garantir detecção de '
                'duplicidade nelas.' % len(sem_id)
            )

        return {
            'conta': {
                'banco': extrato['banco'],
                'agencia': extrato['agencia'],
                'numero': extrato['conta'],
                'moeda': extrato['moeda'],
            },
            'periodo': {
                'inicio': extrato['data_inicio'],
                'fim': extrato['data_fim'],
            },
            'saldo_final_extrato': extrato['saldo_final'],
            'totais': extrato['totais'],
            'diario': diario,
            'transacoes_novas': len(novas),
            'transacoes_duplicadas': len(duplicadas),
            'duplicadas': duplicadas[:20],
            'transacoes': novas,
            'alertas': alertas,
            'proximo_passo': (
                'Revise. Para efetivar, chame ofx_importar com o mesmo arquivo '
                '(e journal_id se necessário).'
            ),
        }

    # ==================================================================
    # ofx_importar
    # ==================================================================
    @gz_mcp_tool('ofx_importar')
    def _gz_ofx_importar(self, params):
        """Cria as linhas de extrato bancário a partir do OFX."""
        conteudo = self._gz_extrair_ofx(params)
        try:
            extrato = parse_ofx(conteudo)
        except OFXParseError as exc:
            raise UserError(_('Falha ao ler o OFX: %s') % exc) from exc

        diario_info = self._gz_buscar_diario_banco(extrato, params.get('journal_id'))
        if not diario_info.get('encontrado'):
            raise UserError(_(
                'Diário bancário não identificado: %s. Informe journal_id.'
            ) % diario_info.get('motivo'))

        Journal = self._gz_env('account.journal')
        journal = Journal.browse(diario_info['id'])
        StLine = self._gz_env('account.bank.statement.line', 'create')

        duplicadas = self._gz_detectar_duplicadas(extrato, journal.id)
        # Por ÍNDICE, não por `id_unico` (11/09/2026). O FITID do
        # Santander carrega o carimbo de quando o ARQUIVO foi gerado,
        # não a data da transação: reexportar o mesmo período muda
        # TODOS os identificadores, e a comparação não pulava nada.
        #
        # A prévia usa a mesma regra. Se fossem critérios diferentes,
        # a tela diria uma coisa e a gravação faria outra — e o
        # operador confiaria na tela.
        indices_duplicados = {d['indice'] for d in duplicadas
                              if d.get('indice') is not None}

        criadas, erros = [], []
        criadas_ids = []
        for posicao, transacao in enumerate(extrato['transacoes']):
            if posicao in indices_duplicados:
                continue
            vals = {
                'journal_id': journal.id,
                'date': transacao['data'] or fields.Date.context_today(self),
                'payment_ref': transacao['descricao'][:200],
                'amount': transacao['valor'],
                'ref': transacao.get('documento') or '',
            }
            if transacao['id_unico']:
                # `gz_fitid`, campo nosso. O `unique_import_id` que
                # existia aqui NÃO EXISTE no Odoo 19 — saiu com o
                # importador nativo. Cada importação real ou levantava
                # erro, ou gravava sem o campo e perdia a idempotência.
                #
                # FITID puro, sem prefixo de diário: a unicidade é por
                # (journal_id, gz_fitid) na constraint do modelo, e o
                # número fica igual ao do extrato do banco.
                vals['gz_fitid'] = transacao['id_unico']
            parceiro = self._gz_adivinhar_parceiro(transacao)
            if parceiro:
                vals['partner_id'] = parceiro
            try:
                linha = StLine.create(vals)
                criadas_ids.append(linha.id)
                criadas.append({
                    'id': linha.id,
                    'data': str(linha.date),
                    'descricao': linha.payment_ref,
                    'valor': float(linha.amount),
                })
            except Exception as exc:  # noqa: BLE001
                erros.append({
                    'transacao': transacao['descricao'],
                    'data': transacao['data'],
                    'valor': transacao['valor'],
                    'erro': str(exc),
                })

        # Sugestões DEPOIS de todas as linhas existirem, e uma a uma com
        # savepoint.
        #
        # Antes o arbitrador rodava dentro do loop de criação: cada
        # linha disparava ~8 buscas, e um extrato de 500 linhas eram
        # 4.000 consultas numa transação só — estourava o tempo, e uma
        # falha no arbitrador de UMA linha desfazia a importação
        # inteira.
        #
        # Separado: as linhas já estão gravadas quando as sugestões
        # começam; uma sugestão que falha marca aquela linha como "sem
        # sugestão" e segue. E o arbitrador vê as OUTRAS linhas do
        # mesmo extrato — necessário para achar o par de transferência,
        # que pode ter entrado no mesmo arquivo.
        sugeridas = 0
        if criadas_ids and hasattr(StLine, 'gz_calcular_sugestao'):
            for lid in criadas_ids:
                try:
                    with self.env.cr.savepoint():
                        StLine.browse(lid).gz_calcular_sugestao()
                        sugeridas += 1
                except Exception as exc:  # noqa: BLE001
                    _logger.warning('Sugestão da linha %s não calculada: %s',
                                    lid, str(exc)[:120])

        return {
            'sucesso': not erros,
            'diario': {'id': journal.id, 'nome': journal.name},
            'linhas_criadas': len(criadas),
            # Os ids, para quem chama poder marcar as linhas — é o que
            # liga cada linha ao ARQUIVO de onde veio, e permite
            # desfazer a importação inteira depois.
            'linhas_criadas_ids': criadas_ids,
            'sugestoes_calculadas': sugeridas,
            'linhas_puladas_duplicadas': len(indices_duplicados),
            'erros': erros,
            'linhas': criadas[:50],
            'proximo_passo': (
                'Use conciliar_sugerir em cada linha para localizar o título '
                'correspondente.'
            ),
        }

    # ==================================================================
    # conciliar_sugerir
    # ==================================================================
    @gz_mcp_tool('conciliar_sugerir')
    def _gz_conciliar_sugerir(self, params):
        """Sugere títulos em aberto que casam com uma linha de extrato.

        Pontua candidatos por valor, proximidade de data, parceiro e
        referência. Não grava nada — a decisão de conciliar é sempre explícita.
        """
        linha_id = params.get('statement_line_id')
        if not linha_id:
            raise UserError(_('Informe statement_line_id.'))
        StLine = self._gz_env('account.bank.statement.line')
        linha = StLine.browse(linha_id)
        if not linha.exists():
            raise UserError(_('Linha de extrato %s não encontrada.') % linha_id)

        # O valor migrou para _gz_candidatos_pontuados junto com a
        # seleção; aqui só sobrou o que a resposta usa.
        recebimento = float(linha.amount) > 0
        tolerancia = float(params.get('tolerancia') or 0.02)
        janela_dias = int(params.get('janela_dias') or 90)

        candidatos = self._gz_candidatos_pontuados(
            linha, tolerancia=tolerancia, janela_dias=janela_dias)
        sugestoes = [{
            'move_line_id': c['aml'].id,
            'move_id': c['aml'].move_id.id,
            'documento': c['aml'].move_id.name,
            'referencia': c['aml'].move_id.ref or '',
            'parceiro': c['aml'].partner_id.display_name or '',
            'vencimento': (str(c['aml'].date_maturity)
                           if c['aml'].date_maturity else ''),
            'valor_aberto': c['residual'],
            'diferenca': c['diferenca'],
            'pontuacao': c['pontuacao'],
            'razoes': c['razoes'],
            'casamento_exato': abs(c['diferenca']) <= tolerancia,
        } for c in candidatos]

        # Regra configurada pelo usuário: se um account.reconcile.model
        # casa com esta linha, ela vale mais que qualquer pontuação por
        # semelhança — é conhecimento explícito de quem opera, não
        # inferência nossa. Vinha sendo ignorada aqui enquanto o cron do
        # base_accounting_kit já a usava: dois cérebros sobre o mesmo
        # extrato, e o assistente sugeria pior do que o cron resolvia.
        regra = self._gz_regra_configurada(linha)

        # Memória tem precedência MENOR que a regra: reconcile model é
        # declaração explícita de quem opera, isto é inferência a partir
        # de comportamento. Quando as duas existem e discordam, a regra
        # vence e a memória fica visível para que a divergência apareça.
        memoria = self.env['gz.conciliacao.memoria'].gz_consultar(
            linha.payment_ref, company=linha.company_id)
        bloco_memoria = {}
        if memoria:
            bloco_memoria = {
                'id': memoria.id,
                'assinatura': memoria.assinatura,
                'conta_id': memoria.account_id.id,
                'conta': '%s %s' % (memoria.account_id.code or '',
                                    memoria.account_id.name or ''),
                'parceiro_id': memoria.partner_id.id or False,
                'ocorrencias': memoria.ocorrencias,
                'valor_medio': memoria.valor_medio,
                'orientacao': _(
                    'Histórico: lançamentos com esta descrição foram '
                    'conciliados %(n)s vez(es) contra %(conta)s. Não é '
                    'regra cadastrada, é o padrão observado — confirme '
                    'antes de aplicar.'
                ) % {'n': memoria.ocorrencias,
                     'conta': memoria.account_id.display_name},
            }

        return {
            'regra_configurada': regra,
            'memoria': bloco_memoria,
            'linha_extrato': {
                'id': linha.id,
                'data': str(linha.date),
                'descricao': linha.payment_ref,
                'valor': float(linha.amount),
                'natureza': 'recebimento' if recebimento else 'pagamento',
                'parceiro': linha.partner_id.display_name or '(não identificado)',
            },
            'buscou_por': 'contas a receber' if recebimento else 'contas a pagar',
            'candidatos_avaliados': len(candidatos),
            'sugestoes': sugestoes[:10],
            # Notas pendentes cuja PARCELA casa com o valor.
            #
            # É a segunda fonte, consultada quando não há título em
            # aberto — ou seja, quando a nota chegou da Receita mas
            # ninguém a lançou ainda. Casar contra a parcela e não
            # contra o total da nota é o que faz um boleto de R$ 518,64
            # achar uma NF-e de R$ 1.555,94.
            #
            # O caminho certo aí é LANÇAR a nota, que gera o título, e
            # conciliar contra ele — nunca criar fatura simples com nota
            # existente. A resposta diz isso.
            'notas_pendentes': self._gz_parcelas_que_casam(
                linha, recebimento, tolerancia, janela_dias),
            'observacao': (
                'Nenhum candidato compatível encontrado.' if not sugestoes else
                'Use conciliar_aplicar com o move_line_id escolhido.'
            ),
        }

    def _gz_parcelas_que_casam(self, linha, recebimento, tolerancia,
                               janela_dias):
        """Parcelas de notas pendentes com o valor da linha."""
        if recebimento or 'gz.nfe.parcela' not in self.env:
            return []  # nota recebida é sempre de compra
        Parcela = self.env['gz.nfe.parcela'].sudo()
        cnpj = None
        ref = (linha.payment_ref or '')
        import re as _re
        m = _re.search(r'\b(\d{14})\b', ref)
        if m:
            cnpj = m.group(1)
        achadas = Parcela.gz_candidatas(
            abs(float(linha.amount)), linha.company_id,
            tolerancia=max(float(tolerancia), 0.05),
            cnpj=cnpj, data=linha.date, janela_dias=janela_dias)
        return [{
            'parcela_id': p.id,
            'nfe_recebida_id': p.nfe_id.id,
            'nota': p.nfe_id.numero,
            'emitente': p.emitente_nome,
            'parcela': p.numero,
            'vencimento': str(p.vencimento) if p.vencimento else None,
            'valor': p.valor,
            'diferenca': round(abs(p.valor - abs(float(linha.amount))), 2),
            'orientacao': (
                'Lance a nota com nfe_recebida_lancar e concilie contra '
                'o título da parcela. NÃO crie fatura simples: a nota '
                'existe e a competência é a dela.'),
        } for p in achadas[:5]]

    def _gz_regra_configurada(self, linha):
        """Regra de conciliação (``account.reconcile.model``) que casa com a linha.

        O Odoo permite cadastrar regras por rótulo, regex, faixa de valor,
        diário e parceiro, apontando a contrapartida. Tarifa bancária,
        IOF, taxa de maquininha — tudo o que se repete e não tem título
        correspondente.

        Esse cadastro já existe na base e era invisível para esta
        ferramenta. Consultá-lo custa uma busca e transforma a sugestão de
        "achei um título parecido" em "vocês configuraram que isto vai
        para a conta X".

        Devolve ``{}`` quando nenhuma regra casa.
        """
        modelos = self.env['account.reconcile.model'].sudo().search([
            ('company_id', 'in', (linha.company_id.id, False)),
        ], order='sequence, id')
        for modelo in modelos:
            contas = modelo.line_ids.filtered(lambda l: l.account_id)
            if not contas:
                continue
            if not self._gz_regra_casa(modelo, linha):
                continue
            conta = contas[0].account_id
            return {
                'id': modelo.id,
                'nome': modelo.name,
                'conta_id': conta.id,
                'conta': '%s %s' % (conta.code or '', conta.name or ''),
                'orientacao': _(
                    'A regra "%s" cadastrada nesta base casa com a linha. '
                    'A contrapartida vem dela, não de semelhança com '
                    'títulos em aberto.'
                ) % modelo.name,
            }
        return {}

    def _gz_regra_casa(self, modelo, linha):
        """As condições do reconcile model batem com esta linha de extrato?

        Reimplementa a avaliação em vez de chamar o método do Odoo porque
        a assinatura dele muda entre versões e é interna. As cinco
        condições cobertas são as que o cadastro expõe na interface.
        """
        if modelo.match_journal_ids and linha.journal_id not in modelo.match_journal_ids:
            return False
        if modelo.match_partner_ids and (
                linha.partner_id.commercial_partner_id
                not in modelo.match_partner_ids):
            return False

        valor = abs(float(linha.amount))
        if modelo.match_amount == 'lower' and valor > modelo.match_amount_max:
            return False
        if modelo.match_amount == 'greater' and valor < modelo.match_amount_min:
            return False
        if modelo.match_amount == 'between' and not (
                modelo.match_amount_min <= valor <= modelo.match_amount_max):
            return False

        # Regra sem condição nenhuma casaria com qualquer linha e viraria
        # catch-all — foi o que a suíte pegou: uma regra pré-existente sem
        # match_label mascarou a que o usuário cadastrou, e conciliar_sugerir
        # passou a devolver a conta errada em toda linha.
        #
        # Regra vazia é regra que o operador começou a cadastrar e não
        # terminou; ignorá-la é mais seguro que aplicá-la a tudo.
        tem_condicao = bool(
            modelo.match_journal_ids or modelo.match_partner_ids
            or (modelo.match_amount and modelo.match_amount != 'not_set')
            or (modelo.match_label and modelo.match_label_param))
        if not tem_condicao:
            return False

        if modelo.match_label and modelo.match_label_param:
            rotulo = ('%s %s' % (linha.payment_ref or '',
                                 linha.narration or '')).lower()
            parametro = modelo.match_label_param.lower()
            if modelo.match_label == 'contains' and parametro not in rotulo:
                return False
            if modelo.match_label == 'not_contains' and parametro in rotulo:
                return False
            if modelo.match_label == 'match_regex':
                try:
                    if not re.search(modelo.match_label_param, rotulo, re.I):
                        return False
                except re.error:
                    # Regex inválida cadastrada pelo usuário: a regra não
                    # casa, e não derruba a sugestão inteira.
                    return False
        return True

    def _gz_candidatos_pontuados(self, linha, tolerancia=0.02,
                                 janela_dias=90, limite=200):
        """Títulos candidatos a esta linha, do mais provável ao menos.

        Extraído de ``conciliar_sugerir`` para que a trilha de decisões
        possa perguntar "o que o sistema teria sugerido?" sem duplicar a
        busca. Duas cópias da mesma seleção divergiriam na primeira
        mudança, e a trilha passaria a medir uma sugestão que ninguém viu.

        Devolve dicionários com o recordset ``aml`` dentro — quem chama
        precisa do registro, não só do id.
        """
        valor = abs(float(linha.amount))
        recebimento = float(linha.amount) > 0
        tipo_conta = ('asset_receivable' if recebimento
                      else 'liability_payable')
        data_min = fields.Date.to_date(linha.date) - timedelta(days=janela_dias)
        data_max = fields.Date.to_date(linha.date) + timedelta(days=janela_dias)

        # CACHE do sinal histórico, vivo só durante esta chamada.
        #
        # `_gz_sinal_historico` faz um `search_count` por candidato, e
        # candidatos do mesmo parceiro são o caso comum. Sem isto, um OFX
        # de sessenta linhas com quarenta candidatos cada fazia 2.400
        # consultas para responder poucas dezenas de perguntas distintas.
        #
        # No contexto e não em atributo: o recordset é recriado a cada
        # `browse`, e estado de módulo seria compartilhado entre
        # requisições — o defeito que já custou caro no rate limit.
        if self.env.context.get('gz_cache_historico') is None:
            self = self.with_context(gz_cache_historico={})

        AML = self._gz_env('account.move.line')
        dominio = [
            ('account_id.account_type', '=', tipo_conta),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('amount_residual', '!=', 0),
            ('date', '>=', data_min),
            ('date', '<=', data_max),
        ]
        if linha.partner_id:
            dominio.append(('partner_id', '=', linha.partner_id.id))

        candidatos = AML.search(dominio, limit=limite)
        if not candidatos and linha.partner_id:
            # Sem resultado com o parceiro, tenta sem esse filtro.
            candidatos = AML.search(dominio[:-1], limit=limite)

        resultado = []
        for aml in candidatos:
            residual = abs(float(aml.amount_residual))
            diferenca = round(residual - valor, 2)
            pontuacao, razoes = self._gz_pontuar(
                aml, linha, valor, residual, diferenca, tolerancia)
            if pontuacao <= 0:
                continue
            resultado.append({
                'aml': aml,
                'residual': residual,
                'diferenca': diferenca,
                'pontuacao': pontuacao,
                'razoes': razoes,
            })
        resultado.sort(key=lambda c: (-c['pontuacao'], abs(c['diferenca'])))
        return resultado

    # Peso de cada sinal na confiança final. Somam 1,0.
    #
    # O valor pesa 40% sozinho porque é o sinal mais objetivo: dois
    # lançamentos com o mesmo centavo raramente são coincidência. Os
    # outros quatro dividem o resto conforme o quanto costumam
    # discriminar na prática.
    #
    # Declarados como constante e não embutidos no cálculo para que
    # possam ser ajustados sem reescrever a lógica — e para que a
    # explicação da nota cite o peso de cada um.
    # Os pesos somam 1,0. `documento` entrou em 29/08/2026 tirando peso
    # de `parceiro` e `historico`, que são HEURÍSTICOS — comparam nome
    # por semelhança de texto. O documento não: CNPJ no histórico do PIX
    # que bate com o `vat` do parceiro é identificação, não palpite.
    #
    # Por que não dar peso ainda maior: o documento identifica o
    # PARCEIRO, não o TÍTULO. Um fornecedor com seis notas em aberto tem
    # o mesmo CNPJ nas seis, e é o valor que diz qual delas foi paga.
    # Peso alto demais faria o sinal escolher a nota errada com
    # confiança alta — que é pior que não sugerir.
    # PESOS REBALANCEADOS (11/09/2026).
    #
    # O parceiro subiu de 0,15 para 0,30 e passou a ser o segundo
    # sinal, atrás só do valor. A razão é operacional: aqui os
    # pagamentos são PIX no CNPJ da empresa, e o banco escreve o nome
    # do beneficiário na descrição. "PIX ENVIADO     ORTHOPHYSIO" já
    # diz de quem é o título.
    #
    # Antes o sinal quase nunca pontuava, porque exigia
    # `linha.partner_id` — que o OFX não traz. Os 15% ficavam parados,
    # e o valor decidia quase sozinho: dois títulos de R$ 1.633,17 de
    # fornecedores diferentes eram indistinguíveis.
    #
    # O valor caiu de 0,40 para 0,35 e continua sendo o maior: é ele
    # que descarta candidato, e a função devolve zero sem ele. Data e
    # documento cederam 5 pontos cada — data aproxima, não identifica,
    # e o CNPJ raramente vem na descrição de PIX.
    _GZ_PESOS = {
        'valor': 0.35,
        'parceiro': 0.30,
        'documento': 0.10,
        'data': 0.10,
        'referencia': 0.10,
        'historico': 0.05,
    }

    _GZ_ROTULO_SINAL = {
        'valor': 'valor',
        'documento': 'CNPJ/CPF',
        'parceiro': 'parceiro',
        'data': 'data',
        'referencia': 'referência',
        'historico': 'histórico',
    }

    #: CNPJ (14) e CPF (11), com ou sem pontuação, no texto do extrato.
    #:
    #: A ordem importa: o CNPJ é testado primeiro porque um CNPJ sem
    #: formatação contém sequências de 11 dígitos, e o padrão de CPF
    #: casaria com um pedaço dele.
    _GZ_RE_DOCUMENTO = re.compile(
        r'\b(\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}'      # CNPJ
        r'|\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b'              # CPF
    )

    def _gz_pontuar(self, aml, linha, valor, residual, diferenca, tolerancia):
        """Confiança de 0 a 100, com o peso de cada sinal justificado.

        A versão anterior somava pontos soltos — 50 aqui, 25 ali — e
        devolvia um número sem escala. Dizia "pontuação 75" sem permitir
        responder "75 de quanto, e por quê".

        Agora cada sinal devolve 0 a 1, é multiplicado pelo seu peso, e a
        soma é a confiança. O detalhamento mostra a contribuição de cada
        um: quem audita a sugestão consegue ver que 40 dos 87 pontos
        vieram do valor exato.

        Estrutura trazida do estudo do eh_account_reconcile_pro.
        """
        sinais = {
            'valor': self._gz_sinal_valor(valor, residual, diferenca,
                                          tolerancia),
            'documento': self._gz_sinal_documento(aml, linha),
            'parceiro': self._gz_sinal_parceiro(aml, linha),
            'data': self._gz_sinal_data(aml, linha),
            'referencia': self._gz_sinal_referencia(aml, linha),
            'historico': self._gz_sinal_historico(aml, linha),
        }

        # Valor zerado descarta o candidato: sem semelhança de valor não
        # há conciliação plausível, por mais que o resto case.
        if sinais['valor'] <= 0:
            return 0, []

        total = sum(sinais[k] * self._GZ_PESOS[k] for k in sinais)
        pontuacao = int(round(min(total, 1.0) * 100))

        razoes = []
        for chave in sorted(sinais, key=lambda k: -sinais[k] * self._GZ_PESOS[k]):
            nota = sinais[chave]
            if nota <= 0:
                continue
            razoes.append('%s: %s (peso %s%%, contribuiu %s)' % (
                self._GZ_ROTULO_SINAL[chave],
                self._gz_texto_sinal(chave, nota, aml, linha, diferenca),
                int(self._GZ_PESOS[chave] * 100),
                int(round(nota * self._GZ_PESOS[chave] * 100)),
            ))
        return pontuacao, razoes

    def _gz_sinal_valor(self, valor, residual, diferenca, tolerancia):
        """Quanto o valor bate. É o sinal de maior peso."""
        if abs(diferenca) <= tolerancia:
            return 1.0
        if valor and abs(diferenca) <= valor * 0.02:
            return 0.6
        if residual > valor:
            # Pagamento parcial: plausível, mas exige confirmação de qual
            # título recebeu o quê.
            return 0.2
        return 0.0

    def _gz_sinal_documento(self, aml, linha):
        """CNPJ ou CPF no histórico do extrato que bate com o parceiro.

        **Por que este sinal existe, e por que ele é diferente dos
        outros.** Os demais são heurísticos: comparam nome por
        semelhança de texto, data por proximidade, valor por tolerância.
        Este é DETERMINÍSTICO — ou o documento é o mesmo, ou não é.

        E é o sinal que mais importa no fluxo desta casa, que paga por
        PIX e DDA. O histórico de um PIX costuma vir genérico ("PIX
        ENVIADO", "PIX QRS"), sem número de nota — o pior caso para o
        sinal de referência. Mas quase sempre traz o CNPJ do
        beneficiário, e aí a identificação é exata.

        **Onde ele NÃO ajuda, e é bom saber:** o documento identifica o
        PARCEIRO, não o TÍTULO. Um fornecedor com seis notas em aberto
        tem o mesmo CNPJ nas seis. É por isso que o peso é 0,15 e não
        0,40 — quem diz QUAL nota foi paga continua sendo o valor.

        Comparação por DÍGITOS: o l10n_br grava o `vat` formatado
        (12.345.678/0001-95) e o banco escreve de todo jeito. Foi
        exatamente o `LIKE` contra VAT formatado que fez o teto de
        pedidos de código nunca se aplicar — mesmo erro, outro lugar.
        """
        if not aml.partner_id or not aml.partner_id.vat:
            return 0.0

        texto = ' '.join(filter(None, [
            linha.payment_ref or '',
            linha.narration or '' if 'narration' in linha._fields else '',
            linha.partner_name or '' if 'partner_name' in linha._fields else '',
        ]))
        if not texto:
            return 0.0

        esperado = re.sub(r'\D', '', aml.partner_id.vat or '')
        if len(esperado) not in (11, 14):
            return 0.0

        for achado in self._GZ_RE_DOCUMENTO.findall(texto):
            digitos = re.sub(r'\D', '', achado)
            if digitos == esperado:
                return 1.0
            # RAIZ do CNPJ igual, filial diferente: o grupo é o mesmo e
            # o pagamento pode ter saído de outra unidade. Vale como
            # sinal forte, não como certeza — por isso 0,7 e não 1,0.
            if (len(digitos) == 14 and len(esperado) == 14
                    and digitos[:8] == esperado[:8]):
                return 0.7
        return 0.0

    def _gz_sinal_parceiro(self, aml, linha):
        """Parceiro do título reconhecido na DESCRIÇÃO do extrato.

        POR QUE MUDOU (11/09/2026)
        ==========================
        A versão anterior exigia `linha.partner_id` — o parceiro já
        identificado na linha do extrato. Mas o OFX não traz parceiro:
        `partner_id` só é preenchido DEPOIS da conciliação, ou por
        regra. Na prática o sinal devolvia zero quase sempre, e os 15%
        de peso se perdiam.

        E o nome estava lá o tempo todo, na descrição:

            PIX ENVIADO     ORTHOPHYSIO
            título de ORTHOPHYSIO SERVICOS MEDICOS E FISIOTERAPIA LTDA

        Como os pagamentos são PIX no CNPJ da empresa, o banco escreve
        o nome do beneficiário. É o sinal mais forte que existe depois
        do valor — e era o único que não estávamos lendo.

        COMO COMPARA
        ============
        Por PALAVRA, não por texto inteiro. "ORTHOPHYSIO" contra
        "ORTHOPHYSIO SERVICOS MEDICOS E FISIOTERAPIA LTDA" não casa em
        nenhuma comparação de string, mas casa na palavra que importa.

        Palavras de três letras ou menos saem, e as genéricas do ramo
        também (LTDA, SERVICOS, MEDICOS...). Sem isso, "SERVICOS
        MEDICOS" casaria com metade dos prestadores da base — e um
        sinal que casa com todos não é sinal.
        """
        # Caminho antigo primeiro: parceiro já identificado é certeza,
        # não semelhança.
        if aml.partner_id and linha.partner_id:
            return 1.0 if aml.partner_id == linha.partner_id else 0.0
        if not aml.partner_id:
            return 0.0

        palavras_extrato = self._gz_palavras_uteis(linha.payment_ref)
        if not palavras_extrato:
            return 0.0

        parceiro = aml.partner_id
        nomes = [parceiro.name or ""]
        if parceiro.parent_id:
            nomes.append(parceiro.parent_id.name or "")
        # O nome comercial costuma ser o que o banco escreve.
        for campo in ("commercial_company_name", "l10n_br_legal_name"):
            if campo in parceiro._fields and parceiro[campo]:
                nomes.append(parceiro[campo])

        palavras_parceiro = set()
        for n in nomes:
            palavras_parceiro |= self._gz_palavras_uteis(n)
        if not palavras_parceiro:
            return 0.0

        comuns = palavras_extrato & palavras_parceiro
        if not comuns:
            return 0.0
        # Uma palavra distintiva já vale muito; duas ou mais, o
        # máximo. "ORTHOPHYSIO" sozinho identifica; "RAQUEL LIMA"
        # precisa das duas para não casar com outra Raquel.
        return 1.0 if len(comuns) >= 2 else 0.75

    #: Palavras que aparecem em quase todo nome de empresa e não
    #: distinguem ninguém. Um sinal que casa com todos não é sinal.
    _GZ_PALAVRAS_VAZIAS = {
        "ltda", "eireli", "mei", "epp", "sociedade", "empresa",
        "servicos", "servico", "comercio", "comercial", "industria",
        "medicos", "medico", "medica", "clinica", "consultorio",
        "odontologia", "odontologica", "fisioterapia", "psicologia",
        "nutricao", "saude", "assessoria", "consultoria", "solucoes",
        "sistemas", "tecnologia", "pagamento", "pagto", "boleto",
        "pix", "ted", "doc", "enviado", "recebido", "transferencia",
        "credito", "debito", "deposito", "saque", "tarifa", "taxa",
        "juros", "rendimento", "liquido", "conta", "banco", "agencia",
        "brasil", "brasileira", "nacional", "para", "pelo", "pela",
        "dos", "das", "com", "sem", "por",
    }

    def _gz_palavras_uteis(self, texto):
        """Palavras distintivas de um texto, normalizadas.

        Tira acento, caixa e pontuação; descarta o que tem três letras
        ou menos e o que está na lista de palavras vazias. Números
        ficam: "26737621000146" num PIX recebido é o CNPJ, e casa com
        o documento do parceiro.
        """
        import unicodedata
        if not texto:
            return set()
        limpo = unicodedata.normalize("NFKD", texto)
        limpo = "".join(ch for ch in limpo
                        if not unicodedata.combining(ch))
        limpo = re.sub(r"[^A-Za-z0-9]+", " ", limpo).lower()
        return {p for p in limpo.split()
                if len(p) > 3 and p not in self._GZ_PALAVRAS_VAZIAS}

    def _gz_sinal_data(self, aml, linha):
        """Proximidade entre o vencimento e a data do lançamento.

        Decai com a distância em vez de cortar em faixas: um vencimento a
        três dias é mais provável que um a vinte e cinco, e a versão
        anterior tratava os dois como "no mês".
        """
        if not (aml.date_maturity and linha.date):
            return 0.0
        # ASSIMÉTRICO de propósito.
        #
        # A versão anterior usava `abs()`, tratando "pagou 20 dias antes
        # do vencimento" e "pagou 20 dias depois" como igualmente
        # prováveis. Não são: o pagamento vem DEPOIS do vencimento na
        # esmagadora maioria dos casos, e muito antes é raro.
        #
        # O QuickBooks usa a mesma assimetria na sugestão — janela de 90
        # dias antes da transação contra 20 depois. Adotamos a ideia com
        # os nossos números.
        dias = (fields.Date.to_date(linha.date) - aml.date_maturity).days
        if dias == 0:
            return 1.0
        if dias > 0:  # pagou depois do vencimento — o caso comum
            if dias <= 5:
                return 0.8
            if dias <= 15:
                return 0.5
            if dias <= 30:
                return 0.25
            if dias <= 90:
                return 0.1
            return 0.0
        # Pagou ANTES do vencimento: acontece, mas decai mais rápido.
        antes = -dias
        if antes <= 5:
            return 0.7
        if antes <= 15:
            return 0.35
        if antes <= 30:
            return 0.1
        return 0.0

    @staticmethod
    def _gz_sem_acento(texto):
        """"Clínica São José" → "CLINICA SAO JOSE". B22 (09/10/2026): o
        banco escreve sem acento e em maiúsculas; o cadastro, com acento.
        `upper()` sozinho deixava "CLÍNICA" diferente de "CLINICA"."""
        import unicodedata
        normal = unicodedata.normalize('NFKD', texto or '')
        return ''.join(c for c in normal
                       if not unicodedata.combining(c)).upper()

    def _gz_sinal_referencia(self, aml, linha):
        """Documento ou nome do parceiro citado no histórico do extrato."""
        descricao = self._gz_sem_acento(linha.payment_ref)
        if not descricao:
            return 0.0
        referencia = self._gz_sem_acento(aml.move_id.ref)
        if referencia and len(referencia) > 3 and referencia in descricao:
            return 1.0
        nome = self._gz_sem_acento(aml.partner_id.name)
        if nome and len(nome) > 4 and nome[:12] in descricao:
            return 0.6
        return 0.0

    def _gz_sinal_historico(self, aml, linha):
        """Quantas vezes este parceiro foi conciliado recentemente.

        Gradua em vez de responder sim ou não: parceiro conciliado cinco
        vezes nos últimos noventa dias é padrão estabelecido; uma vez é
        coincidência possível.

        Lê da trilha de decisões (gz.conciliacao.decisao) e, na falta
        dela, cai para a memória de conciliação — que é o que existia
        antes e continua valendo enquanto a trilha não acumula histórico.
        """
        if not aml.partner_id:
            return 0.0

        # Modelo do próprio módulo desde a consolidação: o env.get com
        # verificação de ausência era plugabilidade de quando a trilha
        # vivia noutro módulo.
        Decisao = self.env['gz.conciliacao.decisao']
        desde = fields.Date.subtract(
            fields.Date.context_today(self), days=90)

        # CACHE por (parceiro, empresa) na chamada inteira.
        #
        # Este método roda uma vez por TÍTULO CANDIDATO, e cada linha do
        # extrato tem dezenas de candidatos. Um OFX de sessenta linhas
        # com quarenta candidatos cada fazia 2.400 `search_count` — e a
        # maioria repetia o mesmo parceiro, porque candidato do mesmo
        # fornecedor é justamente o caso comum.
        #
        # O cache vive no `env.context` por chamada de ferramenta, não
        # em atributo de instância: recordset é recriado a cada
        # `browse`, e um dict de módulo seria estado compartilhado entre
        # requisições — o defeito que já custou caro no rate limit.
        cache = self.env.context.get('gz_cache_historico')
        chave = (aml.partner_id.id, linha.company_id.id)
        if cache is not None and chave in cache:
            vezes = cache[chave]
        else:
            vezes = Decisao.sudo().search_count([
                ('partner_id', '=', aml.partner_id.id),
                ('company_id', '=', linha.company_id.id),
                ('decidido_em', '>=', desde),
            ])
            if cache is not None:
                cache[chave] = vezes
        if vezes >= 5:
            return 1.0
        if vezes >= 2:
            return 0.5
        if vezes >= 1:
            return 0.2

        # Sem trilha suficiente, a memória de assinatura ainda informa.
        memoria = self.env['gz.conciliacao.memoria'].gz_consultar(
            linha.payment_ref, company=linha.company_id)
        if (memoria and memoria.partner_id
                and aml.partner_id == memoria.partner_id):
            return 0.6
        return 0.0

    def _gz_texto_sinal(self, chave, nota, aml, linha, diferenca):
        """Frase curta explicando por que o sinal pontuou."""
        if chave == 'valor':
            if nota >= 1.0:
                return 'idêntico'
            if nota >= 0.6:
                return 'diferença de %.2f' % abs(diferenca)
            return 'pagamento parcial possível'
        if chave == 'documento':
            return ('CNPJ/CPF do parceiro no histórico' if nota >= 1.0
                    else 'mesma raiz de CNPJ (outra filial)')
        if chave == 'parceiro':
            return 'mesmo parceiro do extrato'
        if chave == 'data':
            # Guarda de None: título postado SEM vencimento existe — o
            # painel tem um bloco inteiro para ele ("não entram na
            # projeção"). Se o domínio de candidatos admitir um, a
            # subtração levantaria TypeError e derrubaria a sugestão
            # inteira, não só aquele candidato.
            if not aml.date_maturity or not linha.date:
                return 'sem vencimento definido'
            dias = abs((fields.Date.to_date(linha.date)
                        - aml.date_maturity).days)
            return 'vence hoje' if dias == 0 else 'vence a %s dia(s)' % dias
        if chave == 'referencia':
            return ('documento citado no histórico' if nota >= 1.0
                    else 'nome do parceiro no histórico')
        if chave == 'historico':
            return ('parceiro conciliado com frequência' if nota >= 1.0
                    else 'parceiro já conciliado antes')
        return ''


    # ==================================================================
    # conciliacao_revisar
    # ==================================================================
    @gz_mcp_tool('conciliacao_revisar')
    def _gz_conciliacao_revisar(self, params):
        """Compara um extrato com o que está lançado e aponta as divergências.

        DIAGNOSTICA, não corrige. E é decisão, não limitação: quando o
        saldo não fecha, a causa costuma exigir julgamento — tarifa não
        lançada, pagamento com desconto, estorno do banco, duplicidade.
        Cada uma pede ação diferente, e o extrato sozinho não diz qual é.

        Estorno mexe em lançamento postado. Diagnóstico automático erra, e
        desfazer uma conciliação correta cria trabalho em vez de resolver.

        A divisão que faz sentido: a máquina acha, a pessoa decide, e as
        ferramentas de escrita que já existem executam.
        """
        conteudo = self._gz_extrair_ofx(params)
        try:
            extrato = parse_ofx(conteudo)
        except OFXParseError as exc:
            raise UserError(_('Falha ao ler o OFX: %s') % exc) from exc

        diario = self._gz_buscar_diario_banco(
            extrato, params.get('journal_id'))
        if not diario.get('encontrado'):
            raise UserError(_(
                'Não foi possível identificar o diário bancário deste '
                'extrato (%s).\n\nInforme journal_id na chamada.'
            ) % diario.get('motivo', 'motivo não informado'))

        revisao = RevisaoConciliacao(
            self.env, extrato, diario, self._gz_company())
        resultado = revisao.revisar()

        return {
            'sucesso': True,
            **self._gz_bloco_empresas(),
            **resultado,
            'observacao': _(
                'Esta revisão não altera nada. Para corrigir, use as '
                'ferramentas de lançamento e conciliação depois de '
                'confirmar cada divergência.'),
        }

    # ==================================================================
    # conciliacao_desempenho
    # ==================================================================
    @gz_mcp_tool('conciliacao_desempenho')
    def _gz_conciliacao_desempenho(self, params):
        """Taxa de acerto da sugestão e onde ela mais erra.

        Responde a pergunta que ficou sem resposta enquanto as memórias
        não tinham trilha: o sistema está ajudando ou atrapalhando?
        """
        # O raise por modelo ausente foi removido: desde a consolidação
        # a trilha vive neste módulo e o modelo sempre existe. A mensagem
        # descrevia um estado impossível.
        Decisao = self.env['gz.conciliacao.decisao']

        dias = int(params.get('dias') or 90)
        empresa = self._gz_empresas_da_chamada()[:1]
        taxa = Decisao.gz_taxa_de_acerto(dias=dias, company=empresa)
        erros = Decisao.gz_onde_erra(dias=dias, company=empresa)

        return {
            'sucesso': True,
            **self._gz_bloco_empresas(),
            'periodo_dias': dias,
            'desempenho': taxa,
            'onde_erra': erros,
        }

    # ==================================================================
    # conciliar_aplicar
    # ==================================================================
    # SEM decorador (11/09/2026). Este é o AUXILIAR — carrega e valida
    # os registros. O decorador `@gz_mcp_tool` estava aqui por engano,
    # logo abaixo do cabeçalho de seção "conciliar_aplicar", e como ele
    # registra `func.__name__`, o mapa apontava para cá.
    #
    # O despacho então chamava este método com um argumento só
    # (`parameters`), e ele exige dois:
    #
    #     TypeError: _gz_resolver_conciliacao() missing 1 required
    #                positional argument: 'aml_ids'
    #
    # A ferramenta NUNCA chegou ao `_gz_conciliar_aplicar`. O erro
    # enganava porque nomeia o auxiliar, e quem o lesse procuraria a
    # chamada errada — que está correta nas três ocorrências da suíte.
    def _gz_resolver_conciliacao(self, linha_id, aml_ids):
        """Carrega e valida os registros, ou levanta dizendo o que falta.

        Separado do fluxo de gravação porque são fases com naturezas
        diferentes: aqui nada muda na base e toda saída é um erro
        instrutivo; lá adiante tudo grava. Misturadas, era difícil ver
        onde acabava a checagem e começava o efeito colateral — e o
        método tinha 137 linhas com dois `try` no meio.

        Devolve ``(linha, titulos, contas)`` já conferidos.
        """
        StLine = self._gz_env('account.bank.statement.line', 'update')
        AML = self._gz_env('account.move.line', 'update')
        linha = StLine.browse(linha_id)
        titulos = AML.browse(aml_ids).exists()

        if not linha.exists():
            raise UserError(
                _('Linha de extrato %s não encontrada.') % linha_id)
        if not titulos:
            raise UserError(_('Nenhum título encontrado nos ids informados.'))

        ja_conciliados = titulos.filtered('reconciled')
        if ja_conciliados:
            raise UserError(_('Estes títulos já estão conciliados: %s')
                            % ', '.join(ja_conciliados.mapped('move_id.name')))

        contas = titulos.mapped('account_id')
        if len(contas) > 1:
            raise UserError(_(
                'Os títulos informados estão em contas diferentes (%s). '
                'A conciliação exige uma única conta.'
            ) % ', '.join(contas.mapped('code')))
        return linha, titulos, contas

    def _gz_aplicar_conciliacao(self, linha, suspensa, titulos, contas):
        """Grava: reclassifica a linha transitória e concilia.

        Único ponto do fluxo com efeito colateral. O ``button_draft`` /
        ``action_post`` em volta existe porque a linha transitória de um
        lançamento postado não aceita mudança de conta — e o estado
        original precisa ser restaurado, tenha dado certo ou não.
        """
        move_extrato = linha.move_id
        estava_postado = move_extrato.state == 'posted'

        # A DIFERENÇA — item 1.2 do plano.
        #
        # Extrato de R$ 6.894,13, título de R$ 6.894,00. Treze centavos
        # de tarifa embutida, IOF, arredondamento. Sem tratar, o
        # `reconcile()` deixa residual no título e ele nunca fecha; com
        # a diferença numa linha própria, o título zera e os centavos
        # vão para a conta certa — juros, desconto ou tarifa, conforme
        # o sinal e o sentido.
        #
        # Só até R$ 5,00. Acima disso não é arredondamento: é pagamento
        # parcial ou encargo de verdade, e merece o wizard de baixa com
        # encargos, que já existe.
        valor_titulos = abs(sum(titulos.mapped('amount_residual')))
        valor_linha = abs(float(linha.amount))
        diferenca = round(valor_linha - valor_titulos, 2)
        conta_dif = None
        if diferenca and abs(diferenca) <= 5.00:
            conta_dif = self._gz_conta_da_diferenca(
                linha, diferenca, contas)

        try:
            if estava_postado:
                move_extrato.button_draft()
            suspensa.write({
                'account_id': contas.id,
                # Parceiro único já garantido por _gz_validar_conciliacao.
                'partner_id': titulos[0].partner_id.id or False,
            })
            if conta_dif:
                # A suspensa passa a valer o título; a diferença vai
                # para a linha nova. Débito e crédito do lançamento
                # continuam batendo — só mudou a distribuição.
                sinal = 1 if suspensa.debit else -1
                campo = 'debit' if sinal > 0 else 'credit'
                suspensa.write({campo: valor_titulos})
                move_extrato.write({'line_ids': [(0, 0, {
                    'account_id': conta_dif.id,
                    'name': _('Diferença de conciliação: %s') % (
                        linha.payment_ref or ''),
                    'partner_id': titulos[0].partner_id.id or False,
                    campo: abs(diferenca),
                })]})
            if estava_postado:
                move_extrato.action_post()
            (suspensa + titulos).reconcile()
            if conta_dif:
                linha.message_post(body=_(
                    'Diferença de R$ %.2f lançada em <b>%s</b>.') % (
                        abs(diferenca), conta_dif.display_name))
        except Exception as exc:  # noqa: BLE001
            raise UserError(_(
                'Falha ao conciliar: %s\n\n'
                'A conciliação automática depende da configuração de contas '
                'transitórias do diário. Verifique no Odoo e, se necessário, '
                'concilie manualmente esta linha.'
            ) % exc) from exc

    def _gz_conta_da_diferenca(self, linha, diferenca, conta_titulo):
        """Para onde vai a diferença, pelo sinal e pelo sentido.

        Recebimento maior que o título → juros recebidos. Menor →
        desconto concedido ou tarifa (o banco descontou). Pagamento
        maior → juros pagos. Menor → desconto obtido.

        As contas são as mesmas do `configurar_contas`, que o
        titulo_baixar já usa. Se não configuradas, devolve None e a
        conciliação segue SEM tratar a diferença — o título fica com
        residual, como antes, e o aviso vai para o log.
        """
        recebimento = float(linha.amount) > 0
        if recebimento:
            chave = ('gz_mcp.conta_juros_recebidos' if diferenca > 0
                     else 'gz_mcp.conta_tarifa_bancaria')
        else:
            chave = ('gz_mcp.conta_juros_pagos' if diferenca > 0
                     else 'gz_mcp.conta_desconto_obtido')
        # B24 (09/10/2026): a conta DA EMPRESA DA LINHA — o id global só
        # servia a uma das cinco.
        conta, motivo = self._gz_conta_configurada(chave, linha.company_id)
        if not conta:
            _logger.info(
                'Conciliação: diferença de %.2f na linha %s sem conta '
                'configurada para %s (%s). %s Título fica com residual.',
                diferenca, linha.id, linha.company_id.name, chave, motivo)
            return None
        return conta

    @gz_mcp_tool('conciliar_aplicar')
    def _gz_conciliar_aplicar(self, params):
        """Concilia uma linha de extrato com um ou mais títulos em aberto."""
        linha_id = params.get('statement_line_id')
        aml_ids = params.get('move_line_ids') or (
            [params['move_line_id']] if params.get('move_line_id') else []
        )
        if not linha_id or not aml_ids:
            raise UserError(_(
                'Informe statement_line_id e move_line_id (ou move_line_ids).'
            ))

        linha, titulos, contas = self._gz_resolver_conciliacao(
            linha_id, aml_ids)

        # ---- Revalidação: o que sugerir valida, aplicar tem que validar --
        #
        # As duas ferramentas são expostas separadamente no MCP. Nada obriga
        # o assistente a passar por conciliar_sugerir antes: os ids podem
        # vir de titulos_listar, de uma conversa anterior, ou de inferência
        # sobre o que o usuário descreveu. Confiar que a etapa anterior
        # validou é confiar em algo que não é garantido.
        # B19 (09/10/2026): `confirmar_parceiro` nunca chegava à validação
        # — a mensagem de parceiro divergente mandava confirmar, e a
        # confirmação era descartada aqui. O pedido ficava num laço.
        self._gz_validar_conciliacao(
            linha, titulos, contas, bool(params.get('confirmar_parcial')),
            confirmar_parceiro=bool(params.get('confirmar_parceiro')))

        # ---- Alçada -----------------------------------------------------
        self._gz_verificar_alcada(
            abs(float(linha.amount)),
            _('Conciliação da linha de extrato "%s"') % (
                linha.payment_ref or linha.id),
            documento=linha.move_id or linha,
            detalhes={
                _('Extrato'): linha.payment_ref or '',
                _('Data'): str(linha.date),
                _('Valor'): '%.2f' % abs(float(linha.amount)),
                _('Títulos'): ', '.join(
                    t.move_id.name or '' for t in titulos)[:200],
            },
        )

        suspensa = self._gz_linha_suspensa(linha)
        if not suspensa:
            raise UserError(_(
                'Não foi possível localizar a linha transitória do extrato. '
                'A linha pode já estar conciliada.'
            ))

        self._gz_aplicar_conciliacao(linha, suspensa, titulos, contas)
        titulos.invalidate_recordset(['amount_residual', 'reconciled'])

        # Aprende com o que acabou de ser confirmado por um humano.
        #
        # O registro acontece DEPOIS da conciliação bem-sucedida, e só
        # aqui: aprender de sugestão aceita mas não aplicada ensinaria o
        # sistema a repetir uma intenção, não uma decisão.
        #
        # Falha no aprendizado não desfaz a conciliação — a memória é
        # acessório, e perder a conciliação por causa dela seria inverter
        # a hierarquia entre as duas coisas.
        try:
            memoria = self.env['gz.conciliacao.memoria'].gz_registrar(
                linha.payment_ref,
                contas,
                partner=titulos[0].partner_id or None,
                valor=abs(float(linha.amount)),
                company=linha.company_id,
                origem='uso',
            )
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                'GZ memória: falha ao registrar padrão da linha %s: %s',
                linha.id, exc)
            memoria = False

        # Trilha da decisão.
        #
        # Registra o que o sistema teria sugerido e o que foi de fato
        # aplicado. É daqui que sai a taxa de acerto — e o sinal de
        # histórico da própria pontuação.
        #
        # Recalcular a sugestão aqui custa uma consulta a mais, e é o que
        # permite saber se o operador aceitou ou corrigiu. Sem isso a
        # trilha registraria o quê, não o se-acertou.
        decisao = self._gz_registrar_decisao(linha, titulos)

        return {
            'sucesso': True,
            'linha_extrato': linha.id,
            # COMO esta conciliação foi decidida.
            #
            # O Xero rotula cada item conciliado — Rule, Match, Memory,
            # Prediction ou Manual — e mostra o raciocínio ao passar o
            # mouse. É transparência barata e de alto valor: quando o
            # resultado surpreende, dá para saber o que o produziu sem
            # abrir o código.
            #
            # O campo `origem` da gz.conciliacao.decisao já guardava
            # isso; faltava expor no retorno.
            'metodo': self._gz_metodo_da_conciliacao(linha, titulos),
            'decisao_registrada': decisao,
            'memoria_registrada': {
                'assinatura': memoria.assinatura,
                'ocorrencias': memoria.ocorrencias,
                'confiavel': memoria.confiavel,
            } if memoria else {},
            'titulos_conciliados': [{
                'move_line_id': t.id,
                'documento': t.move_id.name,
                'saldo_restante': float(t.amount_residual),
                'quitado': t.reconciled,
            } for t in titulos],
        }

    def _gz_metodo_da_conciliacao(self, linha, titulos):
        """Rótulo de COMO a conciliação foi decidida.

        Ordem de precedência, da explicação mais forte para a mais
        fraca: regra configurada > memória confiável > sugestão da
        pontuação > manual. Uma linha que casou por regra e também tinha
        memória é atribuída à regra, porque foi ela que decidiu.
        """
        try:
            if self._gz_regra_configurada(linha):
                return {'tipo': 'regra',
                        'rotulo': _('Regra de conciliação configurada'),
                        'explicacao': _(
                            'Um account.reconcile.model casou com esta '
                            'linha. A classificação não dependeu de '
                            'palpite.')}
            # `gz_consultar`, não `gz_sugerir` — assinatura conferida na
            # fonte. Devolve RECORDSET (já filtrado por confiavel=True),
            # não dicionário. Supor a outra API leria `.get()` de um
            # recordset e falharia; ou pior, num dia em que existisse um
            # `gz_sugerir` com outra semântica, gravaria rótulo errado
            # em silêncio.
            memoria = self.env['gz.conciliacao.memoria'].gz_consultar(
                linha.payment_ref, company=linha.company_id)
            if memoria:
                return {'tipo': 'memoria',
                        'rotulo': _('Memória de conciliações anteriores'),
                        'ocorrencias': memoria.ocorrencias,
                        'explicacao': _(
                            'Este padrão já foi conciliado assim antes, '
                            'e o histórico é consistente.')}
        except Exception:  # noqa: BLE001
            _logger.debug('GZ conciliação: método indeterminado',
                          exc_info=True)
        return {'tipo': 'manual',
                'rotulo': _('Decidido na hora'),
                'explicacao': _(
                    'Sem regra nem histórico consistente para esta '
                    'linha — a escolha foi de quem conciliou.')}

    def _gz_registrar_decisao(self, linha, titulos):
        """Guarda o que foi decidido e se coincidiu com a sugestão.

        Silencioso em caso de falha: a trilha é observação, e um erro ao
        gravá-la não pode desfazer conciliação já aplicada.
        """
        Decisao = self.env['gz.conciliacao.decisao']
        if not titulos:
            return {}
        try:
            regra = self._gz_regra_configurada(linha)
            sugestoes = self._gz_candidatos_pontuados(linha)
            sugerido = sugestoes[0] if sugestoes else None

            if regra:
                origem, pontuacao, detalhe = 'regra', 1.0, 'regra cadastrada'
            elif sugerido and sugerido['aml'] == titulos[0]:
                origem = 'pontuacao'
                pontuacao = sugerido['pontuacao'] / 100.0
                detalhe = '; '.join(sugerido['razoes'][:3])
            else:
                origem, pontuacao, detalhe = 'manual', 0.0, ''

            registro = Decisao.gz_registrar(
                linha,
                move_line=titulos[0],
                origem=origem,
                pontuacao=pontuacao,
                detalhamento=detalhe,
                sugerido=sugerido['aml'] if sugerido else None,
            )
            if not registro:
                return {}
            return {
                'id': registro.id,
                'origem': origem,
                'sugestao_aceita': registro.aceita,
                'corrigida': registro.corrigida,
            }
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                'GZ trilha: falha ao registrar a decisão da linha %s: %s',
                linha.id, exc)
            return {}

    def _gz_validar_conciliacao(self, linha, titulos, contas,
                                confirmar_parcial=False,
                                confirmar_parceiro=False):
        """Aplica em ``aplicar`` as mesmas regras que ``sugerir`` já usa.

        Três checagens, e a razão de cada uma:

        **Natureza.** O sinal de ``linha.amount`` determina se é recebimento
        ou pagamento, e ``sugerir`` só oferece títulos da conta compatível.
        Sem esta checagem, uma entrada de caixa pode amortizar um título de
        fornecedor: a carteira de contas a pagar encolhe sem que ninguém
        tenha pago, e o recebimento do cliente some da conciliação. As duas
        contas são reconciliáveis, então o ``reconcile()`` do Odoo executa
        sem reclamar.

        **Parceiro único.** Uma linha de extrato tem um pagador. O código já
        validava conta única com mensagem clara e, três linhas abaixo,
        resolvia o parceiro com ``titulos[0]`` — os demais eram descartados
        em silêncio e a linha ficava atribuída a um deles.

        **Cobertura.** Conciliação parcial é rotina — pagamento parcial de
        duplicata acontece todo dia. Conciliar contra dez títulos com um
        crédito que cobre 2% do total não acontece nunca. O critério aqui
        não é percentual, que seria arbitrário e viveria em discussão: é a
        **contagem**. Parcial é permitido quando no máximo UM título fica
        parcialmente consumido; além disso, exige confirmação explícita.
        """

        # PARCEIRO DIVERGENTE.
        #
        # Conciliar o recebível do cliente A com um pagamento do
        # cliente B zera os dois títulos errados: A fica pago sem ter
        # pagado, B some da cobrança. Nenhum erro aparece — os valores
        # batem, e o aging mente para os dois.
        #
        # O `account_reconcile_restrict_partner_mismatch` do OCA
        # bloqueia sempre. Aqui há SAÍDA por confirmação, porque nesta
        # base existe o caso legítimo: cinco empresas do mesmo grupo
        # pagam uma pela outra, e sócio paga conta da empresa. Bloquear
        # sem alternativa faria o operador abandonar a ferramenta e
        # lançar à mão — que é pior.
        parceiro_linha = linha.partner_id
        parceiros_titulo = titulos.mapped('partner_id')
        if (not confirmar_parceiro and parceiro_linha and parceiros_titulo
                and parceiro_linha not in parceiros_titulo):
            raise UserError(_(
                'O extrato identifica %(linha)s e o título é de '
                '%(titulo)s.\n\n'
                'Conciliar assim zera o título de quem não pagou e tira '
                'da cobrança quem pagou — e nenhum relatório acusa, '
                'porque os valores batem.\n\n'
                'Se for pagamento de terceiro (uma empresa do grupo '
                'pagando pela outra, sócio pagando conta da empresa), '
                'confirme para prosseguir.'
            ) % {'linha': parceiro_linha.display_name,
                 'titulo': ', '.join(parceiros_titulo.mapped(
                     'display_name'))[:80]})
        valor = abs(float(linha.amount))
        recebimento = float(linha.amount) > 0
        tipo_esperado = 'asset_receivable' if recebimento else 'liability_payable'

        # ---- 1. Natureza -------------------------------------------------
        if contas.account_type != tipo_esperado:
            raise UserError(_(
                'Natureza incompatível.\n\n'
                'A linha de extrato é um %(natureza)s de %(valor).2f, que só '
                'concilia com %(esperado)s.\n'
                'Os títulos informados estão na conta %(conta)s (%(tipo)s).\n\n'
                'Conciliar assim faria a carteira encolher sem pagamento '
                'correspondente. Use conciliar_sugerir para encontrar os '
                'títulos compatíveis.'
            ) % {
                'natureza': 'recebimento' if recebimento else 'pagamento',
                'valor': valor,
                'esperado': ('contas a receber' if recebimento
                             else 'contas a pagar'),
                'conta': contas.code or contas.display_name,
                'tipo': contas.account_type,
            })

        # ---- 2. Parceiro único -------------------------------------------
        parceiros = titulos.mapped('partner_id')
        if len(parceiros) > 1:
            raise UserError(_(
                'Os títulos informados são de parceiros diferentes: %s.\n\n'
                'Uma linha de extrato tem um pagador. Concilie separadamente, '
                'ou verifique se os títulos estão corretos.'
            ) % ', '.join(parceiros.mapped('display_name')))

        # ---- 3. Cobertura ------------------------------------------------
        residuais = sorted(
            (abs(float(t.amount_residual)) for t in titulos), reverse=True)
        soma = round(sum(residuais), 2)
        if soma - valor < 0.01:
            return  # a linha cobre tudo: quitação integral, nada a validar

        # Quantos títulos o valor cobre por inteiro, do maior para o menor?
        restante, integrais = valor, 0
        for residual in residuais:
            if restante + 0.01 >= residual:
                restante -= residual
                integrais += 1
            else:
                break
        parcialmente_consumidos = len(residuais) - integrais

        if parcialmente_consumidos > 1 and not confirmar_parcial:
            raise UserError(_(
                'A linha de extrato (%(valor).2f) não cobre os títulos '
                'informados (%(soma).2f em %(n)s título(s)).\n\n'
                'Aplicar assim deixaria %(parciais)s títulos parcialmente '
                'pagos de uma vez, e a linha sumiria da conciliação bancária '
                'como se o trabalho estivesse concluído.\n\n'
                'Se o pagamento é mesmo parcial e distribuído, repita com '
                'confirmar_parcial=true. Caso contrário, revise a seleção '
                'com conciliar_sugerir.'
            ) % {'valor': valor, 'soma': soma, 'n': len(titulos),
                 'parciais': parcialmente_consumidos})

    def _gz_linha_suspensa(self, linha):
        """Localiza a linha transitória (suspense) gerada pelo extrato.

        Exige que o diário tenha conta transitória configurada. O fallback
        anterior devolvia ``candidatas[0]`` — a primeira linha não conciliada
        que não fosse a conta padrão do diário — e o chamador então
        **sobrescrevia** ``account_id`` e ``partner_id`` dela.

        A ordem de ``line_ids`` não carrega semântica. Escolher por posição
        e reescrever a conta da linha escolhida é gravar em lugar
        arbitrário, e o docstring do chamador já admitia a incerteza. Numa
        base bem configurada isso nunca dispara; numa mal configurada,
        corrompe silenciosamente um lançamento.

        Sem conta transitória, recusamos com instrução — configurar o
        diário custa um minuto e é feito uma vez.
        """
        # _seek_for_lines é o método NATIVO que separa as linhas do
        # lançamento do extrato em liquidez, transitória e demais.
        #
        # Usá-lo em vez da nossa busca põe a responsabilidade em quem
        # mantém a regra: se o Odoo mudar como identifica a linha
        # transitória, herdamos a mudança de graça.
        #
        # A busca própria fica como reserva, para o caso de o método sumir
        # ou mudar de assinatura entre versões.
        if hasattr(linha, "_seek_for_lines"):
            try:
                _liquidez, suspensas, _outras = linha._seek_for_lines()
                disponiveis = suspensas.filtered(lambda l: not l.reconciled)
                if disponiveis:
                    return disponiveis[0]
            except Exception as exc:  # noqa: BLE001
                _logger.info(
                    'GZ conciliação: _seek_for_lines indisponível (%s). '
                    'Usando a busca própria.', exc)

        conta_suspensa = linha.journal_id.suspense_account_id
        if not conta_suspensa:
            raise UserError(_(
                'O diário %(diario)s não tem conta transitória '
                '(suspense_account_id) configurada.\n\n'
                'Sem ela não há como identificar com segurança qual linha do '
                'lançamento do extrato representa o valor a conciliar, e '
                'escolher pela ordem gravaria em lugar arbitrário.\n\n'
                'Configure em Contabilidade > Configuração > Diários > '
                '%(diario)s > Conta transitória.'
            ) % {'diario': linha.journal_id.display_name})

        candidatas = linha.move_id.line_ids.filtered(
            lambda l: not l.reconciled
            and l.account_id == conta_suspensa
        )
        return candidatas[0] if candidatas else False

    # ==================================================================
    # Helpers
    # ==================================================================
    def _gz_extrair_ofx(self, params):
        # B19 (09/10/2026): o schema da conciliacao_revisar promete
        # `arquivo_base64` e `conteudo` — e aqui só se lia `ofx` e
        # `ofx_base64`. Quem seguia o schema recebia "informe o extrato".
        # Os dois pares valem, nas três ferramentas que usam este método.
        texto = params.get('ofx') or params.get('conteudo')
        if texto:
            return texto
        codificado = params.get('ofx_base64') or params.get('arquivo_base64')
        if codificado:
            try:
                return base64.b64decode(codificado)
            except Exception as exc:
                raise UserError(_('Base64 do extrato inválido: %s') % exc) from exc
        if params.get('attachment_id'):
            anexo = self._gz_env('ir.attachment').browse(params['attachment_id'])
            if not anexo.exists():
                raise UserError(_('Anexo %s não encontrado.') % params['attachment_id'])
            return base64.b64decode(anexo.datas)
        raise UserError(_(
            'Informe o extrato em um destes parâmetros: conteudo (ou ofx), '
            'arquivo_base64 (ou ofx_base64) ou attachment_id.'
        ))

    @api.model
    def _gz_conta_bate(self, extrato, journal):
        """A conta do arquivo é a do diário?

        O OFX do Santander traz ACCTID como agência+conta grudadas —
        "2494130008764" é agência 2494, conta 130008764. O diário guarda
        "13000876-4". Comparar exige normalizar os dois e casar por
        SUFIXO, não por substring.

        `digitos in numero` era substring, e substring casa demais:
        a conta "8764" casaria com "130008764" de outra empresa. Sufixo
        exige que o fim seja o mesmo, que é como conta bancária se
        identifica.
        """
        so_digitos = lambda t: ''.join(c for c in (t or '') if c.isdigit())
        arquivo = so_digitos(extrato.get('conta'))
        diario = so_digitos(journal.bank_acc_number)
        if not arquivo or not diario:
            return None  # não dá para afirmar nem negar
        # o menor tem que ser sufixo do maior, com pelo menos 5 dígitos
        menor, maior = sorted((arquivo, diario), key=len)
        return len(menor) >= 5 and maior.endswith(menor)

    def _gz_buscar_diario_banco(self, extrato, journal_id=None):
        """Localiza o diário bancário pela conta informada no OFX."""
        Journal = self._gz_env('account.journal')
        if journal_id:
            journal = Journal.browse(journal_id)
            if not journal.exists():
                return {'encontrado': False, 'motivo': 'journal_id inexistente'}
            # CONFERE mesmo com o diário informado.
            #
            # A versão anterior aceitava sem olhar: informar o diário
            # DESLIGAVA a validação. Foi possível importar o extrato de
            # Içara no banco de outra empresa — e o dinheiro de uma
            # aparecia na conta da outra, com o saldo das duas errado e
            # nenhum aviso.
            #
            # Escolher o diário é dizer "sei qual é"; não é autorização
            # para ignorar o que o arquivo declara.
            bate = self._gz_conta_bate(extrato, journal)
            if bate is False:
                return {
                    'encontrado': False,
                    'motivo': _(
                        'O arquivo é da conta %(arq)s e o diário "%(d)s" é '
                        'da conta %(dia)s, da empresa %(emp)s. Importar '
                        'aqui colocaria o dinheiro de uma empresa na conta '
                        'de outra.'
                    ) % {'arq': extrato.get('conta') or '?',
                         'd': journal.name,
                         'dia': journal.bank_acc_number or _('não cadastrada'),
                         'emp': journal.company_id.name},
                    'conta_arquivo': extrato.get('conta'),
                    'conta_diario': journal.bank_acc_number,
                }
            return {'encontrado': True, 'id': journal.id, 'nome': journal.name,
                    'casado_por': ('conta conferida' if bate
                                   else 'diário informado, conta não cadastrada'),
                    'aviso': None if bate else _(
                        'O diário "%s" não tem número de conta cadastrado — '
                        'não foi possível conferir se o arquivo é dele. '
                        'Cadastre a conta bancária no diário.') % journal.name}

        conta = (extrato.get('conta') or '').strip()
        if conta:
            for journal in Journal.search([('type', '=', 'bank')]):
                if self._gz_conta_bate(extrato, journal):
                    return {
                        'encontrado': True, 'id': journal.id, 'nome': journal.name,
                        'casado_por': 'número da conta',
                    }

        bancarios = Journal.search([('type', '=', 'bank')])
        if len(bancarios) == 1 and not conta:
            # Só quando o arquivo NÃO declara conta. Se declara e não
            # casou, cair no único diário seria adivinhar — e adivinhar
            # aqui põe extrato na empresa errada.
            return {
                'encontrado': True, 'id': bancarios.id, 'nome': bancarios.name,
                'casado_por': 'único diário bancário da base',
            }
        return {
            'encontrado': False,
            'motivo': 'conta %s não casou com nenhum diário (%s diários bancários)'
                      % (conta or '?', len(bancarios)),
            'diarios_disponiveis': [
                {'id': j.id, 'nome': j.name, 'conta': j.bank_acc_number or ''}
                for j in bancarios
            ],
        }

    def _gz_detectar_duplicadas(self, extrato, journal_id):
        """Identifica transações já importadas.

        POR QUE O FITID NÃO BASTA (11/09/2026)
        ======================================
        O Santander gera o FITID assim:

            3599 110019248 20260911070905 3
            ag.  conta      CARIMBO        seq

        O carimbo é o momento em que o ARQUIVO foi gerado, não a data
        da transação. Oito lançamentos de 10/09 vieram todos com
        carimbo de 11/09 07:09.

        Reexportando o mesmo período às 11h12, os catorze FITIDs
        mudaram — nenhum batia com a base. O sistema anunciava "14
        novas transações" quando treze eram as mesmas, e importar
        teria duplicado o extrato inteiro.

        O FITID identifica a EXPORTAÇÃO, não a transação.

        A CHAVE QUE FUNCIONA
        ====================
        Data + valor + diário. Se os três batem, é a mesma transação —
        independentemente do identificador que o banco resolveu
        inventar naquela exportação.

        A descrição fica FORA da chave de propósito: o mesmo
        lançamento veio como "PIX ENVIADO     ORTHOPHYSIO" numa
        exportação e "Pix Enviado ORTHOPHYSIO" na outra. Maiúsculas e
        espaçamento mudam entre arquivos do mesmo banco, e comparar
        texto reintroduziria o problema que estamos resolvendo.

        DUAS TRANSAÇÕES IDÊNTICAS NO MESMO DIA
        ======================================
        Dois PIX de R$ 50 para o mesmo fornecedor em 10/09 são
        legítimos e têm a mesma chave. Por isso comparamos por
        CONTAGEM: se o arquivo traz duas e a base tem uma, uma é nova.
        Uma chave só marcaria as duas como duplicadas e a segunda
        nunca entraria.
        """
        if not journal_id:
            return []
        transacoes = extrato.get('transacoes') or []
        if not transacoes:
            return []

        # Janela de datas do arquivo: sem ela, a busca varreria o
        # extrato inteiro do diário.
        datas = [t['data'] for t in transacoes if t.get('data')]
        if not datas:
            return []
        StLine = self._gz_env('account.bank.statement.line')
        existentes = StLine.search([
            ('journal_id', '=', journal_id),
            ('date', '>=', min(datas)),
            ('date', '<=', max(datas)),
        ])

        def chave(data, valor):
            # Centavos em inteiro: comparar float por igualdade é
            # convite a 0.1 + 0.2 != 0.3.
            return (str(data), round(float(valor or 0.0) * 100))

        # Quantas vezes cada chave JÁ existe na base.
        na_base = {}
        por_chave = {}
        for linha in existentes:
            k = chave(linha.date, linha.amount)
            na_base[k] = na_base.get(k, 0) + 1
            por_chave.setdefault(k, []).append(linha)

        duplicadas, consumidas = [], {}
        for idx, t in enumerate(transacoes):
            if not t.get('data'):
                continue
            k = chave(t['data'], t.get('valor'))
            usadas = consumidas.get(k, 0)
            if usadas >= na_base.get(k, 0):
                # A base não tem mais ocorrências desta chave: esta é
                # nova de verdade.
                continue
            linha = por_chave[k][usadas]
            consumidas[k] = usadas + 1
            duplicadas.append({
                'indice': idx,
                'id_unico': t.get('id_unico'),
                'statement_line_id': linha.id,
                'data': str(linha.date),
                'descricao': linha.payment_ref,
                'valor': float(linha.amount),
                'como': _('data e valor'),
            })
        return duplicadas

    def _gz_adivinhar_parceiro(self, transacao):
        """Identifica o parceiro pelo que o extrato traz.

        Quatro tentativas, da mais certa à mais fraca:

        1. **CNPJ/CPF no histórico.** "Pix Recebido 54319416000104" —
           catorze dígitos é CNPJ, onze é CPF. Casa com `vat` sem
           pontuação. É a única fonte que não erra.
        2. **Nome exato**, sem acento e sem caixa.
        3. **Nome por tokens.** "PIX ENVIADO LIDIANE DAMASIO STEINBACK"
           vira {LIDIANE, DAMASIO, STEINBACK}; casa com o parceiro cujo
           nome normalizado contém pelo menos dois desses tokens. É o
           que acha o funcionário mesmo quando o banco corta o nome ou
           troca a ordem.
        4. **Prefixo**, como antes, para o que sobrar.

        Só devolve quando há UM candidato. Dois "SILVA" é ambiguidade, e
        ambiguidade resolvida no chute é parceiro errado na fatura.

        A versão anterior só tentava 2 e 4, sem normalizar — "LIDIANE
        DAMÁSIO" cadastrada com acento nunca casava com o extrato sem.
        """
        import re as _re
        Partner = self._gz_env('res.partner')

        ref = (transacao.get('descricao') or '')
        m = _re.search(r'\b(\d{14}|\d{11})\b', ref)
        if m:
            # `gz_doc_norm` é o CPF/CNPJ sem pontuação, armazenado —
            # a suíte já tinha isto. Uma consulta indexada, e não uma
            # varredura em Python por 2.000 parceiros.
            campo = ('gz_doc_norm' if 'gz_doc_norm' in Partner._fields
                     else 'vat')
            p = Partner.search([(campo, '=', m.group(1))], limit=1)
            if p:
                return p.id

        nome = (transacao.get('contraparte') or '').strip()
        if len(nome) < 5:
            return False

        def norm(t):
            import unicodedata
            t = ''.join(c for c in unicodedata.normalize('NFD', t or '')
                        if unicodedata.category(c) != 'Mn')
            return _re.sub(r'[^A-Z0-9 ]+', ' ', t.upper()).split()

        alvo = norm(nome)
        if not alvo:
            return False
        alvo_txt = ' '.join(alvo)

        exato = Partner.search([('name', '=ilike', nome)], limit=1)
        if exato:
            return exato.id

        # Tokens: só os de 3+ letras, para "DE", "DA", "E" não casarem.
        tokens = {t for t in alvo if len(t) >= 3}
        if len(tokens) >= 2:
            # busca ampla pelo token mais longo (mais distintivo) e
            # refina em Python — um `ilike` por token seria N consultas
            candidatos = Partner.search(
                [('name', 'ilike', max(tokens, key=len))], limit=50)
            bons = [c for c in candidatos
                    if len(tokens & set(norm(c.name))) >= 2]
            if len(bons) == 1:
                return bons[0].id
            # dois ou mais com 2 tokens: exige o nome inteiro
            exatos = [c for c in bons if ' '.join(norm(c.name)) == alvo_txt]
            if len(exatos) == 1:
                return exatos[0].id

        parceiro = Partner.search([('name', 'ilike', nome[:15])], limit=2)
        return parceiro.id if len(parceiro) == 1 else False
