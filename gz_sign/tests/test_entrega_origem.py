# -*- coding: utf-8 -*-
"""Ganchos da origem no gz_sign: a origem assume a entrega do link e ajusta texto e finalidade do
WhatsApp (decisao_admin §2.6, §3: A2). Dona: AD1S (onda a1).

**O defeito (A2, "uma porta só").** O núcleo gerava o token e mandava o link no envio; o
autoatendimento gerava OUTRO token no "Assinar agora" — e o link que tinha acabado de chegar pelo
WhatsApp deixava de valer (o token é um por signatário, guardado só em hash). Com o gancho
`_gz_sign_entrega_propria`, a origem que tem fluxo próprio diz "eu entrego": o núcleo não gera token
nem manda nada, e o token só nasce no clique. Com `_gz_sign_whatsapp`, a origem põe o rodapé dela e
marca a finalidade ("processo") de todo WhatsApp do núcleo sobre o pedido dela.

O `gz_sign` é genérico (RH, aceite, consentimento também usam): quem NÃO implementa os ganchos
recebe exatamente o comportamento de antes — é o que os testes de guarda travam.

Origem de teste: `res.partner`, com o gancho posto na classe por `patch.object(..., create=True)`.
"""
import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

ENVIO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
FONE = "48999520001"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1s")
class TestEntregaOrigem(TransactionCase):
    """Testes da tarefa AD1S."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("link_email", "True"), ("link_whatsapp", "True"),
                             ("codigo_exigir", False), ("codigo_email", False),
                             ("codigo_whatsapp", "True"), ("lembrete_ativo", "True"),
                             ("lembrete_intervalo_dias", "2"), ("lembrete_max", "3"),
                             ("validade_dias", "0")):
            icp.set_param("gz_sign." + chave, valor)
        remendo = patch.object(type(self.env["gz.sign.request"]),
                               "_gz_whatsapp_configurado", lambda *a, **k: True)
        remendo.start()
        self.addCleanup(remendo.stop)
        remendo_envio = patch(ENVIO, return_value={"status": "sent"})
        self.envio = remendo_envio.start()
        self.addCleanup(remendo_envio.stop)
        self.parceiro = self.env["res.partner"].create({"name": "Origem AD1S"})

    # ── apoio ──────────────────────────────────────────────────────────
    def _gancho(self, nome, funcao):
        """Põe o gancho na origem de teste (`res.partner`) só durante o bloco."""
        return patch.object(type(self.env["res.partner"]), nome, funcao,
                            create=True)

    def _pedido(self, **origem):
        vals = {"documento": base64.b64encode(b"%PDF-1.4 origem"),
                "documento_nome": "termo.pdf", "assunto": "Termo AD1S",
                "exigir_codigo": False,
                "signatario_ids": [(0, 0, {"nome": "Ana Origem",
                                           "email": "ana.origem@teste.com",
                                           "telefone": FONE})]}
        vals.update(origem)
        return self.env["gz.sign.request"].create(vals)

    def _da_origem(self):
        return self._pedido(res_model="res.partner", res_id=self.parceiro.id)

    def _emails(self, signatarios):
        return self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.signer"), ("res_id", "in", signatarios.ids)])

    def _notas(self, pedido):
        return pedido.log_ids.mapped(lambda l: l.notas or "")

    def _chamadas_do_fone(self):
        return [c for c in self.envio.call_args_list if c.args[1] == FONE]

    # ── vermelhos ──────────────────────────────────────────────────────
    def test_origem_assume_a_entrega(self):
        """Origem que entrega o link: nenhum token, nenhum e-mail ou WhatsApp, `link_enviado_em`
        intocado, e a trilha diz quem entregou. Antes, o núcleo gerava o token e mandava o link — e
        o token do "Assinar agora" matava esse link (A2)."""
        chamadas = []

        def entrega(registro, pedido, signatarios, reenvio=False, lembrete=False):
            chamadas.append((registro, pedido, signatarios, reenvio, lembrete))
            return True

        pedido = self._da_origem()
        signatario = pedido.signatario_ids
        with self._gancho("_gz_sign_entrega_propria", entrega):
            pedido.action_enviar()

        self.assertEqual(len(chamadas), 1, "A origem decide a entrega, uma vez por envio")
        registro, recebido, signatarios, reenvio, lembrete = chamadas[0]
        self.assertEqual(registro, self.parceiro)
        self.assertTrue(registro.env.su, "A origem é lida em sudo (portal e rotina não a leem)")
        self.assertEqual(recebido, pedido)
        self.assertEqual(signatarios, signatario)
        self.assertFalse(reenvio)
        self.assertFalse(lembrete)
        self.assertEqual(pedido.state, "enviado", "O pedido segue enviado e com documento congelado")
        self.assertTrue(pedido.documento_hash)
        self.assertFalse(signatario.token_hash, "O token só nasce quando a origem pedir (no clique)")
        self.assertFalse(signatario.link_enviado_em,
                         "Sem carimbo de envio, o lembrete do núcleo pula este signatário")
        self.envio.assert_not_called()
        self.assertFalse(self._emails(signatario), "Nenhum e-mail com link na fila")
        notas = self._notas(pedido)
        self.assertTrue([n for n in notas if n.startswith(
            "Link entregue pela origem (%s)" % self.parceiro.display_name)
            and "Ana Origem" in n], notas)
        self.assertFalse([n for n in notas if "Link enviado a" in n], notas)

        # `_gz_origem`: o registro em sudo; None quando não há origem viva.
        self.assertEqual(pedido._gz_origem(), self.parceiro)
        self.assertTrue(pedido._gz_origem().env.su)
        apagado = self.env["res.partner"].create({"name": "Origem apagada"})
        id_apagado = apagado.id
        apagado.unlink()
        for origem in ({}, {"res_model": "res.partner", "res_id": id_apagado},
                       {"res_model": "gz.modelo.que.nao.existe", "res_id": 1}):
            with self.subTest(origem=origem):
                self.assertIsNone(self._pedido(**origem)._gz_origem())

    def test_origem_ajusta_texto_e_finalidade(self):
        """Todo WhatsApp do núcleo sobre o pedido (link, código, aviso de cancelamento) passa pela
        origem: sai o texto que ela devolve, com a finalidade que ela devolve. Antes, saía o texto
        global do gz_sign, sem rodapé da unidade, e o opt-out de divulgação barrava o código."""
        recebidos = []

        def ajusta(registro, pedido, texto, origem):
            recebidos.append((registro, pedido, texto, origem))
            return texto + "\nRODAPÉ DA UNIDADE", "processo"

        pedido = self._da_origem()
        signatario = pedido.signatario_ids
        with self._gancho("_gz_sign_whatsapp", ajusta):
            pedido.action_enviar()
            enviado, _msg = signatario.gz_enviar_codigo()
            pedido.with_context(gz_sign_avisar=True).action_cancelar()

        self.assertTrue(enviado)
        self.assertEqual([r[3] for r in recebidos],
                         ["gz_sign_link", "gz_sign_codigo", "gz_sign_cancelado"])
        for registro, recebido, _texto, _origem in recebidos:
            self.assertEqual(registro, self.parceiro)
            self.assertTrue(registro.env.su)
            self.assertEqual(recebido, pedido)
        self.assertIn("/gz/sign/", recebidos[0][2], "A origem recebe o texto que o núcleo montou")
        chamadas = self._chamadas_do_fone()
        self.assertEqual(len(chamadas), 3)
        for chamada, (_r, _p, texto, origem) in zip(chamadas, recebidos):
            self.assertEqual(chamada.args[2], texto + "\nRODAPÉ DA UNIDADE")
            esperado = {"source": origem, "finalidade": "processo"}
            if origem == "gz_sign_codigo":
                esperado["codigo"] = True       # FW1: o código sai também no modo restrito
            self.assertEqual(chamada.kwargs, esperado)
        # O link continua sendo do núcleo (só o texto mudou): token e carimbo existem.
        self.assertTrue(signatario.token_hash)
        self.assertTrue(signatario.link_enviado_em)

    def test_reenvio_passa_reenvio_true(self):
        """Reenvio (do pedido e do signatário) e lembrete chegam à origem com as marcas certas, e o
        lembrete assumido pela origem conta para o teto de lembretes do núcleo."""
        chamadas = []

        def entrega(registro, pedido, signatarios, reenvio=False, lembrete=False):
            if pedido.id == alvo.id:
                chamadas.append((signatarios, reenvio, lembrete))
            return True

        alvo = self._da_origem()
        signatario = alvo.signatario_ids
        with self._gancho("_gz_sign_entrega_propria", entrega):
            alvo.action_enviar()
            alvo.action_reenviar()
            signatario.action_gz_reenviar()
            # Signatário de antes da troca (link já carimbado pelo núcleo): o lembrete diário o
            # alcança, e quem decide a entrega é a origem.
            signatario.sudo().link_enviado_em = fields.Datetime.now() - timedelta(days=10)
            self.env["gz.sign.request"]._cron_gz_sign_diario()

        self.assertEqual([(r, l) for _s, r, l in chamadas],
                         [(False, False), (True, False), (True, False), (True, True)])
        for signatarios, _r, _l in chamadas:
            self.assertEqual(signatarios, signatario)
        self.assertEqual(signatario.lembretes_enviados, 1,
                         "Lembrete entregue pela origem conta: o teto do núcleo continua valendo")
        self.assertFalse(signatario.token_hash)
        self.assertFalse(self._chamadas_do_fone())
        self.assertFalse(self._emails(signatario))

    # ── guardas (verdes também no código antigo) ───────────────────────
    def test_sem_gancho_entrega_como_antes(self):
        """Sem origem, origem sem os ganchos, origem apagada, modelo que não existe, gancho que
        devolve False e gancho que devolve "geral": entrega exatamente como antes — token, carimbo,
        e-mail na fila, WhatsApp com o texto do núcleo e sem `finalidade`."""
        apagado = self.env["res.partner"].create({"name": "Origem apagada"})
        id_apagado = apagado.id
        apagado.unlink()
        origem_teste = {"res_model": "res.partner", "res_id": self.parceiro.id}
        casos = [
            ("sem origem", {}, {}),
            ("origem sem gancho", origem_teste, {}),
            ("origem apagada", {"res_model": "res.partner", "res_id": id_apagado}, {}),
            ("modelo inexistente", {"res_model": "gz.modelo.que.nao.existe", "res_id": 1}, {}),
            ("gancho devolve False", origem_teste,
             {"_gz_sign_entrega_propria": lambda *a, **k: False}),
            ("gancho devolve verdadeiro que não é True", origem_teste,
             {"_gz_sign_entrega_propria": lambda *a, **k: 1}),
            ("whatsapp geral", origem_teste,
             {"_gz_sign_whatsapp": lambda registro, pedido, texto, origem: (texto, "geral")}),
        ]
        for nome, origem, ganchos in casos:
            with self.subTest(caso=nome):
                self.envio.reset_mock()
                pedido = self._pedido(**origem)
                signatario = pedido.signatario_ids
                remendos = [self._gancho(g, f) for g, f in ganchos.items()]
                for remendo in remendos:
                    remendo.start()
                try:
                    pedido.action_enviar()
                finally:
                    for remendo in remendos:
                        remendo.stop()
                self.assertTrue(signatario.token_hash)
                self.assertTrue(signatario.link_enviado_em)
                self.assertEqual(signatario.lembretes_enviados, 0)
                self.assertTrue(self._emails(signatario))
                chamadas = self._chamadas_do_fone()
                self.assertEqual(len(chamadas), 1)
                self.assertIn("/gz/sign/", chamadas[0].args[2])
                self.assertNotIn("RODAPÉ", chamadas[0].args[2])
                self.assertEqual(chamadas[0].kwargs, {"source": "gz_sign_link"},
                                 "Sem gancho, a chamada ao WhatsApp é a de sempre")
                notas = self._notas(pedido)
                self.assertTrue([n for n in notas if "Link enviado a" in n], notas)
                self.assertFalse([n for n in notas if "entregue pela origem" in n], notas)

    def test_avisar_origem_segue_igual(self):
        """`_gz_avisar_origem` passou a ler a origem por `_gz_origem`: o gancho de cancelamento
        continua chegando ao registro de origem, em sudo, e origem apagada não quebra."""
        avisos = []

        def cancelado(registro, pedido):
            avisos.append((registro, registro.env.su, pedido))

        pedido = self._da_origem()
        with self._gancho("_gz_sign_cancelado", cancelado):
            pedido.action_enviar()
            pedido.action_cancelar()
        self.assertEqual(avisos, [(self.parceiro, True, pedido)])
        self.assertEqual(pedido.origem_nome, self.parceiro.display_name)

        apagado = self.env["res.partner"].create({"name": "Origem apagada"})
        orfao = self._pedido(res_model="res.partner", res_id=apagado.id)
        apagado.unlink()
        orfao.invalidate_recordset(["origem_nome"])
        self.assertEqual(orfao.origem_nome, "")
        orfao.action_enviar()
        orfao.action_cancelar()
        self.assertEqual(orfao.state, "cancelado")
