# -*- coding: utf-8 -*-
"""Cartões do repasse no painel da clínica (tarefa B1, §4.7 G7 e P4).

* Gestão — `repasse_previsto_mes`, "Repasse do mês": Σ `valor_repasse` das
  linhas não canceladas da competência, nas empresas marcadas;
* Profissional — `meu_repasse_previsto`, "Meu repasse do mês": o mesmo,
  só as linhas do próprio usuário (Q5: o médico que é gestor vê, na aba
  dele, só o dele).

Sem `sudo` (§3.5): o número sai do ambiente de quem olha, com as regras de
acesso. Quem não lê linha de repasse não recebe o cartão. Os cartões vêm
pelo gancho `_gz_cartoes` do contrato da onda 0, chamado direto: o resto
do painel é da R1.

Rodar: --test-tags gz_up_b1
"""
from dateutil.relativedelta import relativedelta

from odoo.tests import TransactionCase, tagged

CODIGOS = ("repasse_previsto_mes", "meu_repasse_previsto")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_b1")
class TestPainelRepasse(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e1 = cls.env.company
        cls.e2 = cls.env["res.company"].create(
            {"name": "Unidade 2 Painel Repasse (teste B1)"})
        for empresa in (cls.e1, cls.e2):
            empresa.partner_id.tz = "America/Sao_Paulo"
        cls.Ind = cls.env["gz.clinica.indicadores"]
        cls.Linha = cls.env["gz.clinica.repasse.linha"]

        def usuario(login, grupos, empresas):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "company_id": empresas[0].id,
                "company_ids": [(6, 0, [e.id for e in empresas])],
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id] + [
                    cls.env.ref(g).id for g in grupos])],
            })

        cls.u_gestor = usuario("gestor_painel_b1", ["gz_clinica.group_gestor"],
                               [cls.e1, cls.e2])
        cls.u_gestor_e1 = usuario("gestor_e1_painel_b1",
                                  ["gz_clinica.group_gestor"], [cls.e1])
        cls.u_med_a = usuario("med_a_painel_b1", ["gz_clinica.group_medico"],
                              [cls.e1, cls.e2])
        cls.u_med_b = usuario("med_b_painel_b1", ["gz_clinica.group_medico"],
                              [cls.e1])
        cls.u_med_gestor = usuario(
            "med_gestor_painel_b1",
            ["gz_clinica.group_medico", "gz_clinica.group_gestor"], [cls.e1])
        cls.u_recepcao = usuario("recepcao_painel_b1",
                                 ["gz_clinica.group_recepcao"], [cls.e1])

        def profissional(nome, empresa, user=None):
            return cls.env["hr.employee"].create({
                "name": nome, "company_id": empresa.id,
                "is_profissional_saude": True,
                "user_id": user.id if user else False})

        cls.prof_a = profissional("Dr. A Painel (B1)", cls.e1, cls.u_med_a)
        cls.prof_b = profissional("Dr. B Painel (B1)", cls.e1, cls.u_med_b)
        cls.prof_g = profissional("Dr. Gestor Painel (B1)", cls.e1,
                                  cls.u_med_gestor)
        cls.prof_x = profissional("Dra. X Painel (B1)", cls.e2)

        cls.periodo = cls.Ind._gz_periodo()
        cls.comp = cls.periodo["inicio"]

        def linha(prof, valor, estado="liberado", competencia=None, **extra):
            empresa = prof.company_id
            vals = {"company_id": empresa.id, "profissional_id": prof.id,
                    "competencia": competencia or cls.comp,
                    "data_execucao": competencia or cls.comp,
                    "quantidade": 1.0, "valor_repasse": valor,
                    "estado": estado,
                    "currency_id": empresa.currency_id.id}
            vals.update(extra)
            return cls.Linha.sudo().create(vals)

        linha(cls.prof_a, 30.0)
        linha(cls.prof_a, 4.0, estado="previsto")
        linha(cls.prof_a, -2.0, tipo_linha="ajuste")
        linha(cls.prof_a, 90.0, estado="cancelado")
        linha(cls.prof_a, 11.0,
              competencia=cls.comp - relativedelta(months=1))
        linha(cls.prof_b, 50.0, estado="apurado")
        linha(cls.prof_g, 13.0)
        linha(cls.prof_x, 70.0)
        # e1: 30 + 4 − 2 + 50 + 13 = 95; e2: 70.

    # ------------------------------------------------------------------
    def _cartao(self, user, perfil, codigo, empresas=None):
        Ind = self.Ind.with_user(user)
        cartoes = [c for c in Ind._gz_cartoes(
            perfil, self.periodo, empresas or Ind.env.companies)
            if c.get("codigo") in CODIGOS]
        achados = [c for c in cartoes if c["codigo"] == codigo]
        self.assertLessEqual(len(achados), 1)
        self.assertEqual(len(cartoes), len(achados),
                         "Cartão de repasse de outro perfil: %s" % cartoes)
        return achados[0] if achados else None

    def _confere_formato(self, cartao, perfil):
        self.assertEqual(cartao["perfil"], perfil)
        self.assertIsInstance(cartao["sequencia"], int)
        self.assertTrue(cartao["titulo"])
        self.assertTrue(cartao["formula"])
        self.assertEqual(cartao["formato"], "brl")
        self.assertIsNone(cartao["semaforo"], "§4.7: repasse é sem cor.")
        self.assertIsNone(cartao["comparacao"])
        self.assertEqual(cartao["escopo"], "empresa")
        acao = cartao["acao"]
        self.assertEqual(acao["type"], "ir.actions.act_window")
        self.assertEqual(acao["res_model"], "gz.clinica.repasse.linha")

    def _soma_da_acao(self, user, cartao):
        """O clique abre exatamente as linhas que somaram o número."""
        linhas = self.Linha.with_user(user).search(cartao["acao"]["domain"])
        return round(sum(linhas.mapped("valor_repasse")), 2)

    # ══════════════════════════════════════════════════════════════════
    # G7 — Gestão
    # ══════════════════════════════════════════════════════════════════
    def test_gestao_repasse_do_mes_soma_a_competencia(self):
        cartao = self._cartao(self.u_gestor, "gestao", "repasse_previsto_mes")
        self.assertTrue(cartao, "O gestor não recebeu o cartão do repasse.")
        self._confere_formato(cartao, "gestao")
        # Não cancelado, da competência, nas duas empresas marcadas.
        self.assertEqual(cartao["valor"], 165.0)
        self.assertEqual(self._soma_da_acao(self.u_gestor, cartao), 165.0)
        # Só a unidade 1 marcada no seletor.
        so_e1 = self._cartao(self.u_gestor, "gestao", "repasse_previsto_mes",
                             empresas=self.e1)
        self.assertEqual(so_e1["valor"], 95.0)

    def test_gestao_sem_sudo_respeita_as_empresas_do_usuario(self):
        """Pedir a unidade 2 não a mostra a quem não tem acesso a ela."""
        cartao = self._cartao(self.u_gestor_e1, "gestao",
                              "repasse_previsto_mes",
                              empresas=self.e1 | self.e2)
        self.assertEqual(cartao["valor"], 95.0)

    # ══════════════════════════════════════════════════════════════════
    # P4 — Profissional
    # ══════════════════════════════════════════════════════════════════
    def test_profissional_ve_so_o_proprio_repasse(self):
        cartao = self._cartao(self.u_med_a, "profissional",
                              "meu_repasse_previsto")
        self.assertTrue(cartao, "O médico não recebeu o cartão do repasse.")
        self._confere_formato(cartao, "profissional")
        self.assertEqual(cartao["valor"], 32.0)
        self.assertEqual(self._soma_da_acao(self.u_med_a, cartao), 32.0)
        self.assertEqual(self._cartao(
            self.u_med_b, "profissional", "meu_repasse_previsto")["valor"],
            50.0)

    def test_medico_gestor_ve_so_o_dele_na_aba_profissional(self):
        """Q5: a regra do gestor deixa ler tudo; a aba dele filtra."""
        dele = self._cartao(self.u_med_gestor, "profissional",
                            "meu_repasse_previsto")
        self.assertEqual(dele["valor"], 13.0)
        self.assertEqual(self._soma_da_acao(self.u_med_gestor, dele), 13.0)
        gestao = self._cartao(self.u_med_gestor, "gestao",
                              "repasse_previsto_mes")
        self.assertEqual(gestao["valor"], 95.0)

    def test_sem_acesso_ao_repasse_nao_recebe_cartao(self):
        """A recepção não lê linha de repasse: cartão nenhum, em perfil
        nenhum (e nenhum erro de acesso)."""
        self.assertFalse(
            self.Linha.with_user(self.u_recepcao).has_access("read"))
        for perfil, codigo in (("recepcao", "repasse_previsto_mes"),
                               ("gestao", "repasse_previsto_mes"),
                               ("profissional", "meu_repasse_previsto")):
            self.assertIsNone(
                self._cartao(self.u_recepcao, perfil, codigo), perfil)

    def test_perfil_recepcao_nao_tem_cartao_de_repasse(self):
        """§4.7: o repasse aparece na Gestão e no Profissional, não na
        Recepção — nem para quem lê as linhas."""
        self.assertIsNone(self._cartao(self.u_gestor, "recepcao",
                                       "repasse_previsto_mes"))
