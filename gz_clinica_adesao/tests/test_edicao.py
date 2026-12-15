# -*- coding: utf-8 -*-
"""Pedido em andamento: acompanhar e alterar antes da conferência (10/10/2026).

Cada teste falha contra o código anterior: o CPF com pedido enviado ficava
travado (e destravava sozinho em 30 dias), o pedido não podia ser
alterado, e o limite do plano não contava quem estava na conferência.
O WhatsApp é SEMPRE simulado."""
import base64
import io
import json
import re
from datetime import datetime, timedelta
from unittest.mock import patch

import pytz
from PIL import Image

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import freeze_time

from odoo.addons.gz_clinica.tests.comum import (
    GzClinicaTestCase, contato_de_teste, marca_do_servidor)
from .test_adesao import CPF_TITULAR, ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")
#: navegador de verdade: o robô de pré-visualização (python-requests) não consome nem abre links
NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")


def _codigo_do_texto(texto):
    """O código de 6 dígitos da mensagem (com ou sem o negrito do WhatsApp: *123456*)."""
    return re.search(r"(?<!\d)(\d{6})(?!\d)", texto).group(1)


def _png(cor=(200, 30, 30)):
    saida = io.BytesIO()
    Image.new("RGB", (8, 8), cor).save(saida, format="PNG")
    return base64.b64encode(saida.getvalue())


def _pessoa(nome, cpf=False, nascimento="2016-03-03", id_linha=None):
    # FN1 (2110b): o site exige o CPF do dependente — sem `cpf`, um CPF válido para o nome
    dados = {"nome": nome, "data_nascimento": nascimento, "parentesco": "filho", "sexo": "F",
             "cpf": cpf or cpf_de_teste(nome), "telefone": False, "email": False, "foto": False,
             # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
             "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}
    if id_linha:
        dados["id"] = id_linha
    return dados


class _Pedido(_Base):

    def _preparar(self, dependentes_max=5):
        self.titular, self.vinculo = self._cenario(self.env, dependentes_max=dependentes_max)
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        termo = patch(ENVIAR_TERMO, return_value=None)
        termo.start()
        self.addCleanup(termo.stop)

    def _codigo(self):
        return _codigo_do_texto(self.enviados[-1][1])

    def _enviado(self, pessoas):
        """Pedido de inclusão enviado: o código no celular do cadastro, os
        dependentes e o termo (gerado, sem sair para o provedor)."""
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.vinculo.convenio_id.id, "cpf": "52998224725",
            "company_id": self.env.company.id})
        adesao._gz_enviar_codigo()
        adesao._gz_conferir_codigo(self._codigo())
        adesao._gz_incluir(pessoas)
        return adesao

    def _assinar(self, contrato):
        contrato.sudo().with_context(gz_contrato_interno=True).write({"estado": "assinado"})

    def _linha(self, adesao, nome):
        return adesao.dependente_ids.filtered(lambda l: l.nome == nome)


