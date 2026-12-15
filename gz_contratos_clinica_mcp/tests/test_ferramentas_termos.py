# -*- coding: utf-8 -*-
"""Ferramentas MCP dos termos do convênio, pela ponte (A4, 12/10/2026).

Dois blocos:

* ``TestFerramentasTermos`` — o comportamento das três ferramentas (ler,
  nova versão, publicar). Veio do ``gz_mcp_clinica`` junto com elas, sem
  mudança: a regra da tela continua valendo.
* ``TestTermosNaPonteA4`` — a MUDANÇA DE CASA (decisão D17). As
  ferramentas passam a ser da ponte com o MESMO registro: o
  consentimento (``ai.consent.tool_id``, ``ondelete='cascade'``) e o
  histórico de execução (``ai.tool.log``) configurados em produção
  sobreviveriam a uma troca de dono, não a apagar e recriar.

Rodar: --test-tags gz_up_a4,gz_mcp_termos
"""
import importlib.util
import os

from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.models.ai_tool_core import _GZ_BUILTIN_TOOLS

PONTE = "gz_contratos_clinica_mcp"
XMLIDS = {"tool_termos_ler": "termos_ler",
          "tool_termo_nova_versao": "termo_nova_versao",
          "tool_termo_publicar": "termo_publicar"}


@tagged("post_install", "-at_install", "gz_mcp_termos")
class TestFerramentasTermos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Tool = cls.env["ai.tool"]
        tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo teste MCP", "codigo": "TTMCP"})
        cls.modelo = cls.env["gz.contrato.modelo"].create(
            {"name": "Exclusão (teste MCP)", "tipo_id": tipo.id})
        cls.v1 = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": cls.modelo.id, "numero": 1,
            "corpo": "<p>Eu, {{ contratante.nome }}, excluo o dependente.</p>",
            "anexo_ids": [
                (0, 0, {"titulo": "Anexo I", "gerador": "texto",
                        "corpo": "<p>Condições gerais.</p>"}),
                (0, 0, {"titulo": "Partes", "gerador": "partes"}),
            ]})
        cls.v1.action_publicar()
        cls.env["ir.config_parameter"].sudo().set_param(
            "gz_termos.exclusao_modelo_id", str(cls.modelo.id))

    def test_ferramentas_registradas_e_consentimento(self):
        for nome, consentimento in (("termos_ler", False),
                                    ("termo_nova_versao", False),
                                    ("termo_publicar", True)):
            tool = self.Tool.search([("name", "=", nome)])
            self.assertEqual(len(tool), 1, nome)
            self.assertEqual(tool.requires_user_consent, consentimento, nome)

    def test_ler_traz_texto_campos_e_anexos(self):
        r = self.Tool._gz_termos_ler({"termo": "exclusao"})["termos"][0]
        em_uso = r["versao_em_uso"]
        self.assertEqual(em_uso["versao"], 1)
        self.assertIn("excluo o dependente", em_uso["corpo_html"])
        self.assertEqual(em_uso["campos_usados"], ["contratante.nome"])
        tipos = {a["titulo"]: a for a in em_uso["anexos"]}
        self.assertIn("corpo_html", tipos["Anexo I"])
        self.assertNotIn("corpo_html", tipos["Partes"])
        self.assertFalse(r["envio_automatico"])       # padrão da exclusão

    def test_nova_versao_publicar_e_a_publicada_nao_muda(self):
        r = self.Tool._gz_termo_nova_versao({
            "termo": "exclusao",
            "corpo_html": "<p>Eu, {{ contratante.nome }}, solicito a exclusão.</p>",
            "anexos": [{"titulo": "Anexo I", "corpo_html": "<p>Novas condições.</p>"}]})
        rascunho = self.env["gz.contrato.modelo.versao"].browse(
            r["rascunho"]["versao_id"])
        self.assertEqual(rascunho.numero, 2)
        self.assertEqual(rascunho.estado, "rascunho")
        self.assertIn("solicito", r["diferenca_texto_principal"])
        self.assertEqual(len(rascunho.anexo_ids), 2)   # copiou os anexos
        self.assertIn("excluo", str(self.v1.corpo))    # a publicada não mudou
        self.assertEqual(self.modelo.versao_atual_id, self.v1)
        # Um rascunho por vez.
        with self.assertRaises(UserError):
            self.Tool._gz_termo_nova_versao(
                {"termo": "exclusao", "corpo_html": "<p>outro</p>"})
        p = self.Tool._gz_termo_publicar({"versao_id": rascunho.id})
        self.assertEqual(p["em_uso_agora"], "v2")
        self.modelo.invalidate_recordset(["versao_atual_id"])
        self.assertEqual(self.modelo.versao_atual_id, rascunho)

    def test_texto_quebrado_e_recusado(self):
        for ruim in ("<p>Olá {{ contratante.nome </p>",
                     "<p>Olá {{ contratante..nome }}</p>",
                     "<p>Olá contratante.nome }}</p>"):
            with self.assertRaises(UserError, msg=ruim):
                self.Tool._gz_termo_nova_versao(
                    {"termo": "exclusao", "corpo_html": ruim})
        # Nada foi criado com texto quebrado.
        self.assertFalse(self.modelo.versao_ids.filtered(
            lambda v: v.estado == "rascunho"))

    def test_avisa_campo_novo_possivel_erro_de_digitacao(self):
        r = self.Tool._gz_termo_nova_versao({
            "termo": "exclusao",
            "corpo_html": "<p>{{ contratante.nome }} e {{ contratnte.cpf }}</p>"})
        self.assertIn("contratnte.cpf", r["atencao"])

    def test_anexo_gerado_ou_inexistente_e_recusado_sem_criar_rascunho(self):
        for titulo in ("Partes", "Anexo que não existe"):
            with self.assertRaises(UserError):
                self.Tool._gz_termo_nova_versao({
                    "termo": "exclusao",
                    "anexos": [{"titulo": titulo, "corpo_html": "<p>x</p>"}]})
        self.assertFalse(self.modelo.versao_ids.filtered(
            lambda v: v.estado == "rascunho"))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a4")
