# -*- coding: utf-8 -*-
"""Onda 2 do ciclo do contrato, tarefa O2D (24/11/2026): o lado do pedido (site e "Contrato novo"
do balcão, que abrem o mesmo pré-cadastro).

* **C8** — a readesão pelo pedido (linha nova, `_gz_cadastrar_titular` → `_gz_ativar_titular`)
  grava "Readesão" no histórico; gravava "Adesão pelo autoatendimento".
* **D5** (dono, 24/11 19:09: não bloqueia) — a pessoa com multa de contrato anterior em aberto: no
  envio, o pedido ganha o alerta informativo; a aprovação CONCLUI e a multa vai à fila "a
  conferir" do gestor (estado no contrato novo + tarefa), que registra quitada, parcelada ou
  perdoada. A multa vem do ponto de contribuição
  `_gz_multas_a_conferir` (aqui simulado; a detecção pela fatura é testada no `gz_clinica` e a do
  balcão no `gz_portal_recepcao`).
* **C13** — a linha cujo CPF é de quem saiu DESTA família e está na quarentena não é ligada (nem
  sozinha no envio, nem por "Usar o cadastro existente"): a família assinaria um termo que a
  aprovação recusaria.

Vermelhos contra o main 64d70ca: todos os desta classe, salvo a guarda
test_sem_quarentena_continua_ligando. Rodar: --test-tags gz_o2d
"""
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor
from ..models.adesao import so_digitos
from .test_adesao import ENVIO, _Base
from .test_c1_conferencia import ENVIAR_TERMO, _CenarioTres

TERMO = "odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo._gz_termo_enviar_agora"
CPF_SAIU = "111.444.777-35"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_o2d")
class TestO2dReadesaoPeloPedido(GzClinicaTestCase, _CenarioTres):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_tres()
        cls.gestor_a = new_test_user(
            cls.env, login="o2d_gestor_a",
            groups="base.group_user,base.group_partner_manager,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _readesao(self):
        """A titular A cancelou; o pré-cadastro dela (o site, ou o "Contrato novo" do balcão)."""
        antigo = self.vinc_a
        antigo.with_user(self.recep_a).gz_cancelar_contrato("Mudou de cidade (o2d site)")
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": self.titular_a.id,
            "convenio_id": antigo.convenio_id.id, "company_id": self.emp_a.id,
            "cpf": so_digitos(self.titular_a.vat),
            "celular": so_digitos(self.titular_a.phone)[-11:],
            "t_nome": self.titular_a.name, "t_uc": antigo.numero_identificacao})
        return antigo, pedido

    def _multa_a_conferir(self, antigo):
        """A multa que espera o gestor (o ponto de contribuição do núcleo)."""
        cancelamento = antigo.evento_ids.filtered(lambda e: e.tipo == "cancelamento")[:1]
        Vinculo = type(self.env["gz.clinica.paciente.convenio"])

        def a_conferir(_modelo, vinculos):
            if antigo not in vinculos:
                return []
            return [{"vinculo": antigo.sudo(), "valor": 90.0, "fatura": False,
                     "depois_de": cancelamento.id,
                     "texto": "multa de R$ 90,00 do termo de cancelamento (o2d site)"}]

        self.patch(Vinculo, "_gz_multas_a_conferir", a_conferir)

    def _adesao(self, vinculo):
        return vinculo.sudo().evento_ids.filtered(lambda e: e.tipo == "adesao")

    def test_readesao_pelo_pedido_rotula_readesao(self):
        antigo, pedido = self._readesao()
        with patch(ENVIAR_TERMO, return_value=None):
            novo = pedido._gz_cadastrar_titular()
        self.assertNotEqual(novo, antigo)
        pedido._gz_ativar_titular()
        self.assertTrue(novo.ativo)
        self.assertEqual(self._adesao(novo).mapped("motivo"), ["Readesão"],
                         "o site gravava 'Adesão pelo autoatendimento' para a readesão (C8)")

    def test_readesao_com_multa_conclui_e_vai_ao_gestor(self):
        antigo, pedido = self._readesao()
        self._multa_a_conferir(antigo)
        with patch(ENVIAR_TERMO, return_value=None):
            novo = pedido._gz_cadastrar_titular()
        self.assertIn("há uma multa do contrato anterior", pedido.alertas or "")
        self.assertIn("a aprovação segue normalmente", pedido.alertas or "")
        self.assertTrue(pedido.gz_multa_em_aberto)
        # a aprovação conclui na hora (dono, 24/11 19:09: ninguém fica de fora esperando)
        pedido._gz_ativar_titular()
        self.assertTrue(novo.ativo)
        self.assertEqual(self._adesao(novo).mapped("motivo"), ["Readesão"])
        self.assertEqual(novo.gz_multa_anterior_estado, "a_conferir")
        self.assertTrue(self.titular_a.sudo().activity_ids.filtered(
            lambda a: "Conferir a multa do contrato anterior" in (a.summary or "")))
        # só o gestor registra
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        with self.assertRaises(AccessError):
            Vinculo.with_user(self.recep_a).gz_resolver_multa_em_aberto(
                self.titular_a, antigo.convenio_id, "perdoada", "Pediu (o2d site)")
        acao = pedido.with_user(self.gestor_a).action_gz_multa_em_aberto()
        self.assertEqual(acao["context"]["default_paciente_id"], self.titular_a.id)
        evento = Vinculo.with_user(self.gestor_a).gz_resolver_multa_em_aberto(
            self.titular_a, antigo.convenio_id, "parcelada", "Acordo em 3 parcelas (o2d site)")
        self.assertEqual((evento.vinculo_id, evento.gz_multa_resolucao), (antigo, "parcelada"))
        novo.invalidate_recordset()
        self.assertEqual(novo.gz_multa_anterior_estado, "parcelada")
        self.assertTrue(novo.ativo)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_o2d")
