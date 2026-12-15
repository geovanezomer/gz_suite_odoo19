# -*- coding: utf-8 -*-
"""Veracidade da assinatura — camadas de evidência (23/09/2026).

O `gz_sign` já provava: quem abriu recebeu o link (token só em hash), o
documento não mudou (SHA-256 congelado), o CPF confere, e o ato tem data,
IP e trilha imutável. Faltava provar:

1. **Controle do e-mail/telefone** — o CÓDIGO DE CONFIRMAÇÃO. Ao clicar em
   "Assinar", um código de 6 dígitos vai por e-mail (sempre) e, se o
   pedido pedir e o WhatsApp estiver configurado, por WhatsApp. Link
   encaminhado a outra pessoa deixa de bastar.
2. **Autenticidade por terceiros** — CÓDIGO PÚBLICO DE VERIFICAÇÃO e QR no
   PDF: qualquer pessoa confere o documento em `/gz/verificar/<código>`.
3. **Integridade verificável fora do sistema** — SELO da empresa (PAdES)
   com o certificado e-CNPJ A1, e CARIMBO DO TEMPO opcional. O leitor de
   PDF mostra "assinado digitalmente", e qualquer alteração invalida o
   selo de forma visível.
4. **Contexto** — navegador, tempo entre abrir e assinar, se o documento
   foi aberto.

O selo usa a biblioteca `pyhanko`. Sem ela, tudo o mais funciona e o PDF
sai sem selo — a aba do certificado mostra a situação. A validação do
certificado usa `cryptography`, que o Odoo já traz.

**Cada empresa sela com o PRÓPRIO certificado (19/10/2026, entrega 1910a).**
O documento é selado só com o certificado da empresa do pedido de assinatura
(nos termos da clínica, a do convênio). Sem certificado válido — nenhum,
inválido, vencido ou de outro CNPJ — o documento sai sem selo, com uma nota no
pedido e uma atividade por empresa por dia ao administrador. Acabou o
empréstimo do certificado da matriz pela raiz do CNPJ (28/09/2026): os termos
de MFU e IMB saíam selados com o e-CNPJ da FOR.
"""
import base64
import hashlib
import io
import logging
import re
import secrets
import tempfile
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..isolamento import gz_sign_isolado
from .gz_sign_codigo_canais import NENHUM
from .gz_sign_carimbo import gz_sign_carimbo_do_pdf
from .gz_sign_config import MSG_CODIGO_PADRAO, gz_sign_formatar

_logger = logging.getLogger(__name__)

CODIGO_INTERVALO_S = 60
#: Aviso de vencimento do certificado: quantos dias antes, e teto de empresas por rodada (o resto
#: sai na rodada seguinte, porque o domínio continua casando).
AVISO_CERTIFICADO_DIAS = 30
AVISO_CERTIFICADO_POR_RODADA = 50
#: ICP-Brasil (DOC-ICP-04): no e-CNPJ, o "otherName" 2.16.76.1.3.3 do nome alternativo traz o CNPJ
#: do titular nas 14 primeiras posições; o nome comum é "NOME EMPRESARIAL:CNPJ". O e-CPF (de pessoa)
#: traz o 2.16.76.1.3.1 (nascimento + CPF) e o nome comum "NOME:CPF".
OID_ICP_CNPJ = "2.16.76.1.3.3"
OID_ICP_CPF = "2.16.76.1.3.1"


def _so_digitos(texto):
    return "".join(c for c in (texto or "") if c.isdigit())


