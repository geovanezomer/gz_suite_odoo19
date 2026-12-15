# -*- coding: utf-8 -*-
"""Jornada do solicitante: uma mensagem só no envio, link pessoal que sobrevive ao "Assinar agora",
termo recusado/vencido, novo termo, reenvio com código, AUT na página de termos (decisao_admin §3:
A2, A2', A4, A4m, A11, F5, rodapé, Pág.+). Dona: AD2E (onda a2).

Cada teste falha contra o código da onda a1 (tag `adesao_w1`):
* A2/A2' — no envio, o `gz_sign` gerava o token e mandava o link DELE pelo WhatsApp (sem o rodapé
  da unidade, fora da fila) e o autoatendimento mandava outro ("Recebemos o seu pedido"); o
  "Assinar agora" gerava um segundo token e o link que acabara de chegar deixava de valer
  (`main.py` /adesao/assinar; `gz_sign_request.py` `_gz_entregar_links`); o lembrete diário do
  `gz_sign` mandava mais um link;
* A4 — só "assinado" movia o pedido: recusa e prazo vencido o deixavam "aguardando assinatura"
  para sempre, e reenviar o vencido dava "Ajuste o Válido até";
* A4m — os pedidos já parados assim não tinham migração;
* A11 — reenviar a assinatura bastava o CPF digitado;
* rodapé — o código de confirmação da assinatura (gz_sign) saía sem o rodapé do processo;
* F5 — a atividade do termo do site ia ao administrador, nunca ao responsável da unidade;
* Pág.+ — a página de termos não mostrava o nº AUT nem a situação do pedido.

O WhatsApp é SEMPRE simulado (`patch` de `send_text_safe`, importado dentro da função). A fila é
rodada direto (`_cron_envios`). Os termos são reais (gerados e enviados pelo `gz_sign`; no modo de
teste o relatório sai em HTML).
"""
import base64
import importlib.util
import json
import pathlib
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import contato_de_teste
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos
from ..models.mensagens import RODAPE_PROCESSO
from .test_adesao import CPF_TITULAR, ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

