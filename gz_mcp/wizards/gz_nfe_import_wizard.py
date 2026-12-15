# -*- coding: utf-8 -*-
"""
Wizard de importação de XML de NF-e numa fatura.

Fluxo em duas etapas, deliberadamente:

1. **Upload** — você escolhe o arquivo e o wizard lê, sem gravar nada.
2. **Prévia** — mostra o que será preenchido: parceiro, itens, totais,
   vencimentos e alertas de duplicidade. Só então você confirma.

A separação existe porque corrigir lançamento contábil depois de postado
exige estorno. Ler é barato; escrever não.
"""
import base64
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.danfe import gerar_danfe_ou_none
from ..models.danfse import gerar_danfse_ou_none
from ..models.nfe_parser import NFeParseError, parse_nfe, resumo_nfe
from ..models.nfse_parser import (NFSeParseError, detectar_tipo, parse_nfse,
                                  resumo_nfse)

_logger = logging.getLogger(__name__)

# Ver `_ler_xml`: o teto existe contra o arquivo errado, não contra o
# XML grande.
TAMANHO_MAXIMO_XML = 5 * 1024 * 1024


class GzNfeImportWizard(models.TransientModel):
    _name = 'gz.nfe.import.wizard'
    _description = 'Importar XML de NF-e'

    move_id = fields.Many2one('account.move', string='Fatura', required=True,
                              ondelete='cascade')
    move_type = fields.Selection(related='move_id.move_type')
    gz_nfe_recebida_id = fields.Many2one(
        'gz.nfe.recebida', string='NF-e recebida', readonly=True,
        help='Preenchido quando a importação parte da caixa de entrada da '
             'Focus, para que a nota seja marcada como lançada ao final.')
    etapa = fields.Selection([('upload', 'Envio'), ('previa', 'Prévia')],
                             default='upload', string='Etapa')

    arquivo = fields.Binary(string='Arquivo XML', attachment=False)
    arquivo_nome = fields.Char(string='Nome do arquivo')

    criar_parceiro = fields.Boolean(
        string='Criar parceiro se não existir', default=True,
        help='Se o CNPJ do XML não estiver cadastrado, cria o parceiro com '
             'os dados da nota.')
    account_id = fields.Many2one(
        'account.account', string='Conta contábil',
        help='Opcional. Preenchida com a conta habitual deste fornecedor '
             'quando há histórico suficiente; vazia, o Odoo usa a conta '
             'padrão do produto ou do diário.')
    conta_sugerida_razao = fields.Char(
        string='Por que esta conta', readonly=True,
        help='De onde veio a sugestão. Sugestão sem explicação é palpite '
             'com aparência de dado.')

    # ---- campos de prévia, só leitura ----
    # Campos escalares para o cabeçalho e HTML para as tabelas: texto
    # corrido em campo multilinha quebrava mal e ficava ilegível.
    numero_nota = fields.Char(string='Número', readonly=True)
    chave_nota = fields.Char(string='Chave de acesso', readonly=True)
    emissao_nota = fields.Date(string='Emissão', readonly=True)
    natureza_nota = fields.Char(string='Natureza da operação', readonly=True)
    parceiro_nome = fields.Char(string='Parceiro', readonly=True)
    parceiro_doc = fields.Char(string='CNPJ/CPF', readonly=True)
    parceiro_situacao = fields.Char(string='Situação', readonly=True)
    total_xml = fields.Monetary(string='Total da nota', readonly=True,
                                currency_field='currency_id')
    currency_id = fields.Many2one('res.currency', readonly=True,
                                  default=lambda s: s.env.company.currency_id)
    total_itens = fields.Integer(string='Qtd. de itens', readonly=True)
    total_parcelas = fields.Integer(string='Qtd. de parcelas', readonly=True)
    vencimentos_html = fields.Html(string='Vencimentos', readonly=True,
                                   sanitize=False)
    itens_html = fields.Html(string='Itens', readonly=True, sanitize=False)
    alertas_html = fields.Html(string='Alertas', readonly=True, sanitize=False)
    tem_alertas = fields.Boolean(readonly=True)
    danfe_situacao = fields.Char(string='DANFE', readonly=True)
    # VISUALIZAÇÃO DA NOTA NA PRÉVIA (22/09/2026).
    #
    # Combinada em 15/08 e não entregue: a análise já GERAVA o PDF da
    # DANFE/DANFSE — só para escrever "será gerada e anexada" num campo
    # de texto — e o descartava. O operador conferia uma tabela montada
    # por nós, sem ver o documento que o fornecedor emitiu, que é onde
    # se enxerga o que a tabela não mostra: observações, dados de
    # cobrança, a cara de uma nota "estranha".
    #
    # `attachment=False`: o PDF vive e morre com o assistente
    # (transitório). O anexo definitivo continua sendo criado na
    # importação, na fatura.
    previa_pdf = fields.Binary(string='Documento', readonly=True,
                               attachment=False)
    previa_pdf_nome = fields.Char(readonly=True)
    # A fatura foi criada SÓ para servir de alvo a esta prévia (caixa de
    # entrada)? Se a prévia for abandonada, ela é removida — ver unlink.
    gz_move_provisorio = fields.Boolean(readonly=True)

    divergencias_html = fields.Html(string='Cadastro do parceiro',
                                    readonly=True, sanitize=False)

    # ==================================================================
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('move_id'):
                vals['move_id'] = self.env.context.get('active_id')
        return super().create(vals_list)

    def _ler_xml(self):
        """Decodifica o anexo e devolve o dicionário da NF-e."""
        self.ensure_one()
        if not self.arquivo:
            raise UserError(_('Selecione o arquivo XML da nota.'))
        try:
            bruto = base64.b64decode(self.arquivo)
        except Exception as exc:
            raise UserError(_('Não foi possível ler o arquivo: %s') % exc) from exc

        # TETO DE TAMANHO — o arquivo é lido inteiro em memória e
        # parseado. Um XML de NF-e legítimo raramente passa de 500 KB;
        # nota de serviço fica na casa dos 10 KB.
        #
        # O caso real não é XML gigante: é o arquivo ERRADO. Alguém
        # arrasta o PDF do boleto, um ZIP, ou o backup de 40 MB — e sem
        # teto o worker fica processando lixo até estourar, com uma
        # mensagem que não ajuda ninguém.
        #
        # 5 MB dá dez vezes de folga sobre a maior nota plausível.
        if len(bruto) > TAMANHO_MAXIMO_XML:
            raise UserError(_(
                'O arquivo tem %(tamanho)s MB, acima do limite de '
                '%(limite)s MB.\n\n'
                'Um XML de nota fiscal raramente passa de 1 MB — '
                'confira se o arquivo enviado é mesmo o XML, e não o PDF '
                'ou um pacote compactado.'
            ) % {
                'tamanho': round(len(bruto) / 1048576.0, 1),
                'limite': TAMANHO_MAXIMO_XML // 1048576,
            })
        for codificacao in ('utf-8', 'latin-1', 'cp1252'):
            try:
                texto = bruto.decode(codificacao)
                break
            except UnicodeDecodeError:
                continue
        else:
            texto = bruto.decode('utf-8', errors='replace')
        # O mesmo botão aceita NF-e (mercadoria) e NFS-e (serviço). Obrigar
        # o usuário a escolher o tipo antes de enviar seria pedir que ele
        # soubesse algo que o próprio arquivo informa.
        tipo = detectar_tipo(texto)
        if tipo == 'nfse':
            try:
                documento = parse_nfse(texto)
            except NFSeParseError as exc:
                raise UserError(_(
                    'O arquivo parece uma NFS-e, mas não pôde ser lido: %s'
                ) % exc) from exc
        elif tipo == 'nfe':
            try:
                documento = parse_nfe(texto)
            except NFeParseError as exc:
                raise UserError(_(
                    'O arquivo parece uma NF-e, mas não pôde ser lido: %s'
                ) % exc) from exc
        else:
            raise UserError(_(
                'O arquivo não foi reconhecido como NF-e nem como NFS-e.\n\n'
                'Confira se é o XML da nota — e não o DANFE em PDF, o XML de '
                'um evento (cancelamento, carta de correção) ou o resumo da '
                'nota.'
            ))
        # Guardado para virar anexo depois, preservando o original.
        documento['_xml_original'] = texto
        return documento


    # ==================================================================
    # Validação de titularidade
    # ==================================================================
    def _validar_titularidade(self, nfe):
        """Confere se a nota pertence a esta empresa e a este tipo de fatura.

        A REGRA vive em `gz.titularidade.mixin` desde que o mesmo
        bloqueio passou a ser necessário no lançamento direto da nota
        recebida (`gz.nfe.recebida.action_lancar`). Duas implementações
        da mesma regra divergiriam na manutenção — alguém corrigiria uma
        e o buraco reabriria no outro caminho.

        Aqui fica só a extração dos dados do XML; a decisão é lá.
        """
        move = self.move_id
        emit = (nfe.get('emitente') or {})
        dest = (nfe.get('destinatario') or {})
        return self.env['gz.titularidade.mixin']._gz_validar_titularidade(
            empresa=move.company_id,
            doc_emit=emit.get('documento') or '',
            doc_dest=dest.get('documento') or '',
            entrada=move.move_type in ('in_invoice', 'in_refund'),
            nome_emit=emit.get('nome'),
            nome_dest=dest.get('nome'),
        )

    # ==================================================================
    def action_analisar(self):
        """Lê o XML e monta a prévia. Não grava nada."""
        self.ensure_one()
        nfe = self._ler_xml()
        move = self.move_id

        contraparte = move._gz_contraparte(nfe)
        documento = contraparte.get('documento') or ''
        existente = False
        if documento:
            # Comparação no banco, com o índice funcional criado em
            # gz_nfe_recebida.init(). A varredura anterior lia até 5.000
            # parceiros em Python e, acima disso, não encontrava o cadastro
            # existente — criando duplicata pelo código que existe para
            # evitá-la. É a mesma correção aplicada na busca do balcão e
            # no casamento de parceiro da caixa de entrada.
            self.env.cr.execute(
                """
                SELECT id FROM res_partner
                 WHERE vat IS NOT NULL
                   AND regexp_replace(vat, '\\D', '', 'g') = %s
                 ORDER BY id
                 LIMIT 1
                """, (documento,))
            achado = self.env.cr.fetchone()
            existente = (self.env['res.partner'].browse(achado[0])
                         if achado else False)

        e_nfse = nfe.get('tipo_documento') == 'NFSe'
        linhas = (move._gz_linhas_da_nfse(nfe) if e_nfse
                  else move._gz_linhas_da_nfe(nfe))

        # Conta habitual deste fornecedor, se houver histórico. Preenche o
        # campo e diz de onde veio — sugestão sem explicação é palpite com
        # aparência de dado, e o operador não tem como avaliá-la.
        if not self.account_id and existente:
            sugestao = self.env['gz.conta.memoria'].gz_sugerir(
                existente,
                descricao=(linhas.get('linhas') or [{}])[0].get('descricao'),
                move_type=move.move_type,
                company=move.company_id,
            )
            if sugestao.get('account_id'):
                self.account_id = sugestao['account_id']
                self.conta_sugerida_razao = sugestao['razao']
            elif sugestao.get('indefinido'):
                self.conta_sugerida_razao = sugestao['razao']
        duplicado = move.gz_nfe_ja_lancada(nfe)
        divergencias = self._divergencias_cadastro(existente, contraparte, move)

        alertas = []
        if duplicado:
            alertas.append(
                'ATENÇÃO: já existe o lançamento %s (id %s) com esta nota. '
                'Importar de novo criaria duplicidade.'
                % (duplicado['name'], duplicado['id']))
        if existente and divergencias:
            alertas.append(
                'O cadastro de %s será atualizado com os dados fiscais da '
                'nota: %s.'
                % (existente.display_name,
                   ', '.join(d[0] for d in divergencias)))
        if not existente:
            if self.criar_parceiro:
                alertas.append('Parceiro %s não cadastrado — será criado.'
                               % (documento or 'sem documento'))
            else:
                alertas.append('Parceiro %s não cadastrado e a criação está '
                               'desmarcada — a importação vai falhar.'
                               % (documento or 'sem documento'))
        if not nfe.get('duplicatas'):
            # DUAS CAUSAS DIFERENTES, e dizer a errada faz o operador
            # aceitar um vencimento único quando a nota tinha quatro
            # parcelas.
            #
            # A Receita só libera o XML COMPLETO depois da ciência. Antes
            # disso a Focus devolve o resumo, que traz chave, emitente e
            # valor — e NÃO traz o bloco <cobr> com as duplicatas.
            #
            # A mensagem antiga ("a nota não traz duplicatas") descrevia
            # o conteúdo do arquivo, não a realidade da nota. Quem lesse
            # concluiria que era à vista.
            sem_ciencia = self._gz_nota_sem_ciencia()
            if sem_ciencia:
                alertas.append(
                    'ATENÇÃO: esta nota ainda está SEM CIÊNCIA, e o XML '
                    'que a Receita liberou é só o resumo — ele não traz '
                    'as parcelas. Se a nota for parcelada, o vencimento '
                    'ficará errado.\n\n'
                    'Registre a ciência na nota de entrada e importe de '
                    'novo: aí o XML completo vem com o cronograma.')
            else:
                alertas.append(
                    'A nota não traz duplicatas — é à vista, ou o '
                    'vencimento seguirá a condição de pagamento do '
                    'parceiro.')
        # Avisa que a classificação ficará pendente. A fatura VAI ser
        # criada — o bloqueio anterior impedia o dado de chegar à tela
        # onde a conta é escolhida, que é a da fatura, não esta.
        if not self.account_id and not self.conta_sugerida_razao:
            alertas.append(
                'Sem conta contábil definida: as linhas vão para uma '
                'conta transitória e a fatura fica em RASCUNHO. '
                'Classifique na tela da fatura antes de confirmar.\n\n'
                'Depois de três notas deste fornecedor classificadas '
                'igual, a conta passa a vir preenchida sozinha.')

        alerta_diferenca = self._alerta_de_diferenca(linhas)
        if alerta_diferenca:
            alertas.append(alerta_diferenca)
        # Levanta UserError se a nota não for desta empresa ou estiver no
        # lado errado. Devolve avisos apenas quando não há CNPJ para comparar.
        alertas += self._validar_titularidade(nfe)

        vencimentos = nfe.get('duplicatas') or []
        # DANFE é a representação da NF-e. Para NFS-e a representação é a
        # DANFSE, gerada pelo módulo de emissão a partir de outro layout —
        # tentar aqui só produz "'NoneType' object has no attribute
        # 'attrib'", que é a biblioteca procurando elementos que não
        # existem no documento de serviço.
        if e_nfse:
            pdf, motivo_pdf = gerar_danfse_ou_none(nfe['_xml_original'])
        else:
            pdf, motivo_pdf = gerar_danfe_ou_none(nfe['_xml_original'])
        totais = nfe.get('totais') or {}

        self.write({
            'etapa': 'previa',
            'numero_nota': (move._gz_referencia_nfse(nfe)
                            if e_nfse else move._gz_referencia(nfe)),
            'chave_nota': nfe.get('chave') or '',
            'emissao_nota': nfe.get('data_emissao') or False,
            'natureza_nota': nfe.get('natureza_operacao') or '',
            'parceiro_nome': (existente.display_name if existente
                              else contraparte.get('nome') or '?'),
            'parceiro_doc': documento or '(sem CNPJ/CPF)',
            'parceiro_situacao': ('Já cadastrado' if existente
                                  else 'Será criado na importação'),
            'total_xml': totais.get('valor_nota') or 0.0,
            'total_itens': len(linhas['linhas']),
            'total_parcelas': len(vencimentos),
            'itens_html': self._tabela_itens(linhas['linhas']),
            'vencimentos_html': self._tabela_vencimentos(vencimentos),
            'alertas_html': self._lista_alertas(alertas),
            'tem_alertas': bool(alertas),
            'danfe_situacao': (
                ('DANFSE será gerada e anexada' if e_nfse
                 else 'DANFE será gerada e anexada') if not motivo_pdf
                else 'Não disponível — %s' % motivo_pdf[:80]),
            'divergencias_html': self._tabela_divergencias(divergencias, existente),
            'previa_pdf': base64.b64encode(pdf) if pdf else False,
            'previa_pdf_nome': '%s_%s.pdf' % (
                'DANFSE' if e_nfse else 'DANFE',
                nfe.get('numero') or nfe.get('chave') or 'nota'),
        })
        return self._recarregar()

    # ==================================================================
    # Montagem das tabelas da prévia
    # ==================================================================
    def _divergencias_cadastro(self, partner, contraparte, move):
        """Compara o cadastro atual com os dados fiscais, sem gravar.

        A gravação só acontece na importação. Aqui é apenas para mostrar
        na prévia o que vai mudar.
        """
        if not partner:
            return []
        novos = move._gz_vals_parceiro(contraparte)
        rotulos = {
            'name': 'Nome', 'street': 'Endereço', 'street2': 'Complemento',
            'city': 'Cidade', 'zip': 'CEP', 'phone': 'Telefone',
            'email': 'E-mail',
        }
        divergencias = []
        for campo, rotulo in rotulos.items():
            novo = novos.get(campo)
            if not novo:
                continue
            atual = partner[campo] or ''
            if (atual or '').strip() != str(novo).strip():
                divergencias.append((rotulo, atual or '—', novo))
        estado_novo = novos.get('state_id')
        if estado_novo and partner.state_id.id != estado_novo:
            divergencias.append((
                'UF', partner.state_id.display_name or '—',
                self.env['res.country.state'].browse(estado_novo).display_name))
        return divergencias

    def _tabela_divergencias(self, divergencias, existente):
        if not existente:
            return ('<p class="text-muted">O parceiro será criado com os dados '
                    'da nota.</p>')
        if not divergencias:
            return ('<p class="text-muted">Cadastro em dia com os dados '
                    'fiscais da nota.</p>')
        corpo = ''.join(
            '<tr><td>%s</td><td class="text-muted">%s</td>'
            '<td><b>%s</b></td></tr>'
            % (escape(r), escape(str(a)), escape(str(n)))
            for r, a, n in divergencias)
        return (
            '<div class="alert alert-info mb-2" role="alert">'
            'O cadastro será atualizado com os dados fiscais da nota — '
            'o XML é validado pela SEFAZ e prevalece sobre o que foi '
            'digitado à mão.</div>'
            '<table class="table table-sm o_main_table">'
            '<thead><tr><th>Campo</th><th>Atual</th><th>Da nota</th></tr>'
            '</thead><tbody>%s</tbody></table>' % corpo)

    def _tabela_itens(self, linhas):
        if not linhas:
            return '<p class="text-muted">Nenhum item.</p>'
        corpo = ''.join(
            '<tr><td>%s</td><td class="text-end">%s</td>'
            '<td class="text-end">%s</td><td class="text-end">%s</td></tr>'
            % (escape(l['descricao']), l['quantidade'],
               self._moeda(l['preco_unitario']), self._moeda(l['subtotal']))
            for l in linhas)
        return (
            '<table class="table table-sm o_main_table">'
            '<thead><tr><th>Descrição</th><th class="text-end">Qtd.</th>'
            '<th class="text-end">Unitário</th><th class="text-end">Total</th>'
            '</tr></thead><tbody>%s</tbody></table>' % corpo)

    def _tabela_vencimentos(self, duplicatas):
        if not duplicatas:
            return ('<p class="text-muted">Sem duplicatas no XML. '
                    'O vencimento seguirá a condição de pagamento do parceiro.</p>')
        corpo = ''.join(
            '<tr><td>%s</td><td>%s</td><td class="text-end">%s</td></tr>'
            % (escape(str(d.get('numero') or '')),
               escape(str(d.get('vencimento') or '')),
               self._moeda(d.get('valor') or 0))
            for d in duplicatas)
        total = sum(d.get('valor') or 0 for d in duplicatas)
        return (
            '<table class="table table-sm o_main_table">'
            '<thead><tr><th>Parcela</th><th>Vencimento</th>'
            '<th class="text-end">Valor</th></tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot><tr><th colspan="2">Total</th>'
            '<th class="text-end">%s</th></tr></tfoot></table>'
            % (corpo, self._moeda(total)))

    def _lista_alertas(self, alertas):
        if not alertas:
            return ('<div class="alert alert-success mb-0" role="alert">'
                    'Nenhum alerta. A nota pode ser importada.</div>')
        itens = ''.join('<li>%s</li>' % escape(a) for a in alertas)
        return ('<div class="alert alert-warning mb-0" role="alert">'
                '<ul class="mb-0 ps-3">%s</ul></div>' % itens)

    def _gz_linhas_tem_conta_propria(self, nfe):
        """Algum item da nota já traz conta pelo produto cadastrado?

        Se o produto do XML casa com um cadastrado que tem conta de
        despesa própria, a linha nasce classificada e o campo do wizard
        é dispensável. Exigir a conta aí seria pedir trabalho para
        sobrescrever o que já estava certo.

        Conservador de propósito: na dúvida devolve False e o wizard
        pede a conta. Pedir uma vez a mais é barato; deixar passar uma
        linha sem conta derruba a gravação com a mensagem críptica que
        esta verificação existe para evitar.
        """
        self.ensure_one()
        Produto = self.env['product.product'].sudo()
        for linha in (nfe.get('itens') or []):
            codigo = (linha.get('codigo') or '').strip()
            if not codigo:
                continue
            produto = Produto.search(
                [('default_code', '=', codigo)], limit=1)
            if produto and (
                    produto.property_account_expense_id
                    or produto.categ_id.property_account_expense_categ_id):
                return True
        return False

    def _gz_nota_sem_ciencia(self):
        """A nota de origem está sem manifestação?

        Só faz sentido quando o wizard foi aberto a partir de uma nota
        recebida (`action_importar_xml`). Arquivo vindo do disco não tem
        origem para consultar — e aí a ausência de duplicatas é
        informação de verdade, não lacuna do XML.
        """
        self.ensure_one()
        # `gz_nfe_recebida_id` é a ligação DIRETA, preenchida por
        # `action_importar_xml`. Deduzir pelo nome do arquivo seria
        # frágil e desnecessário — o campo já existe.
        nota = getattr(self, 'gz_nfe_recebida_id', False)
        return bool(nota) and nota.manifestacao == 'pendente'

    def _alerta_de_diferenca(self, linhas):
        """Distingue arredondamento de divergência real.

        **CENTAVO É ROTINA; REAL É SINTOMA.**

        Nota com muitos itens acumula arredondamento — dois ou três
        centavos são normais e a linha de ajuste resolve. Mas a mesma
        mensagem servia para uma diferença de R$ 340, que não é
        arredondamento: é item que o parser não leu, desconto não
        aplicado, ou XML de outra nota.

        Tratar os dois casos com o mesmo texto ensina o operador a
        ignorar o aviso — e no dia em que ele importa a nota errada, o
        alerta estava lá e não foi lido.

        O teto de 1%, com piso de R$ 1,00 para notas pequenas, é
        arbitrário mas defensável: acima disso nenhum arredondamento de
        item explica. O piso existe porque 1% de R$ 20 seriam vinte
        centavos, apertado demais para uma nota de valor baixo.

        Método próprio para poder ser testado sem montar uma NF-e
        inteira.
        """
        diferenca = linhas.get('diferenca') or 0.0
        if not diferenca:
            return ''
        total = linhas.get('total') or 0.0
        teto = max(1.0, round(abs(total) * 0.01, 2))
        if abs(diferenca) > teto:
            return _(
                'DIVERGÊNCIA DE %(dif)s entre a soma dos itens (%(soma)s) '
                'e o total da nota (%(total)s). Isso é grande demais para '
                'arredondamento — confira se o XML é o certo e se todos '
                'os itens foram lidos. Será absorvida numa linha de '
                'ajuste, e a fatura fechará com o valor da nota.'
            ) % {
                'dif': self._moeda(diferenca),
                'soma': self._moeda(total - diferenca),
                'total': self._moeda(total),
            }
        return _(
            'Diferença de %s absorvida numa linha de ajuste, para o '
            'total fechar com o valor da nota.') % self._moeda(diferenca)

    def _moeda(self, valor):
        return ('%.2f' % (valor or 0)).replace('.', ',')

    def action_importar(self):
        """Aplica a NF-e na fatura."""
        self.ensure_one()
        nfe = self._ler_xml()
        # Revalida: o arquivo pode ter sido trocado entre a análise e a
        # confirmação, e a checagem é barata.
        self._validar_titularidade(nfe)

        # A partir daqui a fatura deixa de ser provisória: se a
        # aplicação falhar, o rollback desfaz também esta marca.
        self.gz_move_provisorio = False
        aplicar = (self.move_id.gz_aplicar_nfse
                   if nfe.get('tipo_documento') == 'NFSe'
                   else self.move_id.gz_aplicar_nfe)
        resultado = aplicar(
            nfe,
            criar_parceiro=self.criar_parceiro,
            conta_id=self.account_id.id or False,
        )
        conf = resultado.get('conferencia') or {}
        if not conf.get('confere'):
            _logger.warning('GZ NFe: divergência de total ao importar: %s', conf)
        # O anexo já publica os arquivos no chatter; esta mensagem registra
        # o resultado da conferência, que é o que interessa numa auditoria.
        anexos = resultado.get('anexo_id') or {}
        # Os valores já vêm por escape(); só faltava marcar o TEMPLATE
        # como seguro. escape() devolve Markup, então Markup.__mod__ não
        # escapa de novo — sem risco de &amp;lt; no chatter.
        self.move_id.message_post(body=Markup(_(
            'XML importado: %(resumo)s<br/>'
            'Total conferido: %(conf)s<br/>'
            'Vencimentos aplicados: %(venc)s<br/>'
            'DANFE: %(danfe)s'
        )) % {
            'resumo': escape(resumo_nfse(nfe)
                             if nfe.get('tipo_documento') == 'NFSe'
                             else resumo_nfe(nfe)),
            'conf': ('confere' if conf.get('confere')
                     else 'DIVERGE em %s' % conf.get('diferenca')),
            'venc': (resultado.get('vencimentos') or {}).get('quantidade', 0),
            'danfe': ('anexada' if anexos.get('pdf')
                      else escape(str(anexos.get('motivo_pdf') or 'não gerada'))),
        })

        # Fecha o ciclo com a caixa de entrada: a nota sai de "A lançar" e
        # passa a apontar para a fatura. Sem isso ela reapareceria na lista
        # de pendentes a cada sincronização, e o operador não teria como
        # saber que já tratou dela.
        if self.gz_nfe_recebida_id:
            self.gz_nfe_recebida_id.sudo().write({
                'move_id': self.move_id.id,
                'estado_lancamento': 'lancada',
            })
            return {
                'type': 'ir.actions.act_window',
                'name': _('Fatura de fornecedor'),
                'res_model': 'account.move',
                'res_id': self.move_id.id,
                'view_mode': 'form',
                'target': 'current',
            }
        return {'type': 'ir.actions.act_window_close'}

    def action_cancelar(self):
        """Fecha a prévia e remove a fatura provisória, se houver.

        Apagar a fatura apaga este assistente junto (`ondelete=cascade`
        no `move_id`) — por isso o dicionário de fechamento é montado
        sem tocar em `self` depois.
        """
        vazias = self._gz_moves_provisorios_vazios()
        if vazias:
            vazias.sudo().unlink()
        return {'type': 'ir.actions.act_window_close'}

    def _gz_moves_provisorios_vazios(self):
        """Faturas criadas só para a prévia e que continuam como nasceram.

        A caixa de entrada cria a fatura ANTES de abrir a prévia (o
        assistente precisa de um alvo). Cancelar deixava um rascunho
        vazio de fornecedor para trás, um por tentativa — ruído na tela
        de pendências e no fechamento do mês.

        Só entra o que continua como nasceu: rascunho, sem linhas, sem
        parceiro. Qualquer coisa que alguém tenha preenchido fica.
        """
        return self.filtered('gz_move_provisorio').mapped('move_id').filtered(
            lambda m: m.state == 'draft' and not m.line_ids
            and not m.partner_id)

    def unlink(self):
        # Cobre o assistente fechado pelo X e o limpo pelo vácuo de
        # transitórios, que também passa por aqui. A ORDEM importa: a
        # fatura é apagada DEPOIS do assistente, porque o cascade do
        # `move_id` apagaria o assistente por baixo deste unlink.
        vazias = self._gz_moves_provisorios_vazios()
        resultado = super().unlink()
        if vazias.exists():
            vazias.sudo().unlink()
        return resultado

    def action_voltar(self):
        self.ensure_one()
        self.etapa = 'upload'
        return self._recarregar()

    def _recarregar(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }
