# -*- coding: utf-8 -*-
"""Repasse: correções de dinheiro da auditoria final (13/10/2026).

* **A-01** — o repasse acompanha a linha de procedimento depois da
  finalização. Antes, a linha de repasse nascia na finalização e nunca mais
  mudava: regra fixa de R$ 50, quantidade 1 → 3 na consulta finalizada, e o
  repasse continuava R$ 50. Agora o pendente é cancelado e gerado de novo,
  e o apurado recebe ajuste pela diferença — nunca se edita o passado.
* **A-02** — máquina de estados da linha de repasse NO MODELO. Antes, o
  `write` aceitava qualquer transição (só bloqueava sair de cancelado): um
  gestor, por RPC ou importação, voltava apurado → liberado e o próximo
  "Trazer produção" pagava de novo. Agora a situação só muda pelos caminhos
  do sistema (rotina, ponte do RH, gerador), com superusuário.

A apuração real é o "Trazer produção" da ponte do RH, testada em
`gz_clinica_repasse_rh/tests/test_repasse_correcoes_rh.py`. Aqui a linha
apurada é uma fixture por SQL (`apurar_por_sql`): o módulo não depende da
ponte, e a trava do modelo recusa o atalho pelo ORM.

Rodar: --test-tags gz_up_fix_repasse
"""
from datetime import date, timedelta

import pytz

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

#: Chave de contexto dos caminhos do sistema (A-02). Literal de propósito:
#: o teste roda também contra o código anterior à correção (vermelhos).
CTX = "gz_repasse_caminho"


