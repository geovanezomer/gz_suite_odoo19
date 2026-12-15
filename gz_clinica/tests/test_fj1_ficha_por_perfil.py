# -*- coding: utf-8 -*-
"""FJ1 (20/10/2026, pacote 2010c): a ficha abre para todo perfil da clínica.

**O defeito (OBS-i1-1 e F2-M1, `auditoria_funcional_1710b.md`).** A ficha do contato
(``base.view_partner_form`` com as heranças da suíte) não abria para a médica e o dentista só com
o grupo deles: "Access Error — Failed to read field res.partner.coparticipacao_ids", e logo atrás
o ``gz_profissional_ids`` do ``gz_addons``. A CAUSA de ninguém ter visto antes é não haver teste
que abrisse a ficha COMO O NAVEGADOR, perfil por perfil — os testes liam campos soltos, como
superusuário ou com o grupo do RH.

Medido antes da correção (``ficha_por_perfil.campos_que_quebram``, na base ``i2``), os campos que
quebravam a ficha de paciente, convênio, PJ e contato comum:

* médico, dentista, enfermagem: ``coparticipacao_ids``, ``beneficio_ids``,
  ``plano_comercial_ids``, ``gz_evento_contrato_ids`` (+ ``gz_profissionais_nomes``);
* configuração da clínica: os contadores da caixa de botões (``consulta_count``,
  ``prescricao_count``, ``exame_count``, ``gz_agendamento_count``, ``gz_consentimento_count``,
  ``gz_autorizacao_pendente_count``, ``gz_consentimento_valido``, ``gz_indicacao_count``) e
  ``gz_evento_contrato_ids`` (+ ``gz_profissionais_nomes``);
* usuário interno sem grupo da clínica (financeiro, comercial): a soma dos dois;
* recepção, administrador da clínica, gestor da rede: só ``gz_profissionais_nomes``;
* secretária da unidade (conferência do ``gz_clinica_adesao``), no titular do pedido e no
  convênio: os mesmos do interno.

**A correção (sem ampliar acesso).** Cada nó da ficha que mostra um modelo que o perfil não lê
ganhou ``groups=`` com os grupos que JÁ têm leitura no ``ir.model.access.csv`` — o Odoo tira o
nó do ``arch`` para os outros; nenhum ACL mudou. O ``gz_profissionais_nomes`` é do ``gz_addons``
(``compute_sudo=True`` lá, com o teste dele).

Rodar: --test-tags gz_up_fj1
"""
from datetime import timedelta

from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase
from .ficha_por_perfil import campos_que_quebram

#: Os perfis da clínica como o administrador os dá (`security/security.xml`): cada usuário SÓ com
#: aquele grupo (mais o usuário interno). "Interno" é quem usa o Odoo sem papel na clínica
#: (financeiro, comercial) e abre um contato comum. Não há grupo de "secretária" no gz_clinica:
#: a secretária da unidade é a "Conferência da unidade" do gz_clinica_adesao (``TestFJ1FichaDoPedido``,
#: quando instalado).
PERFIS = {
    "recepcao": "gz_clinica.group_recepcao",
    "enfermagem": "gz_clinica.group_enfermagem",
    "medico": "gz_clinica.group_medico",
    "dentista": "gz_clinica.group_dentista",
    "gestor": "gz_clinica.group_gestor",
    "gestor_rede": "gz_clinica.group_gestor_rede",
    "configuracao": "gz_clinica.group_configuracao",
    "interno": "",
}


