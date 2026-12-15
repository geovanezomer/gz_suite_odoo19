# -*- coding: utf-8 -*-
"""RPC dos termos da clínica (varredura da auditoria de 16/10/2026; decisao_a4 §1 AC3).

O vínculo (`gz.clinica.paciente.convenio`) é legível por qualquer usuário (ACL sem grupo, achado 3
— a AC5 cuida da leitura). Os botões "Reenviar termo" e "Imprimir termo" faziam tudo em `sudo`
logo depois dessa leitura: pelo `call_kw`, o portal e o usuário interno sem papel na clínica
reenviavam o termo de qualquer família (link novo, que derruba o que o titular tem) e criavam ou
geravam termos. Agora conferem quem altera o vínculo. `gz_transferir_titularidade` é API em
Python: privado.
"""
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos
from odoo.addons.gz_sign.tests.test_rpc_privado import RpcCaso


@tagged("post_install", "-at_install", "gz_termos", "gz_adesao_up", "gz_up_ac3")
class TestRpcTermos(RpcCaso, GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (RPC AC3)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano RPC AC3", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10,
            "trocas_periodo_meses": 12, "dependentes_max": 5})
        cls.portal = new_test_user(cls.env, login="ac3_portal_termo", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="ac3_interno_termo", groups="base.group_user")
        cls.recepcao = new_test_user(cls.env, login="ac3_recepcao_termo",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        # Família com o termo de adesão JÁ ENVIADO (aguardando o titular).
        cls.titular = cls._gz_paciente("Titular RPC AC3", vat="529.982.247-25",
                                       email="titular.ac3@example.com")
        cls.v_tit = cls.Vinculo.create({"paciente_id": cls.titular.id,
                                        "convenio_id": cls.convenio.id,
                                        "numero_identificacao": "UC-AC3-1"})
        cls.dep = cls.Vinculo.create({
            "paciente_id": cls._gz_paciente("Dependente RPC AC3").id,
            "convenio_id": cls.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": cls.titular.id, "numero_identificacao": "UC-AC3-1"})
        cls.Contrato._cron_gz_termos_enviar()
        # Família com o termo ainda NA FILA (rascunho, sem PDF).
        cls.titular2 = cls._gz_paciente("Titular Fila AC3", vat="111.444.777-35",
                                        email="fila.ac3@example.com")
        cls.v_fila = cls.Vinculo.create({"paciente_id": cls.titular2.id,
                                         "convenio_id": cls.convenio.id,
                                         "numero_identificacao": "UC-AC3-2"})

    def _termo(self, vinculo):
        vinculo.invalidate_recordset()
        return vinculo.gz_termo_contrato_id

    def test_premissas(self):
        self.assertEqual(self._termo(self.v_tit).estado, "em_assinatura")
        self.assertEqual(self._termo(self.v_fila).estado, "rascunho")

    def test_transferir_titularidade_e_privado(self):
        falhas = []
        for usuario in (self.portal, self.interno, self.recepcao):
            self._entrar(usuario)
            self._colher(falhas, self._privado, usuario.login, "gz.clinica.paciente.convenio",
                         "gz_transferir_titularidade", [self.v_tit.ids, self.dep.id])
        self._sem_falhas(falhas, "transferência de titularidade por RPC")
        self.dep.invalidate_recordset()
        self.assertEqual(self.dep.tipo_titularidade, "dependente")

    def test_reenviar_e_imprimir_conferem_quem_altera_o_vinculo(self):
        enviado = self._termo(self.v_tit)
        hash_antes = enviado.request_id.signatario_ids.token_hash
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            for metodo, vinculo in (("action_gz_termo_reenviar", self.v_tit),
                                    ("action_gz_termo_reenviar", self.v_fila),
                                    ("action_gz_termo_imprimir", self.v_fila)):
                self._colher(falhas, self._barrado, usuario.login,
                             "gz.clinica.paciente.convenio", metodo, [vinculo.ids])
        self._sem_falhas(falhas, "termo reenviado ou gerado por RPC")
        enviado.request_id.signatario_ids.invalidate_recordset()
        self.assertEqual(enviado.request_id.signatario_ids.token_hash, hash_antes,
                         "nenhum link novo saiu pelo RPC")
        fila = self._termo(self.v_fila)
        self.assertEqual(fila.estado, "rascunho", "nenhum PDF gerado pelo RPC")
        self.assertTrue(fila.envio_pendente, "o termo continua na fila")
        # Guarda: a recepção continua reenviando pela janela.
        self._entrar(self.recepcao)
        _resultado, erro = self._rpc("gz.clinica.paciente.convenio", "action_gz_termo_reenviar",
                                     [self.v_tit.ids], botao=True)
        self.assertFalse(erro, erro and erro.get("message"))
        enviado.request_id.signatario_ids.invalidate_recordset()
        self.assertNotEqual(enviado.request_id.signatario_ids.token_hash, hash_antes)

    def test_link_da_pagina_de_termos_continua_do_administrador(self):
        """Guarda: `action_gerar` já conferia antes do `sudo`; o `unlink` passou a conferir."""
        link = self.env["gz.termo.link"].create({"name": "Ana — AC3",
                                                 "company_id": self.env.company.id})
        falhas = []
        for usuario in (self.portal, self.interno):
            self._entrar(usuario)
            self._colher(falhas, self._barrado, usuario.login, "gz.termo.link", "action_gerar",
                         [link.ids])
            self._colher(falhas, self._barrado, usuario.login, "gz.termo.link", "unlink",
                         [link.ids], botao=False)
        self._sem_falhas(falhas, "link da página de termos por RPC")
        link.invalidate_recordset()
        self.assertTrue(link.exists())
        self.assertFalse(link.token_hash)
