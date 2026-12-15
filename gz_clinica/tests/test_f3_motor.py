# -*- coding: utf-8 -*-
"""Obra ARQ, F3 — o MOTOR DE FAMÍLIA, E1 (forma nova ao lado; `05_desenho_motor.md`).

Vermelhos no código antigo (`obra0512a` + F2): o modelo `gz.clinica.familia` não existe — todo
teste aqui cai no `setUpClass`/na primeira chamada. Cada teste prova uma peça do contrato:

* a prévia tem TODOS os campos do contrato, em toda ação, com recusa ou sem (§1.4);
* "não existe" e "não é seu" devolvem o MESMO dicionário (REV-1), antes de qualquer `sudo`;
* a prévia do motor é a prévia de hoje (o motor DELEGA: as frases do "Tirar do contrato" são as
  de `_gz_previa_saida`) — nenhuma regra copiada;
* `efetivar` sem chave/versão recusa sem gravar; a versão que mudou recusa (`contrato_mudou`);
* D4: a mesma chave duas vezes faz UMA vez (`repetido=True`); a recusa não prende a chave (REV-3);
* D1: a família ocupada por outra conexão → `familia_ocupada` depois do limite, nada gravado;
* o canal do `Ator` vai no histórico (`gz.clinica.vinculo.evento.canal`);
* Q62: o dependente FALECIDO (confirmado pelo gestor) sai pela recepção sem termo e sem gastar
  troca; sem a confirmação, recusa;
* a fábrica de testes grava o vínculo pelo motor (`Ator.sistema("teste")`, canal "teste").
"""
from unittest.mock import patch

from odoo.sql_db import db_connect
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models import familia_motor
from odoo.addons.gz_clinica.models.familia_ator import Ator
from odoo.addons.gz_clinica.models.familia_trava import TRAVA_FAMILIA

from . import fabrica
from .comum import GzClinicaTestCase

CAMPOS_PREVIA = {
    "acao", "pode", "recusa", "papel_exigido", "etapa_final", "efetivo_em", "dia", "quem_sai",
    "quem_entra", "quem_assina", "termos", "multa", "mensalidade", "taxa", "troca", "quarentena",
    "limite", "consultas", "encerra_junto", "avisos", "desfazer", "confirmacoes", "versao",
    "chave", "frases", "texto"}
CAMPOS_RESULTADO = {
    "ok", "acao", "recusa", "repetido", "etapa", "efetivo_em", "pedido_id", "termo_ids",
    "evento_ids", "vinculo_ids", "avisos", "proximo_passo", "frases", "texto"}


