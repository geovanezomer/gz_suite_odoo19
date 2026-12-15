# -*- coding: utf-8 -*-
"""Remoção da tela de Notas de Entrada deste módulo.

A view, a ação e o menu de ``gz.nfe.recebida`` passaram para o
``gz_importacao_mcp_notas``, que é dono do modelo. Sem este script o
comportamento na atualização seria:

* o Odoo remove ``gz_financeiro_br.action_gz_notas_entrada`` e as views
  associadas, porque saíram dos arquivos de dados do módulo;
* qualquer filtro salvo (``ir.filters``) ou favorito de usuário apontando
  para aquela ação some junto, sem aviso.

O que se perde é pequeno e recuperável — a tela equivalente existe e é
melhor —, mas some em silêncio, que é o modo de falha que esta revisão
está tentando eliminar. Então: reapontamos os filtros salvos para a ação
nova antes que a antiga seja removida, e registramos no log o que foi
movido.

Não há dado de negócio envolvido. ``gz.nfe.recebida`` continua no mesmo
módulo de sempre, com a mesma tabela — só a view mudou de dono.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    # Ação antiga (deste módulo) e nova (do módulo dono do modelo).
    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'gz_financeiro_br'
           AND name = 'action_gz_notas_entrada'
           AND model = 'ir.actions.act_window'
    """)
    antiga = cr.fetchone()

    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'gz_importacao_mcp_notas'
           AND name = 'action_gz_nfe_recebida'
           AND model = 'ir.actions.act_window'
    """)
    nova = cr.fetchone()

    if not antiga:
        _logger.info('GZ financeiro: nada a migrar — a ação de Notas de '
                     'Entrada não existe nesta base.')
        return

    if not nova:
        # gz_importacao_mcp_notas não está instalado aqui. É o cenário que
        # esta versão passa a permitir: financeiro sem a stack de IA.
        _logger.info(
            'GZ financeiro: gz_importacao_mcp_notas não instalado. A tela '
            'de Notas de Entrada deixa de existir nesta base, junto com o '
            'modelo que ela exibia. Nenhum dado é afetado.')
        return

    # O NOME do modelo não mudou — gz.nfe.recebida continua sendo
    # gz.nfe.recebida, só a view e a ação trocaram de módulo. Portanto
    # ir_filters.model_id não precisa de nada.
    #
    # O que quebra é ir_filters.action_id: os filtros salvos apontam para a
    # ação deste módulo, que deixa de existir. Reapontamos para a ação do
    # módulo novo.
    #
    # action_id é Many2one para ir.actions.actions — coluna INTEIRA, não o
    # XML ID em texto. Por isso comparamos com os res_id resolvidos acima,
    # e não com a string 'modulo.nome'.
    cr.execute(
        """
        UPDATE ir_filters
           SET action_id = %s
         WHERE action_id = %s
        """,
        (nova[0], antiga[0]),
    )
    reapontados = cr.rowcount

    _logger.info(
        'GZ financeiro: tela de Notas de Entrada movida para o '
        'gz_importacao_mcp_notas (ação %s -> %s). %s filtro(s) salvo(s) '
        'reapontado(s). O menu é reparentado para "Notas Fiscais" pelo '
        'post_init_hook.',
        antiga[0], nova[0], reapontados)
