# -*- coding: utf-8 -*-
"""A FÁBRICA do TERMO dos testes (obra ARQ, F2, 15/12/2026) — dono: `gz_contratos_clinica`.

O termo "como o `gz_sign` deixa" (o `gz.contrato` do vínculo com o pedido de assinatura concluído,
o PDF final e o SHA-256 dele) era montado à mão em sete lugares de dois módulos
(`gz_clinica_adesao/tests/termo_assinado.py`, `test_conferencia._Cenario._termo`,
`test_g1_assinados._assinado`, e aqui `test_termos_publico._termo`,
`test_pagina_multiunidade._termo`, `test_pagina_abas`…). Agora é `termo(...)`; a família vem da
fábrica do `gz_clinica` e ganha aqui o termo assinado (`familia(..., termo_assinado=True)`).

Uso::

    from odoo.addons.gz_contratos_clinica.tests import fabrica as fabrica_termo

    contrato = fabrica_termo.termo(vinculo, "inclusao", dependentes=vinculos_deps)
    fam = fabrica_termo.familia(env, n_dependentes=1, termo_assinado=True)   # fam.termo

Módulo auxiliar (fora do `tests/__init__.py`).
"""
import base64
import hashlib
import secrets

from odoo import fields

from odoo.addons.gz_clinica.tests import fabrica as fabrica_familia
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

def pdf_final(rotulo="termo assinado"):
    """Um PDF final único (o `gz_sign` grava o hash dele)."""
    return b"%PDF-1.4\n% " + rotulo.encode() + b" " + secrets.token_hex(16).encode() + b"\n%%EOF\n"


def termo(vinculo, evento="adesao", empresa=None, dependentes=None, estado="assinado",
          quando=None, efeito=None, com_pdf=None, tipo=None, original=None, final=None,
          pdfs=None, sistema=False):
    """O termo (`gz.contrato`) do `vinculo` (titular), como o `gz_sign` o deixa.

    * `evento`: o tipo do termo (`gz_contratos_clinica.tipo_termo_<evento>`), ou `tipo` (registro).
    * `empresa`: a unidade (padrão: a do ambiente). `dependentes`: os vínculos que o termo cobre.
    * `estado="assinado"`: pedido de assinatura `assinado`, com o PDF final e o hash; outro estado
      (`em_assinatura`): pedido `enviado`, sem PDF final (`com_pdf=True` põe o PDF mesmo assim;
      `com_pdf=False` tira o PDF e o hash do assinado).
    * `quando`: a data da assinatura (padrão: agora no assinado; `False` nos outros). `efeito`:
      o `efeito_estado` (só grava se vier). `original`/`final`: os PDFs (padrão: únicos).
    * `pdfs`: dicionário onde guardar `{id do termo: bytes do PDF}` (o que o teste confere).
    * `sistema=True`: grava com a marca do servidor (`gz_termos_desligados`) e sem rastreio, como
      a assinatura de verdade (o `env` é o do `vinculo`)."""
    env = vinculo.env
    if sistema:
        env = env(context=dict(env.context, gz_termos_desligados=marca_do_servidor(),
                               tracking_disable=True))
    empresa = empresa or env.company
    assinado = estado == "assinado"
    com_pdf = assinado if com_pdf is None else com_pdf
    tipo = tipo or env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)
    contrato = env["gz.contrato"].create({
        "tipo_id": tipo.id, "company_id": empresa.id, "vinculo_id": vinculo.id,
        "dependente_vinculo_ids": [(6, 0, dependentes.ids)] if dependentes else False})
    final = final or pdf_final()
    original = original or pdf_final("termo para assinar")
    pedido = env["gz.sign.request"].create({
        "documento": base64.b64encode(original), "documento_nome": "termo.pdf",
        "company_id": empresa.id, "res_model": "gz.contrato", "res_id": contrato.id,
        "state": "assinado" if assinado else "enviado",
        "documento_assinado": base64.b64encode(final) if com_pdf else False,
        "documento_assinado_nome": "assinado_%s.pdf" % contrato.id if assinado or com_pdf
        else False,
        "documento_assinado_hash": hashlib.sha256(final).hexdigest() if com_pdf else False,
        "codigo_verificacao": secrets.token_urlsafe(9)})
    valores = {"estado": estado, "request_id": pedido.id,
               "data_assinatura": quando if quando is not None else (
                   fields.Datetime.now() if assinado else False)}
    if efeito:
        valores["efeito_estado"] = efeito
    contrato.with_context(gz_contrato_interno=True).write(valores)
    if pdfs is not None:
        pdfs[contrato.id] = final if com_pdf else original
    return contrato


def familia(env, termo_assinado=True, evento="adesao", **kw):
    """A família da fábrica do `gz_clinica` (`fabrica.familia`, os mesmos parâmetros) com o termo
    ASSINADO do titular cobrindo os dependentes (`termo_assinado=False`: sem termo). O termo fica
    em `familia.termo` (vazio sem ele)."""
    fam = fabrica_familia.familia(env, **kw)
    contrato = env["gz.contrato"]
    if termo_assinado:
        empresa = fam.convenio.convenio_company_id or env.company
        contrato = termo(fam.vinculo, evento, empresa=empresa,
                         dependentes=fam.vinculos_dependentes, sistema=True)
    return FamiliaComTermo(fam, contrato)


class FamiliaComTermo(fabrica_familia.Familia):
    """A `Familia` do `gz_clinica` com o `termo` (o `gz.contrato`)."""

    __slots__ = ("termo",)

    def __init__(self, fam, contrato):
        super().__init__(fam.convenio, fam.plano, fam.vinculo, fam.vinculos_dependentes)
        self.termo = contrato
