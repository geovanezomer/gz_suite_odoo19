# -*- coding: utf-8 -*-
"""ARQ-5 (pacote B, 12/11/2026): bibliotecas numa lista só e aviso no log ao subir.

Sem a biblioteca, o selo do PDF assinado, a leitura do holerite, a DANFSE local e o schema do MCP
somem em silêncio (`except ImportError`). A lista é `gz_base/bibliotecas.py` (`DA_SUITE`), a mesma
de `_deploy/requirements-gz.txt`; ao subir o servidor, cada biblioteca que falta a um módulo
INSTALADO vira um WARNING no log com o comando de instalação.

Falha na 19.0.2.5.0: `odoo.addons.gz_base.bibliotecas` não existia.
"""
import os
import pathlib
from unittest.mock import patch

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged


def _raiz():
    return pathlib.Path(get_module_path("gz_base")).parent


@tagged("post_install", "-at_install", "gz_base", "gz_b3")
class TestBibliotecas(TransactionCase):

    def test_lista_e_requirements_concordam(self):
        from odoo.addons.gz_base import bibliotecas
        arquivo = _raiz() / "_deploy" / "requirements-gz.txt"
        if not arquivo.is_file():
            self.skipTest("_deploy/ não acompanha esta instalação (só no repositório)")
        requisitos = bibliotecas.requisitos_do_arquivo(str(arquivo))
        self.assertEqual(sorted(requisito for requisito, _q, _f in bibliotecas.DA_SUITE.values()),
                         sorted(requisitos))

    def test_consumidores_existem_na_suite(self):
        from odoo.addons.gz_base import bibliotecas
        for modulo in bibliotecas.DA_SUITE:
            for consumidor in bibliotecas.consumidores(modulo):
                self.assertTrue((_raiz() / consumidor / "__manifest__.py").is_file(),
                                "%s: consumidor %s não existe" % (modulo, consumidor))

    def test_nenhuma_importacao_fora_da_lista(self):
        """Biblioteca nova entra pela porta da frente: em DA_SUITE e no requirements-gz.txt."""
        from odoo.addons.gz_base import bibliotecas, lint
        pastas = [caminho for _nome, caminho in lint.modulos_da_suite(str(_raiz()))]
        self.assertEqual(bibliotecas.importacoes_nao_declaradas(pastas), [])

    def test_instrucao_diz_o_que_instalar(self):
        from odoo.addons.gz_base import bibliotecas
        texto = bibliotecas.instrucao("pdfminer")
        self.assertIn("gz_rh_clts_pjs", texto)
        self.assertIn("pip install", texto)
        self.assertIn(bibliotecas.DA_SUITE["pdfminer"][0], texto)

    def test_aviso_no_log_so_para_modulo_instalado(self):
        """Ao subir: WARNING para a biblioteca que falta a um módulo instalado; nada para a de um
        módulo que não está instalado (o gz_base não sabe quem usa o servidor)."""
        from odoo.addons.gz_base import bibliotecas
        instalado = self.env["ir.module.module"].search([("name", "=", "gz_base")])
        self.assertEqual(instalado.state, "installed")
        lista = {
            "lib_que_falta": ("lib-que-falta==1.0", "gz_base", "o teste do aviso"),
            "lib_de_ninguem": ("lib-de-ninguem==1.0", "gz_modulo_que_nao_existe", "nada"),
        }
        with patch.object(bibliotecas, "DA_SUITE", lista), \
                patch.object(bibliotecas, "disponivel", lambda modulo, importar=False: False), \
                self.assertLogs("odoo.addons.gz_base.models.gz_extensao", "WARNING") as log:
            self.env["gz.extensivel"]._register_hook()
        texto = "\n".join(log.output)
        self.assertIn("lib_que_falta", texto)
        self.assertIn("pip install 'lib-que-falta==1.0'", texto)
        self.assertNotIn("lib_de_ninguem", texto)

    def test_sem_falta_nao_avisa(self):
        from odoo.addons.gz_base import bibliotecas
        with patch.object(bibliotecas, "disponivel", lambda modulo, importar=False: True), \
                patch("odoo.addons.gz_base.models.gz_extensao._logger.warning") as aviso:
            self.env["gz.extensivel"]._register_hook()
        aviso.assert_not_called()
        self.assertTrue(os.path.isfile(bibliotecas.__file__))
