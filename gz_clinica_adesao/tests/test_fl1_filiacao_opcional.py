# -*- coding: utf-8 -*-
"""FL1 (20/10/2026, pacote 2010c): nome da mãe e do pai OPCIONAL, com a chave por unidade.

Pedido do dono (20/10, 13h13): "Deixe os campos nome do pai e mãe, opcional no cadastro, e registre
isso nas configurações, para selecionar 'Nome dos Pais obrigatório = ligado / desligado'."

* a chave é da EMPRESA (`res.company.gz_filiacao_obrigatoria`, dona `gz_clinica`), padrão
  DESLIGADA, nas Definições da Clínica e no bloco do autoatendimento (Contratos);
* desligada: o site aceita o dependente sem os nomes (envio e alteração do pedido), o balcão liga
  o dependente novo sem eles (vínculo direto e ficha) e o Anexo I do termo sai com "Não informado";
* ligada: tudo como na 1910b (os testes antigos da filiação ligam a chave no `setUp`);
* nas duas posições, o texto preenchido passa pelas MESMAS regras (números, 3 letras, invisíveis);
* a empresa certa decide: no balcão, a "Filial que atende" do convênio do vínculo (sem ela, a do
  paciente, sem ela a ativa); no site, a do pedido — nunca a empresa ativa de quem grava;
* a página recebe só o booleano da chave (`filiacao_obrigatoria`).

Vermelhos contra `k3`: o campo não existia e os dois nomes eram sempre obrigatórios.
Rodar: --test-tags gz_up_fl1
"""
import json

from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from .test_adesao import CPF_TITULAR
from .test_f1_filiacao import MAE, PAI, _com_filiacao, _ficha_do_dependente, _sem_filiacao
from .test_jornada import NAVEGADOR, _Jornada
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

RECUSA_BALCAO = r"Para incluir %s como dependente, preencha \"Nome da mãe\" e \"Nome do pai\""
AJUDA_ADESAO = ("Ligado: o autoatendimento e o balcão só incluem dependente com o nome da mãe e o "
                "nome do pai. Desligado: os dois campos aparecem e podem ficar em branco.")


