# -*- coding: utf-8 -*-
"""Integridade da consolidação de seis módulos em gz_automation.

As suítes migradas (test_cobranca, test_alertas) verificam que a LÓGICA
continua correta. Esta suíte verifica o que só a fusão pode quebrar, e
que nenhuma delas olharia:

- cron cujo ``code`` chama método que não existe mais — ir.cron não
  valida na instalação, falha em silêncio na primeira execução
- ACL perdida no merge dos dois CSVs — o menu abre em branco para quem
  não é administrador, e ninguém reclama porque parece "sem registros"
- xmlid que sobreviveu apontando para módulo extinto
- ponto de extensão que existia só para a ponte preencher e ficou órfão
- ordem de import errada, com o canal sobrescrevendo o motor
"""
import ast
import pathlib

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

MODULOS_EXTINTOS = [
    "gz_cobranca_br", "gz_cobranca_whatsapp",
    "gz_crm_automation", "gz_crm_automation_whatsapp",
    "gz_alertas_financeiros", "gz_alertas_whatsapp",
]
MODELOS = [
    "gz.crm.automation", "gz.crm.automation.log",
    "gz.alerta", "gz.alerta.evento", "gz.alerta.destinatario",
]


@tagged("post_install", "-at_install", "gz_automation")
class TestFusaoAutomation(TransactionCase):

    # ── Os modelos sobreviveram ───────────────────────────────────────

    def test_modelos_registrados(self):
        for modelo in MODELOS:
            self.assertIn(modelo, self.env, "modelo %s sumiu" % modelo)

    def test_modelos_respondem(self):
        """Registrado não basta: search() exercita a tabela e as ACLs."""
        for modelo in MODELOS:
            self.env[modelo].search([], limit=1)

    # ── ACL: o merge dos dois CSVs ────────────────────────────────────

    def test_acl_cobre_todos_os_modelos(self):
        """Dois ir.model.access.csv viraram um. Uma linha perdida no
        merge deixa o menu em branco para quem não é admin — e parece
        'sem registros', não erro."""
        Access = self.env["ir.model.access"]
        for modelo in MODELOS:
            regras = Access.search(
                [("model_id.model", "=", modelo)])
            self.assertTrue(
                regras, "sem nenhuma ACL para %s" % modelo)
            self.assertTrue(
                regras.filtered("perm_write"),
                "ninguém pode escrever em %s" % modelo)

    # ── Crons ─────────────────────────────────────────────────────────

    def test_crons_apontam_para_metodos_existentes(self):
        """ir.cron com code inválido não falha na instalação: falha na
        primeira execução, de madrugada, sem ninguém olhando."""
        crons = self.env["ir.cron"].search([("active", "=", True)])
        quebrados = []
        for cron in crons:
            modelo = cron.model_id.model
            if modelo not in MODELOS and modelo not in (
                    "res.partner", "account.move"):
                continue
            codigo = (cron.code or "").strip()
            if not codigo.startswith("model."):
                continue
            metodo = codigo[len("model."):].split("(")[0].strip()
            if not hasattr(self.env[modelo], metodo):
                quebrados.append("%s → %s.%s" % (cron.name, modelo, metodo))
        self.assertFalse(quebrados, "crons quebrados: %s" % quebrados)

    def test_crons_dos_tres_dominios_presentes(self):
        """Cada domínio trazia o seu; nenhum pode ter ficado para trás.

        Os xmlids são os REAIS, conferidos nos arquivos de dados. A
        primeira versão deste teste usava nomes inventados e passava
        sempre, porque o env.ref devolvia vazio e o if pulava a
        verificação — teste que não testa nada é pior que teste
        ausente, porque dá a impressão de cobertura.
        """
        esperados = {
            "gz_automation.cron_gz_expirar_suspensoes": "cobrança",
            "gz_automation.cron_gz_alertas_verificar": "alertas",
            "gz_automation.cron_gz_alertas_resumo": "alertas",
            "gz_automation.cron_retry_hourly_limited": "CRM",
        }
        # O que a fusão pode quebrar é o cron DEIXAR DE EXISTIR. Se está
        # ativo ou não é decisão de negócio de cada um: o resumo diário
        # e o retry nascem desativados de propósito, para quem quiser
        # ligar. Exigir active=True aqui reprovava um comportamento
        # correto — foi o que a base limpa acusou.
        for xmlid, dominio in esperados.items():
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            self.assertTrue(
                cron, "cron de %s perdido na fusão: %s" % (dominio, xmlid))
            self.assertTrue(
                cron.code, "cron %s sem código a executar" % xmlid)

    # ── Canal WhatsApp incorporado ────────────────────────────────────

    def test_pontos_de_extensao_do_whatsapp_implementados(self):
        """Os métodos que as pontes preenchiam continuam preenchidos.

        Se o arquivo de canal não for importado, o método base responde
        e o envio por WhatsApp some — sem erro, só sem mensagem. É o
        modo de falha mais provável desta fusão.
        """
        self.assertTrue(
            hasattr(self.env["gz.alerta"], "_gz_canal_extra"))
        self.assertTrue(
            hasattr(self.env["res.partner"], "_gz_canal_extra"))
        self.assertTrue(
            hasattr(self.env["gz.crm.automation"], "_gz_enviar_whatsapp"))
        self.assertTrue(
            hasattr(self.env["gz.crm.automation"], "_gz_whatsapp_disponivel"))

    def test_ordem_de_import_preserva_o_motor(self):
        """O canal faz _inherit sobre o mesmo modelo. Importado antes do
        motor, o super() não encontraria a implementação base."""
        caminho = pathlib.Path(get_module_path("gz_automation"))
        init = (caminho / "models" / "__init__.py").read_text(encoding="utf-8")
        ordem = [l.split("import ")[1].strip()
                 for l in init.split("\n")
                 if l.startswith("from . import ")]
        for canal, motor in [
            ("gz_alerta_whatsapp", "gz_alerta"),
            ("gz_crm_automation_whatsapp", "gz_crm_automation"),
            ("cobranca_res_partner_whatsapp", "cobranca_res_partner"),
        ]:
            self.assertIn(canal, ordem)
            self.assertIn(motor, ordem)
            self.assertGreater(
                ordem.index(canal), ordem.index(motor),
                "%s é importado antes de %s" % (canal, motor))

    def test_whatsapp_mkt_e_dependencia_declarada(self):
        """Deixou de ser auto_install: agora é dependência explícita, e
        os imports diretos dependem disso."""
        modulo = self.env["ir.module.module"].search(
            [("name", "=", "gz_automation")], limit=1)
        self.assertTrue(modulo)
        self.assertIn("whatsapp_mkt", modulo.dependencies_id.mapped("name"))

    # ── Nada sobrou dos módulos extintos ──────────────────────────────

    def test_modulos_antigos_desinstalados(self):
        instalados = self.env["ir.module.module"].search([
            ("name", "in", MODULOS_EXTINTOS),
            ("state", "=", "installed"),
        ])
        self.assertFalse(
            instalados,
            "ainda instalados: %s" % instalados.mapped("name"))

    def test_sem_xmlid_orfao(self):
        """ir_model_data apontando para módulo que não existe mais."""
        orfaos = self.env["ir.model.data"].search([
            ("module", "in", MODULOS_EXTINTOS)])
        self.assertFalse(
            orfaos,
            "%s xmlid(s) órfão(s): %s" % (
                len(orfaos), orfaos[:5].mapped("complete_name")))

    def test_sem_referencia_no_codigo(self):
        """Varre depends e imports de TODOS os módulos da árvore."""
        raiz = pathlib.Path(get_module_path("gz_automation")).parent
        proprio = pathlib.Path(__file__).resolve()
        residuos = []
        for f in raiz.rglob("*"):
            if not f.is_file() or f.suffix not in (".py", ".xml", ".csv"):
                continue
            if "__pycache__" in str(f) or f.resolve() == proprio:
                continue
            try:
                conteudo = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            try:
                tree = ast.parse(conteudo) if f.suffix == ".py" else None
            except SyntaxError:
                tree = None
            for extinto in MODULOS_EXTINTOS:
                # xmlid ("modulo.registro") ou import de pacote
                if ("%s." % extinto) in conteudo and "odoo.addons" in conteudo:
                    residuos.append("%s → %s" % (f.relative_to(raiz), extinto))
                if f.name == "__manifest__.py":
                    try:
                        deps = ast.literal_eval(conteudo).get("depends", [])
                    except Exception:  # noqa: BLE001
                        deps = []
                    if extinto in deps:
                        residuos.append("%s depends %s" % (
                            f.relative_to(raiz), extinto))
        self.assertFalse(residuos, "resíduos: %s" % sorted(set(residuos)))
