# -*- coding: utf-8 -*-
"""Relatórios do caixa das unidades (tarefa T10, REL-11).

Rodar: --test-tags gz_up_t10

"Caixas das unidades" é a consulta do gestor e do CONTADOR. O menu ficava
dentro de Recepção, cujo pai só aparece para recepção, gestor e
administrador (`gz_clinica/views/menus.xml`): quem era só do financeiro
(`account.group_account_user`) tinha a ação, a ACL e o grupo no item — e
nunca via o menu, porque submenu só aparece com o pai visível
(`ir_ui_menu._visible_menu_ids`). Agora fica em Relatórios › Financeiro,
cujo pai já lista o financeiro.
"""
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.tests.test_relatorios_medidas import (
    falhas_das_buscas,
    falhas_das_medidas,
)

CAIXA_RELATORIOS = (
    # (menu, ação)
    ("gz_clinica_caixa.menu_caixa_conferencia",
     "gz_clinica_caixa.action_caixa_conferencia"),
    ("gz_clinica_caixa.menu_caixa_movimentos_rel",
     "gz_clinica_caixa.action_caixa_movimentos_rel"),
)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t10")
class TestCaixaRelatorios(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # O contador: financeiro e NENHUM papel da clínica. O ícone
        # "Clínica" é decisão do `gz_perfil_acesso` quando instalado (o
        # menu raiz passa a exigir "Ver menu: Clínica", dado pelo "Perfil:
        # Clínica"); o que este módulo controla — e o teste prova — é a
        # cadeia DENTRO da Clínica até o relatório.
        ver_clinica = cls.env.ref("gz_perfil_acesso.group_ver_clinica",
                                  raise_if_not_found=False)
        cls.contador = cls._usuario(
            "contador", "account.group_account_user", extra=ver_clinica)
        cls.gestor = cls._usuario("gestor", "gz_clinica.group_gestor")
        cls.recepcao = cls._usuario("recep", "gz_clinica.group_recepcao")

    @classmethod
    def _usuario(cls, login, *grupos, extra=None):
        ids = [cls.env.ref("base.group_user").id,
               *[cls.env.ref(g).id for g in grupos]]
        if extra:
            ids += extra.ids
        return cls.env["res.users"].create({
            "name": "T10 caixa %s" % login,
            "login": "t10_caixa_%s" % login,
            "group_ids": [Command.set(ids)],
        })

    def _ve(self, usuario, xmlid):
        """A cadeia inteira até a raiz, como o cliente monta o menu."""
        visiveis = self.env["ir.ui.menu"].with_user(
            usuario)._visible_menu_ids()
        menu = self.env.ref(xmlid)
        while menu:
            if menu.id not in visiveis:
                return False
            menu = menu.parent_id
        return True

    # ── Vermelho 5 ────────────────────────────────────────────────────
    def test_contador_ve_caixas_das_unidades(self):
        """Só com `account.group_account_user`: vê os dois relatórios do
        caixa e nenhuma outra seção dos relatórios da clínica."""
        for menu, _acao in CAIXA_RELATORIOS:
            self.assertTrue(self._ve(self.contador, menu), menu)
        for secao in ("menu_rel_sec_atendimento", "menu_rel_sec_convenio",
                      "menu_rel_sec_qualidade", "menu_recepcao"):
            self.assertFalse(
                self._ve(self.contador, "gz_clinica.%s" % secao), secao)

    def test_menus_do_caixa_em_relatorios_financeiro(self):
        financeiro = self.env.ref("gz_clinica.menu_rel_sec_financeiro")
        esperado = (self.env.ref("gz_clinica.group_gestor")
                    | self.env.ref("base.group_system")
                    | self.env.ref("account.group_account_user"))
        for menu, acao in CAIXA_RELATORIOS:
            item = self.env.ref(menu)
            self.assertEqual(item.parent_id, financeiro, menu)
            self.assertEqual(item.group_ids, esperado, menu)
            self.assertEqual(item.action, self.env.ref(acao), menu)

    def test_gestor_ve_caixas_das_unidades(self):
        """O gestor também consulta: lê `gz.caixa.dia` e `gz.caixa.movimento`
        (ACL só de leitura, aplicada pelo integrador da onda 1) e vê os
        menus de Relatórios > Financeiro."""
        Acesso = self.env["ir.model.access"].with_user(self.gestor)
        for modelo in ("gz.caixa.dia", "gz.caixa.movimento"):
            self.assertTrue(Acesso.check(modelo, "read", raise_exception=False),
                            modelo)
            self.assertFalse(Acesso.check(modelo, "write",
                                          raise_exception=False), modelo)
        for menu, _acao in CAIXA_RELATORIOS:
            self.assertTrue(self._ve(self.gestor, menu), menu)

    def test_recepcao_continua_com_o_caixa_e_sem_os_relatorios(self):
        self.assertTrue(
            self._ve(self.recepcao, "gz_clinica_caixa.menu_caixa_recepcao"))
        for menu, _acao in CAIXA_RELATORIOS:
            self.assertFalse(self._ve(self.recepcao, menu), menu)

    # ── Vermelho 1 (parte do caixa) ───────────────────────────────────
    def test_caixas_e_movimentos_tem_pivo_que_agrega(self):
        """REL-11: unidade × mês (entradas, saídas, diferença) e
        categoria × mês (valor). Monetário com moeda `related` não
        gravada: o pivô pede `currency_id:array_agg_distinct` e
        `:sum_currency` — tem de resolver."""
        for modelo in ("gz.caixa.dia", "gz.caixa.movimento"):
            self.assertTrue(self.env["ir.ui.view"].search_count([
                ("model", "=", modelo), ("type", "=", "pivot")]), modelo)
        for _menu, acao in CAIXA_RELATORIOS:
            modos = self.env.ref(acao).view_mode.split(",")
            self.assertEqual(modos[0], "pivot", acao)
            self.assertIn("list", modos, acao)
            self.assertTrue(self.env.ref(acao).help, acao)
        env = self.env(user=self.env.ref("base.user_admin"))
        falhas = falhas_das_medidas(env, ["gz_clinica_caixa"])
        falhas += falhas_das_buscas(env, [a for _m, a in CAIXA_RELATORIOS])
        self.assertFalse(falhas, "Medida ou filtro que quebra a tela:\n  "
                         + "\n  ".join(falhas))

    def test_favoritos_compartilhados_do_caixa(self):
        Filtro = self.env["ir.filters"]
        for _menu, acao in CAIXA_RELATORIOS:
            favoritos = Filtro.search(
                [("action_id", "=", self.env.ref(acao).id)])
            self.assertTrue(2 <= len(favoritos) <= 4, acao)
            self.assertFalse(favoritos.user_ids, acao)
