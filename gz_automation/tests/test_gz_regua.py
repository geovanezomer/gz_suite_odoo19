# -*- coding: utf-8 -*-
"""Motor de réguas: janela, horário, duplicação e escalonamento.

O que estes testes protegem, em ordem de importância:

**Não repetir.** Régua que reenvia é pior que régua que não envia — o
paciente recebe a mesma confirmação a cada hora até alguém desligar o
cron, e o número entra em rota de bloqueio.

**Não enviar fora de hora.** Mensagem às 3h da manhã irrita e gera
bloqueio. É a mesma regra que protege o número no disparo em massa.

**Não escalar quem já assumiu.** Alerta marcado como Ciente tem dono;
insistir com o gestor seria ruído sobre alguém que fez o que devia.
"""
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@contextmanager
def fonte_de_teste(env):
    """Uma fonte de evento só do teste (`teste.evento`), registrada enquanto dura o bloco.

    Os testes do motor não podem depender de um domínio instalado: a régua da clínica deixou de
    existir (pacote 0811n, Q7) e as fontes que sobram são de módulos que o `gz_automation` não
    conhece."""
    Fonte = type(env["gz.evento.fonte"])
    original = Fonte._gz_eventos

    def _gz_eventos(self):
        eventos = dict(original(self))
        eventos["teste.evento"] = {
            "rotulo": "Teste", "modelo": "res.partner",
            "dominio": lambda e: [("id", "=", 0)],
            "quando": lambda rec: fields.Datetime.now(),
            "telefone": lambda rec: rec.phone or "",
            "parceiro": lambda rec: rec,
        }
        return eventos

    with patch.object(Fonte, "_gz_eventos", _gz_eventos):
        yield


