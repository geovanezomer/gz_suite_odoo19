# -*- coding: utf-8 -*-
"""RT27 T40 — regressão do payload com o botão DESLIGADO, campo a campo.

O ``ANTES`` de cada caso foi CAPTURADO rodando este mesmo arquivo contra 19.0.18.12.0 (a1636226),
no worktree de prova (o teste registra o payload em JSON no log quando ``ANTES`` está vazio). O
payload novo tem de ser idêntico, exceto nas chaves que o plano manda mudar (PLANO RT27 §5, T40):

* ``data_competencia`` = min(competência, dia da emissão) — F1/E0015;
* ``descricao_servico`` sem código interno e sem linha zero — F4;
* os campos de VALOR de IBS/CBS saem (a NFS-e Nacional não os transmite: a Sefin calcula) — FOCUS-2.

Ficam fora da comparação só os voláteis: o instante da emissão e a numeração da DPS.
"""
import json
import logging
from datetime import date

from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum

_logger = logging.getLogger(__name__)

VOLATEIS = ("data_emissao", "serie_dps", "numero_dps")
CAMPOS_VALOR_IBS_CBS = ("ibs_cbs_base_calculo", "cbs_aliquota", "cbs_valor", "ibs_uf_aliquota",
                        "ibs_uf_valor", "ibs_mun_aliquota", "ibs_mun_valor", "ibs_valor_total")

#: Capturado em a1636226 (obra/rt27/prova_e3.log, 17/12/2026). Vazio = só registra.
ANTES = {'for': {'bairro_tomador': 'Morro da Fumaça',
         'cbs_aliquota': '0.3600',
         'cbs_valor': '3.60',
         'cep_tomador': '88700000',
         'cnpj_prestador': '11222333000181',
         'cnpj_tomador': '11444777000161',
         'codigo_indicador_operacao': '030101',
         'codigo_municipio_emissora': 4211207,
         'codigo_municipio_prestacao': 4211207,
         'codigo_municipio_tomador': 4211207,
         'codigo_nbs': '123012100',
         'codigo_opcao_simples_nacional': '3',
         'codigo_tributacao_nacional_iss': '040301',
         'consumidor_final': 0,
         'data_competencia': '2026-12-17',
         'descricao_servico': '[RECN] Administração de convênio - R$ 1000.00',
         'email_tomador': '',
         'finalidade_emissao': 0,
         'ibs_cbs_base_calculo': 1000.0,
         'ibs_cbs_classificacao_tributaria': '200029',
         'ibs_cbs_situacao_tributaria': '200',
         'ibs_mun_aliquota': '0.0000',
         'ibs_mun_valor': '0.00',
         'ibs_uf_aliquota': '0.0400',
         'ibs_uf_valor': '0.40',
         'ibs_valor_total': '0.40',
         'indicador_destinatario': 0,
         'logradouro_tomador': 'Rua das Flores',
         'numero_tomador': 'S/N',
         'percentual_total_tributos_estaduais': '0.00',
         'percentual_total_tributos_federais': '0.00',
         'percentual_total_tributos_municipais': '0.00',
         'razao_social_tomador': 'Cooperativa RT27',
         'regime_especial_tributacao': '0',
         'regime_tributario_simples_nacional': '1',
         'situacao_tributaria_pis_cofins': '00',
         'tipo_retencao_iss': 1,
         'tipo_retencao_pis_cofins': '0',
         'tributacao_iss': 1,
         'uf_tomador': 'SC',
         'valor_servico': 1000.0},
 'gpr': {'bairro_tomador': 'Morro da Fumaça',
         'cbs_aliquota': '0.3600',
         'cbs_valor': '102.99',
         'cep_tomador': '88700000',
         'cnpj_prestador': '11222333000181',
         'cnpj_tomador': '11444777000161',
         'codigo_indicador_operacao': '030101',
         'codigo_municipio_emissora': 4211207,
         'codigo_municipio_prestacao': 4211207,
         'codigo_municipio_tomador': 4211207,
         'codigo_nbs': '123012100',
         'codigo_opcao_simples_nacional': '1',
         'codigo_tributacao_nacional_iss': '040301',
         'consumidor_final': 0,
         'data_competencia': '2026-12-17',
         'descricao_servico': '[RECN] Administração de convênio - R$ 29494.19\n'
                              '[RECN] Taxa - R$ 0.00',
         'email_tomador': '',
         'finalidade_emissao': 0,
         'ibs_cbs_base_calculo': 28609.36,
         'ibs_cbs_classificacao_tributaria': '200029',
         'ibs_cbs_situacao_tributaria': '200',
         'ibs_mun_aliquota': '0.0000',
         'ibs_mun_valor': '0.00',
         'ibs_uf_aliquota': '0.0400',
         'ibs_uf_valor': '11.44',
         'ibs_valor_total': '11.44',
         'indicador_destinatario': 0,
         'logradouro_tomador': 'Rua das Flores',
         'numero_tomador': 'S/N',
         'percentual_total_tributos_estaduais': '0.00',
         'percentual_total_tributos_federais': '6.15',
         'percentual_total_tributos_municipais': '0.00',
         'razao_social_tomador': 'Cooperativa RT27',
         'regime_especial_tributacao': '0',
         'situacao_tributaria_pis_cofins': '01',
         'tipo_retencao_iss': 1,
         'tipo_retencao_pis_cofins': '3',
         'tributacao_iss': 1,
         'uf_tomador': 'SC',
         'valor_csll': '1371.48',
         'valor_irrf': '442.41',
         'valor_servico': 29494.19},
 'ica': {'bairro_tomador': 'Morro da Fumaça',
         'cbs_aliquota': '0.3600',
         'cbs_valor': '15.84',
         'cep_tomador': '88700000',
         'cnpj_prestador': '11222333000181',
         'cnpj_tomador': '11444777000161',
         'codigo_indicador_operacao': '030101',
         'codigo_municipio_emissora': 4211207,
         'codigo_municipio_prestacao': 4211207,
         'codigo_municipio_tomador': 4211207,
         'codigo_nbs': '123012100',
         'codigo_opcao_simples_nacional': '1',
         'codigo_tributacao_nacional_iss': '040301',
         'consumidor_final': 0,
         'data_competencia': '2026-12-17',
         'descricao_servico': '[RECN] Administração de convênio - R$ 4536.00',
         'email_tomador': '',
         'finalidade_emissao': 0,
         'ibs_cbs_base_calculo': 4399.92,
         'ibs_cbs_classificacao_tributaria': '200029',
         'ibs_cbs_situacao_tributaria': '200',
         'ibs_mun_aliquota': '0.0000',
         'ibs_mun_valor': '0.00',
         'ibs_uf_aliquota': '0.0400',
         'ibs_uf_valor': '1.76',
         'ibs_valor_total': '1.76',
         'indicador_destinatario': 0,
         'logradouro_tomador': 'Rua das Flores',
         'numero_tomador': 'S/N',
         'percentual_total_tributos_estaduais': '0.00',
         'percentual_total_tributos_federais': '0.00',
         'percentual_total_tributos_municipais': '0.00',
         'razao_social_tomador': 'Cooperativa RT27',
         'regime_especial_tributacao': '0',
         'situacao_tributaria_pis_cofins': '00',
         'tipo_retencao_iss': 1,
         'tipo_retencao_pis_cofins': '0',
         'tributacao_iss': 1,
         'uf_tomador': 'SC',
         'valor_servico': 4536.0}}

