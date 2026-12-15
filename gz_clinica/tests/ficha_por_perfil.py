# -*- coding: utf-8 -*-
"""Abrir um formulário como o navegador abre — para os testes por perfil (FJ1, 20/10/2026).

O que o cliente web do Odoo 19 faz ao abrir a ficha de um registro existente:

1. ``get_views([(False, "form")])`` como o usuário — o servidor já tira do ``arch`` os nós com
   ``groups=`` que ele não tem e embute a lista dos x2many visíveis
   (``ir.ui.view._postprocess_tag_field`` / ``_get_x2many_missing_view_archs``);
2. ``web_read(especificação)`` com os campos desse ``arch``: todos os ``<field>`` do nível de cima
   (inclusive os ``invisible``); many2one com ``display_name``; x2many com os campos da lista
   embutida (``addons/web/models/models.py``, ``web_read``).

Um campo da ficha que o perfil não pode ler (modelo sem ACL para ele, campo com ``groups`` no
modelo relacionado, compute que lê o que ele não lê) derruba a abertura INTEIRA com "Access Error
— Failed to read field …". :func:`campos_que_quebram` lê a ficha toda e, se falhar, campo a campo,
e devolve TODOS os que quebram — é o que o teste mostra quando vermelho.

Não é teste (não começa por ``test_``): é a ferramenta dos testes ``test_fj1_ficha_por_perfil``.
"""
from lxml import etree

from odoo.exceptions import AccessError

#: Os tipos de visão que o cliente usa para mostrar um x2many dentro do formulário (desktop).
_SUBVISOES = ("list", "kanban")


def _campos_do_nivel(no):
    """Os ``<field>`` diretamente deste nível (não os de dentro de uma subvisão de x2many)."""
    nivel = no.xpath("count(ancestor-or-self::field)")
    return no.xpath(".//field[count(ancestor::field) = %d]" % nivel)


def especificacao(no, campos_do_modelo, modelos):
    """A especificação de ``web_read`` que o cliente monta para os campos de ``no``.

    ``campos_do_modelo``: ``get_views()["models"][modelo]["fields"]``; ``modelos``: o
    ``get_views()["models"]`` inteiro (para as subvisões).
    """
    spec = {}
    for campo in _campos_do_nivel(no):
        nome = campo.get("name")
        info = campos_do_modelo.get(nome)
        if not info:
            continue
        tipo = info.get("type")
        if tipo in ("many2one", "reference"):
            spec[nome] = {"fields": {"display_name": {}}}
        elif tipo in ("one2many", "many2many"):
            modos = (campo.get("mode") or "list").split(",")
            sub = None
            for modo in modos + list(_SUBVISOES):
                achados = campo.xpath("./%s" % modo)
                if achados:
                    sub = achados[0]
                    break
            if sub is not None:
                comodelo = info.get("relation")
                sub_spec = especificacao(
                    sub, modelos.get(comodelo, {}).get("fields", {}), modelos)
                spec[nome] = {"fields": sub_spec, "limit": 40}
            else:
                # many2many_tags e afins: o cliente lê o rótulo.
                spec[nome] = {"fields": {"display_name": {}}}
        else:
            spec.setdefault(nome, {})
    return spec


def abrir_como_navegador(registro, tipo_visao="form"):
    """``get_views`` + a especificação do ``arch`` (no ambiente do registro, isto é, do usuário)."""
    visoes = registro.get_views([(False, tipo_visao)])
    arch = etree.fromstring(visoes["views"][tipo_visao]["arch"])
    modelos = visoes["models"]
    return especificacao(arch, modelos[registro._name]["fields"], modelos)


def campos_que_quebram(registro, tipo_visao="form"):
    """``{campo: mensagem}`` dos campos da ficha que dão AccessError para o usuário do registro.

    Vazio = a ficha abre. Lê primeiro a ficha inteira (como o navegador); se falhar, lê campo a
    campo para nomear todos — não só o primeiro que o Odoo encontra.
    """
    spec = abrir_como_navegador(registro, tipo_visao)
    try:
        registro.web_read(spec)
        return {}
    except AccessError:
        pass
    quebram = {}
    for nome, sub in spec.items():
        registro.env.invalidate_all()
        try:
            registro.web_read({nome: sub})
        except AccessError as erro:
            quebram[nome] = str(erro).splitlines()[0][:300]
    if not quebram:
        # Inteira falha mas nenhum campo sozinho: registra como tal (não esconde o defeito).
        quebram["(ficha inteira)"] = "AccessError só na leitura conjunta"
    registro.env.invalidate_all()
    return quebram
