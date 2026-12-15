# -*- coding: utf-8 -*-
"""Alertas de documento vencido.

**O buraco que isto fecha.** O `gz_addons` já calculava o status de
validade, mantinha o contador e listava o que faltava. Tudo numa tela
que alguém precisa abrir e lembrar de olhar.

Documento vencido descoberto na fiscalização é o mesmo que documento
não controlado.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_alerta_documento")
class TestAlertaDocumentos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Alerta = cls.env["gz.alerta"]
        cls.Anexo = cls.env["ir.attachment"]
        cls.company = cls.env.company

    def _tipo(self, obrigatorio=True, validade_dias=365):
        return self.env["gz.tipo.documento"].create({
            "name": "ASO Teste",
            "codigo": "ASO_TESTE_%s" % fields.Datetime.now().microsecond,
            "obrigatorio": obrigatorio,
            "validade_dias": validade_dias,
            "aplica_a_funcionario": True,
        })

    def _anexo(self, modelo, res_id, emissao, tipo=None):
        return self.Anexo.create({
            "name": "documento.pdf",
            "raw": b"conteudo",
            "res_model": modelo,
            "res_id": res_id,
            "gz_tipo_documento_id": (tipo or self._tipo()).id,
            "gz_data_emissao": emissao,
        })

    # ── Os eventos existem ───────────────────────────────────────────

    def test_os_tres_eventos_estao_cadastrados(self):
        Evento = self.env["gz.alerta.evento"]
        for codigo in ("documento_funcionario_vencido",
                       "documento_funcionario_vencendo",
                       "documento_contato_vencido"):
            self.assertTrue(
                Evento.search([("codigo", "=", codigo)], limit=1),
                "evento %s não cadastrado — a fonte emitiria para o "
                "vazio e o alerta seria ignorado em silêncio" % codigo)

    def test_funcionario_vencido_e_critico(self):
        """**A severidade é a decisão que importa.**

        Crítico ignora janela de horário e dia útil. ASO vencido de CLT
        em atividade é autuação na hora da fiscalização — não espera
        segunda-feira.
        """
        evento = self.env["gz.alerta.evento"].search(
            [("codigo", "=", "documento_funcionario_vencido")], limit=1)
        self.assertEqual(evento.severidade, "critico")

    def test_contato_vencido_e_atencao(self):
        """Pendência de cadastro importa e não é urgente."""
        evento = self.env["gz.alerta.evento"].search(
            [("codigo", "=", "documento_contato_vencido")], limit=1)
        self.assertEqual(evento.severidade, "atencao")

    # ── A fonte ──────────────────────────────────────────────────────

    def test_fonte_roda_sem_erro(self):
        """O teste que pega o `Invalid field` antes da produção."""
        alertas = self.Alerta._gz_fontes_documentos(self.company)
        self.assertIsInstance(alertas, list)

    def test_ex_funcionario_nao_gera_alerta(self):
        """Documento vencido de quem SAIU é histórico, não pendência.

        Cobrá-lo ensinaria a ignorar o alerta — e aí o do funcionário
        ativo passa junto.
        """
        if "hr.employee" not in self.env:
            self.skipTest("hr ausente")
        pessoa = self.env["hr.employee"].create({"name": "Ex Funcionário"})
        tipo = self._tipo(validade_dias=1)
        self._anexo("hr.employee", pessoa.id,
                    fields.Date.subtract(fields.Date.today(), days=400),
                    tipo)
        pessoa.active = False
        alertas = self.Alerta._gz_fontes_documentos(self.company)
        codigos = [a["codigo"] for a in alertas]
        self.assertNotIn("documento_funcionario_vencido", codigos)

    def test_documento_nao_obrigatorio_nao_alerta(self):
        """Só o obrigatório cobra.

        Documento opcional vencido é informação, não pendência — e
        misturar os dois faria o alerta perder o sentido.
        """
        if "hr.employee" not in self.env:
            self.skipTest("hr ausente")
        pessoa = self.env["hr.employee"].create({"name": "Com Opcional"})
        tipo = self._tipo(obrigatorio=False, validade_dias=1)
        self._anexo("hr.employee", pessoa.id,
                    fields.Date.subtract(fields.Date.today(), days=400),
                    tipo)
        alertas = self.Alerta._gz_fontes_documentos(self.company)
        for alerta in alertas:
            if alerta["codigo"] == "documento_funcionario_vencido":
                self.assertNotIn("Com Opcional", alerta["mensagem"])

    def test_assinatura_muda_com_a_contagem(self):
        """O alerta repete quando a situação PIORA, não quando o cron roda.

        Assinatura fixa faria o segundo funcionário vencido ser
        silenciado pela janela do primeiro.
        """
        alertas = self.Alerta._gz_fontes_documentos(self.company)
        for alerta in alertas:
            if "assinatura" in alerta:
                self.assertIn("|", alerta["assinatura"],
                              "a assinatura precisa carregar a contagem")

    def test_sem_gz_addons_a_fonte_nao_quebra(self):
        """Módulo ausente não pode derrubar a varredura inteira."""
        if "gz_status_validade" in self.Anexo._fields:
            self.skipTest("gz_addons instalado; caso não aplicável")
        self.assertEqual(
            self.Alerta._gz_fontes_documentos(self.company), [])
