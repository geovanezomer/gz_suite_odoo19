# -*- coding: utf-8 -*-
"""Concorrência do R4 com DUAS transações de verdade (lições FN5/FN7):

* **troca de UC × remessa da cooperativa** (a remessa grava os vínculos da família ao mesmo tempo
  que o titular assina): o efeito trava as linhas da família; com a remessa segurando a linha, a
  troca espera e, passado o tempo, desiste SEM gravar nada pela metade (o efeito do contrato vira
  "falhou" com a tarefa ao gestor, `gz_contratos`); solta a remessa, a troca passa;
* **duas recepcionistas trocando a UC do MESMO titular**: um pedido só (a trava do vínculo do
  Editar; a segunda repete e encontra o pedido aberto da primeira);
* **a troca de UC × a fila de mensagens**: a mensagem do aditivo é UMA (a da correção, com o link),
  e o "recebido" que a abertura do pedido programou é descartado.

Grava o cenário no banco (como as do R2/R3): roda num banco descartável."""
import base64
import uuid
from functools import partial
from unittest.mock import patch

import psycopg2

from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_adesao import ENVIO
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from ..models.ator import Ator
from . import test_r3_concorrencia as r3
from .comum import jpeg

#: única por rodada: o cenário é GRAVADO no banco, e a regra "um titular por UC" (R4b) vale para
#: qualquer convênio — a UC de uma rodada anterior não pode ser reaproveitada
UC_NOVA = "44%08d" % (uuid.uuid4().int % 10 ** 8)


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4Concorrencia(BaseCase):
    """O cenário gravado é o do R3 (`_montar`, reaproveitado sem herdar os testes dele)."""

    _env = r3.TestR3Concorrencia._env
    _montar = r3.TestR3Concorrencia._montar
    _assinar_gz_sign = staticmethod(r3.TestR3Concorrencia._assinar_gz_sign)
    _codigo = r3.TestR3Concorrencia._codigo

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry = r3.Registry(r3.get_db_name())

    def setUp(self):
        super().setUp()
        modo = patch("odoo.addons.whatsapp_mkt.models.wl_provider.modo_envio",  # FW1: Normal
                     return_value="normal")
        modo.start()
        self.addCleanup(modo.stop)
        # o mesmo preparo do R3: o envio do WhatsApp simulado; os parâmetros dos termos LIDOS
        # por `get_param`, sem gravar (gravar parâmetro semeado por XML estraga o próximo `-u`)
        trava = patch(ENVIO, side_effect=lambda *a, **k: {"status": "sent"})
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

    def _pronto(self):
        """O cenário do R3, com o pedido de inclusão encerrado (sobra o contrato assinado)."""
        pedido_id, unidade_id, uid_a, uid_b, vinculo_id = self._montar()
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            env["gz.clinica.adesao"].browse(pedido_id)._gz_encerrar(
                "teste da corrida do R4", momento="cancelado", avisar=False)
            cr.commit()
        return unidade_id, uid_a, uid_b, vinculo_id

    def _uc(self, vinculo_id):
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            vinculo = env["gz.clinica.paciente.convenio"].browse(vinculo_id)
            familia = vinculo | vinculo._gz_vinculos_familia(vinculo.paciente_id,
                                                             vinculo.convenio_id)
            return set(familia.mapped("numero_identificacao"))

    def test_troca_de_uc_espera_a_remessa_e_nao_grava_pela_metade(self):
        _u, _a, _b, vinculo_id = self._pronto()
        antes = self._uc(vinculo_id)
        with self.registry.cursor() as cr_remessa:
            cr_remessa.execute("SELECT id FROM gz_clinica_paciente_convenio WHERE id = %s "
                               "FOR NO KEY UPDATE", (vinculo_id,))
            with self.registry.cursor() as cr_troca:
                env = self._env(cr_troca)(su=True)
                vinculo = env["gz.clinica.paciente.convenio"].browse(vinculo_id)
                de = vinculo.numero_identificacao
                with self.assertRaises(psycopg2.errors.LockNotAvailable), \
                        mute_logger("odoo.sql_db"):
                    with cr_troca.savepoint():
                        vinculo.gz_aplicar_aditivo({"uc": {"de": de, "para": UC_NOVA},
                                                    "rotulos": ["UC"]})
                cr_troca.rollback()
            cr_remessa.commit()
        self.assertEqual(self._uc(vinculo_id), antes, "nada mudou enquanto a remessa segurava")
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            vinculo = env["gz.clinica.paciente.convenio"].browse(vinculo_id)
            vinculo.gz_aplicar_aditivo({"uc": {"de": vinculo.numero_identificacao,
                                               "para": UC_NOVA}, "rotulos": ["UC"]})
            cr.commit()
        self.assertEqual(self._uc(vinculo_id), {UC_NOVA}, "solta a remessa, a família toda muda")

    def test_duas_recepcionistas_trocando_a_uc_um_pedido_e_uma_mensagem(self):
        unidade_id, uid_a, uid_b, vinculo_id = self._pronto()
        uc_a = "46%08d" % (uuid.uuid4().int % 10 ** 8)
        foto = base64.b64decode(jpeg())

        def editar(env, letra, tentativas):
            tentativas.append(1)
            unidade = env["res.company"].sudo().browse(unidade_id)
            ator = Ator(env.user, unidade, unidade)
            Editar = env["gz.recepcao.porta"]._gz_ambiente(unidade)["gz.recepcao.editar"]
            vinculo = Editar._gz_vinculo(ator, vinculo_id)
            form = Editar._gz_form(vinculo)
            titular = dict(form["titular"], uc=uc_a if letra == "a" else "55%08d" % (
                uuid.uuid4().int % 10 ** 8))
            with mute_logger(*SILENCIO):
                return Editar._gz_salvar(ator, vinculo, Editar._gz_versao(vinculo), titular, [],
                                         [], None, self._codigo(letra), foto_conta=foto,
                                         conta_no_nome=True)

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
        with self.registry.cursor() as cr:
            env = self._env(cr)(su=True)
            pedidos = env["gz.clinica.adesao"].search([("titular_vinculo_id", "=", vinculo_id),
                                                       ("gz_rc_aditivo", "=", True)])
            self.assertEqual(len(pedidos), 1)
            aditivo = pedidos._gz_rc_aditivos()
            self.assertEqual(aditivo.gz_aditivo_dados["uc"]["para"], uc_a)
            abertos = pedidos.envio_ids.filtered(lambda e: e.estado not in ("cancelado",))
            self.assertEqual(abertos.mapped("momento"), ["corrigido_recepcao"],
                             "uma mensagem só, a do aditivo (o 'recebido' foi descartado)")
        self.assertNotIn(uc_a, self._uc(vinculo_id),
                         "até a assinatura, a UC de hoje")

