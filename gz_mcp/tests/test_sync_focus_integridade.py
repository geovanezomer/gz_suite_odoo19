# -*- coding: utf-8 -*-
"""Integridade da sincronização com a Focus.

Auditoria motivada por um sintoma concreto: tokens configurados nas
cinco empresas e notas chegando só em algumas, apesar de seis meses de
histórico habilitados no painel da Focus.
"""

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_sync_focus")
class TestSyncFocusIntegridade(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Recebida = cls.env["gz.nfe.recebida"]
        cls.company = cls.env.company

    # ── O CNPJ vai na listagem de NFS-e ──────────────────────────────

    def test_listagem_de_nfse_aceita_cnpj(self):
        """**A assimetria que motivou a auditoria.**

        `listar_nfes_recebidas` sempre exigiu o CNPJ; a de NFS-e nasceu
        sem, apostando que o token bastaria. Numa conta com vários
        CNPJs, a aposta errada traz nota da empresa errada.
        """
        import inspect
        from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client \
            import FocusNFeClient
        assinatura = inspect.signature(
            FocusNFeClient.listar_nfse_recebidas)
        self.assertIn("cnpj", assinatura.parameters,
                      "a listagem de NFS-e precisa aceitar cnpj")

    def test_sincronizacao_passa_o_cnpj(self):
        """Aceitar o parâmetro não basta — precisa ser USADO."""
        import inspect
        fonte = inspect.getsource(
            type(self.Recebida)._sincronizar_nfse)
        self.assertIn("cnpj=digitos(company.vat)", fonte,
                      "o CNPJ da empresa precisa ir na chamada")

    # ── Nota de outra empresa é descartada ───────────────────────────

    def test_nfse_de_outro_tomador_e_descartada(self):
        """Se a Focus ignorar o filtro, a rede de segurança pega.

        Sem isto, cada empresa gravaria as notas das outras quatro — e
        a descoberta seria na conferência do contador.
        """
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        resumo = {
            "chave_nfse": "9" * 44,
            "cnpj_tomador": "11222333000181",   # de outra empresa
            "valor_total": "100.00",
        }
        criadas, atualizadas = self.Recebida._gravar_nfse(
            resumo, self.company, cliente=None)
        self.assertEqual((criadas, atualizadas), (0, 0),
                         "nota de outro CNPJ não pode ser gravada")

    def test_resumo_sem_tomador_nao_e_descartado(self):
        """Falta de dado da ORIGEM não pode virar nota perdida.

        Alguns municípios omitem o tomador no resumo. Descartar aí seria
        trocar um risco por outro pior.
        """
        import inspect
        fonte = inspect.getsource(type(self.Recebida)._gravar_nfse)
        # A condição exige os DOIS preenchidos antes de descartar.
        self.assertIn("if cnpj_empresa and cnpj_tomador", fonte)

    # ── Cursor ───────────────────────────────────────────────────────

    def test_cursor_nunca_recua_sem_registro_lido(self):
        """Página sem versão acima do cursor interrompe, não avança.

        Avançar arriscaria pular o que não foi lido; não interromper
        repetiria a mesma página para sempre.
        """
        import inspect
        fonte = inspect.getsource(type(self.Recebida).sincronizar)
        self.assertIn("maior_lida <= cursor", fonte)
        self.assertIn("break", fonte)

    def test_cursor_e_separado_por_tipo(self):
        """NF-e e NFS-e numeram `versao` em séries independentes.

        Um cursor só faria um tipo esconder o outro.
        """
        campos = self.env["res.company"]._fields
        self.assertIn("gz_nfe_recebida_versao", campos)
        self.assertIn("gz_nfse_recebida_versao", campos)

    def test_diagnostico_de_cursor_existe(self):
        """Sem ele, cursor à frente é invisível."""
        self.assertTrue(
            hasattr(self.Recebida, "gz_diagnosticar_cursor"))
        r = self.Recebida.gz_diagnosticar_cursor(company=self.company)
        self.assertTrue(r)
