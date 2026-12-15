# -*- coding: utf-8 -*-
"""Autoatendimento: inclusão de dependentes pela página (fase 1).
O WhatsApp é SEMPRE simulado."""
import base64
import importlib.util
import io
import json
import pathlib
import re
from datetime import datetime, timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from PIL import Image

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged
from odoo.tests.common import freeze_time

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, contato_de_teste
from ..models.adesao import cpf_valido
from .termo_assinado import simular_termo_assinado
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

ENVIO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
CPF_TITULAR = "529.982.247-25"


def _codigo_de(texto):
    """O código de 6 dígitos da mensagem (o texto padrão o põe em negrito: `*123456*`)."""
    return re.search(r"(?<!\d)(\d{6})(?!\d)", texto).group(1)


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def cpf_de_teste(nome):
    """FN1 (2110b): o site exige o CPF do dependente. Para os testes que mandam dependentes pela
    página sem se importar com o CPF: um CPF VÁLIDO e estável para o nome (o mesmo nome dá o mesmo
    CPF, como uma pessoa de verdade), começando por 9 para não bater nos CPFs fixos dos testes."""
    import hashlib
    base = "9" + str(int(hashlib.sha256(" ".join((nome or "").lower().split()).encode())
                         .hexdigest(), 16))[:8]
    for tamanho in (9, 10):
        soma = sum(int(base[i]) * (tamanho + 1 - i) for i in range(tamanho))
        base += str((soma * 10) % 11 % 10)
    return "%s.%s.%s-%s" % (base[:3], base[3:6], base[6:9], base[9:])


class _Base:
    @classmethod
    def _cenario(cls, env, dependentes_max=5, cpf=CPF_TITULAR, sufixo=""):
        hoje = fields.Date.context_today(env["res.partner"])
        cidade = env["gz.clinica.cidade"].create({"name": "Cidade Autoatendimento" + sufixo})
        unidade = env["res.company"].create({"name": "Unidade Autoatendimento" + sufixo,
                                             "phone": "(48) 3434-0000"})
        coop = env["res.partner"].create({
            "name": "Cooperativa Autoatendimento" + sufixo, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "gz_adesao_ativo": True, "gz_adesao_cidade_id": cidade.id,
            "gz_adesao_nome": "Coop Auto" + sufixo,
            "gz_adesao_slug": "coop-auto" + sufixo.lower().replace(" ", "-"),
            "convenio_company_id": unidade.id})
        env["gz.clinica.plano.comercial"].create({
            "name": "Plano Autoatendimento" + sufixo, "convenio_id": coop.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "dependentes_max": dependentes_max, "trocas_max": 5,
            "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        titular = env["res.partner"].create({
            "name": "Marina Souza Lima" + sufixo, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
            "phone": "+55 48 99988-7766"})
        vinculo = env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": coop.id,
            "numero_identificacao": "UC-AUTO" + sufixo.replace(" ", ""),
            "data_adesao": hoje - relativedelta(months=3)})
        return titular, vinculo