def gz_sign_identificar_certificado(cert):
    """`{"cnpj": <14 dígitos ou "">, "cpf": <True quando é e-CPF>}` do titular de um certificado.

    `cert` é um `cryptography.x509.Certificate`. CNPJ: o otherName ICP-Brasil 2.16.76.1.3.3 do nome
    alternativo e, sem ele, o fim do nome comum (":" + 14 dígitos, sem pontuação — o formato do
    e-CNPJ). e-CPF: o otherName 2.16.76.1.3.1, ou o nome comum terminado em ":" + 11 dígitos, sem
    CNPJ. Nada além disso é reconhecido (FE2, E1-5: sem CNPJ reconhecível, o certificado não sela)."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    cnpj, cpf = "", False
    try:
        alternativo = cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value
        for outro in alternativo.get_values_for_type(x509.OtherName):
            if outro.type_id.dotted_string == OID_ICP_CNPJ and not cnpj:
                achado = re.search(rb"\d{14}", outro.value or b"")
                cnpj = achado.group().decode() if achado else ""
            elif outro.type_id.dotted_string == OID_ICP_CPF:
                cpf = True
    except x509.ExtensionNotFound:
        pass
    for atributo in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME):
        valor = atributo.value or ""
        achado = re.search(r":(\d{14})$", valor.strip())
        if achado and not cnpj:
            cnpj = achado.group(1)
        elif re.search(r":\d{11}$", valor.strip()):
            cpf = True
    return {"cnpj": cnpj, "cpf": bool(cpf and not cnpj)}


def gz_sign_cnpj_do_certificado(cert):
    """CNPJ (14 dígitos) do titular de um e-CNPJ, ou "" quando o certificado não o traz."""
    return gz_sign_identificar_certificado(cert)["cnpj"]


def gz_sign_conferir_certificado(cert, cnpj_empresa, nome_empresa, env):
    """`""` quando o certificado é DESTA empresa; senão, o motivo (texto para a pessoa).

    FE2 (E1-5): regra FECHADA — o cadastro precisa de CNPJ de 14 dígitos e o certificado, do
    MESMO CNPJ (e-CNPJ). e-CPF ou certificado sem CNPJ reconhecível não servem."""
    cnpj_empresa = _so_digitos(cnpj_empresa)
    if len(cnpj_empresa) != 14:
        return env._("O cadastro de %s não tem CNPJ de 14 dígitos: preencha o CNPJ da empresa "
                     "antes de validar o certificado.", nome_empresa)
    titular = gz_sign_identificar_certificado(cert)
    if titular["cpf"]:
        return env._("Este é um e-CPF (certificado de pessoa), não o da empresa: envie o e-CNPJ "
                     "A1 de %s.", nome_empresa)
    if not titular["cnpj"]:
        return env._("Certificado sem CNPJ de empresa (o e-CNPJ ICP-Brasil traz o CNPJ da "
                     "empresa): envie o e-CNPJ A1 de %s.", nome_empresa)
    if titular["cnpj"] != cnpj_empresa:
        return env._("Este certificado é do CNPJ %(cert)s, não de %(empresa)s (CNPJ %(cnpj)s). "
                     "Envie o certificado desta empresa.", cert=_gz_cnpj_legivel(titular["cnpj"]),
                     empresa=nome_empresa, cnpj=_gz_cnpj_legivel(cnpj_empresa))
    return ""


def gz_sign_datas_do_certificado(cert):
    """`(início, fim)` da validade, em UTC sem fuso (como o banco guarda)."""
    try:
        return (cert.not_valid_before_utc.replace(tzinfo=None),
                cert.not_valid_after_utc.replace(tzinfo=None))
    except AttributeError:  # cryptography < 42
        return cert.not_valid_before, cert.not_valid_after


def _gz_cnpj_legivel(digitos):
    d = _so_digitos(digitos)
    if len(d) != 14:
        return digitos or ""
    return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])


def gz_sign_documento_legivel(documento):
    """CPF "123.456.789-09" / CNPJ "12.345.678/0001-90" inteiros (27/10/2026, dono: no contrato,
    nos anexos e nas assinaturas, sem máscara). Outro formato: como veio."""
    digitos = "".join(c for c in str(documento or "") if c.isdigit())
    if len(digitos) == 11:
        return "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
    if len(digitos) == 14:
        return "%s.%s.%s/%s-%s" % (digitos[:2], digitos[2:5], digitos[5:8], digitos[8:12],
                                   digitos[12:])
    return (documento or "").strip()


def gz_sign_fone_legivel(numero):
    """+55 (48) 99952-9503 — o número como as pessoas o reconhecem.

    Só formata o que entende (DDI 55 com DDD, ou DDD sem DDI); o resto sai
    como foi gravado, sem perder dígito nenhum."""
    digitos = "".join(c for c in (numero or "") if c.isdigit())
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) in (12, 13):
        ddd, resto = digitos[2:4], digitos[4:]
        return "+55 (%s) %s-%s" % (ddd, resto[:-4], resto[-4:])
    return (numero or "").strip()
# Validade, tentativas e teto de códigos por link vêm das Configurações da
# Assinatura (`gz.sign.config`) desde 24/09/2026. O teto existe porque,
# sem ele, quem tivesse o link encaminhado pedia um código por minuto.


def _pyhanko_disponivel():
    try:
        from pyhanko.sign import signers  # noqa: F401
        return True
    except ImportError:
        return False


# ══════════════════════════════════════════════════════════════════════
# Certificado digital da empresa
# ══════════════════════════════════════════════════════════════════════
class ResCompanyCertificado(models.Model):
    _inherit = "res.company"

    gz_cert_arquivo = fields.Binary(
        string="Certificado (.pfx)", attachment=True,
        groups="base.group_system",
        help="Certificado e-CNPJ A1 da empresa, em arquivo .pfx ou .p12. "
             "Usado para selar os documentos assinados.")
    gz_cert_nome_arquivo = fields.Char(groups="base.group_system")
    gz_cert_senha = fields.Char(
        string="Senha do certificado", groups="base.group_system",
        help="Guardada para selar os documentos sem pedir a senha a cada "
             "vez. Visível só para o administrador.")
    gz_cert_estado = fields.Selection([
        ("nenhum", "Sem certificado"), ("valido", "Válido"),
        ("invalido", "Inválido"), ("vencido", "Vencido"),
    ], string="Situação", default="nenhum", readonly=True,
        help="Resultado da última validação. \"Inválido\": o motivo está na Mensagem (senha "
             "errada, certificado de outra empresa, e-CPF, sem CNPJ, ainda não vale).")
    gz_cert_titular = fields.Char(string="Titular", readonly=True,
                                  help="Nome no certificado.")
    gz_cert_validade = fields.Datetime(string="Válido até", readonly=True,
                                       help="Fim da validade do certificado.")
    gz_cert_mensagem = fields.Char(string="Mensagem", readonly=True,
                                   help="Detalhe da última validação.")
    # FE2 (19/10/2026, E1-5): o CNPJ lido do certificado na última validação — o selo só sai
    # quando ele é o CNPJ do cadastro. Situação, titular, validade, mensagem e CNPJ só mudam pela
    # validação (`write` recusa fora do `sudo`; trocar arquivo ou senha zera a situação).
    gz_cert_cnpj = fields.Char(
        string="CNPJ do certificado", readonly=True, copy=False,
        help="CNPJ do titular lido do certificado na última validação (e-CNPJ ICP-Brasil).")
    gz_cert_conferencia = fields.Char(
        string="Confere com o cadastro", compute="_compute_gz_cert_conferencia",
        help="O CNPJ do certificado é o do cadastro desta empresa?")
    # 19/10/2026 — o aviso de vencimento sai UMA vez por certificado: zerado quando um
    # certificado com outra validade é validado (como `vencimento_avisado_em` do link dos termos).
    gz_cert_vencimento_avisado_em = fields.Datetime(
        string="Vencimento avisado em", readonly=True, copy=False,
        groups="base.group_system",
        help="Quando o administrador recebeu a atividade de que este certificado vai vencer.")
    gz_cert_valido = fields.Boolean(
        string="Sela os documentos", compute="_compute_gz_cert_valido",
        help="Certificado validado e dentro da validade: os documentos desta empresa saem "
             "selados. Sem ele, saem sem selo — nunca com o certificado de outra empresa.")
    # `gz_tsa_url` (carimbo do tempo) mora em `gz_sign_carimbo.py` desde 20/11/2026, com o FreeTSA
    # como primeira opção.
    gz_pyhanko = fields.Boolean(
        compute="_compute_gz_pyhanko",
        help="A biblioteca de assinatura de PDF está instalada no servidor.")

    def _compute_gz_pyhanko(self):
        disponivel = _pyhanko_disponivel()
        for empresa in self:
            empresa.gz_pyhanko = disponivel

    @api.depends("gz_cert_estado", "gz_cert_validade", "gz_cert_cnpj", "vat")
    def _compute_gz_cert_valido(self):
        # Também depende do relógio (vencido não sela): campo não armazenado, recalculado a cada
        # leitura nova; as dependências só invalidam a leitura feita na mesma transação.
        for empresa in self:
            empresa.gz_cert_valido = empresa._gz_certificado_valido()

    @api.depends("gz_cert_cnpj", "vat")
    def _compute_gz_cert_conferencia(self):
        for empresa in self:
            empresa.gz_cert_conferencia = empresa._gz_cert_conferencia_texto()

    def _gz_cert_conferencia_texto(self):
        """"Certificado do CNPJ X — confere / não confere com o cadastro", ou "sem CNPJ
        reconhecível" (a pós-checagem e o log da migração usam o mesmo texto)."""
        self.ensure_one()
        empresa = self.sudo()
        if empresa.gz_cert_estado == "nenhum" and not empresa.gz_cert_cnpj:
            return ""
        if empresa.gz_cert_estado == "invalido" and not empresa.gz_cert_cnpj \
                and not empresa.gz_cert_validade:
            # FE3 (Ce2-B2): o arquivo nem abriu (a validação não leu titular, validade nem CNPJ) —
            # não é "sem CNPJ": é a senha (ou o arquivo).
            return self.env._("senha errada: o certificado não abriu com a senha guardada "
                              "(confira a senha e o arquivo)")
        if not empresa.gz_cert_cnpj:
            return self.env._("certificado sem CNPJ reconhecível")
        confere = empresa.gz_cert_cnpj == _so_digitos(empresa.vat)
        return self.env._("certificado do CNPJ %(c)s — %(r)s", c=_gz_cnpj_legivel(empresa.gz_cert_cnpj),
                          r=self.env._("confere com o cadastro") if confere
                          else self.env._("NÃO confere com o cadastro (%s)",
                                          _gz_cnpj_legivel(empresa.vat) or "-"))

    def _gz_certificado_valido(self):
        """O certificado DESTA empresa pode selar agora: validado ("Válido"), com arquivo, dentro
        da validade e do CNPJ do cadastro (FE2). Vencido não sela, mesmo com a situação ainda
        "Válido" (a rotina diária é que passa a "Vencido"; entre uma rodada e outra, vale a data).
        O selo confere tudo de novo no próprio arquivo (`_gz_selar`)."""
        self.ensure_one()
        empresa = self.sudo().with_context(bin_size=True)
        if empresa.gz_cert_estado != "valido" or not empresa.gz_cert_arquivo:
            return False
        cnpj = _so_digitos(empresa.vat)
        if len(cnpj) != 14 or empresa.gz_cert_cnpj != cnpj:
            return False
        return not (empresa.gz_cert_validade
                    and empresa.gz_cert_validade <= fields.Datetime.now())

    # ── a situação do certificado só muda pela validação (FE2, E1-4) ──
    _GZ_CERT_SITUACAO = {"gz_cert_estado", "gz_cert_titular", "gz_cert_validade",
                         "gz_cert_mensagem", "gz_cert_cnpj", "gz_cert_vencimento_avisado_em"}
    _GZ_CERT_ARQUIVO = {"gz_cert_arquivo", "gz_cert_senha"}

    def _gz_cert_situacao_so_pela_validacao(self, vals):
        if self._GZ_CERT_SITUACAO & set(vals) and not self.env.su:
            raise AccessError(_(
                "A situação do certificado digital (situação, titular, validade, CNPJ) é gravada "
                "só pela validação: envie o arquivo e use \"Validar certificado\"."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gz_cert_situacao_so_pela_validacao(vals)
        empresas = super().create(vals_list)
        if not self.env.su:
            # FE3b (E3-1): a situação que de fato ficou na empresa criada (o `default_` do contexto e
            # o `ir.default` entram depois da conferência do `vals`).
            for empresa in empresas.sudo():
                gravados = {c for c in self._GZ_CERT_SITUACAO if empresa[c]}
                if empresa.gz_cert_estado == "nenhum":
                    gravados.discard("gz_cert_estado")
                self._gz_cert_situacao_so_pela_validacao(gravados)
        return empresas

    def write(self, vals):
        self._gz_cert_situacao_so_pela_validacao(vals)
        if self._GZ_CERT_ARQUIVO & set(vals) and not self._GZ_CERT_SITUACAO & set(vals):
            # Arquivo ou senha novos: até validar de novo, não há certificado válido (antes, o
            # arquivo trocado herdava a situação e a validade do anterior e selava vencido).
            vals = dict(vals, gz_cert_estado="nenhum", gz_cert_titular=False,
                        gz_cert_validade=False, gz_cert_cnpj=False,
                        gz_cert_vencimento_avisado_em=False,
                        gz_cert_mensagem=_("Certificado ou senha novos: use \"Validar "
                                           "certificado\"."))
        return super().write(vals)

    def _gz_sign_fuso(self):
        self.ensure_one()
        try:
            return pytz.timezone(self.sudo().partner_id.tz or "America/Sao_Paulo")
        except pytz.UnknownTimeZoneError:  # pragma: no cover
            return pytz.timezone("America/Sao_Paulo")

    def _gz_sign_data_local(self, momento):
        """A data/hora UTC do banco no fuso da empresa (para "vence em dd/mm")."""
        self.ensure_one()
        return pytz.utc.localize(momento).astimezone(self._gz_sign_fuso())

    def action_gz_validar_certificado(self):
        """Abre o .pfx com a senha e guarda titular e validade.

        Botão da aba "Certificado Digital", que é só do administrador (`base.group_system`, o
        mesmo grupo dos campos do certificado). O resto roda em `sudo`; por isso a conferência
        vem ANTES (varredura de RPC da auditoria de 16/10/2026: o `call_kw` não confere acesso,
        e qualquer usuário logado validava o certificado de qualquer empresa)."""
        if not self.env.su and not self.env.user.has_group("base.group_system"):
            raise AccessError(_(
                "Só o administrador valida o certificado digital da empresa."))
        self.check_access("write")
        from cryptography.hazmat.primitives.serialization import pkcs12
        from cryptography.x509.oid import NameOID
        for empresa in self.sudo():
            if not empresa.gz_cert_arquivo:
                raise UserError(_("Envie o arquivo do certificado."))
            try:
                _chave, cert, _outros = pkcs12.load_key_and_certificates(
                    base64.b64decode(empresa.gz_cert_arquivo),
                    (empresa.gz_cert_senha or "").encode())
                if cert is None:
                    raise ValueError("sem certificado no arquivo")
            except Exception:  # noqa: BLE001 — senha errada ou arquivo ruim
                empresa.write({"gz_cert_estado": "invalido",
                               "gz_cert_mensagem": _(
                                   "Não abriu com esta senha — confira a "
                                   "senha e o arquivo."),
                               "gz_cert_titular": False,
                               "gz_cert_validade": False, "gz_cert_cnpj": False,
                               "gz_cert_vencimento_avisado_em": False})
                continue
            titular = ", ".join(
                a.value for a in cert.subject.get_attributes_for_oid(
                    NameOID.COMMON_NAME))
            inicio, fim = gz_sign_datas_do_certificado(cert)
            cnpj_cert = gz_sign_cnpj_do_certificado(cert)
            # 19/10/2026: o certificado tem de ser DESTA empresa; FE2 (E1-5): regra fechada —
            # CNPJ de 14 dígitos no cadastro e o MESMO CNPJ no certificado (e-CPF ou certificado
            # sem CNPJ reconhecível não servem).
            motivo = gz_sign_conferir_certificado(cert, empresa.vat, empresa.name, self.env)
            if motivo:
                empresa.write({
                    "gz_cert_estado": "invalido", "gz_cert_mensagem": motivo,
                    "gz_cert_titular": titular or False, "gz_cert_validade": fim,
                    "gz_cert_cnpj": cnpj_cert or False,
                    "gz_cert_vencimento_avisado_em": False})
                continue
            agora = fields.Datetime.now()
            vencido = fim < agora
            valores = {
                "gz_cert_estado": "vencido" if vencido else "valido",
                "gz_cert_titular": titular,
                "gz_cert_validade": fim,
                "gz_cert_cnpj": cnpj_cert,
                "gz_cert_mensagem": _("Vencido — envie o certificado novo.")
                if vencido else _("Certificado aberto com sucesso."),
            }
            if not vencido and inicio > agora:
                valores.update(gz_cert_estado="invalido", gz_cert_mensagem=self.env._(
                    "O certificado só começa a valer em %s.",
                    empresa._gz_sign_data_local(inicio).strftime("%d/%m/%Y %H:%M")))
            if fim != empresa.gz_cert_validade:
                valores["gz_cert_vencimento_avisado_em"] = False   # certificado novo: novo aviso
            empresa.write(valores)
            if valores["gz_cert_estado"] == "valido":
                empresa._gz_fechar_avisos_certificado()
        return True

    def _gz_empresa_do_selo(self):
        """A empresa cujo certificado sela o PDF desta: a PRÓPRIA, com certificado válido —
        senão, nenhuma.

        19/10/2026 (pedido do dono): "quem assina pela empresa é individual de cada empresa".
        Até a 19.0.6.13.0, sem certificado próprio valia o de outra empresa com a mesma raiz de
        CNPJ (decisão de 28/09/2026): os termos de MFU e IMB saíam selados com o e-CNPJ da FOR.
        Filial sem certificado sai sem selo, como as empresas de outra raiz."""
        self.ensure_one()
        return self if self._gz_certificado_valido() else self.browse()

    def _gz_selo_impedimento(self):
        """Por que os documentos desta empresa sairiam sem selo agora: `(tipo, texto)`, ou
        `("", "")` quando nada impede. Tipos: `sem_certificado` (nenhum, inválido ou vencido) e
        `biblioteca` (pyHanko ausente no servidor)."""
        self.ensure_one()
        empresa = self.sudo()
        if not empresa._gz_empresa_do_selo():
            caminho = self.env._("Empresas › %(e)s › Certificado Digital", e=empresa.name)
            vencido = ""
            if empresa.gz_cert_estado in ("valido", "vencido") and empresa.gz_cert_validade \
                    and empresa.gz_cert_validade <= fields.Datetime.now():
                vencido = self.env._(
                    " (o certificado venceu em %s)",
                    empresa._gz_sign_data_local(empresa.gz_cert_validade).strftime("%d/%m/%Y"))
            return "sem_certificado", self.env._(
                "Sem selo digital: %(e)s não tem certificado válido%(v)s — %(c)s.",
                e=empresa.name, v=vencido, c=caminho)
        if not _pyhanko_disponivel():
            return "biblioteca", self.env._(
                "Sem selo digital: a biblioteca de assinatura de PDF (pyHanko) não está "
                "instalada no servidor.")
        return "", ""

    @api.private
    def gz_selar_pdf(self, pdf, motivo):
        """PDF selado (PAdES) com o certificado da empresa, ou o original: `(pdf, selado)`.

        Nunca levanta: selo é reforço; falhar aqui não pode impedir o
        documento assinado de existir.

        **Privado (varredura de RPC da auditoria de 16/10/2026).** Roda em `sudo` e devolve
        QUALQUER PDF recebido selado com o e-CNPJ da empresa: público, era um carimbo de
        autenticidade à disposição de qualquer usuário logado, até o portal. Quem chama é só
        Python (`_gz_selar`, que também diz por que não selou).
        """
        pdf, selado, _impedimento = self._gz_selar(pdf, motivo)
        return pdf, selado

    def _gz_selar(self, pdf, motivo):
        """`(pdf, selado, (tipo, texto))` — o selo com o certificado DESTA empresa e, sem selo,
        o porquê (`_gz_selo_impedimento`; mais `outra_empresa`, quando o certificado guardado é
        de outro CNPJ, e `falha`). Selado sem o carimbo do tempo configurado: `selado` verdadeiro
        e o tipo `sem_carimbo`, com o texto da nota (20/11/2026). Nunca levanta."""
        self.ensure_one()
        empresa = self.sudo()
        impedimento = empresa._gz_selo_impedimento()
        if impedimento[0]:
            return pdf, False, impedimento
        from cryptography.hazmat.primitives.serialization import pkcs12
        from pyhanko.pdf_utils.incremental_writer import (
            IncrementalPdfFileWriter)
        from pyhanko.sign import signers
        # FN6: `gz_sign_isolado` — erro (inclusive de banco) desfaz só o selo; concorrência sobe.
        with gz_sign_isolado(self.env.cr, _logger, "GZ Sign: falha ao selar o PDF de %s",
                             empresa.name):
            dados = base64.b64decode(empresa.gz_cert_arquivo)
            senha = (empresa.gz_cert_senha or "").encode()
            # Conferência na hora do selo, não só na validação: o arquivo guardado pode ter
            # sido validado antes desta regra (19/10/2026).
            _chave, cert, _outros = pkcs12.load_key_and_certificates(dados, senha)
            caminho = self.env._("Empresas › %s › Certificado Digital", empresa.name)
            # FE2 (E1-5): regra fechada, conferida no PRÓPRIO arquivo — o mesmo CNPJ do cadastro.
            motivo = gz_sign_conferir_certificado(cert, empresa.vat, empresa.name, self.env)
            if motivo:
                cnpj_cert = gz_sign_cnpj_do_certificado(cert)
                if cnpj_cert:
                    texto = self.env._(
                        "Sem selo digital: o certificado guardado em %(e)s é do CNPJ %(cert)s, "
                        "não do CNPJ da empresa (%(cnpj)s) — %(c)s.", e=empresa.name,
                        cert=_gz_cnpj_legivel(cnpj_cert),
                        cnpj=_gz_cnpj_legivel(empresa.vat) or "-", c=caminho)
                else:
                    texto = self.env._(
                        "Sem selo digital: o certificado guardado em %(e)s não é um e-CNPJ da "
                        "empresa (certificado sem CNPJ de empresa) — %(c)s.", e=empresa.name,
                        c=caminho)
                return pdf, False, ("outra_empresa", texto)
            # FE2 (E1-4): a validade lida do PRÓPRIO certificado, não só a gravada no banco.
            inicio, fim = gz_sign_datas_do_certificado(cert)
            agora = fields.Datetime.now()
            if fim <= agora or inicio > agora:
                return pdf, False, ("sem_certificado", self.env._(
                    "Sem selo digital: %(e)s não tem certificado válido (o certificado guardado "
                    "%(q)s) — %(c)s.", e=empresa.name, c=caminho,
                    q=(self.env._("venceu em %s", empresa._gz_sign_data_local(fim).strftime(
                        "%d/%m/%Y")) if fim <= agora else self.env._(
                        "só vale a partir de %s", empresa._gz_sign_data_local(inicio).strftime(
                            "%d/%m/%Y")))))
            with tempfile.NamedTemporaryFile(suffix=".pfx") as arquivo:
                arquivo.write(dados)
                arquivo.flush()
                assinador = signers.SimpleSigner.load_pkcs12(
                    arquivo.name, passphrase=senha)
            meta = signers.PdfSignatureMetadata(
                field_name="SeloEmpresa", reason=motivo,
                location=empresa.city or "", md_algorithm="sha256")
            # 20/11/2026: o carimbo do tempo (FreeTSA por padrão) — tentativas, ritmo, disjuntor e,
            # sem ele, o selo assim mesmo, com o aviso `sem_carimbo` (selado=True: quem chama
            # registra a nota; ver `gz_sign_carimbo.py`).
            saida, aviso = empresa._gz_tsa_assinar(lambda carimbo: signers.sign_pdf(
                IncrementalPdfFileWriter(io.BytesIO(pdf)), meta,
                signer=assinador, timestamper=carimbo))
            return saida.getvalue(), True, (("sem_carimbo", aviso) if aviso else ("", ""))
        return pdf, False, ("falha", self.env._(
            "Sem selo digital: o certificado de %s não selou o documento (o erro ficou no "
            "registro do servidor).", empresa.name))

    # ── avisos ao administrador (19/10/2026) ─────────────────────────
    # `res.company` não tem atividades (não herda `mail.activity.mixin`): os avisos são
    # atividades "A fazer" do administrador SEM documento ("Outras atividades" no relógio do
    # Odoo 19), com o caminho da aba no texto. Sem duplicar, como `_gz_avisar_limite` dos termos.
    def _gz_atividade_admin(self, resumo, nota, desde=None, conferir_resumo=True):
        """Uma atividade "A fazer" ao administrador, se ainda não houver uma com o mesmo resumo
        (desde `desde`, quando dado — inclusive as já concluídas que o Odoo guarda).
        `conferir_resumo=False`: quem chama já tem a própria chave de duplicidade (o aviso de
        vencimento: empresa + validade do certificado, FE2/E1-6)."""
        tipo = self.env.ref("mail.mail_activity_data_todo")
        admin = self.env.ref("base.user_admin")
        Atividade = self.env["mail.activity"].sudo().with_context(active_test=False)
        dominio = [("res_model_id", "=", False), ("activity_type_id", "=", tipo.id),
                   ("user_id", "=", admin.id), ("summary", "=", resumo)]
        if desde:
            dominio.append(("create_date", ">=", desde))
        if conferir_resumo and Atividade.search_count(dominio, limit=1):
            return False
        Atividade.with_context(active_test=True).create({
            "activity_type_id": tipo.id, "user_id": admin.id, "summary": resumo,
            "note": nota, "date_deadline": fields.Date.context_today(self),
        })
        return True

    def _gz_resumo_sem_selo(self):
        self.ensure_one()
        return self.env._("Sem selo digital: %s não tem certificado válido", self.sudo().name)

    def _gz_avisar_sem_selo(self, pedido):
        """UMA atividade por empresa por dia ao administrador: os documentos desta empresa
        estão saindo sem selo porque ela não tem certificado válido."""
        self.ensure_one()
        empresa = self.sudo()
        return self._gz_atividade_admin(
            self._gz_resumo_sem_selo(),
            self.env._(
                "Os documentos assinados de %(e)s estão saindo sem o selo digital (hoje, o "
                "primeiro foi o pedido %(p)s): a empresa não tem certificado válido. Cada "
                "empresa sela só com o próprio certificado — nunca com o de outra. Envie o "
                "e-CNPJ A1 desta empresa e use \"Validar certificado\" em Empresas › %(e)s › "
                "Certificado Digital. Os documentos já assinados não mudam.",
                e=empresa.name, p=pedido.name or ""),
            desde=self.env.cr.now() - timedelta(days=1))

    @api.model
    def _gz_avisar_sem_biblioteca(self, pedido):
        """FE2 (decisão 8): sem o pyHanko, NENHUM documento é selado — UMA atividade por dia ao
        administrador, além da nota em cada pedido."""
        return self._gz_atividade_admin(
            self.env._("Selo digital desligado: o servidor não tem a biblioteca do selo"),
            self.env._(
                "O servidor não tem a biblioteca do selo digital (pyHanko): nenhum documento "
                "assinado é selado, em nenhuma empresa (hoje, o primeiro foi o pedido %s). Peça a "
                "instalação no servidor (pip install pyhanko no ambiente do Odoo) e reinicie.",
                pedido.name or ""),
            desde=self.env.cr.now() - timedelta(days=1))

    def _gz_fechar_avisos_certificado(self):
        """Certificado novo validado: as atividades "sem selo" e "vence em" desta empresa saem
        da lista do administrador (concluídas)."""
        tipo = self.env.ref("mail.mail_activity_data_todo")
        for empresa in self.sudo():
            avisos = self.env["mail.activity"].sudo().search([
                ("res_model_id", "=", False), ("activity_type_id", "=", tipo.id),
                "|", ("summary", "=", empresa._gz_resumo_sem_selo()),
                ("summary", "=like", self.env._(
                    "O certificado digital de %s vence em ", empresa.name).replace(
                        "%", "\\%").replace("_", "\\_") + "%")])
            if avisos:
                avisos.action_feedback(feedback=self.env._(
                    "Certificado validado: válido até %s.",
                    empresa._gz_sign_data_local(empresa.gz_cert_validade).strftime("%d/%m/%Y")))

    @api.model
    def _cron_gz_cert_vencimento(self, limite=AVISO_CERTIFICADO_POR_RODADA):
        """Rotina "Assinatura: aviso de vencimento do certificado digital", diária.

        Empresa ativa com certificado "Válido": a até 30 dias do fim da validade, UMA atividade
        ao administrador ("O certificado digital de <empresa> vence em dd/mm — renove e envie o
        novo"); vencido, a situação passa a "Vencido". No máximo `limite` empresas por rodada
        (as mais perto de vencer primeiro), cada uma isolada por savepoint."""
        agora = fields.Datetime.now()
        empresas = self.sudo().search([
            ("gz_cert_estado", "=", "valido"), ("gz_cert_validade", "!=", False),
            ("gz_cert_validade", "<=", agora + timedelta(days=AVISO_CERTIFICADO_DIAS)),
            "|", ("gz_cert_validade", "<=", agora),
            ("gz_cert_vencimento_avisado_em", "=", False),
        ], order="gz_cert_validade, id", limit=limite)
        feitos = 0
        for empresa in empresas:
            try:
                with self.env.cr.savepoint():
                    if empresa.gz_cert_validade <= agora:
                        empresa.write({
                            "gz_cert_estado": "vencido",
                            "gz_cert_mensagem": self.env._(
                                "Venceu em %s — envie o certificado novo.",
                                empresa._gz_sign_data_local(empresa.gz_cert_validade).strftime(
                                    "%d/%m/%Y"))})
                    else:
                        empresa._gz_avisar_vencimento_certificado()
                    feitos += 1
            except Exception:  # noqa: BLE001 — isolado pelo savepoint; volta na próxima rodada
                _logger.exception("GZ Sign: aviso de vencimento do certificado de %s falhou",
                                  empresa.id)
        return feitos

    def _gz_avisar_vencimento_certificado(self):
        self.ensure_one()
        empresa = self.sudo()
        vence = empresa._gz_sign_data_local(empresa.gz_cert_validade)
        # FE2 (E1-6): a chave de duplicidade é a empresa + a validade deste certificado
        # (`gz_cert_vencimento_avisado_em`, zerado quando a validade muda) — não o texto: o aviso
        # de um ano antes, concluído e guardado, com o mesmo dd/mm, apagava o deste ano.
        self._gz_atividade_admin(
            self.env._("O certificado digital de %(e)s vence em %(d)s — renove e envie o novo",
                       e=empresa.name, d=vence.strftime("%d/%m/%Y")),
            self.env._(
                "O certificado digital (e-CNPJ A1) de %(e)s%(t)s vale até %(d)s às %(h)s. Depois "
                "disso, os documentos assinados desta empresa saem sem o selo digital. Renove o "
                "certificado e envie o arquivo novo em Empresas › %(e)s › Certificado Digital "
                "(\"Validar certificado\").",
                e=empresa.name,
                t=(" — %s" % empresa.gz_cert_titular) if empresa.gz_cert_titular else "",
                d=vence.strftime("%d/%m/%Y"), h=vence.strftime("%H:%M")),
            conferir_resumo=False)
        empresa.gz_cert_vencimento_avisado_em = fields.Datetime.now()
        return True


# ══════════════════════════════════════════════════════════════════════
# Pedido: opções de envio, verificação pública, selo
# ══════════════════════════════════════════════════════════════════════
class GzSignRequestSeguranca(models.Model):
    _inherit = "gz.sign.request"

    exigir_codigo = fields.Boolean(
        string="Exigir código de confirmação", copy=False,
        default=lambda s: s.env["gz.sign.config"].gz_ler()["codigo_exigir"],
        help="Guardado no pedido quando ele nasce, a partir das "
             "Configurações da Assinatura: um pedido em andamento não muda "
             "de regra no meio.")
    gz_whatsapp_disponivel = fields.Boolean(
        compute="_compute_gz_whatsapp_disponivel",
        help="O WhatsApp da empresa está instalado e configurado.")
    codigo_verificacao = fields.Char(
        string="Código de verificação", readonly=True, copy=False,
        index=True,
        help="Qualquer pessoa confere a autenticidade do documento em "
             "/gz/verificar/<código> — o mesmo endereço do QR no PDF.")
    documento_assinado_hash = fields.Char(
        string="Impressão digital do PDF final", readonly=True, copy=False,
        help="SHA-256 do PDF final (com selo, quando houver). Confere que "
             "a cópia em mãos é a emitida.")
    selado = fields.Boolean(
        string="Selado com certificado", readonly=True, copy=False,
        help="O PDF final recebeu o selo digital da empresa.")

    # ── a empresa do pedido (FE2, E1-1) ──────────────────────────────
    def _gz_empresa_do_documento(self):
        """A empresa do documento de origem (o gancho `_gz_sign_empresa()` da origem ou o
        `company_id` dela) — vazio sem origem ou sem empresa nela. Nunca a empresa ativa."""
        self.ensure_one()
        origem = self._gz_origem()
        if origem is None:
            return self.env["res.company"]
        return self.env["gz.sign.servico"]._gz_empresa_da_origem(origem, ativa=False)

    def _gz_empresa_permitida(self, empresa):
        """Criar ou mudar o pedido para `empresa` só quem é dela (fora do `sudo`)."""
        if self.env.su or not empresa or empresa in self.env.user.company_ids:
            return
        raise AccessError(_(
            "Você não é da empresa %s: o pedido de assinatura não pode ser dela.") % empresa.name)

    @api.model_create_multi
    def create(self, vals_list):
        Empresa = self.env["res.company"]
        for vals in vals_list:
            self._gz_empresa_permitida(Empresa.browse(vals.get("company_id")).exists()
                                       or self.env.company)
        pedidos = super().create(vals_list)
        if not self.env.su:
            # FE3b (E3-1): a empresa que de fato ficou no pedido (`default_company_id` do contexto
            # e `ir.default` entram depois da conferência do `vals`).
            for empresa in pedidos.sudo().mapped("company_id"):
                self._gz_empresa_permitida(empresa)
        return pedidos

    def write(self, vals):
        """A empresa do pedido não muda depois do rascunho — nem em `sudo` (o selo é o
        certificado dela); em rascunho, só para uma empresa de quem grava (FE2, E1-1)."""
        if "company_id" in vals:
            nova = self.env["res.company"].browse(vals["company_id"] or [])
            mudam = self.filtered(lambda p: p.company_id != nova)
            enviados = mudam.filtered(lambda p: p.state != "rascunho")
            if enviados:
                raise UserError(_(
                    "A empresa do pedido %s não muda depois do envio: o selo digital é o "
                    "certificado da empresa do documento. Cancele o pedido e crie outro na "
                    "empresa certa.") % enviados[0].name)
            if mudam:
                self._gz_empresa_permitida(nova)
        resultado = super().write(vals)
        if "company_id" in vals and not self.env.su:
            self.check_access("write")         # a regra de empresa vale também DEPOIS
        return resultado

    def _compute_gz_whatsapp_disponivel(self):
        disponivel = self._gz_whatsapp_configurado()
        for pedido in self:
            pedido.gz_whatsapp_disponivel = disponivel

    @api.model
    def _gz_whatsapp_configurado(self):
        instalado = self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "whatsapp_mkt"), ("state", "=", "installed")])
        if not instalado:
            return False
        icp = self.env["ir.config_parameter"].sudo()
        if icp.get_param("wl.provider_type", "evolution") == "meta":
            return bool(icp.get_param("wl.meta_access_token")
                        and icp.get_param("wl.meta_phone_number_id"))
        return bool(icp.get_param("wl.evolution_url")
                    and icp.get_param("wl.evolution_key")
                    and icp.get_param("wl.evolution_instance"))

    def _gz_garantir_codigo_verificacao(self):
        # Pedidos enviados antes desta versão não têm código: ganham no
        # reenvio ou na conclusão, para o QR do PDF nunca sair vazio.
        for pedido in self.filtered(lambda p: not p.codigo_verificacao):
            pedido.sudo().codigo_verificacao = secrets.token_urlsafe(9)

    MOTIVOS_WHATSAPP = {
        "opted_out": "o número pediu para não receber mensagens",
        "rate_limited": "limite de envios da hora atingido — reenvie depois",
        "skipped_test": "WhatsApp em modo teste, sem número de teste",
        "failed": "o provedor recusou o envio",
        "restrito": "WhatsApp em modo restrito — só o código e os envios manuais saem "
                    "(o e-mail segue normal)",
    }

    @api.model
    def _gz_whatsapp_enviar(self, telefone, texto, origem, motivos=None, classificado=None):
        """Envia pelo WhatsApp. True se saiu; o motivo de cada falha vai
        para `motivos`. `origem` é a etiqueta do envio (`gz_sign_link`,
        `gz_sign_codigo`, `gz_sign_cancelado`), que vai como `source`.

        **Gancho da origem (15/10/2026).** Chamado num pedido (um registro)
        cuja origem tem `_gz_sign_whatsapp(pedido, texto, origem) ->
        (texto, finalidade)`: sai o texto devolvido, com a finalidade
        devolvida — é como o autoatendimento põe o rodapé da unidade e
        marca "processo" (o opt-out de divulgação não barra o código de um
        termo que a pessoa está assinando). `finalidade` só vai ao
        `send_text_safe` quando difere de "geral": sem o gancho, a chamada
        é a de sempre.

        FW2: `classificado` (dict) recebe o resultado classificado do envio
        (`gz.sign.codigo.canal._gz_whatsapp_classificar`: ok, motivo — o
        WhatsApp indisponível pelo disjuntor, o número sem WhatsApp…), que o
        código usa para o aviso da tela e a evidência.
        """
        Canal = self.env["gz.sign.codigo.canal"]

        def falhou(motivo, bruto=None):
            if motivos is not None:
                motivos.append(motivo)
            if classificado is not None:
                classificado.update(bruto or {"ok": False, "motivo": "outro", "erro": motivo})
            return False
        if not self._gz_whatsapp_configurado():
            return falhou(_("WhatsApp não configurado"),
                          {"ok": False, "motivo": "nao_configurado", "erro": ""})
        finalidade = "geral"
        # FE3 (E2-1): só o pedido DA origem leva o texto e a finalidade dela ("processo" passa
        # pelo opt-out de divulgação); o avulso que só aponta para ela sai como avulso.
        registro = self._gz_origem_reconhecida() if len(self) == 1 else None
        if registro is not None and hasattr(registro, "_gz_sign_whatsapp"):
            # Fora do `try`: erro no gancho é defeito da origem e aparece,
            # não vira "WhatsApp não enviado" com a transação suja.
            texto, finalidade = registro._gz_sign_whatsapp(self, texto, origem)
            finalidade = finalidade or "geral"
        extra = {"finalidade": finalidade} if finalidade != "geral" else {}
        if origem == "gz_sign_codigo":
            # FW1: o código de confirmação da assinatura sai também no modo restrito. O envio
            # manual (o "Enviar"/"Reenviar" da tela) chega marcado pelo contexto do botão.
            extra["codigo"] = True
        # FN6: `gz_sign_isolado` — o envio que falha (inclusive por erro de banco no orçamento ou
        # no registro do provedor) desfaz só ele: outro canal pode ter ido e o pedido de código
        # segue. Concorrência sobe (no `send_text_safe` ela só acontece antes do envio, no
        # orçamento — o Odoo repete sem mensagem dobrada).
        resultado = {}
        with gz_sign_isolado(self.env.cr, _logger, "GZ Sign: envio por WhatsApp falhou (%s)",
                             origem) as isolado:
            from odoo.addons.whatsapp_mkt.models.wl_provider import (
                send_text_safe)
            resultado = send_text_safe(self.env, telefone, texto,
                                       source=origem, **extra) or {}
        if isolado.erro is not None:
            resultado = {"status": "failed", "error": str(isolado.erro)[:160]}
            return falhou(str(isolado.erro)[:160], Canal._gz_whatsapp_classificar(resultado))
        if resultado.get("status") == "sent":
            if resultado.get("test_mode") and motivos is not None:
                motivos.append("__modo_teste__")
            if classificado is not None:
                classificado.update(Canal._gz_whatsapp_classificar(resultado))
            return True
        motivo = _(self.MOTIVOS_WHATSAPP.get(
            resultado.get("status"), resultado.get("status") or "sem resposta"))
        if resultado.get("error"):
            motivo = "%s (%s)" % (motivo, resultado["error"])
        return falhou(motivo, Canal._gz_whatsapp_classificar(resultado))

    def action_enviar(self):
        # Botão: acesso conferido antes do `sudo` de `_gz_garantir_codigo_verificacao`
        # (varredura da auditoria de 16/10/2026).
        self.check_access("write")
        # Código exigido e signatário sem canal para recebê-lo: ele ficaria
        # sem conseguir assinar e só descobriria na hora. Melhor avisar
        # agora, a quem monta o pedido.
        cfg = self.env["gz.sign.config"].gz_ler()
        whatsapp = self._gz_whatsapp_configurado()
        for pedido in self:
            quem_assina = pedido.signatario_ids.filtered(
                lambda s: s.funcao != "copia")
            sem_link = quem_assina.filtered(
                lambda s: not (cfg["link_email"] and s.email)
                and not (cfg["link_whatsapp"] and whatsapp and s.telefone))
            if sem_link:
                raise UserError(_(
                    "Não há como entregar o link a %s pelos canais ligados "
                    "nas Configurações da Assinatura. Cadastre o e-mail ou o "
                    "telefone correspondente, ou ligue outro canal."
                ) % ", ".join(sem_link.mapped("nome")))
            if pedido.exigir_codigo:
                # FW2: o código vai SEMPRE pelos dois canais que a pessoa tem (e-mail e
                # WhatsApp); sem nenhum dos dois, ela não conseguiria assinar.
                sem_codigo = quem_assina.filtered(
                    lambda s: not s.email and not (whatsapp and s.telefone))
                if sem_codigo:
                    raise UserError(_(
                        "O código de confirmação está ligado, mas %s não tem "
                        "como recebê-lo: cadastre o e-mail ou o celular com "
                        "WhatsApp."
                    ) % ", ".join(sem_codigo.mapped("nome")))
        self._gz_garantir_codigo_verificacao()
        return super().action_enviar()

    def action_reenviar(self):
        self.check_access("write")       # antes do `sudo` abaixo e dos links novos
        self._gz_garantir_codigo_verificacao()
        return super().action_reenviar()

    def gz_url_verificacao(self):
        self.ensure_one()
        return "%s/gz/verificar/%s" % (self.get_base_url(),
                                       self.codigo_verificacao or "")

    def _gz_montar_documento_assinado(self):
        """PDF final selado com o certificado DA EMPRESA DO PEDIDO (19/10/2026).

        Sem selo, o documento sai assim mesmo — nunca trava a assinatura nem o autoatendimento
        — e fica registrado o porquê: nota no pedido e, quando falta certificado válido, uma
        atividade por empresa por dia ao administrador."""
        self._gz_garantir_codigo_verificacao()
        # 27/10/2026 (dono): o comprovante descreve a assinatura digital da empresa — só quando o
        # selo VAI sair; se falhar mesmo assim, o PDF é refeito sem o bloco (abaixo).
        empresa_doc = self._gz_empresa_do_documento()
        previsto = bool(self.company_id) and not (empresa_doc and empresa_doc != self.company_id) \
            and not self.company_id._gz_selo_impedimento()[0]
        resultado = super(GzSignRequestSeguranca, self.with_context(
            gz_sign_selo_previsto=previsto))._gz_montar_documento_assinado()
        if self.documento_assinado:
            pdf = base64.b64decode(self.documento_assinado)
            selado, impedimento = False, ("", "")
            # FE2 (E1-1): o selo é da empresa DO DOCUMENTO. Origem com empresa (contrato, termo,
            # vínculo, funcionário) diferente da do pedido → sem selo (a empresa do pedido podia
            # ser trocada depois do envio e selar um PDF qualquer com o e-CNPJ de outra empresa).
            if self.company_id and empresa_doc and empresa_doc != self.company_id:
                impedimento = ("empresa_divergente", _(
                    "Sem selo digital: a empresa do pedido (%(p)s) não é a do documento (%(d)s) "
                    "— o documento não foi selado.") % {
                    "p": self.company_id.name, "d": empresa_doc.name})
            elif self.company_id:
                pdf, selado, impedimento = self.company_id._gz_selar(
                    pdf, _("Documento %s assinado eletronicamente") %
                    (self.name or ""))
            if previsto and not selado:
                # o selo previsto falhou: o comprovante não pode dizer que a empresa assinou
                resultado = super(GzSignRequestSeguranca, self.with_context(
                    gz_sign_selo_previsto=False))._gz_montar_documento_assinado()
                pdf = base64.b64decode(self.documento_assinado)
            # 20/11/2026: o instante e a autoridade do carimbo do tempo, lidos do PRÓPRIO PDF
            # selado (o que a verificação pública mostra é o que está no arquivo).
            carimbo_em, carimbo_por = gz_sign_carimbo_do_pdf(pdf) if selado else (False, "")
            self.sudo().write({
                "documento_assinado": base64.b64encode(pdf),
                "documento_assinado_hash": hashlib.sha256(pdf).hexdigest(),
                "selado": selado,
                "carimbo_tempo_em": carimbo_em,
                "carimbo_tempo_servidor": carimbo_por or False,
            })
            if self.company_id and (not selado or impedimento[0] == "sem_carimbo"):
                self._gz_registrar_sem_selo(*impedimento)
        return resultado

    def _gz_linhas_selo_empresa(self):
        """[(texto, negrito)] do bloco "Assinatura digital da empresa" do comprovante (27/10/2026,
        dono): a razão social e o CNPJ lidos do CERTIFICADO, a validade, quando e como conferir."""
        self.ensure_one()
        empresa = self.company_id.sudo()
        titular = re.sub(r":\d{11,14}$", "", (empresa.gz_cert_titular or "").strip()) \
            or empresa.name or ""
        cnpj = "".join(c for c in (empresa.gz_cert_cnpj or empresa.vat or "") if c.isdigit())
        if len(cnpj) == 14:
            cnpj = "%s.%s.%s/%s-%s" % (cnpj[:2], cnpj[2:5], cnpj[5:8], cnpj[8:12], cnpj[12:])
        linhas = [("%s · CNPJ %s" % (titular, cnpj) if cnpj else titular, True)]
        validade = ""
        if empresa.gz_cert_validade:
            validade = _(", válido até %s") % empresa._gz_sign_data_local(
                empresa.gz_cert_validade).strftime("%d/%m/%Y")
        linhas.append((_("Certificado digital e-CNPJ A1, padrão ICP-Brasil%s") % validade, False))
        linhas.append((_("Assinado digitalmente em %s, no fechamento deste documento, depois da "
                         "última assinatura acima.") % self.gz_hora_local(fields.Datetime.now()),
                       False))
        linhas.append((_("Qualquer alteração no arquivo invalida esta assinatura. Para conferir, "
                         "abra o PDF num leitor que mostre assinaturas (Adobe Reader, por exemplo) "
                         "ou valide em validar.iti.gov.br."), False))
        return linhas

    def _gz_registrar_sem_selo(self, tipo, texto):
        """Nota no pedido com o porquê do documento sem selo; certificado ausente, inválido,
        vencido ou de outro CNPJ também vira o aviso diário ao administrador. Isolado: aviso
        que falha não desfaz a conclusão (o documento assinado vale)."""
        self.ensure_one()
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: aviso de documento sem selo falhou no pedido %s", self.name):
            if texto:
                self.sudo().message_post(body=texto, subtype_xmlid="mail.mt_note")
            if tipo in ("sem_certificado", "outra_empresa"):
                self.company_id._gz_avisar_sem_selo(self)
            elif tipo == "biblioteca":
                self.env["res.company"]._gz_avisar_sem_biblioteca(self)
            elif tipo == "empresa_divergente":
                self.company_id._gz_atividade_admin(
                    _("Sem selo digital: pedido %s com empresa diferente da do documento")
                    % (self.name or ""), texto,
                    desde=self.env.cr.now() - timedelta(days=1))


