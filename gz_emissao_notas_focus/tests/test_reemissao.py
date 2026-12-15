# -*- coding: utf-8 -*-
"""Reemissão após recusa, NIF do exterior e gatilho da Focus.

**O defeito que motivou esta suíte.** `_get_fiscal_ref` grava a
referência e a preserva para sempre — e a razão é boa: reemitir com
outra criaria dois documentos na Focus para a mesma fatura.

Mas o estado vira `error` em quatro lugares do módulo e **nada limpava
a referência**. Corrigido o cadastro, a nova tentativa mandava a MESMA
ref, a Focus já a tinha com `erro_autorizacao`, e devolvia o erro
antigo. A nota ficava presa, sem action de reemissão — o único caminho
era mexer no banco.

A distinção que faltava: preservar a ref protege contra duplicidade
quando a nota **foi aceita**. Quando foi **recusada**, não existe
documento para duplicar.

**A propriedade mais delicada** está em
`test_nao_reemite_se_a_focus_tem_a_nota`: o estado local pode dizer
`error` por motivo nosso — timeout, rede — enquanto a prefeitura
autorizou. Confiar no estado local nesse caso produz duas notas para a
mesma prestação.
"""
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class ClienteFocusFalso:
    """Dublê que devolve o status que o teste pedir."""

    def __init__(self, status="erro_autorizacao", erro=None, dados=None):
        self._status = status
        self._erro = erro
        self._dados = dados or {}

    def consult_nfse(self, ref):
        if self._erro:
            raise self._erro
        return dict({"status": self._status, "ref": ref}, **self._dados)

    def download_pdf(self, *a, **kw):
        return None

    def download_xml(self, *a, **kw):
        return None


