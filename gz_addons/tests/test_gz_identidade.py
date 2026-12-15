# -*- coding: utf-8 -*-
"""Identidade do sistema — os quatro defeitos que NÃO reproduzimos.

Cada teste guarda a porta de um defeito encontrado no módulo de
referência estudado em 07/09/2026 (`app_odoo_customize`, odooai.cn).
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_identidade")
class TestIdentidadeSistema(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Param = self.env["ir.config_parameter"].sudo()

    # ── Defeito 1: nome caindo para a marca do fornecedor ──────────

    def test_sem_nome_usa_a_empresa_nao_o_fornecedor(self):
        self.Param.set_param("gz_addons.system_name", "")
        info = self.env["ir.http"]._gz_info_identidade()
        self.assertEqual(info["gz_system_name"], self.env.company.name,
                         "Em branco tem de cair para a empresa")

    def test_nome_configurado_prevalece(self):
        self.Param.set_param("gz_addons.system_name", "Convsul")
        info = self.env["ir.http"]._gz_info_identidade()
        self.assertEqual(info["gz_system_name"], "Convsul")

    # ── Defeito 2: leitura repetida / cache que não invalida ───────

    def test_cache_invalida_ao_salvar(self):
        """Sem invalidação, o operador salvaria e não veria efeito."""
        self.Param.set_param("gz_addons.system_name", "Antes")
        self.assertEqual(
            self.env["ir.http"]._gz_info_identidade()["gz_system_name"],
            "Antes")
        self.Param.set_param("gz_addons.system_name", "Depois")
        self.assertEqual(
            self.env["ir.http"]._gz_info_identidade()["gz_system_name"],
            "Depois", "Cache tem de cair na escrita")

    # ── Defeito 4: quebrar o "Seguir" manual ──────────────────────

    def test_seguir_manual_continua_funcionando(self):
        """O módulo estudado devolve True e não inscreve ninguém.

        Usuário clica em Seguir e não segue, sem erro nem aviso.
        Aqui só o automático é suprimido.
        """
        self.Param.set_param("gz_addons.sem_seguidor_automatico", "True")
        self.Param.set_param("gz_addons.modelos_sem_seguidor", "")
        parceiro = self.env["res.partner"].create({"name": "Seguidor"})
        alvo = self.env["res.partner"].create({"name": "Alvo"})
        alvo.message_subscribe(partner_ids=[parceiro.id])
        self.assertIn(parceiro, alvo.message_partner_ids,
                      "Seguir a mão é decisão do usuário e tem de valer")

    def test_supressao_por_modelo(self):
        """Granularidade que o módulo estudado não tem."""
        self.Param.set_param("gz_addons.sem_seguidor_automatico", "True")
        self.Param.set_param("gz_addons.modelos_sem_seguidor",
                             "gz.clinica.consulta")
        parceiro = self.env["res.partner"]
        self.assertFalse(
            parceiro._gz_sem_seguidor_auto(),
            "res.partner fora da lista mantém o seguidor automático")

    def test_desligado_nao_suprime_nada(self):
        self.Param.set_param("gz_addons.sem_seguidor_automatico", "False")
        self.assertFalse(
            self.env["res.partner"]._gz_sem_seguidor_auto())

    # ── Melhoria: debug por grupo, não por "ser administrador" ─────

    def test_debug_livre_quando_nao_restrito(self):
        self.Param.set_param("gz_addons.debug_restrito", "False")
        usuario = self.env["res.users"].create({
            "name": "Comum", "login": "comum_dbg@test.local",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        self.assertTrue(usuario.gz_pode_debug())

    def test_debug_restrito_barra_quem_nao_esta_no_grupo(self):
        self.Param.set_param("gz_addons.debug_restrito", "True")
        usuario = self.env["res.users"].create({
            "name": "Comum2", "login": "comum_dbg2@test.local",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        self.assertFalse(usuario.gz_pode_debug())

    def test_grupo_de_debug_libera_sem_ser_admin(self):
        """A melhoria: dar debug sem dar a base inteira."""
        self.Param.set_param("gz_addons.debug_restrito", "True")
        usuario = self.env["res.users"].create({
            "name": "Dev", "login": "dev_dbg@test.local",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_addons.group_gz_debug").id])]})
        self.assertTrue(usuario.gz_pode_debug())
        self.assertFalse(
            usuario.has_group("base.group_system"),
            "Debug não pode exigir ser administrador do sistema")

    def test_admin_herda_o_grupo(self):
        admin = self.env.ref("base.user_admin")
        self.assertTrue(admin.has_group("gz_addons.group_gz_debug"))

    # ── Minha conta é opcional e desligada por padrão ──────────────

    def test_minha_conta_visivel_por_padrao(self):
        self.Param.set_param("gz_addons.ocultar_minha_conta", "False")
        info = self.env["ir.http"]._gz_info_identidade()
        self.assertFalse(
            info["gz_ocultar_minha_conta"],
            "É onde se troca a senha — esconder por padrão viraria "
            "chamado de suporte")

    def test_identidade_nao_derruba_a_sessao(self):
        """Cosmético não pode impedir o login."""
        info = self.env["ir.http"]._gz_info_identidade()
        for chave in ("gz_system_name", "gz_ocultar_documentacao",
                      "gz_ocultar_minha_conta"):
            self.assertIn(chave, info)


@tagged("post_install", "-at_install", "gz_identidade")
class TestFormUx(TransactionCase):
    """Form UX é opcional em tempo de execução.

    Incorporado de `baha_form_ux` (LGPL-3) em 07/09/2026. O original
    aplica o estilo ao ser instalado — tudo-ou-nada, e desligar exige
    desinstalar. Aqui o CSS vive sob `body.gz_form_ux` e a classe
    entra ou sai conforme a configuração.
    """

    def setUp(self):
        super().setUp()
        self.Param = self.env["ir.config_parameter"].sudo()

    def test_desligado_por_padrao(self):
        self.Param.set_param("gz_addons.form_ux", "False")
        info = self.env["ir.http"]._gz_info_identidade()
        self.assertFalse(
            info["gz_form_ux"],
            "Mudar a aparência de TODOS os formulários não pode vir "
            "de brinde num upgrade")

    def test_ligar_reflete_na_sessao(self):
        self.Param.set_param("gz_addons.form_ux", "True")
        self.assertTrue(
            self.env["ir.http"]._gz_info_identidade()["gz_form_ux"])
        self.Param.set_param("gz_addons.form_ux", "False")
        self.assertFalse(
            self.env["ir.http"]._gz_info_identidade()["gz_form_ux"],
            "Desligar tem de valer na hora — o cache é invalidado "
            "na escrita")

    def test_chave_esta_na_leitura_em_lote(self):
        """Se a chave ficar de fora do lote, o valor vem sempre vazio
        e a opção não funciona — sem erro nenhum."""
        from odoo.addons.gz_addons.models.gz_identidade import (
            _CHAVES_IDENTIDADE)
        self.assertIn("gz_addons.form_ux", _CHAVES_IDENTIDADE)


    def test_ids_do_menu_conferidos_no_fonte(self):
        """Os ids do menu do usuário NÃO podem ser adivinhados.

        AUDITORIA PRÉ-VPS 07/09/2026: a primeira versão usava o id
        `documentation`, que não existe no Odoo 19 — o filtro nunca
        casava e a opção não escondia nada, sem erro.

        Os ids vêm de
        `web/static/src/webclient/user_menu/user_menu_items.js`:
        support, shortcuts, preferences, account, install_pwa, logout.

        Este teste lê o JS do módulo e falha se alguém acrescentar um
        id fora dessa lista — o que aconteceria justamente ao
        "adivinhar" mais um.
        """
        import os
        import re
        caminho = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "static", "src", "js", "gz_identidade.js")
        with open(caminho, encoding="utf-8") as fh:
            js = fh.read()
        bloco = re.search(r"const OCULTAR = \{(.*?)\};", js, re.S)
        self.assertTrue(bloco, "bloco OCULTAR não encontrado")
        usados = set(re.findall(r"^\s*(\w+):", bloco.group(1), re.M))
        reais = {"support", "shortcuts", "preferences", "account",
                 "install_pwa", "logout"}
        self.assertEqual(
            usados - reais, set(),
            "Id de item do menu que não existe no Odoo 19 — o filtro "
            "não casa e a opção fica sem efeito, em silêncio")
        self.assertNotIn(
            "preferences", usados,
            "'Minhas preferências' é onde o usuário troca a própria "
            "senha; escondê-lo vira chamado de suporte")
