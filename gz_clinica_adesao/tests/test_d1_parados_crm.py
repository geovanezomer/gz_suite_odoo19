# -*- coding: utf-8 -*-
"""FD1 (entrega 1710d, 17/10/2026): a aba "Contratos parados" como extensão do CRM + Notas.

Pedido do dono: "Qualquer estágio antes da assinatura deveria aparecer em contratos parados,
inclusive 'Novo Lead'. O label deve ser o label do estágio, funcionando como uma extensão do CRM,
facilitando a visão do gargalo por todos… Ao lado do botão de WhatsApp poderia ter um ícone de
'notas' que exibe as notas do CRM e possibilita incluir novos detalhes… Essas informações
adicionadas pela página de termos ficam gravadas no chatter."

* A1–A8 — a lista: pedidos parados (o critério de sempre) ∪ leads do CRM antes da assinatura sem
  pedido; o estágio do CRM como "Situação"; a faixa do gargalo; a ordem misturada; a busca e o
  WhatsApp do lead.
* A9 — CRM em dia: o caso do pedido AUT/2026/00023 (Eduardo, ICA): termo recusado, pedido na
  conferência, lead em "Em conferência" (a regra da 1610a) — a migração da 19.0.5.12.0 o põe em
  "Assinatura Contrato"; e o gatilho que faltava (o alerta do termo e os termos do pedido também
  movem o lead).
* B1–B6 — o painel "Notas e histórico": o ícone com o contador, o conteúdo (chatter do lead e do
  pedido, higiene do que sai), a anotação gravada no chatter (nota interna, sem notificar ninguém),
  o registro e os tetos.

Vermelhos (falham em `entrega-1710c`): todos os `test_*`, menos os marcados "Guarda" (o fluxo da
recusa pelo `gz_sign` já punha o lead em "Assinatura" desde a 1710b). O acesso é pela ROTA
(HttpCase), com TRÊS unidades: duas no link e uma fora. O WhatsApp é sempre simulado.
"""
import base64
import importlib.util
import pathlib
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo import Command, fields
from odoo.fields import Domain
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_contratos_clinica.controllers import termos_publico
from odoo.addons.gz_contratos_clinica.tests.assinatura_linha import assinar_linha
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_adesao import ENVIO, _Base
from .test_jornada import _Jornada
from .test_pagina_parados import NAVEGADOR, _AuxParados

CPF_A = "529.982.247-25"
CPF_B = "111.444.777-35"
CPF_NOVO = "390.533.447-05"
CPF_PAULO = "714.602.380-01"
CEL_A = "48999887766"
CEL_NOVO = "48988776655"
#: o telefone de um lead do formulário do site como a produção grava: sem o 55
FONE_SITE = "48996972759"
FONE_PAULO = "+55 48 98811-2233"
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.12.0"
            / "post-10-fd1-crm.py")
