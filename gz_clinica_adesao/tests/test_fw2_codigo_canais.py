# -*- coding: utf-8 -*-
"""FW2 (22/10/2026): o funil do site e o código pelos DOIS canais.

Decisões do dono:
A. tela 1 = CPF (o convênio onde está); tela 2 = celular E e-mail na mesma tela, os dois
   obrigatórios (formato conferido); depois o código. O e-mail daqui É o do titular: a etapa dos
   dados não pede de novo, e ele continua obrigatório.
B/C. O MESMO código SEMPRE pelos dois canais — o e-mail primeiro e na hora, depois o WhatsApp com
   espera curta e disjuntor; nenhuma exceção da Evolution chega à pessoa.
D. O aviso da tela conforme o resultado; "Corrigir celular ou e-mail" e "Reenviar código" com teto
   por CPF, por conexão e por e-mail de destino.
E. A evidência registra os canais e o resultado de cada envio; WhatsApp que falhou → o celular não
   conta como confirmado (o selo da conferência).

Contra a base (entrega-2210a): a rota do celular não pedia e-mail, o código ia só pelo WhatsApp e a
Evolution fora do ar dava "Não conseguimos enviar o código agora".
"""
import re
from unittest.mock import MagicMock, patch

import requests

from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import contato_de_teste

# Só o que já existia antes da FW2 no import do arquivo (o vermelho roda contra a base).
from odoo.addons.whatsapp_mkt.models import wl_provider

from .test_adesao import ENVIO
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR
from .test_m2_funil_curto import DEP, _M2

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
CANAL = "odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal"
REAL = wl_provider.send_text_safe
TEMPO_ESGOTADO = requests.exceptions.ReadTimeout("Read timed out. (read timeout=3)")
EMAIL = "maria.fw2@gmail.com"
AVISO_DONO = ("O servidor de WhatsApp está indisponível ou sobrecarregado no momento, mas o código "
              "também foi enviado para o seu e-mail m•••@gmail.com. Acesse seu e-mail e prossiga.")


