# -*- coding: utf-8 -*-
"""Obra 2811, frente D2 (segunda leva): preço real na prévia, Definições enxutas, uma lista só de
pedidos do site e "lista vazia" explicada.

* Prévia das Mensagens ao associado: o {valor_dependente} é o preço do convênio da unidade
  (`res.partner.valor_dependente`, fonte única; produção: Içara R$ 21,81, demais R$ 36). Antes era
  "R$ 18,00" fixo. Sem convênio: "R$ XX,XX", que ninguém lê como preço.
* O exemplo do motivo "Cobrança" do registro para o gestor não traz preço.
* F4.1/PRD-8: a página Contratos das Definições com no máximo 10 campos à mostra (era 20). O teto
  por módulo, apertado aqui, vale enquanto o `ORCAMENTO` do gz_clinica não é baixado na integração.
* UX-4: um menu só para a lista de pedidos do site; o duplicado some de vista, a ação fica.
* UX-5/OPS-5: "Pedidos do site" no lugar de "Autoatendimento"; a ajuda da lista vazia fala do
  seletor de empresas.

Vermelho no código antigo (a0d3e60): a prévia mostra "R$ 18,00", a página Contratos tem 20 campos,
a recepção vê dois menus da mesma lista e o gestor não vê a lista da conferência.
"""
from collections import defaultdict

from lxml import etree

from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.test_orcamento_definicoes import (
    TELAS, _app_de, _da_suite, _dono, _escondido)

#: Teto apertado pela D2 (campos à mostra fora do modo desenvolvedor). Antes entre parênteses.
TETO_D2 = {
    ("gz_contratos", "gz_clinica_adesao"): 3,       # (8) responsáveis, selfie, vendedor dos leads
    ("gz_contratos", "gz_contratos_clinica"): 1,    # (6) o e-mail de arquivo da rede
    ("gz_contratos", "gz_contratos"): 2,            # (2) os dois avisos só de leitura
    ("gz_sign", "gz_sign"): 5,                      # (8) canais, validade, lembretes, código
}
#: PRD-8: a página Contratos inteira (todos os módulos instalados) com no máximo 10 à mostra
TETO_CONTRATOS = 10
#: o que saiu de vista (e continua valendo): campo → por quê, no relatório D2
ESCONDIDOS_D2 = (
    "gz_adesao_nome_unidade", "gz_adesao_whatsapp_recepcao", "gz_adesao_recepcao_horario",
    "gz_adesao_prazo_horas", "gz_adesao_horario_comercial",
    "gz_termo_adesao_modelo_id", "gz_termo_inclusao_modelo_id", "gz_termo_exclusao_modelo_id",
    "gz_termo_cancelamento_modelo_id", "gz_contratos_email_arquivo",
    "gz_sign_percorrer_documento", "gz_sign_leitura_obrigatoria", "gz_sign_copia_conclusao",
)
AJUDA_SELETOR = "seletor"


@tagged("post_install", "-at_install", "gz_s_d2", "gz_adesao_up")
class TestS2811PreviaComPrecoReal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env["res.company"].create({"name": "Unidade D2 Içara"})
        cls.sem_convenio = cls.env["res.company"].create({"name": "Unidade D2 sem convênio"})
        cls.env["res.partner"].create({
            "name": "Cooperativa D2", "is_company": True, "is_convenio": True,
            "convenio_company_id": cls.unidade.id, "valor_mensalidade": 40.0,
            "valor_dependente": 21.81, "gz_adesao_ativo": True})

    def _previa(self, empresa):
        mensagem = self.env["gz.clinica.adesao.mensagem"].sudo().create(
            {"company_id": empresa.id, "momento": "convite"})
        return mensagem.previa

    def test_previa_usa_o_preco_do_convenio_da_unidade(self):
        previa = self._previa(self.unidade)
        self.assertIn("por R$ 21,81 por mês cada", previa)
        self.assertNotIn("18,00", previa)

    def test_sem_convenio_o_exemplo_e_ficticio(self):
        previa = self._previa(self.sem_convenio)
        self.assertIn("por R$ XX,XX por mês cada", previa)
        self.assertNotIn("18,00", previa)

    def test_o_preco_muda_no_convenio_e_a_previa_acompanha(self):
        convenio = self.env["res.partner"].search([("convenio_company_id", "=", self.unidade.id)])
        convenio.valor_dependente = 36.0
        self.assertIn("por R$ 36,00 por mês cada", self._previa(self.unidade))

    def test_exemplo_da_cobranca_sem_preco(self):
        from odoo.addons.gz_clinica_adesao.models.registro_gestor import MOTIVOS_GESTOR
        for codigo, _titulo, _ajuda, exemplo in MOTIVOS_GESTOR:
            self.assertNotIn("R$", exemplo, codigo)


