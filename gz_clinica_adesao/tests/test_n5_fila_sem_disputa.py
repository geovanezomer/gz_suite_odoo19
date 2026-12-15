# -*- coding: utf-8 -*-
"""FN5 (21/10/2026, pacote 2110b): a assinatura nunca falha por causa da fila — `decisao_n5.md`.

O defeito (auditoria funcional 2110b, 3 de 5 testes pela API assinando logo depois de chegar à T5):
o "Falta 1 passo" (recebido) nascia no `/adesao/api/enviar` ANTES da marca `t5` e disparava a rotina
da fila; a rotina ADIAVA a mensagem (a espera da página, FN3) no mesmo instante em que a assinatura a
DESCARTAVA (`_gz_fila_reconferir`, no `write` do pedido). As duas transações gravavam a mesma linha
da fila; a da assinatura caía ("could not serialize access"), o `try/except` dos avisos não
segurava (a falha era no `flush` que abre o savepoint) e a assinatura inteira se perdia ("current
transaction is aborted").

A correção (pela causa): (1) a `t5` vai antes do "recebido" — ele nasce esperando, sem chamar a
rotina; (2) o que o fato faz nas linhas da fila roda linha a linha, num savepoint próprio, com a
linha travada SEM esperar (`FOR UPDATE SKIP LOCKED`): a que a rotina segura (ou gravou depois do
início da transação) fica para depois do commit, num cursor próprio — e para a reconferência do
envio.

`TestN5Concorrencia` usa DOIS cursores de verdade (transações independentes, como a rotina e a
página em produção) e grava o cenário no banco: fica fora da rodada padrão (`-standard`), como o
`gz_conciliacao/tests/test_aplicador_concorrencia.py`; roda com `--test-tags gz_up_fn5` ou
`gz_adesao_concorrencia`, num banco descartável (o pedido assinado e o termo ficam; os parâmetros
mudados voltam). O WhatsApp é SEMPRE simulado."""
import threading
import traceback
import uuid
from datetime import timedelta
from functools import partial
from unittest.mock import patch

from odoo import api, fields
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.service.model import retrying
from odoo.tests import BaseCase, HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import get_db_name
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos

from .test_adesao import ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from .test_cadastro_titular import DADOS_TITULAR, FUSO
from .test_m2_funil_curto import DEP, SILENCIO, _M2

FALTA_ASSINAR = "Falta 1 passo"
APROVACAO = "foi enviado para aprovação"
NAVEGADOR = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0 Mobile FN5"
ROTINA = "gz_clinica_adesao.cron_gz_clinica_adesao_avisos"
#: os parâmetros que o cenário muda (e devolve no fim)
PARAMETROS = ("gz_sign.codigo_exigir", "gz_sign.link_email", "gz_sign.link_whatsapp",
              "gz_sign.copia_conclusao", "gz_termos.adesao_auto", "gz_termos.inclusao_auto",
              "gz_termos.exclusao_auto", "gz_termos.cancelamento_auto", "gz_termos.adesao_modelo_id",
              "gz_termos.inclusao_modelo_id", "gz_termos.exclusao_modelo_id",
              "gz_termos.cancelamento_modelo_id")
#: os campos que só o servidor grava (FN4, `funil_curto.CAMPOS_DO_SERVIDOR`) e um valor de cada
VALORES_DO_SERVIDOR = {
    "autenticado_em": "2026-10-21 10:00:00", "autenticacao_hash": "x" * 16,
    "autenticacao_final": "0000", "funil_marcas": {"t6": "2026-10-21 10:00:00"},
    "docs_escolha": "recepcao", "docs_escolha_em": "2026-10-21 10:00:00",
    "aceite_em": "2026-10-21 10:00:00", "assinada_em": "2026-10-21 10:00:00",
    "primeiro_envio_em": "2026-10-21 10:00:00"}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn5")
