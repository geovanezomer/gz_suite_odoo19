# -*- coding: utf-8 -*-
"""FE1 (19/10/2026, entrega 1910a): cada empresa sela com o PRÓPRIO certificado.

Pedido do dono: "Uma única empresa está assinando os contratos da clínica por todas elas. [...]
'Quem assina' pela empresa não pode ser 1 só pelas 5 empresas — é individual de cada empresa".

Cinco empresas como as da Convsul — três com a mesma raiz de CNPJ (matriz e duas filiais) e duas
com raízes próprias —, cada uma com um e-CNPJ A1 de teste gerado aqui (PKCS#12, no formato
ICP-Brasil: nome comum "NOME:CNPJ" e o CNPJ no nome alternativo). O PDF assinado de cada uma sai
selado com o certificado DELA: o titular é conferido dentro do PDF com o pyHanko (sem ele no
servidor de teste, o teste do selo PULA, dizendo por quê). Filial sem certificado sai sem selo —
nunca com o da matriz —, com nota no pedido e UMA atividade por empresa por dia ao administrador;
certificado vencido não sela; a rotina avisa 30 dias antes e marca o vencido.

Rodar: --test-tags gz_up_fe1
"""
import base64
import datetime
import io
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

#: (sigla, raiz do CNPJ, estabelecimento) — FOR, MFU e IMB: a mesma pessoa jurídica.
EMPRESAS = (("FOR", "61222333", "0001"), ("MFU", "61222333", "0002"),
            ("IMB", "61222333", "0003"), ("ICA", "62444555", "0001"),
            ("GPR", "63666777", "0001"))


