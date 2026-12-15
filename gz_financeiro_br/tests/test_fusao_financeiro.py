# -*- coding: utf-8 -*-
"""Integridade da consolidação do fluxo e do painel em gz_financeiro_br.

As suítes migradas (test_dashboard, test_painel, test_cards_painel,
test_fluxo_recorrente) verificam a LÓGICA. Esta verifica o que só esta
fusão pode quebrar, e que nenhuma delas olharia:

- **Componentes OWL.** O nome do módulo aparece em TRÊS lugares que
  precisam casar: ``static template =`` no JS, ``t-name=`` no XML e
  ``<field name="tag">`` na view da ação. Renomear dois e esquecer o
  terceiro produz tela em branco sem erro no log do servidor — o erro
  fica no console do navegador, onde ninguém procura.

- **post_init_hook.** Os três módulos tinham hook com o MESMO nome. Só
  um sobreviveria ao merge, e os outros dois deixariam de rodar em
  silêncio: menus em inglês e painel não aplicado.

- **Ordem dos assets.** O SCSS base define variáveis que os três
  painéis usam. SCSS compila na ordem declarada; invertido, as
  variáveis não existem ainda e o estilo sai quebrado.
"""
import ast
import pathlib
import re

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

MODULOS_EXTINTOS = ["gz_fluxo_projetado", "gz_painel_financeiro"]
COMPONENTES = ["dashboard", "direto", "painel", "pendencias"]