@tagged("post_install", "-at_install", "gz_adesao")
class TestAdesao(GzClinicaTestCase, _Base):

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append(texto) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _adesao(self):
        return self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "cpf": "52998224725"})

    def _codigo(self):
        return _codigo_de(self.enviados[-1])

    def _pessoa(self, nome, cpf=False):
        return {"nome": nome, "data_nascimento": fields.Date.today() - relativedelta(years=8),
                "parentesco": "filho", "sexo": "F", "cpf": cpf, "telefone": False,
                "email": False, "foto": False,
                # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
                "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}

    def test_cpf_valido(self):
        self.assertTrue(cpf_valido("529.982.247-25"))
        self.assertFalse(cpf_valido("111.111.111-11"))
        self.assertFalse(cpf_valido("529.982.247-24"))

    def test_codigo_certo_libera_errado_conta_tentativa(self):
        adesao = self._adesao()
        adesao._gz_enviar_codigo()
        # 15/10/2026 (AD2A, A14): o final de 4 dígitos, como a página mostra.
        self.assertEqual(adesao.celular_final, "7766")
        self.assertFalse(adesao.sudo().codigo_hash == self._codigo())   # nunca em claro
        with self.assertRaisesRegex(UserError, "incorreto"):
            adesao._gz_conferir_codigo("000000" if self._codigo() != "000000" else "111111")
        token = adesao._gz_conferir_codigo(self._codigo())
        self.assertEqual(adesao.estado, "identificada")
        self.assertTrue(adesao._gz_acesso_ok(token))
        self.assertFalse(adesao._gz_acesso_ok("outro"))

    def test_codigo_expirado_e_tentativas_esgotadas(self):
        adesao = self._adesao()
        adesao._gz_enviar_codigo()
        codigo = self._codigo()
        adesao.sudo().codigo_expira = fields.Datetime.now() - timedelta(minutes=1)
        with self.assertRaisesRegex(UserError, "expirou"):
            adesao._gz_conferir_codigo(codigo)
        adesao._gz_enviar_codigo()
        adesao.sudo().codigo_tentativas = 5
        with self.assertRaisesRegex(UserError, "esgotadas"):
            adesao._gz_conferir_codigo(self._codigo())

    def _identificada(self):
        adesao = self._adesao()
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(self._codigo())
        return adesao

    def test_inclui_pelo_caminho_comum(self):
        adesao = self._identificada()
        adesao._gz_incluir([self._pessoa("Ana Souza Lima"), self._pessoa("Bia Souza Lima")])
        # O OK final é humano: aguardando aprovação, inativos (28/09/2026).
        self.assertEqual(adesao.dependente_ids.mapped("situacao"), ["aguardando", "aguardando"])
        self.assertEqual(len(adesao.vinculo_ids), 2)
        self.assertTrue(all(v.titular_id == self.titular for v in adesao.vinculo_ids))
        self.assertFalse(any(adesao.vinculo_ids.mapped("ativo")))
        self.assertTrue(all(adesao.vinculo_ids.mapped("aguardando_aprovacao")))
        self.assertIn(adesao.estado, ("aguardando_assinatura", "pendente"))
        indicacoes = self.env["gz.clinica.indicacao"].sudo().search(
            [("indicador_id", "=", self.titular.id)])
        self.assertEqual(set(indicacoes.mapped("origem")), {"autoatendimento"})

    def test_cpf_ja_cadastrado_vai_para_conferencia(self):
        self.env["res.partner"].create({"name": "Pessoa Existente", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        adesao = self._identificada()
        adesao._gz_incluir([self._pessoa("Pessoa Existente Nova", "11144477735"),
                            self._pessoa("Caio Souza Lima")])
        situacoes = {l.nome: l.situacao for l in adesao.dependente_ids}
        self.assertEqual(situacoes["Pessoa Existente Nova"], "conferencia")
        self.assertEqual(situacoes["Caio Souza Lima"], "aguardando")
        self.assertEqual(adesao.estado, "pendente")

    def test_regra_do_plano_recusa_sem_cadastro_pela_metade(self):
        # Plano que JÁ NASCE com limite 1: alterar plano com associados é
        # recusado pelo sistema (use "Nova versão") — e é certo que seja.
        self.titular, self.vinculo = self._cenario(
            self.env, dependentes_max=1, cpf="390.533.447-05", sufixo=" Limite")
        adesao = self._identificada()
        adesao._gz_incluir([self._pessoa("Duda Souza Lima"), self._pessoa("Enzo Souza Lima")])
        self.assertEqual(adesao.estado, "pendente")
        self.assertFalse(adesao.vinculo_ids)
        self.assertFalse(self.env["res.partner"].search([("name", "in", ("Duda Souza Lima", "Enzo Souza Lima"))]),
                         "nenhum cadastro pela metade")

    def test_termo_achado_pelos_vinculos_dos_dependentes(self):
        """Regressão (auditoria de 27/09/2026): procurado por data, o termo
        criado na mesma transação nunca era achado. Com a configuração de
        termos da base (a da produção), a inclusão gera o termo real, e a
        solicitação precisa achá-lo e ficar aguardando a assinatura."""
        adesao = self._identificada()
        with patch("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo._gz_termo_enviar_agora",
                   return_value=None):
            adesao._gz_incluir([self._pessoa("Nina Souza Lima")])
        if not adesao.contrato_id:
            self.skipTest("termo automático de inclusão desligado nesta base")
        self.assertTrue(set(adesao.vinculo_ids.ids) <= set(adesao.contrato_id.dependente_vinculo_ids.ids))
        self.assertEqual(adesao.estado, "aguardando_assinatura")

    def test_termo_assinado_conclui(self):
        adesao = self._identificada()
        contrato = self.env["gz.contrato"].sudo().search([], limit=1)
        if not contrato:
            self.skipTest("sem contrato de exemplo nesta base")
        adesao.sudo().write({"estado": "aguardando_assinatura", "contrato_id": contrato.id})
        adesao._gz_termo_assinado()
        # Assinar NÃO aprova: volta para a conferência, com dono e prazo.
        self.assertEqual(adesao.estado, "pendente")
        self.assertTrue(adesao.activity_ids)
        self.assertIn("Termo assinado", adesao.motivo_pendencia)

    def test_validacao_dos_dados(self):
        Linha = self.env["gz.clinica.adesao.dependente"]
        for dados in ({"nome": "Ana", "data_nascimento": "2015-01-01", "parentesco": "filho"},
                      {"nome": "Ana Lima", "data_nascimento": "2999-01-01", "parentesco": "filho"},
                      {"nome": "Ana Lima", "data_nascimento": "2015-01-01", "parentesco": "filho",
                       "cpf": "123.456.789-00"},
                      {"nome": "Ana Lima", "data_nascimento": "2015-01-01", "parentesco": "chefe"}):
            vals, erro = Linha._gz_validar(dados)
            self.assertTrue(erro, dados)
        # A filiação passou a ser obrigatória (FF1, 19/10/2026): test_ff1_filiacao confere a falta.
        vals, erro = Linha._gz_validar({"nome": "Ana  Lima", "data_nascimento": "2015-01-01",
                                        "parentesco": "filho", "nome_mae": "Rita Lima",
                                        "nome_pai": "Não declarado"})
        self.assertFalse(erro)
        self.assertEqual(vals["nome"], "Ana Lima")


@tagged("post_install", "-at_install", "gz_adesao")
class TestPaginaAdesao(HttpCase, _Base):

    def _coop(self):
        return self.env["res.partner"].search([("gz_adesao_slug", "=", "coop-auto")])

    def _rpc(self, rota, **params):
        r = self.url_open(rota, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()["result"]

    def test_cpf_encontrado_mostra_so_o_final_do_celular(self):
        """Decisão de 02/10/2026: a página diz se há cadastro — mas nenhum
        DADO aparece antes do código, e nenhum código sai antes do "sim"."""
        self._cenario(self.env)
        with patch(ENVIO, return_value={"status": "sent"}) as envio:
            r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self._coop().id)
            self.assertTrue(r["encontrado"])
            self.assertEqual(r["final"], "7766")
            self.assertNotIn("Marina", json.dumps(r), "nenhum dado antes do código")
            self.assertFalse(envio.called, "o código só sai no 'sim, é o meu'")
            c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
            self.assertTrue(c["ok"])
            self.assertIn("99988-7766", envio.call_args[0][1])

    def test_limite_por_cpf(self):
        self._cenario(self.env)
        with patch(ENVIO, return_value={"status": "sent"}):
            respostas = []
            for _i in range(5):
                respostas.append(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                           convenio_id=self._coop().id))
                self.url_open("/web/session/logout")
        self.assertTrue(all(r["ok"] for r in respostas[:4]))
        self.assertFalse(respostas[4]["ok"])
        self.assertIn("Muitas tentativas", respostas[4]["erro"])

    def test_falha_do_provedor_nao_vira_erro_500(self):
        titular, _vinculo = self._cenario(self.env)
        # FW2: com o e-mail também fora (o código vai pelos dois canais)
        with patch(ENVIO, side_effect=RuntimeError("provedor fora")), patch("odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal._gz_email_despachar",
                   return_value={"ok": False, "fila": True, "erro": "FW2: e-mail fora"}):
            self.assertTrue(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                      convenio_id=self._coop().id)["ok"])
            r = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
        self.assertFalse(r["ok"])
        self.assertIn("Não conseguimos enviar", r["erro"])
        # e com o e-mail funcionando, a pessoa segue (o código chegou pelo e-mail). FW2b (FW2-M1):
        # CPF com cadastro — o e-mail é o DO CADASTRO, nunca o digitado.
        contato_de_teste(titular, email="marina.cadastro@hotmail.com")
        with patch(ENVIO, side_effect=RuntimeError("provedor fora")):
            r = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["situacao"], "so_email")

    def test_cpf_invalido_e_formulario_sem_codigo(self):
        self.assertFalse(self._rpc("/adesao/api/identificar", cpf="123")["ok"])
        r = self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        self.assertFalse(r["ok"])

    def test_so_convenios_ligados_e_convenio_fixo(self):
        # FM2 (21/10/2026): a página pergunta o CONVÊNIO, não a cidade — os ligados aparecem
        # (também o sem cidade); o desligado, não. Era `test_so_cidades_atendidas_e_convenio_fixo`.
        self._cenario(self.env)
        desligado = self.env["res.partner"].create({
            "name": "Cooperativa Desligada", "is_company": True, "is_convenio": True,
            "gz_adesao_ativo": False,
            "gz_adesao_cidade_id": self.env["gz.clinica.cidade"].create({"name": "Outra Cidade X"}).id})
        sem_cidade = self.env["res.partner"].create({
            "name": "Cooperativa Sem Cidade", "is_company": True, "is_convenio": True,
            "gz_adesao_ativo": True, "gz_adesao_nome": "Coop Sem Cidade"})
        r = self._rpc("/adesao/api/opcoes", pagina="/qualquer")
        self.assertNotIn("cidades", r)
        nomes = [c["nome"] for c in r["convenios"]]
        self.assertIn("Coop Auto", nomes)
        self.assertIn("Coop Sem Cidade", nomes)
        self.assertNotIn("Cooperativa Desligada", nomes)
        self.assertTrue(self._rpc("/adesao/api/identificar", cpf="390.533.447-05",
                                  convenio_id=sem_cidade.id)["ok"])
        fixo = self._rpc("/adesao/api/opcoes", convenio="coop-auto")["fixo"]
        self.assertEqual(fixo["nome"], "Coop Auto")
        self.assertFalse(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                   convenio_id=desligado.id)["ok"])
        self.assertEqual(self.url_open("/adesao/coop-auto").status_code, 200)
        self.assertEqual(self.url_open("/adesao/nao-existe").status_code, 404)

    def test_titular_de_outro_convenio_faz_cadastro_marcado(self):
        self._cenario(self.env)
        outra = self.env["res.partner"].create({
            "name": "Cooperativa Vizinha", "is_company": True, "is_convenio": True,
            "gz_adesao_ativo": True,
            "gz_adesao_cidade_id": self.env["gz.clinica.cidade"].create({"name": "Cidade Vizinha"}).id})
        with patch(ENVIO, return_value={"status": "sent"}) as envio:
            r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=outra.id)
        self.assertTrue(r["ok"])
        # Onda c1 (A1): o CPF tem cadastro — prova pelo celular dele, mesmo noutro convênio.
        self.assertTrue(r["encontrado"], "CPF com cadastro: o código vai ao celular do cadastro")
        self.assertEqual(r["final"], "7766")
        self.assertFalse(envio.called, "o código só sai no 'sim, é o meu'")
        adesao = self.env["gz.clinica.adesao"].sudo().search([("convenio_id", "=", outra.id)])
        self.assertEqual(adesao.tipo, "cadastro")
        self.assertIn("outro convênio", adesao.alertas)

    def test_solicitacao_vai_para_a_unidade_do_convenio(self):
        self._cenario(self.env)
        # Sem número de suporte configurado em LUGAR NENHUM: o botão usa o
        # telefone da unidade. (A cópia da produção traz um número nas cinco
        # empresas, que valeria para todas — a regra de 02/10/2026.)
        self.env["res.company"].sudo().search([]).write({"gz_adesao_whatsapp_suporte": False})
        with patch(ENVIO, return_value={"status": "sent"}):
            r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self._coop().id)
        # O link do suporte já leva a mensagem pronta (02/10/2026).
        self.assertTrue(r["contato"].startswith("https://wa.me/554834340000"), r["contato"])
        adesao = self.env["gz.clinica.adesao"].sudo().search([("convenio_id", "=", self._coop().id)])
        self.assertEqual(adesao.company_id, self._coop().convenio_company_id)

    def test_lista_de_interesse(self):
        r = self._rpc("/adesao/api/interesse", nome="Ana Paula", telefone="(48) 99999-1111",
                      cidade="Criciúma")
        self.assertTrue(r["ok"])
        self.assertTrue(self.env["gz.clinica.adesao.interesse"].sudo().search([("cidade", "=", "Criciúma")]))
        self.assertFalse(self._rpc("/adesao/api/interesse", nome="A", telefone="1", cidade="")["ok"])

    def test_pagina_abre(self):
        r = self.url_open("/adesao")
        self.assertEqual(r.status_code, 200)
        self.assertIn("gz-adesao", r.text)


