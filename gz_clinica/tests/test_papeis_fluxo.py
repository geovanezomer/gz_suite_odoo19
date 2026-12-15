# -*- coding: utf-8 -*-
"""Papéis, guarda de ações e imutabilidade do prontuário.

Três invariantes que este módulo passa a garantir, e a razão de cada uma.

**1. Papéis são paralelos.** A versão anterior fazia o gestor implicar
médico e dentista — o gestor "era" médico, e toda regra sobre médicos
passava a valer para ele. `test_gestor_nao_e_medico` fixa isso.

**2. Esconder botão não protege.** As ações do fluxo são métodos
públicos: qualquer usuário autenticado chama por RPC. A guarda tem que
estar no método, e é isso que a maior parte destes testes verifica.

**3. Prontuário finalizado é documento.** Não havia bloqueio nenhum —
consulta finalizada aceitava `write` normal.
`test_nem_o_administrador_edita_prontuario_finalizado` é o mais
importante do arquivo: se alguém "consertar" isso por conveniência, ele
avisa.
"""
from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_papeis")
class TestPapeis(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Fluxo", "is_paciente": True})


    @classmethod
    def _usuario(cls, nome, *grupos):
        user = cls.env["res.users"].create({
            "name": nome, "login": "gz_%s_%s" % (nome.lower(), cls.env.cr.dbname[:4]),
            "group_ids": [(6, 0, [
                cls.env.ref("base.group_user").id,
                *[cls.env.ref("gz_clinica." + g).id for g in grupos],
            ])],
        })
        return user

    def _consulta(self, estado="agendada"):
        return self.Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "estado": estado,
            "profissional_id": self._gz_profissional().id,
        })

    # ── Papéis paralelos ──────────────────────────────────────────────

    def test_gestor_nao_e_medico(self):
        """O erro que existia: `group_gestor` implicava médico e
        dentista, e toda regra sobre médicos pegava o gestor."""
        gestor = self.env.ref("gz_clinica.group_gestor")
        medico = self.env.ref("gz_clinica.group_medico")
        self.assertNotIn(
            medico, gestor.implied_ids,
            "Administrador não deve HERDAR papel clínico. Se precisa "
            "atender, marca-se também como médico — e isso fica "
            "registrado em vez de acontecer por herança silenciosa.")

    def test_dentista_nao_e_medico(self):
        """Ofícios distintos. Quem é os dois (buco-maxilo) marca os
        dois."""
        dentista = self.env.ref("gz_clinica.group_dentista")
        medico = self.env.ref("gz_clinica.group_medico")
        self.assertNotIn(medico, dentista.implied_ids)
        self.assertNotIn(dentista, medico.implied_ids)

    def test_grupo_enfermagem_existe(self):
        self.assertTrue(self.env.ref("gz_clinica.group_enfermagem"))

    def test_escopo_continua_hierarquico(self):
        """Papel é paralelo; ESCOPO é cumulativo de verdade — quem vê a
        rede vê a clínica."""
        rede = self.env.ref("gz_clinica.group_gestor_rede")
        self.assertIn(
            self.env.ref("gz_clinica.group_gestor"), rede.implied_ids)

    # ── Guarda nas ações ──────────────────────────────────────────────

    def test_recepcao_nao_inicia_triagem(self):
        """A recepção não afere sinais vitais."""
        recepcionista = self._usuario("Recep", "group_recepcao")
        consulta = self._consulta("aguardando_triagem")
        with self.assertRaises(AccessError) as ctx:
            consulta.with_user(recepcionista).action_iniciar_triagem()
        self.assertIn("Enfermagem", str(ctx.exception))

    def test_enfermagem_inicia_triagem(self):
        enfermeira = self._usuario("Enfer", "group_enfermagem")
        consulta = self._consulta("aguardando_triagem")
        consulta.with_user(enfermeira).action_iniciar_triagem()
        self.assertEqual(consulta.estado, "em_triagem")

    def test_enfermagem_nao_finaliza_atendimento(self):
        """Finalizar é assinar o prontuário."""
        enfermeira = self._usuario("Enfer2", "group_enfermagem")
        consulta = self._consulta("em_atendimento")
        with self.assertRaises(AccessError):
            consulta.with_user(enfermeira).action_finalizar_atendimento()

    def test_administrador_faz_tudo(self):
        """**Decisão de produto: o administrador não tem restrição.**

        A versão anterior o barrava em `action_finalizar_atendimento`,
        com o argumento de que "prontuário se assina quem atendeu".

        O argumento continua válido em tese e travava o caso real: o
        dono que também atende, e o gestor que fecha um atendimento que
        o profissional esqueceu antes de sair.

        Quem finaliza fica no chatter de qualquer forma — o rastro
        responde a pergunta sem precisar do bloqueio.
        """
        admin = self._usuario("Gestor", "group_gestor")
        consulta = self._consulta("em_atendimento")
        consulta.with_user(admin).action_finalizar_atendimento()
        self.assertEqual(consulta.estado, "finalizada")

    def test_prontuario_finalizado_continua_imutavel(self):
        """**Isto NÃO é restrição de papel** — é propriedade do
        documento.

        Vale para todos, inclusive para quem atendeu. Prontuário
        alterável em silêncio não vale como prova, e a guarda de vinte
        anos do CFM 1.821/2007 pressupõe registro fechado.

        O administrador não fica sem saída: reabre pelo assistente, que
        exige motivo e preserva a versão anterior. Corrige sem apagar.
        """
        from odoo.exceptions import UserError
        admin = self._usuario("Gestor2", "group_gestor")
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self._gz_profissional().id,
            "data_hora": fields.Datetime.now(),
            "soap_s": "Evolução original",
            "estado": "finalizada",
        })
        with self.assertRaises(UserError):
            consulta.with_user(admin).write({"soap_s": "Trocado"})

    def test_a_recusa_diz_de_quem_e_a_tarefa(self):
        """"Sem permissão" obriga a perguntar. Dizer o papel resolve."""
        recepcionista = self._usuario("Recep2", "group_recepcao")
        consulta = self._consulta("em_atendimento")
        with self.assertRaises(AccessError) as ctx:
            consulta.with_user(recepcionista).action_finalizar_atendimento()
        msg = str(ctx.exception)
        self.assertIn("Médico", msg)
        self.assertIn("Recepção", msg, "Deve dizer o papel ATUAL também.")

    def test_guarda_age_antes_de_qualquer_efeito(self):
        """Recusar depois de mudar o estado seria pior que não recusar."""
        recepcionista = self._usuario("Recep3", "group_recepcao")
        consulta = self._consulta("aguardando_triagem")
        with self.assertRaises(AccessError):
            consulta.with_user(recepcionista).action_iniciar_triagem()
        self.assertEqual(
            consulta.estado, "aguardando_triagem",
            "O estado não pode ter mudado.")

    def test_acumular_papeis_funciona(self):
        """Buco-maxilo é médico e dentista. Clínica pequena tem quem
        faça recepção e triagem."""
        hibrido = self._usuario(
            "Hibrido", "group_recepcao", "group_enfermagem")
        consulta = self._consulta("agendada")
        consulta.with_user(hibrido).action_fazer_checkin()
        self.assertEqual(consulta.estado, "sala_espera")
        consulta.with_user(hibrido).action_chamar_para_triagem()
        consulta.with_user(hibrido).action_iniciar_triagem()
        self.assertEqual(consulta.estado, "em_triagem")

    def test_usuario_sem_papel_nao_opera(self):
        comum = self._usuario("Comum")
        consulta = self._consulta("agendada")
        with self.assertRaises(AccessError) as ctx:
            consulta.with_user(comum).action_fazer_checkin()
        # Quem barra primeiro é a ACL, não o decorador: sem papel na
        # clínica o usuário nem LÊ a consulta (o override de check-in lê
        # o benefício antes do `super()`). A mensagem da ACL vem no idioma
        # do banco ("You are not allowed..." num banco en_US) — por isso
        # o teste antigo, que procurava "permissão", falhava desde a
        # linha de base. O que as duas recusas têm em comum, e é o que
        # importa a quem recebe, é dizer o papel que faz: "Recepção"
        # (nome do grupo na ACL; rótulo do papel no decorador).
        self.assertIn("Recepção", str(ctx.exception))


