# -*- coding: utf-8 -*-
"""Pacote 0811r, grupo B1 (12/11/2026): UX-8 — a catraca das Definições.

Conta, em cada app de Definições, os campos que o gestor vê SEM o modo desenvolvedor (o que
`get_view` entrega fora do debug: nó com `groups="base.group_no_one"` vira `invisible`) e não
deixa o número SUBIR além do aprovado. Descer é livre (o teste só avisa no log para baixar a
catraca). Assim, cada campo novo de configuração escolhe: à mostra (e sobe o número aqui, com
justificativa no CHANGELOG) ou no bloco "Avançado".

A conta é por (app, módulo dono do campo): instalar um módulo a mais não muda a conta dos outros,
e um módulo que ainda não tem número registrado reprova até registrar.

Também confere o UX-1: todo `<setting>` cujos campos são todos da empresa (`related="company_id.*"`)
mostra o ícone de prédio (`company_dependent="1"`) — "vale só para esta unidade".

Rodar: --test-tags gz_orcamento_definicoes
"""
import logging
from collections import defaultdict

from lxml import etree

from odoo.tests import TransactionCase, new_test_user, tagged

_logger = logging.getLogger(__name__)

#: Módulos da suíte (os campos de outros módulos — Odoo padrão — não entram na conta).
def _da_suite(modulo):
    return bool(modulo) and (modulo.startswith("gz_") or modulo == "whatsapp_mkt")


def _dono(campo):
    """O módulo que DECLARA o campo (o primeiro), não a última ponte que o estende."""
    return campo._modules[0] if campo._modules else campo._module


#: Orçamento aprovado (B1, 12/11/2026): campos à mostra fora do modo desenvolvedor, por
#: (app de Definições, módulo dono do campo). Só desce. Antes do B1 entre parênteses.
ORCAMENTO = {
    # Definições › Clínica: 85 → 18.
    ("gz_clinica", "gz_clinica"): 9,                  # (68); obra 2811: F4.4 nome dos pais só em Contratos; F4.1 "Arquivar quem sai" no avançado
    ("gz_clinica", "gz_clinica_caixa"): 4,            # (7)
    ("gz_clinica", "gz_clinica_repasse"): 1,          # (1)
    ("gz_clinica", "gz_clinica_whatsapp"): 1,         # (8)
    ("gz_clinica", "whatsapp_mkt"): 1,                # (1) o modo de envio, mostrado na Clínica
    ("gz_clinica", "gz_clinica_google"): 1,           # (1) só leitura; módulo fora da produção
    # Definições › Contratos: 73 → 20 → 8 (obra 2811, F4.1: no máximo 10).
    ("gz_contratos", "gz_clinica"): 1,                # (1) nome dos pais
    ("gz_contratos", "gz_clinica_adesao"): 3,         # (42); obra 2811 F4.1: o técnico no avançado
    ("gz_contratos", "gz_contratos"): 2,              # (2) avisos só de leitura
    ("gz_contratos", "gz_contratos_clinica"): 1,      # (11); obra 2811 F4.1
    ("gz_contratos", "gz_portal_recepcao"): 1,        # (17); obra 2811 (F4.1): só a saída eletrônica
    # Definições › Assinatura: 20 → 8 → 5 (obra 2811, F4.1/F4.2).
    ("gz_sign", "gz_sign"): 5,                        # (20); obra 2811: 5 viraram constante
    # Whats MKT (página própria): 26 → 12.
    ("whatsapp_mkt (página própria)", "whatsapp_mkt"): 12,  # (26)
    # Definições › Contabilidade (blocos da suíte): conciliação 19 → 7; NFS-e sem mudança.
    ("account", "gz_conciliacao"): 7,                 # (19)
    ("account", "gz_emissao_notas_focus"): 11,        # (11)
    # Sem mudança no B1 (o conselho mediu e não analisou): congelados no valor de hoje.
    ("general_settings", "gz_addons"): 27,
    ("gz_mcp", "gz_mcp"): 5,
    ("gz_tracking", "gz_tracking"): 21,
    ("gz_tracking", "gz_tracking_crm"): 4,
}

