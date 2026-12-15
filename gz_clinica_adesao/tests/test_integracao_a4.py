# -*- coding: utf-8 -*-
"""Integração da onda a4 (INTA4, 16/10/2026; `pedidos_inta4.md` §A).

* A.1 — o botão "Enviar link de inclusão" da ficha (`res.partner.action_gz_enviar_link_inclusao`)
  não conferia nada: por `call_button`, a secretária (ou qualquer interno) mandava o WhatsApp a
  um titular de outra unidade. Agora: recepção, gestor ou administrador, com a unidade do
  convênio entre as empresas ativas, ANTES de qualquer `sudo`/envio.
* A.2 — `_gz_prazo` lia o expediente do calendário no fuso gravado nele (UTC no banco de
  teste): 15h locais + 2 h viravam "amanhã até 7h". Agora no fuso da unidade.
* A.7 — o bilhete vencido de "Enviar os documentos agora" manda voltar à página do pedido.

Sempre com DUAS unidades (`_Cenario`, como em `test_conferencia.py`).
"""
from datetime import datetime
from unittest.mock import patch

from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_sign.tests.test_rpc_privado import RpcCaso
from .test_conferencia import _Cenario

ENVIO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestConviteRpc(RpcCaso, _Cenario):
    """A.1: o botão do convite é da equipe e da unidade do convênio."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()
        (cls.emp_a | cls.emp_b)._gz_adesao_mensagens_garantir()
        cls.interno = new_test_user(cls.env, login="inta4_interno", groups="base.group_user")

    def setUp(self):
        super().setUp()
        self.enviados = []

        def enviar(env, fone, texto, source=None, **kw):
            self.enviados.append((fone, source))
            return {"status": "sent", "phone": fone}
        trava = patch(ENVIO, side_effect=enviar)
        trava.start()
        self.addCleanup(trava.stop)

    def _apertar(self, usuario, titular):
        self._entrar(usuario)
        return self._rpc("res.partner", "action_gz_enviar_link_inclusao", [titular.ids],
                         botao=True)

    def test_so_a_equipe_da_unidade_envia_o_convite(self):
        falhas = []
        for usuario, titular in ((self.interno, self.titular_b), (self.sec_a, self.titular_a),
                                 (self.sec_a, self.titular_b), (self.recep_a, self.titular_b)):
            del self.enviados[:]
            resultado, erro = self._apertar(usuario, titular)
            if not erro or erro.get("name") != "odoo.exceptions.AccessError":
                falhas.append("%s → convite de %s: %r" % (usuario.login, titular.name,
                                                          erro and erro.get("message") or resultado))
            elif self.enviados:
                # O erro de acesso tem de vir ANTES do envio: o WhatsApp não volta atrás com a
                # transação (na `entrega-1610a`, o `message_post` barrava o interno DEPOIS do envio).
                falhas.append("%s → convite de %s: WhatsApp saiu antes do erro (%s)"
                              % (usuario.login, titular.name, erro.get("message", "")[:80]))
        self.assertFalse(falhas, "convite enviado por quem não pode:\n  " + "\n  ".join(falhas))

    def test_recepcao_da_unidade_continua_enviando(self):
        resultado, erro = self._apertar(self.recep_a, self.titular_a)
        self.assertFalse(erro, erro and erro.get("message"))
        self.assertEqual(resultado["params"]["type"], "success")
        self.assertEqual([s for _f, s in self.enviados], ["gz_clinica_adesao_convite"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestPrazoNoFusoDaUnidade(TransactionCase, _Cenario):
    """A.2: o expediente do calendário vale no fuso da unidade, não no gravado no calendário."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()
        expediente = [Command.clear()] + [
            Command.create({"name": "Dia %s %s" % (dia, de), "dayofweek": str(dia),
                            "hour_from": de, "hour_to": ate,
                            "day_period": "morning" if de < 12 else "afternoon"})
            for dia in range(5) for de, ate in ((8, 12), (13, 17))]
        cls.calendario = cls.env["resource.calendar"].create({
            "name": "Expediente em UTC (INTA4)", "tz": "UTC", "company_id": cls.emp_a.id,
            "attendance_ids": expediente})
        cls.emp_a.write({"resource_calendar_id": cls.calendario.id,
                         "gz_adesao_horario_comercial": True, "gz_adesao_prazo_horas": 2.0})
        cls.pedido = cls._pedido(cls.titular_a, cls.vinc_a, cls.emp_a, ["Ana Prazo Lima"])

    def test_prazo_no_expediente_local(self):
        # 12/10/2026, segunda, 18h UTC = 15h em São Paulo: 2 h de expediente → 17h locais (20h UTC).
        inicio = datetime(2026, 10, 12, 18, 0)
        self.assertEqual(self.pedido._gz_prazo(inicio), datetime(2026, 10, 12, 20, 0),
                         "15h locais + 2 h de expediente = 17h locais, no mesmo dia")
        self.pedido.sudo().write({"estado": "pendente", "prazo_em": self.pedido._gz_prazo(inicio)})
        self.assertEqual(self.pedido._gz_quando_confere(agora=inicio), "hoje até 17h")

    def test_calendario_sem_expediente_conta_corrido(self):
        self.calendario.attendance_ids = [Command.clear()]
        inicio = datetime(2026, 10, 12, 18, 0)
        self.assertEqual(self.pedido._gz_prazo(inicio), datetime(2026, 10, 12, 20, 0))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestBilheteVencido(RpcCaso, _Cenario):
    """A.7: o bilhete vencido manda voltar à página do pedido (a tela final gera outro)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()
        cls.pedido = cls._pedido(cls.titular_a, cls.vinc_a, cls.emp_a, ["Ana Bilhete Lima"])

    def test_bilhete_vencido_diz_para_voltar_ao_pedido(self):
        self.env.flush_all()
        pagina = self.url_open("/adesao/documentos/agora/%s/1000000000.%s"
                               % (self.pedido.id, "0" * 64), headers=NAVEGADOR)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("Este link venceu", pagina.text)
        self.assertIn("Volte à página do seu pedido para abrir de novo", pagina.text)
        self.assertNotIn("Peça um novo link à nossa equipe", pagina.text)
