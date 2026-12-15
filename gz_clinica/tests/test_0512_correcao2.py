# -*- coding: utf-8 -*-
"""Correção 2 da obra 0512 (reauditoria 0512a, decisões Q63–Q65 do dono), núcleo.

1. RA-2 / Q63 (fase 1 da D2/D3 da obra ARQ): a importação de dado de família é recusada — o `load`
   do vínculo e a importação de Contatos com `convenio_ids/...` —, e a saída de dependente gravada
   SEM a marca do servidor de um caminho de saída fica registrada (`ir.logging`), sem recusar.
   Vermelho no 908dc1d: o `load` desligava o dependente (nas duas portas) e a gravação direta não
   deixava registro nenhum.
2. RA-3: "a saída pode ser desfeita" tem UMA regra (`_gz_desfazer_conferir`), lida pela prévia
   (`_gz_saida_desfazivel`) e pelo "Desfazer a saída" do gestor. Vermelho no 908dc1d: a regra
   única não existia (as condições estavam escritas duas vezes; o `patch` da regra cai).
3. RA-4 / Q64: o "Resolvida" da remessa sobrevive à reimportação da mesma competência (chave
   cooperativa + competência + pessoa) e a tarefa da recepção não volta. Vermelho no 908dc1d: a
   linha nova nascia aberta e a tarefa renascia.
4. RA-5: o interruptor "Resolvida" do gestor (gravação direta) conclui as tarefas da recepção.
   Vermelho no 908dc1d: a tarefa ficava aberta.
5. RA-9 / REV-10: a prévia do falecimento do titular com só dependentes menores fala em cancelar,
   não em transferir. Vermelho no 908dc1d: "precisa de transferir a titularidade".

Rodar: --test-tags gz_0512_corr2
"""
import base64
import io
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import marca_do_servidor
from .test_ff3_marcas_filiacao import _Familia
from .test_fi1_remessa_reabrir_evolucao import _cpf, _digitos

NOME_REGISTRO = "gz_clinica.familia.gravacao_fora"


def _registros(env, vinculo):
    return env["ir.logging"].sudo().search([
        ("name", "=", NOME_REGISTRO), ("message", "ilike", "vínculos %s;" % vinculo.id)])


# ═══════════════════════════════════════════════════════════════════════════════════════════
# 1. RA-2 / Q63 — importação de família recusada; saída por fora registrada
# ═══════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_corr2")
class TestTravaDaFamiliaFase1(_Familia):

    def test_campos_familia_existem(self):
        """Guarda: a lista da trava só tem campos que existem no vínculo (nunca inventar)."""
        from ..models.familia_trava import CAMPOS_FAMILIA
        for campo in CAMPOS_FAMILIA:
            self.assertIn(campo, self.Vinculo._fields, campo)

    def test_load_do_vinculo_com_ativo_e_recusado(self):
        dep = self._dep("Dependente Import Corr2")
        for usuario in (self.recepcao, self.env.ref("base.user_admin")):
            with self.subTest(usuario=usuario.login):
                resultado = self.Vinculo.with_user(usuario).with_context(import_file=True).load(
                    [".id", "ativo"], [[str(dep.id), "False"]])
                self.assertFalse(resultado["ids"])
                self.assertIn("não se importam por planilha", resultado["messages"][0]["message"])
                dep.invalidate_recordset()
                self.assertTrue(dep.ativo, "o dependente não saiu pela planilha")

    def test_importacao_de_contatos_com_convenio_ids_e_recusada(self):
        dep = self._dep("Dependente Contatos Corr2")
        Partner = self.env["res.partner"].with_context(import_file=True)
        resultado = Partner.load([".id", "convenio_ids/.id", "convenio_ids/ativo"],
                                 [[str(dep.paciente_id.id), str(dep.id), "False"]])
        self.assertFalse(resultado["ids"])
        self.assertIn("convenio_ids", resultado["messages"][0]["message"])
        dep.invalidate_recordset()
        self.assertTrue(dep.ativo)
        # o titular de OUTRA família também não muda por planilha
        resultado = Partner.load([".id", "convenio_ids/id"], [[str(self.titular.id), ""]])
        self.assertFalse(resultado["ids"])

    def test_importacao_sem_familia_continua(self):
        """Guarda: o resto do cadastro continua importável (o contato e as observações)."""
        dep = self._dep("Dependente Observacao Corr2")
        resultado = self.Vinculo.load([".id", "observacoes"], [[str(dep.id), "anotação"]])
        self.assertEqual(resultado["ids"], [dep.id], resultado["messages"])
        self.assertEqual(dep.observacoes, "anotação")
        pessoa = self._pessoa("Contato Comum Corr2")
        resultado = self.env["res.partner"].load([".id", "comment"], [[str(pessoa.id), "obs"]])
        self.assertEqual(resultado["ids"], [pessoa.id], resultado["messages"])

    def test_saida_por_fora_fica_registrada_e_ainda_passa(self):
        dep = self._dep("Dependente RPC Corr2")
        self.assertFalse(_registros(self.env, dep))
        dep.with_user(self.recepcao).write({"ativo": False})
        self.assertFalse(dep.ativo, "fase 1: registra, ainda não recusa")
        registro = _registros(self.env, dep)
        self.assertEqual(len(registro), 1)
        self.assertIn("usuário %s" % self.recepcao.login, registro.message)
        self.assertEqual(registro.level, "WARNING")

    def test_marca_forjada_pelo_cliente_nao_vale(self):
        dep = self._dep("Dependente Marca Forjada Corr2")
        dep.with_user(self.recepcao).with_context(
            gz_termos_desligados=True, gz_sem_troca="1").write({"ativo": False})
        self.assertTrue(_registros(self.env, dep), "True/'1' vindos do cliente não são a marca")

    def test_caminhos_do_servidor_nao_registram(self):
        """Guarda: a saída pelo próprio (Q49) e a cascata do cancelamento levam a marca."""
        proprio = self._dep("Dependente Proprio Corr2")
        proprio.with_user(self.recepcao).gz_sair_pelo_proprio("pedido dele")
        self.assertFalse(proprio.ativo)
        self.assertFalse(_registros(self.env, proprio))
        cascata = self._dep("Dependente Cascata Corr2")
        self.v_tit.gz_cancelar_contrato("teste da correção 2")
        cascata.invalidate_recordset()
        self.assertFalse(cascata.ativo)
        self.assertFalse(_registros(self.env, cascata))
        # a gravação de dependente que já estava fora (ou de titular) não é "saída de dependente"
        self.assertFalse(_registros(self.env, self.v_tit))