@tagged("post_install", "-at_install", "gz_adesao")
class TestAvisosAutoatendimento(GzClinicaTestCase, _Base):
    """Um dono, um prazo, e o sistema sobe o tom (27/09/2026)."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        self.env["res.partner"].create({"name": "Já Cadastrado", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.admin = self.env.ref("base.user_admin")
        self.admin.partner_id.phone = "+55 48 98888-1111"
        self.gestor_email = self.env["res.partner"].create({"name": "Gestor Aviso", "email": "gestor@teste.com"})
        empresa = self.env.company
        # Destinatários POR MOMENTO valem mais que a lista padrão
        # (03/10/2026) — e a cópia da produção tem os dela (06/10/2026):
        # limpos aqui, o teste confere a lista padrão, que é o que diz.
        empresa.write({"gz_adesao_email_ids": [(6, 0, [self.gestor_email.id])],
                       "gz_adesao_m_enviada_ids": [(5, 0, 0)],
                       "gz_adesao_m_assinado_ids": [(5, 0, 0)],
                       "gz_adesao_m_atrasada_ids": [(5, 0, 0)],
                       "gz_adesao_m_enviada": True,
                       "gz_adesao_responsavel_ids": [(5, 0, 0)], "gz_adesao_prazo_horas": 2.0,
                       "gz_adesao_horario_comercial": False,
                       # O WhatsApp à equipe só sai na janela local (AD2A, pela fila): o dia
                       # inteiro, para o relógio da máquina não decidir o teste.
                       "gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})

    def _pendente(self):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "cpf": "52998224725", "company_id": self.env.company.id})
        adesao._gz_enviar_codigo()
        codigo = _codigo_de(self.enviados[-1][1])
        adesao._gz_conferir_codigo(codigo)
        # CPF de paciente já cadastrado → conferência (o gatilho mais seguro)
        adesao._gz_incluir([{"nome": "Gil Souza Lima", "data_nascimento": "2015-01-01",
                             "parentesco": "filho", "sexo": "M", "cpf": "11144477735",
                             "telefone": False, "email": False, "foto": False}])
        return adesao

    def test_conferencia_tem_dono_prazo_e_avisos(self):
        adesao = self._pendente()
        self.assertEqual(adesao.estado, "pendente")
        atividade = adesao.activity_ids
        self.assertEqual(atividade.user_id, self.admin, "sem responsável: o Administrador")
        self.assertEqual(atividade.activity_type_id, self.env.ref("gz_clinica_adesao.atividade_conferir"))
        self.assertTrue(adesao.prazo_em)
        self.assertIn(self.admin.partner_id, adesao.message_partner_ids)
        # O WhatsApp aos responsáveis sai pela ROTINA da fila, fora da requisição (AD2A: um
        # envio `resp_conferir` por responsável; o campo legado `aviso_whatsapp` não é mais usado).
        self.assertFalse(any("98888" in f for f, t in self.enviados))
        self.assertFalse(adesao.aviso_whatsapp)
        equipe = adesao.envio_ids.filtered(lambda e: e.momento == "resp_conferir")
        self.assertEqual((equipe.user_id, equipe.estado), (self.admin, "pendente"))
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(equipe.estado, "enviado")
        self.assertTrue(any("conferir" in t for f, t in self.enviados if "98888" in f))
        notificacao = adesao.message_ids.filtered(lambda m: m.subject == "Pedido de inclusão para conferir")
        self.assertEqual(notificacao.author_id, self.env.ref("base.partner_root"))
        # O e-mail da central (template), à lista padrão. Só ele: com o Administrador recebendo
        # notificações por e-mail (a cópia da produção), a notificação e a atividade também viram
        # `mail.mail` — e o `email.email_to` de antes estourava "Expected singleton" (falha da
        # linha de base do conselho, 15/10/2026).
        email = self.env["mail.mail"].sudo().search([
            ("model", "=", adesao._name), ("res_id", "=", adesao.id),
            ("mail_message_id.message_type", "=", "email_outgoing")])
        self.assertEqual(len(email), 1)
        self.assertIn("gestor@teste.com", email.email_to)

    def test_prazo_vencido_sobe_o_tom_uma_vez(self):
        adesao = self._pendente()
        adesao.sudo().prazo_em = adesao.prazo_em.replace(year=2020)

        def atrasos():
            return [t for f, t in self.enviados if "98888" in f and t.startswith("ATRASADA")]

        self.env["gz.clinica.adesao"]._cron_prazo()
        self.assertTrue(adesao.atrasada)
        self.env["gz.clinica.adesao"]._cron_envios()       # o WhatsApp à equipe vai pela fila
        self.assertEqual(len(atrasos()), 1)
        self.env["gz.clinica.adesao"]._cron_prazo()
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(len(atrasos()), 1, "uma vez só")

    def test_concluir_encerra_a_atividade_e_o_alerta(self):
        adesao = self._pendente()
        adesao.sudo().atrasada = True
        # A2 (onda c1, FC2): quem está em "Conferir na recepção" barra o Aprovar. A recepção
        # resolve como na clínica: liga o cadastro existente à família, e a aprovação o inclui.
        existente = self.env["res.partner"].search([("vat", "=", "111.444.777-35")])
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": existente.id, "convenio_id": self.vinculo.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": self.vinculo.numero_identificacao})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertEqual(adesao.dependente_ids.situacao, "incluido")
        self.assertFalse(adesao.activity_ids)
        self.assertFalse(adesao.atrasada)

    def test_nao_aprova_com_termo_pendente(self):
        adesao = self._pendente()
        contrato = self.env["gz.contrato"].sudo().search(
            [("estado", "in", ("rascunho", "gerado", "em_assinatura"))], limit=1)
        if not contrato:
            self.skipTest("sem contrato pendente de assinatura nesta base")
        adesao.sudo().contrato_id = contrato
        # Termo ainda não assinado: não se aprova.
        with self.assertRaisesRegex(UserError, "não foi assinado"):
            adesao.action_aprovar()

    def test_limpeza_das_abandonadas(self):
        velha = self.env["gz.clinica.adesao"].sudo().create({"cpf": "52998224725", "estado": "cancelada"})
        self.env.cr.execute("UPDATE gz_clinica_adesao SET create_date = now() - interval '200 days' "
                            "WHERE id = %s", (velha.id,))
        self.env["gz.clinica.adesao"]._cron_expirar()
        self.assertFalse(velha.exists())

    def test_prazo_pelo_calendario_comercial(self):
        empresa = self.env.company
        empresa.gz_adesao_horario_comercial = True
        adesao = self.env["gz.clinica.adesao"].sudo().create({"company_id": empresa.id})
        inicio = fields.Datetime.now()
        prazo = adesao._gz_prazo(inicio)
        self.assertGreaterEqual(prazo, inicio + timedelta(hours=2))


@tagged("post_install", "-at_install", "gz_adesao")
class TestConvitePessoal(GzClinicaTestCase, _Base):
    """O link que abre direto nos dependentes (27/09/2026)."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.Convite = self.env["gz.clinica.adesao.convite"]

    def _token(self, link):
        return link.rsplit("/", 1)[-1]

    def test_convite_valido_vencido_e_usado(self):
        convite, link = self.Convite._gz_criar(self.vinculo, origem="ficha")
        self.assertIn("/adesao/k/", link)
        self.assertEqual(self.Convite._gz_achar(self._token(link)), convite)
        self.assertFalse(self.Convite._gz_achar("inexistente"))
        convite.sudo().expira_em = fields.Datetime.now() - timedelta(minutes=1)
        self.assertFalse(self.Convite._gz_achar(self._token(link)))
        convite2, link2 = self.Convite._gz_criar(self.vinculo)
        convite2.sudo().usado_em = fields.Datetime.now()
        self.assertFalse(self.Convite._gz_achar(self._token(link2)))

    def test_variavel_da_campanha_link_pessoal_so_para_titular(self):
        texto = "Oi {nome}, {convenio} por {valor_dependente}: {link_dependentes}"
        titular = self.titular._gz_adesao_variaveis(texto, origem="campanha")
        self.assertIn("/adesao/k/", titular["link_dependentes"])
        self.assertEqual(titular["convenio"], "Coop Auto")
        self.assertEqual(titular["valor_dependente"], "R$ 18,00")
        estranho = self.env["res.partner"].create({"name": "Sem Convênio"})
        outro = estranho._gz_adesao_variaveis(texto)
        self.assertTrue(outro["link_dependentes"].endswith("/adesao"))

    def test_abrir_pelo_convite_e_uso_unico(self):
        convite, _link = self.Convite._gz_criar(self.vinculo)
        adesao, acesso = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        self.assertEqual(adesao.estado, "identificada")
        self.assertTrue(adesao._gz_acesso_ok(acesso))
        self.assertEqual(adesao._gz_info_formulario()["valor_dependente"], 18.0)
        adesao._gz_incluir([{"nome": "Téo Souza Lima", "data_nascimento": "2016-02-02",
                             "parentesco": "filho", "sexo": "M", "cpf": False, "telefone": False,
                             "email": False, "foto": False}])
        self.assertTrue(convite.usado_em)

    def test_recuperacao_manda_um_lembrete_so(self):
        convite, _link = self.Convite._gz_criar(self.vinculo)
        adesao, _acesso = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        adesao.sudo().identificada_em = fields.Datetime.now() - timedelta(hours=1)
        contato_de_teste(self.titular, phone="+55 48 97777-2222")
        # O "parou no meio" vai pela fila (AD2A), na janela local da unidade: o dia inteiro aqui.
        adesao.company_id.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
        self.env["gz.clinica.adesao"]._cron_recuperar()
        self.env["gz.clinica.adesao"]._cron_envios()
        self.env["gz.clinica.adesao"]._cron_recuperar()
        self.env["gz.clinica.adesao"]._cron_envios()
        # Só os DESTE titular: a cópia da produção traz solicitações reais
        # paradas, e a rotina (corretamente) lembra delas também.
        lembretes = [t for f, t in self.enviados if "falta pouco" in t
                     and "977772222" in "".join(c for c in (f or "") if c.isdigit())]
        self.assertEqual(len(lembretes), 1)
        self.assertIn("/adesao/k/", lembretes[0])

    def test_botao_da_ficha(self):
        contato_de_teste(self.titular, phone="+55 48 97777-3333")
        r = self.titular.action_gz_enviar_link_inclusao()
        self.assertEqual(r["params"]["type"], "success")
        self.assertTrue(any("/adesao/k/" in t for f, t in self.enviados))
        estranho = self.env["res.partner"].create({"name": "Sem Convênio", "is_paciente": True,
                                                   "data_nascimento": NASCIMENTO_ADULTO})
        with self.assertRaises(UserError):
            estranho.action_gz_enviar_link_inclusao()

    def test_funil(self):
        convite, _link = self.Convite._gz_criar(self.vinculo)
        self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        self.env["gz.clinica.adesao.funil"].invalidate_model()
        etapas = self.env["gz.clinica.adesao.funil"].search(
            [("convenio_id", "=", self.vinculo.convenio_id.id)]).mapped("etapa")
        self.assertIn("1", etapas)
        self.assertIn("2", etapas)


