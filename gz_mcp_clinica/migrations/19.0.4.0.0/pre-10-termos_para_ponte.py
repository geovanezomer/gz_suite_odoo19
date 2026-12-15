# -*- coding: utf-8 -*-
"""As 3 ferramentas de termos mudam para a ponte `gz_contratos_clinica_mcp`
sem apagar e recriar (decisão D17, tarefa A4 do upgrade clínico, 12/10/2026).

**Por que trocar o dono do xmlid, e não deixar o Odoo recriar.** Na
19.0.4.0.0 os registros saem do `data/gz_clinica_tools.xml`. Sem nada, o
Odoo apaga no fim desta atualização o que o XML deixou de declarar, e a
ponte cria registros novos. Apagar uma `ai.tool` leva junto, em cascata, o
consentimento configurado nela (`ai.consent.tool_id`, `ondelete='cascade'`)
e o histórico de execução (`ai.tool.log.tool_id`, idem). Trocando o
`module` do `ir_model_data` ANTES de o XML do `gz_mcp_clinica` carregar, a
limpeza do fim da atualização não os enxerga como dele, e o `<record>` da
ponte atualiza o MESMO registro (mesmo id).

**Pre, e não post.** O `post` roda depois de o XML carregar, mas a limpeza
só no fim da atualização inteira — daria certo também; o `pre` deixa claro
que a troca acontece antes de qualquer carga e não depende dessa ordem.

**Sem o `gz_contratos_clinica` instalado** a ponte não instala: transferir
deixaria três ferramentas declaradas sem handler (o código saiu daqui).
Nesse caso nada muda, e os registros saem com o resto do que o XML deixou
de declarar — o mesmo destino do módulo de termos, que já não está lá.

**A ponte não instalada nesta mesma atualização** (deploy sem
`-i gz_contratos_clinica_mcp`): os xmlids ficam com o módulo da ponte,
que a limpeza do fim da atualização não toca (só olha os módulos
carregados). Os registros esperam a instalação dela. O mesmo vale ao
contrário: a ponte, ao carregar, adota o que ainda estiver aqui
(`_gzt_adotar_ferramentas_termos`) — caso do banco que já estava na
19.0.4.0.0, em que este script não roda de novo.
"""
import logging

_logger = logging.getLogger(__name__)

PONTE = "gz_contratos_clinica_mcp"
XMLIDS = ("tool_termos_ler", "tool_termo_nova_versao", "tool_termo_publicar")


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT 1 FROM ir_module_module
         WHERE name = 'gz_contratos_clinica'
           AND state IN ('installed', 'to upgrade', 'to install')
    """)
    if not cr.fetchone():
        _logger.info(
            "gz_mcp_clinica pre-10: gz_contratos_clinica não instalado — as "
            "ferramentas de termos ficam e saem com o XML (a ponte não "
            "instala sem ele).")
        return
    cr.execute("""
        UPDATE ir_model_data d
           SET module = %s
         WHERE d.module = 'gz_mcp_clinica'
           AND d.model = 'ai.tool'
           AND d.name IN %s
           AND NOT EXISTS (SELECT 1 FROM ir_model_data o
                            WHERE o.module = %s AND o.name = d.name)
     RETURNING d.name, d.res_id
    """, (PONTE, XMLIDS, PONTE))
    movidas = sorted(cr.fetchall())
    _logger.info(
        "gz_mcp_clinica pre-10: %s ferramenta(s) de termos transferida(s) "
        "para %s com o mesmo registro: %s", len(movidas), PONTE,
        ", ".join("%s=%s" % linha for linha in movidas) or "nenhuma")
