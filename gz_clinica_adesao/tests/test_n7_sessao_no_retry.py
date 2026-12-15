# -*- coding: utf-8 -*-
"""FN7 (21/10/2026, pacote 2110b): as fotos e a escolha da T6 não perdem a sessão quando o Odoo
repete a requisição — `decisao_n7.md`.

O defeito (auditoria funcional 2110b, N.3-1): quem tocava "Enviar agora" logo depois da última foto
via "Esta página não está mais com o seu pedido…". A rotina da fila gravava o pedido ao mesmo tempo;
o PostgreSQL recusava a gravação da página ("could not serialize") e o Odoo REPETIA a requisição
(`odoo.service.model.retrying`). Mas a chave das fotos já tinha saído da sessão — e não voltava.

Por quê (conferido em `/opt/odoo19/src/odoo/http.py` e `service/model.py`): a sessão é GRAVADA no
disco dentro da própria tentativa, no `post_dispatch` (`_serve_ir_http` → `ir.http._post_dispatch` →
`Dispatcher.post_dispatch` → `Request._save_session`), logo depois de a rota responder; só DEPOIS o
`retrying` manda ao banco o que ficou pendente (`env.cr.flush()`) e confirma. Se a recusa vem nesse
último `flush`, a repetição recarrega a sessão do disco (`request._get_session_and_dbname()`), que já
está sem a chave. A recusa que vem DENTRO da rota não faz mal: a sessão ainda não foi gravada e a
repetição a recarrega intacta.

A correção (pela causa): toda rota do autoatendimento que mexe na sessão manda ao banco tudo o que
gravou ANTES de responder (`gravar_antes_da_sessao`). Uma recusa vem sempre dentro da rota, antes de a
sessão ser gravada; depois dela não há mais o que gravar — nem repetição.

`_RecusaNaGravacao` simula a recusa do PostgreSQL ("could not serialize", o código 40001 de verdade,
pelo próprio banco) UMA vez, num `flush` do cursor da requisição que tem o que gravar:
* `onde="fim"`: o primeiro depois que a rota mexeu na sessão — na `n5`, é o `flush` do `retrying`,
  depois de a sessão estar no disco (o defeito); com a correção, o da própria rota;
* `onde="trava"`: na trava do pedido do começo do fato (FN5, `_gz_travar_para_o_fato`) — a recusa
  que acontece de verdade quando a rotina gravou o pedido depois do início da requisição (medida na
  `n5`: repetida sem perda).
`TestN7Concorrencia` (fora da rodada padrão, como a da FN5) confere com DOIS cursores de verdade que a
rotina não disputa o pedido nessas duas rotas."""
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from unittest.mock import patch

from odoo import api, fields, http
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, HttpCase, tagged
from odoo.tests.common import get_db_name
from odoo.tests.test_cursor import TestCursor
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos

from .test_adesao import ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR, FUSO, _foto
from .test_m2_funil_curto import SILENCIO, _M2

PERDEU_A_PAGINA = "não está mais com o seu pedido"
ROTINA = "gz_clinica_adesao.cron_gz_clinica_adesao_avisos"
#: N6-I1: o provedor do WhatsApp lento (segundos) — mais que a espera da trava do pedido (5 s)
PROVEDOR_LENTO = 7
SESSAO_EXPIROU = "sessão expirou"
APROVACAO = "foi enviado para aprovação"
NAVEGADOR = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0 Mobile FN7"
#: a recusa do PostgreSQL, pelo próprio banco (psycopg2.errors.SerializationFailure, pgcode 40001)
RECUSA_SQL = ("DO $$ BEGIN RAISE EXCEPTION 'could not serialize access due to concurrent update "
              "(FN7: simulada)' USING ERRCODE = 'serialization_failure'; END $$")
PARAMETROS = ("gz_sign.codigo_exigir", "gz_sign.link_email", "gz_sign.link_whatsapp",
              "gz_sign.copia_conclusao", "gz_termos.adesao_auto", "gz_termos.inclusao_auto",
              "gz_termos.exclusao_auto", "gz_termos.cancelamento_auto", "gz_termos.adesao_modelo_id",
              "gz_termos.inclusao_modelo_id", "gz_termos.exclusao_modelo_id",
              "gz_termos.cancelamento_modelo_id")


