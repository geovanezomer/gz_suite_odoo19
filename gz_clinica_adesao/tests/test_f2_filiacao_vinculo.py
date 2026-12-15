# -*- coding: utf-8 -*-
"""FF2 (19/10/2026, entrega 1910b): correções da auditoria funcional da filiação (f1).

* **F1-B3** — "Conferir na recepção": a pessoa já era paciente e a família digitou os dois nomes no
  pedido (aba Dependentes), mas a recusa do balcão não dizia isso e a recepção redigitava às cegas.
  A recusa passa a citar o pedido ABERTO (sem repetir os valores) — só o que o usuário vê (as regras
  por empresa do pedido); sem pedido, a mensagem de sempre. O cadastro não muda antes da aprovação.
* **F1-B1** (do lado do autoatendimento) — a trava do vínculo não barra a APROVAÇÃO: o pedido de
  antes da 1910b (linha sem os nomes, assinado, na conferência) continua aprovável.
* **G1-B2** (auditoria de segurança da 1910b, `t_12`) — a rota pública aceitava, como filiação, não
  texto (dicionário/lista viravam "{'a': …}"/"['…']" no cadastro e no Anexo I), os invisíveis (os
  preenchedores do hangul contam como letra; U+202E) e o controle (NUL: erro 500, como no nome do
  dependente, que também dava 500 com lista). Agora: não-texto → "Confira o nome da mãe de X.";
  invisíveis fora antes de contar as letras; controle recusado sem 500 — a limpeza do `gz_clinica`
  (uma só) também no nome do dependente.
* **OBS-1** — usuário só da "Recepção" ou "Administrador da Clínica" (sem Site › Editor e Designer)
  não salvava paciente NOVO pela ficha: "Failed to write field res.partner.gz_adesao_pagina_ids". O
  cliente web manda, ao criar, todos os campos da tela — many2many vazio como `[]` (`record.js`,
  `_getChanges`) —, e o ORM confere a leitura do modelo de destino mesmo sem página nenhuma
  (`fields_relational.py`, `Many2many.write_real`: `check_access('read')` de `website.page`, ACL só
  do designer). O campo é do site: na ficha só para o designer; e não se copia ao duplicar
  (`copy_data` gravava o mesmo `[]`).

Vermelhos contra `g1`: a recusa sem o pedido, a ficha nova da recepção e do administrador da
clínica (AccessError), o "Duplicar" da recepção (AccessError), e o texto da filiação e do nome
(não-texto, invisíveis e controle aceitos; NUL e lista com erro 500 pela rota).
Rodar: --test-tags gz_up_ff2
"""
import json

from lxml import etree

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from ..models.adesao import so_digitos
from .test_adesao import CPF_TITULAR
from .test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .test_f1_filiacao import ligar_filiacao_obrigatoria
from .test_jornada import NAVEGADOR, _Jornada, _pessoa
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