class TestN5MarcaAntesDoRecebido(_M2, HttpCase):
    """Defesa 1: a página indo para "Revise e assine", o "recebido" já nasce esperando."""

    def _gatilhos(self):
        rotina = self.env.ref(ROTINA)
        return self.env["ir.cron.trigger"].sudo().search([("cron_id", "=", rotina.id)])

    def _ate_os_dependentes(self):
        self._ate_o_formulario()
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR),
                                  documentos_depois=True)["ok"])
        self.assertTrue(self._rpc("/adesao/api/etapa", etapa="t4")["ok"])

    def test_o_recebido_nasce_esperando_a_pessoa_na_tela_de_assinar(self):
        self._ate_os_dependentes()
        antes = self._gatilhos()
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], revisar=True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["revisar"]["assinar"])
        self.env.invalidate_all()
        adesao = self._adesao()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        self.assertIn("t5", adesao.funil_marcas)
        recebido = adesao.sudo().envio_ids.filtered(lambda e: e.momento == "recebido")
        self.assertEqual(recebido.estado, "pendente")
        self.assertGreater(recebido.proxima_em, fields.Datetime.now(),
                           "o 'recebido' nasce esperando a pessoa na página")
        agora = fields.Datetime.now()
        novos = (self._gatilhos() - antes).filtered(lambda g: g.call_at <= agora)
        self.assertFalse(novos, "o envio da T4 não chama a rotina à toa")
        # e a assinatura, depois, descarta o "recebido" sem a rotina ter rodado no meio
        self.assertTrue(self._assinar()["ok"])
        self.env.invalidate_all()
        self.assertEqual(recebido.estado, "cancelado")
        self.assertEqual(recebido.erro, "Descartada: já assinou.")
        self._rodar_fila()
        self.assertFalse(self._textos(FALTA_ASSINAR))

    def test_sem_a_tela_de_assinar_o_recebido_sai_na_hora(self):
        """A API antiga (`aceite=True`, sem "Revise e assine"): sem a `t5`, nada muda."""
        self._ate_os_dependentes()
        r = self._rpc("/adesao/api/enviar", dependentes=[DEP], aceite=True)
        self.assertTrue(r["ok"], r)
        self.env.invalidate_all()
        adesao = self._adesao()
        if not adesao.contrato_id.request_id:
            self.skipTest("termo de adesão não configurado nesta base")
        self.assertNotIn("t5", adesao.funil_marcas or {})
        recebido = adesao.sudo().envio_ids.filtered(lambda e: e.momento == "recebido")
        self.assertLessEqual(recebido.proxima_em, fields.Datetime.now())
        self._rodar_fila()
        self.assertEqual(len(self._textos(FALTA_ASSINAR)), 1)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn5")
