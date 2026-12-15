# -*- coding: utf-8 -*-
"""O Relatório de inclusão (F10, A11, D-R1; FR5: o convênio é o da unidade, só o que tem dependente,
sem filtro de tipo — os testes novos estão em `test_fr5_relatorio`): períodos no
calendário da unidade, fonte = eventos de adesão/inclusão do vínculo (também o que foi feito direto
no Odoo), colunas e CPF com o meio escondido, QR gerado no servidor com a URL de verificação do
gz_sign, PDF A4 deitado com o rodapé só "Documento de uso interno da Convsul.", sem totais, e o
registro de quem viu e exportou."""
import base64
import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf

try:
    from ..models.relatorio import qr_svg
except ImportError:  # o vermelho: a base (pr1) não tem o relatório
    qr_svg = None
from .comum import AREA, CenarioRecepcao
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

REL = AREA + "/relatorio"


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2Relatorio(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()
        env = cls.env
        cls.coop1 = cls.dados[cls.u1.id]["coop"]
        cls.coop2 = cls.dados[cls.u2.id]["coop"]
        cls.coop1.write({"gz_rc_periodicidade": "semanal",
                         "gz_rc_email_cooperativa": "cadastro@cooperativa.exemplo.com"})
        estado = env["res.country.state"].search([("code", "=", "SC")], limit=1)
        # Contrato novo hoje: titular + 2 dependentes, com o termo assinado (QR)
        cls.rita = env["res.partner"].create({
            "name": "Rita Relatório Souza", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("123456789"),
            "phone": "+55 48 99770-1234", "city": "Forquilhinha", "state_id": estado.id})
        cls.vinc_rita = env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.rita.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "3344556-1", "data_adesao": fields.Date.today()})
        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.deps_rita = Vinculo._gz_incluir_dependentes(cls.vinc_rita, [
            {"nome": "Ana Relatório Souza", "data_nascimento": "2015-02-03", "sexo": "F",
             "cpf": _cpf("223456789")},
            {"nome": "Bruno Relatório Souza", "data_nascimento": "2012-02-03", "sexo": "M",
             "cpf": _cpf("323456789")}], origem="autoatendimento", ativo=True)
        cls.termo = cls._termo(cls.vinc_rita, cls.u1, cls.deps_rita)
        cls.termo.with_context(gz_contrato_interno=True).write(
            {"data_assinatura": fields.Datetime.now() - timedelta(minutes=2)})
        # Adesão sem termo de adesão digital, com um termo de INCLUSÃO de outro dia no vínculo: a
        # linha "Contrato novo" não pode usar o comprovante da inclusão
        cls.otavio = env["res.partner"].create({
            "name": "Otavio Relatório Bez", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("423456789")})
        cls.vinc_otavio = env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.otavio.id, "convenio_id": cls.coop1.id,
            "numero_identificacao": "9988123-4", "data_adesao": fields.Date.today()})
        cls.termo_inclusao_otavio = cls._termo(cls.vinc_otavio, cls.u1,
                                               env["gz.clinica.paciente.convenio"])
        # FR5: a adesão só entra com dependente — o do Otavio entrou direto no Odoo, no mesmo dia
        dep_otavio = env["res.partner"].create({"name": "Iris Balcão Bez", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        vinc_dep_otavio = env["gz.clinica.paciente.convenio"].with_context(
            gz_transferencia=MARCA).create({
                "paciente_id": dep_otavio.id, "convenio_id": cls.coop1.id,
                "tipo_titularidade": "dependente", "titular_id": cls.otavio.id, "ativo": False,
                "numero_identificacao": "9988123-4D"})
        env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc_dep_otavio.id, "paciente_id": dep_otavio.id,
            "titular_id": cls.otavio.id, "convenio_id": cls.coop1.id, "tipo": "inclusao",
            "data": fields.Datetime.now()})
        # Inclusão feita direto no Odoo há 10 dias (sem termo digital)
        cls.marina = cls.dados[cls.u1.id]["titular"]
        cls.vinc_marina = cls.dados[cls.u1.id]["vinculo"]
        cls.dep_velho = env["res.partner"].create({"name": "Caio Balcão Lima", "is_paciente": True,
                                                   "data_nascimento": NASCIMENTO_ADULTO})
        vinc_dep = Vinculo.with_context(gz_transferencia=MARCA).create({
            "paciente_id": cls.dep_velho.id, "convenio_id": cls.coop1.id,
            "tipo_titularidade": "dependente", "titular_id": cls.marina.id, "ativo": False,
            "numero_identificacao": "3344556-1D"})
        env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc_dep.id, "paciente_id": cls.dep_velho.id, "titular_id": cls.marina.id,
            "convenio_id": cls.coop1.id, "tipo": "inclusao",
            "data": fields.Datetime.now() - timedelta(days=10)})
        # Fora: 40 dias atrás; outro convênio (de outra unidade)
        env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinc_dep.id, "paciente_id": cls.dep_velho.id, "titular_id": cls.marina.id,
            "convenio_id": cls.coop1.id, "tipo": "inclusao",
            "data": fields.Datetime.now() - timedelta(days=40)})

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self._entrar(self.recep1)

    def _ver(self, **filtros):
        return self.url_open(REL + "?" + "&".join("%s=%s" % par for par in filtros.items())).text

    def test_convenio_e_so_o_da_unidade(self):
        # FR5: o da unidade, sem seletor; o de outra unidade forjado no endereço é ignorado
        html = self._ver(convenio=self.coop2.id, periodo="30")
        self.assertNotIn("Todos os convênios", html)
        self.assertNotIn('name="convenio"', html.split('<form method="post"')[0],
                         "sem seletor de convênio (só o oculto do Exportar)")
        # obra 0811 (D-V6): o convênio da unidade no selo, pelo nome da área (gz_adesao_nome)
        Consulta = self.env["gz.recepcao.consulta"]
        self.assertIn(Consulta._gz_convenio_nome(self.coop1), html)
        self.assertNotIn(Consulta._gz_convenio_nome(self.coop2), html)
        self.assertNotIn(self.coop2.name, html)
        self.assertNotIn("Marina BRV", html)
        registro = self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "viu_relatorio")])
        self.assertEqual(len(registro), 1)
        self.assertIn(str(self.coop1.id), registro.campo)
        self.assertNotIn(str(self.coop2.id), registro.campo.split(" · ")[0])

    def test_linhas_colunas_qr_e_cpf_mascarado(self):
        html = self._ver(convenio=self.coop1.id, periodo="7")
        self.assertIn("Rita Relatório Souza", html)
        # política única de máscara (27/10/2026): na TELA da equipe o CPF inteiro (e, por O10 — dono,
        # 08/11 22:19 —, também no PDF e no pacote: test_exportar_pdf_…)
        digitos = re.sub(r"\D", "", self.rita.vat)
        self.assertIn("%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:]), html)
        self.assertNotIn("***.%s.%s-**" % (digitos[3:6], digitos[6:9]), html)
        self.assertIn("3344556-1", html)
        self.assertIn("Ana Relatório Souza", html)
        self.assertIn("Bruno Relatório Souza", html)
        self.assertIn("Forquilhinha/SC", html)
        self.assertIn("Contrato novo", html)
        url = self.termo.request_id.gz_url_verificacao()
        # V5 (dono, 10/11: "o QR não é enfeite"): na TELA, o MESMO QR do PDF dentro do link que abre
        # a verificação em nova aba (nunca a rota pública /report/barcode)
        qr = "data:image/svg+xml;base64,%s" % base64.b64encode(qr_svg(url)).decode()
        self.assertIn(qr, html)
        link = re.search(r'<a [^>]*href="%s"[^>]*>' % re.escape(url), html)
        self.assertTrue(link, "o QR sem o link da verificação")
        self.assertIn('target="_blank"', link.group(0))
        self.assertIn('rel="noopener"', link.group(0))
        self.assertNotIn("/report/barcode", html)
        linhas = self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.u1, self.coop1, fields.Date.today() - timedelta(days=6), fields.Date.today())
        self.assertIn("data:image/svg+xml;base64,%s" % base64.b64encode(qr_svg(url)).decode(),
                      [l["qr"] for l in linhas if l["titular"] == "Rita Relatório Souza"][0])
        # as duas inclusões da Rita estão NA linha da adesão (uma linha só por família e dia)
        linhas = self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.u1, self.coop1, fields.Date.today() - timedelta(days=6), fields.Date.today())
        da_rita = [l for l in linhas if l["titular"] == "Rita Relatório Souza"]
        self.assertEqual(len(da_rita), 1)
        self.assertEqual(da_rita[0]["termo"], self.termo.name)
        do_otavio = [l for l in linhas if l["titular"] == "Otavio Relatório Bez"]
        self.assertEqual(len(do_otavio), 1)
        self.assertEqual((do_otavio[0]["termo"], do_otavio[0]["qr"]), ("", ""),
                         "a adesão nunca mostra o comprovante de uma inclusão")
        # sem quadro de totais, rodapé só o de uso interno
        self.assertNotIn("Total", html)
        self.assertNotIn("vidas", html)
        self.assertIn("Documento de uso interno da Convsul.", html)
        self.assertNotIn("LGPD", html)
        self.assertIn("Periodicidade do convênio", html)
        self.assertIn("cadastro@cooperativa.exemplo.com", html)
        registro = self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "viu_relatorio")])
        self.assertEqual(len(registro), 1)
        self.assertIn(str(self.coop1.id), registro.campo)

    def test_periodos_e_a_inclusao_feita_no_odoo(self):
        self.assertNotIn("Caio Balcão Lima", self._ver(convenio=self.coop1.id, periodo="7"))
        html = self._ver(convenio=self.coop1.id, periodo="15")
        self.assertIn("Caio Balcão Lima", html)
        self.assertIn("Assinado em papel", html)
        self.assertIn("Inclusão de dependente", html)
        self.assertEqual(html.count("Caio Balcão Lima"), 1, "a de 40 dias não entra")
        self.assertEqual(self._ver(convenio=self.coop1.id, periodo="30").count("Caio Balcão Lima"),
                         1)
        self.assertNotIn("Rita Relatório Souza", self._ver(convenio=self.coop1.id, periodo="ontem"))
        hoje = self.u1._gz_hoje()
        html = self._ver(convenio=self.coop1.id, periodo="intervalo",
                         de=(hoje - timedelta(days=45)).isoformat(), ate=hoje.isoformat())
        self.assertEqual(html.count("Caio Balcão Lima"), 2)
        html = self._ver(convenio=self.coop1.id, periodo="intervalo", de=hoje.isoformat(),
                         ate=(hoje - timedelta(days=2)).isoformat())
        self.assertIn("vem antes", html)
        html = self._ver(convenio=self.coop1.id, periodo="intervalo", de=hoje.isoformat(),
                         ate=(hoje + timedelta(days=2)).isoformat())
        self.assertIn("não pode passar de hoje", html)

    def test_exportar_pdf_registrado_com_cabecalho_e_rodape(self):
        html = self._ver(convenio=self.coop1.id, periodo="7")
        token = self._csrf(html)
        resposta = self.url_open(REL + "/pdf", data={
            "csrf_token": token, "convenio": str(self.coop1.id), "periodo": "7",
            "de": "", "ate": ""})
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Cache-Control"], "no-store, max-age=0")
        texto = resposta.text       # no modo de teste o Odoo devolve o HTML do relatório
        self.assertIn("Relatório de inclusão", texto)
        self.assertIn(self.coop1.name, texto)
        self.assertIn("Convsul ALF", texto)
        self.assertIn("Documento de uso interno da Convsul.", texto)
        self.assertIn("Gerado em", texto)
        self.assertIn("Rosana Recepção ALF", texto)
        self.assertIn('class="page"', texto)
        self.assertNotIn("Total", texto)
        self.assertNotIn("Tipo:", texto)
        self.assertIn("data:image/svg+xml;base64,", texto)
        # O10 (dono, 08/11 22:19): "PDF e pacote à cooperativa não podem ir mascarados" — o CPF e a
        # UC servem para a cooperativa liberar o cadastro (antes: mascarado, 27/10/2026)
        digitos = re.sub(r"\D", "", self.rita.vat)
        self.assertNotIn("***.%s.%s-**" % (digitos[3:6], digitos[6:9]), texto)
        self.assertIn("%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:]), texto)
        self.assertIn("3344556-1", texto)
        relatorio = self.env.ref("gz_portal_recepcao.action_relatorio_inclusao")
        self.assertEqual(relatorio.paperformat_id.orientation, "Landscape")
        self.assertEqual(relatorio.paperformat_id.format, "A4")
        self.assertTrue(self.env["gz.recepcao.log"].search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "exportou_relatorio")]))
        # FR5: o convênio de outra unidade no POST não muda nada (sai o da unidade); período
        # inválido não exporta
        resposta = self.url_open(REL + "/pdf", data={"csrf_token": token,
                                                     "convenio": str(self.coop2.id), "periodo": "7"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(self.coop1.name, resposta.text)
        self.assertNotIn(self.coop2.name, resposta.text)
        resposta = self.url_open(REL + "/pdf", data={"csrf_token": token, "periodo": "intervalo",
                                                     "de": "x", "ate": ""})
        self.assertEqual(resposta.status_code, 404)

    def test_pdf_de_verdade_pelo_wkhtmltopdf(self):
        Relatorio = self.env["gz.recepcao.relatorio"].with_user(self.recep1).sudo()
        hoje = self.u1._gz_hoje()
        dados = {"cab": Relatorio._gz_cabecalho(self.u1, self.coop1, hoje - timedelta(days=6), hoje),
                 "linhas": Relatorio._gz_linhas(self.u1, self.coop1, hoje - timedelta(days=6), hoje),
                 "rodape": Relatorio._gz_rodape(self.u1)}
        conteudo, formato = Relatorio.with_context(force_report_rendering=True)._gz_pdf(self.u1, dados)
        self.assertEqual(formato, "pdf")
        self.assertTrue(conteudo.startswith(b"%PDF"))

    def test_cinco_unidades_cada_uma_so_os_seus_convenios(self):
        for empresa in self.unidades:
            with self.subTest(unidade=empresa.name):
                self._entrar(self.recep[empresa.id])
                html = self.url_open(REL).text
                for outra in self.unidades:
                    # obra 0811 (D-V6): o selo usa o nome do convênio da área (gz_adesao_nome)
                    nome = self.env["gz.recepcao.consulta"]._gz_convenio_nome(
                        self.dados[outra.id]["coop"])
                    (self.assertIn if outra == empresa else self.assertNotIn)(nome, html)