FUSO = "America/Sao_Paulo"
#: o celular do titular do cenário (`_Base._cenario`), só dígitos
CELULAR = "48999887766"
#: navegador de verdade: o robô de pré-visualização (python-requests) recebe a página neutra
NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")
#: no modo de teste o "PDF" do termo é HTML: o carimbo do gz_sign falha (e registra) — esperado
LOG_PDF = "odoo.addons.gz_sign.models.gz_sign_pdf"
MIGRACAO = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.8.0" / "post-20-termos.py"
URL = re.compile(r"https?://\S+")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_ad2e_post_20", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _pessoa(nome, cpf=None):
    # FN1 (2110b): o site exige o CPF do dependente — sem `cpf`, um CPF válido para o nome
    return {"nome": nome, "data_nascimento": "2016-03-03", "parentesco": "filho", "sexo": "F",
            "cpf": cpf_de_teste(nome) if cpf is None else cpf, "telefone": False, "email": False, "foto": False,
            # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
            "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}


class _Jornada(_Base):
    """Cenário com termos REAIS: o `gz_sign` gera o termo e entrega (ou não) o link."""

    def _preparar_jornada(self):
        _ligar_termos(self.env)
        icp = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("link_whatsapp", "True"), ("codigo_whatsapp", "True"),
                             ("codigo_email", False), ("lembrete_ativo", "True"),
                             ("lembrete_intervalo_dias", "1"), ("lembrete_max", "3")):
            icp.set_param("gz_sign." + chave, valor)
        # O provedor do WhatsApp "configurado": sem isto o gz_sign nem tentaria o WhatsApp, e o
        # teste não mostraria o link que ele mandava.
        provedor = patch.object(type(self.env["gz.sign.request"]), "_gz_whatsapp_configurado",
                                lambda *a, **k: True)
        provedor.start()
        self.addCleanup(provedor.stop)
        self.envios = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)
        self.titular, self.vinculo = self._cenario(self.env)
        contato_de_teste(self.titular, email="marina@jornada.test")           # o gz_sign mandaria também e-mail
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul Jornada",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222",
                            "gz_adesao_recepcao_horario": "seg. a sex., 8h às 18h"})
        self.resp = new_test_user(self.env, login="ad2e_resp_%s" % self.unidade.id,
                                  groups="base.group_user", company_id=self.unidade.id,
                                  company_ids=[(6, 0, self.unidade.ids)])
        self.resp.partner_id.phone = "+55 48 98888-2222"
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.resp.ids)]

    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_kw):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or "",
                            "finalidade": finalidade})
        return {"status": "sent", "phone": fone}

    def _ao_titular(self):
        return [e for e in self.envios if _digitos(e["fone"]).endswith(CELULAR)]

    def _codigo(self):
        return re.search(r"(?<!\d)(\d{6})(?!\d)", self.envios[-1]["texto"]).group(1)

    def _rodar(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    def _enviado(self, titular=None, vinculo=None, pessoas=None):
        """Pedido de inclusão enviado pelo caminho da página: código no celular do cadastro,
        dependente e termo REAL (gerado e posto em assinatura)."""
        titular, vinculo = titular or self.titular, vinculo or self.vinculo
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": vinculo.convenio_id.id, "cpf": _digitos(titular.vat),
            "company_id": vinculo.convenio_id.convenio_company_id.id})
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(self._codigo())
        self.envios.clear()
        # pelo modelo (sem a regra do site): a "Ana" padrão sem CPF, como antes da FN1 — duas famílias
        # do mesmo teste com a mesma Ana não viram a mesma pessoa pelo CPF
        adesao._gz_incluir(pessoas or [_pessoa("Ana Souza Lima", cpf="")])
        contrato = adesao.contrato_id
        self.assertTrue(contrato.request_id and contrato.request_id.state == "enviado",
                        "o cenário precisa do termo em assinatura (%s / %s)" % (
                            contrato.estado, contrato.envio_erro))
        return adesao

    def _signatario(self, contrato):
        return contrato.request_id.signatario_ids.filtered(lambda s: s.funcao != "copia")[:1]

    def _assinar(self, contrato):
        with mute_logger(LOG_PDF):
            self.assertTrue(self._signatario(contrato)._gz_registrar_assinatura(
                aceite="Marina Souza Lima"))

    def _vencer(self, contrato):
        contrato.request_id.sudo().validade = fields.Date.context_today(contrato) - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(contrato.request_id.state, "vencido")

    def _emails_do_signatario(self, signatario):
        return self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"), ("res_id", "=", signatario.id)])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2e")
