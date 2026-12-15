# -*- coding: utf-8 -*-
"""Cada empresa sela com o próprio certificado (19/10/2026, entrega 1910a).

1. **Revalida em `sudo` cada empresa que já tem arquivo e senha do certificado** (FE2, decisão 5):
   situação, titular, validade e o CNPJ lido do certificado, pela mesma validação do botão — a regra
   nova é fechada (o certificado tem de ser do CNPJ de 14 dígitos do cadastro). Loga, por empresa,
   "certificado do CNPJ X — confere / NÃO confere com o cadastro" ou "sem CNPJ reconhecível": a FOR
   não fica sem selo às cegas.
2. Certificado com a situação "Válido" sem arquivo e com a validade no passado passa a "Vencido".
3. Registro, por empresa: quantos documentos assinados têm e não têm selo. Os já assinados NÃO
   mudam (hash e código de verificação já foram entregues); a contagem é para o dono decidir depois.
4. **Pedidos que já existem com origem passam a ser "criados pela origem"** (FE3, E2-1): o campo
   `gz_pela_origem` nasce vazio, e sem ele o aceite do vínculo, o consentimento e o espelho de ponto
   em andamento deixariam de ser avisados ao concluir. O contrato não depende disso (ele reconhece o
   pedido pelo `request_id`). Loga a contagem por modelo e os pedidos AINDA EM ABERTO de origens sem
   `request_id` (para conferir que são do fluxo delas: antes desta versão, um pedido avulso podia
   apontar para qualquer documento).
"""
import logging

from odoo import SUPERUSER_ID, api, fields

_logger = logging.getLogger(__name__)
PREFIXO = "GZ Sign 19.0.6.14.0"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Empresa = env["res.company"].with_context(active_test=False)
    for empresa in Empresa.search([], order="id"):
        tem_arquivo = bool(empresa.with_context(bin_size=True).gz_cert_arquivo)
        if not tem_arquivo:
            if empresa.gz_cert_estado == "valido" and empresa.gz_cert_validade and \
                    empresa.gz_cert_validade <= fields.Datetime.now():
                empresa.write({"gz_cert_estado": "vencido", "gz_cert_mensagem":
                               "Venceu em %s — envie o certificado novo." % (
                                   empresa._gz_sign_data_local(empresa.gz_cert_validade)
                                   .strftime("%d/%m/%Y"))})
            continue
        antes = empresa.gz_cert_estado
        try:
            with cr.savepoint():
                empresa.action_gz_validar_certificado()
        except Exception as erro:  # noqa: BLE001 — uma empresa não derruba a migração
            _logger.warning("%s: %s (id %s) — a revalidação do certificado falhou: %s",
                            PREFIXO, empresa.name, empresa.id, erro)
            continue
        _logger.warning(
            "%s: %s (id %s) — revalidado: %s; situação %s → %s (%s); titular %s; válido até %s; "
            "sela de agora em diante: %s.", PREFIXO, empresa.name, empresa.id,
            empresa._gz_cert_conferencia_texto() or "sem certificado", antes,
            empresa.gz_cert_estado, empresa.gz_cert_mensagem or "-",
            empresa.gz_cert_titular or "-", empresa.gz_cert_validade or "-",
            "sim" if empresa._gz_certificado_valido() else "NÃO")
    cr.execute("""
        SELECT company_id,
               COUNT(*) FILTER (WHERE selado),
               COUNT(*) FILTER (WHERE NOT COALESCE(selado, FALSE))
          FROM gz_sign_request
         WHERE state = 'assinado'
         GROUP BY company_id
    """)
    contagem = {linha[0]: (linha[1], linha[2]) for linha in cr.fetchall()}
    for empresa in Empresa.search([], order="id"):
        com, sem = contagem.pop(empresa.id, (0, 0))
        _logger.info(
            "%s: %s (id %s) — certificado %s%s; sela de agora em diante: %s; "
            "assinados até aqui: %s com selo, %s sem selo (não mudam).",
            PREFIXO, empresa.name, empresa.id, empresa.gz_cert_estado,
            (" até %s" % empresa.gz_cert_validade) if empresa.gz_cert_validade else "",
            "sim" if empresa._gz_certificado_valido() else "NÃO (sem certificado válido)",
            com, sem)
    for empresa_id, (com, sem) in contagem.items():
        _logger.info("%s: pedidos sem empresa (%s) — assinados: %s com selo, %s sem selo.",
                     PREFIXO, empresa_id, com, sem)
    _marcar_pedidos_da_origem(env)


def _marcar_pedidos_da_origem(env):
    cr = env.cr
    cr.execute("""
        UPDATE gz_sign_request SET gz_pela_origem = TRUE
         WHERE COALESCE(res_model, '') <> '' AND COALESCE(res_id, 0) <> 0
           AND gz_pela_origem IS NOT TRUE
     RETURNING id, res_model, state
    """)
    marcados = cr.fetchall()
    por_modelo = {}
    for _id, modelo, _estado in marcados:
        por_modelo[modelo] = por_modelo.get(modelo, 0) + 1
    _logger.warning("%s: pedidos com origem marcados como \"criados pela origem\" (FE3): %s.",
                    PREFIXO, ", ".join("%s %s" % (m, n) for m, n in sorted(por_modelo.items()))
                    or "nenhum")
    Pedido = env["gz.sign.request"]
    for modelo in sorted(por_modelo):
        campo = env[modelo]._fields.get("request_id") if modelo in env else None
        if campo is not None and campo.type == "many2one" and \
                campo.comodel_name == "gz.sign.request":
            continue                      # o contrato reconhece o pedido pelo `request_id`
        abertos = Pedido.browse([i for i, m, e in marcados
                                 if m == modelo and e in ("rascunho", "enviado", "vencido")])
        if abertos:
            _logger.warning("%s: %s — %s pedido(s) em aberto marcados; confira que são do fluxo "
                            "do documento: %s.", PREFIXO, modelo, len(abertos),
                            ", ".join(abertos[:50].mapped(
                                lambda p: "%s (%s,%s)" % (p.name, p.res_model, p.res_id))))
