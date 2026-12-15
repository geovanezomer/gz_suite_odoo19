# -*- coding: utf-8 -*-
"""Programa de indicação — pontos, resgate e antifraude.

**O que os módulos de mercado erram, e que estes testes fixam:**

Os quatro módulos de afiliados examinados creditam **no cadastro**.
Cadastro que não vira paciente é custo, não resultado — e é exatamente
o que alguém explora ao descobrir que ganha ponto por digitar nomes.

`test_credito_so_na_confirmacao` fecha isso.

**A propriedade mais delicada** está em `test_nao_credita_duas_vezes`:
programa de pontos é onde alguém testa salvar o formulário duas vezes,
e sem idempotência a clínica paga dobrado.

**E a mais estrutural** em `test_extrato_nao_pode_ser_editado`: saldo é
derivado, nunca gravado. Extrato editável não vale como extrato — e
quando o titular reclamar que tinha mais pontos, a resposta precisa
estar na tela dele.
"""
from psycopg2.errors import UniqueViolation as IntegrityError

from odoo import fields
from odoo.tools import mute_logger
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_referral")
class TestPontos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({
            "gz_referral_ativo": True,
            "gz_referral_validade_meses": 12,
        })
        cls.Mov = cls.env["gz.clinica.ponto.movimento"]
        cls.Indicacao = cls.env["gz.clinica.indicacao"]
        cls.Evento = cls.env["gz.clinica.referral.evento"]
        cls.titular = cls._paciente("Titular")
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]

    @classmethod
    def _paciente(cls, nome):
        return cls.env["res.partner"].create({
            "name": nome, "is_paciente": True,
            "company_id": cls.env.company.id})

    def _indicacao(self, indicado=None, tipo="dependente"):
        return self.Indicacao.create({
            "indicador_id": self.titular.id,
            "indicado_id": (indicado or self._paciente("Indicado")).id,
            "tipo": tipo,
        })

    # ── Crédito ───────────────────────────────────────────────────────

    def test_credito_so_na_confirmacao(self):
        """**O que os módulos de mercado erram.**

        Creditar no cadastro é pagar por promessa. Aqui o ponto entra
        quando a recepção confirma que a pessoa virou paciente.
        """
        indicacao = self._indicacao()
        self.assertEqual(
            self.titular.gz_pontos_saldo, 0,
            "Registrar a indicação não pode creditar — só confirmar.")
        indicacao.action_confirmar()
        self.titular.invalidate_recordset()
        self.assertGreater(self.titular.gz_pontos_saldo, 0)

    def test_nao_credita_duas_vezes(self):
        """Programa de pontos é onde alguém testa salvar duas vezes."""
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        self.titular.invalidate_recordset()
        primeiro = self.titular.gz_pontos_saldo
        indicacao.action_confirmar()
        self.titular.invalidate_recordset()
        self.assertEqual(
            self.titular.gz_pontos_saldo, primeiro,
            "Confirmar de novo não pode creditar de novo.")

    def test_programa_desligado_nao_credita(self):
        """A chave geral — a resposta enquanto o jurídico não decide."""
        self.company.gz_referral_ativo = False
        self._indicacao().action_confirmar()
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, 0)

    def test_sem_evento_vigente_nao_inventa_valor(self):
        """Creditar ponto que ninguém configurou é criar passivo sem
        decisão."""
        # Desativa em vez de encerrar a vigência ontem.
        #
        # A constraint `_check_vigencia` recusa fim anterior ao início,
        # e o evento padrão começa na data de instalação — encerrá-lo
        # "ontem" cai exatamente nisso.
        #
        # `active=False` é o que a clínica faria de verdade para
        # suspender um evento, e produz o mesmo cenário: nenhum evento
        # vigente para creditar.
        self.Evento.search([("codigo", "=", "dependente")]).write(
            {"active": False})
        self._indicacao().action_confirmar()
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, 0)

    def test_valor_vem_da_tabela_nao_do_codigo(self):
        """Alterar na tela muda o crédito, sem deploy."""
        evento = self.Evento.search(
            [("codigo", "=", "dependente")], limit=1)
        evento.pontos = 999
        self._indicacao().action_confirmar()
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, 999)

    def test_limite_por_indicador_e_respeitado(self):
        """Protege contra quem cadastra vinte 'dependentes' que nunca
        aparecem — e o limite é mais honesto que auditar depois."""
        evento = self.Evento.search(
            [("codigo", "=", "dependente")], limit=1)
        evento.limite_por_indicador = 2
        for i in range(3):
            self._indicacao(self._paciente("Dep %s" % i)).action_confirmar()
        self.titular.invalidate_recordset()
        self.assertEqual(
            self.titular.gz_pontos_saldo, evento.pontos * 2,
            "O terceiro não pode creditar.")

    def test_nao_indica_a_si_mesmo(self):
        """Primeiro teste que alguém faz num programa de pontos."""
        with self.assertRaises(ValidationError):
            self.Indicacao.create({
                "indicador_id": self.titular.id,
                "indicado_id": self.titular.id,
                "tipo": "externo"})

    def test_mesma_pessoa_nao_e_indicada_duas_vezes(self):
        """Senão dois titulares reivindicariam a mesma.

        `savepoint` + `flush`: a constraint é do BANCO
        (`models.Constraint`), e a violação só acontece no flush — não
        no `create`, que apenas põe na fila do ORM.

        Sem o savepoint, a transação fica quebrada e todo teste
        seguinte da classe falha em cascata. Foi o que aconteceu: um
        teste correto derrubou os vizinhos.
        """
        indicado = self._paciente("Disputado")
        self._indicacao(indicado)
        outro = self._paciente("Outro titular")
        with self.assertRaises(IntegrityError):
            with mute_logger("odoo.sql_db"):
                with self.env.cr.savepoint():
                    self.Indicacao.create({
                        "indicador_id": outro.id,
                        "indicado_id": indicado.id,
                        "tipo": "externo"})
                    self.env.flush_all()

    # ── Validade ──────────────────────────────────────────────────────

    def test_validade_e_gravada_na_emissao(self):
        """Encurtar a política depois não pode confiscar o que já foi
        dado."""
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        movimento = indicacao.movimento_ids[0]
        esperado = fields.Date.add(
            fields.Date.context_today(self.Mov), months=12)
        self.assertEqual(movimento.valido_ate, esperado)

        self.company.gz_referral_validade_meses = 1
        movimento.invalidate_recordset()
        self.assertEqual(
            movimento.valido_ate, esperado,
            "Mudar a política não altera ponto já emitido.")

    def test_pontos_vencidos_expiram_no_cron(self):
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        movimento = indicacao.movimento_ids[0]
        self.env.cr.execute(
            "UPDATE gz_clinica_ponto_movimento SET valido_ate = %s "
            "WHERE id = %s",
            (fields.Date.subtract(
                fields.Date.context_today(self.Mov), days=1), movimento.id))
        movimento.invalidate_recordset()
        self.env["res.partner"]._cron_gz_expirar_pontos()
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, 0)

    # ── Extrato ───────────────────────────────────────────────────────

    def test_extrato_nao_pode_ser_editado(self):
        """Saldo é derivado. Extrato editável não vale como extrato."""
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        with self.assertRaises(UserError) as ctx:
            indicacao.movimento_ids[0].write({"pontos": 9999})
        self.assertIn("ESTORNO", str(ctx.exception))

    def test_extrato_nao_pode_ser_excluido(self):
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        with self.assertRaises(UserError):
            indicacao.movimento_ids[0].unlink()

    def test_cancelar_estorna_sem_apagar(self):
        """Some o efeito, permanece o registro de que houve."""
        indicacao = self._indicacao()
        indicacao.action_confirmar()
        indicacao.action_cancelar()
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.gz_pontos_saldo, 0)
        self.assertEqual(
            len(indicacao.movimento_ids), 2,
            "Crédito e estorno — os dois permanecem no extrato.")

    # ── Código de indicação ───────────────────────────────────────────

    def test_codigo_nao_tem_caracteres_confusos(self):
        """O código é ditado por telefone. 0/O e 1/I/L geram indicação
        perdida — e quem indicou culpa a clínica."""
        self.titular.action_gz_gerar_codigo()
        for proibido in "OIL01":
            self.assertNotIn(proibido, self.titular.gz_referral_codigo)

    def test_gerar_codigo_e_idempotente(self):
        """Trocar código em uso quebra indicação em andamento."""
        self.titular.action_gz_gerar_codigo()
        primeiro = self.titular.gz_referral_codigo
        self.titular.action_gz_gerar_codigo()
        self.assertEqual(self.titular.gz_referral_codigo, primeiro)


