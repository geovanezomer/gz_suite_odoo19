# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A3 (12/11/2026).

* CLI-8 (Q6): SAIU na obra 0512 (Q48: a idade máxima do plano saiu); o checklist é o fixo.
* Q8: a troca de titular no relatório de INCLUSÃO, rotulada "Troca de titular".
* CLI-5 (Q7): a janela dos 7 dias do BACKEND (`gz_clinica`, `_gz_janela_desistencia`) conta da
  assinatura do termo de adesão guardado aqui (o `gz.contrato`), a mesma regra da Gestão de
  Contratos. Contra o código antigo: o backend não conhecia a janela (cobrava a multa); sem esta
  contribuição, contaria só da adesão.

Rodar: --test-tags /gz_portal_recepcao:TestA3JanelaDoTermo
"""
import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import docs_da_transferencia
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..models.consultas import cpf_formatado
from .comum import AREA
from .comum_r4 import _R4
from .test_0811_relatorios import CenarioRelatorios


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestA3JanelaDoTermo(_R4, HttpCase):

    def test_janela_conta_da_assinatura_do_termo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        contrato = self.env["gz.recepcao.editar"]._gz_contrato_assinado(vinculo)
        self.assertTrue(contrato)
        dez = fields.Datetime.now() - timedelta(days=10)
        tres = fields.Datetime.now() - timedelta(days=3)
        # a adesão foi há 10 dias, o termo assinado há 3: vale o mais tarde (o mais favorável)
        self.env.cr.execute("UPDATE gz_contrato SET data_assinatura = %s WHERE id = %s",
                            (tres, contrato.id))
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_adesao = %s "
                            "WHERE id = %s", (dez.date(), vinculo.id))
        self.env.invalidate_all()
        hoje = self.unidade._gz_hoje()
        janela = vinculo._gz_janela_desistencia(hoje)
        self.assertTrue(janela["dentro"])
        prazo = self.env["gz.recepcao.desistencia"]._gz_prazo(
            self.unidade, tres, dez.date())
        self.assertEqual(janela["prazo"], prazo, "A mesma conta da Gestão de Contratos")
        self.assertEqual(vinculo.gz_calcular_multa(hoje), (0.0, 0))


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestQ8TrocaDeTitularNaInclusao(CenarioRelatorios, HttpCase):
    """Q8 (dono, 12/11 07:51): a troca de titular entra no relatório de INCLUSÃO à cooperativa,
    rotulada "Troca de titular" — a cooperativa precisa saber quem passa a responder pela UC.
    Contra o código antigo: nenhum dos 3 relatórios mostrava a troca."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    def _linhas(self):
        hoje = self.u1._gz_hoje()
        return self.env["gz.recepcao.relatorio"]._gz_linhas(
            self.u1, self.coop1, hoje - timedelta(days=6), hoje, tipo="inclusao", com_qr=False)

    def test_troca_de_titular_entra_na_inclusao(self):
        antigo, v_antigo, (v_novo, _irma) = self._familia_rel(
            "Marta Troca Bez", "823456789", "3077000777", ["Joel Troca Bez", "Lia Troca Bez"])
        v_novo.paciente_id.sudo().vat = _cpf("913456782")
        v_antigo.gz_transferir_titularidade(v_novo, "sai", "Falecimento da titular",
                                            **docs_da_transferencia())
        linhas = [linha for linha in self._linhas() if linha["titular"] == "Joel Troca Bez"]
        self.assertEqual(len(linhas), 1, [linha["titular"] for linha in self._linhas()])
        linha = linhas[0]
        self.assertEqual(linha["tipo"], "Troca de titular")
        self.assertEqual(linha["cpf"], cpf_formatado(_cpf("913456782")))
        self.assertIn("Marta Troca Bez", linha["c5"])
        self.assertEqual(linha["c6"], "Troca de titular")
        # a UC do vínculo do novo titular (no cenário, a dos dependentes leva o sufixo "D")
        self.assertEqual(linha["uc"], v_novo.numero_identificacao)
        self.assertTrue(linha["eventos"])
        # a irmã que continua na família não vira linha própria
        self.assertFalse([l for l in self._linhas() if l["titular"] == "Lia Troca Bez"])


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli8IdadeNaConferencia(_R4, HttpCase):
    """Obra 0512 (Q48): a idade máxima do dependente saiu do sistema, e com ela o aviso CLI-8 no
    checklist da conferência (era um item a mais por dependente acima da idade). Dependente é
    qualquer um que o titular inclua, de qualquer idade: o checklist é sempre o fixo e o Aprovar
    não pede item a mais. Vermelho no 0811z10 só pelo plano com idade (o campo existia); aqui a
    prova é o checklist fixo com um dependente adulto e a rotina que não existe mais."""

    def _aprovar(self, pedido, itens):
        _html, csrf, ato, versao = self._form(AREA + "/pedido/%d" % pedido.id)
        dados = {"csrf_token": csrf, "ato": ato, "versao": versao,
                 "uc4": re.sub(r"\D", "", pedido.t_uc)[-4:]}
        dados.update({"c%d" % n: "sim" for n in itens})
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/aprovar" % pedido.id, data=dados,
                                     allow_redirects=False)
        pedido.invalidate_recordset()
        return resposta

    def test_checklist_fixo_e_aprova_sem_item_da_idade(self):
        self.assertNotIn("idade_max_dependente",
                         self.env["gz.clinica.plano.comercial"]._fields)
        self.assertFalse(hasattr(self.env["gz.recepcao.consulta"], "_gz_avisos_idade"))
        pedido = self._cadastro_assinado()
        textos = [item["texto"] for item in
                  self.env["gz.recepcao.consulta"]._gz_ficha(pedido)["checklist"]]
        self.assertEqual(len(textos), 6, textos)
        self.assertNotIn("anos", " ".join(textos))
        aprovado = self._aprovar(pedido, (1, 2, 3, 5, 6))
        self.assertIn("aviso=aprovado", aprovado.headers.get("Location", ""), aprovado.text[-800:])

    def test_parentesco_do_pedido_e_ninguem_sai_pela_idade(self):
        """O parentesco continua vindo da linha do pedido (o núcleo mostra); a rotina da idade não
        existe mais — o dependente adulto continua na família."""
        pedido = self._cadastro_assinado()
        self._aprovar(pedido, (1, 2, 3, 5, 6))
        davi = pedido.dependente_ids.filtered(lambda l: l.nome.startswith("Davi")).vinculo_id
        self.assertEqual(davi._gz_parentesco(), "filho")
        self.assertFalse(hasattr(self.env["gz.clinica.paciente.convenio"],
                                 "_cron_gz_idade_dependentes"))
        self.assertTrue(davi.ativo)
