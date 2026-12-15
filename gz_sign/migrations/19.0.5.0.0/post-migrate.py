# -*- coding: utf-8 -*-
"""Data de conclusão para os documentos JÁ assinados (24/09/2026).

O campo nasceu com o Cofre; sem ele, o que foi assinado antes ficaria
fora da lista e dos relatórios por período. A data certa é a do registro
"concluido" na trilha; na falta dele, a última alteração do pedido.
"""


def migrate(cr, version):
    cr.execute("""
        UPDATE gz_sign_request r
           SET data_conclusao = COALESCE(
               (SELECT max(l.create_date) FROM gz_sign_log l
                 WHERE l.request_id = r.id AND l.acao = 'concluido'),
               r.write_date)
         WHERE r.state = 'assinado' AND r.data_conclusao IS NULL
    """)
