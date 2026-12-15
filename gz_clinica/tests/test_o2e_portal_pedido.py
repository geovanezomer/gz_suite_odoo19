# -*- coding: utf-8 -*-
"""Onda 2 · O2E (C9, J2) no `gz_clinica`: o portal do associado PEDE a saída do dependente.

O `gz_clinica` sozinho (convênio sem filial, ou sem a Gestão de Contratos): o pedido é a
solicitação "Tirar dependente" para a recepção, e nada muda no convênio. O termo de exclusão (o
caminho do balcão) está nos testes do `gz_portal_recepcao` (`test_o2e_portal_exclusao.py`).

Vermelhos no main 64d70ca: `gz_portal_pedir_exclusao`, o tipo "exclusao" da solicitação e a
migração 19.0.85.7.0 não existem; o antigo "desvincular" gravava `ativo=False` e devolvia o nome de
quem não era da família.

Rodar: --test-tags gz_o2e
"""
import importlib.util

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.misc import file_path

from .comum import GzClinicaTestCase
from .test_portal_agendar import _cpf

POST_O2E = "gz_clinica/migrations/19.0.85.7.0/post-o2e.py"
FRASE_ANTIGA = "aqui no portal ou diretamente com a sua distribuidora"


@tagged("post_install", "-at_install", "gz_o2e")
class TestO2ePortalPedido(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Parceiro = cls.env["res.partner"]
        empresa = cls.env.company.id
        cls.titular = Parceiro.create({"name": "Tânia Titular O2E", "is_paciente": True, "data_nascimento": "1985-01-01",
                                       "vat": _cpf(402118336), "company_id": empresa})
        cls.dependente = Parceiro.create({"name": "Davi Dependente O2E", "is_paciente": True, "data_nascimento": "1985-01-01",
                                          "vat": _cpf(402118344), "company_id": empresa})
        cls.outro = Parceiro.create({"name": "Otávio Outro O2E", "is_paciente": True, "data_nascimento": "1985-01-01",
                                     "vat": _cpf(402118352), "company_id": empresa})
        cls.dep_outro = Parceiro.create({"name": "Olga Dep Outro O2E", "is_paciente": True, "data_nascimento": "1985-01-01",
                                         "vat": _cpf(402118360), "company_id": empresa})
        cls.convenio = Parceiro.create({"name": "Cooperativa O2E", "is_company": True,
                                        "is_convenio": True})
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
                        "numero_identificacao": "UC-O2E-1"})
        cls.v_dep = Vinculo.create({
            "paciente_id": cls.dependente.id, "convenio_id": cls.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": cls.titular.id,
            "numero_identificacao": "UC-O2E-1"})
        Vinculo.create({"paciente_id": cls.outro.id, "convenio_id": cls.convenio.id,
                        "numero_identificacao": "UC-O2E-2"})
        cls.v_dep_outro = Vinculo.create({
            "paciente_id": cls.dep_outro.id, "convenio_id": cls.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": cls.outro.id,
            "numero_identificacao": "UC-O2E-2"})
        cls.env.user.group_ids = [(4, cls.env.ref("gz_clinica.group_recepcao").id)]

    def _solicitacoes(self, paciente):
        return self.env["gz.clinica.solicitacao.cadastro"].sudo().search(
            [("paciente_id", "=", paciente.id), ("tipo", "=", "exclusao")])

    def test_portal_nao_grava_ativo_e_registra_o_pedido(self):
        """C9: o pedido nasce; o vínculo continua ativo (sem termo assinado, ninguém sai)."""
        codigo = self.titular.gz_portal_pedir_exclusao(self.dependente)
        self.assertEqual(codigo, "pedido")
        self.assertTrue(self.v_dep.ativo, "o portal não grava `ativo`")
        pedido = self._solicitacoes(self.dependente)
        self.assertEqual(len(pedido), 1)
        self.assertEqual(pedido.solicitante_id, self.titular)
        self.assertEqual(pedido.estado, "pendente")
        self.assertIn("Nada mudou no convênio", pedido.descricao)
        self.assertIn(self.dependente, self.titular._gz_portal_exclusoes_pendentes())

    def test_segundo_pedido_nao_duplica(self):
        self.titular.gz_portal_pedir_exclusao(self.dependente)
        self.assertEqual(self.titular.gz_portal_pedir_exclusao(self.dependente), "ja_pedido")
        self.assertEqual(len(self._solicitacoes(self.dependente)), 1)

    def test_outro_associado_nao_pede_para_dependente_alheio(self):
        """Autorização por objeto: o id vem da URL; o dependente de OUTRA família é recusado, com
        a frase fixa (nem o nome dele), e nada nasce."""
        with self.assertRaises(UserError) as ctx:
            self.outro.gz_portal_pedir_exclusao(self.dependente)
        self.assertNotIn("Davi", str(ctx.exception))
        self.assertFalse(self._solicitacoes(self.dependente))
        self.assertTrue(self.v_dep.ativo)
        # o titular também não pede para si mesmo nem para quem não é paciente da família
        with self.assertRaises(UserError):
            self.titular.gz_portal_pedir_exclusao(self.titular)
        with self.assertRaises(UserError):
            self.titular.gz_portal_pedir_exclusao(self.env["res.partner"])

    def test_aprovar_a_solicitacao_nao_tira_ninguem(self):
        self.titular.gz_portal_pedir_exclusao(self.dependente)
        pedido = self._solicitacoes(self.dependente)
        pedido.action_aprovar()
        self.assertEqual(pedido.estado, "aprovada")
        self.assertTrue(self.v_dep.ativo, "aprovar não tira: a saída é o termo assinado")
        self.assertIn("não tira o dependente", pedido.message_ids[:1].body or "")


@tagged("post_install", "-at_install", "gz_o2e")
class TestO2eAvisoLegal(GzClinicaTestCase):
    """J2: o aviso ao associado não promete cancelar "aqui no portal" (o portal não cancela)."""

    def _migracao(self):
        spec = importlib.util.spec_from_file_location("gz_o2e_post", file_path(POST_O2E))
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    def test_migracao_troca_so_a_frase_e_e_idempotente(self):
        texto = ("<p>A mensalidade é descontada na sua conta de energia como uma linha separada. "
                 "Você pode cancelar quando quiser, %s.</p>" % FRASE_ANTIGA)
        convenio = self.env["res.partner"].create({
            "name": "Coop Aviso O2E", "is_company": True, "is_convenio": True,
            "aviso_legal": texto, "como_cancelar": "<p>Ligue para a recepção.</p>"})
        intocado = self.env["res.partner"].create({
            "name": "Coop Sem Frase O2E", "is_company": True, "is_convenio": True,
            "aviso_legal": "<p>Não é plano de saúde.</p>"})
        modulo = self._migracao()
        ajustados, _revisar = modulo.ajustar(self.env)
        self.assertIn(convenio.id, ajustados)
        self.assertNotIn(intocado.id, ajustados)
        convenio.invalidate_recordset()
        self.assertNotIn("aqui no portal", str(convenio.aviso_legal))
        self.assertIn("na recepção da sua unidade ou diretamente com a sua distribuidora",
                      str(convenio.aviso_legal))
        self.assertIn("linha separada", str(convenio.aviso_legal), "o resto do texto fica")
        self.assertIn("J2", convenio.message_ids[:1].body or "", "a nota no histórico")
        # idempotente: a segunda vez não acha mais a frase
        self.assertEqual(modulo.ajustar(self.env)[0], [])
