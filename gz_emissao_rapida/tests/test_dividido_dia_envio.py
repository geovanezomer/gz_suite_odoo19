# -*- coding: utf-8 -*-
"""Pagamento dividido, o dia do operador e a entrega ao cliente.

Três fluxos que a recepção usa todo dia e que até agora só tinham a
minha leitura como garantia.

O que mais importa fixar aqui é o **caminho contábil da divisão**. Ela
não tem ramo especial no código: cada forma vira um pagamento no diário
dela, e o diário decide a conta. Isso é elegante enquanto os diários
estiverem certos — e frágil se alguém mexer neles sem perceber. Os
testes de conta existem para que a mexida apareça aqui, e não no
fechamento do mês.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_emissao_dividido \\
         -u gz_emissao_rapida --stop-after-init
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from ..models.gz_documento import gz_documento_valido
from .common import GzEmissaoCommon, GzEmissaoHttpCommon


@tagged("post_install", "-at_install", "gz_emissao_dividido")
class TestPagamentoDividido(GzEmissaoCommon):

    def test_uma_forma_gera_um_pagamento(self):
        """O caso simples continua simples — sem exceção no código."""
        registro = self._atendimento(valor=50.0)
        self.assertEqual(len(registro.pagamento_ids), 1)
        self.assertEqual(registro.pagamento_ids.valor, 50.0)
        self.assertEqual(len(registro.pagamento_ids.payment_id), 1)

    def test_duas_formas_geram_dois_pagamentos_e_quitam_a_fatura(self):
        registro = self._atendimento(valor=100.0, formas=[
            {"forma": "dinheiro", "valor": 30.0},
            {"forma": "cartao", "valor": 70.0},
        ])
        self.assertEqual(len(registro.pagamento_ids), 2)
        self.assertEqual(len(registro.pagamento_ids.payment_id), 2)
        self.assertEqual(
            registro.move_id.payment_state, "paid",
            "as duas baixas deveriam ter quitado a fatura inteira")
        self.assertEqual(registro.move_id.amount_residual, 0.0)

    def test_dinheiro_vai_para_o_caixa_e_cartao_para_a_transitoria(self):
        """O caminho contábil da divisão.

        É a razão de a divisão não precisar de regra própria: o diário
        decide a conta. Se alguém reconfigurar o método de pagamento do
        caixa para uma transitória — que era exatamente o defeito que a
        base tinha —, este teste acusa.
        """
        registro = self._atendimento(valor=100.0, formas=[
            {"forma": "dinheiro", "valor": 40.0},
            {"forma": "cartao", "valor": 60.0},
        ])

        contas = {linha.forma: self._conta_debitada(linha.payment_id)
                  for linha in registro.pagamento_ids}

        caixa = self.company.gz_emissao_diario("dinheiro").default_account_id
        self.assertEqual(
            contas.get("dinheiro"), caixa,
            "dinheiro em espécie deve debitar a conta do próprio caixa; "
            "caiu em %s" % contas.get("dinheiro").display_name)
        self.assertNotEqual(
            contas.get("cartao"), caixa,
            "cartão não pode entrar no caixa: a adquirente ainda não "
            "repassou, e é contra a transitória que o OFX concilia")

    def test_soma_que_nao_fecha_e_recusada_antes_de_lancar(self):
        """Baixa parcial silenciosa é o pior desfecho.

        A fatura ficaria em aberto com o cliente já tendo pago e ido
        embora, e a cobrança sairia depois.
        """
        with self.assertRaises(UserError) as erro:
            self._atendimento(valor=100.0, formas=[
                {"forma": "dinheiro", "valor": 30.0},
                {"forma": "cartao", "valor": 50.0},
            ])
        self.assertIn("fecha", str(erro.exception).lower())

    def test_resumo_descreve_a_divisao(self):
        """O recibo precisa dizer quanto foi em cada forma.

        Um papel dizendo só "Dinheiro" quando R$ 70 foram no cartão vira
        problema quando o cliente confere a fatura.
        """
        registro = self._atendimento(valor=100.0, formas=[
            {"forma": "dinheiro", "valor": 30.0},
            {"forma": "cartao", "valor": 70.0},
        ])
        resumo = registro.formas_resumo
        self.assertIn("30", resumo)
        self.assertIn("70", resumo)
        self.assertIn("+", resumo)
        self.assertEqual(registro.gz_recibo_dados()["forma_rotulo"], resumo)

    def test_valor_zero_ou_negativo_e_recusado(self):
        with self.assertRaises(Exception):
            self.env["gz.emissao.pagamento"].create({
                "registro_id": self._atendimento(valor=10.0).id,
                "forma": "pix",
                "valor": 0.0,
            })


@tagged("post_install", "-at_install", "gz_emissao_dividido")
class TestValidacaoDocumento(GzEmissaoCommon):
    """CPF e CNPJ com dígito verificador conferido.

    Sem isto, um CPF com um dígito trocado não encontra ninguém, cria um
    cadastro paralelo do mesmo paciente e segue para a NFS-e — onde a
    prefeitura recusa, com o pagamento já lançado.
    """

    def test_cpf_invalido_e_recusado_antes_de_lancar(self):
        with self.assertRaises(UserError) as erro:
            self._atendimento(valor=20.0, dados_extra={
                "documento": "11111111111", "nome": "Paciente Inventado"})
        self.assertIn("CPF", str(erro.exception))

    def test_cnpj_invalido_e_recusado(self):
        with self.assertRaises(UserError) as erro:
            self._atendimento(valor=20.0, dados_extra={
                "documento": "11111111111111", "nome": "Empresa Inventada"})
        self.assertIn("CNPJ", str(erro.exception))

    def test_documento_vazio_e_permitido(self):
        """Recibo de balcão sem identificar o tomador é legítimo."""
        registro = self._atendimento(valor=20.0, dados_extra={
            "documento": "", "nome": "Cliente Sem Documento"})
        self.assertTrue(registro.move_id)

    def test_cpf_valido_passa(self):
        registro = self._atendimento(valor=20.0, dados_extra={
            "documento": "03401996959", "nome": "Paciente Legítimo"})
        self.assertTrue(registro.move_id)

    def test_biblioteca_de_validacao_esta_presente(self):
        """Sem erpbrasil, o validador aprova tudo — de propósito.

        O fallback existe para não derrubar o atendimento por falta de
        dependência, e é a decisão certa em produção. Mas num teste ele
        seria veneno: os casos abaixo passariam sem validar nada, e a
        suíte diria que a proteção funciona quando ela está desligada.

        Este teste falha se a biblioteca sumir, para que a descoberta
        aconteça aqui e não no balcão.
        """
        from odoo.addons.gz_emissao_rapida.models import gz_documento
        self.assertIsNotNone(
            gz_documento._cnpj_cpf,
            "erpbrasil.base ausente — a validação de CPF/CNPJ está "
            "desligada e os testes abaixo não provam nada. Instale a "
            "dependência do l10n_br_base.")

    def test_validador_reconhece_os_casos_de_referencia(self):
        """A biblioteca é a do l10n_br_base; o contrato é nosso."""
        casos = [
            ("03401996959", True),
            ("034.019.969-59", True),
            ("11111111111", False),
            ("12345678901", False),
            ("29979661000192", True),
            ("11111111111111", False),
            ("123", False),
            ("", True),        # não identificar o tomador é legítimo
            (None, True),
        ]
        for documento, esperado in casos:
            with self.subTest(documento=documento):
                self.assertEqual(gz_documento_valido(documento), esperado)


@tagged("post_install", "-at_install", "gz_emissao_dividido")
class TestEntregaAoCliente(GzEmissaoCommon):
    """A entrega que, até a versão 3.0.0, não existia.

    Os campos `enviar_email` e `enviar_whatsapp` gravavam a intenção e
    nada acontecia. A recepção acreditava que o cliente ia receber.
    """

    def test_email_e_enviado_com_o_pdf_anexado(self):
        # Envio SIMULADO: na cópia de testes os servidores de e-mail ficam
        # desligados, e a falha real levava o registro junto (26/09/2026).
        from unittest.mock import patch
        Mail = self.env["mail.mail"].sudo()
        ultimo = Mail.search([], order="id desc", limit=1).id or 0
        with patch.object(type(self.env["mail.mail"]), "send",
                          lambda self_, *a, **k: True):
            registro = self._atendimento(valor=25.0)
        self.assertIn("enviado para", (registro.envio_status or "").lower())

        # O e-mail que ESTA operação criou (o endereço vem do parceiro do
        # registro, que pode não ser self.parceiro) — 26/09/2026.
        enviados = Mail.search([("id", ">", ultimo)], order="id desc",
                               limit=1)
        self.assertTrue(enviados, "nenhum e-mail foi criado")
        self.assertTrue(enviados.attachment_ids,
                        "o e-mail saiu sem o documento anexado")
        self.assertEqual(enviados.attachment_ids[0].mimetype,
                         "application/pdf")

    def test_sem_email_registra_o_motivo_em_vez_de_falhar(self):
        sem_email = self.env["res.partner"].create({
            "name": "Paciente Sem E-mail", "vat": "11144477735"})
        registro = self._atendimento(valor=10.0, dados_extra={
            "documento": sem_email.vat, "nome": sem_email.name})
        self.assertIn("sem e-mail", (registro.envio_status or "").lower())
        self.assertNotEqual(registro.situacao, "erro",
                            "falta de e-mail não pode derrubar o atendimento")

    def test_falha_no_envio_nao_derruba_o_atendimento(self):
        """O cliente está de pé no balcão e o dinheiro já foi lançado."""
        alvo = ("odoo.addons.gz_emissao_rapida.models.gz_emissao_envio."
                "GzEmissaoRegistroEnvio._gz_enviar_email")
        with patch(alvo, side_effect=Exception("servidor de e-mail fora")):
            registro = self._atendimento(valor=15.0)
        self.assertTrue(registro.move_id,
                        "a fatura deveria ter sido criada mesmo assim")
        self.assertNotEqual(registro.situacao, "erro")

    def test_telefone_ganha_ddi_quando_vem_sem(self):
        registro = self._atendimento(valor=10.0, dados_extra={
            "telefone": "(48) 99952-9503"})
        self.assertEqual(registro._gz_telefone_e164(), "5548999529503")

    def test_status_e_gravado_mesmo_quando_um_canal_explode(self):
        """Falha de um canal não pode apagar o rastro do outro.

        Este teste nasce de um defeito real: `partner.mobile` não existe
        mais no Odoo 19, e a leitura dele levantava AttributeError no
        meio da entrega — depois de o e-mail ter saído e ANTES de o
        status ser gravado. O atendimento seguia normal e o registro
        dizia que nada tinha acontecido.
        """
        alvo = ("odoo.addons.gz_emissao_rapida.models.gz_emissao_envio."
                "GzEmissaoRegistroEnvio._gz_canal_whatsapp")
        with patch(alvo, side_effect=AttributeError("campo removido")):
            registro = self._atendimento(valor=12.0)

        status = (registro.envio_status or "").lower()
        self.assertTrue(status, "o status ficou vazio apesar do e-mail")
        self.assertIn("e-mail", status)
        self.assertIn("falhou", status)

    def test_telefone_implausivel_e_descartado(self):
        registro = self._atendimento(valor=10.0, dados_extra={
            "telefone": "123"})
        self.assertEqual(registro._gz_telefone_e164(), "")


@tagged("post_install", "-at_install", "gz_emissao_dividido")
class TestTelaDoDia(GzEmissaoHttpCommon):

    def test_fechamento_soma_por_forma_e_exclui_cancelados(self):
        """O número que a recepção confere contra a gaveta.

        Somar o que foi desfeito seria mentir; escondê-lo da lista
        impediria de entender a diferença. Por isso: fora do total,
        dentro da lista.
        """
        self._atendimento(60.0, formas=[{"forma": "dinheiro", "valor": 60.0}])
        self._atendimento(40.0, formas=[
            {"forma": "dinheiro", "valor": 10.0},
            {"forma": "cartao", "valor": 30.0},
        ])
        cancelado = self._atendimento(
            99.0, formas=[{"forma": "pix", "valor": 99.0}])
        cancelado.gz_cancelar("Cancelado para conferir o fechamento")

        r = self.url_open("/emitir/%s/dia" % self.link.token, timeout=30)
        self.assertEqual(r.status_code, 200)
        corpo = r.text

        # 60 + 10 em dinheiro, 30 em cartão, 99 fora por cancelamento.
        # UIX-07 (0811n): os valores saem em formato pt-BR ("R$ 70,00")
        self.assertIn("70,00", corpo)
        self.assertIn("30,00", corpo)
        self.assertIn("100,00", corpo)
        self.assertNotIn("199,00", corpo,
                         "o cancelado entrou no total do fechamento")
        self.assertIn("cancelado", corpo.lower())

    def test_aviso_de_nota_valida_aparece_quando_ha_pendencia(self):
        registro = self._atendimento(
            10.0, formas=[{"forma": "dinheiro", "valor": 10.0}])
        registro.sudo().write({
            "cancelado": True, "situacao": "cancelado",
            "cancelado_motivo": "Pendência fiscal simulada para o teste",
            "cancelamento_fiscal_pendente": True,
        })
        r = self.url_open("/emitir/%s/dia" % self.link.token, timeout=30)
        self.assertIn("financeiro", r.text.lower())
        self.assertIn("prefeitura", r.text.lower())

    def test_painel_lista_as_ultimas_emissoes(self):
        """O espaço ocioso vira a lista de reimpressão.

        Reimprimir o que acabou de sair é o pedido mais comum do balcão
        — o cliente volta, ou a impressora falhou. Antes disso, a única
        saída era caçar o atendimento pela URL.
        """
        registro = self._atendimento(
            33.0, formas=[{"forma": "dinheiro", "valor": 33.0}])

        r = self.url_open("/emitir/%s" % self.link.token, timeout=30)
        self.assertEqual(r.status_code, 200)
        self.assertIn("Últimas emissões", r.text)
        self.assertIn("?r=%s" % registro.id, r.text)
        self.assertIn("33,00", r.text)

    def test_painel_vazio_quando_nao_ha_emissao(self):
        vazio = self.env["gz.emissao.link"].create({
            "name": "Balcão Recém-Criado", "company_id": self.company.id})
        r = self.url_open("/emitir/%s" % vazio.token, timeout=30)
        self.assertIn("aparece aqui", r.text)
        self.assertNotIn("Últimas emissões", r.text)

    def test_token_invalido_devolve_404(self):
        r = self.url_open("/emitir/token-que-nao-existe/dia", timeout=30)
        self.assertEqual(r.status_code, 404)
