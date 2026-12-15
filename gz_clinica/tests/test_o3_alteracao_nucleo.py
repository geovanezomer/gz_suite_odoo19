# -*- coding: utf-8 -*-
"""Onda 3 do ciclo do contrato, T1-A (25/11/2026): a alteração do contrato no NÚCLEO.

Porte dos testes do 20 (`test_l4_contrato.py` TestL4Alteracao, `test_f2cli_0111.py` PRD-N4,
`test_o1211_r4_nucleo.py` falecido, `test_contato_portas.py` e-mail) para o vínculo do titular do 19,
com os TEXTOS do 19 (`editar.py`). Neste tempo ninguém chama o núcleo ainda: o balcão segue com o
dele, e a fotografia do implementador C prova que os dois dizem o mesmo.

Família COM CPF. Todos falham no código antigo (o2_integra): `_gz_previa_alteracao`,
`_gz_aplicar_alteracao`, `_gz_bloqueio_exclusao` (no vínculo), `_gz_conferir_*` e
`_gz_travar_linhas` não existiam, e `gz_previa_entrada` não tinha `ficariam`/`trocas_usadas`.
Rodar: --test-tags gz_o3a"""
from datetime import timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models import alteracao_regra
from odoo.addons.gz_clinica.models.alteracao_contrato import (
    TEXTO_MUDOU_CONTRATO, TEXTO_NADA_MUDOU)

from .comum import GzClinicaTestCase
from .fabrica import cpf as _cpf