@tagged("post_install", "-at_install", "gz_adesao")
class TestPedidoEditavel(GzClinicaTestCase, _Pedido):

    def setUp(self):
        super().setUp()
        self._preparar()

    def test_codigo_de_alteracao_vai_ao_celular_atual_do_cadastro(self):
        # Obra 0811 (BUG-12; revisão do N2b, Menor 6 — decisão): no pedido de titular ATIVO, as
        # mensagens E os códigos vão ao celular ATUAL do cadastro — o que a troca de contato
        # atualiza —, e não à cópia que o pedido guardou no envio (antes, o código ia à cópia e as
        # mensagens ao cadastro: dois números para o mesmo pedido). Com fixo no cadastro, vale o
        # celular do pedido (`test_contato_adesao`).
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        adesao.sudo().celular = "48977776666"          # confirmado no envio
        contato_de_teste(self.titular, phone="+55 48 91111-0000")        # o cadastro mudou depois
        final = adesao._gz_enviar_codigo_edicao()
        self.assertEqual(final, "0000")
        self.assertIn("911110000", "".join(c for c in self.enviados[-1][0] if c.isdigit()))
        estado = adesao.estado
        with self.assertRaisesRegex(UserError, "incorreto"):
            adesao._gz_conferir_codigo_edicao("000000" if self._codigo() != "000000" else "111111")
        token = adesao._gz_conferir_codigo_edicao(self._codigo())
        self.assertTrue(adesao._gz_acesso_ok(token))
        self.assertEqual(adesao.estado, estado, "ver o pedido não muda a situação")

    # ── 28/10/2026 (dono): o limite de códigos de ver/alterar/assinar ─────────────────────
    def _novo_codigo(self, adesao, valendo=False):
        """Pede um código como a pessoa, 2 min depois do anterior (fora do "duplo clique");
        `valendo`: o anterior ainda vale (reenvio)."""
        agora = fields.Datetime.now()
        adesao.sudo().write({
            "codigo_enviado_em": agora - timedelta(minutes=2),
            "codigo_expira": agora + timedelta(minutes=5) if valendo else agora - timedelta(minutes=1),
            "codigo_tentativas": 0})
        return adesao._gz_enviar_codigo_edicao()

    def _sem_tetos_globais(self):
        icp = self.env["ir.config_parameter"].sudo()
        for chave in ("cpf_dia", "codigo_email_dia", "codigo_ip_hora"):
            icp.set_param("gz_adesao.limite_" + chave, "50")

    def test_seis_codigos_e_a_frase_com_a_hora(self):
        self._sem_tetos_globais()
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        adesao.sudo().celular = "48977776666"
        for _vez in range(6):
            self._novo_codigo(adesao)
        self.assertEqual(adesao.edicao_envios, 6)
        with self.assertRaisesRegex(UserError, r"Você pediu muitos códigos\. Tente de novo a partir"):
            self._novo_codigo(adesao)
        self.assertTrue(adesao._gz_codigo_bloqueado()[0])

    def test_reenvio_com_o_codigo_valendo_nao_gasta_o_limite(self):
        self._sem_tetos_globais()
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        adesao.sudo().celular = "48977776666"
        for _vez in range(6):
            self._novo_codigo(adesao)
        self._novo_codigo(adesao, valendo=True)      # não viu chegar: "Reenviar código"
        self.assertEqual(adesao.edicao_envios, 6, "o reenvio não conta")

    def test_recepcao_libera_e_os_tetos_contam_dai(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        adesao.sudo().celular = "48977776666"
        self._sem_tetos_globais()
        for _vez in range(6):
            self._novo_codigo(adesao)
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_cpf_dia", "6")
        self.assertTrue(adesao._gz_codigo_bloqueado()[0])
        adesao._gz_liberar_codigos("teste")
        self.assertFalse(adesao._gz_codigo_bloqueado()[0], "o teto do CPF conta a partir daqui")
        self.assertTrue(self._novo_codigo(adesao))
        self.assertEqual(adesao.edicao_envios, 1)

    def test_incluir_depois_de_assinado_gera_termo_complementar(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        primeiro = adesao.contrato_id
        self.assertTrue(primeiro, "a base de teste gera o termo de inclusão")
        self._assinar(primeiro)
        self.assertEqual(adesao.estado, "pendente")
        ana = self._linha(adesao, "Ana Souza Lima")
        r = adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id),
                                      _pessoa("Bia Souza Lima")], aceite=True)
        self.assertTrue(r["mudou"])
        self.assertEqual(adesao.estado, "aguardando_assinatura", "falta assinar o complemento")
        segundo = adesao.contrato_id
        self.assertNotEqual(segundo, primeiro)
        bia = self._linha(adesao, "Bia Souza Lima")
        self.assertEqual(segundo.dependente_vinculo_ids, bia.vinculo_id,
                         "o complemento traz só quem entrou depois da assinatura")
        self.assertEqual(primeiro.estado, "assinado", "o termo assinado continua valendo")
        self.assertEqual(adesao._gz_termos(), primeiro | segundo)
        with self.assertRaises(UserError):              # aguardando a assinatura
            adesao.action_aprovar()
        self._assinar(segundo)
        self.assertEqual(adesao.estado, "pendente")
        adesao.action_aprovar()
        self.assertTrue(all(adesao.vinculo_ids.mapped("ativo")))
        self.assertEqual(len(adesao.vinculo_ids), 2)

    def test_alterar_antes_de_assinar_refaz_o_termo_com_todos(self):
        adesao = self._enviado([_pessoa("Ana Souza Lma")])
        primeiro = adesao.contrato_id
        ana = self._linha(adesao, "Ana Souza Lma")
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id),
                                  _pessoa("Bia Souza Lima")], aceite=True)
        self.assertEqual(primeiro.estado, "cancelado", "o termo não assinado é refeito")
        novo = adesao.contrato_id
        self.assertEqual(novo.dependente_vinculo_ids, adesao.dependente_ids.mapped("vinculo_id"))
        self.assertEqual(ana.partner_id.name, "Ana Souza Lima", "o cadastro criado acompanha")
        self.assertEqual(adesao.estado, "aguardando_assinatura")
        self.assertEqual(len(adesao.vinculo_ids.filtered("aguardando_aprovacao")), 2)

    def test_remover_dependente_sai_da_familia(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima"), _pessoa("Bia Souza Lima", "111.444.777-35")])
        self._assinar(adesao.contrato_id)
        ana, bia = self._linha(adesao, "Ana Souza Lima"), self._linha(adesao, "Bia Souza Lima")
        vinculo_bia, pessoa_bia = bia.vinculo_id, bia.partner_id
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id)], aceite=True)
        self.assertEqual(bia.situacao, "removido")
        self.assertFalse(vinculo_bia.aguardando_aprovacao)
        self.assertFalse(pessoa_bia.with_context(active_test=False).active)
        self.assertFalse(pessoa_bia.with_context(active_test=False).vat,
                         "o CPF não fica preso num cadastro arquivado")
        self.assertEqual(adesao.estado, "pendente", "quem ficou já está no termo assinado")
        self.assertIn("removeu Bia Souza Lima", adesao.motivo_pendencia)
        adesao.action_aprovar()
        self.assertFalse(vinculo_bia.ativo)
        self.assertTrue(ana.vinculo_id.ativo)
        # O mesmo CPF pode voltar num pedido futuro.
        self.env["res.partner"].create({"name": "Bia Outra", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO, "vat": "111.444.777-35"})

    def test_corrigir_cpf_para_o_de_outro_paciente_vai_para_a_conferencia(self):
        self.env["res.partner"].create({"name": "Já Cadastrada", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        ana = self._linha(adesao, "Ana Souza Lima")
        criado = ana.partner_id
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", "111.444.777-35", id_linha=ana.id)],
                                 aceite=True)
        self.assertEqual(ana.situacao, "conferencia")
        self.assertFalse(ana.vinculo_id)
        self.assertFalse(criado.with_context(active_test=False).active)
        self.assertEqual(adesao.estado, "pendente")

    def test_corrigir_linha_da_conferencia_libera_a_inclusao(self):
        self.env["res.partner"].create({"name": "Já Cadastrada", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        adesao = self._enviado([_pessoa("Ana Souza Lima", "111.444.777-35")])
        ana = self._linha(adesao, "Ana Souza Lima")
        self.assertEqual(ana.situacao, "conferencia")
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", "390.533.447-05", id_linha=ana.id)], aceite=True)
        self.assertEqual(ana.situacao, "aguardando", "o CPF certo entra na família")
        self.assertTrue(ana.vinculo_id.aguardando_aprovacao)
        self.assertEqual(adesao.estado, "aguardando_assinatura")

    def test_sem_mudanca_nao_mexe_em_nada(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        contrato = adesao.contrato_id
        ana = self._linha(adesao, "Ana Souza Lima")
        r = adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id)], aceite=True)
        self.assertFalse(r["mudou"])
        self.assertEqual(adesao.contrato_id, contrato)
        self.assertNotEqual(contrato.estado, "cancelado")

    def test_regras_da_alteracao(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        ana = self._linha(adesao, "Ana Souza Lima")
        with self.assertRaisesRegex(UserError, "aceitar"):
            adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id)])
        with self.assertRaisesRegex(UserError, "ao menos um"):
            adesao._gz_salvar_edicao([], aceite=True)
        with self.assertRaisesRegex(UserError, "mesmo CPF"):
            adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", "390.533.447-05", id_linha=ana.id),
                                      _pessoa("Bia Souza Lima", "390.533.447-05")], aceite=True)
        # A linha de OUTRO pedido (onda c1, A5: o mesmo CPF não envia um segundo pedido — o outro
        # é de outra família).
        outra = self.env["gz.clinica.adesao"].sudo().create({
            "cpf": "11144477735", "estado": "aguardando_assinatura", "tipo": "cadastro"})
        linha_outra = self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": outra.id, "nome": "Caio Souza Lima", "data_nascimento": "2016-03-03",
            "situacao": "aguardando"})
        with self.assertRaisesRegex(UserError, "Recarregue"):
            adesao._gz_salvar_edicao([_pessoa("Caio Souza Lima", id_linha=linha_outra.id)],
                                     aceite=True)
        adesao.sudo().estado = "concluida"
        with self.assertRaisesRegex(UserError, "não pode mais ser alterado"):
            adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id)], aceite=True)

    def test_uma_conferencia_por_familia_com_prazo_novo(self):
        self.env["res.partner"].create({"name": "Já Cadastrada", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})
        adesao = self._enviado([_pessoa("Ana Souza Lima", "111.444.777-35")])
        self.assertEqual(adesao.estado, "pendente")
        atividades = adesao.activity_ids
        self.assertTrue(atividades)
        adesao.sudo().write({"prazo_em": fields.Datetime.now() - timedelta(days=2), "atrasada": True})
        ana = self._linha(adesao, "Ana Souza Lima")
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", "111.444.777-35", id_linha=ana.id),
                                  _pessoa("Bia Souza Lima")], aceite=True)
        self.assertEqual(adesao.estado, "pendente", "ainda há o que conferir")
        # 2611a (decisão 3): a Bia entrou e o termo dela espera a assinatura — o prazo vencido e
        # a tarefa da conferência anterior saem; voltam (uma só) quando o termo for assinado
        self.assertTrue(adesao._gz_termos_a_assinar())
        self.assertFalse(adesao.atrasada)
        self.assertFalse(adesao.prazo_em)
        self.assertFalse(adesao.activity_ids & atividades)
        self.assertTrue(adesao.alterada_em)
        self.assertEqual(adesao.alteracoes, 1)
        for termo in adesao._gz_termos_a_assinar():
            self._assinar(termo)
        adesao._gz_avisar_envio(assinado=True)
        self.assertEqual(len(adesao.activity_ids), len(atividades), "uma por responsável, sem outra")
        self.assertGreater(adesao.prazo_em, fields.Datetime.now() - timedelta(minutes=1))

    def test_convite_abre_o_pedido_em_andamento(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        convite, _link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        aberta, acesso = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        self.assertEqual(aberta, adesao, "não começa um segundo pedido")
        self.assertTrue(aberta._gz_acesso_ok(acesso))
        self.assertIn(aberta.estado, ("aguardando_assinatura", "pendente"))

    def test_cancelar_cancela_todos_os_termos_nao_assinados(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        primeiro = adesao.contrato_id
        self._assinar(primeiro)
        ana = self._linha(adesao, "Ana Souza Lima")
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id),
                                  _pessoa("Bia Souza Lima")], aceite=True)
        complemento = adesao.contrato_id
        adesao.action_cancelar()
        self.assertEqual(complemento.estado, "cancelado")
        self.assertEqual(primeiro.estado, "assinado")