class _Fw2(_M2):
    """O site por RPC com o WhatsApp de verdade até o provedor (o provedor é simulado) e o e-mail
    do modo de teste (fica na fila; o envio imediato conta como aceito, salvo quando simulado)."""

    def setUp(self):
        super().setUp()
        self.provedor = MagicMock()
        self.provedor.send_text.return_value = {"provider_message_id": "x"}
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "0")
        ICP.set_param("gz_adesao.limite_ip_hora", "100")
        ICP.set_param("gz_adesao.limite_sessao_hora", "100")

        def enviar(env, fone, texto, source=None, **kw):
            resultado = REAL(env, fone, texto, source=source, **kw)
            if resultado.get("status") == "sent":
                self.enviados.append((fone, texto))
            self.chamadas.append(dict(kw, fone=fone, texto=texto, source=source,
                                      status=resultado.get("status")))
            return resultado
        for trava in (patch(ENVIO, side_effect=enviar), patch(PROVEDOR, return_value=self.provedor)):
            trava.start()
            self.addCleanup(trava.stop)

    def _emails(self, adesao=None):
        adesao = adesao or self._adesao()
        return self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.clinica.adesao"), ("res_id", "=", adesao.id),
            ("subject", "=", "Seu código de acesso Convsul")], order="id")

    def _codigo_do_email(self, adesao=None):
        corpo = str(self._emails(adesao)[-1:].body_html)
        candidatos = re.findall(r">\s*(\d{6})\s*<", corpo)
        self.assertTrue(candidatos, "o código no corpo do e-mail")
        return candidatos[-1]

    def _identificar(self, cpf=CPF_NOVO):
        r = self._rpc("/adesao/api/identificar", cpf=cpf, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        return r


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw2")
class TestFw2Funil(_Fw2, HttpCase):

    def test_cpf_depois_celular_e_email_os_dois_obrigatorios(self):
        self._identificar()
        sem_email = self._rpc("/adesao/api/celular", celular="(48) 99123-4567")
        self.assertFalse(sem_email["ok"])
        self.assertIn("Informe o seu e-mail", sem_email["erro"])
        ruim = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email="maria@gmail")
        self.assertFalse(ruim["ok"])
        self.assertIn("Confira o e-mail", ruim["erro"])
        self.provedor.send_text.assert_not_called()
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["situacao"], "ambos")
        self.assertEqual(r["aviso"], "Enviamos o código para o seu WhatsApp ****4567 e para o seu "
                                     "e-mail m•••@gmail.com.")
        adesao = self._adesao()
        self.assertEqual(adesao.t_email, EMAIL, "o e-mail da tela 2 é o do titular")
        [email] = self._emails()
        self.assertEqual(email.email_to, EMAIL)
        self.assertFalse(re.search(r"\d", email.subject), "o assunto sem o código")
        codigo = self._codigo_do_email()
        self.assertIn(codigo, self.enviados[-1][1], "o MESMO código no WhatsApp")
        info = self._rpc("/adesao/api/codigo", codigo=codigo)
        self.assertTrue(info["ok"] and info["cadastro"])
        # os dados não pedem o e-mail de novo — e ele continua obrigatório (vem da tela 2)
        dados = {k: v for k, v in DADOS_TITULAR.items() if k != "email"}
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados, documentos_depois=True)["ok"])
        self.assertEqual(self._adesao().t_email, EMAIL)
        self.assertFalse(self._adesao().celular_nao_confirmado)

    def test_evolution_fora_tela_com_o_aviso_e_o_email_enviado(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar()
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["situacao"], "so_email")
        self.assertEqual(r["aviso"], AVISO_DONO)
        self.assertFalse(r["whatsapp"])
        adesao = self._adesao()
        self.assertIn("WhatsApp +55 (48) 99123-4567: NÃO aceito (WhatsApp indisponível)",
                      adesao.codigo_canais)
        self.assertIn("e-mail maria.fw2@gmail.com: aceito pelo servidor de e-mail",
                      adesao.codigo_canais)
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo_do_email())
        self.assertTrue(info["ok"], info)
        adesao.invalidate_recordset()
        self.assertTrue(adesao.celular_nao_confirmado, "o celular NÃO conta como confirmado")
        self.assertIn("Celular não confirmado", adesao.alertas)

    def test_disjuntor_evita_a_segunda_tentativa(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar()
        self.assertTrue(self._rpc("/adesao/api/celular", celular="(48) 99123-4567",
                                  email=EMAIL)["ok"])
        self.assertEqual(self.provedor.send_text.call_count, 1)
        self.assertTrue(self._rpc("/adesao/api/reiniciar")["ok"])
        self._identificar("111.444.777-35")
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-0001", email="outra@gmail.com")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["aviso"], AVISO_DONO.replace("m•••@gmail.com", "o•••@gmail.com"))
        self.assertEqual(self.provedor.send_text.call_count, 1, "a 2ª nem foi à Evolution")
        self.assertEqual(self.chamadas[-1]["status"], "failed")

    def test_email_falhou_so_o_whatsapp(self):
        self._identificar()
        with patch(CANAL + "._gz_email_despachar",
                   return_value={"ok": False, "fila": True, "erro": "530 recusado"}):
            r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["situacao"], "so_whatsapp")
        self.assertEqual(r["aviso"], "Enviamos o código só para o seu WhatsApp ****4567: não "
                                     "conseguimos enviar para o seu e-mail m•••@gmail.com agora.")

    def test_os_dois_falharam_tentar_de_novo_sem_perder_nada(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar()
        with patch(CANAL + "._gz_email_despachar",
                   return_value={"ok": False, "fila": True, "erro": "sem servidor"}):
            r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertFalse(r["ok"])
        self.assertIn("o WhatsApp e o e-mail falharam", r["erro"])
        self.assertIn("Tentar de novo", r["erro"])
        adesao = self._adesao()
        self.assertFalse(adesao.sudo().codigo_hash, "nenhum código vale")
        self.assertEqual(adesao.codigo_envios, 0, "não gasta o limite")
        self.assertFalse(self._emails(), "o e-mail do código que não vale sai da fila")
        self.assertEqual(adesao.estado, "identificando")
        # "Tentar de novo" (com o e-mail de volta): sai na hora
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["situacao"], "so_email")

    def test_reenviar_em_seguida_nao_manda_outro(self):
        self._identificar()
        primeiro = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(primeiro["ok"])
        r = self._rpc("/adesao/api/reenviar")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["aviso"], primeiro["aviso"])
        self.assertEqual(self.provedor.send_text.call_count, 1, "duas abas, um código só")
        self.assertEqual(len(self._emails()), 1)

    def test_corrigir_o_email_manda_ao_novo(self):
        self._identificar()
        self.assertTrue(self._rpc("/adesao/api/celular", celular="(48) 99123-4567",
                                  email="errado@gmail.com")["ok"])
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertEqual([m.email_to for m in self._emails()], ["errado@gmail.com", EMAIL])
        self.assertEqual(self._adesao().t_email, EMAIL)

    def test_teto_por_email_de_destino(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_codigo_email_dia", "2")
        for n, cpf in enumerate(("390.533.447-05", "111.444.777-35")):
            self._rpc("/adesao/api/reiniciar")
            self._identificar(cpf)
            self.assertTrue(self._rpc("/adesao/api/celular", celular="(48) 99123-000%d" % n,
                                      email=EMAIL)["ok"])
        self._rpc("/adesao/api/reiniciar")
        self._identificar("137.972.620-43")
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-0009", email=EMAIL)
        self.assertFalse(r["ok"])
        self.assertIn("Muitos códigos enviados para este e-mail hoje", r["erro"])

    def test_teto_por_conexao(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_codigo_ip_hora", "2")
        for n, cpf in enumerate(("390.533.447-05", "111.444.777-35")):
            self._rpc("/adesao/api/reiniciar")
            self._identificar(cpf)
            self.assertTrue(self._rpc("/adesao/api/celular", celular="(48) 99123-000%d" % n,
                                      email="p%d@gmail.com" % n)["ok"])
        self._rpc("/adesao/api/reiniciar")
        self._identificar("137.972.620-43")
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-0009", email="p9@gmail.com")
        self.assertFalse(r["ok"])
        self.assertIn("desta conexão", r["erro"])

    def test_teto_por_cpf(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_cpf_dia", "1")
        self._identificar()
        self.assertTrue(self._rpc("/adesao/api/celular", celular="(48) 99123-4567",
                                  email=EMAIL)["ok"])
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4568", email="b@gmail.com")
        self.assertFalse(r["ok"])
        self.assertIn("Muitos códigos enviados para este CPF hoje", r["erro"])

    def test_registro_dos_envios_com_os_canais(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._identificar()
        self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        registro = self.env["gz.clinica.adesao.codigo"].sudo().search(
            [("adesao_id", "=", self._adesao().id)])
        self.assertEqual(len(registro), 1)
        self.assertEqual((registro.situacao, registro.whatsapp_ok, registro.email_ok),
                         ("so_email", False, True))
        self.assertEqual((registro.email_mascarado, registro.celular_mascarado),
                         ("m•••@gmail.com", "****4567"))
        self.assertEqual(registro.cpf, "39053344705")
        self.assertTrue(registro.ip)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw2")
class TestFw2Evidencia(_Fw2, HttpCase):
    """O resultado de cada canal vai para a evidência da assinatura (gz_sign)."""

    def _ate_revisar_fw2(self):
        self._identificar()
        r = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo_do_email())["ok"])
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, email=""),
                                  documentos_depois=True)["ok"])
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertTrue(r["ok"], r)
        adesao = self._adesao()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        return adesao

    def test_codigo_so_pelo_email_assina_e_a_prova_diz_os_canais(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        adesao = self._ate_revisar_fw2()
        self.provedor.send_text.side_effect = None
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        signatario = adesao.contrato_id.request_id.signatario_ids.filtered(
            lambda s: s.state == "assinado").sudo()
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_email")
        self.assertEqual(signatario.autenticacao_previa_email, "m•••@gmail.com")
        self.assertFalse(signatario.autenticacao_previa_destino, "o celular não foi provado")
        self.assertIn("WhatsApp +55 (48) 99123-4567: NÃO aceito", signatario.autenticacao_previa_canais)
        self.assertIn("e-mail maria.fw2@gmail.com: aceito pelo servidor de e-mail",
                      signatario.autenticacao_previa_canais)
        # política única de máscara (27/10/2026): a evidência do contrato leva os dados inteiros
        self.assertIn(EMAIL, signatario.autenticacao_previa_canais)

    def test_os_dois_canais_na_prova(self):
        adesao = self._ate_revisar_fw2()
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        signatario = adesao.contrato_id.request_id.signatario_ids.filtered(
            lambda s: s.state == "assinado").sudo()
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp_email")
        self.assertEqual(signatario.autenticacao_previa_destino, "****4567")
        self.assertEqual(signatario.autenticacao_previa_email, "m•••@gmail.com")
        self.assertIn("aceito pelo provedor", signatario.autenticacao_previa_canais)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fw2")
class TestFw2Destino(_Fw2, HttpCase):
    """Para onde vai o e-mail quando o CPF já tem cadastro (DECISÃO A VALIDAR), e o código de
    ver/alterar/assinar (o "código novo" depois do Corrigir/Devolver da área)."""

    def test_cadastro_com_email_recebe_no_email_do_cadastro(self):
        contato_de_teste(self.titular, email="marina.cadastro@hotmail.com")
        r = self._identificar("529.982.247-25")
        self.assertTrue(r["encontrado"])
        c = self._rpc("/adesao/api/celular", email="outro.digitado@gmail.com")
        self.assertTrue(c["ok"], c)
        adesao = self._adesao_por_cpf("52998224725")
        self.assertEqual([m.email_to for m in self._emails(adesao)], ["marina.cadastro@hotmail.com"])
        self.assertIn("m•••@hotmail.com", c["aviso"])
        self.assertEqual(adesao.t_email, "outro.digitado@gmail.com")
        self.assertIn("diferente do e-mail do cadastro", adesao.alertas)

    def test_email_de_alguem_da_equipe_nao_recebe(self):
        # Obra 0811 (revisão do N2b, Importante 4 — mudado de propósito): o e-mail de alguém da
        # equipe não é mais aceito calado (o código ia só ao WhatsApp e o e-mail virava o do
        # titular): a tela recusa com a frase neutra, pela regra do núcleo, e nada sai.
        self.env["res.users"].create({"name": "Recepcionista Teste", "login": "rec.fw2@gmail.com",
                                      "email": "rec.fw2@gmail.com"})
        self._identificar()
        c = self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email="rec.fw2@gmail.com")
        self.assertFalse(c["ok"], c)
        self.assertIn("não pode ser usado neste pedido", c["erro"])
        self.assertFalse(self._emails())

    def test_codigo_de_editar_e_assinar_tambem_pelos_dois(self):
        self._identificar()
        self._rpc("/adesao/api/celular", celular="(48) 99123-4567", email=EMAIL)
        self._rpc("/adesao/api/codigo", codigo=self._codigo_do_email())
        adesao = self._adesao()
        adesao.sudo().estado = "aguardando_assinatura"       # enviado, esperando a assinatura
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        final = adesao._gz_enviar_codigo_edicao()
        self.assertEqual(final, "4567")
        self.assertEqual(adesao.codigo_situacao, "so_email")
        self.assertEqual(adesao.codigo_aviso, AVISO_DONO)
        self.assertIn("indisponível ou sobrecarregado", adesao.codigo_aviso_equipe)
        self.assertEqual(len(self._emails()), 2)

    def _adesao_por_cpf(self, cpf):
        return self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", cpf)], order="id desc",
                                                           limit=1)
