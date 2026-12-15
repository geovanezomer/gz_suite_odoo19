# -*- coding: utf-8 -*-
"""Concorrência dos atos do R2 com DUAS transações de verdade (lições FN5/FN7): o pedido travado
no começo do ato, o código de ato e a repetição do Odoo (`service.model.retrying`).

* a rotina da fila gravou o pedido (o link pessoal da mensagem) DEPOIS do começo da transação da
  recepcionista: a recusa vem na trava, a repetição aprova — uma vez só;
* a rotina (ou outra pessoa) está com o pedido: a recepcionista espera a trava (até 5 s) e segue;
* duas recepcionistas no MESMO pedido: uma aprova; a outra, repetida, já não acha o pedido aberto
  (nunca duas aprovações nem duas mensagens "aprovado");
* o MESMO código de ato em duas requisições ao mesmo tempo (duplo clique): o ato sai uma vez só e a
  repetição responde "feito".

Grava o cenário no banco (como as da FN5/FN7): roda com `--test-tags gz_up_fr2` num banco
descartável."""
import threading
import time
import traceback
import uuid
from datetime import timedelta
from functools import partial
from unittest.mock import patch

from odoo import api, fields
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, new_test_user, tagged
from odoo.tests.common import get_db_name

from odoo.addons.gz_clinica_adesao.tests.test_adesao import ENVIO
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _Cenario