@tagged("post_install", "-at_install", "gz_regua")
class TestRegua(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Regua = cls.env["gz.regua"]
        cls.Envio = cls.env["gz.regua.envio"]

    def _regua(self, **extra):
        vals = {
            "name": "Teste",
            "fonte": "teste.evento",
            "offset_horas": -24,
            "janela_horas": 4,
            "corpo": "Olá {nome}, dia {data} às {hora}.",
        }
        vals.update(extra)
        with fonte_de_teste(self.env):
            return self.Regua.create(vals)

    # ── Janela de disparo ─────────────────────────────────────────────

    def test_evento_dentro_da_janela(self):
        """Consulta amanhã, régua de -24h: está na hora."""
        regua = self._regua()
        agora = fields.Datetime.now()
        evento = fields.Datetime.add(agora, hours=24)
        self.assertTrue(regua._esta_na_janela(evento, agora))

    def test_evento_ainda_longe(self):
        regua = self._regua()
        agora = fields.Datetime.now()
        evento = fields.Datetime.add(agora, days=5)
        self.assertFalse(regua._esta_na_janela(evento, agora))

    def test_evento_ja_passou_da_tolerancia(self):
        """Fora da janela, não envia — confirmar consulta que começa em
        dez minutos é pior que não confirmar."""
        regua = self._regua(janela_horas=2)
        agora = fields.Datetime.now()
        evento = fields.Datetime.add(agora, hours=20)
        self.assertFalse(regua._esta_na_janela(evento, agora))

    def test_offset_positivo_mira_depois(self):
        """Pesquisa de satisfação: +3h APÓS o atendimento."""
        regua = self._regua(offset_horas=3, janela_horas=6)
        agora = fields.Datetime.now()
        evento = fields.Datetime.subtract(agora, hours=4)
        self.assertTrue(regua._esta_na_janela(evento, agora))

    # ── Horário permitido ─────────────────────────────────────────────

    def test_fora_do_horario_nao_envia(self):
        """A régua de 9h às 19h não dispara de madrugada."""
        regua = self._regua(hora_inicio=9.0, hora_fim=19.0)
        madrugada = fields.Datetime.from_string("2026-06-15 06:00:00")
        self.assertFalse(regua._dentro_do_horario(madrugada))

    def test_dentro_do_horario_envia(self):
        regua = self._regua(hora_inicio=0.0, hora_fim=23.99)
        self.assertTrue(regua._dentro_do_horario(fields.Datetime.now()))

    def test_dias_uteis_bloqueia_fim_de_semana(self):
        regua = self._regua(dias_uteis=True, hora_inicio=0.0, hora_fim=23.99)
        sabado = fields.Datetime.from_string("2026-06-13 10:00:00")
        self.assertFalse(regua._dentro_do_horario(sabado))

    # ── Não duplicar ──────────────────────────────────────────────────

    def test_nao_reenvia_para_o_mesmo_registro(self):
        """A guarda mais importante: sem ela o paciente recebe a mesma
        confirmação a cada hora até alguém desligar o cron."""
        regua = self._regua()
        parceiro = self.env["res.partner"].create({"name": "Alvo"})
        self.assertFalse(regua._ja_enviou(parceiro))
        self.Envio.create({
            "regua_id": regua.id,
            "res_model": parceiro._name,
            "res_id": parceiro.id,
            "state": "enviado",
        })
        self.assertTrue(regua._ja_enviou(parceiro))

    def test_registro_criado_antes_do_envio(self):
        """Se o provedor falhar, o envio fica marcado como 'falhou' —
        e não é retentado. Melhor um envio perdido que um paciente
        recebendo a mesma mensagem em laço."""
        regua = self._regua(canal="whatsapp")
        parceiro = self.env["res.partner"].create({"name": "Sem fone"})
        fonte = {
            "quando": lambda r: fields.Datetime.now(),
            "telefone": lambda r: "",          # força falha
            "parceiro": lambda r: r,
        }
        self.assertFalse(regua._enviar(parceiro, fonte))
        envio = self.Envio.search([
            ("regua_id", "=", regua.id), ("res_id", "=", parceiro.id)])
        self.assertTrue(envio, "o envio precisa ficar registrado mesmo "
                               "quando falha, senão o cron retenta sempre")
        self.assertEqual(envio.state, "falhou")

    # ── Fonte plugável ────────────────────────────────────────────────

    def test_selection_nunca_vazio(self):
        """Selection vazio quebra a renderização do formulário, e o
        sintoma — tela em branco — não sugere 'nenhuma fonte'."""
        opcoes = self.env["gz.evento.fonte"]._gz_selection_fontes()
        self.assertTrue(opcoes)

    def test_fonte_desconhecida_nao_derruba_o_cron(self):
        """Módulo que fornecia a fonte foi desinstalado."""
        regua = self._regua()
        regua.fonte = False
        self.assertEqual(regua._processar(fields.Datetime.now()), 0)


@tagged("post_install", "-at_install", "gz_regua")
class TestEscalonamento(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Alerta = cls.env["gz.alerta"]
        cls.evento = cls.env["gz.alerta.evento"].search([], limit=1)

    def _alerta(self, dias_atras=0):
        # severidade é required e NÃO tem default no gz.alerta — só o
        # gz.alerta.evento tem. A fixture original omitia e quebrava com
        # NotNullViolation, que é erro de banco: derruba o teste inteiro
        # em vez de dar uma mensagem de campo obrigatório.
        alerta = self.Alerta.create({
            "evento_id": self.evento.id,
            "severidade": "atencao",
            "titulo": "Teste de escalonamento",
            "mensagem": "Conteúdo",
        })
        if dias_atras:
            self.env.cr.execute(
                "UPDATE gz_alerta SET create_date = %s WHERE id = %s",
                (fields.Datetime.subtract(
                    fields.Datetime.now(), days=dias_atras), alerta.id))
            alerta.invalidate_recordset()
        return alerta

    def test_alerta_nasce_aberto(self):
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        self.assertEqual(self._alerta().estado, "aberto")

    def test_ciente_registra_responsavel(self):
        """O estado do meio existe para o operador calar a insistência
        de forma honesta, sem declarar resolvido o que não está."""
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        alerta = self._alerta()
        alerta.action_gz_ciente()
        self.assertEqual(alerta.estado, "ciente")
        self.assertEqual(alerta.responsavel_id, self.env.user)

    def test_dias_aberto_conta(self):
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        alerta = self._alerta(dias_atras=10)
        self.assertGreaterEqual(alerta.dias_aberto, 9)

    def test_resolvido_zera_dias(self):
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        alerta = self._alerta(dias_atras=10)
        alerta.action_gz_resolver()
        self.assertEqual(alerta.dias_aberto, 0)

    def test_ciente_nao_escala(self):
        """Quem assumiu já está tratando — insistir com o gestor seria
        ruído sobre alguém que fez o que devia."""
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        alerta = self._alerta(dias_atras=30)
        alerta.action_gz_ciente()
        self.Alerta._cron_gz_escalonar()
        alerta.invalidate_recordset()
        self.assertEqual(alerta.nivel_escalonamento, 0)

    def test_escalonamento_nao_repete(self):
        """Cada nível dispara uma vez; sem a guarda, o escalonamento
        vira o mesmo problema que veio resolver."""
        if not self.evento:
            self.skipTest("sem evento de alerta na base")
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_automation.escalonar_user_n1", str(self.env.user.id))
        alerta = self._alerta(dias_atras=30)
        self.Alerta._cron_gz_escalonar()
        self.Alerta._cron_gz_escalonar()
        alerta.invalidate_recordset()
        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "gz.alerta"), ("res_id", "=", alerta.id)])
        self.assertLessEqual(len(atividades), 1)