@tagged("post_install", "-at_install", "gz_o3a")
class TestO3AlteracaoNucleo(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.unidade = cls.env.company
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa O3A", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 30.0, "valor_dependente": 15.0,
            "convenio_company_id": cls.unidade.id})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano O3A", "convenio_id": cls.coop.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 1, "trocas_periodo_meses": 12, "dependentes_max": 3,
            "permanencia_meses": 12, "multa_modelo": "fixa", "multa_valor_fixo": 100.0,
            "quarentena_reinclusao_dias": 0})
        grupos = "base.group_user,base.group_partner_manager"
        cls.recepcao = new_test_user(cls.env, login="o3a_recepcao",
                                     groups=grupos + ",gz_clinica.group_recepcao")
        cls.sem_papel = new_test_user(cls.env, login="o3a_sem_papel", groups=grupos)
        cls.gestor = new_test_user(cls.env, login="o3a_gestor",
                                   groups=grupos + ",gz_clinica.group_gestor")
        cls.n = 0

    def _cpf_novo(self):
        type(self).n += 1
        return _cpf(733100000 + self.n)

    def _titular(self, nome, uc="70707", meses=0):
        pessoa = self._gz_paciente(nome, vat=self._cpf_novo(), phone="48999110000",
                                   street="Rua Velha, 1", city="Cocal do Sul")
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.coop.id, "numero_identificacao": uc,
            "data_adesao": fields.Date.context_today(pessoa) - relativedelta(months=meses)})
        vinculo.gz_registrar_aceite("presencial", "Termo impresso e assinado (o3a)")
        return vinculo

    def _dep(self, titular_v, nome, com_cpf=True, **extra):
        if com_cpf:
            extra.setdefault("vat", self._cpf_novo())
        pessoa = self._gz_paciente(nome, **extra)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": titular_v.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": titular_v.paciente_id.id,
            "numero_identificacao": titular_v.numero_identificacao})

    def setUp(self):
        super().setUp()
        self.titular = self._titular("Caio Titular O3A")
        self.filho = self._dep(self.titular, "Duda Filha",
                               data_nascimento=fields.Date.to_date("2015-03-04"))

    # ── a prévia ──────────────────────────────────────────────────────
    def test_previa_nao_grava_e_diz_o_que_vai_acontecer(self):
        antes = self.Vinculo.search_count([])
        eventos = self.Evento.search_count([])
        previa = self.titular._gz_previa_alteracao({"incluir": [{
            "nome": "Elis Nova", "data_nascimento": "2018-01-02"}]})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual((self.Vinculo.search_count([]), self.Evento.search_count([])),
                         (antes, eventos), "a prévia não grava")
        self.assertEqual([a["tipo"] for a in previa["atos"]], ["inclusao"])
        self.assertTrue(previa["precisa_assinar"])
        # os termos são o que o gancho responde: [] sem a ponte de contratos; com a ponte instalada
        # (base com a suíte inteira), o termo de inclusão (`gz_contratos_clinica/models/ato_termo.py`)
        self.assertEqual(previa["termos"], self.titular._gz_termos_dos_atos(previa["atos"]))
        custo = previa["custo"]
        self.assertAlmostEqual(custo["mensalidade_depois"] - custo["mensalidade_antes"], 15.0)
        self.assertTrue(previa["mensalidade_muda"])
        self.assertTrue(previa["versao"])
        self.assertEqual(previa["plano"], {"incluir": [{"nome": "Elis Nova",
                                                        "data_nascimento": "2018-01-02"}]})
        self.assertEqual(previa["limite"]["ficariam"], 2)

    def test_nada_mudou(self):
        previa = self.titular._gz_previa_alteracao({"titular": {
            "name": "Caio  Titular O3A", "street": "Rua Velha, 1"}, "uc": "70.707",
            "dependentes": {self.filho.id: {"name": "Duda Filha"}}})
        self.assertEqual(previa["erro"], TEXTO_NADA_MUDOU)
        self.assertFalse(previa["plano"])

    def test_endereco_do_titular_entra_no_aditivo_no_t1(self):
        """D2_LIGADO = False: o dado livre continua no aditivo (a fotografia não muda). O3T3A: o
        T3 liga o D2 (`test_o3t3a_d2`); aqui, o comportamento com ele desligado."""
        with patch.object(alteracao_regra, "D2_LIGADO", False):
            previa = self.titular._gz_previa_alteracao({"titular": {
                "street": "Rua Nova, 45", "email": "outro@exemplo.com"}})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["atos"], [{"tipo": "dado_livre", "quem": "titular",
                                           "campos": ["street"], "assina": True}])
        self.assertEqual(previa["sem_termo"], [])
        self.assertEqual(previa["plano"]["aditivo"]["titular"], {"street": "Rua Nova, 45"},
                         "o e-mail do formulário é ignorado (Q6): só pelo Atualizar contato")
        self.assertEqual(previa["plano"]["aditivo"]["rotulos"], ["endereço"])
        self.assertEqual(previa["resumo"], [{"quem": "titular", "campo": "street",
                                             "rotulo": "Endereço", "antes": "Rua Velha, 1",
                                             "depois": "Rua Nova, 45"}])

    def test_nome_e_nascimento_juntos_e_troca_nao_correcao(self):
        previa = self.titular._gz_previa_alteracao({"dependentes": {self.filho.id: {
            "name": "Outra Pessoa", "data_nascimento": "2010-01-01"}}})
        self.assertIn("Pôr outra pessoa no lugar", previa["erro"])
        self.assertIn("Mudou o nome e nascimento de Duda", previa["erro"])
        so_nome = self.titular._gz_previa_alteracao({"dependentes": {self.filho.id: {
            "name": "Duda Filha Silva"}}})
        self.assertFalse(so_nome["erro"], so_nome["erro"])
        self.assertEqual([a["tipo"] for a in so_nome["atos"]], ["correcao"])
        self.assertEqual(so_nome["plano"]["aditivo"]["dependentes"],
                         {str(self.filho.id): {"name": "Duda Filha Silva"}})
        self.assertEqual(so_nome["plano"]["aditivo"]["rotulos"], ["Duda: nome"])

    def test_cpf_e_outro_dado_e_troca(self):
        previa = self.titular._gz_previa_alteracao({"dependentes": {self.filho.id: {
            "vat": self._cpf_novo(), "name": "Duda F. Souza"}}})
        self.assertIn("Mudou o CPF e nome de Duda", previa["erro"])

    def test_crianca_ganha_cpf_e_corrige_o_nome(self):
        """O CPF vazio → completo não conta como identidade (`editar.py:417`): é correção."""
        bebe = self._dep(self.titular, "Teo Bebe", com_cpf=False,
                         data_nascimento=fields.Date.to_date("2023-01-01"))
        cpf = self._cpf_novo()
        previa = self.titular._gz_previa_alteracao({"dependentes": {bebe.id: {
            "vat": cpf, "name": "Teo Bebe Souza"}}})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["plano"]["aditivo"]["dependentes"][str(bebe.id)],
                         {"name": "Teo Bebe Souza", "vat": cpf})

    def test_cpf_do_titular_e_de_outro_cadastro(self):
        bebe = self._dep(self.titular, "Rui Bebe", com_cpf=False)
        previa = self.titular._gz_previa_alteracao({"dependentes": {bebe.id: {
            "vat": self.titular.paciente_id.vat}}})
        self.assertEqual(previa["erro"], "O CPF de Rui Bebe é o mesmo do titular. Confira.")
        outro = self._gz_paciente("Alguem Fora O3A", vat=self._cpf_novo())
        previa = self.titular._gz_previa_alteracao({"dependentes": {bebe.id: {
            "vat": outro.vat, "name": "Rui Bebe Lima"}}})
        self.assertEqual(previa["erro"], "O CPF informado para Rui Bebe Lima já está em outro "
                                         "cadastro. Fale com o gestor.")

    def test_conferencias_um_a_um_com_o_nome_do_chamador(self):
        with self.assertRaisesRegex(UserError, "Mudou o nome e nascimento de Dudinha"):
            self.titular._gz_conferir_correcao_dependente(
                self.filho, {"name": "X Y", "data_nascimento": "2001-01-01"}, nome="Dudinha")
        self.assertTrue(self.titular._gz_conferir_correcao_dependente(
            self.filho, {"name": "Duda Filha", "data_nascimento": "2001-01-01"}),
            "o nome igual não conta")
        with self.assertRaisesRegex(UserError, "Mudou o nome e nascimento"):
            self.titular._gz_conferir_correcao_dependente(
                self.filho, {"name": "Duda F"}, historico={"data_nascimento"})
        with self.assertRaisesRegex(UserError, "O CPF de Fulano é o mesmo do titular"):
            self.titular._gz_conferir_cpf_novo(self.titular.paciente_id.vat,
                                               self.filho.paciente_id, nome="Fulano")
        self.assertTrue(self.titular._gz_conferir_cpf_novo(
            self.filho.paciente_id.vat, self.filho.paciente_id), "o próprio CPF dele passa")

    def test_limite_do_plano_na_previa(self):
        """O plano permite 3 dependentes: 1 + 3 = 4 é recusado antes de gravar."""
        previa = self.titular._gz_previa_alteracao({"incluir": [
            {"nome": "Fe Um"}, {"nome": "Gil Dois"}, {"nome": "Hel Tres"}]})
        self.assertIn("até 3", previa["erro"])

    def test_trocas_esgotadas_na_previa(self):
        """trocas_max = 1: sai 2, entram 2 — uma é troca e a outra, S1 (obra ARQ F3), entra a mais
        com a taxa de inclusão (antes, recusada na prévia)."""
        outro = self._dep(self.titular, "Ivo Outro")
        previa = self.titular._gz_previa_alteracao({
            "excluir": {self.filho.id: "pedido_titular", outro.id: "mudou"},
            "incluir": [{"nome": "Jade Entra"}, {"nome": "Kai Entra"}]})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual((previa["limite"]["trocas"], previa["limite"]["a_mais"]), (1, 1))
        self.assertTrue(any("inclusão a mais" in f for f in previa["frases"]))
        self.assertTrue(self.filho.ativo and outro.ativo)
        uma = self.titular._gz_previa_alteracao({"excluir": {self.filho.id: "pedido_titular"},
                                                 "incluir": [{"nome": "Jade Entra"}]})
        self.assertFalse(uma["erro"], uma["erro"])
        self.assertEqual([a["tipo"] for a in uma["atos"]], ["troca_dependente"])
        self.assertEqual(uma["limite"]["trocas"], 1)
        self.assertEqual(uma["plano"]["excluir"], {str(self.filho.id): "pedido_titular"})

    def test_exclusao_com_permanencia_do_dependente_vai_ao_gestor(self):
        self.assertEqual(self.filho._gz_bloqueio_exclusao(), "")
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (self.filho.id,))
        self.filho.invalidate_recordset()
        self.assertTrue(self.filho.gz_permanencia_ate, "cenário: o plano tem permanência")
        self.assertTrue(self.filho._gz_bloqueio_exclusao())
        previa = self.titular._gz_previa_alteracao({"excluir": {self.filho.id: "outro"}})
        # Q60 (correção 1 da obra 0512): o texto único da saída barrada
        self.assertEqual(previa["erro"], self.filho._gz_recusa_saida())
        self.assertIn("não sai agora", previa["erro"])
        self.assertIn("Procure o gestor da unidade", previa["erro"])

    def test_dependente_de_outra_familia_e_recusado(self):
        outra = self._titular("Nina Outra Familia", uc="40404")
        dela = self._dep(outra, "Zeca Dela")
        previa = self.titular._gz_previa_alteracao({"excluir": {dela.id: "outro"}})
        self.assertIn("um dependente saiu ou não é desta família", previa["erro"])

    def test_previa_do_cancelamento_sozinho(self):
        previa = self.titular._gz_previa_alteracao({"cancelar": {"motivo": "x"},
                                                    "incluir": [{"nome": "Oto"}]})
        self.assertIn("sozinho", previa["erro"])

    def test_previa_do_cancelamento_nos_7_dias_e_fora(self):
        """PRD-N4 do 20, com a conta do S2 do 19 (`gz_previa_cancelamento`)."""
        previa = self.titular._gz_previa_alteracao({"cancelar": {"motivo": "Desisti"}})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["multa"], 0.0)
        self.assertIn("Sem multa: dentro dos 7 dias da desistência.", previa["frases"])
        self.assertIn("Os dependentes saem junto: Duda.", previa["frases"])
        self.assertEqual([a["tipo"] for a in previa["atos"]], ["cancelamento"])
        antigo = self._titular("Pedro Fora O3A", uc="60606", meses=3)
        previa = antigo._gz_previa_alteracao({"cancelar": {"motivo": "Mudou"}})
        self.assertEqual(previa["multa"], 100.0)
        self.assertEqual(previa["custo"]["multa"], 100.0)
        self.assertIn("Multa por saída antecipada: R$ 100,00.", previa["frases"])
        self.assertFalse(antigo._gz_previa_alteracao({"cancelar": {"motivo": " "}})["plano"])

    def test_falecido_recusa_inclusao_exclusao_segue(self):
        """R4-01 do 20 (o 19 já tinha no balcão, `test_o1e_falecimento`): repetido no núcleo."""
        titular = self.titular.paciente_id
        titular._gz_registrar_falecimento(self.unidade._gz_hoje() - timedelta(days=2),
                                          self.gestor, self.unidade)
        previa = self.titular._gz_previa_alteracao({"incluir": [{"nome": "Ivo Pos Obito"}]})
        self.assertIn("Transferir titularidade", previa["erro"])
        self.assertFalse(previa["plano"])
        previa = self.titular._gz_previa_alteracao({"excluir": {self.filho.id: "outro"}})
        self.assertFalse(previa["erro"], previa["erro"])

    # ── a UC ──────────────────────────────────────────────────────────
    def test_troca_de_uc_familia_inteira_sem_multa_nem_readesao(self):
        inicio = self.titular.data_inicio_contrato
        previa = self.titular._gz_previa_alteracao({"uc": "0808.080"})
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["plano"]["aditivo"]["uc"], {"de": "70707", "para": "0808.080"})
        self.assertEqual(previa["plano"]["aditivo"]["rotulos"], ["UC"])
        self.assertEqual([a["tipo"] for a in previa["atos"]], ["troca_uc"])
        # o plano vai ao termo aditivo; assinado, o efeito é o de sempre (gz_aplicar_aditivo)
        eventos = self.Evento.search_count([("titular_id", "=", self.titular.paciente_id.id)])
        self.titular.with_user(self.recepcao).gz_aplicar_aditivo(previa["plano"]["aditivo"],
                                                                 evidencia="ADT/O3A")
        (self.titular | self.filho).invalidate_recordset()
        self.assertEqual(self.titular.gz_uc_chave, "808080")
        self.assertEqual(self.filho.numero_identificacao, "0808.080")
        self.assertEqual(self.titular.data_inicio_contrato, inicio)
        novos = self.Evento.search([("titular_id", "=", self.titular.paciente_id.id)],
                                   order="id")[eventos:]
        self.assertEqual(novos.mapped("tipo"), ["aditivo"], "sem multa, saída ou readesão")
        self.assertIn("UC 70707 → 0808.080", novos.motivo)

    def test_troca_para_uc_de_outra_familia_e_recusada(self):
        self._titular("Nei Dono O3A", uc="90909")
        previa = self.titular._gz_previa_alteracao({"uc": "90909"})
        self.assertIn("Esta UC já tem um titular ativo", previa["erro"])

    # ── a aplicação ───────────────────────────────────────────────────
    def test_aplicar_confere_a_versao_e_nao_grava_no_t1(self):
        # O3T3A: com o D2 desligado (T1-T2) nada é gravado na hora; ligado, `test_o3t3a_d2`
        desligado = patch.object(alteracao_regra, "D2_LIGADO", False)
        desligado.start()
        self.addCleanup(desligado.stop)
        mudancas = {"titular": {"street": "Rua Nova, 9"}}
        previa = self.titular._gz_previa_alteracao(mudancas)
        resultado = self.titular.with_user(self.recepcao)._gz_aplicar_alteracao(
            mudancas, versao=previa["versao"])
        self.assertEqual(resultado["plano"], previa["plano"])
        self.assertEqual(self.titular.paciente_id.street, "Rua Velha, 1",
                         "T1: o plano vai ao termo; nada é gravado na hora")
        self.filho.paciente_id.name = "Duda Mudou"
        with self.assertRaises(UserError) as recusa:
            self.titular.with_user(self.recepcao)._gz_aplicar_alteracao(
                mudancas, versao=previa["versao"])
        self.assertEqual(str(recusa.exception.args[0]), TEXTO_MUDOU_CONTRATO)
        with self.assertRaisesRegex(UserError, "Nada mudou"):
            self.titular.with_user(self.recepcao)._gz_aplicar_alteracao({})

    def test_aplicar_exige_o_papel(self):
        with self.assertRaises(AccessError):
            self.titular.with_user(self.sem_papel)._gz_aplicar_alteracao(
                {"titular": {"street": "Rua X, 1"}})

    def test_travar_linhas_no_nucleo(self):
        familia = self.titular | self.filho
        self.titular._gz_travar_linhas(familia)       # na mesma transação: não espera
        self.titular._gz_travar_linhas(self.Vinculo.browse())
        self.assertTrue(self.titular.ativo)

    # ── gz_previa_entrada: as chaves a mais, sem mudar as antigas ────
    def test_previa_entrada_chaves_novas(self):
        previa = self.titular.gz_previa_entrada(saem=0, entram=1)
        self.assertEqual((previa["erro"], previa["trocas"]), ("", 0))
        self.assertEqual((previa["ficariam"], previa["trocas_usadas"], previa["trocas_max"],
                          previa["dependentes_max"]), (2, 0, 1, 3))
        cheio = self.titular.gz_previa_entrada(saem=0, entram=3)
        self.assertIn("até 3", cheio["erro"])
        self.assertEqual((cheio["trocas"], cheio["ficariam"]), (0, 4))
        nada = self.titular.gz_previa_entrada()
        self.assertEqual((nada["erro"], nada["trocas"], nada["ficariam"]), ("", 0, 1))