@tagged("post_install", "-at_install", "gz_papeis")
class TestProntuarioImutavel(GzClinicaTestCase):
    """Consulta finalizada é documento.

    Não havia bloqueio nenhum antes: `write` normal passava.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Prontuário", "is_paciente": True})

    def _finalizada(self):
        """Consulta finalizada pelo CAMINHO REAL.

        A primeira versão fazia `write({"estado": "finalizada"})` —
        e o `write` de `consulta.py` bloqueia isso, porque `estado` não
        está em `CAMPOS_POS_ATENDIMENTO`.

        O erro era do teste, não do código: em produção ninguém escreve
        o estado à mão. Finaliza-se por `action_finalizar_atendimento`,
        que passa por `_gz_mudar_estado` e valida a transição.

        Criar já com `estado="finalizada"` também serve, porque a
        proteção age no `write`, não no `create` — e é o caminho mais
        curto para o teste chegar ao estado que ele quer exercer.
        """
        return self.Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "soap_s": "Queixa original",
            "profissional_id": self._gz_profissional().id,
            "estado": "finalizada",
        })

    def test_nao_edita_evolucao_depois_de_finalizar(self):
        consulta = self._finalizada()
        with self.assertRaises(UserError) as ctx:
            consulta.write({"soap_s": "Texto trocado"})
        self.assertIn("não pode mais ser alterado", str(ctx.exception))

    def test_nem_o_administrador_edita_prontuario_finalizado(self):
        """**A invariante mais importante do módulo.**

        Abrir exceção para quem tem mais poder é abrir para todo mundo —
        basta pedir a senha. Prontuário alterável não vale como prova, e
        é isso que protege o paciente e o profissional.

        Se alguém "consertar" isto por conveniência, este teste avisa.
        """
        admin = self.env.ref("base.user_admin")
        consulta = self._finalizada()
        with self.assertRaises(UserError):
            consulta.with_user(admin).write({"soap_a": "Diagnóstico novo"})

    def test_a_recusa_diz_quais_campos(self):
        """Recusar sem dizer o quê obriga a tentar por eliminação."""
        consulta = self._finalizada()
        with self.assertRaises(UserError) as ctx:
            consulta.write({"soap_p": "x"})
        self.assertIn("soap_p", str(ctx.exception))

    def test_campo_administrativo_continua_editavel(self):
        """Faturar depois não reescreve o que foi registrado
        clinicamente."""
        consulta = self._finalizada()
        consulta.write({"isento_fatura": True})
        self.assertTrue(consulta.isento_fatura)

    def test_consulta_aberta_edita_normalmente(self):
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "estado": "em_atendimento",
            "profissional_id": self._gz_profissional().id,
        })
        consulta.write({"soap_s": "Evolução em andamento"})
        self.assertEqual(consulta.soap_s, "Evolução em andamento")

    # ── Reabertura ────────────────────────────────────────────────────

    def test_reabrir_preserva_a_versao(self):
        """O que separa "corrigir" de "reescrever a história"."""
        consulta = self._finalizada()
        wizard = self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Diagnóstico digitado no paciente errado",
        })
        wizard.action_confirmar()
        self.assertEqual(len(consulta.gz_versao_ids), 1)
        self.assertIn(
            "Queixa original", consulta.gz_versao_ids.conteudo,
            "O texto anterior tem que estar preservado.")

    def test_reabrir_exige_motivo_descritivo(self):
        """'erro' não explica nada a quem ler daqui a anos."""
        consulta = self._finalizada()
        wizard = self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id, "motivo": "erro"})
        with self.assertRaises(UserError):
            wizard.action_confirmar()

    def test_reabertura_fica_no_chatter(self):
        consulta = self._finalizada()
        self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Corrigir CID lançado incorretamente",
        }).action_confirmar()
        corpo = " ".join(consulta.message_ids.mapped("body"))
        self.assertIn("reaberta", corpo.lower())

    def test_reabertura_registra_quem_e_por_que(self):
        consulta = self._finalizada()
        self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Prescrição faltando no registro",
        }).action_confirmar()
        evento = consulta.gz_reabertura_ids
        self.assertEqual(len(evento), 1)
        self.assertEqual(evento.user_id, self.env.user)
        self.assertEqual(evento.estado_anterior, "finalizada")

    def test_depois_de_reabrir_edita_de_novo(self):
        """Reabrir serve para corrigir — senão seria só burocracia."""
        consulta = self._finalizada()
        self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Corrigir evolução incompleta",
        }).action_confirmar()
        consulta.write({"soap_s": "Texto corrigido"})
        self.assertEqual(consulta.soap_s, "Texto corrigido")

    def test_consulta_reaberta_fica_marcada(self):
        """Quem lê depois precisa saber que houve alteração."""
        consulta = self._finalizada()
        self.env["gz.clinica.consulta.reabrir.wizard"].create({
            "consulta_id": consulta.id,
            "motivo": "Ajuste de conduta registrada",
        }).action_confirmar()
        self.assertTrue(consulta.gz_foi_reaberta)


@tagged("post_install", "-at_install", "gz_papeis")
class TestLogAcesso(GzClinicaTestCase):
    """Com leitura livre, a defesa é saber quem viu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Log = cls.env["gz.clinica.acesso.log"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente LGPD", "is_paciente": True})

    def test_abrir_prontuario_registra(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.now(),
            "profissional_id": self._gz_profissional().id,
        })
        antes = self.Log.sudo().search_count([])
        consulta.gz_abrir_prontuario()
        self.assertEqual(self.Log.sudo().search_count([]), antes + 1)

    def test_log_guarda_o_papel_do_momento(self):
        """O papel de hoje não explica um acesso de dois anos atrás."""
        self.Log.gz_registrar(self.paciente)
        registro = self.Log.sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        self.assertTrue(registro.papeis)

    def test_log_nao_pode_ser_editado(self):
        """Log editável não serve como auditoria."""
        self.Log.gz_registrar(self.paciente)
        registro = self.Log.sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        with self.assertRaises(UserError):
            registro.write({"papeis": "outro"})

    def test_log_nao_pode_ser_excluido(self):
        self.Log.gz_registrar(self.paciente)
        registro = self.Log.sudo().search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        with self.assertRaises(UserError):
            registro.unlink()

    def test_falha_no_log_nao_derruba_o_atendimento(self):
        """O log é acessório. Travar a consulta porque a auditoria não
        gravou seria inverter a hierarquia entre as duas coisas."""
        self.assertFalse(self.Log.gz_registrar(False))