_INVISIVEL = {"1", "True", "true"}


def _escondido(no):
    """O nó ou um ancestral está escondido de vez (`invisible="1"`/`"True"`, que é o que o
    `_postprocess_debug` grava no que é do modo desenvolvedor)."""
    while no is not None:
        if no.get("invisible") in _INVISIVEL:
            return True
        no = no.getparent()
    return False


def _app_de(no, padrao=None):
    while no is not None:
        if no.tag == "app":
            return no.get("name")
        no = no.getparent()
    return padrao


#: Telas de Definições medidas: (xmlid da vista, nome do "app" quando a tela não usa `<app>`).
TELAS = [
    ("base.res_config_settings_view_form", None),
    # Página própria do Whats MKT (não herda a página de Definições).
    ("whatsapp_mkt.view_wl_config_settings_form", "whatsapp_mkt (página própria)"),
]


@tagged("post_install", "-at_install", "gz_orcamento_definicoes")
class TestOrcamentoDefinicoes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Settings = cls.env["res.config.settings"]
        cls.vista = cls.env.ref("base.res_config_settings_view_form")
        cls.telas = [(cls.env.ref(x, raise_if_not_found=False), app) for x, app in TELAS]
        cls.telas = [(v, app) for v, app in cls.telas if v]
        # O admin com todos os grupos citados nas telas (menos o do modo desenvolvedor): a conta
        # é do que ALGUÉM vê fora do debug (o bloco da conciliação é só do gestor dela).
        grupos = cls.env["res.groups"]
        for vista, _app in cls.telas:
            for no in vista._get_combined_arch().iter():
                for g in (no.get("groups") or "").split(","):
                    g = g.strip()
                    if g and not g.startswith("!") and g != "base.group_no_one":
                        grupos |= cls.env.ref(g, raise_if_not_found=False) or grupos.browse()
        cls.admin = cls.env.ref("base.user_admin")
        cls.admin.group_ids |= grupos

    def _contar(self, raiz, app_padrao, *, respeitar_invisivel=True):
        """{(app, módulo): {campos}} — campos da suíte à mostra, sem repetir o mesmo nome."""
        contas = defaultdict(set)
        for no in raiz.iter("field"):
            nome = no.get("name")
            campo = self.Settings._fields.get(nome)
            app = _app_de(no, app_padrao)
            if not campo or not app or not _da_suite(_dono(campo)):
                continue
            if respeitar_invisivel and _escondido(no):
                continue
            contas[(app, _dono(campo))].add(nome)
        return contas

    def _medir(self):
        """(à mostra fora do debug, todas com o avançado) somando as telas."""
        contas, todas = defaultdict(set), defaultdict(set)
        for vista, app_padrao in self.telas:
            # O que o navegador recebe fora do modo desenvolvedor: o nó do `base.group_no_one`
            # chega com invisible="1" (`ir.ui.view._postprocess_debug`).
            arch = etree.fromstring(self.Settings.with_user(self.admin).get_view(
                vista.id, "form")["arch"])
            for k, v in self._contar(arch, app_padrao).items():
                contas[k] |= v
            # Com o avançado: a arquitetura combinada sem o grupo do modo desenvolvedor (o
            # `invisible="1"` fixo continua de fora).
            combinada = vista._get_combined_arch()
            for no in combinada.iter():
                if "base.group_no_one" in (no.get("groups") or "").split(","):
                    del no.attrib["groups"]
            for k, v in self._contar(combinada, app_padrao).items():
                todas[k] |= v
        return contas, todas

    def _total(self, contas, app):
        return sum(len(v) for (a, _m), v in contas.items() if a == app)

    def test_ux8_campos_a_mostra_nao_sobem(self):
        contas, todas = self._medir()
        apps = sorted({a for a, _m in todas})
        for app in apps:
            _logger.info("ORÇAMENTO %s: %s à mostra / %s com o avançado", app,
                         self._total(contas, app), self._total(todas, app))
        estouros, sem_numero, desceu = [], [], []
        for chave in sorted(todas):
            n = len(contas.get(chave, ()))
            _logger.info("ORÇAMENTO %s · %s: %s à mostra (%s com o avançado)",
                         chave[0], chave[1], n, len(todas[chave]))
            if chave not in ORCAMENTO:
                if n:
                    sem_numero.append("%s · %s: %s" % (chave[0], chave[1], n))
                continue
            if n > ORCAMENTO[chave]:
                estouros.append("%s · %s: %s (aprovado %s) — à mostra: %s" % (
                    chave[0], chave[1], n, ORCAMENTO[chave], sorted(contas[chave])))
            elif n < ORCAMENTO[chave]:
                desceu.append("%s · %s: %s < %s" % (chave[0], chave[1], n, ORCAMENTO[chave]))
        if desceu:
            _logger.info("ORÇAMENTO desceu (baixe a catraca em ORCAMENTO): %s", "; ".join(desceu))
        self.assertFalse(
            estouros + sem_numero,
            "Definições: campos à mostra além do orçamento. Ponha o campo novo no bloco "
            "\"Avançado\" (groups=\"base.group_no_one\") ou suba o número em ORCAMENTO com o "
            "porquê no CHANGELOG.\n%s" % "\n".join(
                estouros + ["sem número: " + s for s in sem_numero]))

    def test_ux2_o_escondido_continua_na_tela_e_valendo(self):
        """O avançado é só VISTA: fora do debug o campo vem na arquitetura como invisível (o
        valor carregado volta igual ao salvar) e nenhum campo saiu da tela."""
        for vista, app_padrao in self.telas:
            arch = etree.fromstring(self.Settings.with_user(self.admin).get_view(
                vista.id, "form")["arch"])
            no_cliente = {no.get("name") for no in arch.iter("field")}
            combinada = vista._get_combined_arch()
            for no in combinada.iter("field"):
                grupos = (no.get("groups") or "").split(",")
                anc = no
                while anc is not None and "base.group_no_one" not in grupos:
                    anc = anc.getparent()
                    grupos = (anc.get("groups") or "").split(",") if anc is not None else []
                if "base.group_no_one" in grupos:
                    self.assertIn(no.get("name"), no_cliente, vista.xml_id)

    def test_ux1_predio_so_no_que_e_da_unidade(self):
        """`company_dependent="1"` (o ícone de prédio do Odoo 19, "valores definidos aqui são
        desta empresa") em todo `<setting>` cujos campos EDITÁVEIS são todos da empresa
        (`related="company_id.*"`), e em nenhum que tenha um campo editável da rede inteira
        (`config_parameter` ou outro): o ícone não pode mentir. Campos só de leitura (avisos,
        prévias) não decidem."""
        combinada = self.vista._get_combined_arch()
        sem_predio, predio_errado, misturados = [], [], []
        for setting in combinada.iter("setting"):
            app = _app_de(setting)
            campos = [self.Settings._fields.get(f.get("name")) for f in setting.iter("field")
                      if f.get("invisible") not in _INVISIVEL and f.get("readonly") not in _INVISIVEL]
            campos = [c for c in campos if c and c.name != "company_id" and not c.readonly]
            if not campos or not any(_da_suite(_dono(c)) for c in campos):
                continue
            da_unidade = [c for c in campos if (c.related or "").startswith("company_id.")]
            rotulo = "%s: %s (%s)" % (app, setting.get("string") or setting.get("id"),
                                      ", ".join(c.name for c in campos))
            if len(da_unidade) == len(campos):
                if setting.get("company_dependent") != "1":
                    sem_predio.append(rotulo)
            elif da_unidade:
                misturados.append(rotulo)
            elif setting.get("company_dependent") == "1":
                predio_errado.append(rotulo)
        for m in misturados:
            _logger.info("UX-1: setting com campo da unidade e da rede juntos: %s", m)
        self.assertFalse(sem_predio + predio_errado, "Ícone de prédio:\n%s" % "\n".join(
            ["falta: " + x for x in sem_predio] + ["sobra (vale para as cinco): " + x
                                                    for x in predio_errado]))


