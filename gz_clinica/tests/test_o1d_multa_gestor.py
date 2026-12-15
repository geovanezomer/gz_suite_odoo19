# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 1, tarefa D — C4 (SEG-2/SEG-3) e ODO-4.

* **C4 / SEG-3 (D7 do dono: "isenção de multa só o gestor").** `gz_cancelar_contrato(...,
  isentar_multa=True)` só pedia o papel recepção, e o assistente "Cancelar contrato" deixava a
  recepção marcar "sem multa". Agora a regra mora no MODELO: isentar é do gestor (ou do
  administrador do sistema), salvo o que o servidor confere — a janela de um reajuste, os 7 dias da
  desistência (contados até HOJE) e o caminho do sistema com a sentinela (`MARCA_ISENCAO`). A data
  para trás que tira a multa também é do gestor (o SEG-2 do backend).
* **ODO-4.** O cancelamento e a aprovação de um dependente ao mesmo tempo deixavam o dependente
  ativo com o titular cancelado. As duas operações pegam a MESMA trava da família e gravam a linha
  do titular (`_gz_travar_familia`): a segunda é recusada pelo banco por concorrência e o Odoo a
  repete com a família como ficou. Provado com DOIS cursores de verdade (`TestO1dCorridaFamilia`,
  fora da suíte padrão como o N5 do `gz_clinica_adesao`, porque grava no banco) e pelo mecanismo
  (`TestO1dTravaDaFamilia`, na suíte padrão).

Vermelho contra o main 959b622: a recepção isentava, a data para trás zerava a multa, o
cancelamento não pegava trava nenhuma e as duas corridas terminavam com o dependente ativo sem
titular.