def _tem_o_que_gravar(cr):
    """O cursor ainda tem gravação pendente (campos sujos, cálculos guardados ou ganchos)?"""
    transacao = cr.transaction
    if transacao is not None:
        if any(ids for ids in transacao.field_dirty.values()):
            return True
        if any(ids for campo, ids in transacao.tocompute.items() if campo.store):
            return True
    return bool(len(cr.precommit))


class _RecusaNaGravacao:
    """A recusa de concorrência do PostgreSQL, uma vez, num `flush` do cursor da requisição."""

    @contextmanager
    def _recusa(self, onde="fim"):
        flush_original = TestCursor.flush
        execute_original = TestCursor.execute
        estado = {"recusas": 0, "onde": None}

        def flush(cr):
            if onde == "fim" and not estado["recusas"] and _tem_o_que_gravar(cr):
                try:
                    sessao_mexida = bool(http.request) and http.request.session.is_dirty
                except RuntimeError:                 # fora de uma requisição
                    sessao_mexida = False
                if sessao_mexida:
                    estado["recusas"] += 1
                    estado["onde"] = "retrying" if sys._getframe(1).f_code is retrying.__code__ \
                        else sys._getframe(1).f_code.co_name
                    cr.execute(RECUSA_SQL, log_exceptions=False)
            return flush_original(cr)

        def execute(cr, consulta, *args, **kwargs):
            if onde == "trava" and not estado["recusas"] and "FOR NO KEY UPDATE" in str(consulta):
                estado["recusas"] += 1
                estado["onde"] = "trava do pedido"
                return execute_original(cr, RECUSA_SQL, log_exceptions=False)
            return execute_original(cr, consulta, *args, **kwargs)

        with patch.object(TestCursor, "flush", flush), patch.object(TestCursor, "execute", execute), \
                mute_logger("odoo.service.model"):
            yield estado

    def _sem_perder_a_pagina(self, resposta, estado):
        self.assertEqual(estado["recusas"], 1, "a recusa simulada aconteceu (e o Odoo repetiu)")
        self.assertTrue(resposta.get("ok"), "a repetição concluiu: %s (recusa em %s)" % (
            resposta, estado["onde"]))
        self.assertNotIn(PERDEU_A_PAGINA, str(resposta))
        self.assertNotIn(SESSAO_EXPIROU, str(resposta))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn7")
