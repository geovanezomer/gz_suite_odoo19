# -*- coding: utf-8 -*-
"""MCP × configurações da clínica. Rodar: --test-tags gz_mcp_clinica"""
import os
import re

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

from ..models.ai_tool_access import COM_ESCRITA, RESTRICOES


def _modulo_que_define(nome):
    """Módulo da suíte cujo código declara `_name = "<nome>"`, ou None.

    Lido no DISCO, não no registry: o módulo pode não estar instalado.
    """
    suite = os.path.dirname(get_module_path("gz_mcp_clinica"))
    padrao = re.compile(r"""_name\s*=\s*["']%s["']""" % re.escape(nome))
    for modulo in sorted(os.listdir(suite)):
        pasta = os.path.join(suite, modulo)
        if not os.path.isfile(os.path.join(pasta, "__manifest__.py")):
            continue
        for raiz, _dirs, arquivos in os.walk(pasta):
            if "__pycache__" in raiz or os.sep + "tests" in raiz:
                continue
            for arquivo in arquivos:
                if not arquivo.endswith(".py"):
                    continue
                with open(os.path.join(raiz, arquivo), encoding="utf-8",
                          errors="ignore") as fh:
                    if padrao.search(fh.read()):
                        return modulo
    return None


@tagged("post_install", "-at_install", "gz_mcp_clinica")
class TestCobertura(TransactionCase):

    def test_todo_modelo_liberado_existe(self):
        """A lista branca ignora nome inexistente em silêncio: uma
        'liberação' com nome errado não libera nada.

        12/10/2026 (A4): a lista também libera modelos de módulos de que
        o gz_mcp_clinica NÃO depende — emissão rápida, régua do WhatsApp,
        recepção; o semeador pula o ausente, de propósito. O teste exigia
        tudo instalado e falhava em todo banco sem `gz_emissao_rapida`.
        Agora: instalado, o modelo tem de estar no registry; não
        instalado, algum módulo da suíte tem de declará-lo (o nome errado
        continua acusado nos dois casos)."""
        Modulo = self.env["ir.module.module"].sudo()
        erros = []
        for nome in list(COM_ESCRITA) + list(RESTRICOES):
            if nome in self.env:
                continue
            dono = _modulo_que_define(nome)
            if not dono:
                erros.append("%s: nenhum módulo da suíte declara" % nome)
            elif Modulo.search_count([("name", "=", dono),
                                      ("state", "=", "installed")]):
                erros.append("%s: %s instalado e o modelo não existe"
                             % (nome, dono))
        self.assertFalse(erros, "Modelo inexistente:\n  %s" % "\n  ".join(erros))

    def test_cobertura_enxerga_os_itens_dentro_das_secoes(self):
        """26/09/2026: com as Configurações em seções, o método olhava só
        os filhos diretos (as seções, sem ação) e respondia 0 de 0."""
        r = self.env["ai.tool.access"].gz_clinica_cobertura()
        modelos = {i["modelo"] for i in r["cobertos"] + r["descobertos"]}
        self.assertGreaterEqual(r["total"], 10)
        self.assertIn("gz.clinica.exame.catalogo", modelos)
        self.assertIn("gz.clinica.procedimento", modelos)
