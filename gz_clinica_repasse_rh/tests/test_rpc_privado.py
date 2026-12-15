# -*- coding: utf-8 -*-
"""RPC do "Trazer produção" (AC8, onda a5 — reauditoria 16/10/2026).

`gz.repasse.action_gz_trazer_producao` é botão do formulário do repasse do RH e lê/escreve as linhas
de repasse da clínica em `sudo` (o RH não lê as linhas: têm paciente e procedimento). No Odoo 19 o
`call_button` não confere acesso aos ids, então a conferência tem de estar no método, ANTES do
`sudo`: o `check_access("write")` no repasse (ACL de escrita = RH; regra global de empresa do RH)
já estava lá desde a B1. Estes testes provam, por RPC, que a conferência barra e que o RH continua.

Sem vermelho: o código já conferia (decisão da AC8 — só o teste). Guardas:
test_trazer_producao_por_rpc_exige_o_rh, test_rh_de_outra_unidade_nao_traz,
test_rh_da_unidade_traz_pela_tela.
"""
from datetime import date

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

COMP = date(2026, 9, 1)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac8")
class TestTrazerProducaoRpc(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.emp_a = env["res.company"].create({"name": "Unidade A Repasse AC8"})
        cls.emp_b = env["res.company"].create({"name": "Unidade B Repasse AC8"})

        def usuario(login, grupos, empresas):
            return new_test_user(env, login=login, groups=grupos, company_id=empresas[0].id,
                                 company_ids=[(6, 0, [e.id for e in empresas])])

        cls.portal = usuario("ac8_rep_portal", "base.group_portal", [cls.emp_a])
        cls.interno = usuario("ac8_rep_interno", "base.group_user", [cls.emp_a])
        cls.atacantes = [cls.portal, cls.interno]
        if env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False):
            cls.atacantes.append(usuario(
                "ac8_rep_secretaria", "base.group_user,gz_clinica_adesao.group_conferencia",
                [cls.emp_a]))
        cls.medico_a = usuario("ac8_rep_medico", "base.group_user,gz_clinica.group_medico",
                               [cls.emp_a])
        cls.atacantes.append(cls.medico_a)   # lê o próprio repasse, não o monta
        cls.rh_a = usuario("ac8_rep_rh_a", "base.group_user,hr.group_hr_user", [cls.emp_a])
        cls.rh_b = usuario("ac8_rep_rh_b", "base.group_user,hr.group_hr_user", [cls.emp_b])

        Funcionario = env["hr.employee"]
        cls.prof_a = Funcionario.create({
            "name": "Dr. A Repasse AC8", "company_id": cls.emp_a.id, "user_id": cls.medico_a.id,
            "is_profissional_saude": True, "gz_modelo_repasse": "fixo",
            "gz_origem_quantidade": "clinica"})
        cls.repasse_a = env["gz.repasse"].create({
            "employee_id": cls.prof_a.id, "competencia": COMP, "company_id": cls.emp_a.id})
        cls.linha = env["gz.clinica.repasse.linha"].sudo().create({
            "company_id": cls.emp_a.id, "profissional_id": cls.prof_a.id, "competencia": COMP,
            "data_execucao": COMP, "quantidade": 1.0, "valor_repasse": 30.0,
            "estado": "liberado", "currency_id": cls.emp_a.currency_id.id})

    def _apertar(self, usuario, contexto=None):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)
        try:
            resultado = ("ok", self.make_jsonrpc_request(
                "/web/dataset/call_button/gz.repasse/action_gz_trazer_producao",
                {"model": "gz.repasse", "method": "action_gz_trazer_producao",
                 "args": [self.repasse_a.ids], "kwargs": {"context": contexto or {}}}))
        except JsonRpcException as erro:
            resultado = ("erro", str(erro))
        self.env.invalidate_all()
        return resultado

    def _situacao(self):
        return (self.linha.estado, self.linha.gz_repasse_id.id,
                len(self.repasse_a.acrescimo_ids))

    def test_trazer_producao_por_rpc_exige_o_rh(self):
        """Portal, interno sem papel, secretária e o próprio médico: erro, e nada se apura."""
        situacao = {u.login: self._apertar(u)[0] for u in self.atacantes}
        self.assertEqual(situacao, {u.login: "erro" for u in self.atacantes})
        self.assertEqual(self._situacao(), ("liberado", False, 0))

    def test_rh_de_outra_unidade_nao_traz(self):
        """O RH da B não traz a produção do repasse da A — nem forjando a empresa no contexto."""
        for contexto in ({}, {"allowed_company_ids": self.emp_a.ids}):
            self.assertEqual(self._apertar(self.rh_b, contexto)[0], "erro", contexto)
        self.assertEqual(self._situacao(), ("liberado", False, 0))

    def test_rh_da_unidade_traz_pela_tela(self):
        """Guarda: o RH da unidade aperta o botão e a linha fica apurada no repasse."""
        status, resultado = self._apertar(self.rh_a)
        self.assertEqual(status, "ok", resultado)
        self.assertEqual(self._situacao(), ("apurado", self.repasse_a.id, 1))