class TestO2dQuarentenaAntesDeLigar(GzClinicaTestCase, _Base):

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        trava = patch(ENVIO, return_value={"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _saiu_da_familia(self, quarentena=60):
        # o plano do cenário nasce sem quarentena e já está em uso: o ajuste do sistema
        self.vinculo.plano_id.sudo().with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"quarentena_reinclusao_dias": quarentena})
        pessoa = self.env["res.partner"].create({
            "name": "Clara Saiu Rocha", "is_paciente": True, "vat": CPF_SAIU,
            "data_nascimento": "2012-06-01"})
        dep = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pessoa.id, "convenio_id": self.vinculo.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": self.vinculo.numero_identificacao})
        dep.write({"ativo": False})
        return pessoa

    def _enviar(self):
        convite, _l = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        adesao, _a = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        with patch(TERMO, return_value=None):
            adesao._gz_incluir([
                {"nome": "Clara Saiu Rocha", "data_nascimento": "2012-06-01",
                 "parentesco": "filho", "sexo": "F", "cpf": so_digitos(CPF_SAIU),
                 "telefone": False, "email": False, "foto": False}])
        return adesao, adesao.dependente_ids

    def test_quem_esta_na_quarentena_nao_e_ligado(self):
        self._saiu_da_familia()
        _adesao, linha = self._enviar()
        self.assertEqual(linha.situacao, "conferencia",
                         "não liga sozinho: a aprovação recusaria depois do termo assinado")
        self.assertFalse(linha.vinculo_id)
        _p, situacao, texto = linha._gz_cadastro_existente_situacao()
        self.assertEqual(situacao, "quarentena")
        self.assertIn("só pode voltar a partir de", texto)
        with self.assertRaisesRegex(UserError, "só pode voltar a partir de"):
            linha.action_gz_usar_cadastro_existente()

    def test_sem_quarentena_continua_ligando(self):
        """Guarda: plano sem quarentena — o ex-dependente com o mesmo nome e nascimento liga
        sozinho, como antes (2611b)."""
        pessoa = self._saiu_da_familia(quarentena=0)
        _adesao, linha = self._enviar()
        self.assertEqual(linha.situacao, "aguardando", linha.motivo)
        self.assertEqual(linha.partner_id, pessoa)