class TestN7SessaoNoRetry(_RecusaNaGravacao, _M2, HttpCase):

    def _ate_as_fotos(self):
        """Assinado pela página, na tela das fotos (T6)."""
        _r, adesao = self._ate_revisar(dependentes=[])
        r = self._assinar()
        self.assertTrue(r["ok"] and r["fotos"], r)
        return adesao

    def _duas_fotos(self):
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])
        f = self._rpc("/adesao/api/fotos", dados={"tipo_documento": "cnh",
                                                  "foto_documento": _foto((20, 30, 200))})
        self.assertTrue(f["ok"], f)
        self.assertEqual(f["faltam"], [])

    def _a_pagina_fechou(self):
        """Concluída a T6, a tela das fotos não volta a abrir neste navegador."""
        self.assertNotIn("fotos", self._rpc("/adesao/api/opcoes"))

    def _a_espera_da_t6_venceu(self, adesao):
        """Quem parou na T6 por mais de 30 min: o "em aprovação" já saiu (FN3, a espera da página)."""
        antes = fields.Datetime.to_string(fields.Datetime.now() - timedelta(minutes=31))
        marcas = dict(adesao.sudo().funil_marcas, t6=antes)
        adesao.sudo().write({"funil_marcas": marcas})
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_adesao_envio SET create_date = %s WHERE adesao_id = %s",
                            (antes, adesao.id))
        self.env.invalidate_all()
        self._rodar_fila()
        self.assertEqual(len(self._textos(APROVACAO)), 1, "o 'em aprovação' saiu")

    # ── O achado: "Enviar agora" logo depois da última foto ───────────────
    def test_enviar_agora_com_a_recusa_no_fim(self):
        adesao = self._ate_as_fotos()
        self._duas_fotos()
        # a 2ª foto soltou o "em aprovação" e a rotina o mandou (gravou o pedido) — o caso do auditor
        self._rodar_fila()
        with self._recusa("fim") as estado:
            r = self._rpc("/adesao/api/fotos", dados={}, concluir=True)
        self._sem_perder_a_pagina(r, estado)
        self.assertTrue(r["tela"])
        self.env.invalidate_all()
        self.assertEqual(adesao.docs_escolha, "agora", "a escolha não se perdeu")
        self.assertFalse(adesao.documentos_pendentes)
        self.assertEqual(adesao.alertas.count("Documentos recebidos pela página"), 1,
                         "a equipe é avisada uma vez")
        self._a_pagina_fechou()

    def test_enviar_agora_com_a_recusa_na_trava(self):
        """GUARDA: a recusa na trava do pedido (FN5), dentro da rota, já era repetida sem perda."""
        adesao = self._ate_as_fotos()
        self._duas_fotos()
        self._rodar_fila()
        with self._recusa("trava") as estado:
            r = self._rpc("/adesao/api/fotos", dados={}, concluir=True)
        self._sem_perder_a_pagina(r, estado)
        self.env.invalidate_all()
        self.assertEqual(adesao.docs_escolha, "agora")

    # ── A mesma família na escolha ────────────────────────────────────────
    def test_enviar_depois_com_a_recusa_na_trava(self):
        """GUARDA: "Enviar depois" logo depois de assinar (o F4 do auditor, toque a 0 s) com a
        recusa na trava do pedido: o link sai uma vez e a escolha vale."""
        adesao = self._ate_as_fotos()
        with self._recusa("trava") as estado:
            r = self._rpc("/adesao/api/fotos_escolha", escolha="depois")
        self._sem_perder_a_pagina(r, estado)
        self.assertRegex(r["aviso"], r"^Enviamos agora no seu WhatsApp o link para as fotos")
        self.env.invalidate_all()
        self.assertEqual(adesao.docs_escolha, "depois")
        links = adesao.sudo().envio_ids.filtered(lambda e: e.momento == "documentos_faltam")
        self.assertEqual(len(links), 1, "o link das fotos uma vez só")
        self._a_pagina_fechou()

    def test_enviar_depois_com_a_recusa_no_fim(self):
        """"Enviar depois" sem o link (momento "Documentos que faltam" desligado na unidade) de quem
        voltou à T6 depois da espera: a escolha ficava para a última gravação e se perdia."""
        self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "documentos_faltam").ativo = False
        adesao = self._ate_as_fotos()
        self._a_espera_da_t6_venceu(adesao)
        with self._recusa("fim") as estado:
            r = self._rpc("/adesao/api/fotos_escolha", escolha="depois")
        self._sem_perder_a_pagina(r, estado)
        self.assertEqual(r["aviso"], "", "sem o link, a tela não promete mensagem")
        self.env.invalidate_all()
        self.assertEqual(adesao.docs_escolha, "depois")
        self._a_pagina_fechou()

    def test_levo_na_recepcao_com_a_recusa_no_fim(self):
        adesao = self._ate_as_fotos()
        self._a_espera_da_t6_venceu(adesao)
        with self._recusa("fim") as estado:
            r = self._rpc("/adesao/api/fotos_escolha", escolha="recepcao")
        self._sem_perder_a_pagina(r, estado)
        self.env.invalidate_all()
        self.assertEqual(adesao.docs_escolha, "recepcao")
        self.assertEqual(adesao.alertas.count("Vai levar os documentos na recepção"), 1)
        self._a_pagina_fechou()

    # ── As outras rotas que mexem na sessão (a varredura) ────────────────────
    def test_assinar_com_a_recusa_no_fim(self):
        """A assinatura tirava a chave de "Revise e assine" e punha a das fotos: a repetição
        perdia a assinatura ("não está mais com o seu pedido") e a página."""
        _r, adesao = self._ate_revisar(dependentes=[])
        with self._recusa("fim") as estado:
            r = self._assinar()
        self._sem_perder_a_pagina(r, estado)
        self.assertTrue(r["fotos"])
        self.env.invalidate_all()
        self.assertEqual(adesao.contrato_id.estado, "assinado")
        self.assertIn("t6", adesao.funil_marcas)
        # a tela das fotos continua com o pedido
        self.assertTrue(self._rpc("/adesao/api/fotos", dados={"foto_conta": _foto()})["ok"])

    def test_enviar_o_pedido_com_a_recusa_no_fim(self):
        """O envio tirava a chave do formulário: a repetição dizia "Sua sessão expirou"."""
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        with self._recusa("fim") as estado:
            r = self._rpc("/adesao/api/enviar", dependentes=[], revisar=True)
        self._sem_perder_a_pagina(r, estado)
        self.env.invalidate_all()
        adesao = self._adesao()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        self.assertTrue(r["revisar"]["assinar"])
        self.assertIn("t5", adesao.funil_marcas)
        self.assertTrue(self._assinar()["ok"], "a página segue para assinar")

    def test_codigo_com_a_recusa_no_fim(self):
        """O código troca o `session_id` (`should_rotate`): a sessão velha era APAGADA na primeira
        tentativa e a repetição começava sem nada ("Sua sessão expirou")."""
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 99123-4567")["ok"])
        codigo = self._codigo()
        with self._recusa("fim") as estado:
            info = self._rpc("/adesao/api/codigo", codigo=codigo)
        self._sem_perder_a_pagina(info, estado)
        self.assertTrue(info["cadastro"])
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"], "o formulário segue")

    def test_assinar_agora_com_a_recusa_no_fim(self):
        """O botão "Assinar agora" (`/adesao/assinar`) é de uso único e gera o link do gz_sign no
        clique: a repetição já não achava a chave e mandava para o começo."""
        _r, _adesao = self._ate_revisar(dependentes=[])
        with self._recusa("fim") as estado:
            resposta = self.url_open("/adesao/assinar", allow_redirects=False)
        self.assertEqual(estado["recusas"], 1)
        self.assertIn("/gz/sign/", resposta.headers.get("Location", ""),
                      "a repetição abre a assinatura (recusa em %s)" % estado["onde"])


