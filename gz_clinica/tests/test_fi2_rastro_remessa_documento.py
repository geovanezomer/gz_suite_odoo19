# -*- coding: utf-8 -*-
"""FI2 (20/10/2026, pacote 2010b): o rastro confere o paciente, a remessa não casa CPF desconhecido
e o documento clínico é do paciente da consulta.

Achados da confirmação de segurança da i1 (`auditoria_adesao_1610a.md`, "Confirmação (i1)";
decisões em `decisao_i2.md`):

1. **I1-M1 — o rastro em `sudo` atravessava a unidade.** `registrar_na_ficha` conferia o acesso
   ao documento, não ao PACIENTE: o médico da unidade A emitia receita, exame ou atestado para um
   paciente que só existe na unidade B (que ele nem lê), e a nota clínica — que ninguém apaga —
   entrava na ficha dele. Agora o paciente é conferido (leitura, no ambiente de quem chamou) antes
   do `sudo`; vale para os 8 pontos que usam o rastro.
2. **I1-B1 — CPF que não é de ninguém da UC caía no titular.** A linha CANCELADO do dependente
   menor sem CPF no cadastro (ou um erro da cooperativa) derrubava a família toda, com multa. Agora
   só a linha SEM CPF vai para o titular; com CPF que não casa, a linha fica "sem cadastro na
   clínica" para a recepção conferir — e o CPF não é procurado em outra família.
3. **I1-B2 — receita/exame/atestado aceitavam paciente diferente do da consulta.** Agora o
   paciente do documento tem de ser o da consulta. A consulta de OUTRO médico continua valendo
   (substituição e plantão).

Rodar: --test-tags gz_up_fi2
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from ..models.gz_rastro import registrar_na_ficha
from .comum import GzClinicaTestCase, marca_do_servidor
from .test_ff3_marcas_filiacao import _Familia
from .test_fi1_remessa_reabrir_evolucao import _ConsultaFI1, _cpf, _digitos

MODELOS = ("gz.clinica.prescricao", "gz.clinica.exame", "gz.clinica.atestado")


def _vals_do_documento(modelo, base):
    """Os campos próprios de cada documento, sobre a base comum."""
    vals = dict(base)
    if modelo == "gz.clinica.prescricao":
        vals["item_ids"] = [(0, 0, {"medicamento": "Dipirona FI2"})]
    elif modelo == "gz.clinica.exame":
        vals["tipo_exame"] = "Hemograma FI2"
    else:
        vals.update(tipo="comparecimento", data_emissao=fields.Date.today())
    return vals


def _rastros(env, paciente):
    """As notas clínicas na ficha do paciente (o rastro; não as mensagens do cadastro)."""
    return env["mail.message"].sudo().search([
        ("model", "=", "res.partner"), ("res_id", "=", paciente.id),
        ("gz_clinico", "=", True)])


# ═══════════════════════════════════════════════════════════════════════════════
# 1. I1-M1 — o rastro na ficha confere o PACIENTE antes do `sudo`
# ═══════════════════════════════════════════════════════════════════════════════
class _DuasUnidades(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create({"name": "Unidade B FI2"})

        def medico(login, empresa):
            return new_test_user(cls.env, login=login, password=login,
                                 name=login.replace("_", " ").title(),
                                 groups="base.group_user,gz_clinica.group_medico",
                                 company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        # O médico SÓ com o grupo de médico, cada um na sua unidade (como o administrador dá).
        cls.medico_a = medico("fi2_medico_a", cls.empresa_a)
        cls.medico_b = medico("fi2_medico_b", cls.empresa_b)
        Emp = cls.env["hr.employee"]
        cls.prof_a = Emp.create({
            "name": "Dra. Unidade A FI2", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_a.id,
            "user_id": cls.medico_a.id})
        cls.prof_b = Emp.create({
            "name": "Dr. Unidade B FI2", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_b.id,
            "user_id": cls.medico_b.id})
        cls.paciente_a = cls._gz_paciente("Paciente da Unidade A FI2")
        # O paciente que só existe na unidade B: o médico da A não o lê.
        cls.paciente_b = cls._gz_paciente("Paciente So da Unidade B FI2",
                                          company_id=cls.empresa_b.id)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi2")
class TestFI2RastroConfereOPaciente(_DuasUnidades):

    def test_premissa_o_medico_da_a_nao_le_o_paciente_da_b(self):
        with self.assertRaises(AccessError):
            self.paciente_b.with_user(self.medico_a).check_access("read")
        self.paciente_a.with_user(self.medico_a).check_access("read")

    def test_documento_para_paciente_de_outra_unidade_e_recusado(self):
        """O caso do auditor (`t_16` "paciente_de_outra_unidade"): receita, exame e atestado do
        médico da unidade A para o paciente que só existe na B — recusados, o documento desfeito
        e nada na ficha dele."""
        como_a = self.env(user=self.medico_a)
        base = {"paciente_id": self.paciente_b.id, "profissional_id": self.prof_a.id,
                "company_id": self.empresa_a.id}
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                with self.assertRaises(AccessError):
                    como_a[modelo].create(_vals_do_documento(modelo, base))
                self.assertFalse(self.env[modelo].search([
                    ("paciente_id", "=", self.paciente_b.id)]),
                    "o documento foi desfeito junto")
        self.assertFalse(_rastros(self.env, self.paciente_b),
                         "nenhuma nota clínica na ficha do paciente da outra unidade")

    def test_o_medico_da_unidade_do_paciente_continua_gravando(self):
        como_b = self.env(user=self.medico_b)
        base = {"paciente_id": self.paciente_b.id, "profissional_id": self.prof_b.id,
                "company_id": self.empresa_b.id}
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                doc = como_b[modelo].create(_vals_do_documento(modelo, base))
                self.assertTrue(doc)
        rastros = _rastros(self.env, self.paciente_b)
        self.assertEqual(len(rastros), 3, rastros.mapped("body"))
        self.assertEqual(rastros.author_id, self.medico_b.partner_id)
        self.assertTrue(all(rastros.mapped("gz_clinico")))

    def test_o_medico_da_a_continua_gravando_para_o_paciente_que_ele_le(self):
        como_a = self.env(user=self.medico_a)
        base = {"paciente_id": self.paciente_a.id, "profissional_id": self.prof_a.id,
                "company_id": self.empresa_a.id}
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                como_a[modelo].create(_vals_do_documento(modelo, base))
        self.assertEqual(len(_rastros(self.env, self.paciente_a)), 3)

    def test_a_funcao_do_rastro_confere_o_paciente_para_os_oito_pontos(self):
        """Os 8 pontos (consulta, receita, exame, atestado, odontograma, plano, linha do plano,
        remessa) passam por `registrar_na_ficha`: a conferência mora nela. Quem chama sem ler o
        paciente é recusado; o caminho do servidor (`sudo`) segue valendo."""
        receita = self.env(user=self.medico_a)["gz.clinica.prescricao"].create(
            _vals_do_documento("gz.clinica.prescricao", {
                "paciente_id": self.paciente_a.id, "profissional_id": self.prof_a.id,
                "company_id": self.empresa_a.id}))
        antes = len(_rastros(self.env, self.paciente_b))
        with self.assertRaises(AccessError):
            registrar_na_ficha(receita, self.paciente_b, "nota fora da unidade",
                               operacao="read")
        self.assertEqual(len(_rastros(self.env, self.paciente_b)), antes)
        msg = registrar_na_ficha(receita.sudo(), self.paciente_b, "nota do servidor FI2",
                                 operacao="read")
        self.assertTrue(msg)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi2")
class TestFI2RastroPelaRota(HttpCase):
    """O mesmo caso pela rota do cliente (`call_kw`), como o auditor mediu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create({"name": "Unidade B FI2 Rota"})
        cls.medico = new_test_user(cls.env, login="fi2_rota_medico", password="fi2_rota_medico",
                                   groups="base.group_user,gz_clinica.group_medico",
                                   company_id=cls.empresa_a.id,
                                   company_ids=[(6, 0, cls.empresa_a.ids)])
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Rota FI2", "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa_a.id, "user_id": cls.medico.id})
        cls.paciente_b = cls.env["res.partner"].create({
            "name": "Paciente Rota Unidade B FI2", "is_paciente": True,
            "company_id": cls.empresa_b.id})

    def test_receita_para_paciente_de_outra_unidade_pela_rota(self):
        self.authenticate(self.medico.login, self.medico.login)
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request("/web/dataset/call_kw/gz.clinica.prescricao/create", {
                "model": "gz.clinica.prescricao", "method": "create",
                "args": [{"paciente_id": self.paciente_b.id, "profissional_id": self.prof.id,
                          "company_id": self.empresa_a.id,
                          "item_ids": [(0, 0, {"medicamento": "Dipirona Rota FI2"})]}],
                "kwargs": {}})
        self.assertFalse(self.env["gz.clinica.prescricao"].search([
            ("paciente_id", "=", self.paciente_b.id)]))
        self.assertFalse(_rastros(self.env, self.paciente_b))