class TestJornada(TransactionCase, _Jornada):
    """Testes da tarefa AD2E (modelo)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    # ── A2' — uma mensagem só no envio, com o link pessoal ──────────────
    def test_no_envio_uma_mensagem_so_com_o_link_pessoal(self):
        adesao = self._enviado()
        contrato = adesao.contrato_id
        assinante = self._signatario(contrato)
        self.assertFalse([e for e in self.envios if "/gz/sign/" in e["texto"]],
                         "o gz_sign não manda o link dele para termo de pedido aberto")
        self.assertFalse(assinante.sudo().token_hash, "o token do gz_sign só nasce no clique")
        self.assertFalse(assinante.link_enviado_em, "sem o carimbo, o lembrete do gz_sign pula")
        self.assertFalse(self._emails_do_signatario(assinante), "nem por e-mail")
        self.assertFalse(self._ao_titular(), "nada sai dentro da requisição do envio")
        notas = " ".join(contrato.request_id.log_ids.mapped(lambda l: l.notas or ""))
        self.assertIn("Link entregue pela origem", notas)

        self._rodar()
        mensagens = self._ao_titular()
        self.assertEqual(len(mensagens), 1, mensagens)
        [msg] = mensagens
        self.assertRegex(msg["texto"], r"/adesao/r/%s/[\w-]+" % adesao.id)
        self.assertNotIn("/gz/sign/", msg["texto"])
        self.assertIn("Falta 1 passo: assinar o termo", msg["texto"])
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()),
                        "o rodapé do processo, com a recepção DESTA unidade")
        self.assertEqual(msg["finalidade"], "processo")
        solicitante = adesao.envio_ids.filtered(lambda e: e.destinatario == "solicitante")
        self.assertEqual(solicitante.mapped("chave"), ["recebido:envio"])
        self.assertFalse(adesao.aviso_titular, "nada em claro no pedido")

    def test_assinou_tudo_vai_para_aprovacao_pela_fila(self):
        adesao = self._enviado()
        self._rodar()
        self.envios.clear()
        self._assinar(adesao.contrato_id)
        self.assertEqual(adesao.estado, "pendente")
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "em_aprovacao")
        self.assertEqual(envio.chave, "em_aprovacao:1", "um fato por termo assinado")
        self._rodar()
        [msg] = self._ao_titular()
        self.assertIn("foi enviado para aprovação", msg["texto"])
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()))
        self.assertEqual(envio.estado, "enviado")

    def test_lembrete_do_gz_sign_nao_vai_para_termo_do_autoatendimento(self):
        adesao = self._enviado()
        assinante = self._signatario(adesao.contrato_id)
        # Mesmo um termo que o gz_sign tivesse carimbado (enviado antes da atualização), três dias
        # atrás: o lembrete do autoatendimento é que cuida dele (assinar_lembrete).
        assinante.sudo().link_enviado_em = fields.Datetime.now() - timedelta(days=3)
        emails = len(self._emails_do_signatario(assinante))
        self.envios.clear()
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertFalse([e for e in self.envios if e["fonte"] == "gz_sign_link"],
                         "o gz_sign não manda lembrete com o link dele")
        self.assertEqual(len(self._emails_do_signatario(assinante)), emails)
        self.assertFalse(assinante.sudo().token_hash)

    # ── Rodapé — o WhatsApp do gz_sign sobre o termo do pedido ───────────
    def test_codigo_da_assinatura_leva_rodape(self):
        adesao = self._enviado()
        assinante = self._signatario(adesao.contrato_id)
        self.envios.clear()
        ok, motivo = assinante.gz_enviar_codigo()
        self.assertTrue(ok, motivo)
        [msg] = [e for e in self.envios if e["fonte"] == "gz_sign_codigo"]
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()), msg["texto"])
        self.assertIn(RODAPE_PROCESSO, msg["texto"])
        self.assertIn("(48) 99111-2222", msg["texto"])
        self.assertEqual(msg["finalidade"], "processo",
                         "o código de um termo que a pessoa está assinando passa o opt-out")

    def test_termo_da_recepcao_entrega_como_antes(self):
        """Guarda: termo que NÃO é do pedido (a recepção incluiu outro dependente) segue o
        caminho de sempre do gz_sign, mesmo com um pedido aberto da família."""
        self._enviado()
        self.envios.clear()
        carla = self.env["res.partner"].create({"name": "Carla Souza Lima", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": carla.id, "convenio_id": self.coop.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": self.vinculo.numero_identificacao})
        termo = self.env["gz.contrato"].sudo().search(
            [("dependente_vinculo_ids", "in", vinculo.ids)], limit=1)
        self.assertTrue(termo, "a recepção gera o termo de inclusão")
        self.env["gz.contrato"]._cron_gz_termos_enviar()
        [link] = [e for e in self.envios if e["fonte"] == "gz_sign_link"]
        self.assertIn("/gz/sign/", link["texto"])
        self.assertNotIn(RODAPE_PROCESSO, link["texto"])
        self.assertEqual(link["finalidade"], "geral")
        self.assertTrue(self._signatario(termo).link_enviado_em)

    # ── A4 — recusado ou vencido volta à conferência ─────────────────────
    def test_termo_recusado_volta_para_conferencia(self):
        adesao = self._enviado()
        self._rodar()
        self.envios.clear()
        contrato = adesao.contrato_id
        self._signatario(contrato)._gz_registrar_recusa("Desisti", ip="203.0.113.9")
        self.assertEqual(contrato.estado, "recusado")
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("pendente", "recusado"))
        self.assertIn(contrato.name, adesao.motivo_pendencia)
        self.assertTrue(adesao.activity_ids.filtered(lambda a: a.user_id == self.resp),
                        "a equipe da unidade fica com a tarefa")
        situacao = adesao._gz_situacao_publica()
        self.assertEqual(situacao["titulo"], "Você recusou o termo")
        self.assertTrue(situacao["novo_termo"])
        self.assertFalse(situacao["assinar"])
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "termo_recusado")
        self.assertEqual(envio.chave, "termo_recusado:%s" % contrato.id)
        self._rodar()
        [msg] = self._ao_titular()
        self.assertIn("não foi assinado", msg["texto"])
        self.assertRegex(msg["texto"], r"/adesao/r/%s/[\w-]+" % adesao.id)
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()))
        self.assertEqual(msg["finalidade"], "processo")

    def test_termo_vencido_volta_para_conferencia(self):
        adesao = self._enviado()
        contrato = adesao.contrato_id
        self._vencer(contrato)
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("pendente", "vencido"))
        self.assertFalse(contrato.activity_ids, "a atividade genérica do contrato não nasce")
        self.assertTrue(adesao.activity_ids.filtered(lambda a: a.user_id == self.resp))
        situacao = adesao._gz_situacao_publica()
        self.assertEqual(situacao["titulo"], "O prazo para assinar terminou")
        self.assertTrue(situacao["novo_termo"])
        self.assertFalse(situacao["assinar"], "o termo vencido não se assina")
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "termo_vencido")
        self.assertEqual(envio.chave, "termo_vencido:%s" % contrato.id)
        self.assertIn(envio.estado, ("pendente", "limitado"), "sai na janela da unidade")
        texto = adesao._gz_mensagem_texto("termo_vencido")
        self.assertIn("peça um termo novo", texto)
        self.assertTrue(texto.endswith(self.unidade._gz_adesao_rodape()))

    def test_reenviar_vencido_gera_termo_novo(self):
        adesao = self._enviado()
        antigo = adesao.contrato_id
        self._vencer(antigo)
        self._rodar()
        self.envios.clear()
        adesao._gz_reenviar_assinatura()
        novo = adesao.contrato_id
        self.assertNotEqual(novo, antigo, "termo novo, e não o vencido reaberto")
        self.assertEqual(antigo.estado, "cancelado")
        self.assertEqual(novo.request_id.state, "enviado")
        self.assertEqual(novo.dependente_vinculo_ids, antigo.dependente_vinculo_ids)
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("aguardando_assinatura", False))
        self.assertFalse(self._signatario(novo).sudo().token_hash, "o link continua sendo o pessoal")
        self._rodar()
        [msg] = self._ao_titular()
        self.assertIn("está esperando a sua assinatura", msg["texto"])
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()))
        self.assertEqual(adesao.envio_ids.filtered(lambda e: e.momento == "assinar").chave,
                         "assinar:novo:%s" % novo.id)

    def test_migracao_aguardando_com_termo_recusado(self):
        recusado = self._enviado()
        titular2, vinculo2 = self._cenario(self.env, cpf="390.533.447-05", sufixo=" Vencido")
        vencido = self._enviado(titular=titular2, vinculo=vinculo2)
        # Como ficavam antes desta versão: o termo recusado (ou o pedido de assinatura vencido) e
        # o pedido ainda "aguardando assinatura", sem alerta.
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_contrato SET estado = 'recusado' WHERE id = %s",
                            (recusado.contrato_id.id,))
        self.env.cr.execute("UPDATE gz_sign_request SET state = 'vencido' WHERE id = %s",
                            (vencido.contrato_id.request_id.id,))
        self.env.invalidate_all()
        pedidos = recusado | vencido
        self.assertEqual(pedidos.mapped("estado"), ["aguardando_assinatura"] * 2)
        envios = pedidos.envio_ids
        self.envios.clear()

        _migracao().migrate(self.env.cr, "19.0.5.7.0")
        self.env.invalidate_all()
        self.assertEqual((recusado.estado, recusado.termo_alerta), ("pendente", "recusado"))
        self.assertEqual((vencido.estado, vencido.termo_alerta), ("pendente", "vencido"))
        self.assertLessEqual(recusado.prazo_em, fields.Datetime.now(),
                             "prazo vencido: a rotina de prazo avisa a equipe depois do deploy")
        self.assertEqual(pedidos.envio_ids, envios, "a migração não manda mensagem a ninguém")
        self.assertFalse(self.envios)
        self.assertIn(recusado.contrato_id.name, recusado.motivo_pendencia)
        mensagens = len(recusado.message_ids)
        _migracao().migrate(self.env.cr, "19.0.5.7.0")
        self.env.invalidate_all()
        self.assertEqual(len(recusado.message_ids), mensagens, "idempotente")
        self.assertEqual(recusado.termo_alerta, "recusado")

    # ── F5 — atividade do termo ao responsável da unidade ───────────────
    def test_atividade_do_termo_vai_ao_responsavel_da_unidade(self):
        adesao = self._enviado()
        contrato = adesao.contrato_id
        self.assertEqual(contrato._gz_responsavel_atividade(), self.resp)
        # O efeito que falha depois da assinatura: a tarefa vai ao responsável da unidade.
        with patch.object(type(self.env["gz.contrato"]), "_gz_efeito_%s" % contrato.efeito,
                          side_effect=UserError("efeito falhou de propósito")), \
                mute_logger("odoo.addons.gz_contratos.models.contrato"):
            self._assinar(contrato)
        self.assertEqual(contrato.efeito_estado, "falhou")
        self.assertEqual(contrato.activity_ids.user_id, self.resp)
        # Unidade sem responsáveis: o padrão do gz_contratos (nunca o Usuário Público).
        self.unidade.gz_adesao_responsavel_ids = [(5, 0, 0)]
        self.assertNotEqual(contrato._gz_responsavel_atividade(), self.env.ref("base.public_user"))
        self.assertTrue(contrato._gz_responsavel_atividade()._is_internal())

    # ── Pág.+ — nº AUT e situação na página de termos ───────────────────
    def test_pagina_termos_mostra_aut_e_situacao(self):
        adesao = self._enviado()
        contrato = adesao.contrato_id
        self._assinar(contrato)
        self.assertEqual((contrato.estado, adesao.estado), ("assinado", "pendente"))
        self.assertEqual(contrato._gz_termos_pagina_info()[contrato.id],
                         {"pedido": adesao.name, "situacao": "conferencia"})
        link = self.env["gz.termo.link"].sudo().create({"name": "Ana — recepção",
                                                        "company_id": self.unidade.id})
        achados = self.env["gz.contrato"].sudo().search(link._gz_dominio_termos(busca=adesao.name))
        self.assertEqual(achados, contrato, "a busca acha o termo pelo nº AUT")
        adesao.action_aprovar()
        self.assertEqual(contrato._gz_termos_pagina_info()[contrato.id]["situacao"], "aprovado")

        titular2, vinculo2 = self._cenario(self.env, cpf="390.533.447-05", sufixo=" Encerrado")
        encerrado = self._enviado(titular=titular2, vinculo=vinculo2)
        termo2 = encerrado.contrato_id
        self._assinar(termo2)
        encerrado.action_cancelar()
        self.assertEqual(termo2._gz_termos_pagina_info()[termo2.id],
                         {"pedido": encerrado.name, "situacao": "nao_aprovado"})


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac4")
class TestCodigoDaAssinaturaDaUnidade(TransactionCase, _Jornada):
    """Auditoria 16/10, achado 12 (onda a4, AC4): o código de assinatura do `gz_sign` de um termo
    do autoatendimento começava com a razão social da empresa do pedido de assinatura ("My
    Company: seu código…", `{empresa}` em `gz_sign_seguranca.py`), e não com o nome público da
    unidade — o mesmo do rodapé. A troca é no gancho `_gz_sign_whatsapp` (o `gz_sign` não muda)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_codigo_comeca_com_o_nome_publico_da_unidade(self):
        self.unidade.name = "Clínica Jornada Serviços Odontológicos Ltda"
        adesao = self._enviado()
        pedido = adesao.contrato_id.request_id
        self.assertEqual(pedido.company_id, self.unidade, "o termo nasce na unidade do convênio")
        assinante = self._signatario(adesao.contrato_id)
        self.envios.clear()
        ok, motivo = assinante.gz_enviar_codigo()
        self.assertTrue(ok, motivo)
        [msg] = [e for e in self.envios if e["fonte"] == "gz_sign_codigo"]
        self.assertTrue(msg["texto"].startswith("Convsul Jornada: seu código para assinar"),
                        msg["texto"])
        self.assertNotIn("Ltda", msg["texto"], "a razão social não aparece")
        self.assertRegex(msg["texto"], r"(?<!\d)\d{6}(?!\d)", "o código continua no texto")
        self.assertTrue(msg["texto"].endswith(self.unidade._gz_adesao_rodape()))
        self.assertEqual(msg["finalidade"], "processo")

    def test_razao_social_parte_do_nome_publico(self):
        """A razão social pode ser parte do nome público ("Convsul" → "Convsul Jornada"): a troca
        não duplica o nome que já está no texto."""
        self.unidade.name = "Convsul"
        adesao = self._enviado()
        contrato = adesao.contrato_id
        texto, _finalidade = contrato._gz_sign_whatsapp(
            contrato.request_id, 'Convsul: seu código para assinar "Termo Convsul Jornada" é '
            '123456.', "gz_sign_codigo")
        self.assertTrue(texto.startswith(
            'Convsul Jornada: seu código para assinar "Termo Convsul Jornada" é 123456.'), texto)
        self.assertNotIn("Jornada Jornada", texto)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2e")
class TestJornadaPagina(HttpCase, _Jornada):
    """Testes da tarefa AD2E (pela página: rotas públicas)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.opener.headers["User-Agent"] = NAVEGADOR

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()["result"]

    def _caminho(self, url):
        return url[url.index("/", url.index("//") + 2):] if "//" in url else url

    def _abrir_assinatura(self, link):
        """Do link que chegou pelo WhatsApp até a tela de assinatura do gz_sign."""
        caminho = self._caminho(link)
        if "/gz/sign/" not in caminho:
            r = self.url_open(caminho, allow_redirects=False)
            self.assertNotIn("invalido", r.headers.get("Location", ""), caminho)
            pedido = self._rpc("/adesao/api/pedido/assinar")
            self.assertTrue(pedido["ok"], pedido)
            r = self.url_open(pedido["url"], allow_redirects=False)
            caminho = self._caminho(r.headers.get("Location", ""))
            self.assertIn("/gz/sign/", caminho)
        return self.url_open(caminho)

    # ── A2 — o link do WhatsApp sobrevive ao "Assinar agora" ─────────────
    def test_link_do_whatsapp_sobrevive_ao_assinar_agora(self):
        self.assertTrue(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                  convenio_id=self.coop.id)["ok"])
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["ok"])
        self.envios.clear()
        enviado = self._rpc("/adesao/api/enviar", aceite=True, dependentes=[_pessoa("Ana Souza Lima")])
        self.assertTrue(enviado["ok"], enviado)
        self.assertTrue(enviado["assinar"])
        self._rodar()
        links = URL.findall(" ".join(e["texto"] for e in self._ao_titular()))
        self.assertTrue(links, "o envio manda o link ao celular confirmado")

        # "Assinar agora", na tela final: o token do gz_sign nasce no clique.
        agora = self.url_open("/adesao/assinar", allow_redirects=False)
        self.assertIn("/gz/sign/", agora.headers.get("Location", ""))

        # Depois, a pessoa abre o que chegou pelo WhatsApp (outro aparelho, sessão nova).
        adesao = self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", _digitos(CPF_TITULAR))])
        assinante = self._signatario(adesao.contrato_id)
        mortos = []
        for link in links:
            self.opener.cookies.clear()
            pagina = self._abrir_assinatura(link)
            if pagina.status_code != 200 or "não vale mais" in pagina.text:
                mortos.append("%s → %s" % (self._caminho(link)[:24], pagina.status_code))
        self.assertFalse(mortos, "link recebido pelo WhatsApp que não leva mais à assinatura")
        self.assertTrue(assinante.aberto_em, "a tela de assinatura abriu")
        self.assertIn(assinante.state, ("pendente", "visualizado"))

    # ── A11 — reenviar a assinatura pede o código (ou o link pessoal) ────
    def test_reenviar_so_com_cpf_pede_codigo(self):
        adesao = self._enviado()
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["em_curso"], r)
        r = self._rpc("/adesao/api/pedido/reenviar_assinatura")
        self.assertFalse(r["ok"], "quem só sabe o CPF não dispara mensagens ao celular de outro")
        self.assertIn("Confirme o código", r["erro"])
        self.assertFalse(adesao.envio_ids.filtered(lambda e: e.momento == "assinar"))
        self.assertFalse([e for e in self.envios if "/gz/sign/" in e["texto"]])

        link = adesao._gz_link_acompanhar()
        self.url_open(self._caminho(link), allow_redirects=False)
        r = self._rpc("/adesao/api/pedido/reenviar_assinatura")
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(adesao.envio_ids.filtered(lambda e: e.momento == "assinar")), 1)

    # ── A4 — termo novo pelo link pessoal ────────────────────────────────
    def test_novo_termo_pelo_link_pessoal(self):
        adesao = self._enviado()
        antigo = adesao.contrato_id
        self._signatario(antigo)._gz_registrar_recusa("Cliquei errado", ip="203.0.113.9")
        link = adesao._gz_link_acompanhar()
        self.url_open(self._caminho(link), allow_redirects=False)
        opcoes = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.assertTrue(opcoes["pedido"]["novo_termo"], opcoes)
        self.assertEqual(opcoes["pedido"]["titulo"], "Você recusou o termo")

        r = self._rpc("/adesao/api/pedido/novo_termo")
        self.assertTrue(r["ok"], r)
        novo = adesao.contrato_id
        self.assertNotEqual(novo, antigo)
        self.assertEqual(antigo.estado, "recusado", "o termo recusado não se reabre")
        self.assertEqual(novo.request_id.state, "enviado")
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("aguardando_assinatura", False))
        self.assertEqual(adesao.envio_ids.filtered(lambda e: e.momento == "assinar").chave,
                         "assinar:novo:%s" % novo.id)
        self.assertTrue(r["assinar"])
        assinar = self._rpc("/adesao/api/pedido/assinar")
        self.assertTrue(assinar["ok"], assinar)
        self.assertIn("/gz/sign/", self.url_open(assinar["url"], allow_redirects=False)
                      .headers.get("Location", ""))

        # Sem o código (só o CPF): recusado.
        self._signatario(novo)._gz_registrar_recusa("De novo", ip="203.0.113.9")
        self.opener.cookies.clear()
        self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        r = self._rpc("/adesao/api/pedido/novo_termo")
        self.assertFalse(r["ok"])
        self.assertEqual(adesao.contrato_id, novo)
