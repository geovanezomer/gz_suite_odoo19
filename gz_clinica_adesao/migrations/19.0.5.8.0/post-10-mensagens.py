# -*- coding: utf-8 -*-
"""19.0.5.8.0 — mensagens do autoatendimento (AD1M; decisao_admin §2.3, §4.3, §4.7).

1. Garante as mensagens de toda unidade: um registro por momento (os 17 de `MOMENTOS`), com o
   texto vazio (= o padrão do código). A carga de `data/dados.xml` já fez isto antes desta etapa;
   aqui só cobre o que faltar.
2. Copia os três textos antigos da empresa (convite e "parou no meio") para o momento novo SÓ SE
   forem diferentes do padrão e válidos para o momento. Inválido: loga e fica o padrão. Os campos
   antigos ficam como estão (obsoletos por uma versão).
3. Converte os avisos legados em fila, sem enviar nada:
   * `aviso_titular` (texto com o link pessoal EM CLARO, R2) → envio `recebido` com a chave
     `recebido:legado`, ao associado, só em pedido em andamento; o link é gerado no envio;
   * `aviso_whatsapp` → envio `resp_conferir` (chave `resp_conferir:legado`) a cada responsável
     da unidade, com o texto interno no `contexto`;
   * os dois campos são zerados em todo pedido (o texto antigo carrega o link).

Idempotente: o registro que já existe não é recriado nem regravado; a fila é idempotente pela
chave; os avisos zerados não voltam. A rotina da fila decide depois se cada mensagem ainda vale
(`_gz_ainda_vale`) e a manda na hora certa.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.exceptions import ValidationError
from odoo.addons.gz_clinica.models.gz_marcas import MARCA

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

#: momento novo ← campo antigo da empresa
TEXTOS_ANTIGOS = (
    ("convite", "gz_adesao_texto_convite"),
    ("retomada_inclusao", "gz_adesao_texto_recuperacao"),
    ("retomada_cadastro", "gz_adesao_texto_retomada_cadastro"),
)
ABERTOS = ("aguardando_assinatura", "pendente")


def _copiar_textos(env, empresas, mensagens, momentos):
    for empresa in empresas:
        for momento, campo in TEXTOS_ANTIGOS:
            antigo = empresa[campo] or ""
            if not antigo.strip() or antigo.strip() == momentos[momento]["texto"].strip():
                continue
            mensagem = mensagens.filtered(
                lambda m, e=empresa, mo=momento: m.company_id == e and m.momento == mo)
            if not mensagem or (mensagem.texto_whatsapp or "").strip():
                continue                                  # já copiado, ou editado na tela
            try:
                with env.cr.savepoint():
                    mensagem.texto_whatsapp = antigo
            except ValidationError as erro:
                _logger.warning("Autoatendimento (%s): o texto antigo do momento %s não foi copiado "
                                "e vale o padrão — %s", empresa.name, momento, erro)
            else:
                _logger.info("Autoatendimento (%s): texto próprio do momento %s copiado.",
                             empresa.name, momento)


def _converter_legado(env):
    Adesao = env["gz.clinica.adesao"].with_context(active_test=False)
    Envio = env["gz.clinica.adesao.envio"]
    pedidos = Adesao.search(["|", ("aviso_titular", "!=", False), ("aviso_whatsapp", "!=", False)])
    for pedido in pedidos:
        try:
            with env.cr.savepoint():
                empresa = pedido._gz_empresa()
                if pedido.aviso_titular and pedido.estado in ABERTOS:
                    Envio._gz_enfileirar(empresa, "recebido", "recebido:legado", adesao=pedido)
                if pedido.aviso_whatsapp:
                    for usuario in empresa._gz_adesao_responsaveis():
                        Envio._gz_enfileirar(empresa, "resp_conferir", "resp_conferir:legado",
                                             destinatario="responsavel", adesao=pedido,
                                             user=usuario,
                                             contexto={"texto": pedido.aviso_whatsapp.strip()})
        except Exception:  # noqa: BLE001 — isolado pelo savepoint; o aviso é zerado mesmo assim
            _logger.exception("Autoatendimento: aviso legado de %s não foi para a fila", pedido.name)
    if pedidos:
        pedidos.with_context(gz_sem_crm=MARCA).write({"aviso_titular": False, "aviso_whatsapp": False})
        _logger.info("Autoatendimento: %s pedido(s) com aviso legado convertido(s) e zerado(s).",
                     len(pedidos))


def migrate(cr, version):
    if not version:
        return
    from odoo.addons.gz_clinica_adesao.models.mensagens import MOMENTOS

    env = api.Environment(cr, SUPERUSER_ID, {})
    empresas = env["res.company"].search([])
    mensagens = empresas._gz_adesao_mensagens_garantir()
    _copiar_textos(env, empresas, mensagens, MOMENTOS)
    _converter_legado(env)