# ═══════════════════════════════════════════════════════════════════════════════════════════
# 2. RA-3 — uma regra só para "a saída pode ser desfeita"
# ═══════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_corr2")
class TestDesfazerUmaRegra(_Familia):

    def setUp(self):
        super().setUp()
        self.dep = self._dep("Dependente Desfazer Corr2")
        self.dep.sudo().with_context(gz_motivo="engano", gz_termos_desligados=marca_do_servidor()
                                     ).write({"ativo": False})
        self.assertTrue(self.dep._gz_saida_desfazivel(), "cenário: o desfazer é possível")

    def test_a_regra_unica_vale_para_a_previa_e_para_o_gestor(self):
        Vinc = type(self.Vinculo)
        recusa = "Recusa da regra única (correção 2)."
        with patch.object(Vinc, "_gz_desfazer_conferir",
                          lambda s: (s.env["gz.clinica.vinculo.evento"], recusa)):
            self.assertFalse(self.dep._gz_saida_desfazivel(), "a prévia lê a regra única")
            self.assertNotIn("Desfazer a saída",
                             " ".join(self.dep.gz_previa_confirmacao("volta")["linhas"]))
            with self.assertRaises(UserError) as erro:
                self.dep.with_user(self.gestor).gz_desfazer_saida("engano")
            self.assertEqual(erro.exception.args[0], recusa, "o gestor lê a MESMA regra")
        self.assertFalse(self.dep.ativo)

    def test_limite_do_plano_mesma_resposta_nos_dois(self):
        self.assertEqual(self.dep.plano_id, self.plano, "cenário: o plano congelado na adesão")
        self.plano.with_context(gz_plano_sem_versao=marca_do_servidor()).sudo().write(
            {"dependentes_max": 1})
        self._dep("Outro Dependente Corr2")
        saida, recusa = self.dep._gz_desfazer_conferir()
        self.assertFalse(saida)
        self.assertIn("o limite do plano", recusa)
        self.assertFalse(self.dep._gz_saida_desfazivel())
        with self.assertRaises(UserError) as erro:
            self.dep.with_user(self.gestor).gz_desfazer_saida("engano")
        self.assertEqual(erro.exception.args[0], recusa)

    def test_desfazer_continua_funcionando(self):
        self.dep.with_user(self.gestor).gz_desfazer_saida("engano da recepção")
        self.assertTrue(self.dep.ativo)
        self.assertFalse(self.dep._gz_saida_desfazivel())