@tagged("post_install", "-at_install", "gz_adesao")
class TestConvitePagina(HttpCase, _Base):
    #: o convite filtra robô de pré-visualização (INTA2, A.3): quem abre é um navegador
    NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                               "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}

    def test_link_abre_direto_nos_dependentes_e_vencido_cai_no_normal(self):
        _titular, vinculo = self._cenario(self.env)
        _convite, link = self.env["gz.clinica.adesao.convite"]._gz_criar(vinculo)
        caminho = "/adesao/k/" + link.rsplit("/", 1)[-1]
        r = self.url_open(caminho, allow_redirects=False, headers=self.NAVEGADOR)
        self.assertIn("/adesao", r.headers.get("Location", ""))
        opcoes = self.url_open("/adesao/api/opcoes", data=json.dumps(
            {"jsonrpc": "2.0", "method": "call", "params": {"pagina": "/adesao"}}),
            headers={"Content-Type": "application/json"}).json()["result"]
        self.assertEqual(opcoes["sessao"]["titular"], "Marina")
        invalido = self.url_open("/adesao/k/naoexiste", allow_redirects=False,
                                 headers=self.NAVEGADOR)
        self.assertIn("convite=invalido", invalido.headers.get("Location", ""))

    def test_assinar_sem_sessao_volta_para_a_pagina(self):
        r = self.url_open("/adesao/assinar", allow_redirects=False)
        self.assertIn("/adesao", r.headers.get("Location", ""))


