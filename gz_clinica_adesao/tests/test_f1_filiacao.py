# -*- coding: utf-8 -*-
"""FF1 (19/10/2026, entrega 1910b): nome da mãe e nome do pai do dependente no autoatendimento.

Pedido do dono: "precisamos captar também as informações adicionais do dependente: Nome do Pai,
Nome da Mãe [...] ajustar o snippet de cadastro eletrônico para coletar essas informações [...]
Essa informação precisa sair impressa também no PDF do contrato". Decisão do dono (14h40): os DOIS
são obrigatórios para todo dependente novo — cadastro, inclusão e alteração do pedido —, sem caixa
"não declarado"; dependente antigo não é bloqueado.

* a regra no SERVIDOR (`_gz_validar`): os dois, aparados, sem números, até 120 letras;
* a página (rotas públicas): o envio sem o nome do pai é recusado sem gravar nada; com os dois, o
  cadastro do dependente nasce com eles e o Anexo I do termo os imprime;
* a alteração do pedido mostra os dois depois do código, exige os dois (também na linha antiga) e
  leva a correção ao cadastro e ao termo refeito;
* a conferência os mostra (só leitura); na aprovação, o cadastro que já existia é COMPLETADO (o que
  ele já tem não é sobrescrito); a família que recomeça leva os nomes digitados agora;
* LGPD (decisão 8): nada dos dois nomes no histórico, no CRM, no WhatsApp nem na resposta pública.

Vermelhos contra `entrega-1910a`: os campos não existiam e o envio sem os dois passava.
Rodar: --test-tags gz_up_ff1
"""
import json
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from ..models.adesao import so_digitos
from .test_adesao import CPF_TITULAR
from .test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .test_jornada import NAVEGADOR, _Jornada, _pessoa
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

MAE, PAI = "Rosália Aparecida Vieira", "Joaquim Baltazar Vieira"
ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")


def ligar_filiacao_obrigatoria(env):
    """FL1 (20/10/2026): os dois nomes passaram a ser opcionais, salvo na unidade que liga "Nome dos
    pais obrigatório". Os testes da 1910b conferem o comportamento com a chave LIGADA (em todas as
    empresas que existem, como a produção de hoje): `test_fl1_filiacao_opcional` confere a desligada."""
    env["res.company"].sudo().search([]).write({"gz_filiacao_obrigatoria": True})


def _com_filiacao(nome, mae=MAE, pai=PAI, **extra):
    return dict(_pessoa(nome), nome_mae=mae, nome_pai=pai, **extra)


def _sem_filiacao(nome, **extra):
    """A linha como a página mandava antes da mudança (sem os dois nomes)."""
    dados = {k: v for k, v in _pessoa(nome).items() if k not in ("nome_mae", "nome_pai")}
    return dict(dados, **extra)


