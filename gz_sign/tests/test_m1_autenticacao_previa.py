# -*- coding: utf-8 -*-
"""FM1 (21/10/2026, pacote 2110a): assinatura com a AUTENTICAÇÃO PRÉVIA.

Decisão m (pedido do dono): "o celular confirmado no início vale para a assinatura dentro da
mesma sessão (30 minutos)", "desde que não percamos o valor jurídico da assinatura". A API do
servidor `gz.sign.request._gz_assinar_por_autenticacao_previa(signatario, evidencia)` assina sem
um segundo código, com a trilha e as linhas novas no comprovante do PDF, o selo como hoje e o
mesmo fecho (PDF final, cópia, aviso à origem).

Vermelhos contra `k4` (a API não existia). Rodar: --test-tags gz_up_fm1
"""
import base64
import io
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from .test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste, gz_pyhanko_no_servidor
from .test_rpc_privado import RpcCaso

CPF = "529.982.247-25"
OUTRO_CPF = "111.444.777-35"
CELULAR = "+55 48 99952-9503"
SESSAO = "a3f1c9e07b2d4e5f8a9b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f60718293a4b5"
NAVEGADOR = "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/129.0 Mobile"
CODIGO = "odoo.addons.gz_sign.models.gz_sign_seguranca.secrets.randbelow"
#: "sem argumento" (a evidência válida de sempre) — `None` é um dos casos ruins.
PADRAO = object()


def _texto_pdf(conteudo):
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    texto = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(conteudo)).pages)
    return " ".join(texto.split())


def _ligar(env):
    icp = env["ir.config_parameter"].sudo()
    for chave, valor in (("gz_sign.link_email", "True"), ("gz_sign.link_whatsapp", False),
                         ("gz_sign.codigo_exigir", "True"), ("gz_sign.codigo_email", "True"),
                         ("gz_sign.codigo_whatsapp", False), ("gz_sign.copia_conclusao", "True"),
                         ("gz_sign.percorrer_documento", False),
                         ("gz_sign.leitura_obrigatoria", False)):
        icp.set_param(chave, valor)


