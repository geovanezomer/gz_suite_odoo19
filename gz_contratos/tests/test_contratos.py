# -*- coding: utf-8 -*-
"""gz_contratos — Fase 1. Rodar: --test-tags gz_contratos
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

CPF = "529.982.247-25"


@tagged("post_install", "-at_install", "gz_contratos")
class TestContratos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        cls.rep = cls.env["res.partner"].create(
            {"name": "Representante Convsul", "email": "rep@convsul.test"})
        # 19/10/2026 (FE1): quem assina é o representante DA EMPRESA DO CONTRATO (antes, o
        # parâmetro global `gz_contratos.representante_id`).
        cls.env.company.write({"gz_contratos_representante_id": cls.rep.id,
                               "gz_contratos_representante_cargo": "Sócio"})
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Adesão teste", "codigo": "TST", "ordem": "sequencial"})
        cls.modelo = cls.env["gz.contrato.modelo"].create(
            {"name": "Contrato teste", "tipo_id": cls.tipo.id})
        cls.versao = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": cls.modelo.id,
            "corpo": "<p>Contratante {{ contratante.nome }}, CPF "
                     "{{ contratante.cpf }}, e {{ empresa.razao_social }}, "
                     "por {{ representante.nome }} ({{ representante.cargo }})"
                     ".</p>",
            "anexo_ids": [(0, 0, {"titulo": "Anexo I — Partes",
                                  "gerador": "partes"})]})
        cls.versao.action_publicar()
        cls.tipo.modelo_id = cls.modelo

    def _contrato(self, nome="Maria Teste", **extra):
        vals = {"tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
            "papel": "contratante", "nome": nome, "documento": CPF,
            "email": "maria@t.com"})]}
        vals.update(extra)
        return self.env["gz.contrato"].create(vals)

    def test_numeracao_e_representante(self):
        contrato = self._contrato()
        self.assertTrue(contrato.name.startswith("TST/"))
        self.assertEqual(contrato.versao_id, self.versao)
        contratada = contrato.parte_ids.filtered(
            lambda p: p.papel == "contratada")
        self.assertEqual(contratada.partner_id, self.rep)
        self.assertEqual(contratada.sequence, 30, "Empresa assina por último")

    def test_gera_com_dados_e_escape(self):
        contrato = self._contrato(nome="Ana <b>Negrito</b>")
        contrato.action_gerar_documento()
        self.assertEqual(contrato.estado, "gerado")
        texto = str(contrato.corpo_renderizado)
        self.assertIn("529.982.247-25", texto)
        self.assertIn("Sócio", texto)
        self.assertNotIn("<b>Negrito</b>", texto, "HTML do nome entra escapado")
        self.assertIn("ANEXO I", str(contrato.anexos_renderizados).upper())

    def test_campo_ausente_bloqueia(self):
        versao = self.env["gz.contrato.modelo.versao"].create({
            "modelo_id": self.modelo.id, "numero": 9,
            "corpo": "<p>{{ contratante.nome }} {{ contratante.inexistente }}</p>"})
        versao.action_publicar()
        contrato = self._contrato(versao_id=versao.id)
        with self.assertRaisesRegex(UserError, "contratante.inexistente"):
            contrato.action_gerar_documento()

    def test_grupo_inexistente_vira_mensagem_clara(self):
        versao = self.env["gz.contrato.modelo.versao"].create({
            "modelo_id": self.modelo.id, "numero": 11,
            "corpo": "<p>{{ contratante.nome }} {{ grupo_que_nao_existe.nome }}</p>"})
        versao.action_publicar()
        contrato = self._contrato(versao_id=versao.id)
        with self.assertRaisesRegex(UserError, "grupo_que_nao_existe.nome"):
            contrato.action_gerar_documento()

    def test_chave_quebrada_vira_mensagem_legivel(self):
        versao = self.env["gz.contrato.modelo.versao"].create({
            "modelo_id": self.modelo.id, "numero": 12,
            "corpo": "<p>{{ contratante.nome + }}</p>"})
        versao.action_publicar()
        contrato = self._contrato(versao_id=versao.id)
        with self.assertRaisesRegex(UserError, "Confira as chaves"):
            contrato.action_gerar_documento()

    def test_testemunhas_exigidas(self):
        self.tipo.write({"exigir_testemunhas": True, "qtd_testemunhas": 2})
        contrato = self._contrato()
        with self.assertRaisesRegex(UserError, "testemunha"):
            contrato.action_gerar_documento()

    def test_pedido_em_sequencia_e_trava(self):
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        pedido = contrato.request_id
        self.assertEqual(contrato.estado, "em_assinatura")
        self.assertEqual(pedido.ordem_assinatura, "sequencial")
        self.assertEqual(pedido.signatario_ids.sorted("sequence").mapped(
            "nome"), ["Maria Teste", "Representante Convsul"])
        with self.assertRaisesRegex(UserError, "não muda"):
            contrato.parte_ids[0].nome = "Outra"

    def test_conclusao_marca_assinado(self):
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        pedido = contrato.request_id
        pedido.action_enviar()
        for s in pedido.signatario_ids.sorted("sequence"):
            s._gz_registrar_assinatura(aceite=s.nome)
        self.assertEqual(contrato.estado, "assinado")
        self.assertEqual(contrato.efeito_estado, "nao_aplica")

    def test_efeito_que_falha_fica_pendente(self):
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        # Efeito cujo módulo não está instalado: deve falhar SEM desfazer
        # a assinatura.
        self.env.cr.execute("UPDATE gz_contrato_tipo SET efeito = 'inexistente' "
                            "WHERE id = %s", (self.tipo.id,))
        self.tipo.invalidate_recordset()
        contrato.invalidate_recordset()
        pedido = contrato.request_id
        pedido.action_enviar()
        for s in pedido.signatario_ids.sorted("sequence"):
            s._gz_registrar_assinatura(aceite=s.nome)
        self.assertEqual(contrato.estado, "assinado")
        self.assertEqual(contrato.efeito_estado, "falhou")
        self.assertTrue(contrato.activity_ids)

    def test_estado_nao_se_forja(self):
        usuario = self.env["res.users"].create({
            "name": "Recepção contratos", "login": "recepcao_contratos_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_contratos.group_gz_contrato_user").id])]})
        contrato = self._contrato()
        with self.assertRaisesRegex(UserError, "nunca à mão"):
            contrato.with_user(usuario).write({"estado": "assinado"})

    def test_pedido_cancelado_devolve_o_contrato(self):
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        contrato.request_id.action_cancelar()
        self.assertEqual(contrato.estado, "gerado")
        self.assertFalse(contrato.request_id)

    def test_cancelar_contrato_cancela_o_pedido(self):
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        pedido = contrato.request_id
        contrato.action_cancelar()
        self.assertEqual(contrato.estado, "cancelado")
        self.assertEqual(pedido.state, "cancelado")

    def test_pdf_do_pedido_nao_se_troca(self):
        usuario = self.env["res.users"].create({
            "name": "Gerente assinatura", "login": "gerente_sign_contr_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_sign.group_gz_sign_manager").id])]})
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        with self.assertRaisesRegex(UserError, "vem do registro de origem"):
            contrato.request_id.with_user(usuario).write(
                {"documento": b"b3V0cm8="})

    def test_pedido_vencido_avisa_o_contrato(self):
        from datetime import timedelta
        from odoo import fields
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        pedido = contrato.request_id
        pedido.action_enviar()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(pedido.state, "vencido")
        self.assertTrue(contrato.activity_ids.filtered(
            lambda a: a.summary == "Assinatura vencida"))

    def test_pessoa_envia_pedido_criado_pelo_contrato(self):
        """26/09/2026: a trava de origem barrava o código de integridade
        que o próprio envio grava — pedido de contrato não saía à mão."""
        usuario = self.env["res.users"].create({
            "name": "Gerente envia", "login": "gerente_envia_contr_t",
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_sign.group_gz_sign_manager").id])]})
        contrato = self._contrato()
        contrato.action_criar_pedido_assinatura()
        pedido = contrato.request_id.with_user(usuario)
        pedido.action_enviar()
        self.assertEqual(pedido.state, "enviado")
        self.assertTrue(pedido.documento_hash)

    def test_versao_de_outro_tipo_e_recusada(self):
        """26/09/2026: termo de adesão gerado com o texto de inclusão."""
        outro = self.env["gz.contrato.tipo"].create(
            {"name": "Outro tipo", "codigo": "OUT"})
        modelo = self.env["gz.contrato.modelo"].create(
            {"name": "Texto de outro tipo", "tipo_id": outro.id})
        versao = self.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Outro</p>"})
        versao.action_publicar()
        contrato = self._contrato(versao_id=versao.id)
        with self.assertRaisesRegex(UserError, "é de outro tipo"):
            contrato.action_gerar_documento()

    def test_trocar_o_tipo_traz_a_versao_do_tipo(self):
        from odoo.tests import Form
        with Form(self.env["gz.contrato"]) as form:
            form.tipo_id = self.tipo
            self.assertEqual(form.versao_id, self.versao)

    def test_pdf_usa_o_molde_sem_o_layout_da_empresa(self):
        """26/09/2026: o layout da empresa (logo e endereço) invadia o
        conteúdo. O contrato usa o molde: faixa com empresa e CNPJ,
        rodapé com os dados e o número em todas as páginas."""
        self.env.company.vat = "29979661000192"
        contrato = self._contrato()
        contrato.action_gerar_documento()
        html, _tipo = self.env["ir.actions.report"]._render_qweb_html(
            "gz_contratos.report_contrato_document", contrato.ids)
        html = html.decode() if isinstance(html, bytes) else html
        self.assertIn("gz-faixa", html)
        self.assertIn("29.979.661/0001-92", html)
        self.assertIn(contrato.name, html)
        self.assertIn('class="footer"', html)
        self.assertNotIn("o_company_%s_layout" % self.env.company.id, html,
                         "Não pode usar o layout de documento da empresa")

    def test_versao_publicada_imutavel(self):
        with self.assertRaisesRegex(UserError, "não muda"):
            self.versao.corpo = "<p>outro</p>"