def _ficha_do_dependente(html, nome):
    """O texto da ficha "DEPENDENTE n" de `nome` no Anexo I (a tabela que tem o nome)."""
    raiz = etree.fromstring("<div>%s</div>" % (html or ""), etree.HTMLParser())
    for tabela in raiz.iter("table"):
        texto = " | ".join(" ".join(t.split()) for t in tabela.itertext() if t.strip())
        if nome in texto and "DEPENDENTE" in texto:
            return texto
    return ""


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff1")
class TestF1Validar(TransactionCase):
    """A regra do servidor: o JS só ajuda."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Linha = self.env["gz.clinica.adesao.dependente"]
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _dados(self, **extra):
        return dict({"nome": "Ana  Lima", "data_nascimento": "2015-01-01", "parentesco": "filho"},
                    **extra)

    def test_os_dois_nomes_sao_obrigatorios(self):
        for extra, mensagem in (
                ({"nome_pai": PAI}, "Informe o nome da mãe de Ana Lima"),
                ({"nome_mae": MAE}, "Informe o nome do pai de Ana Lima"),
                ({"nome_mae": MAE, "nome_pai": "   "}, "Informe o nome do pai de Ana Lima"),
                ({}, "Informe o nome da mãe de Ana Lima")):
            vals, erro = self.Linha._gz_validar(self._dados(**extra))
            self.assertIsNone(vals, extra)
            self.assertIn(mensagem, erro or "")
        vals, erro = self.Linha._gz_validar(self._dados(nome_mae="  Rosália   Aparecida Vieira ",
                                                        nome_pai="Não declarado"))
        self.assertFalse(erro)
        self.assertEqual((vals["nome_mae"], vals["nome_pai"]), (MAE, "Não declarado"))

    def test_mesmas_regras_de_texto_dos_outros_nomes(self):
        for extra, mensagem in (
                ({"nome_mae": "Maria 2", "nome_pai": PAI},
                 "O nome da mãe de Ana Lima não pode ter números"),
                ({"nome_mae": MAE, "nome_pai": "José " + "Silva " * 25},
                 "O nome do pai de Ana Lima passa de 120 letras"),
                ({"nome_mae": MAE, "nome_pai": "- ."}, "Confira o nome do pai de Ana Lima")):
            vals, erro = self.Linha._gz_validar(self._dados(**extra))
            self.assertIsNone(vals)
            self.assertIn(mensagem, erro or "")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff1")
class TestF1Jornada(TransactionCase, _Jornada):
    """Do pedido ao cadastro e ao Anexo I, com o termo REAL (o `gz_sign` gera e põe em assinatura)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _textos_fora_do_contrato(self, adesao):
        """Tudo o que NÃO é cadastro, conferência nem contrato: histórico do pedido e do cadastro,
        CRM e as mensagens de WhatsApp."""
        pessoas = adesao.dependente_ids.partner_id
        mensagens = (adesao.message_ids | pessoas.message_ids).sudo()
        textos = [str(m.body or "") + str(m.subject or "") for m in mensagens]
        textos += ["%s %s" % (t.old_value_char, t.new_value_char)
                   for t in mensagens.tracking_value_ids]
        textos += [str(adesao.motivo_pendencia or "")]
        if "lead_id" in adesao._fields and adesao.lead_id:
            lead = adesao.lead_id.sudo()
            textos += [str(lead.description or ""), lead.name or ""]
            textos += [str(m.body or "") for m in lead.message_ids]
        textos += [e["texto"] for e in self.envios]
        textos += [str(e.texto or "") for e in adesao.sudo().envio_ids if "texto" in e._fields]
        return " ".join(textos)

    def test_do_pedido_ao_cadastro_e_ao_anexo(self):
        adesao = self._enviado(pessoas=[_com_filiacao("Ana Souza Lima")])
        linha = adesao.dependente_ids
        self.assertEqual((linha.nome_mae, linha.nome_pai), (MAE, PAI))
        self.assertEqual(linha.situacao, "aguardando")
        pessoa = linha.partner_id
        self.assertEqual((pessoa.gz_nome_mae, pessoa.gz_nome_pai), (MAE, PAI),
                         "o cadastro nasce com os dois, no mesmo momento que o resto")
        ficha = _ficha_do_dependente(adesao.contrato_id.anexos_renderizados, "Ana Souza Lima")
        self.assertTrue(ficha, adesao.contrato_id.anexos_renderizados)
        ordem = [ficha.index(t) for t in ("Data de nascimento", "Nome da mãe", MAE, "Nome do pai",
                                          PAI, "Data de inclusão")]
        self.assertEqual(ordem, sorted(ordem), ficha)
        self._rodar()
        self.assertTrue(self._ao_titular(), "a mensagem ao titular saiu (e é conferida abaixo)")
        fora = self._textos_fora_do_contrato(adesao)
        for nome in ("Rosália", "Baltazar"):
            self.assertNotIn(nome, fora, "decisão 8: fora do histórico, CRM e WhatsApp")

    def test_alteracao_mostra_depois_do_codigo_exige_os_dois_e_refaz_o_termo(self):
        adesao = self._enviado(pessoas=[_com_filiacao("Ana Souza Lima")])
        linha = adesao.dependente_ids
        [na_pagina] = adesao._gz_info_edicao()["pedidos"]
        self.assertEqual((na_pagina["nome_mae"], na_pagina["nome_pai"]), (MAE, PAI))
        corrigido = dict(_com_filiacao("Ana Souza Lima", mae="Rosália Aparecida Vieira Souza"),
                         id=linha.id)
        sem_pai = dict(corrigido, nome_pai="")
        with self.assertRaisesRegex(UserError, "Informe o nome do pai de Ana Souza Lima"):
            adesao._gz_salvar_edicao([sem_pai], aceite=True)
        self.assertEqual(linha.nome_mae, MAE, "nada gravado")
        r = adesao._gz_salvar_edicao([corrigido], aceite=True)
        self.assertTrue(r["mudou"], r)
        self.assertEqual(linha.nome_mae, "Rosália Aparecida Vieira Souza")
        self.assertEqual(linha.partner_id.gz_nome_mae, "Rosália Aparecida Vieira Souza",
                         "o cadastro que a linha criou acompanha")
        termo = adesao._gz_termos().filtered(lambda c: c.estado != "cancelado")
        self.assertIn("Rosália Aparecida Vieira Souza", str(termo[-1:].anexos_renderizados),
                      "o termo refeito sai com o nome corrigido")
        nota = " ".join(str(m.body) for m in adesao.message_ids)
        self.assertIn("nome da mãe", nota, "o histórico diz O QUE mudou...")
        self.assertNotIn("Rosália", nota, "...nunca o valor (decisão 8)")

    def test_pedido_de_antes_completa_ao_alterar(self):
        """Pedido enviado antes da mudança (linha sem os dois): segue como está; ao ALTERAR, os dois
        passam a ser pedidos também para quem já estava nele."""
        adesao = self._enviado(pessoas=[_sem_filiacao("Ana Souza Lima")])
        linha = adesao.dependente_ids
        self.assertFalse(linha.nome_mae)
        self.assertIn("Não informado", _ficha_do_dependente(
            adesao.contrato_id.anexos_renderizados, "Ana Souza Lima"))
        with self.assertRaisesRegex(UserError, "Informe o nome da mãe de Ana Souza Lima"):
            adesao._gz_salvar_edicao([_sem_filiacao("Ana Souza Lima", id=linha.id)],
                                     aceite=True)
        adesao._gz_salvar_edicao([dict(_com_filiacao("Ana Souza Lima"), id=linha.id)], aceite=True)
        self.assertEqual((linha.partner_id.gz_nome_mae, linha.partner_id.gz_nome_pai), (MAE, PAI))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff1")
