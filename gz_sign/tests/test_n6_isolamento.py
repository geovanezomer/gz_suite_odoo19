# -*- coding: utf-8 -*-
"""FN6 (21/10/2026, pacote 2110b): o gancho da origem num savepoint; concorrência sobe.

Medido na FN5 (`notas_n5.md`, "DECISÃO A VALIDAR" 5): `_gz_avisar_origem` chamava o gancho da
origem dentro de `try/except Exception` SEM savepoint. Erro de banco no gancho (serialização,
trava, SQL, constraint) era registrado no log e engolido, mas a transação ficava abortada: a
assinatura terminava em "current transaction is aborted" e a pessoa via erro. Agora
(`gz_sign/isolamento.py`, `gz_sign_isolado`):

* (a) erro comum do gancho: registrado e desfeito SÓ nele; a assinatura conclui e a transação
  segue utilizável (com nota no pedido: a origem não registrou);
* (b) erro de banco no gancho (SQL inválido, constraint, erro que a origem engoliu e deixou a
  transação abortada): o mesmo — a assinatura conclui (antes abortava);
* (c) erro de concorrência do PostgreSQL (a lista do `odoo.service.model.retrying`): sobe, e pela
  rota o Odoo repete a requisição inteira — a assinatura conclui com o gancho feito.
* O mesmo critério nos outros `try/except Exception` do caminho que a pessoa dispara: o WhatsApp
  (código e link), a montagem do PDF assinado, o hash da cotação (aceite nativo) e a cópia de
  conclusão por e-mail.

Rodar: --test-tags gz_up_fn6
"""
import base64
from unittest.mock import patch

from psycopg2 import errorcodes
from psycopg2.errors import DeadlockDetected, LockNotAvailable, SerializationFailure

from odoo.exceptions import ConcurrencyError, UserError
from odoo.sql_db import db_connect
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .test_e1_selo_por_empresa import gz_pdf_teste

LOG_REQUEST = "odoo.addons.gz_sign.models.gz_sign_request"


def _erro_pg(classe, codigo):
    """Erro do PostgreSQL com o `pgcode` (o `retrying` do Odoo lê o código) — como no
    `odoo/addons/test_http/controllers.py`."""
    erro = classe()
    erro.__setstate__({"pgcode": codigo})
    return erro


def _transacao_utilizavel(caso):
    caso.env.cr.execute("SELECT 1")
    caso.assertEqual(caso.env.cr.fetchone(), (1,), "a transação ficou abortada")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fn6")
