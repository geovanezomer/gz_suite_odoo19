# -*- coding: utf-8 -*-
"""Sanidade do nome técnico do módulo.

O módulo se chamava whatsapp_launch_manager e virou whatsapp_mkt. O
rename é o tipo de mudança que passa em revisão e quebra na carga:
import cruzado, depends ou xmlid apontando para o nome antigo não dá
erro de sintaxe — só falha quando o Odoo tenta resolver.

Estes testes varrem a base inteira, e não só este módulo, porque o
resíduo perigoso mora nos módulos que CONSOMEM este. Se um deles voltar
a citar o nome antigo — por cópia de código antigo, por merge, por
qualquer motivo — a suíte acusa antes do deploy.
"""
import ast
import pathlib

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

NOME_ANTIGO = "whatsapp_launch_manager"
NOME_ATUAL = "whatsapp_mkt"


@tagged("post_install", "-at_install", "gz_rename")
class TestNomeModulo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Raiz dos addons próprios: o diretório que contém este módulo.
        cls.raiz = pathlib.Path(get_module_path(NOME_ATUAL)).parent

    def _arquivos(self, *sufixos):
        for f in self.raiz.rglob("*"):
            if f.is_file() and f.suffix in sufixos and "__pycache__" not in str(f):
                yield f

    # ── O módulo existe com o nome novo ───────────────────────────────

    def test_modulo_instalado_com_nome_novo(self):
        modulo = self.env["ir.module.module"].search(
            [("name", "=", NOME_ATUAL)], limit=1)
        self.assertTrue(modulo, "whatsapp_mkt não está na lista de módulos")
        self.assertEqual(modulo.state, "installed")

    def test_nome_antigo_nao_existe_mais(self):
        antigo = self.env["ir.module.module"].search(
            [("name", "=", NOME_ANTIGO), ("state", "=", "installed")])
        self.assertFalse(
            antigo, "o módulo antigo continua instalado — desinstale antes")

    # ── Nenhum resíduo no código ──────────────────────────────────────

    def test_sem_referencia_ao_nome_antigo(self):
        """Varre .py, .xml e .csv de TODOS os módulos da árvore.

        Este arquivo é excluído da varredura porque contém o nome antigo
        por necessidade — é a constante que se procura. Sem a exclusão o
        teste falharia sobre si mesmo, que é o tipo de defeito que faz
        alguém desativar a verificação em vez de corrigi-la.
        """
        # Excluídos: este arquivo e os testes de consolidação. Todos
        # contêm o nome antigo por NECESSIDADE — é o que eles procuram.
        # A primeira versão excluía só a si mesma, e a base limpa acusou
        # o test_fusao_rh, que lista os módulos extintos. Teste que
        # reprova outro teste correto é ruído que leva alguém a desligar
        # a verificação.
        proprio = pathlib.Path(__file__).resolve()
        residuos = []
        for f in self._arquivos(".py", ".xml", ".csv"):
            if f.resolve() == proprio or f.name.startswith("test_fusao"):
                continue
            try:
                conteudo = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if NOME_ANTIGO in conteudo:
                residuos.append(str(f.relative_to(self.raiz)))
        self.assertFalse(
            residuos,
            "referências ao nome antigo: %s" % ", ".join(residuos))

    def test_imports_cruzados_resolvem(self):
        """Import de módulo irmão que aponta para arquivo inexistente só
        falha na carga do Odoo — aqui falha no teste."""
        quebrados = []
        for f in self._arquivos(".py"):
            try:
                tree = ast.parse(f.read_text(encoding="utf-8"))
            except (SyntaxError, OSError):
                continue
            for no in ast.walk(tree):
                if not isinstance(no, ast.ImportFrom) or not no.module:
                    continue
                if NOME_ATUAL not in no.module:
                    continue
                caminho = no.module[len("odoo.addons."):].replace(".", "/")
                alvo = self.raiz / (caminho + ".py")
                # `from odoo.addons.whatsapp_mkt.models import wl_provider` importa do PACOTE
                # (`models/__init__.py`), não de um `models.py` (pacote 0811n: era falso positivo).
                pacote = self.raiz / caminho / "__init__.py"
                if not alvo.exists() and not pacote.exists():
                    quebrados.append("%s:%s → %s" % (
                        f.relative_to(self.raiz), no.lineno, no.module))
        self.assertFalse(quebrados, "imports quebrados: %s" % quebrados)

    # ── Dependências declaradas ───────────────────────────────────────

    def test_dependentes_apontam_para_o_nome_novo(self):
        """Um depends errado impede a INSTALAÇÃO do dependente, não
        deste módulo — por isso a checagem olha para fora."""
        dependentes = self.env["ir.module.module"].search([
            ("state", "=", "installed"),
            ("name", "like", "gz_"),
        ])
        for modulo in dependentes:
            caminho = get_module_path(modulo.name)
            if not caminho:
                continue
            manifesto = pathlib.Path(caminho) / "__manifest__.py"
            if not manifesto.exists():
                continue
            self.assertNotIn(
                NOME_ANTIGO, manifesto.read_text(encoding="utf-8"),
                "%s ainda cita o nome antigo no manifesto" % modulo.name)

    # ── Os símbolos que os outros módulos consomem ────────────────────

    def test_api_publica_do_provider_preservada(self):
        """get_provider e WlProviderError são o contrato que cinco
        módulos consomem. Renomear o pacote não pode movê-los."""
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            WlProviderError, get_provider)
        self.assertTrue(callable(get_provider))
        self.assertTrue(issubclass(WlProviderError, Exception))

    def test_modelos_wl_continuam_registrados(self):
        """Os modelos NÃO foram renomeados de propósito: mexer em 17
        tabelas e suas chaves estrangeiras teria ganho cosmético."""
        for modelo in ("wl.campaign", "wl.sequence", "wl.message.template",
                       "wl.recipient.list", "wl.consent"):
            self.assertIn(modelo, self.env,
                          "o modelo %s sumiu no rename" % modelo)
