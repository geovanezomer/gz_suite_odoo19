# -*- coding: utf-8 -*-
"""Obra 0512 (família e contrato), frente BALCÃO parte 1 — B2 e B3 (a B1, "Mudar de titular" de
volta à recepção, está no arquivo da tela, `test_o4a_porta`).

* B2 — os Concluídos dizem que a saída foi DESFEITA quando o gestor usou "Desfazer a saída" depois
  da exclusão assinada (o evento `exclusao_anulada`, com `evento_anulado_id` = a saída): "Exclusão
  assinada pelo titular — saída desfeita em dd/mm" e, se só parte das pessoas do termo voltou,
  quantas; a "situação" do Meu dia acompanha. Vermelho no 0811z10: a linha continuava "Exclusão
  assinada pelo titular — <hora>" / "Assinado";
* B3 — o relatório de CANCELAMENTO à cooperativa lista os nomes de quem caiu junto, o titular
  primeiro, com a contagem no começo; e a "Idade máxima do plano" saiu. Vermelho no 0811z10: "3
  pessoas" sem nomes e o `MOTIVO_IDADE` no módulo.

Rodar: --test-tags gz_0512_balcao
"""
import importlib
from datetime import timedelta

from odoo.tests import HttpCase, tagged

from .comum import AREA
from .comum_r4 import _R4
from .test_0811_relatorios import CenarioRelatorios


