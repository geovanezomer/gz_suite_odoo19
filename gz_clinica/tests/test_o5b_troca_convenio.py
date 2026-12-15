# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 5, tarefa O5B — troca para OUTRA cooperativa (ou convênio)
com continuidade (D1, cenário 6b).

* **Só o gestor** (ou o administrador do sistema) troca — a recepção, direto ou em `sudo` (o
  balcão), é recusada.
* **A família inteira passa** para o convênio novo no mesmo ato (ninguém fica fora do sistema): o
  contrato antigo encerra SEM multa (motivo "Mudou de cooperativa"), o novo nasce pelo servidor no
  plano VIGENTE do destino, com a UC nova, SEM taxa de adesão nem de inclusão, e com as datas
  herdadas (adesão de cada um, início do contrato da família, permanência).
* **O titular assina antes** o termo de adesão do convênio novo: sem ele, recusa; com ele, o aceite
  do vínculo novo é "aceito" com o documento.
* **"Um titular por UC"** (onda 1, D11): recusa no convênio de destino; noutro, só o alerta.
* **O maior risco de regressão (plano §6):** nada de "adesão fantasma" — o contador de trocas, a
  quarentena e a janela de 7 dias da desistência NÃO reabrem (um teste para cada).
* **O popup** "o que vai acontecer" é calculado no servidor; "Não" não grava nada.