class _FichaPorPerfil(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_validar_agenda_profissional = False
        cls.usuarios = {
            perfil: new_test_user(
                cls.env, login="fj1_%s" % perfil, name="FJ1 %s" % perfil.title(),
                email="fj1_%s@exemplo.test" % perfil,
                groups=",".join(filter(None, ("base.group_user", grupo))),
                company_id=cls.empresa.id, company_ids=[(6, 0, cls.empresa.ids)])
            for perfil, grupo in PERFIS.items()}
        Partner = cls.env["res.partner"]
        cls.convenio = Partner.create({"name": "Convênio FJ1", "is_company": True,
                                       "is_convenio": True})
        procedimento = cls.env["gz.clinica.procedimento"].search([], limit=1)
        if procedimento:
            cls.env["gz.clinica.convenio.coparticipacao"].create({
                "convenio_id": cls.convenio.id, "procedimento_id": procedimento.id,
                "valor_associado": 10})
        cls.env["gz.clinica.convenio.beneficio"].create({
            "convenio_id": cls.convenio.id, "name": "Benefício FJ1"})
        cls.paciente = cls._gz_paciente("Paciente FJ1")
        cls.vinculo = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-FJ1-001"})
        # A PJ de um profissional (o `gz_addons` mostra o nome dele na ficha quando instalado).
        cls.pj = Partner.create({"name": "Vitalis Participações FJ1 Ltda", "is_company": True})
        Emp = cls.env["hr.employee"]
        vals_medica = {"name": "Dra. FJ1", "is_profissional_saude": True,
                       "tipo_profissional": "medico", "company_id": cls.empresa.id,
                       "user_id": cls.usuarios["medico"].id}
        if "gz_pj_partner_id" in Emp._fields:
            vals_medica["gz_pj_partner_id"] = cls.pj.id
        cls.prof_medica = Emp.create(vals_medica)
        cls.prof_dentista = Emp.create({
            "name": "Dr. Dente FJ1", "is_profissional_saude": True,
            "tipo_profissional": "dentista", "company_id": cls.empresa.id,
            "user_id": cls.usuarios["dentista"].id})
        cls.contato = Partner.create({"name": "Contato Comum FJ1"})
        cls.fichas = {"paciente": cls.paciente, "convenio": cls.convenio, "pj": cls.pj,
                      "contato": cls.contato}

    def _arch(self, registro, usuario):
        return etree.fromstring(registro.with_user(usuario).get_views(
            [(False, "form")])["views"]["form"]["arch"])


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fj1")
class TestFJ1FichaDoContato(_FichaPorPerfil):

    def test_premissa_todo_perfil_le_os_quatro_contatos(self):
        """O registro é legível para todos (a ficha é que não abria)."""
        for perfil, usuario in self.usuarios.items():
            for nome, registro in self.fichas.items():
                with self.subTest(perfil=perfil, ficha=nome):
                    registro.with_user(usuario).check_access("read")

    def test_a_ficha_abre_para_todo_perfil(self):
        """O navegador: ``get_views`` + ``web_read`` com os campos do ``arch`` do usuário, para
        paciente, convênio, PJ do profissional e contato comum. Lista TODOS os campos que quebram
        (falhava contra a ``i2`` — ver o docstring do módulo)."""
        quebram = {}
        for perfil, usuario in self.usuarios.items():
            for nome, registro in self.fichas.items():
                campos = campos_que_quebram(registro.with_user(usuario))
                if campos:
                    quebram["%s/%s" % (perfil, nome)] = sorted(campos)
        if quebram:
            self.fail("A ficha não abre (perfil/ficha -> campos com AccessError):\n%s"
                      % "\n".join("  %s: %s" % (k, ", ".join(v))
                                  for k, v in sorted(quebram.items())))

    def test_o_acesso_nao_foi_ampliado(self):
        """A correção tira o nó do ``arch``; quem não lia o modelo continua sem ler."""
        fechados = {
            "medico": ("gz.clinica.convenio.coparticipacao", "gz.clinica.convenio.beneficio",
                       "gz.clinica.plano.comercial", "gz.clinica.vinculo.evento"),
            "dentista": ("gz.clinica.convenio.coparticipacao", "gz.clinica.vinculo.evento"),
            "enfermagem": ("gz.clinica.convenio.coparticipacao", "gz.clinica.plano.comercial"),
            "configuracao": ("gz.clinica.consulta", "gz.clinica.consentimento",
                             "gz.clinica.vinculo.evento"),
            "interno": ("gz.clinica.consulta", "gz.clinica.consentimento",
                        "gz.clinica.ponto.movimento", "gz.clinica.convenio.coparticipacao"),
        }
        for perfil, modelos in fechados.items():
            for modelo in modelos:
                with self.subTest(perfil=perfil, modelo=modelo):
                    with self.assertRaises(AccessError):
                        self.env[modelo].with_user(self.usuarios[perfil]).check_access("read")

    def test_quem_le_continua_vendo_abas_e_botoes(self):
        """``groups=`` com os grupos do ACL: recepção e administrador continuam com as abas do
        convênio e os botões do paciente; o médico continua com os botões clínicos."""
        def nomes(arch, xpath):
            return set(arch.xpath(xpath))

        for perfil in ("recepcao", "gestor", "gestor_rede", "configuracao"):
            with self.subTest(perfil=perfil):
                arch = self._arch(self.convenio, self.usuarios[perfil])
                abas = nomes(arch, "//page/@name")
                self.assertTrue({"conv_copart", "conv_benef", "conv_planos"} <= abas, abas)
        for perfil in ("medico", "dentista", "enfermagem", "interno"):
            with self.subTest(perfil=perfil):
                arch = self._arch(self.convenio, self.usuarios[perfil])
                self.assertFalse({"conv_copart", "conv_benef"} & nomes(arch, "//page/@name"))
                self.assertFalse(arch.xpath("//field[@name='coparticipacao_ids']"))
        botoes = {"action_ver_consultas_paciente", "action_ver_prescricoes",
                  "action_ver_exames", "action_ver_agendamentos",
                  "action_gz_ver_consentimentos", "action_gz_ver_autorizacoes"}
        for perfil in ("recepcao", "enfermagem", "medico", "dentista", "gestor"):
            with self.subTest(perfil=perfil):
                arch = self._arch(self.paciente, self.usuarios[perfil])
                self.assertTrue(botoes <= nomes(arch, "//button/@name"))
                self.assertTrue(arch.xpath("//field[@name='gz_indicacao_count']"))
        for perfil in ("recepcao", "gestor"):
            with self.subTest(perfil=perfil):
                arch = self._arch(self.paciente, self.usuarios[perfil])
                self.assertTrue(arch.xpath("//field[@name='gz_evento_contrato_ids']"))
        for perfil in ("configuracao", "interno"):
            with self.subTest(perfil=perfil):
                arch = self._arch(self.paciente, self.usuarios[perfil])
                self.assertFalse(botoes & nomes(arch, "//button/@name"))

    def test_o_nome_do_profissional_da_pj_aparece_sem_rh(self):
        """O texto informativo do ``gz_addons`` chega a quem não é do RH (só quando instalado)."""
        if "gz_profissionais_nomes" not in self.env["res.partner"]._fields:
            self.skipTest("gz_addons não instalado")
        for perfil in ("recepcao", "medico", "gestor"):
            with self.subTest(perfil=perfil):
                [valores] = self.pj.with_user(self.usuarios[perfil]).web_read(
                    {"gz_profissionais_nomes": {}})
                self.assertEqual(valores["gz_profissionais_nomes"], "Dra. FJ1")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fj1")
class TestFJ1FichaDaConsulta(_FichaPorPerfil):
    """O formulário da consulta, para quem lê a consulta (o médico e o dentista as próprias)."""

    def _consulta(self, profissional, n):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": profissional.id,
            "data_hora": fields.Datetime.now() + timedelta(days=1, minutes=40 * n),
            "company_id": self.empresa.id})
        return consulta

    def test_a_consulta_abre_para_quem_le_a_consulta(self):
        da_medica = self._consulta(self.prof_medica, 1)
        do_dentista = self._consulta(self.prof_dentista, 2)
        Acesso = self.env["ir.model.access"]
        quebram, abriram = {}, []
        for perfil, usuario in self.usuarios.items():
            if not Acesso.with_user(usuario).check("gz.clinica.consulta", "read",
                                                   raise_exception=False):
                continue
            consulta = do_dentista if perfil == "dentista" else da_medica
            campos = campos_que_quebram(consulta.with_user(usuario))
            if campos:
                quebram[perfil] = sorted(campos)
            abriram.append(perfil)
        self.assertFalse(quebram, quebram)
        self.assertTrue({"recepcao", "enfermagem", "medico", "dentista", "gestor"} <= set(abriram),
                        abriram)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fj1")
