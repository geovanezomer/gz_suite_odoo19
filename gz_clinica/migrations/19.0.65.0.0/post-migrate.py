# -*- coding: utf-8 -*-
"""Remove o que sobrou do modelo de remessa.

**Pasta 19.0.65.0.0**, não 64: o Odoo só roda a migração cuja pasta
casa com a versão do manifesto. Escrevi em 64, subi o manifesto para
65, e a migração teria sido ignorada em silêncio — o pior desfecho,
porque as tabelas ficariam órfãs sem ninguém saber.

**Apagar o arquivo Python não apaga a tabela.** O Odoo deixa
`gz_clinica_convenio_remessa` e `..._linha` no banco, mais os registros
em `ir_model`, `ir_model_fields` e `ir_model_data`.

Sem esta limpeza: a tabela fica órfã, o modelo continua aparecendo em
listas técnicas (regras de acesso, campos relacionados, ferramentas do
MCP), e quem for auditar o banco encontra um modelo que não existe mais
no código.

**Seguro porque não há dado.** Confirmado em 30/08/2026: ambiente de
testes, nenhuma remessa importada. Em produção com dados, isto seria
uma decisão diferente — e exigiria exportar antes.
"""
import logging

_logger = logging.getLogger(__name__)

MODELOS = (
    "gz.clinica.convenio.remessa.linha",
    "gz.clinica.convenio.remessa",
)


def migrate(cr, version):
    if not version:
        return

    for modelo in MODELOS:
        tabela = modelo.replace(".", "_")

        # Conta antes de apagar. Se houver dado, o log registra o que
        # foi perdido — e a informação existe para alguém questionar,
        # mesmo que a decisão já tenha sido tomada.
        cr.execute("""
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                 WHERE table_name = %s
            )
        """, (tabela,))
        if not cr.fetchone()[0]:
            continue

        cr.execute('SELECT COUNT(*) FROM "%s"' % tabela)
        registros = cr.fetchone()[0]
        if registros:
            _logger.warning(
                "GZ migração: apagando %s com %s registro(s). "
                "O modelo foi unificado em gz.clinica.uc.",
                modelo, registros)

        # Ordem: dados do modelo primeiro, depois o modelo, depois a
        # tabela. `ir_model` em cascata levaria os campos junto, mas
        # ser explícito deixa o log legível quando algo falha.
        cr.execute("""
            DELETE FROM ir_model_data
             WHERE model = 'ir.model.fields'
               AND res_id IN (
                   SELECT f.id FROM ir_model_fields f
                     JOIN ir_model m ON m.id = f.model_id
                    WHERE m.model = %s)
        """, (modelo,))
        cr.execute("""
            DELETE FROM ir_model_data
             WHERE model = 'ir.model' AND res_id IN (
                   SELECT id FROM ir_model WHERE model = %s)
        """, (modelo,))
        cr.execute("DELETE FROM ir_model WHERE model = %s", (modelo,))
        cr.execute('DROP TABLE IF EXISTS "%s" CASCADE' % tabela)
        _logger.info("GZ migração: %s removido.", modelo)

    # Views, ações e menus órfãos do módulo apagado.
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'gz_clinica'
           AND name IN ('action_convenio_remessa',
                        'action_remessa_divergencias',
                        'menu_config_remessas')
    """)
    if cr.rowcount:
        _logger.info(
            "GZ migração: %s referência(s) órfã(s) de remessa "
            "removida(s).", cr.rowcount)