def apurar_por_sql(linhas, referencia="REP/FIX"):
    """Fixture: as linhas entraram numa apuração do RH.

    O caminho real é o "Trazer produção" da ponte (testado lá); aqui só a
    situação importa. SQL de propósito: pelo ORM a trava do modelo recusa.
    """
    if not linhas:
        return
    linhas.env.flush_all()
    linhas.env.cr.execute(
        "UPDATE gz_clinica_repasse_linha SET estado = 'apurado', "
        "apurado_em = (now() AT TIME ZONE 'UTC'), apuracao_ref = %s "
        "WHERE id IN %s", [referencia, tuple(linhas.ids)])
    linhas.invalidate_recordset()


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_repasse")
class TestRepasseCorrecoes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.write({
            "gz_validar_agenda_profissional": False,
            "gz_habilitar_financeiro": True,
            "gz_repasse_momento": "executado",
        })
        cls.Linha = cls.env["gz.clinica.repasse.linha"]
        cls.Regra = cls.env["gz.clinica.repasse.regra"]
        cls.Item = cls.env["gz.clinica.consulta.procedimento"]

        def usuario(login, grupos):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "company_id": cls.empresa.id,
                "company_ids": [(6, 0, cls.empresa.ids)],
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id] + [
                    cls.env.ref(g).id for g in grupos])],
            })

        cls.u_med = usuario("med_fix_repasse", ["gz_clinica.group_medico"])
        cls.u_gestor = usuario("gestor_fix_repasse",
                               ["gz_clinica.group_gestor"])
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Correção Repasse (A-01)",
            "is_profissional_saude": True,
            "company_id": cls.empresa.id,
            "user_id": cls.u_med.id,
        })
        cls.outro_prof = cls.env["hr.employee"].create({
            "name": "Dr. Outro Correção Repasse (A-01)",
            "is_profissional_saude": True,
            "company_id": cls.empresa.id,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Correção Repasse (A-01)", "is_paciente": True})
        # Serviço SEM procedimento: a linha automática da finalização (T4)
        # não entra nestes testes.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta Correção Repasse (A-01)", "tipo": "medica"})

        def procedimento(nome, valor):
            produto = cls.env["product.product"].create({
                "name": nome, "type": "service", "list_price": valor})
            return cls.env["gz.clinica.procedimento"].create({
                "name": nome, "tipo": "medico", "valor": valor,
                "product_id": produto.id})

        cls.proc = procedimento("Eletro Correção (A-01)", 100.0)
        cls.proc2 = procedimento("Raio X Correção (A-01)", 200.0)

    # ------------------------------------------------------------------
    # Auxiliares
    # ------------------------------------------------------------------
    _gz_slot = 0

    def _consulta(self, prof=None):
        type(self)._gz_slot += 1
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": (prof or self.prof).id,
            "tipo_consulta_id": self.servico.id,
            "company_id": self.empresa.id,
            "data_hora": fields.Datetime.now() - timedelta(
                days=3, hours=type(self)._gz_slot),
            "estado": "em_atendimento",
        })

    def _item(self, consulta, proc=None, associado=35.0, particular=100.0,
              quantidade=1.0):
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
        self.assertTrue(consulta._gz_mudar_estado(
            "finalizada", {"hora_finalizacao": fields.Datetime.now()}))

    def _executado(self, proc=None, prof=None, **item):
        """Consulta finalizada com um procedimento: (item, linha viva)."""
        consulta = self._consulta(prof)
        linha_item = self._item(consulta, proc=proc, **item)
        self._finalizar(consulta)
        return linha_item, self._viva(linha_item)

    def _reabrir(self, consulta):
        self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Profissional lançado errado no atendimento",
        }).action_confirmar()
        self.assertEqual(consulta.estado, "em_atendimento")

    def _regra(self, prof=None, **vals):
        dados = {
            "profissional_id": (prof or self.prof).id,
            "modo": "fixo",
            "valor_fixo": 50.0,
            "vigencia_inicio": date(2020, 1, 1),
        }
        dados.update(vals)
        return self.Regra.create(dados)

    def _viva(self, item):
        """A linha normal que vale (no máximo uma: índice único)."""
        return self.Linha.search([
            ("consulta_procedimento_id", "=", item.id),
            ("tipo_linha", "=", "normal"), ("estado", "!=", "cancelado")])

    def _ajustes_vivos(self, linha):
        return linha.ajuste_ids.filtered(lambda a: a.estado != "cancelado")

    def _mes_atual(self):
        hoje = pytz.UTC.localize(fields.Datetime.now()).astimezone(
            self.empresa._gz_fuso()).date()
        return hoje.replace(day=1)

    def _faturar(self, consulta):
        consulta.action_gerar_fatura()
        fatura = consulta.fatura_id
        fatura.action_post()
        return fatura

    def _pagar(self, fatura):
        return self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fatura.ids,
        ).create({})._create_payments()

    def _desfazer(self, pagamento):
        pagamento.action_draft()
        pagamento.action_cancel()

    # ══════════════════════════════════════════════════════════════════
    # A-01 — vermelhos
    # ══════════════════════════════════════════════════════════════════
    def test_a01_qtd_1_para_3_previsto_vira_150(self):
        """Pendente: cancela e gera de novo — R$ 50 × 3 = R$ 150."""
        self.prof.gz_repasse_momento = "recebido"  # fatura em aberto
        self._regra(valor_fixo=50.0)
        item, original = self._executado(associado=40.0)
        self.assertEqual((original.estado, original.valor_repasse),
                         ("previsto", 50.0))

        item.with_user(self.u_med).quantidade = 3.0

        viva = self._viva(item)
        self.assertEqual(len(viva), 1)
        self.assertNotEqual(viva, original)
        self.assertEqual(original.estado, "cancelado")
        self.assertEqual(
            (viva.valor_repasse, viva.quantidade, viva.estado, viva.momento),
            (150.0, 3.0, "previsto", "recebido"))
        self.assertEqual(viva.regra_id, original.regra_id)
        self.assertFalse(viva.ajuste_ids, "pendente não gera ajuste")
        # Idempotente: gravar de novo não refaz nem duplica.
        item.write({"quantidade": 3.0})
        self.assertEqual(self._viva(item), viva)
        self.assertEqual(len(item.gz_repasse_linha_ids), 2)

    def test_a01_qtd_1_para_3_liberado_vira_150(self):
        self._regra(valor_fixo=50.0)
        item, original = self._executado()
        self.assertEqual(original.estado, "liberado")
        item.with_user(self.u_med).quantidade = 3.0
        viva = self._viva(item)
        self.assertEqual(original.estado, "cancelado")
        self.assertEqual((viva.valor_repasse, viva.estado), (150.0, "liberado"))

    def test_a01_qtd_1_para_3_apurado_gera_ajuste_de_100(self):
        """Apurado: o passado não se edita — ajuste de + R$ 100."""
        self._regra(valor_fixo=50.0)
        item, origem = self._executado()
        apurar_por_sql(origem)

        item.with_user(self.u_med).quantidade = 3.0

        self.assertEqual(self._viva(item), origem, "sem linha normal nova")
        self.assertEqual((origem.estado, origem.valor_repasse,
                          origem.quantidade), ("apurado", 50.0, 1.0))
        ajuste = origem.ajuste_ids
        self.assertEqual(len(ajuste), 1)
        self.assertEqual(
            (ajuste.tipo_linha, ajuste.valor_repasse, ajuste.estado),
            ("ajuste", 100.0, "liberado"))
        self.assertEqual(ajuste.profissional_id, self.prof)
        self.assertEqual(ajuste.competencia, self._mes_atual())
        self.assertIn("1 → 3", ajuste.motivo)
        self.assertEqual(origem.valor_liquido, 150.0)
        # Idempotente.
        item.write({"quantidade": 3.0})
        self.assertEqual(len(origem.ajuste_ids), 1)
        # Corrigir de novo (3 → 2) substitui o ajuste pendente, não soma.
        item.quantidade = 2.0
        self.assertEqual(
            self._ajustes_vivos(origem).mapped("valor_repasse"), [50.0])
        self.assertEqual(ajuste.estado, "cancelado")
        self.assertEqual(origem.valor_liquido, 100.0)

    def test_a01_troca_para_procedimento_sem_regra(self):
        """Sem regra para o novo: pendente cancela; apurado, ajuste −50."""
        self._regra(procedimento_id=self.proc.id, valor_fixo=50.0)
        item, pendente = self._executado()
        item.procedimento_id = self.proc2
        self.assertEqual(pendente.estado, "cancelado")
        self.assertFalse(self._viva(item))

        item2, apurada = self._executado()
        apurar_por_sql(apurada)
        item2.procedimento_id = self.proc2
        self.assertEqual(apurada.estado, "apurado")
        self.assertEqual(apurada.ajuste_ids.valor_repasse, -50.0)
        self.assertIn("procedimento trocado", apurada.ajuste_ids.motivo)
        self.assertEqual(apurada.valor_liquido, 0.0)

    def test_a01_troca_para_procedimento_com_outra_regra(self):
        """Regra do novo procedimento, vigente na data da execução."""
        self._regra(procedimento_id=self.proc.id, valor_fixo=50.0)
        regra2 = self._regra(
            procedimento_id=self.proc2.id, modo="percentual",
            percentual=40.0, base_percentual="tabela", valor_fixo=0.0)
        novo = {"procedimento_id": self.proc2.id, "valor_particular": 200.0}

        item, pendente = self._executado()
        item.write(novo)
        viva = self._viva(item)
        self.assertEqual(pendente.estado, "cancelado")
        self.assertEqual(viva.regra_id, regra2)
        self.assertEqual(
            (viva.procedimento_id, viva.modo, viva.valor_base,
             viva.valor_repasse), (self.proc2, "percentual", 200.0, 80.0))

        item2, apurada = self._executado()
        apurar_por_sql(apurada)
        item2.write(novo)
        self.assertEqual(apurada.ajuste_ids.valor_repasse, 30.0)
        self.assertEqual(apurada.valor_liquido, 80.0)

    def test_a01_profissional_trocado_na_reabertura(self):
        """O atendimento passa a outro profissional: zera para o anterior
        (cancelamento ou ajuste) e gera a linha do novo."""
        self._regra(valor_fixo=50.0)
        self._regra(prof=self.outro_prof, valor_fixo=70.0)

        item, pendente = self._executado()
        consulta = item.consulta_id
        self._reabrir(consulta)
        consulta.profissional_id = self.outro_prof
        self._finalizar(consulta)
        self.assertEqual(pendente.estado, "cancelado")
        nova = self._viva(item)
        self.assertEqual(
            (nova.profissional_id, nova.valor_repasse, nova.estado),
            (self.outro_prof, 70.0, "liberado"))

        item2, apurada = self._executado()
        consulta2 = item2.consulta_id
        apurar_por_sql(apurada)
        self._reabrir(consulta2)
        consulta2.profissional_id = self.outro_prof
        self._finalizar(consulta2)
        self.assertEqual(apurada.estado, "apurado")
        ajuste = apurada.ajuste_ids
        self.assertEqual((ajuste.profissional_id, ajuste.valor_repasse,
                          ajuste.estado), (self.prof, -50.0, "liberado"))
        self.assertEqual(apurada.valor_liquido, 0.0)
        # A linha do anterior sai do procedimento; a do novo nasce dele.
        self.assertFalse(apurada.consulta_procedimento_id)
        self.assertFalse(ajuste.consulta_procedimento_id)
        self.assertEqual(apurada.consulta_id, consulta2, "rastro mantido")
        nova2 = self._viva(item2)
        self.assertEqual((nova2.profissional_id, nova2.valor_repasse),
                         (self.outro_prof, 70.0))
        # Idempotente: finalizar de novo não mexe.
        item2._gz_repasse_sincronizar()
        self.assertEqual(self._viva(item2), nova2)
        self.assertEqual(len(apurada.ajuste_ids), 1)

    def test_a01_recebido_fatura_paga_de_novo_usa_a_quantidade_atual(self):
        """A rotina do recebido acerta o apurado pelo devido de HOJE.

        Antes, "fatura paga de novo" devolvia o valor congelado da linha
        (R$ 50), mesmo com a quantidade corrigida para 3 no meio do caminho.
        """
        self.prof.gz_repasse_momento = "recebido"
        self._regra(valor_fixo=50.0)
        item, linha = self._executado(associado=40.0)
        consulta = item.consulta_id
        fatura = self._faturar(consulta)
        pagamento = self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")
        apurar_por_sql(linha)
        # A cobrança é desfeita (pagamento devolvido, fatura cancelada): a
        # linha do procedimento volta a ser editável.
        self._desfazer(pagamento)
        fatura.button_draft()
        fatura.button_cancel()
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.valor_liquido, 0.0)

        item.quantidade = 3.0
        self.assertEqual(linha.valor_liquido, 0.0,
                         "fatura em aberto: nada devido ainda")

        self._pagar(self._faturar(consulta))
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "apurado")
        self.assertEqual(linha.valor_liquido, 150.0)

    # ══════════════════════════════════════════════════════════════════
    # A-01 — o que NÃO pode mudar
    # ══════════════════════════════════════════════════════════════════
    def test_a01_voucher_e_observacao_nao_refazem(self):
        """A base do percentual é o valor antes do voucher: aplicar o voucher
        depois não mexe no repasse — nem cria linha cancelada."""
        self._regra(modo="percentual", percentual=40.0,
                    base_percentual="cobrado", valor_fixo=0.0)
        item, linha = self._executado(associado=35.0)
        self.assertEqual(linha.valor_repasse, 14.0)
        recompensa = self.env["gz.clinica.recompensa"].create(
            {"name": "Recompensa Correção (A-01)", "pontos": 100})
        resgate = self.env["gz.clinica.resgate"].create({
            "paciente_id": self.paciente.id,
            "recompensa_id": recompensa.id, "pontos": 100})
        self.env["gz.clinica.resgate"].gz_aplicar_codigo(resgate.codigo, item)
        self.assertEqual(item.valor_associado, 0.0)
        item.observacao = "Paciente pediu recibo"
        self.assertEqual(self._viva(item), linha)
        self.assertEqual(item.gz_repasse_linha_ids, linha)
        self.assertEqual(linha.valor_repasse, 14.0)

    def test_a01_linha_acrescentada_com_preco_da_tabela_nao_deixa_lixo(self):
        """O `gz_clinica` congela o preço gravando campo a campo depois de
        criar: o repasse nasce uma vez, com os valores finais."""
        self._regra(modo="percentual", percentual=10.0,
                    base_percentual="tabela", valor_fixo=0.0)
        consulta = self._consulta()
        self._finalizar(consulta)
        item = self.Item.create({
            "consulta_id": consulta.id, "procedimento_id": self.proc2.id,
            "quantidade": 2.0})
        self.assertTrue(item.tipo_valor, "preço congelado pela fonte única")
        self.assertEqual(item.gz_repasse_linha_ids, self._viva(item))
        self.assertEqual(self._viva(item).valor_tabela,
                         item.total_particular)

    def test_a01_regra_editada_ou_arquivada_depois_nao_entra(self):
        """D9: as condições copiadas na linha valem para aquela execução —
        corrigir a quantidade não aplica a regra editada nem zera o
        repasse da regra arquivada."""
        regra = self._regra(valor_fixo=50.0)
        item, linha = self._executado()
        regra.valor_fixo = 90.0
        item.quantidade = 2.0
        self.assertEqual(self._viva(item).valor_repasse, 100.0)
        regra.active = False
        item.quantidade = 3.0
        self.assertEqual(self._viva(item).valor_repasse, 150.0)

    def test_a01_remover_procedimento_com_ajuste_apurado_zera_tudo(self):
        """Remover o procedimento devolve o que foi pago pela linha E pelo
        ajuste já apurado noutro repasse."""
        self._regra(valor_fixo=50.0)
        item, linha = self._executado()
        apurar_por_sql(linha)
        item.quantidade = 3.0
        apurar_por_sql(linha.ajuste_ids)   # o + 100 entrou noutro repasse
        self.assertEqual(linha.valor_liquido, 150.0)
        item.unlink()
        self.assertEqual(linha.valor_liquido, 0.0)

    # ══════════════════════════════════════════════════════════════════
    # A-02 — vermelhos: como GESTOR (ACL de escrita), nada muda à mão
    # ══════════════════════════════════════════════════════════════════
    def _linhas_fixture(self):
        """Uma linha em cada situação, do jeito que os testes da onda 2
        montam (sudo create: ninguém tem `create` na ACL)."""
        def linha(estado):
            return self.Linha.create({
                "company_id": self.empresa.id,
                "profissional_id": self.prof.id,
                "competencia": date(2026, 9, 1),
                "data_execucao": date(2026, 9, 10),
                "quantidade": 1.0, "valor_repasse": 50.0,
                "modo": "fixo", "valor_fixo": 50.0, "momento": "recebido",
                "estado": estado,
                "currency_id": self.empresa.currency_id.id,
            })
        return {e: linha(e) for e in ("previsto", "liberado", "apurado",
                                      "cancelado")}

    def test_a02_gestor_nao_muda_a_situacao_a_mao(self):
        linhas = self._linhas_fixture()
        proibidas = [
            ("apurado", {"estado": "liberado"}),   # pagaria em dobro
            ("apurado", {"estado": "cancelado"}),  # cancelaria o pago
            ("apurado", {"estado": "previsto"}),
            ("liberado", {"estado": "apurado", "apuracao_ref": "RPC"}),
            ("liberado", {"estado": "cancelado"}),
            ("liberado", {"estado": "previsto"}),
            ("previsto", {"estado": "liberado"}),
            ("previsto", {"estado": "cancelado"}),
            ("cancelado", {"estado": "liberado"}),
            ("apurado", {"apuracao_ref": "outra"}),
        ]
        for estado, vals in proibidas:
            linha = linhas[estado].with_user(self.u_gestor)
            with self.subTest(de=estado, vals=vals), \
                    self.assertRaisesRegex(UserError,
                                           "só muda pelo próprio sistema"):
                linha.write(vals)
        for estado, linha in linhas.items():
            self.assertEqual(linha.estado, estado)
        self.assertNotEqual(linhas["apurado"].apuracao_ref, "outra")

    def test_a02_chave_de_contexto_pelo_rpc_nao_abre_o_caminho(self):
        """O contexto o cliente manda pelo RPC; o `sudo`, não."""
        apurada = self._linhas_fixture()["apurado"]
        for caminho in ("conferencia", "apuracao", "soltar", "gerador"):
            with self.subTest(caminho=caminho), self.assertRaisesRegex(
                    UserError, "só muda pelo próprio sistema"):
                apurada.with_user(self.u_gestor).with_context(
                    **{CTX: caminho}).write({"estado": "liberado"})
        self.assertEqual(apurada.estado, "apurado")

    def test_a02_nem_o_superusuario_muda_sem_caminho(self):
        apurada = self._linhas_fixture()["apurado"]
        with self.assertRaisesRegex(UserError,
                                    "só muda pelo próprio sistema"):
            apurada.sudo().write({"estado": "liberado"})

    def test_a02_cada_caminho_so_faz_a_sua_transicao(self):
        """Código do servidor com o caminho errado também é recusado."""
        linhas = self._linhas_fixture()
        erradas = [
            ("liberado", "conferencia", {"estado": "apurado"}),
            ("apurado", "gerador", {"estado": "cancelado"}),
            ("apurado", "conferencia", {"estado": "previsto"}),
            ("previsto", "gerador", {"estado": "liberado"}),
            ("previsto", "soltar", {"estado": "liberado"}),
            ("liberado", "gerador", {"apuracao_ref": "X"}),
        ]
        for estado, caminho, vals in erradas:
            with self.subTest(de=estado, caminho=caminho), \
                    self.assertRaises(UserError):
                linhas[estado].with_context(**{CTX: caminho}).write(vals)
        for estado, linha in linhas.items():
            self.assertEqual(linha.estado, estado)

    # ══════════════════════════════════════════════════════════════════
    # A-02 — os caminhos legítimos continuam
    # ══════════════════════════════════════════════════════════════════
    def test_a02_caminhos_legitimos(self):
        linhas = self._linhas_fixture()
        conferencia = linhas["previsto"].with_context(**{CTX: "conferencia"})
        conferencia.estado = "liberado"
        self.assertEqual(linhas["previsto"].estado, "liberado")
        conferencia.estado = "previsto"
        self.assertEqual(linhas["previsto"].estado, "previsto")
        linhas["liberado"].with_context(**{CTX: "gerador"}).estado = \
            "cancelado"
        self.assertEqual(linhas["liberado"].estado, "cancelado")

    def test_a02_rotina_e_gerador_pelo_fluxo_real(self):
        """Rotina do recebido (previsto → liberado) e remoção do
        procedimento (→ cancelado) pelo caminho de verdade, sem sudo de
        quem clicou: quem paga a fatura e quem remove a linha é a recepção
        ou o médico."""
        self.prof.gz_repasse_momento = "recebido"
        self._regra(valor_fixo=50.0)
        item, linha = self._executado(associado=40.0)
        self.assertEqual(linha.estado, "previsto")
        self._pagar(self._faturar(item.consulta_id))
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")

        item2, linha2 = self._executado(associado=0.0)
        item2.with_user(self.u_gestor).unlink()
        self.assertEqual(linha2.estado, "cancelado")
