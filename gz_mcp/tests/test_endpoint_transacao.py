# -*- coding: utf-8 -*-
"""O endpoint MCP reverte de verdade quando diz que reverteu.

**A lacuna que este arquivo fecha.** O portfólio tinha seis testes
afirmando sobre a mensagem "Nada foi gravado" — `test_contabil.py:122` e
`:210`, `test_extrato_lancar.py:167` e `:266`, `test_lote.py:383`,
`test_rotinas.py:334`. Todos conferem o TEXTO da exceção.

Nenhum passava pelo `/mcp_gateway`, e é ali que estava o defeito: o
handler capturava o `UserError` e devolvia o erro JSON-RPC sem `rollback`
nem `savepoint`. O `retrying()` do Odoo commita toda resposta que chega ao
dispatcher sem exceção — o status do corpo não desfaz transação nenhuma.

Resultado: `titulo_baixar` criava e POSTAVA o `account.payment`, falhava
ao conciliar, levantava "a operação foi desfeita. Nada foi gravado.", e o
pagamento ficava no banco. O assistente repetia ao operador o oposto do
que acontecera.

Testar a exceção onde ela é levantada não pega isso. Só pega quem exercita
o CAMINHO INTEIRO — request, handler, commit — e depois olha o banco de
fora da transação. É o que este arquivo faz.
"""
import json

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_endpoint_transacao")
class TestEndpointTransacao(HttpCase):
    """Chama `/mcp_gateway` de verdade e confere o banco depois."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        cls.usuario = cls.env["res.users"].create({
            "name": "Operador MCP (teste)",
            "login": "gz_mcp_transacao_teste",
            # `group_ids`, não `groups_id`: o campo foi renomeado no
            # Odoo 19, e supor o nome antigo já quebrou o assistente em
            # produção nesta base.
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id,
                cls.env.ref("account.group_account_invoice").id,
            ])],
        })

        # Chave de API real: é assim que `_authenticate` resolve o
        # usuário (`res.users.apikeys._check_credentials`, scope 'rpc').
        # Com expiração: a base pode exigir (duração máxima de chave
        # configurada), e aí "None" é recusado (26/09/2026).
        from datetime import timedelta
        from odoo import fields as _f
        cls.chave = cls.env["res.users.apikeys"].with_user(
            cls.usuario)._generate("rpc", "teste de transação",
                                   _f.Datetime.now() + timedelta(days=1))

        cls.parceiro = cls.env["res.partner"].create({
            "name": "Fornecedor Transação (teste)",
        })

        # DIÁRIO SEM CONTA PADRÃO é o gatilho da falha.
        #
        # `_gz_lancar_encargos` recusa quando o diário não tem
        # `default_account_id`, e essa recusa vira o UserError com "Nada
        # foi gravado" — depois de o pagamento já ter sido criado e
        # postado. É exatamente a sequência que interessa.
        cls.diario = cls.env["account.journal"].create({
            "name": "Banco sem conta (teste)",
            "code": "TSTTR",
            "type": "bank",
            "company_id": cls.company.id,
        })
        cls.diario.default_account_id = False

    # ------------------------------------------------------------------
    def _fatura_postada(self, valor=500.0):
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.parceiro.id,
            "invoice_date": "2026-08-01",
            "company_id": self.company.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Serviço",
                "quantity": 1,
                "price_unit": valor,
            })],
        })
        # `l10n_latam_document_number` quando o módulo estiver instalado:
        # sem ele o Odoo recusa postar fatura de COMPRA, e o teste
        # falharia por um motivo que não é o dele.
        if "l10n_latam_document_number" in fatura._fields:
            fatura.l10n_latam_document_number = "000000001"
        fatura.action_post()
        return fatura

    def _chamar(self, ferramenta, argumentos):
        """POST em /mcp_gateway, como um cliente MCP faria."""
        corpo = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": ferramenta, "arguments": argumentos},
        }
        resposta = self.url_open(
            "/mcp_gateway",
            data=json.dumps(corpo),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer %s" % self.chave,
            },
        )
        return resposta

    # ══════════════════════════════════════════════════════════════════
    def test_falha_na_baixa_nao_deixa_pagamento_no_banco(self):
        """O caso que motivou o arquivo.

        A ferramenta cria o pagamento, falha nos encargos e afirma que
        nada foi gravado. Se a afirmação for verdadeira, não há
        `account.payment` para esta fatura depois da resposta.

        A conferência é feita com `invalidate_all` para não ler do cache
        da transação do teste: o ponto é o que ficou NO BANCO.
        """
        fatura = self._fatura_postada(valor=500.0)
        # Odoo 19: a requisição do HttpCase usa a MESMA transação do
        # teste — o commit (padrão antigo) é proibido e desnecessário, e o
        # savepoint do endpoint continua observável daqui (26/09/2026).

        resposta = self._chamar("titulo_baixar", {
            "move_id": fatura.id,
            "journal_id": self.diario.id,
            "juros": 25.0,
        })
        self.assertEqual(resposta.status_code, 200,
                         "JSON-RPC responde 200 mesmo em erro de aplicação.")
        conteudo = resposta.json()
        self.assertIn("error", conteudo,
                      "A ferramenta deveria ter recusado a operação.")

        self.env.invalidate_all()
        pagamentos = self.env["account.payment"].search([
            ("partner_id", "=", self.parceiro.id),
        ])
        self.assertFalse(
            pagamentos,
            "A ferramenta afirmou que nada foi gravado, mas o "
            "account.payment ficou no banco. O endpoint precisa de "
            "savepoint em volta da execução — a mensagem sozinha não "
            "desfaz transação.")

        lancamentos = self.env["account.move"].search([
            ("journal_id", "=", self.diario.id),
        ])
        self.assertFalse(
            lancamentos,
            "Nenhum lançamento deveria ter sobrado no diário.")

    def test_operacao_valida_continua_gravando(self):
        """O savepoint não pode virar rollback do que deu certo.

        A metade que falta em toda correção de transação: garantir que a
        proteção não desfaz também o caminho feliz.
        """
        # Sem exigência de aprovação NESTE teste: ele prova o savepoint no
        # caminho feliz, e a base exige aprovação para baixar título
        # (efeito definitivo) — isso tem teste próprio (26/09/2026).
        self.env["ai.tool"].sudo().search(
            [("name", "=", "titulo_baixar")]).requires_user_consent = False
        fatura = self._fatura_postada(valor=300.0)
        diario_ok = self.env["account.journal"].search([
            ("type", "=", "bank"),
            ("company_id", "=", self.company.id),
            ("default_account_id", "!=", False),
        ], limit=1)
        if not diario_ok:
            self.skipTest("Base sem diário de banco com conta padrão.")

        resposta = self._chamar("titulo_baixar", {
            "move_id": fatura.id,
            "journal_id": diario_ok.id,
        })
        conteudo = resposta.json()
        self.assertNotIn(
            "error", conteudo,
            "A baixa sem encargos deveria ter passado: %s" % conteudo)

        self.env.invalidate_all()
        fatura.invalidate_recordset(["payment_state", "amount_residual"])
        self.assertEqual(
            fatura.payment_state, "paid",
            "O savepoint não pode reverter a operação bem-sucedida.")

    def test_consentimento_sobrevive_a_recusa(self):
        """O pedido de consentimento precisa persistir apesar do erro.

        É a razão de o savepoint envolver SÓ a execução da ferramenta, e
        não o handler inteiro: `_check_or_request_consent` cria o
        `ai.consent` e levanta em seguida. Se o registro fosse revertido,
        o operador veria "peça aprovação" e o aprovador não teria nada
        para aprovar — um beco sem saída silencioso.
        """
        ferramenta = self.env["ai.tool"].search([
            ("name", "=", "titulo_baixar"), ("active", "=", True),
        ], limit=1)
        if not ferramenta:
            self.skipTest("Ferramenta titulo_baixar não registrada.")
        ferramenta.requires_user_consent = True

        fatura = self._fatura_postada(valor=100.0)

        resposta = self._chamar("titulo_baixar", {
            "move_id": fatura.id,
            "journal_id": self.diario.id,
        })
        self.assertIn("error", resposta.json())

        self.env.invalidate_all()
        consentimento = self.env["ai.consent"].search([
            ("tool_id", "=", ferramenta.id),
            ("user_id", "=", self.usuario.id),
        ], limit=1)
        self.assertTrue(
            consentimento,
            "O pedido de consentimento sumiu junto com o rollback. O "
            "savepoint precisa envolver apenas a execução da ferramenta.")

    # ------------------------------------------------------------------
    def _limpar(self, fatura):
        """Desfaz o que o commit tornou permanente.

        `HttpCase` com commit explícito não é revertido pelo runner, e
        deixar fatura postada no banco de teste polui as rodadas
        seguintes — inclusive esta suíte, que conta pagamentos por
        parceiro.
        """
        self.env["account.payment"].search([
            ("partner_id", "=", self.parceiro.id)]).unlink()
        self.env["account.move"].search([
            ("journal_id", "=", self.diario.id)]).unlink()
        fatura.button_draft()
        fatura.unlink()

    def _restaurar_consentimento(self, ferramenta, valor):
        ferramenta.requires_user_consent = valor
        self.env["ai.consent"].search([
            ("user_id", "=", self.usuario.id)]).unlink()