@tagged("post_install", "-at_install", "gz_financeiro")
class TestFusaoFinanceiro(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raiz = pathlib.Path(get_module_path("gz_financeiro_br"))
        cls.manifesto = ast.literal_eval(
            (cls.raiz / "__manifest__.py").read_text(encoding="utf-8"))

    def _juntar(self, padrao, subdir):
        return "\n".join(
            p.read_text(encoding="utf-8")
            for p in (self.raiz / subdir).rglob(padrao))

    # ── Modelos ───────────────────────────────────────────────────────

    def test_modelos_absorvidos_registrados(self):
        for modelo in ("gz.fluxo.projetado.report", "gz.fluxo.direto.report",
                       "gz.painel.financeiro"):
            self.assertIn(modelo, self.env, "modelo %s sumiu" % modelo)

    def test_dashboards_respondem(self):
        """Registrado não basta: o método do dashboard exercita a view
        SQL, as ACLs e o cálculo inteiro."""
        self.env["gz.fluxo.projetado.report"].get_dashboard_data(dias=30)
        self.env["gz.painel.financeiro"].get_painel_data(meses=3)

    # ── Componentes OWL: as três camadas casam ────────────────────────

    def test_template_do_js_existe_no_xml(self):
        js = self._juntar("*.js", "static")
        xml = self._juntar("*.xml", "static")
        registrados = set(re.findall(r'static template\s*=\s*"([^"]+)"', js))
        definidos = set(re.findall(r't-name="([^"]+)"', xml))
        self.assertTrue(registrados, "nenhum componente OWL encontrado")
        self.assertFalse(
            registrados - definidos,
            "template referenciado no JS e ausente no XML: %s"
            % (registrados - definidos))

    def test_tag_da_view_existe_no_js(self):
        js = self._juntar("*.js", "static")
        views = self._juntar("*.xml", "views")
        registradas = set(re.findall(
            r'category\(\s*"actions"\s*\)\s*\.add\(\s*"([^"]+)"', js, re.S))
        usadas = set(re.findall(r'<field name="tag">([^<]+)</field>', views))
        self.assertFalse(
            usadas - registradas,
            "ação de client apontando para tag não registrada: %s"
            % (usadas - registradas))

    def test_sem_nome_de_modulo_antigo_nos_componentes(self):
        """O nome antigo não pode aparecer em TEMPLATE ou TAG.

        Verifica os identificadores, não o texto livre: menção em
        comentário é histórico legítimo (o menuitem restaurado explica
        justamente por que se chama menu_gz_fluxo_projetado_em_account).
        A primeira versão comparava o arquivo inteiro e reprovava esses
        comentários — teste que reprova documentação correta é ruído.
        """
        js = self._juntar("*.js", "static")
        xml_s = self._juntar("*.xml", "static")
        views = self._juntar("*.xml", "views")
        identificadores = set(
            re.findall(r'static template\s*=\s*"([^"]+)"', js)
            + re.findall(r't-name="([^"]+)"', xml_s)
            + re.findall(
                r'category\(\s*"actions"\s*\)\s*\.add\(\s*"([^"]+)"', js)
            + re.findall(r'<field name="tag">([^<]+)</field>', views))
        for extinto in MODULOS_EXTINTOS:
            sujos = [i for i in identificadores if extinto in i]
            self.assertFalse(
                sujos,
                "%s ainda aparece em identificador: %s" % (extinto, sujos))

    def test_assets_declarados_existem(self):
        assets = self.manifesto["assets"]["web.assets_backend"]
        faltando = [a for a in assets
                    if not (self.raiz.parent / a).exists()]
        self.assertFalse(faltando, "assets inexistentes: %s" % faltando)

    def test_scss_base_vem_antes_dos_paineis(self):
        """SCSS compila na ordem declarada. O base define as variáveis
        que os painéis consomem — invertido, o estilo sai quebrado e o
        sintoma é visual, não erro."""
        assets = self.manifesto["assets"]["web.assets_backend"]
        base = [i for i, a in enumerate(assets) if "gz_fluxo_base.scss" in a]
        self.assertTrue(base, "o SCSS base não está declarado")
        dependentes = [i for i, a in enumerate(assets)
                       if a.endswith(".scss") and "gz_fluxo_base" not in a]
        self.assertTrue(dependentes)
        self.assertLess(
            base[0], min(dependentes),
            "o SCSS base precisa vir antes dos que usam suas variáveis")

    # ── Hooks encadeados ──────────────────────────────────────────────

    def test_post_init_hook_chama_os_tres(self):
        """Os três módulos tinham hook homônimo; só um sobreviveria."""
        hooks = (self.raiz / "hooks.py").read_text(encoding="utf-8")
        corpo = hooks[hooks.index("def post_init_hook(env):"):]
        for chamada in ("renomear_menus(env)",
                        "aplicar_traducoes_fluxo(env)",
                        "_gz_aplicar_painel()"):
            self.assertIn(
                chamada, corpo,
                "o hook não chama %s — a etapa some sem erro" % chamada)

    def test_traducoes_apontam_para_xmlid_valido(self):
        """Os xmlids foram reescritos de gz_fluxo_projetado.* para
        gz_financeiro_br.*. Sem isso o env.ref devolve vazio e as
        traduções não são aplicadas, em silêncio."""
        from odoo.addons.gz_financeiro_br.hooks import ACOES_PT_BR, MENUS_PT_BR
        for xmlid in list(MENUS_PT_BR) + list(ACOES_PT_BR):
            self.assertTrue(
                xmlid.startswith("gz_financeiro_br."),
                "xmlid não migrado: %s" % xmlid)
            self.assertTrue(
                self.env.ref(xmlid, raise_if_not_found=False),
                "xmlid inexistente: %s" % xmlid)

    # ── ACL fundida ───────────────────────────────────────────────────

    def test_acl_cobre_os_modelos_absorvidos(self):
        Access = self.env["ir.model.access"]
        regras = Access.search(
            [("model_id.model", "=", "gz.fluxo.projetado.report")])
        self.assertTrue(regras, "ACL do fluxo perdida no merge dos CSVs")

    # ── Nada sobrou ───────────────────────────────────────────────────

    def test_modulos_antigos_desinstalados(self):
        instalados = self.env["ir.module.module"].search([
            ("name", "in", MODULOS_EXTINTOS), ("state", "=", "installed")])
        self.assertFalse(instalados, instalados.mapped("name"))

    def test_sem_xmlid_orfao(self):
        orfaos = self.env["ir.model.data"].search(
            [("module", "in", MODULOS_EXTINTOS)])
        self.assertFalse(
            orfaos, "%s xmlid(s) órfão(s)" % len(orfaos))

    def test_nenhum_modulo_depende_dos_extintos(self):
        for modulo in self.env["ir.module.module"].search(
                [("state", "=", "installed"), ("name", "like", "gz_")]):
            deps = modulo.dependencies_id.mapped("name")
            for extinto in MODULOS_EXTINTOS:
                self.assertNotIn(
                    extinto, deps,
                    "%s ainda depende de %s" % (modulo.name, extinto))