class TestTermosNaPonteA4(TransactionCase):
    """As 3 ferramentas mudam de casa sem mudar de registro (D17)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Dados = cls.env["ir.model.data"]

    # ── Auxiliares ─────────────────────────────────────────────────────
    def _modulos(self):
        """{xmlid: (módulo, res_id)} direto do banco (sem cache do ORM)."""
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT name, module, res_id FROM ir_model_data "
            "WHERE model = 'ai.tool' AND name IN %s", (tuple(XMLIDS),))
        return {nome: (modulo, res_id)
                for nome, modulo, res_id in self.env.cr.fetchall()}

    def _como_na_v83(self):
        """O banco como a v83 o deixou: os 3 xmlids no gz_mcp_clinica."""
        self.env.cr.execute(
            "UPDATE ir_model_data SET module = 'gz_mcp_clinica' "
            "WHERE module = %s AND model = 'ai.tool' AND name IN %s",
            (PONTE, tuple(XMLIDS)))
        self.env.invalidate_all()
        self.env.registry.clear_cache()

    def _consentimento(self):
        """Consentimento já configurado na ferramenta que publica."""
        tool = self.env["ai.tool"].search([("name", "=", "termo_publicar")])
        return self.env["ai.consent"].create(
            {"tool_id": tool.id, "user_id": self.env.uid, "state": "granted"})

    def _pre10(self):
        caminho = os.path.join(
            get_module_path("gz_mcp_clinica"), "migrations", "19.0.4.0.0",
            "pre-10-termos_para_ponte.py")
        spec = importlib.util.spec_from_file_location("gz_a4_pre10", caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo.migrate

    # ── Vermelho 4: respondem pela ponte ──────────────────────────────
    def test_ferramentas_de_termos_vivem_na_ponte(self):
        modulos = self._modulos()
        self.assertEqual({x: m for x, (m, _r) in modulos.items()},
                         dict.fromkeys(XMLIDS, PONTE))
        Tool = self.env["ai.tool"]
        for xmlid, nome in XMLIDS.items():
            tool = self.env.ref("%s.%s" % (PONTE, xmlid))
            self.assertEqual(tool.name, nome)
            metodo = getattr(type(Tool), _GZ_BUILTIN_TOOLS[nome])
            self.assertTrue(metodo.__module__.startswith(
                "odoo.addons.%s." % PONTE), (nome, metodo.__module__))
        # Pelo despacho do núcleo do gz_mcp, como o assistente chama.
        ler = self.env.ref("%s.tool_termos_ler" % PONTE)
        with self.assertRaises(UserError) as ctx:
            ler._execute_builtin({"termo": "nao_existe"})
        self.assertIn("adesao, inclusao, exclusao, cancelamento",
                      str(ctx.exception))

    def test_cada_ferramenta_tem_handler_no_proprio_modulo(self):
        """O que `conferir_ferramentas.py` confere no disco, conferido no
        banco: cada `ai.tool` dos dois módulos tem handler, e o handler
        mora no MESMO módulo do registro — ferramenta numa casa e código
        noutra é a ferramenta que some quando uma das duas sai."""
        Tool = self.env["ai.tool"]
        dados = self.Dados.search([
            ("model", "=", "ai.tool"),
            ("module", "in", ("gz_mcp_clinica", PONTE))])
        self.assertTrue(dados)
        for dado in dados:
            tool = Tool.browse(dado.res_id)
            handler = _GZ_BUILTIN_TOOLS.get(tool.name)
            self.assertTrue(handler, "%s sem handler" % tool.name)
            metodo = getattr(type(Tool), handler)
            self.assertTrue(
                metodo.__module__.startswith("odoo.addons.%s." % dado.module),
                "%s: registro em %s, handler em %s" % (
                    tool.name, dado.module, metodo.__module__))

    # ── A migração da v83: troca o dono, não recria ───────────────────
    def test_pre10_transfere_o_xmlid_e_preserva_o_consentimento(self):
        ids = {x: r for x, (_m, r) in self._modulos().items()}
        self._como_na_v83()
        consentimento = self._consentimento()
        self._pre10()(self.env.cr, "19.0.3.0.0")
        self.env.invalidate_all()
        self.env.registry.clear_cache()
        self.assertEqual(self._modulos(),
                         {x: (PONTE, ids[x]) for x in XMLIDS})
        self.assertTrue(consentimento.exists())
        self.assertEqual(
            self.env.ref("%s.tool_termo_publicar" % PONTE), consentimento.tool_id)

    def test_pre10_sem_modulo_de_termos_nao_transfere(self):
        """Sem `gz_contratos_clinica` a ponte não instala: transferir
        deixaria três ferramentas sem handler. Ficam no gz_mcp_clinica e
        saem com ele no fim da atualização (fora do XML, o Odoo apaga)."""
        self._como_na_v83()
        self.env.cr.execute(
            "UPDATE ir_module_module SET state = 'uninstalled' "
            "WHERE name = 'gz_contratos_clinica'")
        self._pre10()(self.env.cr, "19.0.3.0.0")
        self.assertEqual({x: m for x, (m, _r) in self._modulos().items()},
                         dict.fromkeys(XMLIDS, "gz_mcp_clinica"))

    # ── Banco que já estava na 19.0.4 (o pre-10 não roda de novo) ─────
    def test_ponte_adota_os_xmlids_que_ficaram_no_gz_mcp_clinica(self):
        """Na carga da ponte, os xmlids que ainda estiverem no
        gz_mcp_clinica mudam de dono antes de os registros carregarem —
        caso dos bancos em que o gz_mcp_clinica já estava na 19.0.4.0.0
        quando as ferramentas saíram do XML dele."""
        ids = {x: r for x, (_m, r) in self._modulos().items()}
        self._como_na_v83()
        consentimento = self._consentimento()
        self.env["ai.tool"]._gzt_adotar_ferramentas_termos()
        self.assertEqual(self._modulos(),
                         {x: (PONTE, ids[x]) for x in XMLIDS})
        self.assertTrue(consentimento.exists())
        # Idempotente: na segunda carga não há o que adotar.
        self.env["ai.tool"]._gzt_adotar_ferramentas_termos()
        self.assertEqual(self._modulos(),
                         {x: (PONTE, ids[x]) for x in XMLIDS})
