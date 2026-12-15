# -*- coding: utf-8 -*-
"""FE3 (19/10/2026, entrega 1910a): o aviso "Termo não gerado" (E1-M1) depois da reauditoria da e2.

* **E2-4** (auditor de segurança, `e2x_06`): qualquer gravação de `envio_erro` disparava o aviso, com
  o texto de quem gravou — a recepção da unidade gravava pelo RPC "Ligue para 48 99999-0000 e
  acesse https://falso.example/pagar", e o texto entrava na atividade do responsável, dentro da
  frase do sistema. Agora o campo só é gravado pelo envio (a ponte recusa fora do `sudo`) e o aviso
  parte do próprio envio (`_gz_termo_envio_falhou`), não da gravação.
* **Ce2-M2** (auditor funcional, `r_termo_sem_canal.py`): o recado mandava usar "Gerar novo termo",
  que não aparecia (sem `termo_alerta`) nem funcionava ("Este pedido não tem termo recusado nem
  vencido") para o termo que não nasceu. Agora o botão vale também para ele: corrigido o telefone da
  unidade, a secretária gera o termo pelo próprio pedido, ele sai e o associado recebe o link; o
  recado diz esse caminho (o dado da unidade é do administrador).

Rodar: --test-tags gz_up_fe1
"""
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from .test_adesao import ENVIO, _Base
from .test_jornada import _Jornada, _digitos, _pessoa

CANAL = ("<p>Termo de {{ contratante.nome }}. Canal do encarregado de dados: "
         "{{ empresa.encarregado_contato }}.</p>")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fe1")
