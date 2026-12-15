# -*- coding: utf-8 -*-
"""Regra de conciliação que casa demais é bug, e este teste pega.

O que motivou: a regra "Vale alimentação" tinha `va\\b` no padrão, e
casava com GEOVANNA, SILVA, NOVA — qualquer palavra terminada em "va".
Quatro salários viraram vale-refeição antes de alguém notar. E
"Tarifas bancárias" tinha `ted\\b`, que casou com uma TED de R$ 27 mil
RECEBIDA de cliente.

Saneamos ontem. Este teste é o que impede voltar: roda cada regra
contra um corpus de históricos reais e falha se alguma casar com mais
de 30%. Regra que casa com um terço do extrato não é regra — é
adivinhação com nome de regra.

O corpus está aqui dentro, não num arquivo: são 40 históricos tirados
dos extratos reais de setembro, e ficam versionados junto com o teste.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_regras_sanidade \\
         -u gz_mcp --stop-after-init
"""
import re

from odoo.tests import TransactionCase, tagged

# Históricos REAIS dos cinco extratos do Santander, 31/08 a 03/09/2026.
# Sem valores, sem CPF — só o texto que a regra vê.
CORPUS = [
    "Pix Enviado LIDIANE DAMASIO STEINBACK",
    "Pix Enviado GEOVANNA MARCON DA SILVA",
    "Pix Enviado Aline Sabino Beretta",
    "Pix Enviado Saiane Steinback",
    "Pix Enviado MARIANA MORELINI DA SILVA",
    "Pix Enviado ANA LUCIA DE SOUZA",
    "Pix Enviado Jamille Calegari Zilli",
    "Pix Enviado VALERIA MICHELS DACOREGIO",
    "Pix Enviado KATIERY VIEIRA DA ROCHA",
    "Pix Enviado TRENTINO COMERCIAL DE VEI",
    "Pix Enviado CONVSUL CONVENIOS E DESCO",
    "Pix Enviado TOMELIN IMPORTADOS",
    "Pix Recebido 54319416000104",
    "Pix Recebido 83646653000170",
    "Ted Recebida 86533346000170",
    "Pagamento De Boleto Outros Bancos MAPFRE SEGUROS GERAIS S.A",
    "Pagamento De Boleto Outros Bancos SERRA GERAL INTERNET",
    "Pagamento De Boleto Outros Bancos DENTAL BRASIL DIST DE PRO",
    "Pagamento De Boleto Outros Bancos SUPRIMIX SUPRIMENTOS LTDA",
    "Pagamento De Boleto Outros Bancos TRIANGULO LIMPEZA E CONSE",
    "Pagamento De Boleto Outros Bancos ACTION COMUNICACAO LTDA",
    "Pagamento De Boleto Outros Bancos COOPERALIANCA",
    "Pagamento De Boleto Outros Bancos NETWORK PROVEDOR INTERNET",
    "Pagamento De Boleto Outros Bancos EMBALATRENTO PAPEIS IMPOR",
    "Pagamento De Boleto Outros Bancos CASA DA FARMACEUTICA LTDA",
    "Pagamento De Boleto Outros Bancos CONTATO INTERNET LTDA",
    "Rendimento Liquido De Contamax 7000",
    "Cheque Emitido/debitado 000123",
    "Tarifa Cheque",
    "Pix Enviado ERICK GRACIANO KREIBICH",
    "Pix Enviado GRACE KALLY OENNING",
    "Pix Enviado NICOLAS SAVIATTO MACCARI",
    "Pix Enviado EDINA APARECIDA NOVASKI G",
    "Pix Enviado SIMARA MARCOLINO DE SOUZA",
    "Pix Enviado MARILEIA PACHECO",
    "Pix Enviado MARIA ZENIR DIOMAR CARBON",
    "Pix Enviado CLARO",
    "Pagamento De Boleto CELESC DISTRIBUICAO",
    "Pagamento DAS SIMPLES NACIONAL",
    "Pagamento GPS INSS",
]

LIMITE = 0.30  # 30% do corpus


@tagged("post_install", "-at_install", "gz_regras_sanidade")
class TestRegrasSanidade(TransactionCase):

    def test_nenhuma_regra_casa_com_mais_de_30_por_cento(self):
        Regra = self.env["account.reconcile.model"].sudo()
        regras = Regra.search([("match_label_param", "!=", False)])
        if not regras:
            self.skipTest("nenhuma regra com padrão de texto")

        vistas, culpadas = set(), []
        for r in regras:
            pat = r.match_label_param
            if pat in vistas:
                continue  # 5 empresas, mesmo padrão: testa uma vez
            vistas.add(pat)
            try:
                rx = re.compile(pat)
            except re.error as exc:
                culpadas.append("%s: regex inválida (%s)" % (r.name, exc))
                continue
            hits = [h for h in CORPUS if rx.search(h)]
            if len(hits) / len(CORPUS) > LIMITE:
                culpadas.append(
                    "%s casa com %d de %d (%.0f%%) — ex.: %s" % (
                        r.name, len(hits), len(CORPUS),
                        100 * len(hits) / len(CORPUS), hits[0][:40]))

        self.assertFalse(culpadas, "\n".join(
            ["Regra(s) casando demais — isso é bug, não sensibilidade:"]
            + culpadas))

    def test_va_b_nao_voltou(self):
        """A regressão específica que motivou o saneamento."""
        Regra = self.env["account.reconcile.model"].sudo()
        for r in Regra.search([("name", "ilike", "vale alimenta")]):
            self.assertNotIn(
                r"va\b", r.match_label_param or "",
                "%s: o padrão `va\\b` voltou — casa com GEOVANNA, SILVA, "
                "NOVA" % r.name)

    def test_ted_b_nao_voltou(self):
        Regra = self.env["account.reconcile.model"].sudo()
        for r in Regra.search([("name", "ilike", "tarifas banc")]):
            self.assertNotIn(
                r"ted\b", r.match_label_param or "",
                "%s: o padrão `ted\\b` voltou — casa com TED RECEBIDA "
                "de cliente" % r.name)

    def test_salario_nao_vira_vale(self):
        """O caso real: quatro salários classificados como VA."""
        Regra = self.env["account.reconcile.model"].sudo()
        r = Regra.search([("name", "ilike", "vale alimenta")], limit=1)
        if not r or not r.match_label_param:
            self.skipTest("regra de VA não existe nesta base")
        rx = re.compile(r.match_label_param)
        for nome in ("Pix Enviado GEOVANNA MARCON DA SILVA",
                     "Pix Enviado MARIANA MORELINI DA SILVA"):
            self.assertFalse(rx.search(nome),
                             "'%s' casou com vale-alimentação" % nome)
