# -*- coding: utf-8 -*-
"""FN3 (21/10/2026, pacote 2110b): a fila do processo reconfere o pedido na hora de enviar —
`decisao_n3.md`.

O defeito (visto com a rotina ligada e o WhatsApp simulado, na 2110a já em produção): no funil
curto o pedido é ENVIADO na T4 (a pessoa vai para "Revise e assine") e ASSINADO na T5 (vai para as
fotos). A rotina da fila roda logo depois de cada fato (`_trigger`) e mandava, com a pessoa ainda na
página: "Falta 1 passo: assinar o termo" (o "recebido" do fluxo antigo, em que o envio era o último
passo) enquanto ela assinava, e "enviado para aprovação… ainda faltam: a foto da conta de luz e a
foto do documento" enquanto ela tirava as fotos. As duas chegavam depois de ela ter assinado e
mandado as fotos.

A correção (pela causa): enquanto a pessoa ainda pode terminar o passo NA PÁGINA, a mensagem desse
passo espera (`_gz_espera_na_pagina`); toda mensagem é reconferida no envio contra o pedido de agora
e, se não vale mais, é descartada com o motivo ("Descartada: já assinou."); e os fatos "assinou" e
"enviou os documentos" reconferem na hora as pendentes (`_gz_fila_reconferir`).

O WhatsApp é SEMPRE simulado. Os termos são reais."""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from .test_cadastro_titular import _foto
from .test_m2_funil_curto import _M2

