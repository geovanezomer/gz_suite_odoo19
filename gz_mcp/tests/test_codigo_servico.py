# -*- coding: utf-8 -*-
"""Código de tributação do ISS → conta contábil.

**A descoberta.** Uma leitura das 87 notas reais da Grão Pará mostrou
que o `codigo_servico` — que já estava gravado e não era usado —
classifica melhor que a descrição em texto livre. Nove códigos cobriam
tudo:

    040101  24 notas  serviços médicos
    010701  16 notas  suporte de TI
    070901   9 notas  limpeza e resíduos
    171901   8 notas  contabilidade
    110201   8 notas  vigilância
    010901   8 notas  streaming

A memória por fornecedor exige três notas do MESMO emitente. O código
acerta na primeira, porque classifica o que foi prestado.
"""
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_mcp.models.gz_codigo_servico import (
    GZ_PADRAO)


@tagged("post_install", "-at_install", "gz_codigo_servico")
class TestCodigoServico(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Mapa = cls.env["gz.codigo.servico.conta"]
        cls.conta = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)

    def test_casa_por_prefixo(self):
        """'0401' precisa cobrir 040101, 040102 e o que mais vier.

        Cadastrar cada subitem seria trabalho sem fim: a tabela nacional
        tem centenas.
        """
        if not self.conta:
            self.skipTest("sem conta de despesa")
        self.Mapa.create({
            "codigo": "0401", "descricao": "Medicina",
            "account_id": self.conta.id, "company_id": False})
        achada = self.Mapa.gz_conta_do_codigo("040101")
        self.assertEqual(achada, self.conta)

    def test_o_mais_especifico_vence(self):
        """Mapeamento de 040101 vence o de 0401."""
        contas = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=2)
        if len(contas) < 2:
            self.skipTest("precisa de duas contas")
        self.Mapa.create({
            "codigo": "0402", "descricao": "Genérico",
            "account_id": contas[0].id, "company_id": False})
        self.Mapa.create({
            "codigo": "040201", "descricao": "Específico",
            "account_id": contas[1].id, "company_id": False})
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo("040201"), contas[1])

    def test_codigo_desconhecido_devolve_vazio(self):
        """Sem mapeamento, o operador escolhe — não se inventa conta."""
        achada = self.Mapa.gz_conta_do_codigo("999999")
        self.assertFalse(achada)

    def test_codigo_vazio_nao_quebra(self):
        self.assertFalse(self.Mapa.gz_conta_do_codigo(""))
        self.assertFalse(self.Mapa.gz_conta_do_codigo(None))

    def test_mapeamento_da_empresa_vence_o_global(self):
        """A mesma clínica pode separar o que outra unidade agrupa."""
        contas = self.env["account.account"].search(
            [("account_type", "=", "expense")], limit=2)
        if len(contas) < 2:
            self.skipTest("precisa de duas contas")
        self.Mapa.create({
            "codigo": "1102", "descricao": "Vigilância global",
            "account_id": contas[0].id, "company_id": False})
        self.Mapa.create({
            "codigo": "1102", "descricao": "Vigilância desta empresa",
            "account_id": contas[1].id,
            "company_id": self.env.company.id})
        self.assertEqual(
            self.Mapa.gz_conta_do_codigo("110201"), contas[1])

    def test_semeadura_e_idempotente(self):
        """Rodar de novo não duplica — o data usa noupdate mas o
        operador pode chamar de novo pela tela."""
        self.Mapa.gz_semear_padrao()
        antes = self.Mapa.search_count([])
        self.Mapa.gz_semear_padrao()
        self.assertEqual(self.Mapa.search_count([]), antes)

    def test_padrao_nao_tem_codigo_duplicado(self):
        """Duplicata no mapa faz a constraint recusar a semeadura.

        Aconteceu ao montar: '0710' entrou em limpeza E em conservação
        predial. A `unique(codigo, company_id)` pegaria em produção —
        aqui pega antes.
        """
        codigos = [c for c, _d, _conta in GZ_PADRAO]
        duplicados = sorted({c for c in codigos if codigos.count(c) > 1})
        self.assertFalse(duplicados,
                         "códigos repetidos no padrão: %s" % duplicados)

    def test_padrao_cobre_os_codigos_reais(self):
        """Os códigos que aparecem nas notas precisam ter mapeamento.

        Esta lista saiu da leitura de 892 notas reais das cinco
        empresas. Se um deles ficar sem prefixo correspondente, a
        classificação automática não acontece justamente onde há volume.
        """
        # (código real observado, quantas vezes)
        REAIS = ["040101", "040301", "040303", "040802", "041601",
                 "010700", "010701", "010900", "010901", "070201",
                 "070202", "070901", "071002", "110201", "140101",
                 "140501", "140601", "170202", "170601", "171401",
                 "171901", "240101", "240102", "370101"]
        prefixos = {c for c, _d, _a in GZ_PADRAO}
        sem_mapa = []
        for codigo in REAIS:
            if not any(codigo.startswith(p) for p in prefixos):
                sem_mapa.append(codigo)
        self.assertFalse(
            sem_mapa,
            "códigos vistos em nota real e sem mapeamento: %s" % sem_mapa)

    def test_semeadura_pula_conta_inexistente(self):
        """Base com outro plano nasce sem o mapeamento, não quebra."""
        try:
            self.Mapa.gz_semear_padrao()
        except Exception as erro:  # pragma: no cover
            self.fail("a semeadura não pode quebrar: %s" % erro)


@tagged("post_install", "-at_install", "gz_retorno_focus")
class TestRetornoLegivel(TransactionCase):
    """O 'Retorno da Focus' era JSON cru numa caixa de texto."""

    def _nota(self, dados_json):
        return self.env["gz.nfe.recebida"].create({
            "chave": "4226" + "5" * 40,
            "company_id": self.env.company.id,
            "emitente_nome": "Teste Retorno",
            "valor_total": 55.75,
            "tipo_documento": "nfse",
            "dados_json": dados_json,
        })

    def test_json_vira_tabela(self):
        nota = self._nota(
            '{"nome_emitente": "MKM Servicos Digitais Ltda",'
            ' "valor_total": "55.75"}')
        self.assertIn("Emitente", nota.dados_html)
        self.assertIn("MKM", nota.dados_html)
        self.assertIn("<table", nota.dados_html)

    def test_campos_vazios_nao_viram_linha(self):
        """Linha com '—' ocupa espaço e não informa nada."""
        nota = self._nota(
            '{"nome_emitente": "Teste", "cpf_destinatario": ""}')
        self.assertNotIn("cpf", nota.dados_html.lower())

    def test_json_invalido_mostra_o_texto_cru(self):
        """Diagnóstico feio é melhor que diagnóstico ausente."""
        nota = self._nota("isto não é json")
        self.assertIn("isto não é json", nota.dados_html)

    def test_sem_dados_nao_quebra(self):
        nota = self._nota(False)
        self.assertFalse(nota.dados_html)
