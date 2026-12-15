# -*- coding: utf-8 -*-
"""Personificação: assumir a sessão de outro usuário.

O administrador precisa ver o portal como o paciente vê, e a fila como
a recepcionista vê. Descrever a tela não substitui abri-la — metade dos
defeitos encontrados em 30/08/2026 apareceu porque quem testava estava
logado como interno, e o interno lê tudo.

**As guardas são o que separa isto de um buraco de segurança**, e é o
que estes testes provam.
"""
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, UserError


@tagged("post_install", "-at_install", "gz_impersonate")
class TestImpersonate(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Users = cls.env["res.users"]
        cls.Log = cls.env["gz.impersonate.log"]
        cls.g_imp = cls.env.ref("gz_addons.group_gz_impersonate")
        cls.g_clin = cls.env.ref("gz_addons.group_gz_impersonate_clinico")

        cls.autor = cls.Users.create({
            "name": "Autor Imp (teste)", "login": "gz_imp_autor",
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id, cls.g_imp.id])],
        })
        cls.comum = cls.Users.create({
            "name": "Comum Imp (teste)", "login": "gz_imp_comum",
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id])],
        })

    def _como_autor(self, registro):
        return registro.with_user(self.autor)

    # ══════════════════════════════════════════════════════════════════
    # O caminho feliz
    # ══════════════════════════════════════════════════════════════════
    def test_quem_tem_o_grupo_pode(self):
        self.assertTrue(
            self._como_autor(self.comum)._gz_checar_personificacao())

    def test_botao_devolve_a_url(self):
        acao = self._como_autor(self.comum).action_gz_personificar()
        self.assertEqual(acao["type"], "ir.actions.act_url")
        self.assertIn(str(self.comum.id), acao["url"])

    def test_sem_o_grupo_e_recusado(self):
        """A verificação vive no MODELO, não no controller.

        Controller que valida sozinho deixa o modelo desprotegido para
        quem chamar pela API.
        """
        with self.assertRaises(AccessError):
            self.comum.with_user(self.comum)._gz_checar_personificacao()

    # ══════════════════════════════════════════════════════════════════
    # As guardas
    # ══════════════════════════════════════════════════════════════════
    def test_NAO_assume_administrador_do_sistema(self):
        """**Escada de privilégio.**

        Sem esta guarda, quem tem o direito de personificar assume a
        sessão do administrador e passa a poder tudo — inclusive
        conceder a si mesmo o que faltava.

        Nenhum dos dois módulos de mercado avaliados verifica isso.
        """
        admin = self.Users.create({
            "name": "Admin Imp (teste)", "login": "gz_imp_admin",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("base.group_system").id])],
        })
        with self.assertRaises(AccessError):
            self._como_autor(admin)._gz_checar_personificacao()

    def test_NAO_assume_profissional_sem_permissao_clinica(self):
        """A sessão de um médico dá acesso ao prontuário de TODOS os
        pacientes dele, sem que nenhum saiba."""
        if "gz.clinica.consulta" not in self.env:
            self.skipTest("gz_clinica não instalado")
        medico = self.Users.create({
            "name": "Medico Imp (teste)", "login": "gz_imp_medico",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_medico").id])],
        })
        with self.assertRaises(AccessError):
            self._como_autor(medico)._gz_checar_personificacao()

    def test_COM_permissao_clinica_pode(self):
        if "gz.clinica.consulta" not in self.env:
            self.skipTest("gz_clinica não instalado")
        self.autor.group_ids = [(4, self.g_clin.id)]
        medico = self.Users.create({
            "name": "Medico2 Imp (teste)", "login": "gz_imp_medico2",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_medico").id])],
        })
        self.assertTrue(
            self._como_autor(medico)._gz_checar_personificacao())

    def test_NAO_assume_a_si_mesmo(self):
        with self.assertRaises(UserError):
            self._como_autor(self.autor)._gz_checar_personificacao()

    def test_NAO_assume_arquivado(self):
        self.comum.active = False
        with self.assertRaises(UserError):
            self._como_autor(self.comum)._gz_checar_personificacao()
        self.comum.active = True

    # ══════════════════════════════════════════════════════════════════
    # A trilha é IMUTÁVEL
    # ══════════════════════════════════════════════════════════════════
    def _log(self):
        return self.Log.sudo().create({
            "autor_id": self.autor.id, "alvo_id": self.comum.id,
        })

    def test_trilha_nao_pode_ser_editada(self):
        """Auditoria que o auditado pode alterar não é auditoria."""
        log = self._log()
        with self.assertRaises(UserError):
            log.write({"alvo_id": self.autor.id})

    def test_trilha_nao_pode_ser_apagada(self):
        with self.assertRaises(UserError):
            self._log().unlink()

    def test_fim_pode_ser_gravado_UMA_vez(self):
        """Fechar o registro é parte do ciclo; reescrever não é."""
        from odoo import fields
        log = self._log()
        log.write({"fim": fields.Datetime.now()})
        self.assertTrue(log.fim)
        with self.assertRaises(UserError):
            log.write({"fim": fields.Datetime.now()})

    def test_ninguem_tem_permissao_de_apagar_no_ACL(self):
        """Nem o administrador. A view reforça, o modelo impede, e a
        ACL não concede — três camadas para o mesmo fim.

        **Só `perm_unlink`.** A primeira versão exigia `perm_write`
        falso também, e isso é errado: o controller precisa gravar o
        `fim` ao encerrar. Quem impede a reescrita é o `write` do
        modelo, que só aceita esse campo e uma vez só.
        """
        acessos = self.env["ir.model.access"].search(
            [("model_id.model", "=", "gz.impersonate.log")])
        self.assertTrue(acessos)
        for acesso in acessos:
            self.assertFalse(acesso.perm_unlink, acesso.name)
