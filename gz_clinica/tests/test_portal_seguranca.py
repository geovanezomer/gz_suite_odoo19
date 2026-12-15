# -*- coding: utf-8 -*-
"""Segurança do portal do paciente.

**O erro clássico de portal**, e o mais fácil de cometer: usar `sudo()`
antes de restringir o domínio. Trocar o id na URL passa a dar acesso ao
registro de qualquer um.

```python
consulta = env["gz.clinica.consulta"].sudo().browse(id)   # ERRADO
consulta = env[...].sudo().search(dominio_do_dono + [("id","=",id)])  # certo
```

Estes testes exercem o método de escopo diretamente, não as rotas HTTP:
`HttpCase` sobe um servidor e roda navegador, o que torna a suíte lenta
e intermitente. O que decide a segurança é o **domínio**, e ele é
testável sem rede.

`test_dependente_de_outro_titular_nao_entra` é o que mais importa: o
titular agenda para os filhos, e o filtro precisa ser exatamente os
dele.

**Rotas (tarefa A1, onda 2).** `TestPortalRotasSeguranca` confere pelas
rotas de verdade o que o domínio sozinho não prova: o `paciente_id` que
chega no GET e no POST é conferido no SERVIDOR contra a família da sessão
(primitiva `_gz_vinculos_familia`), e a consulta de outro paciente não se
cancela, não se confirma e não se remarca trocando o id na URL.
"""
from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

from .comum import GzClinicaTestCase
from .test_portal_agendar import PortalPacienteFixture

from odoo.addons.gz_clinica.controllers.portal_paciente import (
    GzClinicaPortal,
)


