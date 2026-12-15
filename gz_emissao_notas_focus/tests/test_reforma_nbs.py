# -*- coding: utf-8 -*-
"""Reforma na NFS-e (auditoria de 28/09/2026): CST, NBS, indicador da
operação e consumidor final."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestReformaNbs(TransactionCase):

    def setUp(self):
        super().setUp()
        self.perfil = self.env.ref("gz_emissao_notas_focus.perfil_servicos_clinicos_pf")
        self.saude = self.env.ref("gz_emissao_notas_focus.class_trib_200029")

    def test_cst_vem_da_classificacao(self):
        self.saude.sudo().cst = "000"          # como estava gravado
        self.assertEqual(self.saude._gz_cst(), "200")
        integral = self.env.ref("gz_emissao_notas_focus.class_trib_000001")
        self.assertEqual(integral._gz_cst(), "000")

    def test_perfil_clinico_pf(self):
        self.assertEqual(self.perfil.service_code, "040301")
        self.assertEqual(self.perfil.gz_codigo_nbs, "123012100")
        self.assertEqual(self.perfil.gz_indicador_operacao, "030101")
        self.assertEqual(self.perfil.gz_classificacao_tributaria_id, self.saude)
        self.assertFalse(self.perfil.iss_retained_default, "sem retenção")

    def _nota(self, documento, empresa=False):
        parceiro = self.env["res.partner"].create({
            "name": "Tomador Teste", "is_company": empresa})
        parceiro.sudo().write({"vat": documento}) if documento else None
        return self.env["account.move"].new({
            "move_type": "out_invoice", "partner_id": parceiro.id,
            "l10n_br_fiscal_profile_id": self.perfil.id})

    def test_nbs_sempre_indicador_e_consumidor_com_o_bloco(self):
        nota = self._nota(False)
        sem_bloco = nota._gz_bloco_reforma(False)
        self.assertEqual(sem_bloco, {"codigo_nbs": "123012100"},
                         "o Simples já informa o NBS em 2026, sem o bloco")
        com_bloco = nota._gz_bloco_reforma(True)
        self.assertEqual(com_bloco["codigo_indicador_operacao"], "030101")
        self.assertEqual(com_bloco["consumidor_final"], 1, "paciente pessoa física")

    def test_consumidor_final_zero_para_empresa(self):
        nota = self._nota(False, empresa=True)
        self.assertEqual(nota._gz_bloco_reforma(True)["consumidor_final"], 0)

    def test_finalidade_e_destinatario_com_o_bloco(self):
        """FAT/2026/00003 da GPR, recusada em 02/10/2026: "indFinal: This
        element is not expected. Expected is ( finNFSe )". Com o bloco de
        IBS/CBS, a finalidade (0 = regular) e o indicador do destinatário
        (0 = o próprio tomador) vão sempre; sem o bloco, não vão."""
        nota = self._nota(False, empresa=True)
        com_bloco = nota._gz_bloco_reforma(True)
        self.assertEqual(com_bloco["finalidade_emissao"], 0)
        self.assertEqual(com_bloco["indicador_destinatario"], 0)
        sem_bloco = nota._gz_bloco_reforma(False)
        self.assertNotIn("finalidade_emissao", sem_bloco)
        self.assertNotIn("indicador_destinatario", sem_bloco)

    def test_tipo_operacao_tpoper(self):
        """GPR, 02/10/2026: "tpOper deve ser informado ... serviços da LC 116
        listados: 25.05; 15.09; 17.12; 10.05". O perfil guarda o tipo, e a
        regra reconhece os itens que o exigem."""
        Move = self.env["account.move"]
        for codigo in ("171201", "250501", "150901", "100501"):
            self.assertTrue(Move._gz_exige_tipo_operacao(codigo), codigo)
        for codigo in ("040301", "042201", "", False):
            self.assertFalse(Move._gz_exige_tipo_operacao(codigo), codigo)
        self.perfil.gz_tipo_operacao = "1"
        nota = self._nota(False, empresa=True)
        self.assertEqual(nota._gz_bloco_reforma(True)["tipo_operacao_governamental"], 1)
        self.assertNotIn("tipo_operacao_governamental", nota._gz_bloco_reforma(False))