class TestN5LinhaEmDisputa(_M2, HttpCase):
    """Defesa 2, na rodada padrão: com a linha da fila nas mãos da rotina (a trava simulada), o
    fato não grava nela, não cai e deixa a linha para depois do commit; a rotina descarta depois.
    (A disputa de verdade, com dois cursores, está em `TestN5Concorrencia`.)"""

    def _rpc(self, url, **params):
        resultado = super()._rpc(url, **params)
        self.env.invalidate_all()
        return resultado

    def test_assinar_com_a_linha_com_a_rotina(self):
        _r, adesao = self._ate_revisar(dependentes=[])
        recebido = adesao.sudo().envio_ids.filtered(lambda e: e.momento == "recebido")
        Envio = type(self.env["gz.clinica.adesao.envio"])
        travadas = {"com_a_rotina": set(recebido.ids)}
        original = getattr(Envio, "_gz_travar_linhas", None)
        depois = []

        def travar(envio, consulta, parametros):
            if parametros and parametros[0] in travadas["com_a_rotina"]:
                return []                          # SKIP LOCKED: a rotina está com a linha
            return original(envio, consulta, parametros)

        with patch.object(Envio, "_gz_travar_linhas", travar, create=True), \
                patch.object(Envio, "_gz_depois_do_commit",
                             lambda envios, imediato=False: depois.append(envios.ids),
                             create=True):
            r = self._assinar()
        self.assertTrue(r["ok"], r)
        self.assertEqual(adesao.contrato_id.estado, "assinado")
        self.assertEqual(recebido.estado, "pendente", "a linha com a rotina não é gravada no fato")
        self.assertIn(recebido.ids, depois, "fica para depois do commit")
        # a passada de depois do commit (ou a própria rotina, no envio) descarta
        recebido.sudo()._gz_reconferir_envios(depois_do_commit=True)
        self.assertEqual(recebido.estado, "cancelado")
        self.assertEqual(recebido.erro, "Descartada: já assinou.")
        self._rodar_fila()
        self.assertFalse(self._textos(FALTA_ASSINAR))

    def test_a_rotina_nao_cai_quando_o_fato_gravou_a_linha_antes(self):
        """A rotina trava o lote e, se o PostgreSQL recusa (a linha mudou depois do início da
        transação dela), não cai: fica para a rodada seguinte."""
        from psycopg2.errors import SerializationFailure
        _r, adesao = self._ate_revisar(dependentes=[])
        Envio = self.env["gz.clinica.adesao.envio"]
        original = self.env.cr.execute
        recusa = {"vezes": 1}

        def executar(consulta, params=None, log_exceptions=True):
            if recusa["vezes"] and "FOR UPDATE SKIP LOCKED" in str(consulta) \
                    and "LIMIT" in str(consulta):
                recusa["vezes"] -= 1
                raise SerializationFailure("could not serialize access due to concurrent update")
            return original(consulta, params, log_exceptions=log_exceptions)

        with patch.object(self.env.cr, "execute", executar):
            self.assertEqual(Envio._gz_processar(), 0)
        self.assertFalse(recusa["vezes"])
        self.assertTrue(adesao.sudo().envio_ids, "nada se perdeu")
        self._rodar_fila()                  # a rodada seguinte segue normal


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fn5")
class TestN5PadraoNosCamposDoServidor(TransactionCase, _Base):
    """N4-I1 (segurança 2110b): nenhum padrão preenche os campos que só o servidor grava."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        self.recepcao = new_test_user(
            self.env, login="fn5_recepcao", company_id=self.unidade.id,
            company_ids=[(6, 0, self.unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")

    def _criar(self, Adesao, **vals):
        return Adesao.create(dict({
            "tipo": "cadastro", "cpf": "39053344705", "convenio_id": self.coop.id,
            "company_id": self.unidade.id}, **vals))

    def test_padrao_pessoal_e_de_contexto_nao_preenchem(self):
        Default = self.env["ir.default"].sudo()
        for campo, valor in VALORES_DO_SERVIDOR.items():
            Default.set("gz.clinica.adesao", campo, valor, user_id=self.recepcao.id)
        # o caminho real da recepção: o padrão pessoal gravado por ela mesma
        self.env["ir.default"].with_user(self.recepcao).set(
            "gz.clinica.adesao", "docs_escolha", "recepcao", user_id=True)
        Adesao = self.env["gz.clinica.adesao"].with_user(self.recepcao).sudo()
        pedido = self._criar(Adesao)
        contexto = {"default_%s" % campo: valor for campo, valor in VALORES_DO_SERVIDOR.items()}
        outro = self._criar(self.env["gz.clinica.adesao"].sudo().with_context(**contexto))
        padroes = Adesao.default_get(list(VALORES_DO_SERVIDOR))
        for campo in VALORES_DO_SERVIDOR:
            with self.subTest(campo=campo):
                self.assertFalse(pedido[campo], "padrão pessoal no pedido novo")
                self.assertFalse(outro[campo], "default_* do contexto no pedido novo")
                self.assertNotIn(campo, padroes)

    def test_o_servidor_continua_gravando_e_os_outros_padroes_valem(self):
        agora = fields.Datetime.now()
        pedido = self._criar(self.env["gz.clinica.adesao"].sudo(), docs_escolha="agora",
                             aceite_em=agora, funil_marcas={"t1": fields.Datetime.to_string(agora)})
        self.assertEqual(pedido.docs_escolha, "agora", "o valor explícito do servidor vale")
        self.assertEqual(pedido.aceite_em, agora)
        self.assertIn("t1", pedido.funil_marcas)
        # um campo comum continua aceitando o padrão do contexto
        comum = self._criar(self.env["gz.clinica.adesao"].sudo().with_context(
            default_celular="48991234567"))
        self.assertEqual(comum.celular, "48991234567")


@tagged("-standard", "post_install", "-at_install", "gz_up_fn5", "gz_adesao_concorrencia")
class TestN5Concorrencia(BaseCase):
    """A rotina da fila e a página em DUAS transações de verdade, como em produção."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Cursores de verdade (não o do teste): cada um é uma transação independente.
        cls.registry = Registry(get_db_name())

    def _env(self, cr):
        if cr.transaction is None:
            # O `Environment` procuraria o registro pelo nome, que espera a trava que o executor
            # dos testes segura: um cursor aberto em outra thread pararia ali.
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

    def _pedido_na_tela_de_assinar(self, cr):
        """O pedido do funil curto na T5 ("Revise e assine"), com o termo a assinar e a
        confirmação do celular deste navegador. Devolve (pedido, segredo da sessão)."""
        env = self._env(cr)
        sufixo = " FN5 %s" % uuid.uuid4().hex[:6]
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
        return pedido, segredo

    def _envio(self, env, pedido_id, momento):
        return env["gz.clinica.adesao.envio"].sudo().search(
            [("adesao_id", "=", pedido_id), ("momento", "=", momento)])

    def _vencer(self, env, envio):
        """A mensagem é da vez agora (o cron atrasado, ou a da 2110a/n4, que nascia sem espera)."""
        envio.write({"proxima_em": fields.Datetime.now() - timedelta(seconds=1)})
        env.flush_all()

    def _assinar(self, env, pedido_id, segredo):
        with mute_logger(*SILENCIO):
            return env["gz.clinica.adesao"].sudo().browse(pedido_id)._gz_assinar_com_sessao(
                segredo, "127.0.0.1", NAVEGADOR)

    def _assinar_em_outra_thread(self, pedido_id, segredo, resultado):
        try:
            with self.registry.cursor() as cr:
                env = self._env(cr)
                resultado["assinados"] = self._assinar(env, pedido_id, segredo).ids
                cr.flush()
            resultado["fim"] = True              # o commit (e o depois do commit) passou
        except Exception:  # noqa: BLE001 — o teste olha o erro
            resultado["erro"] = traceback.format_exc()

    def _conferir_assinado(self, env, pedido_id):
        pedido = env["gz.clinica.adesao"].sudo().browse(pedido_id)
        self.assertTrue(pedido.contrato_id)
        self.assertEqual(pedido.contrato_id.estado, "assinado", "o termo ficou assinado")
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(pedido.assinada_em)

    def test_assinar_com_a_rotina_segurando_o_recebido(self):
        """A rotina está com a linha do "recebido" (adiando-o, a espera da página) enquanto a
        pessoa assina: a assinatura não espera a rotina, conclui e o termo fica assinado; a
        mensagem não sai."""
        with self.registry.cursor() as cr:
            pedido, segredo = self._pedido_na_tela_de_assinar(cr)
            env = self._env(cr)
            self._vencer(env, self._envio(env, pedido.id, "recebido"))
            pedido_id, nome = pedido.id, pedido.name
            cr.commit()
        resultado = {}
        with self.registry.cursor() as cr_rotina:
            env_rotina = self._env(cr_rotina)
            env_rotina["gz.clinica.adesao.envio"]._gz_processar()
            env_rotina.flush_all()
            recebido = self._envio(env_rotina, pedido_id, "recebido")
            self.assertEqual(recebido.estado, "pendente")
            self.assertGreater(recebido.proxima_em, fields.Datetime.now(),
                               "a rotina adiou (espera da página) e segura a linha")
            pessoa = threading.Thread(target=self._assinar_em_outra_thread,
                                      args=(pedido_id, segredo, resultado))
            pessoa.start()
            pessoa.join(15)
            esperou_a_rotina = pessoa.is_alive()
            cr_rotina.commit()                   # a rotina termina
            pessoa.join(60)
        self.assertFalse(pessoa.is_alive(), "a assinatura travou")
        self.assertFalse(resultado.get("erro"), resultado.get("erro"))
        self.assertTrue(resultado.get("fim"))
        self.assertFalse(esperou_a_rotina, "a assinatura esperou a rotina soltar a linha")
        with self.registry.cursor() as cr:
            env = self._env(cr)
            self._conferir_assinado(env, pedido_id)
            recebido = self._envio(env, pedido_id, "recebido")
            self.assertNotEqual(recebido.estado, "enviado")
            # quando chega a vez dele, a rotina o descarta
            self._vencer(env, recebido)
            env["gz.clinica.adesao.envio"]._gz_processar()
            env.flush_all()
            self.assertEqual(recebido.estado, "cancelado")
            self.assertEqual(recebido.erro, "Descartada: já assinou.")
            cr.commit()
        self.assertFalse([t for t in self.enviados if FALTA_ASSINAR in t and nome in t])

    def test_assinar_depois_que_a_rotina_gravou_o_recebido(self):
        """A rotina adiou o "recebido" e terminou DEPOIS do começo da transação da assinatura
        (REPEATABLE READ): a assinatura conclui e o "recebido" é descartado logo depois do commit
        dela."""
        with self.registry.cursor() as cr:
            pedido, segredo = self._pedido_na_tela_de_assinar(cr)
            env = self._env(cr)
            self._vencer(env, self._envio(env, pedido.id, "recebido"))
            pedido_id, nome = pedido.id, pedido.name
            cr.commit()
        erro = None
        with self.registry.cursor() as cr_pessoa:
            env_pessoa = self._env(cr_pessoa)
            cr_pessoa.execute("SELECT 1")        # a transação da assinatura começa aqui
            self.assertEqual(env_pessoa["gz.clinica.adesao"].sudo().browse(pedido_id).estado,
                             "aguardando_assinatura")
            with self.registry.cursor() as cr_rotina:
                env_rotina = self._env(cr_rotina)
                env_rotina["gz.clinica.adesao.envio"]._gz_processar()
                env_rotina.flush_all()
                self.assertGreater(self._envio(env_rotina, pedido_id, "recebido").proxima_em,
                                   fields.Datetime.now(), "a rotina adiou")
                cr_rotina.commit()
            try:
                self._assinar(env_pessoa, pedido_id, segredo)
                cr_pessoa.commit()
            except Exception:  # noqa: BLE001
                erro = traceback.format_exc()
                cr_pessoa.rollback()
        self.assertFalse(erro, erro)
        with self.registry.cursor() as cr:
            env = self._env(cr)
            self._conferir_assinado(env, pedido_id)
            recebido = self._envio(env, pedido_id, "recebido")
            self.assertEqual(recebido.estado, "cancelado", "descartado logo depois do commit")
            self.assertEqual(recebido.erro, "Descartada: já assinou.")
        self.assertFalse([t for t in self.enviados if FALTA_ASSINAR in t and nome in t])

    def test_levo_na_recepcao_depois_que_a_rotina_gravou_o_em_aprovacao(self):
        """A T6: a rotina adiou o "em aprovação" (a pessoa na tela das fotos) e terminou depois do
        começo da transação da escolha. A escolha conclui; a mensagem é solta logo depois do
        commit e sai (com a frase da recepção)."""
        with self.registry.cursor() as cr:
            pedido, segredo = self._pedido_na_tela_de_assinar(cr)
            env = self._env(cr)
            self.assertTrue(self._assinar(env, pedido.id, segredo))
            pedido._gz_funil_marcar("t6")
            nome = pedido.name
            env.flush_all()
            env["gz.clinica.adesao.envio"]._gz_processar()   # a cópia do termo sai
            self._vencer(env, self._envio(env, pedido.id, "em_aprovacao"))
            pedido_id = pedido.id
            cr.commit()
        erro = None
        with self.registry.cursor() as cr_pessoa:
            env_pessoa = self._env(cr_pessoa)
            cr_pessoa.execute("SELECT 1")
            with self.registry.cursor() as cr_rotina:
                env_rotina = self._env(cr_rotina)
                env_rotina["gz.clinica.adesao.envio"]._gz_processar()
                env_rotina.flush_all()
                self.assertGreater(self._envio(env_rotina, pedido_id, "em_aprovacao").proxima_em,
                                   fields.Datetime.now(), "a rotina adiou (tela das fotos)")
                cr_rotina.commit()
            try:
                env_pessoa["gz.clinica.adesao"].sudo().browse(pedido_id)._gz_docs_escolher(
                    "recepcao")
                cr_pessoa.commit()
            except Exception:  # noqa: BLE001
                erro = traceback.format_exc()
                cr_pessoa.rollback()
        self.assertFalse(erro, erro)
        with self.registry.cursor() as cr:
            env = self._env(cr)
            pedido = env["gz.clinica.adesao"].sudo().browse(pedido_id)
            self.assertEqual(pedido.docs_escolha, "recepcao")
            aprovacao = self._envio(env, pedido_id, "em_aprovacao")
            self.assertEqual(aprovacao.estado, "pendente")
            self.assertLessEqual(aprovacao.proxima_em, fields.Datetime.now(),
                                 "solta logo depois do commit")
            env["gz.clinica.adesao.envio"]._gz_processar()
            env.flush_all()
            self.assertEqual(aprovacao.estado, "enviado")
            cr.commit()
        # (a rotina manda a fila do banco inteiro: só as mensagens deste pedido)
        textos = [t for t in self.enviados if APROVACAO in t and nome in t]
        self.assertEqual(len(textos), 1, textos)
        self.assertIn("recepção", textos[0])

    # ── A linha do PEDIDO: a rotina grava o link pessoal (`acompanhar_tokens`) ao mandar ──
    def _com_mensagem_do_link(self):
        """O pedido na T5 com uma mensagem da vez que leva o link pessoal ("assinar", o reenvio da
        equipe): mandá-la grava a linha do pedido."""
        with self.registry.cursor() as cr:
            pedido, segredo = self._pedido_na_tela_de_assinar(cr)
            env = self._env(cr)
            assinar = pedido._gz_avisar("assinar", chave="assinar:fn5", imediato=True)
            env.flush_all()
            ids = (pedido.id, pedido.name, assinar.id, segredo)
            cr.commit()
        return ids

    def test_assinar_depois_que_a_rotina_mandou_o_link_do_pedido(self):
        """2110a/m2 e n4: a rotina manda uma mensagem com o link do pedido (grava a linha do
        pedido) e termina DEPOIS do começo da transação da assinatura — a gravação da assinatura no
        pedido era recusada dentro do `gz_sign` e a transação ficava perdida. Agora a linha do
        pedido é travada no começo do fato: a recusa vem antes de tudo e a RPC repete."""
        pedido_id, _nome, assinar_id, segredo = self._com_mensagem_do_link()
        # `retrying` refaz a transação entre as tentativas e procuraria o registro pelo nome
        # (preso pela trava do executor dos testes): aqui só limpa o cache — o registro é o mesmo.
        reset = patch.object(Transaction, "reset", Transaction.clear)
        reset.start()
        self.addCleanup(reset.stop)
        erro = None
        with self.registry.cursor() as cr_pessoa:
            env_pessoa = self._env(cr_pessoa)
            cr_pessoa.execute("SELECT 1")        # a requisição da assinatura começa aqui
            with self.registry.cursor() as cr_rotina:
                env_rotina = self._env(cr_rotina)
                env_rotina["gz.clinica.adesao.envio"]._gz_processar()
                env_rotina.flush_all()
                self.assertEqual(env_rotina["gz.clinica.adesao.envio"].browse(assinar_id).estado,
                                 "enviado", "a rotina mandou o link (gravou a linha do pedido)")
                cr_rotina.commit()
            try:
                retrying(partial(self._assinar, env_pessoa, pedido_id, segredo), env_pessoa)
                cr_pessoa.commit()
            except Exception:  # noqa: BLE001
                erro = traceback.format_exc()
                cr_pessoa.rollback()
        self.assertFalse(erro, erro)
        with self.registry.cursor() as cr:
            self._conferir_assinado(self._env(cr), pedido_id)

    def test_a_rotina_nao_disputa_o_pedido_que_a_pessoa_esta_gravando(self):
        """A pessoa está gravando o pedido (a transação dela segura a linha) quando a rotina vai
        mandar uma mensagem com o link pessoal: a rotina não espera nem gasta tentativa — a
        mensagem fica para 1 minuto depois e é reconferida com o pedido de depois."""
        pedido_id, nome, assinar_id, _segredo = self._com_mensagem_do_link()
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
            pedido = env_pessoa["gz.clinica.adesao"].sudo().browse(pedido_id)
            pedido._gz_funil_marcar("t6")        # a pessoa grava o pedido (segura a linha)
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
            assinar = env["gz.clinica.adesao.envio"].browse(assinar_id)
            self.assertEqual(assinar.estado, "pendente")
            self.assertEqual(assinar.tentativas, 0, "não gastou tentativa")
            self.assertFalse(assinar.erro)
            self.assertGreater(assinar.proxima_em, fields.Datetime.now())
            # na vez seguinte, sai
            self._vencer(env, assinar)
            env["gz.clinica.adesao.envio"]._gz_processar()
            env.flush_all()
            self.assertEqual(assinar.estado, "enviado")
            cr.commit()
        self.assertEqual(len([t for t in self.enviados if nome in t and "/adesao/r/" in t]), 1)