@tagged("post_install", "-at_install", "gz_automation")
class TestMotorGenerico(TransactionCase):
    """Extensões do motor para servir a todos os domínios (07/09/2026).

    A régua passou a aceitar `contexto` (marcadores próprios do
    domínio) e `filtro` (campos não-armazenados) da fonte. Sem isso,
    cada módulo que precisasse de um marcador reimplementaria a
    régua — a recriação que se quer parar.
    """

    def test_render_usa_contexto_da_fonte(self):
        regua = self.env["gz.regua"].new({
            "name": "teste",
            "corpo": "Ola {nome}, valor R$ {valor} de {competencia}",
        })
        parceiro = self.env["res.partner"].create({"name": "Dr. Teste"})
        fonte = {
            "quando": lambda rec: fields.Datetime.now(),
            "parceiro": lambda rec: parceiro,
            "contexto": lambda rec: {"valor": "8285.00",
                                     "competencia": "09/2026"},
        }
        texto = regua._render(parceiro, fonte)
        self.assertIn("8285.00", texto)
        self.assertIn("09/2026", texto)
        self.assertIn("Dr. Teste", texto)

    def test_marcador_invalido_nao_derruba(self):
        """Corpo mal configurado é erro do operador, não do cron."""
        regua = self.env["gz.regua"].new({
            "name": "teste",
            "corpo": "Ola {inexistente}",
        })
        parceiro = self.env["res.partner"].create({"name": "X"})
        fonte = {"quando": lambda rec: fields.Datetime.now(),
                 "parceiro": lambda rec: parceiro}
        texto = regua._render(parceiro, fonte)
        self.assertIn("{inexistente}", texto,
                      "Envia cru em vez de estourar")

    def test_contexto_quebrado_nao_derruba(self):
        regua = self.env["gz.regua"].new({
            "name": "teste", "corpo": "Ola {nome}"})
        parceiro = self.env["res.partner"].create({"name": "Y"})

        def contexto_ruim(rec):
            raise ValueError("erro de propósito")

        fonte = {"quando": lambda rec: fields.Datetime.now(),
                 "parceiro": lambda rec: parceiro,
                 "contexto": contexto_ruim}
        texto = regua._render(parceiro, fonte)
        self.assertIn("Y", texto)

    def test_envio_respeita_optout(self):
        """O motor usa send_text_safe: opt-out barra."""
        fone = "+5548955550001"
        self.env["wl.consent"].set_state(fone, "opted_out", "teste")
        with fonte_de_teste(self.env):
            regua = self.env["gz.regua"].create({
                "name": "teste optout", "fonte": "teste.evento",
                "canal": "whatsapp", "corpo": "oi"})
        parceiro = self.env["res.partner"].create({"name": "Z"})
        fonte = {"quando": lambda rec: fields.Datetime.now(),
                 "parceiro": lambda rec: parceiro}
        with self.assertRaises(ValueError):
            regua._enviar_whatsapp(fone, parceiro, fonte)


@tagged("post_install", "-at_install", "gz_regua")
class TestCanalAtividade(TransactionCase):
    """Terceiro degrau: quando a mensagem não resolveu, alguém liga.

    Existe porque a régua de cobrança do RH tinha esse degrau e o
    motor só sabia WhatsApp e e-mail — migrar sem isto perderia
    funcionalidade e empurraria o domínio de volta ao cron próprio.
    """

    def _regua_atividade(self, **extra):
        vals = {
            "name": "Ligar para o prestador",
            "fonte": "teste.evento",
            "canal": "atividade",
            "corpo": "Pendência de {nome}",
            "offset_horas": 240,
        }
        vals.update(extra)
        with fonte_de_teste(self.env):
            return self.env["gz.regua"].create(vals)

    def test_atividade_criada_com_contexto_da_fonte(self):
        parceiro = self.env["res.partner"].create({"name": "Alvo"})
        regua = self._regua_atividade()
        fonte = {"quando": lambda rec: fields.Datetime.now(),
                 "parceiro": lambda rec: parceiro,
                 "contexto": lambda rec: {"nome": "Dr. Teste"}}
        regua._criar_atividade(parceiro, fonte)
        atividade = self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"),
            ("res_id", "=", parceiro.id)], limit=1)
        self.assertTrue(atividade, "A tarefa tem de existir")
        self.assertIn("Dr. Teste", atividade.note or "",
                      "O contexto da fonte entra no texto da tarefa")

    def test_responsavel_configurado_manda(self):
        parceiro = self.env["res.partner"].create({"name": "Alvo 2"})
        usuario = self.env.ref("base.user_admin")
        regua = self._regua_atividade(atividade_user_id=usuario.id)
        regua._criar_atividade(parceiro, {"quando": lambda rec: None})
        atividade = self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"),
            ("res_id", "=", parceiro.id)], limit=1)
        self.assertEqual(atividade.user_id, usuario)

    def test_modelo_sem_chatter_recusa_com_motivo(self):
        regua = self._regua_atividade()
        sem_chatter = self.env["ir.config_parameter"].create({
            "key": "gz.teste.sem.chatter", "value": "1"})
        with self.assertRaises(ValueError):
            regua._criar_atividade(sem_chatter, {})
