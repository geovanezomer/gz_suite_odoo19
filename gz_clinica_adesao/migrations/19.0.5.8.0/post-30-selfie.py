# -*- coding: utf-8 -*-
"""19.0.5.8.0 — a selfie sai da foto do contato (AD2C; decisao_admin §1.3, §4.4, §4.7; LGPD R3).

Até a 19.0.5.7.0 o cadastro novo gravava a selfie do pedido no `image_1920` do titular que ele
criava (cadastro.py), e a correção pelo associado fazia o mesmo (edicao.py). Como foto do contato,
a selfie ia para listas, chatter e e-mails de todo usuário interno; ela serve só à conferência.

O que faz: para cada pedido com selfie, se a foto do titular é EXATAMENTE a selfie (mesmo
`checksum` do anexo — o campo de imagem guarda os bytes como vieram quando não precisa reduzir, e
a página manda a selfie com 1024 px), apaga a foto do contato (com as cópias reduzidas, que o
Odoo deriva dela). A selfie continua no pedido. Foto diferente da selfie não se toca. Contato
arquivado (cadastro recusado) também entra.

Idempotente: na 2ª execução não há mais foto igual à selfie. Nenhuma mensagem a ninguém.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

#: os contatos cuja foto (o anexo do `image_1920`) é a selfie de um pedido em que são o titular
SQL_FOTO_IGUAL_A_SELFIE = """
    SELECT DISTINCT foto.res_id
      FROM gz_clinica_adesao pedido
      JOIN ir_attachment selfie ON selfie.res_model = 'gz.clinica.adesao'
                               AND selfie.res_field = 'foto_selfie'
                               AND selfie.res_id = pedido.id
      JOIN ir_attachment foto ON foto.res_model = 'res.partner'
                             AND foto.res_field = 'image_1920'
                             AND foto.res_id = pedido.titular_id
                             AND foto.checksum = selfie.checksum
     WHERE pedido.titular_id IS NOT NULL
       AND selfie.checksum IS NOT NULL
"""


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.flush_all()                       # o SQL abaixo lê o que o ORM gravou antes
    cr.execute(SQL_FOTO_IGUAL_A_SELFIE)
    ids = [linha[0] for linha in cr.fetchall()]
    contatos = env["res.partner"].with_context(active_test=False, tracking_disable=True) \
        .browse(ids).exists()
    limpos = 0
    for contato in contatos:
        try:
            with cr.savepoint():
                contato.image_1920 = False
                env.flush_all()           # as cópias reduzidas também, dentro do savepoint
            limpos += 1
        except Exception:  # noqa: BLE001 — isolado pelo savepoint; os demais seguem
            _logger.exception("Autoatendimento: a selfie não saiu da foto do contato %s",
                              contato.id)
    if contatos:
        _logger.info("Autoatendimento: selfie retirada da foto de %s contato(s) (LGPD; a selfie "
                     "continua no pedido, para a conferência).", limpos)