@tagged("post_install", "-at_install", "gz_adesao")
class TestLimiteEConferencia(GzClinicaTestCase, _Pedido):

    def setUp(self):
        super().setUp()
        self._preparar(dependentes_max=2)
        self.env["res.partner"].create({"name": "Já Cadastrada", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": "111.444.777-35"})

    def test_limite_do_plano_conta_quem_esta_na_conferencia(self):
        primeiro = self._enviado([_pessoa("Ana Souza Lima", "111.444.777-35")])
        ana = self._linha(primeiro, "Ana Souza Lima")
        self.assertEqual(ana.situacao, "conferencia")
        # Onda c1 (A5): um pedido aberto por CPF — os dois novos entram pela alteração do mesmo.
        primeiro._gz_salvar_edicao([_pessoa("Ana Souza Lima", "111.444.777-35", id_linha=ana.id),
                                    _pessoa("Bia Souza Lima"), _pessoa("Caio Souza Lima")],
                                   aceite=True)
        novos = primeiro.dependente_ids - ana
        self.assertEqual(set(novos.mapped("situacao")), {"conferencia"},
                         "Ana (na conferência) + 2 passaria do plano de 2")
        self.assertIn("permite até", primeiro.motivo_pendencia)

    def test_cron_avisa_termo_parado_uma_vez(self):
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self.assertEqual(adesao.estado, "aguardando_assinatura")
        adesao.sudo().enviada_em = fields.Datetime.now() - timedelta(days=4)
        self.env["gz.clinica.adesao"]._cron_parados()
        self.assertTrue(adesao.parado_avisado_em)
        self.assertTrue(adesao.activity_ids)
        quantas = len(adesao.message_ids)
        self.env["gz.clinica.adesao"]._cron_parados()
        self.assertEqual(len(adesao.message_ids), quantas, "uma vez só")
        self.assertEqual(adesao.estado, "aguardando_assinatura", "nada é cancelado sozinho")


@tagged("post_install", "-at_install", "gz_adesao")
class TestPedidoEmAndamentoPagina(HttpCase, _Base):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        termo = patch(ENVIAR_TERMO, return_value=None)
        termo.start()
        self.addCleanup(termo.stop)

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()["result"]

    def _codigo(self):
        return _codigo_do_texto(self.enviados[-1][1])

    def _pedido(self, dias=0):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "cpf": "52998224725", "estado": "identificada",
            "celular": "48999887766", "company_id": self.env.company.id})
        adesao._gz_incluir([_pessoa("Ana Souza Lima")])
        if dias:
            self.env.cr.execute("UPDATE gz_clinica_adesao SET create_date = now() - %s * interval '1 day' "
                                "WHERE id = %s", (dias, adesao.id))
        return adesao

    def test_pedido_antigo_ainda_conta_e_abre_para_alterar(self):
        adesao = self._pedido(dias=40)                  # passou dos antigos 30 dias
        antes = self.env["gz.clinica.adesao"].sudo().search_count([("cpf", "=", "52998224725")])
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["em_curso"], "pedido parado não deixa entrar um segundo")
        self.assertEqual(r["final"], "7766")
        self.assertNotIn("Ana", json.dumps(r), "nenhum dado antes do código")
        self.assertEqual(self.env["gz.clinica.adesao"].sudo().search_count(
            [("cpf", "=", "52998224725")]), antes)
        x = self._rpc("/adesao/api/pedido/codigo_enviar")
        self.assertTrue(x["ok"], x)
        info = self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        self.assertTrue(info["edicao"])
        linha = info["pedidos"][0]
        self.assertEqual(linha["nome"], "Ana Souza Lima")
        # Recarregar a página volta à alteração.
        self.assertTrue(self._rpc("/adesao/api/opcoes", pagina="/adesao")["sessao"]["edicao"])
        r = self._rpc("/adesao/api/pedido/salvar", aceite=True, dependentes=[
            dict(_pessoa("Ana Souza Lima"), id=linha["id"]), _pessoa("Bia Souza Lima")])
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["mudou"])
        self.assertEqual(sorted(adesao.dependente_ids.mapped("nome")), ["Ana Souza Lima", "Bia Souza Lima"])

    def test_salvar_sem_codigo_e_recusado(self):
        self._pedido()
        self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        r = self._rpc("/adesao/api/pedido/salvar", aceite=True, dependentes=[_pessoa("Bia Souza Lima")])
        self.assertFalse(r["ok"])
        self.assertFalse(self._rpc("/adesao/api/pedido/assinar")["ok"])

    def test_link_pessoal_mostra_o_pedido(self):
        adesao = self._pedido()
        link = adesao._gz_link_acompanhar()
        caminho = link[link.index("/adesao/r/"):]
        r = self.url_open(caminho, allow_redirects=False)
        self.assertNotIn("convite=invalido", r.headers.get("Location", ""))
        opcoes = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.assertEqual(opcoes["pedido"]["nomes"], ["Ana"])
        self.assertEqual(opcoes["final"], "7766")
        invalido = self.url_open("/adesao/r/%s/errado" % adesao.id, allow_redirects=False)
        self.assertIn("convite=invalido", invalido.headers.get("Location", ""))


