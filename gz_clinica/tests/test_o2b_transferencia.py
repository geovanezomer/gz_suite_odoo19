# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 2, tarefa O2B — a transferência de titularidade inteira
(C5, SEG-4, BUG-05, D7, S6).

* **Só o gestor** (ou o administrador do sistema) transfere — a recepção, direto, pelo assistente ou
  em `sudo` com marca forjada, é recusada; a recepção PREPARA ("Enviar ao gestor": o pedido "a
  conferir", com a tarefa) e o gestor conclui.
* **Motivo tipificado**: óbito com a certidão, separação com a declaração, "outro" com o texto do
  gestor; sem o anexo, recusa e nada muda.
* **O novo titular assina ANTES**: sem o termo assinado, recusa; com ele, o aceite do novo é
  "aceito" na mesma gravação (nunca "pendente" depois) — e o novo que cancela em seguida paga a multa
  da permanência que herdou (a transferência não reabre os 7 dias).
* **A UC vai junto** (o vínculo do novo titular passa a ser o da UC) e a tarefa "avisar a
  cooperativa" vai aos gestores.
* **Trocas e quarentena continuam** (BUG-05): contadas pela linhagem da família; a saída do antigo
  não gasta troca.
* **S6**: "o que vai acontecer" calculado no servidor.

Vermelho contra o main 64d70ca: a recepção transferia; o motivo não era exigido (o argumento nem
existia); o aceite do novo ficava "pendente"; a UC ficava no vínculo de quem saiu; trocas e
quarentena zeravam; o novo cancelava sem multa.

Rodar: --test-tags gz_o2b
"""
import base64

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase

UC = "777.091-30"
PDF = base64.b64encode(b"%PDF-1.4\n% termo assinado pelo novo titular\n")
CERTIDAO = base64.b64encode(b"%PDF-1.4\n% certidao de obito\n")
SO_GESTOR = "Transferir a titularidade é do gestor"


def _cpf(nove):
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


class _Transferencia(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa Transferência (o2b)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (o2b)", "convenio_id": cls.coop.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0,
            "trocas_max": 1, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 60})
        cls.recepcao = new_test_user(cls.env, login="o2b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="o2b_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o2b %02d" % (nome, self.n),
                                 vat=_cpf("5%02d66%04d" % (self.n, self.n)))

    def _familia(self, uc=UC, dependentes=2):
        type(self).n += 1
        uc = "%s-%d" % (uc, self.n)
        titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Ana Titular").id, "convenio_id": self.coop.id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(days=90)})
        titular.gz_registrar_aceite("presencial", "termo de teste o2b")
        deps = self.Vinculo.browse()
        for i in range(dependentes):
            deps |= self._dependente(titular, "Dep%d" % i)
        return titular, deps

    def _dependente(self, titular, nome):
        return self.Vinculo.create({
            "paciente_id": self._pessoa(nome).id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": titular.numero_identificacao})

    def _transferir(self, titular, novo, usuario=None, antigo_fica="sai", **dados):
        dados = dict({"motivo_tipo": "obito", "prova": CERTIDAO, "prova_nome": "certidao.pdf",
                      "termo_novo": PDF, "termo_novo_nome": "termo.pdf"}, **dados)
        return titular.with_user(usuario or self.gestor).gz_transferir_titularidade(
            novo.with_user(usuario or self.gestor), antigo_fica, dados.pop("motivo", "Falecimento"),
            **dados)

    def _nada_mudou(self, titular, novo):
        (titular | novo).invalidate_recordset()
        self.assertEqual(titular.tipo_titularidade, "titular")
        self.assertTrue(titular.ativo)
        self.assertEqual(novo.tipo_titularidade, "dependente")
        self.assertFalse(titular.evento_ids.filtered(lambda e: e.tipo == "transferencia"))


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bSoGestor(_Transferencia):
    """D7: só o gestor (ou o administrador) transfere — no modelo, antes do `sudo`."""

    def test_recepcao_transfere_direto_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            # a chamada de antes (sem os documentos): a recusa é pelo papel, antes de tudo
            titular.with_user(self.recepcao).gz_transferir_titularidade(
                deps[0], "sai", "Falecimento")
        self._nada_mudou(titular, deps[0])
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            self._transferir(titular, deps[0], usuario=self.recepcao)
        self._nada_mudou(titular, deps[0])

    def test_recepcao_pelo_assistente_recusa(self):
        titular, deps = self._familia()
        assistente = self.env["gz.clinica.contrato.transferir.wizard"].with_user(
            self.recepcao).create({"vinculo_id": titular.id, "novo_id": deps[0].id,
                                   "antigo_fica": "sai", "motivo_tipo": "obito",
                                   "motivo": "Falecimento", "prova": CERTIDAO, "termo_novo": PDF})
        self.assertFalse(assistente.gz_pode_transferir)
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            assistente.action_confirmar()
        self._nada_mudou(titular, deps[0])

    def test_recepcao_em_sudo_com_marca_forjada_recusa(self):
        """O balcão roda em `sudo` com o usuário da recepção: `env.su` não é o gestor."""
        titular, deps = self._familia()
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            titular.with_user(self.recepcao).sudo().with_context(
                gz_transferencia=True).gz_transferir_titularidade(deps[0], "sai", "x")
        self._nada_mudou(titular, deps[0])

    def test_gestor_transfere(self):
        titular, deps = self._familia()
        self._transferir(titular, deps[0])
        (titular | deps).invalidate_recordset()
        self.assertEqual(deps[0].tipo_titularidade, "titular")
        self.assertTrue(deps[0].ativo)
        self.assertFalse(titular.ativo)
        self.assertEqual(deps[1].titular_id, deps[0].paciente_id)


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bMotivoTipificado(_Transferencia):
    """D7: óbito com certidão, separação com declaração, "outro" só gestor com texto."""

    def test_obito_sem_certidao_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "certidão de óbito"):
            self._transferir(titular, deps[0], prova=False)
        self._nada_mudou(titular, deps[0])

    def test_separacao_sem_declaracao_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "declaração de separação"):
            self._transferir(titular, deps[0], antigo_fica="dependente", motivo_tipo="separacao",
                             prova=False)
        self._nada_mudou(titular, deps[0])

    def test_sem_motivo_tipificado_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "Escolha o motivo"):
            self._transferir(titular, deps[0], motivo_tipo=False)
        self._nada_mudou(titular, deps[0])

    def test_outro_so_com_texto_do_gestor(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "escreve por que transfere"):
            self._transferir(titular, deps[0], motivo_tipo="outro", prova=False, motivo="ok")
        self._nada_mudou(titular, deps[0])
        self._transferir(titular, deps[0], motivo_tipo="outro", prova=False,
                         motivo="Titular mudou para o exterior e o filho assume o contrato")
        deps[0].invalidate_recordset()
        self.assertEqual(deps[0].tipo_titularidade, "titular")
        evento = deps[0].evento_ids.filtered(lambda e: e.tipo == "transferencia")
        self.assertEqual(evento.gz_motivo_transferencia, "outro")
        self.assertIn("mudou para o exterior", evento.motivo)

    def test_obito_o_titular_nao_fica_como_dependente(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "No óbito, o titular sai"):
            self._transferir(titular, deps[0], antigo_fica="dependente")
        self._nada_mudou(titular, deps[0])

    def test_prova_fica_anexada_ao_vinculo_do_novo(self):
        titular, deps = self._familia()
        self._transferir(titular, deps[0])
        anexos = self.env["ir.attachment"].sudo().search([
            ("res_model", "=", "gz.clinica.paciente.convenio"), ("res_id", "=", deps[0].id),
            ("res_field", "=", False)])
        self.assertTrue(anexos.filtered(lambda a: "certidao.pdf" in a.name), anexos.mapped("name"))


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bNovoAssinaAntes(_Transferencia):
    """D7: o novo titular assina ANTES; o aceite dele nunca fica "pendente" depois do fato."""

    def test_sem_termo_do_novo_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "assina ANTES"):
            self._transferir(titular, deps[0], termo_novo=False)
        self._nada_mudou(titular, deps[0])

    def test_aceite_do_novo_ja_aceito_com_o_termo(self):
        titular, deps = self._familia()
        self._transferir(titular, deps[0])
        novo = deps[0]
        novo.invalidate_recordset()
        self.assertEqual(novo.aceite_estado, "aceito", "o aceite não fica pendente depois do fato")
        self.assertEqual(novo.aceite_metodo, "presencial")
        self.assertTrue(novo.sudo().aceite_documento)
        self.assertEqual(base64.b64decode(novo.sudo().aceite_documento), base64.b64decode(PDF))

    def test_novo_que_cancela_em_seguida_paga_a_multa_herdada(self):
        """A fuga: o dependente incluído ontem vira titular e cancela "nos 7 dias" — sem multa. A
        transferência não reabre a desistência: o contrato é o da família (90 dias)."""
        titular, deps = self._familia()
        self.assertEqual(titular.gz_calcular_multa()[0], 150.0, "o cenário precisa de multa")
        self._transferir(titular, deps[0])
        novo = deps[0]
        novo.invalidate_recordset()
        self.assertEqual(novo.gz_calcular_multa()[0], 150.0)
        cobrada = novo.with_user(self.gestor).gz_cancelar_contrato("Quer sair")
        self.assertEqual(cobrada, 150.0)


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bUcVaiJunto(_Transferencia):

    def test_uc_passa_ao_vinculo_do_novo_e_avisa_a_cooperativa(self):
        titular, deps = self._familia()
        uc = self.env["gz.clinica.uc"].create({"numero": "555.091-11",
                                               "cooperativa_id": self.coop.id})
        titular.sudo().with_context(gz_transferencia=self._marca()).write({"uc_id": uc.id})
        self.assertFalse(deps[0].uc_id, "o dependente não tinha a UC da lista")
        self._transferir(titular, deps[0])
        novo = deps[0]
        novo.invalidate_recordset()
        self.assertEqual(novo.uc_id, uc)
        self.assertEqual(novo.numero_identificacao, titular.numero_identificacao)
        self.assertEqual(novo.gz_uc_chave, titular.gz_uc_chave)
        atividades = self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", novo.paciente_id.id),
            ("summary", "ilike", "Avisar a cooperativa")])
        self.assertTrue(atividades)

    @staticmethod
    def _marca():
        from odoo.addons.gz_clinica.models.gz_marcas import MARCA
        return MARCA


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bTrocasNaoZeram(_Transferencia):
    """BUG-05: trocas e quarentena continuam contando depois da transferência."""

    def test_transferir_nao_zera_as_trocas(self):
        titular, deps = self._familia(dependentes=3)
        # a família gasta a única troca do plano: sai um, entra outro no lugar
        deps[2].write({"ativo": False})
        self._dependente(titular, "Entrou no lugar")
        self._transferir(titular, deps[0])
        novo = deps[0]
        # o novo titular tira alguém e põe outro: a segunda troca do período passa do limite
        deps[1].write({"ativo": False})
        with self.assertRaisesRegex(UserError, "substitui"):
            self._dependente(novo, "Segunda troca")

    def test_transferir_nao_zera_a_quarentena(self):
        titular, deps = self._familia(dependentes=2)
        deps[1].write({"ativo": False})
        self._transferir(titular, deps[0])
        with self.assertRaisesRegex(UserError, "só pode voltar a partir de"):
            deps[1].write({"titular_id": deps[0].paciente_id.id, "ativo": True})

    def test_saida_do_antigo_nao_gasta_troca(self):
        titular, deps = self._familia(dependentes=1)
        self._transferir(titular, deps[0])
        saida = titular.evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saida), 1, "quem sai na transferência sai (evento de exclusão)")
        self.assertTrue(saida.gz_sem_troca)
        entrou = self._dependente(deps[0], "Entra a mais")
        self.assertFalse(entrou.evento_ids.filtered(lambda e: e.tipo == "inclusao").eh_troca)

    def test_evento_guarda_o_titular_anterior(self):
        titular, deps = self._familia()
        antigo = titular.paciente_id
        self._transferir(titular, deps[0])
        eventos = (titular | deps).evento_ids.filtered(lambda e: e.tipo == "transferencia")
        self.assertEqual(len(eventos), 3)
        self.assertEqual(eventos.gz_titular_anterior_id, antigo)


@tagged("post_install", "-at_install", "gz_o2b")
class TestO2bPreparoEPopup(_Transferencia):
    """A recepção prepara ("a conferir", V4); o gestor conclui; S6 calculado no servidor."""

    @staticmethod
    def _marca():
        from odoo.addons.gz_clinica.models.gz_marcas import MARCA
        return MARCA

    def test_previa_s6_com_as_frases_do_dono(self):
        titular, deps = self._familia()
        texto = titular.with_user(self.recepcao).gz_transferencia_previa(deps[0], "sai")["texto"]
        for trecho in ("%s deixa de ser titular" % titular.paciente_id.name,
                       "%s assina antes" % deps[0].paciente_id.name,
                       "a conta de luz", "passa para o nome dele",
                       "as trocas e a quarentena continuam contando (não zeram)"):
            self.assertIn(trecho, texto)
        # dono, 24/11 19:09: plano sem quarentena — o texto fala só das trocas
        self.plano.with_context(gz_plano_sem_versao=self._marca()).write(
            {"quarentena_reinclusao_dias": 0})
        texto = titular.gz_transferencia_previa(deps[0], "sai")["texto"]
        self.assertIn("as trocas continuam contando (não zeram)", texto)
        self.assertNotIn("quarentena", texto)
        assistente = self.env["gz.clinica.contrato.transferir.wizard"].with_user(
            self.gestor).create({"vinculo_id": titular.id, "novo_id": deps[0].id,
                                 "antigo_fica": "sai", "motivo_tipo": "obito"})
        self.assertEqual(assistente.resumo, texto)
        # "Não" (fechar) não grava nada
        self._nada_mudou(titular, deps[0])

    def test_recepcao_envia_ao_gestor_e_o_gestor_conclui(self):
        titular, deps = self._familia()
        assistente = self.env["gz.clinica.contrato.transferir.wizard"].with_user(
            self.recepcao).create({"vinculo_id": titular.id, "novo_id": deps[0].id,
                                   "antigo_fica": "sai", "motivo_tipo": "obito",
                                   "motivo": "Falecimento", "prova": CERTIDAO, "termo_novo": PDF})
        assistente.action_enviar_gestor()
        pedido = self.env["gz.clinica.transferencia"].search([("vinculo_id", "=", titular.id)])
        self.assertEqual(pedido.estado, "a_conferir")
        self.assertTrue(pedido.activity_ids, "a tarefa vai ao gestor")
        self._nada_mudou(titular, deps[0])
        # a recepção não conclui o próprio pedido
        with self.assertRaises(AccessError):
            pedido.with_user(self.recepcao)._gz_concluir()
        with self.assertRaises(UserError):
            pedido.with_user(self.gestor).write({"motivo_tipo": "outro"})
        # o gestor abre a janela S6 a partir do pedido e diz "Sim"
        acao = pedido.with_user(self.gestor).action_gz_concluir()
        janela = self.env["gz.clinica.contrato.transferir.wizard"].with_user(
            self.gestor).with_context(acao["context"]).create({})
        self.assertIn("deixa de ser titular", janela.resumo)
        janela.action_confirmar()
        (titular | deps).invalidate_recordset()
        self.assertEqual(deps[0].tipo_titularidade, "titular")
        self.assertEqual(deps[0].aceite_estado, "aceito")
        self.assertEqual(pedido.estado, "concluida")
        self.assertFalse(pedido.activity_ids)
        with self.assertRaisesRegex(UserError, "já foi decidida"):
            pedido.with_user(self.gestor)._gz_concluir()

    def test_recepcao_nao_prepara_motivo_outro(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(AccessError, "só do gestor"):
            self.env["gz.clinica.transferencia"].with_user(self.recepcao)._gz_preparar(
                titular, deps[0], "sai", "outro", "Um motivo qualquer bem comprido", False, False,
                PDF, "t.pdf")
        self.assertFalse(self.env["gz.clinica.transferencia"].search(
            [("vinculo_id", "=", titular.id)]))

    def test_preparo_sem_certidao_recusa_e_nao_cria_pedido(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "certidão de óbito"):
            self.env["gz.clinica.transferencia"].with_user(self.recepcao)._gz_preparar(
                titular, deps[0], "sai", "obito", "", False, False, PDF, "t.pdf")
        self.assertFalse(self.env["gz.clinica.transferencia"].search(
            [("vinculo_id", "=", titular.id)]))

    def test_gestor_recusa_o_pedido_e_nada_muda(self):
        titular, deps = self._familia()
        pedido = self.env["gz.clinica.transferencia"].with_user(self.recepcao)._gz_preparar(
            titular, deps[0], "sai", "obito", "", CERTIDAO, "c.pdf", PDF, "t.pdf")
        pedido.with_user(self.gestor).action_gz_recusar()
        self.assertEqual(pedido.estado, "recusada")
        self._nada_mudou(titular, deps[0])

    def test_pedido_nao_nasce_por_create_direto(self):
        titular, deps = self._familia()
        with self.assertRaises(UserError):
            self.env["gz.clinica.transferencia"].sudo().create({
                "company_id": self.env.company.id, "vinculo_id": titular.id,
                "novo_id": deps[0].id, "antigo_fica": "sai", "motivo_tipo": "obito",
                "termo_novo": PDF})
