# -*- coding: utf-8 -*-
"""Conferência de titularidade — a nota é MESMO desta empresa?

**Por que este arquivo existe.** A regra estava implementada DUAS vezes:
no `gz.nfe.import.wizard` (completa, conferindo também o lado da
operação) e no `gz.nfe.recebida` (parcial, só o destinatário). Duas
implementações da mesma regra divergem na manutenção — alguém corrige
uma e esquece a outra, e o buraco reabre no caminho não corrigido.

Aqui fica a versão COMPLETA, do wizard. Os dois caminhos passam a
chamá-la.

**O risco que a regra elimina.** A base tem cinco CNPJs e o operador
escolhe a empresa no seletor. Uma nota da Içara lançada na Forquilhinha
entra no balancete errado, aproveita crédito indevido numa e deixa de
aproveitar na outra — e só aparece na conferência do contador, com o
pagamento já feito.

**Três situações, todas bloqueiam:**

* a empresa não aparece na nota — documento de terceiro;
* a empresa está no LADO ERRADO — nota emitida por ela sendo importada
  como conta a pagar, ou o inverso. Sem isto o código inverteria a
  contraparte em silêncio e criaria lançamento com o parceiro trocado;
* o CNPJ do XML difere do da empresa.

**Não há opção de ignorar.** Facilitar a exceção transformaria o
bloqueio em decoração; quem tiver o caso legítimo lança manualmente.
"""
import re

from odoo import _, models
from odoo.exceptions import UserError


def gz_digitos(valor):
    """Só os dígitos.

    A Focus devolve CNPJ com máscara em alguns endpoints e sem em
    outros; comparar o texto cru daria falso negativo e bloquearia
    lançamento legítimo.
    """
    return re.sub(r'\D', '', valor or '')


class GzTitularidadeMixin(models.AbstractModel):
    """Regra de titularidade, compartilhada por quem lança nota."""

    _name = 'gz.titularidade.mixin'
    _description = 'Conferência de titularidade de documento fiscal'

    def _gz_validar_titularidade(self, empresa, doc_emit, doc_dest,
                                 entrada, nome_emit='?', nome_dest='?'):
        """Levanta UserError se a nota não for desta empresa e deste lado.

        :param empresa: `res.company` onde a nota seria lançada
        :param doc_emit: CNPJ/CPF de quem emitiu (com ou sem máscara)
        :param doc_dest: CNPJ/CPF de quem recebeu
        :param entrada: True para conta a pagar, False para fatura de venda
        :returns: lista de AVISOS — situações que não bloqueiam mas
                  merecem registro, como empresa sem CNPJ cadastrado
        """
        cnpj_empresa = gz_digitos(empresa.vat)
        doc_emit = gz_digitos(doc_emit)
        doc_dest = gz_digitos(doc_dest)

        if not cnpj_empresa:
            # Sem CNPJ cadastrado não há o que comparar. Bloquear aqui
            # puniria quem simplesmente não configurou a empresa — falta
            # de dado nosso, não erro do operador.
            return [_(
                'A empresa %s não tem CNPJ cadastrado, então não foi '
                'possível validar se a nota pertence a ela. Preencha o '
                'CNPJ em Configurações → Empresas.') % empresa.name]

        # Nota sem nenhum documento: alguns municípios omitem o do
        # tomador na NFS-e. Mesmo raciocínio do caso acima.
        if not doc_emit and not doc_dest:
            return [_(
                'A nota não traz CNPJ de emitente nem de destinatário — '
                'não foi possível conferir a titularidade.')]

        rotulo = _('conta a pagar') if entrada else _('fatura de cliente')

        # O lado que identifica a EMPRESA: destinatário numa conta a pagar
        # (o emitente é o fornecedor), emitente numa fatura de cliente. Sem
        # ele, comparar com o outro lado acusava "não pertence" em toda
        # nota sem o CNPJ do destinatário — NFS-e costuma vir só com o do
        # prestador (26/09/2026): avisa, não bloqueia.
        lado_empresa = doc_dest if entrada else doc_emit
        if not lado_empresa:
            return [_(
                'A nota não traz o CNPJ do %s — não foi possível conferir '
                'se ela é desta empresa.') % (
                    _('destinatário') if entrada else _('emitente'))]

        if cnpj_empresa not in (doc_emit, doc_dest):
            # A nota é de OUTRA empresa do grupo? Dizer qual poupa a
            # busca manual e evita que o operador desista e force.
            dona = self.env['res.company'].sudo().search([]).filtered(
                lambda c: gz_digitos(c.vat) in (doc_emit, doc_dest)
                and gz_digitos(c.vat))
            sugestao = ''
            if dona:
                sugestao = _(
                    '\n\nEsta nota parece ser de %s — troque no seletor '
                    'de empresas e lance a partir de lá.') % dona[0].name
            raise UserError(_(
                'Esta nota não pertence à empresa %(empresa)s.\n\n'
                'CNPJ da empresa: %(cnpj)s\n'
                'Emitente da nota: %(emit)s — %(nome_emit)s\n'
                'Destinatário da nota: %(dest)s — %(nome_dest)s'
                '%(sugestao)s'
            ) % {
                'empresa': empresa.name, 'cnpj': cnpj_empresa,
                'emit': doc_emit or _('(sem CNPJ)'),
                'nome_emit': nome_emit or '?',
                'dest': doc_dest or _('(sem CNPJ)'),
                'nome_dest': nome_dest or '?',
                'sugestao': sugestao,
            })

        if entrada and cnpj_empresa == doc_emit and cnpj_empresa != doc_dest:
            raise UserError(_(
                'Esta nota foi EMITIDA por %(empresa)s, mas você está '
                'lançando numa %(rotulo)s.\n\n'
                'Destinatário da nota: %(dest)s — %(nome)s\n\n'
                'Se a operação é de saída, use uma fatura de cliente.'
            ) % {'empresa': empresa.name, 'rotulo': rotulo,
                 'dest': doc_dest or _('(sem CNPJ)'),
                 'nome': nome_dest or '?'})

        if not entrada and cnpj_empresa == doc_dest and cnpj_empresa != doc_emit:
            raise UserError(_(
                'Esta nota foi emitida CONTRA %(empresa)s, mas você está '
                'lançando numa %(rotulo)s.\n\n'
                'Emitente da nota: %(emit)s — %(nome)s\n\n'
                'Se a operação é de entrada, use uma conta a pagar.'
            ) % {'empresa': empresa.name, 'rotulo': rotulo,
                 'emit': doc_emit or _('(sem CNPJ)'),
                 'nome': nome_emit or '?'})

        return []