class CasoPrevia(TransactionCase):
    """Um pedido "da origem" (criado pelo servidor para um contato) aguardando a assinatura de
    quem se autenticou nesse contato — como o termo do autoatendimento."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _ligar(cls.env)
        cls.Parceiro = cls.env["res.partner"].with_context(no_vat_validation=True)
        cls.brasil = cls.env.ref("base.br")

    def _origem(self, cpf=CPF, celular=CELULAR, **extra):
        return self.Parceiro.create(dict({
            "name": "Ana Autoatendimento", "vat": cpf, "phone": celular,
            "country_id": self.brasil.id}, **extra))

    def _pedido_previo(self, origem=None, cpf=CPF, telefone=CELULAR, empresa=None, enviar=True):
        origem = origem or self._origem()
        vals = {
            "documento": base64.b64encode(gz_pdf_teste("Termo M1 de adesao")),
            "documento_nome": "termo_m1.pdf", "assunto": "Termo M1",
            "res_model": origem._name, "res_id": origem.id,
            "signatario_ids": [(0, 0, {
                "nome": "Ana Autoatendimento", "documento": cpf, "telefone": telefone,
                "email": "ana.m1@example.com", "partner_id": origem.id})],
        }
        if empresa:
            vals["company_id"] = empresa.id
        pedido = self.env["gz.sign.request"].create(vals)
        if enviar:
            pedido.action_enviar()
        return pedido

    def _evidencia(self, de, **extra):
        return dict({
            "metodo": "codigo_whatsapp", "destino_mascarado": "****9503",
            "autenticado_em": fields.Datetime.now() - timedelta(minutes=3),
            "ip": "10.1.2.3", "user_agent": NAVEGADOR, "sessao_ref": SESSAO,
            "origem": de}, **extra)

    def _origem_do(self, pedido):
        return self.env[pedido.res_model].browse(pedido.res_id)

    def _assinar_previa(self, pedido, evidencia=PADRAO, signatario=None):
        origem = self._origem_do(pedido)
        return pedido.sudo()._gz_assinar_por_autenticacao_previa(
            signatario if signatario is not None else pedido.signatario_ids,
            self._evidencia(origem) if evidencia is PADRAO else evidencia)

    def _nada_assinado(self, pedido):
        pedido.invalidate_recordset()
        signatario = pedido.signatario_ids
        self.assertEqual(pedido.state, "enviado")
        self.assertNotEqual(signatario.state, "assinado")
        self.assertFalse(signatario.sudo().autenticacao_previa_em)
        self.assertFalse(pedido.log_ids.filtered(lambda l: l.acao in ("assinado", "autenticado")))


def _cpf_legivel(cpf):
    d = "".join(c for c in cpf if c.isdigit())
    return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestAutenticacaoPrevia(CasoPrevia):

    def test_assina_com_evidencia_valida(self):
        pedido = self._pedido_previo()
        self.assertTrue(pedido.exigir_codigo, "o caminho de sempre pediria um código")
        self.assertTrue(self._assinar_previa(pedido))
        signatario = pedido.signatario_ids.sudo()
        self.assertEqual(pedido.state, "assinado")
        self.assertEqual(signatario.state, "assinado")
        self.assertEqual(signatario.ip_assinatura, "10.1.2.3")
        self.assertEqual(signatario.user_agent, NAVEGADOR)
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp")
        self.assertEqual(signatario.autenticacao_previa_destino, "****9503")
        self.assertEqual(signatario.autenticacao_previa_sessao, SESSAO)
        self.assertEqual(signatario.autenticacao_previa_origem,
                         "res.partner,%s" % pedido.res_id)
        # 27/10/2026 (dono): o celular conferido na autenticação fica inteiro (vai ao comprovante)
        self.assertTrue(signatario.confirmado_telefone.replace("-", "").endswith("9503"))
        self.assertFalse(signatario.codigo_envios, "nenhum segundo código saiu")
        acoes = pedido.log_ids.mapped("acao")
        for acao in ("autenticado", "assinado", "concluido"):
            self.assertIn(acao, acoes)
        self.assertNotIn("codigo", acoes)
        autenticado = pedido.log_ids.filtered(lambda l: l.acao == "autenticado")
        # 27/10/2026 (dono): na trilha e no PDF, o celular e o CPF INTEIROS (a evidência gravada
        # continua "****9503", que a conferência compara)
        self.assertIn("+55 (48) 99952-9503", autenticado.notas)
        self.assertNotIn("****9503", autenticado.notas)
        self.assertEqual(autenticado.ip, "10.1.2.3")
        assinado = pedido.log_ids.filtered(lambda l: l.acao == "assinado")
        self.assertNotIn("sem novo código", assinado.notas)
        self.assertIn("Assinou na mesma sessão da autenticação: marcou", assinado.notas)
        self.assertIn("Assinar como Ana Autoatendimento (CPF %s)" % _cpf_legivel(CPF), assinado.notas)

    def test_certificado_do_pdf_com_as_linhas(self):
        pedido = self._pedido_previo()
        self._assinar_previa(pedido)
        self.assertTrue(pedido.documento_assinado)
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        for trecho in ("Identidade confirmada por código enviado ao WhatsApp +55 (48) 99952-9503 em",
                       "Assinado na mesma sessão em", "IP 10.1.2.3", "Aparelho/navegador:",
                       "Pixel 8", "Assinou na mesma sessão da autenticação:",
                       pedido.documento_hash[:20]):
            self.assertIn(trecho, texto)
        # 27/10/2026 (dono): sem máscara no comprovante
        self.assertNotIn("****9503", texto)
        self.assertNotIn("sem novo código", texto)
        self.assertNotIn("Aceite digitado", texto)
        local = pedido.company_id._gz_sign_data_local(
            pedido.signatario_ids.sudo().autenticacao_previa_em)
        self.assertIn(local.strftime("%d/%m/%Y %H:%M:%S"), texto,
                      "a hora da confirmação no fuso da empresa")

    def test_verificacao_publica_diz_como(self):
        pedido = self._pedido_previo()
        self._assinar_previa(pedido)
        self.assertEqual(pedido.signatario_ids.codigo_confirmado,
                         "WhatsApp, no início do atendimento")

    def test_mesmo_fecho_copia_por_email(self):
        pedido = self._pedido_previo()
        self._assinar_previa(pedido)
        copia = self.env["mail.mail"].sudo().search([
            ("model", "=", "gz.sign.request"), ("res_id", "=", pedido.id),
            ("email_to", "=", "ana.m1@example.com"), ("attachment_ids", "!=", False)])
        self.assertTrue(copia, "a cópia assinada sai por e-mail, como no caminho de sempre")

    def test_janela_de_30_minutos(self):
        pedido = self._pedido_previo()
        origem = self._origem_do(pedido)
        with self.assertRaisesRegex(UserError, "venceu"):
            self._assinar_previa(pedido, self._evidencia(
                origem, autenticado_em=fields.Datetime.now() - timedelta(minutes=31)))
        self._nada_assinado(pedido)
        with self.assertRaisesRegex(UserError, "futuro"):
            self._assinar_previa(pedido, self._evidencia(
                origem, autenticado_em=fields.Datetime.now() + timedelta(minutes=2)))
        self._nada_assinado(pedido)
        # 29 minutos, e a hora como texto do Odoo: vale.
        self.assertTrue(self._assinar_previa(pedido, self._evidencia(
            origem, autenticado_em=fields.Datetime.to_string(
                fields.Datetime.now() - timedelta(minutes=29)))))

    def test_outro_signatario_recusado(self):
        pedido = self._pedido_previo()
        origem = self._origem_do(pedido)
        outro = self._pedido_previo()
        with self.assertRaisesRegex(UserError, "não é deste pedido"):
            self._assinar_previa(pedido, signatario=outro.signatario_ids)
        with self.assertRaisesRegex(UserError, "não é deste pedido"):
            self._assinar_previa(pedido, signatario=self.env["gz.sign.signer"])
        # O código foi a outro final de celular.
        with self.assertRaisesRegex(UserError, "celular"):
            self._assinar_previa(pedido, self._evidencia(origem, destino_mascarado="****0000"))
        self._nada_assinado(pedido)
        # Quem autenticou (a origem) tem outro CPF, ou outro número com o mesmo final.
        for origem_errada, erro in ((self._origem(cpf=OUTRO_CPF), "CPF"),
                                    (self._origem(celular="+55 11 98888-9503"), "celular")):
            errado = self._pedido_previo(origem=origem_errada)
            with self.assertRaisesRegex(UserError, erro):
                self._assinar_previa(errado)
            self._nada_assinado(errado)
        # O signatário sem CPF não é conferível.
        sem_cpf = self._pedido_previo(cpf=False)
        with self.assertRaisesRegex(UserError, "CPF"):
            self._assinar_previa(sem_cpf)
        self._nada_assinado(sem_cpf)

    def _origem_ligada(self, pedido):
        """Um registro LIGADO ao documento por um campo gravado (como o pedido do autoatendimento
        ao termo, por `contrato_id`): aqui, um contato filho do contato de origem."""
        return self._origem(parent_id=pedido.res_id)

    def test_origem_ligada_ao_documento_vale_e_a_solta_nao(self):
        pedido = self._pedido_previo()
        with self.assertRaisesRegex(UserError, "outro registro"):
            self._assinar_previa(pedido, self._evidencia(self._origem()))
        self._nada_assinado(pedido)
        self.assertTrue(self._assinar_previa(pedido, self._evidencia(self._origem_ligada(pedido))))

    def test_gancho_de_identidade_da_origem(self):
        pedido = self._pedido_previo()
        classe = type(self.env["res.partner"])
        with patch.object(classe, "_gz_sign_identidade_autenticada", create=True,
                          new=lambda registro: {"cpf": OUTRO_CPF, "celular": CELULAR}):
            with self.assertRaisesRegex(UserError, "CPF"):
                self._assinar_previa(pedido)
        with patch.object(classe, "_gz_sign_identidade_autenticada", create=True,
                          new=lambda registro: {"cpf": "52998224725", "celular": "48999529503"}):
            self.assertTrue(self._assinar_previa(pedido))

    def test_sem_evidencia_recusado(self):
        pedido = self._pedido_previo()
        origem = self._origem_do(pedido)
        ruins = [None, {}, "codigo_whatsapp", self._evidencia(origem, metodo="sms"),
                 self._evidencia(origem, destino_mascarado="****"),
                 self._evidencia(origem, sessao_ref="curta"),
                 self._evidencia(origem, sessao_ref="tem espaço e acentuação ção 12345"),
                 self._evidencia(origem, origem=origem.browse()),
                 self._evidencia(origem, origem="res.partner,%s" % origem.id),
                 self._evidencia(origem, autenticado_em="ontem")]
        for chave in ("metodo", "destino_mascarado", "autenticado_em", "sessao_ref", "origem"):
            evidencia = self._evidencia(origem)
            evidencia.pop(chave)
            ruins.append(evidencia)
        for evidencia in ruins:
            with self.subTest(evidencia=evidencia), self.assertRaises(UserError):
                self._assinar_previa(pedido, evidencia)
        self._nada_assinado(pedido)

    def test_so_o_servidor_chama(self):
        pedido = self._pedido_previo()
        origem = self._origem_do(pedido)
        gestor = new_test_user(self.env, login="m1_gestor_sign",
                               groups="base.group_user,gz_sign.group_gz_sign_manager")
        admin = new_test_user(self.env, login="m1_admin_sign",
                              groups="base.group_user,base.group_system")
        for usuario in (gestor, admin):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                pedido.with_user(usuario)._gz_assinar_por_autenticacao_previa(
                    pedido.signatario_ids.with_user(usuario), self._evidencia(origem))
        self._nada_assinado(pedido)

    def test_evidencias_novas_so_pelo_processo(self):
        pedido = self._pedido_previo()
        gestor = new_test_user(self.env, login="m1_gestor2_sign",
                               groups="base.group_user,gz_sign.group_gz_sign_manager")
        for campo, valor in (("autenticacao_previa_em", fields.Datetime.now()),
                             ("autenticacao_previa_destino", "****9503"),
                             ("autenticacao_previa_metodo", "codigo_whatsapp"),
                             ("autenticacao_previa_origem", "res.partner,1")):
            with self.subTest(campo=campo), self.assertRaises(UserError):
                pedido.signatario_ids.with_user(gestor).write({campo: valor})

    def test_pedido_avulso_e_link_invalido(self):
        # Pedido que só aponta para o documento (não nasceu do fluxo dele).
        avulso = self._pedido_previo()
        avulso.sudo().write({"gz_pela_origem": False})
        with self.assertRaisesRegex(UserError, "não é o do documento de origem"):
            self._assinar_previa(avulso)
        self._nada_assinado(avulso)
        # Ainda em rascunho, e cancelado: o mesmo `_gz_link_valido` da página.
        rascunho = self._pedido_previo(enviar=False)
        with self.assertRaises(UserError):
            self._assinar_previa(rascunho)
        cancelado = self._pedido_previo()
        cancelado.action_cancelar()
        with self.assertRaisesRegex(UserError, "cancelado"):
            self._assinar_previa(cancelado)
        # Já assinado: não assina duas vezes.
        pedido = self._pedido_previo()
        self.assertTrue(self._assinar_previa(pedido))
        with self.assertRaises(UserError):
            self._assinar_previa(pedido)
        self.assertEqual(len(pedido.log_ids.filtered(lambda l: l.acao == "assinado")), 1)

    def test_documento_pedido_ao_signatario_falta(self):
        pedido = self._pedido_previo(enviar=False)
        pedido.anexos_solicitados = "Conta de luz"
        pedido.action_enviar()
        with self.assertRaisesRegex(UserError, "Conta de luz"):
            self._assinar_previa(pedido)
        self._nada_assinado(pedido)

    def test_caminho_antigo_intacto(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        with patch(CODIGO, return_value=123456):
            enviado, _msg = signatario.gz_enviar_codigo()
        self.assertTrue(enviado)
        ok, _erro = signatario.gz_conferir_codigo("123456")
        self.assertTrue(ok)
        signatario._gz_registrar_assinatura(aceite="Ana Autoatendimento", ip="10.9.9.9")
        self.assertEqual(pedido.state, "assinado")
        self.assertFalse(signatario.sudo().autenticacao_previa_em)
        self.assertEqual(signatario.codigo_confirmado, "e-mail")
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("Assinado em", texto)
        self.assertIn('Aceite digitado: "Ana Autoatendimento"', texto)
        # FW2; 27/10/2026 (dono): o destino inteiro e o resultado de cada canal
        self.assertIn("Identidade confirmada por código enviado ao e-mail ana.m1@example.com", texto)
        self.assertNotIn("a***@example.com", texto)
        self.assertIn("Envio do código:", texto)
        self.assertNotIn("mesma sessão", texto)
        self.assertNotIn("autenticado", pedido.log_ids.mapped("acao"))


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestAutenticacaoPreviaSelo(CasoCincoEmpresas, CasoPrevia):
    """O selo como hoje: a empresa do pedido sela o PDF da assinatura sem segundo código."""

    def test_selada_com_o_certificado_da_empresa(self):
        _ligar(self.env)
        empresa = self.empresas["MFU"]
        pedido = self._pedido_previo(empresa=empresa)
        self.assertTrue(self._assinar_previa(pedido))
        texto = _texto_pdf(base64.b64decode(pedido.documento_assinado))
        self.assertIn("Assinado na mesma sessão em", texto)
        if not gz_pyhanko_no_servidor():
            self.assertFalse(pedido.selado)
            self.skipTest("pyHanko não está instalado no servidor de teste: sem ele o selo não "
                          "sai (o comprovante foi conferido acima).")
        self.assertTrue(pedido.selado)
        assinaturas = self._assinaturas_no_pdf(pedido)
        self.assertEqual([(campo, titular) for campo, titular, _ok in assinaturas],
                         [("SeloEmpresa", self.titulares["MFU"])])
        self.assertTrue(assinaturas[0][2], "selo íntegro")


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fm1")
class TestAutenticacaoPreviaRpcERota(RpcCaso, CasoPrevia):
    """Nunca por RPC nem por rota: o `call_kw` barra o método privado e a página de assinatura
    continua pedindo o código, com ou sem campos de "evidência" no formulário."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal = new_test_user(cls.env, login="m1_portal_sign", groups="base.group_portal")
        cls.gestor = new_test_user(cls.env, login="m1_gestor_rpc",
                                   groups="base.group_user,gz_sign.group_gz_sign_manager")
        cls.admin_rpc = new_test_user(cls.env, login="m1_admin_rpc",
                                      groups="base.group_user,base.group_system")

    def test_rpc_barrado(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        evidencia = {"metodo": "codigo_whatsapp", "destino_mascarado": "****9503",
                     "autenticado_em": fields.Datetime.to_string(fields.Datetime.now()),
                     "ip": "10.1.2.3", "user_agent": NAVEGADOR, "sessao_ref": SESSAO,
                     "origem": pedido.res_id}
        falhas = []
        for usuario in (self.portal, self.gestor, self.admin_rpc):
            self._entrar(usuario)
            for modelo, metodo, args in (
                    ("gz.sign.request", "_gz_assinar_por_autenticacao_previa",
                     [pedido.ids, signatario.id, evidencia]),
                    ("gz.sign.signer", "_gz_registrar_assinatura_previa",
                     [signatario.ids, evidencia])):
                self._colher(falhas, self._privado, usuario.login, modelo, metodo, args)
        self._sem_falhas(falhas, "assinatura sem código respondendo por RPC")
        self._nada_assinado(pedido)

    def test_rota_de_assinatura_continua_pedindo_o_codigo(self):
        pedido = self._pedido_previo()
        signatario = pedido.signatario_ids
        token = signatario.sudo()._gz_gerar_token()
        self.env.flush_all()
        resposta = self.url_open("/gz/sign/%s/assinar" % token, data={
            "aceite": "Ana Autoatendimento", "conferido": "1", "documento": CPF,
            "metodo": "codigo_whatsapp", "destino_mascarado": "****9503",
            "autenticado_em": fields.Datetime.to_string(fields.Datetime.now()),
            "sessao_ref": SESSAO, "origem": str(pedido.res_id),
            "autenticacao_previa": "1"}, headers={"User-Agent": NAVEGADOR})
        self.assertEqual(resposta.status_code, 200)
        signatario.invalidate_recordset()
        self.assertEqual(signatario.codigo_envios, 1, "a página mandou o código, como sempre")
        self._nada_assinado(pedido)