@tagged("post_install", "-at_install", "gz_orcamento_definicoes")
class TestUnidadesLadoALado(TransactionCase):
    """UX-4: "As cinco unidades lado a lado" — só leitura, para o gestor ver qual unidade ficou
    diferente; cada módulo instalado acrescenta as suas colunas."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidades = cls.env["res.company"].create([
            {"name": "Unidade lado A B1", "gz_habilitar_financeiro": True},
            {"name": "Unidade lado B B1", "gz_habilitar_financeiro": False},
        ])
        cls.gestor = new_test_user(
            cls.env, login="gestor_lado_a_lado_b1", company_id=cls.unidades[0].id,
            company_ids=[(6, 0, cls.unidades.ids)],
            groups="base.group_user,gz_clinica.group_gestor")
        cls.acao = cls.env.ref("gz_clinica.action_gz_clinica_unidades")
        cls.vista = cls.env.ref("gz_clinica.view_company_list_gz_clinica_unidades")

    def test_so_leitura_e_so_gestor(self):
        arch = self.vista._get_combined_arch()
        self.assertEqual((arch.get("create"), arch.get("edit"), arch.get("delete")), ("0", "0", "0"))
        for no in arch.iter("field"):
            self.assertEqual(no.get("readonly"), "1", no.get("name"))
        self.assertEqual(self.acao.group_ids, self.env.ref("gz_clinica.group_gestor")
                         | self.env.ref("base.group_system"))
        menu = self.env.ref("gz_clinica.menu_config_unidades")
        self.assertEqual(menu.action, self.acao)

    def test_colunas_de_cada_modulo_instalado(self):
        nomes = {no.get("name") for no in self.vista._get_combined_arch().iter("field")}
        self.assertIn("gz_habilitar_financeiro", nomes)
        Modulo = self.env["ir.module.module"]
        esperadas = {
            "gz_clinica_adesao": "gz_adesao_whatsapp_recepcao",
            "gz_clinica_caixa": "gz_caixa_journal_id",
            "gz_portal_recepcao": "gz_rc_ligada",
            "gz_clinica_repasse": "gz_repasse_momento",
        }
        for modulo, campo in esperadas.items():
            if Modulo.search_count([("name", "=", modulo), ("state", "=", "installed")]):
                self.assertIn(campo, nomes, modulo)

    def test_gestor_abre_e_ve_a_diferenca(self):
        """O gestor lê todas as colunas das unidades marcadas no seletor (sem AccessError) e a
        unidade que ficou para trás aparece numa olhada."""
        vista = self.env["res.company"].with_user(self.gestor).with_context(
            allowed_company_ids=self.unidades.ids).get_view(self.vista.id, "list")
        campos = [no.get("name") for no in etree.fromstring(vista["arch"]).iter("field")]
        linhas = self.env["res.company"].with_user(self.gestor).with_context(
            allowed_company_ids=self.unidades.ids).search_read(
                [("id", "in", self.unidades.ids)], campos)
        self.assertEqual(len(linhas), 2)
        por_nome = {l["name"]: l for l in linhas}
        self.assertTrue(por_nome["Unidade lado A B1"]["gz_habilitar_financeiro"])
        self.assertFalse(por_nome["Unidade lado B B1"]["gz_habilitar_financeiro"])