# ═══════════════════════════════════════════════════════════════════════════
# B2 · Concluídos: a saída desfeita aparece como desfeita
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_balcao", "gz_portal_recepcao")
class TestB2SaidaDesfeitaNosConcluidos(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.pedido_original = self._contrato_aprovado()
        self.vinculo = self.pedido_original.titular_vinculo_id
        familia = self._familia(self.vinculo)
        self.lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.lia and self.davi)

    def _excluir_os_dois(self):
        """O "Editar contrato" com Lia e Davi saindo num termo só, assinado pelo titular."""
        vids = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(self.vinculo)[
            "dependentes"]]
        ex = {vids.index(self.lia.id): {"sai": "pedido_titular"},
              vids.index(self.davi.id): {"sai": "pedido_titular"}}
        _html, _revisao, confirmacao = self._editar(self.vinculo, ex=ex)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(self.vinculo)
        termo = pedido._gz_termo_para_assinar()
        self.assertEqual(termo.dependente_vinculo_ids, self.lia | self.davi)
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        (self.lia | self.davi).invalidate_recordset()
        self.assertFalse(self.lia.ativo or self.davi.ativo, "saíram na assinatura")
        self.assertEqual(pedido.estado, "concluida")
        self._como(self.recep)
        return pedido

    def _linha(self, pedido):
        return self.env["gz.recepcao.consulta"].sudo()._gz_linha_resolvidos(pedido, None, None)

    def _desfazer(self, vinculo):
        vinculo.with_user(self.gestor).with_company(self.unidade).gz_desfazer_saida(
            "Saída por engano (teste 0512)")
        vinculo.invalidate_recordset()
        self.assertTrue(vinculo.ativo)
        anulacao = self.env["gz.clinica.vinculo.evento"].sudo().search(
            [("vinculo_id", "=", vinculo.id), ("tipo", "=", "exclusao_anulada")])
        self.assertEqual(len(anulacao), 1)
        return anulacao

    def test_desfeita_em_parte_e_depois_toda(self):
        pedido = self._excluir_os_dois()
        linha = self._linha(pedido)
        self.assertTrue(linha["res"].startswith("Exclusão assinada pelo titular — "), linha["res"])
        self.assertNotIn("desfeita", linha["res"])
        self.assertEqual(linha["situacao"], "Assinado")
        # o gestor desfaz a saída da Lia: 1 das 2 pessoas do termo
        anulacao = self._desfazer(self.lia)
        dia = pedido._gz_hora_local(anulacao.data, "%d/%m")
        linha = self._linha(pedido)
        self.assertEqual(linha["res"], "Exclusão assinada pelo titular — saída desfeita em %s "
                                       "(1 de 2 pessoas)" % dia)
        self.assertEqual((linha["situacao"], linha["tom"]), ("Saída desfeita em parte", "neutro"))
        # a lista dos Concluídos, na tela
        html = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn("saída desfeita em %s (1 de 2 pessoas)" % dia, html)
        # e a do Davi: o termo inteiro desfeito
        anulacao = self._desfazer(self.davi)
        dia = pedido._gz_hora_local(anulacao.data, "%d/%m")
        linha = self._linha(pedido)
        self.assertEqual(linha["res"], "Exclusão assinada pelo titular — saída desfeita em %s" % dia)
        self.assertEqual(linha["situacao"], "Saída desfeita")
        self.assertIn("Saída desfeita", self.url_open(AREA + "?aba=resolvidos").text)

    def test_saida_de_outro_caminho_nao_conta_como_desfeita_deste_termo(self):
        """A ligação é pela saída que o TERMO gravou (a primeira do vínculo depois que o termo
        nasceu): uma saída ANTERIOR desfeita do mesmo vínculo não muda a linha."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        # uma saída antiga da Lia, desfeita, ANTES do termo (o histórico de outra vez)
        antiga = Evento.create({
            "vinculo_id": self.lia.id, "paciente_id": self.lia.paciente_id.id,
            "titular_id": self.vinculo.paciente_id.id, "convenio_id": self.lia.convenio_id.id,
            "tipo": "exclusao", "data": self.lia.create_date - timedelta(days=3)})
        Evento.create({
            "vinculo_id": self.lia.id, "paciente_id": self.lia.paciente_id.id,
            "titular_id": self.vinculo.paciente_id.id, "convenio_id": self.lia.convenio_id.id,
            "tipo": "exclusao_anulada", "evento_anulado_id": antiga.id,
            "data": self.lia.create_date - timedelta(days=2)})
        pedido = self._excluir_os_dois()
        linha = self._linha(pedido)
        self.assertNotIn("desfeita", linha["res"])
        self.assertEqual(linha["situacao"], "Assinado")


# ═══════════════════════════════════════════════════════════════════════════
# B3 · Relatório de cancelamento: os nomes de quem caiu junto; a idade máxima saiu
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_balcao", "gz_portal_recepcao")
class TestB3CancelamentoComNomes(CenarioRelatorios, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    def _linhas(self, tipo):
        hoje = self.u1._gz_hoje()
        return self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.u1, self.coop1, hoje - timedelta(days=6), hoje, tipo=tipo, com_qr=False)

    def test_pessoas_no_contrato_com_os_nomes_titular_primeiro(self):
        esperado = ("3 pessoas: Jair Cancela Cechinel, Lia Cancela Cechinel, "
                    "Davi Cancela Cechinel")
        linha = [r for r in self._linhas("cancelamento") if r["titular"] == "Jair Cancela Cechinel"]
        self.assertEqual(len(linha), 1)
        self.assertEqual(linha[0]["c5"], esperado)
        # na tela e no PDF (o mesmo que vai no pacote)
        self.assertIn(esperado, self._pagina("cancelamento"))
        baixou = self._baixar("cancelamento", formato="pdf")
        self.assertEqual(baixou.status_code, 200)
        if baixou.headers.get("Content-Type", "").startswith("text/html"):
            self.assertIn(esperado, baixou.text)
        # a exclusão continua sem a cascata
        self.assertNotIn("Lia Cancela Cechinel", self._pagina("exclusao"))

    def test_so_o_titular(self):
        titular, vinculo, _f = self._familia_rel("Sara Sozinha Melo", "443456789", "3011000011", [])
        self._evento_rel(vinculo, titular, "cancelamento")
        linha = [r for r in self._linhas("cancelamento") if r["titular"] == "Sara Sozinha Melo"]
        self.assertEqual(linha[0]["c5"], "1 pessoa: Sara Sozinha Melo")

    def test_idade_maxima_saiu_do_relatorio(self):
        modulo = importlib.import_module(
            "odoo.addons.gz_portal_recepcao.models.relatorio_saida")
        self.assertFalse(hasattr(modulo, "MOTIVO_IDADE"), "a idade máxima saiu do sistema (Q48)")
