# -*- coding: utf-8 -*-
"""FE1 (19/10/2026, entrega 1910a): quem assina pela empresa é a EMPRESA DO CONTRATO.

Pedido do dono: "'Quem assina' pela empresa não pode ser 1 só pelas 5 empresas — é individual de
cada empresa, até porque temos 2 fora do grupo matriz e filial. [...] O canal de proteção de dados
pode usar o telefone de cada unidade, do cadastro da empresa."

- Contratada (tipos que exigem a assinatura da empresa) e pacote `representante` do texto: o
  representante DA EMPRESA DO CONTRATO; sem ele, a própria empresa.
- `empresa.encarregado_contato`: o telefone do cadastro da empresa do contrato (sem telefone, o
  e-mail; sem os dois, o documento não é gerado e a mensagem diz o que preencher).
- O termo (só o titular assina) sai selado com o certificado da empresa do contrato.
- Migração do representante global; tela de Contratos e lista das empresas só do administrador.

Rodar: --test-tags gz_up_fe1
"""
import base64
import importlib.util
import os

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import (
    CasoCincoEmpresas, gz_pdf_teste, gz_pyhanko_no_servidor)

CPF = "529.982.247-25"


def _migracao():
    caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations",
                           "19.0.1.8.0", "post-migrate.py")
    spec = importlib.util.spec_from_file_location("gz_contratos_mig_19_0_1_8_0", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_contratos", "gz_up_fe1")
class TestQuemAssina(CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ana = cls.env["res.partner"].create(
            {"name": "Ana Representante FOR", "email": "ana.for@example.com"})
        cls.bruno = cls.env["res.partner"].create(
            {"name": "Bruno Representante ICA", "email": "bruno.ica@example.com"})
        # Na linha de base (entrega-1710d) os campos não existem: os testes falham um a um, na
        # asserção, em vez de a classe inteira cair no setUpClass.
        if "gz_contratos_representante_id" in cls.env["res.company"]._fields:
            cls.empresas["FOR"].write({
                "gz_contratos_representante_id": cls.ana.id,
                "gz_contratos_representante_cargo": "Sócia-administradora"})
            cls.empresas["ICA"].write({"gz_contratos_representante_id": cls.bruno.id,
                                       "gz_contratos_representante_cargo": "Diretor"})
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Contrato E1", "codigo": "CE1", "ordem": "sequencial"})
        cls.versao = cls._versao(cls.tipo, "<p>{{ contratante.nome }} e {{ empresa.razao_social }}, "
                                           "por {{ representante.nome }} "
                                           "({{ representante.cargo }}). Encarregado: "
                                           "{{ empresa.encarregado_contato }}.</p>")
        cls.termo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo E1", "codigo": "TE1", "empresa_assina": False})
        cls._versao(cls.termo, "<p>Termo de {{ contratante.nome }} com "
                               "{{ empresa.razao_social }}.</p>")

    @classmethod
    def _versao(cls, tipo, corpo):
        modelo = cls.env["gz.contrato.modelo"].create({"name": tipo.name, "tipo_id": tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": corpo})
        versao.action_publicar()
        tipo.modelo_id = modelo
        return versao

    def _contrato(self, empresa, tipo=None):
        return self.env["gz.contrato"].create({
            "tipo_id": (tipo or self.tipo).id, "company_id": empresa.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Maria E1",
                                  "documento": CPF, "email": "maria.e1@example.com"})]})

    @staticmethod
    def _contratada(contrato):
        return contrato.parte_ids.filtered(lambda p: p.papel == "contratada")

    # ── decisão 4: quem assina é a empresa do contrato ───────────────
    def test_contratada_e_quem_assina_pela_empresa_do_contrato(self):
        esperado = {"FOR": self.ana, "ICA": self.bruno}
        for sigla, empresa in self.empresas.items():
            contrato = self._contrato(empresa)
            contratada = self._contratada(contrato)
            self.assertEqual(len(contratada), 1, sigla)
            self.assertEqual(contratada.partner_id, esperado.get(sigla, empresa.partner_id),
                             "%s: o representante DELA (ou ela mesma)" % sigla)
            self.assertEqual(contratada.sequence, 30, "a empresa assina por último")
            contrato.action_gerar_documento()
            texto = str(contrato.corpo_renderizado)
            if sigla == "FOR":
                self.assertIn("por Ana Representante FOR (Sócia-administradora)", texto)
            elif sigla == "ICA":
                self.assertIn("por Bruno Representante ICA (Diretor)", texto)
            else:
                self.assertIn("por E1 %s ()" % sigla, texto, "sem representante: a empresa")
            self.assertNotIn("Ana Representante FOR", texto if sigla != "FOR" else "")

    def test_termo_so_o_titular_assina_e_sai_selado_pela_empresa_do_contrato(self):
        for sigla in ("MFU", "GPR"):
            contrato = self._contrato(self.empresas[sigla], tipo=self.termo)
            self.assertFalse(self._contratada(contrato), "termo: só o titular assina")
            contrato.action_gerar_documento()
            # Em teste o Odoo devolve o HTML do relatório no lugar do PDF (sem
            # `force_report_rendering`): o PDF que o wkhtmltopdf geraria entra no lugar.
            contrato.with_context(gz_contrato_interno=True).pdf = base64.b64encode(
                gz_pdf_teste("Termo E1 de %s" % self.empresas[sigla].name))
            contrato.action_criar_pedido_assinatura()
            pedido = contrato.request_id
            self.assertEqual(pedido.company_id, self.empresas[sigla])
            pedido.action_enviar()
            for signatario in pedido.signatario_ids:
                signatario._gz_registrar_assinatura(aceite=signatario.nome)
            self.assertEqual(contrato.estado, "assinado")
            if not gz_pyhanko_no_servidor():
                continue
            self.assertTrue(pedido.selado, sigla)
            titulares = [t for _c, t, _ok in self._assinaturas_no_pdf(pedido)]
            self.assertEqual(titulares, [self.titulares[sigla]],
                             "%s: selado com o certificado da empresa do contrato" % sigla)

    def test_trocar_a_empresa_troca_quem_assina(self):
        contrato = self._contrato(self.empresas["FOR"])
        self.assertEqual(self._contratada(contrato).partner_id, self.ana)
        contrato.action_gerar_documento()
        contrato.company_id = self.empresas["MFU"]
        self.assertEqual(self._contratada(contrato).partner_id, self.empresas["MFU"].partner_id)
        self.assertEqual(contrato.estado, "rascunho", "o documento precisa ser gerado de novo")

    # ── decisão 5: canal do encarregado = telefone do cadastro ───────
    def test_encarregado_e_o_telefone_da_empresa_do_contrato(self):
        for sigla in ("FOR", "MFU"):
            empresa = self.empresas[sigla]
            contrato = self._contrato(empresa)
            contrato.action_gerar_documento()
            self.assertIn("Encarregado: +55 (48) %s." % empresa.phone.split(") ")[1],
                          str(contrato.corpo_renderizado), sigla)
        imb = self.empresas["IMB"]
        imb.phone = False
        contrato = self._contrato(imb)
        contrato.action_gerar_documento()
        self.assertIn("Encarregado: imb.e1@example.com.", str(contrato.corpo_renderizado),
                      "sem telefone: o e-mail da empresa")
        gpr = self.empresas["GPR"]
        gpr.write({"phone": False, "email": False})
        contrato = self._contrato(gpr)
        with self.assertRaisesRegex(UserError, "A empresa E1 GPR não tem telefone nem e-mail no "
                                               "cadastro \\(é o canal do encarregado de dados "
                                               "citado no contrato\\). Preencha em Empresas."):
            contrato.action_gerar_documento()
        self.assertEqual(self.empresas["FOR"].gz_contratos_encarregado_canal,
                         "+55 (48) %s" % self.empresas["FOR"].phone.split(") ")[1])

    # ── migração 19.0.1.8.0 ──────────────────────────────────────────
    def _parametros(self, representante, cargo="CEO Convsul"):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_contratos.representante_id", representante.id)
        icp.set_param("gz_contratos.representante_cargo", cargo)
        icp.set_param("gz_contratos.encarregado_contato", "48 99191-0628")

    def _com_contratada(self, empresa, parceiro, estado="rascunho"):
        contrato = self._contrato(empresa)
        self._contratada(contrato).with_context(gz_contrato_interno=True).write(
            {"partner_id": parceiro.id, "nome": parceiro.name, "documento": False})
        if estado != "rascunho":
            contrato.with_context(gz_contrato_interno=True).estado = estado
        return contrato

    def test_migracao_representante_era_o_contato_de_uma_empresa(self):
        dona = self.empresas["FOR"]
        dona.write({"gz_contratos_representante_id": False,
                    "gz_contratos_representante_cargo": False})
        self._parametros(dona.partner_id)
        de_mfu = self._com_contratada(self.empresas["MFU"], dona.partner_id)
        de_mfu_gerado = self._com_contratada(self.empresas["IMB"], dona.partner_id)
        de_mfu_gerado.action_gerar_documento()
        da_for = self._com_contratada(dona, dona.partner_id)
        enviado = self._com_contratada(self.empresas["MFU"], dona.partner_id,
                                       estado="em_assinatura")
        _migracao().migrate(self.env.cr, "19.0.1.7.0")
        self.env.invalidate_all()
        self.assertFalse(dona.gz_contratos_representante_id, "nada a copiar")
        self.assertEqual(dona.gz_contratos_representante_cargo, "CEO Convsul",
                         "só o cargo vai para a empresa")
        self.assertFalse(self.empresas["MFU"].gz_contratos_representante_id)
        self.assertEqual(self._contratada(de_mfu).partner_id, self.empresas["MFU"].partner_id)
        self.assertEqual(self._contratada(de_mfu_gerado).partner_id,
                         self.empresas["IMB"].partner_id)
        self.assertEqual(de_mfu_gerado.estado, "rascunho", "o PDF muda: volta a rascunho")
        self.assertEqual(self._contratada(da_for).partner_id, dona.partner_id)
        self.assertEqual(self._contratada(enviado).partner_id, dona.partner_id,
                         "enviado não muda")
        icp = self.env["ir.config_parameter"].sudo()
        for chave in ("representante_id", "representante_cargo", "encarregado_contato"):
            self.assertFalse(icp.get_param("gz_contratos.%s" % chave), chave)

    def test_migracao_representante_era_uma_pessoa(self):
        pessoa = self.env["res.partner"].create({"name": "Carla Sócia", "email": "c@example.com"})
        self._parametros(pessoa, cargo="Sócia")
        _migracao().migrate(self.env.cr, "19.0.1.7.0")
        self.env.invalidate_all()
        for sigla, empresa in self.empresas.items():
            esperado = {"FOR": self.ana, "ICA": self.bruno}.get(sigla, pessoa)
            self.assertEqual(empresa.gz_contratos_representante_id, esperado,
                             "%s: copia só para quem não tinha" % sigla)
        self.assertEqual(self.empresas["MFU"].gz_contratos_representante_cargo, "Sócia")
        self.assertEqual(self.empresas["FOR"].gz_contratos_representante_cargo,
                         "Sócia-administradora")
        self.assertFalse(self.env["ir.config_parameter"].sudo().get_param(
            "gz_contratos.representante_id"))

    # ── decisão 6: tela de Contratos e lista das empresas ────────────
    def test_tela_avisa_quem_esta_sem_certificado(self):
        (self.empresas["MFU"] | self.empresas["IMB"]).sudo().write(
            {"gz_cert_estado": "nenhum", "gz_cert_arquivo": False})
        texto = self.env["res.config.settings"].create({}).gz_contratos_sem_certificado
        self.assertIn("Sem certificado:", texto)
        self.assertIn("E1 MFU", texto)
        self.assertIn("E1 IMB", texto)
        self.assertNotIn("E1 FOR", texto)
        self.assertTrue(texto.endswith("— os documentos delas saem sem selo."))
        icp = self.env["ir.config_parameter"].sudo()
        self.assertFalse(icp.get_param("gz_contratos.representante_id"))
        campos = self.env["res.config.settings"]._fields
        for antigo in ("gz_contratos_representante_id", "gz_contratos_representante_cargo",
                       "gz_contratos_encarregado_contato"):
            self.assertNotIn(antigo, campos, "o global saiu: %s" % antigo)

    def test_lista_das_empresas_so_o_administrador_edita(self):
        acao = self.env.ref("gz_contratos.action_gz_contratos_empresas")
        self.assertEqual(acao.res_model, "res.company")
        self.assertEqual(acao.group_ids, self.env.ref("base.group_system"))
        for nome in ("gz_contratos_representante_id", "gz_contratos_representante_cargo"):
            self.assertEqual(self.env["res.company"]._fields[nome].groups, "base.group_system")
        mfu = self.empresas["MFU"]
        acesso = {"company_id": mfu.id, "company_ids": [(6, 0, mfu.ids)]}
        gestor = new_test_user(self.env, login="fe1_gestor_empresas",
                               groups="base.group_user,base.group_erp_manager", **acesso)
        empresa = mfu.with_user(gestor)
        empresa.write({"sequence": 7})                  # guarda: ele edita a empresa
        with self.assertRaises(AccessError):
            empresa.write({"gz_contratos_representante_id": self.ana.id})
        admin = new_test_user(self.env, login="fe1_admin_empresas",
                              groups="base.group_user,base.group_system", **acesso)
        self.empresas["MFU"].with_user(admin).write(
            {"gz_contratos_representante_id": self.ana.id,
             "gz_contratos_representante_cargo": "Procuradora"})
        self.assertEqual(self.empresas["MFU"].gz_contratos_representante_id, self.ana)
        # A lista abre para o administrador, com o certificado só leitura.
        vista = self.env["res.company"].with_user(admin).get_views(
            [(self.env.ref("gz_contratos.view_company_list_gz_contratos_quem_assina").id,
              "list")])["views"]["list"]["arch"]
        self.assertIn('name="gz_contratos_representante_id"', vista)
        self.assertIn('name="gz_cert_estado"', vista)
        # Recepção (sem grupo do administrador) gera o contrato e lê quem assina em `sudo`.
        dona = self.empresas["FOR"]
        recepcao = new_test_user(self.env, login="fe1_recepcao",
                                 groups="base.group_user,gz_contratos.group_gz_contrato_user",
                                 company_id=dona.id, company_ids=[(6, 0, dona.ids)])
        contrato = self._contrato(self.empresas["FOR"]).with_user(recepcao)
        contrato.action_gerar_documento()
        self.assertIn("Ana Representante FOR", str(contrato.corpo_renderizado))
        self.assertTrue(base64.b64decode(contrato.sudo().pdf))
