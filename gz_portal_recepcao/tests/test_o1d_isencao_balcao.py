# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 1, tarefa D — SEG-2 (D7 do dono: "isenção de multa só o
gestor"; desenho do dono de 24/11 15:34) na Gestão de Contratos ("Exclusão ou cancelamento").

A data do pedido de cancelamento é DECLARADA pela recepção ("O associado quer cancelar?", até 7 dias
para trás). Antes, se essa data caía nos 7 dias, o termo saía "sem multa" e o cancelamento concluía
sem passar pelo gestor. Agora, quando a isenção depende de uma data anterior a "agora − 1 h" (na
hora de gerar o termo a saída já tem multa):

* o TERMO traz as duas situações por escrito ("Pedido de cancelamento declarado em …, pelo …, a
  confirmar pela Convsul. Confirmada a data, a saída é sem multa. Não confirmada, vale a multa de
  R$ X, conforme a cláusula de permanência.");
* a data declarada fica como a data do pedido (e do efeito, se confirmada);
* o convênio cancela na assinatura, e NENHUMA fatura de multa sai antes do gestor decidir
  ("Data confirmada — sem multa" / "Não confirmada — cobrar a multa"); a recepção não decide;
* pedido pelo WhatsApp: o print da mensagem vai junto com o papel assinado (opcional).

A data de agora continua livre. E o C4 no balcão: a Gestão de Contratos chama `gz_cancelar_contrato`
em `sudo`, com o usuário da recepção — passa pela marca do servidor (`MARCA_ISENCAO`).

Vermelho contra o main 959b622: o termo com a data declarada saía isento e concluía sem o gestor.

Rodar: --test-tags gz_o1d
"""
import base64
import re
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, ATO, CSRF, jpeg, codigo_da_folha
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4

SAIDA = AREA + "/saida"
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"


@tagged("post_install", "-at_install", "gz_o1d", "gz_o1d_balcao", "gz_portal_recepcao")
class TestO1dIsencaoNoBalcao(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")

    # ── apoio (o mesmo caminho da página que a FR14 usa) ───────────────
    def _buscar(self, tipo, cpf):
        html = self.url_open(SAIDA).text
        csrf = CSRF.search(html).group(1)
        with mute_logger(*SILENCIO):
            return self.url_open(SAIDA, data={"csrf_token": csrf, "etapa": "buscar", "tipo": tipo,
                                              "cpf": cpf})

    def _salvar(self, motivo="nao_usa"):
        pagina = self._buscar("cancelamento", CPF_DIGITOS)
        self.assertEqual(pagina.status_code, 200, pagina.text[-800:])
        dados = {"csrf_token": CSRF.search(pagina.text).group(1),
                 "ato": ATO.search(pagina.text).group(1), "etapa": "salvar",
                 "tipo": "cancelamento", "cpf": CPF_DIGITOS, "motivo": motivo}
        with mute_logger(*SILENCIO):
            return pagina, self.url_open(SAIDA, data=dados, allow_redirects=False)

    def _termo(self, resposta):
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return self.env["gz.contrato"].sudo().browse(numero)

    def _anexar(self, termo, com_print=False):
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "codigo_folha": codigo_da_folha(termo)}
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        if com_print:
            arquivo["print_whatsapp"] = ("print.jpg", base64.b64decode(jpeg((90, 20, 20))),
                                         "image/jpeg")
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                                     allow_redirects=False)
        termo.invalidate_recordset()
        return resposta

    def _registrar_pedido(self, vinculo, momento, canal="telefone"):
        """O registro "O associado quer cancelar?" com a data que a recepção digitou."""
        return self.env["gz.recepcao.desistencia"].sudo().create({
            "empresa_id": self.unidade.id, "tipo": "desistencia", "data_pedido": momento,
            "canal": canal, "atendeu_nome": "Recepção", "vinculo_id": vinculo.id,
            "titular_id": vinculo.paciente_id.id, "titular_nome": vinculo.paciente_id.name})

    def _prazo_terminou_ontem(self):
        """Os 7 dias terminaram ONTEM (no dia da unidade): a data de 3 dias atrás cai dentro, a de
        agora, fora."""
        ontem = self.unidade._gz_hoje() - timedelta(days=1)
        self.patch(type(self.env["gz.recepcao.desistencia"]), "_gz_prazo",
                   lambda self, unidade, assinatura_em, adesao_em: ontem)

    def _multas(self, vinculo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "multa")

    def _espiar_faturas(self):
        """Toda fatura do convênio sai por `_gz_faturar` (o caminho de sempre; a base de teste não
        tem diário de vendas): o espião anota cada chamada (valor, descrição)."""
        chamadas = []
        Vinculo = type(self.env["gz.clinica.paciente.convenio"])

        def espiao(vinculo, valor, descricao):
            chamadas.append((valor, descricao))
            return False

        self.patch(Vinculo, "_gz_faturar", espiao)
        return chamadas

    def _gestor_abre_termos(self):
        self.gestor.sudo().write({"group_ids": [(4, self.env.ref(
            "gz_contratos.group_gz_contrato_user").id)]})

    def _cancelado_com_data_declarada(self, canal="telefone", com_print=False):
        """O termo gerado com a data declarada (3 dias atrás, dentro dos 7 que terminaram ontem) e
        anexado assinado. Devolve (vínculo, termo, declarado, multa de hoje, faturas antes)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        familia = self._familia(vinculo)
        self._prazo_terminou_ontem()
        declarado = fields.Datetime.now() - timedelta(days=3)
        self._registrar_pedido(vinculo, declarado, canal=canal)
        esperado, _meses = vinculo.gz_calcular_multa(self.unidade._gz_hoje())
        self.assertTrue(esperado, "o cenário precisa de multa na data de hoje")
        pagina, resposta = self._salvar()
        self.assertIn("A data é confirmada pelo gestor", pagina.text)
        termo = self._termo(resposta)
        # a data declarada é a data do pedido; a multa do termo é a de agora (se não confirmar)
        self.assertFalse(termo.gz_rc_saida_isenta)
        self.assertEqual(termo.gz_rc_saida_pedido_em, declarado)
        self.assertEqual(termo.gz_rc_saida_declarado_em, declarado)
        self.assertEqual(termo.gz_rc_saida_declarado_canal, canal)
        self.assertGreater(termo.gz_rc_saida_sem_confirmar_em, declarado)
        self.assertEqual(termo.data_efeito, termo._gz_rc_saida_data(),
                         "o efeito é a data declarada (se o gestor confirmar)")
        self.assertEqual(termo.gz_rc_saida_multa, esperado)
        # o termo traz as DUAS situações, com o valor
        corpo = str(termo.corpo_renderizado or "")
        self.assertIn("Pedido de cancelamento declarado em", corpo)
        self.assertIn("a confirmar pela Convsul", corpo)
        self.assertIn("Confirmada a data, a saída é sem multa", corpo)
        self.assertIn("Não confirmada, vale a multa de R$ %s" % (
            ("%.2f" % esperado).replace(".", ",")), corpo)
        self.assertIn("conforme a cláusula de permanência", corpo)
        faturas = self._espiar_faturas()
        resposta = self._anexar(termo, com_print=com_print)
        self.assertIn("aviso=saida_concluida", resposta.headers.get("Location", ""),
                      resposta.text[-1500:])
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo, "o convênio cancela na assinatura")
        self.assertFalse(any(familia.mapped("ativo")))
        self.assertEqual(termo.gz_rc_saida_multa_estado, "a_conferir")
        self.assertFalse(self._multas(vinculo))
        self.assertFalse(faturas, "nenhuma fatura antes do gestor")
        tarefa = termo.activity_ids.filtered(lambda a: a.user_id == self.gestor)
        self.assertEqual(len(tarefa), 1)
        self.assertIn("Data confirmada", str(tarefa.note))
        # a recepção não decide
        with self.assertRaises(AccessError):
            termo.with_user(self.recep).action_gz_rc_data_confirmada()
        with self.assertRaises(AccessError):
            termo.with_user(self.recep).action_gz_rc_data_nao_confirmada()
        self._gestor_abre_termos()
        return vinculo, termo, declarado, esperado, faturas

    # ── a data declarada para trás: as duas situações, o gestor decide ─
    def test_data_declarada_confirmada_sem_multa_com_efeito_na_data(self):
        vinculo, termo, declarado, _esperado, faturas = self._cancelado_com_data_declarada()
        termo.with_user(self.gestor).action_gz_rc_data_confirmada()
        termo.invalidate_recordset()
        self.assertEqual(termo.gz_rc_saida_multa_estado, "data_confirmada")
        self.assertEqual(termo.gz_rc_saida_multa_por_id, self.gestor)
        self.assertFalse(self._multas(vinculo))
        self.assertFalse(faturas, "confirmada a data, nada é faturado")
        self.assertIn("confirmada", termo.gz_rc_saida_resultado)
        self.assertIn(termo._gz_rc_saida_data().strftime("%d/%m/%Y"),
                      termo.gz_rc_saida_resultado, "efeito na data declarada")
        self.assertFalse(termo.activity_ids, "a tarefa do gestor fecha")
        with self.assertRaises(UserError):
            termo.with_user(self.gestor).action_gz_rc_data_nao_confirmada()

    def test_data_declarada_nao_confirmada_cobra_a_multa(self):
        vinculo, termo, _declarado, esperado, faturas = self._cancelado_com_data_declarada()
        termo.with_user(self.gestor).action_gz_rc_data_nao_confirmada()
        termo.invalidate_recordset()
        vinculo.invalidate_recordset()
        self.assertEqual(termo.gz_rc_saida_multa_estado, "faturada")
        self.assertEqual(len(self._multas(vinculo)), 1)
        self.assertEqual(self._multas(vinculo).valor, esperado)
        self.assertEqual([v for v, _d in faturas], [esperado], "a fatura pelo caminho de sempre")
        self.assertIn("não confirmada", termo.gz_rc_saida_resultado)

    def test_pedido_pelo_whatsapp_pede_o_print_e_o_gestor_ve(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._prazo_terminou_ontem()
        self._registrar_pedido(vinculo, fields.Datetime.now() - timedelta(days=3),
                               canal="whatsapp")
        pagina, resposta = self._salvar()
        self.assertIn("peça o print da mensagem", pagina.text)
        termo = self._termo(resposta)
        self.assertIn("pelo WhatsApp", str(termo.corpo_renderizado))
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        self.assertIn('name="print_whatsapp"', html)
        self._anexar(termo, com_print=True)
        self.assertTrue(termo.gz_rc_saida_print, "o print fica no termo para o gestor")
        self.assertEqual(termo.gz_rc_saida_multa_estado, "a_conferir")
        self.assertIn("print do pedido", termo.gz_rc_saida_resultado)

    def test_data_de_agora_continua_livre(self):
        """O pedido registrado há 10 minutos, dentro dos 7 dias: sem multa, sem o gestor."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._registrar_pedido(vinculo, fields.Datetime.now() - timedelta(minutes=10))
        _pagina, resposta = self._salvar()
        termo = self._termo(resposta)
        self.assertTrue(termo.gz_rc_saida_isenta)
        self.assertFalse(termo.gz_rc_saida_declarado_em)
        self.assertNotIn("a confirmar pela Convsul", str(termo.corpo_renderizado or ""))
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        self.assertNotIn('name="print_whatsapp"', html)
        self._anexar(termo)
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertFalse(termo.gz_rc_saida_multa_estado, "não vai ao gestor")
        self.assertFalse(self._multas(vinculo))

    def test_data_para_tras_que_nao_decide_a_isencao_continua_livre(self):
        """A data de 2 dias atrás, mas os 7 dias ainda valem hoje: a isenção não dependeu dela."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._registrar_pedido(vinculo, fields.Datetime.now() - timedelta(days=2))
        _pagina, resposta = self._salvar()
        termo = self._termo(resposta)
        self.assertTrue(termo.gz_rc_saida_isenta)
        self.assertFalse(termo.gz_rc_saida_declarado_em)
        self._anexar(termo)
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertFalse(termo.gz_rc_saida_multa_estado)
