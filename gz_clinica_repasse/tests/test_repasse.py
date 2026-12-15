# -*- coding: utf-8 -*-
"""Repasse: regras, geração e liberação (tarefa T9 do upgrade clínico).

Decisão 2 do dono: o repasse é negociado profissional a profissional, por
procedimento; fixo ou percentual; no executado ou no recebido; por padrão
tudo zerado e nada no código. Os testes abaixo fixam isso no MODELO:

* Q1 — a base do percentual é escolhida na regra: "cobrado" é o valor
  antes do voucher (`gz_base_comissao`), "tabela" é `valor_particular ×
  quantidade`; o fixo é R$ por item × quantidade; sem regra, nenhuma linha;
* Q4 — no recebido, a linha fica prevista até a fatura do item estar
  `paid`/`in_payment`; o incluído (nada a receber) é liberado na execução;
* D9 — a linha é congelada; o que muda depois de apurado vira ajuste.

As linhas de procedimento são criadas EXPLICITAMENTE: a linha automática
da finalização é da T4 e não pode mascarar o que se testa aqui (por isso o
serviço da consulta não tem procedimento).

Rodar: --test-tags gz_up_t9
"""
from datetime import date, timedelta

import pytz

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from .test_repasse_correcoes import apurar_por_sql


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t9")
class TestRepasse(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        # Configuração fixada: o resultado não pode depender da base.
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_habilitar_financeiro": True,
            "gz_repasse_momento": "executado",
        })
        cls.Linha = cls.env["gz.clinica.repasse.linha"]
        cls.Regra = cls.env["gz.clinica.repasse.regra"]
        cls.Item = cls.env["gz.clinica.consulta.procedimento"]

        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Repasse (teste T9)",
            "is_profissional_saude": True,
            "company_id": cls.empresa.id,
        })
        cls.outro_prof = cls.env["hr.employee"].create({
            "name": "Dr. Outro Repasse (teste T9)",
            "is_profissional_saude": True,
            "company_id": cls.empresa.id,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Repasse (teste T9)", "is_paciente": True})
        # Serviço SEM procedimento: a linha automática da finalização (T4)
        # não entra nestes testes.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta Repasse (teste T9)", "tipo": "medica"})

        def procedimento(nome, valor):
            produto = cls.env["product.product"].create({
                "name": nome, "type": "service", "list_price": valor})
            return cls.env["gz.clinica.procedimento"].create({
                "name": nome, "tipo": "medico", "valor": valor,
                "product_id": produto.id})

        cls.proc = procedimento("Eletro Repasse (teste T9)", 100.0)
        cls.proc2 = procedimento("Raio X Repasse (teste T9)", 200.0)

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    _gz_slot = 0

    def _consulta(self, prof=None):
        """Consulta em atendimento, cada uma num horário próprio."""
        type(self)._gz_slot += 1
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": (prof or self.prof).id,
            "tipo_consulta_id": self.servico.id,
            "company_id": self.empresa.id,
            "data_hora": fields.Datetime.now() - timedelta(
                days=2, hours=type(self)._gz_slot),
            "estado": "em_atendimento",
        })

    def _item(self, consulta, proc=None, associado=35.0, particular=100.0,
              quantidade=1.0):
        """Linha de procedimento com o preço já congelado (explícito)."""
        return self.Item.create({
            "consulta_id": consulta.id,
            "procedimento_id": (proc or self.proc).id,
            "quantidade": quantidade,
            "valor_associado": associado,
            "valor_particular": particular,
            "valor_beneficio": particular - associado,
            "tipo_valor": "valor_fixo" if associado else "incluido",
        })

    def _finalizar(self, consulta):
        """O caminho real: a mesma transição do botão Finalizar."""
        self.assertTrue(consulta._gz_mudar_estado(
            "finalizada", {"hora_finalizacao": fields.Datetime.now()}))

    def _regra(self, prof=None, **vals):
        dados = {
            "profissional_id": (prof or self.prof).id,
            "modo": "fixo",
            "valor_fixo": 30.0,
            "vigencia_inicio": date(2020, 1, 1),
        }
        dados.update(vals)
        return self.Regra.create(dados)

    def _linhas(self, consulta):
        return self.Linha.search([("consulta_id", "=", consulta.id)])

    def _mes_atual(self):
        hoje = pytz.UTC.localize(fields.Datetime.now()).astimezone(
            self.empresa._gz_fuso()).date()
        return hoje.replace(day=1)

    def _faturar(self, consulta):
        consulta.action_gerar_fatura()
        fatura = consulta.fatura_id
        fatura.action_post()
        return fatura

    def _desfazer(self, pagamento):
        """Pagamento cancelado (cheque devolvido): a fatura volta a aberto."""
        pagamento.action_draft()
        pagamento.action_cancel()

    def _pagar(self, fatura, valor=None):
        assistente = self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fatura.ids,
        ).create({"amount": valor} if valor is not None else {})
        return assistente._create_payments()

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos da T9
    # ══════════════════════════════════════════════════════════════════
    def test_01_fixo_em_linha_incluida_gera_trinta(self):
        """R$ 30 fixos numa linha incluída geram R$ 30 — liberados."""
        self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        item = self._item(consulta, associado=0.0)
        self._finalizar(consulta)

        linha = self._linhas(consulta)
        self.assertEqual(len(linha), 1)
        self.assertEqual(linha.valor_repasse, 30.0)
        self.assertEqual(linha.modo, "fixo")
        self.assertEqual(linha.estado, "liberado")
        self.assertEqual(linha.momento, "executado")
        self.assertEqual(linha.tipo_linha, "normal")
        self.assertEqual(linha.consulta_procedimento_id, item)
        self.assertEqual(linha.profissional_id, self.prof)
        self.assertEqual(linha.company_id, self.empresa)
        self.assertEqual(linha.paciente_id, self.paciente)
        self.assertEqual(linha.procedimento_id, self.proc)
        local = consulta._gz_data_local()
        self.assertEqual(linha.data_execucao, local)
        self.assertEqual(linha.competencia, local.replace(day=1))
        self.assertEqual(item.gz_repasse_linha_ids, linha)

    def test_02_percentual_com_voucher_usa_base_antes_do_voucher(self):
        """40% sobre linha com voucher: a base é o valor ANTES do voucher.

        O voucher é liberalidade da casa; quem executou fez o mesmo
        trabalho (decisão de 30/08/2026, mantida em Q1).
        """
        self._regra(modo="percentual", percentual=40.0,
                    base_percentual="cobrado", valor_fixo=0.0)
        consulta = self._consulta()
        item = self._item(consulta, associado=35.0)
        recompensa = self.env["gz.clinica.recompensa"].create(
            {"name": "Recompensa Repasse (teste T9)", "pontos": 100})
        resgate = self.env["gz.clinica.resgate"].create({
            "paciente_id": self.paciente.id,
            "recompensa_id": recompensa.id, "pontos": 100})
        self.env["gz.clinica.resgate"].gz_aplicar_codigo(resgate.codigo, item)
        self.assertEqual(item.valor_associado, 0.0)
        self._finalizar(consulta)

        linha = self._linhas(consulta)
        self.assertEqual(len(linha), 1)
        self.assertEqual(linha.valor_base, 35.0)
        self.assertEqual(linha.valor_cobrado, 35.0)
        self.assertEqual(linha.valor_repasse, 14.0)
        self.assertEqual(linha.base_percentual, "cobrado")
        self.assertEqual(linha.percentual, 40.0)

    def test_03_percentual_sobre_tabela_e_precedencia(self):
        """40% sobre a tabela = `valor_particular × quantidade`.

        E a regra do procedimento vence a geral (10%).
        """
        self._regra(modo="percentual", percentual=10.0, valor_fixo=0.0)
        regra = self._regra(modo="percentual", percentual=40.0,
                            base_percentual="tabela", valor_fixo=0.0,
                            procedimento_id=self.proc.id)
        consulta = self._consulta()
        self._item(consulta, associado=35.0, particular=100.0,
                   quantidade=2.0)
        self._finalizar(consulta)

        linha = self._linhas(consulta)
        self.assertEqual(len(linha), 1)
        self.assertEqual(linha.regra_id, regra)
        self.assertEqual(linha.valor_tabela, 200.0)
        self.assertEqual(linha.valor_base, 200.0)
        self.assertEqual(linha.valor_repasse, 80.0)
        self.assertEqual(linha.quantidade, 2.0)

    def test_04_sem_regra_nenhuma_linha(self):
        """Sem regra, nenhuma linha — nada no código, padrão zerado.

        Só o item coberto gera; o outro procedimento (sem regra), a regra
        de OUTRO profissional e a regra vencida não geram nada.
        """
        self._regra(procedimento_id=self.proc.id, valor_fixo=25.0)
        self._regra(prof=self.outro_prof, procedimento_id=self.proc2.id)
        self._regra(procedimento_id=self.proc2.id,
                    vigencia_inicio=date(2020, 1, 1),
                    vigencia_fim=date(2020, 12, 31))
        consulta = self._consulta()
        coberto = self._item(consulta, proc=self.proc)
        sem_regra = self._item(consulta, proc=self.proc2, particular=200.0)
        self._finalizar(consulta)

        linhas = self._linhas(consulta)
        self.assertEqual(linhas.consulta_procedimento_id, coberto)
        self.assertEqual(linhas.valor_repasse, 25.0)
        self.assertFalse(sem_regra.gz_repasse_linha_ids)

    def test_05_recebido_fica_previsto_ate_a_fatura_ser_paga(self):
        """No recebido, a linha fica prevista até `paid`/`in_payment`.

        Pagamento parcial não libera (Q4).
        """
        self.prof.gz_repasse_momento = "recebido"
        self._regra(modo="percentual", percentual=50.0, valor_fixo=0.0)
        consulta = self._consulta()
        self._item(consulta, associado=40.0)
        self._finalizar(consulta)

        linha = self._linhas(consulta)
        self.assertEqual(linha.momento, "recebido")
        self.assertEqual(linha.estado, "previsto")
        self.assertEqual(linha.valor_repasse, 20.0)

        fatura = self._faturar(consulta)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "previsto", "fatura em aberto")

        self._pagar(fatura, valor=10.0)
        self.assertEqual(fatura.payment_state, "partial")
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "previsto", "parcial não libera")

        self._pagar(fatura)
        self.assertIn(fatura.payment_state, ("paid", "in_payment"))
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")

    def test_06_incluido_no_recebido_e_liberado_na_execucao(self):
        """Nada a receber: sem esta regra o incluído nunca seria pago."""
        self.prof.gz_repasse_momento = "recebido"
        self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        self._item(consulta, associado=0.0)
        self._finalizar(consulta)

        linha = self._linhas(consulta)
        self.assertEqual(linha.momento, "recebido")
        self.assertEqual(linha.estado, "liberado")
        self.assertEqual(linha.valor_repasse, 30.0)

    def test_07_rodar_duas_vezes_nao_duplica(self):
        """Idempotente: a checagem no código e o índice único no banco."""
        self._regra()
        consulta = self._consulta()
        item = self._item(consulta)
        self._finalizar(consulta)
        self.assertEqual(len(self._linhas(consulta)), 1)

        self.assertFalse(item._gz_repasse_gerar())
        self.assertFalse(consulta.procedimento_ids._gz_repasse_gerar())
        self.assertEqual(len(self._linhas(consulta)), 1)

        # O banco também recusa a segunda linha normal do mesmo item.
        original = self._linhas(consulta)
        with mute_logger("odoo.sql_db"), self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.Linha.sudo().create({
                    "company_id": self.empresa.id,
                    "profissional_id": self.prof.id,
                    "consulta_procedimento_id": item.id,
                    "competencia": original.competencia,
                    "currency_id": self.empresa.currency_id.id,
                })

    def test_09_vigencias_sobrepostas_sao_recusadas(self):
        """Duas regras valendo no mesmo dia para o mesmo item: recusado."""
        self._regra(procedimento_id=self.proc.id,
                    vigencia_inicio=date(2024, 1, 1))
        with self.assertRaisesRegex(ValidationError, "Já existe regra"), \
                self.env.cr.savepoint():
            self._regra(procedimento_id=self.proc.id,
                        vigencia_inicio=date(2025, 1, 1))
        # Encerrar a anterior e começar a nova no dia seguinte: aceito.
        anterior = self.Regra.search([
            ("profissional_id", "=", self.prof.id),
            ("procedimento_id", "=", self.proc.id)])
        anterior.vigencia_fim = date(2024, 12, 31)
        self._regra(procedimento_id=self.proc.id,
                    vigencia_inicio=date(2025, 1, 1), valor_fixo=40.0)
        # A regra geral não colide com a do procedimento, nem a de outro
        # profissional, nem a arquivada.
        self._regra(vigencia_inicio=date(2024, 6, 1))
        self._regra(prof=self.outro_prof, procedimento_id=self.proc.id,
                    vigencia_inicio=date(2024, 6, 1))
        self._regra(procedimento_id=self.proc.id, active=False,
                    vigencia_inicio=date(2024, 6, 1))
        with self.assertRaisesRegex(ValidationError, "Já existe regra"), \
                self.env.cr.savepoint():
            self._regra(vigencia_inicio=date(2023, 1, 1))

    def test_10_linha_acrescentada_depois_da_finalizacao_gera(self):
        """O "já que está aqui" do odontológico também é repassado."""
        self._regra(valor_fixo=10.0)
        consulta = self._consulta()
        self._item(consulta)
        self._finalizar(consulta)
        self.assertEqual(len(self._linhas(consulta)), 1)

        depois = self._item(consulta, proc=self.proc2, particular=200.0)
        linhas = self._linhas(consulta)
        self.assertEqual(len(linhas), 2)
        self.assertEqual(depois.gz_repasse_linha_ids.valor_repasse, 10.0)

    def test_11_remover_linha_apurada_gera_ajuste_negativo(self):
        """O passado não se edita: o que já foi apurado volta por ajuste."""
        self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        item = self._item(consulta)
        self._finalizar(consulta)
        origem = self._linhas(consulta)
        # A apuração é da ponte do RH; a trava do modelo (A-02) recusa o
        # atalho pelo ORM.
        apurar_por_sql(origem, "REP/2026/0001")

        item.unlink()

        self.assertEqual(origem.estado, "apurado", "o apurado não muda")
        ajuste = self.Linha.search([("linha_origem_id", "=", origem.id)])
        self.assertEqual(len(ajuste), 1)
        self.assertEqual(ajuste.tipo_linha, "ajuste")
        self.assertEqual(ajuste.valor_repasse, -30.0)
        self.assertEqual(ajuste.estado, "liberado")
        self.assertEqual(ajuste.profissional_id, self.prof)
        self.assertEqual(ajuste.competencia, self._mes_atual())
        self.assertTrue(ajuste.motivo)

    # ══════════════════════════════════════════════════════════════════
    # Comportamento novo além dos vermelhos declarados
    # ══════════════════════════════════════════════════════════════════
    def test_remover_linha_nao_apurada_cancela_o_repasse(self):
        self._regra()
        consulta = self._consulta()
        item = self._item(consulta)
        self._finalizar(consulta)
        linha = self._linhas(consulta)
        item.unlink()
        self.assertEqual(linha.estado, "cancelado")
        self.assertFalse(self.Linha.search(
            [("linha_origem_id", "=", linha.id)]))

    def test_linha_congelada_recusa_edicao_e_exclusao(self):
        """A trava é do MODELO: vale até para o superusuário."""
        self._regra()
        consulta = self._consulta()
        self._item(consulta)
        self._finalizar(consulta)
        linha = self._linhas(consulta).sudo()
        with self.assertRaisesRegex(UserError, "congelada"):
            linha.write({"valor_repasse": 999.0})
        with self.assertRaisesRegex(UserError, "não se exclui"):
            linha.unlink()
        # A situação também: só pelos caminhos do sistema (A-02).
        with self.assertRaisesRegex(UserError, "só muda pelo próprio sistema"):
            linha.write({"estado": "apurado", "apuracao_ref": "X"})
        self.assertEqual(linha.estado, "liberado")

    def test_cancelada_nao_volta(self):
        self._regra()
        consulta = self._consulta()
        self._item(consulta)
        self._finalizar(consulta)
        linha = self._linhas(consulta)
        linha.with_context(gz_repasse_caminho="gerador").estado = "cancelado"
        with self.assertRaisesRegex(UserError, "cancelada"):
            linha.with_context(
                gz_repasse_caminho="conferencia").estado = "liberado"

    def test_regra_mudada_depois_nao_muda_a_linha(self):
        regra = self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        self._item(consulta)
        self._finalizar(consulta)
        regra.valor_fixo = 90.0
        linha = self._linhas(consulta)
        self.assertEqual(linha.valor_repasse, 30.0)
        self.assertEqual(linha.valor_fixo, 30.0)

    def test_momento_padrao_vem_da_empresa(self):
        """Profissional em "Padrão da empresa" segue a empresa (D10)."""
        self.assertEqual(self.prof.gz_repasse_momento, "empresa")
        self.empresa.gz_repasse_momento = "recebido"
        self._regra()
        consulta = self._consulta()
        self._item(consulta, associado=35.0)
        self._finalizar(consulta)
        linha = self._linhas(consulta)
        self.assertEqual(linha.momento, "recebido")
        self.assertEqual(linha.estado, "previsto")

    def test_fatura_revertida_devolve_e_ajusta(self):
        """Liberado volta a previsto; apurado gera ajuste — uma vez só."""
        self.prof.gz_repasse_momento = "recebido"
        self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        self._item(consulta, associado=40.0)
        self._finalizar(consulta)
        linha = self._linhas(consulta)
        fatura = self._faturar(consulta)
        primeiro = self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")

        # Pagamento desfeito antes da apuração: volta a previsto.
        self._desfazer(primeiro)
        self.assertNotIn(fatura.payment_state, ("paid", "in_payment"))
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "previsto")

        # Pago de novo, apurado, e o pagamento desfeito outra vez.
        segundo = self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")
        apurar_por_sql(linha, "REP/T9")
        self._desfazer(segundo)
        self.assertNotIn(fatura.payment_state, ("paid", "in_payment"))
        self.Linha._cron_gz_repasse_liberar()
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "apurado")
        ajustes = self.Linha.search([("linha_origem_id", "=", linha.id),
                                     ("estado", "!=", "cancelado")])
        self.assertEqual(len(ajustes), 1, "a rotina rodou duas vezes")
        self.assertEqual(ajustes.valor_repasse, -30.0)
        self.assertEqual(linha.valor_liquido, 0.0)

        # Pago de novo antes de o ajuste ser apurado: o ajuste cai.
        self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(ajustes.estado, "cancelado")
        self.assertFalse(self.Linha.search([
            ("linha_origem_id", "=", linha.id),
            ("estado", "!=", "cancelado")]))
        self.assertEqual(linha.valor_liquido, 30.0)

    def test_voucher_depois_da_finalizacao_libera_no_recebido(self):
        """Voucher aplicado no caixa zera o que havia a receber."""
        self.prof.gz_repasse_momento = "recebido"
        self._regra(valor_fixo=30.0)
        consulta = self._consulta()
        item = self._item(consulta, associado=35.0)
        self._finalizar(consulta)
        linha = self._linhas(consulta)
        self.assertEqual(linha.estado, "previsto")
        recompensa = self.env["gz.clinica.recompensa"].create(
            {"name": "Recompensa Caixa (teste T9)", "pontos": 100})
        resgate = self.env["gz.clinica.resgate"].create({
            "paciente_id": self.paciente.id,
            "recompensa_id": recompensa.id, "pontos": 100})
        self.env["gz.clinica.resgate"].gz_aplicar_codigo(resgate.codigo, item)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")

    def test_gerar_pela_conferencia_depois_de_cadastrar_a_regra(self):
        """"Executado sem regra": cadastrou a regra, gera pela lista."""
        consulta = self._consulta()
        item = self._item(consulta)
        self._finalizar(consulta)
        self.assertFalse(item.gz_repasse_linha_ids)
        self._regra(valor_fixo=15.0)
        item.action_gz_repasse_gerar()
        self.assertEqual(item.gz_repasse_linha_ids.valor_repasse, 15.0)

    def test_copiar_regras_ativas(self):
        self._regra(procedimento_id=self.proc.id, valor_fixo=12.0)
        self._regra(modo="percentual", percentual=20.0, valor_fixo=0.0)
        self._regra(procedimento_id=self.proc2.id, active=False)
        assistente = self.env["gz.clinica.repasse.copiar.wizard"].create({
            "origem_id": self.prof.id, "destino_id": self.outro_prof.id})
        assistente.action_copiar()
        copiadas = self.Regra.search(
            [("profissional_id", "=", self.outro_prof.id)])
        self.assertEqual(len(copiadas), 2)
        self.assertEqual(
            sorted(copiadas.mapped("modo")), ["fixo", "percentual"])
        self.assertEqual(copiadas.company_id, self.outro_prof.company_id)

    def test_copiar_para_si_mesmo_e_recusado(self):
        self._regra()
        assistente = self.env["gz.clinica.repasse.copiar.wizard"].create({
            "origem_id": self.prof.id, "destino_id": self.prof.id})
        with self.assertRaisesRegex(UserError, "mesmo profissional"):
            assistente.action_copiar()

    def test_percentual_fora_da_faixa_e_recusado(self):
        with self.assertRaisesRegex(ValidationError, "0 a 100"), \
                self.env.cr.savepoint():
            self._regra(modo="percentual", percentual=120.0)
        with self.assertRaisesRegex(ValidationError, "negativo"), \
                self.env.cr.savepoint():
            self._regra(valor_fixo=-1.0)
        with self.assertRaisesRegex(ValidationError, "antes de começar"), \
                self.env.cr.savepoint():
            self._regra(vigencia_inicio=date(2025, 1, 1),
                        vigencia_fim=date(2024, 1, 1))

    def test_empresa_da_regra_vem_do_profissional(self):
        regra = self._regra()
        self.assertEqual(regra.company_id, self.prof.company_id)
        self.assertEqual(regra.currency_id, self.prof.company_id.currency_id)

    def test_regra_para_respeita_a_data(self):
        geral = self._regra(vigencia_inicio=date(2024, 1, 1))
        propria = self._regra(procedimento_id=self.proc.id,
                              vigencia_inicio=date(2025, 1, 1))
        para = self.Regra._gz_regra_para
        self.assertEqual(para(self.prof, self.proc, date(2024, 6, 1)), geral)
        self.assertEqual(para(self.prof, self.proc, date(2025, 6, 1)),
                         propria)
        self.assertFalse(para(self.prof, self.proc, date(2023, 6, 1)))
        self.assertFalse(para(self.outro_prof, self.proc, date(2025, 6, 1)))
