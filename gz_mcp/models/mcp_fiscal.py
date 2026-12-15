# -*- coding: utf-8 -*-
"""
Ferramentas MCP para entrada de documentos fiscais eletrônicos.

Fluxo em duas etapas, deliberadamente separadas:

``nfe_analisar``
    Lê o XML, concilia contra a base (parceiro, produtos, diário, duplicidade)
    e devolve um **plano de lançamento**. Não grava nada.

``nfe_lancar``
    Executa o plano, criando a fatura em **rascunho**. Nunca lança
    (``action_post``) por conta própria — confirmar continua sendo ato humano.

A separação existe porque o custo de errar um lançamento contábil é alto e a
correção depois de postado exige estorno. Ler é barato, escrever não.
"""
import base64
import logging
import re
from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool
from .danfe import gerar_danfe_ou_none
from .nfe_parser import NFeParseError, parse_nfe, resumo_nfe

_logger = logging.getLogger(__name__)


def _digits(value):
    return re.sub(r'\D', '', value or '')


class AiToolFiscal(models.Model):
    _inherit = 'ai.tool'

    # ==================================================================
    # nfe_analisar
    # ==================================================================
    @gz_mcp_tool('nfe_analisar')
    def _gz_nfe_analisar(self, params):
        """Lê o XML da NF-e e devolve o plano de lançamento, sem gravar."""
        xml = self._gz_extrair_xml(params)
        try:
            nfe = parse_nfe(xml)
        except NFeParseError as exc:
            raise UserError(_('Falha ao ler o XML: %s') % exc) from exc
        nfe['_xml_original'] = xml

        company = self._gz_company()
        papel = self._gz_papel_empresa(nfe, company)
        move_type = self._gz_move_type(nfe, papel, params.get('move_type'))
        contraparte = (nfe['emitente'] if papel == 'destinatario'
                       else nfe['destinatario'])

        Move = self._gz_env('account.move')
        # Recordset vazio com o contexto certo: a camada compartilhada é
        # de account.move, e precisamos dela para montar linhas e comparar
        # cadastro sem gravar nada.
        molde = Move.new({'move_type': move_type, 'company_id': company.id})

        parceiro = self._gz_buscar_parceiro(contraparte)
        diario = self._gz_buscar_diario(move_type, params.get('journal_id'))
        duplicado = self._gz_checar_duplicidade(nfe, move_type)
        linhas = molde._gz_linhas_da_nfe(nfe)
        divergencias = self._gz_divergencias_cadastro(molde, parceiro, contraparte)
        _pdf, motivo_pdf = gerar_danfe_ou_none(xml)

        alertas = []
        incerteza = self._gz_papel_incerto(nfe, company)
        if incerteza:
            alertas.append('ATENÇÃO: %s' % incerteza)
        if duplicado:
            alertas.append(
                'ATENÇÃO: já existe o lançamento id=%s (%s) com esta chave/número. '
                'Lançar de novo criaria duplicidade.'
                % (duplicado['id'], duplicado['name']))
        if not parceiro['encontrado']:
            alertas.append(
                'Parceiro com documento %s não cadastrado. Será criado no '
                'lançamento, salvo se um partner_id for informado.'
                % (contraparte.get('documento') or '?'))
        elif divergencias:
            alertas.append(
                'O cadastro de %s será atualizado com os dados fiscais da '
                'nota: %s.' % (parceiro['nome'],
                               ', '.join(d['campo'] for d in divergencias)))
        if not diario['encontrado']:
            alertas.append(
                'Nenhum diário compatível encontrado automaticamente — '
                'informe journal_id ao lançar.')
        if not nfe['duplicatas']:
            alertas.append(
                'A nota não traz duplicatas (<cobr>). O vencimento seguirá a '
                'condição de pagamento do parceiro.')
        if linhas['diferenca']:
            alertas.append(
                'Diferença de %s entre a soma das linhas e o valor da nota foi '
                'absorvida numa linha de ajuste.' % linhas['diferenca'])
        if nfe['totais'].get('valor_icms_st'):
            alertas.append(
                'Nota com ICMS-ST de %s — incluído como linha de custo. '
                'Confira o tratamento fiscal desejado.'
                % nfe['totais']['valor_icms_st'])
        if motivo_pdf:
            alertas.append('DANFE não poderá ser gerada: %s' % motivo_pdf)

        return {
            'resumo': resumo_nfe(nfe),
            'papel_da_empresa': papel,
            'move_type': move_type,
            'move_type_descricao': self._gz_descricao_move_type(move_type),
            'ja_lancada': duplicado,
            'nfe': nfe,
            'parceiro': parceiro,
            'cadastro_divergente': divergencias,
            'diario': diario,
            'linhas_previstas': linhas['linhas'],
            'total_linhas': linhas['total'],
            'total_nota': nfe['totais'].get('valor_nota'),
            'vencimentos_previstos': self._gz_montar_vencimentos(nfe),
            'danfe': 'será gerada e anexada' if not motivo_pdf else motivo_pdf,
            'alertas': alertas,
            'proximo_passo': (
                'Revise o plano acima. Para efetivar, chame nfe_lancar com o '
                'mesmo XML (e journal_id/partner_id se quiser sobrepor). '
                'A fatura é criada em rascunho.'),
        }

    def _gz_divergencias_cadastro(self, molde, parceiro, contraparte):
        """Compara o cadastro atual com os dados fiscais, sem gravar."""
        if not parceiro.get('encontrado'):
            return []
        partner = self._gz_env('res.partner').browse(parceiro['id'])
        novos = molde._gz_vals_parceiro(contraparte)
        rotulos = {'name': 'Nome', 'street': 'Endereço', 'street2': 'Complemento',
                   'city': 'Cidade', 'zip': 'CEP', 'phone': 'Telefone',
                   'email': 'E-mail'}
        divergencias = []
        for campo, rotulo in rotulos.items():
            novo = novos.get(campo)
            if not novo:
                continue
            atual = partner[campo] or ''
            if (atual or '').strip() != str(novo).strip():
                divergencias.append({'campo': rotulo, 'atual': atual or '—',
                                     'da_nota': novo})
        return divergencias

    # ==================================================================
    # nfe_lancar
    # ==================================================================
    @gz_mcp_tool('nfe_lancar')
    def _gz_nfe_lancar(self, params):
        """Cria a fatura em rascunho a partir do XML da NF-e.

        Delega o preenchimento a ``account.move.gz_aplicar_nfe`` — o mesmo
        código do botão Importar XML. Aqui fica apenas o que é específico
        do MCP: decidir o tipo de fatura e o diário, já que não há uma
        fatura aberta na tela para herdar isso.
        """
        xml = self._gz_extrair_xml(params)
        try:
            nfe = parse_nfe(xml)
        except NFeParseError as exc:
            raise UserError(_('Falha ao ler o XML: %s') % exc) from exc
        nfe['_xml_original'] = xml

        Move = self._gz_env('account.move', 'create')
        company = self._gz_company()
        papel = self._gz_papel_empresa(nfe, company)
        move_type = self._gz_move_type(nfe, papel, params.get('move_type'))

        duplicado = self._gz_checar_duplicidade(nfe, move_type)
        if duplicado and not params.get('forcar'):
            raise UserError(_(
                'Esta nota já foi lançada: id=%(id)s (%(name)s). '
                'Se realmente quiser lançar de novo, repita com forcar=true.'
            ) % duplicado)

        journal = self._gz_resolver_diario(move_type, params.get('journal_id'))
        move = Move.create({'move_type': move_type, 'journal_id': journal.id})

        resultado = move.gz_aplicar_nfe(
            nfe,
            criar_parceiro=not params.get('partner_id'),
            conta_id=params.get('account_id') or False,
            partner_id=params.get('partner_id') or False,
            analytic_distribution=params.get('analytic_distribution') or False,
        )
        resultado.update({
            'diario': {'id': journal.id, 'nome': journal.name},
            'move_type_descricao': self._gz_descricao_move_type(move_type),
            'valor_total_odoo': float(move.amount_total),
            'valor_total_nfe': nfe['totais'].get('valor_nota'),
            'aviso': ('A fatura foi criada em RASCUNHO e não foi lançada. '
                      'Revise no Odoo e confirme, ou use move_lancar.'),
        })

        # Sinais de anomalia no topo do retorno, para chegarem ao usuário
        # antes de ele confirmar o lançamento com move_lancar.
        resultado['conferencia_de_risco'] = self._gz_bloco_de_alertas(
            self._gz_sinais_de_anomalia(
                move.partner_id,
                move.amount_total,
                data=move.invoice_date,
                move_type=move_type,
                ignorar_move=move,
            )
        )
        return resultado

    # ==================================================================
    # nfe_importar_em
    # ==================================================================
    @gz_mcp_tool('nfe_importar_em')
    def _gz_nfe_importar_em(self, params):
        """Importa o XML numa fatura já existente, em rascunho.

        Equivale ao botão Importar XML da interface: o tipo de fatura vem
        do documento aberto, não é inferido do XML.
        """
        move_id = params.get('move_id')
        if not move_id:
            raise UserError(_('Informe move_id (a fatura a preencher).'))
        move = self._gz_env('account.move', 'update').browse(move_id)
        if not move.exists():
            raise UserError(_('Fatura %s não encontrada.') % move_id)

        xml = self._gz_extrair_xml(params)
        try:
            nfe = parse_nfe(xml)
        except NFeParseError as exc:
            raise UserError(_('Falha ao ler o XML: %s') % exc) from exc
        nfe['_xml_original'] = xml

        resultado = move.gz_aplicar_nfe(
            nfe,
            criar_parceiro=not params.get('partner_id'),
            conta_id=params.get('account_id') or False,
            partner_id=params.get('partner_id') or False,
            analytic_distribution=params.get('analytic_distribution') or False,
        )
        resultado['conferencia_de_risco'] = self._gz_bloco_de_alertas(
            self._gz_sinais_de_anomalia(
                move.partner_id, move.amount_total,
                data=move.invoice_date, move_type=move.move_type,
                ignorar_move=move,
            )
        )
        return resultado

    # ==================================================================
    # Leitura do XML e identificação
    #
    # O que sobrou aqui é específico do MCP: sem uma fatura aberta na
    # tela, é preciso inferir do próprio XML o tipo de documento e o
    # diário. O preenchimento em si mora em account_move_nfe.py,
    # compartilhado com o botão da interface.
    # ==================================================================

    def _gz_extrair_xml(self, params):
        """Obtém o conteúdo do XML a partir de texto, base64 ou anexo."""
        if params.get('xml'):
            return params['xml']
        if params.get('xml_base64'):
            try:
                return base64.b64decode(params['xml_base64']).decode(
                    'utf-8', errors='replace'
                )
            except Exception as exc:
                raise UserError(_('xml_base64 inválido: %s') % exc) from exc
        if params.get('attachment_id'):
            anexo = self._gz_env('ir.attachment').browse(params['attachment_id'])
            if not anexo.exists():
                raise UserError(_('Anexo %s não encontrado.') % params['attachment_id'])
            return base64.b64decode(anexo.datas).decode('utf-8', errors='replace')
        raise UserError(_(
            'Informe o XML em um destes parâmetros: xml, xml_base64 ou attachment_id.'
        ))

    def _gz_papel_empresa(self, nfe, company):
        """Determina se a empresa é emitente ou destinatária da nota.

        Quando nenhum dos documentos casa com o CNPJ da empresa, assume
        *destinatário*: o volume dominante de XML que chega às mãos de quem
        lança é de notas recebidas. Cair no ``tpNF`` seria pior, porque ele
        descreve a operação da perspectiva de **quem emitiu** — uma venda para
        o emitente é uma compra para nós, e a inferência sairia invertida.
        O caso é sinalizado em ``_gz_papel_incerto`` para virar alerta.
        """
        cnpj_empresa = _digits(company.vat)
        emit = nfe['emitente'].get('documento', '')
        dest = nfe['destinatario'].get('documento', '')
        if cnpj_empresa and cnpj_empresa == emit:
            return 'emitente'
        if cnpj_empresa and cnpj_empresa == dest:
            return 'destinatario'
        return 'destinatario'

    def _gz_papel_incerto(self, nfe, company):
        """True quando o papel foi inferido sem casar o CNPJ da empresa."""
        cnpj_empresa = _digits(company.vat)
        if not cnpj_empresa:
            return 'A empresa não tem CNPJ configurado (campo vat).'
        documentos = (
            nfe['emitente'].get('documento', ''),
            nfe['destinatario'].get('documento', ''),
        )
        if cnpj_empresa not in documentos:
            return (
                'O CNPJ da empresa (%s) não consta nem como emitente (%s) nem '
                'como destinatário (%s). O papel foi assumido como '
                'DESTINATÁRIO — confirme, e use move_type para sobrepor se '
                'estiver errado.' % (cnpj_empresa, documentos[0], documentos[1])
            )
        return False

    def _gz_move_type(self, nfe, papel, override=None):
        """Mapeia papel + finalidade da NF-e para o move_type do Odoo."""
        if override:
            validos = ('in_invoice', 'out_invoice', 'in_refund', 'out_refund')
            if override not in validos:
                raise UserError(_('move_type inválido: %s. Use um de: %s')
                                % (override, ', '.join(validos)))
            return override
        # finNFe = 4 → devolução de mercadoria
        devolucao = nfe.get('finalidade') == '4'
        if papel == 'destinatario':
            return 'in_refund' if devolucao else 'in_invoice'
        return 'out_refund' if devolucao else 'out_invoice'

    def _gz_descricao_move_type(self, move_type):
        return {
            'in_invoice': 'Fatura de fornecedor (conta a pagar)',
            'in_refund': 'Nota de crédito de fornecedor (devolução de compra)',
            'out_invoice': 'Fatura de cliente (conta a receber)',
            'out_refund': 'Nota de crédito de cliente (devolução de venda)',
        }.get(move_type, move_type)

    def _gz_buscar_parceiro(self, contraparte):
        """Procura o parceiro pelo CNPJ/CPF, devolvendo diagnóstico."""
        documento = contraparte.get('documento') or ''
        if not documento:
            return {'encontrado': False, 'motivo': 'XML sem CNPJ/CPF da contraparte'}
        Partner = self._gz_env('res.partner')
        # O campo vat pode estar formatado (12.345.678/0001-99) ou não.
        candidatos = Partner.search([('vat', '!=', False)], limit=5000)
        for partner in candidatos:
            if _digits(partner.vat) == documento:
                return {
                    'encontrado': True,
                    'id': partner.id,
                    'nome': partner.display_name,
                    'documento': partner.vat,
                }
        return {
            'encontrado': False,
            'documento_procurado': documento,
            'nome_no_xml': contraparte.get('nome'),
            'motivo': 'Nenhum parceiro com este documento',
        }

    def _gz_buscar_diario(self, move_type, journal_id=None):
        """Localiza o diário adequado, devolvendo diagnóstico."""
        Journal = self._gz_env('account.journal')
        if journal_id:
            journal = Journal.browse(journal_id)
            if journal.exists():
                return {'encontrado': True, 'id': journal.id, 'nome': journal.name}
            return {'encontrado': False, 'motivo': 'journal_id inexistente'}
        tipo = 'purchase' if move_type in ('in_invoice', 'in_refund') else 'sale'
        journal = Journal.search([
            ('type', '=', tipo),
            ('company_id', '=', self._gz_company().id),
        ], limit=1)
        if journal:
            return {'encontrado': True, 'id': journal.id, 'nome': journal.name,
                    'tipo': tipo}
        return {'encontrado': False, 'motivo': 'Sem diário do tipo %s' % tipo}

    def _gz_resolver_diario(self, move_type, journal_id=None):
        achado = self._gz_buscar_diario(move_type, journal_id)
        if not achado.get('encontrado'):
            raise UserError(_(
                'Não foi possível determinar o diário: %s. '
                'Informe journal_id explicitamente.'
            ) % achado.get('motivo'))
        return self._gz_env('account.journal').browse(achado['id'])

    def _gz_checar_duplicidade(self, nfe, move_type):
        """Delega à implementação única em ``account.move.gz_nfe_ja_lancada``.

        Existia aqui uma segunda cópia da mesma lógica. Duas implementações
        da mesma pergunta divergem com o tempo — esta não excluía ``self.id``
        da busca, a outra sim — e a correção feita numa não chegava na
        outra. É o mesmo motivo que levou ``gz_aplicar_nfe`` a virar caminho
        único.

        Mantido como método para preservar o ponto de chamada e a mensagem
        de erro específica do MCP, que cita ``forcar=true``.
        """
        Move = self._gz_env('account.move')
        return Move.with_context(active_test=False).new(
            {'move_type': move_type}
        ).gz_nfe_ja_lancada(nfe)

    def _gz_montar_vencimentos(self, nfe):
        """Prevê os vencimentos a partir das duplicatas."""
        duplicatas = nfe.get('duplicatas') or []
        if not duplicatas:
            return []
        return [{
            'parcela': dup['numero'],
            'vencimento': dup['vencimento'],
            'valor': dup['valor'],
        } for dup in duplicatas]


    @gz_mcp_tool('move_lancar')
    def _gz_move_lancar(self, params):
        """Lança (posta) um ou mais lançamentos em rascunho."""
        ids = params.get('move_ids') or ([params['move_id']] if params.get('move_id') else [])
        if not ids:
            raise UserError(_('Informe move_id ou move_ids.'))
        Move = self._gz_env('account.move', 'update')
        moves = Move.browse(ids).exists()
        if not moves:
            raise UserError(_('Nenhum lançamento encontrado para os ids informados.'))
        nao_rascunho = moves.filtered(lambda m: m.state != 'draft')
        if nao_rascunho:
            raise UserError(_('Estes lançamentos não estão em rascunho: %s')
                            % ', '.join(
                                m.name or str(m.id) for m in nao_rascunho))
        # Alçada sobre o total do lote: postar dez lançamentos de R$ 50 mil
        # não pode escapar do limite por serem individualmente pequenos.
        self._gz_verificar_alcada(
            sum(abs(float(m.amount_total)) for m in moves),
            _('Lançamento de %s documento(s)') % len(moves),
            documento=moves[0],
            detalhes={
                # Fatura em rascunho tem name=False até ser postada, e
                # ', '.join() com False levanta TypeError — derrubando a
                # verificação de alçada com erro de Python em vez da
                # mensagem de recusa. Descoberto ao rodar a suíte.
                _('Documentos'): ', '.join(
                    m.name or _('(rascunho %s)') % m.id for m in moves
                )[:200],
                _('Total'): '%.2f' % sum(
                    abs(float(m.amount_total)) for m in moves),
            },
        )

        moves.action_post()
        return {
            'sucesso': True,
            'lancados': [{
                'id': m.id, 'numero': m.name, 'estado': m.state,
                'valor': float(m.amount_total),
            } for m in moves],
        }

    @gz_mcp_tool('move_estornar')
    def _gz_move_estornar(self, params):
        """Cria o estorno de um lançamento já postado.

        Lançamento postado é imutável no Odoo — a correção é sempre por
        estorno, nunca por edição. Esta ferramenta expõe justamente isso.
        """
        move_id = params.get('move_id')
        if not move_id:
            raise UserError(_('Informe move_id.'))
        Move = self._gz_env('account.move', 'create')
        move = Move.browse(move_id)
        if not move.exists():
            raise UserError(_('Lançamento %s não encontrado.') % move_id)
        if move.state != 'posted':
            raise UserError(_('Só é possível estornar lançamentos postados.'))

        wizard = self.env['account.move.reversal'].with_user(
            self._effective_uid()
        ).with_context(active_model='account.move', active_ids=move.ids).create({
            'reason': params.get('motivo') or 'Estorno via MCP',
            'journal_id': move.journal_id.id,
            'date': params.get('data') or fields.Date.context_today(self),
        })
        resultado = wizard.reverse_moves()
        estorno_id = resultado.get('res_id') if isinstance(resultado, dict) else False
        return {
            'sucesso': True,
            'move_original': move.id,
            'move_estorno': estorno_id,
            'observacao': 'O estorno foi criado. Confira e lance se aplicável.',
        }

    # ==================================================================
    # NF-e recebidas (Focus NFe)
    # ==================================================================
    @gz_mcp_tool('nfe_recebidas_sincronizar')
    def _gz_nfe_recebidas_sincronizar(self, params):
        """Busca na Focus as NF-e emitidas contra o CNPJ da empresa."""
        Recebida = self._gz_env('gz.nfe.recebida', 'create')
        company = self._gz_company()
        resultado = Recebida.sincronizar(company=company,
                                         paginas=params.get('paginas') or 5)
        return dict(resultado, empresa=company.name,
                    observacao=('Sem manifestação, a Receita fornece apenas o '
                                'resumo da nota — sem itens e sem duplicatas. '
                                'Use nfe_recebida_manifestar com tipo=ciencia '
                                'antes de lançar.'))

    @gz_mcp_tool('nfe_recebidas_diagnosticar')
    def _gz_nfe_recebidas_diagnosticar(self, params):
        """Compara o cursor gravado com a maior versão já importada."""
        Recebida = self._gz_env('gz.nfe.recebida')
        return Recebida.gz_diagnosticar_cursor(company=self._gz_company())

    @gz_mcp_tool('nfe_recebidas_recuperar')
    def _gz_nfe_recebidas_recuperar(self, params):
        """Zera o cursor e percorre a coleção da Focus desde o início."""
        Recebida = self._gz_env('gz.nfe.recebida', 'create')
        company = self._gz_company()
        tipos = params.get('tipos')
        if isinstance(tipos, str):
            tipos = [tipos]
        resultado = Recebida.gz_recuperar_historico(
            company=company,
            paginas=params.get('paginas') or 50,
            tipos=tipos)
        return dict(resultado, empresa=company.name)

    @gz_mcp_tool('nfe_recebidas_listar')
    def _gz_nfe_recebidas_listar(self, params):
        """Lista as NF-e recebidas já sincronizadas."""
        Recebida = self._gz_env('gz.nfe.recebida')
        # company_id explícito. A ir.rule criada na auditoria de 08/08 já
        # cobre, mas esta ferramenta rodou meses sem ela — e é o tipo de
        # proteção que não custa nada duplicar.
        dominio = [('company_id', '=', self._gz_company().id)]
        if params.get('somente_a_lancar'):
            dominio.append(('estado_lancamento', '=', 'pendente'))
        if params.get('somente_sem_ciencia'):
            # Só mercadoria: NFS-e não tem manifestação, e incluí-la aqui
            # devolveria notas de serviço numa lista de "falta dar
            # ciência" — trabalho que não existe.
            dominio += [('manifestacao', '=', 'pendente'),
                        ('tipo_documento', '=', 'nfe')]
        if params.get('tipo'):
            # 'nfe' para produtos, 'nfse' para serviços.
            dominio.append(('tipo_documento', '=', params['tipo']))
        if params.get('emitente'):
            dominio.append(('emitente_nome', 'ilike', params['emitente']))
        registros = Recebida.search(dominio,
                                    limit=int(params.get('limit') or 50),
                                    order='data_emissao desc')
        return {
            **self._gz_bloco_empresas(),
            'quantidade': len(registros),
            'notas': [{
                'id': r.id,
                'chave': r.chave,
                'numero': r.numero,
                'emissao': str(r.data_emissao or ''),
                'emitente': r.emitente_nome,
                'emitente_cnpj': r.emitente_cnpj,
                'parceiro_cadastrado': bool(r.partner_id),
                'valor': float(r.valor_total),
                'manifestacao': r.manifestacao,
                'lancamento': r.estado_lancamento,
                'move_id': r.move_id.id or False,
            } for r in registros],
        }

    @gz_mcp_tool('nfe_recebida_manifestar')
    def _gz_nfe_recebida_manifestar(self, params):
        """Registra manifestação do destinatário na Receita.

        Não é marcação interna: é declaração com efeito jurídico. A ciência
        é inócua e libera o XML completo; as demais afirmam algo sobre a
        operação perante a Receita.
        """
        if not params.get('id'):
            raise UserError(_('Informe o id da nota recebida.'))
        tipo = params.get('tipo') or 'ciencia'
        Recebida = self._gz_env('gz.nfe.recebida', 'update')
        nota = Recebida.browse(params['id'])
        if not nota.exists():
            raise UserError(_('Nota recebida %s não encontrada.') % params['id'])
        nota.manifestar(tipo, params.get('justificativa'))
        return {'sucesso': True, 'id': nota.id, 'chave': nota.chave,
                'manifestacao': nota.manifestacao}

    @gz_mcp_tool('nfe_recebida_lancar')
    def _gz_nfe_recebida_lancar(self, params):
        """Baixa o XML completo e cria a fatura em rascunho."""
        if not params.get('id'):
            raise UserError(_('Informe o id da nota recebida.'))
        Recebida = self._gz_env('gz.nfe.recebida', 'update')
        nota = Recebida.browse(params['id'])
        if not nota.exists():
            raise UserError(_('Nota recebida %s não encontrada.') % params['id'])
        nota.action_lancar()
        return {
            'sucesso': True,
            'nota_id': nota.id,
            'move_id': nota.move_id.id,
            'numero': nota.move_id.name,
            'valor': float(nota.move_id.amount_total),
            'aviso': 'Fatura criada em RASCUNHO. Use move_lancar para postar.',
        }
