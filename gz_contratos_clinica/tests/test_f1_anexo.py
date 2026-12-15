# -*- coding: utf-8 -*-
"""FF1 (19/10/2026, entrega 1910b): o Anexo I ("Grupo familiar") imprime o nome da mãe e o nome do
pai de cada DEPENDENTE, logo depois da data de nascimento.

Pedido do dono: "Essa informação precisa sair impressa também no PDF do contrato em que aparecem as
informações do dependente. Ela vale para os próximos; os que já estão assinados [ficam como estão]."
* inclusão: os dois nomes do cadastro (`gz_clinica`), na ordem da ficha;
* dependente antigo, sem o dado: "Não informado" — vale também na exclusão (a mesma ficha);
* o TITULAR não ganha as linhas (o pedido é do dependente);
* o termo já gerado/assinado não muda quando o cadastro muda depois.

Vermelhos contra `entrega-1910a`: os campos não existiam e a ficha não tinha as duas linhas.
Rodar: --test-tags gz_up_ff1
"""
from lxml import etree

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from .test_termos import _ligar_termos

MAE, PAI = "Rosália Aparecida Vieira", "Joaquim Baltazar Vieira"
#: no modo de teste o "PDF" do termo é HTML: o carimbo do gz_sign falha (e registra) — esperado
LOG_PDF = "odoo.addons.gz_sign.models.gz_sign_pdf"


def _fichas(html):
    """{título da ficha: [(rótulo, valor), ...]} do HTML dos anexos."""
    raiz = etree.fromstring("<div>%s</div>" % (html or ""), etree.HTMLParser())
    fichas = {}
    for tabela in raiz.iter("table"):
        titulo = " ".join(tabela.xpath("string(.//th)").split())
        fichas[titulo] = [tuple(" ".join(td.xpath("string(.)").split()) for td in tr.xpath("./td"))
                          for tr in tabela.xpath(".//tr[td]")]
    return fichas


def _rotulos(ficha):
    return [rotulo for rotulo, _valor in ficha]


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff1")
class TestF1AnexoFiliacao(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.exclusao_auto", "True")
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (filiação)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano filiação", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "trocas_periodo_meses": 12,
            "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        # O titular também pode ter a filiação no cadastro: ela NÃO sai na ficha dele.
        self.titular = self._gz_paciente(
            "Titular Filiação", vat="529.982.247-25", email="t@filiacao.test",
            gz_nome_mae="Mãe Do Titular Souza", gz_nome_pai="Pai Do Titular Souza")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FILIACAO"})
        self._enviar()   # a adesão do titular sai antes: a inclusão é termo próprio

    def _enviar(self):
        self.Contrato._cron_gz_termos_enviar()

    def _dep(self, nome, **cadastro):
        pessoa = self._gz_paciente(nome, data_nascimento="2016-05-10", **cadastro)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-FILIACAO"})

    def _termo(self, evento, vinculo):
        termo = self.Contrato.search([
            ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento).id),
            ("dependente_vinculo_ids", "in", vinculo.ids)])
        self.assertEqual(len(termo), 1, evento)
        self._enviar()
        self.assertTrue(termo.anexos_renderizados, (termo.estado, termo.envio_erro))
        return termo

    def test_inclusao_imprime_mae_e_pai_depois_do_nascimento(self):
        dep = self._dep("Heitor Filiação Vieira", gz_nome_mae=MAE, gz_nome_pai=PAI)
        fichas = _fichas(self._termo("inclusao", dep).anexos_renderizados)
        ficha = fichas["DEPENDENTE 1"]
        self.assertEqual(_rotulos(ficha), ["Nome completo", "CPF", "Data de nascimento",
                                           "Nome da mãe", "Nome do pai", "Data de inclusão"])
        self.assertIn(("Nome da mãe", MAE), ficha)
        self.assertIn(("Nome do pai", PAI), ficha)
        self.assertNotIn("Nome da mãe", _rotulos(fichas["TITULAR"]), "só na ficha do dependente")

    def test_dependente_antigo_sai_nao_informado_tambem_na_exclusao(self):
        dep = self._dep("Antigo Sem Filiação")
        ficha = _fichas(self._termo("inclusao", dep).anexos_renderizados)["DEPENDENTE 1"]
        self.assertIn(("Nome da mãe", "Não informado"), ficha)
        self.assertIn(("Nome do pai", "Não informado"), ficha)
        dep.paciente_id.gz_nome_mae = MAE       # a recepção completou só a mãe
        dep.ativo = False
        ficha = _fichas(self._termo("exclusao", dep).anexos_renderizados)["DEPENDENTE 1"]
        self.assertIn(("Nome da mãe", MAE), ficha)
        self.assertIn(("Nome do pai", "Não informado"), ficha)

    def test_termo_assinado_nao_muda_quando_o_cadastro_muda(self):
        dep = self._dep("Heitor Filiação Vieira", gz_nome_mae=MAE, gz_nome_pai=PAI)
        termo = self._termo("inclusao", dep)
        with mute_logger(LOG_PDF):
            termo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(termo.estado, "assinado")
        antes = termo.anexos_renderizados
        dep.paciente_id.write({"gz_nome_mae": "Outra Mãe Qualquer", "gz_nome_pai": "Outro Pai"})
        self.env.flush_all()
        termo.invalidate_recordset()
        self.assertEqual(termo.anexos_renderizados, antes)
        self.assertNotIn("Outra Mãe", str(termo.anexos_renderizados))
