# -*- coding: utf-8 -*-
"""FE2 (19/10/2026, entrega 1910a, E1-M1): o termo que não pôde ser gerado não fica calado.

O caso do auditor funcional (`aud_func/e1/r_termo_sem_canal.py`): o texto do termo cita o canal do
encarregado (`{{ empresa.encarregado_contato }}`, como o dono pode escrever no modelo) e a unidade
está sem telefone e sem e-mail no cadastro. O associado ouvia "falta só assinar", mas o termo não
era gerado: o recado ("A empresa … não tem telefone nem e-mail…") ia só para o `envio_erro` do
contrato e para o log — nada no pedido, nenhuma atividade, e em 30 dias o pedido se encerrava
"porque não assinou". Agora: nota no pedido e UMA atividade a cada responsável da unidade.

Rodar: --test-tags gz_up_fe1
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged

from .test_adesao import ENVIO, _Base


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fe1")
class TestE2TermoNaoGerado(TransactionCase, _Base):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.env["ir.config_parameter"].sudo().set_param("gz_termos.adesao_auto", "False")
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.write({"phone": False, "email": False})
        self.resp = new_test_user(self.env, login="e2_resp_unidade", groups="base.group_user",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, [self.unidade.id])])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.resp.ids)]
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      {"status": "sent", "phone": fone})
        trava.start()
        self.addCleanup(trava.stop)
        tipo = self.env["gz.contrato.tipo"].create(
            {"name": "Termo E2 canal", "codigo": "TE2C", "empresa_assina": False})
        modelo = self.env["gz.contrato.modelo"].create({"name": "Termo E2 canal",
                                                        "tipo_id": tipo.id})
        versao = self.env["gz.contrato.modelo.versao"].create({
            "modelo_id": modelo.id,
            "corpo": "<p>Termo de {{ contratante.nome }}. Canal do encarregado de dados: "
                     "{{ empresa.encarregado_contato }}.</p>"})
        versao.action_publicar()
        tipo.modelo_id = modelo
        self.contrato = self.env["gz.contrato"].sudo().create({
            "tipo_id": tipo.id, "company_id": self.unidade.id, "envio_pendente": True,
            "parte_ids": [(0, 0, {"papel": "contratante", "partner_id": self.titular.id,
                                  "nome": self.titular.name, "telefone": self.titular.phone,
                                  "email": "marina@example.com"})]})
        self.pedido = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.convenio.id, "company_id": self.unidade.id,
            "cpf": "52998224725", "tipo": "inclusao", "estado": "aguardando_assinatura",
            "celular": "48999887766", "termo_ids": [(4, self.contrato.id)]})

    def _atividades(self):
        return self.pedido.activity_ids.filtered(
            lambda a: (a.summary or "").startswith("Termo não gerado"))

    def test_e1_m1_unidade_sem_canal_avisa_a_equipe(self):
        self.contrato._gz_termo_enviar_agora()
        self.assertEqual(self.contrato.estado, "rascunho", "o termo não foi gerado")
        self.assertIn("não tem telefone nem e-mail no cadastro", self.contrato.envio_erro)
        atividade = self._atividades()
        self.assertEqual(len(atividade), 1, "uma atividade ao responsável da unidade")
        self.assertEqual(atividade.user_id, self.resp)
        self.assertEqual(atividade.summary, "Termo não gerado: %s" % self.titular.name)
        self.assertIn("não tem telefone nem e-mail no cadastro", str(atividade.note))
        notas = " ".join(str(m.body) for m in self.pedido.message_ids)
        self.assertIn("não foi gerado", notas)
        # de novo (reenvio que falha outra vez): continua UMA
        self.contrato.write({"envio_pendente": True})
        self.contrato._gz_termo_enviar_agora()
        self.assertEqual(len(self._atividades()), 1)

    def test_e1_m1_guarda_com_telefone_o_termo_sai(self):
        self.unidade.write({"phone": "(48) 3436-9000"})
        self.contrato._gz_termo_enviar_agora()
        self.assertFalse(self.contrato.envio_erro, self.contrato.envio_erro)
        self.assertIn("+55 (48) 3436-9000", str(self.contrato.corpo_renderizado))
        self.assertFalse(self._atividades())