def _settings_arch(env):
    arch = env["res.config.settings"].get_views([(False, "form")])["views"]["form"]["arch"]
    return etree.fromstring(arch)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1Chave(TransactionCase):
    """A chave: por empresa, padrão desligado, nas duas telas de Definições."""

    def test_padrao_desligado_tambem_nas_empresas_que_ja_existem(self):
        Empresa = self.env["res.company"]
        self.assertIn("gz_filiacao_obrigatoria", Empresa._fields)
        campo = Empresa._fields["gz_filiacao_obrigatoria"]
        self.assertEqual(campo.type, "boolean")
        self.assertEqual(campo.string, "Nome dos pais obrigatório")
        nova = Empresa.create({"name": "Unidade Nova FL1"})
        self.assertFalse(nova.gz_filiacao_obrigatoria, "padrão desligado (o dono pediu opcional)")
        # As que já existiam antes da atualização: a coluna nova nasce NULL e o ORM lê falso
        # (`_init_column` não grava o falso de booleano) — sem migração.
        self.assertFalse(any(Empresa.search([("id", "!=", nova.id)]).mapped(
            "gz_filiacao_obrigatoria")))
        self.assertEqual(Empresa.search_count([("gz_filiacao_obrigatoria", "=", True)]), 0)

    def test_definicoes_por_unidade_nas_duas_telas(self):
        Settings = self.env["res.config.settings"]
        self.assertEqual(Settings._fields["gz_filiacao_obrigatoria"].related,
                         "company_id.gz_filiacao_obrigatoria")
        raiz = _settings_arch(self.env)
        # Contratos › Autoatendimento do convênio — o que o associado vê nesta unidade
        [bloco] = raiz.xpath("//block[@name='gz_clinica_autoatendimento']")
        [ajuste] = bloco.xpath(".//setting[.//field[@name='gz_filiacao_obrigatoria']]")
        self.assertEqual(ajuste.get("string"), "Nome dos pais obrigatório")
        self.assertEqual(ajuste.get("help"), AJUDA_ADESAO)
        # e no app da Clínica (o `gz_clinica` sozinho também precisa da chave para o balcão)
        [clinica] = raiz.xpath("//app[@name='gz_clinica']")
        self.assertTrue(clinica.xpath(".//setting[.//field[@name='gz_filiacao_obrigatoria']]"))
        # ligar e desligar pela tela grava na empresa ATIVA (a do seletor)
        unidade = self.env["res.company"].create({"name": "Unidade Definições FL1"})
        self.env.user.company_ids = [Command.link(unidade.id)]
        tela = Settings.with_company(unidade).create({})
        self.assertFalse(tela.gz_filiacao_obrigatoria)
        tela.gz_filiacao_obrigatoria = True
        tela.execute()
        self.assertTrue(unidade.gz_filiacao_obrigatoria)
        self.assertFalse(self.env.company.gz_filiacao_obrigatoria, "só a unidade do seletor")
        tela = Settings.with_company(unidade).create({})
        self.assertTrue(tela.gz_filiacao_obrigatoria)
        tela.gz_filiacao_obrigatoria = False
        tela.execute()
        self.assertFalse(unidade.gz_filiacao_obrigatoria)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1Validar(TransactionCase):
    """A regra do servidor do site (`_gz_validar`), com a chave passada por quem chama."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Linha = self.env["gz.clinica.adesao.dependente"]

    def _dados(self, **extra):
        return dict({"nome": "Ana  Lima", "data_nascimento": "2015-01-01", "parentesco": "filho"},
                    **extra)

    def test_desligada_aceita_sem_os_nomes(self):
        """Pelo padrão (a chave da empresa, desligada) e pela chave passada por quem chama."""
        for extra in ({}, {"nome_mae": "", "nome_pai": "   "}, {"nome_mae": None},
                      {"nome_pai": False}, {"nome_mae": "\u3164\u3164\u3164"}):
            with self.subTest(extra=extra):
                vals, erro = self.Linha._gz_validar(self._dados(**extra))
                self.assertFalse(erro, extra)
                self.assertEqual((vals["nome_mae"], vals["nome_pai"]), (False, False))
        vals, erro = self.Linha._gz_validar(self._dados(nome_mae="  Rosália   Aparecida Vieira "))
        self.assertFalse(erro)
        self.assertEqual((vals["nome_mae"], vals["nome_pai"]), (MAE, False))
        vals, erro = self.Linha._gz_validar(self._dados(), filiacao_obrigatoria=False)
        self.assertFalse(erro)

    def test_ligada_exige_os_dois(self):
        for extra, mensagem in (({"nome_pai": PAI}, "Informe o nome da mãe de Ana Lima"),
                                ({"nome_mae": MAE}, "Informe o nome do pai de Ana Lima")):
            vals, erro = self.Linha._gz_validar(self._dados(**extra), filiacao_obrigatoria=True)
            self.assertIsNone(vals)
            self.assertIn(mensagem, erro or "")

    def test_sem_a_chave_vale_a_da_empresa_ativa(self):
        self.env.company.gz_filiacao_obrigatoria = False
        self.assertFalse(self.Linha._gz_validar(self._dados())[1])
        self.env.company.gz_filiacao_obrigatoria = True
        self.assertIn("Informe o nome da mãe", self.Linha._gz_validar(self._dados())[1] or "")

    CASOS_DE_TEXTO = (
        ({"nome_mae": "Maria 2"}, "O nome da mãe de Ana Lima não pode ter números"),
        ({"nome_pai": "- ."}, "Confira o nome do pai de Ana Lima"),
        ({"nome_pai": "José " + "Silva " * 25}, "passa de 120 letras"),
        ({"nome_mae": "Maria\x00Silva"}, "Confira o nome da mãe de Ana Lima"),
        ({"nome_mae": {"a": 1}}, "Confira o nome da mãe de Ana Lima"),
        ({"nome_pai": ["José"]}, "Confira o nome do pai de Ana Lima"))

    def _texto_recusado(self, **chave):
        for extra, mensagem in self.CASOS_DE_TEXTO:
            completos = dict({"nome_mae": MAE, "nome_pai": PAI}, **extra)
            with self.subTest(extra=extra, **chave):
                vals, erro = self.Linha._gz_validar(self._dados(**completos), **chave)
                self.assertIsNone(vals)
                self.assertIn(mensagem, erro or "")

    def test_texto_invalido_recusado_com_a_chave_desligada(self):
        """Guarda (verde também na `k3`): preenchido, vale a regra de sempre."""
        self._texto_recusado()
        vals, erro = self.Linha._gz_validar(self._dados(nome_mae="Maria\u202e Silva",
                                                        nome_pai=PAI))
        self.assertFalse(erro)
        self.assertEqual(vals["nome_mae"], "Maria Silva", "os invisíveis saem")

    def test_texto_invalido_recusado_com_a_chave_ligada(self):
        self._texto_recusado(filiacao_obrigatoria=True)
        self._texto_recusado(filiacao_obrigatoria=False)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1BalcaoPadrao(GzClinicaTestCase):
    """O balcão com a chave no padrão (desligada), sem tocar em nada: o dependente novo entra sem
    os nomes — pela ficha, pelo vínculo direto e religando a linha criada desligada."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio FL1 padrão", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.titular = cls._gz_paciente("Titular FL1 padrão")
        cls.Vinculo.create({"paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
                            "numero_identificacao": "CART-FL1-P"})
        cls.recepcao = new_test_user(cls.env, login="fl1_recepcao_padrao",
                                     groups="base.group_user,gz_clinica.group_recepcao")

    def _linha(self, **extra):
        return dict({"convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                     "titular_id": self.titular.id, "numero_identificacao": "CART-FL1-P"},
                    **extra)

    def test_balcao_liga_dependente_novo_sem_os_nomes(self):
        Partner = self.env["res.partner"].with_user(self.recepcao)
        bia = Partner.create({"name": "Bia Sem Pais Ficha", "is_paciente": True,
                              "data_nascimento": NASCIMENTO_ADULTO,
                              "convenio_ids": [Command.create(self._linha())]})
        vinculo = self.Vinculo.search([("paciente_id", "=", bia.id)])
        self.assertTrue(vinculo.ativo)
        self.assertIn("inclusao", self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id)]).mapped("tipo"), "entrou na família de verdade")
        self.assertFalse(bia.gz_nome_mae or bia.gz_nome_pai)
        caio = Partner.create({"name": "Caio Sem Pais Vinculo", "is_paciente": True,
                               "data_nascimento": NASCIMENTO_ADULTO})
        self.assertTrue(self.Vinculo.with_user(self.recepcao).create(
            self._linha(paciente_id=caio.id)).ativo)
        dora = Partner.create({"name": "Dora Sem Pais Religada", "is_paciente": True,
                               "data_nascimento": NASCIMENTO_ADULTO})
        desligada = self.Vinculo.with_user(self.recepcao).create(
            self._linha(paciente_id=dora.id, ativo=False))
        desligada.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(desligada.ativo)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1Balcao(GzClinicaTestCase):
    """O balcão (a trava no vínculo, `gz_clinica`): a unidade do VÍNCULO decide."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Empresa = cls.env["res.company"]
        cls.liga = Empresa.create({"name": "Unidade Exige FL1", "gz_filiacao_obrigatoria": True})
        cls.desliga = Empresa.create({"name": "Unidade Não Exige FL1"})
        cls.recepcao = new_test_user(
            cls.env, login="fl1_recepcao_filiacao",
            groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.desliga.id, company_ids=[(6, 0, (cls.liga | cls.desliga).ids)])
        cls.familias = {}
        for chave, filial in (("liga", cls.liga), ("desliga", cls.desliga), ("todas", False)):
            convenio = cls.env["res.partner"].create({
                "name": "Convênio FL1 %s" % chave, "is_company": True, "is_convenio": True,
                "valor_mensalidade": 36.0, "valor_dependente": 18.0,
                "convenio_company_id": filial and filial.id})
            titular = cls._gz_paciente("Titular FL1 %s" % chave)
            cls.Vinculo.create({"paciente_id": titular.id, "convenio_id": convenio.id,
                                "numero_identificacao": "CART-FL1-%s" % chave})
            cls.familias[chave] = (convenio, titular)

    def _linha(self, chave, **extra):
        convenio, titular = self.familias[chave]
        return dict({"convenio_id": convenio.id, "tipo_titularidade": "dependente",
                     "titular_id": titular.id, "numero_identificacao": "CART-FL1-%s" % chave},
                    **extra)

    def _paciente(self, nome, empresa=None, **extra):
        Partner = self.env["res.partner"].with_user(self.recepcao)
        if empresa:
            Partner = Partner.with_company(empresa)
        return Partner.create(dict({"name": nome, "is_paciente": True,
                                    "data_nascimento": NASCIMENTO_ADULTO}, **extra))

    def test_desligada_na_unidade_do_convenio_vale_mesmo_com_a_ativa_ligada(self):
        # pela ficha (a linha nova e ativa da aba Convênio) — com a recepção NA unidade que exige:
        # quem decide é a unidade do convênio, não a ativa de quem grava
        Partner = self.env["res.partner"].with_user(self.recepcao).with_company(self.liga)
        bia = Partner.create({"name": "Bia Sem Pais Ficha", "is_paciente": True,
                              "data_nascimento": NASCIMENTO_ADULTO,
                              "convenio_ids": [Command.create(self._linha("desliga"))]})
        vinculo = self.Vinculo.search([("paciente_id", "=", bia.id)])
        self.assertTrue(vinculo.ativo)
        self.assertIn("inclusao", self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id)]).mapped("tipo"))
        self.assertFalse(bia.gz_nome_mae or bia.gz_nome_pai)
        # pelo vínculo direto (RPC) e ligando uma linha criada desligada
        caio = self._paciente("Caio Sem Pais Vinculo")
        self.Vinculo.with_user(self.recepcao).create(self._linha("desliga", paciente_id=caio.id))
        dora = self._paciente("Dora Sem Pais Religada")
        desligada = self.Vinculo.with_user(self.recepcao).create(
            self._linha("desliga", paciente_id=dora.id, ativo=False))
        desligada.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(desligada.ativo)

    def test_ligada_como_hoje(self):
        Partner = self.env["res.partner"].with_user(self.recepcao)
        with self.assertRaisesRegex(ValidationError, RECUSA_BALCAO % "Eva Sem Pais"):
            Partner.create({"name": "Eva Sem Pais", "is_paciente": True,
                            "data_nascimento": NASCIMENTO_ADULTO,
                            "convenio_ids": [Command.create(self._linha("liga"))]})
        fabio = self._paciente("Fábio Sem Pais")
        with self.assertRaisesRegex(ValidationError, RECUSA_BALCAO % "Fábio Sem Pais"):
            self.Vinculo.with_user(self.recepcao).create(self._linha("liga", paciente_id=fabio.id))
        desligada = self.Vinculo.with_user(self.recepcao).create(
            self._linha("liga", paciente_id=fabio.id, ativo=False))
        with self.assertRaises(ValidationError):
            desligada.with_user(self.recepcao).write({"ativo": True})
        gabi = Partner.create({"name": "Gabi Com Pais", "is_paciente": True,
                               "data_nascimento": NASCIMENTO_ADULTO,
                               "gz_nome_mae": MAE, "gz_nome_pai": PAI,
                               "convenio_ids": [Command.create(self._linha("liga"))]})
        self.assertTrue(self.Vinculo.search([("paciente_id", "=", gabi.id)]).ativo)

    def test_a_empresa_certa_decide(self):
        """Duas unidades, uma ligada e outra não, a MESMA recepção: decide a "Filial que atende"
        do convênio; o convênio de todas as unidades segue a empresa do paciente e, sem ela, a
        ativa de quem grava."""
        for empresa in (self.liga, self.desliga):
            with self.subTest(ativa=empresa.name):
                p = self._paciente("Hugo Desliga %s" % empresa.id, empresa=empresa)
                self.Vinculo.with_user(self.recepcao).with_company(empresa).create(
                    self._linha("desliga", paciente_id=p.id))
                p = self._paciente("Iris Liga %s" % empresa.id, empresa=empresa)
                with self.assertRaises(ValidationError):
                    self.Vinculo.with_user(self.recepcao).with_company(empresa).create(
                        self._linha("liga", paciente_id=p.id))
        # convênio de todas as unidades: a empresa ativa de quem grava (paciente sem empresa)
        jo = self._paciente("Jó Todas Desliga")
        self.Vinculo.with_user(self.recepcao).with_company(self.desliga).create(
            self._linha("todas", paciente_id=jo.id))
        lia = self._paciente("Lia Todas Liga")
        with self.assertRaises(ValidationError):
            self.Vinculo.with_user(self.recepcao).with_company(self.liga).create(
                self._linha("todas", paciente_id=lia.id))
        # ... e a empresa do paciente vem antes da ativa
        mel = self._paciente("Mel Todas Paciente Desliga", company_id=self.desliga.id)
        self.Vinculo.with_user(self.recepcao).with_company(self.liga).create(
            self._linha("todas", paciente_id=mel.id))

    def test_texto_invalido_recusado_nas_duas_posicoes(self):
        for chave in ("desliga", "liga"):
            for valor, mensagem in (("Maria 2", "não pode ter números"), ("- .", "Confira"),
                                    ("Maria\x00Silva", "Confira")):
                with self.subTest(chave=chave, valor=valor), \
                        self.assertRaisesRegex(ValidationError, mensagem):
                    self.env["res.partner"].with_user(self.recepcao).create({
                        "name": "Nina Texto %s" % chave, "is_paciente": True,
                        "data_nascimento": NASCIMENTO_ADULTO,
                        "gz_nome_mae": valor, "gz_nome_pai": PAI,
                        "convenio_ids": [Command.create(self._linha(chave))]})
        olga = self._paciente("Olga Invisível", gz_nome_mae="Maria\u202e Silva")
        self.assertEqual(olga.gz_nome_mae, "Maria Silva")

    def test_aguardando_continua_so_do_sistema_com_a_chave_desligada(self):
        p = self._paciente("Paulo Aguardando")
        with self.assertRaisesRegex(ValidationError, "Aguardando aprovação"):
            self.Vinculo.with_user(self.recepcao).create(
                self._linha("desliga", paciente_id=p.id, ativo=False, aguardando_aprovacao=True))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1Edicao(TransactionCase, _Jornada):
    """A alteração do pedido segue a chave da unidade DO PEDIDO."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_alteracao_segue_a_chave_da_unidade_do_pedido(self):
        adesao = self._enviado(pessoas=[_com_filiacao("Ana Souza Lima")])
        linha = adesao.dependente_ids
        self.assertEqual(adesao._gz_empresa(), self.unidade)
        sem_pai = dict(_com_filiacao("Ana Souza Lima", pai=""), id=linha.id)
        r = adesao._gz_salvar_edicao([sem_pai], aceite=True)
        self.assertTrue(r["mudou"], r)
        self.assertEqual((linha.nome_mae, linha.nome_pai), (MAE, False))
        self.assertFalse(linha.partner_id.gz_nome_pai, "o cadastro acompanha a correção")
        self.assertIn("Não informado", _ficha_do_dependente(
            adesao._gz_termos().filtered(lambda c: c.estado != "cancelado")[-1:]
            .anexos_renderizados, "Ana Souza Lima"))
        self.assertFalse(adesao._gz_info_edicao()["filiacao_obrigatoria"])
        # a chave ligada em OUTRA empresa (a ativa) não vale para este pedido
        self.env.company.gz_filiacao_obrigatoria = True
        self.assertNotEqual(self.env.company, self.unidade)
        self.assertFalse(adesao._gz_info_edicao()["filiacao_obrigatoria"])
        r = adesao._gz_salvar_edicao([dict(sem_pai, nome_mae="")], aceite=True)
        self.assertTrue(r["mudou"], r)
        self.assertFalse(linha.nome_mae)
        # ligada na unidade do pedido: como hoje
        self.unidade.gz_filiacao_obrigatoria = True
        self.assertTrue(adesao._gz_info_edicao()["filiacao_obrigatoria"])
        with self.assertRaisesRegex(UserError, "Informe o nome do pai de Ana Souza Lima"):
            adesao._gz_salvar_edicao([dict(sem_pai, nome_mae="Outra Mãe Souza")], aceite=True)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fl1")