MAE, PAI = "Rosália Aparecida Vieira", "Joaquim Baltazar Vieira"
SEMPRE = "(por exemplo, \"Não declarado\")."


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff2")
class TestF2FiliacaoNaConferencia(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _paciente(self, nome, base):
        return self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO,
                                               "vat": _cpf(base)})

    def _em_conferencia(self, pedido, pessoa, **extra):
        """A linha como o envio deixa quando o CPF já tem cadastro: "Conferir na recepção", sem
        vínculo — com os dois nomes que a família digitou (pedido da 1910b)."""
        return self.env["gz.clinica.adesao.dependente"].sudo().create(dict({
            "adesao_id": pedido.id, "nome": pessoa.name, "cpf": so_digitos(pessoa.vat),
            "data_nascimento": fields.Date.today().replace(year=2015), "parentesco": "filho",
            "nome_mae": MAE, "nome_pai": PAI, "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere antes de ligar à "
                      "família."}, **extra))

    def _recusa_do_balcao(self, pessoa, usuario=None):
        """A recepção liga a pessoa à família da Marina A pela ficha (aba Convênio) sem os nomes."""
        with self.assertRaises(ValidationError) as erro:
            pessoa.with_user(usuario or self.recep_a).write({"convenio_ids": [Command.create({
                "convenio_id": self.coop_a.id, "tipo_titularidade": "dependente",
                "titular_id": self.titular_a.id, "numero_identificacao": "UC-AD2G-A"})]})
        return str(erro.exception)

    # ── F1-B3 ─────────────────────────────────────────────────────────────────
    def test_recusa_do_balcao_cita_o_pedido_aberto(self):
        """O cenário do auditor (Bia): o pedido em "Conferir na recepção" tem os dois nomes; a
        recusa diz onde estão — sem os valores — e o cadastro continua igual."""
        bia = self._paciente("Bia Já Cadastrada", "712352001")
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bruna Irmã Lima"])
        self._em_conferencia(pedido, bia)
        texto = self._recusa_do_balcao(bia)
        self.assertIn("Para incluir Bia Já Cadastrada como dependente", texto)
        self.assertIn("falta: nome da mãe e nome do pai", texto)
        self.assertTrue(texto.endswith(
            "A família informou os dois nomes no pedido %s, aba Dependentes." % pedido.name), texto)
        self.assertNotIn("Rosália", texto)
        self.assertNotIn("Joaquim", texto)
        self.assertFalse(bia.gz_nome_mae, "o cadastro só muda na aprovação (decisão 4 da f1)")
        self.assertFalse(self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", bia.id)]))

    def test_sem_pedido_aberto_a_mensagem_de_sempre(self):
        """Sem pedido; pedido de OUTRA unidade (a recepção da A não o vê); linha sem os nomes (pedido
        de antes da 1910b); pedido encerrado — a recusa de sempre, sem citar pedido."""
        caio = self._paciente("Caio Sem Pedido", "712352002")
        texto = self._recusa_do_balcao(caio)
        self.assertTrue(texto.endswith(SEMPRE), texto)
        self.assertNotIn("pedido", texto)

        dora = self._paciente("Dora Outra Unidade", "712352003")
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Eva Filha Lima"])
        self._em_conferencia(pedido_b, dora)
        self.assertTrue(self._recusa_do_balcao(dora).endswith(SEMPRE))
        recep_ab = new_test_user(
            self.env, login="ff2_recepcao_ab", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=self.emp_a.id, company_ids=[(6, 0, (self.emp_a | self.emp_b).ids)])
        self.assertIn("no pedido %s, aba Dependentes" % pedido_b.name,
                      self._recusa_do_balcao(dora, recep_ab), "quem tem a unidade B vê o pedido")

        ivo = self._paciente("Ivo Pedido Antigo", "712352004")
        antigo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Gil Filho Lima"])
        self._em_conferencia(antigo, ivo, nome_mae=False, nome_pai=False)
        self.assertTrue(self._recusa_do_balcao(ivo).endswith(SEMPRE))

        lia = self._paciente("Lia Pedido Encerrado", "712352005")
        encerrado = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Leo Filho Lima"])
        self._em_conferencia(encerrado, lia)
        encerrado.sudo().write({"estado": "cancelada"})
        self.assertTrue(self._recusa_do_balcao(lia).endswith(SEMPRE))

    # ── F1-B1: a aprovação do pedido de antes ─────────────────────────────────
    def test_aprovacao_de_pedido_de_antes_sem_os_nomes(self):
        """O pedido de antes da 1910b (linha sem os nomes, termo assinado, na conferência): aprovar
        ativa o dependente — "os já assinados ficam como estão"."""
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Pietra Antes Lima"],
                              termo="assinado")
        self.assertFalse(pedido.dependente_ids.nome_mae)
        vinculo = pedido.vinculo_ids
        self.assertTrue(vinculo.aguardando_aprovacao)
        pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertFalse(vinculo.paciente_id.gz_nome_mae)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff2")
