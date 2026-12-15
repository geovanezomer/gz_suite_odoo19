# -*- coding: utf-8 -*-
"""B2 (0811r) — "O que falta configurar" da clínica e as listas vazias que explicam.

* As verificações da clínica (procedimentos, especialidades, profissionais, catálogo de
  recompensas) saíram do gz_mcp e moram aqui, somadas no ponto `res.company._gz_pendencias()`.
* O gestor (Administrador da Clínica) abre a tela pelo menu "Pendências do gestor", sem ganhar
  outro direito além de ver a lista.
* UX-5: toda ação de lista do gz_clinica diz, quando vazia, o que aparece ali e o que fazer.
"""
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_pendencias")
class TestPendenciasClinica(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.outra = cls.env["res.company"].create({"name": "Unidade nova (B2 clínica)"})
        cls.gestor = cls.env["res.users"].create({
            "name": "Gestor B2", "login": "gestor_b2_pendencias",
            "company_id": cls.empresa.id,
            "company_ids": [Command.set((cls.empresa | cls.outra).ids)],
            "group_ids": [Command.set([cls.env.ref("base.group_user").id,
                                       cls.env.ref("gz_clinica.group_gestor").id])],
        })

    def _itens(self, empresa):
        return {i["chave"]: i for i in empresa._gz_pendencias_lista()}

    def test_sem_procedimento_impede_e_aponta_o_cadastro(self):
        self.env["gz.clinica.procedimento"].search([]).write({"active": False})
        item = self._itens(self.empresa).get("clinica.sem_procedimento")
        self.assertTrue(item)
        self.assertEqual(item["gravidade"], "impede")
        self.assertEqual(item["acao"], "gz_clinica.action_procedimento")

    def test_programa_de_indicacao_sem_catalogo(self):
        self.empresa.sudo().gz_referral_ativo = True
        self.env["gz.clinica.recompensa"].sudo().search([]).unlink()
        item = self._itens(self.empresa).get("indicacoes.catalogo_vazio")
        self.assertTrue(item)
        self.assertEqual(item["acao"], "gz_clinica.action_recompensa")

    def test_gestor_ve_as_cinco_unidades(self):
        """O gestor abre a tela e vê a unidade nova, mesmo sem direito no financeiro."""
        acao = self.env["res.company"].with_user(self.gestor)._gz_abrir_pendencias()
        linhas = self.env["gz.configuracao.pendencia"].with_user(self.gestor).search(
            acao["domain"])
        self.assertIn(self.outra, linhas.company_id)
        textos = " ".join(linhas.filtered(lambda l: l.company_id == self.outra).mapped("texto"))
        self.assertIn("diário", textos.lower(), "o financeiro da unidade nova também aparece")

    def test_menu_do_gestor(self):
        menu = self.env.ref("gz_clinica.menu_gz_pendencias_configuracao")
        self.assertEqual(menu.parent_id, self.env.ref("gz_clinica.menu_pendencias_gestor"))
        self.assertIn(self.env.ref("gz_clinica.group_gestor"), menu.group_ids)


@tagged("post_install", "-at_install", "gz_pendencias")
class TestListasVaziasExplicam(TransactionCase):
    """UX-5: lista vazia sem texto parece defeito ("sumiu"). Toda ação de lista do gz_clinica
    diz o que aparece ali e o que fazer."""

    def test_toda_lista_da_clinica_tem_texto_de_lista_vazia(self):
        dados = self.env["ir.model.data"].search([
            ("module", "=", "gz_clinica"), ("model", "=", "ir.actions.act_window")])
        faltam = []
        for acao in self.env["ir.actions.act_window"].browse(dados.mapped("res_id")):
            modos = (acao.view_mode or "").split(",")
            if not ({"list", "kanban"} & set(modos)):
                continue
            # o título + uma frase: "o que aparece aqui" e "o que fazer"
            if not acao.help or acao.help.count("<p") < 2:
                faltam.append(acao.get_external_id()[acao.id])
        self.assertFalse(sorted(faltam), "ações de lista sem texto de lista vazia")
