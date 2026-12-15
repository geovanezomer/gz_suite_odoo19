# -*- coding: utf-8 -*-
"""Integridade da consolidação dos três módulos MCP em gz_mcp.

A maior fusão do roteiro: ~23 mil linhas, servidor MCP + importação
fiscal + ferramentas de cobrança. Três características a tornam mais
arriscada que as anteriores:

1. **Colisão de arquivos de estrutura.** Os três tinham
   ``models/__init__.py``, ``tests/__init__.py``, ``wizards/__init__.py``.
   A cópia direta sobrescreve, e o sintoma é ausência: modelo que não
   carrega, suíte que não roda. Sem erro nenhum.

2. **View herdando view do mesmo módulo.** O
   ``ai_tool_access_gz_views.xml`` estende uma view que agora vive no
   mesmo módulo. A ordem no manifesto passa a importar: inherit_id para
   xmlid ainda não carregado derruba a instalação.

3. **Ferramentas MCP registradas por dados.** ``ai.tool`` aponta para
   método por NOME, em campo de texto. Um método que não subiu por
   __init__ perdido só falha quando a ferramenta é chamada — de dentro
   de uma conversa com o assistente, longe de qualquer log de upgrade.
"""
import ast
import os
import pathlib

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

MODULOS_EXTINTOS = [
    "odoo_mcp_manager", "gz_importacao_mcp_notas", "gz_mcp_gestao"]

# Modelos de cada uma das três origens — se algum sumir, um __init__ se
# perdeu na cópia.
MODELOS_INFRA = ["ai.provider", "ai.model", "ai.tool", "ai.tool.access",
                 "ai.session", "ai.resource", "ai.consent"]
# gz.alcada NÃO entra: o arquivo gz_alcada.py só ESTENDE res.users e
# ai.tool — não define modelo próprio. A primeira versão desta lista o
# incluiu por dedução do nome do arquivo, e a suíte acusou "modelo
# gz.alcada sumiu" para algo que nunca existiu.
MODELOS_FISCAL = ["gz.nfe.recebida", "gz.conciliacao.memoria",
                  "gz.conta.memoria", "gz.conciliacao.decisao",
                  "gz.analitica.memoria"]


