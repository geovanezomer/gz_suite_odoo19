# -*- coding: utf-8 -*-
"""FR5 (dono, 23/10/2026): o Relatório de inclusão só com o que tem dependente (a cooperativa
autoriza o desconto adicional do dependente na fatura de energia), sem o filtro "Tipo", com o
convênio da unidade (sem seletor; mensagem quando a unidade não tem convênio; o seletor só se tiver
mais de um) — e a aba "Resolvidos" passa a se chamar "Concluídos" em todo texto visível."""
import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf

from .comum import AREA, CenarioRecepcao
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

REL = AREA + "/relatorio"
SEM_CONVENIO = "Esta unidade não tem convênio cadastrado. Fale com o gestor."


def _texto(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


@tagged("post_install", "-at_install", "gz_up_fr5", "gz_portal_recepcao")
class TestFR5Relatorio(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        env = cls.env
        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.coop1 = cls.dados[cls.u1.id]["coop"]
        # Contrato novo SÓ do titular (hoje): fora
        cls.sergio = env["res.partner"].create({
            "name": "Sergio Sozinho Mattei", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("523456781")})
        Vinculo.create({"paciente_id": cls.sergio.id, "convenio_id": cls.coop1.id,
                        "numero_identificacao": "7711001-1", "data_adesao": fields.Date.today()})
        # Contrato novo com um dependente (hoje): dentro
        cls.lucia = env["res.partner"].create({
            "name": "Lucia Família Costa", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("623456781")})
        vinc_lucia = Vinculo.create({
            "paciente_id": cls.lucia.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "7711002-2", "data_adesao": fields.Date.today()})
        Vinculo._gz_incluir_dependentes(vinc_lucia, [
            {"nome": "Teo Família Costa", "data_nascimento": "2014-04-05", "sexo": "M",
             "cpf": _cpf("723456781")}], origem="autoatendimento", ativo=True)
        # Inclusão de dependente (hoje) num contrato antigo, feita direto no Odoo: dentro
        # (o titular de contrato antigo, sem evento de adesão no período: vínculo trazido)
        cls.marina = env["res.partner"].create({
            "name": "Marina Antiga Lima", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("923456781")})
        Vinculo.with_context(gz_transferencia=MARCA).create({
            "paciente_id": cls.marina.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "7711003-3",
            "data_adesao": fields.Date.today() - timedelta(days=400)})
        cls.dep_marina = env["res.partner"].create({"name": "Nina Inclusão Lima",
                                                    "is_paciente": True,
                                                    "data_nascimento": NASCIMENTO_ADULTO})
        vinc_dep = Vinculo.with_context(gz_transferencia=MARCA).create({
            "paciente_id": cls.dep_marina.id, "convenio_id": cls.coop1.id,
            "tipo_titularidade": "dependente", "titular_id": cls.marina.id, "ativo": False,
            "numero_identificacao": "5511234-1N"})
        env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc_dep.id, "paciente_id": cls.dep_marina.id,
            "titular_id": cls.marina.id, "convenio_id": cls.coop1.id, "tipo": "inclusao",
            "data": fields.Datetime.now()})

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self._entrar(self.recep1)

    def _linhas(self):
        hoje = self.u1._gz_hoje()
        return self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.u1, self.coop1, hoje - timedelta(days=6), hoje)

    # ── 1. só o que tem dependente ──────────────────────────────────────
    def test_adesao_sem_dependente_fica_fora(self):
        titulares = [linha["titular"] for linha in self._linhas()]
        self.assertNotIn("Sergio Sozinho Mattei", titulares)
        self.assertNotIn("Sergio Sozinho Mattei", self.url_open(REL).text)

    def test_adesao_com_dependente_entra_com_o_dependente(self):
        da_lucia = [l for l in self._linhas() if l["titular"] == "Lucia Família Costa"]
        self.assertEqual(len(da_lucia), 1)
        self.assertEqual(da_lucia[0]["tipo"], "Contrato novo")
        self.assertIn("Teo Família Costa", da_lucia[0]["dependentes"])
        html = self.url_open(REL).text
        self.assertIn("Lucia Família Costa", html)
        self.assertIn("Teo Família Costa", html)

    def test_inclusao_de_dependente_entra(self):
        da_marina = [l for l in self._linhas() if "Nina Inclusão Lima" in l["dependentes"]]
        self.assertEqual(len(da_marina), 1)
        self.assertEqual(da_marina[0]["tipo"], "Inclusão de dependente")
        self.assertIn("Nina Inclusão Lima", self.url_open(REL).text)

    def test_toda_linha_tem_dependente(self):
        linhas = self._linhas()
        self.assertTrue(linhas)
        self.assertNotIn("—", [linha["dependentes"] for linha in linhas])

    # ── 2 e 3. sem filtro de tipo; o convênio é o da unidade ─────────────
    def test_sem_parametro_usa_o_convenio_da_unidade(self):
        html = self.url_open(REL).text
        # D-V7 (obra 0811): "Baixar relatório em PDF"; D-V6: o convênio da unidade num selo
        self.assertIn("Baixar relatório em PDF", html)
        self.assertIn(self.env["gz.recepcao.consulta"]._gz_convenio_nome(self.coop1), html)
        self.assertNotIn('name="convenio"', html.split('<form method="post"')[0],
                         "sem seletor de convênio com um convênio só")
        self.assertNotIn("Escolha o convênio", html)
        registro = self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "viu_relatorio")])
        self.assertEqual(len(registro), 1)
        self.assertTrue(registro.campo.startswith("%d · " % self.coop1.id), registro.campo)
        # o PDF também sem o parâmetro do convênio
        resposta = self.url_open(REL + "/pdf", data={"csrf_token": self._csrf(html),
                                                     "periodo": "7"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(self.coop1.name, resposta.text)
        self.assertIn("Lucia Família Costa", resposta.text)
        self.assertNotIn("Sergio Sozinho Mattei", resposta.text)

    def test_sem_filtro_de_tipo(self):
        html = self.url_open(REL).text
        self.assertNotIn('name="tipo"', html)
        self.assertNotIn("Tipo:", _texto(html))
        self.assertNotIn("contratos novos e inclusões", html)
        self.assertNotIn("Inclusão de dependente</label>", html)
        # o tipo forjado no endereço não filtra nada
        html = self.url_open(REL + "?periodo=7&tipo=cadastro").text
        self.assertIn("Nina Inclusão Lima", html)
        cab = self.env["gz.recepcao.relatorio"]._gz_cabecalho(
            self.u1, self.coop1, self.u1._gz_hoje(), self.u1._gz_hoje())
        self.assertNotIn("tipo", cab)

    def test_unidade_sem_convenio_mostra_a_mensagem(self):
        self.coop1.convenio_company_id = False
        html = self.url_open(REL).text
        self.assertIn(SEM_CONVENIO, html)
        self.assertNotIn("Baixar relatório em PDF", html)
        self.assertFalse(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "viu_relatorio")]))
        resposta = self.url_open(REL + "/pdf", data={"csrf_token": self._csrf(html),
                                                     "periodo": "7"})
        self.assertEqual(resposta.status_code, 404)

    def test_mais_de_um_convenio_mostra_o_seletor_sem_todos(self):
        outro = self._convenio(self.u1, "FR5X", "+55 48 99555-0551", _cpf("823456781"),
                               fields.Date.today())[0]
        outro.name = "Cooperativa Segunda FR5"
        html = self.url_open(REL).text
        self.assertIn('name="convenio"', html)
        self.assertIn("Escolha o convênio para ver o relatório.", html)
        self.assertNotIn("Todos", re.sub(r"<[^>]+>", " ", html.split('name="convenio"')[1]
                                         .split("</select>")[0]))
        self.assertIn("Cooperativa Segunda FR5", html)
        html = self.url_open(REL + "?periodo=7&convenio=%d" % self.coop1.id).text
        self.assertIn("Lucia Família Costa", html)
        self.assertIn("Baixar relatório em PDF", html)
        html = self.url_open(REL + "?periodo=7&convenio=%d" % outro.id).text
        self.assertNotIn("Lucia Família Costa", html)
        # PRD §5-I4 (obra 0811): o vazio do tipo
        self.assertIn("Nenhuma inclusão no período.", html)

    def test_dica_do_relatorio_nao_manda_escolher_convenio(self):
        html = self.url_open(REL).text
        self.assertNotIn("Escolha o convênio e o período", html)
        # obra 0811 (D-V6/D-V7): "Escolha o relatório e o período e baixe o PDF"
        self.assertIn("Escolha o relatório e o período e baixe o PDF", html)

    # ── 5. "Concluídos" ─────────────────────────────────────────────────
    def test_aba_concluidos(self):
        html = self.url_open(AREA).text
        self.assertIn("Concluídos", html)
        self.assertNotIn("Resolvidos", _texto(html))
        html = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn("Concluídos", html)
        self.assertNotIn("Resolvidos", _texto(html))
        self.assertNotIn("Resolvidos", _texto(self.url_open(REL).text))
        campo = self.env["res.company"]._fields["gz_rc_dica_resolvidos"]
        self.assertEqual(campo.string, "Dica: Concluídos")
        self.assertNotIn("Resolvidos", campo.help)
        vista = self.env.ref("gz_portal_recepcao.res_config_settings_view_form_gz_recepcao")
        self.assertIn('string="Concluídos"', vista.arch_db)
        self.assertNotIn('string="Resolvidos"', vista.arch_db)