@tagged("-standard", "post_install", "-at_install", "gz_up_fn7", "gz_adesao_concorrencia")
class TestN7Concorrencia(BaseCase):
    """A rotina e a T6 em DUAS transações de verdade (o critério da FN5 nas duas rotas): a rotina
    nunca espera a pessoa nem a derruba. Grava o cenário no banco (como a da FN5): roda com
    `--test-tags gz_up_fn7` num banco descartável."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry = Registry(get_db_name())

    def _env(self, cr):
        if cr.transaction is None:
            # (o `Environment` procuraria o registro pelo nome — a trava do executor dos testes)
            cr.transaction = Transaction(self.registry)
        return api.Environment(cr, api.SUPERUSER_ID, {})(su=True)

    def setUp(self):
        super().setUp()
        modo = patch("odoo.addons.whatsapp_mkt.models.wl_provider.modo_envio",  # FW1: Normal
                     return_value="normal")
        modo.start()
        self.addCleanup(modo.stop)
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append(texto) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        # `retrying` refaz a transação entre as tentativas e procuraria o registro pelo nome: aqui
        # só limpa o cache (o registro é o mesmo) — como na FN5.
        reset = patch.object(Transaction, "reset", Transaction.clear)
        reset.start()
        self.addCleanup(reset.stop)
        with self.registry.cursor() as cr:
            env = self._env(cr)
            provedor = patch.object(type(env["gz.sign.request"]), "_gz_whatsapp_configurado",
                                    lambda *a, **k: True)
            provedor.start()
            self.addCleanup(provedor.stop)
            icp = env["ir.config_parameter"].sudo()
            antes = {chave: icp.get_param(chave) for chave in PARAMETROS}
            self.addCleanup(self._devolver_parametros, antes)
            _ligar_termos(env)
            icp.set_param("gz_sign.link_whatsapp", "True")
            cr.commit()

    def _devolver_parametros(self, antes):
        with self.registry.cursor() as cr:
            icp = self._env(cr)["ir.config_parameter"].sudo()
            for chave, valor in antes.items():
                icp.set_param(chave, valor or False)

    def _pedido_com_as_fotos(self):
        """Um pedido do funil curto assinado, na T6, com as DUAS fotos já salvas e o "em
        aprovação" da vez (a rotina vai mandá-lo com o link pessoal: grava o pedido)."""
        with self.registry.cursor() as cr:
            env = self._env(cr)
            sufixo = " FN7 %s" % uuid.uuid4().hex[:6]
            _titular, vinculo = _Base._cenario(env, cpf=cpf_de_teste("Titular" + sufixo),
                                               sufixo=sufixo)
            coop = vinculo.convenio_id
            unidade = coop.convenio_company_id
            unidade.partner_id.tz = FUSO
            unidade.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            pedido = env["gz.clinica.adesao"].sudo().create({
                "tipo": "cadastro", "cpf": "".join(c for c in cpf_de_teste("Pedido" + sufixo)
                                                   if c.isdigit()),
                "convenio_id": coop.id, "company_id": unidade.id,
                "celular_novo_pendente": "48991234567"})
            pedido._gz_marcar_identificada()
            segredo = pedido._gz_autenticar_navegador(NAVEGADOR)
            pedido._gz_salvar_titular(dict(DADOS_TITULAR), documentos_depois=True)
            for etapa in ("t1", "t2", "t3", "t4"):
                pedido._gz_funil_marcar(etapa)
            with mute_logger(*SILENCIO):
                pedido.with_context(gz_adesao_revisar=True)._gz_incluir([])
                pedido._gz_funil_marcar("t5")
                if not pedido._gz_termos_para_assinar_agora():
                    self.skipTest("termo de adesão não configurado nesta base")
                self.assertTrue(pedido._gz_assinar_com_sessao(segredo, "127.0.0.1", NAVEGADOR))
            pedido._gz_funil_marcar("t6")
            env["gz.clinica.adesao.envio"]._gz_processar()     # a cópia do termo sai
            pedido._gz_fotos_receber({"foto_conta": _foto()})
            pedido._gz_fotos_receber({"tipo_documento": "cnh", "foto_documento": _foto((20, 30, 200))})
            aprovacao = pedido.envio_ids.filtered(lambda e: e.momento == "em_aprovacao")
            aprovacao.write({"proxima_em": fields.Datetime.now() - timedelta(seconds=1)})
            env.flush_all()
            ids = (pedido.id, pedido.name, aprovacao.id)
            cr.commit()
        return ids

    def test_a_rotina_nao_espera_a_pessoa_que_conclui_as_fotos(self):
        """A pessoa está no "Enviar agora" (a transação dela segura o pedido) quando a rotina vai
        mandar o "em aprovação" com o link: a rotina não espera nem gasta tentativa; a mensagem
        sai na vez seguinte, e a escolha da pessoa vale."""
        pedido_id, nome, aprovacao_id = self._pedido_com_as_fotos()
        resultado = {}

        def rotina():
            try:
                with self.registry.cursor() as cr:
                    self._env(cr)["gz.clinica.adesao.envio"]._gz_processar()
                resultado["fim"] = True
            except Exception:  # noqa: BLE001
                resultado["erro"] = traceback.format_exc()

        with self.registry.cursor() as cr_pessoa:
            env_pessoa = self._env(cr_pessoa)
            env_pessoa["gz.clinica.adesao"].sudo().browse(pedido_id)._gz_fotos_receber(
                {}, concluir=True)
            env_pessoa.flush_all()
            fio = threading.Thread(target=rotina)
            fio.start()
            fio.join(10)
            esperou = fio.is_alive()
            cr_pessoa.commit()
            fio.join(60)
        self.assertFalse(fio.is_alive())
        self.assertFalse(resultado.get("erro"), resultado.get("erro"))
        self.assertFalse(esperou, "a rotina esperou a pessoa soltar o pedido")
        with self.registry.cursor() as cr:
            env = self._env(cr)
            self.assertEqual(env["gz.clinica.adesao"].browse(pedido_id).docs_escolha, "agora")
            aprovacao = env["gz.clinica.adesao.envio"].browse(aprovacao_id)
            self.assertEqual(aprovacao.estado, "pendente")
            self.assertEqual(aprovacao.tentativas, 0, "não gastou tentativa")
            aprovacao.write({"proxima_em": fields.Datetime.now() - timedelta(seconds=1)})
            env["gz.clinica.adesao.envio"]._gz_processar()
            env.flush_all()
            self.assertEqual(aprovacao.estado, "enviado")
            cr.commit()
        self.assertEqual(len([t for t in self.enviados if APROVACAO in t and nome in t]), 1)

    def _concluir_depois_da_rotina(self, fato):
        """A rotina mandou o "em aprovação" (gravou o pedido) DEPOIS do começo da transação da
        pessoa: o fato, pela RPC (`retrying`), conclui."""
        pedido_id, _nome, aprovacao_id = self._pedido_com_as_fotos()
        erro = None
        with self.registry.cursor() as cr_pessoa:
            env_pessoa = self._env(cr_pessoa)
            cr_pessoa.execute("SELECT 1")        # a requisição da pessoa começa aqui
            with self.registry.cursor() as cr_rotina:
                env_rotina = self._env(cr_rotina)
                env_rotina["gz.clinica.adesao.envio"]._gz_processar()
                env_rotina.flush_all()
                self.assertEqual(env_rotina["gz.clinica.adesao.envio"].browse(aprovacao_id).estado,
                                 "enviado", "a rotina mandou o link (gravou o pedido)")
                cr_rotina.commit()
            try:
                pedido = env_pessoa["gz.clinica.adesao"].sudo().browse(pedido_id)
                retrying(partial(fato, pedido), env_pessoa)
            except Exception:  # noqa: BLE001
                erro = traceback.format_exc()
                cr_pessoa.rollback()
        self.assertFalse(erro, erro)
        with self.registry.cursor() as cr:
            return self._env(cr)["gz.clinica.adesao"].browse(pedido_id).docs_escolha

    def test_enviar_agora_depois_que_a_rotina_gravou_o_pedido(self):
        escolha = self._concluir_depois_da_rotina(
            lambda pedido: pedido._gz_fotos_receber({}, concluir=True))
        self.assertEqual(escolha, "agora")

    def test_levo_na_recepcao_depois_que_a_rotina_gravou_o_pedido(self):
        escolha = self._concluir_depois_da_rotina(
            lambda pedido: pedido._gz_docs_escolher("recepcao"))
        self.assertEqual(escolha, "recepcao")

    # ── N6-I1 (segurança 2110b): o provedor lento não segura o pedido ─────────
    def test_a_pessoa_nao_espera_o_provedor_lento(self):
        """A rotina manda o "em aprovação" (o texto grava o link pessoal no pedido) e o provedor do
        WhatsApp demora; nesse meio tempo a pessoa toca "Enviar agora" no MESMO pedido. A pessoa
        conclui na hora — não espera o provedor nem cai na trava de 5 s —, a mensagem sai uma vez
        só e fica registrada."""
        pedido_id, nome, aprovacao_id = self._pedido_com_as_fotos()
        no_provedor = threading.Event()
        chamadas = []

        def provedor_lento(env, fone, texto, source=None, **_kw):
            chamadas.append(texto)
            no_provedor.set()
            time.sleep(PROVEDOR_LENTO)
            return {"status": "sent"}

        resultado = {}

        def rotina():
            try:
                with self.registry.cursor() as cr:
                    env = self._env(cr)
                    # como no cron (`cron_id` no contexto): a rotina faz commit entre as etapas
                    env["gz.clinica.adesao.envio"].with_context(
                        cron_id=env.ref(ROTINA).id)._gz_processar()
                resultado["fim"] = True
            except Exception:  # noqa: BLE001
                resultado["erro"] = traceback.format_exc()

        with patch(ENVIO, side_effect=provedor_lento):
            fio = threading.Thread(target=rotina)
            fio.start()
            self.assertTrue(no_provedor.wait(30), "a rotina chamou o provedor")
            inicio = time.monotonic()
            erro = None
            try:
                with self.registry.cursor() as cr_pessoa:
                    self._env(cr_pessoa)["gz.clinica.adesao"].sudo().browse(
                        pedido_id)._gz_fotos_receber({}, concluir=True)
            except Exception:  # noqa: BLE001 — o teste olha o erro
                erro = traceback.format_exc()
            levou = time.monotonic() - inicio
            fio.join(60)
        self.assertFalse(erro, erro)
        self.assertLess(levou, PROVEDOR_LENTO - 3,
                        "a pessoa esperou o provedor (%.1f s)" % levou)
        self.assertFalse(fio.is_alive())
        self.assertFalse(resultado.get("erro"), resultado.get("erro"))
        with self.registry.cursor() as cr:
            env = self._env(cr)
            pedido = env["gz.clinica.adesao"].browse(pedido_id)
            self.assertEqual(pedido.docs_escolha, "agora")
            aprovacao = env["gz.clinica.adesao.envio"].browse(aprovacao_id)
            self.assertEqual(aprovacao.estado, "enviado")
            self.assertEqual(aprovacao.tentativas, 1)
            self.assertIn("Enviado para aprovação — enviado", " ".join(pedido.message_ids.mapped("body")),
                          "o envio ficou no chatter do pedido")
            # a rodada seguinte não manda de novo
            env["gz.clinica.adesao.envio"]._gz_processar()
            env.flush_all()
            cr.commit()
        self.assertEqual(len([t for t in chamadas if APROVACAO in t and nome in t]), 1)
        self.assertFalse([t for t in self.enviados if APROVACAO in t and nome in t],
                         "nada saiu de novo")
