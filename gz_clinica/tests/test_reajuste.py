# -*- coding: utf-8 -*-
"""Reajuste em lote e documentos públicos. Rodar: --test-tags gz_reajuste"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.tests import HttpCase, tagged

from .comum import GzClinicaTestCase, marca_do_servidor


def _hoje():
    return fields.Date.today()


@tagged("post_install", "-at_install", "gz_reajuste")
class TestReajuste(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "gz_clinica.reajuste_aviso_dias", "30")
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (reajuste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0, "email": "financeiro@coop.test"})
        cls.plano_v1 = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano v1", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 100.0,
            "trocas_max": 10, "trocas_periodo_meses": 12})
        cls.plano_v2 = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano v2", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2099-01-01", "trocas_max": 5,
            "trocas_periodo_meses": 12})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular Reajuste",
                                         email="t@reajuste.test")
        self.v_tit = self.Vinculo.with_context(
            gz_termos_desligados=marca_do_servidor()).create({
                "paciente_id": self.titular.id,
                "convenio_id": self.convenio.id,
                "numero_identificacao": "UC-REAJ"})

    def _reajuste(self, **extra):
        vals = {"convenio_id": self.convenio.id, "titular_novo": 39.9,
                "dependente_novo": 19.9,
                "vigencia": _hoje() + timedelta(days=31)}
        vals.update(extra)
        return self.env["gz.clinica.reajuste"].create(vals)

    def test_configuracao_mostra_o_texto_padrao_e_aceita_o_proprio(self):
        """A tela abre com o texto padrão preenchido (26/09/2026): ajustar
        um exemplo é mais fácil que escrever do zero."""
        from ..models.reajuste import MENSAGEM_PADRAO
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_clinica.reajuste_mensagem", False)
        tela = self.env["res.config.settings"].create({})
        self.assertEqual(tela.gz_reajuste_mensagem, MENSAGEM_PADRAO)
        self.assertIn("{titular_novo}", tela.gz_reajuste_mensagem)
        tela.gz_reajuste_mensagem = "Olá, {nome}: nova mensalidade {titular_novo}."
        tela.execute()
        self.assertEqual(self._reajuste().mensagem,
                         "Olá, {nome}: nova mensalidade {titular_novo}.")

    def test_exige_aviso_minimo(self):
        with self.assertRaisesRegex(UserError, "aviso mínimo"):
            self._reajuste(vigencia=_hoje() + timedelta(days=5)
                           ).action_programar()

    def test_nao_programa_duas_vezes(self):
        r = self._reajuste()
        r.action_programar()
        with self.assertRaisesRegex(UserError, "já foi programado"):
            r.action_programar()

    def test_levar_para_nova_versao_exige_a_versao(self):
        with self.assertRaisesRegex(UserError, "versão das regras"):
            self._reajuste(levar_para_plano=True).action_programar()

    def test_um_reajuste_programado_por_convenio(self):
        self._reajuste().action_programar()
        with self.assertRaisesRegex(UserError, "Já há um reajuste programado"):
            self._reajuste(vigencia=_hoje() + timedelta(days=60)
                           ).action_programar()

    def test_so_se_cancela_reajuste_programado(self):
        with self.assertRaisesRegex(UserError, "Só se cancela"):
            self._reajuste().action_cancelar()

    def test_avisa_titulares_e_cooperativa(self):
        reajuste = self._reajuste(avisar_cooperativa=True)
        reajuste.action_programar()
        linhas = reajuste.comunicado_id.destinatario_ids
        self.assertIn(self.titular, linhas.mapped("paciente_id"))
        self.assertEqual(reajuste.titular_antes, 36.0)
        self.assertTrue(self.env["mail.mail"].search([
            ("email_to", "=", "financeiro@coop.test")]))
        self.env["gz.clinica.comunicado"]._cron_gz_comunicados()
        minha = linhas.filtered(lambda l: l.paciente_id == self.titular)
        self.assertEqual(minha.estado, "enviado")
        self.assertIn("e-mail", minha.canais)

    def test_cooperativa_sem_marcar_nao_recebe(self):
        self._reajuste(avisar_cooperativa=False).action_programar()
        self.assertFalse(self.env["mail.mail"].search([
            ("email_to", "=", "financeiro@coop.test")]))

    def test_sem_contato_fica_registrado(self):
        sem = self._gz_paciente("Sem contato")
        self.Vinculo.with_context(gz_termos_desligados=marca_do_servidor()).create({
            "paciente_id": sem.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-SEM"})
        reajuste = self._reajuste()
        reajuste.action_programar()
        self.env["gz.clinica.comunicado"]._cron_gz_comunicados()
        linha = reajuste.comunicado_id.destinatario_ids.filtered(
            lambda l: l.paciente_id == sem)
        self.assertEqual(linha.estado, "sem_contato")

    def test_vigencia_aplica_valores_e_regras_sem_reiniciar(self):
        inicio = self.v_tit.data_adesao
        reajuste = self._reajuste(levar_para_plano=True,
                                  plano_destino_id=self.plano_v2.id)
        reajuste.action_programar()
        reajuste.vigencia = _hoje()
        self.env["gz.clinica.reajuste"]._cron_gz_reajustes()
        self.assertEqual(reajuste.estado, "aplicado")
        self.assertEqual(self.convenio.valor_mensalidade, 39.9)
        self.assertEqual(self.v_tit.plano_id, self.plano_v2)
        self.assertEqual(self.v_tit.data_adesao, inicio,
                         "A permanência não reinicia")
        self.assertTrue(self.env["gz.clinica.vinculo.evento"].search([
            ("vinculo_id", "=", self.v_tit.id), ("tipo", "=", "reajuste")]))

    def test_cancelar_reajuste_nao_muda_nada(self):
        reajuste = self._reajuste()
        reajuste.action_programar()
        reajuste.action_cancelar()
        reajuste.vigencia = _hoje()
        self.env["gz.clinica.reajuste"]._cron_gz_reajustes()
        self.assertEqual(self.convenio.valor_mensalidade, 36.0)

    def test_cancelamento_na_janela_sem_multa(self):
        self.v_tit.gz_registrar_aceite("presencial", "Termo em papel")
        self._reajuste().action_programar()
        wiz = self.env["gz.clinica.contrato.cancelar.wizard"].create({
            "vinculo_id": self.v_tit.id, "motivo": "Não concordo"})
        self.assertTrue(wiz.isentar_multa)
        self.assertEqual(wiz.multa, 0.0)
        wiz.action_confirmar()
        self.assertFalse(self.env["gz.clinica.vinculo.evento"].search([
            ("vinculo_id", "=", self.v_tit.id), ("tipo", "=", "multa")]))

    def test_sem_reajuste_a_multa_volta(self):
        self.v_tit.gz_registrar_aceite("presencial", "Termo em papel")
        wiz = self.env["gz.clinica.contrato.cancelar.wizard"].create({
            "vinculo_id": self.v_tit.id, "motivo": "Mudou de cidade"})
        self.assertFalse(wiz.isentar_multa)

    def test_aviso_sai_com_remetente_e_telefone_da_empresa(self):
        self.env.company.write({"email": "contato@clinica.test",
                                "phone": "(48) 3333-0000"})
        self._reajuste().action_programar()
        self.env["gz.clinica.comunicado"]._cron_gz_comunicados()
        mail = self.env["mail.mail"].search([
            ("email_to", "=", "t@reajuste.test")], limit=1)
        self.assertIn("contato@clinica.test", mail.email_from)
        self.assertIn("(48) 3333-0000", mail.body_html)
        self.assertNotIn("{telefone}", mail.body_html)

    def test_cpf_de_arquivado_oferece_abrir_o_cadastro(self):
        antigo = self._gz_paciente("Ex-associado", vat="529.982.247-25")
        antigo.with_context(gz_arquivar_pelo_vinculo=marca_do_servidor()).active = False
        with self.assertRaises(RedirectWarning) as erro:
            self._gz_paciente("Cadastro novo", vat="52998224725")
        self.assertIn("ARQUIVADO", str(erro.exception.args[0]))
        self.assertEqual(erro.exception.args[1]["res_id"], antigo.id)

    def test_cpf_de_ativo_mantem_a_mensagem(self):
        self._gz_paciente("Ativo", vat="111.444.777-35")
        with self.assertRaisesRegex(ValidationError, "use o cadastro"):
            self._gz_paciente("Outro", vat="11144477735")

    def test_reajuste_que_falha_avisa_em_vez_de_tentar_em_silencio(self):
        from unittest.mock import patch
        reajuste = self._reajuste()
        reajuste.action_programar()
        reajuste.vigencia = _hoje()
        with patch.object(type(reajuste), "_gz_aplicar",
                          side_effect=UserError("regra do plano recusou")):
            self.env["gz.clinica.reajuste"]._cron_gz_reajustes()
        self.assertEqual(reajuste.estado, "programado")
        self.assertTrue(reajuste.message_ids.filtered(
            lambda m: "NÃO foi aplicado" in (m.body or "")))
        self.assertTrue(reajuste.activity_ids)

    def test_aviso_em_massa_nao_e_chamavel_pela_api(self):
        self.assertFalse(hasattr(self.env["gz.clinica.comunicado"],
                                 "gz_criar"))

    def test_recepcao_nao_edita_a_mensalidade(self):
        recepcao = self.env["res.users"].create({
            "name": "Recepção reajuste", "login": "recepcao_reajuste_t",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_recepcao").id])]})
        with self.assertRaisesRegex(UserError, "Programar reajuste"):
            self.convenio.with_user(recepcao).write({"valor_mensalidade": 50})


def _criar_pagina(env, url, tipo):
    view = env["ir.ui.view"].create({
        "name": "Pagina teste %s" % tipo, "type": "qweb",
        "key": "gz_clinica.teste_%s" % tipo,
        "arch": '<t t-name="gz_clinica.teste_%s"><t t-call="website.layout">'
                '<div id="wrap"><p>Texto %s</p></div></t></t>' % (tipo, tipo)})
    pagina = env["website.page"].create({"url": url, "view_id": view.id,
                                         "is_published": True})
    env["ir.config_parameter"].sudo().set_param(
        "gz_clinica.pagina_%s_id" % tipo, pagina.id)
    return pagina


@tagged("post_install", "-at_install", "gz_reajuste")
class TestDocumentosPublicos(GzClinicaTestCase):

    def test_revisao_sobe_versao_e_guarda_copia(self):
        pagina = _criar_pagina(self.env, "/termos-teste", "termos")
        r1 = pagina.gz_publicar_revisao("Primeira versão")
        r2 = pagina.gz_publicar_revisao("Correção de telefone")
        self.assertEqual((r1.versao, r2.versao), (1, 2))
        self.assertIn("Texto termos", r2.conteudo)
        self.assertEqual(len(r2.codigo), 64)
        self.assertEqual(pagina.gz_revisao_vigente(), r2)

    def test_publicar_pelas_configuracoes_salva_a_pagina(self):
        pagina = _criar_pagina(self.env, "/termos-config", "termos")
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_clinica.pagina_termos_id", False)
        config = self.env["res.config.settings"].create(
            {"gz_pagina_termos_id": pagina.id})
        config.action_gz_publicar_termos()
        self.assertEqual(pagina.gz_documento_tipo(), "termos")

    def test_usuario_comum_nao_publica_revisao(self):
        pagina = _criar_pagina(self.env, "/termos-rpc", "termos")
        comum = self.env["res.users"].create({
            "name": "Comum", "login": "comum_documentos_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        with self.assertRaisesRegex(UserError, "configura a clínica"):
            pagina.with_user(comum).gz_publicar_revisao("Tentativa")

    def test_mudanca_relevante_exige_aviso_e_avisa(self):
        pagina = _criar_pagina(self.env, "/termos-teste2", "termos")
        with self.assertRaisesRegex(UserError, "aviso mínimo"):
            pagina.gz_publicar_revisao("x", relevante=True,
                                       vigencia=_hoje() + timedelta(days=2))
        revisao = pagina.gz_publicar_revisao(
            "Novo canal", relevante=True, vigencia=_hoje() + timedelta(days=40))
        self.assertTrue(revisao.comunicado_id)
        self.assertEqual(pagina.gz_revisao_futura(), revisao)


@tagged("post_install", "-at_install", "gz_reajuste")
class TestCabecalhoDaPagina(HttpCase):

    def test_pagina_mostra_versao_e_data(self):
        pagina = _criar_pagina(self.env, "/termos-cabecalho", "termos")
        pagina.gz_publicar_revisao("Primeira versão")
        resposta = self.url_open("/termos-cabecalho")
        self.assertIn("Versão 1", resposta.text)
        self.assertIn("Última revisão em", resposta.text)
        self.assertIn("Versões anteriores", resposta.text)
