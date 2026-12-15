# -*- coding: utf-8 -*-
"""R4 — o pedido de desistência ou cancelamento registrado pela área (A3; F6: NADA é cancelado).

* dentro dos 7 dias da assinatura: registro com data, hora, canal e quem atendeu; tarefa ao gestor
  ("sem multa", 1 dia útil); notas no registro e no contato; o contrato continua ativo;
* fora dos 7 dias: "cancelamento", a mesma prova, prazo de 2 dias úteis;
* o CPF de dependente, o de outra unidade e o desconhecido não registram; dia futuro também não;
* o registro é imutável e não se apaga; o duplo clique não registra duas vezes.

Vermelhos: todos (na `r3` a rota, o modelo e o botão não existem)."""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, CSRF, campos
from .comum_r3 import CPF, DAVI_CPF
from .comum_r4 import _R4

CAMINHO = AREA + "/cancelamento"
#: a confirmação do pedido: o formulário com o botão "Registrar o pedido" (`etapa=registrar`)
FORM_REGISTRAR = '//form[.//button[@name="etapa"][@value="registrar"]]'


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4Desistencia(_R4, HttpCase):

    def _revisar(self, **dados):
        html = self.url_open(CAMINHO).text
        valores = dict({"cpf": CPF, "canal": "telefone", "atendeu": "", "data": "", "hora": "",
                        "etapa": "revisar"}, **dados)
        valores["csrf_token"] = CSRF.search(html).group(1)
        with mute_logger(*SILENCIO):
            return self.url_open(CAMINHO, data=valores)

    def _registrar(self, revisao):
        dados = dict(campos(revisao.text, FORM_REGISTRAR), etapa="registrar")
        with mute_logger(*SILENCIO):
            return self.url_open(CAMINHO, data=dados), dados

    def _registros(self):
        return self.env["gz.recepcao.desistencia"].sudo().search([("empresa_id", "=",
                                                                   self.unidade.id)])

    def test_dentro_dos_7_dias_registra_e_avisa_sem_cancelar(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lista = self.url_open(AREA).text
        for esperado in ("O associado quer cancelar?", "Registrar o pedido",
                         "dentro dos 7 dias da assinatura, sem multa"):
            self.assertIn(esperado, lista)
        revisao = self._revisar(atendeu="Rosana (telefone da recepção)")
        for esperado in ("Registrar o pedido de Carlos?", "Dentro dos 7 dias da assinatura",
                         "Nada será cancelado agora", "concluído na unidade, com o termo assinado"):
            self.assertIn(esperado, revisao.text)
        # FR6 (dono, 24/10): o CPF inteiro na tela (e no campo oculto do próprio formulário)
        self.assertIn("CPF 390.533.447-05", revisao.text)
        resposta, dados = self._registrar(revisao)
        self.assertIn("Pedido registrado", resposta.text)
        registro = self._registros()
        self.assertEqual(len(registro), 1)
        self.assertIn(registro.name, resposta.text)
        self.assertEqual(registro.tipo, "desistencia")
        self.assertTrue(registro.dentro_7_dias)
        self.assertEqual(registro.canal, "telefone")
        self.assertEqual(registro.atendeu_nome, "Rosana (telefone da recepção)")
        self.assertEqual(registro.usuario_id, self.recep)
        self.assertEqual(registro.vinculo_id, vinculo)
        self.assertTrue(vinculo.ativo, "NADA é cancelado")
        tarefa = registro.activity_ids.filtered(lambda a: a.user_id == self.gestor)
        self.assertIn("Desistência nos 7 dias", tarefa.summary)
        # obra 0811 (CD-14): o prazo da tarefa conta do dia DA UNIDADE (o código usa o fuso dela).
        # O `context_today` do teste (sem fuso: UTC) era o dia seguinte entre 21h e 24h de
        # Brasília e o teste falhava só nessa janela.
        self.assertEqual(tarefa.date_deadline, self.unidade._gz_hoje() + timedelta(days=1))
        notas = " ".join(vinculo.paciente_id.message_ids.mapped("body"))
        self.assertIn("Nada foi cancelado", notas)
        self.assertIn("Dentro dos 7 dias", notas)
        log = self.env["gz.recepcao.log"].sudo().search(
            [("usuario_id", "=", self.recep.id), ("ato", "=", "registrou_cancelamento")])
        self.assertEqual(log.campo, registro.name)
        # o mesmo formulário de novo (o duplo clique): não registra outra vez
        with mute_logger(*SILENCIO):
            self.url_open(CAMINHO, data=dados)
        self.assertEqual(len(self._registros()), 1)

    def test_fora_dos_7_dias_e_cancelamento(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        contrato = self.env["gz.recepcao.editar"]._gz_contrato_assinado(vinculo)
        dez = fields.Datetime.now() - timedelta(days=10)
        self.env.cr.execute("UPDATE gz_contrato SET data_assinatura = %s WHERE id = %s",
                            (dez, contrato.id))
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_adesao = %s "
                            "WHERE id = %s", (dez.date(), vinculo.id))
        self.env.invalidate_all()
        revisao = self._revisar(canal="balcao")
        self.assertIn("Fora dos 7 dias da assinatura", revisao.text)
        self._registrar(revisao)
        registro = self._registros()
        self.assertEqual(registro.tipo, "cancelamento")
        self.assertFalse(registro.dentro_7_dias)
        self.assertIn("Pedido de cancelamento", registro.activity_ids[:1].summary)

    def test_cpf_errado_dependente_futuro_e_outra_unidade_nao_registram(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self.assertIn("é de um dependente", self._revisar(cpf=DAVI_CPF).text)
        self.assertIn("Não encontramos contrato ativo", self._revisar(cpf="111.444.777-35").text)
        self.assertIn("Digite o CPF completo", self._revisar(cpf="123").text)
        amanha = (fields.Date.today() + timedelta(days=2)).isoformat()
        self.assertIn("não podem ser no futuro", self._revisar(data=amanha, hora="10:00").text)
        self.assertIn("Escolha por onde", self._revisar(canal="pombo").text)
        outra = self.env["res.company"].create({"name": "Outra unidade (r4)", "gz_rc_ligada": True})
        vinculo.convenio_id.sudo().convenio_company_id = outra
        self.assertIn("Não encontramos contrato ativo", self._revisar().text)
        self.assertFalse(self._registros())

    def test_registro_imutavel_e_so_pelo_sistema(self):
        self._contrato_aprovado()
        self._registrar(self._revisar())
        registro = self._registros()
        gestor = registro.with_user(self.gestor)
        self.assertTrue(gestor.read(["name"]), "o gestor lê")
        with self.assertRaises(UserError):
            gestor.write({"canal": "balcao"})
        with self.assertRaises(UserError):
            registro.write({"data_pedido": fields.Datetime.now()})
        with self.assertRaises(UserError):
            registro.unlink()
        with self.assertRaises(Exception):
            self.env["gz.recepcao.desistencia"].with_user(self.gestor).create({
                "empresa_id": self.unidade.id, "tipo": "desistencia", "canal": "balcao",
                "data_pedido": fields.Datetime.now()})
        # o gestor conclui a tarefa (é a gravação que o Odoo faz no registro)
        registro.activity_ids.filtered(lambda a: a.user_id == self.gestor).with_user(
            self.gestor).action_feedback(feedback="Liguei e combinei a ida à unidade")
        self.assertFalse(registro.activity_ids.filtered(lambda a: a.user_id == self.gestor))
