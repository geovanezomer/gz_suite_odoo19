# -*- coding: utf-8 -*-
"""Obra ARQ, F3 — o primeiro CANAL migrado para o motor de família: as janelas "o que vai acontecer"
do backend ("Tirar do contrato", "Cancelar por falecimento", "Mudar de titular").

Vermelho no código antigo: a janela não tinha a versão (`gz_versao`) — o "Sim" executava sobre a
família como estivesse, mesmo que ela tivesse mudado com a janela aberta.
"""
from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from . import fabrica
from .test_f3_motor import _BaseMotor


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_motor", "gz_f3_canal")
class TestF3CanalBackend(_BaseMotor):
    """O primeiro canal migrado: as janelas "o que vai acontecer" do backend chamam o motor —
    mesma prévia, mesma recusa, mesmo resultado que a chamada direta (o balcão, o site e o MCP
    chamarão a mesma)."""

    def _janela_mudar(self, novo):
        return self.env["gz.clinica.vinculo.mudar.titular.wizard"].with_user(
            self.recepcao).create({"vinculo_id": self.dep.id, "novo_id": novo.id})

    def test_janela_mostra_a_previa_do_motor(self):
        """ENG-3 (revisão da F3, C2): o motor diz o que a prévia antiga não dizia — a mensalidade
        da família que RECEBE a pessoa (§1.5 item 6). Com a janela de volta à prévia antiga
        (`gz_mudar_titular_previa`), a frase some: o teste pega."""
        b = self._familia_b()
        janela = self._janela_mudar(b.vinculo)
        familia, ator = self._como(self.recepcao)
        previa = familia.previa("mudar_titular", self.dep, ator, {"novo_id": b.vinculo.id})
        self.assertEqual(janela.previa_texto, previa["texto"])
        self.assertEqual(janela.gz_versao, previa["versao"])
        self.assertIn("Mensalidade da família de %s" % b.titular.name, janela.previa_texto)

    def test_janela_recusa_quando_a_familia_mudou_depois_de_aberta(self):
        """Antes, o "Sim" executava sobre a família como estivesse; agora a versão que a janela
        mostrou é conferida (`contrato_mudou`) e nada é gravado."""
        b = self._familia_b()
        janela = self._janela_mudar(b.vinculo)
        self.assertTrue(janela.gz_versao, "a janela mostrou a prévia (a versão que a pessoa viu)")
        fabrica.dependente(self.env, self.fam.vinculo, nome="Entrou com a janela aberta F3")
        with self.assertRaisesRegex(UserError, "O contrato mudou"):
            janela.action_sim()
        self.assertTrue(self.dep.ativo)

    def test_janela_e_motor_dao_o_mesmo_resultado(self):
        b = self._familia_b()
        self._janela_mudar(b.vinculo).action_sim()
        novo = self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", self.dep.paciente_id.id), ("ativo", "=", True)])
        self.assertEqual(novo.titular_id, b.titular)
        self.assertEqual(set(novo.evento_ids.mapped("canal")), {"backend"})

    def test_tirar_do_contrato_pela_janela_usa_o_motor(self):
        """ENG-2 (revisão da F3, C2): um caso em que o motor acrescenta o que a prévia antiga não
        tinha — a multa PRÓPRIA do dependente (S2, com a cláusula S9). Com a janela de volta à
        prévia antiga, a frase da multa some: o teste pega."""
        self.patch(type(self.env["gz.clinica.paciente.convenio"]),
                   "_gz_tem_clausula_multa_dependente", lambda self: True)
        # BUG-7 (C3): a multa sem o produto da taxa é recusada na prévia — o plano tem o produto
        produto = self.env["product.product"].create({"name": "Taxas F3 ENG-2", "type": "service"})
        plano = fabrica.plano(self.env, self.convenio, "Plano F3 ENG-2", permanencia_meses=6,
                              multa_modelo="proporcional", multa_percentual=100.0,
                              produto_taxa_id=produto.id)
        fam = fabrica.familia(self.env, n_dependentes=1, convenio=self.convenio, plano=plano,
                              nome="F3 ENG-2", data_adesao=self.unidade._gz_hoje()
                              - relativedelta(months=2))
        dep = fam.vinculos_dependentes
        janela = self.env["gz.clinica.vinculo.confirmar.wizard"].with_user(self.recepcao).create(
            {"vinculo_id": dep.id, "acao": "saida"})
        familia, ator = self._como(self.recepcao)
        previa = familia.previa("excluir", dep, ator, {})
        self.assertTrue(previa["multa"]["valor"], "premissa: há multa própria")
        self.assertEqual(janela.texto, "\n".join("• %s" % f for f in previa["frases"]))
        self.assertIn("Multa por saída antecipada", janela.texto)
        self.assertEqual(janela.gz_versao, previa["versao"])
