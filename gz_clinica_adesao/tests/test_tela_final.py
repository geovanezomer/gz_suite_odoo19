# -*- coding: utf-8 -*-
"""Telas do fim: caso misto com botão de assinar, "enviado para aprovação", tela pós-assinatura
com o texto da unidade, recepção da própria unidade, robô não consome a retomada e páginas com
token sem `Referer` (decisao_admin §3: A6, A8, R9; notas_a1: Referrer-Policy). Dona: AD2W (a2).

Cada teste falha contra o código da onda a1 (`adesao_w1`): o `_gz_tela_final()` era um andaime
(`{}`), o `enviar` não devolvia a tela, a página do gz_sign mostrava um aviso fixo no XML, a
página de documentos e o "pedido em andamento" usavam o WhatsApp de suporte de QUALQUER unidade,
a pré-visualização do link consumia a retomada de uso único e as páginas com token não mandavam
`Referrer-Policy`. O WhatsApp é SEMPRE simulado.
"""
import base64
import io
import json
import os
import re
import time
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, tagged

from .test_adesao import CPF_TITULAR, ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste

ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")
NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}
#: a pré-visualização do link no WhatsApp pela Meta (`preview_url`, R9)
ROBO = {"User-Agent": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"}
PDF = base64.b64encode(b"%PDF-1.4 termo de teste")
# Uma foto de verdade (2010c, FJ2): o servidor abre a imagem e a regrava sem metadados — o cabeçalho
# JPEG sem imagem que valia aqui antes agora é recusado.
def _foto_de_verdade():
    from PIL import Image
    saida = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 120, 80)).save(saida, format="JPEG")
    return base64.b64encode(saida.getvalue())


FOTO = _foto_de_verdade()


