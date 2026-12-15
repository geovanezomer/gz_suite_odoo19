# -*- coding: utf-8 -*-
"""Testes da máquina de estados da consulta.

Complementa ``test_fluxo_consulta``, que cobre o caminho feliz. Aqui o
foco é o **caminho errado**: o que acontece quando alguém tenta uma
transição que não devia existir.

Motivação concreta. Antes de a máquina existir, quatro ações mudavam o
estado sem validar a origem:

* ``action_marcar_falta`` marcava ausência de paciente já atendido;
* ``action_reabrir`` devolvia para "agendada" uma consulta **finalizada**,
  que o próprio código declara imutável por CFM 1.821/2007;
* ``action_concluir_triagem`` aceitava qualquer origem;
* o cron de faltas atribuía o estado direto.

Cada teste abaixo corresponde a um desses buracos, ou a uma regra do mapa
``TRANSICOES`` que precisa continuar valendo.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_clinica --stop-after-init
"""
from datetime import date, datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tests import tagged

from odoo.addons.gz_clinica.models import consulta_estados as ce
from .comum import marca_do_servidor


@tagged('post_install', '-at_install')
class TestMaquinaEstados(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta Máquina (teste)", "tipo": "medica",
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Máquina", "is_paciente": True,
            "data_nascimento": date(1985, 3, 20),
        })
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dr. Máquina", "company_id": cls.company.id,
        })

    def _consulta(self, estado=None):
        """Consulta no estado pedido, percorrendo o fluxo de verdade.

        Não usa write direto: forçar o estado por baixo criaria registros
        que a máquina nunca produziria, e o teste passaria a verificar uma
        situação impossível.
        """
        c = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "tipo_consulta_id": self.tipo.id,
            "company_id": self.company.id,
        })
        if not estado or estado == "agendada":
            return c
        c.action_fazer_checkin()
        if estado == "sala_espera" and c.estado == "sala_espera":
            return c
        if c.estado == "sala_espera":
            c.action_chamar_para_triagem()
        if estado == "aguardando_triagem":
            return c
        c.action_iniciar_triagem()
        if estado == "em_triagem":
            return c
        c.action_concluir_triagem()
        if estado == "aguardando_medico":
            return c
        c.action_chamar_paciente()
        if estado == "em_atendimento":
            return c
        c.action_finalizar_atendimento()
        return c

    # ══════════════════════════════════════════════════════════════════
    # 1. O mapa é coerente
    # ══════════════════════════════════════════════════════════════════

    def test_todo_estado_do_selection_aparece_no_mapa(self):
        """Estado novo sem entrada no mapa não teria como ser alcançado."""
        consulta = self._consulta()
        estados = set(dict(consulta._fields["estado"].selection))
        destinos = set(ce.TRANSICOES)
        # 'finalizada' é destino, e não tem saída — está em IMUTAVEIS.
        self.assertFalse(
            estados - destinos,
            "Estados sem entrada em TRANSICOES: %s" % (estados - destinos))

    def test_toda_origem_do_mapa_existe(self):
        consulta = self._consulta()
        estados = set(dict(consulta._fields["estado"].selection))
        origens = {o for v in ce.TRANSICOES.values() for o in v}
        self.assertFalse(origens - estados)

    def test_todo_destino_tem_explicacao(self):
        """Mensagem genérica não ajuda quem está com o paciente na frente."""
        self.assertFalse(set(ce.TRANSICOES) - set(ce.EXPLICACAO))

    def test_retrocesso_nao_inclui_finalizada(self):
        self.assertNotIn("finalizada", ce.RETROCESSO)

    # ══════════════════════════════════════════════════════════════════
    # 2. Os quatro buracos que a máquina fechou
    # ══════════════════════════════════════════════════════════════════

    def test_nao_marca_falta_de_quem_foi_atendido(self):
        """Antes: duas linhas sem validação.

        O prontuário registrava ausência num atendimento que aconteceu.
        """
        c = self._consulta("em_atendimento")
        with self.assertRaises(UserError):
            c.action_marcar_falta()
        self.assertEqual(c.estado, "em_atendimento")

    def test_nao_marca_falta_de_consulta_finalizada(self):
        c = self._consulta("finalizada")
        with self.assertRaises(UserError):
            c.action_marcar_falta()
        self.assertEqual(c.estado, "finalizada")

    def test_assistente_nao_cancela_consulta_finalizada(self):
        """Atendimento finalizado é imutável (CFM 1.821/2007 e LGPD).

        A recusa vem da máquina de estados (o assistente delega a
        `gz_cancelar`), não de uma cópia da regra no assistente.
        """
        c = self._consulta("finalizada")
        wiz = self.env["gz.clinica.cancelar.consulta.wizard"].create(
            {"consulta_id": c.id, "motivo": "paciente_desmarcou"})
        with self.assertRaisesRegex(UserError, "já foi finalizada"):
            wiz.action_confirmar()
        self.assertEqual(c.estado, "finalizada")

    def test_reabrir_exige_motivo_que_explique(self):
        """'erro' ou 'ajuste' não explicam nada a quem ler daqui a anos."""
        c = self._consulta("finalizada")
        wiz = self.env["gz.clinica.consulta.reabrir.wizard"].create(
            {"consulta_id": c.id, "motivo": "ajuste"})
        with self.assertRaisesRegex(UserError, "15 caracteres"):
            wiz.action_confirmar()
        self.assertEqual(c.estado, "finalizada")

    def test_nao_reabre_consulta_finalizada(self):
        """O caso mais grave: ressuscitava registro imutável.

        O próprio action_confirmar_cancelamento já declarava a
        imutabilidade por CFM 1.821/2007 — e o reabrir a desmentia.
        """
        c = self._consulta("finalizada")
        with self.assertRaises(UserError) as ctx:
            c.action_reabrir()
        self.assertIn("1.821", str(ctx.exception))
        self.assertEqual(c.estado, "finalizada")

    def test_reabre_consulta_cancelada(self):
        c = self._consulta("sala_espera")
        c.action_confirmar_cancelamento()
        self.assertEqual(c.estado, "cancelada")
        c.action_reabrir()
        self.assertEqual(c.estado, "agendada")

    def test_reabre_consulta_com_falta(self):
        c = self._consulta("agendada")
        c.action_marcar_falta()
        c.action_reabrir()
        self.assertEqual(c.estado, "agendada")

    def test_nao_conclui_triagem_de_quem_nao_foi_triado(self):
        """Antes aceitava qualquer origem — dava para pular a triagem."""
        c = self._consulta("agendada")
        with self.assertRaises(UserError):
            c.action_concluir_triagem()
        self.assertEqual(c.estado, "agendada")

    # A rotina de falta é UMA só (`_cron_gz_marcar_faltas`, de hora em
    # hora, por filial e com tolerância). O cron diário antigo
    # (`cron_marcar_faltas_automaticas`) saiu no upgrade clínico.
    def test_cron_de_faltas_passa_pela_maquina(self):
        self.company.gz_falta_automatica = True
        c = self._consulta("agendada")
        # with_context: mover para o passado é o que o cron de faltas
        # pressupõe. A constraint de agendamento retroativo tem saída
        # justamente para escrita do sistema.
        c.with_context(gz_recompute_interno=marca_do_servidor()).data_hora = (
            datetime.now() - timedelta(hours=48))
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertEqual(c.estado, "falta")

    def test_cron_nao_marca_falta_de_quem_fez_checkin(self):
        self.company.gz_falta_automatica = True
        c = self._consulta("sala_espera")
        # with_context: mover para o passado é o que o cron de faltas
        # pressupõe. A constraint de agendamento retroativo tem saída
        # justamente para escrita do sistema.
        c.with_context(gz_recompute_interno=marca_do_servidor()).data_hora = (
            datetime.now() - timedelta(hours=48))
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertNotEqual(c.estado, "falta")

    # ══════════════════════════════════════════════════════════════════
    # 3. Imutabilidade do finalizado
    # ══════════════════════════════════════════════════════════════════

    def test_finalizada_nao_aceita_transicao_nenhuma(self):
        c = self._consulta("finalizada")
        for acao in ("action_marcar_falta", "action_reabrir",
                     "action_confirmar_cancelamento", "action_voltar_etapa"):
            with self.assertRaises(UserError, msg=acao):
                getattr(c, acao)()
        self.assertEqual(c.estado, "finalizada")

    def test_mensagem_de_imutavel_cita_a_norma(self):
        """Quem recebe a recusa precisa saber que não é limitação do sistema."""
        c = self._consulta("finalizada")
        with self.assertRaises(UserError) as ctx:
            c.action_reabrir()
        self.assertIn("imut", str(ctx.exception).lower())

    # ══════════════════════════════════════════════════════════════════
    # 4. Transições legítimas continuam funcionando
    # ══════════════════════════════════════════════════════════════════

    def test_fluxo_completo_continua_valido(self):
        c = self._consulta("finalizada")
        self.assertEqual(c.estado, "finalizada")
        self.assertTrue(c.hora_finalizacao)

    def test_cancela_antes_do_atendimento(self):
        for estado in ("agendada", "sala_espera", "aguardando_triagem",
                       "em_triagem", "aguardando_medico"):
            c = self._consulta(estado)
            c.action_confirmar_cancelamento()
            self.assertEqual(c.estado, "cancelada", estado)

    def test_nao_cancela_atendimento_em_curso(self):
        """Depois de iniciado, o que houve foi atendimento.

        Encerrar como cancelado apagaria o que foi feito — o desfecho tem
        de ser registrado pela finalização.
        """
        c = self._consulta("em_atendimento")
        with self.assertRaises(UserError):
            c.action_confirmar_cancelamento()

    def test_checkin_registra_a_hora(self):
        c = self._consulta("agendada")
        c.action_fazer_checkin()
        self.assertTrue(c.hora_checkin)

    def test_chamada_registra_a_hora(self):
        c = self._consulta("aguardando_medico")
        c.action_chamar_paciente()
        self.assertTrue(c.hora_chamada)

    # ══════════════════════════════════════════════════════════════════
    # 5. Repetição não é erro
    # ══════════════════════════════════════════════════════════════════

    def test_acao_repetida_nao_levanta(self):
        """Duplo clique, ou dois usuários na mesma tela.

        Recusar com erro assustaria sem motivo — o resultado desejado já
        aconteceu.
        """
        c = self._consulta("agendada")
        c.action_marcar_falta()
        c.action_marcar_falta()
        self.assertEqual(c.estado, "falta")

    def test_checkin_repetido_nao_levanta(self):
        c = self._consulta("agendada")
        c.action_fazer_checkin()
        estado = c.estado
        c.action_fazer_checkin()
        self.assertEqual(c.estado, estado)

    # ══════════════════════════════════════════════════════════════════
    # 6. Retrocesso
    # ══════════════════════════════════════════════════════════════════

    def test_volta_uma_etapa(self):
        c = self._consulta("em_atendimento")
        c.action_voltar_etapa()
        self.assertEqual(c.estado, "aguardando_medico")

    def test_volta_de_sala_espera_para_agendada(self):
        c = self._consulta("sala_espera")
        if c.estado != "sala_espera":
            self.skipTest("Tipo de consulta pula a sala de espera.")
        c.action_voltar_etapa()
        self.assertEqual(c.estado, "agendada")

    def test_nao_volta_de_agendada(self):
        c = self._consulta("agendada")
        with self.assertRaises(UserError) as ctx:
            c.action_voltar_etapa()
        self.assertIn("Reabrir", str(ctx.exception))

    def test_nao_volta_de_cancelada(self):
        """Cancelada se recupera pelo Reabrir, não pelo retrocesso."""
        c = self._consulta("agendada")
        c.action_confirmar_cancelamento()
        with self.assertRaises(UserError):
            c.action_voltar_etapa()

    # ══════════════════════════════════════════════════════════════════
    # 7. Mensagens úteis
    # ══════════════════════════════════════════════════════════════════

    def test_mensagem_diz_o_estado_atual_e_os_esperados(self):
        """Erro que só diz "inválido" faz o operador adivinhar."""
        c = self._consulta("agendada")
        with self.assertRaises(UserError) as ctx:
            c.action_concluir_triagem()
        texto = str(ctx.exception)
        self.assertIn("Agendada", texto)
        self.assertIn("Em Triagem", texto)

    def test_mensagem_explica_o_que_fazer(self):
        c = self._consulta("em_atendimento")
        with self.assertRaises(UserError) as ctx:
            c.action_confirmar_cancelamento()
        self.assertIn("desfecho", str(ctx.exception).lower())


# Upgrade clínico (T2): teste novo da rotina única de faltas, na classe com
# a etiqueta do upgrade (auditoria A-10) — a classe acima é anterior a ele.
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t2")
class TestMaquinaEstadosUpgrade(TransactionCase):

    def test_cron_antigo_de_faltas_saiu(self):
        """Duas rotinas marcavam falta, e a diária ignorava a filial."""
        self.assertNotIn("cron_marcar_faltas_automaticas",
                         dir(self.env["gz.clinica.consulta"]))
