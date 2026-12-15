# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): a fila do autoatendimento no modo restrito do WhatsApp.

Decisão do dono: no modo restrito só saem o código de validação e os envios manuais. Contra o
código anterior: a mensagem automática nascia "pendente" e a rotina a mandava; o código não levava
a marca de código; o Reenviar não sabia reenviar o que o restrito reteve; a tela prometia a cópia
no WhatsApp.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_adesao import ENVIO, _Base

FONTE = "gz_clinica_adesao_fila"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw1")
class TestFw1FilaAdesao(TransactionCase, _Base):

    def setUp(self):
        super().setUp()
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        self.ICP.search([("key", "like", "wl.conexao_%")]).unlink()
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = "America/Sao_Paulo"
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.envios = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **marcas):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or "", **marcas})
        return {"status": "sent", "phone": fone}

    def _pedido(self, estado="concluida", **vals):
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": self.unidade.id,
                 "cpf": "52998224725", "tipo": "inclusao", "estado": estado,
                 "celular": "48999887766"}
        dados.update(vals)
        return self.Adesao.create(dados)

    def _rodar(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    def _da_fila(self):
        return [e for e in self.envios if e["fonte"].startswith(FONTE)]

    def test_automatica_nasce_retida_e_nao_chama_o_envio(self):
        pedido = self._pedido()
        envio = pedido._gz_avisar("aprovado")
        self.assertEqual(envio.estado, "restrito")
        self.assertIn("modo restrito", envio.erro)
        self._rodar()
        self.assertEqual(self._da_fila(), [])
        self.assertTrue(pedido.gz_wa_retida)

    def test_pendente_de_antes_fica_retida_e_normal_nao_solta(self):
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        pedido = self._pedido()
        with patch.object(type(self.env["gz.clinica.adesao.envio"]), "_gz_chamar_rotina"):
            envio = pedido._gz_avisar("aprovado")
        self.assertEqual(envio.estado, "pendente")
        self.ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        self._rodar()
        self.assertEqual((envio.estado, self._da_fila()), ("restrito", []))
        # de volta ao Normal: o retido NÃO sai (rajada bloquearia o número de novo)
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        self._rodar()
        self.assertEqual((envio.estado, self._da_fila()), ("restrito", []))

    def test_reenviar_da_equipe_e_manual_e_sai_no_restrito(self):
        pedido = self._pedido()
        retida = pedido._gz_avisar("aprovado")
        self.assertEqual(retida.estado, "restrito")
        pedido.action_gz_reenviar_nao_entregues()
        novo = pedido.envio_ids.filtered(lambda e: e.id != retida.id and e.momento == "aprovado")
        self.assertTrue(novo.manual)
        self._rodar()
        self.assertEqual(novo.estado, "enviado")
        [saiu] = self._da_fila()
        self.assertTrue(saiu.get("manual"))
        self.assertFalse(pedido.gz_wa_retida, "saiu uma depois da retida")

    def test_marca_de_contexto_nao_vaza_para_aviso_automatico(self):
        """Segurança FW1-I1 (c): o manual é ARGUMENTO do envio pedido; um aviso automático
        disparado na mesma chamada (mesmo com a marca no contexto) fica retido."""
        pedido = self._pedido()
        envio = pedido.with_context(gz_wa_manual=True)._gz_avisar("aprovado")
        self.assertEqual((envio.estado, envio.manual), ("restrito", False))
        manual = pedido._gz_avisar("aprovado", chave="aprovado:manual", manual=True)
        self.assertEqual((manual.estado, manual.manual), ("pendente", True))

    def test_codigo_sai_marcado_como_codigo(self):
        pedido = self._pedido(estado="aguardando_assinatura")
        self.assertTrue(pedido._gz_disparar_codigo("48999887766", "Seu código: 123456"))
        [saiu] = [e for e in self.envios if e["fonte"] == "gz_clinica_adesao"]
        self.assertTrue(saiu.get("codigo"))

    def test_reenvio_pela_pagina_e_recusado_no_restrito(self):
        pedido = self._pedido(estado="aguardando_assinatura")
        with self.assertRaisesRegex(UserError, "não mandamos o link pelo WhatsApp"):
            pedido._gz_reenviar_assinatura()

    def test_tela_nao_promete_whatsapp_no_restrito(self):
        pedido = self._pedido(estado="aguardando_assinatura", tipo="cadastro",
                              t_email="marina@example.com")
        info = pedido._gz_fotos_da_tela()
        self.assertFalse(info["copia"], "a cópia não vai pelo WhatsApp no restrito")
        self.assertTrue(info["copia_email"], "a tela fala do e-mail")
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        info = pedido._gz_fotos_da_tela()
        self.assertTrue(info["copia"])
        self.assertFalse(info["copia_email"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw1")
class TestFw1CronsNaoReligam(TransactionCase):
    """O dono desligou rotinas em produção: o -u (o XML recarregado em modo update) não pode
    religá-las. Com `active` declarado no XML (sem noupdate), voltavam a True."""

    def test_update_nao_religa(self):
        from odoo.tools import convert_file
        crons = self.env["ir.cron"].search([("id", "in", [
            self.env.ref(x).id for x in (
                "gz_clinica_adesao.cron_gz_clinica_adesao_avisos",
                "gz_clinica_adesao.cron_gz_clinica_adesao_prazo",
                "gz_clinica_adesao.cron_gz_clinica_adesao_parados",
                "gz_clinica_adesao.cron_gz_clinica_adesao_recuperar",
                "gz_clinica_adesao.cron_gz_clinica_adesao_convite_limpar",
                "gz_clinica_adesao.cron_gz_clinica_adesao_expirar",
                "gz_clinica_adesao.cron_gz_clinica_adesao_lembretes",
                "gz_clinica_adesao.cron_gz_clinica_adesao_encerrar",
                "gz_clinica_adesao.cron_gz_clinica_adesao_resumo")])])
        self.assertEqual(len(crons), 9)
        crons.write({"active": False})
        for arquivo in ("data/dados.xml", "data/rotinas_dados.xml"):
            convert_file(self.env, "gz_clinica_adesao", arquivo, {}, mode="update",
                         noupdate=False)
        crons.invalidate_recordset()
        self.assertEqual(set(crons.mapped("active")), {False})
