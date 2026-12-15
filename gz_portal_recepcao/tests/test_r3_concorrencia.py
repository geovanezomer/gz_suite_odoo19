# -*- coding: utf-8 -*-
"""Concorrência do R3 com DUAS transações de verdade (lições FN5/FN7; parecer 05 E1/E2): a trava do
pedido no começo do ato, a versão vista e a repetição do Odoo (`service.model.retrying`, a mesma
das requisições HTTP).

* o associado ASSINA o termo antigo antes de a correção gravar: a correção, repetida, vê que o
  pedido mudou e não gera termo por cima de uma assinatura que a recepção não viu (E2, ordem A);
* a correção grava antes: a assinatura do termo antigo, repetida, já não vale — o termo corrigido
  pede um código novo (E2, ordem B; RA1);
* duas recepcionistas corrigindo o MESMO pedido: uma correção; a outra "o pedido mudou" (E1);
* o associado assina o termo corrigido (v2) enquanto a recepção corrige DE NOVO (v3): nas duas
  ordens, nunca as duas — e o assinado de antes segue valendo até o que for assinado;
* duas recepcionistas no "Editar contrato" do MESMO titular: um pedido só.

Grava o cenário no banco (como as da FN5/FN7 e do R2): roda num banco descartável."""
import uuid
from datetime import date, timedelta
from functools import partial
from unittest.mock import patch

from odoo import api, fields
from odoo.exceptions import UserError
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, new_test_user, tagged
from odoo.tests.common import get_db_name
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import contato_de_teste
from odoo.addons.gz_clinica_adesao.tests.test_adesao import ENVIO
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _Cenario
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..models.ator import Ator
from .comum import GRUPO

AGENTE = "Mozilla/5.0 (Linux; Android 14) Chrome/126.0 Mobile Safari"