#: O que muda, por caso: {chave: valor novo}; ``None`` = a chave sai do payload.
MUDA = {
    # F1: fatura de 28/11 emitida em 17/12 — antes ia o dia da emissão.
    # F4: o nome do produto, sem "[RECN]" e sem a linha de R$ 0,00.
    "gpr": {"data_competencia": "2026-11-30",
            "descricao_servico": "Administração de convênio - R$ 29494.19"},
    "ica": {"descricao_servico": "Administração de convênio - R$ 4536.00"},
    "for": {"descricao_servico": "Administração de convênio - R$ 1000.00"},
}


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_t40")
class TestRt27T40Regressao(Rt27Comum):

    def _payload(self, fatura):
        payload = fatura._prepare_nfse_payload()
        for chave in VOLATEIS:
            payload.pop(chave, None)
        return json.loads(json.dumps(payload))

    def _casos(self):
        """GPR (lucro real, ISS 3%, quatro retenções, linha zero, novembro emitida em dezembro);
        ICA (lucro real, sem retenção); FOR (Simples, sem imposto)."""
        zero = (0, 0, {"product_id": self.produto.id, "name": "[RECN] Taxa", "quantity": 1,
                       "price_unit": 0.0})
        gpr = self._fatura(data=date(2026, 11, 28), linhas=[
            (0, 0, {"product_id": self.produto.id, "name": "[RECN] Administração de convênio",
                    "quantity": 1, "price_unit": 29494.19,
                    "tax_ids": [(6, 0, (self.iss | self.retencoes).ids)]}), zero])
        gpr.action_post()
        yield "gpr", gpr
        ica = self._fatura(valor=4536.00, impostos=self.iss, data=date(2026, 12, 10))
        ica.action_post()
        yield "ica", ica
        self.empresa.write({"l10n_br_tax_regime": "simples", "l10n_br_regime_apuracao_sn": "1"})
        fo = self._fatura(valor=1000.00, impostos=self.env["account.tax"], data=date(2026, 12, 10))
        fo.action_post()
        yield "for", fo

    @freeze_time("2026-12-17 15:00:00")
    def test_t40_payload_campo_a_campo(self):
        for nome, fatura in self._casos():
            depois = self._payload(fatura)
            if not ANTES:
                _logger.warning("T40 CAPTURA %s %s", nome,
                                json.dumps(depois, sort_keys=True, ensure_ascii=False))
                continue
            esperado = dict(ANTES[nome])
            for chave, valor in MUDA.get(nome, {}).items():
                if valor is None:
                    esperado.pop(chave, None)
                else:
                    esperado[chave] = valor
            for chave in CAMPOS_VALOR_IBS_CBS:
                esperado.pop(chave, None)
            with self.subTest(caso=nome):
                self.assertEqual(sorted(depois), sorted(esperado), "as mesmas chaves")
                for chave in esperado:
                    self.assertEqual(depois[chave], esperado[chave], "%s.%s" % (nome, chave))