@tagged("post_install", "-at_install", "gz_adesao", "gz_adesao_up", "gz_up_ad2e")
class TestEdicaoJornada(GzClinicaTestCase, _Pedido):
    """Upgrade do autoatendimento, tarefa AD2E (decisao_admin §3: F7, A19, selfie; R2/A5 na
    jornada). Cada teste falha contra a onda a1 (tag `adesao_w1`): cada link pessoal novo matava
    o anterior (`acompanhar_hash` único); o "quando a equipe confere" saía no fuso do calendário
    (UTC quando criado sem fuso — o teste, com a frase do prazo, está em `TestPrazoDaConferencia`,
    onda a4); a correção do cadastro copiava a selfie para a foto do contato;
    o link pessoal ia em claro no pedido (`aviso_titular`) e saía fora da fila; o aviso de termo
    parado usava 3 dias fixos e mandava o WhatsApp à equipe dentro da rotina."""

    def setUp(self):
        super().setUp()
        self._preparar()

    def _token(self, link):
        return link.rsplit("/", 1)[-1]

    def test_varios_links_pessoais_valem(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        primeiros = [self._token(adesao._gz_link_acompanhar()) for _i in range(3)]
        for token in primeiros:
            self.assertTrue(adesao._gz_acompanhar_ok(token), "um link novo não mata os anteriores")
        # No máximo 10 válidos por pedido: o 11º derruba o mais antigo.
        mais = [self._token(adesao._gz_link_acompanhar()) for _i in range(8)]
        self.assertFalse(adesao._gz_acompanhar_ok(primeiros[0]))
        for token in primeiros[1:] + mais:
            self.assertTrue(adesao._gz_acompanhar_ok(token))
        self.assertFalse(adesao._gz_acompanhar_ok("outro"))
        self.assertNotIn(mais[-1], str(adesao.sudo().acompanhar_tokens), "só a impressão fica")
        # Cada um vale 60 dias.
        agora = fields.Datetime.now()
        with freeze_time(agora + timedelta(days=59)):
            self.assertTrue(adesao._gz_acompanhar_ok(mais[-1]))
        with freeze_time(agora + timedelta(days=61)):
            self.assertFalse(adesao._gz_acompanhar_ok(mais[-1]))
        # O link de antes desta versão (um só, em `acompanhar_hash`) vale até vencer.
        adesao.sudo().write({"acompanhar_hash": adesao._gz_hash("acompanhar:legado-123"),
                             "acompanhar_expira": agora + timedelta(days=5)})
        self.assertTrue(adesao._gz_acompanhar_ok("legado-123"))
        self.assertTrue(adesao._gz_acompanhar_ok(mais[-1]), "o legado não derruba os novos")
        with freeze_time(agora + timedelta(days=6)):
            self.assertFalse(adesao._gz_acompanhar_ok("legado-123"))
        # Pedido encerrado: o link ainda mostra a situação por 7 dias, e depois para.
        adesao.sudo().write({"estado": "concluida", "concluida_em": agora})
        self.assertTrue(adesao._gz_acompanhar_ok(mais[-1]))
        with freeze_time(agora + timedelta(days=8)):
            self.assertFalse(adesao._gz_acompanhar_ok(mais[-1]))
        outro = self._enviado([_pessoa("Bia Souza Lima")])
        token = self._token(outro._gz_link_acompanhar())
        outro.action_cancelar()
        self.env.flush_all()
        self.env.cr.precommit.run()                      # grava o histórico (tracking) do estado
        self.assertTrue(outro._gz_acompanhar_ok(token))
        with freeze_time(agora + timedelta(days=8)):
            self.assertFalse(outro._gz_acompanhar_ok(token))

    def test_alteracao_nao_copia_selfie(self):
        # o contato do pré-cadastro, pelo caminho do servidor (a marca é campo do servidor)
        titular = self.env["res.partner"].with_context(
            gz_adesao_cadastro_pendente=marca_do_servidor()).create({
                "name": "Paula Pereira Prado", "gz_cadastro_pendente": True})
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "estado": "pendente", "titular_id": titular.id,
            "titular_criado": True, "t_nome": "Paula Pereira Prado", "cpf": "39053344705",
            "convenio_id": self.vinculo.convenio_id.id, "company_id": self.env.company.id,
            "celular": "48999887766"})
        selfie = _png()
        adesao._gz_corrigir_titular({"foto_selfie": selfie})
        self.assertTrue(adesao.foto_selfie, "a selfie nova fica no pedido, para a conferência")
        self.assertFalse(titular.image_1920, "a selfie nunca vira a foto do contato (LGPD)")
        self.assertEqual(titular.name, "Paula Pereira Prado", "o resto do contato acompanha")

    def test_link_pessoal_do_pedido_vai_pela_rotina(self):
        adesao = self._enviado([_pessoa("Ana Souza Lima")])
        self.assertFalse(adesao.aviso_titular, "nada em claro no pedido (R2)")
        recebido = adesao.envio_ids.filtered(lambda e: e.momento == "recebido")
        self.assertEqual(recebido.chave, "recebido:envio")
        self.assertFalse(any("/adesao/r/" in t for f, t in self.enviados), "não na requisição")
        self.env["gz.clinica.adesao"]._cron_envios()
        mensagens = [t for f, t in self.enviados if "/adesao/r/" in t]
        self.assertEqual(len(mensagens), 1)
        token = re.search(r"/adesao/r/%s/([\w-]+)" % adesao.id, mensagens[0]).group(1)
        self.assertTrue(adesao._gz_acompanhar_ok(token))
        self.assertTrue(adesao._gz_acompanhar_ok(token), "vale mais de uma vez")
        self.assertFalse(adesao._gz_acompanhar_ok("outro"))
        self.assertEqual(recebido.estado, "enviado")
        # A alteração é um fato novo: outra mensagem, pela fila, e o link de antes continua.
        ana = self._linha(adesao, "Ana Souza Lima")
        adesao._gz_salvar_edicao([_pessoa("Ana Souza Lima", id_linha=ana.id),
                                  _pessoa("Bia Souza Lima")], aceite=True)
        self.assertEqual(adesao.envio_ids.filtered(lambda e: e.momento == "recebido")
                         .sorted("id").mapped("chave"), ["recebido:envio", "recebido:alt:1"])
        self.env["gz.clinica.adesao"]._cron_envios()
        self.assertEqual(len([t for f, t in self.enviados if "/adesao/r/" in t]), 2)
        self.assertTrue(adesao._gz_acompanhar_ok(token), "o link da 1ª mensagem continua valendo")

    def test_parado_pela_fila_com_os_dias_da_unidade(self):
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self.assertEqual(adesao.estado, "aguardando_assinatura")
        empresa = adesao._gz_empresa()
        empresa.gz_adesao_parado_dias = 5
        resp = new_test_user(self.env, login="ad2e_parado", groups="base.group_user",
                             company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        resp.partner_id.phone = "+55 48 98888-3333"
        empresa.gz_adesao_responsavel_ids = [(6, 0, resp.ids)]
        adesao.sudo().enviada_em = fields.Datetime.now() - timedelta(days=4)
        self.env["gz.clinica.adesao"]._cron_parados()
        self.assertFalse(adesao.parado_avisado_em, "a unidade espera 5 dias")
        adesao.sudo().enviada_em = fields.Datetime.now() - timedelta(days=6)
        antes = len(self.enviados)
        self.env["gz.clinica.adesao"]._cron_parados()
        self.assertTrue(adesao.parado_avisado_em)
        self.assertEqual(len(self.enviados), antes, "o WhatsApp à equipe sai pela fila")
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "resp_parado")
        self.assertEqual((envio.user_id, envio.destinatario), (resp, "responsavel"))
        self.assertTrue(adesao.activity_ids.filtered(lambda a: a.user_id == resp))
        self.assertEqual(adesao.estado, "aguardando_assinatura", "nada é cancelado sozinho")


