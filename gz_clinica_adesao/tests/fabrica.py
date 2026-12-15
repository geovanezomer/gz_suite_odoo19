# -*- coding: utf-8 -*-
"""A FÁBRICA do PEDIDO DE ADESÃO dos testes (obra ARQ, F2, 15/12/2026) — dono: `gz_clinica_adesao`.

O pedido "como o envio deixa" (dependentes AGUARDANDO aprovação pela primitiva da inclusão, o termo
já assinado, as linhas do pedido) morava em `test_conferencia._Cenario._pedido`, e o termo assinado
do pedido em `termo_assinado.py`. Correção 1 da obra 0512 (Q59): o "Aprovar" exige o termo assinado
em todo canal — a regra que fez remendar dezenas de testes. Aqui fica o jeito único:

* `pedido(...)`: o pedido em qualquer estado, com ou sem termo;
* `termo_do_pedido(pedido)` / `simular_termo_assinado(pedido)`: o termo assinado de um pedido já
  montado (o termo é o da fábrica do `gz_contratos_clinica`);
* `pedido_aprovado(...)`: o pedido levado ao "Aprovar" pelo caminho de verdade (`action_aprovar`).

A família (convênio, titular, vínculo) vem da fábrica do `gz_clinica`.
Módulo auxiliar (fora do `tests/__init__.py`).
"""
from dateutil.relativedelta import relativedelta

from odoo import fields

from odoo.addons.gz_clinica.tests import fabrica as fabrica_familia
from odoo.addons.gz_contratos_clinica.tests import fabrica as fabrica_termo

from ..models.adesao import so_digitos

#: a idade padrão do dependente que o site manda (criança)
IDADE_DEPENDENTE = 8


def pessoa_do_pedido(nome, cpf, idade=IDADE_DEPENDENTE, sexo="F"):
    """Um dependente como o formulário do site o manda (o dicionário da primitiva da inclusão)."""
    return {"nome": nome, "data_nascimento": fields.Date.today() - relativedelta(years=idade),
            "sexo": sexo, "cpf": cpf}


def pedido(vinculo, empresa, pessoas=(), termo="padrao", estado="pendente", pdfs=None,
           titular=None):
    """O pedido de INCLUSÃO do titular de `vinculo` na `empresa`, como o envio deixa.

    `pessoas`: os dependentes (`pessoa_do_pedido`), incluídos AGUARDANDO aprovação (inativos) pela
    primitiva da inclusão. `termo`: "assinado", "em_assinatura" ou `None` (sem termo); o padrão
    ("padrao") é assinado na conferência (`estado="pendente"`, Q59) e sem termo nos outros. O termo
    nasce ANTES do pedido, para os ganchos da assinatura não mexerem nele. `pdfs`: ver
    `fabrica_termo.termo`. `titular`: a pessoa do pedido (padrão: a do `vinculo`)."""
    if termo == "padrao":
        termo = "assinado" if estado == "pendente" else None
    env = vinculo.env
    titular = titular or vinculo.paciente_id
    vinculos = fabrica_familia.incluir(vinculo, pessoas, ativo=False) if pessoas else \
        env["gz.clinica.paciente.convenio"]
    contratos = env["gz.contrato"]
    if termo:
        contratos = fabrica_termo.termo(vinculo, "inclusao", empresa=empresa,
                                        dependentes=vinculos, estado=termo, pdfs=pdfs,
                                        sistema=True)
    agora = fields.Datetime.now()
    novo = env["gz.clinica.adesao"].sudo().create({
        "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
        "convenio_id": vinculo.convenio_id.id, "company_id": empresa.id,
        "cpf": so_digitos(titular.vat), "celular": so_digitos(titular.phone)[-11:],
        "estado": "identificada", "identificada_em": agora})
    env["gz.clinica.adesao.dependente"].sudo().create([{
        "adesao_id": novo.id, "nome": p["nome"], "cpf": so_digitos(p["cpf"]),
        "data_nascimento": p["data_nascimento"], "sexo": "F", "parentesco": "filho",
        "situacao": "aguardando", "partner_id": v.paciente_id.id, "vinculo_id": v.id}
        for p, v in zip(pessoas, vinculos)])
    novo.write({"vinculo_ids": [(6, 0, vinculos.ids)], "estado": estado,
                "enviada_em": agora, "aceite_em": agora,
                "contrato_id": contratos[:1].id or False,
                "termo_ids": [(6, 0, contratos.ids)]})
    return novo


def termo_do_pedido(pedido_feito):
    """Cria e devolve o termo ASSINADO deste pedido (tipo adesão no cadastro, inclusão no resto),
    do titular do pedido, cobrindo os vínculos dos dependentes dele (com a marca do servidor)."""
    pedido_feito = pedido_feito.sudo()
    titular = pedido_feito.titular_vinculo_id
    return fabrica_termo.termo(
        titular, "adesao" if pedido_feito.tipo == "cadastro" else "inclusao",
        empresa=pedido_feito.company_id, dependentes=pedido_feito.vinculo_ids - titular,
        sistema=True)


def simular_termo_assinado(pedido_feito):
    """O pedido na conferência com o termo ASSINADO (o principal e a lista de termos). Correção 1
    da obra 0512 (Q59): os testes que "simulavam o termo assinado (ou dispensado)" tirando o termo
    do pedido (`contrato_id: False`) põem nele um termo assinado."""
    termo = termo_do_pedido(pedido_feito)
    pedido_feito.sudo().write({"estado": "pendente", "contrato_id": termo.id,
                               "termo_ids": [(6, 0, termo.ids)]})
    return termo


def pedido_aprovado(vinculo, empresa, pessoas=(), usuario=None):
    """O pedido na conferência, com o termo assinado, APROVADO pelo "Aprovar" de verdade
    (`action_aprovar`, como `usuario` — padrão: o do `vinculo.env`)."""
    feito = pedido(vinculo, empresa, pessoas)
    (feito.with_user(usuario) if usuario else feito).action_aprovar()
    return feito