class TestFJ1FichaDoPedido(_FichaPorPerfil):
    """O pedido do autoatendimento (``gz_clinica_adesao``, quando instalado), para quem o lê — e a
    secretária da unidade ("Conferência da unidade", grupo do ``gz_clinica_adesao``), que abre o
    pedido e, a partir dele, a ficha do titular e a do convênio."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pedido = cls.secretaria = None
        if "gz.clinica.adesao" not in cls.env:
            return
        cls.pedido = cls.env["gz.clinica.adesao"].sudo().create({
            "titular_id": cls.paciente.id, "titular_vinculo_id": cls.vinculo.id,
            "cpf": "52998224725", "company_id": cls.empresa.id}).sudo(False)
        if cls.env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False):
            cls.secretaria = new_test_user(
                cls.env, login="fj1_secretaria", name="FJ1 Secretaria",
                email="fj1_secretaria@exemplo.test",
                groups="gz_clinica_adesao.group_conferencia",
                company_id=cls.empresa.id, company_ids=[(6, 0, cls.empresa.ids)])

    def test_a_secretaria_abre_a_ficha_do_titular_e_do_convenio(self):
        """Falhava contra a ``i2``: os mesmos contadores e abas do interno (a secretária não lê
        consulta, termo, pontos, coparticipação, planos nem o histórico do contrato)."""
        if not self.secretaria:
            self.skipTest("gz_clinica_adesao não instalado")
        quebram = {}
        for nome in ("paciente", "convenio"):
            registro = self.fichas[nome].with_user(self.secretaria)
            registro.check_access("read")
            campos = campos_que_quebram(registro)
            if campos:
                quebram[nome] = sorted(campos)
        self.assertFalse(quebram, quebram)
        # A regra dela continua: o contato fora da unidade segue fechado.
        with self.assertRaises(AccessError):
            self.contato.with_user(self.secretaria).check_access("read")

    def test_o_pedido_abre_para_quem_le_o_pedido(self):
        if not self.pedido:
            self.skipTest("gz_clinica_adesao não instalado")
        pedido = self.pedido
        Acesso = self.env["ir.model.access"]
        quebram, abriram = {}, []
        usuarios = dict(self.usuarios)
        if self.secretaria:
            usuarios["secretaria"] = self.secretaria
        for perfil, usuario in usuarios.items():
            if not Acesso.with_user(usuario).check("gz.clinica.adesao", "read",
                                                   raise_exception=False):
                continue
            campos = campos_que_quebram(pedido.with_user(usuario))
            if campos:
                quebram[perfil] = sorted(campos)
            abriram.append(perfil)
        self.assertFalse(quebram, quebram)
        esperados = {"recepcao", "gestor"} | ({"secretaria"} if self.secretaria else set())
        self.assertTrue(esperados <= set(abriram), abriram)