class TestN6GanchoDaOrigem(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("codigo_exigir", False), ("link_email", "True"),
                             ("link_whatsapp", False), ("copia_conclusao", False),
                             ("percorrer_documento", False), ("leitura_obrigatoria", False)):
            icp.set_param("gz_sign." + chave, valor)
        cls.parceiro = cls.env["res.partner"].create({"name": "Origem N6", "ref": "antes"})

    def setUp(self):
        super().setUp()
        self.chamadas = []
        self.gancho = lambda registro, pedido: True
        Parceiro = type(self.env["res.partner"])
        caso = self

        def concluido(registro, pedido):
            caso.chamadas.append(("_gz_sign_concluido", registro.id, pedido.id))
            return caso.gancho(registro, pedido)

        def cancelado(registro, pedido):
            caso.chamadas.append(("_gz_sign_cancelado", registro.id, pedido.id))
            return caso.gancho(registro, pedido)
        for nome, valor in (
                ("_gz_sign_concluido", concluido), ("_gz_sign_cancelado", cancelado),
                ("_gz_sign_signatarios",
                 lambda r: [{"nome": "Ana N6", "email": "ana.n6@example.com"}]),
                ("_gz_sign_documento", lambda r: (gz_pdf_teste("Documento N6"), "n6.pdf"))):
            remendo = patch.object(Parceiro, nome, valor, create=True)
            remendo.start()
            self.addCleanup(remendo.stop)

    # ── apoio ──────────────────────────────────────────────────────────
    def _pedido(self):
        """Pedido DA origem (criado pelo fluxo dela, em `sudo`), enviado."""
        pedido = self.env["gz.sign.servico"].gz_preparar(self.parceiro)
        pedido = pedido.sudo()
        pedido.action_enviar()
        self.assertTrue(pedido.gz_pela_origem)
        return pedido

    def _assinar(self, pedido):
        signatario = pedido.signatario_ids
        return signatario._gz_registrar_assinatura(aceite="Ana N6")

    def _estado(self, pedido):
        self.env.cr.execute("SELECT state FROM gz_sign_request WHERE id = %s", (pedido.id,))
        return self.env.cr.fetchone()[0]

    def _notas_sem_efeito(self, pedido):
        pedido.invalidate_recordset(["message_ids"])
        return pedido.message_ids.filtered(lambda m: "não registrou" in (m.body or ""))

    # ── (a) erro comum: desfeito só no gancho ──────────────────────────
    def test_a_erro_comum_do_gancho_desfeito_so_nele(self):
        def gancho(registro, pedido):
            registro.write({"ref": "efeito do gancho"})
            raise UserError("a origem recusou")
        self.gancho = gancho
        pedido = self._pedido()
        with self.assertLogs(LOG_REQUEST, "ERROR") as logs:
            self.assertTrue(self._assinar(pedido))
        _transacao_utilizavel(self)
        self.env.flush_all()
        self.assertEqual(self._estado(pedido), "assinado", "a assinatura não foi gravada")
        self.assertEqual(len(self.chamadas), 1)
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.ref, "antes",
                         "o que o gancho fez antes do erro ficou gravado (sem savepoint)")
        self.assertTrue(any("falhou ao receber _gz_sign_concluido" in linha and
                            "a origem recusou" in linha for linha in logs.output), logs.output)
        self.assertTrue(self._notas_sem_efeito(pedido),
                        "o pedido não diz que a origem ficou sem a conclusão")

    def test_a_guarda_gancho_que_funciona_fica_gravado(self):
        """GUARDA: o gancho que corre bem grava o efeito, sem nota."""
        def gancho(registro, pedido):
            registro.write({"ref": "concluído pela assinatura"})
        self.gancho = gancho
        pedido = self._pedido()
        self.assertTrue(self._assinar(pedido))
        self.env.flush_all()
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.ref, "concluído pela assinatura")
        self.assertEqual(self._estado(pedido), "assinado")
        self.assertFalse(self._notas_sem_efeito(pedido))

    # ── (b) erro de banco: a assinatura conclui ────────────────────────
    def test_b_erro_de_banco_no_gancho_assinatura_conclui(self):
        def sql_invalido(registro, pedido):
            registro.env.cr.execute("SELECT coluna_que_nao_existe_n6 FROM res_partner")

        def constraint(registro, pedido):
            registro.write({"ref": "efeito do gancho"})
            registro.env.cr.execute("INSERT INTO res_partner (id) VALUES (NULL)")

        def origem_engoliu(registro, pedido):
            # o formato da produção: a origem registra o erro e segue, com a transação abortada
            try:
                registro.env.cr.execute("SELECT coluna_que_nao_existe_n6 FROM res_partner")
            except Exception:  # noqa: BLE001
                pass
        for rotulo, gancho in (("SQL inválido", sql_invalido), ("constraint", constraint),
                               ("erro engolido pela origem", origem_engoliu)):
            with self.subTest(rotulo):
                self.gancho = gancho
                pedido = self._pedido()
                with mute_logger("odoo.sql_db"), self.assertLogs(LOG_REQUEST, "ERROR"):
                    self.assertTrue(self._assinar(pedido))
                _transacao_utilizavel(self)
                self.env.flush_all()
                self.assertEqual(self._estado(pedido), "assinado")
                self.parceiro.invalidate_recordset()
                self.assertEqual(self.parceiro.ref, "antes")

    def test_b_cancelar_com_erro_de_banco_no_gancho(self):
        """O mesmo gancho isolado no cancelamento (botão de quem enviou)."""
        self.gancho = lambda registro, pedido: registro.env.cr.execute(
            "SELECT coluna_que_nao_existe_n6 FROM res_partner")
        pedido = self._pedido()
        with mute_logger("odoo.sql_db"), self.assertLogs(LOG_REQUEST, "ERROR"):
            pedido.action_cancelar()
        _transacao_utilizavel(self)
        self.env.flush_all()
        self.assertEqual(self._estado(pedido), "cancelado")

    def test_b_http_assinatura_com_erro_de_banco_no_gancho(self):
        """Pela página da pessoa: antes, "current transaction is aborted" e erro na tela."""
        self.gancho = lambda registro, pedido: registro.env.cr.execute(
            "SELECT coluna_que_nao_existe_n6 FROM res_partner")
        pedido = self._pedido()
        token = pedido.signatario_ids._gz_gerar_token()
        self.env.flush_all()
        with mute_logger("odoo.sql_db", "odoo.http"), self.assertLogs(LOG_REQUEST, "ERROR"):
            resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                     data={"aceite": "Ana N6", "conferido": "1"})
        self.assertEqual(resposta.status_code, 200, resposta.text[:300])
        self.assertIn("Assinatura registrada", resposta.text)
        self.assertEqual(self._estado(pedido), "assinado")

    # ── (c) concorrência: sobe para o retry ────────────────────────────
    def test_c_concorrencia_no_gancho_sobe(self):
        def causa(registro, pedido):
            raise UserError("tente de novo") from _erro_pg(
                SerializationFailure, errorcodes.SERIALIZATION_FAILURE)
        casos = (
            ("serialização", SerializationFailure,
             _erro_pg(SerializationFailure, errorcodes.SERIALIZATION_FAILURE)),
            ("deadlock", DeadlockDetected,
             _erro_pg(DeadlockDetected, errorcodes.DEADLOCK_DETECTED)),
            ("trava", LockNotAvailable, _erro_pg(LockNotAvailable, errorcodes.LOCK_NOT_AVAILABLE)),
            ("ConcurrencyError do Odoo", ConcurrencyError, ConcurrencyError("concorrência")),
        )
        for rotulo, classe, erro in casos:
            with self.subTest(rotulo):
                def gancho(registro, pedido, erro=erro):
                    registro.write({"ref": "efeito do gancho"})
                    raise erro
                self.gancho = gancho
                pedido = self._pedido()
                with self.assertRaises(classe):
                    self._assinar(pedido)
                _transacao_utilizavel(self)     # o savepoint do gancho foi desfeito
                self.parceiro.invalidate_recordset()
                self.assertEqual(self.parceiro.ref, "antes")
        with self.subTest("concorrência como causa de outro erro"):
            self.gancho = causa
            with self.assertRaises(SerializationFailure):
                self._assinar(self._pedido())

    def test_c_trava_de_verdade_no_gancho_sobe(self):
        """Uma trava real (outra conexão segura a linha; `lock_timeout` no gancho): o PostgreSQL
        aborta a transação — antes, engolido, "current transaction is aborted"; agora sobe a
        `LockNotAvailable` com o savepoint desfeito."""
        outra = db_connect(self.env.cr.dbname).cursor()
        try:
            outra.execute("SELECT id FROM res_lang ORDER BY id LIMIT 1 FOR UPDATE NOWAIT")
            linha = outra.fetchone()[0]

            def gancho(registro, pedido):
                registro.env.cr.execute("SET LOCAL lock_timeout = '200ms'")
                registro.env.cr.execute("SELECT id FROM res_lang WHERE id = %s FOR UPDATE",
                                        (linha,))
            self.gancho = gancho
            pedido = self._pedido()
            with mute_logger("odoo.sql_db"), self.assertRaises(LockNotAvailable):
                self._assinar(pedido)
            _transacao_utilizavel(self)
        finally:
            outra.rollback()
            outra.close()

    def test_c_http_concorrencia_repete_a_requisicao(self):
        """Pela página: a recusa de concorrência no gancho faz o Odoo repetir a requisição
        (`retrying`); na segunda vez o gancho corre e a assinatura conclui com o efeito."""
        tentativas = []

        def gancho(registro, pedido):
            tentativas.append(pedido.id)
            if len(tentativas) == 1:
                raise _erro_pg(SerializationFailure, errorcodes.SERIALIZATION_FAILURE)
            registro.write({"ref": "concluído na segunda tentativa"})
        self.gancho = gancho
        pedido = self._pedido()
        token = pedido.signatario_ids._gz_gerar_token()
        self.env.flush_all()
        with mute_logger("odoo.service.model", "odoo.http"):
            resposta = self.url_open("/gz/sign/%s/assinar" % token,
                                     data={"aceite": "Ana N6", "conferido": "1"})
        self.assertEqual(resposta.status_code, 200, resposta.text[:300])
        self.assertIn("Assinatura registrada", resposta.text)
        self.assertEqual(len(tentativas), 2, "o Odoo não repetiu a requisição")
        self.assertEqual(self._estado(pedido), "assinado")
        self.parceiro.invalidate_recordset()
        self.assertEqual(self.parceiro.ref, "concluído na segunda tentativa")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fn6")