from ..models.ator import Ator
from .comum import GRUPO


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2Concorrencia(BaseCase):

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
        trava = patch(ENVIO, side_effect=lambda *a, **k: {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        reset = patch.object(Transaction, "reset", Transaction.clear)
        reset.start()
        self.addCleanup(reset.stop)

    def _montar(self):
        """Uma unidade com a área ligada, um pedido de inclusão para conferir (termo assinado) e
        duas recepcionistas. Devolve (pedido_id, unidade_id, uid_a, uid_b)."""
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            sufixo = uuid.uuid4().hex[:6]

            class Cenario(_Cenario):
                @classmethod
                def _pessoas(cls, nomes):
                    # CPFs pelo nome (o cenário é gravado no banco: nunca o mesmo de outra rodada)
                    return [{"nome": nome, "sexo": "F", "cpf": cpf_de_teste(nome),
                             "data_nascimento": fields.Date.today() - timedelta(days=3000)}
                            for nome in nomes]
            Cenario.env, Cenario.pdfs, Cenario._seq = env, {}, 0
            empresa = env["res.company"].create({"name": "Unidade Corrida %s" % sufixo,
                                                 "gz_rc_ligada": True})
            empresa.partner_id.tz = "America/Sao_Paulo"
            coop, titular, vinculo = Cenario._convenio(
                empresa, sufixo, "+55 48 9%s" % str(uuid.uuid4().int)[:8],
                cpf_de_teste("Titular corrida " + sufixo), fields.Date.today())
            pedido = Cenario._pedido(titular, vinculo, empresa, nomes=["Lia Corrida %s" % sufixo],
                                     termo="assinado")
            usuarios = [new_test_user(env, login="rc_corrida_%s_%s" % (letra, sufixo),
                                      groups="base.group_portal,%s" % GRUPO,
                                      company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
                        for letra in "ab"]
            env.flush_all()
            ids = (pedido.id, empresa.id, usuarios[0].id, usuarios[1].id)
            cr.commit()
        return ids

    def _da_area(self, env, unidade_id):
        """(ator, Acao) da recepcionista de `env` na unidade."""
        unidade = env["res.company"].sudo().browse(unidade_id)
        ator = Ator(env.user, unidade, unidade)
        return ator, env["gz.recepcao.porta"]._gz_ambiente(unidade)["gz.recepcao.acao"]

    def _aprovar(self, env, unidade_id, pedido_id, versao, codigo, tentativas):
        tentativas.append(1)
        ator, Acao = self._da_area(env, unidade_id)
        pedido = env["gz.recepcao.porta"]._gz_pedido(ator, pedido_id)
        if not pedido:
            return {"ok": False, "saiu": True}
        return Acao._gz_aprovar(ator, pedido, versao, {"c1": "sim", "c2": "sim"}, codigo)

    def _versao(self, env, unidade_id, pedido_id):
        ator, Acao = self._da_area(env, unidade_id)
        return Acao._gz_versao(env["gz.recepcao.porta"]._gz_pedido(ator, pedido_id))

    def _resultado(self, pedido_id):
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            pedido = env["gz.clinica.adesao"].browse(pedido_id)
            return {"estado": pedido.estado,
                    "aprovado": len(pedido.envio_ids.filtered(lambda e: e.momento == "aprovado")),
                    "logs": env["gz.recepcao.log"].search_count(
                        [("pedido_id", "=", pedido_id), ("ato", "=", "aprovou")]),
                    "notas": len(pedido.message_ids.filtered(
                        lambda m: "aprovado por" in (m.body or "")))}

    def test_a_rotina_gravou_o_pedido_depois_do_comeco_aprova_uma_vez(self):
        pedido_id, unidade_id, uid_a, _uid_b = self._montar()
        tentativas = []
        with self.registry.cursor() as cr_a:
            env_a = self._env(cr_a, uid_a)
            versao = self._versao(env_a, unidade_id, pedido_id)    # a transação dela começou
            with self.registry.cursor() as cr_rotina:
                # a rotina manda uma mensagem com o link pessoal: grava a linha do pedido
                self._env(cr_rotina)(su=True)["gz.clinica.adesao"].browse(
                    pedido_id)._gz_link_acompanhar()
                cr_rotina.commit()
            resultado = retrying(partial(self._aprovar, env_a, unidade_id, pedido_id, versao,
                                         "codigo-corrida-a-" + uuid.uuid4().hex[:8], tentativas),
                                 env_a)
            cr_a.commit()
        self.assertTrue(resultado["ok"], resultado)
        self.assertGreaterEqual(len(tentativas), 2, "a recusa veio na trava e o Odoo repetiu")
        self.assertEqual(self._resultado(pedido_id),
                         {"estado": "concluida", "aprovado": 1, "logs": 1, "notas": 1})

    def test_o_pedido_ocupado_espera_a_trava_e_segue(self):
        pedido_id, unidade_id, uid_a, _uid_b = self._montar()
        segurou = threading.Event()
        erro = {}

        def outro():
            try:
                with self.registry.cursor() as cr:
                    cr.execute("SELECT id FROM gz_clinica_adesao WHERE id = %s FOR NO KEY UPDATE",
                               (pedido_id,))
                    segurou.set()
                    time.sleep(1.5)
                    cr.commit()
            except Exception:  # noqa: BLE001
                erro["outro"] = traceback.format_exc()

        fio = threading.Thread(target=outro)
        fio.start()
        segurou.wait(10)
        tentativas = []
        with self.registry.cursor() as cr_a:
            env_a = self._env(cr_a, uid_a)
            versao = self._versao(env_a, unidade_id, pedido_id)
            inicio = time.time()
            resultado = retrying(partial(self._aprovar, env_a, unidade_id, pedido_id, versao,
                                         "codigo-espera-" + uuid.uuid4().hex[:8], tentativas), env_a)
            esperou = time.time() - inicio
            cr_a.commit()
        fio.join(30)
        self.assertFalse(erro, erro)
        self.assertTrue(resultado["ok"], resultado)
        self.assertGreater(esperou, 0.5, "esperou a trava do pedido")
        self.assertEqual(self._resultado(pedido_id)["estado"], "concluida")

    def test_duas_recepcionistas_no_mesmo_pedido_uma_aprovacao(self):
        pedido_id, unidade_id, uid_a, uid_b = self._montar()
        tentativas_b = []
        with self.registry.cursor() as cr_b:
            env_b = self._env(cr_b, uid_b)
            versao_b = self._versao(env_b, unidade_id, pedido_id)  # B abriu a conferência
            with self.registry.cursor() as cr_a:
                env_a = self._env(cr_a, uid_a)
                versao_a = self._versao(env_a, unidade_id, pedido_id)
                feito = self._aprovar(env_a, unidade_id, pedido_id, versao_a,
                                      "codigo-a-" + uuid.uuid4().hex[:8], [])
                cr_a.commit()
            self.assertTrue(feito["ok"], feito)
            resultado = retrying(partial(self._aprovar, env_b, unidade_id, pedido_id, versao_b,
                                         "codigo-b-" + uuid.uuid4().hex[:8], tentativas_b), env_b)
            cr_b.commit()
        self.assertFalse(resultado["ok"])
        self.assertTrue(resultado.get("saiu") or "não está mais para conferir" in resultado["erro"],
                        resultado)
        self.assertEqual(self._resultado(pedido_id),
                         {"estado": "concluida", "aprovado": 1, "logs": 1, "notas": 1})

    def test_o_mesmo_codigo_em_duas_requisicoes_faz_uma_nota(self):
        pedido_id, unidade_id, uid_a, _uid_b = self._montar()
        codigo = "codigo-nota-" + uuid.uuid4().hex[:8]

        def anotar(env, tentativas):
            tentativas.append(1)
            ator, Acao = self._da_area(env, unidade_id)
            pedido = env["gz.recepcao.porta"]._gz_pedido(ator, pedido_id)
            return Acao._gz_anotar(ator, pedido, "Ligou e confirmou o endereço.", codigo)

        tentativas = []
        with self.registry.cursor() as cr_2:
            env_2 = self._env(cr_2, uid_a)
            env_2["gz.clinica.adesao"].sudo().browse(pedido_id).name     # começou
            with self.registry.cursor() as cr_1:
                primeiro = anotar(self._env(cr_1, uid_a), [])
                cr_1.commit()
            segundo = retrying(partial(anotar, env_2, tentativas), env_2)
            cr_2.commit()
        self.assertTrue(primeiro["ok"] and not primeiro["repetido"], primeiro)
        self.assertTrue(segundo["ok"] and segundo["repetido"], segundo)
        self.assertGreaterEqual(len(tentativas), 2, "o INSERT do código recusou e o Odoo repetiu")
        with self.registry.cursor() as cr:
            pedido = self._env(cr)(su=True)["gz.clinica.adesao"].browse(pedido_id)
            self.assertEqual(len(pedido.message_ids.filtered(
                lambda m: "confirmou o endereço" in (m.body or ""))), 1)

    def test_o_codigo_de_ato_expira(self):
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            Ato = env["gz.recepcao.ato"]
            self.assertTrue(Ato._gz_marcar("expira-" + uuid.uuid4().hex, "anotou"))
            cr.execute("UPDATE gz_recepcao_ato SET data = %s WHERE ato = 'anotou'",
                       (fields.Datetime.now() - timedelta(days=3),))
            Ato._gz_expurgar()
            self.assertFalse(Ato.search_count([("ato", "=", "anotou"),
                                               ("data", "<", fields.Datetime.now() - timedelta(days=2))]))
            cr.rollback()