# ═══════════════════════════════════════════════════════════════════════════════
# 2. I1-B1 — a remessa não casa CPF desconhecido com o titular
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi2")
class TestFI2RemessaCpfDesconhecido(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.convenio.is_cooperativa = True
        cls.n = 0

    def _familia_da_uc(self, cpf_do_menor=False):
        """Titular (com aceite: a multa é cobrável), a Rosana com CPF e o Renato, menor, SEM CPF
        no cadastro — na mesma UC."""
        type(self).n += 1
        uc = "5002%04d" % self.n
        titular = self._pessoa("Rubens Titular FI2 %02d" % self.n,
                               vat=_cpf("4445556%02d" % self.n))
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(months=3)})
        v_tit.gz_registrar_aceite("presencial", "termo de teste FI2")
        deps = self.Vinculo.browse()
        for nome, vat in (("Rosana", _cpf("66677%d8%02d" % (1, self.n))),
                          ("Renato", cpf_do_menor)):
            deps |= self.Vinculo.create({
                "paciente_id": self._pessoa("%s Dependente FI2 %02d" % (nome, self.n),
                                            com_nomes=True, vat=vat).id,
                "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                "titular_id": titular.id, "numero_identificacao": uc})
        return uc, v_tit, deps

    def _linha(self, uc, cpf, situacao="cancelado"):
        """Uma remessa por linha (competência própria: uma remessa por cooperativa e mês),
        conciliada pelo botão da tela, como o gestor faz."""
        type(self).n += 1
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "20%02d-10" % self.n})
        linha = self.env["gz.clinica.convenio.remessa.linha"].create({
            "remessa_id": remessa.id, "uc": uc, "cpf": cpf, "nome": "Nome da cooperativa",
            "competencia": "2026-10", "situacao": situacao})
        remessa.with_user(self.gestor).action_gz_conciliar()
        return linha

    def _assert_familia_intacta(self, v_tit, deps):
        self.assertTrue(v_tit.ativo, "o titular continua")
        self.assertNotIn("cancelamento", self._eventos(v_tit))
        self.assertNotIn("multa", self._eventos(v_tit))
        for dep in deps:
            self.assertTrue(dep.ativo, "%s continua" % dep.paciente_id.name)

    def test_cpf_desconhecido_vira_divergencia_e_nada_e_desativado(self):
        """O caso do auditor: a cooperativa cancela o Renato (menor, sem CPF no cadastro) pelo CPF
        dele. Antes, a linha caía no titular e "Desativar convênio" cancelava a família toda."""
        uc, v_tit, deps = self._familia_da_uc()
        cpf_do_renato = _digitos(_cpf("777888999"))
        linha = self._linha(uc, cpf_do_renato)
        self.assertFalse(linha.carteirinha_id, "a linha não cai no titular")
        self.assertFalse(linha.paciente_id)
        self.assertEqual(linha.divergencia, "sem_cadastro",
                         "a recepção confere quem é (a divergência de sempre)")
        # Mesmo que alguém aperte o botão (escondido fora de "cancelado mas ativo"), ninguém sai.
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self._assert_familia_intacta(v_tit, deps)

    def test_cpf_desconhecido_formatado_tambem(self):
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, _cpf("777888990"))
        self.assertFalse(linha.carteirinha_id)
        self.assertEqual(linha.divergencia, "sem_cadastro")

    def test_cpf_desconhecido_na_linha_ativa_tambem_e_divergencia(self):
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, _digitos(_cpf("777888991")), situacao="ativo")
        self.assertFalse(linha.carteirinha_id)
        self.assertEqual(linha.divergencia, "sem_cadastro")

    def test_cpf_de_pessoa_de_outra_familia_nao_casa_a_outra_familia(self):
        """CPF de alguém de OUTRA UC numa linha desta UC: nem o titular desta, nem a pessoa da
        outra família (a busca por CPF fora da UC não roda quando a UC tem cadastro)."""
        uc_x, v_tit_x, deps_x = self._familia_da_uc()
        uc_y, v_tit_y, deps_y = self._familia_da_uc()
        rosana_y = deps_y[0]
        # o CPF guardado só com dígitos (o que a busca de fora da UC casaria)
        rosana_y.paciente_id.vat = _digitos(rosana_y.paciente_id.vat)
        linha = self._linha(uc_x, rosana_y.paciente_id.vat)
        self.assertFalse(linha.carteirinha_id)
        self.assertEqual(linha.divergencia, "sem_cadastro")
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self._assert_familia_intacta(v_tit_x, deps_x)
        self._assert_familia_intacta(v_tit_y, deps_y)

    def test_linha_sem_cpf_continua_do_titular(self):
        """Guarda (como na i1): a CERGAPA não manda CPF — a linha da UC é do titular."""
        uc, v_tit, deps = self._familia_da_uc()
        linha = self._linha(uc, "")
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(v_tit.ativo)
        self.assertFalse(any(deps.mapped("ativo")), "a cascata leva os dependentes")

    def test_cpf_de_alguem_da_uc_continua_casando(self):
        """Guarda: o CPF do titular é do titular; o do dependente tira só ele."""
        uc, v_tit, deps = self._familia_da_uc()
        self.assertEqual(self._linha(uc, _digitos(v_tit.paciente_id.vat)).carteirinha_id, v_tit)
        linha = self._linha(uc, deps[0].paciente_id.vat)
        self.assertEqual(linha.carteirinha_id, deps[0])

    def test_uc_sem_cadastro_continua_procurando_pelo_cpf(self):
        """Guarda: UC que ninguém tem (a cooperativa trocou o número) continua procurando a pessoa
        pelo CPF no convênio, como sempre."""
        uc, v_tit, deps = self._familia_da_uc()
        v_tit.paciente_id.vat = _digitos(v_tit.paciente_id.vat)
        linha = self._linha("59990000", v_tit.paciente_id.vat)
        self.assertEqual(linha.carteirinha_id, v_tit)