def _pessoa(nome):
    # FN1 (2110b): o site exige o CPF do dependente
    return {"nome": nome, "data_nascimento": "2016-03-03", "parentesco": "filho", "sexo": "F",
            "cpf": cpf_de_teste(nome), "telefone": False, "email": False, "foto": False,
            # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
            "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}


class _Tela(_Base):
    """A unidade do convênio com a recepção configurada; outra unidade com o WhatsApp de
    suporte (o número que NUNCA pode aparecer nas telas de pedido da primeira)."""

    def _preparar(self):
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        Empresa = self.env["res.company"].sudo()
        Empresa.search([]).write({"gz_adesao_whatsapp_suporte": False})
        self.outra = Empresa.create({"name": "Outra Unidade da Tela",
                                     "gz_adesao_whatsapp_suporte": "48 99952-9503"})
        # FM2 (2110a): estes testes têm a selfie entre os documentos — a chave "Pedir selfie" da
        # unidade (padrão desligada) fica ligada aqui.
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul Tela Final",
                            "gz_adesao_whatsapp_recepcao": "(48) 98877-6655",
                            "gz_adesao_recepcao_horario": "seg. a sex., 8h às 18h",
                            "gz_adesao_pedir_selfie": True})
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _pedido(self, tipo="inclusao", estado="pendente", **vals):
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.coop.id, "cpf": "52998224725", "tipo": tipo,
                 "estado": estado, "celular": "48999887766", "company_id": self.unidade.id}
        dados.update(vals)
        return self.env["gz.clinica.adesao"].sudo().create(dados)

    def _termo(self, adesao, assinado=False, empresa=None, efeito="inclusao"):
        """Um termo do pedido com o pedido de assinatura: `enviado` (a assinar) ou `assinado`."""
        n = self.env["gz.contrato.tipo"].sudo().search_count([]) + 1
        tipo = self.env["gz.contrato.tipo"].sudo().create(
            {"name": "Tipo Tela %s" % n, "codigo": "TTF%s" % n, "efeito": efeito})
        modelo = self.env["gz.contrato.modelo"].sudo().create(
            {"name": "Modelo Tela %s" % n, "tipo_id": tipo.id})
        versao = self.env["gz.contrato.modelo.versao"].sudo().create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo</p>"})
        versao.action_publicar()
        tipo.modelo_id = modelo
        empresa = empresa or adesao.company_id
        contrato = self.env["gz.contrato"].sudo().create({
            "tipo_id": tipo.id, "company_id": empresa.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Marina Souza Lima",
                                  "email": "marina.tela@example.com"})]})
        pedido = self.env["gz.sign.request"].sudo().create({
            "documento": PDF, "documento_nome": "termo.pdf", "assunto": "Termo (tela final)",
            "company_id": empresa.id, "validade": fields.Date.today() + timedelta(days=10),
            "signatario_ids": [(0, 0, {"nome": "Marina Souza Lima", "partner_id": self.titular.id,
                                        "email": "marina.tela@example.com"})]})
        pedido.write({"state": "enviado"})
        self.token = pedido.signatario_ids[0]._gz_gerar_token()
        if assinado:
            pedido.signatario_ids.write({"state": "assinado"})
            pedido.write({"state": "assinado", "documento_assinado": PDF,
                          "documento_assinado_nome": "termo-assinado.pdf"})
        contrato.with_context(gz_contrato_interno=True).write(
            {"request_id": pedido.id, "estado": "assinado" if assinado else "em_assinatura"})
        adesao.write({"contrato_id": contrato.id, "termo_ids": [(4, contrato.id)]})
        return contrato


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2w")
class TestTelaFinal(TransactionCase, _Tela):
    """O que o servidor entrega à tela (`_gz_tela_final`)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar()

    def test_tela_final_caso_misto_oferece_assinar(self):
        """`pendente` (algo a conferir) E termo esperando a assinatura: o JS antigo decidia pelo
        `estado` e deixava a pessoa sem o botão (gz_adesao.js:747)."""
        adesao = self._pedido(estado="pendente")
        contrato = self._termo(adesao)
        tela = adesao._gz_tela_final()
        self.assertEqual(tela["variante"], "assinar")
        self.assertTrue(tela["assinar"], "há termo enviado a assinar: o botão aparece")
        self.assertEqual(tela["titulo"], "Falta só assinar")
        self.assertIn(adesao.name, tela["texto"])
        self.assertEqual(tela["numero"], adesao.name)
        self.assertEqual(tela["tipo_pedido"], "pedido de inclusão")
        self.assertEqual(tela["celular_final"], "7766", "quatro dígitos")
        validade = contrato.request_id.validade.strftime("%d/%m/%Y")
        self.assertEqual(tela["validade"], validade)
        self.assertIn("••••-7766", tela["frases"]["assinar_depois"])
        self.assertIn(validade, tela["frases"]["assinar_depois"])
        estados = [p["estado"] for p in tela["passos"]]
        self.assertEqual(estados, ["feito", "agora", "depois", "depois", "depois"])
        self.assertEqual(tela["passos"][1]["rotulo"], "Termo de inclusão assinado")
        self.assertFalse(tela["indicacao"], "a tela de assinar tem uma ação só")
        # Sem nada pendente além do termo (aguardando a assinatura): a mesma variante.
        adesao.estado = "aguardando_assinatura"
        self.assertEqual(adesao._gz_tela_final()["variante"], "assinar")

    def test_sem_nada_a_assinar_diz_enviado_para_aprovacao(self):
        adesao = self._pedido(tipo="cadastro", t_nome="Carlos Pereira Dias",
                              foto_conta=FOTO, foto_documento=FOTO)
        self._termo(adesao, assinado=True)
        tela = adesao._gz_tela_final()
        self.assertEqual(tela["variante"], "aprovacao")
        self.assertFalse(tela["assinar"])
        self.assertEqual(tela["titulo"], "Pré-cadastro enviado para aprovação")
        self.assertIn("Obrigado, Carlos!", tela["texto"])
        self.assertIn("Convsul Tela Final", tela["texto"], "a unidade do PEDIDO")
        # FM2 (prévia funcional): falta um documento — a conferência não começa sem ele, e a tela
        # não promete horário.
        self.assertEqual(tela["prazo"], "assim que recebermos a foto que falta")
        self.assertIn(tela["prazo"], tela["texto"])
        self.assertNotIn(adesao._gz_quando_confere(), tela["texto"])
        self.assertEqual(tela["faltam"], ["a selfie"])
        # O botão leva um bilhete; o link de documentos nasce no clique (INTA2, A.2 — o clique
        # que abre a página de verdade está em TestTelaFinalIntegracao).
        self.assertRegex(tela["link_documentos"],
                         r"^/adesao/documentos/agora/%s/\d{10}\.[0-9a-f]{64}$" % adesao.id)
        self.assertFalse(adesao.sudo().docs_tokens, "montar a tela não ocupa vaga de documentos")
        self.assertIn("a selfie", tela["frases"]["faltam"])
        rotulos = [p["rotulo"] for p in tela["passos"]]
        self.assertEqual(rotulos[:2], ["Dados recebidos", "Termo de adesão assinado"])
        self.assertEqual(rotulos[2], "A conferência começa %s" % tela["prazo"])
        self.assertIn("••••-7766", rotulos[3])
        self.assertEqual(rotulos[4], "Aprovado: é só agendar pela recepção")
        self.assertEqual([p["estado"] for p in tela["passos"]],
                         ["feito", "feito", "agora", "depois", "depois"])
        self.assertEqual(tela["recepcao"], {
            "nome": "Convsul Tela Final", "numero": "(48) 98877-6655",
            "wa_link": "https://wa.me/5548988776655", "horario": "seg. a sex., 8h às 18h"})
        self.assertNotIn("999529503", json.dumps(tela), "nunca o número de outra unidade (A8)")
        # Inclusão: o título com o tipo do pedido e os nomes no primeiro passo.
        inclusao = self._pedido()
        self.env["gz.clinica.adesao.dependente"].sudo().create(
            [dict(_pessoa("Ana Souza Lima"), adesao_id=inclusao.id, situacao="aguardando"),
             dict(_pessoa("Bia Souza Lima"), adesao_id=inclusao.id, situacao="conferencia")])
        tela = inclusao._gz_tela_final()
        self.assertEqual(tela["titulo"], "Pedido de inclusão enviado para aprovação")
        self.assertEqual(tela["passos"][0]["rotulo"], "Dados de Ana e Bia recebidos")
        self.assertIn("Bia", tela["passos"][-3]["detalhe"], "quem a equipe vai conferir")
        self.assertFalse(tela["faltam"])
        self.assertFalse(tela["link_documentos"])

    def test_texto_da_tela_e_o_da_unidade_e_nunca_gera_link(self):
        """Título e texto configuráveis por unidade (decisão 8); variável de link na tela é
        recusada ao salvar e, se chegar ao banco, não gera token ao mostrar a tela."""
        adesao = self._pedido()
        self._termo(adesao, assinado=True)
        self.unidade._gz_adesao_mensagens_garantir()
        mensagem = self.env["gz.clinica.adesao.mensagem"].sudo().search(
            [("company_id", "=", self.unidade.id), ("momento", "=", "em_aprovacao")])
        mensagem.write({"tela_titulo": "Tudo certo, {nome}!",
                        "tela_texto": "A equipe da {unidade} confere {prazo}."})
        self.env.cr.execute("UPDATE gz_clinica_adesao_mensagem SET tela_texto = %s WHERE id = %s",
                            ("Acompanhe: {link_pedido} {link_documentos} {link}", mensagem.id))
        mensagem.invalidate_recordset()
        tela = adesao._gz_tela_final()
        self.assertEqual(tela["titulo"], "Tudo certo, Marina!")
        self.assertNotIn("/adesao/", tela["texto"])
        self.assertFalse(adesao.sudo().acompanhar_hash, "mostrar a tela não gera link pessoal")
        self.assertFalse(adesao.sudo().retomada_hash)
        # A outra unidade continua com o padrão.
        self.assertEqual(self.outra._gz_adesao_mensagem("em_aprovacao")["tela_titulo"],
                         "{Tipo_pedido} enviado para aprovação")

    def test_pedido_encerrado_nao_oferece_nada(self):
        adesao = self._pedido(estado="concluida")
        self._termo(adesao, assinado=True)
        tela = adesao._gz_tela_final()
        self.assertEqual(tela["variante"], "encerrado")
        self.assertFalse(tela["assinar"] or tela["link_documentos"] or tela["passos"])
        self.assertEqual(tela["titulo"], adesao._gz_situacao_publica()["titulo"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2w")
class TestTelaFinalPaginas(HttpCase, _Tela):
    """Rotas: o `enviar` devolve a tela, a página do gz_sign, documentos, em curso, robô e
    cabeçalhos."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar()

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers=dict(NAVEGADOR, **{"Content-Type": "application/json"}))
        return r.json()["result"]

    def _codigo(self):
        # O texto padrão põe o código em negrito (*123456*): procura os 6 dígitos soltos.
        return re.search(r"(?<!\d)(\d{6})(?!\d)", self.enviados[-1][1]).group(1)

    @staticmethod
    def _enviar_termo_simulado(contrato):
        """O envio do termo sem PDF nem provedor: o pedido de assinatura fica `enviado`."""
        contrato = contrato.sudo()
        titular = contrato.parte_ids[:1].partner_id
        pedido = contrato.env["gz.sign.request"].sudo().create({
            "documento": PDF, "documento_nome": "termo.pdf", "assunto": "Termo (tela final)",
            "company_id": contrato.company_id.id,
            "signatario_ids": [(0, 0, {"nome": titular.name or "Titular",
                                        "partner_id": titular.id,
                                        "email": "titular.tela@example.com"})]})
        pedido.write({"state": "enviado"})
        contrato.with_context(gz_contrato_interno=True).write(
            {"request_id": pedido.id, "estado": "em_assinatura", "envio_pendente": False})

    def test_enviar_devolve_tela(self):
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["encontrado"], r)
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["ok"])
        with patch(ENVIAR_TERMO, autospec=True, side_effect=self._enviar_termo_simulado):
            r = self._rpc("/adesao/api/enviar", dependentes=[_pessoa("Ana Souza Lima")],
                          aceite=True)
        self.assertTrue(r["ok"], r)
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "52998224725")], order="id desc", limit=1)
        tela = r["tela"]
        self.assertEqual(tela["numero"], adesao.name)
        self.assertEqual(tela["variante"], "assinar")
        self.assertTrue(tela["assinar"])
        self.assertEqual(tela["titulo"], "Falta só assinar")
        self.assertEqual(tela["recepcao"]["numero"], "(48) 98877-6655")
        self.assertEqual(tela["passos"][0]["rotulo"], "Dados de Ana recebidos")
        self.assertNotIn("/adesao/r/", json.dumps(r), "a tela não leva o link pessoal")
        # O botão "Assinar o termo agora" da MESMA sessão abre a assinatura.
        assinar = self.url_open("/adesao/assinar", headers=NAVEGADOR, allow_redirects=False)
        self.assertIn("/gz/sign/", assinar.headers.get("Location", ""))

    def test_pagina_pos_assinatura_texto_da_unidade(self):
        """Depois de assinar, a página do gz_sign mostra a MESMA tela do snippet, com o texto da
        unidade do PEDIDO — o aviso fixo do XML (templates.xml:99) e o 2º título saem."""
        adesao = self._pedido()
        self.unidade._gz_adesao_mensagens_garantir()
        self.env["gz.clinica.adesao.mensagem"].sudo().search(
            [("company_id", "=", self.unidade.id), ("momento", "=", "em_aprovacao")]).write(
            {"tela_titulo": "Tudo certo, {nome}!"})
        self._termo(adesao, assinado=True, empresa=self.outra)   # termo noutra empresa (A3)
        pagina = self.url_open("/gz/sign/%s" % self.token, headers=NAVEGADOR)
        self.assertEqual(pagina.status_code, 200)
        texto = pagina.text
        self.assertIn("Tudo certo, Marina!", texto)
        self.assertIn(adesao.name, texto)
        self.assertIn("Convsul Tela Final", texto)
        self.assertIn("wa.me/5548988776655", texto, "Falar com a recepção da unidade do pedido")
        self.assertIn("Baixar o documento assinado", texto, "o botão do gz_sign continua")
        self.assertNotIn("aguardar a confirmação do cadastro", texto)
        self.assertNotIn("Assinatura registrada", texto, "um título só")
        self.assertNotIn("999529503", texto)

    def test_recusa_registrada_com_texto_do_convenio(self):
        adesao = self._pedido(estado="aguardando_assinatura", tipo="cadastro",
                              t_nome="Carlos Pereira Dias")
        self._termo(adesao)
        pagina = self.url_open("/gz/sign/%s/recusar" % self.token, data={"motivo": "Desisti"},
                               headers=NAVEGADOR)
        texto = pagina.text
        self.assertIn("Recusa registrada", texto)
        self.assertIn("pré-cadastro nº %s não segue sem a assinatura" % adesao.name, texto)
        self.assertIn("(48) 98877-6655", texto)
        self.assertNotIn("Se houver correção, você receberá um novo link", texto,
                         "o texto neutro do gz_sign sai nos termos do convênio")

    def test_documentos_pagina_recepcao_da_propria_unidade(self):
        """A8: a página de documentos mostrava o WhatsApp de suporte de QUALQUER unidade."""
        adesao = self._pedido(tipo="cadastro", t_nome="Carlos Pereira Dias")
        link = adesao._gz_link_documentos(["foto_selfie"])
        pagina = self.url_open(link[link.index("/adesao/documentos/"):], headers=NAVEGADOR)
        self.assertIn("Envie os documentos", pagina.text)
        self.assertIn("wa.me/5548988776655", pagina.text)
        self.assertIn("Convsul Tela Final", pagina.text)
        self.assertNotIn("999529503", pagina.text, "nunca o número de outra unidade")

    def test_em_curso_recepcao_da_propria_unidade(self):
        self.unidade.gz_adesao_whatsapp_recepcao = False      # cai no telefone DESTA unidade
        self._pedido(estado="aguardando_assinatura")
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["em_curso"], r)
        self.assertEqual(r["contato"], "https://wa.me/554834340000")

    def test_robo_nao_consome_retomada(self):
        """R9: a pré-visualização do link (Meta `preview_url`, antivírus) gastava o link de uso
        único da retomada antes da pessoa tocar nele."""
        adesao = self._pedido(tipo="cadastro", estado="identificada")
        link = adesao._gz_link_retomada()
        caminho = link[link.index("/adesao/r/"):]
        robo = self.url_open(caminho, headers=ROBO, allow_redirects=False)
        self.assertTrue(robo.headers.get("Location", "").endswith("/adesao"))
        adesao.invalidate_recordset()
        self.assertTrue(adesao.sudo().retomada_hash, "o robô não consumiu a retomada")
        self.assertFalse(self._rpc("/adesao/api/opcoes", pagina="/adesao").get("sessao"))
        self.url_open("/web/session/logout", headers=NAVEGADOR)
        pessoa = self.url_open(caminho, headers=NAVEGADOR, allow_redirects=False)
        self.assertNotIn("convite=invalido", pessoa.headers.get("Location", ""))
        adesao.invalidate_recordset()
        self.assertFalse(adesao.sudo().retomada_hash, "a pessoa usou o link")
        self.assertTrue(self._rpc("/adesao/api/opcoes", pagina="/adesao")["sessao"]["cadastro"])

    def test_paginas_com_token_sem_referer(self):
        """O token do endereço não sai como `Referer` (fonte, imagem, link clicado) — o mesmo das
        páginas do gz_sign e da página de termos."""
        def sem_referer(resposta, rotulo):
            self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer", rotulo)

        adesao = self._pedido()
        acompanhar = adesao._gz_link_acompanhar()
        sem_referer(self.url_open(acompanhar[acompanhar.index("/adesao/r/"):], headers=NAVEGADOR,
                                  allow_redirects=False), "link pessoal")
        sem_referer(self.url_open("/adesao/r/%s/errado" % adesao.id, headers=NAVEGADOR,
                                  allow_redirects=False), "link pessoal inválido")
        sem_referer(self.url_open("/adesao/r/%s/qualquer" % adesao.id, headers=ROBO,
                                  allow_redirects=False), "robô")
        _convite, convite = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        sem_referer(self.url_open("/adesao/k/" + convite.rsplit("/", 1)[-1], headers=NAVEGADOR,
                                  allow_redirects=False), "convite")
        sem_referer(self.url_open("/adesao/k/naoexiste", headers=NAVEGADOR,
                                  allow_redirects=False), "convite inválido")
        cadastro = self._pedido(tipo="cadastro", t_nome="Carlos Pereira Dias")
        docs = cadastro._gz_link_documentos(["foto_selfie"])
        caminho = docs[docs.index("/adesao/documentos/"):]
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        sem_referer(pagina, "documentos")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)
        sem_referer(self.url_open(caminho, data={"csrf_token": csrf}, headers=NAVEGADOR),
                    "documentos (envio)")
        sem_referer(self.url_open("/adesao/documentos/%s/errado" % cadastro.id,
                                  headers=NAVEGADOR), "documentos (link vencido)")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2w")
