# -*- coding: utf-8 -*-
"""R4b — as decisões depois do r4:

* **R4-B1 + regra do dono "só um titular por UC":** na área, a UC com titular ativo (ou outra
  família, ou pedido aberto) em QUALQUER convênio e unidade é recusada — na troca de UC, no Contrato de
  Dependentes e no Corrigir; também na criação do pedido de assinatura e na assinatura (o
  `gz_clinica`) — com "Esta UC já tem um titular ativo. Se a pessoa anterior se mudou (casa alugada,
  por exemplo)… Fale com o gestor.", sem revelar quem nem onde;
* **datas do termo ORIGINAL (decisão do dono):** nenhuma correção, aditivo, troca de UC ou exclusão
  muda o início da permanência, a data do aceite nem os prazos de uso. A correção (R3) passava o
  aceite ao termo corrigido com a DATA de agora; agora o documento passa, a data fica a do original.

Vermelhos contra `r4`: todos menos `test_exclusao_e_troca_de_uc_nao_mudam_datas` (guarda: a exclusão
já não mudava datas).

Onda 1 (P1, D11 do dono, 24/11/2026): "um titular por UC" passa a ser a regra do NÚCLEO — recusa no
MESMO convênio; a UC com titular em OUTRA cooperativa/unidade passa (só o alerta na ficha). Os
testes de "outra unidade" viraram: mesmo convênio recusa, outra cooperativa passa."""
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from .comum_r4 import UC_NOVA, _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4bRegrasDoDono(_R4, HttpCase):

    def test_uc_de_familia_do_mesmo_convenio_precisa_do_gestor(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        vizinho = self.env["res.partner"].create({"name": "Vizinho Mesmo Convênio",
                                                  "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": vizinho.id, "convenio_id": self.coop.id,
            "numero_identificacao": "0987.654.321"})
        _h, revisao, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1")
        self.assertIn("Esta UC já tem um titular ativo. Se a pessoa anterior se mudou", revisao.text)
        self.assertNotIn("Vizinho", revisao.text)
        self.assertIsNone(confirmacao)
        self.assertFalse(self._pedido_do_vinculo(vinculo).filtered("gz_rc_aditivo"))

    def test_uc_de_familia_de_outra_cooperativa_passa(self):
        """D11: em outra cooperativa (outra unidade), os mesmos dígitos podem ser outra conta."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        unidade_b = self.env["res.company"].create({"name": "Unidade B (r4b)",
                                                    "gz_rc_ligada": True})
        coop_b = self.env["res.partner"].create({"name": "Cooperativa B (r4b)", "is_company": True,
                                                 "is_convenio": True, "is_cooperativa": True,
                                                 "convenio_company_id": unidade_b.id})
        vizinho = self.env["res.partner"].create({"name": "Vizinho Unidade B", "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": vizinho.id, "convenio_id": coop_b.id,
            "numero_identificacao": "987.654.321"})
        _h, revisao, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1")
        self.assertNotIn("Esta UC já tem um titular ativo", revisao.text)
        for revela in ("Vizinho", "Unidade B", "Cooperativa B"):
            self.assertNotIn(revela, revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        self.assertTrue(self._pedido_do_vinculo(vinculo).filtered("gz_rc_aditivo"))

    def test_correcao_mantem_a_data_do_aceite_original(self):
        pedido = self._cadastro_assinado()
        vinculo = pedido.titular_vinculo_id
        self.assertEqual(vinculo.aceite_estado, "aceito")
        original = fields.Datetime.now() - timedelta(days=3)
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET aceite_em = %s WHERE id = %s",
                            (original, vinculo.id))
        vinculo.invalidate_recordset()
        documento = vinculo.aceite_documento
        _r, confirmacao = self._corrigir(pedido, numero="121")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertNotEqual(vinculo.aceite_documento, documento, "a prova passa ao termo novo")
        self.assertEqual(vinculo.aceite_em, original, "a data do aceite é a do termo original")

    def test_exclusao_e_troca_de_uc_nao_mudam_datas(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(vinculo)
        lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        davi = familia - lia
        antes = (vinculo.data_adesao, vinculo.data_inicio_contrato, vinculo.gz_permanencia_ate,
                 vinculo.aceite_em, davi.data_adesao)
        posicao = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(vinculo)[
            "dependentes"]].index(lia.id)
        _h, _r, confirmacao = self._editar(vinculo, foto=True, uc="11223344", conta_no_nome="1",
                                           ex={posicao: {"sai": "mudou"}})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        (vinculo | davi).invalidate_recordset()
        self.assertFalse(lia.ativo)
        self.assertEqual(vinculo.numero_identificacao, "11223344")
        self.assertEqual((vinculo.data_adesao, vinculo.data_inicio_contrato,
                          vinculo.gz_permanencia_ate, vinculo.aceite_em, davi.data_adesao), antes)

    def _titular_ativo_no_convenio(self, uc):
        """Casa alugada: o morador anterior continua titular da UC no MESMO convênio (D11)."""
        morador = self.env["res.partner"].create({"name": "Morador Anterior", "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": morador.id, "convenio_id": self.coop.id, "numero_identificacao": uc})

    def test_contrato_de_dependentes_com_uc_de_outro_titular_e_recusado(self):
        """Casa alugada: o morador anterior continua titular da UC (no mesmo convênio)."""
        self._titular_ativo_no_convenio("123.456.789")
        resposta = self._enviar()
        self.assertIn("Esta UC já tem um titular ativo", resposta.text)
        self.assertIn("casa alugada", resposta.text)
        self.assertNotIn("Morador Anterior", resposta.text)
        self.assertFalse(self._pedido(), "nenhum pedido nasce")

    def test_corrigir_para_uc_de_outro_titular_e_recusado(self):
        pedido = self._cadastro_assinado()
        self._titular_ativo_no_convenio("555666777")
        revisao, confirmacao = self._corrigir(pedido, uc="555666777", foto=True)
        self.assertIsNone(confirmacao)
        self.assertIn("Esta UC já tem um titular ativo", revisao.text)
        self.assertNotIn("Morador Anterior", revisao.text)

    def test_copia_por_email_e_selo_da_empresa_do_convenio(self):
        """Guarda (já valia na r4): assinado o termo, o associado recebe a cópia assinada pelo
        WhatsApp (`termo_copia`) e por E-MAIL (o `gz_sign`, com "Enviar cópia assinada ao concluir",
        ligada em produção), no e-mail do pedido; o termo e o pedido de assinatura são da EMPRESA DO
        CONVÊNIO (a que sela com o próprio e-CNPJ) — também no aditivo da área."""
        self.env["ir.config_parameter"].sudo().set_param("gz_sign.copia_conclusao", "True")
        pedido = self._contrato_aprovado()
        termo = pedido._gz_termos_todos().filtered(lambda c: c.estado == "assinado")[-1:]
        self.assertEqual(termo.company_id, self.unidade)
        self.assertEqual(termo.request_id.company_id, self.unidade)
        emails = self.env["mail.mail"].sudo().search([("email_to", "ilike", "carlos@example.com")])
        self.assertTrue(emails.filtered(lambda m: m.attachment_ids.filtered(
            lambda a: a.mimetype == "application/pdf")), "a cópia assinada por e-mail, com o PDF")
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "termo_copia"),
                        "e a cópia pelo WhatsApp")
        vinculo = pedido.titular_vinculo_id
        # O3T3A (D2): o número da casa muda sem termo; o nascimento ainda gera o aditivo
        _h, _r, confirmacao = self._editar(vinculo, nascimento="1985-04-13")
        self.assertEqual(confirmacao.status_code, 303)
        aditivo = self._pedido_do_vinculo(vinculo)._gz_termo_para_assinar()
        self.assertEqual(aditivo.company_id, self.unidade)
        self.assertEqual(aditivo.request_id.company_id, self.unidade)

    def test_editar_nao_manda_a_copia_para_o_email_digitado(self):
        """Obra 0811 (item 8, Q6 — invertido): o e-mail digitado no Editar NÃO vai ao signatário
        do aditivo (a cópia assinada e o código iriam a um e-mail não provado e, na assinatura, ele
        viraria o e-mail do cadastro). Trocar e-mail é o "Atualizar contato"."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        antigo = vinculo.paciente_id.email
        _h, _r, confirmacao = self._editar(vinculo, email="carlos.novo@example.com",
                                           nascimento="1985-04-13")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        aditivo = self._pedido_do_vinculo(vinculo)._gz_termo_para_assinar()
        signatario = aditivo.request_id.signatario_ids.filtered(lambda s: s.funcao != "copia")[:1]
        self.assertEqual(signatario.email, antigo,
                         "a cópia do aditivo assinado vai ao e-mail do CADASTRO")
