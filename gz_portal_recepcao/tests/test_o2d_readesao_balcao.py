# -*- coding: utf-8 -*-
"""Onda 2 do ciclo do contrato, tarefa O2D (24/11/2026): o lado do balcão.

* **D5** — a multa "A conferir pelo gestor" do termo de cancelamento do balcão (V4, `saida.py`)
  ainda não é fatura nem evento: o núcleo não a via, e cancelar no balcão e readerir no dia
  seguinte a esquecia. Agora conta como multa em aberto (`_gz_multas_a_conferir`): a readesão
  conclui e ela vai à fila "a conferir" do gestor (dono, 24/11 19:09), até ele registrar.
* **C13** — a prévia do "Editar contrato" confere a quarentena de quem entra e já tem cadastro
  (pelo CPF): a revisão recusa ANTES de gerar o termo, com a mesma frase da aprovação.

Vermelhos contra o main 64d70ca: os dois testes. Rodar: --test-tags gz_o2d
"""
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica.tests.test_portal_agendar import _cpf

from .comum_r4 import _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_o2d", "gz_portal_recepcao")
class TestO2dMultaDoBalcao(TransactionCase):

    def test_multa_a_conferir_do_balcao_conta_na_readesao(self):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa Balcão (o2d)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Balcão (o2d)", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 120.0})
        pessoa = self.env["res.partner"].create({
            "name": "Titular Balcão o2d", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf(733700001),
            "phone": "48999770001"})
        antigo = Vinculo.create({"paciente_id": pessoa.id, "convenio_id": convenio.id,
                                 "numero_identificacao": "UC-O2D-BALCAO"})
        # o cancelamento do balcão com a multa que espera o gestor (V4): o convênio cancela e a
        # multa fica no termo, sem fatura (o plano daqui nem tem produto)
        antigo.gz_cancelar_contrato("Termo de cancelamento assinado (o2d)")
        self.assertFalse(antigo.ativo)
        termo = self.env["gz.contrato"].with_context(tracking_disable=True).create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_cancelamento").id,
            "company_id": self.env.company.id, "vinculo_id": antigo.id})
        self.env.cr.execute(
            "UPDATE gz_contrato SET gz_rc_saida = 'cancelamento', gz_rc_saida_multa = 120, "
            "gz_rc_saida_multa_estado = 'a_conferir' WHERE id = %s", (termo.id,))
        termo.invalidate_recordset()
        pendencias = Vinculo.gz_multas_em_aberto(pessoa, convenio)
        self.assertEqual(len(pendencias), 1)
        self.assertIn("a conferir pelo gestor", pendencias[0]["texto"])
        self.assertIn("R$ 120,00", pendencias[0]["texto"])
        # a readesão conclui (dono, 24/11 19:09) e a multa do termo vai à fila do gestor
        novo = Vinculo.create({"paciente_id": pessoa.id, "convenio_id": convenio.id,
                               "numero_identificacao": "UC-O2D-BALCAO"})
        self.assertTrue(novo.ativo)
        self.assertEqual(novo.gz_multa_anterior_estado, "a_conferir")
        self.assertIn("R$ 120,00", novo.gz_multa_anterior_texto)
        gestor = new_test_user(self.env, login="o2d_gestor_balcao",
                               groups="base.group_user,gz_clinica.group_gestor")
        Vinculo.with_user(gestor).gz_resolver_multa_em_aberto(
            pessoa, convenio, "quitada", "Pagou no caixa da unidade (o2d)")
        self.assertFalse(Vinculo.gz_multas_em_aberto(pessoa, convenio))
        novo.invalidate_recordset()
        self.assertEqual(novo.gz_multa_anterior_estado, "quitada")
        self.assertEqual(novo.evento_ids.filtered(lambda e: e.tipo == "adesao").mapped("motivo"),
                         ["Readesão"])


@tagged("post_install", "-at_install", "gz_o2d", "gz_portal_recepcao")
class TestO2dPreviaComQuarentena(_R4, HttpCase):

    def test_editar_recusa_na_previa_quem_esta_na_quarentena(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        vinculo.plano_id.sudo().with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"quarentena_reinclusao_dias": 60, "trocas_max": 5, "trocas_periodo_meses": 12,
             "dependentes_max": 10})
        cpf = _cpf(733700002)
        pessoa = self.env["res.partner"].create({
            "name": "Rui Saiu Pereira", "is_paciente": True, "vat": cpf,
            "data_nascimento": "1990-03-03", "gz_nome_mae": "Rosa Pereira Dias",
            "gz_nome_pai": "Não declarado"})
        dep = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pessoa.id, "convenio_id": vinculo.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": vinculo.paciente_id.id,
            "numero_identificacao": vinculo.numero_identificacao})
        dep.write({"ativo": False})
        self.assertTrue(dep.evento_ids.filtered(lambda e: e.tipo == "exclusao"))
        self.assertFalse(pessoa.active, "premissa: quem sai da família fica arquivado")
        self.assertEqual(self.env["gz.recepcao.editar"]._gz_novos_com_cadastro([{"cpf": cpf}]),
                         pessoa, "o cadastro arquivado também é achado pelo CPF")
        termos_antes = self.env["gz.contrato"].sudo().search_count([])
        _h, revisao, _c = self._editar(vinculo, confirmar=False, novos=[{
            "nome": "Rui Saiu Pereira", "data_nascimento": "1990-03-03",
            "parentesco": "irmao", "cpf": cpf, "nome_mae": "Rosa Pereira Dias",
            "nome_pai": "Não declarado"}])
        self.assertIn("só pode voltar a partir de", revisao.text, revisao.text[-1500:])
        self.assertEqual(self.env["gz.contrato"].sudo().search_count([]), termos_antes,
                         "nenhum termo nasce para a família assinar")