# ══════════════════════════════════════════════════════════════════════
# Signatário: código de confirmação e contexto
# ══════════════════════════════════════════════════════════════════════
class GzSignSignerSeguranca(models.Model):
    _inherit = "gz.sign.signer"

    codigo_hash = fields.Char(readonly=True, copy=False,
                              groups="base.group_system")
    codigo_validade = fields.Datetime(readonly=True, copy=False,
                                      groups="base.group_system")
    codigo_tentativas = fields.Integer(readonly=True, copy=False,
                                       groups="base.group_system")
    codigo_enviado_em = fields.Datetime(
        readonly=True, copy=False, help="Último envio do código.")
    codigo_envios = fields.Integer(
        readonly=True, copy=False,
        help="Códigos enviados para o link atual (teto por segurança).")
    # Obra 0811 (Q12, prova honesta): o rótulo diz o que aconteceu. Com o MESMO código pelos dois
    # canais, digitá-lo prova um deles, não os dois — "Identidade confirmada por WhatsApp e e-mail"
    # afirmava mais do que houve.
    codigo_confirmado = fields.Char(
        string="Código digitado — enviado por", readonly=True, copy=False,
        help="Por onde saiu o código que o signatário digitou (aceito pelo provedor).")
    # Para ONDE o código foi (06/10/2026). Gravado no ENVIO, pelo canal que
    # de fato saiu — e não deduzido depois do cadastro: o telefone do
    # signatário pode ser trocado entre o envio e a assinatura, e a
    # configuração dos canais também. No acerto, o destino do código que
    # foi digitado vira evidência (`confirmado_*`) e entra na trilha e no
    # PDF assinado: quem assinou provou ter o aparelho deste número.
    codigo_enviado_telefone = fields.Char(
        readonly=True, copy=False,
        help="Telefone para o qual o último código saiu por WhatsApp.")
    codigo_enviado_email = fields.Char(
        readonly=True, copy=False,
        help="E-mail para o qual o último código saiu.")
    confirmado_telefone = fields.Char(
        string="WhatsApp para onde o código foi", readonly=True, copy=False,
        help="Número para onde saiu, por WhatsApp (aceito pelo provedor), o código digitado na "
             "assinatura.")
    confirmado_email = fields.Char(
        string="E-mail para onde o código foi", readonly=True, copy=False,
        help="E-mail para onde saiu (aceito pelo servidor de e-mail) o código digitado na "
             "assinatura.")
    # Obra 0811 (Q12): a assinatura feita com o texto de prova novo. Gravado pelo fluxo no acerto
    # do código (e na autenticação prévia); a assinatura de antes fica sem ele e mantém o texto da
    # época — no PDF e na trilha já gravados e na verificação pública.
    prova_envio = fields.Boolean(
        string="Prova pelo envio do código", readonly=True, copy=False,
        help="A prova diz para onde o código foi enviado e que o signatário o digitou. Com o "
             "código pelos dois canais, não afirma que cada canal confirmou a identidade. "
             "Assinaturas anteriores (sem esta marca) mantêm o texto da época.")
    # FW2 (22/10/2026): o resultado de CADA canal do último código (celular e e-mail mascarados)
    # e, na assinatura, o do código digitado — vai para a trilha e para o comprovante do PDF.
    codigo_canais = fields.Char(
        string="Último código: envio", readonly=True, copy=False,
        help="Como saiu o último código: o WhatsApp aceito (ou não) pelo provedor e o e-mail "
             "aceito (ou não) pelo servidor de e-mail.")
    confirmado_canais = fields.Char(
        string="Envio do código digitado", readonly=True, copy=False,
        help="Os canais do código digitado na assinatura e o resultado de cada envio.")
    user_agent = fields.Char(string="Navegador", readonly=True, copy=False,
                             help="Navegador e sistema usados na assinatura.")
    aberto_em = fields.Datetime(string="Abriu o link em", readonly=True,
                                copy=False, help="Primeira abertura do link.")
    documento_aberto = fields.Boolean(
        string="Abriu o documento", readonly=True, copy=False,
        help="Baixou ou visualizou o PDF antes de assinar.")

    def _gz_hash_codigo(self, codigo):
        return hashlib.sha256(("%s:%s" % (self.id, codigo)).encode()
                              ).hexdigest()

    # Os dois do código: chamados pelo controller da página por token (`sudo`, depois de
    # conferir o token) e pelos testes. Privados para o RPC (varredura de 16/10/2026): pelo
    # `call_kw` qualquer usuário gastava os códigos do link de outra pessoa ou chutava o código.
    @api.private
    def gz_enviar_codigo(self):
        """Envia o código. Devolve (enviado, mensagem para a tela).

        FW2 (22/10/2026): SEMPRE pelos dois canais que o signatário tem, o MESMO código — o
        e-mail PRIMEIRO e na hora (`gz.sign.codigo.canal._gz_email_despachar`: espera curta; se
        não sair, fica na fila), depois o WhatsApp (espera curta e disjuntor). As opções "Código
        por e-mail/WhatsApp" das Configurações não mudam mais isso. A linha do signatário é
        travada antes de tudo: duas abas pedindo o código ao mesmo tempo mandam um só."""
        self.ensure_one()
        # Obra 0811 (BUG-08): o código não sai a quem não pode assinar pelo link agora (a pessoa com
        # as mensagens suspensas, a origem que segura o termo) — a rota já confere pelo
        # `_gz_link_valido`; aqui, também para quem chamar o remetente direto.
        bloqueio = self._gz_bloqueio()
        if bloqueio:
            return False, bloqueio
        dados = self.sudo()
        self.env.cr.execute("SELECT id FROM gz_sign_signer WHERE id = %s FOR NO KEY UPDATE",
                            (self.id,))
        dados.invalidate_recordset(["codigo_envios", "codigo_enviado_em"])
        agora = fields.Datetime.now()
        cfg = self.env["gz.sign.config"].gz_ler()
        if dados.codigo_envios >= cfg["codigo_envios_max"]:
            return False, _(
                "Limite de códigos atingido para este link. Peça a quem "
                "enviou o documento um link novo.")
        if dados.codigo_enviado_em and \
                agora - dados.codigo_enviado_em < timedelta(
                    seconds=CODIGO_INTERVALO_S):
            espera = CODIGO_INTERVALO_S - int(
                (agora - dados.codigo_enviado_em).total_seconds())
            return False, _("Aguarde %s segundos para pedir outro código.") \
                % espera
        codigo = "%06d" % secrets.randbelow(10 ** 6)
        antes = {"codigo_envios": dados.codigo_envios,
                 "codigo_enviado_em": dados.codigo_enviado_em}
        dados.write({
            "codigo_hash": self._gz_hash_codigo(codigo),
            "codigo_validade": agora + timedelta(
                minutes=cfg["codigo_validade_min"]),
            "codigo_tentativas": 0, "codigo_enviado_em": agora,
            "codigo_envios": dados.codigo_envios + 1,
            # Zera o destino anterior: só vale o que ESTE envio alcançou.
            "codigo_enviado_telefone": False, "codigo_enviado_email": False,
            "codigo_canais": False,
        })
        Canal = self.env["gz.sign.codigo.canal"]
        destinos = {}
        email_res, mail_id = {}, False
        modelo = self.env.ref("gz_sign.mail_template_gz_sign_codigo",
                              raise_if_not_found=False)
        # 1. o e-mail, primeiro e na hora
        if modelo and self.email:
            mail_id = modelo.sudo().with_context(
                gz_sign_codigo=codigo, gz_sign_minutos=cfg["codigo_validade_min"],
                gz_sign_assunto=Canal._gz_assunto(),
            ).send_mail(self.id, force_send=False, email_values={
                "email_to": self.email, "recipient_ids": [(5, 0, 0)]})
            email_res = Canal._gz_email_despachar(self.env["mail.mail"].browse(mail_id))
            if email_res.get("ok"):
                destinos["codigo_enviado_email"] = self.email
        # 2. o WhatsApp (espera curta, disjuntor)
        pedido = self.request_id
        whatsapp_res = {}
        if self.telefone:
            texto = gz_sign_formatar(
                cfg["msg_codigo_whatsapp"], MSG_CODIGO_PADRAO,
                nome=self.nome or "", empresa=pedido.company_id.name or "",
                documento=pedido.assunto or pedido.name or "",
                codigo=codigo, minutos=cfg["codigo_validade_min"])
            if pedido._gz_whatsapp_enviar(self.telefone, texto, "gz_sign_codigo",
                                          classificado=whatsapp_res):
                destinos["codigo_enviado_telefone"] = self.telefone
                if not whatsapp_res.get("ok"):
                    # quem sobrescreve o envio e não preenche o resultado: saiu = aceito
                    whatsapp_res.update({"ok": True, "motivo": ""})
            elif not whatsapp_res:
                whatsapp_res.update({"ok": False, "motivo": "outro"})
        resultado = Canal._gz_resultado(self.email, email_res, self.telefone, whatsapp_res)
        destinos["codigo_canais"] = resultado["canais"] or False
        dados.write(destinos)
        if resultado["situacao"] == NENHUM:
            # Nada chegou a ninguém: o código não vale (o e-mail não sai mais pela fila) e não
            # conta no teto nem no intervalo — "Tentar de novo" funciona na hora.
            Canal._gz_email_cancelar(mail_id)
            dados.write(dict(antes, codigo_hash=False, codigo_validade=False))
            pedido._gz_log("codigo", signatario=self, notas=_(
                "Código de confirmação NÃO enviado: %s") % (resultado["canais"] or "-"))
            if not self.email and not self.telefone:
                return False, _("Não foi possível enviar o código pelos canais "
                                "configurados. Fale com quem enviou o documento.")
            return False, resultado["aviso"]
        pedido._gz_log("codigo", signatario=self, notas=_(
            "Código de confirmação enviado — %s") % resultado["canais"])
        return True, _("%(a)s Ele vale por %(m)s minutos.") % {
            "a": resultado["aviso"], "m": cfg["codigo_validade_min"]}

    @api.private
    def gz_conferir_codigo(self, codigo):
        """Devolve (ok, mensagem de erro)."""
        self.ensure_one()
        dados = self.sudo()
        if not dados.codigo_hash or not dados.codigo_validade:
            return False, _("Peça o código antes de assinar.")
        if fields.Datetime.now() > dados.codigo_validade:
            return False, _("O código venceu. Peça um novo.")
        if dados.codigo_tentativas >= self.env[
                "gz.sign.config"].gz_ler()["codigo_tentativas"]:
            return False, _("Tentativas esgotadas. Peça um novo código.")
        if not secrets.compare_digest(
                self._gz_hash_codigo((codigo or "").strip()),
                dados.codigo_hash):
            # Cursor próprio: a recusa desfaria a contagem.
            with self.env.registry.cursor() as cr:
                cr.execute("UPDATE gz_sign_signer SET codigo_tentativas = "
                           "COALESCE(codigo_tentativas, 0) + 1 WHERE id = %s",
                           (self.id,))
            return False, _("Código incorreto.")
        telefone = dados.codigo_enviado_telefone
        email = dados.codigo_enviado_email
        canais_envio = dados.codigo_canais
        if telefone or email:
            canais = ([_("WhatsApp")] if telefone else []) + \
                ([_("e-mail")] if email else [])
        else:
            # Código pedido ANTES da 19.0.6.12.0, sem o destino gravado: o
            # canal sai da configuração, como era, e o telefone do cadastro
            # (o código foi a ele, se o WhatsApp estava entre os canais).
            canais = self.gz_canais_codigo()
            telefone = self.telefone if _("WhatsApp") in canais else False
            email = self.email if _("e-mail") in canais else False
        dados.write({"codigo_hash": False, "codigo_validade": False,
                     "codigo_confirmado": " e ".join(canais) or _("código"),
                     "confirmado_telefone": telefone or False,
                     "confirmado_email": email or False,
                     "confirmado_canais": canais_envio or False,
                     # Obra 0811 (Q12): assinatura nova — o texto de prova honesto
                     "prova_envio": True})
        return True, ""

    def gz_canais_codigo(self):
        """Canais pelos quais ESTE signatário recebe o código (FW2: os dois que ele tiver)."""
        self.ensure_one()
        canais = []
        if self.email:
            canais.append(_("e-mail"))
        if self.telefone and self.request_id._gz_whatsapp_configurado():
            canais.append(_("WhatsApp"))
        return canais

    def gz_canais_codigo_texto(self):
        return " e ".join(self.gz_canais_codigo()) or _("e-mail")

    def gz_fone_legivel(self, numero):
        return gz_sign_fone_legivel(numero)

    def _gz_prova_dois_canais(self):
        """A assinatura NOVA (Q12, `prova_envio`) com o código pelos dois canais: o WhatsApp e o
        e-mail aceitaram o envio do mesmo código, e o signatário o digitou."""
        self.ensure_one()
        return bool(self.prova_envio and self.confirmado_telefone and self.confirmado_email)

    def gz_texto_confirmacao(self):
        """"Identidade confirmada por código enviado por WhatsApp para
        +55 (48) 99952-9503 e por e-mail para ana@x.com" — a mesma frase
        no PDF assinado e na trilha (06/10/2026).

        Obra 0811 (Q12, prova honesta): com o MESMO código pelos dois canais, digitá-lo prova um
        deles, não os dois. Na assinatura nova (`prova_envio`) a frase diz o que houve: "Código
        enviado ao WhatsApp X e ao e-mail Y (aceito pelos provedores) e digitado pelo
        signatário". Com um canal só, a frase de sempre é exata. Assinaturas de antes: a frase da
        época (o PDF e a trilha delas já estão gravados)."""
        self.ensure_one()
        if not self.codigo_confirmado:
            return ""
        if self._gz_prova_dois_canais():
            return _("Código enviado ao WhatsApp %(f)s e ao e-mail %(e)s (aceito pelos "
                     "provedores) e digitado pelo signatário") % {
                "f": gz_sign_fone_legivel(self.confirmado_telefone), "e": self.confirmado_email}
        if self.confirmado_canais:
            # FW2; 27/10/2026 (dono): o celular e o e-mail INTEIROS — o contrato e os anexos já
            # trazem os dados da pessoa; a máscara fica só na verificação pública.
            destinos = []
            if self.confirmado_telefone:
                destinos.append(_("ao WhatsApp %s") % gz_sign_fone_legivel(self.confirmado_telefone))
            if self.confirmado_email:
                destinos.append(_("ao e-mail %s") % self.confirmado_email)
            if destinos:
                return _("Identidade confirmada por código enviado %s") % " e ".join(destinos)
        destinos = []
        if self.confirmado_telefone:
            destinos.append(_("por WhatsApp para %s")
                            % gz_sign_fone_legivel(self.confirmado_telefone))
        if self.confirmado_email:
            destinos.append(_("por e-mail para %s") % self.confirmado_email)
        if not destinos:                 # assinaturas anteriores ao registro
            return _("Identidade confirmada por código (%s)") \
                % self.codigo_confirmado
        return _("Identidade confirmada por código enviado %s") \
            % " e ".join(destinos)

    def gz_texto_verificacao(self):
        """A linha do código na verificação pública (`/gz/verificar`): só os canais — nunca o
        celular nem o e-mail. Obra 0811 (Q12): na assinatura nova com o código pelos dois canais,
        "Código enviado por WhatsApp e e-mail (aceito pelos provedores) e digitado pelo
        signatário"; nas demais, a frase de sempre ("Identidade confirmada por código (…)"), a
        mesma do PDF que a pessoa tem em mãos."""
        self.ensure_one()
        if not self.codigo_confirmado:
            return ""
        if self._gz_prova_dois_canais():
            return _("Código enviado por %s (aceito pelos provedores) e digitado pelo "
                     "signatário") % self.codigo_confirmado
        return _("Identidade confirmada por código (%s)") % self.codigo_confirmado

    def gz_sem_mascara(self, texto):
        """`texto` (evidência gravada mascarada: "****2483", "j•••@gmail.com", "***.560.240-**")
        com o celular e o e-mail que receberam o código e o CPF de quem assina, INTEIROS — só onde
        o mascarado é o deles (os 4 dígitos finais, a inicial e o domínio, o miolo do CPF). 27/10/2026,
        dono: no contrato, nos anexos e nas assinaturas, sem máscara. A evidência gravada não muda
        (a conferência da autenticação compara o mascarado)."""
        self.ensure_one()
        if not texto:
            return texto
        # só o celular e o e-mail que RECEBERAM o código (gravados no acerto ou conferidos na
        # autenticação prévia) — nunca os do cadastro, que podem ser outros
        # (o do cadastro só como reserva do celular, com os mesmos 4 dígitos: a linha do WhatsApp
        # que NÃO aceitou o envio, quando o código foi só ao e-mail)
        for fone in (self.confirmado_telefone, self.telefone):
            digitos = "".join(c for c in str(fone or "") if c.isdigit())
            if len(digitos) >= 8:
                texto = texto.replace("****%s" % digitos[-4:], gz_sign_fone_legivel(fone))
        for email in (self.confirmado_email,):
            email = (email or "").strip()
            if "@" in email:
                local, dominio = email.rsplit("@", 1)
                texto = re.sub(re.escape(local[:1]) + r"(?:•••|\*\*\*)@" + re.escape(dominio)
                               + r"\b", lambda _m, e=email: e, texto, flags=re.IGNORECASE)
        digitos = "".join(c for c in str(self.documento or "") if c.isdigit())
        if len(digitos) == 11:
            texto = texto.replace("***.%s.%s-**" % (digitos[3:6], digitos[6:9]),
                                  gz_sign_documento_legivel(digitos))
        return texto

    def _gz_contexto_notas(self):
        """Texto do contexto para a trilha."""
        self.ensure_one()
        partes = []
        if self.codigo_confirmado:
            partes.append(self.gz_texto_confirmacao() + ".")
        if self.user_agent:
            partes.append(_("Navegador: %s.") % self.user_agent[:160])
        if self.aberto_em:
            minutos = int((fields.Datetime.now() - self.aberto_em
                           ).total_seconds() // 60)
            partes.append(_("Tempo entre abrir o link e assinar: %s min.")
                          % minutos)
        partes.append(_("Documento aberto antes de assinar: %s.") % (
            _("sim") if self.documento_aberto else _("não")))
        if self.documento_percorrido:
            partes.append(_("Percorreu o documento até a última página."))
        if self.anexo_ids:
            partes.append(_("Documentos enviados: %s.") % ", ".join(
                self.sudo().anexo_ids.mapped("description")))
        return " ".join(partes)