Vermelho contra `o2_integra` (8360428): `gz_trocar_convenio` não existe (só havia "cancelar com
multa + adesão nova"). Contra uma troca ingênua (cancelar isento + adesão nova), os testes de trocas,
quarentena, desistência e adesão fantasma falham — ver o relatório O5B.

Rodar: --test-tags gz_o5b
"""
import base64

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase

PDF = base64.b64encode(b"%PDF-1.4\n% termo de adesao da cooperativa nova assinado\n")
SO_GESTOR = "Trocar de cooperativa ou convênio é do gestor"


def _cpf(numero):
    """CPF válido (fictício) a partir de 9 dígitos."""
    digitos = [int(c) for c in "%09d" % (numero % 10 ** 9)]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class _Troca(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        Partner = cls.env["res.partner"]
        cls.coop_a = Partner.create({
            "name": "Cooperativa Antiga (o5b)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.coop_b = Partner.create({
            "name": "Cooperativa Nova (o5b)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 40.0, "valor_dependente": 20.0})
        cls.coop_c = Partner.create({
            "name": "Terceira Cooperativa (o5b)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 30.0, "valor_dependente": 15.0})
        regras = {"vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
                  "multa_modelo": "fixa", "trocas_max": 1, "trocas_periodo_meses": 12,
                  "quarentena_reinclusao_dias": 60, "dependentes_max": 5,
                  "taxa_adesao": 50.0, "taxa_inclusao_dependente": 20.0}
        Plano = cls.env["gz.clinica.plano.comercial"]
        cls.plano_a = Plano.create(dict(regras, name="Família A (o5b)",
                                        convenio_id=cls.coop_a.id, multa_valor_fixo=150.0))
        cls.plano_b_velho = Plano.create(dict(regras, name="Família B 2020 (o5b)",
                                              convenio_id=cls.coop_b.id, multa_valor_fixo=99.0))
        cls.plano_b = Plano.create(dict(regras, name="Família B vigente (o5b)",
                                        vigencia_inicio="2024-01-01",
                                        convenio_id=cls.coop_b.id, multa_valor_fixo=200.0))
        Plano.create(dict(regras, name="Família C (o5b)", convenio_id=cls.coop_c.id,
                          multa_valor_fixo=10.0))
        cls.recepcao = new_test_user(cls.env, login="o5b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="o5b_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.medico = cls._gz_profissional()
        cls.n = 0
        cls.horas = 0

    # ── montagem ──────────────────────────────────────────────────────
    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o5b %02d" % (nome, self.n), vat=_cpf(553310000 + self.n))

    def _uc(self):
        type(self).n += 1
        return "8%03d.%03d-%02d" % (self.n, 500 + self.n, self.n)

    def _familia(self, dependentes=2, dias=90, convenio=None):
        convenio = convenio or self.coop_a
        titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Ana Titular").id, "convenio_id": convenio.id,
            "numero_identificacao": self._uc(),
            "data_adesao": self.hoje - relativedelta(days=dias)})
        titular.gz_registrar_aceite("presencial", "termo de teste o5b")
        deps = self.Vinculo.browse()
        for i in range(dependentes):
            deps |= self._dependente(titular, "Dep%d" % i)
        return titular, deps

    def _dependente(self, titular, nome=None, pessoa=None):
        return self.Vinculo.create({
            "paciente_id": (pessoa or self._pessoa(nome or "Dep")).id,
            "convenio_id": titular.convenio_id.id, "tipo_titularidade": "dependente",
            "titular_id": titular.paciente_id.id,
            "numero_identificacao": titular.numero_identificacao})

    def _trocar(self, titular, usuario=None, destino=None, uc=None, **extra):
        usuario = usuario or self.gestor
        return titular.with_user(usuario).gz_trocar_convenio(
            destino or self.coop_b, uc if uc is not None else self._uc(),
            termo=extra.pop("termo", PDF), termo_nome="termo_b.pdf", **extra)

    def _ativo_em(self, pessoa, convenio):
        return self.Vinculo.search([("paciente_id", "=", pessoa.id),
                                    ("convenio_id", "=", convenio.id), ("ativo", "=", True)])

    def _nada_mudou(self, titular, deps):
        (titular | deps).invalidate_recordset()
        self.assertTrue(titular.ativo)
        self.assertTrue(all(deps.mapped("ativo")))
        self.assertFalse(self._ativo_em(titular.paciente_id, self.coop_b))
        self.assertFalse(titular.evento_ids.filtered(lambda e: e.tipo == "cancelamento"))


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bSoGestor(_Troca):
    """Só o gestor (ou o administrador) conclui — no modelo, antes do `sudo`."""

    def test_recepcao_direto_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            self._trocar(titular, usuario=self.recepcao)
        self._nada_mudou(titular, deps)

    def test_recepcao_em_sudo_recusa(self):
        """O balcão roda em `sudo` com o usuário da recepção: `env.su` não é o gestor."""
        titular, deps = self._familia()
        with self.assertRaisesRegex(AccessError, SO_GESTOR):
            titular.with_user(self.recepcao).sudo().gz_trocar_convenio(
                self.coop_b, self._uc(), termo=PDF)
        self._nada_mudou(titular, deps)
        self.assertFalse(self.Vinculo.with_user(self.recepcao)._gz_pode_trocar_convenio())

    def test_gestor_troca(self):
        titular, deps = self._familia()
        novo = self._trocar(titular)
        self.assertEqual(novo.convenio_id, self.coop_b)
        self.assertTrue(novo.ativo)


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bAFamiliaPassa(_Troca):
    """A família inteira passa no mesmo ato, sem multa, sem taxa, com as datas herdadas."""

    def test_familia_inteira_no_convenio_novo_e_antigo_encerrado(self):
        titular, deps = self._familia()
        uc = self._uc()
        novo = self._trocar(titular, uc=uc)
        (titular | deps).invalidate_recordset()
        self.assertFalse(titular.ativo)
        self.assertFalse(any(deps.mapped("ativo")))
        self.assertEqual(novo.paciente_id, titular.paciente_id)
        self.assertEqual(novo.tipo_titularidade, "titular")
        self.assertEqual(novo.numero_identificacao, uc)
        for dep in deps:
            novo_dep = self._ativo_em(dep.paciente_id, self.coop_b)
            self.assertEqual(len(novo_dep), 1, "%s foi junto" % dep.paciente_id.name)
            self.assertEqual(novo_dep.titular_id, titular.paciente_id)
            self.assertEqual(novo_dep.numero_identificacao, uc)
        mensal = self.Vinculo.gz_mensalidade_da_familia(titular.paciente_id, self.coop_b)
        self.assertEqual(mensal["total"], 80.0, "a mensalidade é a do convênio novo")

    def test_plano_vigente_do_convenio_novo(self):
        titular, deps = self._familia()
        novo = self._trocar(titular)
        self.assertEqual(novo.plano_id, self.plano_b,
                         "o plano é o VIGENTE do destino (não o da data de adesão herdada)")
        for dep in deps:
            self.assertEqual(self._ativo_em(dep.paciente_id, self.coop_b).plano_id, self.plano_b)

    def test_sem_multa_e_com_o_motivo(self):
        titular, deps = self._familia()
        self.assertEqual(titular.gz_calcular_multa()[0], 150.0, "o cenário precisa de multa")
        self._trocar(titular)
        eventos = titular.evento_ids
        self.assertFalse(eventos.filtered(lambda e: e.tipo == "multa"))
        cancelamento = eventos.filtered(lambda e: e.tipo == "cancelamento")
        self.assertEqual(len(cancelamento), 1)
        self.assertIn("Mudou de cooperativa", cancelamento.motivo)
        self.assertIn(self.coop_b.name, cancelamento.motivo)

    def test_sem_taxa_de_adesao_nem_de_inclusao(self):
        titular, deps = self._familia()
        novo = self._trocar(titular)
        familia = novo | self.Vinculo._gz_vinculos_familia(novo.paciente_id, self.coop_b)
        self.assertEqual(len(familia), 3)
        taxas = familia.evento_ids.filtered(lambda e: e.tipo in ("adesao", "inclusao") or e.valor)
        self.assertFalse(taxas, "nenhuma adesão/inclusão (nem taxa) no convênio novo")

    def test_datas_herdadas(self):
        titular, deps = self._familia(dias=90)
        deps[0].sudo().data_adesao = self.hoje - relativedelta(days=30)
        novo = self._trocar(titular)
        self.assertEqual(novo.data_adesao, titular.data_adesao)
        self.assertEqual(novo.data_inicio_contrato, titular.data_inicio_contrato)
        self.assertEqual(novo.gz_permanencia_ate,
                         titular.data_inicio_contrato + relativedelta(months=12))
        for dep in deps:
            self.assertEqual(self._ativo_em(dep.paciente_id, self.coop_b).data_adesao,
                             dep.data_adesao, "o prazo de uso do desconto não recomeça")

    def test_cascata_nao_gasta_troca(self):
        titular, deps = self._familia()
        self._trocar(titular)
        saidas = deps.evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saidas), 2)
        self.assertTrue(all(saidas.mapped("gz_sem_troca")))

    def test_elo_nos_eventos(self):
        titular, deps = self._familia()
        novo = self._trocar(titular)
        familia = novo | self.Vinculo._gz_vinculos_familia(novo.paciente_id, self.coop_b)
        elos = familia.evento_ids.filtered(lambda e: e.tipo == "troca_convenio")
        self.assertEqual(len(elos), 3)
        self.assertEqual(elos.gz_convenio_anterior_id, self.coop_a)
        self.assertEqual(elos.gz_vinculo_anterior_id, titular | deps)

    def test_aceite_do_novo_com_o_termo(self):
        titular, deps = self._familia()
        novo = self._trocar(titular)
        self.assertEqual(novo.aceite_estado, "aceito")
        self.assertTrue(novo.aceite_documento)

    def test_sem_termo_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "assina ANTES"):
            self._trocar(titular, termo=False)
        self._nada_mudou(titular, deps)

    def test_mesma_cooperativa_recusa(self):
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "aditivo"):
            self._trocar(titular, destino=self.coop_a)
        self._nada_mudou(titular, deps)

    def test_consultas_marcadas_vao_junto(self):
        titular, deps = self._familia()
        type(self).horas += 1
        consulta = self.Consulta.create({
            "paciente_id": deps[0].paciente_id.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.now() + relativedelta(days=5, hours=self.horas)})
        self.assertEqual(consulta.convenio_id, self.coop_a)
        self._trocar(titular)
        consulta.invalidate_recordset()
        self.assertEqual(consulta.convenio_id, self.coop_b, "não virou particular")
        self.assertEqual(consulta.gz_carteirinha_id,
                         self._ativo_em(deps[0].paciente_id, self.coop_b))
        self.assertFalse(consulta.gz_saida_convenio_escolha)

    def test_cooperativa_antiga_avisada(self):
        titular, deps = self._familia()
        self._trocar(titular)
        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"), ("res_id", "=", titular.paciente_id.id),
            ("summary", "ilike", "cooperativa antiga")])
        self.assertTrue(atividades)
        self.assertIn(self.coop_a.name, atividades[0].note)


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bUmTitularPorUc(_Troca):
    """Onda 1 (D11): recusa no MESMO convênio (o de destino); noutro, só o alerta."""

    def test_uc_ocupada_no_destino_recusa(self):
        ocupante, _deps = self._familia(dependentes=0, convenio=self.coop_b)
        titular, deps = self._familia()
        with self.assertRaisesRegex(UserError, "já tem um titular ativo neste convênio"):
            self._trocar(titular, uc=ocupante.numero_identificacao)
        self._nada_mudou(titular, deps)

    def test_uc_em_outro_convenio_so_alerta(self):
        outro, _deps = self._familia(dependentes=0, convenio=self.coop_c)
        titular, deps = self._familia()
        previa = titular.with_user(self.gestor).gz_troca_convenio_previa(
            self.coop_b, outro.numero_identificacao)
        self.assertFalse(previa["erro"])
        self.assertIn("atenção", previa["texto"])
        novo = self._trocar(titular, uc=outro.numero_identificacao)
        self.assertTrue(novo.ativo)


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bNadaReabre(_Troca):
    """O maior risco de regressão (plano §6): a troca não é uma "adesão fantasma"."""

    def test_sem_adesao_fantasma(self):
        titular, deps = self._familia()
        adesao = titular.evento_ids.filtered(lambda e: e.tipo == "adesao")
        novo = self._trocar(titular)
        self.assertFalse(novo.evento_ids.filtered(lambda e: e.tipo == "adesao"))
        self.assertEqual(
            self.Vinculo._gz_inicio_contrato_familia(novo.paciente_id.id, self.coop_b.id),
            adesao, "o contrato atual começa na adesão ORIGINAL")

    def test_trocas_nao_reabrem(self):
        titular, deps = self._familia(dependentes=3)
        # a família gasta a única troca do período na cooperativa antiga
        deps[2].write({"ativo": False})
        self._dependente(titular, "Entrou no lugar")
        novo = self._trocar(titular)
        sai = self._ativo_em(deps[1].paciente_id, self.coop_b)
        sai.write({"ativo": False})
        with self.assertRaisesRegex(UserError, "substitui"):
            self._dependente(novo, "Segunda troca")

    def test_quarentena_nao_reabre(self):
        titular, deps = self._familia(dependentes=2)
        deps[1].write({"ativo": False})
        novo = self._trocar(titular)
        with self.assertRaisesRegex(UserError, "só pode voltar a partir de"):
            self._dependente(novo, pessoa=deps[1].paciente_id)

    def test_desistencia_nao_reabre(self):
        """O termo de adesão novo é assinado HOJE: a janela dos 7 dias continua a do contrato
        original (fechada) — cancelar logo depois paga a multa do plano."""
        titular, deps = self._familia(dias=90)
        novo = self._trocar(titular)
        self.assertFalse(novo._gz_janela_desistencia(self.hoje)["dentro"])
        self.assertEqual(novo.gz_calcular_multa()[0], 200.0)
        cobrada = novo.with_user(self.gestor).gz_cancelar_contrato("Quer sair logo depois")
        self.assertEqual(cobrada, 200.0)

    def test_desistencia_dentro_continua_dentro(self):
        """Guarda: "não pune" — quem ainda estava nos 7 dias continua nos mesmos 7 dias."""
        titular, deps = self._familia(dias=2)
        self.assertTrue(titular._gz_janela_desistencia(self.hoje)["dentro"])
        novo = self._trocar(titular)
        janela = novo._gz_janela_desistencia(self.hoje)
        self.assertTrue(janela["dentro"])
        self.assertEqual(janela["prazo"], titular._gz_janela_desistencia(self.hoje)["prazo"])

    def test_incluir_a_mais_depois_nao_e_troca(self):
        """A cascata da troca não gasta troca: incluir alguém A MAIS no convênio novo não conta."""
        titular, deps = self._familia(dependentes=1)
        novo = self._trocar(titular)
        entrou = self._dependente(novo, "A mais")
        self.assertFalse(entrou.evento_ids.filtered(lambda e: e.tipo == "inclusao").eh_troca)


@tagged("post_install", "-at_install", "gz_o5b")
class TestO5bPopup(_Troca):
    """"O que vai acontecer", calculado no servidor; "Não" não grava nada."""

    def test_frases_do_popup(self):
        titular, deps = self._familia()
        previa = titular.with_user(self.gestor).gz_troca_convenio_previa(self.coop_b, self._uc())
        self.assertFalse(previa["erro"])
        texto = previa["texto"]
        inicio = titular.data_inicio_contrato.strftime("%d/%m/%Y")
        for trecho in (
                "%s e 2 dependente(s) passam de %s para %s" % (
                    titular.paciente_id.name, self.coop_a.name, self.coop_b.name),
                "sem multa", "prazos e permanência continuam (desde %s)" % inicio,
                "nova mensalidade R$ 80,00",
                "assina o termo de adesão de %s (débito na UC nova)" % self.coop_b.name,
                "avise a cooperativa antiga"):
            self.assertIn(trecho, texto)

    def test_janela_nao_grava_e_sim_troca(self):
        titular, deps = self._familia()
        Wizard = self.env["gz.clinica.troca.convenio.wizard"].with_user(self.gestor)
        janela = Wizard.create({"vinculo_id": titular.id, "convenio_novo_id": self.coop_b.id,
                                "numero": self._uc(), "termo": PDF,
                                "termo_nome": "termo.pdf"})
        self.assertTrue(janela.gz_pode_trocar)
        self.assertIn("sem multa", janela.previa_texto)
        self.assertFalse(janela.previa_erro)
        # "Não" (fechar) não grava nada
        self._nada_mudou(titular, deps)
        janela.action_sim()
        titular.invalidate_recordset()
        self.assertFalse(titular.ativo)
        self.assertTrue(self._ativo_em(titular.paciente_id, self.coop_b))

    def test_janela_mostra_a_recusa(self):
        titular, deps = self._familia()
        janela = self.env["gz.clinica.troca.convenio.wizard"].with_user(self.gestor).create({
            "vinculo_id": titular.id, "convenio_novo_id": self.coop_a.id, "numero": "1"})
        self.assertIn("aditivo", janela.previa_erro)
        self.assertFalse(janela.previa_texto)

    def test_acao_abre_a_janela(self):
        titular, deps = self._familia()
        acao = titular.with_user(self.gestor).action_gz_trocar_convenio()
        self.assertEqual(acao["res_model"], "gz.clinica.troca.convenio.wizard")
        self.assertEqual(acao["context"]["default_vinculo_id"], titular.id)