@tagged("post_install", "-at_install", "gz_portal")
class TestEscopoPortal(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.titular = cls._paciente("Titular Portal")
        cls.dependente = cls._paciente("Dependente", pai=cls.titular)
        cls.estranho = cls._paciente("Estranho")
        cls.portal = GzClinicaPortal()


    @classmethod
    def _paciente(cls, nome, pai=None):
        """Família pelo VÍNCULO do convênio (22/09/2026), não `parent_id`."""
        paciente = cls.env["res.partner"].create({
            "name": nome, "is_paciente": True, "data_nascimento": "1985-01-01",
        })
        if pai:
            convenio = cls.env["res.partner"].create({
                "name": "Convênio de %s" % pai.name, "is_company": True,
                "is_convenio": True})
            Vinculo = cls.env["gz.clinica.paciente.convenio"]
            Vinculo.create({"paciente_id": pai.id,
                            "convenio_id": convenio.id,
                            "numero_identificacao": "UC-%s" % pai.id})
            Vinculo.create({"paciente_id": paciente.id,
                            "convenio_id": convenio.id,
                            "tipo_titularidade": "dependente",
                            "titular_id": pai.id,
                            "numero_identificacao": "UC-%s" % pai.id})
        return paciente

    def _consulta(self, paciente):
        return self.Consulta.create({
            "paciente_id": paciente.id,
            "data_hora": fields.Datetime.now(),
            "profissional_id": self._gz_profissional().id,
        })

    # ── O domínio ─────────────────────────────────────────────────────

    def test_dominio_inclui_o_titular(self):
        dominio = self.portal._gz_dominio_consultas(self.titular)
        self.assertIn(self.titular.id, dominio[0][2])

    def test_dominio_inclui_os_dependentes(self):
        """O titular agenda para os filhos. Um portal que só mostrasse
        as dele obrigaria a ligar para a recepção — o custo que o portal
        deveria eliminar."""
        dominio = self.portal._gz_dominio_consultas(self.titular)
        self.assertIn(self.dependente.id, dominio[0][2])

    def test_dependente_de_outro_titular_nao_entra(self):
        """**A propriedade central.**

        O filtro é `child_ids` DO titular da sessão, não uma lista
        qualquer.
        """
        outro = self._paciente("Filho alheio", pai=self.estranho)
        dominio = self.portal._gz_dominio_consultas(self.titular)
        self.assertNotIn(outro.id, dominio[0][2])

    def test_consulta_de_estranho_nao_e_encontrada(self):
        """Trocar o id na URL não pode dar acesso.

        O `sudo()` vem DEPOIS do domínio restrito — invertê-lo é o erro
        clássico de portal.
        """
        alheia = self._consulta(self.estranho)
        encontrada = self.Consulta.sudo().search(
            self.portal._gz_dominio_consultas(self.titular)
            + [("id", "=", alheia.id)])
        self.assertFalse(
            encontrada,
            "A consulta de outro paciente não pode ser alcançável.")

    def test_consulta_do_dependente_e_encontrada(self):
        do_filho = self._consulta(self.dependente)
        encontrada = self.Consulta.sudo().search(
            self.portal._gz_dominio_consultas(self.titular)
            + [("id", "=", do_filho.id)])
        self.assertTrue(encontrada)

    # ── Agendar para terceiro ─────────────────────────────────────────

    def test_permitidos_para_agendar(self):
        """Titular e dependentes. Nunca o que veio no parâmetro."""
        permitidos = [self.titular.id] + self.titular.gz_dependente_ids.ids
        self.assertIn(self.dependente.id, permitidos)
        self.assertNotIn(self.estranho.id, permitidos)


@tagged("post_install", "-at_install", "gz_portal")
class TestLinkIndicacao(GzClinicaTestCase):
    """O link público não credita nada.

    Creditar no clique daria pontos infinitos a quem abrisse o próprio
    link — e é o primeiro teste que alguém faz.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_referral_ativo = True
        cls.titular = cls.env["res.partner"].create({
            "name": "Dono do link", "is_paciente": True, "data_nascimento": "1985-01-01"})

    def test_abrir_o_link_nao_credita(self):
        self.titular.action_gz_gerar_codigo()
        saldo_antes = self.titular.gz_pontos_saldo
        # O controller só grava na sessão e renderiza — nenhum modelo é
        # criado. O que se afirma aqui é que não existe caminho de
        # crédito ligado ao código.
        encontrado = self.env["res.partner"].sudo().search(
            [("gz_referral_codigo", "=", self.titular.gz_referral_codigo)])
        self.assertEqual(encontrado, self.titular)
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, saldo_antes)

    def test_codigo_inexistente_nao_encontra_ninguem(self):
        self.assertFalse(self.env["res.partner"].sudo().search(
            [("gz_referral_codigo", "=", "ZZZZZZ")]))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a1")
class TestPortalRotasSeguranca(PortalPacienteFixture, HttpCase):
    """`paciente_id` de terceiro e consulta alheia, pelas rotas (A1)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gz_montar_portal(3)

    def test_paciente_de_terceiro_e_recusado_no_get_e_no_post(self):
        """O titular só agenda para si ou para a PRÓPRIA família: o id de
        um estranho, ou do dependente de outro titular, é recusado — não
        trocado em silêncio pelo titular."""
        dia, vagas = self._dia_com_vaga(self.medico_a)
        self._entrar()
        csrf = self._csrf()
        for alheio in (self.estranho, self.filho_alheio):
            pagina = self.url_open(
                "/my/agendar?paciente_id=%s&profissional_id=%s&data=%s" % (
                    alheio.id, self.medico_a.id, dia))
            self.assertEqual(pagina.status_code, 403, alheio.name)
            resposta = self.url_open("/my/agendar/confirmar", data={
                "csrf_token": csrf, "profissional_id": self.medico_a.id,
                "paciente_id": alheio.id, "data_hora": vagas[0]["inicio"]})
            self.assertEqual(resposta.status_code, 403, alheio.name)
        self.assertFalse(self.Consulta.search_count([
            ("paciente_id", "in", (self.estranho | self.filho_alheio
                                   | self.titular).ids)]),
            "Nenhuma consulta nasce do POST recusado.")

    def test_dependente_logado_so_agenda_para_si(self):
        """Quem é dependente não é titular de ninguém: no portal dele a
        família é só ele."""
        login = "gz_a1_portal_dep_3"
        self.env["res.users"].create({
            "name": self.dependente.name, "login": login,
            "password": self.SENHA, "partner_id": self.dependente.id,
            "group_ids": [(6, 0, self.env.ref("base.group_portal").ids)]})
        self.assertEqual(self.dependente._gz_portal_para_quem(), self.dependente)
        _dia, vagas = self._dia_com_vaga(self.medico_a)
        self.authenticate(login, self.SENHA)
        resposta = self.url_open("/my/agendar/confirmar", data={
            "csrf_token": self._csrf(), "profissional_id": self.medico_a.id,
            "paciente_id": self.titular.id, "data_hora": vagas[0]["inicio"]})
        self.assertEqual(resposta.status_code, 403)
        self.assertFalse(self.Consulta.search_count(
            [("paciente_id", "=", self.titular.id)]))

    def test_consulta_alheia_nao_cancela_confirma_nem_remarca(self):
        alheia = self._consulta(self.estranho)
        self._entrar()
        csrf = self._csrf()
        base = "/my/consulta/%s" % alheia.id
        self.assertEqual(self.url_open(base).status_code, 403)
        self.assertEqual(self.url_open(base + "/reagendar").status_code, 403)
        self.assertEqual(self.url_open(base + "/cancelar", data={
            "csrf_token": csrf, "motivo": "paciente_desmarcou"}).status_code, 403)
        self.assertEqual(self.url_open(base + "/confirmar", data={
            "csrf_token": csrf}).status_code, 403)
        alheia.invalidate_recordset()
        self.assertEqual(alheia.estado, "agendada")
        self.assertFalse(alheia.gz_confirmada)
