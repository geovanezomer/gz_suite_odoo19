# -*- coding: utf-8 -*-
"""O link do documento clínico, exercitado pela rota de verdade.

**Por que este arquivo é o último a existir, e devia ter sido o
primeiro.** A rota `/clinica/documento/<tipo>/<id>/<token>` entrega
receita e atestado — dado de saúde, art. 11 da LGPD — a quem tiver o
link, e nunca teve teste de integração nenhum. Foi exatamente onde o
defeito viveu sem ser visto: o token era
`sha256("gz_clinica_wa:{tipo}:{id}:{create_date}")[:32]`, um hash de
dados inteiramente previsíveis — tipo na URL, id sequencial,
`create_date` com resolução de segundo. Com 72 h de validade, 259.200
candidatos, sem rate limit e com comparação `!=`.

A correção (HMAC com `database.secret`) foi aplicada e conferida por
leitura. Leitura não é execução: até aqui, ninguém tinha provado que um
token forjado leva 403, nem que o download deixa rastro.

`HttpCase` e não `TransactionCase` porque o ponto é a ROTA — a
composição do token, a comparação, o status HTTP e o registro, no
caminho completo da requisição.
"""
import hashlib

# Odoo 19: o servidor web do HttpCase usa a MESMA transação do teste — o
# commit (padrão antigo, anterior ao Odoo 16) é proibido e desnecessário, e
# a limpeza manual também: tudo é desfeito ao fim do teste (26/09/2026).
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_documento_publico")
class TestDocumentoPublico(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # `is_paciente` porque o campo tem domínio — sem ele o registro
        # é criado, mas a tela não o encontraria, e o teste passaria a
        # afirmar sobre um cenário que a operação não produz.
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Documento (teste)",
            "is_paciente": True,
        })
        # CRIA em vez de `search([], limit=1)`: a busca devolveria
        # qualquer empregado, inclusive um que não serve — e numa base
        # limpa devolveria vazio, produzindo NotNullViolation num campo
        # que é `required=True` (conferido no modelo).
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Profissional Documento (teste)",
        })

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.prescricao = self.env["gz.clinica.prescricao"].create(
            self._vals_prescricao())

    def _vals_prescricao(self):
        """Só os campos que o modelo exige.

        Conferidos no modelo antes de escrever: campo obrigatório
        faltando produz `NotNullViolation` do PostgreSQL apontando o
        `create` do `super()`, três camadas abaixo — o sintoma mais
        confuso desta suíte.
        """
        return {
            "paciente_id": self.paciente.id,
            "profissional_id": self.profissional.id,
        }

    def _url(self, token, tipo="prescricao", doc_id=None):
        return "/clinica/documento/%s/%s/%s" % (
            tipo, doc_id or self.prescricao.id, token)

    def _token_valido(self):
        from odoo.addons.gz_clinica_whatsapp.controllers.documento_publico \
            import DocumentoPublicoController
        return DocumentoPublicoController._generate_token(
            "prescricao", self.prescricao.id, self.prescricao.create_date,
            env=self.env)

    # ══════════════════════════════════════════════════════════════════
    def test_token_do_algoritmo_antigo_e_recusado(self):
        """A regressão exata. Falha contra o código antigo.

        Reproduz o token que a versão anterior gerava — sha256 de dados
        adivinháveis, sem segredo — e confere que ele NÃO abre mais a
        porta. Se este teste passar contra o código antigo, é porque a
        correção não foi aplicada.
        """
        base = "gz_clinica_wa:prescricao:%s:%s" % (
            self.prescricao.id, self.prescricao.create_date)
        antigo = hashlib.sha256(base.encode()).hexdigest()[:32]

        resposta = self.url_open(self._url(antigo))
        self.assertEqual(
            resposta.status_code, 403,
            "O token do algoritmo antigo continua válido: qualquer um "
            "que saiba o id e a hora da consulta monta o link.")

    def test_token_valido_entrega_o_documento(self):
        """A outra metade: a correção não pode fechar o caminho real."""
        resposta = self.url_open(self._url(self._token_valido()))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("application/pdf",
                      resposta.headers.get("Content-Type", ""))

    def test_token_forjado_e_recusado(self):
        resposta = self.url_open(self._url("a" * 32))
        self.assertEqual(resposta.status_code, 403)

    def test_token_de_um_documento_nao_vale_para_outro(self):
        """O token é ligado ao documento, não à sessão.

        Sem isto, quem recebeu a própria receita leria a de qualquer
        outro paciente trocando o id na URL.
        """
        outra = self.env["gz.clinica.prescricao"].create(
            self._vals_prescricao())

        resposta = self.url_open(
            self._url(self._token_valido(), doc_id=outra.id))
        self.assertEqual(
            resposta.status_code, 403,
            "O token de uma prescrição abriu outra.")

    def test_prefixo_do_token_nao_passa(self):
        """`compare_digest` compara tudo, sem sair no primeiro byte igual."""
        valido = self._token_valido()
        resposta = self.url_open(self._url(valido[:16]))
        self.assertEqual(resposta.status_code, 403)

    def test_documento_inexistente_devolve_404(self):
        resposta = self.url_open(
            self._url(self._token_valido(), doc_id=99999999))
        self.assertEqual(resposta.status_code, 404)

    def test_tipo_invalido_devolve_404(self):
        resposta = self.url_open(
            self._url(self._token_valido(), tipo="prontuario"))
        self.assertEqual(resposta.status_code, 404)

    # ══════════════════════════════════════════════════════════════════
    def test_download_deixa_rastro_no_chatter(self):
        """Numa reclamação, a pergunta é se o documento foi baixado.

        A rota entregava dado de saúde sem registrar nada — a
        `ROTAS-PUBLICAS.md` pedia isto desde 06/08.
        """
        antes = self.env["mail.message"].search_count(
            [("model", "=", "res.partner"),
             ("res_id", "=", self.paciente.id)])

        self.url_open(self._url(self._token_valido()))

        self.env.invalidate_all()
        mensagens = self.env["mail.message"].search(
            [("model", "=", "res.partner"),
             ("res_id", "=", self.paciente.id)], order="id desc")
        self.assertGreater(
            len(mensagens), antes,
            "O download não deixou rastro no chatter do paciente.")
        self.assertIn("baixado", (mensagens[0].body or "").lower())

    def test_falha_ao_registrar_nao_impede_a_entrega(self):
        """O documento é do paciente.

        Travar o acesso dele porque o rastro não gravou inverteria a
        hierarquia entre as duas coisas — o mesmo princípio que a
        auditoria da API já segue.
        """
        # Paciente arquivado: o `message_post` tende a falhar, e a
        # entrega precisa acontecer mesmo assim.
        self.paciente.active = False

        resposta = self.url_open(self._url(self._token_valido()))
        self.assertEqual(
            resposta.status_code, 200,
            "A entrega do documento não pode depender do registro.")

    # ------------------------------------------------------------------
    def _apagar(self, registro):
        registro.sudo().unlink()

    def _reativar(self):
        self.paciente.sudo().active = True

    def _limpar(self):
        self.env["mail.message"].sudo().search(
            [("model", "=", "res.partner"),
             ("res_id", "=", self.paciente.id)]).unlink()
        self.prescricao.sudo().unlink()
