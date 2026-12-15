# -*- coding: utf-8 -*-
"""Gera `wl.webhook_secret` onde ele não existe.

**Por que uma migração, e não só a mudança no controller.** A rota
`/wl/webhook/evolution` passou a ser fail-CLOSED: sem segredo
configurado, recusa tudo. Antes ela era fail-open — aceitava qualquer
requisição enquanto o parâmetro estivesse vazio.

Numa base que já roda com o parâmetro vazio, a atualização derrubaria o
recebimento de mensagens em silêncio: a Evolution continuaria enviando, o
Odoo responderia 403, e ninguém veria — mensagem que não chega não gera
erro em lugar nenhum.

Gerar o segredo aqui não basta sozinho: a Evolution precisa reconfigurar
o webhook com a URL nova. O `_setup_evolution_webhook` faz isso quando
alguém clica em "Criar Instância", e a mensagem abaixo diz exatamente
isso a quem lê o log da atualização.

Só gera quando NÃO existe. Rotacionar um segredo em uso quebraria o
recebimento sem que ninguém tivesse pedido.
"""
import logging
import secrets

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT value FROM ir_config_parameter
         WHERE key = 'wl.webhook_secret'
    """)
    linha = cr.fetchone()
    if linha and (linha[0] or "").strip():
        _logger.info(
            "WhatsApp: `wl.webhook_secret` já configurado — mantido. A "
            "rota passa a recusar requisição sem ele.")
        return

    token = secrets.token_urlsafe(24)
    if linha:
        cr.execute("""
            UPDATE ir_config_parameter SET value = %s
             WHERE key = 'wl.webhook_secret'
        """, (token,))
    else:
        cr.execute("""
            INSERT INTO ir_config_parameter (key, value)
            VALUES ('wl.webhook_secret', %s)
        """, (token,))

    _logger.warning(
        "WhatsApp: `wl.webhook_secret` foi GERADO nesta atualização, "
        "porque a rota /wl/webhook/evolution deixou de aceitar "
        "requisição sem token. A Evolution API ainda aponta para a URL "
        "ANTIGA, sem o token — enquanto isso, as mensagens recebidas "
        "serão recusadas com 403. Reconfigure o webhook clicando em "
        "'Criar Instância' na configuração do WhatsApp, ou chame "
        "`_setup_evolution_webhook`.")
