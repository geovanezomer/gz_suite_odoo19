# -*- coding: utf-8 -*-
"""Semeia o allow-list do MCP em base já instalada.

AUDITORIA DAS MIGRAÇÕES (07/09/2026) — CORREÇÃO DE DOCUMENTAÇÃO.

Este arquivo dizia:

    "Migra a folha antiga (campo salario_liquido fixo) para a nova
     estrutura com linhas. Se o campo antigo tinha valor, cria uma
     linha de 'Outro desconto' com a diferença bruto − líquido."

**Isso nunca foi implementado.** O código é byte a byte igual ao da
migração 19.0.18.0.0: chama o `post_init_hook` e mais nada. Quem
lesse o arquivo — inclusive numa auditoria — concluiria que a
conversão dos dados antigos aconteceu, e ela não aconteceu.

O comentário que mente sobre o código é pior do que comentário
nenhum: o segundo faz o leitor ir conferir; o primeiro o convence a
não conferir.

CONSEQUÊNCIA PRÁTICA: base que passou pela 19.0.0 vinda de versão
anterior ficou com as folhas antigas SEM a linha de desconto que
explicaria a diferença entre bruto e líquido. Não corrijo isso aqui
de propósito: seria alteração retroativa em folha fechada, que pode
já ter sido acertada à mão, e migração não é lugar de adivinhar.

COMO CONFERIR, se a dúvida existir nesta base:

    SELECT id, competencia, salario_bruto, salario_liquido
      FROM gz_rh_folha f
     WHERE salario_liquido > 0
       AND salario_bruto > salario_liquido
       AND NOT EXISTS (SELECT 1 FROM gz_rh_folha_desconto d
                        WHERE d.folha_id = f.id);

Linhas devolvidas são folhas com diferença não explicada por
desconto. Se vierem em quantidade, a decisão é do RH com a
contabilidade — não do sistema.

CONSOLIDAÇÃO (08/09/2026): existia uma 19.0.18.0.0 com código byte a
byte igual a este. Duas pastas rodando o mesmo hook para toda base
vinda de antes da 18 — trabalho dobrado sem ganho. Ficou só esta, que
é a de maior versão e a que carrega a documentação acima; base abaixo
de 18.0.0 passa por ela do mesmo jeito.

O que este arquivo faz de fato: o `post_init_hook` só roda na
instalação; quem já tem o módulo e faz `-u` não passaria por ele, e a
contabilidade continuaria sem conseguir lançar a folha pelo MCP.
Idempotente — o hook respeita o que já existe.
"""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.gz_rh_clts_pjs.hooks import post_init_hook
    post_init_hook(env)