Rodar: --test-tags gz_o1d
"""
import uuid
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from psycopg2 import errors as pg_errors

from odoo import api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.modules.registry import Registry
from odoo.orm.environments import Transaction
from odoo.tests import BaseCase, new_test_user, tagged
from odoo.tests.common import get_db_name
from odoo.tools import mute_logger

from .comum import GzClinicaTestCase, marca_do_servidor

ISENTAR_E_DO_GESTOR = "Isentar a multa é do gestor"
#: a chave da marca do servidor (literal: o teste carrega também contra o código antigo)
CHAVE_ISENCAO = "gz_isencao_conferida"
TRAVA_FAMILIA = 73011


def _cpf(numero):
    """CPF válido (fictício) a partir de 9 dígitos — a família dos testes tem CPF."""
    digitos = [int(c) for c in "%09d" % (numero % 10 ** 9)]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class _FamiliaComMulta(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O1D (multa)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        # plano COM multa (fixa: a conta não depende da mensalidade)
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses com multa (O1D)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="o1d_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="o1d_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    def _titular(self, dias_de_adesao=90):
        type(self).n += 1
        pessoa = self._gz_paciente("Titular O1D %02d" % self.n,
                                   vat=_cpf(452180000 + self.n))
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O1D-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(days=dias_de_adesao)})
        # a multa exige o aceite registrado
        vinculo.gz_registrar_aceite("presencial", "termo de teste O1D")
        return vinculo

    def _dependente(self, v_tit, **extra):
        type(self).n += 1
        pessoa = self._gz_paciente("Dependente O1D %02d" % self.n,
                                   vat=_cpf(452190000 + self.n))
        return self.Vinculo.create(dict({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao}, **extra))

    def _eventos(self, vinculo, tipo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == tipo)


@tagged("post_install", "-at_install", "gz_o1d", "gz_o1d_multa")
class TestO1dIsencaoDoGestor(_FamiliaComMulta):
    """C4 (SEG-3 e o SEG-2 do backend): isentar a multa é do gestor, no modelo."""

    def test_recepcao_isentar_fora_das_janelas_recusa(self):
        v_tit = self._titular()
        self.assertEqual(v_tit.gz_calcular_multa()[0], 150.0, "o cenário precisa de multa")
        with self.assertRaisesRegex(AccessError, ISENTAR_E_DO_GESTOR):
            v_tit.with_user(self.recepcao).gz_cancelar_contrato(
                "Mudou de cidade", isentar_multa=True)
        self.assertTrue(v_tit.ativo, "nada cancelado")
        self.assertFalse(self._eventos(v_tit, "cancelamento"))

    def test_recepcao_pelo_assistente_recusa_e_a_caixa_fica_so_de_leitura(self):
        v_tit = self._titular()
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.recepcao).create({"vinculo_id": v_tit.id, "motivo": "Mudou de cidade",
                                   "isentar_multa": True})
        self.assertFalse(assistente.gz_pode_isentar)
        with self.assertRaisesRegex(AccessError, ISENTAR_E_DO_GESTOR):
            assistente.action_confirmar()
        self.assertTrue(v_tit.ativo)

    def test_marca_forjada_pelo_cliente_nao_isenta(self):
        """A chave da marca com `True` (o que uma RPC mandaria), mesmo num botão em `sudo`."""
        v_tit = self._titular()
        with self.assertRaisesRegex(AccessError, ISENTAR_E_DO_GESTOR):
            v_tit.with_user(self.recepcao).sudo().with_context(
                **{CHAVE_ISENCAO: True}).gz_cancelar_contrato("Forjado", isentar_multa=True)
        self.assertTrue(v_tit.ativo)

    def test_gestor_isenta(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.gestor).create({"vinculo_id": v_tit.id, "motivo": "Caso social",
                                 "isentar_multa": True})
        self.assertTrue(assistente.gz_pode_isentar)
        assistente.action_confirmar()
        self.assertFalse(v_tit.ativo)
        self.assertFalse(dep.ativo, "a família sai junto")
        self.assertFalse(self._eventos(v_tit, "multa"))
        self.assertIn("multa isenta por", self._eventos(v_tit, "cancelamento").motivo)

    def test_recepcao_nos_7_dias_continua_sem_multa(self):
        v_tit = self._titular(dias_de_adesao=2)
        self.assertEqual(v_tit.with_user(self.recepcao).gz_cancelar_contrato(
            "Desistiu", isentar_multa=True), 0.0)
        self.assertFalse(v_tit.ativo)
        self.assertFalse(self._eventos(v_tit, "multa"))

    def test_recepcao_na_janela_do_reajuste_continua_sem_multa(self):
        v_tit = self._titular()
        self.env["gz.clinica.reajuste"].create({
            "convenio_id": self.convenio.id, "titular_novo": 39.9, "dependente_novo": 19.9,
            "vigencia": self.hoje + relativedelta(days=31)}).action_programar()
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.recepcao).create({"vinculo_id": v_tit.id, "motivo": "Não concordo"})
        self.assertTrue(assistente.isentar_multa, "marcado sozinho na janela")
        self.assertEqual(assistente.multa, 0.0)
        assistente.action_confirmar()
        self.assertFalse(v_tit.ativo)
        self.assertFalse(self._eventos(v_tit, "multa"))

    def test_recepcao_data_para_tras_que_tira_a_multa_recusa(self):
        """O SEG-2 do backend: a data anterior a hoje que cai nos 7 dias é declarada — sem o
        gestor, não tira a multa (com "sem multa" marcado ou não)."""
        v_tit = self._titular(dias_de_adesao=10)
        antes = self.hoje - relativedelta(days=5)
        self.assertEqual(v_tit.gz_calcular_multa(antes), (0.0, 0), "na data declarada: 7 dias")
        for isentar in (False, True):
            with self.assertRaisesRegex(AccessError, ISENTAR_E_DO_GESTOR):
                v_tit.with_user(self.recepcao).gz_cancelar_contrato(
                    "Pediu por telefone", data=antes, isentar_multa=isentar)
        self.assertTrue(v_tit.ativo)
        # o gestor, com o registro do pedido em mãos, cancela na data do pedido
        self.assertEqual(v_tit.with_user(self.gestor).gz_cancelar_contrato(
            "Pediu por telefone", data=antes), 0.0)
        self.assertFalse(v_tit.ativo)
        self.assertFalse(self._eventos(v_tit, "multa"))

    def test_recepcao_sem_isentar_cobra_a_multa_como_sempre(self):
        v_tit = self._titular()
        self.assertEqual(v_tit.with_user(self.recepcao).gz_cancelar_contrato(
            "Mudou de cidade"), 150.0)
        self.assertEqual(len(self._eventos(v_tit, "multa")), 1)

    def test_caminho_do_sistema_com_a_marca_do_servidor_isenta(self):
        """A Gestão de Contratos (o balcão) chama em `sudo` com a sentinela, depois de conferir
        (os 7 dias pela data provada, ou a multa que vai ao gestor — V4)."""
        v_tit = self._titular()
        v_tit.with_user(self.recepcao).sudo().with_context(
            **{CHAVE_ISENCAO: marca_do_servidor()}).gz_cancelar_contrato(
            "Termo de cancelamento — multa a conferir pelo gestor", isentar_multa=True)
        self.assertFalse(v_tit.ativo)
        self.assertFalse(self._eventos(v_tit, "multa"), "a multa espera o gestor (V4)")


@tagged("post_install", "-at_install", "gz_o1d", "gz_o1d_trava")
class TestO1dTravaDaFamilia(_FamiliaComMulta):
    """ODO-4, o mecanismo: o cancelamento, a cascata e a entrada de um dependente pegam a MESMA
    trava (73011, titular) e gravam a linha do titular, ANTES de ler a família."""

    def _espiar(self, funcao):
        consultas = []
        original = type(self.env.cr).execute

        def espiao(cr, query, params=None, *args, **kwargs):
            consultas.append((str(query), params))
            return original(cr, query, params, *args, **kwargs)

        with patch.object(type(self.env.cr), "execute", espiao):
            funcao()
        return consultas

    def _travas(self, consultas):
        return [tuple(p) for q, p in consultas if "pg_advisory_xact_lock" in q and p]

    def _toques(self, consultas, titular):
        return [p for q, p in consultas
                if "SET write_date = write_date" in q and p and p[0] == titular.id]

    def test_cancelar_pega_a_trava_e_grava_o_titular(self):
        v_tit = self._titular()
        self._dependente(v_tit)
        consultas = self._espiar(lambda: v_tit.gz_cancelar_contrato("Mudou de cidade"))
        self.assertIn((TRAVA_FAMILIA, v_tit.paciente_id.id), self._travas(consultas))
        self.assertTrue(self._toques(consultas, v_tit.paciente_id),
                        "a trava grava a linha do titular (a fotografia velha cai)")

    def test_desligar_o_titular_na_lista_tambem_trava(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        consultas = self._espiar(lambda: v_tit.write({"ativo": False}))
        self.assertIn((TRAVA_FAMILIA, v_tit.paciente_id.id), self._travas(consultas))
        self.assertFalse(dep.ativo)

    def test_aprovar_o_dependente_pega_a_mesma_trava(self):
        v_tit = self._titular()
        pendente = self._dependente(v_tit, ativo=False, aguardando_aprovacao=True)
        consultas = self._espiar(lambda: pendente.write(
            {"ativo": True, "aguardando_aprovacao": False}))
        self.assertTrue(pendente.ativo)
        self.assertIn((TRAVA_FAMILIA, v_tit.paciente_id.id), self._travas(consultas))
        self.assertTrue(self._toques(consultas, v_tit.paciente_id))

    def test_aprovar_com_o_titular_cancelado_recusa(self):
        v_tit = self._titular()
        pendente = self._dependente(v_tit, ativo=False, aguardando_aprovacao=True)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        with self.assertRaises(ValidationError):
            pendente.write({"ativo": True, "aguardando_aprovacao": False})


@tagged("-standard", "post_install", "-at_install", "gz_o1d", "gz_o1d_corrida")
class TestO1dCorridaFamilia(BaseCase):
    """ODO-4 com DOIS cursores de verdade (REPEATABLE READ, como em produção). Grava no banco
    (fora da suíte padrão, como o N5 do `gz_clinica_adesao`); cada caso usa nomes e CPFs próprios.

    O que se exige: nenhuma das duas ordens termina com dependente ATIVO e titular CANCELADO. A
    segunda transação é recusada pelo banco (`SerializationFailure`, que o Odoo repete) ou pela
    regra da família; repetida, chega ao estado certo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.registry = Registry(get_db_name())

    def _env(self, cr):
        if cr.transaction is None:
            cr.transaction = Transaction(self.registry)
        return api.Environment(cr, api.SUPERUSER_ID, {})(su=True)

    def _cenario(self):
        """Titular ativo com multa e um dependente AGUARDANDO APROVAÇÃO (inativo), gravados."""
        sufixo = uuid.uuid4().hex[:6]
        base = int(sufixo, 16) % 10 ** 6
        with self.registry.cursor() as cr:
            env = self._env(cr)
            convenio = env["res.partner"].create({
                "name": "Cooperativa corrida O1D %s" % sufixo, "is_company": True,
                "is_convenio": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
            env["gz.clinica.plano.comercial"].create({
                "name": "Plano corrida O1D %s" % sufixo, "convenio_id": convenio.id,
                "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
                "multa_modelo": "fixa", "multa_valor_fixo": 150.0,
                "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
            Vinculo = env["gz.clinica.paciente.convenio"].with_context(
                gz_termos_desligados=marca_do_servidor())
            titular = env["res.partner"].create({
                "name": "Titular corrida %s" % sufixo, "is_paciente": True,
                "vat": _cpf(300000000 + base)})
            v_tit = Vinculo.create({
                "paciente_id": titular.id, "convenio_id": convenio.id,
                "numero_identificacao": "UC-CORRIDA-%s" % sufixo,
                "data_adesao": fields.Date.today() - relativedelta(months=3)})
            v_tit.gz_registrar_aceite("presencial", "termo de teste O1D")
            dependente = env["res.partner"].create({
                "name": "Dependente corrida %s" % sufixo, "is_paciente": True,
                "vat": _cpf(400000000 + base)})
            v_dep = Vinculo.create({
                "paciente_id": dependente.id, "convenio_id": convenio.id,
                "tipo_titularidade": "dependente", "titular_id": titular.id,
                "numero_identificacao": v_tit.numero_identificacao,
                "ativo": False, "aguardando_aprovacao": True})
            env.flush_all()
            cr.commit()
            return v_tit.id, v_dep.id

    def _vinculos(self, env, v_tit_id, v_dep_id):
        Vinculo = env["gz.clinica.paciente.convenio"].with_context(
            gz_termos_desligados=marca_do_servidor())
        return Vinculo.browse(v_tit_id), Vinculo.browse(v_dep_id)

    def _cancelar(self, env, v_tit_id, v_dep_id):
        self._vinculos(env, v_tit_id, v_dep_id)[0].gz_cancelar_contrato("Corrida O1D")
        env.flush_all()

    def _aprovar(self, env, v_tit_id, v_dep_id):
        self._vinculos(env, v_tit_id, v_dep_id)[1].write(
            {"ativo": True, "aguardando_aprovacao": False})
        env.flush_all()

    def _tentar(self, cr, funcao, *args):
        """Roda e confirma; devolve o erro (já desfeito) ou None."""
        try:
            with mute_logger("odoo.sql_db"):
                funcao(self._env(cr), *args)
            cr.commit()
            return None
        except (pg_errors.SerializationFailure, ValidationError) as erro:
            cr.rollback()
            return erro

    def _estado(self, v_tit_id, v_dep_id):
        with self.registry.cursor() as cr:
            v_tit, v_dep = self._vinculos(self._env(cr), v_tit_id, v_dep_id)
            return v_tit.ativo, v_dep.ativo

    def test_aprovacao_depois_do_cancelamento_com_a_fotografia_velha(self):
        """A aprovação começou ANTES do cancelamento terminar (fotografia com o titular ativo)."""
        v_tit_id, v_dep_id = self._cenario()
        with self.registry.cursor() as cr_aprovacao:
            cr_aprovacao.execute("SELECT 1")          # a transação da aprovação começa aqui
            with self.registry.cursor() as cr_cancelamento:
                self.assertIsNone(self._tentar(cr_cancelamento, self._cancelar,
                                               v_tit_id, v_dep_id))
            erro = self._tentar(cr_aprovacao, self._aprovar, v_tit_id, v_dep_id)
        self.assertIsNotNone(erro, "a aprovação com a fotografia velha não pode gravar")
        if isinstance(erro, pg_errors.SerializationFailure):
            # o Odoo repete a requisição: agora ela vê o titular cancelado e a regra recusa
            with self.registry.cursor() as cr:
                self.assertIsInstance(self._tentar(cr, self._aprovar, v_tit_id, v_dep_id),
                                      ValidationError)
        self.assertEqual(self._estado(v_tit_id, v_dep_id), (False, False),
                         "nenhum dependente ativo sem titular")

    def test_cancelamento_depois_da_aprovacao_com_a_fotografia_velha(self):
        """O cancelamento começou ANTES da aprovação terminar (fotografia sem o dependente)."""
        v_tit_id, v_dep_id = self._cenario()
        with self.registry.cursor() as cr_cancelamento:
            cr_cancelamento.execute("SELECT 1")       # a transação do cancelamento começa aqui
            with self.registry.cursor() as cr_aprovacao:
                self.assertIsNone(self._tentar(cr_aprovacao, self._aprovar, v_tit_id, v_dep_id))
            erro = self._tentar(cr_cancelamento, self._cancelar, v_tit_id, v_dep_id)
        self.assertIsInstance(erro, pg_errors.SerializationFailure,
                              "o cancelamento com a fotografia velha não pode gravar")
        # o Odoo repete a requisição: a cascata agora leva o dependente aprovado
        with self.registry.cursor() as cr:
            self.assertIsNone(self._tentar(cr, self._cancelar, v_tit_id, v_dep_id))
        self.assertEqual(self._estado(v_tit_id, v_dep_id), (False, False),
                         "a cascata levou o dependente aprovado")
