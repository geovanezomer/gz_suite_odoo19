# -*- coding: utf-8 -*-
"""ADOÇÃO POR NOME, antes de os dados carregarem (27/09/2026).

Os exames, painéis e categorias novos vêm do módulo, com identificador.
Se alguém já criou um com o MESMO NOME (à mão, ou pelo MCP), carregar os
dados DUPLICARIA — e no catálogo FALHARIA, porque o nome do exame é
único. Aqui cada registro existente sem identificador é vinculado ao do
módulo: a atualização o reconhece e não o recria (nem o sobrescreve, por
ser noupdate).
"""
import logging
import os
import re

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

ARQUIVOS = {
    "exame_catalogo_data.xml": "gz.clinica.exame.catalogo",
    "exame_painel_categoria_data.xml": "gz.clinica.exame.painel.categoria",
    "exame_painel_data.xml": "gz.clinica.exame.painel",
}
_REGISTRO = re.compile(
    r'<record id="([^"]+)" model="([^"]+)">.*?<field name="name">([^<]+)</field>', re.S)


def _registros(caminho, modelo):
    texto = open(caminho, encoding="utf-8").read()
    for xmlid, model, nome in _REGISTRO.findall(texto):
        if model == modelo:
            yield xmlid, nome.replace("&amp;", "&").strip()


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {"active_test": False})
    dados = os.path.join(os.path.dirname(__file__), "..", "..", "data")
    IMD = env["ir.model.data"]
    adotados = 0
    for arquivo, modelo in ARQUIVOS.items():
        caminho = os.path.join(dados, arquivo)
        if modelo not in env or not os.path.exists(caminho):
            continue
        Modelo = env[modelo]
        for xmlid, nome in _registros(caminho, modelo):
            if IMD.search_count([("module", "=", "gz_clinica"), ("name", "=", xmlid)]):
                continue
            achados = Modelo.search([("name", "=ilike", nome)])
            if len(achados) != 1:
                continue   # nenhum (será criado) ou ambíguo (não adivinha)
            if IMD.search_count([("model", "=", modelo), ("res_id", "=", achados.id)]):
                continue   # já pertence a outro identificador
            IMD.create({"module": "gz_clinica", "name": xmlid, "model": modelo,
                        "res_id": achados.id, "noupdate": True})
            adotados += 1
            _logger.info("GZ Clínica: '%s' (%s) adotado como %s", nome, modelo, xmlid)
    _logger.info("GZ Clínica: %s registro(s) existente(s) adotado(s) por nome.", adotados)