def gz_cnpj_teste(raiz, estabelecimento):
    """CNPJ válido (com os dígitos verificadores) a partir de raiz + estabelecimento."""
    base = raiz + estabelecimento

    def digito(numeros, pesos):
        resto = sum(int(n) * p for n, p in zip(numeros, pesos)) % 11
        return "0" if resto < 2 else str(11 - resto)

    d1 = digito(base, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = digito(base + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return base + d1 + d2


def gz_pfx_teste(titular, cnpj, senha, dias=365):
    """e-CNPJ A1 de teste (autoassinado): `(pfx em bytes, nome comum)`."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID, ObjectIdentifier
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome_comum = "%s:%s" % (titular, cnpj)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome_comum)])
    agora = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
        .public_key(chave.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=1))
        .not_valid_after(agora + timedelta(days=dias))
        .add_extension(x509.SubjectAlternativeName([x509.OtherName(
            ObjectIdentifier("2.16.76.1.3.3"), b"\x04\x0e" + cnpj.encode())]), critical=False)
        .add_extension(x509.KeyUsage(
            digital_signature=True, content_commitment=True, key_encipherment=True,
            data_encipherment=False, key_agreement=False, key_cert_sign=False,
            crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .sign(chave, hashes.SHA256()))
    pfx = pkcs12.serialize_key_and_certificates(
        b"e1", chave, cert, None, serialization.BestAvailableEncryption(senha.encode()))
    return pfx, nome_comum


def gz_pdf_teste(texto):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    pagina = canvas.Canvas(buf, pageCompression=0)        # o texto fica legível nos bytes
    pagina.drawString(72, 760, texto)
    pagina.save()
    return buf.getvalue()


def gz_pyhanko_no_servidor():
    from odoo.addons.gz_sign.models.gz_sign_seguranca import _pyhanko_disponivel
    return _pyhanko_disponivel()


class CasoCincoEmpresas(TransactionCase):
    """As cinco empresas com certificado próprio (também usado pelo teste do gz_contratos)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        cls.admin = cls.env.ref("base.user_admin")
        cls.todo = cls.env.ref("mail.mail_activity_data_todo")
        cls.empresas = {}
        cls.titulares = {}
        cls.pfx = {}
        for sigla, raiz, estabelecimento in EMPRESAS:
            cnpj = gz_cnpj_teste(raiz, estabelecimento)
            empresa = cls.env["res.company"].create({
                "name": "E1 %s" % sigla, "vat": cnpj, "phone": "(48) 3431-00%s" % (
                    10 + len(cls.empresas)), "email": "%s.e1@example.com" % sigla.lower()})
            pfx, titular = gz_pfx_teste("CONVSUL E1 %s" % sigla, cnpj, "senha-%s" % sigla)
            empresa.write({"gz_cert_arquivo": base64.b64encode(pfx),
                           "gz_cert_senha": "senha-%s" % sigla})
            empresa.action_gz_validar_certificado()
            cls.empresas[sigla] = empresa
            cls.titulares[sigla] = titular
            cls.pfx[sigla] = pfx

    def _assinar(self, empresa, nome="Titular E1"):
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Termo E1 de %s" % empresa.name)),
            "documento_nome": "termo.pdf", "assunto": "Termo E1", "company_id": empresa.id,
            "signatario_ids": [(0, 0, {"nome": nome, "email": "titular.e1@example.com"})]})
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite=nome)
        self.assertEqual(pedido.state, "assinado", "o documento sem selo também conclui")
        return pedido

    def _assinaturas_no_pdf(self, pedido):
        """[(campo, nome comum do titular, íntegra e confiável com o certificado da empresa)]."""
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext
        leitor = PdfFileReader(io.BytesIO(base64.b64decode(pedido.documento_assinado)))
        saida = []
        for assinatura in leitor.embedded_signatures:
            certificado = assinatura.signer_cert
            situacao = validate_pdf_signature(assinatura, signer_validation_context=(
                ValidationContext(trust_roots=[certificado])))
            saida.append((assinatura.field_name, certificado.subject.native["common_name"],
                          situacao.intact and situacao.valid))
        return saida

    def _atividades_admin(self, resumo, ativas=True):
        return self.env["mail.activity"].sudo().with_context(active_test=ativas).search([
            ("res_model_id", "=", False), ("user_id", "=", self.admin.id),
            ("activity_type_id", "=", self.todo.id), ("summary", "=", resumo)])

    def _notas(self, pedido):
        return " | ".join(pedido.message_ids.mapped(lambda m: str(m.body or "")))


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestSeloPorEmpresa(CasoCincoEmpresas):

    def test_cada_empresa_sela_com_o_proprio_certificado(self):
        if not gz_pyhanko_no_servidor():
            self.skipTest("pyHanko não está instalado no servidor de teste: sem ele o selo não "
                          "roda e o titular do certificado no PDF não pode ser conferido.")
        for sigla, empresa in self.empresas.items():
            self.assertEqual(empresa.gz_cert_estado, "valido", empresa.gz_cert_mensagem)
            pedido = self._assinar(empresa)
            self.assertTrue(pedido.selado, "%s: o documento sai selado" % sigla)
            assinaturas = self._assinaturas_no_pdf(pedido)
            self.assertEqual(len(assinaturas), 1, "%s: um selo só" % sigla)
            campo, titular, confere = assinaturas[0]
            self.assertEqual(campo, "SeloEmpresa")
            self.assertEqual(titular, self.titulares[sigla],
                             "%s: o PDF sai selado com o certificado DELA" % sigla)
            self.assertTrue(confere, "%s: selo íntegro, do certificado da empresa" % sigla)
            self.assertNotIn("Sem selo digital", self._notas(pedido))

    def test_filial_sem_certificado_sai_sem_selo_com_nota_e_atividade(self):
        matriz, filial, outra = self.empresas["FOR"], self.empresas["MFU"], self.empresas["IMB"]
        (filial | outra).sudo().write({"gz_cert_arquivo": False, "gz_cert_senha": False,
                                       "gz_cert_estado": "nenhum"})
        self.assertEqual(matriz.gz_cert_estado, "valido")
        self.assertFalse(filial._gz_empresa_do_selo(), "a matriz não empresta o certificado")
        primeiro = self._assinar(filial)
        segundo = self._assinar(filial, nome="Outro Titular E1")
        terceiro = self._assinar(outra)
        for pedido in (primeiro, segundo, terceiro):
            self.assertFalse(pedido.selado)
            if gz_pyhanko_no_servidor():
                self.assertFalse(self._assinaturas_no_pdf(pedido),
                                 "nenhum selo no PDF — nem o da matriz")
        nota = ("Sem selo digital: E1 MFU não tem certificado válido — Empresas › E1 MFU › "
                "Certificado Digital.")
        self.assertIn(nota, self._notas(primeiro))
        self.assertIn(nota, self._notas(segundo), "cada pedido sem selo ganha a nota")
        self.assertIn("Sem selo digital: E1 IMB não tem certificado válido", self._notas(terceiro))
        atividade = self._atividades_admin("Sem selo digital: E1 MFU não tem certificado válido")
        self.assertEqual(len(atividade), 1, "UMA atividade por empresa por dia")
        self.assertIn(primeiro.name, str(atividade.note))
        self.assertIn("Empresas › E1 MFU › Certificado Digital", str(atividade.note))
        self.assertEqual(len(self._atividades_admin(
            "Sem selo digital: E1 IMB não tem certificado válido")), 1, "e uma para cada empresa")
        # Concluída hoje, não volta hoje; amanhã, sim.
        atividade.action_feedback(feedback="visto")
        self._assinar(filial)
        self.assertFalse(self._atividades_admin(
            "Sem selo digital: E1 MFU não tem certificado válido"))
        self.env.cr.execute("UPDATE mail_activity SET create_date = create_date - interval '25 "
                            "hours' WHERE id = %s", (atividade.id,))
        self.env.invalidate_all()
        self._assinar(filial)
        self.assertEqual(len(self._atividades_admin(
            "Sem selo digital: E1 MFU não tem certificado válido")), 1)

    def test_certificado_vencido_nao_sela_mesmo_com_situacao_valido(self):
        empresa = self.empresas["ICA"]
        empresa.sudo().gz_cert_validade = fields.Datetime.now() - timedelta(days=1)
        self.assertEqual(empresa.gz_cert_estado, "valido", "a rotina ainda não passou")
        pedido = self._assinar(empresa)
        self.assertFalse(pedido.selado, "vencido não sela")
        self.assertFalse(empresa._gz_empresa_do_selo())
        self.assertFalse(empresa.gz_cert_valido)
        self.assertIn("Sem selo digital: E1 ICA não tem certificado válido (o certificado "
                      "venceu em", self._notas(pedido))
        self.assertEqual(len(self._atividades_admin(
            "Sem selo digital: E1 ICA não tem certificado válido")), 1)

    def test_certificado_de_outra_empresa_nao_sela(self):
        filial = self.empresas["MFU"]
        # Validação: o arquivo da FOR enviado na MFU é recusado.
        filial.write({"gz_cert_arquivo": base64.b64encode(self.pfx["FOR"]),
                      "gz_cert_senha": "senha-FOR"})
        filial.action_gz_validar_certificado()
        self.assertEqual(filial.gz_cert_estado, "invalido")
        self.assertIn("não de E1 MFU", filial.gz_cert_mensagem)
        self.assertFalse(filial._gz_empresa_do_selo())
        pedido = self._assinar(filial)
        self.assertFalse(pedido.selado)
        if not gz_pyhanko_no_servidor():
            return
        # Na hora do selo também (certificado validado antes desta regra: o banco diz "válido",
        # do CNPJ da MFU — o arquivo é que é da FOR).
        forcado = {"gz_cert_estado": "valido", "gz_cert_validade": False}
        if "gz_cert_cnpj" in filial._fields:
            forcado["gz_cert_cnpj"] = "".join(c for c in filial.vat if c.isdigit())
        filial.sudo().write(forcado)
        pedido = self._assinar(filial)
        self.assertFalse(pedido.selado, "o e-CNPJ da FOR não sela documento da MFU")
        self.assertFalse(self._assinaturas_no_pdf(pedido))
        self.assertIn("o certificado guardado em E1 MFU é do CNPJ", self._notas(pedido))
        self.assertEqual(len(self._atividades_admin(
            "Sem selo digital: E1 MFU não tem certificado válido")), 1)

    def test_rotina_avisa_trinta_dias_antes_uma_vez_e_marca_vencido(self):
        nossas = self.env["res.company"].browse([e.id for e in self.empresas.values()])
        self.env["res.company"].sudo().search([("id", "not in", nossas.ids)]).write(
            {"gz_cert_estado": "nenhum"})
        agora = fields.Datetime.now()
        validades = {"FOR": agora + timedelta(days=20), "MFU": agora + timedelta(days=60),
                     "IMB": agora - timedelta(hours=1), "ICA": agora + timedelta(days=5)}
        for sigla, quando in validades.items():
            self.empresas[sigla].sudo().gz_cert_validade = quando
        self.empresas["GPR"].sudo().write({"gz_cert_estado": "nenhum"})
        Empresa = self.env["res.company"]
        # Teto: uma por rodada, a mais perto de vencer primeiro (IMB, vencida).
        self.assertEqual(Empresa._cron_gz_cert_vencimento(limite=1), 1)
        self.assertEqual(self.empresas["IMB"].gz_cert_estado, "vencido")
        self.assertIn("Venceu em", self.empresas["IMB"].gz_cert_mensagem)
        self.assertEqual(Empresa._cron_gz_cert_vencimento(), 2, "o resto sai na rodada seguinte")

        def resumo(sigla):
            # FE2 (E1-6): o resumo leva o ano (a chave é empresa + validade, não o texto)
            dia = self.empresas[sigla]._gz_sign_data_local(validades[sigla]).strftime("%d/%m/%Y")
            return ("O certificado digital de E1 %s vence em %s — renove e envie o novo"
                    % (sigla, dia))
        for sigla in ("FOR", "ICA"):
            atividade = self._atividades_admin(resumo(sigla))
            self.assertEqual(len(atividade), 1, sigla)
            self.assertIn("Empresas › E1 %s › Certificado Digital" % sigla, str(atividade.note))
            self.assertTrue(self.empresas[sigla].sudo().gz_cert_vencimento_avisado_em)
        self.assertFalse(self._atividades_admin(resumo("MFU")), "60 dias: ainda não")
        self.assertEqual(Empresa._cron_gz_cert_vencimento(), 0, "UMA vez por certificado")
        self.assertEqual(len(self._atividades_admin(resumo("FOR"))), 1)
        # Certificado novo validado: o aviso sai da lista e o próximo vencimento avisa de novo.
        empresa = self.empresas["FOR"]
        pfx, _titular = gz_pfx_teste("CONVSUL E1 FOR", gz_cnpj_teste("61222333", "0001"),
                                     "nova", dias=400)
        empresa.write({"gz_cert_arquivo": base64.b64encode(pfx), "gz_cert_senha": "nova"})
        empresa.action_gz_validar_certificado()
        self.assertEqual(empresa.gz_cert_estado, "valido")
        self.assertFalse(empresa.sudo().gz_cert_vencimento_avisado_em)
        self.assertFalse(self._atividades_admin(resumo("FOR")), "aviso concluído")
        self.assertEqual(len(self._atividades_admin(resumo("FOR"), ativas=False)), 1)

    def test_certificado_valido_fecha_o_aviso_de_sem_selo(self):
        filial = self.empresas["MFU"]
        guardado = filial.sudo().gz_cert_arquivo
        filial.sudo().write({"gz_cert_estado": "nenhum"})
        self._assinar(filial)
        resumo = "Sem selo digital: E1 MFU não tem certificado válido"
        self.assertEqual(len(self._atividades_admin(resumo)), 1)
        filial.write({"gz_cert_arquivo": guardado, "gz_cert_senha": "senha-MFU"})
        filial.action_gz_validar_certificado()
        self.assertTrue(filial.gz_cert_valido)
        self.assertFalse(self._atividades_admin(resumo), "o aviso sai da lista")

    def test_campos_do_certificado_so_do_administrador(self):
        campos = self.env["res.company"]._fields
        for nome in ("gz_cert_arquivo", "gz_cert_senha", "gz_cert_vencimento_avisado_em"):
            self.assertEqual(campos[nome].groups, "base.group_system", nome)
        rotina = self.env.ref("gz_sign.cron_gz_sign_certificado_vencimento")
        self.assertEqual(rotina.model_id.model, "res.company")
        self.assertTrue(rotina.active)