class _BaseMotor(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env["res.company"].create({"name": "Unidade F3 Motor"})
        cls.outra_unidade = cls.env["res.company"].create({"name": "Outra Unidade F3"})
        cls.convenio = fabrica.convenio(cls.env, "Convênio F3 Motor", 30.0, 15.0,
                                        convenio_company_id=cls.unidade.id)
        cls.plano = fabrica.plano(cls.env, cls.convenio, "Plano F3 Motor", trocas_max=1,
                                  trocas_periodo_meses=12)
        cls.recepcao = new_test_user(
            cls.env, login="f3_recepcao", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="f3_gestor", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")
        cls.recepcao_fora = new_test_user(
            cls.env, login="f3_recepcao_fora", company_id=cls.outra_unidade.id,
            company_ids=[(6, 0, cls.outra_unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")
        cls.Familia = cls.env["gz.clinica.familia"]

    def setUp(self):
        super().setUp()
        self.fam = fabrica.familia(self.env, n_dependentes=2, convenio=self.convenio,
                                   plano=self.plano, nome="F3")
        self.dep = self.fam.vinculos_dependentes[0]

    def _familia_b(self):
        return fabrica.familia(self.env, n_dependentes=0, convenio=self.convenio,
                               plano=self.plano, nome="F3 B")

    def _como(self, usuario):
        return self.Familia.with_user(usuario), Ator.interno(usuario)


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_motor")
class TestF3Contrato(_BaseMotor):

    def test_previa_tem_todos_os_campos_em_toda_acao(self):
        familia, ator = self._como(self.gestor)
        for acao in familia_motor.CATALOGO:
            for vinculo in (self.fam.vinculo, self.dep):
                with self.subTest(acao=acao, vinculo=vinculo.tipo_titularidade):
                    previa = familia.previa(acao, vinculo, ator, {})
                    self.assertEqual(set(previa), CAMPOS_PREVIA)
        previa = familia.previa("nao_existe", self.dep, ator)
        self.assertEqual(set(previa), CAMPOS_PREVIA)
        self.assertEqual(previa["recusa"]["codigo"], "acao_desconhecida")

    def test_resultado_tem_todos_os_campos(self):
        familia, ator = self._como(self.recepcao)
        resultado = familia.efetivar("excluir", self.dep, ator, {})
        self.assertEqual(set(resultado), CAMPOS_RESULTADO)
        self.assertFalse(resultado["ok"])

    def test_nao_existe_e_nao_e_seu_sao_o_mesmo_dicionario(self):
        """REV-1: a recepcionista de OUTRA unidade pede a prévia de uma família desta unidade — o
        mesmo dicionário de um vínculo que não existe (nenhum nome, multa ou consulta sai)."""
        familia, ator = self._como(self.recepcao_fora)
        inexistente = self.env["gz.clinica.paciente.convenio"].browse(987654321)
        alheio = familia.previa("excluir", self.dep, ator, {})
        nada = familia.previa("excluir", inexistente, ator, {})
        for previa in (alheio, nada):
            previa.pop("chave")
        self.assertEqual(alheio, nada)
        self.assertEqual(alheio["recusa"]["codigo"], "nao_encontrado")
        self.assertEqual(familia.acoes(self.dep, ator), [])
        self.assertEqual(familia.efetivar("excluir", self.dep, ator, {}, "v", "c")["recusa"],
                         nada["recusa"])

    def test_acoes_da_linha_com_o_papel(self):
        familia, ator = self._como(self.recepcao)
        acoes = {a["acao"]: a for a in familia.acoes(self.dep, ator)}
        self.assertEqual(set(acoes), {"excluir", "sair_proprio", "virar_titular",
                                      "mudar_titular"})
        self.assertTrue(acoes["excluir"]["pode"])
        do_titular = {a["acao"]: a for a in familia.acoes(self.fam.vinculo, ator)}
        self.assertFalse(do_titular["transferir"]["pode"])
        self.assertEqual(do_titular["transferir"]["recusa"]["codigo"], "so_gestor")
        self.assertTrue(do_titular["cancelar"]["pode"])

    def test_previa_do_excluir_e_a_de_hoje(self):
        """O motor DELEGA: as frases são as de `_gz_previa_saida` (a dona de hoje), e os números
        são os da família (mensalidade 30 + 2×15 → 30 + 15)."""
        familia, ator = self._como(self.recepcao)
        previa = familia.previa("excluir", self.dep, ator, {"motivo": "pedido"})
        self.assertTrue(previa["pode"], previa["recusa"])
        self.assertEqual(previa["frases"], self.dep.sudo()._gz_previa_saida()["linhas"])
        self.assertEqual(previa["etapa_final"], "termo")
        self.assertEqual(previa["mensalidade"], {"antes": 60.0, "depois": 45.0, "muda": True})
        self.assertEqual(previa["quem_sai"][0]["vinculo_id"], self.dep.id)
        self.assertEqual(previa["quem_assina"][0]["id"], self.fam.titular.id)
        self.assertEqual(previa["troca"]["max"], 1)
        self.assertEqual(previa["dia"], self.unidade._gz_hoje())

    def test_efetivar_sem_chave_ou_versao_nao_grava(self):
        familia, ator = self._como(self.recepcao)
        resultado = familia.efetivar("excluir", self.dep, ator, {})
        self.assertEqual(resultado["recusa"]["codigo"], "chave_faltando")
        self.assertTrue(self.dep.ativo)

    def test_versao_mudou_recusa_sem_gravar(self):
        b = self._familia_b()
        familia, ator = self._como(self.recepcao)
        dados = {"novo_id": b.vinculo.id}
        previa = familia.previa("mudar_titular", self.dep, ator, dados)
        self.assertTrue(previa["pode"], previa["recusa"])
        # outra pessoa mexe na família entre a prévia e o "confirmar"
        fabrica.dependente(self.env, self.fam.vinculo, nome="Entrou depois F3")
        resultado = familia.efetivar("mudar_titular", self.dep, ator, dados, previa["versao"],
                                     previa["chave"])
        self.assertEqual(resultado["recusa"]["codigo"], "contrato_mudou")
        self.assertTrue(self.dep.ativo)
        self.assertEqual(self.dep.titular_id, self.fam.titular)


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_motor")
class TestF3ChaveETrava(_BaseMotor):

    def test_clique_duplo_faz_uma_vez(self):
        """D4: a mesma chave de novo devolve o mesmo resultado (`repetido=True`) sem refazer."""
        b = self._familia_b()
        familia, ator = self._como(self.recepcao)
        dados = {"novo_id": b.vinculo.id, "motivo": "pediu"}
        previa = familia.previa("mudar_titular", self.dep, ator, dados)
        primeiro = familia.efetivar("mudar_titular", self.dep, ator, dados, previa["versao"],
                                    previa["chave"])
        self.assertTrue(primeiro["ok"], primeiro["recusa"])
        self.assertFalse(primeiro["repetido"])
        self.assertFalse(self.dep.ativo)
        eventos = self.env["gz.clinica.vinculo.evento"].search_count([])
        segundo = familia.efetivar("mudar_titular", self.dep, ator, dados, previa["versao"],
                                   previa["chave"])
        self.assertTrue(segundo["ok"])
        self.assertTrue(segundo["repetido"])
        self.assertEqual(segundo["vinculo_ids"], primeiro["vinculo_ids"])
        self.assertEqual(self.env["gz.clinica.vinculo.evento"].search_count([]), eventos)
        self.assertEqual(self.env["gz.clinica.paciente.convenio"].search_count(
            [("paciente_id", "=", self.dep.paciente_id.id), ("titular_id", "=", b.titular.id)]),
            1)

    def test_recusa_nao_prende_a_chave(self):
        """REV-3: a recusa volta sem gravar a chave — o "tente de novo" tenta de verdade."""
        b = self._familia_b()
        familia, ator = self._como(self.recepcao)
        certo = {"novo_id": b.vinculo.id}
        previa = familia.previa("mudar_titular", self.dep, ator, certo)
        errado = {"novo_id": self.fam.vinculo.id}      # o titular de agora: recusa
        recusa = familia.efetivar("mudar_titular", self.dep, ator, errado, previa["versao"],
                                  previa["chave"])
        self.assertFalse(recusa["ok"])
        self.assertTrue(self.dep.ativo)
        feito = familia.efetivar("mudar_titular", self.dep, ator, certo, previa["versao"],
                                 previa["chave"])
        self.assertTrue(feito["ok"], feito["recusa"])
        self.assertFalse(feito["repetido"])

    def test_familia_ocupada_desiste_sem_gravar(self):
        """D1: outra conexão segura a trava da família; passado o limite, `familia_ocupada`."""
        b = self._familia_b()
        familia, ator = self._como(self.recepcao)
        dados = {"novo_id": b.vinculo.id}
        previa = familia.previa("mudar_titular", self.dep, ator, dados)
        outra = db_connect(self.env.cr.dbname).cursor()
        try:
            # a trava da família NOVA (B): esta transação já segura a da família A (a inclusão dos
            # dependentes na fábrica a pegou); o motor trava as duas, em ordem de id
            outra.execute("SET lock_timeout = '2s'")
            outra.execute("SELECT pg_try_advisory_xact_lock(%s, %s)", (TRAVA_FAMILIA, b.titular.id))
            self.assertTrue(outra.fetchone()[0], "a outra conexão segura a família B")
            with patch.object(familia_motor, "ESPERA_TRAVA_FAMILIA", "300ms"):
                resultado = familia.efetivar("mudar_titular", self.dep, ator, dados,
                                             previa["versao"], previa["chave"])
        finally:
            outra.rollback()
            outra.close()
        self.assertEqual(resultado["recusa"]["codigo"], "familia_ocupada")
        self.assertTrue(self.dep.ativo)
        # a trava solta: a mesma chave tenta de verdade
        resultado = familia.efetivar("mudar_titular", self.dep, ator, dados, previa["versao"],
                                     previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])

    def test_canal_vai_no_historico(self):
        b = self._familia_b()
        familia, ator = self._como(self.recepcao)
        dados = {"novo_id": b.vinculo.id}
        previa = familia.previa("mudar_titular", self.dep, ator, dados)
        resultado = familia.efetivar("mudar_titular", self.dep, ator, dados, previa["versao"],
                                     previa["chave"])
        eventos = self.env["gz.clinica.vinculo.evento"].browse(resultado["evento_ids"])
        self.assertTrue(eventos)
        self.assertEqual(set(eventos.mapped("canal")), {"backend"})
        self.assertIn("Pronto.", resultado["texto"])

    def test_fabrica_grava_pelo_motor(self):
        adesao = self.fam.vinculo.evento_ids.filtered(lambda e: e.tipo == "adesao")
        self.assertEqual(adesao.canal, "teste")

    def test_carregar_so_o_sistema(self):
        familia, ator = self._como(self.gestor)
        resultado = familia.efetivar("carregar", self.env["gz.clinica.paciente.convenio"], ator,
                                     {"paciente_id": self.dep.paciente_id.id}, "v", "c")
        self.assertEqual(resultado["recusa"]["codigo"], "so_sistema")


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_motor")
class TestF3DependenteFalecido(_BaseMotor):
    """Q62 (dono, 05/12): a saída do dependente falecido é da recepção, sem termo do titular, com o
    falecimento CONFIRMADO pelo gestor; não gasta troca e não tem quarentena."""

    def test_sem_confirmacao_recusa(self):
        familia, ator = self._como(self.recepcao)
        previa = familia.previa("excluir", self.dep, ator, {"falecimento": True})
        self.assertEqual(previa["recusa"]["codigo"], "falecimento_nao_confirmado")

    def test_confirmado_sai_sem_termo_e_sem_gastar_troca(self):
        self.dep.paciente_id._gz_confirmar_falecimento(self.gestor, data=self.unidade._gz_hoje())
        familia, ator = self._como(self.recepcao)
        dados = {"falecimento": True}
        previa = familia.previa("excluir", self.dep, ator, dados)
        self.assertTrue(previa["pode"], previa["recusa"])
        self.assertEqual(previa["etapa_final"], "efeito")
        self.assertTrue(previa["multa"]["isenta"])
        resultado = familia.efetivar("excluir", self.dep, ator, dados, previa["versao"],
                                     previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        self.assertFalse(resultado["termo_ids"])
        self.assertFalse(self.dep.ativo)
        saida = self.dep.evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertTrue(saida.gz_sem_troca)
        self.assertEqual(saida.canal, "backend")

