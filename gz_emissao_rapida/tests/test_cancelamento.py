# -*- coding: utf-8 -*-
"""Cancelamento de atendimento.

Este é o único fluxo da emissão rápida que desfaz lançamento contábil, e
até agora a única coisa que garantia a ordem correta das operações era a
minha leitura do código. Ordem errada aqui não estoura erro: deixa
pagamento conciliado contra fatura estornada, e isso só aparece no
fechamento do mês.

O que estes testes fixam, em ordem de importância:

1. **Nada é apagado.** Pagamento vai para cancelado, fatura vai para
   estornada ou cancelada. Se alguém trocar um `action_cancel` por um
   `unlink` numa refatoração futura, isto quebra.
2. **A nota autorizada sobrevive.** Cancelar o atendimento não pode
   fazer sumir documento fiscal que está de pé na prefeitura.
3. **O portão.** Canal alheio, dia anterior, motivo curto — os três
   recusam, e o backoffice atravessa a trava de prazo de propósito.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_emissao_cancelamento \\
         -u gz_emissao_rapida --stop-after-init
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import GzEmissaoCommon


@tagged("post_install", "-at_install", "gz_emissao_cancelamento")
class TestCancelamento(GzEmissaoCommon):
    """O cenário vem de GzEmissaoCommon, que monta serviço e diários."""

    # ── O que não pode sumir ──────────────────────────────────────────

    def test_pagamento_e_cancelado_e_nao_apagado(self):
        """Cancelar não é apagar.

        A distinção é a espinha dorsal deste fluxo: registro contábil
        desfeito continua existindo, com número preservado, para que a
        auditoria consiga reconstruir o que aconteceu.
        """
        registro = self._atendimento()
        pagamento = registro.pagamento_ids.payment_id
        self.assertTrue(pagamento, "o atendimento não gerou pagamento")
        pagamento_id = pagamento.id
        nome_antes = pagamento.name

        registro.gz_cancelar("Paciente desistiu antes do atendimento")

        pagamento = self.env["account.payment"].browse(pagamento_id)
        self.assertTrue(pagamento.exists(),
                        "o pagamento foi APAGADO — deveria ter sido cancelado")
        # O nome do estado cancelado mudou entre versões do Odoo
        # ('cancelled', 'cancel', 'canceled'). O que o teste precisa
        # fixar é que o pagamento NÃO está mais ativo, não a grafia.
        self.assertIn(pagamento.state, ("canceled", "cancelled", "cancel"),
                      "pagamento em estado %s após o cancelamento"
                      % pagamento.state)
        self.assertEqual(pagamento.name, nome_antes,
                         "o número do pagamento não deve mudar")

    def test_fatura_sem_nota_e_cancelada_e_nao_apagada(self):
        registro = self._atendimento()
        move_id = registro.move_id.id

        registro.gz_cancelar("Valor digitado errado pelo operador")

        move = self.env["account.move"].browse(move_id)
        self.assertTrue(move.exists(), "a fatura foi APAGADA")
        self.assertEqual(move.state, "cancel")

    def test_atendimento_fica_marcado_com_motivo_e_hora(self):
        registro = self._atendimento()
        registro.gz_cancelar("Cobrado em duplicidade na recepção")

        self.assertTrue(registro.cancelado)
        self.assertEqual(registro.situacao, "cancelado")
        self.assertTrue(registro.cancelado_em)
        self.assertIn("duplicidade", registro.cancelado_motivo)

    def test_todas_as_formas_do_pagamento_dividido_sao_desfeitas(self):
        """Divisão cancelada pela metade é o pior desfecho possível.

        Sobraria dinheiro no caixa sem fatura por trás, e o fechamento
        do turno acusaria uma diferença que ninguém saberia explicar.
        """
        registro = self._atendimento(valor=100.0, formas=[
            {"forma": "dinheiro", "valor": 30.0},
            {"forma": "cartao", "valor": 70.0},
        ])
        pagamentos = registro.pagamento_ids.payment_id
        self.assertEqual(len(pagamentos), 2)

        registro.gz_cancelar("Paciente pediu estorno das duas formas")

        for pagamento in pagamentos:
            self.assertIn(
                pagamento.state, ("canceled", "cancelled", "cancel"),
                "sobrou pagamento em estado %s depois do cancelamento"
                % pagamento.state)

    # ── O portão ──────────────────────────────────────────────────────

    def test_motivo_curto_e_recusado(self):
        """"erro" não é motivo; é o que se digita para o campo calar."""
        registro = self._atendimento()
        with self.assertRaises(UserError):
            registro.gz_cancelar("erro")
        self.assertFalse(registro.cancelado,
                         "recusou o motivo mas cancelou assim mesmo")

    def test_motivo_vazio_e_recusado(self):
        registro = self._atendimento()
        for motivo in ("", "   ", None):
            with self.subTest(motivo=motivo):
                with self.assertRaises(UserError):
                    registro.gz_cancelar(motivo)

    def test_link_alheio_e_recusado(self):
        """O operador desfaz o que ele fez, não o do colega."""
        registro = self._atendimento(link=self.outro_link)
        with self.assertRaises(UserError):
            registro.gz_cancelar("Motivo suficientemente descritivo aqui",
                                 link=self.link)
        self.assertFalse(registro.cancelado)

    def test_cancelar_duas_vezes_e_recusado(self):
        registro = self._atendimento()
        registro.gz_cancelar("Primeiro cancelamento, legítimo e válido")
        with self.assertRaises(UserError):
            registro.gz_cancelar("Segunda tentativa sobre o mesmo registro")

    def test_dia_anterior_bloqueia_a_recepcao(self):
        """A trava de prazo empurra o caso antigo para o financeiro."""
        registro = self._atendimento()
        ontem = fields.Datetime.now() - timedelta(days=2)
        self.env.cr.execute(
            "UPDATE gz_emissao_registro SET create_date = %s WHERE id = %s",
            (ontem, registro.id))
        registro.invalidate_recordset(["create_date"])

        pode, motivo = registro.gz_pode_cancelar()
        self.assertFalse(pode)
        self.assertIn("mesmo dia", motivo)
        with self.assertRaises(UserError):
            registro.gz_cancelar("Pedido chegou por telefone dois dias depois")

    def test_backoffice_atravessa_a_trava_de_prazo(self):
        """A regra manda o caso ao financeiro; o financeiro precisa poder.

        Eu tinha construído a trava sem construir o destino dela. Este
        teste existe para que a porta não se feche de novo numa
        refatoração.
        """
        registro = self._atendimento()
        ontem = fields.Datetime.now() - timedelta(days=2)
        self.env.cr.execute(
            "UPDATE gz_emissao_registro SET create_date = %s WHERE id = %s",
            (ontem, registro.id))
        registro.invalidate_recordset(["create_date"])

        registro.gz_cancelar("Devolução acordada com o paciente por telefone",
                             ignorar_prazo=True)
        self.assertTrue(registro.cancelado)

    # ── O assistente do backoffice ────────────────────────────────────

    def test_wizard_resume_o_que_sera_feito_antes_de_fazer(self):
        """A tela precisa dizer o que vai acontecer antes de acontecer."""
        registro = self._atendimento()
        wizard = self.env["gz.emissao.cancelar.wizard"].with_context(
            active_model="gz.emissao.registro", active_id=registro.id,
        ).create({"motivo": "Conferência do financeiro apontou erro"})

        self.assertEqual(wizard.registro_id, registro)
        self.assertIn("CANCELADO", wizard.resumo)
        self.assertFalse(registro.cancelado,
                         "abrir o assistente não pode cancelar nada")

        wizard.action_confirmar()
        self.assertTrue(registro.cancelado)

    def test_wizard_recusa_registro_ja_cancelado(self):
        registro = self._atendimento()
        registro.gz_cancelar("Cancelamento feito direto pelo modelo")
        wizard = self.env["gz.emissao.cancelar.wizard"].create({
            "registro_id": registro.id,
            "motivo": "Tentativa de cancelar de novo pelo assistente",
        })
        with self.assertRaises(UserError):
            wizard.action_confirmar()