class TestTelaFinalScript(TransactionCase):
    """O script só desenha o que o servidor manda (A6) e abre a assinatura com aviso (WCAG
    2.2.1): conferência estática de `gz_adesao.js`."""

    def test_script_desenha_a_tela_do_servidor(self):
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "static", "src", "js", "gz_adesao.js")
        with open(caminho, encoding="utf-8") as arquivo:
            js = arquivo.read()
        self.assertIn("function desenharTelaFinal(", js)
        self.assertGreaterEqual(js.count("desenharTelaFinal("), 3, "telaFim e telaSalvo usam")
        self.assertNotIn("1800", js, "a abertura automática não é mais de 1,8 s")
        self.assertIn("ABRIR_ASSINATURA_S = 5", js)
        self.assertIn("Assinar depois", js)
        self.assertIn('"aria-live": "polite"', js)
        self.assertNotIn('"role": "alert", "aria-live"', js, "alert e polite no mesmo nó")
        for frase in ("Também enviamos o termo para o seu WhatsApp",
                      "Recebemos o seu cadastro", "nossa equipe confere e confirma",
                      "Enviamos o termo de inclusão para o seu WhatsApp"):
            self.assertNotIn(frase, js, "frase de processo vem do servidor: %s" % frase)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta2")
class TestTelaFinalIntegracao(HttpCase, _Tela):
    """Integração da onda a2 (INTA2, 16/10/2026; pedidos_inta2 A.2 e A.3).

    A.2 — `_gz_tela_final` gerava um link de documentos NOVO a cada montagem (cada recarga da
    página do gz_sign, cada salvar): cada um ocupava uma das 10 vagas de `docs_tokens`, e a 11ª
    tirava da lista o link que tinha ido pelo WhatsApp. Agora a tela leva um bilhete, e o link
    nasce no clique. A.3 — a prévia do link do convite (Meta, antivírus) criava o pedido
    "identificada", marcava `aberto_em` e trocava o acesso."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar()

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers=dict(NAVEGADOR, **{"Content-Type": "application/json"}))
        return r.json()["result"]

    def _cadastro_sem_selfie(self):
        """Pré-cadastro com o termo assinado e só a selfie faltando: a tela oferece o botão."""
        adesao = self._pedido(tipo="cadastro", t_nome="Carlos Pereira Dias",
                              foto_conta=FOTO, foto_documento=FOTO)
        self._termo(adesao, assinado=True)
        return adesao

    def _link_da_fila(self, adesao):
        """O link de documentos que vai pelo WhatsApp: o pedido de documento, pela fila."""
        adesao._gz_avisar("documento_pedido", chave="documento_pedido:inta2",
                          contexto={"pedidos": ["foto_selfie"], "observacao": ""})
        self.env["gz.clinica.adesao"]._cron_envios()
        [texto] = [t for _f, t in self.enviados if "/adesao/documentos/" in t]
        return re.search(r"/adesao/documentos/%s/[\w-]+" % adesao.id, texto).group(0)

    def test_montar_a_tela_nao_gasta_o_link_do_whatsapp(self):
        adesao = self._cadastro_sem_selfie()
        caminho = self._link_da_fila(adesao)
        token = caminho.rsplit("/", 1)[1]
        for _vez in range(15):
            tela = adesao._gz_tela_final()
        adesao.invalidate_recordset()
        self.assertTrue(adesao._gz_docs_token_ok(token),
                        "15 montagens da tela não derrubam o link que foi pelo WhatsApp")
        self.assertEqual(len(adesao.sudo().docs_tokens), 1, "montar a tela não ocupa vaga")
        self.assertIn("Envie os documentos", self.url_open(caminho, headers=NAVEGADOR).text)
        # A página do gz_sign recarregada também não gasta vaga.
        for _vez in range(12):
            self.url_open("/gz/sign/%s" % self.token, headers=NAVEGADOR)
        adesao.invalidate_recordset()
        self.assertEqual(len(adesao.sudo().docs_tokens), 1, "recarregar a página do gz_sign")
        # O clique no botão abre a página de documentos pelo próprio bilhete (achado 9 da
        # auditoria de 16/10/2026, AC2): nem o clique ocupa vaga.
        self.assertRegex(tela["link_documentos"],
                         r"^/adesao/documentos/agora/%s/\d{10}\.[0-9a-f]{64}$" % adesao.id)
        clique = self.url_open(tela["link_documentos"], headers=NAVEGADOR, allow_redirects=False)
        self.assertEqual(clique.status_code, 200)
        self.assertEqual(clique.headers.get("Referrer-Policy"), "no-referrer")
        self.assertIn("Envie os documentos", clique.text)
        adesao.invalidate_recordset()
        self.assertEqual(len(adesao.sudo().docs_tokens), 1, "o clique não ocupa vaga")
        self.assertTrue(adesao._gz_docs_token_ok(token), "o do WhatsApp continua valendo")

    def test_bilhete_robo_vencido_ou_de_outro_pedido_nao_gera_link(self):
        adesao = self._cadastro_sem_selfie()
        outro = self._cadastro_sem_selfie()
        bilhete = adesao._gz_tela_final()["link_documentos"]
        robo = self.url_open(bilhete, headers=ROBO, allow_redirects=False)
        self.assertTrue(robo.headers.get("Location", "").endswith("/adesao"), "robô: à página")
        vencido = str(int(time.time()) - 60)
        recusados = [
            bilhete[:-1] + ("0" if bilhete[-1] != "0" else "1"),            # adulterado
            bilhete.replace("/%s/" % adesao.id, "/%s/" % outro.id),          # de outro pedido
            "/adesao/documentos/agora/%s/%s.%s" % (adesao.id, vencido,
                                                    adesao._gz_hash("docs-agora:" + vencido)),
            "/adesao/documentos/agora/%s/qualquer" % adesao.id,
        ]
        for endereco in recusados:
            resposta = self.url_open(endereco, headers=NAVEGADOR, allow_redirects=False)
            self.assertEqual(resposta.status_code, 200, endereco)
            self.assertIn("Este link venceu", resposta.text, endereco)
        (adesao | outro).invalidate_recordset()
        self.assertFalse(adesao.sudo().docs_tokens or outro.sudo().docs_tokens,
                         "nenhum link de documentos nasceu")
        # Tudo já chegou: o clique diz que recebeu, sem link novo.
        adesao.sudo().foto_selfie = FOTO
        resposta = self.url_open(bilhete, headers=NAVEGADOR, allow_redirects=False)
        self.assertIn("Recebemos os seus documentos", resposta.text)
        adesao.invalidate_recordset()
        self.assertFalse(adesao.sudo().docs_tokens)

    def test_robo_nao_abre_o_convite(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        convite, link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        caminho = "/adesao/k/" + link.rsplit("/", 1)[-1]
        antes = Adesao.search_count([])
        for pedido_http in (lambda: self.url_open(caminho, headers=ROBO, allow_redirects=False),
                            lambda: self.url_open(caminho, headers=NAVEGADOR, method="HEAD",
                                                  allow_redirects=False)):
            robo = pedido_http()
            self.assertTrue(robo.headers.get("Location", "").endswith("/adesao"))
            self.assertEqual(robo.headers.get("Referrer-Policy"), "no-referrer")
        convite.invalidate_recordset()
        self.assertFalse(convite.aberto_em, "a prévia não conta como aberto")
        self.assertFalse(convite.adesao_id)
        self.assertEqual(Adesao.search_count([]), antes, "nenhum pedido criado pelo robô")
        self.assertFalse(self._rpc("/adesao/api/opcoes", pagina="/adesao").get("sessao"))
        # O navegador abre como antes: o pedido já identificado.
        pessoa = self.url_open(caminho, headers=NAVEGADOR, allow_redirects=False)
        self.assertNotIn("convite=invalido", pessoa.headers.get("Location", ""))
        convite.invalidate_recordset()
        self.assertTrue(convite.aberto_em)
        self.assertEqual(convite.adesao_id.estado, "identificada")
        self.assertEqual(self._rpc("/adesao/api/opcoes", pagina="/adesao")["sessao"]["titular"],
                         "Marina")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac2")
class TestRecepcaoDaUnidadeNoCodigo(HttpCase, _Tela):
    """Achado 5 da auditoria de 16/10/2026 (A8 residual): a tela do código ("Não chegou? Fale com
    a recepção") e as telas seguintes levavam o WhatsApp de suporte de QUALQUER unidade
    (`_suporte(empresa)` → `_gz_adesao_link_suporte`, que cai no número de outra unidade). Conhecido
    o convênio, vale a recepção DA UNIDADE dele (`_gz_adesao_recepcao`); sem número nela, nenhum
    botão. O suporte genérico fica só na tela da cidade. `self.outra` (A) tem o WhatsApp de suporte;
    a unidade do convênio (B) só a recepção."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar()
        self.opener.headers.update(NAVEGADOR)

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers=dict(NAVEGADOR, **{"Content-Type": "application/json"}))
        return r.json()["result"]

    def _identificar(self):
        return self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)

    def test_tela_do_codigo_nunca_leva_o_suporte_de_outra_unidade(self):
        """O ataque do auditor (`test_tela_do_codigo_com_numero_de_outra_unidade`), na suíte."""
        r = self._identificar()
        self.assertTrue(r["ok"] and r["encontrado"], r)
        self.assertNotIn("999529503", json.dumps(r), "o suporte da OUTRA unidade")
        self.assertEqual(r["contato"], "https://wa.me/5548988776655",
                         "a recepção da unidade do convênio")
        # Unidade só com o telefone: o telefone DELA (o padrão da cadeia da recepção).
        self.unidade.gz_adesao_whatsapp_recepcao = False
        self.url_open("/web/session/logout", headers=NAVEGADOR)
        r = self._identificar()
        self.assertEqual(r["contato"], "https://wa.me/554834340000")
        # Sem número nenhum na unidade: sem botão — nunca o de outra.
        self.unidade.phone = False
        self.url_open("/web/session/logout", headers=NAVEGADOR)
        r = self._identificar()
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["contato"], "sem número na unidade, sem botão")
        self.assertNotIn("999529503", json.dumps(r))

    def test_erro_depois_do_convenio_tambem_leva_a_recepcao_da_unidade(self):
        """"Muitas tentativas com este CPF… fale com a recepção": a recepção da unidade."""
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_cpf_hora", "1")
        self.assertTrue(self._identificar()["ok"])
        r = self._identificar()
        self.assertFalse(r["ok"])
        self.assertIn("Muitas tentativas", r["erro"])
        self.assertEqual(r["contato"], "https://wa.me/5548988776655")

    def test_suporte_generico_so_na_tela_da_cidade(self):
        """A primeira tela (sem convênio escolhido ainda) mantém o "Prefiro fazer com ajuda" de
        02/10 (configurado numa unidade, vale para todas); cada convênio oferecido já leva o contato
        da recepção DA UNIDADE dele, que a tela passa a mostrar ao escolher — também na página com
        o convênio fixo. FM2 (2110a): a lista é de convênios, não de cidades."""
        r = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.assertIn("5548999529503", r["suporte"], "primeira tela: o suporte de 02/10")
        convenios = {c["id"]: c for c in r["convenios"]}
        self.assertEqual(convenios[self.coop.id].get("contato"), "https://wa.me/5548988776655",
                         "o convênio escolhido leva a recepção da unidade dele")
        fixo = self._rpc("/adesao/api/opcoes", pagina="/adesao", convenio="coop-auto")["fixo"]
        self.assertEqual(fixo["id"], self.coop.id)
        self.assertEqual(fixo.get("contato"), "https://wa.me/5548988776655")
        self.unidade.write({"gz_adesao_whatsapp_recepcao": False, "phone": False})
        fixo = self._rpc("/adesao/api/opcoes", pagina="/adesao", convenio="coop-auto")["fixo"]
        self.assertIn("contato", fixo)
        self.assertFalse(fixo["contato"], "sem número na unidade, sem botão")

    def test_script_troca_o_suporte_pela_recepcao_ao_escolher_o_convenio(self):
        """O script guardava o suporte da tela da cidade e só o trocava quando o servidor mandava
        um contato: sem número na unidade, o "Prefiro fazer com ajuda" seguia com o de outra."""
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "static", "src", "js", "gz_adesao.js")
        with open(caminho, encoding="utf-8") as arquivo:
            js = arquivo.read()
        self.assertNotRegex(js, r"if \(r\.contato\) \{ suporteLink = r\.contato; \}",
                            "contato vazio mantinha o suporte genérico")
        self.assertNotRegex(js, r"if \(r\.suporte\) \{ suporteLink = r\.suporte; \}",
                            "voltar à cidade mantinha o contato da unidade anterior")
        # FM2 (2110a): o convênio e o CPF numa tela só — ao escolher o convênio, a recepção da
        # unidade dele; sem convênio, o suporte do site (e o botão some sem número).
        self.assertRegex(js, r"suporteLink = c \? \(c\.contato \|\| null\) : suporteSite",
                         "a escolha do convênio mostra a recepção da unidade dele")
        self.assertRegex(js, r"ajudaEl\.classList\.toggle\(\"d-none\", !suporteLink\)",
                         "sem número na unidade, sem o botão")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac2")