@tagged("post_install", "-at_install", "gz_sign", "gz_up_2610h")
class TestSeloPorExtenso(CasoCincoEmpresas):
    """27/10/2026 (dono): o comprovante diz, por extenso, que a EMPRESA assinou digitalmente —
    só quando o selo saiu de fato."""

    def _texto(self, pedido):
        from .test_documentos_pdf import _texto_pdf
        return _texto_pdf(base64.b64decode(pedido.documento_assinado))

    def test_selado_traz_o_bloco_da_empresa(self):
        if not gz_pyhanko_no_servidor():
            self.skipTest("pyHanko não está instalado no servidor de teste.")
        empresa = self.empresas["FOR"]
        pedido = self._assinar(empresa)
        self.assertTrue(pedido.selado)
        texto = " ".join(self._texto(pedido).split())
        self.assertIn("Assinatura digital da empresa", texto)
        cnpj = "".join(c for c in empresa.vat if c.isdigit())
        self.assertIn("CNPJ %s.%s.%s/%s-%s" % (cnpj[:2], cnpj[2:5], cnpj[5:8], cnpj[8:12],
                                                cnpj[12:]), texto)
        self.assertIn("e-CNPJ A1, padrão ICP-Brasil", texto)
        self.assertIn("validar.iti.gov.br", texto)

    def test_sem_certificado_nao_traz_o_bloco(self):
        filial = self.empresas["MFU"]
        filial.sudo().write({"gz_cert_arquivo": False, "gz_cert_senha": False,
                             "gz_cert_estado": "nenhum"})
        pedido = self._assinar(filial)
        self.assertFalse(pedido.selado)
        self.assertNotIn("Assinatura digital da empresa", self._texto(pedido))

    def test_selo_que_falha_refaz_o_comprovante_sem_o_bloco(self):
        from unittest.mock import patch
        empresa = self.empresas["IMB"]
        Empresa = type(self.env["res.company"])
        falha = lambda self_, pdf, motivo: (pdf, False, ("falha", "Sem selo digital: teste."))
        with patch.object(Empresa, "_gz_selo_impedimento", lambda self_: ("", "")), \
                patch.object(Empresa, "_gz_selar", falha):
            pedido = self._assinar(empresa)
        self.assertFalse(pedido.selado)
        self.assertNotIn("Assinatura digital da empresa", self._texto(pedido))