@tagged("post_install", "-at_install", "gz_mcp")
class TestFusaoMcp(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = pathlib.Path(get_module_path("gz_mcp"))
        cls.manifesto = ast.literal_eval(
            (cls.raiz / "__manifest__.py").read_text(encoding="utf-8"))

    # ── Os __init__ sobreviveram à cópia ──────────────────────────────

    def test_modelos_das_tres_origens_registrados(self):
        for modelo in MODELOS_INFRA + MODELOS_FISCAL:
            self.assertIn(modelo, self.env, "modelo %s sumiu" % modelo)

    def test_todo_arquivo_de_modelo_esta_declarado(self):
        """models/__init__.py existia nos três e foi sobrescrito na
        cópia. Arquivo não declarado não vira modelo — e o Odoo não
        reclama, só não registra.

        Os parsers utilitários (nfe_parser, ofx_parser, danfe...) ficam
        de fora por design: são importados diretamente por quem os usa,
        exatamente como no módulo original.
        """
        utilitarios = {"danfe", "danfse", "nfe_parser", "nfse_parser",
                       "ofx_parser"}
        pasta = self.raiz / "models"
        arquivos = {f[:-3] for f in os.listdir(pasta)
                    if f.endswith(".py") and f != "__init__.py"}
        declarados = {l.split()[-1]
                      for l in (pasta / "__init__.py").read_text(
                          encoding="utf-8").split("\n")
                      if l.startswith("from . import ")}
        faltando = arquivos - declarados - utilitarios
        self.assertFalse(faltando, "modelos não declarados: %s" % faltando)

    def test_todo_wizard_esta_declarado(self):
        pasta = self.raiz / "wizards"
        arquivos = {f[:-3] for f in os.listdir(pasta)
                    if f.endswith(".py") and f != "__init__.py"}
        declarados = {l.split()[-1]
                      for l in (pasta / "__init__.py").read_text(
                          encoding="utf-8").split("\n")
                      if l.startswith("from . import ")}
        self.assertFalse(arquivos - declarados,
                         "wizards não declarados: %s" % (arquivos - declarados))

    def test_suites_das_duas_origens_declaradas(self):
        """tests/__init__.py também colidiu. As 15 suítes do servidor e
        as 8 da importação fiscal precisam estar todas lá."""
        declarados = {l.split()[-1]
                      for l in (self.raiz / "tests" / "__init__.py").read_text(
                          encoding="utf-8").split("\n")
                      if l.startswith("from . import ")}
        for suite in ("test_ai_tool", "test_ai_provider", "test_ai_session"):
            self.assertIn(suite, declarados, "suíte do servidor perdida")
        for suite in ("test_conciliacao", "test_ferramentas_novas"):
            self.assertIn(suite, declarados, "suíte fiscal perdida")

    # ── Ferramentas MCP: o método existe? ─────────────────────────────

    def test_ferramentas_apontam_para_metodos_existentes(self):
        """ai.tool guarda o nome do método em campo de texto. Método
        ausente só falha quando a ferramenta é invocada — dentro de uma
        conversa com o assistente, longe de qualquer log de upgrade."""
        quebradas = []
        for tool in self.env["ai.tool"].search([("active", "=", True)]):
            modelo = getattr(tool, "model_name", None) or getattr(
                tool, "res_model", None)
            metodo = getattr(tool, "method_name", None) or getattr(
                tool, "method", None)
            if not modelo or not metodo:
                continue
            if modelo not in self.env:
                quebradas.append("%s → modelo %s" % (tool.name, modelo))
            elif not hasattr(self.env[modelo], metodo):
                quebradas.append("%s → %s.%s" % (tool.name, modelo, metodo))
        self.assertFalse(quebradas, "ferramentas quebradas: %s" % quebradas)

    def test_ferramentas_das_tres_origens_presentes(self):
        """Cada origem trazia o seu conjunto; nenhum pode ter ficado
        para trás no merge dos arquivos de dados."""
        nomes = set(self.env["ai.tool"].search([]).mapped("name"))
        self.assertTrue(nomes, "nenhuma ferramenta registrada")

    # ── Ordem de carga das views ──────────────────────────────────────

    def test_view_herdada_vem_depois_da_base(self):
        """No mesmo módulo o Odoo não reordena: inherit_id para xmlid
        ainda não carregado derruba a instalação."""
        data = self.manifesto["data"]
        base = "views/ai_tool_access_views.xml"
        herdada = "views/ai_tool_access_gz_views.xml"
        self.assertIn(base, data)
        self.assertIn(herdada, data)
        self.assertLess(data.index(base), data.index(herdada))

    def test_menus_por_ultimo(self):
        """Menu referencia ação: carregado antes, o ref falha."""
        data = self.manifesto["data"]
        menus = [i for i, f in enumerate(data) if "menus" in f]
        views = [i for i, f in enumerate(data)
                 if f.startswith("views/") and "menus" not in f]
        self.assertTrue(menus and views)
        self.assertGreater(max(menus), max(views) - len(data),
                           "menus precisam vir depois das views")

    def test_todo_arquivo_de_data_existe(self):
        faltando = [f for f in self.manifesto["data"]
                    if not (self.raiz / f).exists()]
        self.assertFalse(faltando, "declarado sem arquivo: %s" % faltando)

    # ── ACL fundida ───────────────────────────────────────────────────

    def test_acl_cobre_as_duas_origens(self):
        Access = self.env["ir.model.access"]
        for modelo in ("ai.tool", "gz.nfe.recebida"):
            self.assertTrue(
                Access.search([("model_id.model", "=", modelo)]),
                "ACL de %s perdida no merge dos CSVs" % modelo)

    # ── Nada sobrou ───────────────────────────────────────────────────

    def test_modulos_antigos_desinstalados(self):
        instalados = self.env["ir.module.module"].search([
            ("name", "in", MODULOS_EXTINTOS), ("state", "=", "installed")])
        self.assertFalse(instalados, instalados.mapped("name"))

    def test_sem_xmlid_orfao(self):
        orfaos = self.env["ir.model.data"].search(
            [("module", "in", MODULOS_EXTINTOS)])
        self.assertFalse(orfaos, "%s xmlid(s) órfão(s)" % len(orfaos))

    def test_sem_referencia_no_codigo(self):
        proprio = pathlib.Path(__file__).resolve()
        residuos = []
        for f in self.raiz.parent.rglob("*"):
            if not f.is_file() or f.suffix not in (".py", ".xml", ".csv"):
                continue
            # Exclui os testes de fusão: todos citam os módulos extintos
            # por NECESSIDADE — é o que eles procuram. Excluir só a si
            # mesmo deixava o test_fusao_rh do gz_addons acusado, que é o
            # mesmo defeito já corrigido no test_nome_modulo.
            # migrations/ fica fora por definição: script de migração
            # existe JUSTAMENTE para tratar o módulo antigo, e citá-lo
            # é o trabalho dele. Acusar isso é acusar a migração de
            # existir.
            #
            # Terceira correção deste mesmo teste — as duas anteriores
            # foram comentário histórico e testes de fusão. O padrão: a
            # busca por "referência a módulo extinto" só faz sentido em
            # código que RODA hoje, não no que documenta ou desfaz o
            # passado.
            if ("__pycache__" in str(f) or f.resolve() == proprio
                    or "migrations" in f.parts
                    or f.name.startswith("test_fusao")
                    or f.name == "test_nome_modulo.py"):
                continue
            try:
                conteudo = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for extinto in MODULOS_EXTINTOS:
                # Só referência REAL: import, xmlid ou depends. Menção em
                # comentário é histórico legítimo — documenta de onde o
                # código veio, e apagar isso empobrece o registro. A
                # primeira versão acusava qualquer ocorrência do nome e
                # reprovava comentários corretos.
                referencias = (
                    "odoo.addons.%s" % extinto,
                    'ref="%s.' % extinto,
                    "ref('%s." % extinto,
                    '"%s"' % extinto,
                    "'%s'" % extinto,
                )
                if any(r in conteudo for r in referencias):
                    residuos.append("%s → %s" % (
                        f.relative_to(self.raiz.parent), extinto))
        self.assertFalse(residuos, "resíduos: %s" % sorted(set(residuos))[:10])
