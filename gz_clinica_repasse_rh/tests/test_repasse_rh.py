# -*- coding: utf-8 -*-
"""Ponte do repasse da clínica com o repasse do RH (tarefa B1).

Decisão D2: as regras da clínica mandam no VARIÁVEL; o RH segue com o fixo
e o fiscal. A produção chega ao `gz.repasse` como UM acréscimo "Produção da
clínica", trazido por botão, e as linhas que o compõem ficam apuradas
apontando para o repasse (D9: a apuração é o `gz.repasse`).

O que estes testes fixam, na ordem dos vermelhos da decisão (§4.3):

1. "Trazer produção" soma as linhas LIBERADAS do profissional, da empresa e
   das competências até a do repasse num acréscimo e as apura;
2. o segundo repasse da mesma competência não traz produção de novo;
3. produção não soma com "valor por atendimento" no mesmo repasse;
4. o médico só lê o próprio repasse ("Meus repasses"), com duas empresas.

E o que vem junto: voltar a rascunho ou apagar solta as linhas; o
acréscimo de produção só nasce pelo botão; o profissional que só recebe
pela produção apura; a cópia não leva a produção.

Linhas de repasse criadas direto (com `sudo`, como a geração faz) nos
casos de borda; uma delas nasce pelo caminho real (consulta finalizada).

Rodar: --test-tags gz_up_b1
"""
from datetime import date, datetime, time

import pytz
from lxml import etree

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA

FUSO = "America/Sao_Paulo"
ANTERIOR = date(2026, 8, 1)
COMP = date(2026, 9, 1)
SEGUINTE = date(2026, 10, 1)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_b1")
class TestRepasseRh(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e1 = cls.env.company
        cls.e2 = cls.env["res.company"].create(
            {"name": "Unidade 2 Repasse RH (teste B1)"})
        for empresa in (cls.e1, cls.e2):
            empresa.partner_id.tz = FUSO
        cls.e1.write({"gz_validar_agenda_profissional": False,
                      "gz_repasse_momento": "executado"})
        cls.Repasse = cls.env["gz.repasse"]
        cls.Acrescimo = cls.env["gz.repasse.acrescimo"]
        cls.Linha = cls.env["gz.clinica.repasse.linha"]

        def usuario(login, grupos, empresas):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "company_id": empresas[0].id,
                "company_ids": [(6, 0, [e.id for e in empresas])],
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id] + [
                    cls.env.ref(g).id for g in grupos])],
            })

        cls.u_rh = usuario("rh_b1", ["hr.group_hr_user"], [cls.e1, cls.e2])
        cls.u_rh_gerente = usuario("rh_gerente_b1", ["hr.group_hr_manager"],
                                   [cls.e1, cls.e2])
        cls.u_med_a = usuario("med_a_b1", ["gz_clinica.group_medico"],
                              [cls.e1, cls.e2])
        cls.u_med_b = usuario("med_b_b1", ["gz_clinica.group_medico"],
                              [cls.e1])
        cls.u_dent_c = usuario("dent_c_b1", ["gz_clinica.group_dentista"],
                               [cls.e1])
        cls.u_med_rh = usuario(
            "med_rh_b1", ["gz_clinica.group_medico", "hr.group_hr_user"],
            [cls.e1])

        def profissional(nome, empresa, user=None, **extra):
            vals = {"name": nome, "company_id": empresa.id,
                    "is_profissional_saude": True,
                    "gz_modelo_repasse": "fixo",
                    "gz_origem_quantidade": "clinica"}
            if user:
                vals["user_id"] = user.id
            vals.update(extra)
            return cls.env["hr.employee"].create(vals)

        cls.prof_a = profissional("Dr. A Repasse RH (B1)", cls.e1, cls.u_med_a)
        cls.prof_a2 = profissional("Dr. A na unidade 2 (B1)", cls.e2,
                                   cls.u_med_a)
        cls.prof_b = profissional("Dr. B Repasse RH (B1)", cls.e1, cls.u_med_b)
        cls.prof_c = profissional("Dra. C Repasse RH (B1)", cls.e1,
                                  cls.u_dent_c)
        # Remunerado por atendimento no RH (o "valor por atendimento").
        cls.prof_d = profissional(
            "Dr. D por atendimento (B1)", cls.e1,
            gz_valor_consulta=170.0, gz_origem_quantidade="manual")

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    def _linha(self, prof=None, competencia=COMP, valor=30.0,
               estado="liberado", empresa=None, **extra):
        prof = prof or self.prof_a
        empresa = empresa or prof.company_id
        vals = {
            "company_id": empresa.id,
            "profissional_id": prof.id,
            "competencia": competencia,
            "data_execucao": competencia,
            "quantidade": 1.0,
            "valor_repasse": valor,
            "estado": estado,
            "currency_id": empresa.currency_id.id,
        }
        vals.update(extra)
        return self.Linha.sudo().create(vals)

    def _repasse(self, prof=None, competencia=COMP, **extra):
        prof = prof or self.prof_a
        vals = {"employee_id": prof.id, "competencia": competencia,
                "company_id": prof.company_id.id}
        vals.update(extra)
        return self.Repasse.create(vals)

    def _producao(self, repasse):
        return repasse.acrescimo_ids.filtered(
            lambda a: a.tipo == "producao_clinica")

    def _linha_pela_consulta(self):
        """Linha de repasse nascida do caminho real: regra fixa de R$ 30,
        consulta de 15/09/2026 às 10h (local) finalizada pelo botão."""
        produto = self.env["product.product"].create({
            "name": "Eletro RH (B1)", "type": "service", "list_price": 100.0})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Eletro RH (B1)", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})
        servico = self.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta RH (B1)", "tipo": "medica"})
        self.env["gz.clinica.repasse.regra"].sudo().create({
            "profissional_id": self.prof_a.id, "modo": "fixo",
            "valor_fixo": 30.0, "vigencia_inicio": date(2020, 1, 1)})
        paciente = self.env["res.partner"].create(
            {"name": "Paciente RH (B1)", "is_paciente": True})
        local = pytz.timezone(FUSO).localize(
            datetime.combine(date(2026, 9, 15), time(10, 0)))
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": self.prof_a.id,
            "tipo_consulta_id": servico.id,
            "company_id": self.e1.id,
            "data_hora": local.astimezone(pytz.UTC).replace(tzinfo=None),
            "estado": "em_atendimento",
        })
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id,
            "quantidade": 1.0, "valor_associado": 35.0,
            "valor_particular": 100.0, "valor_beneficio": 65.0,
            "tipo_valor": "valor_fixo"})
        consulta.action_finalizar_atendimento()
        linha = self.Linha.search([("consulta_id", "=", consulta.id)])
        self.assertEqual((len(linha), linha.valor_repasse, linha.estado,
                          linha.competencia), (1, 30.0, "liberado", COMP))
        return linha

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_trazer_producao_cria_acrescimo_e_apura(self):
        """Soma as liberadas do profissional × empresa × competência ≤ a do
        repasse num acréscimo, e as linhas viram apuradas com o repasse."""
        real = self._linha_pela_consulta()
        entram = real | self._linha(competencia=ANTERIOR, valor=20.0) \
            | self._linha(valor=-5.0, tipo_linha="ajuste")
        ficam = (
            self._linha(valor=40.0, estado="previsto")
            | self._linha(competencia=SEGUINTE, valor=50.0)
            | self._linha(prof=self.prof_b, valor=60.0)
            | self._linha(empresa=self.e2, valor=70.0)
            | self._linha(valor=80.0, estado="apurado")
            | self._linha(valor=90.0, estado="cancelado"))
        antes = {l.id: (l.estado, l.apurado_em) for l in ficam}
        rep = self._repasse()

        res = rep.with_user(self.u_rh).action_gz_trazer_producao()

        self.assertEqual(res["params"]["type"], "success")
        producao = self._producao(rep)
        self.assertEqual(len(producao), 1)
        self.assertEqual(producao.valor, 45.0)
        self.assertIn("3", producao.descricao)
        for linha in entram:
            self.assertEqual(linha.estado, "apurado")
            self.assertEqual(linha.gz_repasse_id, rep)
            self.assertTrue(linha.apurado_em)
            self.assertEqual(linha.apuracao_ref, rep.display_name)
        for linha in ficam:
            self.assertEqual((linha.estado, linha.apurado_em),
                             antes[linha.id], linha.display_name)
            self.assertFalse(linha.gz_repasse_id)
        self.assertEqual(rep.gz_producao_linhas, 3)
        self.assertEqual(rep.valor_liquido, 45.0)

        # De novo, com uma linha liberada depois: o MESMO acréscimo cresce.
        nova = self._linha(valor=10.0)
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(self._producao(rep).ids, producao.ids)
        self.assertEqual(producao.valor, 55.0)
        self.assertEqual(nova.gz_repasse_id, rep)
        self.assertEqual(rep.gz_producao_linhas, 4)

        # Sem nada novo: avisa e não mexe.
        res = rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(res["params"]["type"], "warning")
        self.assertEqual(producao.valor, 55.0)

    def test_sem_producao_avisa_e_nao_cria_acrescimo(self):
        self._linha(valor=40.0, estado="previsto")
        rep = self._repasse()
        res = rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(res["params"]["type"], "warning")
        self.assertFalse(self._producao(rep))

    def test_trazer_producao_so_em_rascunho(self):
        self._linha()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh).action_apurar()
        self._linha(valor=10.0)
        with self.assertRaisesRegex(UserError, "rascunho"):
            rep.with_user(self.u_rh).action_gz_trazer_producao()

    def test_profissional_nao_traz_a_propria_producao(self):
        """O médico lê o repasse dele, mas não o monta."""
        self._linha()
        rep = self._repasse()
        with self.assertRaises(AccessError):
            rep.with_user(self.u_med_a).action_gz_trazer_producao()
        self.assertFalse(self._producao(rep))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 2
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_2_segundo_repasse_da_competencia_recusado(self):
        """Um repasse com produção por profissional × empresa × competência:
        dois trariam a mesma produção duas vezes."""
        primeiro = self._repasse()
        self._linha()
        primeiro.with_user(self.u_rh).action_gz_trazer_producao()

        # O mesmo mês com outro dia é a mesma competência.
        segundo = self._repasse(competencia=date(2026, 9, 15))
        sobra = self._linha(valor=10.0)
        with self.assertRaisesRegex(UserError, "já tem a produção"):
            segundo.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(sobra.estado, "liberado")
        self.assertFalse(self._producao(segundo))

        # A trava é do modelo, não só do botão (o acréscimo marcado pelo
        # servidor, com a sentinela — FH3).
        with self.assertRaisesRegex(ValidationError, "já tem a produção"):
            self.Acrescimo.with_context(gz_producao_clinica=MARCA).create({
                "repasse_id": segundo.id, "tipo": "producao_clinica",
                "valor": 10.0})

        # Outra empresa e outra competência não colidem.
        self._linha(empresa=self.e2, prof=self.prof_a2)
        outra_empresa = self._repasse(prof=self.prof_a2)
        outra_empresa.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertTrue(self._producao(outra_empresa))
        self._linha(competencia=SEGUINTE)
        outubro = self._repasse(competencia=SEGUINTE)
        outubro.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertTrue(self._producao(outubro))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_valor_por_atendimento_com_producao_recusado(self):
        """`qtd_atendimentos × valor_consulta` e a produção da clínica são
        dois jeitos de pagar o mesmo atendimento."""
        rep = self._repasse(prof=self.prof_d, qtd_atendimentos=10)
        self.assertEqual(rep.valor_atendimentos, 1700.0)
        linha = self._linha(prof=self.prof_d)
        with self.assertRaisesRegex(ValidationError, "valor por atendimento"):
            rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(linha.estado, "liberado")
        self.assertFalse(self._producao(rep))

        # Ao contrário: com a produção trazida, contar atendimentos.
        rep2 = self._repasse(prof=self.prof_d, competencia=SEGUINTE)
        self._linha(prof=self.prof_d, competencia=SEGUINTE)
        rep2.with_user(self.u_rh).action_gz_trazer_producao()
        with self.assertRaisesRegex(ValidationError, "valor por atendimento"):
            rep2.with_user(self.u_rh).write({"qtd_atendimentos": 5})

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_medico_so_le_o_proprio_repasse(self):
        """"Meus repasses": médico e dentista leem só o próprio, nas
        empresas ligadas no seletor; o RH continua vendo todos."""
        reps = {}
        for chave, prof in (("a", self.prof_a), ("a2", self.prof_a2),
                            ("b", self.prof_b), ("c", self.prof_c)):
            reps[chave] = self._repasse(prof=prof, acrescimo_ids=[(0, 0, {
                "tipo": "bonus", "valor": 10.0})], desconto_ids=[(0, 0, {
                    "tipo": "irrf", "valor": 1.0})])
        todos = self.Repasse.browse([r.id for r in reps.values()])

        def visiveis(user, empresas=None):
            modelo = self.Repasse.with_user(user)
            if empresas:
                modelo = modelo.with_context(
                    allowed_company_ids=[e.id for e in empresas])
            return set(modelo.search([("id", "in", todos.ids)]).ids)

        a, a2 = reps["a"], reps["a2"]
        self.assertEqual(visiveis(self.u_med_a), {a.id, a2.id})
        self.assertEqual(visiveis(self.u_med_a, [self.e1]), {a.id})
        self.assertEqual(visiveis(self.u_med_b), {reps["b"].id})
        self.assertEqual(visiveis(self.u_dent_c), {reps["c"].id})
        # Médico que também é do RH: a regra do RH soma (OU).
        self.assertEqual(visiveis(self.u_med_rh),
                         {a.id, reps["b"].id, reps["c"].id})
        self.assertEqual(visiveis(self.u_rh), set(todos.ids))

        # Ler pelo id o do colega é recusado; o próprio não se edita.
        with self.assertRaises(AccessError):
            reps["b"].with_user(self.u_med_a).read(["valor_liquido"])
        a.with_user(self.u_med_a).read(["valor_liquido", "acrescimo_ids",
                                        "desconto_ids"])
        with self.assertRaises(AccessError):
            a.with_user(self.u_med_a).write({"observacao": "editado"})
        # Acréscimos e descontos seguem o repasse.
        self.assertEqual(
            self.Acrescimo.with_user(self.u_med_a).search(
                [("repasse_id", "in", todos.ids)]).repasse_id,
            a | a2)
        with self.assertRaises(AccessError):
            reps["b"].desconto_ids.with_user(self.u_med_a).read(["valor"])

    # ══════════════════════════════════════════════════════════════════
    # Soltar: voltar a rascunho, apagar
    # ══════════════════════════════════════════════════════════════════
    def _assert_soltas(self, linhas):
        for linha in linhas:
            self.assertEqual(linha.estado, "liberado")
            self.assertFalse(linha.gz_repasse_id)
            self.assertFalse(linha.apurado_em)
            self.assertFalse(linha.apuracao_ref)

    def test_voltar_a_rascunho_solta_as_linhas(self):
        linhas = self._linha() | self._linha(valor=12.0)
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh).action_apurar()
        self.assertEqual(rep.state, "apurado")

        rep.with_user(self.u_rh).action_voltar_rascunho()

        self.assertEqual(rep.state, "rascunho")
        self._assert_soltas(linhas)
        self.assertFalse(self._producao(rep), "A produção solta não pode "
                         "continuar somando no repasse.")
        self.assertEqual(rep.gz_producao_linhas, 0)
        # Reapurar traz de novo.
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(self._producao(rep).valor, 42.0)

    def test_apagar_o_repasse_solta_as_linhas(self):
        linhas = self._linha() | self._linha(competencia=ANTERIOR)
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh_gerente).unlink()
        self._assert_soltas(linhas)
        # E entram no repasse que substituir o apagado.
        novo = self._repasse()
        novo.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(self._producao(novo).valor, 60.0)

    def test_apagar_o_acrescimo_de_producao_solta_as_linhas(self):
        linha = self._linha()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh_gerente).write(
            {"acrescimo_ids": [(2, self._producao(rep).id)]})
        self._assert_soltas(linha)

    # ══════════════════════════════════════════════════════════════════
    # O acréscimo de produção só nasce pelo botão
    # ══════════════════════════════════════════════════════════════════
    def test_acrescimo_de_producao_so_pelo_botao(self):
        """Digitado à mão, o valor não teria linhas por trás."""
        rep = self._repasse()
        with self.assertRaisesRegex(UserError, "Trazer produção"):
            rep.with_user(self.u_rh).write({"acrescimo_ids": [(0, 0, {
                "tipo": "producao_clinica", "valor": 99.0})]})
        bonus = self.Acrescimo.create(
            {"repasse_id": rep.id, "tipo": "bonus", "valor": 5.0})
        with self.assertRaisesRegex(UserError, "Trazer produção"):
            bonus.with_user(self.u_rh).tipo = "producao_clinica"

        self._linha()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        producao = self._producao(rep)
        with self.assertRaisesRegex(UserError, "Trazer produção"):
            producao.with_user(self.u_rh).valor = 1000.0
        # A descrição continua editável.
        producao.with_user(self.u_rh).descricao = "Conferido com a clínica"

    def test_copia_do_repasse_nao_leva_a_producao(self):
        self._linha()
        rep = self._repasse(acrescimo_ids=[(0, 0, {
            "tipo": "bonus", "valor": 5.0})])
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        copia = rep.copy({"competencia": SEGUINTE})
        self.assertEqual(copia.acrescimo_ids.mapped("tipo"), ["bonus"])
        self.assertEqual(copia.gz_producao_linhas, 0)

    # ══════════════════════════════════════════════════════════════════
    # Quem só recebe pela produção apura
    # ══════════════════════════════════════════════════════════════════
    def test_apura_quem_so_recebe_pela_producao(self):
        """Por atendimento, contado na clínica: o bruto do RH é zero e a
        produção é o acréscimo — "O total está zerado" não vale aqui."""
        self._linha()
        rep = self._repasse()
        self.assertEqual((rep.origem, rep.valor_total), ("clinica", 0.0))
        with self.assertRaisesRegex(UserError, "total está zerado"):
            rep.with_user(self.u_rh).action_apurar()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh).action_apurar()
        self.assertEqual(rep.state, "apurado")

    # ══════════════════════════════════════════════════════════════════
    # Ficha do profissional
    # ══════════════════════════════════════════════════════════════════
    def test_ficha_esconde_valor_por_atendimento_quando_conta_na_clinica(self):
        """D2: "Como contar = Contar no módulo clínico" esconde o "Valor
        por atendimento" — quem paga o variável são as regras da clínica."""
        arch = self.env["hr.employee"].get_view(
            self.env.ref("hr.view_employee_form").id, "form")["arch"]
        tela = etree.fromstring(arch)
        self.assertTrue(tela.xpath("//field[@name='gz_origem_quantidade']"))
        valor = tela.xpath("//field[@name='gz_valor_consulta']")
        self.assertTrue(valor)
        self.assertIn("gz_origem_quantidade == 'clinica'",
                      valor[0].get("invisible", ""))
