# -*- coding: utf-8 -*-
"""Cenário comum dos testes da emissão rápida.

A primeira versão destes testes assumia a empresa já configurada — com
serviço padrão e diários de dinheiro, cartão e PIX. Vinte e três erros
depois, a lição: teste que depende de configuração externa não testa o
módulo, testa o banco em que roda. Passava no VPS e quebrava no local
pela razão errada, e um dia passaria em ambos escondendo um defeito de
verdade.

Aqui o cenário é montado do zero, espelhando o que a Forquilhinha tem
em produção:

    serviço padrão   [SERV] Serviços Clínicos
    dinheiro         diário de CAIXA, debitando a própria conta
    cartão           diário de banco, com transitória
    PIX              diário de banco, com transitória

A configuração do caixa é a parte que importa. Ela reproduz de propósito
a correção feita na base real: dinheiro em espécie debita o caixa
diretamente, porque não existe extrato de gaveta para conciliar depois.
Enquanto o caixa apontava para a transitória, o saldo ficava travado em
zero — e é isso que os testes de conta existem para não deixar voltar.
"""
from odoo.tests import HttpCase, TransactionCase


class GzEmissaoSetup:
    """A montagem, separada da classe base.

    Existe como mixin porque os testes de tela usam HttpCase e os
    demais usam TransactionCase. Duplicar a montagem nas duas seria
    garantir que elas divergissem no primeiro ajuste — e o cenário que
    diverge entre suítes é pior que cenário nenhum: os testes deixam de
    falar do mesmo sistema.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls._gz_montar_plano()
        cls._gz_montar_diarios()
        cls._gz_montar_produto()

        cls.company.write({
            "gz_emissao_produto_id": cls.produto.id,
            "gz_emissao_diario_dinheiro_id": cls.diario_caixa.id,
            "gz_emissao_diario_cartao_id": cls.diario_cartao.id,
            "gz_emissao_diario_pix_id": cls.diario_pix.id,
            "gz_emissao_valor_maximo": 0.0,   # sem teto, para não atrapalhar
        })

        cls.link = cls.env["gz.emissao.link"].create({
            "name": "Balcão de Testes",
            "company_id": cls.company.id,
        })
        cls.outro_link = cls.env["gz.emissao.link"].create({
            "name": "Outro Balcão",
            "company_id": cls.company.id,
        })
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Paciente de Teste",
            "vat": "03401996959",
            "email": "paciente@exemplo.com.br",
        })

    # ── Montagem ──────────────────────────────────────────────────────

    @classmethod
    def _gz_conta(cls, codigo, nome, tipo):
        Account = cls.env["account.account"]
        conta = Account.search([("code", "=", codigo)], limit=1)
        if conta:
            return conta
        return Account.create({
            "code": codigo, "name": nome, "account_type": tipo,
            "reconcile": tipo in ("asset_receivable", "liability_payable"),
        })

    @classmethod
    def _gz_montar_plano(cls):
        cls.conta_caixa = cls._gz_conta(
            "GZT101", "Caixa de Teste", "asset_cash")
        cls.conta_banco = cls._gz_conta(
            "GZT102", "Banco de Teste", "asset_cash")
        cls.conta_transitoria = cls._gz_conta(
            "GZT103", "Recebimentos pendentes de Teste", "asset_current")
        cls.conta_receita = cls._gz_conta(
            "GZT301", "Receita de Serviços de Teste", "income")

    @classmethod
    def _gz_montar_diarios(cls):
        Journal = cls.env["account.journal"]

        cls.diario_caixa = Journal.create({
            "name": "Caixa de Teste", "code": "GZTCX", "type": "cash",
            "company_id": cls.company.id,
            "default_account_id": cls.conta_caixa.id,
        })
        # A configuração que faz o dinheiro cair no caixa na hora.
        # Sem isto, o pagamento debita a transitória e o saldo do caixa
        # nunca sobe — que foi exatamente o defeito encontrado na base.
        cls.diario_caixa.inbound_payment_method_line_ids.write({
            "payment_account_id": cls.conta_caixa.id})
        cls.diario_caixa.outbound_payment_method_line_ids.write({
            "payment_account_id": cls.conta_caixa.id})

        cls.diario_cartao = Journal.create({
            "name": "Cartões de Teste", "code": "GZTCD", "type": "bank",
            "company_id": cls.company.id,
            "default_account_id": cls.conta_banco.id,
        })
        # Cartão MANTÉM a transitória: a adquirente ainda não repassou,
        # e é contra este saldo que o extrato vai conciliar.
        cls.diario_cartao.inbound_payment_method_line_ids.write({
            "payment_account_id": cls.conta_transitoria.id})

        cls.diario_pix = Journal.create({
            "name": "Banco de Teste", "code": "GZTBK", "type": "bank",
            "company_id": cls.company.id,
            "default_account_id": cls.conta_banco.id,
        })
        cls.diario_pix.inbound_payment_method_line_ids.write({
            "payment_account_id": cls.conta_transitoria.id})

    @classmethod
    def _gz_montar_produto(cls):
        cls.produto = cls.env["product.product"].create({
            "name": "Serviços Clínicos de Teste",
            "type": "service",
            "lst_price": 100.0,
            "taxes_id": [(5, 0, 0)],   # sem imposto, para o valor bater
            "property_account_income_id": cls.conta_receita.id,
        })

    # ── Apoio ─────────────────────────────────────────────────────────

    def _atendimento(self, valor=100.0, formas=None, tipo="recibo",
                     link=None, dados_extra=None):
        """Cria um atendimento completo, pelo caminho real da recepção.

        Passa pelo `gz_processar` de propósito, em vez de montar os
        registros à mão: o que interessa é o que a tela produz, não uma
        aproximação dela.
        """
        dados = {
            "documento": self.parceiro.vat,
            "nome": self.parceiro.name,
            "descricao": "Consulta de teste",
            "valor": valor,
            "tipo": tipo,
            "formas": formas or [{"forma": "dinheiro", "valor": valor}],
        }
        dados.update(dados_extra or {})
        return self.env["gz.emissao.registro"].gz_processar(
            link or self.link, dados)

    def _conta_debitada(self, pagamento):
        """A conta que o pagamento debitou — para onde o dinheiro foi."""
        linha = pagamento.move_id.line_ids.filtered(lambda l: l.debit > 0)
        return linha[:1].account_id


class GzEmissaoCommon(GzEmissaoSetup, TransactionCase):
    """Para os testes de modelo."""


class GzEmissaoHttpCommon(GzEmissaoSetup, HttpCase):
    """Para os testes que abrem as telas públicas."""
