# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A3 (12/11/2026).

* CLI-8 (Q6): o dependente acima da idade máxima vira item a confirmar no checklist da conferência.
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

from odoo.addons.gz_clinica.tests.comum import docs_da_transferencia, marca_do_servidor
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
    """CLI-8 (Q6): o dependente acima da idade máxima do plano (filho/enteado; "Outro" pede a
    confirmação do parentesco) vira um item a mais no checklist da conferência — a recepção
    confirma ("Confere") e aprova; nada trava. Contra o código antigo: o checklist não dizia nada
    e o dependente entrava para sair no dia seguinte pela rotina da idade."""

    def _plano_com_idade(self, idade):
        plano = self.env["gz.clinica.plano.comercial"].sudo().search(
            [("convenio_id", "=", self.coop.id)], limit=1)
        plano.with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"idade_max_dependente": idade, "acao_idade": "saida"})
        return plano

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

    def test_dependente_acima_da_idade_pede_confirmacao_e_aprova(self):
        self._plano_com_idade(21)
        pedido = self._cadastro_assinado()
        ficha = self.env["gz.recepcao.consulta"]._gz_ficha(pedido)
        textos = [item["texto"] for item in ficha["checklist"]]
        self.assertEqual(len(textos), 7, textos)
        self.assertIn("Davi", textos[-1])
        self.assertIn("21 anos", textos[-1])
        self.assertNotIn("Lia", " ".join(textos))
        # sem confirmar o aviso, o Aprovar pede a marca (como os outros itens)
        recusado = self._aprovar(pedido, (1, 2, 3, 5, 6))
        self.assertNotIn("aviso=aprovado", recusado.headers.get("Location", ""))
        self.assertNotEqual(pedido.estado, "aprovado")
        aprovado = self._aprovar(pedido, (1, 2, 3, 5, 6, 7))
        self.assertIn("aviso=aprovado", aprovado.headers.get("Location", ""), aprovado.text[-800:])

    def test_sem_idade_no_plano_o_checklist_nao_muda(self):
        self._plano_com_idade(0)
        pedido = self._cadastro_assinado()
        self.assertEqual(len(self.env["gz.recepcao.consulta"]._gz_ficha(pedido)["checklist"]), 6)

    def test_rotina_da_idade_respeita_o_parentesco_do_pedido(self):
        """O parentesco vem da linha do pedido: cônjuge não sai pela idade; filho sai."""
        self._plano_com_idade(21)
        pedido = self._cadastro_assinado()
        self._aprovar(pedido, (1, 2, 3, 5, 6, 7))
        linha = pedido.dependente_ids.filtered(lambda l: l.nome.startswith("Davi"))
        davi = linha.vinculo_id
        self.assertEqual(davi._gz_parentesco(), "filho")
        linha.sudo().write({"parentesco": "conjuge"})
        self.env["gz.clinica.paciente.convenio"]._cron_gz_idade_dependentes()
        self.assertTrue(davi.ativo, "Cônjuge: a idade máxima não alcança")
        # "Outro": a rotina só avisa (a recepção confirma o parentesco)
        linha.sudo().write({"parentesco": "outro"})
        self.env["gz.clinica.paciente.convenio"]._cron_gz_idade_dependentes()
        self.assertTrue(davi.ativo)
        self.assertTrue(davi.evento_ids.filtered(lambda e: e.tipo == "aviso_idade"))
        # filho: sai
        linha.sudo().write({"parentesco": "filho"})
        self.env["gz.clinica.paciente.convenio"]._cron_gz_idade_dependentes()
        self.assertFalse(davi.ativo)