@tagged("post_install", "-at_install", "gz_s_d2", "gz_adesao_up")
class TestS2811DefinicoesEnxutas(TransactionCase):
    """O mesmo jeito de medir do `gz_orcamento_definicoes` (gz_clinica), com o teto da D2."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Settings = cls.env["res.config.settings"]
        cls.telas = [(cls.env.ref(x, raise_if_not_found=False), app) for x, app in TELAS]
        cls.telas = [(v, app) for v, app in cls.telas if v]
        grupos = cls.env["res.groups"]
        for vista, _app in cls.telas:
            for no in vista._get_combined_arch().iter():
                for g in (no.get("groups") or "").split(","):
                    g = g.strip()
                    if g and not g.startswith("!") and g != "base.group_no_one":
                        grupos |= cls.env.ref(g, raise_if_not_found=False) or grupos.browse()
        cls.admin = cls.env.ref("base.user_admin")
        cls.admin.group_ids |= grupos

    def _a_mostra(self):
        contas, nomes = defaultdict(set), set()
        for vista, app_padrao in self.telas:
            arch = etree.fromstring(self.Settings.with_user(self.admin).get_view(
                vista.id, "form")["arch"])
            for no in arch.iter("field"):
                campo = self.Settings._fields.get(no.get("name"))
                app = _app_de(no, app_padrao)
                if not campo or not app or not _da_suite(_dono(campo)):
                    continue
                nomes.add(no.get("name"))
                if not _escondido(no):
                    contas[(app, _dono(campo))].add(no.get("name"))
        return contas, nomes

    def test_teto_por_modulo(self):
        contas, _nomes = self._a_mostra()
        estouros = ["%s · %s: %s > %s %s" % (a, m, len(contas[(a, m)]), teto,
                                              sorted(contas[(a, m)]))
                    for (a, m), teto in TETO_D2.items() if len(contas[(a, m)]) > teto]
        self.assertFalse(estouros, "\n".join(estouros))

    def test_pagina_contratos_com_no_maximo_dez(self):
        contas, _nomes = self._a_mostra()
        total = sorted(n for (a, _m), v in contas.items() if a == "gz_contratos" for n in v)
        self.assertLessEqual(len(total), TETO_CONTRATOS, total)

    def test_o_escondido_continua_na_tela(self):
        """No modo desenvolvedor tudo volta: o campo vem na arquitetura (invisível fora dele) e o
        valor salvo não se perde."""
        contas, nomes = self._a_mostra()
        a_mostra = {n for v in contas.values() for n in v}
        for campo in ESCONDIDOS_D2:
            self.assertIn(campo, nomes, campo)
            self.assertNotIn(campo, a_mostra, campo)


@tagged("post_install", "-at_install", "gz_s_d2", "gz_adesao_up")
class TestS2811UmaListaDePedidos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        empresa = cls.env.company
        cls.recepcao = new_test_user(
            cls.env, login="recepcao_d2_2811", company_id=empresa.id,
            groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="gestor_d2_2811", company_id=empresa.id,
            groups="base.group_user,gz_clinica.group_gestor")

    def _ve(self, usuario, xmlid):
        visiveis = self.env["ir.ui.menu"].with_user(usuario)._visible_menu_ids()
        menu = self.env.ref(xmlid)
        while menu:
            if menu.id not in visiveis:
                return False
            menu = menu.parent_id
        return True

    def test_o_duplicado_sai_de_vista_e_a_acao_fica(self):
        antigo = self.env.ref("gz_clinica_adesao.menu_gz_clinica_adesao")
        self.assertEqual(antigo.group_ids, self.env.ref("base.group_no_one"))
        acao = self.env.ref("gz_clinica_adesao.action_gz_clinica_adesao")
        self.assertEqual(acao.path, "clinica-autoatendimento", "os links das mensagens abrem")
        for usuario in (self.recepcao, self.gestor):
            self.assertFalse(self._ve(usuario, "gz_clinica_adesao.menu_gz_clinica_adesao"),
                             usuario.login)

    def test_gestor_abre_a_lista_unica_e_a_recepcao_usa_o_balcao(self):
        self.assertTrue(self._ve(self.gestor, "gz_clinica_adesao.menu_conferencia_pedidos"))
        self.assertFalse(self._ve(self.recepcao, "gz_clinica_adesao.menu_conferencia_pedidos"))
        menu = self.env.ref("gz_clinica_adesao.menu_conferencia_pedidos")
        self.assertEqual(menu.action, self.env.ref("gz_clinica_adesao.action_conferencia"))

    def test_glossario_pedidos_do_site(self):
        for xmlid in ("gz_clinica_adesao.menu_conferencia_root",
                      "gz_clinica_adesao.menu_conferencia_pedidos",
                      "gz_clinica_adesao.action_conferencia",
                      "gz_clinica_adesao.action_gz_clinica_adesao"):
            registro = self.env.ref(xmlid)
            self.assertIn("Pedidos do site", registro.name, xmlid)
            self.assertNotIn("Autoatendimento", registro.name, xmlid)
        gestor = self.env.ref("gz_clinica_adesao.menu_gz_clinica_registro_gestor")
        self.assertNotEqual(gestor.name, "Registros para o gestor",
                            "a caixa é \"Pendências do gestor\"; esta é a lista do GES/")

    def test_lista_vazia_fala_do_seletor(self):
        for xmlid in ("gz_clinica_adesao.action_conferencia",
                      "gz_clinica_adesao.action_gz_clinica_adesao",
                      "gz_clinica_adesao.action_gz_clinica_registro_gestor",
                      "gz_contratos.action_gz_contrato",
                      "gz_sign.action_gz_sign_request",
                      "gz_sign.action_gz_sign_cofre",
                      "gz_contratos_clinica.action_gz_termo_link"):
            ajuda = str(self.env.ref(xmlid).help or "")
            self.assertIn(AJUDA_SELETOR, ajuda, xmlid)
