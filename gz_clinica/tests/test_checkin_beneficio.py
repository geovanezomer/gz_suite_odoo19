# -*- coding: utf-8 -*-
"""O semáforo do benefício e a fatura pendente.

**Os dois achados P1 da varredura da Recepção**, ambos corrigidos em
30/08/2026:

1. `action_fazer_checkin` não conferia vínculo, carteirinha nem UC. O
   associado com carteirinha vencida passava, era atendido, e a
   divergência aparecia na cobrança — quando já não dava para resolver.

2. `action_finalizar_atendimento` não tocava em faturamento. A cobrança
   dependia de alguém LEMBRAR de gerar a fatura, e procedimento
   executado sem cobrança é perda silenciosa: ninguém reclama de não
   ter sido cobrado.

**Bloquear é configurável, e o padrão é avisar** — urgência não pode
parar por cadastro, e trava rígida é contornada por fora do sistema.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError


@tagged("post_install", "-at_install", "gz_checkin_beneficio")
class TestCheckinBeneficio(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        cls.empresa.gz_checkin_bloqueia_sem_beneficio = False

        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop Checkin (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0, "valor_dependente": 36.0,
        })
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Checkin (teste)"})
        # Serviço PRÓPRIO, sem procedimento (T4, 12/10/2026): finalizar
        # lança o procedimento do serviço, e um serviço qualquer da base
        # (`search([], limit=1)`) que tivesse procedimento poria uma linha
        # com valor nas consultas destes testes.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Tipo Checkin (teste)"})

    def _hoje(self):
        """Hoje no fuso da FILIAL: o semáforo julga a data local da
        consulta (integrador da onda 1, A8). `fields.Date.today()` é a data
        UTC — das 21h à meia-noite de Brasília já é o dia seguinte, e os
        testes de "venceu ontem"/"vence em 15 dias" erravam por um dia."""
        return self.env["gz.clinica.convenio.coparticipacao"]._gz_hoje_local()

    def _paciente(self, nome="Paciente Checkin (teste)"):
        return self.env["res.partner"].create(
            {"name": nome, "is_paciente": True, "data_nascimento": "1985-01-01"})

    def _vincular(self, paciente, validade=None, ativo=True, uc=None):
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id,
            "convenio_id": self.convenio.id,
            "numero_identificacao": "12345",
            "uc_id": uc.id if uc else False,
            "data_validade": validade,
            "ativo": ativo,
        })

    def _consulta(self, paciente, estado="agendada"):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": estado,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })

    # ══════════════════════════════════════════════════════════════════
    # Semáforo
    # ══════════════════════════════════════════════════════════════════
    def test_vinculo_ativo_e_valido(self):
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=200))
        self.assertEqual(
            self._consulta(p).gz_beneficio_situacao, "valido")

    def test_carteirinha_vencida_e_vermelho(self):
        """A regressão exata. Falha contra o código antigo.

        Antes, esta consulta passava pelo check-in sem nenhum sinal.
        """
        p = self._paciente()
        self._vincular(p, validade=self._hoje() - timedelta(days=1))
        consulta = self._consulta(p)
        self.assertEqual(consulta.gz_beneficio_situacao, "sem_beneficio")
        self.assertIn("venceu", consulta.gz_beneficio_motivo)

    def test_vinculo_inativo_e_vermelho(self):
        p = self._paciente()
        self._vincular(p, ativo=False)
        self.assertEqual(
            self._consulta(p).gz_beneficio_situacao, "sem_beneficio")

    def test_vence_em_breve_e_amarelo(self):
        """Amarelo, não vermelho: ainda é válida hoje.

        Travar aqui seria recusar quem tem direito.
        """
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=15))
        consulta = self._consulta(p)
        self.assertEqual(consulta.gz_beneficio_situacao, "conferir")
        self.assertIn("15", consulta.gz_beneficio_motivo)

    def test_sem_convenio_e_particular(self):
        """Sem vínculo não é "sem benefício" — é particular.

        A diferença importa: um é problema de cadastro, o outro é uma
        escolha legítima do paciente.
        """
        consulta = self._consulta(self._paciente())
        self.assertEqual(consulta.gz_beneficio_situacao, "particular")

    def test_uc_com_divergencia_e_amarelo(self):
        """A cooperativa cobra mais gente do que está cadastrada.

        Não impede o atendimento — mas é o momento certo de perguntar,
        porque o associado está na frente.
        """
        uc = self.env["gz.clinica.uc"].create({
            "numero": "3.249.091-84", "cooperativa_id": self.convenio.id,
            "valor_remessa": 72.0, "competencia_remessa": "07/2026",
        })
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=200),
                       uc=uc)
        uc.invalidate_recordset()
        self.assertEqual(uc.conferencia, "faltam")
        consulta = self._consulta(p)
        self.assertEqual(consulta.gz_beneficio_situacao, "conferir")

    def test_situacao_e_da_data_da_consulta(self):
        """Reprocessar atendimento de ontem devolve a situação de ontem.

        Senão o histórico muda quando a carteirinha vence.
        """
        p = self._paciente()
        # Validade venceu ONTEM, e a consulta é de 60 dias atrás: na
        # data dela faltavam 59 dias — bem fora da faixa de alerta,
        # que é de 30.
        #
        # A primeira versão usava validade de 5 dias atrás, e na data
        # da consulta faltavam 25: DENTRO do alerta, e a situação vinha
        # 'conferir' em vez de 'valido'. O modelo estava certo; o dado
        # do teste é que não separava os dois casos.
        self._vincular(p, validade=self._hoje() - timedelta(days=1))
        # **Cria no presente e recua o SQL.**
        #
        # O modelo recusa agendar no passado — regra correta: ninguém
        # marca consulta para ontem. Mas o histórico REAL tem consultas
        # antigas, e é isso que o teste precisa simular.
        antiga = self.env["gz.clinica.consulta"].create({
            "paciente_id": p.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now() + timedelta(hours=1),
            "company_id": self.empresa.id,
        })
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=60), antiga.id))
        antiga.invalidate_recordset()
        self.assertEqual(antiga.gz_beneficio_situacao, "valido")

    # ══════════════════════════════════════════════════════════════════
    # Bloqueio configurável
    # ══════════════════════════════════════════════════════════════════
    def test_por_padrao_nao_bloqueia(self):
        """Urgência não para por cadastro.

        E trava rígida é contornada por fora do sistema — pior que não
        ter.
        """
        p = self._paciente()
        self._vincular(p, ativo=False)
        consulta = self._consulta(p)
        consulta.action_fazer_checkin()
        self.assertEqual(consulta.estado, "sala_espera")

    def test_com_bloqueio_ativo_recusa(self):
        self.empresa.gz_checkin_bloqueia_sem_beneficio = True
        p = self._paciente()
        self._vincular(p, ativo=False)
        consulta = self._consulta(p)
        with self.assertRaises(UserError):
            consulta.action_fazer_checkin()
        self.assertNotEqual(consulta.estado, "sala_espera")
        self.empresa.gz_checkin_bloqueia_sem_beneficio = False

    def test_bloqueio_nao_pega_o_amarelo(self):
        """Carteirinha que vence em 20 dias ainda é válida hoje."""
        self.empresa.gz_checkin_bloqueia_sem_beneficio = True
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=20))
        consulta = self._consulta(p)
        consulta.action_fazer_checkin()
        self.assertEqual(consulta.estado, "sala_espera")
        self.empresa.gz_checkin_bloqueia_sem_beneficio = False

    def test_alerta_vai_para_o_chatter(self):
        """Quem revisa depois precisa saber que houve alerta e que
        alguém decidiu seguir."""
        p = self._paciente()
        self._vincular(p, ativo=False)
        consulta = self._consulta(p)
        antes = len(consulta.message_ids)
        consulta.action_fazer_checkin()
        self.assertGreater(len(consulta.message_ids), antes)

    # ══════════════════════════════════════════════════════════════════
    # Fatura pendente
    # ══════════════════════════════════════════════════════════════════
    def _com_procedimento(self, paciente):
        produto = self.env["product.product"].create({
            "name": "Eletro Checkin (teste)", "type": "service",
            "list_price": 100.0,
        })
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Eletro Checkin", "tipo": "medico",
            "valor": 100.0, "product_id": produto.id,
        })
        consulta = self._consulta(paciente, estado="em_atendimento")
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id,
        })
        return consulta

    def test_finalizar_com_valor_marca_pendente(self):
        """A segunda regressão. Antes, nada avisava."""
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=200))
        consulta = self._com_procedimento(p)
        consulta.action_finalizar_atendimento()
        consulta.invalidate_recordset(["gz_fatura_pendente"])
        self.assertTrue(consulta.gz_fatura_pendente)

    def test_faturada_deixa_de_ser_pendente(self):
        p = self._paciente()
        self._vincular(p, validade=self._hoje() + timedelta(days=200))
        consulta = self._com_procedimento(p)
        consulta.action_finalizar_atendimento()
        consulta.action_gerar_fatura()
        consulta.invalidate_recordset(["gz_fatura_pendente"])
        self.assertFalse(consulta.gz_fatura_pendente)

    def test_isento_nao_e_pendente(self):
        p = self._paciente()
        consulta = self._com_procedimento(p)
        consulta.isento_fatura = True
        consulta.action_finalizar_atendimento()
        consulta.invalidate_recordset(["gz_fatura_pendente"])
        self.assertFalse(consulta.gz_fatura_pendente)

    def test_sem_valor_nao_e_pendente(self):
        """Tudo incluído no convênio: não há o que cobrar."""
        p = self._paciente()
        consulta = self._consulta(p, estado="em_atendimento")
        consulta.action_finalizar_atendimento()
        consulta.invalidate_recordset(["gz_fatura_pendente"])
        self.assertFalse(consulta.gz_fatura_pendente)

    # ══════════════════════════════════════════════════════════════════
    # Receber
    # ══════════════════════════════════════════════════════════════════
    def test_receber_sem_fatura_recusa(self):
        consulta = self._consulta(self._paciente())
        with self.assertRaises(UserError):
            consulta.action_gz_receber()

    def test_receber_com_fatura_em_rascunho_recusa(self):
        """O documento fiscal precisa existir quando o dinheiro entra."""
        p = self._paciente()
        consulta = self._com_procedimento(p)
        consulta.action_gerar_fatura()
        with self.assertRaises(UserError):
            consulta.action_gz_receber()

    def test_receber_abre_o_registro_de_pagamento(self):
        """Fluxo normal do `account`: a recepcionista escolhe dinheiro,
        PIX ou cartão. O botão só encurta o caminho."""
        p = self._paciente()
        consulta = self._com_procedimento(p)
        consulta.action_gerar_fatura()
        consulta.fatura_id.action_post()
        acao = consulta.action_gz_receber()
        self.assertEqual(acao["res_model"], "account.payment.register")
        self.assertEqual(acao["context"]["active_ids"], consulta.fatura_id.ids)

    # ══════════════════════════════════════════════════════════════════
    def test_procedimento_pode_exigir_autorizacao(self):
        """Decidido em 30/08: a exigência é do ATO, não do atendimento.

        Marcada uma vez no cadastro, vale para todo paciente e todo
        profissional.
        """
        produto = self.env["product.product"].create({
            "name": "Extração (teste)", "type": "service",
            "list_price": 300.0,
        })
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Extração", "tipo": "odontologico",
            "valor": 300.0, "product_id": produto.id,
            "exige_autorizacao": True,
        })
        self.assertTrue(proc.exige_autorizacao)
