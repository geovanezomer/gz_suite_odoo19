# -*- coding: utf-8 -*-
"""Arquivo mensal — o pacote que o contador recebe.

A rotina existia à mão: uma pasta por mês e empresa, com notas,
livro-caixa, extrato, conciliação e atas. Montá-la exigia baixar item
por item, e ninguém sabia se estava completa até alguém reclamar.

**O índice é a peça central**, e é o que um Drive manual nunca dá: um
ZIP com 44 notas quando havia 47 é indistinguível de um completo — até
a fiscalização.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_arquivo_mensal")
class TestArquivoMensal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Arquivo = cls.env["gz.arquivo.mensal"]
        cls.company = cls.env.company

    def _arquivo(self, ano=2026, mes="8"):
        return self.Arquivo.create({
            "company_id": self.company.id, "ano": ano, "mes": mes})

    # ── Identidade e período ─────────────────────────────────────────

    def test_competencia_unica_por_empresa(self):
        """Dois arquivos do mesmo mês seriam dois pacotes divergentes."""
        from psycopg2 import IntegrityError
        from odoo.tools import mute_logger
        self._arquivo(2026, "3")
        with self.assertRaises(IntegrityError), \
                mute_logger("odoo.sql_db"):
            self._arquivo(2026, "3")

    def test_periodo_cobre_o_mes_inteiro(self):
        """Fevereiro tem 28 ou 29 dias — `monthrange` resolve."""
        arquivo = self._arquivo(2026, "2")
        inicio, fim = arquivo._gz_periodo()
        self.assertEqual(inicio.day, 1)
        self.assertEqual(fim.month, 2)
        self.assertEqual(fim.day, 28)

    def test_periodo_de_ano_bissexto(self):
        arquivo = self._arquivo(2028, "2")
        _inicio, fim = arquivo._gz_periodo()
        self.assertEqual(fim.day, 29)

    # ── Ligação com o fechamento ─────────────────────────────────────

    def test_encontra_o_fechamento_da_competencia(self):
        """A chave é (empresa, ano, mês) dos dois lados.

        Computado para não exigir que alguém ligue os dois à mão.
        """
        fechamento = self.env["gz.fechamento.mes"].create({
            "company_id": self.company.id, "ano": 2026, "mes": "5"})
        arquivo = self._arquivo(2026, "5")
        self.assertEqual(arquivo.fechamento_id, fechamento)

    def test_sem_fechamento_nao_quebra(self):
        """Competência sem fechamento ainda pode ser empacotada."""
        arquivo = self._arquivo(2026, "11")
        self.assertFalse(arquivo.fechamento_id)
        inicio, fim = arquivo._gz_periodo()
        linhas = arquivo._gz_cabecalho_indice(inicio, fim)
        texto = "\n".join(linhas)
        self.assertIn("não há registro de fechamento", texto.lower())

    def test_o_fechamento_encontra_o_arquivo(self):
        """Ligação nos DOIS sentidos."""
        arquivo = self._arquivo(2026, "6")
        fechamento = self.env["gz.fechamento.mes"].create({
            "company_id": self.company.id, "ano": 2026, "mes": "6"})
        self.assertEqual(fechamento.arquivo_mensal_id, arquivo)

    def test_botao_cria_o_arquivo_se_nao_existir(self):
        """O fechamento já sabe de qual mês está falando.

        Exigir que o operador preencha empresa e competência de novo
        desfaria o sentido da ligação.
        """
        fechamento = self.env["gz.fechamento.mes"].create({
            "company_id": self.company.id, "ano": 2026, "mes": "7"})
        self.assertFalse(fechamento.arquivo_mensal_id)
        acao = fechamento.action_gz_arquivo_mensal()
        self.assertTrue(acao.get("res_id"))
        criado = self.Arquivo.browse(acao["res_id"])
        self.assertEqual(criado.ano, 2026)
        self.assertEqual(criado.mes, "7")

    # ── Montagem ─────────────────────────────────────────────────────

    def test_monta_e_anexa_o_pacote(self):
        arquivo = self._arquivo(2026, "1")
        arquivo.action_montar()
        self.assertTrue(arquivo.zip_id)
        self.assertTrue(arquivo.montado_em)
        self.assertEqual(arquivo.montado_por, self.env.user)
        self.assertTrue(arquivo.indice)

    def test_remontar_substitui_o_anterior(self):
        """Decisão do operador: substitui, não acumula.

        Guardar versões acumularia pacotes de 50 MB por mês sem que
        ninguém compare os dois. O que muda fica no chatter.
        """
        arquivo = self._arquivo(2026, "4")
        arquivo.action_montar()
        primeiro = arquivo.zip_id.id
        arquivo.action_montar()
        self.assertNotEqual(arquivo.zip_id.id, primeiro)
        self.assertFalse(
            self.env["ir.attachment"].browse(primeiro).exists(),
            "o pacote anterior deveria ter sido removido")

    def test_indice_traz_a_contagem_de_notas(self):
        """**O que um Drive manual nunca dá.**"""
        arquivo = self._arquivo(2026, "9")
        arquivo.action_montar()
        self.assertIn("NOTAS DE ENTRADA", arquivo.indice)
        self.assertIn("esperadas:", arquivo.indice)

    def test_indice_avisa_sobre_pendencia_bloqueante(self):
        """Não bloqueia — avisa. Decisão do operador.

        Às vezes o pacote é necessário antes de resolver tudo. Mas o
        aviso vai para DENTRO do ZIP, onde quem recebe lê.
        """
        arquivo = self._arquivo(2026, "10")
        inicio, fim = arquivo._gz_periodo()
        linhas = arquivo._gz_cabecalho_indice(inicio, fim)
        self.assertIn("FECHAMENTO", "\n".join(linhas))

    def test_relatorio_que_falha_nao_derruba_o_pacote(self):
        """Um relatório com problema não pode custar as notas."""
        arquivo = self._arquivo(2026, "12")
        try:
            arquivo.action_montar()
        except Exception as erro:  # pragma: no cover
            self.fail("a montagem não pode falhar por um relatório: %s"
                      % erro)
        self.assertTrue(arquivo.zip_id)

    # ── Formatação ───────────────────────────────────────────────────

    def test_moeda_em_formato_brasileiro(self):
        """`%,.2f` não existe em Python — é sintaxe de outra linguagem.

        A primeira versão usava, e o `pyflakes` pegou antes do deploy.
        """
        self.assertEqual(self.Arquivo._gz_moeda_txt(16417.58), "16.417,58")
        self.assertEqual(self.Arquivo._gz_moeda_txt(0), "0,00")
        self.assertEqual(self.Arquivo._gz_moeda_txt(-340.5), "-340,50")