class TestF2FichaSemSite(GzClinicaTestCase):
    """OBS-1: a ficha do contato para quem não configura o site."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.recepcao = new_test_user(cls.env, login="ff2_ficha_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.administrador = new_test_user(
            cls.env, login="ff2_ficha_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.designer = new_test_user(
            cls.env, login="ff2_ficha_designer",
            groups="base.group_user,gz_clinica.group_recepcao,website.group_website_designer")
        cls.pagina = cls.env["website.page"].search([], limit=1) or cls.env["website.page"].create({
            "name": "Página FF2", "url": "/ff2-convenio", "type": "qweb",
            "key": "gz_clinica_adesao.ff2_pagina", "arch": "<t t-name='ff2_pagina'><div/></t>"})

    def _ficha(self, usuario):
        """A ficha como o cliente a recebe: o `arch` já sem o que o grupo do usuário não vê
        (`ir.ui.view._postprocess_access_rights`). A lista `models.fields` do `get_views` vem do
        cache da view, igual para todos — o cliente só manda os campos do `arch`."""
        return self.env["res.partner"].with_user(usuario).get_views(
            [(False, "form")])["views"]["form"]["arch"]

    def _salvar_novo_pela_ficha(self, usuario, nome):
        """O que o cliente web manda ao salvar um registro NOVO (`record.js`, `_getChanges`): todos
        os campos da tela — o many2many vazio como `[]` (o que não é só leitura)."""
        Partner = self.env["res.partner"]
        vals = {}
        for no in etree.fromstring(self._ficha(usuario)).xpath("//field[not(ancestor::field)]"):
            campo = Partner._fields.get(no.get("name"))
            if (campo and campo.type == "many2many" and not campo.readonly
                    and no.get("readonly") not in ("1", "True")):
                vals[campo.name] = []
        vals.update(name=nome, is_paciente=True)
        [gravado] = self.env["res.partner"].with_user(usuario).web_save(vals, {"display_name": {}})
        return self.env["res.partner"].browse(gravado["id"])

    def test_recepcao_e_administrador_salvam_paciente_novo(self):
        for usuario in (self.recepcao, self.administrador):
            with self.subTest(usuario=usuario.login):
                paciente = self._salvar_novo_pela_ficha(usuario, "Paciente Novo %s" % usuario.login)
                self.assertTrue(paciente.is_paciente)
                arch = self._ficha(usuario)
                self.assertNotIn('name="gz_adesao_pagina_ids"', arch, "campo do site, fora da ficha")

    def test_recepcao_duplica_contato(self):
        contato = self.env["res.partner"].create({"name": "Contato Para Duplicar FF2"})
        copia = contato.with_user(self.recepcao).copy()
        self.assertNotEqual(copia, contato)
        convenio = self.env["res.partner"].create({
            "name": "Convênio Com Página FF2", "is_company": True, "is_convenio": True,
            "gz_adesao_pagina_ids": [Command.set(self.pagina.ids)]})
        self.assertFalse(convenio.copy().gz_adesao_pagina_ids,
                         "a página fixa de um convênio não passa a outro por cópia")

    def test_designer_ve_e_grava_o_campo(self):
        arch = self._ficha(self.designer)
        self.assertIn('name="gz_adesao_pagina_ids"', arch)
        convenio = self.env["res.partner"].create({
            "name": "Convênio Do Site FF2", "is_company": True, "is_convenio": True})
        convenio.with_user(self.designer).web_save(
            {"gz_adesao_pagina_ids": [Command.set(self.pagina.ids)]}, {"display_name": {}})
        self.assertEqual(convenio.gz_adesao_pagina_ids, self.pagina)
        self.assertTrue(self._salvar_novo_pela_ficha(self.designer, "Paciente Do Designer FF2"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff2")
class TestF2TextoNaRota(TransactionCase):
    """G1-B2: a regra do servidor da página (`_gz_validar`, chamada pelo envio e pela alteração)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Linha = self.env["gz.clinica.adesao.dependente"]
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _validar(self, **extra):
        return self.Linha._gz_validar(dict({
            "nome": "Ana  Lima", "data_nascimento": "2015-01-01", "parentesco": "filho",
            "nome_mae": MAE, "nome_pai": PAI}, **extra))

    def test_nao_texto_e_recusado_com_a_frase_de_sempre(self):
        for valor in ({"x": "Maria Silva"}, ["Maria Silva"], ["Maria", "Silva"], True, 7):
            with self.subTest(valor=valor):
                vals, erro = self._validar(nome_mae=valor)
                self.assertIsNone(vals)
                self.assertEqual(erro, "Confira o nome da mãe de Ana Lima.")
                vals, erro = self._validar(nome_pai=valor)
                self.assertEqual(erro, "Confira o nome do pai de Ana Lima.")

    def test_invisiveis_nao_contam_como_letra(self):
        for valor in ("\u3164\u3164\u3164", "\uffa0\uffa0\uffa0", "\u115f\u1160\u3164\u2800"):
            with self.subTest(valor=valor):
                vals, erro = self._validar(nome_mae=valor)
                self.assertIsNone(vals)
                self.assertIn("Informe o nome da mãe de Ana Lima", erro)
        vals, erro = self._validar(nome_mae="\u202eMaria\u200b Silva", nome_pai="\u202e\u202e\u202eabc")
        self.assertFalse(erro)
        self.assertEqual((vals["nome_mae"], vals["nome_pai"]), ("Maria Silva", "abc"),
                         "o bidi e a largura zero não chegam ao cadastro nem ao Anexo I")

    def test_controle_e_recusado(self):
        for valor in ("Maria\x00Silva", "Maria\x07Silva"):
            with self.subTest(valor=repr(valor)):
                vals, erro = self._validar(nome_pai=valor)
                self.assertIsNone(vals)
                self.assertEqual(erro, "Confira o nome do pai de Ana Lima.")

    def test_nome_do_dependente_pela_mesma_limpeza(self):
        for valor in (["Ana", "Lima"], {"n": "Ana Lima"}, "Ana\x00Lima Souza", "\u3164\u3164 \u3164\u3164\u3164"):
            with self.subTest(valor=repr(valor)):
                vals, erro = self._validar(nome=valor)
                self.assertIsNone(vals)
                self.assertEqual(erro, "Informe o nome completo do dependente.")
        vals, erro = self._validar(nome="\u202eAna\u200b  Lima")
        self.assertFalse(erro)
        self.assertEqual(vals["nome"], "Ana Lima")

    def test_nome_normal_com_acento_continua_passando(self):
        vals, erro = self._validar(nome="João  Conceição Ávila", nome_mae="  Maria D'Ávila Ñúñez ",
                                   nome_pai="Não declarado")
        self.assertFalse(erro)
        self.assertEqual((vals["nome"], vals["nome_mae"], vals["nome_pai"]),
                         ("João Conceição Ávila", "Maria D'Ávila Ñúñez", "Não declarado"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff2")
class TestF2TextoPelaPagina(HttpCase, _Jornada):
    """G1-B2 pela rota pública do envio (o caminho do auditor): sem erro 500, nada gravado."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.opener.headers["User-Agent"] = NAVEGADOR
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _rpc(self, url, **params):
        """A resposta JSON-RPC inteira: um erro 500 do servidor vem em "error", não em "result"."""
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()

    def test_envio_com_nul_lista_e_dicionario_sem_erro_500(self):
        for url, params in (("/adesao/api/identificar", {"cpf": CPF_TITULAR,
                                                          "convenio_id": self.coop.id}),
                            ("/adesao/api/celular", {"email": "titular.fw2@example.com"})):
            self.assertTrue(self._rpc(url, **params)["result"]["ok"], url)
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["result"]["ok"])
        Partner = self.env["res.partner"].with_context(active_test=False)
        for dependente, mensagem in (
                (dict(_pessoa("Ana Souza Lima"), nome_mae="Maria\x00Silva"),
                 "Confira o nome da mãe de Ana Souza Lima."),
                (dict(_pessoa("Ana Souza Lima"), nome_pai={"a": "Maria Silva"}),
                 "Confira o nome do pai de Ana Souza Lima."),
                (dict(_pessoa("Ana Souza Lima"), nome_mae=["Maria", "Silva"]),
                 "Confira o nome da mãe de Ana Souza Lima."),
                (dict(_pessoa("Ana Souza Lima"), nome_mae="\u3164\u3164\u3164"),
                 "Informe o nome da mãe de Ana Souza Lima"),
                (dict(_pessoa("x"), nome="Bia\x00Souza Lima"), "Informe o nome completo"),
                (dict(_pessoa("x"), nome=["Bia", "Souza"]), "Informe o nome completo")):
            with self.subTest(dependente={k: repr(v) for k, v in dependente.items()
                                          if k in ("nome", "nome_mae", "nome_pai")}):
                resposta = self._rpc("/adesao/api/enviar", aceite=True, dependentes=[dependente])
                self.assertNotIn("error", resposta, "erro do servidor (500)")
                self.assertFalse(resposta["result"]["ok"])
                self.assertIn(mensagem, resposta["result"]["erro"])
        self.env.invalidate_all()
        self.assertFalse(Partner.search([("name", "=", "Ana Souza Lima")]), "nada foi gravado")
        self.assertFalse(self.env["gz.clinica.adesao.dependente"].sudo().search(
            [("nome", "in", ("Ana Souza Lima", "Bia Souza Lima"))]))
        resposta = self._rpc("/adesao/api/enviar", aceite=True,
                             dependentes=[dict(_pessoa("Ana Souza Lima"), nome_mae="Maria\u202e Silva")])
        self.assertTrue(resposta["result"]["ok"], resposta)
        self.env.invalidate_all()
        self.assertEqual(Partner.search([("name", "=", "Ana Souza Lima")]).gz_nome_mae, "Maria Silva")