#: o fuso da unidade nos testes do prazo (o do calendário e o do usuário são outros, de propósito)
FUSO_UNIDADE = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac4")
class TestPrazoDaConferencia(GzClinicaTestCase, _Pedido):
    """Auditoria 16/10, achado 11 (onda a4, AC4): `{prazo}` ("a equipe da unidade confere …"),
    a tela final e a situação do pedido diziam o INÍCIO do próximo expediente
    (`_gz_quando_confere`), não o prazo do pedido (`prazo_em`, `gz_adesao_prazo_horas`): com 24 h
    de prazo a mensagem dizia "confere hoje"; às 16h30, com 2 h de prazo, também "hoje"; no
    sábado, "segunda-feira, 12/10, a partir das 8h" — antes do prazo real. Agora a frase é o fim
    do prazo, na hora local da unidade: "hoje até 17h", "amanhã até 12h", "até 20/10 às 12h"."""

    def setUp(self):
        super().setUp()
        self._preparar()
        self.empresa = self.env.company
        self.empresa.partner_id.tz = FUSO_UNIDADE

    def _expediente(self, tz=FUSO_UNIDADE):
        """Expediente de 8h a 17h, de segunda a sexta, contando só o horário comercial."""
        calendario = self.env["resource.calendar"].create({
            "name": "Expediente a4", "tz": tz,
            "attendance_ids": [(0, 0, {"name": "Dia", "dayofweek": str(d), "hour_from": 8,
                                       "hour_to": 17, "day_period": "morning"}) for d in range(5)]})
        self.empresa.write({"resource_calendar_id": calendario.id,
                            "gz_adesao_horario_comercial": True, "gz_adesao_prazo_horas": 2})
        return calendario

    def _na_conferencia(self, adesao, inicio, prazo=None):
        """O pedido entrou na conferência em `inicio` (UTC): o prazo é o de `_gz_prazo`."""
        adesao.sudo().write({"estado": "pendente", "enviada_em": inicio, "atrasada": False,
                             "prazo_em": prazo or adesao._gz_prazo(inicio)})
        return adesao

    @staticmethod
    def _hora(prazo):
        """A hora local da unidade como a frase a escreve (o minuto arredondado para cima)."""
        if prazo.second or prazo.microsecond:
            prazo = prazo.replace(second=0, microsecond=0) + timedelta(minutes=1)
        local = pytz.utc.localize(prazo).astimezone(pytz.timezone(FUSO_UNIDADE))
        return ("%dh%02d" % (local.hour, local.minute)).replace("h00", "h")

    def test_prazo_de_24_horas_nao_diz_hoje(self):
        """O vermelho do achado 11, pelo caminho real: assinou, "em aprovação" pela fila."""
        self.empresa.write({"gz_adesao_prazo_horas": 24, "gz_adesao_horario_comercial": False})
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self._assinar(adesao.contrato_id)
        self.assertEqual(adesao.estado, "pendente")
        self.assertEqual(adesao.prazo_em, adesao.enviada_em + timedelta(hours=24))
        self.enviados.clear()
        self.env["gz.clinica.adesao"]._cron_envios()
        [texto] = [t for _f, t in self.enviados if "enviado para aprovação" in t]
        self.assertNotIn("hoje", texto, "24 h de prazo não é \"hoje\"")
        self.assertIn("confere amanhã até %s e avisa" % self._hora(adesao.prazo_em), texto)
        # A tela e a situação do pedido dizem o mesmo prazo.
        quando = adesao._gz_quando_confere()
        self.assertIn("(%s)" % quando, adesao._gz_tela_final()["texto"])
        self.assertIn("A equipe confere %s e avisa" % quando,
                      adesao._gz_situacao_publica()["texto"])

    def test_prazo_pelo_calendario_da_unidade(self):
        """2 h de prazo no expediente de 8h–17h: a frase diz o FIM do prazo, e fora do expediente
        nunca promete antes dele."""
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self._expediente()
        casos = [
            (datetime(2026, 10, 12, 14, 0), "hoje até 13h"),        # segunda 11h em Brasília
            (datetime(2026, 10, 12, 19, 30), "amanhã até 9h30"),    # segunda 16h30 (antes: "hoje")
            (datetime(2026, 10, 12, 1, 0), "amanhã até 10h"),       # domingo 22h
            (datetime(2026, 10, 10, 13, 0), "até 12/10 às 10h"),    # sábado 10h
        ]
        for inicio, frase in casos:
            with self.subTest(inicio=inicio):
                self._na_conferencia(adesao, inicio)
                self.assertEqual(adesao._gz_quando_confere(inicio), frase)

    def test_frase_na_hora_da_unidade(self):
        """A19: a hora é a da UNIDADE — nem a do calendário (UTC, criado pela rotina), nem a do
        usuário, nem a do servidor; o minuto do prazo arredonda para cima."""
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self._expediente(tz="UTC")
        self.env.user.tz = "Asia/Tokyo"
        self._na_conferencia(adesao, datetime(2026, 10, 12, 0, 30),
                             prazo=datetime(2026, 10, 12, 13, 0))          # segunda 10h local
        domingo_noite = datetime(2026, 10, 12, 1, 0)                         # domingo 22h local
        self.assertEqual(adesao._gz_quando_confere(domingo_noite), "amanhã até 10h")
        segunda_cedo = datetime(2026, 10, 12, 10, 0)                         # segunda 7h local
        self.assertEqual(adesao._gz_quando_confere(segunda_cedo), "hoje até 10h")
        adesao.sudo().prazo_em = datetime(2026, 10, 12, 16, 29, 30)          # 13h29min30s local
        self.assertEqual(adesao._gz_quando_confere(segunda_cedo), "hoje até 13h30")

    def test_prazo_passado_ou_atrasada(self):
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        agora = datetime(2026, 10, 12, 18, 0)
        self._na_conferencia(adesao, agora - timedelta(hours=3),
                             prazo=agora - timedelta(minutes=5))
        self.assertEqual(adesao._gz_quando_confere(agora), "o quanto antes",
                         "prazo passado (a rotina ainda não marcou): nada de \"hoje\"")
        adesao.sudo().write({"prazo_em": agora + timedelta(hours=1), "atrasada": True})
        self.assertEqual(adesao._gz_quando_confere(agora), "o quanto antes")

    def test_antes_da_assinatura_diz_o_tamanho_do_prazo(self):
        """O prazo só corre na conferência: com o termo a assinar, nenhum horário (a assinatura
        pode vir amanhã) — o tamanho do prazo da unidade."""
        adesao = self._enviado([_pessoa("Bia Souza Lima")])
        self.assertEqual((adesao.estado, adesao.prazo_em), ("aguardando_assinatura", False))
        self._expediente()
        self.assertEqual(adesao._gz_quando_confere(), "em até 2 horas de expediente")
        self.assertIn("Depois da assinatura, a equipe confere em até 2 horas de expediente.",
                      adesao._gz_situacao_publica()["texto"])
        self.empresa.write({"gz_adesao_horario_comercial": False, "gz_adesao_prazo_horas": 1.5})
        self.assertEqual(adesao._gz_quando_confere(), "em até 1h30")
        # Na conferência sem prazo gravado (pedido antigo): o prazo desde a entrada nela.
        inicio = fields.Datetime.now() - timedelta(minutes=10)
        adesao.sudo().write({"estado": "pendente", "enviada_em": inicio, "prazo_em": False})
        self.assertNotIn("em até", adesao._gz_quando_confere())
        self.assertIn(self._hora(inicio + timedelta(hours=1.5)), adesao._gz_quando_confere())