class TestF1Pagina(HttpCase, _Jornada):
    """Pelas rotas públicas da página (o caminho do snippet)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.opener.headers["User-Agent"] = NAVEGADOR
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()["result"]

    def test_envio_sem_o_pai_e_recusado_no_servidor(self):
        self.assertTrue(self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR,
                                  convenio_id=self.coop.id)["ok"])
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        self.assertTrue(self._rpc("/adesao/api/codigo", codigo=self._codigo())["ok"])
        Partner = self.env["res.partner"].with_context(active_test=False)
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_com_filiacao("Ana Souza Lima", pai="  ")])
        self.assertFalse(r["ok"], r)
        self.assertIn("Informe o nome do pai de Ana Souza Lima", r["erro"])
        self.env.invalidate_all()
        self.assertFalse(Partner.search([("name", "=", "Ana Souza Lima")]), "nada foi gravado")
        self.assertFalse(self.env["gz.clinica.adesao.dependente"].sudo().search(
            [("nome", "=", "Ana Souza Lima")]))
        r = self._rpc("/adesao/api/enviar", aceite=True,
                      dependentes=[_com_filiacao("Ana Souza Lima")])
        self.assertTrue(r["ok"], r)
        self.assertNotIn("Rosália", json.dumps(r, ensure_ascii=False),
                         "a tela final não repete os nomes")
        self.env.invalidate_all()
        pessoa = Partner.search([("name", "=", "Ana Souza Lima")])
        self.assertEqual((pessoa.gz_nome_mae, pessoa.gz_nome_pai), (MAE, PAI))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff1")
class TestF1Conferencia(GzClinicaTestCase, _Cenario):
    """A conferência mostra os dois; a aprovação completa o cadastro que já existia."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def test_a_conferencia_mostra_os_dois_so_leitura(self):
        arch = self.env["gz.clinica.adesao"].with_user(self.sec_a).get_views(
            [(False, "form")])["views"]["form"]["arch"]
        raiz = etree.fromstring(arch)
        [lista] = raiz.xpath("//field[@name='dependente_ids']")
        self.assertEqual(lista.get("readonly"), "1")
        colunas = [c.get("name") for c in lista.xpath("./list/field")]
        self.assertLess(colunas.index("data_nascimento"), colunas.index("nome_mae"))
        self.assertLess(colunas.index("nome_mae"), colunas.index("nome_pai"))

    def test_ja_na_familia_completa_so_o_que_falta(self):
        """O dependente que já tinha cadastro (pelo CPF: "Conferir na recepção") e que a recepção
        ligou à família: na aprovação, a mãe do pedido entra (o cadastro não tinha); o pai do
        cadastro fica (não é sobrescrito pelo que veio do site)."""
        hoje = fields.Date.context_today(self.env["res.partner"])
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        outro = self.env["res.partner"].create({
            "name": "Otávio Outra Família", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712348902"),
            "phone": "+55 48 99908-0902"})
        Vinculo.create({"paciente_id": outro.id, "convenio_id": self.coop_a.id,
                        "numero_identificacao": "UC-FF1-OUTRA",
                        "data_adesao": hoje - relativedelta(months=3)})
        davi = self.env["res.partner"].create({
            "name": "Davi Filiação Lima", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712348901"),
            "gz_nome_pai": "Pai Do Cadastro Lima"})
        Vinculo.create({"paciente_id": davi.id, "convenio_id": self.coop_a.id,
                        "tipo_titularidade": "dependente", "titular_id": outro.id,
                        "numero_identificacao": "UC-FF1-OUTRA"})
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bruna Filiação Lima"])
        self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": "Davi Filiação Lima", "cpf": so_digitos(davi.vat),
            "data_nascimento": fields.Date.today().replace(year=2014), "parentesco": "filho",
            "nome_mae": MAE, "nome_pai": "Pai Do Pedido Lima", "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere antes de ligar à "
                      "família."})
        Vinculo.search([("paciente_id", "=", davi.id)]).write({"titular_id": self.titular_a.id})
        self.assertFalse(davi.gz_nome_mae, "antes da aprovação o cadastro não muda")
        pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(davi.gz_nome_mae, MAE)
        self.assertEqual(davi.gz_nome_pai, "Pai Do Cadastro Lima")
        notas = " ".join(str(m.body) for m in pedido.message_ids | davi.message_ids)
        self.assertNotIn("Rosália", notas)

    def test_familia_que_recomeca_leva_os_nomes_digitados_agora(self):
        primeiro = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Gina Filiação Filha"])
        gina = primeiro.dependente_ids.partner_id
        cpf = so_digitos(primeiro.dependente_ids.cpf)
        self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
            "adesao_id": primeiro.id, "acao": "cancelar", "avisar": False,
            "motivo": "Trocou de celular, vai refazer pelo site."}).action_recusar()
        self.assertFalse(gina.active)
        segundo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, estado="identificada")
        with patch(ENVIAR_TERMO, return_value=None):
            segundo._gz_incluir([{
                "nome": "Gina Filiação Filha", "cpf": cpf, "data_nascimento": "2010-10-10",
                "parentesco": "filho", "sexo": "F", "telefone": False, "email": False,
                "foto": False, "nome_mae": MAE, "nome_pai": PAI}])
        linha = segundo.dependente_ids
        self.assertEqual(linha.partner_id, gina, "o MESMO cadastro, desarquivado")
        self.assertEqual((gina.gz_nome_mae, gina.gz_nome_pai), (MAE, PAI))