class TestDocumentosAgora(HttpCase, _Tela):
    """Achado 9 da auditoria de 16/10/2026: cada clique em "Enviar os documentos agora" gerava um
    link de 7 dias (uma das `DOCS_LINKS_MAX` vagas de `docs_tokens`) e, no 11º, derrubava o link que
    tinha ido pelo WhatsApp. Agora a página de documentos abre pelo PRÓPRIO bilhete da tela final
    (60 min, `BILHETE_DOCS_MIN`; o envio tem `BILHETE_DOCS_FOLGA_MIN` a mais): nada é gravado no
    clique."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar()

    def _cadastro_sem_selfie(self):
        adesao = self._pedido(tipo="cadastro", t_nome="Carlos Pereira Dias",
                              foto_conta=FOTO, foto_documento=FOTO)
        self._termo(adesao, assinado=True)
        return adesao

    def _link_da_fila(self, adesao):
        adesao._gz_avisar("documento_pedido", chave="documento_pedido:ac2",
                          contexto={"pedidos": ["foto_selfie"], "observacao": ""})
        self.env["gz.clinica.adesao"]._cron_envios()
        [texto] = [t for _f, t in self.enviados if "/adesao/documentos/" in t]
        return re.search(r"/adesao/documentos/%s/[\w-]+" % adesao.id, texto).group(0)

    def _bilhete(self, adesao, segundos):
        """Um bilhete deste pedido que vence daqui a `segundos` (negativo: já venceu)."""
        vence = "%d" % (int(time.time()) + segundos)
        return "/adesao/documentos/agora/%s/%s.%s" % (adesao.id, vence,
                                                     adesao._gz_hash("docs-agora:" + vence))

    def _csrf(self, pagina):
        return re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)

    def _enviar_selfie(self, endereco, csrf):
        return self.url_open(endereco, data={"csrf_token": csrf}, headers=NAVEGADOR,
                             files={"foto_selfie": ("selfie.jpg", base64.b64decode(FOTO),
                                                    "image/jpeg")})

    def test_quinze_cliques_nao_ocupam_vaga_nem_derrubam_o_link_da_fila(self):
        adesao = self._cadastro_sem_selfie()
        caminho = self._link_da_fila(adesao)
        token = caminho.rsplit("/", 1)[1]
        bilhete = adesao._gz_tela_final()["link_documentos"]
        for vez in range(15):
            clique = self.url_open(bilhete, headers=NAVEGADOR, allow_redirects=False)
            self.assertEqual(clique.status_code, 200, "clique %s: a página abre pelo bilhete" % vez)
            self.assertIn("Envie os documentos", clique.text)
            self.assertIn('name="foto_selfie"', clique.text, "pede o que falta")
            self.assertEqual(clique.headers.get("Referrer-Policy"), "no-referrer")
        adesao.invalidate_recordset()
        self.assertEqual(len(adesao.sudo().docs_tokens), 1, "o clique não ocupa vaga")
        self.assertTrue(adesao._gz_docs_token_ok(token), "o link do WhatsApp continua valendo")
        self.assertIn("Envie os documentos", self.url_open(caminho, headers=NAVEGADOR).text)
        # O envio pela página do bilhete grava a foto, com o aviso à equipe, como o link.
        pagina = self.url_open(bilhete, headers=NAVEGADOR)
        resposta = self._enviar_selfie(bilhete, self._csrf(pagina))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Recebemos os seus documentos", resposta.text)
        self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer")
        adesao.invalidate_recordset()
        self.assertTrue(adesao.foto_selfie)
        self.assertFalse(adesao.documentos_pendentes)
        self.assertIn("Documentos recebidos pelo link", adesao.alertas or "")
        self.assertFalse(adesao.sudo().docs_tokens, "chegou tudo: nenhum link sobra")
        self.assertIn("Recebemos os seus documentos",
                      self.url_open(bilhete, headers=NAVEGADOR).text, "nada mais falta")

    def test_bilhete_vale_60_minutos_e_o_envio_tem_folga(self):
        adesao = self._cadastro_sem_selfie()
        pagina = self.url_open(self._bilhete(adesao, 3600), headers=NAVEGADOR)
        self.assertIn("Envie os documentos", pagina.text)
        csrf = self._csrf(pagina)
        # Vencido para abrir...
        recem_vencido = self._bilhete(adesao, -60)
        self.assertIn("Este link venceu", self.url_open(recem_vencido, headers=NAVEGADOR).text)
        # ... e passado da folga, nem o envio de quem já estava com a página aberta.
        resposta = self._enviar_selfie(self._bilhete(adesao, -16 * 60), csrf)
        self.assertIn("Este link venceu", resposta.text)
        adesao.invalidate_recordset()
        self.assertFalse(adesao.foto_selfie)
        # Sem o token do formulário (CSRF): recusado.
        sem_csrf = self.url_open(self._bilhete(adesao, 3600), data={"x": "1"}, headers=NAVEGADOR,
                                 files={"foto_selfie": ("s.jpg", base64.b64decode(FOTO),
                                                        "image/jpeg")})
        self.assertEqual(sem_csrf.status_code, 400)
        adesao.invalidate_recordset()
        self.assertFalse(adesao.foto_selfie)
        # Quem abriu a página no fim dos 60 minutos ainda manda a foto (folga do envio).
        resposta = self._enviar_selfie(recem_vencido, csrf)
        self.assertIn("Recebemos os seus documentos", resposta.text)
        adesao.invalidate_recordset()
        self.assertTrue(adesao.foto_selfie)
        self.assertFalse(adesao.sudo().docs_tokens, "nenhum link de documentos nasceu")