# ═══════════════════════════════════════════════════════════════════════════════
# 3. I1-B2 — receita, exame e atestado são do paciente da consulta
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fi2")
class TestFI2DocumentoDoPacienteDaConsulta(_ConsultaFI1):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.outro_paciente = cls._gz_paciente("Outro Paciente FI2")
        cls.prof_do_outro = cls.env["hr.employee"].search(
            [("user_id", "=", cls.outro_medico.id)], limit=1)

    def _base(self, consulta, paciente):
        return {"paciente_id": paciente.id, "profissional_id": self.prof.id,
                "consulta_id": consulta.id, "company_id": self.empresa.id}

    def test_documento_de_outro_paciente_na_consulta_e_recusado(self):
        """O caso do auditor (`t_16` "consulta_de_X_paciente_Y"), nos três documentos."""
        consulta = self._consulta("em_atendimento")
        como_medico = self.env(user=self.medico)
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                # `assertRaises` (não o `assertRaisesRegex` do unittest): o do Odoo desfaz a
                # gravação no savepoint, como a rota real desfaz a transação.
                with self.assertRaises(ValidationError) as erro:
                    como_medico[modelo].create(_vals_do_documento(
                        modelo, self._base(consulta, self.outro_paciente)))
                self.assertIn("consulta de outro paciente", str(erro.exception))
                self.assertFalse(self.env[modelo].search([
                    ("paciente_id", "=", self.outro_paciente.id)]))
        self.assertFalse(_rastros(self.env, self.outro_paciente),
                         "nada na ficha do paciente errado")

    def test_trocar_o_paciente_do_documento_da_consulta_e_recusado(self):
        """A trava vale na gravação também — até para o servidor (`sudo`)."""
        consulta = self._consulta("em_atendimento")
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                doc = self.env[modelo].create(_vals_do_documento(
                    modelo, self._base(consulta, self.paciente)))
                with self.assertRaises(ValidationError):
                    doc.sudo().write({"paciente_id": self.outro_paciente.id})

    def test_documento_do_paciente_da_consulta_e_sem_consulta_passam(self):
        consulta = self._consulta("em_atendimento")
        como_medico = self.env(user=self.medico)
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                self.assertTrue(como_medico[modelo].create(_vals_do_documento(
                    modelo, self._base(consulta, self.paciente))))
                sem_consulta = self._base(consulta, self.outro_paciente)
                sem_consulta.pop("consulta_id")
                self.assertTrue(como_medico[modelo].create(
                    _vals_do_documento(modelo, sem_consulta)))

    def test_a_consulta_de_outro_medico_continua_valendo(self):
        """Substituição e plantão: o médico emite na consulta do colega (que ele nem enxerga pela
        regra "vê só as próprias") — o paciente é o mesmo, então passa."""
        consulta = self.Consulta.with_context(gz_recompute_interno=marca_do_servidor()).create({
            "paciente_id": self.paciente.id, "profissional_id": self.prof_do_outro.id,
            "data_hora": fields.Datetime.now() - timedelta(hours=5),
            "company_id": self.empresa.id, "estado": "em_atendimento"})
        consulta = self.Consulta.browse(consulta.id)
        with self.assertRaises(AccessError):
            consulta.with_user(self.medico).check_access("read")
        como_medico = self.env(user=self.medico)
        for modelo in MODELOS:
            with self.subTest(modelo=modelo):
                doc = como_medico[modelo].create(_vals_do_documento(
                    modelo, self._base(consulta, self.paciente)))
                self.assertEqual(doc.sudo().consulta_id, consulta)
