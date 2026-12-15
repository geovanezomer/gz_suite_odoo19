# -*- coding: utf-8 -*-
"""FE3c (19/10/2026, entrega 1910a): as atividades do autoatendimento nascem como o OdooBot.

O caso do auditor funcional (Ce3.5, `aud_func/ae/causa2.py`): o pedido feito pelo celular ganha as
atividades ("… para aprovar", "Termo recusado", "Termo não gerado"…) DENTRO da requisição do
associado — em `sudo`, mas com o uid do usuário público —, e o `create_uid` delas ficava o usuário
público. Ao abrir o pedido, o `/mail/data` do chatter lê o contato de quem criou a atividade sem
`sudo` (`mail/models/mail_activity.py:663`) e a regra de `res.users` recusa a secretária da unidade:
"Access Error" a cada abertura, e o chatter sem atividades, seguidores e anexos.

Aqui a jornada roda como no site (`with_user(<usuário público>).sudo()`), a secretária abre o pedido
pelo `/mail/data` do formulário, e a migração passa ao OdooBot as atividades que já existem.

Rodar: --test-tags gz_up_fe1
"""
import importlib.util
import pathlib

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from .test_jornada import LOG_PDF, _Jornada, _digitos, _pessoa

MIGRACAO = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.13.0" / \
    "post-10-fe3c-atividades.py"
PEDIDO_DO_CHATTER = ["activities", "attachments", "contact_fields", "followers",
                     "scheduledMessages", "suggestedRecipients"]


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_fe3c_atividades", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fe1")
class TestE3cAtividadesPeloOdooBot(HttpCase, _Jornada):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.publico = self.env.ref("base.public_user")
        self.odoobot = self.env.ref("base.user_root")
        self.sec = new_test_user(self.env, login="e3c_secretaria_unidade",
                                 groups="gz_clinica_adesao.group_conferencia",
                                 company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, (self.resp | self.sec).ids)]
        self.assertNotIn(self.unidade, self.publico.company_ids,
                         "premissa: o usuário público é de outra empresa que a da secretária")

    # ── apoio ──────────────────────────────────────────────────────────
    def _pelo_celular(self):
        """O pedido de inclusão como no site: tudo em `sudo` com o uid do usuário público."""
        Adesao = self.env["gz.clinica.adesao"].with_user(self.publico).sudo()
        adesao = Adesao.create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "cpf": _digitos(self.titular.vat),
            "company_id": self.unidade.id})
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(self._codigo())
        self.envios.clear()
        adesao._gz_incluir([_pessoa("Ana Souza Lima")])
        return adesao

    def _signatario_publico(self, adesao):
        return self._signatario(adesao.contrato_id).with_user(self.publico).sudo()

    def _atividades(self, adesao):
        self.env.invalidate_all()
        return adesao.sudo().activity_ids

    def _abrir_como_secretaria(self, adesao):
        """O `/mail/data` que o formulário do pedido pede ao abrir (chatter)."""
        self.env.flush_all()
        self.authenticate(self.sec.login, self.sec.login)
        try:
            return "ok", self.make_jsonrpc_request("/mail/data", {
                "fetch_params": [["mail.thread", {"thread_model": "gz.clinica.adesao",
                                                  "thread_id": adesao.id,
                                                  "request_list": PEDIDO_DO_CHATTER}]],
                "context": {"allowed_company_ids": self.unidade.ids}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:300]

    # ── vermelhos ──────────────────────────────────────────────────────
    def test_secretaria_abre_o_pedido_feito_pelo_celular(self):
        adesao = self._pelo_celular()
        with mute_logger(LOG_PDF):
            self._signatario_publico(adesao)._gz_registrar_assinatura(aceite="Marina Souza Lima")
        atividades = self._atividades(adesao)
        self.assertTrue(atividades, "premissa: o termo assinado pede a aprovação da equipe")
        estado, dados = self._abrir_como_secretaria(adesao)
        self.assertEqual(estado, "ok", "a secretária não abre o pedido feito pelo celular: %s" % dados)
        self.assertEqual(set(atividades.mapped("create_uid")), {self.odoobot})
        nomes = {a.get("id") for a in (dados.get("mail.activity") or [])}
        self.assertLessEqual(set(atividades.ids), nomes, "o chatter traz as atividades")

    def test_termo_recusado_pelo_link_e_termo_nao_gerado(self):
        adesao = self._pelo_celular()
        self._signatario_publico(adesao)._gz_registrar_recusa("Desisti", ip="203.0.113.9")
        self.assertEqual(adesao.termo_alerta, "recusado")
        publico = adesao.with_user(self.publico).sudo()
        publico._gz_termo_nao_gerado(adesao.contrato_id.sudo(), "motivo do servidor")
        atividades = self._atividades(adesao)
        self.assertTrue(atividades.filtered(lambda a: a.summary.startswith("Termo recusado")))
        self.assertTrue(atividades.filtered(lambda a: a.summary.startswith("Termo não gerado")))
        self.assertEqual(set(atividades.mapped("create_uid")), {self.odoobot})
        self.assertEqual(self._abrir_como_secretaria(adesao)[0], "ok")

    def test_quem_e_da_equipe_continua_aparecendo(self):
        """Guarda: a atividade agendada por um usuário interno continua com ele como autor, e o
        agendamento pelo RPC (sem `sudo`) não vira OdooBot."""
        adesao = self._pelo_celular()
        adesao.with_user(self.resp).sudo().activity_schedule(
            "mail.mail_activity_data_todo", summary="Da equipe E3c", user_id=self.resp.id)
        da_equipe = self._atividades(adesao).filtered(lambda a: a.summary == "Da equipe E3c")
        self.assertEqual(da_equipe.create_uid, self.resp)

    # ── a migração ─────────────────────────────────────────────────────
    def test_migracao_passa_ao_odoobot_as_atividades_que_ja_existem(self):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "cpf": _digitos(self.titular.vat),
            "company_id": self.unidade.id})
        do_pedido = adesao.activity_schedule("mail.mail_activity_data_todo",
                                             summary="Conferir E3c", user_id=self.sec.id)
        aviso = self.resp.partner_id.activity_schedule(
            "mail.mail_activity_data_todo", summary="WhatsApp da clínica desconectado",
            user_id=self.resp.id)
        outra = self.resp.partner_id.activity_schedule(
            "mail.mail_activity_data_todo", summary="Outra coisa E3c", user_id=self.resp.id)
        self.env.flush_all()
        self.env.cr.execute("UPDATE mail_activity SET create_uid = %s WHERE id IN %s",
                            (self.publico.id, (do_pedido.id, aviso.id, outra.id)))
        self.env.invalidate_all()
        self.assertEqual(self._abrir_como_secretaria(adesao)[0], "erro",
                         "premissa: com o usuário público a secretária não abre o pedido")
        with self.assertLogs("gz_adesao_fe3c_atividades", "WARNING"):
            _migracao().migrate(self.env.cr, "19.0.5.12.0")
        self.env.invalidate_all()
        self.assertEqual((do_pedido.create_uid, aviso.create_uid), (self.odoobot, self.odoobot))
        self.assertEqual(outra.create_uid, self.publico, "fora do autoatendimento: não mexe")
        self.assertEqual(self._abrir_como_secretaria(adesao)[0], "ok")
