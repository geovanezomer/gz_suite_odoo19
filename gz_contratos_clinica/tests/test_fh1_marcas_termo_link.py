# -*- coding: utf-8 -*-
"""FH1 (20/10/2026, pacote 2010a): as marcas do link dos termos assinados são a sentinela do servidor.

* `gz_termo_link_interno` — os campos do fluxo do link (endereço, revogação) e a volta de um link
  revogado só pelos botões ("Gerar novo link", "Revogar"). Com a chave forjada no contexto da RPC, o
  administrador reabria o link revogado com o MESMO endereço (que pode ter vazado) e regravava o
  endereço sem passar pelo botão (sem o registro no histórico do link).
* `gz_expurgo_retencao` — o registro de acesso (`gz.termo.link.log`) só sai pelo expurgo por
  retenção da rotina (e só o que venceu o prazo).

O servidor marca com `gz_marcas.MARCA` (`gz_clinica/models/gz_marcas.py`); o `True` (ou qualquer
valor) que o cliente manda não vale. Medido por perfil (subteste): na tag anterior falham os que
alcançavam a regra; os que o ACL já barra (só o administrador do sistema tem acesso aos links)
passam nas duas.
Rodar: --test-tags gz_up_fh1
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_base.models.gz_token import gz_hash_token
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

PERFIS = {
    "recepcao": "gz_clinica.group_recepcao",
    "gestor": "gz_clinica.group_gestor",
    "admin": "base.group_system",
}


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fh1")
class TestFH1MarcasDoLink(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.empresa = cls.env.company
        cls.u = {nome: new_test_user(cls.env, login="fh1_link_%s" % nome,
                                     groups="base.group_user," + grupos,
                                     company_id=cls.empresa.id,
                                     company_ids=[(6, 0, cls.empresa.ids)])
                 for nome, grupos in PERFIS.items()}
        cls.Link = cls.env["gz.termo.link"]
        cls.Log = cls.env["gz.termo.link.log"].sudo()

    def _barrado(self, fazer, *args):
        """Recusado (UserError/AccessError); o que passou é desfeito para não sujar o próximo."""
        try:
            with self.env.cr.savepoint() as ponto:
                fazer(*args)
                self.env.flush_all()
                ponto.rollback()
        except UserError:
            self.env.invalidate_all()
            return
        self.env.invalidate_all()
        self.fail("a chave forjada abriu a regra")

    def _revogado(self, nome):
        link = self.Link.create({"name": nome, "company_id": self.empresa.id})
        link.action_gerar()
        link.action_revogar()
        self.assertFalse(link.active)
        return link

    def test_link_revogado_nao_volta_nem_troca_de_endereco_com_a_marca_forjada(self):
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                link = self._revogado("Recepção %s" % quem)
                hash_antes = link.token_hash
                forjado = link.with_user(usuario).with_context(gz_termo_link_interno=True)
                self._barrado(forjado.write, {"active": True})
                self._barrado(forjado.write, {"token_hash": gz_hash_token("endereco-que-eu-sei"),
                                              "revogado_em": False, "revogado_por": False})
                link.invalidate_recordset()
                self.assertFalse(link.active, "o link revogado continua fechado")
                self.assertEqual(link.token_hash, hash_antes)

    def test_registro_de_acesso_nao_se_apaga_com_a_marca_forjada(self):
        for quem, usuario in self.u.items():
            with self.subTest(quem=quem):
                log = self.Log.create({"acao": "abriu", "ip": "10.0.0.1"})
                self.env.cr.execute(
                    "UPDATE gz_termo_link_log SET create_date = now() at time zone 'utc'"
                    " - interval '400 days' WHERE id = %s", (log.id,))
                self.env.invalidate_all()
                self._barrado(log.with_user(usuario).with_context(
                    gz_expurgo_retencao=True).unlink)
                self.assertTrue(log.exists())

    # ── guardas: os botões e a rotina ────────────────────────────────
    def test_os_botoes_e_a_rotina_continuam(self):
        admin = self.u["admin"]
        link = self.Link.with_user(admin).create({"name": "Guarda", "company_id": self.empresa.id})
        link.action_gerar()
        self.assertTrue(link.token_hash and link.gerado_por == admin)
        link.action_prorrogar()
        link.action_revogar()
        self.assertFalse(link.active)
        self.assertEqual(link.revogado_por, admin)
        link.action_gerar()          # endereço novo: o link volta a abrir
        self.assertTrue(link.active)
        self.assertFalse(link.revogado_em)
        link.active = False          # "Arquivar" pela tela é revogar
        self.assertTrue(link.revogado_em)
        velho = self.Log.create({"acao": "abriu", "ip": "10.0.0.2"})
        novo = self.Log.create({"acao": "abriu", "ip": "10.0.0.3"})
        self.env.cr.execute(
            "UPDATE gz_termo_link_log SET create_date = now() at time zone 'utc'"
            " - interval '400 days' WHERE id = %s", (velho.id,))
        self.env.invalidate_all()
        self.Log._cron_expurgo()
        self.assertFalse(velho.exists(), "a rotina de retenção apaga o que venceu")
        self.assertTrue(novo.exists())
        # a válvula do servidor (sentinela) segue respeitando o prazo de guarda
        with self.assertRaises(UserError):
            novo.with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertLess(fields.Datetime.now() - timedelta(days=1), novo.create_date)
