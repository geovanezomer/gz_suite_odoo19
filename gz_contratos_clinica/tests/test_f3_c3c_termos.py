# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3c — decisões 6 e 7 do dono (15/12/2026) na ponte dos termos. Cada teste
falha no `d3457f8`:

* decisão 6: o termo de exclusão assinado dias depois de gerado cobra a multa do DIA DO PEDIDO
  (a geração do termo, o valor que o termo imprime), não a do dia da assinatura;
* decisão 7: "Isentar a multa" do gestor na janela "Tirar do contrato" do backend — com motivo
  obrigatório; quem pode e o motivo são do motor; a isenção vai ao termo.
"""
from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.models.familia_frases import reais

from . import test_f3_c3_termos as c3


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c3c")
class TestF3C3cTermos(c3._BaseC3Termos):

    def _gerado_ha(self, termo, dias):
        """O termo gerado `dias` atrás (o pedido): o momento do pedido recua."""
        termo.sudo().write({"gz_motor_pedido_em": termo.gz_motor_pedido_em
                            - relativedelta(days=dias)})

    # ── decisão 6 ────────────────────────────────────────────────────────
    def test_dec6_assinado_dias_depois_cobra_a_multa_do_pedido(self):
        _fam, dep = self._familia_com_multa()
        termo = self._pedir("excluir", dep).sudo()
        self.assertTrue(termo.gz_motor_pedido_em, "o termo guarda o momento do pedido")
        self._gerado_ha(termo, 35)
        pedido = self.unidade._gz_hoje() - relativedelta(days=35)
        do_pedido = dep._gz_multa_propria_na_saida(pedido)["valor"]
        self.assertNotEqual(do_pedido, dep._gz_multa_propria_na_saida()["valor"],
                            "premissa: a multa do dia da assinatura é outra")
        self.assertEqual(termo._gz_dados()["multa"]["valor"], reais(do_pedido)[3:],
                         "o termo imprime a multa do dia do pedido")
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        multa = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "multa")])
        self.assertEqual(multa.valor, do_pedido, "o efeito cobra o valor do termo")

    # ── decisão 7 ────────────────────────────────────────────────────────
    def _janela(self, dep, usuario, **valores):
        return self.env["gz.clinica.vinculo.confirmar.wizard"].with_user(usuario).create(
            dict({"vinculo_id": dep.id, "acao": "saida"}, **valores))

    def test_dec7_o_gestor_isenta_a_multa_na_janela_do_backend(self):
        _fam, dep = self._familia_com_multa()
        janela = self._janela(dep, self.gestor, isentar_multa=True,
                              isentar_motivo="Mudou de cidade (3c)")
        self.assertTrue(janela.gz_pode_isentar_multa)
        self.assertFalse(janela.erro, janela.erro)
        self.assertIn("Sem multa: isenção do gestor", janela.texto)
        acao = janela.action_sim()
        termo = self.env["gz.contrato"].sudo().browse(acao["res_id"])
        self.assertIn("Mudou de cidade (3c)", termo.gz_motor_isencao or "",
                      "a isenção (com o motivo) vai ao termo")
        self._assinar(termo)
        self.assertFalse(dep.ativo)
        self.assertFalse(self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "multa")]),
                         "isento: a saída não cobra a multa")

    def test_dec7_sem_motivo_o_motor_recusa(self):
        _fam, dep = self._familia_com_multa()
        janela = self._janela(dep, self.gestor, isentar_multa=True, isentar_motivo="  ")
        self.assertTrue(janela.erro, "o motivo da isenção é obrigatório")
        with self.assertRaises(UserError):
            janela.action_sim()
        self.assertTrue(dep.ativo)

    def test_dec7_a_recepcao_nao_isenta(self):
        _fam, dep = self._familia_com_multa()
        janela = self._janela(dep, self.recepcao)
        self.assertFalse(janela.gz_pode_isentar_multa, "a opção não aparece para a recepção")
        janela.write({"isentar_multa": True, "isentar_motivo": "Forjado (3c)"})
        self.assertTrue(janela.erro, "o motor recusa: só o gestor isenta")
        with self.assertRaises(UserError):
            janela.action_sim()
        self.assertTrue(dep.ativo)
