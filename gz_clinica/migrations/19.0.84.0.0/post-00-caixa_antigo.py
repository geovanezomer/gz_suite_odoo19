# -*- coding: utf-8 -*-
"""Órfãos do caixa antigo (upgrade clínico, onda 0 — 12/10/2026).

O fechamento de caixa que vivia em `operacao_diaria.py` saiu do código: o
caixa do dia passou a ser o do módulo de caixa das unidades. Aqui saem, de
forma explícita, os registros SOLTOS que apontam para ele por nome de
modelo — histórico, seguidores, atividades e anexos —, para que nada fique
pendurado num modelo que não existe mais.

E saem as duas TABELAS. O Odoo apaga no fim do `-u` os metadados do modelo
que sumiu do código (`ir.model`, campos, restrições), mas não a tabela: o
`_drop_table` só derruba a de modelo que ainda está no registry
(`odoo/addons/base/models/ir_model.py`, `IrModel._drop_table`). Sem isto
as tabelas ficariam órfãs para sempre.

O arquivo do anexo não é apagado aqui: o registro sai e o arquivo é
marcado para a coleta de lixo do filestore (o mesmo caminho que o Odoo
usa ao remover um modelo), e só quando nenhum outro anexo o usa.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

#: Nomes TÉCNICOS dos dois modelos removidos. Escritos aqui, e só aqui:
#: a migração é o único lugar que ainda precisa deles.
MODELOS = ("gz.clinica.caixa", "gz.clinica.caixa.linha")
#: As tabelas dos dois, a linha primeiro (aponta para o caixa).
TABELAS = ("gz_clinica_caixa_linha", "gz_clinica_caixa")


def migrate(cr, version):
    if not version:
        return
    contagem = {}
    cr.execute("DELETE FROM mail_activity WHERE res_model IN %s", (MODELOS,))
    contagem["mail_activity"] = cr.rowcount
    cr.execute("DELETE FROM mail_followers WHERE res_model IN %s", (MODELOS,))
    contagem["mail_followers"] = cr.rowcount
    cr.execute("DELETE FROM mail_message WHERE model IN %s", (MODELOS,))
    contagem["mail_message"] = cr.rowcount

    # Arquivos usados SÓ por anexos destes modelos (o mesmo critério de
    # `mail/models/ir_model.py`, no `unlink` do modelo).
    cr.execute("""
        SELECT DISTINCT store_fname FROM ir_attachment
         WHERE res_model IN %s AND store_fname IS NOT NULL
        EXCEPT
        SELECT store_fname FROM ir_attachment
         WHERE (res_model IS NULL OR res_model NOT IN %s)
           AND store_fname IS NOT NULL
    """, (MODELOS, MODELOS))
    arquivos = [linha[0] for linha in cr.fetchall()]
    cr.execute("DELETE FROM ir_attachment WHERE res_model IN %s", (MODELOS,))
    contagem["ir_attachment"] = cr.rowcount
    if arquivos:
        env = api.Environment(cr, SUPERUSER_ID, {})
        anexos = env["ir.attachment"]
        for nome in arquivos:
            anexos._file_delete(nome)

    for tabela in TABELAS:
        cr.execute("SELECT to_regclass(%s)", (tabela,))
        if cr.fetchone()[0]:
            cr.execute(SQL("DROP TABLE %s CASCADE", SQL.identifier(tabela)))
            contagem["tabela %s" % tabela] = "apagada"

    _logger.info("GZ Clínica: órfãos do caixa antigo removidos — %s", contagem)
