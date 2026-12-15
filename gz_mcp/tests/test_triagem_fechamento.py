# -*- coding: utf-8 -*-
"""Triagem na lista e nota não lançada no fechamento.

Duas ideias trazidas da Qive, o sistema que a Convsul usava antes:

* o fechamento confere o que CHEGOU contra o que foi LANÇADO — nossa
  verificação só olhava o que já estava na contabilidade;
* a lista sugere por onde começar, em vez de 177 linhas idênticas.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_triagem_lista")
class TestTriagemNaLista(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]

    def _nota(self, **kw):
        vals = {
            "chave": "3526" + "7" * 40,
            "company_id": self.env.company.id,
            "emitente_cnpj": "11222333000181",  # fictício: o anterior era da Triangulo
            "emitente_nome": "Fornecedor Triagem",
            "valor_total": 265.0,
            "tipo_documento": "nfse",
            # AUDITORIA 07/09/2026: era `estado_lancamento`, que é
            # compute/store derivado de `move_id` e `gz_ignorada` — o
            # valor no create é sobrescrito pelo compute, sem erro.
            # Aqui o resultado calhava de ser "pendente" (sem move_id
            # e sem gz_ignorada), então o teste passava por sorte, não
            # por estar certo. Removido: o padrão já é o que se quer.
        }
        vals.update(kw)
        return self.Nota.create(vals)

    def test_nota_lancada_diz_lancada(self):
        nota = self._nota()
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Forn Triagem"}).id,
        })
        nota.move_id = fatura.id
        self.assertEqual(nota.gz_triagem, "Lançada")

    def test_nota_ignorada_nao_pede_acao(self):
        # `estado_lancamento` é calculado de `gz_ignorada` (a lição já
        # anotada no _nota): marcar a causa, não o efeito (26/09/2026).
        nota = self._nota(gz_ignorada=True)
        self.assertEqual(nota.gz_triagem, "Ignorada")
        self.assertTrue(nota.gz_triagem_e_rotina)

    def test_pendente_recebe_sugestao(self):
        """O campo precisa dizer ALGO — vazio não ajuda ninguém."""
        nota = self._nota()
        self.assertTrue(nota.gz_triagem,
                        "nota pendente sem sugestão é linha muda")

    def test_triagem_nao_derruba_a_lista(self):
        """**Triagem é apoio.**

        Se a avaliação falhar (histórico estranho, módulo em upgrade),
        a lista continua usável — o campo vem vazio, não estoura.
        """
        nota = self._nota()
        nota.invalidate_recordset(["gz_triagem"])
        try:
            nota.gz_triagem
        except Exception as erro:  # pragma: no cover
            self.fail("a triagem não pode derrubar a lista: %s" % erro)



@tagged("post_install", "-at_install", "gz_fechamento_notas")
class TestFechamentoNotasNaoLancadas(TransactionCase):

    def test_verificacao_existe_e_e_bloqueante(self):
        """**O buraco que isto fecha.**

        As verificações olhavam o que ESTÁ na contabilidade. Nenhuma
        olhava o que DEVERIA estar: a nota que chegou e ficou na caixa
        de entrada. O mês fechava, o crédito se perdia, e o resultado
        mostrava lucro que não existe.
        """
        if "gz.fechamento.mes" not in self.env:
            self.skipTest("gz_fechamento ausente")
        fech = self.env["gz.fechamento.mes"].create({
            "company_id": self.env.company.id,
            "ano": 2026, "mes": "8",
        })
        codigos = [v["codigo"] for v in fech._gz_verificacoes()]
        self.assertIn("notas_nao_lancadas", codigos)
        alvo = [v for v in fech._gz_verificacoes()
                if v["codigo"] == "notas_nao_lancadas"][0]
        self.assertTrue(
            alvo["bloqueante"],
            "rascunho pode ser deliberado; nota de fornecedor não "
            "lançada, não")

    def test_detalhe_mostra_o_valor_em_jogo(self):
        """"12 notas" não move ninguém; "R$ 43 mil" move."""
        if "gz.fechamento.mes" not in self.env:
            self.skipTest("gz_fechamento ausente")
        fech = self.env["gz.fechamento.mes"].create({
            "company_id": self.env.company.id,
            "ano": 2026, "mes": "8",
        })
        alvo = [v for v in fech._gz_verificacoes()
                if v["codigo"] == "notas_nao_lancadas"][0]
        self.assertIn("R$", alvo["detalhe"])
