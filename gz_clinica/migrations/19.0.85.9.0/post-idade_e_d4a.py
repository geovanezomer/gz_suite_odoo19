# -*- coding: utf-8 -*-
"""Obra 0512 (frente NÚCLEO): o que sai da regra do dependente.

* N2 (Q48 do dono): a rotina diária "GZ Convênio: idade máxima de dependentes"
  (`cron_gz_idade_dependentes`) sai — o método que ela chamava não existe mais. Removida aqui (com a
  ação de servidor dela), como a `post-45-cron_falta.py` da 19.0.84.0.0; o fim da atualização faria
  o mesmo, esta fica explícita e inerte quando o registro já não existe.
* Os campos `idade_max_dependente`/`acao_idade` do plano e `gz_saida_dependente_pelo_proprio` da
  unidade saem do modelo, e o Odoo APAGA as colunas no fim da atualização (RA-7/REV-3, correção 2
  da obra 0512: `ir_model._process_end` → `unlink` do campo → `_drop_column`, `ALTER TABLE … DROP
  COLUMN`). Esta pós-migração roda ANTES disso e deixa no log o que havia: na conferência de 05/12
  os 6 planos tinham 0 e as cinco unidades, a chave desligada — se não for assim nesta base, o log
  avisa (o valor só fica no log). Campo que sai com dado de verdade pede a cópia antes, numa
  `pre-` (tabela de arquivo).
Idempotente.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def _coluna(cr, tabela, coluna):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
               (tabela, coluna))
    return bool(cr.fetchone())


def remover_rotina(env):
    """Remove a rotina da idade máxima (e a ação de servidor dela). Devolve True se removeu."""
    cron = env.ref("gz_clinica.cron_gz_idade_dependentes", raise_if_not_found=False)
    if not cron:
        return False
    acao = cron.ir_actions_server_id
    cron.unlink()
    if acao.exists():
        acao.unlink()
    _logger.info("gz_clinica (obra 0512): rotina cron_gz_idade_dependentes removida.")
    return True


def registrar_o_que_havia(cr):
    """Loga os planos com idade máxima e as unidades com a D4a ligada (deveriam ser zero)."""
    if _coluna(cr, "gz_clinica_plano_comercial", "idade_max_dependente"):
        cr.execute("SELECT id, name, idade_max_dependente FROM gz_clinica_plano_comercial "
                   "WHERE idade_max_dependente > 0")
        for plano_id, nome, idade in cr.fetchall():
            _logger.warning("gz_clinica (obra 0512): o plano %s (%s) tinha idade máxima %s — a "
                            "regra saiu do sistema; a coluna é apagada no fim da atualização (o "
                            "valor fica só neste log).", plano_id, nome, idade)
    if _coluna(cr, "res_company", "gz_saida_dependente_pelo_proprio"):
        cr.execute("SELECT id, name FROM res_company WHERE gz_saida_dependente_pelo_proprio")
        for empresa_id, nome in cr.fetchall():
            _logger.warning("gz_clinica (obra 0512): a unidade %s (%s) tinha a D4a ligada — a "
                            "chave saiu (Q49: o dependente adulto assina a própria saída "
                            "sempre).", empresa_id, nome)


def migrate(cr, version):
    if not version:
        return
    remover_rotina(api.Environment(cr, SUPERUSER_ID, {}))
    registrar_o_que_havia(cr)
