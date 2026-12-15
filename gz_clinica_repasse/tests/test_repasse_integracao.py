# -*- coding: utf-8 -*-
"""Convênio (T4) + repasse (T9) pelo caminho real (tarefa B1).

Os testes da T9 criam a linha de procedimento à mão de propósito, para a
linha automática da finalização (T4) não mascarar o cálculo. Este junta os
dois, sem atalho: o serviço da consulta tem procedimento, o paciente é
associado e o procedimento é INCLUÍDO no convênio, há regra fixa para o
profissional — e quem finaliza é o próprio médico, que não lê as regras
nem grava linha de repasse.

Finalizar tem de lançar o procedimento do serviço (D6) e, dele, a linha de
repasse. O incluído (nada a receber) é liberado na execução mesmo com a
empresa no "recebido" (Q4); o que tem valor a receber fica previsto.

Rodar: --test-tags gz_up_b1
"""
from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_b1")
class TestRepasseIntegracao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_habilitar_financeiro": True,
            "gz_repasse_momento": "recebido",
        })
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Integração (B1)", "is_company": True,
            "is_convenio": True})
        produto = cls.env["product.product"].create({
            "name": "Consulta clínica (B1)", "type": "service",
            "list_price": 150.0})
        cls.proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Consulta clínica (B1)", "tipo": "medico", "valor": 150.0,
            "product_id": produto.id})
        cls.Copart = cls.env["gz.clinica.convenio.coparticipacao"]
        cls.copart = cls.Copart.create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.proc.id,
            "tipo_valor": "incluido"})
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta com procedimento (B1)", "tipo": "medica",
            "procedimento_id": cls.proc.id})

        cls.u_med = cls.env["res.users"].create({
            "name": "Médico Integração (B1)", "login": "med_integracao_b1",
            "company_id": cls.empresa.id,
            "company_ids": [(6, 0, [cls.empresa.id])],
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id,
                                  cls.env.ref("gz_clinica.group_medico").id])],
        })
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Integração (B1)", "is_profissional_saude": True,
            "company_id": cls.empresa.id, "user_id": cls.u_med.id})
        cls.regra = cls.env["gz.clinica.repasse.regra"].create({
            "profissional_id": cls.prof.id, "modo": "fixo",
            "valor_fixo": 30.0, "vigencia_inicio": date(2020, 1, 1)})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Associado Integração (B1)", "is_paciente": True})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "B1-INTEGRACAO-1"})
        cls._seq = 0

    def _consulta_em_atendimento(self):
        type(self)._seq += 1
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.servico.id,
            "company_id": self.empresa.id,
            "data_hora": fields.Datetime.now() - timedelta(
                days=1, hours=type(self)._seq),
            "estado": "em_atendimento",
        })

    def _finalizar_pelo_medico(self, consulta):
        consulta.with_user(self.u_med).action_finalizar_atendimento()
        consulta.invalidate_recordset()
        self.assertEqual(consulta.estado, "finalizada")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 5
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_5_consulta_incluida_finalizada_gera_repasse(self):
        consulta = self._consulta_em_atendimento()
        self.assertEqual(consulta.convenio_id, self.convenio)
        self.assertFalse(consulta.procedimento_ids)

        self._finalizar_pelo_medico(consulta)

        item = consulta.procedimento_ids
        self.assertEqual(len(item), 1,
                         "Finalizar não lançou o procedimento do serviço.")
        self.assertTrue(item.gz_automatica)
        self.assertEqual(item.procedimento_id, self.proc)
        self.assertEqual(item.tipo_valor, "incluido")
        self.assertEqual(item.total, 0.0)

        linha = item.gz_repasse_linha_ids
        self.assertEqual(len(linha), 1,
                         "O procedimento lançado na finalização não gerou "
                         "repasse.")
        data = consulta._gz_data_local()
        self.assertEqual(
            (linha.profissional_id, linha.company_id, linha.consulta_id,
             linha.paciente_id, linha.procedimento_id, linha.regra_id),
            (self.prof, self.empresa, consulta, self.paciente, self.proc,
             self.regra))
        self.assertEqual((linha.modo, linha.valor_fixo, linha.valor_repasse),
                         ("fixo", 30.0, 30.0))
        self.assertEqual((linha.data_execucao, linha.competencia),
                         (data, data.replace(day=1)))
        # Incluído no recebido: nada a receber, liberado na execução.
        self.assertEqual((linha.momento, linha.estado),
                         ("recebido", "liberado"))
        self.assertEqual(linha.tipo_linha, "normal")

        # Idempotente: nada é lançado nem gerado de novo.
        self.assertFalse(consulta._gz_lancar_procedimento_do_servico())
        self.assertFalse(item._gz_repasse_gerar())
        self.assertEqual(item.gz_repasse_linha_ids, linha)

    def test_servico_com_valor_a_receber_fica_previsto(self):
        """O mesmo caminho com coparticipação: no recebido, a linha espera
        a fatura do item ser paga."""
        self.copart.write({"tipo_valor": "valor_fixo",
                           "valor_associado": 40.0})
        consulta = self._consulta_em_atendimento()
        self._finalizar_pelo_medico(consulta)
        item = consulta.procedimento_ids
        self.assertEqual((item.tipo_valor, item.total), ("valor_fixo", 40.0))
        linha = item.gz_repasse_linha_ids
        self.assertEqual((len(linha), linha.valor_repasse, linha.estado),
                         (1, 30.0, "previsto"))

    def test_sem_regra_finalizar_nao_gera_repasse(self):
        """Sem regra vigente na data, o repasse é zero: nenhuma linha."""
        self.regra.vigencia_fim = date(2020, 12, 31)
        consulta = self._consulta_em_atendimento()
        self._finalizar_pelo_medico(consulta)
        self.assertEqual(len(consulta.procedimento_ids), 1)
        self.assertFalse(consulta.procedimento_ids.gz_repasse_linha_ids)
