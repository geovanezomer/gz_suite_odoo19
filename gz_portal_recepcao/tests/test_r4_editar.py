# -*- coding: utf-8 -*-
"""R4 — o "Editar contrato" com a TROCA DE UC (F5, A4) e a EXCLUSÃO de dependente (POP-07), com os
termos REAIS e a PESSOA assinando no celular dela.

* troca de UC: foto da conta nova + "está no nome do titular" obrigatórias; vira aditivo; ao
  assinar, a família INTEIRA passa à UC nova, sem multa e sem reiniciar a permanência; o lembrete
  MANUAL "avise a cooperativa" aparece na área (R4c: sem atividade, sem e-mail); UC de outra
  família → "fale com o gestor";
  a UC que vira de outra família entre o envio e a assinatura → o efeito não se aplica e o gestor é
  avisado (nada pela metade);
* exclusão: o termo de exclusão que já existe; o dependente continua até o titular assinar; com
  permanência pendente dele (o ex-titular que ficou como dependente), a área não exclui.

Vermelhos: todos (na `r3` o campo da UC não existe no Editar, a exclusão não existe e a troca de UC
não tem efeito)."""
from markupsafe import escape as html_escape

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .comum import AREA
from .comum_r4 import UC_ATUAL, UC_NOVA, _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4TrocaUC(_R4, HttpCase):

    def test_troca_de_uc_de_ponta_a_ponta(self):
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        familia = vinculo | self._familia(vinculo)
        self.assertEqual(set(familia.mapped("numero_identificacao")), {UC_ATUAL})
        antes = (vinculo.data_adesao, vinculo.data_inicio_contrato, vinculo.gz_permanencia_ate,
                 vinculo.aceite_evidencia)
        multa = vinculo.gz_calcular_multa()
        html, revisao, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA,
                                                  conta_no_nome="1")
        for esperado in ('name="uc"', "Tirar foto da conta nova", "no nome do titular"):
            self.assertIn(esperado, html)
        for esperado in ("UC (conta de luz)", UC_ATUAL, UC_NOVA, "Trocar a conta de luz",
                         "sem multa e sem recomeçar a permanência", "avisar a cooperativa"):
            self.assertIn(esperado, revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertTrue(pedido.gz_rc_aditivo)
        self.assertTrue(pedido.foto_conta, "a foto da conta nova fica no pedido")
        aditivo = pedido._gz_termo_para_assinar()
        self.assertEqual(aditivo.gz_aditivo_dados["uc"], {"de": UC_ATUAL, "para": UC_NOVA})
        self.assertEqual(set(familia.mapped("numero_identificacao")), {UC_ATUAL},
                         "até a assinatura, vale a UC de hoje")
        mensagem = self._como_pessoa(trecho="corrigiu o seu contrato")
        self.assertIn("UC", mensagem)
        revisar = self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertIn(UC_NOVA, str(revisar["mudou"]))
        familia.invalidate_recordset()
        self.assertEqual(aditivo.efeito_estado, "executado", aditivo.efeito_mensagem)
        self.assertEqual(set(familia.mapped("numero_identificacao")), {UC_NOVA},
                         "a família inteira na UC nova")
        self.assertEqual((vinculo.data_adesao, vinculo.data_inicio_contrato,
                          vinculo.gz_permanencia_ate, vinculo.aceite_evidencia), antes,
                         "A4: nada recomeça")
        self.assertEqual(vinculo.gz_calcular_multa(), multa, "sem multa")
        self.assertEqual(pedido.estado, "concluida")
        # R4c: o aviso à cooperativa é MANUAL — nenhuma atividade, só o lembrete na área
        self.assertFalse(aditivo.activity_ids.filtered(lambda a: "cooperativa" in
                                                       (a.summary or "").lower()))
        self.assertFalse(pedido.activity_ids.filtered(lambda a: "cooperativa" in
                                                      (a.summary or "").lower()))
        self.assertEqual(pedido.gz_rc_coop_lembrete, "UC antiga %s → nova %s" % (UC_ATUAL, UC_NOVA))
        self._como(self.recep)
        lista = self.url_open(AREA)
        self.assertIn("Lembrete: avise a cooperativa — UC antiga %s → nova %s"
                      % (UC_ATUAL, UC_NOVA), lista.text)

    def test_uc_nova_exige_foto_e_conta_no_nome(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, revisao, _c = self._editar(vinculo, uc=UC_NOVA, conta_no_nome="1")
        self.assertIn("tire a foto da conta de luz nova", revisao.text)
        _h, revisao, _c = self._editar(vinculo, foto=True, uc=UC_NOVA)
        self.assertIn("Confirme que a conta de luz nova está no nome do titular", revisao.text)
        # o servidor exige de novo no ato (o POST da confirmação sem a foto)
        Editar = self.env["gz.recepcao.editar"]
        from odoo.addons.gz_portal_recepcao.models.ator import Ator
        ator = Ator(self.recep, self.unidade, self.unidade)
        form = Editar._gz_form(vinculo)
        resultado = Editar.with_user(self.recep).sudo()._gz_salvar(
            ator, vinculo, Editar._gz_versao(vinculo), dict(form["titular"], uc=UC_NOVA), [], [],
            None, "codigo-r4-sem-foto-0001", foto_conta=b"", conta_no_nome=True)
        self.assertFalse(resultado["ok"])
        self.assertIn("foto da conta de luz nova", resultado["erro"])
        self.assertFalse(self._pedido_do_vinculo(vinculo).filtered("gz_rc_aditivo"))

    def test_uc_de_outra_familia_fale_com_o_gestor(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        outro = self.env["res.partner"].create({"name": "Outro Titular R4", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": outro.id, "convenio_id": vinculo.convenio_id.id,
            "numero_identificacao": "987.654-321"})
        _h, revisao, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1")
        self.assertIn("Esta UC já tem um titular ativo. Se a pessoa anterior se mudou", revisao.text)
        self.assertNotIn("Outro Titular", revisao.text, "não revela de quem é")
        self.assertIsNone(confirmacao)

    def test_uc_que_vira_de_outra_familia_antes_da_assinatura_nao_aplica(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, _r, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        aditivo = pedido._gz_termo_para_assinar()
        # no meio do caminho, a UC nova é cadastrada para outra família (no Odoo)
        outro = self.env["res.partner"].create({"name": "Vizinho R4", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": outro.id, "convenio_id": vinculo.convenio_id.id,
            "numero_identificacao": UC_NOVA})
        self._como_pessoa(trecho="corrigiu o seu contrato")
        # obra 0811: o "efeito falhou" que este teste provoca de propósito não vai ao log como ERROR
        # (ele escondia um erro de verdade na contagem do log)
        with mute_logger("odoo.addons.gz_contratos.models.contrato"):
            self._assinar_como_pessoa(pedido, codigo_novo=True)
        vinculo.invalidate_recordset()
        self.assertEqual(aditivo.efeito_estado, "falhou")
        self.assertEqual(vinculo.numero_identificacao, UC_ATUAL, "nada pela metade")
        self.assertTrue(aditivo.activity_ids.filtered(
            lambda a: a.summary == "Contrato assinado: efeito pendente"))
        self.assertEqual(pedido.estado, "concluida")
        self._como(self.recep)
        self.assertIn("efeito pendente com o gestor", self.url_open(AREA + "?aba=resolvidos").text)


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4Exclusao(_R4, HttpCase):

    def _lia(self, vinculo):
        return self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")

    def test_exclusao_de_ponta_a_ponta(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._lia(vinculo)
        posicao = [d["vid"] for d in self.env["gz.recepcao.editar"]._gz_form(vinculo)[
            "dependentes"]].index(lia.id)
        html, revisao, confirmacao = self._editar(vinculo, ex={posicao: {"sai": "pedido_titular"}})
        self.assertIn("Tirar dependente: pedido do titular", html)  # O4A: glossário
        self.assertIn("a volta usa uma vaga de substituição", html)  # O4A: glossário
        for esperado in ("Saem do contrato:", "Lia", "Termo de exclusão:",
                         "quando o titular assinar o termo de exclusão"):
            self.assertIn(esperado, revisao.text)
        self.assertNotIn("O que muda (aditivo):", revisao.text)
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        self.assertTrue(pedido.gz_rc_exclusao)
        self.assertFalse(pedido.gz_rc_aditivo)
        termo = pedido._gz_termo_para_assinar()
        self.assertEqual(termo.tipo_id, self.env.ref("gz_contratos_clinica.tipo_termo_exclusao"))
        self.assertEqual(termo.dependente_vinculo_ids, lia)
        self.assertTrue(lia.ativo, "continua até o titular assinar")
        self.assertIn("Exclusão de dependente", self.url_open(
            AREA + "?aba=esperando&filtro=reassinatura").text)
        self._como_pessoa(trecho="corrigiu o seu contrato")
        revisar = self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertIn("saída de dependente", revisar["mudou_texto"])
        lia.invalidate_recordset()
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.assertFalse(lia.ativo, "saiu na assinatura")
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", lia.id), ("tipo", "=", "exclusao")])
        self.assertEqual(len(evento), 1)
        self.assertIn(termo.name, evento.motivo)
        exclusoes = self.env["gz.contrato"].search(
            [("dependente_vinculo_ids", "in", lia.ids),
             ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_exclusao").id)])
        self.assertEqual(exclusoes, termo, "sem um segundo termo de exclusão")
        self.assertEqual(pedido.estado, "concluida")
        self.assertFalse(pedido.lead_id, "não é venda")
        self._como(self.recep)
        self.assertIn("Exclusão assinada pelo titular", self.url_open(AREA + "?aba=resolvidos").text)

    def test_com_permanencia_do_dependente_a_area_nao_exclui(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._lia(vinculo)
        # o ex-titular que ficou como dependente leva o início do contrato dele (permanência)
        from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
        lia.plano_id.sudo().with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"permanencia_meses": 12})
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (lia.id,))
        lia.invalidate_recordset()
        self.assertTrue(lia.gz_permanencia_ate, "o plano do cenário tem permanência")
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        posicao = [d["vid"] for d in form["dependentes"]].index(lia.id)
        self.assertTrue(form["dependentes"][posicao]["bloqueio"], "multa ou permanência dele")
        html, revisao, confirmacao = self._editar(vinculo, ex={posicao: {"sai": "outro"}})
        # RA-1 (correção 2 da obra 0512): a frase única do núcleo, sem moldura própria
        self.assertIn(html_escape(lia._gz_recusa_saida()), html)
        self.assertNotIn("Para tirar do contrato: procure o gestor", html)
        self.assertIn("Procure o gestor da unidade", revisao.text)
        self.assertIsNone(confirmacao)
        self.assertTrue(lia.ativo)
        self.assertFalse(self._pedido_do_vinculo(vinculo).filtered("gz_rc_exclusao"))

    def test_motivo_forjado_recusado(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, revisao, confirmacao = self._editar(vinculo, ex={0: {"sai": "obito"}})
        self.assertIn("Escolha por que", revisao.text)
        self.assertIsNone(confirmacao)