@tagged("post_install", "-at_install", "gz_reemissao")
class TestReemissao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.company = cls.env.company
        cls.cliente = cls.env["res.partner"].create({
            "name": "Tomador Reemissão", "vat": "52998224725"})
        cls.produto = cls.env["product.product"].create({
            "name": "Serviço", "type": "service", "list_price": 300.0})

    def _fatura(self, estado="error", ref="NFS123456-000001"):
        move = self.Move.create({
            "move_type": "out_invoice",
            "partner_id": self.cliente.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 300.0})],
        })
        move.action_post()
        move.sudo().write({
            "l10n_br_fiscal_state": estado,
            "l10n_br_fiscal_ref_seq": ref,
            "l10n_br_fiscal_ref": ref,
        })
        return move

    def _com_cliente(self, cliente):
        return patch.object(
            type(self.company), "_get_fiscal_api_client",
            return_value=cliente)

    # ── A correção ────────────────────────────────────────────────────

    def test_reemitir_limpa_a_referencia(self):
        """Sem isto a nota fica presa: a mesma ref volta à Focus, que já
        a tem com erro, e devolve o erro antigo."""
        fatura = self._fatura()
        with self._com_cliente(ClienteFocusFalso("erro_autorizacao")):
            fatura.action_gz_reemitir()
        self.assertFalse(fatura.l10n_br_fiscal_ref_seq)
        self.assertEqual(fatura.l10n_br_fiscal_state, "not_sent")

    def test_proxima_emissao_recebe_referencia_nova(self):
        """O ponto todo: a sequência avança e não repete."""
        fatura = self._fatura()
        anterior = fatura.l10n_br_fiscal_ref_seq
        with self._com_cliente(ClienteFocusFalso("erro_autorizacao")):
            fatura.action_gz_reemitir()
        nova = fatura._get_fiscal_ref()
        self.assertTrue(nova)
        self.assertNotEqual(nova, anterior)

    def test_reemitir_registra_no_chatter(self):
        """A referência descartada precisa ficar rastreável — é ela que
        liga esta fatura ao documento recusado na Focus."""
        fatura = self._fatura(ref="NFS999888-000042")
        with self._com_cliente(ClienteFocusFalso("erro_autorizacao")):
            fatura.action_gz_reemitir()
        corpo = " ".join(fatura.message_ids.mapped("body"))
        self.assertIn("NFS999888-000042", corpo)

    # ── A proteção contra duplicidade ─────────────────────────────────

    def test_nao_reemite_se_a_focus_tem_a_nota(self):
        """A propriedade mais delicada.

        O estado local pode dizer `error` por timeout nosso enquanto a
        prefeitura autorizou. Reemitir aí cria DUAS notas para a mesma
        prestação, e a segunda é a que ninguém esperava.
        """
        fatura = self._fatura()
        with self._com_cliente(ClienteFocusFalso("autorizado")):
            with self.assertRaises(UserError) as ctx:
                fatura.action_gz_reemitir()
        self.assertIn("TEM nota", str(ctx.exception))
        self.assertTrue(fatura.l10n_br_fiscal_ref_seq,
                        "A referência não pode ser descartada.")

    def test_processando_tambem_bloqueia(self):
        """Pode ser autorizada a qualquer momento."""
        fatura = self._fatura()
        with self._com_cliente(ClienteFocusFalso("processando_autorizacao")):
            with self.assertRaises(UserError) as ctx:
                fatura.action_gz_reemitir()
        self.assertIn("PROCESSAMENTO", str(ctx.exception))

    def test_falha_de_comunicacao_bloqueia_em_vez_de_liberar(self):
        """Sem resposta não dá para afirmar que a nota não existe.

        Liberar no escuro é o erro que produz a segunda nota.
        """
        fatura = self._fatura()
        with self._com_cliente(
                ClienteFocusFalso(erro=ConnectionError("timeout"))):
            with self.assertRaises(UserError) as ctx:
                fatura.action_gz_reemitir()
        self.assertIn("BLOQUEADA", str(ctx.exception))
        self.assertTrue(fatura.l10n_br_fiscal_ref_seq)

    def test_nota_autorizada_nao_se_reemite(self):
        """Cancela-se, com justificativa. O documento existe."""
        fatura = self._fatura(estado="authorized")
        with self.assertRaises(UserError) as ctx:
            fatura.action_gz_reemitir()
        self.assertIn("cancela", str(ctx.exception))

    def test_sem_referencia_anterior_libera_direto(self):
        """Nunca chegou a enviar — não há o que confirmar."""
        fatura = self._fatura(estado="error", ref=False)
        fatura.sudo().l10n_br_fiscal_ref_seq = False
        fatura.action_gz_reemitir()
        self.assertEqual(fatura.l10n_br_fiscal_state, "not_sent")

    def test_limpa_numero_e_codigo_da_nota_que_nao_saiu(self):
        """Deixá-los faria a próxima emissão parecer já numerada."""
        fatura = self._fatura()
        fatura.sudo().write({
            "l10n_br_fiscal_number": "999",
            "l10n_br_fiscal_verification_code": "ABC"})
        with self._com_cliente(ClienteFocusFalso("erro_autorizacao")):
            fatura.action_gz_reemitir()
        self.assertFalse(fatura.l10n_br_fiscal_number)
        self.assertFalse(fatura.l10n_br_fiscal_verification_code)