NOME_SITE = "Contado do Site - INCLUIR DEPENDENTE"
DESCRICAO_SITE = ("<p>Outras informações… Sua Cidade : Morro da Fumaça / SC<br/>Telefone: 48 99697-2759 "
                  "· joana.site@exemplo.com · https://convsul.test/r/SEGREDO-JOANA</p>")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_fd1_post_10", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _CenarioD1(_AuxParados):
    """Duas unidades no link (A e B) e uma fora; pedidos parados (um com lead), leads do CRM em
    cada estágio antes da assinatura e os que ficam fora (depois da assinatura, ganho, perdido,
    sem empresa, de outra unidade, do pedido)."""

    @classmethod
    def _montar_d1(cls):
        env = cls.env
        cls.titular, cls.vinculo = cls._cenario(env, cpf=CPF_A, sufixo=" D1A")
        cls.unidade = cls.vinculo.convenio_id.convenio_company_id
        cls.titular_b, cls.vinculo_b = cls._cenario(env, cpf=CPF_B, sufixo=" D1B")
        cls.unidade_b = cls.vinculo_b.convenio_id.convenio_company_id
        cls.fora = env["res.company"].create({"name": "Unidade Fora D1"})
        for empresa, nome in ((cls.unidade, "Convsul Unidade D1A"),
                              (cls.unidade_b, "Convsul Unidade D1B")):
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.write({"gz_adesao_nome_unidade": nome,
                           "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        cls.st = {chave: env.ref(xmlid) for chave, xmlid in (
            ("novo", "crm.stage_lead1"), ("qualificado", "crm.stage_lead2"),
            ("assinatura", "crm.stage_lead3"), ("ganho", "crm.stage_lead4"),
            ("celular", "gz_clinica_adesao.crm_estagio_celular"),
            ("dados", "gz_clinica_adesao.crm_estagio_dados"),
            ("documentos", "gz_clinica_adesao.crm_estagio_documentos"),
            ("conferencia", "gz_clinica_adesao.crm_estagio_conferencia"))}
        agora = fields.Datetime.now()
        # Pedidos parados (a regra de sempre): o do Eduardo (termo recusado, com lead), um
        # esperando a assinatura e um pré-cadastro com os dados preenchidos.
        cls.p_recusado = cls._pedido(estado="pendente", termo_alerta="recusado",
                                     identificada_em=agora - timedelta(days=9))
        cls._dependentes(cls.p_recusado, ["Raquel Nicoski Damasio"])
        cls.p_recusado._gz_crm_sincronizar()
        cls.lead_do_pedido = cls.p_recusado.lead_id
        cls.p_falta = cls._pedido(estado="aguardando_assinatura",
                                  identificada_em=agora - timedelta(days=3),
                                  primeiro_envio_em=agora - timedelta(days=3))
        cls._termo(cls.p_falta)
        cls.p_dados = cls._pedido(tipo="cadastro", estado="identificada", titular_id=False,
                                  titular_vinculo_id=False, t_nome="Carla Dados Preenchidos",
                                  cpf=re.sub(r"\D", "", CPF_NOVO), celular=CEL_NOVO,
                                  identificada_em=agora - timedelta(days=1))
        cls.pedidos = cls.p_recusado | cls.p_falta | cls.p_dados
        # Leads do CRM.
        cls.paulo = env["res.partner"].create({"name": "Paulo Parceiro Lead", "vat": CPF_PAULO,
                                               "phone": FONE_PAULO})
        cls.l_novo = cls._lead(NOME_SITE, "novo", cls.unidade, 12, contact_name="Joana Prado Site",
                               phone=FONE_SITE, description=DESCRICAO_SITE)
        cls.l_celular = cls._lead(NOME_SITE, "celular", cls.unidade_b, 6, partner_id=cls.paulo.id)
        cls.l_qualificado = cls._lead("Quitéria por indicação", "qualificado", cls.unidade, 4,
                                      contact_name="Quitéria Qualificada", phone="(48) 3434-5566")
        cls.l_assinatura = cls._lead("Sandro na assinatura", "assinatura", cls.unidade, 2,
                                     contact_name="Sandro Assinatura", phone="48 99123-4567")
        cls.leads = cls.l_novo | cls.l_celular | cls.l_qualificado | cls.l_assinatura
        cls.l_conferencia = cls._lead("Lead na conferência", "conferencia", cls.unidade, 5,
                                      contact_name="Fora Conferência")
        cls.l_ganho = cls._lead("Lead ganho", "ganho", cls.unidade, 5, contact_name="Fora Ganho")
        cls.l_perdido = cls._lead("Lead perdido", "novo", cls.unidade, 5,
                                  contact_name="Fora Perdido")
        cls.l_perdido.active = False
        cls.l_sem_empresa = cls._lead("Lead sem empresa", "novo", None, 5,
                                      contact_name="Fora Sem Empresa")
        cls.l_fora = cls._lead("Lead de outra unidade", "novo", cls.fora, 5,
                               contact_name="Fora Outra Unidade", phone="48 99555-6666")
        cls.leads_fora = cls.l_conferencia | cls.l_ganho | cls.l_perdido | cls.l_sem_empresa \
            | cls.l_fora | cls.lead_do_pedido

    @classmethod
    def _lead(cls, nome, estagio, empresa, dias, **vals):
        dados = {"name": nome, "type": "opportunity", "stage_id": cls.st[estagio].id,
                 "company_id": empresa.id if empresa else False, "user_id": False,
                 "team_id": False}
        dados.update(vals)
        lead = cls.env["crm.lead"].sudo().create(dados)
        quando = fields.Datetime.now() - timedelta(days=dias)
        cls.env.flush_all()
        cls.env.cr.execute("UPDATE crm_lead SET create_date = %s, date_last_stage_update = %s "
                           "WHERE id = %s", (quando, quando, lead.id))
        lead.invalidate_recordset(["create_date", "date_last_stage_update"])
        return lead

    # ── auxiliares ──────────────────────────────────────────────────────
    def _entrar_link(self, empresas, nome="Kamila — recepção D1"):
        link = self.env["gz.termo.link"].create({"name": nome,
                                                 "company_ids": [Command.set(empresas.ids)]})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        self._entrar(url.rsplit("/gz/termos/", 1)[1])
        return link

    @staticmethod
    def _refs(html):
        """As linhas listadas (pelo ícone das notas de cada uma), na ordem da página."""
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0] if "<tbody>" in html else ""
        return re.findall(r'data-gz-notas="([pl]\d+)"', corpo)

    @staticmethod
    def _ref(registro):
        return ("l%s" if registro._name == "crm.lead" else "p%s") % registro.id

    @staticmethod
    def _linha_ref(html, ref):
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        linhas = [parte.split("</tr>", 1)[0] for parte in corpo.split("<tr")[1:]
                  if 'data-gz-notas="%s"' % ref in parte]
        assert len(linhas) == 1, "a linha %s aparece %s vez(es)" % (ref, len(linhas))
        return linhas[0]

    @staticmethod
    def _faixa(html):
        """[(valor, contagem, nome, classes, aria-pressed)] dos botões da faixa do gargalo."""
        faixa = []
        for atributos, corpo in re.findall(r'<button([^>]*\bname="estagio"[^>]*)>(.*?)</button>',
                                           html, re.S):
            def atributo(nome, texto=atributos):
                return re.search(r'\b%s="([^"]*)"' % nome, texto).group(1)
            faixa.append((atributo("value"),
                          int(re.search(r'gz-etapa-n">(\d+)<', corpo).group(1)),
                          re.search(r'gz-etapa-nome">([^<]*)<', corpo).group(1).strip(),
                          atributo("class"), atributo("aria-pressed")))
        return faixa

    @staticmethod
    def _contador(html):
        achado = re.search(r'Contratos parados\s*<span class="gz-contador">\s*(\d+)\s*</span>', html)
        return int(achado.group(1)) if achado else None

    def _post(self, **dados):
        csrf = self._csrf(self._parados().text)
        return self.url_open("/gz/termos/painel", data=dict(dados, csrf_token=csrf, aba_atual="parados"),
                             allow_redirects=False)

    def _notas(self, ref, fragmento=True):
        return self.url_open("/gz/termos/painel/notas/%s" % ref,
                             params={"fragmento": "1"} if fragmento else None,
                             allow_redirects=False)

    def _anotar(self, ref, texto, fragmento=True, csrf=None, assinatura=None):
        """POST do formulário do painel. FD2b: com a assinatura da linha (a que o painel dela leva);
        `assinatura=False` manda sem."""
        csrf = csrf or self._csrf(self._parados().text)
        dados = {"csrf_token": csrf, "texto": texto}
        if assinatura is None:
            assinatura = assinar_linha(self.link, ref)
        if assinatura:
            dados["assinatura"] = assinatura
        if fragmento:
            dados["fragmento"] = "1"
        return self.url_open("/gz/termos/painel/notas/%s" % ref, data=dados,
                             allow_redirects=False)

    def _mensagem(self, registro, **vals):
        dados = {"model": registro._name, "res_id": registro.id, "message_type": "notification",
                 "author_id": self.env.ref("base.partner_root").id}
        dados.update(vals)
        return self.env["mail.message"].sudo().create(dados)

    def _nota_de_pessoa(self, registro, texto, quando=None, autor=None):
        return self._mensagem(registro, message_type="comment", body="<p>%s</p>" % texto,
                              subtype_id=self.env.ref("mail.mt_note").id,
                              author_id=(autor or self.vera).id,
                              date=quando or fields.Datetime.now())


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD1ParadosCrm(HttpCase, _CenarioD1, _Base):
    """A1–A9: a lista como extensão do CRM e o CRM em dia."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar_d1()

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append({"fone": fone, "texto": texto}) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link = self._entrar_link(self.unidade | self.unidade_b)

    # ── A1 ──────────────────────────────────────────────────────────────
    def test_a1_linhas_sao_os_pedidos_e_os_leads_antes_da_assinatura(self):
        html = self._parados().text
        esperadas = {self._ref(r) for r in self.pedidos} | {self._ref(r) for r in self.leads}
        self.assertEqual(set(self._refs(html)), esperadas,
                         "pedidos parados + leads do CRM antes da assinatura, sem pedido")
        self.assertEqual(len(self._refs(html)), len(esperadas), "cada linha uma vez")
        for lead in self.leads_fora:
            self.assertNotIn('data-gz-notas="l%s"' % lead.id, html, lead.name)
        for nome in ("Fora Conferência", "Fora Ganho", "Fora Perdido", "Fora Sem Empresa",
                     "Fora Outra Unidade"):
            self.assertNotIn(nome, html)
        # O lead do pedido é a linha do PEDIDO (o pedido é a verdade): nunca duas linhas.
        self.assertNotIn(self.lead_do_pedido.name, html)
        linha = self._linha_ref(html, self._ref(self.l_novo))
        self.assertIn("Joana Prado Site", linha, "titular: o contato do lead")
        self.assertIn("Lead do CRM · %s" % NOME_SITE, linha)
        self.assertNotIn("Reenviar link", linha, "lead não tem pedido nem link para reenviar")
        linha = self._linha_ref(html, self._ref(self.l_celular))
        self.assertIn("Paulo Parceiro Lead", linha, "sem contato: o cliente do lead")
        self.assertIn('data-rotulo="Unidade">Convsul Unidade D1B<', linha,
                      "a unidade do lead com o mesmo rótulo dos pedidos")
        # Data de entrada do lead = criação, na hora da unidade.
        criado = self.l_novo.create_date - timedelta(hours=3)
        self.assertIn(criado.strftime("%d/%m/%Y %H:%M"), self._linha_ref(html, self._ref(self.l_novo)))
        self.assertEqual(self._contador(html), len(esperadas), "o contador da aba conta os dois")

    # ── A2 ──────────────────────────────────────────────────────────────
    def test_a2_estagios_antes_da_assinatura_na_ordem_do_funil(self):
        Adesao = self.env["gz.clinica.adesao"]
        Estagio = self.env["crm.stage"]
        esperado = [self.st[c] for c in ("novo", "celular", "dados", "documentos", "qualificado",
                                         "assinatura")]
        self.assertEqual(Adesao._gz_crm_estagios_pre_assinatura().ids, [e.id for e in esperado])
        visita = Estagio.create({"name": "Visita agendada", "sequence": 2})
        posvenda = Estagio.create({"name": "Pós-venda", "sequence": 5})
        relampago = Estagio.create({"name": "Fechado na hora", "sequence": 1, "is_won": True})
        estagios = Adesao._gz_crm_estagios_pre_assinatura()
        self.assertIn(visita, estagios, "estágio novo ANTES da assinatura entra sozinho")
        self.assertNotIn(posvenda, estagios, "depois da assinatura, não")
        self.assertNotIn(relampago, estagios, "estágio de ganho, nunca")
        self.assertLess(list(estagios).index(self.st["qualificado"]), list(estagios).index(visita))
        html = self._parados().text
        nomes = [nome for _v, _n, nome, _c, _p in self._faixa(html)]
        self.assertEqual(nomes, ["Todos"] + [e.name for e in estagios],
                         "a faixa mostra o funil inteiro, na ordem")
        visita_na_faixa = [f for f in self._faixa(html) if f[2] == "Visita agendada"]
        self.assertEqual(visita_na_faixa[0][1], 0)
        self.assertIn("gz-etapa-vazia", visita_na_faixa[0][3], "estágio sem ninguém, esmaecido")

    def test_a2_sem_estagio_de_assinatura_e_sem_nenhum_dos_dois(self):
        Adesao = self.env["gz.clinica.adesao"]
        aguardando = self.env["crm.stage"].create({"name": "Aguardando retorno", "sequence": 4})
        self.assertNotIn(aguardando, Adesao._gz_crm_estagios_pre_assinatura(),
                         "premissa: com a assinatura achada, o que vem depois dela fica fora")
        # Sem o estágio da assinatura (identificador apagado e nenhum "assinatura" no nome): os
        # que não são de ganho antes do "Em conferência".
        self.env["crm.stage"].search([("name", "ilike", "assinatura")]).write({"name": "Contrato"})
        self.env["ir.model.data"].search([("module", "=", "crm"), ("name", "=", "stage_lead3")]).unlink()
        self.env.registry.clear_cache()
        estagios = Adesao._gz_crm_estagios_pre_assinatura()
        self.assertIn(aguardando, estagios)
        self.assertIn(self.st["assinatura"], estagios)
        self.assertNotIn(self.st["conferencia"], estagios)
        self.assertNotIn(self.st["ganho"], estagios)
        # Sem nenhum dos dois: nenhum lead (falha fechada); os pedidos continuam.
        self.env["ir.model.data"].search([("module", "=", "gz_clinica_adesao"),
                                          ("name", "=", "crm_estagio_conferencia")]).unlink()
        self.env.registry.clear_cache()
        self.assertFalse(Adesao._gz_crm_estagios_pre_assinatura())
        html = self._parados().text
        refs = set(self._refs(html))
        self.assertFalse({r for r in refs if r.startswith("l")}, "sem estágios: nenhum lead")
        self.assertEqual(refs, {self._ref(p) for p in self.pedidos}, "os pedidos parados ficam")

    # ── A3 ──────────────────────────────────────────────────────────────
    def test_a3_situacao_e_o_estagio_do_crm(self):
        html = self._parados().text
        recusado = self._linha_ref(html, self._ref(self.p_recusado))
        self.assertIn(">%s<" % self.st["assinatura"].name, recusado,
                      "o pedido: o estágio que o CRM mostra (termo recusado = Assinatura)")
        self.assertIn('gz-estagio gz-cor-%s"' % self.st["assinatura"].color, recusado)
        self.assertIn('<span class="gz-detalhe">Termo recusado</span>', recusado,
                      "o detalhe que acrescenta, embaixo")
        falta = self._linha_ref(html, self._ref(self.p_falta))
        self.assertIn(">%s<" % self.st["assinatura"].name, falta)
        self.assertNotIn("Falta assinar", falta, "não repete o estágio")
        dados = self._linha_ref(html, self._ref(self.p_dados))
        self.assertIn(">%s<" % self.st["dados"].name, dados)
        self.assertNotIn("Preenchendo", dados, "não repete o estágio")
        novo = self._linha_ref(html, self._ref(self.l_novo))
        self.assertIn(">%s<" % self.st["novo"].name, novo)
        self.assertIn("gz-cor-11", novo, "a cor do estágio (Novo: 11)")
        self.assertIn("há 12 dias neste estágio", novo, "desde a última troca de estágio do lead")
        celular = self._linha_ref(html, self._ref(self.l_celular))
        self.assertIn("gz-cor-0", celular, "estágio sem cor: neutro")
        # O pedido com lead no estágio que ele indica: os dias do lead.
        self.lead_do_pedido.sudo().write({"stage_id": self.st["assinatura"].id})
        self.env.cr.execute("UPDATE crm_lead SET date_last_stage_update = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(days=8), self.lead_do_pedido.id))
        self.lead_do_pedido.invalidate_recordset(["date_last_stage_update"])
        self.assertIn("há 8 dias neste estágio",
                      self._linha_ref(self._parados().text, self._ref(self.p_recusado)))

    # ── A4 ──────────────────────────────────────────────────────────────
    def test_a4_faixa_do_gargalo_conta_e_filtra(self):
        html = self._parados().text
        faixa = self._faixa(html)
        contagem = {nome: n for _v, n, nome, _c, _p in faixa}
        self.assertEqual(contagem["Todos"], 7)
        self.assertEqual(contagem[self.st["novo"].name], 1)
        self.assertEqual(contagem[self.st["celular"].name], 1)
        self.assertEqual(contagem[self.st["dados"].name], 1)
        self.assertEqual(contagem[self.st["documentos"].name], 0)
        self.assertEqual(contagem[self.st["qualificado"].name], 1)
        self.assertEqual(contagem[self.st["assinatura"].name], 3, "2 pedidos + 1 lead")
        self.assertEqual(faixa[0][4], "true", "sem filtro: 'Todos' marcado")
        assinatura = str(self.st["assinatura"].id)
        filtrado = self._post(estagio=assinatura, periodo="todos").text
        self.assertEqual(set(self._refs(filtrado)), {self._ref(self.p_recusado),
                                                     self._ref(self.p_falta),
                                                     self._ref(self.l_assinatura)})
        self.assertEqual(self._contador(filtrado), 7, "o contador da aba é o total geral")
        self.assertIn("Mostrando 1–3 de 3", filtrado)
        marcado = [f for f in self._faixa(filtrado) if f[0] == assinatura][0]
        self.assertEqual(marcado[4], "true")
        self.assertIn("gz-etapa-ativa", marcado[3])
        self.assertRegex(filtrado, r'name="estagio_atual" value="%s"' % assinatura,
                         "o filtro passa adiante (período, página, reenvio)")
        # O filtro continua ao trocar o período; "Todos" limpa.
        mantido = self._post(estagio_atual=assinatura, periodo="30").text
        self.assertEqual(len(self._refs(mantido)), 3)
        limpo = self._post(estagio="todos", estagio_atual=assinatura, periodo="todos").text
        self.assertEqual(len(self._refs(limpo)), 7)
        # Forjado (estágio fora da faixa, texto, número enorme): ignorado — nunca amplia.
        for forjado in (str(self.st["conferencia"].id), str(self.st["ganho"].id), "abc", "²",
                        "99999999999", "-1"):
            with self.subTest(estagio=forjado):
                resposta = self._post(estagio=forjado, periodo="todos")
                self.assertEqual(resposta.status_code, 200)
                self.assertEqual(len(self._refs(resposta.text)), 7)
        # O seletor de unidade vale na faixa.
        so_b = self._post(unidade=str(self.unidade_b.id), periodo="todos").text
        contagem_b = {nome: n for _v, n, nome, _c, _p in self._faixa(so_b)}
        self.assertEqual(contagem_b["Todos"], 1)
        self.assertEqual(contagem_b[self.st["celular"].name], 1)
        self.assertEqual(contagem_b[self.st["assinatura"].name], 0)

    # ── A6 ──────────────────────────────────────────────────────────────
    def test_a6_ordem_da_entrada_com_pedidos_e_leads_misturados(self):
        ordem = [self._ref(r) for r in (self.l_novo, self.p_recusado, self.l_celular,
                                        self.l_qualificado, self.p_falta, self.l_assinatura,
                                        self.p_dados)]
        self.assertEqual(self._refs(self._parados().text), ordem, "do mais antigo para o mais novo")
        with patch.object(termos_publico, "POR_PAGINA", 3):
            self.assertEqual(self._refs(self._parados(p="1").text), ordem[:3])
            pagina2 = self._parados(p="2").text
            self.assertEqual(self._refs(pagina2), ordem[3:6])
            self.assertIn("Mostrando 4–6 de 7", pagina2)
            for pagina in ("3", "99", "9999999999999"):
                with self.subTest(p=pagina):
                    ultima = self._parados(p=pagina).text
                    self.assertEqual(self._refs(ultima), ordem[6:], "além do fim: a última")
                    self.assertIn("Mostrando 7–7 de 7", ultima)

    # ── A7 ──────────────────────────────────────────────────────────────
    def test_a7_busca_e_periodo_tambem_nos_leads(self):
        def buscar(**dados):
            return set(self._refs(self._post(**dict({"periodo": "todos"}, **dados)).text))

        self.assertEqual(buscar(q="Joana Prado"), {self._ref(self.l_novo)}, "pelo contato")
        self.assertEqual(buscar(q="Paulo Parceiro"), {self._ref(self.l_celular)}, "pelo cliente")
        self.assertEqual(buscar(q="INCLUIR DEPENDENTE"),
                         {self._ref(self.l_novo), self._ref(self.l_celular)}, "pelo nome do lead")
        resposta = self._post(q=CPF_PAULO, periodo="todos")
        self.assertEqual(set(self._refs(resposta.text)), {self._ref(self.l_celular)},
                         "CPF completo do cliente do lead")
        self.assertNotIn(CPF_PAULO, resposta.text)
        self.assertNotIn(re.sub(r"\D", "", CPF_PAULO), resposta.text)
        self.assertFalse(buscar(q=CPF_PAULO[:-2]), "CPF pela metade não acha")
        self.assertEqual(buscar(q=self.p_falta.name), {self._ref(self.p_falta)},
                         "nº do pedido: só o pedido")
        self.assertEqual(buscar(q="Jo"), set(), "poucas letras: nada no lead")
        # Período: a criação do lead.
        sete = buscar(periodo="7")
        self.assertNotIn(self._ref(self.l_novo), sete, "criado há 12 dias")
        self.assertIn(self._ref(self.l_celular), sete)
        hoje = fields.Date.today()
        livre = buscar(periodo="livre", de=fields.Date.to_string(hoje - timedelta(days=13)),
                       ate=fields.Date.to_string(hoje - timedelta(days=11)))
        self.assertEqual(livre, {self._ref(self.l_novo)})

    # ── A8 ──────────────────────────────────────────────────────────────
    def test_a8_whatsapp_do_lead(self):
        html = self._parados().text
        linha = self._linha_ref(html, self._ref(self.l_novo))
        self.assertIn('href="/gz/termos/painel/whatsapp/lead/%s"' % self.l_novo.id, linha)
        resposta = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % self.l_novo.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual((destino.netloc, destino.path), ("wa.me", "/55%s" % FONE_SITE),
                         "o telefone do formulário sem 55 ganha o 55")
        self.assertEqual(parse_qs(destino.query)["text"],
                         ["Olá Joana, aqui é da Convsul Unidade D1A. Estou aqui para ajudar você "
                          "a concluir o seu pedido."])
        log = self._logs(acao="whatsapp", link_id=self.link.id)
        self.assertEqual(len(log), 1)
        self.assertEqual((log.res_model, log.res_id, log.company_id),
                         ("crm.lead", self.l_novo.id, self.unidade))
        self.assertEqual(log.referencia, ("Lead %s · %s" % (self.l_novo.id, NOME_SITE))[:64])
        # Sem telefone no lead: o do cliente; a mensagem da unidade DO LEAD.
        self.unidade_b.gz_adesao_whatsapp_parados_texto = "Oi {nome}! Aqui é a {unidade}."
        resposta = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % self.l_celular.id,
                                 allow_redirects=False)
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual(destino.path, "/5548988112233")
        self.assertEqual(parse_qs(destino.query)["text"], ["Oi Paulo! Aqui é a Convsul Unidade D1B."])
        # Fixo: o botão vira "ligue" e a rota não abre conversa.
        fixo = self._linha_ref(html, self._ref(self.l_qualificado))
        self.assertNotIn("/gz/termos/painel/whatsapp/lead/%s" % self.l_qualificado.id, fixo)
        self.assertIn("Telefone fixo, sem WhatsApp: ligue.", fixo)
        neutro = self._neutro()
        for lead in (self.l_qualificado, self.l_fora, self.l_conferencia, self.lead_do_pedido):
            with self.subTest(lead=lead.name):
                resposta = self.url_open("/gz/termos/painel/whatsapp/lead/%s" % lead.id,
                                         allow_redirects=False)
                self.assertEqual(resposta.status_code, 404)
                self.assertEqual(resposta.content, neutro)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)), 4)
        # Opt-out: o selo, como no pedido; o número nunca vai no HTML.
        self.env["wl.consent"].sudo().set_state("55" + FONE_SITE, "opted_out", source="teste FD1")
        html = self._parados().text
        self.assertIn("Pediu para sair do WhatsApp", self._linha_ref(html, self._ref(self.l_novo)))
        for numero in (FONE_SITE, "99697-2759", "98811-2233", "3434-5566", "99123-4567",
                       "wa.me"):
            self.assertNotIn(numero, html)

    # ── A9 — CRM em dia ─────────────────────────────────────────────────
    def _contagens_de_aviso(self):
        return (self.env["mail.mail"].sudo().search_count([]),
                self.env["mail.notification"].sudo().search_count([]))

    def test_a9_migracao_poe_o_lead_do_eduardo_em_assinatura(self):
        conferencia, assinatura = self.st["conferencia"], self.st["assinatura"]
        eduardo = self._pedido(estado="aguardando_assinatura",
                               identificada_em=fields.Datetime.now() - timedelta(days=9))
        self._termo(eduardo)
        eduardo._gz_crm_sincronizar()
        self.assertEqual(eduardo.lead_id.stage_id, assinatura, "premissa")
        # Como ficou na produção: termo recusado com a regra da 1610a — pedido na conferência com
        # o alerta, lead em "Em conferência".
        eduardo.with_context(gz_sem_crm=marca_do_servidor()).write({"estado": "pendente",
                                                     "termo_alerta": "recusado"})
        eduardo.lead_id.write({"stage_id": conferencia.id})
        certo = self._pedido(estado="pendente", assinada_em=fields.Datetime.now(),
                             identificada_em=fields.Datetime.now() - timedelta(days=2))
        certo._gz_crm_sincronizar()
        self.assertEqual(certo.lead_id.stage_id, conferencia, "premissa: tudo assinado")
        mensagens_certo = len(certo.lead_id.message_ids)
        avisos = self._contagens_de_aviso()
        self.env.flush_all()
        _migracao().migrate(self.env.cr, "19.0.5.11.0")
        self.env.invalidate_all()
        self.assertEqual(eduardo.lead_id.stage_id, assinatura,
                         "o lead do pedido no estágio que o pedido indica")
        self.assertEqual(certo.lead_id.stage_id, conferencia, "o que estava certo fica")
        self.assertEqual(len(certo.lead_id.message_ids), mensagens_certo)
        self.assertEqual(self._contagens_de_aviso(), avisos, "sem mensagem a ninguém")
        nota = eduardo.lead_id.message_ids.filtered(lambda m: "posto em dia" in (m.body or ""))
        self.assertEqual(len(nota), 1, "o porquê fica no chatter do lead")
        self.assertIn(conferencia.name, nota.body)
        # Idempotente.
        _migracao().migrate(self.env.cr, "19.0.5.11.0")
        self.env.invalidate_all()
        self.assertEqual(len(eduardo.lead_id.message_ids.filtered(
            lambda m: "posto em dia" in (m.body or ""))), 1)

    def _na_conferencia_com_lead(self):
        assinado = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        assinado.with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        pedido = self._pedido(estado="pendente", assinada_em=fields.Datetime.now(),
                              identificada_em=fields.Datetime.now() - timedelta(days=2))
        pedido.with_context(gz_sem_crm=marca_do_servidor()).write({"contrato_id": assinado.id})
        pedido._gz_crm_sincronizar()
        self.assertEqual(pedido.lead_id.stage_id, self.st["conferencia"], "premissa")
        return pedido

    def test_a9_o_alerta_do_termo_move_o_lead(self):
        pedido = self._na_conferencia_com_lead()
        # O termo muda sem o pedido mudar de estado: o lead acompanha.
        pedido.write({"termo_alerta": "recusado"})
        self.assertEqual(pedido.lead_id.stage_id, self.st["assinatura"])
        pedido.write({"termo_alerta": False})
        self.assertEqual(pedido.lead_id.stage_id, self.st["conferencia"],
                         "o alerta que some (termo novo assinado) volta o lead à conferência")

    def test_a9_termo_complementar_cancelado_move_o_lead(self):
        pedido = self._na_conferencia_com_lead()
        complementar = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        complementar.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        pedido.write({"termo_ids": [Command.link(complementar.id)]})
        self.assertEqual(pedido.lead_id.stage_id, self.st["assinatura"],
                         "termo complementar a assinar: Assinatura")
        # A equipe cancela o termo complementar (no gz_contratos): nada muda no pedido, o lead sim.
        complementar.with_context(gz_contrato_interno=True).write({"estado": "cancelado"})
        self.assertEqual(pedido.lead_id.stage_id, self.st["conferencia"])

    def test_a9_notas_do_lead_nao_sao_apagadas_ao_mudar_de_estagio(self):
        pedido = self._pedido(tipo="cadastro", estado="identificada", titular_id=False,
                              titular_vinculo_id=False, t_nome="Nilda Notas Preservadas",
                              cpf="86161381028", celular="48977001122",
                              identificada_em=fields.Datetime.now())
        pedido._gz_crm_sincronizar()
        self.assertIn(pedido.name, pedido.lead_id.description or "", "premissa: a nota de origem")
        pedido.lead_id.description = "<p>Cliente prefere contato à tarde.</p>"
        pedido.write({"documentos_pendentes": True})
        self.assertEqual(pedido.lead_id.stage_id, self.st["documentos"], "premissa: o lead andou")
        self.assertIn("Cliente prefere contato à tarde.", pedido.lead_id.description)

    def test_a9_dominio_da_etapa_e_o_mesmo_criterio_do_crm(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        termo = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        termo.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        casos = Adesao
        for vals in ({"estado": "identificada"}, {"estado": "identificada", "tipo": "cadastro"},
                     {"estado": "identificada", "tipo": "cadastro", "t_nome": "Com Nome"},
                     {"estado": "identificada", "tipo": "cadastro", "t_nome": "Com Doc",
                      "documentos_pendentes": True},
                     {"estado": "identificada", "tipo": "cadastro",
                      "foto_conta": base64.b64encode(b"conta").decode()},
                     {"estado": "identificando", "celular": False},
                     {"estado": "aguardando_assinatura"}, {"estado": "pendente"},
                     {"estado": "pendente", "termo_alerta": "vencido"},
                     {"estado": "pendente", "contrato_id": termo.id},
                     {"estado": "pendente", "termo_ids": [Command.set([termo.id])]},
                     {"estado": "concluida"}, {"estado": "cancelada"}):
            casos |= self._pedido(**vals)
        dominios = Adesao._gz_crm_etapa_dominios()
        no_banco = {}
        for etapa, dominio in dominios.items():
            for pedido in Adesao.search(dominio & Domain("id", "in", casos.ids)):
                self.assertNotIn(pedido.id, no_banco, "um pedido, uma etapa")
                no_banco[pedido.id] = etapa
        self.assertEqual(no_banco, {p.id: p._gz_crm_etapa() for p in casos if p._gz_crm_etapa()})


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD1CrmJornada(TransactionCase, _Jornada):
    """Guarda: o fluxo real da recusa pelo `gz_sign` (o do Eduardo) põe o lead em "Assinatura"
    desde a 1710b — o que a produção perdeu foi a ordem dos acontecimentos (a recusa caiu na regra
    da 1610a), não este caminho."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_guarda_termo_recusado_pelo_gz_sign_vai_para_assinatura(self):
        adesao = self._enviado()
        self._rodar()
        self.assertEqual(adesao.lead_id.stage_id, self.env.ref("crm.stage_lead3"), "premissa")
        self._signatario(adesao.contrato_id)._gz_registrar_recusa("Desisti", ip="203.0.113.9")
        self.assertEqual((adesao.estado, adesao.termo_alerta), ("pendente", "recusado"))
        self.assertEqual(adesao.lead_id.stage_id, self.env.ref("crm.stage_lead3"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fd1")
class TestD1NotasCrm(HttpCase, _CenarioD1, _Base):
    """B1–B6: o painel "Notas e histórico" com o CRM de verdade."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar_d1()
        # FD2 (D1-2c): o corpo só sai na anotação de USUÁRIO INTERNO (ou da página) — a vendedora é
        # usuária do Odoo.
        cls.vera = new_test_user(cls.env, login="vera_d1", name="Vera Vendedora D1",
                                 email="vera.vendas@convsul.test", groups="base.group_user").partner_id

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        trava = patch(ENVIO, side_effect=lambda *a, **k: {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link = self._entrar_link(self.unidade | self.unidade_b)

    # ── B1 ──────────────────────────────────────────────────────────────
    def test_b1_icone_com_o_contador_de_anotacoes(self):
        agora = fields.Datetime.now()
        self._nota_de_pessoa(self.l_novo, "Ligou pedindo o valor.", agora - timedelta(days=2))
        self._mensagem(self.l_novo, message_type="comment", body="<p>da página</p>",
                       subtype_id=self.env.ref("mail.mt_note").id, author_id=False,
                       email_from="Kamila (página de termos)")
        self._mensagem(self.l_novo, body="<p>Lead Enrichment: sem dados.</p>")       # sistema
        self._mensagem(self.l_novo, message_type="comment", body="<p>robô</p>",
                       subtype_id=self.env.ref("mail.mt_note").id)                    # OdooBot
        self._nota_de_pessoa(self.lead_do_pedido, "Nota no lead do pedido.")
        self._nota_de_pessoa(self.p_recusado, "Nota no pedido.")
        self._nota_de_pessoa(self.l_assinatura, "Uma só.")
        html = self._parados().text
        novo = self._linha_ref(html, self._ref(self.l_novo))
        self.assertIn('href="/gz/termos/painel/notas/%s"' % self._ref(self.l_novo), novo,
                      "sem JS, o ícone abre a página das notas")
        self.assertIn('aria-label="Notas e histórico de Joana (2 anotações)"', novo,
                      "notas de pessoas e da página; as do sistema não contam")
        self.assertIn('title="Notas e histórico"', novo)
        self.assertIn('<span class="gz-notas-n" data-n="2">2</span>', novo)
        self.assertIn('<span class="gz-notas-rotulo">Notas</span>', novo, "no celular: 'Notas (N)'")
        self.assertRegex(novo, r'<svg viewBox="0 0 24 24"[^>]*aria-hidden="true"')
        recusado = self._linha_ref(html, self._ref(self.p_recusado))
        self.assertIn("(2 anotações)", recusado, "pedido com lead: as do lead e as do pedido")
        self.assertIn("Notas e histórico de Sandro (1 anotação)",
                      self._linha_ref(html, self._ref(self.l_assinatura)))
        # A última anotação de pessoa conta como movimentação.
        dados = self._linha_ref(html, self._ref(self.l_novo))
        self.assertIn((fields.Datetime.now() - timedelta(hours=3)).strftime("%d/%m/%Y"), dados)
        # O painel lateral está na página (escondido) e é um diálogo.
        self.assertRegex(html, r'<div id="gz-painel" class="gz-painel" hidden="hidden"\s+'
                               r'data-gz-link="%s">' % self.link.id)
        self.assertIn('role="dialog" aria-modal="true"', html)

    # ── B3/B4 ───────────────────────────────────────────────────────────
    def test_b3_b4_painel_do_pedido_com_lead_mostra_crm_e_pedido_com_higiene(self):
        agora = fields.Datetime.now()
        lead = self.lead_do_pedido
        campo_estagio = self.env["ir.model.fields"]._get("crm.lead", "stage_id")
        campo_vendedor = self.env["ir.model.fields"]._get("crm.lead", "user_id")
        self._mensagem(lead, date=agora - timedelta(days=5), tracking_value_ids=[Command.create({
            "field_id": campo_estagio.id, "old_value_char": self.st["novo"].name,
            "new_value_char": self.st["assinatura"].name, "old_value_integer": self.st["novo"].id,
            "new_value_integer": self.st["assinatura"].id})])
        self._mensagem(lead, date=agora - timedelta(days=4), tracking_value_ids=[Command.create({
            "field_id": campo_vendedor.id, "old_value_char": "Ninguém",
            "new_value_char": "Willian Vendedor Rastreado"})])
        self._mensagem(lead, date=agora - timedelta(days=3), message_type="email_outgoing",
                       subject="Convsul | Você e sua família merecem esse cuidado!",
                       body='<p>Oi! <a href="https://convsul.test/o/TOKEN-PESSOAL-123">Clique</a></p>',
                       author_id=self.vera.id)
        self._nota_de_pessoa(lead, "Ligar 48 99988-7766 ou 48999887766; CPF 529.982.247-25; "
                                   "e-mail marina@familia.test; ver https://drive.test/x/doc-9 "
                                   "e www.site-privado.test/a", agora - timedelta(days=2))
        self._mensagem(lead, date=agora - timedelta(days=1), message_type="comment",
                       subtype_id=self.env.ref("mail.mt_note").id, author_id=self.vera.id,
                       body="<p>RG anexado</p>", attachment_ids=[Command.create({
                           "name": "rg_da_marina_secreto.pdf", "datas": base64.b64encode(b"%PDF"),
                           "res_model": "crm.lead", "res_id": lead.id})])
        self._mensagem(lead, date=agora - timedelta(hours=20), message_type="notification",
                       body="<p>Ligar para a família — feito</p>",
                       mail_activity_type_id=self.env.ref("mail.mail_activity_data_todo").id)
        self._mensagem(self.p_recusado, date=agora - timedelta(hours=10),
                       body="<p>O titular recusou o termo TINC/2026/0001.</p>")
        resposta = self._notas(self._ref(self.p_recusado))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        self.assertIn("noindex", resposta.headers.get("X-Robots-Tag", ""))
        html = resposta.text
        self.assertNotIn("<html", html, "fragmento: só o painel")
        self.assertIn('id="gz-painel-titulo"', html)
        self.assertIn("Marina Souza Lima D1A", html)
        self.assertIn("Convsul Unidade D1A", html)
        self.assertIn(self.st["assinatura"].name, html)
        self.assertIn("Termo recusado", html)
        self.assertIn("Pedido de inclusão %s" % self.p_recusado.name, html)
        self.assertIn("Raquel Nicoski Damasio", html)
        self.assertIn("Reenviar link", html, "os botões da linha")
        self.assertIn("Notas do CRM", html)
        self.assertIn("Solicitação %s do autoatendimento" % self.p_recusado.name, html,
                      "as notas do lead (description), em texto puro")
        itens = re.findall(r'<li class="gz-h gz-h-(\w+)">(.*?)</li>', html, re.S)
        tipos = [classe for classe, _corpo in itens]
        # FD2c (D3-B2): a nota do sistema no PEDIDO sem destinatário é "Registro" (com o corpo); o
        # "Aviso à equipe" é a que tem destinatários, todos usuários internos.
        self.assertEqual(tipos, ["registro", "anotacao", "anotacao", "mensagem", "estagio"],
                         "mais novo primeiro; atividade e outro campo rastreado não entram")
        sistema, anexo, nota, mensagem, estagio = [corpo for _c, corpo in itens]
        self.assertIn(">Pedido<", sistema, "a origem de cada item")
        self.assertIn("O titular recusou o termo TINC/2026/0001.", sistema)
        self.assertIn(">CRM<", nota)
        self.assertIn("Estágio: %s → %s" % (self.st["novo"].name, self.st["assinatura"].name),
                      estagio)
        self.assertIn("Mensagem enviada: Convsul | Você e sua família merecem esse cuidado!",
                      mensagem)
        self.assertNotIn("Clique", mensagem, "do e-mail ao cliente, nunca o corpo")
        self.assertIn("RG anexado (anexo)", anexo)
        self.assertIn("Vera Vendedora D1", nota)
        self.assertIn("[link]", nota)
        self.assertEqual(nota.count("•••"), 4, "dois telefones, o CPF e o e-mail")
        for proibido in ("TOKEN-PESSOAL", "convsul.test", "drive.test", "site-privado",
                         "99988-7766", "48999887766", "529.982.247-25", "marina@familia.test",
                         "rg_da_marina_secreto", "Willian Vendedor Rastreado",
                         "Ligar para a família", "vera.vendas@", "SEGREDO", "@"):
            self.assertNotIn(proibido, html, proibido)
        # No Odoo o texto fica inteiro.
        original = lead.message_ids.filtered(lambda m: "CPF" in (m.body or ""))
        self.assertIn("529.982.247-25", original.body)
        # O registro da abertura: no teto PRÓPRIO das notas.
        log = self._logs(acao="viu_notas", link_id=self.link.id)
        self.assertEqual(len(log), 1)
        self.assertEqual((log.res_model, log.res_id, log.company_id, log.referencia),
                         ("gz.clinica.adesao", self.p_recusado.id, self.unidade, self.p_recusado.name))

    def test_b3_lead_sozinho_e_historico_ate_50(self):
        agora = fields.Datetime.now()
        for i in range(55):
            self._nota_de_pessoa(self.l_novo, "Contato %02d" % i, agora - timedelta(minutes=55 - i))
        html = self._notas(self._ref(self.l_novo)).text
        self.assertIn("Lead do CRM · %s" % NOME_SITE, html)
        self.assertNotIn("Reenviar link", html, "lead não tem reenvio")
        self.assertEqual(html.count('<li class="gz-h '), 50)
        self.assertIn("e mais 5 no Odoo", html)
        self.assertIn("Contato 54", html, "o mais novo primeiro")
        self.assertNotIn("Contato 04", html)
        # As notas do lead do site: texto puro, mascarado.
        self.assertIn("Sua Cidade : Morro da Fumaça / SC", html)
        for proibido in ("99697-2759", "joana.site@", "SEGREDO-JOANA", "convsul.test"):
            self.assertNotIn(proibido, html)
        # Sem JS: a página inteira, com "Voltar à lista".
        pagina = self._notas(self._ref(self.l_novo), fragmento=False).text
        self.assertIn("<html", pagina)
        self.assertIn('href="/gz/termos/painel?aba=parados"', pagina)
        self.assertIn("Voltar à lista", pagina)

    # ── B5 ──────────────────────────────────────────────────────────────
    def test_b5_anotacao_vai_para_o_chatter_do_lead_sem_avisar_ninguem(self):
        lead = self.l_novo
        # Um seguidor que assina até as notas: nem ele é avisado.
        self.vera.email = "vera.vendas@convsul.test"
        lead.message_subscribe(partner_ids=self.vera.ids, subtype_ids=[
            self.env.ref("mail.mt_note").id, self.env.ref("mail.mt_comment").id])
        antes = (self.env["mail.mail"].sudo().search_count([]),
                 self.env["mail.notification"].sudo().search_count([]))
        texto = "Cliente vai enviar os documentos na segunda-feira <script>alert(1)</script>"
        resposta = self._anotar(self._ref(lead), texto)
        self.assertEqual(resposta.status_code, 200)
        html = resposta.text
        self.assertIn("Anotação salva no CRM.", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html, "escapado no painel")
        self.assertNotIn("<script>alert(1)", html)
        self.assertIn('data-gz-anotacoes="1"', html, "o contador volta atualizado para o ícone")
        nota = lead.message_ids.filtered(lambda m: "segunda-feira" in (m.body or ""))
        self.assertEqual(len(nota), 1)
        self.assertEqual((nota.message_type, nota.subtype_id), ("comment", self.env.ref("mail.mt_note")))
        self.assertFalse(nota.author_id, "o autor é a página, não um contato")
        self.assertEqual(nota.email_from, "Kamila — recepção D1 (página de termos)",
                         "quem (o nome do link) e de onde (a página)")
        self.assertIn("&lt;script&gt;", nota.body, "escapado também no Odoo")
        self.assertTrue(nota.is_internal)
        self.assertEqual((self.env["mail.mail"].sudo().search_count([]),
                          self.env["mail.notification"].sudo().search_count([])), antes,
                         "nenhum e-mail nem notificação")
        log = self._logs(acao="anotou", link_id=self.link.id)
        self.assertEqual(len(log), 1)
        self.assertEqual((log.res_model, log.res_id, log.company_id), ("crm.lead", lead.id, self.unidade))
        # Pedido com lead: no chatter do LEAD; pedido sem lead: no pedido.
        self.assertIn("Anotação salva no CRM.", self._anotar(self._ref(self.p_recusado), "Do pedido com lead").text)
        self.assertTrue(self.lead_do_pedido.message_ids.filtered(lambda m: "Do pedido com lead" in (m.body or "")))
        self.assertFalse(self.p_recusado.message_ids.filtered(lambda m: "Do pedido com lead" in (m.body or "")))
        sem_lead = self._pedido(estado="aguardando_assinatura",
                                identificada_em=fields.Datetime.now() - timedelta(days=1))
        termo = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.unidade.id, "vinculo_id": self.vinculo.id})
        termo.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        sem_lead.with_context(gz_sem_crm=marca_do_servidor()).write({"contrato_id": termo.id})
        self.assertFalse(sem_lead.lead_id, "premissa: pedido sem lead")
        self.assertIn("Anotação salva no pedido.",
                      self._anotar(self._ref(sem_lead), "Do pedido sem lead").text)
        self.assertTrue(sem_lead.message_ids.filtered(lambda m: "Do pedido sem lead" in (m.body or "")))
        # E aparece no painel, com o autor da página.
        painel = self._notas(self._ref(lead)).text
        self.assertIn("Kamila — recepção D1 (página de termos)", painel)
        self.assertIn(">Anotação<", painel)

    def test_b5_texto_obrigatorio_ate_1000_e_csrf(self):
        lead = self.l_assinatura
        mensagens = len(lead.message_ids)
        vazio = self._anotar(self._ref(lead), "   \n  ")
        self.assertEqual(vazio.status_code, 200)
        self.assertIn("Escreva a anotação antes de salvar.", vazio.text)
        longo = self._anotar(self._ref(lead), "x" * 1001)
        self.assertIn("A anotação tem 1001 caracteres e o limite é 1000", longo.text)
        self.assertIn("x" * 1001, longo.text, "o texto volta para a caixa, para encurtar")
        self.assertEqual(len(lead.message_ids), mensagens, "nada foi gravado")
        self.assertFalse(self._logs(acao="anotou"))
        exato = self._anotar(self._ref(lead), "y" * 1000)
        self.assertIn("Anotação salva no CRM.", exato.text)
        sem_csrf = self.url_open("/gz/termos/painel/notas/%s" % self._ref(lead),
                                 data={"texto": "sem csrf"}, allow_redirects=False)
        self.assertGreaterEqual(sem_csrf.status_code, 400)
        self.assertFalse(lead.message_ids.filtered(lambda m: "sem csrf" in (m.body or "")))
        # Sem JS: a página inteira com o aviso.
        pagina = self._anotar(self._ref(lead), "Retorno na sexta.", fragmento=False).text
        self.assertIn("<html", pagina)
        self.assertIn("Anotação salva no CRM.", pagina)

    # ── B6 ──────────────────────────────────────────────────────────────
    def test_b6_fora_do_link_ou_que_deixou_de_ser_parado_404(self):
        neutro = self._neutro()
        csrf = self._csrf(self._parados().text)
        aprovado = self._pedido(estado="concluida", identificada_em=fields.Datetime.now())
        de_fora = ["l%s" % self.l_fora.id, "l%s" % self.l_sem_empresa.id,
                   "x%s" % self.l_novo.id, "p", "l0123456789", "L%s" % self.l_novo.id]
        for ref in de_fora:
            with self.subTest(ref=ref):
                for resposta in (self._notas(ref), self._anotar(ref, "invasão", csrf=csrf)):
                    self.assertEqual(resposta.status_code, 404)
                    self.assertEqual(resposta.content, neutro)
        self.assertFalse(self.l_fora.message_ids.filtered(lambda m: "invasão" in (m.body or "")))
        # Das unidades do link mas fora da lista (e que nunca estiveram nela): LER dá 404; GRAVAR sem
        # a assinatura da linha também (FD2b: gravar no caso que andou só com a assinatura do painel
        # de quando ele era parado — test_d2_auditorias.TestD2bAssinatura).
        fora_da_lista = [self.l_conferencia, self.lead_do_pedido, aprovado, self.l_perdido]
        for registro in fora_da_lista:
            with self.subTest(registro=registro.display_name):
                self.assertEqual(self._notas(self._ref(registro)).content, neutro)
                self.assertEqual(self._anotar(self._ref(registro), "andou %s" % registro.id, csrf=csrf,
                                              assinatura=False).content, neutro)
        self.assertEqual(len(self._logs(acao="negado", link_id=self.link.id, na_sessao=True)),
                         2 * len(de_fora) + 2 * len(fora_da_lista))
        self.assertFalse(self._logs(acao="anotou", link_id=self.link.id))
        # O que deixou de ser parado no meio: ler dá 404.
        self.p_falta.sudo().write({"estado": "cancelada"})
        self.assertEqual(self._notas(self._ref(self.p_falta)).status_code, 404)
        # Sem sessão e robô: a página neutra, sem registro.
        self.opener.headers["User-Agent"] = "WhatsApp/2.24.12.78 A"
        self.assertEqual(self._notas(self._ref(self.l_novo)).status_code, 404)
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.url_open("/gz/termos/sair")
        self.assertEqual(self._notas(self._ref(self.l_novo)).content, neutro)
        self.assertFalse(self._logs(acao="viu_notas"))

    def test_b6_tetos_das_notas_e_das_acoes(self):
        Log = self.env["gz.termo.link.log"].sudo()
        # 60 ações na hora não impedem de LER as notas (teto próprio)…
        Log.create([{"acao": "baixou", "link_id": self.link.id} for _i in range(60)])
        self.assertEqual(self._notas(self._ref(self.l_novo)).status_code, 200)
        # …mas impedem de gravar (a anotação conta no teto das ações).
        self.assertEqual(self._anotar(self._ref(self.l_novo), "acima do teto").status_code, 429)
        self.assertFalse(self.l_novo.message_ids.filtered(lambda m: "acima do teto" in (m.body or "")))
        # 300 aberturas na hora: 429 até a hora seguinte, com o aviso a quem gerou o link.
        Log.create([{"acao": "viu_notas", "link_id": self.link.id} for _i in range(299)])
        resposta = self._notas(self._ref(self.l_novo))
        self.assertEqual(resposta.status_code, 429)
        self.assertIn("Limite de consultas às notas", resposta.text)
        atividade = self.env["mail.activity"].sudo().search([
            ("res_model", "=", "gz.termo.link"), ("res_id", "=", self.link.id),
            ("summary", "=", "Link dos termos: acima do limite de consultas às notas")])
        self.assertEqual(len(atividade), 1)