@tagged("post_install", "-at_install", "gz_referral")
class TestResgate(GzClinicaTestCase):
    """Troca de pontos por voucher."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({"gz_referral_ativo": True,
                               "gz_referral_validade_meses": 12})
        cls.Resgate = cls.env["gz.clinica.resgate"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Resgatador", "is_paciente": True,
            "company_id": cls.env.company.id})
        cls.recompensa = cls.env["gz.clinica.recompensa"].create({
            "name": "Hemograma", "tipo": "procedimento",
            "pontos": 100, "validade_dias": 90})
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]

    def _creditar(self, pontos, dias_validade=365):
        return self.env["gz.clinica.ponto.movimento"].sudo().create({
            "indicador_id": self.paciente.id,
            "pontos": pontos, "tipo": "credito",
            "descricao": "Teste",
            "valido_ate": fields.Date.add(
                fields.Date.context_today(self.Resgate),
                days=dias_validade),
            "saldo_restante": pontos,
        })

    def test_resgate_gera_voucher(self):
        self._creditar(150)
        self.paciente.invalidate_recordset()
        resgate = self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        self.assertTrue(resgate.name.startswith("GZ"))
        self.assertEqual(resgate.estado, "disponivel")

    def test_resgate_debita_o_saldo(self):
        self._creditar(150)
        self.paciente.invalidate_recordset()
        self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        self.paciente.invalidate_recordset()
        self.assertEqual(self.paciente.gz_pontos_saldo, 50)

    def test_saldo_insuficiente_diz_quanto_falta(self):
        """"Indisponível" sem explicação faz o paciente ligar para a
        recepção — que é o custo que o portal deveria evitar."""
        self._creditar(40)
        self.paciente.invalidate_recordset()
        pode, motivo = self.recompensa.gz_disponivel_para(self.paciente)
        self.assertFalse(pode)
        self.assertIn("60", motivo)

    def test_consumo_e_fifo(self):
        """O que vence antes sai primeiro.

        Sem isso o paciente perderia por vencimento pontos que poderia
        ter gasto — e a culpa seria do sistema.
        """
        antigo = self._creditar(100, dias_validade=10)
        novo = self._creditar(100, dias_validade=300)
        self.paciente.invalidate_recordset()
        self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        antigo.invalidate_recordset()
        novo.invalidate_recordset()
        self.assertEqual(antigo.saldo_restante, 0,
                         "O crédito que vence antes deve ser consumido.")
        self.assertEqual(novo.saldo_restante, 100)

    def test_credito_sem_validade_e_consumido_por_ultimo(self):
        """**O bug que a auditoria pegou.**

        `order="valido_ate asc"` põe NULL na FRENTE no PostgreSQL. Um
        estorno sem validade seria consumido antes de um crédito que
        vence amanhã — e o que vence amanhã expiraria sem uso.

        É a falha exata que o FIFO existe para evitar, escondida na
        ordenação.
        """
        sem_prazo = self.env["gz.clinica.ponto.movimento"].sudo().create({
            "indicador_id": self.paciente.id,
            "pontos": 200, "tipo": "estorno",
            "descricao": "Devolução sem prazo",
            "saldo_restante": 200,
        })
        vence_logo = self._creditar(100, dias_validade=2)
        self.paciente.invalidate_recordset()
        self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        sem_prazo.invalidate_recordset()
        vence_logo.invalidate_recordset()
        self.assertEqual(
            vence_logo.saldo_restante, 0,
            "O que vence em 2 dias tem que ser consumido ANTES do que "
            "não vence nunca.")
        self.assertEqual(sem_prazo.saldo_restante, 200)

    def test_resgate_com_muitos_creditos_parciais(self):
        """Escritas agrupadas, não uma por crédito.

        `gz_pontos_saldo` é `store=True` e recomputa em cascata: oito
        créditos parciais eram oito recomputações do mesmo saldo.
        """
        for _i in range(8):
            self._creditar(20)
        self.paciente.invalidate_recordset()
        self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        self.paciente.invalidate_recordset()
        self.assertEqual(
            self.paciente.gz_pontos_saldo, 60,
            "160 creditados menos 100 do resgate.")

    def test_teto_mensal_bloqueia(self):
        """A agenda tem capacidade finita, e resgate não a consulta."""
        self.recompensa.limite_mensal = 1
        self._creditar(500)
        self.paciente.invalidate_recordset()
        self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        self.paciente.invalidate_recordset()
        pode, motivo = self.recompensa.gz_disponivel_para(self.paciente)
        self.assertFalse(pode)
        self.assertIn("Esgotado", motivo)

    def test_voucher_utilizado_nao_se_cancela(self):
        """O serviço foi prestado."""
        self._creditar(150)
        self.paciente.invalidate_recordset()
        resgate = self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        resgate.action_utilizar()
        with self.assertRaises(UserError):
            resgate.action_cancelar()

    def test_cancelar_devolve_com_validade_nova(self):
        """Não ressuscita os créditos consumidos — reconstituir o FIFO
        produziria validades misturadas que ninguém explica."""
        self._creditar(150)
        self.paciente.invalidate_recordset()
        resgate = self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        resgate.action_cancelar()
        self.paciente.invalidate_recordset()
        self.assertEqual(self.paciente.gz_pontos_saldo, 150)

    def test_voucher_vencido_nao_baixa(self):
        self._creditar(150)
        self.paciente.invalidate_recordset()
        resgate = self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        self.env.cr.execute(
            "UPDATE gz_clinica_resgate SET valido_ate = %s WHERE id = %s",
            (fields.Date.subtract(
                fields.Date.context_today(self.Resgate), days=1),
             resgate.id))
        resgate.invalidate_recordset()
        with self.assertRaises(UserError) as ctx:
            resgate.action_utilizar()
        self.assertIn("vencido", str(ctx.exception))

    def test_recompensa_gratis_e_recusada(self):
        """Cortesia se dá pela recepção, não pelo catálogo."""
        with self.assertRaises(ValidationError):
            self.env["gz.clinica.recompensa"].create({
                "name": "Grátis", "tipo": "outro", "pontos": 0})

    def test_codigo_do_voucher_e_ditavel(self):
        self._creditar(150)
        self.paciente.invalidate_recordset()
        resgate = self.Resgate.gz_resgatar(self.paciente, self.recompensa)
        for proibido in "OIL01":
            self.assertNotIn(proibido, resgate.name[2:])


@tagged("post_install", "-at_install", "gz_referral")
class TestMenuCondicional(GzClinicaTestCase):
    """O menu do programa só aparece quando ele está ligado.

    **Por que grupo técnico.** `menuitem` só aceita `groups=`, que é
    estático — não há como dizer "aparece se o campo X da empresa for
    verdadeiro".

    O padrão do Odoo para isso é um grupo que ninguém atribui à mão: a
    configuração o marca e desmarca. É como o próprio Odoo esconde
    funcionalidades opcionais.

    `test_desligar_tira_o_menu` é o que mais importa: ligar é fácil de
    acertar, desligar é onde se esquece o outro sentido.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.grupo = cls.env.ref("gz_clinica.group_referral_ativo")

    def _tem_grupo(self, usuario=None):
        usuario = usuario or self.env.user
        return self.grupo in usuario.group_ids

    def test_ligar_poe_o_menu(self):
        self.company.gz_referral_ativo = False
        self.company.gz_referral_ativo = True
        self.env.user.invalidate_recordset()
        self.assertTrue(self._tem_grupo())

    def test_desligar_tira_o_menu(self):
        """O sentido que se esquece.

        Ligar é fácil de acertar; desligar deixa o menu apontando para
        funcionalidade que não funciona mais.
        """
        self.company.gz_referral_ativo = True
        self.company.gz_referral_ativo = False
        self.env.user.invalidate_recordset()
        self.assertFalse(self._tem_grupo())

    def test_grupo_nao_da_permissao_a_nada(self):
        """É técnico: serve só para o menu ter o que consultar.

        Se ele desse permissão, desligar o programa tiraria acesso a
        dado — e ligar daria acesso a quem não deveria.
        """
        self.assertFalse(
            self.grupo.implied_ids,
            "O grupo técnico não pode implicar nenhum outro.")

    def test_usuario_de_portal_fica_de_fora(self):
        """O menu do backoffice não é de quem usa o portal.

        E o portal decide o que mostrar pelo `gz_referral_ativo` da
        empresa, não por este grupo.
        """
        self.company.gz_referral_ativo = True
        portal = self.env["res.users"].sudo().search(
            [("share", "=", True)], limit=1)
        if not portal:
            self.skipTest("Base sem usuário de portal.")
        portal.invalidate_recordset()
        self.assertNotIn(self.grupo, portal.group_ids)

    def test_ligar_nao_mexe_em_outros_grupos(self):
        """`(4)` acrescenta e `(3)` remove — sem tocar no resto.

        Se a sincronia reescrevesse `group_ids` inteiro, ligar o
        programa tiraria os papéis clínicos de todo mundo.
        """
        medico = self.env.ref("gz_clinica.group_medico")
        self.env.user.sudo().write({"group_ids": [(4, medico.id)]})
        self.company.gz_referral_ativo = True
        self.company.gz_referral_ativo = False
        self.env.user.invalidate_recordset()
        self.assertIn(
            medico, self.env.user.group_ids,
            "Desligar o programa não pode tirar o papel de médico.")