@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3Concorrencia(BaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry = Registry(get_db_name())

    def _env(self, cr, uid=api.SUPERUSER_ID):
        if cr.transaction is None:
            cr.transaction = Transaction(self.registry)
        return api.Environment(cr, uid, {})

    def setUp(self):
        super().setUp()
        modo = patch("odoo.addons.whatsapp_mkt.models.wl_provider.modo_envio",  # FW1: Normal
                     return_value="normal")
        modo.start()
        self.addCleanup(modo.stop)
        for alvo, valor in ((ENVIO, lambda *a, **k: {"status": "sent"}),):
            trava = patch(alvo, side_effect=valor)
            trava.start()
            self.addCleanup(trava.stop)
        reset = patch.object(Transaction, "reset", Transaction.clear)
        reset.start()
        self.addCleanup(reset.stop)
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            canal = patch.object(type(env["gz.sign.request"]), "_gz_whatsapp_configurado",
                                 lambda *a, **k: True)
            canal.start()
            self.addCleanup(canal.stop)
            # Os parâmetros dos termos (os de `_ligar_termos` + o canal do WhatsApp) LIDOS por
            # `get_param`, sem gravar: o cenário é commitado, e gravar/apagar parâmetro semeado por
            # XML (xmlid) estragaria o próximo `-u` do banco.
            valores = {"gz_sign.codigo_exigir": False, "gz_sign.link_email": "True",
                       "gz_sign.link_whatsapp": "True", "gz_sign.copia_conclusao": False,
                       "gz_termos.adesao_auto": "True", "gz_termos.inclusao_auto": "True",
                       "gz_termos.exclusao_auto": "False", "gz_termos.cancelamento_auto": "True"}
            for evento in ("adesao", "inclusao", "exclusao", "cancelamento"):
                modelo = env.ref("gz_contratos_clinica.modelo_termo_%s" % evento,
                                 raise_if_not_found=False)
                if modelo:
                    valores["gz_termos.%s_modelo_id" % evento] = str(modelo.id)
            Icp = type(env["ir.config_parameter"])
            original = Icp.get_param

            def get_param(icp, chave, default=False):
                if chave in valores:
                    return valores[chave] if valores[chave] is not False else default
                return original(icp, chave, default)
            parametros = patch.object(Icp, "get_param", get_param)
            parametros.start()
            self.addCleanup(parametros.stop)

    # ── o cenário (gravado) ─────────────────────────────────────────────
    def _montar(self, assinado=True):
        """Uma unidade com a área, o titular ATIVO (com o contrato de adesão assinado), um pedido
        de inclusão com o termo REAL (assinado ou não) e duas recepcionistas."""
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            sufixo = uuid.uuid4().hex[:6]

            class Cenario(_Cenario):
                @classmethod
                def _pessoas(cls, nomes):
                    return [{"nome": nome, "sexo": "F", "cpf": cpf_de_teste(nome),
                             "data_nascimento": fields.Date.today() - timedelta(days=3000)}
                            for nome in nomes]
            Cenario.env, Cenario.pdfs, Cenario._seq = env, {}, 0
            empresa = env["res.company"].create({
                "name": "Unidade Corrida R3 %s" % sufixo, "gz_rc_ligada": True,
                "gz_adesao_nome_unidade": "Convsul R3 %s" % sufixo, "phone": "(48) 3434-0000",
                "email": "r3@unidade.test"})
            empresa.partner_id.tz = "America/Sao_Paulo"
            celular = "+55 48 9%s" % str(uuid.uuid4().int)[:8]
            coop, titular, vinculo = Cenario._convenio(
                empresa, sufixo, celular, cpf_de_teste("Titular corrida R3 " + sufixo),
                fields.Date.today())
            estado_sc = env["res.country.state"].search(
                [("code", "=", "SC"), ("country_id.code", "=", "BR")], limit=1)
            titular.write({"data_nascimento": date(1985, 4, 12), "sexo": "F",
                           "zip": "88830-000", "street": "Rua das Flores, 10",
                           "street2": "Centro", "city": "Forquilhinha", "state_id": estado_sc.id})
            # obra 0811 (R-SEG p2): o e-mail do titular só muda pela troca provada — o ARRANJO
            # grava pelo caminho do servidor (`contato_de_teste`)
            contato_de_teste(titular, email="titular-%s@r3.test" % sufixo)
            with mute_logger(*SILENCIO):
                adesao = vinculo._gz_termo_novo("adesao", forcar=True)
                adesao._gz_termo_enviar_agora()
                adesao.request_id.signatario_ids.filtered(
                    lambda s: s.funcao != "copia")[:1]._gz_registrar_assinatura(aceite="T")
            pedido = Cenario._pedido(titular, vinculo, empresa, nomes=["Lia Corrida %s" % sufixo],
                                     estado="aguardando_assinatura")
            with mute_logger(*SILENCIO):
                pedido._gz_refazer_termos(forcar=True)
            termo = pedido._gz_termo_para_assinar()
            assert termo, "o cenário precisa do termo real em assinatura: %s" % [
                (t.estado, t.envio_erro) for t in pedido._gz_termos_todos()]
            if assinado:
                self._assinar_gz_sign(termo)
            usuarios = [new_test_user(env, login="rc_r3_corrida_%s_%s" % (letra, sufixo),
                                      groups="base.group_portal,%s" % GRUPO,
                                      company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
                        for letra in "ab"]
            env.flush_all()
            ids = (pedido.id, empresa.id, usuarios[0].id, usuarios[1].id, vinculo.id)
            cr.commit()
        return ids

    @staticmethod
    def _assinar_gz_sign(termo):
        with mute_logger(*SILENCIO):
            termo.request_id.signatario_ids.filtered(
                lambda s: s.funcao != "copia" and s.state != "assinado")[:1] \
                ._gz_registrar_assinatura(aceite="T")

    def _da_area(self, env, unidade_id):
        unidade = env["res.company"].sudo().browse(unidade_id)
        ator = Ator(env.user, unidade, unidade)
        return ator, env["gz.recepcao.porta"]._gz_ambiente(unidade)["gz.recepcao.acao"]

    def _versao(self, env, unidade_id, pedido_id):
        ator, Acao = self._da_area(env, unidade_id)
        return Acao._gz_versao(env["gz.recepcao.porta"]._gz_pedido(ator, pedido_id))

    def _corrigir(self, env, unidade_id, pedido_id, versao, nome, codigo, tentativas):
        tentativas.append(1)
        ator, Acao = self._da_area(env, unidade_id)
        pedido = env["gz.recepcao.porta"]._gz_pedido(ator, pedido_id)
        if not pedido:
            return {"ok": False, "erro": "saiu"}
        linha = pedido.dependente_ids.filtered(lambda l: l.situacao == "aguardando")[:1]
        with mute_logger(*SILENCIO):
            return Acao._gz_corrigir(ator, pedido, versao, {}, [{"id": str(linha.id),
                                                                  "nome": nome}],
                                     "documento", b"", codigo)

    def _codigo(self, letra):
        return "corr-r3-%s-%s" % (letra, uuid.uuid4().hex[:10])

    def _ler(self, pedido_id):
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            pedido = env["gz.clinica.adesao"].browse(pedido_id)
            todos = pedido._gz_termos_todos()
            return {"estado": pedido.estado,
                    "correcoes": len(pedido.gz_rc_correcao_ids),
                    "termos": [(t.estado, t.gz_rc_vigencia or "") for t in todos],
                    "assinados": todos.filtered(lambda t: t.estado == "assinado").ids,
                    "a_assinar": pedido._gz_termos_a_assinar().ids,
                    "vigencia": {t.id: (t.gz_rc_vigencia or "", t.gz_rc_substituto_id.id)
                                 for t in todos}}

    # ── E2, ordem A: assinou antes ──────────────────────────────────────
    def test_assinou_o_termo_antigo_antes_e_a_correcao_ve_que_mudou(self):
        pedido_id, unidade_id, uid_a, _b, _v = self._montar(assinado=False)
        tentativas = []
        with self.registry.cursor() as cr_recepcao:
            env_r = self._env(cr_recepcao, uid_a)
            versao = self._versao(env_r, unidade_id, pedido_id)       # a correção abriu
            with self.registry.cursor() as cr_pessoa:
                termo = self._env(cr_pessoa)(su=True)["gz.clinica.adesao"].browse(
                    pedido_id)._gz_termo_para_assinar()
                self._assinar_gz_sign(termo)
                cr_pessoa.commit()
            resultado = retrying(partial(self._corrigir, env_r, unidade_id, pedido_id, versao,
                                         "Lia Corrida Nova", self._codigo("a"), tentativas), env_r)
            cr_recepcao.commit()
        self.assertFalse(resultado["ok"], resultado)
        self.assertIn("O pedido mudou", resultado["erro"])
        final = self._ler(pedido_id)
        self.assertEqual(final["correcoes"], 0)
        self.assertEqual(final["estado"], "pendente")
        self.assertTrue(final["assinados"])
        self.assertFalse(any(v for v, _s in final["vigencia"].values()))

    # ── E2, ordem B: corrigiu antes ─────────────────────────────────────
    def test_corrigiu_antes_e_a_assinatura_antiga_pede_codigo_novo(self):
        pedido_id, unidade_id, uid_a, _b, _v = self._montar(assinado=False)
        with self.registry.cursor() as cr:
            pedido = self._env(cr)(su=True)["gz.clinica.adesao"].browse(pedido_id)
            segredo = pedido._gz_autenticar_navegador(AGENTE)    # a pessoa confirmou o código
            cr.commit()
        with self.registry.cursor() as cr_pessoa:
            env_p = self._env(cr_pessoa)(su=True)
            env_p["gz.clinica.adesao"].browse(pedido_id).name    # a assinatura começou
            with self.registry.cursor() as cr_recepcao:
                env_r = self._env(cr_recepcao, uid_a)
                versao = self._versao(env_r, unidade_id, pedido_id)
                feito = self._corrigir(env_r, unidade_id, pedido_id, versao, "Lia Corrida Nova",
                                       self._codigo("b"), [])
                cr_recepcao.commit()
            self.assertTrue(feito["ok"], feito)
            with self.assertRaisesRegex(UserError, "Confirme o código"):
                retrying(lambda: env_p["gz.clinica.adesao"].browse(
                    pedido_id)._gz_assinar_com_sessao(segredo, "127.0.0.1", AGENTE), env_p)
            cr_pessoa.rollback()
        final = self._ler(pedido_id)
        self.assertEqual(final["correcoes"], 1)
        self.assertFalse(final["assinados"], "nada assinado com a confirmação de antes")
        self.assertEqual(len(final["a_assinar"]), 1)
        self.assertIn(("cancelado", ""), final["termos"])

    # ── E1: duas recepcionistas ─────────────────────────────────────────
    def test_duas_recepcionistas_corrigindo_uma_correcao_so(self):
        pedido_id, unidade_id, uid_a, uid_b, _v = self._montar()
        tentativas = []
        with self.registry.cursor() as cr_b:
            env_b = self._env(cr_b, uid_b)
            versao_b = self._versao(env_b, unidade_id, pedido_id)
            with self.registry.cursor() as cr_a:
                env_a = self._env(cr_a, uid_a)
                feito = self._corrigir(env_a, unidade_id, pedido_id,
                                       self._versao(env_a, unidade_id, pedido_id),
                                       "Lia Corrida Ana", self._codigo("a"), [])
                cr_a.commit()
            self.assertTrue(feito["ok"], feito)
            resultado = retrying(partial(self._corrigir, env_b, unidade_id, pedido_id, versao_b,
                                         "Lia Corrida Bia", self._codigo("b"), tentativas), env_b)
            cr_b.commit()
        self.assertFalse(resultado["ok"])
        self.assertIn("O pedido mudou", resultado["erro"])
        final = self._ler(pedido_id)
        self.assertEqual(final["correcoes"], 1)
        self.assertEqual(len(final["a_assinar"]), 1)
        antigo = final["assinados"][0]
        self.assertEqual(final["vigencia"][antigo][0], "em_substituicao")

    # ── v2 assinando × v3 nascendo ──────────────────────────────────────
    def _com_v2(self):
        ids = self._montar()
        pedido_id, unidade_id, uid_a = ids[:3]
        with self.registry.cursor() as cr:
            env = self._env(cr, uid_a)
            feito = self._corrigir(env, unidade_id, pedido_id,
                                   self._versao(env, unidade_id, pedido_id), "Lia Corrida V2",
                                   self._codigo("v2"), [])
            cr.commit()
        self.assertTrue(feito["ok"], feito)
        return ids

    def test_assina_o_v2_antes_e_a_correcao_v3_ve_que_mudou(self):
        pedido_id, unidade_id, uid_a, uid_b, _v = self._com_v2()
        v1 = self._ler(pedido_id)["assinados"][0]
        with self.registry.cursor() as cr_r:
            env_r = self._env(cr_r, uid_b)
            versao = self._versao(env_r, unidade_id, pedido_id)
            with self.registry.cursor() as cr_p:
                termo = self._env(cr_p)(su=True)["gz.clinica.adesao"].browse(
                    pedido_id)._gz_termo_para_assinar()
                self._assinar_gz_sign(termo)
                cr_p.commit()
            resultado = retrying(partial(self._corrigir, env_r, unidade_id, pedido_id, versao,
                                         "Lia Corrida V3", self._codigo("v3"), []), env_r)
            cr_r.commit()
        self.assertFalse(resultado["ok"])
        self.assertIn("O pedido mudou", resultado["erro"])
        final = self._ler(pedido_id)
        self.assertEqual(final["vigencia"][v1][0], "substituido")
        self.assertEqual(final["correcoes"], 1)
        self.assertEqual(final["estado"], "pendente")

    def test_corrige_o_v3_antes_e_a_assinatura_do_v2_nao_vale(self):
        pedido_id, unidade_id, uid_a, uid_b, _v = self._com_v2()
        v1 = self._ler(pedido_id)["assinados"][0]
        with self.registry.cursor() as cr:
            segredo = self._env(cr)(su=True)["gz.clinica.adesao"].browse(
                pedido_id)._gz_autenticar_navegador(AGENTE)
            cr.commit()
        with self.registry.cursor() as cr_p:
            env_p = self._env(cr_p)(su=True)
            env_p["gz.clinica.adesao"].browse(pedido_id).name
            with self.registry.cursor() as cr_r:
                env_r = self._env(cr_r, uid_b)
                feito = self._corrigir(env_r, unidade_id, pedido_id,
                                       self._versao(env_r, unidade_id, pedido_id),
                                       "Lia Corrida V3", self._codigo("v3"), [])
                cr_r.commit()
            self.assertTrue(feito["ok"], feito)
            with self.assertRaisesRegex(UserError, "Confirme o código"):
                retrying(lambda: env_p["gz.clinica.adesao"].browse(
                    pedido_id)._gz_assinar_com_sessao(segredo, "127.0.0.1", AGENTE), env_p)
            cr_p.rollback()
        final = self._ler(pedido_id)
        vigencia, substituto = final["vigencia"][v1]
        self.assertEqual(vigencia, "em_substituicao", "o v1 vale até o v3 ser assinado")
        self.assertEqual(final["a_assinar"], [substituto], "o v1 aponta para o v3")
        self.assertEqual(final["correcoes"], 2)

    # ── Editar contrato: duas recepcionistas ────────────────────────────
    def test_editar_o_mesmo_contrato_ao_mesmo_tempo_um_pedido(self):
        pedido_id, unidade_id, uid_a, uid_b, vinculo_id = self._montar()
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            pedido = env["gz.clinica.adesao"].browse(pedido_id)
            pedido._gz_encerrar("teste da corrida do editar", momento="cancelado", avisar=False)
            cr.commit()

        def editar(env, letra, tentativas):
            tentativas.append(1)
            unidade = env["res.company"].sudo().browse(unidade_id)
            ator = Ator(env.user, unidade, unidade)
            Editar = env["gz.recepcao.porta"]._gz_ambiente(unidade)["gz.recepcao.editar"]
            vinculo = Editar._gz_vinculo(ator, vinculo_id)
            form = Editar._gz_form(vinculo)
            # O3T3A (D2): o número da casa muda sem termo (nem pedido); o nascimento gera aditivo
            titular = dict(form["titular"],
                           nascimento="1985-04-1%s" % ("3" if letra == "a" else "4"))
            with mute_logger(*SILENCIO):
                return Editar._gz_salvar(ator, vinculo, Editar._gz_versao(vinculo), titular, [],
                                         [], None, self._codigo(letra))

        tentativas = []
        with self.registry.cursor() as cr_b:
            env_b = self._env(cr_b, uid_b)
            env_b["res.company"].sudo().browse(unidade_id).name       # B começou
            with self.registry.cursor() as cr_a:
                primeiro = editar(self._env(cr_a, uid_a), "a", [])
                cr_a.commit()
            segundo = retrying(partial(editar, env_b, "b", tentativas), env_b)
            cr_b.commit()
        self.assertTrue(primeiro["ok"], primeiro)
        self.assertFalse(segundo["ok"], segundo)
        self.assertIn("Já existe um pedido em andamento", segundo["erro"])
        self.assertGreaterEqual(len(tentativas), 2, "a trava do vínculo recusou e o Odoo repetiu")
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            self.assertEqual(env["gz.clinica.adesao"].search_count(
                [("titular_vinculo_id", "=", vinculo_id), ("gz_rc_aditivo", "=", True)]), 1)