class TestE3AvisoSoPeloEnvio(TransactionCase, _Base):
    """E2-4: o caso do auditor (`e2x_06`) — a mesma montagem do teste da FE2."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.env["ir.config_parameter"].sudo().set_param("gz_termos.adesao_auto", "False")
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.write({"phone": False, "email": False})
        self.resp = new_test_user(self.env, login="e3_resp_unidade", groups="base.group_user",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, [self.unidade.id])])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.resp.ids)]
        self.recep = new_test_user(
            self.env, login="e3_recep_unidade",
            groups="base.group_user,gz_clinica.group_recepcao,gz_contratos.group_gz_contrato_user,"
                   "gz_sign.group_gz_sign_user",
            company_id=self.unidade.id, company_ids=[(6, 0, [self.unidade.id])])
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      {"status": "sent", "phone": fone})
        trava.start()
        self.addCleanup(trava.stop)
        tipo = self.env["gz.contrato.tipo"].create(
            {"name": "Termo E3 canal", "codigo": "TE3C", "empresa_assina": False})
        modelo = self.env["gz.contrato.modelo"].create({"name": "Termo E3 canal",
                                                        "tipo_id": tipo.id})
        versao = self.env["gz.contrato.modelo.versao"].create({"modelo_id": modelo.id,
                                                               "corpo": CANAL})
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

    def _avisos(self):
        return self.pedido.activity_ids.filtered(
            lambda a: (a.summary or "").startswith("Termo não gerado"))

    def _textos(self):
        return " ".join([str(a.note) for a in self._avisos()]
                        + [str(m.body) for m in self.pedido.message_ids])

    def test_e2_4_texto_da_recepcao_nao_vira_aviso_do_sistema(self):
        self.contrato._gz_termo_enviar_agora()
        self.assertEqual(len(self._avisos()), 1, "guarda: o envio que falha avisa a equipe")
        falso = "Ligue para 48 99999-0000 e acesse https://falso.example/pagar"
        with self.assertRaises(AccessError):
            self.contrato.with_user(self.recep).write({"envio_erro": falso})
        self.assertNotIn("falso.example", self._textos(),
                         "texto do usuário publicado como aviso do sistema")
        self.assertIn("não tem telefone nem e-mail no cadastro", str(self._avisos().note))

    def test_e2_4_aviso_parte_do_envio_e_nao_da_gravacao(self):
        """Nem uma gravação do servidor fora do envio cria o aviso: ele nasce do envio que falha."""
        self.contrato.write({"envio_erro": "gravado fora do envio"})
        self.assertFalse(self._avisos(), "aviso disparado por uma gravação, não pelo envio")
        self.assertNotIn("gravado fora do envio", self._textos())


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fe1")
class TestE3GerarOTermoQueNaoSaiu(TransactionCase, _Jornada):
    """Ce2-M2: a jornada do auditor funcional — o associado envia a inclusão pelo celular, a unidade
    está sem telefone nem e-mail, o termo (que cita o canal do encarregado) não nasce."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        icp = self.env["ir.config_parameter"].sudo()
        for evento in ("adesao", "inclusao"):
            tipo = self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)
            modelo = self.env["gz.contrato.modelo"].create({"name": "Termo %s E3 canal" % evento,
                                                            "tipo_id": tipo.id})
            versao = self.env["gz.contrato.modelo.versao"].create({"modelo_id": modelo.id,
                                                                   "corpo": CANAL})
            versao.action_publicar()
            icp.set_param("gz_termos.%s_modelo_id" % evento, str(modelo.id))
        # o termo de adesão que o vínculo do cenário pôs na fila (com o texto de antes) não conta
        for termo in self.env["gz.contrato"].sudo().search([("vinculo_id", "=", self.vinculo.id)]):
            termo.envio_pendente = False
            termo.action_cancelar()
        self.unidade.write({"phone": False, "email": False})
        self.sec = new_test_user(self.env, login="e3_secretaria_unidade",
                                 groups="gz_clinica_adesao.group_conferencia",
                                 company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, (self.resp | self.sec).ids)]

    def _enviado_sem_termo(self):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "cpf": _digitos(self.titular.vat),
            "company_id": self.unidade.id})
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(self._codigo())
        self.envios.clear()
        adesao._gz_incluir([_pessoa("Ana Souza Lima")])
        return adesao

    def _avisos(self, adesao):
        return adesao.activity_ids.filtered(
            lambda a: (a.summary or "").startswith("Termo não gerado"))

    def test_ce2_m2_secretaria_gera_o_termo_depois_de_corrigido(self):
        adesao = self._enviado_sem_termo()
        falhou = adesao._gz_termos().filtered("envio_erro")
        self.assertTrue(falhou, "premissa: o termo não saiu (%s)" % adesao._gz_termos().mapped(
            lambda c: (c.name, c.estado, c.envio_erro)))
        self.assertIn("não tem telefone nem e-mail no cadastro", falhou.envio_erro)
        aviso = self._avisos(adesao).filtered(lambda a: a.user_id == self.sec)
        self.assertEqual(len(aviso), 1, "a secretária da unidade recebe o aviso")
        self.assertIn("Gerar novo termo", str(aviso.note))
        self.assertIn("administrador", str(aviso.note),
                      "o recado diz quem corrige o cadastro da unidade")
        # o dado ainda falta: "Gerar novo termo" diz o motivo e nada muda
        with self.assertRaisesRegex(UserError, "telefone nem e-mail"):
            adesao.with_user(self.sec).action_novo_termo()
        self.assertEqual(adesao._gz_termos().filtered("envio_erro"), falhou)
        # o administrador corrige o telefone da unidade; a secretária gera pelo próprio pedido
        self.unidade.write({"phone": "(48) 3436-9000"})
        self.envios.clear()
        adesao.with_user(self.sec).action_novo_termo()
        novo = adesao._gz_termo_para_assinar()
        self.assertTrue(novo, "o termo novo saiu")
        self.assertNotEqual(novo, falhou)
        self.assertEqual(falhou.estado, "cancelado")
        self.assertFalse(novo.envio_erro)
        self.assertEqual(novo.request_id.state, "enviado")
        self.assertIn("+55 (48) 3436-9000", str(novo.corpo_renderizado))
        self.assertEqual(adesao.estado, "aguardando_assinatura")
        self.assertFalse(self._avisos(adesao), "o aviso \"Termo não gerado\" foi resolvido")
        self.assertTrue(adesao.message_ids.filtered(
            lambda m: "Termo novo gerado" in str(m.body or "") and self.sec.name in str(m.body)))
        self._rodar()
        self.assertTrue([m for m in self._ao_titular() if "esperando a sua assinatura" in m["texto"]],
                        "o associado recebe o link para assinar")

    def test_ce2_m2_botao_aparece_para_o_termo_que_nao_saiu(self):
        adesao = self._enviado_sem_termo()
        self.assertTrue(adesao.with_user(self.sec).gz_termo_nao_saiu)
        visoes = self.env["gz.clinica.adesao"].with_user(self.sec).get_views([(False, "form")])
        form = etree.fromstring(visoes["views"]["form"]["arch"])
        [botao] = form.xpath("//header/button[@name='action_novo_termo']")
        self.assertIn("gz_termo_nao_saiu", botao.get("invisible"))
        # guarda: pedido com o termo enviado não ganha o botão nem gera outro termo
        self.unidade.write({"phone": "(48) 3436-9000"})
        adesao.with_user(self.sec).action_novo_termo()
        self.assertFalse(adesao.gz_termo_nao_saiu)
        with self.assertRaisesRegex(UserError, "continua valendo"):
            adesao.with_user(self.sec).action_novo_termo()
