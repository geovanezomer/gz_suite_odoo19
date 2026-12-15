# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3, C2 — os achados da revisão independente (`REVISAO_F3.md`) e as decisões
Q-A/Q-B/Q-C do dono (15/12), no núcleo. Cada teste falha no `0a16b03`:

* BUG-2: a saída por engano de dependente com multa própria não se desfazia (a multa era "o último
  fato") e a multa seguia travando a inclusão;
* BUG-3: a multa própria tinha três respostas — a prévia do motor (sem as exceções), a prévia da
  alteração (0 fixo) e o efeito; agora uma regra só, `_gz_multa_propria_na_saida`;
* BUG-6: a multa de dependente do titular anterior escapava da trava S2g depois da transferência;
* Q-A: a S9 só vale com o ciclo inteiro (sair com multa → desfazer → incluir);
* Q-B: "mudar de titular" para família com multa de dependente em aberto trava, dizendo de quem;
* Q-C: o `excluir` do motor tem a isenção do gestor, com motivo.
"""
from dateutil.relativedelta import relativedelta

from odoo.tests import new_test_user, tagged

from .comum import docs_da_transferencia
from .test_f3_sabatina import _BaseSabatina
from ..models.familia_ator import Ator


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c2")
class TestF3C2MultaPropria(_BaseSabatina):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gestor_c2 = new_test_user(
            cls.env, login="f3_c2_gestor", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")
        cls.recepcao_c2 = new_test_user(
            cls.env, login="f3_c2_recepcao", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")

    def _previa(self, acao, vinculo, dados=None, usuario=None):
        usuario = usuario or self.recepcao_c2
        return self.env["gz.clinica.familia"].with_user(usuario).previa(
            acao, vinculo, Ator.interno(usuario), dados or {})

    # ── BUG-2 + Q-A: o ciclo inteiro com a cláusula (S9) ──────────────────
    def test_bug2_qa_sair_com_multa_desfazer_e_incluir(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        dep.write({"ativo": False})
        multa = self._multas(dep)
        self.assertTrue(multa and multa.valor, "premissa: a multa própria foi lançada")
        self.assertEqual(fam.vinculo.gz_previa_entrada(entram=1)["codigo"], "cobranca_em_aberto",
                         "premissa: a multa em aberto trava a inclusão (S2g)")
        dep.with_user(self.gestor_c2).gz_desfazer_saida("Saída por engano (C2)")
        self.assertTrue(dep.ativo, "a saída por engano se desfaz (Q50)")
        self.assertEqual(multa.fatura_id.state, "cancel", "a fatura em rascunho da multa sai")
        self.assertNotEqual(fam.vinculo.gz_previa_entrada(entram=1)["codigo"],
                            "cobranca_em_aberto", "a multa da saída desfeita não trava mais")

    # ── BUG-3: uma regra só para a multa própria na saída ─────────────────
    def test_bug3_previa_do_motor_previa_da_alteracao_e_efeito_dao_o_mesmo(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        motor = self._previa("excluir", dep)["multa"]["valor"]
        alteracao = fam.vinculo._gz_previa_alteracao(
            {"excluir": {str(dep.id): "pedido_titular"}})
        self.assertTrue(motor, "premissa: há multa própria")
        self.assertEqual(alteracao["multa"], motor, "a prévia do Editar mostra a mesma multa")
        dep.write({"ativo": False})
        self.assertEqual(self._multas(dep).valor, motor, "o efeito cobra o que a prévia mostrou")

    def test_bug3_excecoes_valem_na_previa(self):
        """O falecimento informado não cobra no efeito — e a prévia do motor dizia que cobrava."""
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        from ..models.gz_marcas import MARCA
        from ..models.paciente_eventos import MARCA_FALECIMENTO
        dep.paciente_id.sudo().with_context(**{MARCA_FALECIMENTO: MARCA}).write(
            {"gz_falecimento_informado": self._hoje()})
        multa = self._previa("excluir", dep)["multa"]
        self.assertEqual(multa["valor"], 0.0)
        self.assertEqual(multa["porque"], "falecimento")

    def test_bug3_troca_no_mesmo_pedido_nao_cobra_na_previa_da_alteracao(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        previa = fam.vinculo._gz_previa_alteracao({
            "excluir": {str(dep.id): "pedido_titular"},
            "incluir": [{"nome": "Entra na troca C2", "data_nascimento": "2015-01-01",
                         "parentesco": "filho"}]})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["multa"], 0.0, "S2d: a troca no mesmo termo não cobra")

    # ── Q-B: mudar de titular para família com multa trava, dizendo de quem ──
    def test_qb_mudar_de_titular_para_familia_com_multa_diz_de_quem(self):
        self._com_clausula()
        destino = self._familia(meses=2, n=1)
        saiu = destino.vinculos_dependentes
        saiu.write({"ativo": False})
        origem = self._familia(meses=8, n=1)
        previa = self._previa("mudar_titular", origem.vinculos_dependentes,
                              {"novo_id": destino.vinculo.id})
        self.assertFalse(previa["pode"])
        self.assertIn("multa de saída de %s" % saiu.paciente_id.name, previa["recusa"]["texto"])

    # ── Q-C: a isenção do gestor no excluir, com motivo ──────────────────
    def test_qc_isentar_so_o_gestor_e_com_motivo(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        recusa = self._previa("excluir", dep, {"isentar": "Mudou de cidade"})["recusa"]
        self.assertEqual(recusa["codigo"], "so_gestor", "a recepção não isenta")
        recusa = self._previa("excluir", dep, {"isentar": "  "}, self.gestor_c2)["recusa"]
        self.assertEqual(recusa["codigo"], "isencao_sem_motivo")
        previa = self._previa("excluir", dep, {"isentar": "Mudou de cidade"}, self.gestor_c2)
        self.assertTrue(previa["pode"], previa["recusa"])
        self.assertEqual(previa["multa"]["valor"], 0.0)
        self.assertTrue(previa["multa"]["isenta"])
        self.assertEqual(previa["multa"]["porque"], "isenção do gestor")

    # ── BUG-6: a trava S2g segue a linhagem da família ───────────────────
    def test_bug6_multa_de_dependente_trava_depois_da_transferencia(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=2)
        saiu, fica = fam.vinculos_dependentes[0], fam.vinculos_dependentes[1]
        fica.paciente_id.sudo().write({"data_nascimento": self._hoje() - relativedelta(years=30)})
        saiu.write({"ativo": False})
        self.assertTrue(self._multas(saiu))
        fam.vinculo.gz_transferir_titularidade(
            fica, "sai", motivo="Separação (C2)", **docs_da_transferencia("separacao"))
        novo = self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", fica.paciente_id.id), ("ativo", "=", True),
             ("tipo_titularidade", "=", "titular")])
        self.assertTrue(novo, "premissa: a transferência fez o novo titular")
        self.assertEqual(novo.gz_previa_entrada(entram=1)["codigo"], "cobranca_em_aberto")
