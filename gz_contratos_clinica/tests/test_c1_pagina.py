# -*- coding: utf-8 -*-
"""Onda c1 (auditoria funcional 17/10/2026) — FC4, o lado da página (`gz_contratos_clinica`).

- **Q1** `?unidade=` com dígito Unicode ("²") era 500: `str.isdigit()` aceita, `int()` recusa.
- **Q2** `?p=` enorme era 500 ("bigint out of range"): a página vai para a ÚLTIMA página.
- **Bloqueio do IP** conta só as recusas da ENTRADA pelo token: na clínica, todas as recepções
  saem pelo mesmo IP — dez cliques em pedidos que andaram (recusas de dentro da sessão) trancavam a
  entrada de todas as outras. As recusas da sessão continuam no registro e no teto da hora do link.
- **M11** 7 dias antes de um link vencer, atividade a quem gerou: "O link de <nome> vence em dd/mm
  — Prorrogar" (uma vez por validade; prorrogar fecha a atividade; revogar apaga). Rotina com teto
  e savepoint por link, como as outras.

Cada teste falha em `c1_base`. O acesso é pela ROTA (HttpCase), com TRÊS unidades. Passa sem o
autoatendimento (a aba dos parados é testada em `gz_clinica_adesao/tests/test_pagina_parados.py`).

FC6 (entrega 1710c, `TestFC6PaginaFluida`): a página FLUIDA — trava a estrutura que impede o
"vazamento" da captura do dono (link de várias unidades, coluna "Unidade" com a razão social
longa, botões para fora do cartão). Falha em `c1` (contêiner fixo de 1180 px, tabela sem
contêiner próprio, uma coluna por botão).
"""
import re
import secrets
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.controllers import termos_publico
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_pagina_multiunidade import NAVEGADOR, _Cenario