FALTA_ASSINAR = "Falta 1 passo"
APROVACAO = "foi enviado para aprovação"
AINDA_FALTAM = "ainda faltam"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn3")
class TestN3FilaReconfere(_M2, HttpCase):

    def _rpc(self, url, **params):
        resultado = super()._rpc(url, **params)
        self.env.invalidate_all()               # a página gravou noutro ambiente
        return resultado

    def _rodar_fila(self):
        super()._rodar_fila()
        self.env.invalidate_all()

    def _envio(self, adesao, momento):
        return adesao.sudo().envio_ids.filtered(lambda e: e.momento == momento)

    def _vencer(self, envio):
        """A espera do envio passou (a rotina o pega na próxima rodada)."""
        envio.sudo().write({"proxima_em": fields.Datetime.now() - timedelta(seconds=1)})

    def _fotos_e_enviar_agora(self):
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={
            "tipo_documento": "cnh", "foto_documento": _foto((20, 30, 200))})["ok"])
        f = self._rpc("/adesao/api/fotos", dados={}, concluir=True)
        self.assertTrue(f["ok"], f)

    # ── O que o vídeo viu ───────────────────────────────────────────────
    def test_assina_e_manda_as_fotos_sem_mensagem_velha(self):
        """A rotina roda depois de cada fato (como em produção): nenhuma mensagem de um passo que a
        pessoa já fez na página; a cópia do termo sai na hora; o "enviado para aprovação" sai
        depois das fotos, sem "ainda faltam"."""
        _r, adesao = self._ate_revisar()
        self._rodar_fila()                      # a pessoa está na T5
        self.assertFalse(self._textos(FALTA_ASSINAR),
                         "o 'Falta 1 passo: assinar' não sai com a pessoa na tela de assinar")
        self.assertTrue(self._assinar()["ok"])
        self._rodar_fila()                      # a pessoa está na T6
        self.assertEqual(len(self._textos("foi assinado agora")), 1, "a cópia sai na hora")
        self.assertFalse(self._textos(APROVACAO), "o 'em aprovação' espera as fotos")
        self.assertFalse(self._textos(AINDA_FALTAM))
        self._fotos_e_enviar_agora()
        self._rodar_fila()
        aprovacao = self._textos(APROVACAO)
        self.assertEqual(len(aprovacao), 1, aprovacao)
        self.assertNotIn(AINDA_FALTAM, aprovacao[0])
        self.assertNotIn("assim que recebermos", aprovacao[0])
        self.assertFalse(self._textos(FALTA_ASSINAR))
        self.assertFalse(self._textos("Documentos que faltam"))
        # o "recebido" ficou registrado como descartado, com o motivo
        recebido = self._envio(adesao, "recebido")
        self.assertEqual(recebido.estado, "cancelado")
        self.assertEqual(recebido.erro, "Descartada: já assinou.")
        # a ordem que chega ao associado: cópia e depois a aprovação
        textos = [t for _f, t in self.enviados if "código Convsul" not in t]
        self.assertEqual(len(textos), 2, textos)
        self.assertIn("foi assinado agora", textos[0])
        self.assertIn(APROVACAO, textos[1])

    def test_quem_para_na_tela_de_assinar_recebe_o_link_depois(self):
        """Quem NÃO assina recebe o "Falta 1 passo" com o link, quando a janela da página passa."""
        _r, adesao = self._ate_revisar(dependentes=[])
        self._rodar_fila()
        recebido = self._envio(adesao, "recebido")
        self.assertEqual(recebido.estado, "pendente")
        self.assertGreater(recebido.proxima_em, fields.Datetime.now(), "espera a página")
        self.assertFalse(self._textos(FALTA_ASSINAR))
        adesao.sudo().write({"autenticado_em": fields.Datetime.now() - timedelta(minutes=31)})
        self._vencer(recebido)
        self._rodar_fila()
        textos = self._textos(FALTA_ASSINAR)
        self.assertEqual(len(textos), 1, "passou a janela sem assinar: o link vai")
        self.assertIn("/adesao/r/%s/" % adesao.id, textos[0])
        self.assertEqual(recebido.estado, "enviado")

    def test_quem_para_na_tela_das_fotos_recebe_a_aprovacao_com_o_que_falta(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self._rodar_fila()
        aprovacao = self._envio(adesao, "em_aprovacao")
        self.assertEqual(aprovacao.estado, "pendente")
        self.assertFalse(self._textos(APROVACAO))
        marcas = dict(adesao.funil_marcas)
        marcas["t6"] = fields.Datetime.to_string(fields.Datetime.now() - timedelta(minutes=31))
        adesao.sudo().write({"funil_marcas": marcas})
        self._vencer(aprovacao)
        self._rodar_fila()
        textos = self._textos(APROVACAO)
        self.assertEqual(len(textos), 1)
        self.assertIn("ainda faltam: a foto da conta de luz e a foto do documento", textos[0])

    # ── O que não pode quebrar ──────────────────────────────────────────
    def test_enviar_depois_manda_o_link_na_hora(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self._rodar_fila()
        self.assertFalse(self._textos(APROVACAO))
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="depois")["ok"])
        self._rodar_fila()
        self.assertEqual(len(self._textos("/adesao/documentos/%s/" % adesao.id)), 1,
                         "o link das fotos sai na hora")
        # FN4 (decisão 2 da n4): uma mensagem só — o "em aprovação" que esperava a tela das fotos
        # é descartado (o link diz o que falta); era a DECISÃO A VALIDAR 2 da FN3.
        self.assertFalse(self._textos(APROVACAO), "o link das fotos é a única mensagem")
        self.assertEqual(self._envio(adesao, "em_aprovacao").erro,
                         "Descartada: já recebeu o link dos documentos.")

    def test_levo_na_recepcao_solta_a_aprovacao_sem_lembretes(self):
        self.unidade.write({"gz_adesao_docs_lembrete_horas": 24, "gz_adesao_docs_lembretes_max": 3})
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        self._rodar_fila()
        self.assertFalse(self._textos(APROVACAO))
        self.assertTrue(self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")["ok"])
        self._rodar_fila()
        self.assertEqual(len(self._textos(APROVACAO)), 1)
        self.assertFalse(adesao._gz_lembrar("documentos_faltam",
                                            fields.Datetime.now() + timedelta(days=10)))
        self.assertFalse(self._envio(adesao, "documentos_faltam"))

    def test_pedido_de_antes_da_2110a_nao_espera(self):
        """O fluxo antigo (sem a página do funil curto) não muda: a mensagem sai na hora."""
        _r, adesao = self._ate_revisar(dependentes=[])
        adesao.sudo().write({"autenticado_em": False, "funil_marcas": False})
        recebido = self._envio(adesao, "recebido")
        self._vencer(recebido)
        self._rodar_fila()
        self.assertEqual(len(self._textos(FALTA_ASSINAR)), 1)
        self.assertFalse(adesao.sudo()._gz_espera_na_pagina("recebido"))

    # ── Os fatos cancelam as pendentes; a fila de hoje é descartada no envio ──
    def test_assinar_cancela_o_lembrete_que_estava_na_fila(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        lembrete = adesao.sudo()._gz_avisar("assinar_lembrete", chave="assinar_lembrete:1")
        self.assertEqual(lembrete.estado, "pendente")
        self.assertTrue(self._assinar()["ok"])
        self.assertEqual(lembrete.estado, "cancelado", "o fato 'assinou' cancela na hora")
        self.assertEqual(lembrete.erro, "Descartada: já assinou.")
        self.assertEqual(self._envio(adesao, "recebido").erro, "Descartada: já assinou.")

    def test_enviar_os_documentos_cancela_o_lembrete_de_documentos(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        self.assertTrue(self._assinar()["ok"])
        lembrete = adesao.sudo()._gz_avisar("documentos_faltam", chave="documentos_faltam:1")
        self.assertEqual(lembrete.estado, "pendente")
        self._fotos_e_enviar_agora()
        self.assertEqual(lembrete.estado, "cancelado")
        self.assertEqual(lembrete.erro, "Descartada: já enviou os documentos.")
        self._rodar_fila()
        self.assertFalse(self._textos("ainda precisamos de"))

    def test_a_fila_de_hoje_e_descartada_no_envio(self):
        """Produção: a mensagem que entrou na fila antes da 2110b e deixou de valer (o fato
        aconteceu sem a reconferência) é descartada pela rotina, com o motivo, sem migração."""
        _r, adesao = self._ate_revisar(dependentes=[])
        lembrete = adesao.sudo()._gz_avisar("assinar_lembrete", chave="assinar_lembrete:1")
        modelo = type(self.env["gz.clinica.adesao"])
        with patch.object(modelo, "_gz_fila_reconferir", lambda self: True, create=True):
            self.assertTrue(self._assinar()["ok"])
        self.assertEqual(lembrete.estado, "pendente")
        self._vencer(lembrete | self._envio(adesao, "recebido"))
        self._rodar_fila()
        for envio in (lembrete, self._envio(adesao, "recebido")):
            with self.subTest(momento=envio.momento):
                self.assertEqual(envio.estado, "cancelado")
                self.assertEqual(envio.erro, "Descartada: já assinou.")
        self.assertFalse(self._textos("só vai para aprovação depois da sua assinatura"))
        self.assertFalse(self._textos(FALTA_ASSINAR))
