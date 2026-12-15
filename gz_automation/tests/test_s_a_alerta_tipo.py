# -*- coding: utf-8 -*-
"""Obra 2811 (F2.3, conselho ODO-2/ODO-B1): os alertas financeiros têm um tipo de atividade próprio
("Alerta financeiro") e saem da mistura com as tarefas do gestor do convênio. Não muda quem recebe.

Vermelhos contra o ramo base `168f507`: o alerta e o escalonamento criavam "To-Do", o tipo não
existia e a pós-migração também não. Rodar: --test-tags gz_s_a
"""
import importlib.util
from pathlib import Path
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

TIPO_ALERTA = "gz_automation.mail_activity_type_alerta_financeiro"
MODULO = Path(__file__).resolve().parent.parent


def _migracao(nome):
    [caminho] = sorted(MODULO.glob("migrations/*/%s" % nome))
    spec = importlib.util.spec_from_file_location("gz_mig_s_a_alerta", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_s_a")
class TestSaAlertaTipoProprio(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls.Alerta = cls.env["gz.alerta"]
        cls.Atividade = cls.env["mail.activity"].sudo()
        cls.todo = cls.env.ref("mail.mail_activity_data_todo")
        cls.evento = cls.env["gz.alerta.evento"].create({
            "codigo": "s_a_teste", "nome": "Evento S_A", "severidade": "critico",
            "janela_silencio_horas": 0})
        cls.usuario = cls.env["res.users"].create({
            "name": "Financeiro S_A", "login": "s_a_alerta",
            "group_ids": [(4, cls.env.ref("base.group_user").id)]})
        cls.env["gz.alerta.destinatario"].create({
            "name": "Financeiro S_A", "company_id": cls.env.company.id,
            "severidade_minima": "informativo", "user_id": cls.usuario.id,
            "hora_inicio": 0.0, "hora_fim": 24.0, "dias_uteis": False})

    def _do_usuario(self):
        return self.Atividade.search([("user_id", "=", self.usuario.id)])

    def test_o_tipo_existe_sem_modelo(self):
        tipo = self.env.ref(TIPO_ALERTA)
        self.assertEqual(tipo.name, "Alerta financeiro")
        self.assertFalse(tipo.res_model)

    def test_alerta_cria_a_atividade_do_tipo_proprio(self):
        alvo = self.env["res.partner"].create({"name": "Alvo S_A"})
        self.Alerta.gz_emitir("s_a_teste", "No próprio alerta", "msg")
        self.Alerta.gz_emitir("s_a_teste", "Na origem", "msg", res_model="res.partner",
                              res_id=alvo.id)
        atividades = self._do_usuario()
        self.assertEqual(len(atividades), 2)
        self.assertEqual(atividades.activity_type_id, self.env.ref(TIPO_ALERTA))
        self.assertEqual(set(atividades.mapped("res_model")), {"gz.alerta", "res.partner"},
                         "quem recebe e onde fica não mudam")

    def test_escalonamento_tambem(self):
        alerta = self.Alerta.gz_emitir("s_a_teste", "Escalar", "msg")
        chefe = self.env["res.users"].create({
            "name": "Chefe S_A", "login": "s_a_chefe",
            "group_ids": [(4, self.env.ref("base.group_user").id)]})
        with patch.object(type(alerta), "_gz_destinatario_escalonamento", return_value=chefe):
            alerta._escalonar(1)
        atividade = self.Atividade.search([("user_id", "=", chefe.id)])
        self.assertTrue(atividade)
        self.assertEqual(atividade.activity_type_id, self.env.ref(TIPO_ALERTA))

    def test_pos_migracao_troca_so_as_abertas_dos_alertas(self):
        alvo = self.env["res.partner"].create({"name": "Origem S_A"})
        no_alerta = self.Alerta.gz_emitir("s_a_teste", "Antigo no alerta", "msg")
        na_origem = self.Alerta.gz_emitir("s_a_teste", "Antigo na origem", "msg",
                                          res_model="res.partner", res_id=alvo.id)
        antigas = self._do_usuario()
        antigas.write({"activity_type_id": self.todo.id})    # como estavam em produção
        outra = self.Atividade.create({
            "res_model_id": self.env["ir.model"]._get_id("res.partner"), "res_id": alvo.id,
            "activity_type_id": self.todo.id, "summary": "Ligar para o cliente",
            "user_id": self.usuario.id})
        modulo = _migracao("post-tipo_alerta.py")
        modulo.migrate(self.env.cr, "19.0.4.15.0")
        self.assertEqual(antigas.activity_type_id, self.env.ref(TIPO_ALERTA))
        self.assertEqual(outra.activity_type_id, self.todo, "atividade que não é de alerta fica")
        self.assertEqual(modulo.trocar_tipo(self.env), (0, 0), "idempotente")
        self.assertTrue(no_alerta and na_origem)
