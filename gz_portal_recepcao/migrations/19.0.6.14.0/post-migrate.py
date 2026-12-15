# -*- coding: utf-8 -*-
"""19.0.6.14.0 — obra 0811, item 8 (Q6; BUG-03 passo 4): o e-mail digitado no "Editar contrato".

Até a 19.0.6.13.0, o e-mail digitado no Editar ia para o termo aditivo (`gz_aditivo_dados`), para
a parte contratante e para o signatário de TODO termo do envio: a cópia assinada (e o código, na
página do `gz_sign`) iam a um e-mail não provado e, na assinatura, o aditivo gravava esse e-mail no
cadastro. Agora o Editar usa sempre o e-mail do cadastro (trocar e-mail é o "Atualizar contato"),
e o núcleo tira o e-mail da lista do aditivo (`CAMPOS_TITULAR_ADITIVO`).

Aqui, nos termos AINDA NÃO ASSINADOS: tira a chave `email` dos dados e do resumo do aditivo (sem
isso o efeito falharia na assinatura), volta a parte e o signatário do titular ao e-mail do
cadastro e deixa nota + atividade "chame para o Atualizar contato" em cada aditivo. Os já
assinados só são contados (o efeito já gravou o e-mail no cadastro: revisar um a um).
Contagem antes/depois no log (`models/migracao_0811.py`, `email_fora_dos_aditivos`). Faça o
backup antes do `-u` (procedimento de sempre).
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_portal_recepcao.models.migracao_0811 import email_fora_dos_aditivos

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    saida = email_fora_dos_aditivos(env)
    _logger.info("gz_portal_recepcao 19.0.6.14.0 (item 8): %s", saida)