class TestN6CaminhoDaPessoa(HttpCase):
    """Item 3: os outros `try/except Exception` do caminho que a pessoa dispara."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("codigo_exigir", False), ("link_email", "True"),
                             ("link_whatsapp", False), ("copia_conclusao", "True")):
            icp.set_param("gz_sign." + chave, valor)
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Avulso N6")),
            "documento_nome": "avulso_n6.pdf", "assunto": "Avulso N6",
            "signatario_ids": [(0, 0, {"nome": "Bia N6", "email": "bia.n6@example.com",
                                       "telefone": "+5548999990606"})],
        })

    def _sql_invalido(self, *args, **kwargs):
        self.env.cr.execute("SELECT coluna_que_nao_existe_n6 FROM res_partner")

    def _sql_engolido(self, *args, **kwargs):
        try:
            self.env.cr.execute("SELECT coluna_que_nao_existe_n6 FROM res_partner")
        except Exception:  # noqa: BLE001
            pass

    def _serializacao(self, *args, **kwargs):
        raise _erro_pg(SerializationFailure, errorcodes.SERIALIZATION_FAILURE)

    # ── WhatsApp (código, link) ────────────────────────────────────────
    def test_whatsapp_erro_de_banco_nao_aborta_e_concorrencia_sobe(self):
        try:
            from odoo.addons.whatsapp_mkt.models import wl_provider  # noqa: F401
        except ImportError:
            self.skipTest("whatsapp_mkt fora do caminho")
        Pedido = type(self.env["gz.sign.request"])
        with patch.object(Pedido, "_gz_whatsapp_configurado", lambda self: True):
            alvo = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
            with patch(alvo, side_effect=self._sql_invalido), mute_logger("odoo.sql_db"), \
                    self.assertLogs("odoo.addons.gz_sign", "ERROR"):
                motivos = []
                ok = self.pedido._gz_whatsapp_enviar("+5548999990606", "código 123",
                                                     "gz_sign_codigo", motivos)
            self.assertFalse(ok)
            self.assertTrue(motivos, "o motivo da falha não voltou")
            _transacao_utilizavel(self)
            with patch(alvo, side_effect=self._serializacao), \
                    self.assertRaises(SerializationFailure):
                self.pedido._gz_whatsapp_enviar("+5548999990606", "código 123",
                                                "gz_sign_codigo", [])
            _transacao_utilizavel(self)

    # ── montagem do PDF assinado ───────────────────────────────────────
    def test_montagem_com_erro_de_banco_fica_com_o_original(self):
        Pedido = type(self.env["gz.sign.request"])
        with patch.object(Pedido, "_gz_pagina_trilha", self._sql_invalido), \
                mute_logger("odoo.sql_db"), \
                self.assertLogs("odoo.addons.gz_sign.models.gz_sign_pdf", "ERROR"):
            self.pedido._gz_montar_documento_assinado()
        _transacao_utilizavel(self)
        self.env.flush_all()
        self.assertTrue(self.pedido.documento_assinado, "o pedido ficou sem documento")
        with patch.object(Pedido, "_gz_pagina_trilha", self._serializacao), \
                self.assertRaises(SerializationFailure):
            self.pedido._gz_montar_documento_assinado()
        _transacao_utilizavel(self)

    # ── hash da cotação (aceite nativo do portal) ──────────────────────
    def test_hash_da_cotacao_com_erro_de_banco(self):
        cotacao = self.env["sale.order"].create({
            "partner_id": self.env["res.partner"].create({"name": "Cliente N6"}).id})
        Relatorio = type(self.env["ir.actions.report"])
        with patch.object(Relatorio, "_render_qweb_pdf", self._sql_invalido), \
                mute_logger("odoo.sql_db"):
            self.assertEqual(cotacao._gz_sign_hash_documento(), "")
        _transacao_utilizavel(self)
        with patch.object(Relatorio, "_render_qweb_pdf", self._serializacao), \
                self.assertRaises(SerializationFailure):
            cotacao._gz_sign_hash_documento()

    # ── cópia de conclusão por e-mail ──────────────────────────────────
    def test_copia_de_conclusao_erro_engolido_e_concorrencia(self):
        self.pedido.write({"state": "assinado",
                           "documento_assinado": self.pedido.documento})
        self.pedido.signatario_ids.sudo().write({"state": "assinado"})
        Modelo = type(self.env["mail.template"])
        with patch.object(Modelo, "send_mail", self._sql_engolido), \
                mute_logger("odoo.sql_db"), \
                self.assertLogs(LOG_REQUEST, "ERROR"):
            self.assertFalse(self.pedido._gz_enviar_conclusao())
        _transacao_utilizavel(self)
        with patch.object(Modelo, "send_mail", self._serializacao), \
                self.assertRaises(SerializationFailure):
            self.pedido._gz_enviar_conclusao()
        _transacao_utilizavel(self)