@tagged("post_install", "-at_install", "gz_adesao")
class TestAprovacaoHumana(GzClinicaTestCase, _Base):
    """O OK final é sempre humano (28/09/2026)."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env, dependentes_max=2)
        contato_de_teste(self.titular, phone="+55 48 96666-1111")
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _enviada(self, nomes):
        convite, _l = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        adesao, _a = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        with patch("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo._gz_termo_enviar_agora",
                   return_value=None):
            adesao._gz_incluir([{"nome": n, "data_nascimento": "2015-03-03", "parentesco": "filho",
                                 "sexo": "F", "cpf": False, "telefone": False, "email": False,
                                 "foto": False} for n in nomes])
        # Simula o termo assinado (ou dispensado): a solicitação na conferência.
        adesao.sudo().write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        return adesao

    def test_aprovar_ativa_e_avisa_o_titular(self):
        adesao = self._enviada(["Lia Souza Lima"])
        vinculo = adesao.vinculo_ids
        self.assertFalse(vinculo.ativo)
        self.assertEqual(self.titular.gz_familia_count, 1, "quem aguarda aparece na família")
        adesao.action_aprovar()
        self.assertTrue(vinculo.ativo)
        self.assertFalse(vinculo.aguardando_aprovacao)
        self.assertEqual(adesao.dependente_ids.situacao, "incluido")
        self.assertEqual(adesao.estado, "concluida")
        # O aviso de aprovação vai pela fila (AD2G, onda a2): a rotina o manda; "aprovad" vale
        # para o texto antigo ("aprovada") e para o do momento `aprovado` ("foi aprovado").
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertTrue(any("aprovad" in t for f, t in self.enviados if "96666" in f))

    def test_regras_do_plano_valem_na_aprovacao(self):
        adesao = self._enviada(["Mel Souza Lima"])
        # Enquanto aguardava, a recepção pôs outros dois dependentes ativos.
        for nome in ("Ivo Souza Lima", "Gael Souza Lima"):
            pessoa = self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                     "data_nascimento": NASCIMENTO_ADULTO})
            self.env["gz.clinica.paciente.convenio"].create({
                "paciente_id": pessoa.id, "convenio_id": self.vinculo.convenio_id.id,
                "tipo_titularidade": "dependente", "titular_id": self.titular.id,
                "numero_identificacao": "UC-AUTO"})
        with self.assertRaisesRegex(UserError, "permite até"):
            adesao.action_aprovar()

    def test_limite_conferido_ja_no_envio(self):
        adesao = self._enviada(["Ana Souza Lima", "Bia Souza Lima", "Cid Souza Lima"])
        self.assertFalse(adesao.vinculo_ids)
        self.assertEqual(set(adesao.dependente_ids.mapped("situacao")), {"conferencia"})
        self.assertIn("permite até", adesao.motivo_pendencia)

    def test_acao_familia(self):
        acao = self.titular.action_gz_ver_familia()
        self.assertIn(("titular_id", "=", self.titular.id), acao["domain"])


@tagged("post_install", "-at_install", "gz_adesao")
class TestCasoMisto(GzClinicaTestCase, _Base):
    """Regressão (28/09/2026): algo a conferir → pendente JÁ, e a assinatura
    atualiza a pendência sem duplicar a atividade."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        self.env["res.partner"].create({"name": "Já Cadastrada", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        trava = patch(ENVIO, return_value={"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def test_misto_fica_pendente_e_assinatura_nao_duplica_atividade(self):
        convite, _l = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        adesao, _a = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        with patch("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo._gz_termo_enviar_agora",
                   return_value=None):
            adesao._gz_incluir([
                {"nome": "Já Cadastrada Dois", "data_nascimento": "2015-01-01", "parentesco": "filho",
                 "sexo": "F", "cpf": "11144477735", "telefone": False, "email": False, "foto": False},
                {"nome": "Rui Souza Lima", "data_nascimento": "2015-01-01", "parentesco": "filho",
                 "sexo": "M", "cpf": False, "telefone": False, "email": False, "foto": False}])
        self.assertEqual(adesao.estado, "pendente", "a recepção precisa ver a conferência JÁ")
        # 2611a (decisão 3): com o termo do Rui ainda a assinar, nada de tarefa nem prazo
        self.assertFalse(adesao.activity_ids)
        self.assertFalse(adesao.prazo_em)
        adesao._gz_termo_assinado()
        self.assertEqual(adesao.estado, "pendente")
        self.assertIn("Termo assinado", adesao.motivo_pendencia)
        antes = len(adesao.activity_ids)
        self.assertTrue(antes, "assinado, a tarefa de conferir nasce")
        self.assertTrue(adesao.prazo_em)
        adesao._gz_termo_assinado()
        self.assertEqual(len(adesao.activity_ids), antes, "a assinatura atualiza, não duplica")


def _cpf_t5(numero):
    """CPF válido a partir de 9 dígitos (fixtures de família COM CPF)."""
    digitos = [int(c) for c in "%09d" % numero]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    return "".join(str(d) for d in digitos)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t5")