@tagged("post_install", "-at_install", "gz_reemissao")
class TestNifExterior(TransactionCase):
    """NIF do tomador estrangeiro, e o motivo de não informá-lo.

    A documentação da Focus lista `nif_tomador` e
    `motivo_ausencia_nif_tomador`. Omitir os dois numa operação com o
    exterior faz a administração recusar por dado incompleto.

    E o inverso importa igual: enviar `motivo_ausencia` numa nota
    interna declara ausência de algo que não se aplica.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.brasil = cls.env.ref("base.br", raise_if_not_found=False)
        cls.exterior = cls.env.ref("base.us", raise_if_not_found=False)
        cls.produto = cls.env["product.product"].create({
            "name": "Consultoria", "type": "service", "list_price": 500.0})

    def _fatura_para(self, pais):
        parceiro = self.env["res.partner"].create({
            "name": "Tomador", "vat": "52998224725",
            "country_id": pais.id if pais else False})
        return self.Move.create({
            "move_type": "out_invoice",
            "partner_id": parceiro.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 500.0})],
        })

    def test_operacao_interna_nao_leva_bloco_de_exterior(self):
        """Declarar ausência de NIF em nota brasileira é pior que omitir."""
        if not self.brasil:
            self.skipTest("Base sem o país Brasil.")
        bloco = self._fatura_para(self.brasil)._gz_bloco_exterior()
        self.assertEqual(bloco, {})

    def test_sem_pais_assume_brasil(self):
        """99% dos cadastros não têm país. Assumir exterior produziria
        bloco indevido em toda nota."""
        bloco = self._fatura_para(False)._gz_bloco_exterior()
        self.assertEqual(bloco, {})

    def test_exterior_sem_nif_informa_o_motivo(self):
        if not self.exterior:
            self.skipTest("Base sem país estrangeiro.")
        bloco = self._fatura_para(self.exterior)._gz_bloco_exterior()
        self.assertIn("motivo_ausencia_nif_tomador", bloco)
        self.assertEqual(bloco["motivo_ausencia_nif_tomador"], "3")

    def test_exterior_com_nif_envia_o_numero(self):
        """O campo `l10n_br_nif` NÃO existia, e o `getattr` devolvia
        vazio para sempre — a nota declarava ausência de NIF tendo o
        número no cadastro.

        Este teste é a rede contra isso voltar: se alguém remover o
        campo, ele quebra em vez de o defeito voltar em silêncio.
        """
        if not self.exterior:
            self.skipTest("Base sem país estrangeiro.")
        fatura = self._fatura_para(self.exterior)
        fatura.partner_id.l10n_br_nif = "US-987654321"
        bloco = fatura._gz_bloco_exterior()
        self.assertEqual(bloco.get("nif_tomador"), "US-987654321")
        self.assertNotIn(
            "motivo_ausencia_nif_tomador", bloco,
            "Com NIF informado não se declara ausência dele.")

    def test_campo_nif_existe_de_verdade(self):
        """A verificação que faltou na primeira versão.

        Consultei o banco depois e o campo não estava lá — zero linhas
        em `ir_model_fields`. `getattr` com default protege contra campo
        que PODE não existir noutra base; não substitui conferir se
        existe nesta.
        """
        self.assertIn(
            "l10n_br_nif", self.env["res.partner"]._fields,
            "O campo precisa existir — sem ele o NIF nunca é enviado.")

    def test_nif_em_parceiro_brasileiro_e_recusado(self):
        """Quase sempre engano, e o campo não seria enviado — quem
        preencheu ficaria esperando que fosse."""
        if not self.brasil:
            self.skipTest("Base sem o país Brasil.")
        from odoo.exceptions import ValidationError
        parceiro = self.env["res.partner"].create({
            "name": "Nacional", "country_id": self.brasil.id})
        with self.assertRaises(ValidationError):
            parceiro.l10n_br_nif = "12345"


@tagged("post_install", "-at_install", "gz_reemissao")
class TestWebhookFocus(TransactionCase):
    """Gatilho da Focus: autenticação e idempotência.

    A rota é pública por necessidade — quem chama é a Focus, não um
    usuário logado. Sem o token, qualquer um que descobrisse o endereço
    marcaria notas como autorizadas, e **documento fiscal falsamente
    autorizado é pior que nota que não saiu**: a contabilidade passa a
    afirmar o que a prefeitura não confirma.
    """

    def test_token_e_gerado_com_entropia(self):
        company = self.env.company
        company.action_gz_gerar_token_webhook()
        token = company.sudo().l10n_br_focus_webhook_token
        self.assertTrue(token)
        self.assertGreaterEqual(
            len(token), 32,
            "Token curto é adivinhável, e a rota é pública.")

    def test_token_novo_a_cada_chamada(self):
        company = self.env.company
        company.action_gz_gerar_token_webhook()
        primeiro = company.sudo().l10n_br_focus_webhook_token
        company.action_gz_gerar_token_webhook()
        self.assertNotEqual(
            primeiro, company.sudo().l10n_br_focus_webhook_token)

    def test_acao_devolve_a_url_a_cadastrar(self):
        r = self.env.company.action_gz_gerar_token_webhook()
        self.assertIn("/gz/focus/webhook/", r["params"]["message"])
        self.assertTrue(
            r["params"].get("sticky"),
            "A URL precisa ficar na tela para ser copiada.")
