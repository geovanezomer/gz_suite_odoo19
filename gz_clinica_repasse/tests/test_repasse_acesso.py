# -*- coding: utf-8 -*-
"""Repasse: quem lê e quem edita (tarefa T9 do upgrade clínico).

Decisão 6 do dono: o profissional vê só o próprio repasse. As regras e as
linhas filtram por `profissional_id.user_id = user.id` para médico e
dentista — o mesmo padrão de `rule_consulta_profissional` —, por empresa
para todos, e só a Configuração da Clínica edita regra.

Duas empresas de propósito: o médico A tem acesso às DUAS, e mesmo assim
não lê o que é do médico B; o gestor da unidade 1 não lê a unidade 2.

Rodar: --test-tags gz_up_t9
"""
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t9")
class TestRepasseAcesso(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e1 = cls.env.company
        cls.e2 = cls.env["res.company"].create(
            {"name": "Unidade 2 Repasse (teste T9)"})
        cls.Linha = cls.env["gz.clinica.repasse.linha"]
        cls.Regra = cls.env["gz.clinica.repasse.regra"]

        def usuario(login, grupos, empresas):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "company_id": empresas[0].id,
                "company_ids": [(6, 0, [e.id for e in empresas])],
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id] + [
                    cls.env.ref(g).id for g in grupos])],
            })

        cls.u_med_a = usuario("med_a_repasse_t9", ["gz_clinica.group_medico"],
                              [cls.e1, cls.e2])
        cls.u_med_b = usuario("med_b_repasse_t9", ["gz_clinica.group_medico"],
                              [cls.e2])
        cls.u_dent_c = usuario("dent_c_repasse_t9",
                               ["gz_clinica.group_dentista"], [cls.e1])
        cls.u_gestor = usuario("gestor_repasse_t9",
                               ["gz_clinica.group_gestor"], [cls.e1])
        cls.u_gestor_rede = usuario("rede_repasse_t9",
                                    ["gz_clinica.group_gestor"],
                                    [cls.e1, cls.e2])
        cls.u_config = usuario("config_repasse_t9",
                               ["gz_clinica.group_configuracao"], [cls.e1])
        cls.u_rh = usuario("rh_repasse_t9", ["hr.group_hr_user"], [cls.e1])
        cls.u_rh_config = usuario(
            "rh_config_repasse_t9",
            ["hr.group_hr_user", "gz_clinica.group_configuracao"], [cls.e1])

        def profissional(nome, user, empresa):
            return cls.env["hr.employee"].create({
                "name": nome, "user_id": user.id, "company_id": empresa.id,
                "is_profissional_saude": True})

        cls.prof_a = profissional("Dr. A Repasse (T9)", cls.u_med_a, cls.e1)
        cls.prof_b = profissional("Dr. B Repasse (T9)", cls.u_med_b, cls.e2)
        cls.prof_c = profissional("Dra. C Repasse (T9)", cls.u_dent_c, cls.e1)

        def regra(prof):
            return cls.Regra.sudo().create({
                "profissional_id": prof.id, "modo": "fixo",
                "valor_fixo": 10.0, "vigencia_inicio": date(2020, 1, 1)})

        cls.regra_a = regra(cls.prof_a)
        cls.regra_b = regra(cls.prof_b)
        cls.regra_c = regra(cls.prof_c)

        def linha(prof):
            return cls.Linha.sudo().create({
                "company_id": prof.company_id.id,
                "profissional_id": prof.id,
                "competencia": date(2026, 10, 1),
                "data_execucao": date(2026, 10, 5),
                "quantidade": 1.0,
                "valor_repasse": 10.0,
                "estado": "liberado",
                "currency_id": prof.company_id.currency_id.id,
            })

        cls.linha_a = linha(cls.prof_a)
        cls.linha_b = linha(cls.prof_b)
        cls.linha_c = linha(cls.prof_c)
        cls.todas_linhas = cls.linha_a | cls.linha_b | cls.linha_c
        cls.todas_regras = cls.regra_a | cls.regra_b | cls.regra_c

    def _linhas_de(self, user):
        return self.Linha.with_user(user).search(
            [("id", "in", self.todas_linhas.ids)])

    def _regras_de(self, user):
        return self.Regra.with_user(user).search(
            [("id", "in", self.todas_regras.ids)])

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 8
    # ══════════════════════════════════════════════════════════════════
    def test_08_medico_nao_le_linhas_nem_regras_de_outro(self):
        """Médico A (com acesso às duas empresas) só lê o que é dele."""
        self.assertEqual(self._linhas_de(self.u_med_a).ids, self.linha_a.ids)
        self.assertEqual(self._regras_de(self.u_med_a).ids, self.regra_a.ids)
        # Ler direto pelo id também é recusado — a outra empresa e o
        # colega da mesma empresa.
        for alheia in (self.linha_b, self.linha_c):
            with self.assertRaises(AccessError):
                alheia.with_user(self.u_med_a).read(["valor_repasse"])
        for alheia in (self.regra_b, self.regra_c):
            with self.assertRaises(AccessError):
                alheia.with_user(self.u_med_a).read(["valor_fixo"])
        # O mesmo vale para o médico B e para a dentista C.
        self.assertEqual(self._linhas_de(self.u_med_b).ids, self.linha_b.ids)
        self.assertEqual(self._regras_de(self.u_med_b).ids, self.regra_b.ids)
        self.assertEqual(self._linhas_de(self.u_dent_c).ids, self.linha_c.ids)
        self.assertEqual(self._regras_de(self.u_dent_c).ids, self.regra_c.ids)

    # ══════════════════════════════════════════════════════════════════
    # Empresa e papéis
    # ══════════════════════════════════════════════════════════════════
    def test_gestor_le_a_unidade_dele_e_nao_a_outra(self):
        self.assertEqual(set(self._linhas_de(self.u_gestor).ids),
                         set((self.linha_a | self.linha_c).ids))
        self.assertEqual(set(self._regras_de(self.u_gestor).ids),
                         set((self.regra_a | self.regra_c).ids))
        with self.assertRaises(AccessError):
            self.linha_b.with_user(self.u_gestor).read(["valor_repasse"])

    def test_gestor_com_as_duas_empresas_le_tudo(self):
        self.assertEqual(set(self._linhas_de(self.u_gestor_rede).ids),
                         set(self.todas_linhas.ids))
        self.assertEqual(set(self._regras_de(self.u_gestor_rede).ids),
                         set(self.todas_regras.ids))

    def test_so_a_configuracao_edita_regra(self):
        """Regra é combinado com o profissional: concessão manual."""
        vals = {"profissional_id": self.prof_c.id, "modo": "fixo",
                "valor_fixo": 5.0, "vigencia_inicio": date(2019, 1, 1),
                "vigencia_fim": date(2019, 12, 31)}
        for quem in (self.u_gestor, self.u_med_a, self.u_dent_c):
            with self.assertRaises(AccessError):
                self.Regra.with_user(quem).create(vals)
            with self.assertRaises(AccessError):
                self.regra_c.with_user(quem).write({"valor_fixo": 99.0})
        nova = self.Regra.with_user(self.u_config).create(vals)
        nova.with_user(self.u_config).write({"valor_fixo": 6.0})
        self.assertEqual(nova.valor_fixo, 6.0)

    def test_ninguem_cria_linha_a_mao(self):
        """A linha nasce da execução; nem o gestor a cria."""
        with self.assertRaises(AccessError):
            self.Linha.with_user(self.u_gestor).create({
                "company_id": self.e1.id, "profissional_id": self.prof_a.id,
                "competencia": date(2026, 10, 1),
                "currency_id": self.e1.currency_id.id})

    def test_momento_do_profissional_so_quem_edita_regras(self):
        """O momento é parte do combinado, como as regras."""
        with self.assertRaisesRegex(UserError, "Configuração da Clínica"):
            self.prof_a.with_user(self.u_rh).write(
                {"gz_repasse_momento": "recebido"})
        self.prof_a.with_user(self.u_rh_config).write(
            {"gz_repasse_momento": "recebido"})
        self.assertEqual(self.prof_a.gz_repasse_momento, "recebido")
        # O RH continua editando o resto da ficha.
        self.prof_a.with_user(self.u_rh).write({"mobile_phone": "48999990000"})
        self.assertEqual(self.prof_a.mobile_phone, "48999990000")

    def test_medico_le_o_proprio_momento_pela_ficha_publica(self):
        self.assertEqual(
            self.prof_a.with_user(self.u_med_a).gz_repasse_momento, "empresa")

    # ══════════════════════════════════════════════════════════════════
    # Telas (REL-06, REL-07, "Meu repasse", regras, ficha, configuração)
    # ══════════════════════════════════════════════════════════════════
    def _abrir(self, user, xmlid):
        """As visões da ação, como o cliente pede, para o usuário."""
        acao = self.env.ref(xmlid)
        Modelo = self.env[acao.res_model].with_user(user)
        visoes = [list(v) for v in acao.views]
        visoes.append([acao.search_view_id.id or False, "search"])
        return Modelo, Modelo.get_views(visoes)

    def test_telas_abrem_para_cada_perfil(self):
        casos = [
            (self.u_gestor, "gz_clinica_repasse.action_rel_repasses"),
            (self.u_gestor, "gz_clinica_repasse.action_conf_sem_regra"),
            (self.u_gestor, "gz_clinica_repasse.action_conf_sem_procedimento"),
            (self.u_gestor, "gz_clinica_repasse.action_conf_aguardando"),
            (self.u_med_a, "gz_clinica_repasse.action_meu_repasse"),
            (self.u_dent_c, "gz_clinica_repasse.action_meu_repasse"),
            (self.u_config, "gz_clinica_repasse.action_regras_repasse"),
        ]
        for user, xmlid in casos:
            with self.subTest(acao=xmlid, user=user.login):
                _modelo, visoes = self._abrir(user, xmlid)
                self.assertTrue(visoes["views"])

    def test_medidas_do_pivo_agregam(self):
        """Contagem e as três medidas, por profissional × competência."""
        for user, esperado in ((self.u_gestor, 20.0), (self.u_med_a, 10.0)):
            Linha = self.Linha.with_user(user)
            grupos = Linha.formatted_read_group(
                [("id", "in", self.todas_linhas.ids)],
                ["competencia:month"],
                ["__count", "quantidade:sum", "valor_base:sum",
                 "valor_repasse:sum"])
            self.assertEqual(sum(g["valor_repasse:sum"] for g in grupos),
                             esperado)

    def test_meu_repasse_filtra_o_proprio_mesmo_para_quem_e_gestor(self):
        """O médico que também é gestor vê, no "Meu repasse", só o dele."""
        self.u_med_a.group_ids = [(4, self.env.ref("gz_clinica.group_gestor").id)]
        acao = self.env.ref("gz_clinica_repasse.action_meu_repasse")
        dominio = safe_eval(acao.domain, {"uid": self.u_med_a.id})
        vistas = self.Linha.with_user(self.u_med_a).search(
            dominio + [("id", "in", self.todas_linhas.ids)])
        self.assertEqual(vistas, self.linha_a)

    def test_ficha_e_configuracao_abrem(self):
        ficha = self.env["hr.employee"].with_user(self.u_rh_config).get_views(
            [[False, "form"]])
        arco = ficha["views"]["form"]["arch"]
        self.assertIn("gz_repasse_profissional", arco)
        self.assertIn("Sem regra cadastrada, o repasse é R$ 0,00.", arco)
        admin = self.env.ref("base.user_admin")
        config = self.env["res.config.settings"].with_user(admin).get_views(
            [[False, "form"]])
        self.assertIn("gz_clinica_repasse", config["views"]["form"]["arch"])
