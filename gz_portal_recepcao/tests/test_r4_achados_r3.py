# -*- coding: utf-8 -*-
"""Os achados da auditoria FUNCIONAL do r3 (fim de `auditoria_funcional_1710b.md`), no mesmo pacote:

* **S.3-1 (MÉDIO)**: o pedido "Só titular" não se corrigia ("O termo corrigido não pôde ser
  gerado…"). Causa: o domínio de `_gz_refazer_termos` (`gz_clinica_adesao/models/edicao.py`) com a
  precedência implícita — sem dependente a refazer, a condição dos dependentes valia para tudo e o
  termo novo do titular (criado) não era achado. Agora o OU é explícito. Cobre: Corrigir pela área,
  a correção da própria pessoa depois do Devolver e o "Gerar novo termo";
* **S.3-2 (BAIXO)**: vencido o termo corrigido, a lista dizia "vale até … ser assinado"; agora
  "continua valendo (a correção não foi assinada)";
* **S.3-3 (BAIXO)**: o pedido antigo SEM e-mail não se corrigia (a regra do site pede o e-mail; o
  Corrigir não edita e-mail, DECISÃO 6) e a mensagem mostrava o exemplo mascarado "•••". Agora o
  Corrigir oferece "Não tem e-mail" com o motivo (A8) e diz o que fazer, claro.

Vermelhos contra `r3`: todos."""
import re

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA
from .comum_r3 import _R3

SO_TITULAR = {"dep_nome": [], "dep_data_nascimento": [], "dep_parentesco": [], "dep_cpf": [],
              "dep_nome_mae": [], "dep_nome_pai": []}


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4AchadosR3(_R3, HttpCase):

    def _so_titular_assinado(self):
        pedido = self._cadastro_assinado(self._dados(**SO_TITULAR))
        self.assertFalse(pedido.dependente_ids, "o cenário é o pedido \"Só titular\"")
        return pedido

    def test_corrigir_pedido_so_titular(self):
        pedido = self._so_titular_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        revisao, confirmacao = self._corrigir(pedido, numero="121")
        self.assertIsNotNone(confirmacao, re.findall(r'class="gz-erro"[^>]*>([^<]*)<',
                                                     revisao.text))
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        self.assertNotIn("não pôde ser gerado", confirmacao.text)
        novo = pedido._gz_termo_para_assinar()
        self.assertTrue(novo and novo._gz_eh_adesao(), "nasce o termo de adesão corrigido")
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao")
        self.assertEqual(antigo.gz_rc_substituto_id, novo)
        self.assertEqual(pedido.t_numero, "121")

    def test_gerar_novo_termo_so_titular_e_o_rotulo_do_vencido(self):
        pedido = self._so_titular_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        self._corrigir(pedido, numero="121")
        novo = pedido._gz_termo_para_assinar()
        # S.3-2: o corrigido VENCE (o estado do termo fica "em assinatura"; vence o pedido do sign)
        novo.request_id.sudo().write({"state": "vencido"})
        antigo.invalidate_recordset()
        self.assertIn("continua valendo (a correção não foi assinada)",
                      pedido._gz_situacao_termo(antigo))
        # "Gerar novo termo" no pedido só do titular (o recusado)
        novo.sudo()._gz_interno().write({"estado": "recusado"})
        pedido.invalidate_recordset()
        with mute_logger(*SILENCIO):
            pedido.sudo()._gz_novo_termo()
        terceiro = pedido._gz_termo_para_assinar()
        self.assertTrue(terceiro and terceiro != novo and terceiro._gz_eh_adesao())
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_substituto_id, terceiro)

    def test_devolvido_so_titular_corrigido_pela_pessoa(self):
        pedido = self._so_titular_assinado()
        antigo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        caminho = AREA + "/pedido/%d/devolver" % pedido.id
        _html, csrf, ato, versao = self._form(caminho)
        with mute_logger(*SILENCIO):
            self.url_open(caminho, data={"csrf_token": csrf, "ato": ato, "versao": versao,
                                         "motivo": "o número da casa está faltando"},
                          allow_redirects=False)
        pedido.invalidate_recordset()
        self.assertTrue(pedido.gz_rc_devolvido_em)
        self._como_pessoa(trecho="pediu uma correção")
        self.assertTrue(self._rpc("/adesao/api/pedido/codigo_enviar")["ok"])
        info = self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        titular = dict(info["salvos"]["dados"], numero="121")
        r = self._rpc("/adesao/api/pedido/salvar", aceite=True, titular=titular, dependentes=[])
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["mudou"])
        antigo.invalidate_recordset()
        self.assertEqual(antigo.gz_rc_vigencia, "em_substituicao")
        self.assertTrue(pedido._gz_termo_para_assinar())

    def test_corrigir_pedido_sem_email_com_o_motivo(self):
        pedido = self._so_titular_assinado()
        pedido.sudo().write({"t_email": False, "t_sem_email_motivo": False})
        html = self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).text
        self.assertIn("Este pedido não tem e-mail", html)
        self.assertIn('name="motivo_email"', html)
        # obra 0811 (O7 substitui a DECISÃO 6): o Corrigir chama o `slot_corrigir_contato` — antes
        # da assinatura o celular e o e-mail são campos; este pedido JÁ foi assinado, então o slot
        # só diz por onde mudam (e o e-mail não é campo)
        self.assertIn("Depois de assinado, o celular e o e-mail só mudam pelo Atualizar contato", html)
        self.assertNotIn('name="email"', html)
        self.assertEqual(self.env["gz.recepcao.acao"]._gz_corrigir_contato_form(pedido)["pode"], False)
        self.patch(type(pedido), "_gz_titular_ja_assinou", lambda self: False)
        antes = self.url_open(AREA + "/pedido/%d/corrigir" % pedido.id).text
        self.assertIn('name="email"', antes, "antes da assinatura o e-mail se corrige aqui (O7)")
        self.assertIn('name="celular"', antes)
        self.patch(type(pedido), "_gz_titular_ja_assinou", lambda self: True)
        revisao, confirmacao = self._corrigir(pedido, numero="121")
        self.assertIsNone(confirmacao)
        self.assertIn("Não tem e-mail&#34; e escreva o motivo", revisao.text)
        self.assertNotIn("•••", revisao.text, "nada de exemplo mascarado como se fosse dado")
        _r, confirmacao = self._corrigir(pedido, numero="121", motivo_email="idosa, não usa e-mail")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.t_numero, "121")
        self.assertEqual(pedido.t_sem_email_motivo, "idosa, não usa e-mail")