class TestFamiliaUnicaAutoatendimento(GzClinicaTestCase, _Base):
    """A família do autoatendimento pela primitiva única (T5, 12/10/2026).

    O formulário, o limite do plano e a contagem da ficha leem a MESMA
    família (`_gz_vinculos_familia`), e o resultado é o de antes da troca
    (estes testes passam na onda0 e depois): quem saiu não conta, quem
    AGUARDA aprovação conta no limite e na ficha mas não no formulário, a
    família do mesmo titular em outro convênio não entra, e a linha na
    CONFERÊNCIA (sem vínculo) soma no limite."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env, dependentes_max=4)
        trava = patch(ENVIO, return_value={"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        coop = self.vinculo.convenio_id

        def dep(nome, cpf, convenio=coop, uc="UC-AUTO"):
            pessoa = self._gz_paciente(nome, vat=_cpf_t5(cpf))
            return Vinculo.create({
                "paciente_id": pessoa.id, "convenio_id": convenio.id,
                "tipo_titularidade": "dependente", "titular_id": self.titular.id,
                "numero_identificacao": uc})

        self.ativo = dep("Ana Ativa Lima", 731100001)
        self.saiu = dep("Sara Saiu Lima", 731100002)
        self.saiu.ativo = False
        self.aguardando = Vinculo._gz_incluir_dependentes(
            self.vinculo, [{"nome": "Gabi Aguarda Lima", "cpf": _cpf_t5(731100003)}],
            origem="autoatendimento", ativo=False)
        outro = self.env["res.partner"].create({
            "name": "Outro convênio (T5)", "is_company": True, "is_convenio": True})
        Vinculo.create({"paciente_id": self.titular.id, "convenio_id": outro.id,
                        "numero_identificacao": "CART-T5"})
        self.de_la = dep("Otto Outro Lima", 731100004, convenio=outro, uc="CART-T5")
        self.adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": coop.id, "cpf": "52998224725", "estado": "identificada"})

    def test_formulario_mostra_os_ativos_desta_uc(self):
        info = self.adesao._gz_info_formulario()
        self.assertEqual(info["dependentes"], ["Ana"])

    def test_limite_conta_ativos_e_quem_aguarda_aprovacao(self):
        self.assertFalse(self.adesao._gz_excede_limite(2), "Ana + Gabi + 2 = 4")
        erro = self.adesao._gz_excede_limite(3)
        self.assertIn("permite até 4", erro)
        self.assertIn("(ou pediu) 2 ", erro)

    def test_limite_conta_quem_esta_na_conferencia(self):
        self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": self.adesao.id, "nome": "Caio Confere Lima",
            "data_nascimento": "2015-01-01", "situacao": "conferencia"})
        self.assertFalse(self.adesao._gz_excede_limite(1))
        self.assertIn("(ou pediu) 3 ", self.adesao._gz_excede_limite(2))

    def test_ficha_conta_ativos_e_quem_aguarda_em_qualquer_convenio(self):
        self.assertEqual(self.titular.gz_familia_count, 3, "Ana, Gabi e Otto")
        self.assertEqual(self.titular.gz_dependente_ids,
                         self.ativo.paciente_id | self.de_la.paciente_id)


# ── Núcleo do pedido (AD2A, onda a2 do upgrade do autoatendimento, 15/10/2026) ──────────────────
FUSO = "America/Sao_Paulo"
ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")
CARIMBOS = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.8.0" / "post-40-carimbos.py"
#: a linha "onde se configura" dos 3 templates de aviso: a de antes (caminho que não existe mais)
#: e a de agora (decisao_admin §3, A14)
CAMINHO_ANTIGO = "Configurações → Clínica → Autoatendimento → Avisar por e-mail."
CAMINHO_NOVO = ("Definições → Contratos → Autoatendimento do convênio — avisos para a equipe → "
                "Avisar por e-mail.")
RODAPE_PROCESSO = "Não responda: este é um canal apenas de comunicação do processo."
RODAPE_CAPTACAO = "Para não receber mais estas mensagens, responda SAIR."


def _png(cor):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), cor).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _migracao_carimbos():
    spec = importlib.util.spec_from_file_location("gz_adesao_ad2a_post_40", CARIMBOS)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2a")
class TestNucleoPedido(GzClinicaTestCase, _Base):
    """Núcleo do pedido (AD2A): código pelo momento `codigo` com finalidade "processo", avisos à
    equipe e "parou no meio" pela fila, expiração alinhada ao prometido, carimbos estáveis e
    fotos de cancelado antigo (decisao_admin §3: A5, D4/A7, F1, F6, A9, A14).

    Cada teste falha contra a tag `adesao_w1`, em que o código saía sem finalidade (o opt-out de
    divulgação o barrava), `celular_final` guardava 2 dígitos, os avisos do cadastro falavam
    "inclusão", o "parou no meio" marcava o lembrete antes de enviar e ignorava o provedor, o
    cadastro salvo era cancelado em 24 h, `enviada_em` era o único carimbo (regravado na
    assinatura), a migração post-40 era vazia e as fotos de cancelado com vínculo ficavam.

    O WhatsApp é SEMPRE simulado, com o opt-out de verdade (`wl.consent`): só a finalidade
    "processo" passa por cima dele. A janela de mensagens da unidade é o dia inteiro, para o
    relógio da máquina não decidir o teste."""

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.unidade.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0,
                            "gz_adesao_responsavel_ids": [(5, 0, 0)]})
        self.admin = self.env.ref("base.user_admin")       # o responsável padrão
        self.admin.partner_id.phone = "+55 48 98888-1111"
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.envios = []
        self.respostas = {}         # 4 últimos dígitos do número → situações devolvidas, na ordem
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    # ── auxiliares ──────────────────────────────────────────────────────
    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_fw1):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or "",
                            "finalidade": finalidade})
        if finalidade != "processo" and env["wl.consent"].is_blocked(fone):
            return {"status": "opted_out", "phone": fone}
        fila = self.respostas.get(_digitos(fone)[-4:]) or []
        return {"status": fila.pop(0) if fila else "sent", "phone": fone}

    def _para(self, final):
        return [e for e in self.envios if _digitos(e["fone"]).endswith(final)]

    def _pedido(self, **vals):
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": self.unidade.id,
                 "cpf": "52998224725"}
        dados.update(vals)
        return self.Adesao.create(dados)

    def _cadastro(self, **vals):
        dados = {"tipo": "cadastro", "titular_id": False, "titular_vinculo_id": False,
                 "cpf": "39053344705"}
        dados.update(vals)
        return self._pedido(**dados)

    def _enviado(self):
        """Pedido enviado pelo caminho da página: código, dependente e termo a assinar."""
        adesao = self._pedido()
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(_codigo_de(self.envios[-1]["texto"]))
        with patch(ENVIAR_TERMO, return_value=None):
            adesao._gz_incluir([{"nome": "Ana Souza Lima", "data_nascimento": "2016-03-03",
                                 "parentesco": "filho", "sexo": "F", "cpf": "", "telefone": False,
                                 "email": False, "foto": False}])
        self.assertTrue(adesao.contrato_id, "o cenário precisa do termo de inclusão")
        return adesao

    def _envelhecer(self, pedidos, quando):
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_adesao SET create_date = %s WHERE id IN %s",
                            (quando, tuple(pedidos.ids)))
        self.env.invalidate_all()

    # ── D4/A7 ───────────────────────────────────────────────────────────
    def test_codigo_sai_mesmo_com_optout_de_marketing(self):
        """Quem respondeu SAIR continua recebendo o código que pediu na tela: momento `codigo` da
        unidade, finalidade "processo" e o rodapé do processo. Antes (adesao.py:186-198) o
        opt-out de divulgação barrava o código e a tela dizia só "Não conseguimos enviar"."""
        Consent = self.env["wl.consent"].sudo()
        Consent.set_state(self.titular.phone, "opted_out", "teste AD2A")
        self.assertTrue(Consent.is_blocked(self.titular.phone))
        adesao = self._pedido()
        adesao._gz_enviar_codigo()
        envio = self.envios[-1]
        self.assertEqual(envio["finalidade"], "processo")
        codigo = _codigo_de(envio["texto"])
        self.assertTrue(envio["texto"].startswith("*%s* é o seu código Convsul.\n" % codigo),
                        envio["texto"])
        self.assertIn("continuar o seu pedido de inclusão. Vale por 10 minutos.", envio["texto"])
        self.assertIn("\n\n—\n" + RODAPE_PROCESSO, envio["texto"])
        adesao._gz_conferir_codigo(codigo)
        self.assertEqual(adesao.estado, "identificada")
        # A situação do provedor vira a frase certa na tela, e nada fica gravado nem gasto.
        outro = self._pedido(cpf="39053344705")
        for situacao, frase in (
                # FW2b (FW2-M1): pedido de CPF com cadastro — a frase não diz nada do cadastro
                ("rate_limited", r"^Não conseguimos enviar o código agora\. Procure a recepção da "
                                 r"sua unidade ou tente mais tarde\.$"),
                ("failed", r"^Não conseguimos enviar o código agora\. Procure a recepção da sua "
                           r"unidade ou tente mais tarde\.$"),
                ("skipped_test", r"^Sistema em modo de teste: ")):
            with self.subTest(situacao=situacao):
                self.respostas["7766"] = [situacao]
                with self.assertRaisesRegex(UserError, frase):
                    outro._gz_enviar_codigo()
                self.assertFalse(outro.codigo_hash)
                self.assertEqual(outro.codigo_envios, 0, "o que não saiu não gasta o limite")

    # ── A14 ─────────────────────────────────────────────────────────────
    def test_celular_final_quatro_digitos(self):
        """A página mostra os 4 últimos dígitos (main.py:380); o pedido gravava 2 (adesao.py:182)."""
        adesao = self._pedido()
        adesao._gz_enviar_codigo()
        self.assertEqual(adesao.celular_final, "7766")
        cadastro = self._cadastro(celular_novo_pendente="48991110003")
        cadastro._gz_enviar_codigo()
        self.assertEqual(cadastro.celular_final, "0003")
        self.assertIn("continuar o seu pré-cadastro", self.envios[-1]["texto"])

    def test_textos_do_cadastro_nao_falam_inclusao(self):
        """No cadastro novo, os avisos à equipe diziam "Inclusão para aprovar", "Conferir
        inclusão", "clique em Aprovar inclusão" e "Inclusão de … parada" (adesao.py:582-620,
        :652, :702)."""
        # O WhatsApp à equipe também espera o expediente do calendário (M8, onda c1; INTC1): sem
        # o horário comercial vale só a janela (o dia inteiro), e o relógio não decide o teste.
        self.unidade.gz_adesao_horario_comercial = False
        cadastro = self._cadastro(estado="aguardando_assinatura", t_nome="Selma Souza Prado",
                                  celular="48991110003")
        cadastro._gz_termo_assinado(self.env["gz.contrato"])       # nada mais a assinar
        self.assertEqual(cadastro.estado, "pendente")
        cadastro.prazo_em = fields.Datetime.now() - timedelta(hours=1)
        self.env["gz.clinica.adesao"]._cron_prazo()
        self.assertTrue(cadastro.atrasada)
        self.env["gz.clinica.adesao"]._cron_envios()
        equipe = self._para("1111")
        self.assertEqual(len(equipe), 2, "para conferir e atrasada, pela fila")
        assuntos = [m.subject for m in cadastro.message_ids if m.subject]
        self.assertIn("Pré-cadastro para aprovar", assuntos)
        textos = (assuntos + [m.body for m in cadastro.message_ids]
                  + cadastro.activity_ids.mapped("summary") + [cadastro.motivo_pendencia]
                  + [e["texto"] for e in equipe])
        for texto in textos:
            self.assertNotIn("inclus", str(texto or "").lower(), texto)

    # ── A5 ──────────────────────────────────────────────────────────────
    def test_retomada_limitada_ainda_sai(self):
        """O "parou no meio" marcava `lembrete_em` ANTES de enviar e ignorava a resposta do
        provedor (adesao.py:298-330): com o teto da hora cheio, a mensagem sumia. Agora vai pela
        fila: limitado, nova tentativa, enviado — uma vez só, com a linha de SAIR (captação)."""
        convite, _link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        adesao, _acesso = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        adesao.sudo().identificada_em = fields.Datetime.now() - timedelta(hours=1)
        contato_de_teste(self.titular, phone="+55 48 97777-2222")
        cadastro = self._cadastro(estado="identificada", t_nome="Selma Souza Prado",
                                  celular="48991110003",
                                  identificada_em=fields.Datetime.now() - timedelta(hours=1))
        self.respostas["2222"] = ["rate_limited"]
        self.env["gz.clinica.adesao"]._cron_recuperar()
        self.assertTrue(adesao.lembrete_em and cadastro.lembrete_em, "marcado ao entrar na fila")
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "retomada_inclusao")
        self.assertEqual(len(envio), 1)
        self.assertFalse(self._para("2222"), "a rotina dos lembretes não envia: registra")
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(envio.estado, "limitado")
        envio.proxima_em = fields.Datetime.now() - timedelta(minutes=1)    # passou o quarto de hora
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(envio.estado, "enviado")
        entregue = self._para("2222")[-1]
        self.assertIn("/adesao/k/", entregue["texto"])
        self.assertTrue(entregue["texto"].endswith(RODAPE_CAPTACAO), "captação: a linha de SAIR")
        self.assertEqual(entregue["finalidade"], "geral", "captação respeita o SAIR")
        self.env["gz.clinica.adesao"]._cron_recuperar()
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(len(self._para("2222")), 2, "uma tentativa limitada e uma entrega")
        retomada = self._para("0003")
        self.assertEqual(len(retomada), 1)
        self.assertIn("concluir o seu cadastro", retomada[0]["texto"])
        self.assertIn("/adesao/r/%s/" % cadastro.id, retomada[0]["texto"])

    # ── F1 ──────────────────────────────────────────────────────────────
    def test_cadastro_salvo_nao_cancela_no_segundo_dia(self):
        """O cadastro parado era cancelado em 24 h (adesao.py:717-723), mas o lembrete promete o
        link de retomada por 3 dias (cadastro.py:32): quem voltava no 2º dia caía em "Este link
        venceu ou já foi usado" e perdia os dados salvos."""
        agora = fields.Datetime.now()
        cadastro = self._cadastro(estado="identificada", t_nome="Selma Souza Prado",
                                  celular="48991110003",
                                  identificada_em=agora - timedelta(hours=30))
        link = cadastro._gz_link_retomada()                   # o lembrete de +30 min
        cadastro.write({"lembrete_em": agora - timedelta(hours=29, minutes=30),
                        "retomada_expira": agora + timedelta(days=3)
                        - timedelta(hours=29, minutes=30)})
        esqueceu = self._pedido(cpf="11144477735", estado="identificando")
        abandonado = self._cadastro(cpf="12345678909", estado="identificada",
                                    celular="48991110004",
                                    identificada_em=agora - timedelta(days=4),
                                    lembrete_em=agora - timedelta(days=4),
                                    retomada_expira=agora - timedelta(hours=1))
        self._envelhecer(cadastro | esqueceu, agora - timedelta(hours=30))
        self._envelhecer(abandonado, agora - timedelta(days=4))
        self.env["gz.clinica.adesao"]._cron_expirar()
        self.assertEqual(cadastro.estado, "identificada", "o link prometido ainda vale")
        self.assertTrue(cadastro._gz_retomar(link.rsplit("/", 1)[-1]), "e a retomada funciona")
        self.assertEqual(esqueceu.estado, "cancelada", "pediu o código e não voltou: 1 dia")
        self.assertEqual(abandonado.estado, "cancelada", "venceu o prometido: encerrado")

    # ── F6 ──────────────────────────────────────────────────────────────
    def test_primeiro_envio_nao_muda_ao_assinar(self):
        """`enviada_em` é regravado na assinatura (adesao.py:703) e `aceite_em` a cada alteração:
        o tempo envio→assinatura não se media. Os carimbos estáveis nascem no 1º envio e na
        entrada na aprovação; a hora do aviso é a local da unidade (A19)."""
        with freeze_time("2026-10-15 13:00:00"):
            adesao = self._enviado()
        envio = datetime(2026, 10, 15, 13, 0)
        self.assertEqual(adesao.primeiro_envio_em, envio)
        self.assertFalse(adesao.assinada_em)
        with freeze_time("2026-10-16 09:30:00"):
            adesao._gz_termo_assinado(adesao.contrato_id)
        assinatura = datetime(2026, 10, 16, 9, 30)
        self.assertEqual(adesao.estado, "pendente")
        self.assertEqual(adesao.primeiro_envio_em, envio, "não muda ao assinar")
        self.assertEqual(adesao.assinada_em, assinatura)
        self.assertEqual(adesao.enviada_em, assinatura, "na conferência desde a assinatura")
        self.assertIn("Termo assinado em 16/10 06:30.", adesao.motivo_pendencia)

    def test_migracao_carimbos(self):
        """post-40: os pedidos de antes ganham os carimbos — o 1º envio pelo menor entre
        `aceite_em`, `enviada_em` e a 1ª entrada em "aguardando assinatura"/"pendente" do
        histórico; a entrada na aprovação pela última assinatura, quando todos os termos estão
        assinados — e os 3 templates de aviso trocam o caminho errado da configuração (A14) só
        onde o trecho antigo está intacto. Não manda mensagem; idempotente."""
        migracao = _migracao_carimbos()
        t0, t1 = datetime(2026, 10, 15, 13, 0), datetime(2026, 10, 16, 9, 30)
        with freeze_time("2026-10-15 13:00:00"):
            assinado = self._enviado()
            self.env.flush_all()
            self.env.cr.flush()                           # o que estiver pendente, às 13h
        alterado = self._pedido(cpf="39053344705", estado="identificada")
        # O `create` descarta o histórico das escritas da mesma transação (`_track_discard`): em
        # produção, o envio vem numa requisição depois da criação.
        self.env.flush_all()
        self.env.cr.flush()
        with freeze_time("2026-10-14 10:00:00"):
            alterado.write({"estado": "aguardando_assinatura"})
            self.env.flush_all()
            self.env.cr.flush()                           # o histórico (tracking) do envio
        nunca = self._pedido(cpf="11144477735", estado="identificada")
        migrado = self._pedido(cpf="12345678909", estado="pendente", enviada_em=t1, aceite_em=t1,
                               primeiro_envio_em=t0)
        # O banco de antes da versão: o `enviada_em` regravado na assinatura, sem carimbos.
        self.env.flush_all()
        cr = self.env.cr
        cr.execute("UPDATE gz_contrato SET estado = 'assinado', data_assinatura = %s WHERE id = %s",
                   (t1, assinado.contrato_id.id))
        cr.execute("""UPDATE gz_clinica_adesao SET estado = 'pendente', aceite_em = %s,
                             enviada_em = %s, primeiro_envio_em = NULL, assinada_em = NULL
                       WHERE id = %s""", (t0, t1, assinado.id))
        cr.execute("""UPDATE gz_clinica_adesao SET aceite_em = %s, enviada_em = %s,
                             alterada_em = %s, primeiro_envio_em = NULL WHERE id = %s""",
                   (t1, t1, t1, alterado.id))
        modelos = {nome: self.env.ref("gz_clinica_adesao.mail_template_aviso_%s" % nome)
                   for nome in ("enviada", "assinado", "atrasada")}
        intacto = "<div><p>Pedido para conferir</p><p>Quem recebe e em quais momentos: %s</p></div>"
        editado = "<div><p>Quem recebe e em quais momentos: fale com a Ana (gerência).</p></div>"
        for nome, corpo in (("enviada", intacto % CAMINHO_ANTIGO), ("assinado", editado),
                            ("atrasada", intacto % CAMINHO_ANTIGO)):
            cr.execute("UPDATE mail_template SET body_html = %s::jsonb WHERE id = %s",
                       (json.dumps({"en_US": corpo, "pt_BR": corpo}), modelos[nome].id))
        self.env.invalidate_all()
        antes = len(self.envios)

        def situacao():
            self.env.invalidate_all()
            cr.execute("SELECT id, body_html->>'en_US', body_html->>'pt_BR' FROM mail_template "
                       "WHERE id IN %s", (tuple(m.id for m in modelos.values()),))
            corpos = {linha[0]: linha[1:] for linha in cr.fetchall()}
            return ([(p.primeiro_envio_em, p.assinada_em)
                     for p in (assinado, alterado, nunca, migrado)],
                    {nome: corpos[m.id] for nome, m in modelos.items()})

        migracao.migrate(cr, "19.0.5.7.0")
        carimbos, corpos = situacao()
        self.assertEqual(carimbos[0], (t0, t1), "1º envio pelo aceite; aprovação pela assinatura")
        self.assertEqual(carimbos[1], (datetime(2026, 10, 14, 10, 0), False),
                         "alterado depois: o 1º envio vem do histórico; sem termo assinado")
        self.assertEqual(carimbos[2], (False, False), "nunca enviado")
        self.assertEqual(carimbos[3], (t0, False), "já tinha o carimbo: não muda")
        for nome in ("enviada", "atrasada"):
            for corpo in corpos[nome]:
                self.assertIn(CAMINHO_NOVO, corpo)
                self.assertNotIn(CAMINHO_ANTIGO, corpo)
        self.assertEqual(corpos["assinado"], (editado, editado), "texto editado fica como está")
        self.assertEqual(len(self.envios), antes, "a migração não manda mensagem")
        migracao.migrate(cr, "19.0.5.7.0")
        self.assertEqual(situacao(), (carimbos, corpos), "idempotente")

    # ── A9 ──────────────────────────────────────────────────────────────
    def test_fotos_de_cancelado_antigo_apagadas(self):
        """A limpeza só apagava o pedido cancelado SEM vínculo (adesao.py:724-728): com vínculo, a
        conta de luz, o documento, a selfie e as fotos dos dependentes ficavam para sempre.
        Encerrado há mais de 180 dias: as fotos saem e o pedido fica (histórico)."""
        foto = _png((200, 30, 30))
        Linha = self.env["gz.clinica.adesao.dependente"].sudo()

        def cancelado(cpf, estado="cancelada"):
            pedido = self._cadastro(cpf=cpf, estado=estado, vinculo_ids=[(6, 0, self.vinculo.ids)],
                                    foto_conta=foto, foto_documento=foto, foto_selfie=foto)
            linha = Linha.create({"adesao_id": pedido.id, "nome": "Lia Souza Lima",
                                  "data_nascimento": "2016-01-01", "foto": foto})
            return pedido, linha

        antigo, linha_antiga = cancelado("39053344705")
        recente, linha_recente = cancelado("11144477735")
        tardio, _linha = cancelado("12345678909", estado="pendente")
        # O `create` descarta o histórico das escritas da mesma transação (`_track_discard`).
        self.env.flush_all()
        self.env.cr.flush()
        with freeze_time(fields.Datetime.now() - timedelta(days=7)):
            tardio.write({"estado": "cancelada"})          # criado há 200 dias, encerrado há 7
            self.env.flush_all()
            self.env.cr.flush()
        self._envelhecer(antigo | tardio, fields.Datetime.now() - timedelta(days=200))
        self.env["gz.clinica.adesao"]._cron_expirar()
        self.env.invalidate_all()
        self.assertTrue(antigo.exists(), "com vínculo, o pedido fica no histórico")
        self.assertFalse(antigo.foto_conta or antigo.foto_documento or antigo.foto_selfie)
        self.assertFalse(linha_antiga.foto)
        Anexo = self.env["ir.attachment"].sudo()
        self.assertFalse(Anexo.search_count([("res_model", "=", antigo._name),
                                             ("res_id", "=", antigo.id), ("res_field", "!=", False)]))
        self.assertFalse(Anexo.search_count([("res_model", "=", Linha._name),
                                             ("res_id", "=", linha_antiga.id),
                                             ("res_field", "!=", False)]))
        self.assertTrue(any("180 dias" in (m.body or "") for m in antigo.message_ids))
        self.assertTrue(recente.foto_conta and recente.foto_selfie and linha_recente.foto,
                        "encerrado agora: ainda não")
        self.assertTrue(tardio.foto_conta, "encerrado há 7 dias: ainda não")
