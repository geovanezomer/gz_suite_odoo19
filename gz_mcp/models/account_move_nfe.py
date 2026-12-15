# -*- coding: utf-8 -*-
"""
Aplicação de uma NF-e sobre um ``account.move`` existente.

Este arquivo concentra a lógica que hoje vive dentro das ferramentas MCP
(``mcp_fiscal.py``) para que ela sirva também ao wizard de importação
manual e, mais adiante, à sincronização com a Focus NFe.

A regra que orienta o desenho: o parser devolve um dicionário neutro; esta
camada traduz esse dicionário para campos do Odoo. Nenhuma das duas conhece
a origem do XML — upload, API ou anexo dá no mesmo.
"""
import base64
import logging
import re

from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare
from odoo.fields import Command

from .danfe import gerar_danfe_ou_none
from .danfse import gerar_danfse_ou_none

_logger = logging.getLogger(__name__)


def digitos(valor):
    return re.sub(r'\D', '', valor or '')


class AccountMoveNFe(models.Model):
    """Preenchimento de fatura a partir de NF-e."""

    _inherit = 'account.move'

    # ==================================================================
    # Ponto de entrada
    # ==================================================================
    # Acima disto, a linha de fechamento deixa de ser arredondamento e vira
    # diferença material que merece aviso explícito. Um real cobre o
    # arredondamento legítimo de qualquer nota com folga.
    _GZ_LIMIAR_AJUSTE = 1.00

    def gz_aplicar_nfe(self, nfe, criar_parceiro=True, conta_id=False,
                       partner_id=False, analytic_distribution=False,
                       validar=True, forcar=False):
        """Preenche ESTA fatura com os dados de uma NF-e já parseada.

        Ponto único de aplicação: usado pelo botão Importar XML, pelas
        ferramentas MCP e, futuramente, pela sincronização com a Focus.
        Manter três implementações separadas faria com que uma correção
        numa não chegasse nas outras — foi o que aconteceu antes desta
        unificação.

        Args:
            nfe: dicionário devolvido por ``nfe_parser.parse_nfe``.
            criar_parceiro: cria o parceiro se o CNPJ não estiver cadastrado.
            conta_id: força a conta contábil das linhas.
            partner_id: força o parceiro, ignorando a busca por CNPJ.
            analytic_distribution: distribuição analítica aplicada às linhas.
            validar: confere titularidade e duplicidade antes de gravar. Só
                desligue se a validação já tiver sido feita pelo chamador.
            forcar: permite lançar mesmo com nota já lançada. Existe para o
                caso legítimo (refazer um lançamento cancelado fora do
                sistema), e exige ato deliberado.

        Returns:
            dict com o resumo do que foi preenchido.

        A fatura precisa estar em rascunho. O ``move_type`` já existente é
        respeitado — quem abriu a fatura já escolheu entrada ou saída, e
        sobrepor essa escolha seria surpreendente.
        """
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_(
                'Só é possível importar XML em fatura provisória. '
                'A fatura %s está em %s.'
            ) % (self.name or self.id, self.state))

        avisos = self.gz_validar_titularidade(nfe) if validar else []

        # Duplicidade verificada AQUI, e não em cada chamador.
        #
        # Antes existiam duas implementações da mesma pergunta — uma no
        # wizard, outra nas ferramentas MCP — e dois caminhos de escrita
        # (nfe_importar_em e gz.nfe.recebida.action_lancar) não chamavam
        # nenhuma das duas. O resultado é conta a pagar em duplicidade, que
        # vira pagamento duplicado. Com chamador humano é raro; com um
        # assistente que pode repetir a chamada após timeout, não é.
        #
        # Trazendo para dentro, todo caminho herda a proteção sem depender
        # de o chamador lembrar dela.
        if validar and not forcar:
            duplicado = self.gz_nfe_ja_lancada(nfe)
            if duplicado:
                raise UserError(_(
                    'Esta nota já foi lançada.\n\n'
                    'Documento: %(name)s (id %(id)s), situação %(estado)s, '
                    'valor %(valor).2f\n\n'
                    'Se o lançamento anterior foi descartado fora do sistema '
                    'e você realmente quer lançar de novo, repita a operação '
                    'com forcar=true.'
                ) % duplicado)

        contraparte = self._gz_contraparte(nfe)
        if partner_id:
            partner = self.env['res.partner'].browse(partner_id)
            if not partner.exists():
                raise UserError(_('Parceiro %s não encontrado.') % partner_id)
            contraparte['_existente'] = [partner.id]
        else:
            partner = self._gz_resolver_parceiro(contraparte, criar_parceiro)
        linhas = self._gz_linhas_da_nfe(nfe)

        vals = {
            'partner_id': partner.id,
            'invoice_date': nfe.get('data_emissao') or fields.Date.context_today(self),
            'ref': self._gz_referencia(nfe),
            'narration': self._gz_narracao(nfe),
            'invoice_line_ids': [Command.clear()] + [
                Command.create(self._gz_vals_linha(l, conta_id,
                                                   analytic_distribution))
                for l in linhas['linhas']
            ],
        }
        if self.move_type in ('in_invoice', 'in_refund'):
            vals.update(self._gz_numero_documento(nfe))
            vals['payment_reference'] = self._gz_referencia(nfe)

        self.write(vals)

        vencimentos = self._gz_aplicar_duplicatas(nfe.get('duplicatas') or [])
        anexo = self._gz_anexar_xml(nfe)
        conferencia = self._gz_conferir_total(nfe)

        # Falha ao montar as parcelas não pode sair sob sucesso: True.
        #
        # A degradação para parcela única é deliberada e melhor que perder
        # o vencimento — mas muda a carteira: uma nota de três parcelas de
        # R$ 10.000 vira um título de R$ 30.000 vencendo em 30 dias. O
        # rascunho protege, e um operador conferindo valor total e data
        # inicial não vê diferença nenhuma. Precisa estar no topo.
        if (nfe.get('duplicatas')
                and not vencimentos.get('aplicado')
                and len(nfe['duplicatas']) > 1):
            avisos.append(_(
                'ATENÇÃO: as %(n)s parcelas do XML não puderam ser aplicadas '
                '(%(motivo)s). A fatura ficou com vencimento único em '
                '%(data)s. Confira o cronograma antes de lançar.'
            ) % {'n': len(nfe['duplicatas']),
                 'motivo': vencimentos.get('motivo') or 'motivo não informado',
                 'data': nfe['duplicatas'][0].get('vencimento') or '—'})

        # ── N2: diferença material rotulada como arredondamento ────────
        #
        # _gz_linhas_da_nfe fecha o total com o vNF acrescentando uma linha
        # de ajuste — decisão correta, porque é o vNF que vira título. Mas o
        # rótulo diz "arredondamento", que descreve centavos, e a mesma
        # linha absorve diferença de qualquer tamanho: imposto não mapeado,
        # item ausente no XML, erro de parsing.
        #
        # O operador vê o total certo e uma linha cujo nome sugere centavos.
        conf_venc = (vencimentos.get('conferencia') or {})
        if conf_venc and not conf_venc.get('bate_com_xml', True):
            avisos.append(_(
                'As parcelas gravadas somam %(gravado).2f, e as duplicatas '
                'do XML somam %(xml).2f (diferença de %(dif).2f). As '
                'parcelas seguem o total da fatura, que é o valor que vira '
                'título — mas confira se o XML está completo.'
            ) % {'gravado': conf_venc['soma_gravada'],
                 'xml': conf_venc['soma_duplicatas_xml'],
                 'dif': conf_venc['diferenca_para_o_xml']})

        diferenca = abs(linhas.get('diferenca') or 0.0)
        if diferenca >= self._GZ_LIMIAR_AJUSTE:
            avisos.append(_(
                'ATENÇÃO: a soma dos itens não fecha com o total da nota. '
                'Diferença de %(dif).2f lançada como linha de ajuste — '
                'valor grande demais para ser arredondamento. Verifique se '
                'há imposto ou despesa acessória não mapeada no XML.'
            ) % {'dif': linhas['diferenca']})

        return {
            # 'sucesso' continua True: a fatura foi de fato criada, em
            # rascunho, com os dados do XML. Diferente de titulo_baixar, o
            # estado aqui é consistente — não há operação pela metade a
            # reverter.
            #
            # O que mudou é onde os problemas aparecem. Antes,
            # conferencia.confere e vencimentos.aplicado ficavam aninhados
            # sob um 'sucesso: True' de topo, e um assistente resumia tudo
            # como "importado com sucesso". Agora eles sobem para 'avisos',
            # e 'requer_conferencia' diz em uma palavra que a fatura não
            # deve ser lançada sem olhar.
            'sucesso': True,
            'requer_conferencia': bool(avisos),
            'move_id': self.id,
            'numero': self.name,
            'estado': self.state,
            'move_type': self.move_type,
            'avisos': avisos,
            'parceiro': {'id': partner.id, 'nome': partner.display_name,
                         'criado': partner.id not in contraparte.get('_existente', []),
                         'cadastro_atualizado': contraparte.get('_mudancas') or []},
            'linhas': len(linhas['linhas']),
            'conferencia': conferencia,
            'vencimentos': vencimentos,
            'anexo_id': anexo,
        }

    def gz_aplicar_nfse(self, nfse, criar_parceiro=True, conta_id=False,
                        partner_id=False, analytic_distribution=False,
                        validar=True, forcar=False):
        """Preenche esta fatura com os dados de uma NFS-e nacional.

        Reaproveita toda a camada da NF-e: parceiro, linhas, conferência,
        anexo. A diferença está em dois pontos:

        * **Não há duplicatas.** A NFS-e não traz cronograma de vencimento
          no XML — o prazo vem do contrato ou do boleto. O vencimento vai
          para a data de emissão (à vista), e não para a data de hoje:
          importar uma nota de três semanas atrás e ela nascer em dia
          mascararia atraso real.
        * **Não há DANFE.** A representação da NFS-e é a DANFSE, gerada
          por outro caminho; aqui só o XML é anexado.
        """
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_(
                'Só é possível importar XML em fatura provisória. '
                'A fatura %s está em %s.'
            ) % (self.name or self.id, self.state))

        avisos = self.gz_validar_titularidade(nfse) if validar else []

        # Mesma proteção da NF-e — ver comentário em gz_aplicar_nfe.
        if validar and not forcar:
            duplicado = self.gz_nfe_ja_lancada(nfse)
            if duplicado:
                raise UserError(_(
                    'Esta nota já foi lançada.\n\n'
                    'Documento: %(name)s (id %(id)s), situação %(estado)s, '
                    'valor %(valor).2f\n\n'
                    'Para lançar mesmo assim, repita com forcar=true.'
                ) % duplicado)

        contraparte = self._gz_contraparte(nfse)
        if partner_id:
            partner = self.env['res.partner'].browse(partner_id)
            if not partner.exists():
                raise UserError(_('Parceiro %s não encontrado.') % partner_id)
            contraparte['_existente'] = [partner.id]
        else:
            partner = self._gz_resolver_parceiro(contraparte, criar_parceiro)

        emissao = nfse.get('data_emissao') or fields.Date.context_today(self)
        linhas = self._gz_linhas_da_nfse(nfse)

        vals = {
            'partner_id': partner.id,
            'invoice_date': emissao,
            # À vista: sem cronograma no documento, o vencimento é a
            # própria emissão. Editável depois, se o contrato disser outra
            # coisa.
            'invoice_date_due': emissao,
            'invoice_payment_term_id': False,
            'ref': self._gz_referencia_nfse(nfse),
            'narration': self._gz_narracao_nfse(nfse),
            'invoice_line_ids': [Command.clear()] + [
                Command.create(self._gz_vals_linha(l, conta_id,
                                                   analytic_distribution))
                for l in linhas['linhas']
            ],
        }
        if self.move_type in ('in_invoice', 'in_refund'):
            vals['payment_reference'] = self._gz_referencia_nfse(nfse)

        self.write(vals)

        anexo = self._gz_anexar_xml_nfse(nfse)
        conferencia = self._gz_conferir_total(nfse)

        return {
            'sucesso': True,
            'tipo': 'NFS-e',
            'move_id': self.id,
            'numero': self.name,
            'estado': self.state,
            'move_type': self.move_type,
            'avisos': avisos,
            'parceiro': {'id': partner.id, 'nome': partner.display_name,
                         'criado': partner.id not in contraparte.get('_existente', []),
                         'cadastro_atualizado': contraparte.get('_mudancas') or []},
            'linhas': len(linhas['linhas']),
            'conferencia': conferencia,
            'vencimentos': {'aplicado': True, 'quantidade': 1,
                            'motivo': 'NFS-e não traz cronograma; lançada à '
                                      'vista na data de emissão'},
            'anexo_id': anexo,
        }

    def _gz_linhas_da_nfse(self, nfse):
        """Converte o serviço em linha de fatura.

        A NFS-e tem um serviço só, sem quantidade nem unidade. O ISS
        destacado NÃO vira linha: quando não é retido, já está embutido no
        valor; quando é, o líquido já vem descontado da fonte.
        """
        totais = nfse.get('totais') or {}
        linhas = []
        for item in nfse.get('itens') or []:
            linhas.append({
                'descricao': item.get('descricao') or 'Serviço prestado',
                'quantidade': item.get('quantidade') or 1.0,
                'preco_unitario': item.get('valor_liquido') or 0.0,
                'subtotal': item.get('valor_liquido') or 0.0,
            })
        soma = round(sum(l['subtotal'] for l in linhas), 2)
        valor_nota = round(totais.get('valor_nota') or soma, 2)
        diferenca = round(valor_nota - soma, 2)
        if diferenca:
            linhas.append({'descricao': 'Ajuste de arredondamento',
                           'quantidade': 1.0, 'preco_unitario': diferenca,
                           'subtotal': diferenca})
        return {'linhas': linhas, 'total': round(soma + diferenca, 2),
                'diferenca': diferenca}

    def _gz_referencia_nfse(self, nfse):
        return 'NFS-e %s' % (nfse.get('numero') or '?')

    def _gz_narracao_nfse(self, nfse):
        totais = nfse.get('totais') or {}
        partes = ['Chave: %s' % (nfse.get('chave') or '—'),
                  'Serviço: %s' % (nfse.get('natureza_operacao') or '—')]
        if nfse.get('municipio_prestacao'):
            partes.append('Local: %s' % nfse['municipio_prestacao'])
        if totais.get('valor_iss'):
            partes.append('ISS %s%% = R$ %s%s' % (
                totais.get('aliquota_iss') or 0,
                totais['valor_iss'],
                ' (retido)' if totais.get('iss_retido') else ''))
        if nfse.get('informacoes_adicionais'):
            partes.append(nfse['informacoes_adicionais'])
        return ' | '.join(partes)

    def _gz_anexar_xml_nfse(self, nfse):
        """Anexa o XML e a DANFSE da NFS-e tomada.

        O prestador manda o XML, mas nem sempre o PDF. Reconstruir o
        espelho visual permite conferir a nota contra o boleto sem
        depender do que veio no e-mail.

        O nome do arquivo marca que é gerada: o documento oficial é o do
        prestador, este é representação a partir do XML.
        """
        xml = nfse.get('_xml_original')
        if not xml:
            return {'xml': False, 'pdf': False,
                    'motivo_pdf': 'XML não disponível'}

        base_nome = 'NFSe-%s' % (nfse.get('numero') or 's-n')
        Anexo = self.env['ir.attachment']
        resultado = {'xml': False, 'pdf': False, 'motivo_pdf': None}

        try:
            anexo_xml = Anexo.create({
                'name': '%s.xml' % base_nome,
                'datas': base64.b64encode(xml.encode('utf-8')),
                'res_model': 'account.move',
                'res_id': self.id,
                'mimetype': 'application/xml',
            })
            resultado['xml'] = anexo_xml.id
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ NFSe: falha ao anexar XML: %s', exc)

        pdf, motivo = gerar_danfse_ou_none(xml)
        if pdf:
            try:
                anexo_pdf = Anexo.create({
                    'name': '%s-DANFSE_gerada.pdf' % base_nome,
                    'datas': base64.b64encode(pdf),
                    'res_model': 'account.move',
                    'res_id': self.id,
                    'mimetype': 'application/pdf',
                })
                resultado['pdf'] = anexo_pdf.id
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NFSe: falha ao anexar DANFSE: %s', exc)
                resultado['motivo_pdf'] = str(exc)
        else:
            resultado['motivo_pdf'] = motivo

        ids = [i for i in (resultado['xml'], resultado['pdf']) if i]
        if ids:
            try:
                self.message_post(body=_('NFS-e importada.'),
                                  attachment_ids=ids)
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NFSe: falha ao publicar no chatter: %s', exc)
        return resultado

    # ==================================================================
    # Validação de titularidade
    # ==================================================================
    def gz_validar_titularidade(self, nfe):
        """Confere se a nota pertence a esta empresa e a este tipo de fatura.

        Três situações distintas, e todas bloqueiam:

        * A empresa não aparece na nota — documento de terceiro.
        * A empresa está no lado errado — nota emitida por ela sendo
          importada como conta a pagar, ou o inverso. Sem esta checagem o
          código inverteria a contraparte silenciosamente e criaria um
          lançamento com o parceiro trocado.
        * O CNPJ do XML difere do da empresa da fatura.

        Não há opção de ignorar. Facilitar a exceção transformaria o
        bloqueio em decoração; quem tiver o caso legítimo lança manualmente.
        """
        self.ensure_one()
        move = self
        empresa = move.company_id
        cnpj_empresa = digitos(empresa.vat)

        emit = (nfe.get('emitente') or {})
        dest = (nfe.get('destinatario') or {})
        doc_emit = emit.get('documento') or ''
        doc_dest = dest.get('documento') or ''

        if not cnpj_empresa:
            # Sem CNPJ cadastrado não há o que comparar. Bloquear aqui
            # puniria quem simplesmente não configurou a empresa.
            return [
                'A empresa %s não tem CNPJ cadastrado, então não foi possível '
                'validar se a nota pertence a ela. Preencha o CNPJ em '
                'Configurações → Empresas.' % empresa.name
            ]

        entrada = move.move_type in ('in_invoice', 'in_refund')
        rotulo = 'conta a pagar' if entrada else 'fatura de cliente'

        if cnpj_empresa not in (doc_emit, doc_dest):
            raise UserError(_(
                'Esta nota não pertence à empresa %(empresa)s.\n\n'
                'CNPJ da empresa: %(cnpj)s\n'
                'Emitente da nota: %(emit)s — %(nome_emit)s\n'
                'Destinatário da nota: %(dest)s — %(nome_dest)s\n\n'
                'Confira se você abriu a fatura na empresa certa e se o XML '
                'é o correto.'
            ) % {
                'empresa': empresa.name, 'cnpj': cnpj_empresa,
                'emit': doc_emit or '(sem CNPJ)', 'nome_emit': emit.get('nome') or '?',
                'dest': doc_dest or '(sem CNPJ)', 'nome_dest': dest.get('nome') or '?',
            })

        if entrada and cnpj_empresa == doc_emit and cnpj_empresa != doc_dest:
            raise UserError(_(
                'Esta nota foi EMITIDA por %(empresa)s, mas você está '
                'importando numa %(rotulo)s.\n\n'
                'Destinatário da nota: %(dest)s — %(nome)s\n\n'
                'Se a operação é de saída, importe numa fatura de cliente.'
            ) % {'empresa': empresa.name, 'rotulo': rotulo,
                 'dest': doc_dest or '(sem CNPJ)', 'nome': dest.get('nome') or '?'})

        if not entrada and cnpj_empresa == doc_dest and cnpj_empresa != doc_emit:
            raise UserError(_(
                'Esta nota foi emitida CONTRA %(empresa)s, mas você está '
                'importando numa %(rotulo)s.\n\n'
                'Emitente da nota: %(emit)s — %(nome)s\n\n'
                'Se a operação é de entrada, importe numa conta a pagar.'
            ) % {'empresa': empresa.name, 'rotulo': rotulo,
                 'emit': doc_emit or '(sem CNPJ)', 'nome': emit.get('nome') or '?'})

        return []

    # ==================================================================
    # Identificação
    # ==================================================================
    def _gz_contraparte(self, nfe):
        """Quem é o outro lado da operação, do ponto de vista desta fatura.

        Em fatura de fornecedor a contraparte é o emitente; em fatura de
        cliente, o destinatário. Deriva do ``move_type``, não do ``tpNF`` —
        o tpNF descreve a operação da perspectiva de quem emitiu, e usá-lo
        inverteria a leitura quando a nota é de entrada.
        """
        if self.move_type in ('in_invoice', 'in_refund'):
            return dict(nfe.get('emitente') or {})
        return dict(nfe.get('destinatario') or {})

    # Campos do cadastro que o XML da NF-e é fonte autoritativa.
    # O documento fiscal passou pela validação da SEFAZ; dado digitado à
    # mão no Odoo é menos confiável que isso. E se a empresa um dia emitir
    # nota contra este parceiro, é o endereço fiscal que vale.
    _GZ_CAMPOS_FISCAIS = (
        ('name', 'nome'),
        ('street', 'logradouro'),
        ('street2', 'complemento'),
        ('city', 'municipio'),
        ('zip', 'cep'),
        ('phone', 'telefone'),
        ('email', 'email'),
    )

    def _gz_vals_parceiro(self, contraparte):
        """Monta os valores de cadastro a partir dos dados do XML."""
        vals = {
            'name': contraparte.get('nome') or '',
            'street': ' '.join(filter(None, [contraparte.get('logradouro'),
                                             contraparte.get('numero')])) or False,
            'street2': contraparte.get('complemento') or False,
            'city': contraparte.get('municipio') or False,
            'zip': contraparte.get('cep') or False,
            'phone': contraparte.get('telefone') or False,
            'email': contraparte.get('email') or False,
        }
        estado = self.env['res.country.state'].search([
            ('code', '=', contraparte.get('uf') or ''),
            ('country_id.code', '=', 'BR'),
        ], limit=1)
        if estado:
            vals.update(state_id=estado.id, country_id=estado.country_id.id)
        return vals

    def _gz_atualizar_parceiro(self, partner, contraparte):
        """Sincroniza o cadastro com os dados fiscais da nota.

        Sobrescreve sempre, sem confirmação: numa compra recorrente a nota
        seguinte é sempre a mais recente e corrige naturalmente. Registra a
        mudança no chatter do parceiro para que a alteração seja rastreável.

        Campos vazios no XML não apagam o que já existe — ausência de dado
        não é o mesmo que dado em branco.
        """
        novos = self._gz_vals_parceiro(contraparte)
        mudancas = []
        vals = {}
        for campo, _rotulo in self._GZ_CAMPOS_FISCAIS:
            novo = novos.get(campo)
            if not novo:
                continue
            atual = partner[campo] or ''
            if (atual or '').strip() != str(novo).strip():
                vals[campo] = novo
                mudancas.append((campo, atual or '—', novo))
        for campo in ('state_id', 'country_id'):
            if novos.get(campo) and partner[campo].id != novos[campo]:
                vals[campo] = novos[campo]
                mudancas.append((campo, partner[campo].display_name or '—',
                                 self.env['res.country.state'].browse(novos[campo]).display_name
                                 if campo == 'state_id'
                                 else self.env['res.country'].browse(novos[campo]).display_name))
        if not vals:
            return []
        partner.write(vals)
        # Valores vindos do XML de terceiro — escapados um a um pelo
        # Markup.__mod__ antes de entrar na lista.
        linhas = Markup('').join(
            Markup('<li>%s: %s → <b>%s</b></li>') % (c, a, n)
            for c, a, n in mudancas)
        try:
            partner.message_post(body=Markup(_(
                'Cadastro atualizado com os dados fiscais da NF-e:<ul>%s</ul>'
            )) % linhas)
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ NFe: falha ao registrar mudança no parceiro: %s', exc)
        return mudancas

    def _gz_resolver_parceiro(self, contraparte, criar=True):
        documento = contraparte.get('documento') or ''
        Partner = self.env['res.partner']
        if documento:
            for partner in Partner.search([('vat', '!=', False)], limit=5000):
                if digitos(partner.vat) == documento:
                    contraparte['_existente'] = [partner.id]
                    contraparte['_mudancas'] = self._gz_atualizar_parceiro(
                        partner, contraparte)
                    return partner
        if not criar:
            raise UserError(_(
                'Parceiro com documento %s não está cadastrado. '
                'Cadastre-o ou marque a opção de criar automaticamente.'
            ) % (documento or '(sem CNPJ/CPF no XML)'))
        if not contraparte.get('nome'):
            raise UserError(_('O XML não traz dados suficientes para criar o parceiro.'))

        vals = dict(self._gz_vals_parceiro(contraparte),
                    vat=documento or False,
                    is_company=contraparte.get('tipo_documento') == 'CNPJ',
                    comment='Criado automaticamente a partir de XML de NF-e.')
        return Partner.create(vals)

    def _gz_referencia(self, nfe):
        return 'NF-e %s/%s' % (nfe.get('numero') or '?', nfe.get('serie') or '?')

    def _gz_narracao(self, nfe):
        partes = ['Chave: %s' % (nfe.get('chave') or '—'),
                  'Natureza: %s' % (nfe.get('natureza_operacao') or '—')]
        if nfe.get('protocolo'):
            partes.append('Protocolo: %s' % nfe['protocolo'])
        if nfe.get('informacoes_adicionais'):
            partes.append('Inf. complementares: %s' % nfe['informacoes_adicionais'])
        return ' | '.join(partes)

    def _gz_numero_documento(self, nfe):
        """Número da fatura de fornecedor, respeitando a localização.

        Com l10n_latam instalado, o número não mora em ``name``: é composto
        a partir de ``l10n_latam_document_number`` + tipo de documento.
        Escrever ``name`` direto briga com a localização.
        """
        numero = (nfe.get('numero') or '').strip()
        if 'l10n_latam_document_number' in self._fields:
            valores = {'l10n_latam_document_number': numero or '0'}
            modelo = (nfe.get('modelo') or '').strip()
            if modelo and 'l10n_latam.document.type' in self.env:
                tipo = self.env['l10n_latam.document.type'].search(
                    [('code', '=', modelo)], limit=1)
                if tipo:
                    valores['l10n_latam_document_type_id'] = tipo.id
            return valores
        base = self._gz_referencia(nfe)
        # company_id explícito: o sudo aqui existe para enxergar rascunhos
        # de outros usuários da MESMA empresa, não de outras. O journal_id
        # já restringe na prática — diário pertence a uma empresa —, mas
        # depender disso é depender de efeito colateral em vez de regra.
        conflito = self.sudo().search([
            ('name', '=', base), ('journal_id', '=', self.journal_id.id),
            ('company_id', '=', self.company_id.id),
            ('id', '!=', self.id),
        ], limit=1)
        if conflito:
            base = '%s (%s)' % (base, (nfe.get('chave') or '')[-6:] or 'dup')
        return {'name': base}

    # ==================================================================
    # Linhas
    # ==================================================================
    def _gz_linhas_da_nfe(self, nfe):
        """Converte itens e acessórios em linhas que somam exatamente o vNF.

        Os impostos brasileiros não viram ``account.tax``: sem localização
        fiscal não há mapeamento confiável, e aplicar alíquota sobre valor
        que já a contém dobraria o total. Os acessórios entram como linhas
        próprias e uma linha de ajuste absorve o arredondamento, de modo que
        o total feche com o vNF — que é o valor que vira título.
        """
        totais = nfe.get('totais') or {}
        linhas = []
        for item in nfe.get('itens') or []:
            quantidade = item.get('quantidade') or 1.0
            liquido = item.get('valor_liquido') or 0.0
            linhas.append({
                'descricao': '[%s] %s' % (item.get('codigo') or '', item.get('descricao') or ''),
                'quantidade': quantidade,
                'preco_unitario': round(liquido / quantidade, 6) if quantidade else liquido,
                'subtotal': liquido,
            })
        for chave, rotulo in (('valor_frete', 'Frete'),
                              ('valor_seguro', 'Seguro'),
                              ('valor_outros', 'Outras despesas acessórias'),
                              ('valor_ipi', 'IPI'),
                              ('valor_icms_st', 'ICMS-ST'),
                              ('valor_fcp_st', 'FCP-ST'),
                              ('valor_ii', 'Imposto de Importação')):
            valor = totais.get(chave) or 0.0
            if round(valor, 2):
                linhas.append({'descricao': rotulo, 'quantidade': 1.0,
                               'preco_unitario': valor, 'subtotal': valor})
        soma = round(sum(l['subtotal'] for l in linhas), 2)
        valor_nota = round(totais.get('valor_nota') or soma, 2)
        diferenca = round(valor_nota - soma, 2)
        if diferenca:
            linhas.append({'descricao': 'Ajuste de arredondamento (fechamento com vNF)',
                           'quantidade': 1.0, 'preco_unitario': diferenca,
                           'subtotal': diferenca})
        return {'linhas': linhas, 'total': round(soma + diferenca, 2),
                'diferenca': diferenca}

    def _gz_conta_a_classificar(self):
        """Conta transitória para linha que ninguém classificou ainda.

        Procura, em ordem: uma conta cujo nome indique classificação
        pendente, a de outras despesas operacionais, e por fim qualquer
        conta de despesa da empresa.

        Devolve vazio se não achar nenhuma — aí o erro do Odoo volta,
        que é melhor que gravar num lugar arbitrário e errado.
        """
        self.ensure_one()
        Conta = self.env['account.account'].sudo()
        base = [('company_ids', 'in', [self.company_id.id]),
                ('active', '=', True)]

        # Por nome, para uma base que tenha criado a conta de propósito.
        for termo in ('classificar', 'transit'):
            conta = Conta.search(
                base + [('name', 'ilike', termo),
                        ('account_type', 'in',
                         ('expense', 'expense_direct_cost'))], limit=1)
            if conta:
                return conta

        # NÃO usar `ilike 'outras despesas'`: na primeira versão isso
        # casou com "(-) Outras Despesas FINANCEIRAS" e mandou 123 itens
        # de material elétrico para despesa financeira. Busca por
        # substring em nome de conta é armadilha — "despesas" aparece em
        # metade do plano.
        #
        # A conta de custo dos serviços é o destino menos errado quando
        # não se sabe: é despesa operacional, aparece na DRE no lugar
        # certo, e o operador reclassifica em bloco com o campo
        # `gz_conta_todas_linhas`.
        conta = Conta.search(
            base + [('account_type', '=', 'expense_direct_cost')], limit=1)
        if conta:
            return conta

        # Último recurso: despesa operacional, EXCLUINDO as financeiras
        # e as de depreciação, que distorceriam o resultado de formas
        # difíceis de perceber depois.
        return Conta.search(
            base + [('account_type', '=', 'expense'),
                    ('name', 'not ilike', 'financeir'),
                    ('name', 'not ilike', 'deprecia'),
                    ('name', 'not ilike', 'juros')], limit=1)

    def _gz_vals_linha(self, linha, conta_id=False,
                       analytic_distribution=False):
        vals = {
            'name': linha['descricao'][:200],
            'quantity': linha['quantidade'],
            'price_unit': linha['preco_unitario'],
            'tax_ids': [Command.clear()],
        }
        if conta_id:
            vals['account_id'] = conta_id
        else:
            # Sem conta informada, consulta o histórico: como este
            # fornecedor (e este item) foram classificados nas vezes
            # anteriores. Sem histórico suficiente, o Odoo aplica o padrão
            # da categoria do produto, como antes.
            #
            # Isto NÃO decide: a fatura fica em rascunho e o resultado
            # traz a razão da sugestão. Quem confirma é gente.
            sugestao = self.env['gz.conta.memoria'].gz_sugerir(
                self.partner_id,
                descricao=linha.get('descricao'),
                move_type=self.move_type,
                company=self.company_id,
            )
            if sugestao.get('account_id'):
                vals['account_id'] = sugestao['account_id']
            else:
                # ÚLTIMO DEGRAU: uma conta transitória, nunca nenhuma.
                #
                # O Odoo RECUSA gravar linha sem `account_id`, com
                # "Conta necessária ausente na linha contábil" — no meio
                # de uma nota de 123 itens, sem dizer o que preencher.
                # A importação inteira se perde, e o operador não tem
                # onde classificar porque a fatura nem existe.
                #
                # Isto passou a acontecer quando o diário de compras
                # ficou SEM conta padrão, decisão deliberada para
                # ninguém aceitar um palpite errado pré-preenchido. A
                # consequência não prevista foi tirar também a rede de
                # segurança da gravação.
                #
                # Com a transitória, a fatura NASCE em rascunho, com os
                # itens e as parcelas — e a classificação acontece na
                # tela da fatura, que é onde o operador vê o que está
                # classificando. A conta escolhida é a de despesas a
                # classificar; não havendo, cai na de resultado do
                # exercício, que ao menos deixa o lançamento visível.
                conta = self._gz_conta_a_classificar()
                if conta:
                    vals['account_id'] = conta.id
        # Distribuição analítica: a informada explicitamente vence; sem
        # ela, consulta a memória. É o que permite marcar o reembolsável
        # no lançamento sem decidir em cada uma das ~90 notas do mês.
        #
        # A memória também aprende a AUSÊNCIA: fornecedor cujas notas
        # nunca levam analítica devolve distribuição vazia, e o operador
        # não precisa procurar a conta certa para quem nunca é
        # reembolsável.
        distribuicao = linha.get('analytic_distribution') or analytic_distribution
        if not distribuicao:
            sugerida = self.env['gz.analitica.memoria'].gz_sugerir(
                self.partner_id,
                descricao=linha.get('descricao'),
                company=self.company_id,
            )
            if sugerida.get('distribuicao'):
                distribuicao = sugerida['distribuicao']
        if distribuicao:
            vals['analytic_distribution'] = distribuicao
        return vals

    # ==================================================================
    # Duplicatas -> vencimentos
    # ==================================================================
    def _gz_aplicar_duplicatas(self, duplicatas):
        """Converte as duplicatas em vencimentos reais.

        O Odoo trata as linhas de vencimento como propriedade da condição de
        pagamento e recusa a exclusão delas. Por isso a estratégia é ajustar
        a linha existente para a primeira duplicata e acrescentar as demais,
        sem excluir nada no caminho feliz.

        Sem duplicatas no XML, nada é escrito — vale a condição de pagamento
        cadastrada no parceiro, que é o comportamento nativo e correto.
        """
        if not duplicatas:
            return {'aplicado': False, 'motivo': 'Nota sem duplicatas; '
                                                 'vale a condição do parceiro'}
        if len(duplicatas) == 1:
            self.write({'invoice_date_due': duplicatas[0]['vencimento']})
            return {'aplicado': True, 'quantidade': 1, 'parcelas': duplicatas}

        linhas_prazo = self.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        if not linhas_prazo:
            return {'aplicado': False, 'motivo': 'Linhas de vencimento não localizadas'}

        saldo_total = sum(linhas_prazo.mapped('balance'))
        conta = linhas_prazo[0].account_id
        soma_dups = sum(d['valor'] for d in duplicatas) or 1.0

        valores, acumulado = [], 0.0
        for indice, dup in enumerate(duplicatas):
            if indice == len(duplicatas) - 1:
                valores.append(round(saldo_total - acumulado, 2))
            else:
                valor = round(saldo_total * (dup['valor'] / soma_dups), 2)
                acumulado += valor
                valores.append(valor)

        def _vals(dup, valor, indice):
            return {
                'account_id': conta.id,
                'partner_id': self.commercial_partner_id.id,
                'name': 'Duplicata %s' % (dup.get('numero') or indice + 1),
                'date_maturity': dup.get('vencimento') or self.invoice_date,
                'debit': valor if valor > 0 else 0.0,
                'credit': -valor if valor < 0 else 0.0,
                'display_type': 'payment_term',
            }

        try:
            if self.invoice_payment_term_id:
                self.write({'invoice_payment_term_id': False})
            existentes = list(linhas_prazo)
            comandos = []
            for indice, (dup, valor) in enumerate(zip(duplicatas, valores)):
                vals = _vals(dup, valor, indice)
                if indice < len(existentes):
                    vals.pop('display_type', None)
                    comandos.append(Command.update(existentes[indice].id, vals))
                else:
                    comandos.append(Command.create(vals))
            for extra in existentes[len(duplicatas):]:
                comandos.append(Command.delete(extra.id))
            self.write({'line_ids': comandos})
        except Exception as exc:  # noqa: BLE001 — degrada sem quebrar
            _logger.warning('GZ NFe: falha ao aplicar duplicatas: %s', exc)
            try:
                self.write({'invoice_date_due': duplicatas[0]['vencimento']})
            except Exception:  # noqa: BLE001
                # except amplo engole erro de programação junto com a
                # falha esperada. O comportamento continua degradando
                # em silêncio — mas agora fica rastreável no log.
                _logger.debug("Falha ignorada", exc_info=True)
            return {'aplicado': False, 'motivo': str(exc),
                    'parcelas_pretendidas': duplicatas}

        return {'aplicado': True, 'quantidade': len(duplicatas),
                'parcelas': duplicatas, 'conferencia': self._gz_conferir_vencimentos(duplicatas)}

    def _gz_conferir_vencimentos(self, duplicatas):
        """Relê do banco para confirmar o que ficou gravado.

        São duas perguntas distintas, e a versão anterior misturava as duas
        num único ``confere``:

        1. **Gravei o que calculei?** As parcelas foram montadas rateando o
           saldo da fatura nas proporções das duplicatas. Então a soma
           gravada tem que bater com o saldo da fatura — e a contagem de
           linhas, com a de duplicatas. É isto que confirma a gravação.
        2. **O que calculei bate com o XML?** A soma das duplicatas do XML
           pode divergir do total da nota (imposto fora da cobrança, por
           exemplo). É informação útil, mas é outra coisa.

        Antes, ``confere`` comparava a soma gravada com a soma das
        duplicatas. Como a soma gravada é, por construção, o saldo da
        fatura, o resultado vinha ``False`` sempre que o XML divergia —
        acusando falha de gravação onde não houve nenhuma, e escondendo o
        que de fato importava atrás de um rótulo errado.
        """
        self.invalidate_recordset(['line_ids'])
        linhas = self.line_ids.filtered(
            lambda l: l.display_type == 'payment_term')
        gravadas = sorted([{
            'vencimento': str(l.date_maturity) if l.date_maturity else '',
            'valor': abs(float(l.balance)),
        } for l in linhas], key=lambda x: x['vencimento'])

        # Precisão da MOEDA da fatura, com 0.01 de reserva quando não há
        # moeda definida — que é o caso de rascunho recém-criado.
        arredondamento = (self.currency_id.rounding
                          if self.currency_id else 0.01) or 0.01

        soma_gravada = round(sum(l['valor'] for l in gravadas), 2)
        saldo_fatura = round(sum(abs(float(l.balance)) for l in linhas), 2)
        soma_duplicatas = round(sum(d['valor'] for d in duplicatas), 2)

        gravou_certo = (len(gravadas) == len(duplicatas)
                        and not float_compare(
                            soma_gravada, saldo_fatura,
                            precision_rounding=arredondamento))
        # `float_compare` com a precisão da moeda: o limiar de 0.01
        # escrito à mão assume duas casas e ignora que a soma vem de
        # ponto flutuante. Aqui a comparação decide se as duplicatas do
        # XML "batem" com a fatura — e um falso "não bate" manda o
        # operador conferir uma nota que estava certa.
        bate_com_xml = not float_compare(
            soma_gravada, soma_duplicatas,
            precision_rounding=arredondamento)

        return {
            'linhas_gravadas': gravadas,
            # Mantido para os chamadores existentes: significa "a gravação
            # saiu como planejado", que é a pergunta que este método faz.
            'confere': gravou_certo,
            'gravou_certo': gravou_certo,
            'bate_com_xml': bate_com_xml,
            'soma_gravada': soma_gravada,
            'soma_duplicatas_xml': soma_duplicatas,
            'diferenca_para_o_xml': round(soma_gravada - soma_duplicatas, 2),
        }

    # ==================================================================
    # Conferência e anexo
    # ==================================================================
    def _gz_conferir_total(self, nfe):
        self.invalidate_recordset(['amount_total'])
        odoo = round(float(self.amount_total), 2)
        xml = round((nfe.get('totais') or {}).get('valor_nota') or 0.0, 2)
        diferenca = round(odoo - xml, 2)
        return {'confere': diferenca == 0, 'total_odoo': odoo,
                'total_xml': xml, 'diferenca': diferenca}

    def _gz_anexar_xml(self, nfe):
        """Anexa o XML e a DANFE à fatura, para trilha de auditoria.

        O XML é o documento fiscal; a DANFE é o espelho visual, reconstruído
        a partir dele. Se a biblioteca de geração não estiver disponível, o
        XML é anexado do mesmo jeito — a falta do PDF não impede nada.
        """
        xml = nfe.get('_xml_original')
        if not xml:
            return {'xml': False, 'pdf': False, 'motivo_pdf': 'XML não disponível'}

        base_nome = 'NFe-%s-%s' % (nfe.get('numero') or 's-n',
                                   (nfe.get('chave') or '')[-8:])
        Anexo = self.env['ir.attachment']
        resultado = {'xml': False, 'pdf': False, 'motivo_pdf': None}

        try:
            anexo_xml = Anexo.create({
                'name': '%s.xml' % base_nome,
                'datas': base64.b64encode(xml.encode('utf-8')),
                'res_model': 'account.move',
                'res_id': self.id,
                'mimetype': 'application/xml',
            })
            resultado['xml'] = anexo_xml.id
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ NFe: não foi possível anexar o XML: %s', exc)

        pdf, motivo = gerar_danfe_ou_none(xml)
        if pdf:
            try:
                anexo_pdf = Anexo.create({
                    'name': '%s-DANFE.pdf' % base_nome,
                    'datas': base64.b64encode(pdf),
                    'res_model': 'account.move',
                    'res_id': self.id,
                    'mimetype': 'application/pdf',
                })
                resultado['pdf'] = anexo_pdf.id
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NFe: não foi possível anexar a DANFE: %s', exc)
                resultado['motivo_pdf'] = str(exc)
        else:
            resultado['motivo_pdf'] = motivo

        # Publica no chatter com os dois arquivos vinculados, para que
        # apareçam na conversa e não só na aba de anexos.
        ids = [i for i in (resultado['xml'], resultado['pdf']) if i]
        if ids:
            try:
                self.message_post(
                    body=_('Documento fiscal importado.'),
                    attachment_ids=ids,
                )
            except Exception as exc:  # noqa: BLE001
                _logger.warning('GZ NFe: falha ao publicar no chatter: %s', exc)
        return resultado

    # ==================================================================
    # Duplicidade
    # ==================================================================
    def gz_nfe_ja_lancada(self, nfe):
        """Lançamento existente da MESMA nota — pela chave, quando há.

        **Chave primeiro, e só ela quando existe (22/09/2026).** A versão
        anterior rodava SEMPRE as duas buscas: a da chave e a do `ref`
        ("NFS-e 15"), sem parceiro nem empresa. Numeração de NFS-e é por
        PRESTADOR — cada médico PJ emite a sua 1, 2, 3 — então a nota 15
        do Dr. A bloqueava a nota 15 do Dr. B como "já lançada", com
        chaves diferentes. A única saída oferecida era `forcar=true`, que
        desliga a guarda de verdade: o falso positivo ensinava a
        contorná-la.

        A chave de acesso identifica o documento no país inteiro. Havendo
        chave, ela decide sozinha — em qualquer empresa, porque a mesma
        nota lançada em duas filiais é erro a apontar, não a permitir.

        Sem chave (nota antiga, XML incompleto), o `ref` volta como
        reserva, mas restrito à empresa e ao CNPJ do emitente.
        """
        Move = self.env['account.move']
        # `_origin`: chamada sobre registro em memória (prévia, `new()`)
        # tem `self.id` = NewId, que não é valor de domínio SQL.
        base = [('state', '!=', 'cancel'),
                ('id', '!=', self._origin.id or 0)]
        chave = (nfe.get('chave') or '').strip()
        if chave:
            return self._gz_descrever_lancado(Move.search(
                base + [('narration', 'like', chave)], limit=1))

        referencia = (self._gz_referencia_nfse(nfe)
                      if nfe.get('tipo_documento') == 'NFSe'
                      else self._gz_referencia(nfe))
        dominio = base + [('ref', '=', referencia)]
        if self.move_type:
            dominio.append(('move_type', '=', self.move_type))
        if self.company_id:
            dominio.append(('company_id', '=', self.company_id.id))
        candidatos = Move.search(dominio)
        # A contraparte, não o emitente: em fatura de SAÍDA o emitente é
        # a própria empresa, e o parceiro da fatura é o destinatário.
        # Sem `move_type` (chamada sem fatura), assume-se entrada.
        lado = (self._gz_contraparte(nfe) if self.move_type
                else (nfe.get('emitente') or {}))
        documento = re.sub(r'\D', '', lado.get('documento') or '')
        if documento:
            candidatos = candidatos.filtered(
                lambda m: re.sub(r'\D', '', m.commercial_partner_id.vat
                                 or '') == documento)
        return self._gz_descrever_lancado(candidatos[:1])

    @staticmethod
    def _gz_descrever_lancado(existente):
        if not existente:
            return False
        return {'id': existente.id, 'name': existente.name or 'rascunho',
                'estado': existente.state,
                'valor': float(existente.amount_total)}

    def _post(self, soft=True):
        """Aprende a classificação no momento em que a fatura é postada.

        Postar é o instante em que a classificação deixa de ser intenção e
        vira decisão contábil — antes disso, rascunho é palpite que ainda
        pode ser corrigido, e aprender dele ensinaria o erro.

        Falha no aprendizado nunca impede o lançamento: a memória é
        acessório, e perder a postagem por causa dela inverteria a
        hierarquia entre as duas coisas.
        """
        postadas = super()._post(soft=soft)
        try:
            Memoria = self.env['gz.conta.memoria']
            for move in postadas.filtered(
                    lambda m: m.move_type in ('in_invoice', 'out_invoice')
                    and m.partner_id):
                for linha in move.invoice_line_ids:
                    # display_type == 'product', não `not display_type`.
                    #
                    # No Odoo 17+ a linha de produto tem display_type
                    # 'product' — truthy. O filtro anterior descartava
                    # TODAS as linhas, e a memória nunca aprendia nada.
                    #
                    # O gz_emissao_notas_focus, que roda em produção, já
                    # usava o padrão certo; este código não. Descoberto ao
                    # rodar a suíte, e o sintoma era o pior possível: a
                    # funcionalidade parecia existir e não fazia nada.
                    if (linha.display_type != 'product'
                            or not linha.account_id):
                        continue
                    Memoria.gz_registrar(
                        move.partner_id, linha.account_id,
                        descricao=linha.name,
                        valor=abs(linha.price_subtotal),
                        move_type=move.move_type,
                        company=move.company_id,
                        origem='uso',
                    )
                    # A analítica é aprendida inclusive quando VAZIA:
                    # registrar que um fornecedor não costuma ser
                    # reembolsável é tão útil quanto registrar que é.
                    if move.move_type in ('in_invoice', 'in_refund'):
                        self.env['gz.analitica.memoria'].gz_registrar(
                            move.partner_id,
                            linha.analytic_distribution or {},
                            descricao=linha.name,
                            company=move.company_id,
                            origem='uso',
                        )
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                'GZ conta memória: falha ao aprender da fatura %s: %s',
                self.ids, exc)
        return postadas