GRANDE = "9999999999999999999999999"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc4")
class TestC1Pagina(HttpCase, _Cenario):
    """Testes da tarefa FC4 (lado da página)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)
        cls.da_a = cls.t_a | cls.t_a_nasceu_b | cls.t_todas_a
        cls.gestor = new_test_user(
            cls.env, login="gestor_fc4_links", groups="base.group_user,base.group_system",
            company_id=cls.emp_a.id, company_ids=[Command.set(cls.emp_a.ids)])

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR

    # ── auxiliares ──────────────────────────────────────────────────────
    def _gerar(self, empresas, nome):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        return link, url.rsplit("/gz/termos/", 1)[1]

    def _entrar(self, token):
        return self.url_open("/gz/termos/%s" % token, allow_redirects=False)

    def _link(self, empresas, nome):
        link, token = self._gerar(empresas, nome)
        self.assertEqual(self._entrar(token).status_code, 303, "a entrada pelo link abre")
        return link

    def _painel(self, **params):
        return self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)

    def _pdf(self, contrato):
        return self.url_open("/gz/termos/painel/pdf/%s" % contrato.id, allow_redirects=False)

    @staticmethod
    def _ids(html):
        return {int(n) for n in re.findall(r'/gz/termos/painel/pdf/(\d+)"', html)}

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    # ── Q1 ──────────────────────────────────────────────────────────────
    def test_unidade_com_digito_unicode_nao_quebra_a_pagina(self):
        self._link(self.emp_a | self.emp_b, "Comercial — A e B")
        todos = set((self.da_a | self.t_b).ids)
        self.assertEqual(self._ids(self._painel().text), todos)
        for valor in ("²", "1²", "¹", "%s²" % self.emp_a.id):
            for aba in ("assinados", "parados"):
                with self.subTest(valor=valor, aba=aba):
                    resposta = self._painel(unidade=valor, aba=aba)
                    self.assertEqual(resposta.status_code, 200,
                                     "valor forjado no seletor não derruba a página")
                    if aba == "assinados":
                        self.assertEqual(self._ids(resposta.text), todos,
                                         "o que não é unidade do link vale 'todas as do link'")
        # O valor certo continua filtrando.
        self.assertEqual(self._ids(self._painel(unidade=str(self.emp_b.id)).text), {self.t_b.id})

    # ── Q2 ──────────────────────────────────────────────────────────────
    def test_pagina_enorme_vai_para_a_ultima(self):
        self._link(self.emp_a, "Ana — só A")
        with patch.object(termos_publico, "POR_PAGINA", 2):
            primeira = self._painel(p="1")
            self.assertEqual(self._ids(primeira.text), {self.t_a.id, self.t_a_nasceu_b.id})
            for pagina in (GRANDE, "99999999999", "3", "2"):
                with self.subTest(p=pagina):
                    resposta = self._painel(p=pagina)
                    self.assertEqual(resposta.status_code, 200)
                    self.assertEqual(self._ids(resposta.text), {self.t_todas_a.id},
                                     "além do fim: a última página (o termo mais antigo)")
                    self.assertIn("Mostrando 3–3", resposta.text)
            # A aba dos parados (com o autoatendimento) passa pelo mesmo número.
            self.assertEqual(self._painel(p=GRANDE, aba="parados").status_code, 200)
        self.assertEqual(self._painel(p="-5").status_code, 200)

    # ── bloqueio do IP ──────────────────────────────────────────────────
    def test_recusas_de_dentro_da_sessao_nao_trancam_a_entrada(self):
        link_a = self._link(self.emp_a, "Ana — só A")
        for _vez in range(12):
            # Termo de unidade fora do link (um id que andou, um clique errado): 404 neutro.
            self.assertEqual(self._pdf(self.t_c).status_code, 404)
        self.assertEqual(len(self._logs(link_id=link_a.id, acao="negado")), 12,
                         "as recusas da sessão continuam no registro (e no teto da hora do link)")
        # A outra recepção da clínica, pelo MESMO IP, entra.
        self._link(self.emp_b, "Bia — só B")
        self.assertEqual(self._ids(self._painel().text), {self.t_b.id})
        # Link revogado com a página aberta: recusa da sessão, também não tranca.
        link_c, token_c = self._gerar(self.emp_c, "Caio — só C")
        self.assertEqual(self._entrar(token_c).status_code, 303)
        link_c.action_revogar()
        self.assertEqual(self._painel().status_code, 404)
        # A entrada por token errado continua trancando o IP: 10 na entrada → 429, sem consultar.
        for _vez in range(10):
            self.assertEqual(self._entrar(secrets.token_urlsafe(32)).status_code, 404)
        _link_d, token_d = self._gerar(self.emp_a, "Duda — só A")
        resposta = self._entrar(token_d)
        self.assertEqual(resposta.status_code, 429)
        self.assertNotIn("Duda", resposta.text)

    # ── M11 ─────────────────────────────────────────────────────────────
    def _link_vencendo(self, nome, dias, gerar=True):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(self.emp_a.ids)]})
        if gerar:
            link.with_user(self.gestor).action_gerar()
        link.expira_em = fields.Datetime.now() + timedelta(days=dias)
        return link

    def _avisos(self, link):
        return self.env["mail.activity"].search(
            [("res_model", "=", "gz.termo.link"), ("res_id", "=", link.id)])

    def test_aviso_de_vencimento_7_dias_antes_a_quem_gerou(self):
        Link = self.env["gz.termo.link"]
        rotina = self.env.ref("gz_contratos_clinica.cron_gz_termo_link_aviso_vencimento")
        self.assertTrue(rotina.active)
        self.assertIn("model._cron_aviso_vencimento()", rotina.code)
        vence = self._link_vencendo("Ana — recepção A", 5)
        longe = self._link_vencendo("Bia — longe", 10)
        revogado = self._link_vencendo("Caio — revogado", 3)
        revogado.action_revogar()
        sem_endereco = self._link_vencendo("Duda — sem endereço", 3, gerar=False)
        vencido = self._link_vencendo("Eva — vencido", -1)
        Link._cron_aviso_vencimento()
        atividade = self._avisos(vence)
        self.assertEqual(len(atividade), 1)
        dia = vence._gz_data_local(vence.expira_em, "%d/%m")
        self.assertEqual(atividade.summary, "O link de Ana — recepção A vence em %s — Prorrogar"
                         % dia)
        self.assertEqual(atividade.user_id, self.gestor, "a quem gerou o endereço")
        self.assertEqual(atividade.activity_type_id,
                         self.env.ref("gz_contratos_clinica.atividade_link_vence"))
        self.assertIn("Prorrogar 90 dias", atividade.note)
        for outro in (longe, revogado, sem_endereco, vencido):
            self.assertFalse(self._avisos(outro), outro.name)
        # Uma vez por validade.
        Link._cron_aviso_vencimento()
        self.assertEqual(len(self._avisos(vence)), 1)
        # Prorrogar fecha a atividade; perto do vencimento novo, avisa de novo.
        vence.with_user(self.gestor).action_prorrogar()
        self.assertFalse(self._avisos(vence), "prorrogado: a atividade sai da lista")
        Link._cron_aviso_vencimento()
        self.assertFalse(self._avisos(vence))
        vence.expira_em = fields.Datetime.now() + timedelta(days=2)
        Link._cron_aviso_vencimento()
        self.assertEqual(len(self._avisos(vence)), 1)
        # Revogar apaga o aviso (o link não se prorroga mais).
        vence.action_revogar()
        self.assertFalse(self._avisos(vence))

    def test_aviso_de_vencimento_com_teto_e_isolado_por_link(self):
        Link = self.env["gz.termo.link"]
        links = [self._link_vencendo("Link %s FC4" % dias, dias) for dias in (1, 2, 3, 4)]
        self.assertEqual(Link._cron_aviso_vencimento(limite=2), 2)
        self.assertEqual([bool(self._avisos(link)) for link in links],
                         [True, True, False, False], "o teto: os mais perto de vencer primeiro")
        original = type(Link)._gz_avisar_vencimento

        def falha_no_terceiro(registro, *args, **kwargs):
            if registro == links[2]:
                raise ValueError("falha simulada")
            return original(registro, *args, **kwargs)

        with patch.object(type(Link), "_gz_avisar_vencimento", falha_no_terceiro), \
                mute_logger("odoo.addons.gz_contratos_clinica.models.termo_link"):
            self.assertEqual(Link._cron_aviso_vencimento(), 1)
        self.assertFalse(self._avisos(links[2]), "o que falhou não fica pela metade")
        self.assertTrue(self._avisos(links[3]), "e não impede o link seguinte")
        self.assertEqual(Link._cron_aviso_vencimento(), 1, "o que falhou sai na rodada seguinte")
        self.assertTrue(self._avisos(links[2]))


#: Motivos como os do autoatendimento (o gancho da aba dos parados é simulado: o teste é do LAYOUT).
FIXO = "Telefone fixo, sem WhatsApp: ligue para a família."
TRAVA = "O link deste pedido já foi reenviado em 17/10 às 14:06. Novo reenvio a partir de 18/10 às 02:06."


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc6")
class TestFC6PaginaFluida(HttpCase, _Cenario):
    """FC6: contêiner com a largura da tela, tabelas dentro do cartão, coluna "Ações" na aba dos
    parados, o nome completo da unidade no `title` quando a coluna mostra o nome curto."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        Link = type(self.env["gz.termo.link"])
        # A unidade A com nome curto (o "nome para o associado" do autoatendimento); a B, com o
        # nome da empresa (o caso da produção: o campo em branco).
        curtos = {self.emp_a.id: "Unidade A"}

        def rotulo(_registro, empresa):
            return curtos.get(empresa.id) or empresa.name or ""

        for nome, valor in (("_gz_rotulo_unidade", rotulo),
                            ("_gz_parados_disponivel", lambda _registro: True),
                            ("_gz_parados_pagina", self._parados)):
            simulacao = patch.object(Link, nome, valor)
            simulacao.start()
            self.addCleanup(simulacao.stop)

    def _parados(self, busca=None, de=None, ate=None, pagina=1, por_pagina=50, unidade=None,
                 **_kw):
        """O gancho da aba dos parados (o contrato de `gz.termo.link._gz_parados_pagina`; FD1:
        o filtro `estagio` da faixa do gargalo chega também — aqui, ignorado)."""
        livre = {"pode": True, "motivo": ""}
        base = {"tipo": "Pedido de inclusão", "dependentes": ["Raquel Nicoski Damasio"], "mais": 0,
                "entrada": "08/10/2026 13:34", "movimentacao": "17/10/2026 09:30", "optout": False}
        linhas = [
            dict(base, id=9101, unidade="Unidade A", titular="Eduardo Medeiros Silveira",
                 pedido="AUT/2026/09101", situacao="termo_recusado", situacao_rotulo="Termo recusado",
                 reenviar=livre, whatsapp=livre),
            dict(base, id=9102, unidade=self.emp_b.name, titular="Fausto Telefone Fixo",
                 pedido="AUT/2026/09102", situacao="falta_assinar", situacao_rotulo="Falta assinar",
                 dependentes=[], reenviar={"pode": False, "motivo": FIXO},
                 whatsapp={"pode": False, "motivo": FIXO}),
            dict(base, id=9103, unidade=self.emp_b.name, titular="João Pedro Ramos",
                 pedido="AUT/2026/09103", situacao="termo_vencido", situacao_rotulo="Termo vencido",
                 reenviar={"pode": False, "motivo": TRAVA}, whatsapp=livre, optout=True),
        ]
        return {"linhas": linhas if por_pagina else [], "total": len(linhas), "tem_mais": False,
                "cpf": False, "pagina": 1}

    def _entrar(self, empresas, nome):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        resposta = self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return link

    def _painel(self, **params):
        resposta = self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)
        self.assertEqual(resposta.status_code, 200)
        return resposta.text

    @staticmethod
    def _linhas(html):
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        return re.findall(r"<tr>(.*?)</tr>", corpo, re.S)

    def test_conteiner_fluido_e_tabela_dentro_do_cartao(self):
        self._entrar(self.emp_a | self.emp_b, "Comercial — A e B")
        html = self._painel()
        # Um contêiner só (topo, conteúdo, rodapé), com a largura da tela até 1680 px.
        self.assertIn("--gz-largura: 1680px", html)
        self.assertRegex(html, r"\.gz-topo-int, \.gz-conteudo, \.gz-rodape \{[^}]*"
                               r"max-width: var\(--gz-largura\)")
        self.assertNotIn("1180px", html, "a largura fixa de antes")
        # A tabela tem contêiner próprio: o que não couber rola DENTRO do cartão.
        self.assertRegex(html, r'<div class="gz-rolagem">\s*<table class="gz-tabela">')
        self.assertRegex(html, r"\.gz-rolagem \{[^}]*overflow-x: auto; position: relative")
        # Selo e data não quebram; o nome da unidade quebra (antes: nowrap — empurrava as colunas).
        self.assertRegex(html, r"\.gz-situacao \{[^}]*white-space: nowrap")
        self.assertRegex(html, r"\.gz-selo \{[^}]*white-space: nowrap")
        self.assertNotRegex(html, r"\.gz-unidade \{[^}]*nowrap")
        self.assertRegex(html, r"td\.gz-unidade \{ width: 15%")
        # O celular continua no modo de cartões.
        self.assertRegex(html, re.compile(r"@media \(max-width: 640px\) \{.*?"
                                          r"\.gz-tabela thead \{ display: none; \}", re.S))
        # Busca e unidade na mesma linha de filtros.
        self.assertRegex(html, re.compile(r'<div class="gz-filtros-linha">\s*'
                                          r'<div class="gz-filtro-busca">.*?'
                                          r'<div class="gz-unidade-filtro">', re.S))
        # Coluna "Unidade": o nome curto, e o completo no title; sem nome curto, sem title.
        for linha in self._linhas(html):
            if "Unidade A<" in linha:
                self.assertIn('title="%s" data-rotulo="Unidade">Unidade A<' % self.emp_a.name,
                              linha)
            else:
                self.assertIn('<td class="gz-unidade" data-rotulo="Unidade">%s<' % self.emp_b.name,
                              linha)
        # Link de uma unidade: sem a coluna, a mesma estrutura fluida.
        self._entrar(self.emp_a, "Ana — só A")
        uma = self._painel()
        self.assertNotIn('data-rotulo="Unidade"', uma)
        self.assertNotIn('class="gz-unidade-filtro"', uma, "uma unidade: sem o seletor")
        self.assertRegex(uma, r'<div class="gz-rolagem">\s*<table class="gz-tabela">')

    def test_aba_dos_parados_tem_a_coluna_acoes(self):
        self._entrar(self.emp_a | self.emp_b, "Comercial — A e B")
        html = self._painel(aba="parados")
        self.assertRegex(html, r'<div class="gz-rolagem">\s*<table class="gz-tabela">')
        self.assertIn('<th scope="col" class="gz-col-acoes">Ações</th>', html)
        for velha in ("Reenviar link", "WhatsApp"):
            self.assertNotIn('<th scope="col">%s</th>' % velha, html, "uma coluna por botão (antes)")
        # Lado a lado a partir de 1200 px (grade de 2 colunas); embaixo disso, um sobre o outro.
        self.assertRegex(html, r"@media \(min-width: 1200px\) \{\s*\.gz-acoes \{[^}]*"
                               r"grid-template-columns: max-content max-content")
        linhas = self._linhas(html)
        self.assertEqual(len(linhas), 3)
        for linha in linhas:
            self.assertEqual(linha.count("<td"), 7, "data, unidade, titular, dependentes, "
                                                    "movimentação, situação e ações")
            acoes = re.findall(r'<td class="gz-acao gz-acao-parado">(.*?)</td>', linha, re.S)
            self.assertEqual(len(acoes), 1, "os dois botões numa célula só")
            self.assertIn('<div class="gz-acoes">', acoes[0])
            self.assertRegex(acoes[0], r">\s*Reenviar link\s*<")
            self.assertRegex(acoes[0], r">\s*WhatsApp\s*<")
        livre, fixo, trava = linhas
        self.assertIn('title="%s" data-rotulo="Unidade">Unidade A<' % self.emp_a.name, livre)
        self.assertNotIn("gz-motivo", livre)
        # Os dois desabilitados pelo MESMO motivo: o motivo sai uma vez (e fica no title de cada).
        self.assertEqual(fixo.count('class="gz-motivo">%s<' % FIXO), 1)
        self.assertEqual(fixo.count('title="%s"' % FIXO), 2)
        # Só o reenvio desabilitado: o motivo logo depois dele, antes do WhatsApp; o selo de SAIR
        # depois do WhatsApp, na mesma célula.
        self.assertRegex(trava, r'disabled[^>]*>Reenviar link</button>\s*'
                                r'<span class="gz-motivo">O link deste pedido')
        self.assertLess(trava.index("gz-motivo"), trava.index("/gz/termos/painel/whatsapp/9103"))
        self.assertLess(trava.index("/gz/termos/painel/whatsapp/9103"),
                        trava.index("Pediu para sair do WhatsApp"))
