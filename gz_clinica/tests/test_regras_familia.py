# -*- coding: utf-8 -*-
"""Regras da família no convênio — as situações que a recepção NÃO pode
conseguir fazer (26/09/2026). Rodar: --test-tags gz_regras_familia

Cada teste é uma situação real que já aconteceu, quase aconteceu, ou que
a tela permitiria sem a regra: o filho em duas famílias, o dependente que
fica no convênio depois que o titular saiu, o dependente que "cancela" o
contrato da família, o plano que muda depois de assinado.
"""
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .comum import GzClinicaTestCase, docs_da_transferencia


@tagged("post_install", "-at_install", "gz_regras_familia")
class TestRegrasFamilia(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Obra 2811 (F3.1): o aceite por código está congelado (o servidor recusa); os testes do
        # código congelado o descongelam até a remoção.
        cls.startClassPatcher(patch("odoo.addons.gz_clinica.models.aceite_contrato.ACEITE_POR_CODIGO_CONGELADO", False))
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop_a = cls.env["res.partner"].create({
            "name": "Cooperativa A (regras)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        cls.coop_b = cls.env["res.partner"].create({
            "name": "Cooperativa B (regras)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 30.0,
            "valor_dependente": 15.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família até 2 (regras)", "convenio_id": cls.coop_a.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "dependentes_max": 2, "trocas_max": 1,
            "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 180})

    def setUp(self):
        super().setUp()
        # obra 0811: o código do aceite vai ao celular do cadastro
        self.pai = self._gz_paciente("Pai (regras)", phone="48999990000")
        self.v_pai = self._titular(self.pai, self.coop_a)

    # ── auxiliares ────────────────────────────────────────────────────
    def _titular(self, pessoa, convenio, uc="UC-REGRAS"):
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": convenio.id,
            "numero_identificacao": uc,
            "data_adesao": self.hoje - relativedelta(months=3)})

    def _dep(self, pessoa, titular, convenio=None):
        return self.Vinculo.create({
            "paciente_id": pessoa.id,
            "convenio_id": (convenio or self.coop_a).id,
            "tipo_titularidade": "dependente", "titular_id": titular.id,
            "numero_identificacao": "UC-REGRAS"})

    # ══ Uma pessoa, uma família por convênio ══════════════════════════
    def test_mesma_pessoa_duas_vezes_no_mesmo_convenio_e_recusada(self):
        with self.assertRaisesRegex(ValidationError, "já tem vínculo ativo"):
            self._titular(self.pai, self.coop_a, "UC-OUTRA")

    def test_filho_nao_pode_estar_em_duas_familias(self):
        """O caso da troca de convênio do filho: pai e mãe separados,
        cada um tenta pôr o filho na própria família."""
        filho = self._gz_paciente("Filho (regras)")
        self._dep(filho, self.pai)
        mae = self._gz_paciente("Mãe (regras)")
        self._titular(mae, self.coop_a, "UC-MAE")
        with self.assertRaisesRegex(ValidationError, "já tem vínculo ativo"):
            self._dep(filho, mae)

    def test_mesma_pessoa_em_convenios_diferentes_pode(self):
        """Titular numa cooperativa, dependente em outra: famílias
        distintas, contas distintas."""
        mae = self._gz_paciente("Mãe B (regras)")
        self._titular(mae, self.coop_b, "UC-B")
        self.assertTrue(self._dep(self.pai, mae, self.coop_b).ativo)

    # ══ O dependente segue o titular ══════════════════════════════════
    def test_filho_nao_vai_para_convenio_em_que_o_pai_nao_esta(self):
        filho = self._gz_paciente("Filho sem pai em B (regras)")
        with self.assertRaisesRegex(ValidationError,
                                    "não tem vínculo ativo como TITULAR"):
            self._dep(filho, self.pai, self.coop_b)

    def test_titular_que_sai_leva_todos_os_dependentes(self):
        """O cancelamento que 'mantinha o dependente'."""
        filhos = self._dep(self._gz_paciente("F1 (regras)"), self.pai) | \
            self._dep(self._gz_paciente("F2 (regras)"), self.pai)
        self.v_pai.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(any(filhos.mapped("ativo")),
                         "Nenhum dependente fica ativo sem o titular")

    def test_titular_desativado_na_lista_tambem_leva_os_dependentes(self):
        filho = self._dep(self._gz_paciente("F lista (regras)"), self.pai)
        self.v_pai.ativo = False
        self.assertFalse(filho.ativo)

    def test_dependente_nao_volta_sozinho_depois_do_cancelamento(self):
        filho = self._dep(self._gz_paciente("F volta (regras)"), self.pai)
        self.v_pai.gz_cancelar_contrato("Encerrou")
        with self.assertRaisesRegex(ValidationError,
                                    "não tem vínculo ativo como TITULAR"):
            filho.ativo = True

    def test_dependente_de_um_dependente_e_recusado(self):
        filho = self._gz_paciente("Filho meio (regras)")
        self._dep(filho, self.pai)
        neto = self._gz_paciente("Neto (regras)")
        with self.assertRaisesRegex(ValidationError,
                                    "não tem vínculo ativo como TITULAR"):
            self._dep(neto, filho)

    # ══ Quem pode o quê ═══════════════════════════════════════════════
    def test_dependente_nao_cancela_o_contrato_da_familia(self):
        filho = self._dep(self._gz_paciente("F cancela (regras)"), self.pai)
        with self.assertRaisesRegex(UserError, "se cancela pelo titular"):
            filho.gz_cancelar_contrato("Tentativa")
        self.assertTrue(self.v_pai.ativo)

    def test_transferencia_parte_do_titular(self):
        filho = self._dep(self._gz_paciente("F transf (regras)"), self.pai)
        with self.assertRaisesRegex(UserError, "parte do titular"):
            filho.gz_transferir_titularidade(filho)

    def test_transferencia_so_para_dependente_ativo_da_familia(self):
        mae = self._gz_paciente("Mãe outra (regras)")
        self._titular(mae, self.coop_a, "UC-MAE2")
        da_outra = self._dep(self._gz_paciente("Filho da mãe (regras)"), mae)
        with self.assertRaisesRegex(UserError, "não é dependente ativo"):
            self.v_pai.gz_transferir_titularidade(da_outra)

    def test_transferencia_com_antigo_titular_ficando_como_dependente(self):
        """Separação: a mãe assume, o pai continua na família."""
        mae = self._dep(self._gz_paciente("Esposa (regras)"), self.pai)
        filho = self._dep(self._gz_paciente("Filho casal (regras)"), self.pai)
        self.v_pai.gz_transferir_titularidade(mae, "dependente", "Separação",
                                              **docs_da_transferencia("separacao"))
        self.assertEqual(mae.tipo_titularidade, "titular")
        self.assertEqual(filho.titular_id, mae.paciente_id)
        self.assertEqual(self.v_pai.tipo_titularidade, "dependente")
        self.assertEqual(self.v_pai.titular_id, mae.paciente_id)
        self.assertTrue(self.v_pai.ativo and filho.ativo and mae.ativo)

    # ══ Limites do plano ══════════════════════════════════════════════
    def test_limite_de_dependentes_do_plano(self):
        self._dep(self._gz_paciente("D1 (regras)"), self.pai)
        self._dep(self._gz_paciente("D2 (regras)"), self.pai)
        with self.assertRaisesRegex(UserError, "permite até 2"):
            self._dep(self._gz_paciente("D3 (regras)"), self.pai)

    def test_quem_saiu_nao_volta_antes_da_quarentena(self):
        pessoa = self._gz_paciente("Vaivém (regras)")
        v = self._dep(pessoa, self.pai)
        v.ativo = False
        with self.assertRaisesRegex(UserError, "só pode voltar a partir"):
            v.ativo = True

    def test_quarentena_diz_as_datas_no_dia_da_unidade(self):
        """A10 (levantamento de 11/11/2026): a saída registrada às 22h30 de Brasília (01h30 UTC
        do dia seguinte) aparecia na recusa com a data do dia SEGUINTE, e a volta também. As
        datas são as do dia da unidade. Vermelho contra 0020f21."""
        from datetime import datetime
        from freezegun import freeze_time
        self.env.company.partner_id.tz = "America/Sao_Paulo"
        pessoa = self._gz_paciente("Saiu à noite (regras)")
        v = self._dep(pessoa, self.pai)
        with freeze_time(datetime(2026, 11, 10, 1, 30)):     # 09/11 22h30 em Brasília
            v.ativo = False
        with freeze_time(datetime(2026, 11, 12, 15, 0)):
            with self.assertRaisesRegex(UserError, r"em 09/11/2026 e só pode voltar a partir de "
                                                   r"08/05/2027"):
                v.ativo = True

    # ══ O plano assinado não muda ═════════════════════════════════════
    def test_plano_com_associados_nao_muda_a_regra(self):
        with self.assertRaisesRegex(UserError, "já tem associados"):
            self.plano.permanencia_meses = 24

    def test_plano_com_associados_nao_se_exclui(self):
        with self.assertRaisesRegex(UserError, "não se exclui"):
            self.plano.unlink()

    def test_plano_sem_associados_muda_livremente(self):
        novo = self.env["gz.clinica.plano.comercial"].create({
            "name": "Rascunho (regras)", "convenio_id": self.coop_b.id,
            "vigencia_inicio": "2030-01-01", "permanencia_meses": 6})
        novo.permanencia_meses = 12
        self.assertEqual(novo.permanencia_meses, 12)

    def test_limites_do_plano_nao_podem_ser_negativos(self):
        with self.assertRaisesRegex(ValidationError, "negativos"):
            self.env["gz.clinica.plano.comercial"].create({
                "name": "Negativo (regras)", "convenio_id": self.coop_b.id,
                "vigencia_inicio": "2031-01-01", "dependentes_max": -1})

    def test_prazo_de_uso_nao_pode_ser_negativo(self):
        novo = self.env["gz.clinica.plano.comercial"].create({
            "name": "Prazo negativo (regras)", "convenio_id": self.coop_b.id,
            "vigencia_inicio": "2032-01-01"})
        with self.assertRaisesRegex(ValidationError, "não pode ser negativo"):
            self.env["gz.clinica.plano.prazo"].create({
                "plano_id": novo.id, "dias": -5, "descricao": "Exames"})

    # ══ Aceite do contrato ════════════════════════════════════════════
    def _enviar_codigo(self):
        with patch.object(type(self.v_pai), "_gz_enviar_codigo_aceite",
                          lambda *a, **k: True):
            self.v_pai.gz_enviar_codigo_aceite()

    def test_aceite_e_do_titular(self):
        filho = self._dep(self._gz_paciente("F aceite (regras)"), self.pai)
        with self.assertRaisesRegex(UserError, "aceito pelo titular"):
            filho.gz_registrar_aceite("presencial", "tentativa")

    def test_codigo_exige_telefone(self):
        sem_celular = self._titular(self._gz_paciente("Sem celular (regras)"), self.coop_b,
                                    "UC-SEM-CEL")
        with self.assertRaisesRegex(UserError, "não tem celular no cadastro"):
            sem_celular.gz_enviar_codigo_aceite()

    def test_confirmar_sem_codigo_enviado(self):
        with self.assertRaisesRegex(UserError, "Nenhum código"):
            self.v_pai.gz_confirmar_codigo_aceite("123456")

    def test_codigo_vencido(self):
        self._enviar_codigo()
        # Flush ANTES: o envio gravou pelo ORM (pendente); sem isto o
        # invalidate_recordset faz o flush depois e desfaz o UPDATE.
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE gz_clinica_paciente_convenio SET aceite_codigo_validade "
            "= now() - interval '1 hour' WHERE id = %s", (self.v_pai.id,))
        self.v_pai.invalidate_recordset()
        with self.assertRaisesRegex(UserError, "venceu"):
            self.v_pai.gz_confirmar_codigo_aceite("123456")

    def test_tentativas_esgotadas(self):
        self._enviar_codigo()
        # Flush ANTES: o envio gravou pelo ORM (pendente); sem isto o
        # invalidate_recordset faz o flush depois e desfaz o UPDATE.
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE gz_clinica_paciente_convenio SET "
            "aceite_codigo_tentativas = 5 WHERE id = %s", (self.v_pai.id,))
        self.v_pai.invalidate_recordset()
        with self.assertRaisesRegex(UserError, "Tentativas esgotadas"):
            self.v_pai.gz_confirmar_codigo_aceite("123456")

    # ══ UC e preços ═══════════════════════════════════════════════════
    def test_uc_de_outra_cooperativa_e_recusada(self):
        uc_b = self.env["gz.clinica.uc"].create(
            {"numero": "9.876.543-21", "cooperativa_id": self.coop_b.id})
        with self.assertRaisesRegex(ValidationError, "mas o vínculo é com"):
            self.v_pai.uc_id = uc_b

    def test_uc_sem_numero(self):
        with self.assertRaisesRegex(ValidationError, "nenhum dígito"):
            self.env["gz.clinica.uc"].create(
                {"numero": "sem número", "cooperativa_id": self.coop_a.id})

    def _procedimento(self, nome):
        produto = self.env["product.product"].create(
            {"name": nome, "type": "service", "list_price": 100.0})
        return self.env["gz.clinica.procedimento"].create({
            "name": nome, "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})

    def test_dois_precos_valendo_no_mesmo_periodo_sao_recusados(self):
        proc = self._procedimento("Proc preço (regras)")
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        Copart.create({"convenio_id": self.coop_a.id,
                       "procedimento_id": proc.id, "tipo_valor": "valor_fixo",
                       "valor_associado": 30.0})
        with self.assertRaisesRegex(ValidationError, "mesmo período"):
            Copart.create({"convenio_id": self.coop_a.id,
                           "procedimento_id": proc.id,
                           "tipo_valor": "valor_fixo", "valor_associado": 25.0})

    def test_precos_em_periodos_distintos_convivem(self):
        proc = self._procedimento("Proc histórico (regras)")
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        Copart.create({"convenio_id": self.coop_a.id,
                       "procedimento_id": proc.id, "tipo_valor": "valor_fixo",
                       "valor_associado": 30.0, "vigencia_fim": "2025-12-31"})
        nova = Copart.create({"convenio_id": self.coop_a.id,
                              "procedimento_id": proc.id,
                              "tipo_valor": "valor_fixo",
                              "valor_associado": 32.0,
                              "vigencia_inicio": "2026-01-01"})
        self.assertTrue(nova.exists())

    # ══ Só quem tem papel na clínica mexe no contrato (API) ════════════
    def test_usuario_sem_papel_nao_mexe_no_contrato_pela_api(self):
        """26/09/2026: os métodos são públicos (RPC). Sem a guarda,
        qualquer usuário interno registrava aceite ou cancelava contrato
        pela API, fora das telas."""
        estranho = self.env["res.users"].create({
            "name": "Sem papel (regras)", "login": "sem_papel_regras_t",
            "company_id": self.env.company.id,
            "company_ids": [(6, 0, [self.env.company.id])],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        filho = self._dep(self._gz_paciente("F api (regras)"), self.pai)
        v = self.v_pai.with_user(estranho)
        with self.assertRaises(AccessError):
            v.gz_registrar_aceite("presencial", "sem papel")
        with self.assertRaises(AccessError):
            v.gz_cancelar_contrato("sem papel")
        with self.assertRaises(AccessError):
            v.gz_transferir_titularidade(filho.with_user(estranho))
        self.assertTrue(self.v_pai.ativo)

    def test_recepcao_registra_o_aceite(self):
        recepcao = self.env["res.users"].create({
            "name": "Recepção (regras)", "login": "recepcao_regras_t",
            "company_id": self.env.company.id,
            "company_ids": [(6, 0, [self.env.company.id])],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_clinica.group_recepcao").id])]})
        self.v_pai.with_user(recepcao).gz_registrar_aceite(
            "presencial", "termo assinado no balcão")
        self.assertEqual(self.v_pai.aceite_estado, "aceito")

    # ══ Histórico não se apaga ════════════════════════════════════════
    def test_paciente_com_historico_de_convenio_nao_se_apaga(self):
        self.v_pai.gz_cancelar_contrato("Saiu")
        with self.assertRaises(UserError):
            self.pai.unlink()
