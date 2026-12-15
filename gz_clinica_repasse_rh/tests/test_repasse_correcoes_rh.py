# -*- coding: utf-8 -*-
"""Ponte do RH: correções de dinheiro da auditoria final (13/10/2026).

Pelo caminho real — consulta finalizada, "Trazer produção", "Voltar ao
rascunho" —, o que a auditoria provou errado:

* **A-01** — o médico corrige a quantidade depois de a produção ter sido
  apurada: antes, nada mudava; agora nasce um ajuste, que entra no repasse
  seguinte;
* **A-02** — a situação da linha não muda à mão: o gestor (ACL de escrita)
  não solta nem cancela a linha apurada, e nem o servidor apura fora de um
  repasse do RH;
* **A-14** — soltar a linha apurada que já tinha ajuste pendente: o ajuste
  não fica para ser pago sozinho enquanto a origem volta a prevista.

Rodar: --test-tags gz_up_fix_repasse
"""
from datetime import date, datetime, time

import pytz

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

FUSO = "America/Sao_Paulo"
COMP = date(2026, 9, 1)
CTX = "gz_repasse_caminho"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_fix_repasse")
class TestRepasseCorrecoesRh(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.e1 = cls.env.company
        cls.e1.partner_id.tz = FUSO
        cls.e1.write({"gz_validar_agenda_profissional": False,
                      "gz_habilitar_financeiro": True,
                      "gz_repasse_momento": "executado"})
        cls.Repasse = cls.env["gz.repasse"]
        cls.Linha = cls.env["gz.clinica.repasse.linha"]

        def usuario(login, grupos):
            return cls.env["res.users"].create({
                "name": login, "login": login,
                "company_id": cls.e1.id,
                "company_ids": [(6, 0, cls.e1.ids)],
                "group_ids": [(6, 0, [cls.env.ref("base.group_user").id] + [
                    cls.env.ref(g).id for g in grupos])],
            })

        cls.u_rh = usuario("rh_fix_repasse", ["hr.group_hr_user"])
        cls.u_med = usuario("med_fix_repasse_rh", ["gz_clinica.group_medico"])
        cls.u_gestor = usuario("gestor_fix_repasse_rh",
                               ["gz_clinica.group_gestor"])
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dr. Correção Repasse RH", "company_id": cls.e1.id,
            "is_profissional_saude": True, "user_id": cls.u_med.id,
            "gz_modelo_repasse": "fixo", "gz_origem_quantidade": "clinica"})
        cls.env["gz.clinica.repasse.regra"].create({
            "profissional_id": cls.prof.id, "modo": "fixo",
            "valor_fixo": 30.0, "vigencia_inicio": date(2020, 1, 1)})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Correção RH", "is_paciente": True})
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta Correção RH", "tipo": "medica"})
        produto = cls.env["product.product"].create(
            {"name": "Eletro Correção RH", "type": "service",
             "list_price": 100.0})
        cls.proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletro Correção RH", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})

    # ------------------------------------------------------------------
    _gz_hora = 7

    def _executado(self, associado=35.0):
        """Consulta de 15/09/2026 finalizada: (item, linha de repasse)."""
        type(self)._gz_hora += 1
        local = pytz.timezone(FUSO).localize(
            datetime.combine(date(2026, 9, 15), time(type(self)._gz_hora)))
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.servico.id,
            "company_id": self.e1.id,
            "data_hora": local.astimezone(pytz.UTC).replace(tzinfo=None),
            "estado": "em_atendimento",
        })
        item = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.proc.id,
            "quantidade": 1.0, "valor_associado": associado,
            "valor_particular": 100.0, "valor_beneficio": 100.0 - associado,
            "tipo_valor": "valor_fixo"})
        consulta.action_finalizar_atendimento()
        linha = self.Linha.search([("consulta_procedimento_id", "=", item.id)])
        self.assertEqual((len(linha), linha.valor_repasse, linha.competencia),
                         (1, 30.0, COMP))
        return item, linha

    def _repasse(self, competencia=COMP):
        return self.Repasse.create({
            "employee_id": self.prof.id, "competencia": competencia,
            "company_id": self.e1.id})

    def _producao(self, repasse):
        return repasse.acrescimo_ids.filtered(
            lambda a: a.tipo == "producao_clinica")

    def _faturar(self, consulta):
        consulta.action_gerar_fatura()
        fatura = consulta.fatura_id
        fatura.action_post()
        return fatura

    def _pagar(self, fatura):
        return self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=fatura.ids,
        ).create({})._create_payments()

    # ══════════════════════════════════════════════════════════════════
    # A-01
    # ══════════════════════════════════════════════════════════════════
    def test_a01_quantidade_corrigida_depois_de_apurada_entra_no_seguinte(
            self):
        item, linha = self._executado()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh).action_apurar()
        self.assertEqual((linha.estado, linha.gz_repasse_id),
                         ("apurado", rep))

        item.with_user(self.u_med).quantidade = 3.0   # o médico corrige

        self.assertEqual((linha.estado, linha.gz_repasse_id),
                         ("apurado", rep), "o passado não se edita")
        ajuste = linha.ajuste_ids
        self.assertEqual((len(ajuste), ajuste.valor_repasse, ajuste.estado),
                         (1, 60.0, "liberado"))
        self.assertEqual(self._producao(rep).valor, 30.0)
        seguinte = self._repasse(ajuste.competencia)
        seguinte.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(ajuste.gz_repasse_id, seguinte)
        self.assertEqual(self._producao(seguinte).valor, 60.0)

    # ══════════════════════════════════════════════════════════════════
    # A-02
    # ══════════════════════════════════════════════════════════════════
    def test_a02_gestor_nao_solta_nem_cancela_a_linha_apurada(self):
        """Voltar apurado → liberado pelo RPC faria o próximo "Trazer
        produção" pagar de novo."""
        _item, linha = self._executado()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        for vals in ({"estado": "liberado", "gz_repasse_id": False},
                     {"estado": "cancelado", "gz_repasse_id": False},
                     {"gz_repasse_id": False},
                     {"estado": "liberado", "gz_repasse_id": False,
                      "apurado_em": False, "apuracao_ref": False}):
            with self.subTest(vals=vals), self.assertRaisesRegex(
                    UserError, "só muda pelo próprio sistema"):
                linha.with_user(self.u_gestor).with_context(
                    **{CTX: "soltar"}).write(vals)
        self.assertEqual((linha.estado, linha.gz_repasse_id),
                         ("apurado", rep))
        # E o próximo "Trazer produção" não traz nada de novo.
        res = rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(res["params"]["type"], "warning")
        self.assertEqual(self._producao(rep).valor, 30.0)

    def test_a02_apurada_so_dentro_de_um_repasse_do_rh(self):
        """Nem o código do servidor apura sem o repasse: a linha apurada
        sem repasse não seria paga por ninguém nem solta por nada."""
        _item, linha = self._executado()
        with self.assertRaisesRegex(UserError, "dentro de um repasse"):
            linha.with_context(**{CTX: "apuracao"}).write(
                {"estado": "apurado", "apuracao_ref": "sem repasse"})
        self.assertEqual(linha.estado, "liberado")

    def test_a02_caminhos_da_ponte_continuam(self):
        """Trazer apura com o repasse; voltar ao rascunho solta."""
        _item, linha = self._executado()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual((linha.estado, linha.gz_repasse_id),
                         ("apurado", rep))
        rep.with_user(self.u_rh).action_apurar()
        rep.with_user(self.u_rh).action_voltar_rascunho()
        self.assertEqual((linha.estado, linha.gz_repasse_id),
                         ("liberado", self.Repasse))

    # ══════════════════════════════════════════════════════════════════
    # A-14
    # ══════════════════════════════════════════════════════════════════
    def test_a14_soltar_com_ajuste_pendente_nao_paga_o_ajuste_sozinho(self):
        """Recebido: apurada, fatura desfeita (ajuste −30 pendente), repasse
        reaberto. Antes, a origem voltava a prevista e o −30 ficava
        liberado — o profissional pagava um repasse que não recebeu."""
        self.prof.gz_repasse_momento = "recebido"
        item, linha = self._executado(associado=40.0)
        self.assertEqual(linha.estado, "previsto")
        fatura = self._faturar(item.consulta_id)
        pagamento = self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        rep = self._repasse()
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        rep.with_user(self.u_rh).action_apurar()
        self.assertEqual(linha.estado, "apurado")
        pagamento.action_draft()
        pagamento.action_cancel()
        self.Linha._cron_gz_repasse_liberar()
        ajuste = linha.ajuste_ids
        self.assertEqual((ajuste.valor_repasse, ajuste.estado),
                         (-30.0, "liberado"))

        rep.with_user(self.u_rh).action_voltar_rascunho()

        self.assertEqual(ajuste.estado, "cancelado")
        self.assertEqual(linha.estado, "previsto", "fatura em aberto")
        self.Linha._cron_gz_repasse_liberar()
        self.assertFalse(self.Linha.search([
            ("profissional_id", "=", self.prof.id),
            ("estado", "=", "liberado")]), "nada a pagar sozinho")
        # Fatura paga de novo: a linha volta e o repasse a traz inteira.
        self._pagar(fatura)
        self.Linha._cron_gz_repasse_liberar()
        self.assertEqual(linha.estado, "liberado")
        rep.with_user(self.u_rh).action_gz_trazer_producao()
        self.assertEqual(self._producao(rep).valor, 30.0)