class TestFl1Pagina(HttpCase, _Jornada):
    """Pelas rotas públicas (o caminho do snippet)."""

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

    def _ate_o_codigo(self):
        self.assertTrue(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                  convenio_id=self.coop.id)["ok"])
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        r = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(r["ok"], r)
        return r

    def test_desligada_site_aceita_sem_os_nomes_e_o_termo_sai_nao_informado(self):
        self._ate_o_codigo()
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_sem_filiacao("Ana Souza Lima"),
                                   _com_filiacao("Beto Souza Lima", pai="  ")])
        self.assertTrue(r["ok"], r)
        self.env.invalidate_all()
        Partner = self.env["res.partner"].with_context(active_test=False)
        ana = Partner.search([("name", "=", "Ana Souza Lima")])
        beto = Partner.search([("name", "=", "Beto Souza Lima")])
        self.assertTrue(ana and beto)
        self.assertFalse(ana.gz_nome_mae or ana.gz_nome_pai)
        self.assertEqual((beto.gz_nome_mae, beto.gz_nome_pai), (MAE, False))
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", self.titular.id)], order="id desc", limit=1)
        anexo = adesao.contrato_id.anexos_renderizados
        ficha_ana = _ficha_do_dependente(anexo, "Ana Souza Lima")
        self.assertEqual(ficha_ana.count("Não informado"), 2, ficha_ana)
        ficha_beto = _ficha_do_dependente(anexo, "Beto Souza Lima")
        self.assertIn(MAE, ficha_beto)
        self.assertEqual(ficha_beto.count("Não informado"), 1, ficha_beto)

    def test_a_unidade_do_pedido_decide_e_a_pagina_recebe_so_o_booleano(self):
        # a chave ligada na empresa do SITE (e na ativa) não vale: decide a unidade do pedido
        self.env["website"].search([]).company_id.write({"gz_filiacao_obrigatoria": True})
        self.env.company.gz_filiacao_obrigatoria = True
        self.assertFalse(self.unidade.gz_filiacao_obrigatoria)
        r = self._ate_o_codigo()
        self.assertIs(r["filiacao_obrigatoria"], False, "a página recebe só o booleano")
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_sem_filiacao("Ana Souza Lima")])
        self.assertTrue(r["ok"], r)

    def test_desligada_o_texto_invalido_continua_recusado(self):
        self._ate_o_codigo()
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_com_filiacao("Ana Souza Lima", mae="Maria 2", pai="")])
        self.assertFalse(r["ok"], r)
        self.assertIn("O nome da mãe de Ana Souza Lima não pode ter números", r["erro"])
        self.env.invalidate_all()
        self.assertFalse(self.env["res.partner"].with_context(active_test=False).search(
            [("name", "=", "Ana Souza Lima")]), "nada foi gravado")

    def test_ligada_na_unidade_do_pedido_como_hoje(self):
        self.unidade.gz_filiacao_obrigatoria = True
        r = self._ate_o_codigo()
        self.assertIs(r["filiacao_obrigatoria"], True)
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_com_filiacao("Ana Souza Lima", pai="  ")])
        self.assertFalse(r["ok"], r)
        self.assertIn("Informe o nome do pai de Ana Souza Lima", r["erro"])
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_com_filiacao("Ana Souza Lima")])
        self.assertTrue(r["ok"], r)