# ═══════════════════════════════════════════════════════════════════════════════════════════
# 3 e 4. RA-4 / Q64 e RA-5 — o "Resolvida" da remessa
# ═══════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_corr2")
class TestResolvidaDaRemessa(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env["res.company"].create({"name": "Unidade Corr2"})
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa Corr2", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.recep = new_test_user(cls.env, login="corr2_recep", company_id=cls.unidade.id,
                                  company_ids=[(6, 0, cls.unidade.ids)],
                                  groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor.write({"company_ids": [(4, cls.unidade.id)]})
        cls.Linha = cls.env["gz.clinica.convenio.remessa.linha"]

    def setUp(self):
        super().setUp()
        self.uc = "70020001"
        pessoa = self._pessoa("Titular Remessa Corr2", vat=_cpf("444555666"))
        self.v_coop = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.coop.id,
            "numero_identificacao": self.uc, "data_adesao": self.hoje})
        self.competencia = self.hoje.strftime("%Y-%m")
        self.remessa = self.env["gz.clinica.convenio.remessa"].create({
            "cooperativa_id": self.coop.id, "competencia": self.competencia})

    def _planilha(self, situacao="cancelado"):
        import openpyxl
        from ..models.convenio_remessa import COLUNAS
        livro = openpyxl.Workbook()
        aba = livro.active
        aba.title = "Convenio"
        aba.append(COLUNAS)
        valores = {"cpf": _digitos(self.v_coop.paciente_id.vat), "uc": self.uc,
                   "nome": "Nome da cooperativa", "competencia": self.competencia,
                   "situacao": situacao, "dependentes": 0, "valor": 36.0, "data_pagamento": None}
        aba.append([valores[c] for c in COLUNAS])
        saida = io.BytesIO()
        livro.save(saida)
        return base64.b64encode(saida.getvalue())

    def _importar(self):
        self.remessa.write({"arquivo": self._planilha(), "arquivo_nome": "remessa.xlsx"})
        self.remessa.with_user(self.gestor).action_gz_importar()
        linha = self.remessa.linha_ids.filtered(lambda l: l.divergencia == "cancelado_ativo")
        self.assertEqual(len(linha), 1, self.remessa.linha_ids.mapped("divergencia"))
        return linha

    def _tarefas(self):
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.v_coop.paciente_id.id),
            ("summary", "ilike", "cancelado(a) pela cooperativa")])

    def test_q64_resolvida_sobrevive_a_reimportacao(self):
        linha = self._importar()
        self.assertEqual(self._tarefas().user_id, self.recep)
        linha.with_user(self.recep).action_gz_marcar_resolvida()
        self.assertFalse(self._tarefas())
        nova = self._importar()                       # a cooperativa reenvia a mesma competência
        self.assertNotEqual(nova, linha, "a reimportação recria as linhas")
        self.assertTrue(nova.resolvida, "a divergência já tratada continua resolvida")
        self.assertFalse(self._tarefas(), "a tarefa da recepção não volta")
        self.assertTrue(self.v_coop.ativo, "ninguém foi desativado")

    def test_q64_sem_resolver_a_reimportacao_nao_duplica_nem_resolve(self):
        """Guarda: o que não foi tratado continua aberto, com uma tarefa só."""
        self._importar()
        nova = self._importar()
        self.assertFalse(nova.resolvida)
        self.assertEqual(len(self._tarefas()), 1)

    def test_ra5_interruptor_do_gestor_conclui_as_tarefas(self):
        linha = self._importar()
        self.assertTrue(self._tarefas())
        linha.with_user(self.gestor).write({"resolvida": True})       # o boolean_toggle da lista
        self.assertTrue(linha.resolvida)
        self.assertFalse(self._tarefas(), "a mesma gravação do botão: a tarefa é concluída")


# ═══════════════════════════════════════════════════════════════════════════════════════════
# 5. RA-9 / REV-10 — falecimento do titular com só menores: cancelar, não transferir
# ═══════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_corr2")
class TestPreviaFalecimentoSoMenores(_Familia):

    def test_so_menores_fala_em_cancelar(self):
        self.Vinculo.create(self._linha(paciente_id=self._pessoa(
            "Filho Menor Corr2", com_nomes=True,
            data_nascimento=self.hoje - relativedelta(years=8)).id))
        linhas = " ".join(self.titular.gz_previa_falecimento())
        self.assertNotIn("transferir a titularidade", linhas)
        self.assertIn("não tem adulto para assumir", linhas)
        self.assertIn("Cancelar por falecimento", linhas)

    def test_com_adulto_continua_transferir(self):
        """Guarda: com um dependente adulto, a transferência continua oferecida."""
        self._dep("Filha Adulta Corr2")
        linhas = " ".join(self.titular.gz_previa_falecimento())
        self.assertIn("precisa transferir a titularidade a um adulto", linhas)
