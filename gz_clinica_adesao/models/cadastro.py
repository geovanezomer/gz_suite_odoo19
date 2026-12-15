# -*- coding: utf-8 -*-
"""Cadastro de TITULAR pelo autoatendimento (02/10/2026).

O autoatendimento só servia a quem já era titular no Odoo — e quase ninguém
era: os associados estão no sistema antigo, e importar não é opção. Aqui a
pessoa digita o CPF; se o cadastro não existe, faz o cadastro completo
(dados, endereço, UC, conta de luz, documento e selfie), inclui os
dependentes e assina — sem nenhum toque humano até a assinatura. O OK final
continua humano: só a aprovação ativa a família.

Decisões:
* o titular nasce como contato PENDENTE (não paciente) e o vínculo nasce
  INATIVO, sem evento e sem taxa de adesão: nada é cobrado de quem a
  recepção recusar. A aprovação ativa — e aí corre a adesão (plano vigente,
  contrato começando no dia, taxa);
* um termo só para a família: o de adesão do titular, ao qual a inclusão
  dos dependentes se junta;
* o celular é o canal da assinatura: sempre confirmado por código. Quem
  trocou de número segue, e a solicitação chega marcada para a conferência.

Upgrade do autoatendimento (AD2C, 15/10/2026; decisao_admin §3 e §4.4):
* a selfie serve SÓ à conferência: nunca vira a foto do contato (LGPD R3; a
  migração 19.0.5.8.0/post-30 tira as que viraram);
* vários links de documentos valem ao mesmo tempo (F7): cada mensagem leva o
  seu, com 7 dias, e o novo não mata o anterior (no máximo 10; só as
  impressões ficam gravadas). O `docs_hash` de antes vale até vencer;
* o link vale até o FIM do 7º dia, na hora local da unidade (`_gz_docs_vence`), e a mensagem
  diz a data ("vale até dd/mm", achado 9 da auditoria de 16/10/2026): antes vencia no meio do
  dia, na hora em que nasceu, e o texto prometia "7 dias". Só as mensagens ocupam vaga: o
  "Enviar os documentos agora" da tela final abre a página pelo bilhete (tela_final.py);
* documento que chega pelo link avisa os responsáveis da unidade e, na
  conferência, recomeça o prazo (F4);
* a retomada de quem parou no meio do cadastro sai pela fila (momento
  `retomada_cadastro`, mensagens.py), com o link de `_gz_link_retomada`.

Entrega 1710c (FC5; reauditoria funcional e auditoria de segurança da c1):
* N1 — o pré-cadastro ASSINADO passa para o cadastro que já tem o CPF (paciente antigo com outro
  celular, pessoa criada no balcão): o vínculo do pedido muda de pessoa pelo caminho de sistema do
  `gz_clinica` (`_gz_passar_vinculo_do_pedido`), só ele e só nesse caso;
* C1-1 — inclusão com troca de celular: nada do cadastro e nenhum termo até a equipe confirmar a
  troca com o titular ("Troca de celular confirmada"); o Aprovar recusa antes disso;
* C1-4 — quem prova o celular DO CADASTRO passa por cima do pedido aberto do mesmo CPF feito com
  outro celular (encerrado sem mensagem, com nota).

Câmera e documentos básicos (2010c, FJ2; `arquivos_pedido.py`):
* a conta de luz e o documento aceitam PDF (a CNH digital e a identidade digital), reconhecido pela
  assinatura; a selfie e o verso, só foto. O tipo de cada arquivo (`foto_conta_tipo`,
  `foto_documento_tipo`) diz à conferência se mostra a imagem ou o PDF; vazio = imagem (até a
  19.0.5.15.0 só foto era aceita, e por isso não há migração);
* o tipo do documento (`tipo_documento`: CNH, RG ou identidade nova) é escolhido antes da foto. RG
  tem frente e verso (`foto_documento_verso`): o verso entra no que falta só com RG — pedido de
  antes, sem tipo, não fica devendo verso. O tipo é opcional no servidor (a página o pede antes da
  foto): sem ele, vale como o pedido de antes;
* toda foto é gravada sem metadados (EXIF, GPS, aparelho) e na orientação certa; HEIC recusado com
  a frase que diz o que fazer.
"""
import base64
import hmac
import logging
import re
import secrets
from datetime import date, datetime, time, timedelta

import pytz

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_clinica.models.contato import chave_celular, email_normalizado
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

from . import arquivos_pedido

FOTO_MAX_BYTES = 6 * 1024 * 1024
#: a página de documentos por link manda o arquivo original do celular (sem redução no aparelho)
DOCS_MAX_BYTES = 15 * 1024 * 1024
#: os campos que aceitam PDF (2010c): a conta de luz e o documento — a CNH digital e a identidade
#: digital saem em PDF. A selfie e o verso do RG, só foto.
CAMPOS_PDF = ("foto_conta", "foto_documento")
#: o tipo do documento (2010c): RG tem frente e verso; CNH e identidade nova (CIN), só a frente
TIPOS_DOCUMENTO = [("cnh", "CNH"), ("rg", "RG"), ("cin", "Identidade nova (CIN)")]
TIPOS_ARQUIVO = [(arquivos_pedido.TIPO_IMAGEM, "Imagem"), (arquivos_pedido.TIPO_PDF, "PDF")]
RETOMADA_DIAS = 3
#: links de documentos (F7): cada um vale até o fim do 7º dia (hora local da unidade); no máximo
#: 10 valendo ao mesmo tempo
DOCS_DIAS = 7
DOCS_LINKS_MAX = 10
#: o e-mail do titular (FN1, 2110b: obrigatório no site): algo@dominio.final, sem espaço, vírgula
#: ou ponto e vírgula (dois endereços colados), o final com 2+ letras
EMAIL_RE = re.compile(r"[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"'.]{2,}")
EMAIL_MAX = 254
#: FP1 (H3; A8): o motivo do "Não tem e-mail" registrado pela recepção — mínimo e máximo de letras
SEM_EMAIL_MOTIVO_MINIMO = 5
SEM_EMAIL_MOTIVO_MAX = 200

_logger = logging.getLogger(__name__)

#: obra 0811 (N2b, revisão: Importante 1): a marca de fluxo com que SÓ o servidor grava
#: `gz_cadastro_pendente` — no pré-cadastro (`_gz_cadastrar_titular`) e na aprovação
#: (`_gz_ativar_titular`). Ligada por fora (RPC, importação, MCP), ela tirava a proteção do
#: contato de um titular ativo e o celular mudava sem a troca provada.
MARCA_PENDENTE = "gz_adesao_cadastro_pendente"
#: re-revisão do N2b (Importante 1): quem digita — a página pública (a frase neutra, que não diz de
#: quem é o e-mail ou o celular) ou a equipe (balcão, área, correção: o motivo, do núcleo). Quem
#: chama diz o canal; nunca pelo tipo do usuário (os da área são usuários do portal)
CANAL_PAGINA = "pagina"
CANAL_EQUIPE = "equipe"


def _digitos(valor):
    return re.sub(r"\D", "", valor or "")


class ResPartnerCadastroPendente(models.Model):
    _inherit = "res.partner"

    gz_cadastro_pendente = fields.Boolean(
        "Cadastro pendente (autoatendimento)", readonly=True, copy=False, index=True,
        help="Titular cadastrado pelo autoatendimento, aguardando a conferência. Só vira "
             "paciente na aprovação.")

    # Obra 0811 (N2b, revisão: Importante 1): campo do SERVIDOR — só o pedido grava, com a marca
    # `MARCA_PENDENTE` (que nenhum cliente forja), também em `sudo` e para o administrador.
    @api.model_create_multi
    def create(self, vals_list):
        # também o padrão do contexto (`default_gz_cadastro_pendente`, re-revisão, Menor 4): o
        # `create` o aplica depois daqui
        if self.env.context.get("default_gz_cadastro_pendente") \
                or any(vals.get("gz_cadastro_pendente") for vals in vals_list):
            self._gz_pendente_so_do_servidor()
        return super().create(vals_list)

    def write(self, vals):
        if "gz_cadastro_pendente" in vals:
            self._gz_pendente_so_do_servidor()
        return super().write(vals)

    def _gz_pendente_so_do_servidor(self):
        if not gz_marca(self.env, MARCA_PENDENTE):
            raise AccessError(_("O \"Cadastro pendente\" é do autoatendimento: só o sistema o "
                                "grava, no pré-cadastro e na aprovação."))


class GzClinicaAdesaoCadastro(models.Model):
    _inherit = "gz.clinica.adesao"

    tipo = fields.Selection([("inclusao", "Inclusão de dependentes"),
                             ("cadastro", "Cadastro novo de titular")],
                            default="inclusao", readonly=True, index=True)
    celular = fields.Char("Celular confirmado", readonly=True)
    celular_novo_pendente = fields.Char(readonly=True, groups="base.group_system")
    troca_celular = fields.Boolean("Trocou de celular", readonly=True)
    # Onda c1 (A1, 17/10/2026): o CPF digitado já tem cadastro na clínica.
    cadastro_existente_id = fields.Many2one(
        "res.partner", "Cadastro com este CPF", readonly=True, copy=False,
        help="O cadastro que já existia com o CPF digitado no pré-cadastro. Com o código no "
             "celular DESTE cadastro, o pedido usa ele desde o início; com outro celular, o pedido "
             "usa só os dados digitados e passa para este cadastro na aprovação, se o nome "
             "conferir (ou com a confirmação da equipe).")
    gz_titular_divergente = fields.Char(
        "Nome não confere", compute="_compute_gz_titular_divergente",
        help="O nome digitado no pré-cadastro não parece o do cadastro que tem este CPF. Confira "
             "o documento e a selfie: outra pessoa (CPF digitado errado), encerre; a mesma pessoa "
             "(nome mudou), use \"É a mesma pessoa — aprovar\".")
    # 1710c (FC5; auditoria de segurança da c1, C1-1): a inclusão com troca de celular só gera o
    # termo depois que a equipe confirma, com o titular, que o número novo é dele.
    troca_confirmada_em = fields.Datetime(
        "Troca de celular confirmada em", readonly=True, copy=False,
        help="Quando a equipe confirmou com o titular que o celular novo do pedido é dele (botão "
             "\"Troca de celular confirmada\"): o celular entrou no cadastro e o termo foi "
             "enviado para assinar.")
    troca_confirmada_por_id = fields.Many2one(
        "res.users", "Troca de celular confirmada por", readonly=True, copy=False,
        help="Quem confirmou a troca de celular com o titular.")
    gz_troca_a_confirmar = fields.Char(
        "Troca de celular a confirmar", compute="_compute_gz_troca_a_confirmar",
        help="O pedido de inclusão foi feito com um celular que não é o do cadastro do titular. "
             "Até a equipe confirmar com o titular, nada do cadastro aparece na página nem nas "
             "mensagens, e o termo não é enviado.")
    titular_criado = fields.Boolean(readonly=True, help="O contato do titular nasceu aqui.")
    alertas = fields.Text("Para conferir", readonly=True)
    # Dados do titular novo — guardados na solicitação até o envio.
    t_nome = fields.Char("Nome", readonly=True)
    t_nascimento = fields.Date("Nascimento", readonly=True)
    t_sexo = fields.Selection([("M", "Masculino"), ("F", "Feminino"), ("O", "Outro")],
                              readonly=True)
    t_email = fields.Char("E-mail", readonly=True)
    # FP1 (gancho H3; A8 da Gestão de Contratos): o contrato preenchido pela recepção pode ir sem
    # e-mail, com o motivo registrado. Só o servidor grava (nunca a página: lá o e-mail é
    # obrigatório, FN1).
    t_sem_email_motivo = fields.Char(
        "Sem e-mail (motivo)", readonly=True,
        help="Preenchido só quando a recepção registrou que a pessoa não tem e-mail, com o "
             "motivo. Vazio: o e-mail foi informado (ou o pedido veio da página).")
    t_cep = fields.Char("CEP", readonly=True)
    t_endereco = fields.Char("Endereço", readonly=True)
    t_numero = fields.Char("Número", readonly=True)
    t_complemento = fields.Char("Complemento", readonly=True)
    t_bairro = fields.Char("Bairro", readonly=True)
    t_cidade = fields.Char("Cidade", readonly=True)
    t_uf = fields.Char("UF", readonly=True)
    t_uc = fields.Char("Unidade consumidora (UC)", readonly=True)
    foto_conta = fields.Binary("Conta de luz", attachment=True, readonly=True)
    foto_documento = fields.Binary("Documento (frente)", attachment=True, readonly=True)
    foto_selfie = fields.Binary("Selfie", attachment=True, readonly=True)
    # 2010c (FJ2): o tipo do documento, o verso do RG e o tipo de cada arquivo (imagem ou PDF).
    tipo_documento = fields.Selection(
        TIPOS_DOCUMENTO, "Tipo do documento", readonly=True, copy=False,
        help="Escolhido pela pessoa antes da foto do documento. RG: frente e verso; CNH e "
             "identidade nova (CIN): só a frente. Vazio nos pedidos de antes de 20/10/2026.")
    foto_documento_verso = fields.Binary("Verso do documento (RG)", attachment=True, readonly=True)
    foto_conta_tipo = fields.Selection(
        TIPOS_ARQUIVO, "Arquivo da conta de luz", readonly=True, copy=False,
        help="Imagem ou PDF: a conferência mostra cada um no visualizador certo. Vazio = imagem.")
    foto_documento_tipo = fields.Selection(
        TIPOS_ARQUIVO, "Arquivo do documento", readonly=True, copy=False,
        help="Imagem ou PDF (a CNH digital e a identidade digital). Vazio = imagem.")
    # Documentos depois (02/10/2026): a pessoa segue até a assinatura sem
    # as fotos, e a aprovação só acontece com elas.
    documentos_pendentes = fields.Boolean("Documentos pendentes", readonly=True, copy=False)
    docs_pedidos = fields.Char("Documentos pedidos", readonly=True, copy=False)
    docs_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    docs_expira = fields.Datetime(readonly=True, copy=False)
    # Fundação a0 (15/10/2026; decisao_admin §2.4, F7): vários links de documentos — AD2C.
    docs_tokens = fields.Json(
        readonly=True, copy=False, groups="base.group_system",
        help="Impressões dos links de documentos ainda válidos.")
    # Link de retomada do cadastro: uso único, 3 dias, só o hash guardado.
    retomada_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    retomada_expira = fields.Datetime(readonly=True, copy=False)

    # ── Celular ───────────────────────────────────────────────────────
    def _gz_celular_destino(self):
        """O celular que recebe o código do pedido: o novo que a pessoa acabou de informar; no
        pedido de titular ativo, o celular atual do cadastro (BUG-12,
        `_gz_celular_do_cadastro_atual`: o mesmo número das mensagens — revisão do N2b, Menor 6);
        o do pedido; ou o do cadastro — nunca o marcado como errado pela recepção (item 13, obra
        0811): aí, False (não há para onde mandar)."""
        self.ensure_one()
        numero = self.celular_novo_pendente or self._gz_celular_do_cadastro_atual() \
            or self.celular or self.titular_id.phone
        if numero and chave_celular(numero) in self._gz_chaves_erradas():
            return False
        return numero

    @api.model
    def _gz_celular_valido(self, valor):
        fone = _digitos(valor)
        if fone.startswith("55") and len(fone) in (12, 13):
            fone = fone[2:]
        if len(fone) != 11 or fone[2] != "9":
            raise UserError(_("Informe o celular com DDD (11 dígitos, começando por 9)."))
        return fone

    def _gz_conferir_celular_digitado(self, celular, publico=True, alertar=True):
        """Q3 (obra 0811; ENG-CONTATO §2.9, SEG-3): o celular digitado neste pedido passa pela
        regra ÚNICA do núcleo (`res.partner._gz_celular_conferir`, com a pessoa do pedido — vazia
        no CPF novo): de OUTRO contato da base, segue, com o aviso só para a conferência (a página
        responde igual com o celular livre ou compartilhado: o nome de ninguém sai para quem digita
        um número); de alguém da EQUIPE (usuário interno ou da Gestão de Contratos) que não é a
        pessoa do pedido, recusa (`UserError`; `publico`: a frase da página, que não diz de quem
        é). Devolve o aviso (ou ""). `alertar=False` (a prévia, V4 ENG-04): confere e devolve o
        aviso sem gravá-lo no pedido."""
        self.ensure_one()
        registro = self.sudo()
        try:
            aviso = registro._gz_cadastro_do_cpf()._gz_celular_conferir(celular)
        except UserError:
            if not publico:
                raise
            raise UserError(self.env._("Este celular não pode ser usado neste pedido. Informe o "
                                       "seu celular, com WhatsApp.")) from None
        if aviso and alertar:
            registro._gz_alertar(aviso)
        return aviso or ""

    def _gz_pessoas_do_pedido(self):
        """Quem este pedido pode ser (`sudo`): o cadastro que já tinha o CPF (A1: o pedido feito
        com outro celular passa para ele na aprovação), o contato do vínculo do titular (o
        pendente, no cadastro novo) e o titular do pedido. Vazio no CPF novo antes do envio e no
        registro em memória (`new`)."""
        self.ensure_one()
        registro = self.sudo()
        return (registro.cadastro_existente_id | registro.titular_vinculo_id.paciente_id
                | registro.titular_id)

    def _gz_email_muda(self, email, pessoa=None):
        """O e-mail digitado é NOVO — não é o atual (do cadastro) de uma das pessoas (`pessoa`, ou
        as do pedido)? Só o e-mail que muda é conferido (re-revisão, Importante 1). O `t_email` do
        pedido NÃO conta como atual (re-revisão 2, quebra 1): o "salvar a cada Continuar"
        (`_gz_salvar_parcial`) grava o e-mail sem conferir, e ele seria aceito depois."""
        self.ensure_one()
        alvo = email_normalizado(email)
        if not alvo:
            return False
        pessoas = (pessoa if pessoa is not None else self._gz_pessoas_do_pedido()).sudo()
        return alvo not in {email_normalizado(p.email) for p in pessoas}

    def _gz_conferir_email_digitado(self, email, canal=CANAL_PAGINA, pessoa=None):
        """Q3 do e-mail (obra 0811; revisão do N2b, Importante 4; SEG-3; re-revisão, Importante
        1): a regra ÚNICA do núcleo (`res.partner._gz_email_conferir`) — o e-mail de usuário de
        uma das pessoas do pedido (`pessoa`, ou `_gz_pessoas_do_pedido`; no Editar da área, o
        titular: `vinculo.paciente_id`) passa; o de outro usuário do sistema, ativo ou não, é
        recusado (`UserError`). `canal`: `CANAL_PAGINA` (a frase neutra, que não diz de quem é) ou
        `CANAL_EQUIPE` (o texto do núcleo). Vazio: nada a conferir. Devolve True."""
        self.ensure_one()
        email = (email or "").strip()
        if not email:
            return True
        pessoas = (pessoa if pessoa is not None else self._gz_pessoas_do_pedido()).sudo()
        recusa = None
        for candidata in (list(pessoas) or [self.env["res.partner"].sudo()]):
            try:
                candidata._gz_email_conferir(email)
                return True
            except UserError as erro:
                recusa = erro
        if canal != CANAL_PAGINA:
            raise recusa
        raise UserError(self.env._("Este e-mail não pode ser usado neste pedido. Informe o seu "
                                   "e-mail.")) from None

    def _gz_celular_formatado(self):
        """O celular CONFIRMADO por código, no formato do contato."""
        self.ensure_one()
        fone = _digitos(self.celular)
        if len(fone) != 11:
            return False
        return "+55 %s %s-%s" % (fone[:2], fone[2:7], fone[7:])

    def _gz_confirmar_novo_celular(self, codigo):
        """Troca do celular DEPOIS da identificação: o número novo só vale
        com o código que chegou nele — um dígito errado quebraria o canal da
        assinatura."""
        self.ensure_one()
        registro = self.sudo()
        if registro.estado != "identificada" or not registro.celular_novo_pendente:
            raise UserError(_("Peça o código para o celular novo primeiro."))
        if not registro.codigo_expira or registro.codigo_expira < fields.Datetime.now():
            raise UserError(_("O código expirou. Peça um novo."))
        if registro.codigo_tentativas >= 5:
            raise UserError(_("Tentativas esgotadas. Peça um novo código."))
        registro.codigo_tentativas += 1
        if not hmac.compare_digest(registro.codigo_hash or "", self._gz_hash(_digitos(codigo))):
            raise UserError(_("Código incorreto."))
        registro.write({"celular": registro.celular_novo_pendente, "celular_novo_pendente": False,
                        "codigo_hash": False,
                        "troca_celular": registro.tipo == "inclusao" or registro.troca_celular})
        registro._gz_alertar(_("Trocou de celular: confirmar a identidade e atualizar o cadastro."))
        # FW2: o celular novo conta como confirmado só se o WhatsApp aceitou o envio do código.
        registro._gz_codigo_confirmado(celular_novo=True)
        return True

    def _gz_alertar(self, texto):
        for rec in self.sudo():
            atuais = [l for l in (rec.alertas or "").split("\n") if l]
            if texto not in atuais:
                rec.alertas = "\n".join(atuais + [texto])

    # ── Dados do titular ──────────────────────────────────────────────
    FOTOS = (("foto_conta", "a foto da conta de luz"),
             ("foto_documento", "a foto do documento (CNH, RG ou CIN)"),
             ("foto_documento_verso", "a foto do verso do RG"),
             ("foto_selfie", "a selfie"))
    #: o tipo de arquivo de cada campo que aceita PDF
    TIPO_DO_ARQUIVO = {"foto_conta": "foto_conta_tipo", "foto_documento": "foto_documento_tipo"}

    def _gz_fotos_exigidas(self):
        """Os campos de FOTOS que este pedido precisa ter: o verso só com o documento RG (CNH e CIN
        têm tudo na frente; o pedido de antes da 2010c, sem tipo, não fica devendo verso). A selfie
        só com a chave "Pedir selfie" da unidade ligada (FM2, 2110a: padrão desligada — "vamos
        pedir apenas a fatura de energia e documento com foto do titular")."""
        self.ensure_one()
        selfie = self._gz_pedir_selfie()
        return [campo for campo, _rotulo in self.FOTOS
                if (campo != "foto_documento_verso" or self.tipo_documento == "rg")
                and (campo != "foto_selfie" or selfie)]

    def _gz_docs_pedidos_lista(self):
        """Os campos que a equipe pediu (`docs_pedidos`), sem a selfie quando a unidade não pede
        selfie (FM2): o pedido de antes da chave não fica devendo o que ninguém vai pedir."""
        self.ensure_one()
        selfie = self._gz_pedir_selfie()
        return [c for c in (self.sudo().docs_pedidos or "").split(",")
                if c and (c != "foto_selfie" or selfie)]

    def _gz_fotos_faltando(self):
        """Os campos de FOTOS exigidos (`_gz_fotos_exigidas`) que ainda não chegaram."""
        self.ensure_one()
        return [campo for campo in self._gz_fotos_exigidas() if not self[campo]]

    @api.model
    def _gz_foto_valida(self, valor, rotulo, limite=FOTO_MAX_BYTES, campo=None):
        """O arquivo em base64 (com ou sem o prefixo data:), validado e pronto para gravar (base64).
        Foto: JPEG, PNG ou WEBP de verdade, regravada sem metadados (EXIF, GPS, aparelho) e na
        orientação certa. PDF (pela assinatura `%PDF-`): só nos campos de `CAMPOS_PDF`, aberto sem
        senha, inteiro e com até `PDF_MAX_PAGINAS` páginas; gravado como chegou."""
        return self._gz_arquivo_valido(valor, rotulo, limite, campo)[0]

    @api.model
    def _gz_arquivo_valido(self, valor, rotulo, limite=FOTO_MAX_BYTES, campo=None):
        """(base64 a gravar, tipo: "imagem" ou "pdf") — ver `_gz_foto_valida`."""
        if isinstance(valor, bytes):
            valor = valor.decode("latin-1")
        valor = (valor or "").split(",", 1)[-1]
        try:
            bruto = base64.b64decode(valor, validate=True)
        except Exception:  # noqa: BLE001
            raise UserError(_("Não conseguimos ler %s. Tire a foto de novo.") % rotulo) from None
        aceita_pdf = campo in CAMPOS_PDF
        try:
            arquivo, tipo = arquivos_pedido.conferir_arquivo(bruto, aceita_pdf, limite)
        except arquivos_pedido.ArquivoRecusado as recusa:
            raise UserError(self._gz_frase_arquivo_recusado(recusa.motivo, rotulo, aceita_pdf)) \
                from None
        return base64.b64encode(arquivo), tipo

    @api.model
    def _gz_frase_arquivo_recusado(self, motivo, rotulo, aceita_pdf=False):
        """A frase da tela para o arquivo recusado (`arquivos_pedido.ArquivoRecusado.motivo`)."""
        if motivo == "grande":
            return _("%s ficou grande demais. Tire a foto de novo.") % rotulo.capitalize()
        if motivo == "heic":
            return _("O formato da foto do iPhone não abriu aqui; tire a foto pela câmera desta "
                     "página.")
        if motivo == "pdf_nao_aceito":
            return _("Envie %s como foto (o PDF vale só para a conta de luz e o documento).") % rotulo
        # J3-B1 (auditoria funcional da 2010c): "O PDF de a foto…" → "O PDF da conta de luz…" —
        # o rótulo já traz o artigo (`FOTOS`); `_gz_do_arquivo` faz a contração e tira o "foto".
        if motivo == "pdf_senha":
            return _("O PDF %s está protegido por senha. Envie o PDF sem senha ou uma foto.") \
                % self._gz_do_arquivo(rotulo)
        if motivo == "pdf_corrompido":
            return _("Não conseguimos abrir o PDF %s: o arquivo parece danificado. Envie de novo "
                     "ou mande uma foto.") % self._gz_do_arquivo(rotulo)
        if motivo == "pdf_paginas":
            return _("O PDF %(r)s tem páginas demais (até %(n)s). Envie só o documento pedido.") \
                % {"r": self._gz_do_arquivo(rotulo), "n": arquivos_pedido.PDF_MAX_PAGINAS}
        if aceita_pdf:
            return _("Envie %s como foto ou PDF.") % rotulo
        return _("Envie %s como imagem (foto).") % rotulo

    #: "de" + o artigo do rótulo (`FOTOS`: "a foto da conta de luz", "a selfie"…): o PDF não é
    #: "foto", então "a foto da/do" vira só "da/do" (J3-B1). A ordem importa (o mais longo antes).
    CONTRACOES_DO_ROTULO = (("a foto da ", "da "), ("a foto do ", "do "), ("as ", "das "),
                            ("os ", "dos "), ("a ", "da "), ("o ", "do "))

    @api.model
    def _gz_do_arquivo(self, rotulo):
        """O rótulo depois de "O PDF …": "a foto da conta de luz" → "da conta de luz", "a foto do
        documento (CNH, RG ou CIN)" → "do documento (CNH, RG ou CIN)", "a selfie" → "da selfie";
        sem artigo, "de …"."""
        texto = (rotulo or "").strip()
        for artigo, contraido in self.CONTRACOES_DO_ROTULO:
            if texto.lower().startswith(artigo):
                return contraido + texto[len(artigo):]
        return "de " + texto

    @api.model
    def _gz_valores_arquivo(self, campo, valor, rotulo, limite=FOTO_MAX_BYTES):
        """{campo: base64} — e o tipo do arquivo (imagem ou PDF) nos campos que aceitam PDF."""
        arquivo, tipo = self._gz_arquivo_valido(valor, rotulo, limite, campo)
        valores = {campo: arquivo}
        if campo in self.TIPO_DO_ARQUIVO:
            valores[self.TIPO_DO_ARQUIVO[campo]] = tipo
        return valores

    @api.model
    def _gz_tipo_documento_valido(self, valor):
        """O tipo do documento que veio da página ("cnh", "rg", "cin"), ou False."""
        return valor if valor in dict(TIPOS_DOCUMENTO) else False

    #: o que a etapa grava (salvar a cada "Continuar", 02/10/2026)
    CAMPOS_PARCIAIS = ("nome", "nascimento", "sexo", "email", "cep", "endereco", "numero",
                       "complemento", "bairro", "cidade", "uf", "uc")

    def _gz_salvar_parcial(self, dados):
        """Grava o que a pessoa já preencheu, a cada "Continuar", SEM exigir
        o resto: a retomada volta exatamente onde ela parou. A validação
        completa continua no fim (_gz_salvar_titular)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "cadastro" or registro.estado != "identificada":
            raise UserError(_("Esta solicitação não está aberta para cadastro."))
        valores = {}
        for chave in self.CAMPOS_PARCIAIS:
            if chave not in dados:
                continue
            valor = " ".join(str(dados.get(chave) or "").split())
            if chave == "nascimento":
                try:
                    valores["t_nascimento"] = date.fromisoformat(valor) if valor else False
                except ValueError:
                    continue
            elif chave == "sexo":
                valores["t_sexo"] = valor if valor in ("M", "F", "O") else False
            elif chave in ("cep", "uc"):
                valores["t_" + chave] = _digitos(valor) or False
            elif chave == "uf":
                valores["t_uf"] = valor.upper()[:2] or False
            elif chave == "email":
                # FN4 (2110b; N-B1 da auditoria de segurança): o parcial grava só e-mail válido —
                # o que não passa na regra do `_gz_validar_titular` fica vazio (e o envio pede).
                valores["t_email"] = valor if valor and len(valor) <= EMAIL_MAX \
                    and EMAIL_RE.fullmatch(valor) else False
            else:
                valores["t_" + chave] = valor or False
        tipo_documento = self._gz_tipo_documento_valido(dados.get("tipo_documento"))
        if tipo_documento:
            valores["tipo_documento"] = tipo_documento
        for campo, rotulo in self.FOTOS:
            if dados.get(campo):
                valores.update(self._gz_valores_arquivo(campo, dados[campo], _(rotulo)))
        if valores:
            registro.write(valores)
        return True

    def _gz_dados_salvos(self):
        """Para a retomada: o que já foi gravado, e em que etapa continuar."""
        self.ensure_one()
        dados = {"nome": self.t_nome or "", "nascimento": self.t_nascimento and str(self.t_nascimento) or "",
                 "sexo": self.t_sexo or "", "email": self.t_email or "", "cep": self.t_cep or "",
                 "endereco": self.t_endereco or "", "numero": self.t_numero or "",
                 "complemento": self.t_complemento or "", "bairro": self.t_bairro or "",
                 "cidade": self.t_cidade or "", "uf": self.t_uf or "", "uc": self.t_uc or "",
                 "tipo_documento": self.tipo_documento or ""}
        fotos = {campo: bool(self[campo]) for campo, _rotulo in self.FOTOS}
        if not (self.t_nome and self.t_nascimento and self.t_sexo):
            etapa = 0
        elif not (self.t_cep and self.t_endereco and self.t_numero and self.t_cidade and self.t_uf):
            etapa = 1
        else:
            etapa = 2
        return {"dados": dados, "fotos": fotos, "etapa": etapa}

    def _gz_salvar_titular(self, dados, documentos_depois=False, sem_email_motivo=None,
                           canal=CANAL_PAGINA):
        """Valida e guarda na solicitação. Nada é criado ainda.

        `sem_email_motivo` (FP1, H3): só quem chama no servidor (a recepção, A8) — o e-mail pode
        vir vazio com o motivo, que fica no pedido, no alerta e no histórico. `canal`: quem
        digitou — padrão `CANAL_PAGINA` (a frase neutra: falha para o lado fechado); a equipe (o
        balcão da área) passa `CANAL_EQUIPE`."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "cadastro" or registro.estado != "identificada":
            raise UserError(_("Esta solicitação não está aberta para cadastro."))
        registro.write(registro._gz_validar_titular(dados, documentos_depois,
                                                    sem_email_motivo=sem_email_motivo,
                                                    canal=canal))
        registro._gz_registrar_sem_email()
        registro._gz_alertas_do_cadastro()
        if registro.documentos_pendentes:
            registro._gz_alertar(_("Documentos pendentes: a pessoa vai enviar depois. Use \"Pedir "
                                   "documento\" para mandar o link pelo WhatsApp."))
        return True

    def _gz_conferir_titular_salvo(self):
        """FN4 (2110b; N-B1 da auditoria de segurança): o ENVIO do cadastro pelo site reconfere os
        dados do titular JÁ SALVOS (o "salvar a cada Continuar" não confere nada) com a MESMA regra
        da T3 (`_gz_validar_titular`) — sem isso, o pedido saía com o e-mail vazio ou com dois
        endereços. As fotos não entram aqui (no funil curto vêm depois da assinatura). Não grava."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "cadastro":
            return True
        registro._gz_validar_titular(registro._gz_dados_salvos()["dados"], documentos_depois=True,
                                     sem_email_motivo=registro.t_sem_email_motivo or None,
                                     canal=CANAL_PAGINA)
        return True

    def _gz_registrar_sem_email(self):
        """O "Não tem e-mail" registrado (FP1, H3): alerta para a conferência e nota no histórico,
        uma vez por motivo."""
        self.ensure_one()
        motivo = self.t_sem_email_motivo
        if not motivo:
            return False
        texto = _("Sem e-mail: %s.") % motivo.rstrip(".")
        if texto in (self.alertas or "").split("\n"):
            return False
        self._gz_alertar(texto)
        self.message_post(body=texto, message_type="notification", subtype_xmlid="mail.mt_note",
                          author_id=self.env.user.partner_id.id)
        return True

    def _gz_validar_titular(self, dados, documentos_depois=False, sem_email_motivo=None,
                            pessoa=None, canal=CANAL_PAGINA):
        """Confere os dados do titular que vieram da página e devolve os
        valores a gravar na solicitação (o cadastro e a correção usam a
        mesma regra).

        O e-mail de alguém da equipe (obra 0811; re-revisão do N2b, Importante 1): conferido só
        quando MUDA (`_gz_email_muda`) e contra a pessoa certa — `pessoa` (o Editar da área:
        `vinculo.paciente_id`) ou as do pedido; o registro em memória sem `pessoa` (a prévia do
        Editar) não tem contra quem conferir: não confere. `canal`: a frase — padrão
        `CANAL_PAGINA` (a neutra; falha para o lado fechado); a equipe passa `CANAL_EQUIPE` (o
        motivo). O Editar da área chama `_gz_validar_titular(entrada, documentos_depois=True,
        sem_email_motivo=…, pessoa=vinculo.paciente_id, canal=CANAL_EQUIPE)`.

        `sem_email_motivo` (FP1, H3; A8): parâmetro SÓ do servidor (nenhuma rota da página o
        repassa). Com o motivo (pelo menos `SEM_EMAIL_MOTIVO_MINIMO` letras), o e-mail vazio
        passa e o motivo vai para `t_sem_email_motivo`; o e-mail informado continua conferido.
        A idade do titular é contada na data da UNIDADE do pedido (`_gz_hoje`), não na do
        servidor nem na do navegador."""
        self.ensure_one()
        registro = self.sudo()
        nome = " ".join((dados.get("nome") or "").split())
        if len(nome.split()) < 2:
            raise UserError(_("Informe o nome completo."))
        try:
            nascimento = date.fromisoformat(dados.get("nascimento") or "")
        except ValueError:
            raise UserError(_("Informe a data de nascimento.")) from None
        hoje = registro._gz_empresa()._gz_hoje()
        idade = hoje.year - nascimento.year - ((hoje.month, hoje.day) < (nascimento.month, nascimento.day))
        if idade < 18:
            raise UserError(_("O titular precisa ser maior de idade."))
        if idade > 120:
            raise UserError(_("Confira a data de nascimento."))
        sexo = dados.get("sexo")
        if sexo not in ("M", "F", "O"):
            raise UserError(_("Informe o sexo."))
        # FN1 (2110b): o e-mail é OBRIGATÓRIO no site — no cadastro novo e na correção dos dados
        # do pedido (as duas vêm por aqui). O pedido antigo sem e-mail não trava a aprovação nem o
        # balcão: só o envio pelo site exige.
        email = dados.get("email")
        email = email.strip() if isinstance(email, str) else ""
        if not email and registro.t_email:
            # FW2 (22/10/2026): o e-mail vem da tela do celular (CPF → celular e e-mail → código)
            # e não é pedido de novo nos dados; continua obrigatório (é o mesmo campo).
            email = registro.t_email
        motivo_sem_email = " ".join(sem_email_motivo.split()) \
            if isinstance(sem_email_motivo, str) else ""
        sem_email = False
        if not email and motivo_sem_email:
            if len(motivo_sem_email) < SEM_EMAIL_MOTIVO_MINIMO:
                raise UserError(_("Escreva por que a pessoa não tem e-mail (pelo menos %s "
                                  "letras).") % SEM_EMAIL_MOTIVO_MINIMO)
            sem_email = motivo_sem_email[:SEM_EMAIL_MOTIVO_MAX]
        elif not email:
            raise UserError(_("Informe o seu e-mail (ex.: nome@gmail.com)."))
        elif len(email) > EMAIL_MAX or not EMAIL_RE.fullmatch(email):
            raise UserError(_("Confira o e-mail: ele precisa ter o @ e o final (ex.: "
                              "nome@gmail.com)."))
        if email and (pessoa is not None or registro.id) \
                and registro._gz_email_muda(email, pessoa=pessoa):
            # Obra 0811 (revisão do N2b, Importante 4): o e-mail de alguém da equipe não vira o do
            # titular — a frase pelo canal de quem digitou.
            registro._gz_conferir_email_digitado(email, canal=canal, pessoa=pessoa)
        cep = _digitos(dados.get("cep"))
        if len(cep) != 8:
            raise UserError(_("Informe o CEP (8 dígitos)."))
        endereco = " ".join((dados.get("endereco") or "").split())
        numero = " ".join((dados.get("numero") or "").split())
        cidade = " ".join((dados.get("cidade") or "").split())
        uf = (dados.get("uf") or "").strip().upper()
        if not endereco or not numero or not cidade or len(uf) != 2:
            raise UserError(_("Complete o endereço: rua, número, cidade e UF."))
        uc = _digitos(dados.get("uc"))
        if not 3 <= len(uc) <= 20:
            raise UserError(_("Informe o número da UC, que está na sua conta de luz."))
        fotos = {}
        faltam = []
        # 2010c: o tipo do documento decide se o verso é exigido (só RG); sem tipo (a página de
        # antes, ou o pedido de antes), o verso não é exigido.
        tipo_documento = self._gz_tipo_documento_valido(dados.get("tipo_documento"))
        if tipo_documento:
            fotos["tipo_documento"] = tipo_documento
        exige_verso = (tipo_documento or registro.tipo_documento) == "rg"
        # FM2: a selfie só com a chave da unidade ligada.
        exige_selfie = registro._gz_pedir_selfie()
        for campo, rotulo in self.FOTOS:
            if dados.get(campo):
                fotos.update(self._gz_valores_arquivo(campo, dados[campo], _(rotulo)))
            elif campo == "foto_documento_verso" and not exige_verso:
                continue
            elif campo == "foto_selfie" and not exige_selfie:
                continue
            elif not registro[campo]:
                faltam.append(_(rotulo))
        if faltam and not documentos_depois:
            raise UserError(_("Envie %s.") % faltam[0])
        fotos["documentos_pendentes"] = bool(faltam)
        return dict(fotos, t_nome=nome.title() if nome.isupper() or nome.islower() else nome,
                    t_nascimento=nascimento, t_sexo=sexo, t_email=email or False,
                    t_sem_email_motivo=sem_email,
                    t_cep=cep, t_endereco=endereco, t_numero=numero,
                    t_complemento=" ".join((dados.get("complemento") or "").split()) or False,
                    t_bairro=" ".join((dados.get("bairro") or "").split()) or False,
                    t_cidade=cidade, t_uf=uf, t_uc=uc)

    def _gz_alertas_do_cadastro(self):
        """O que a conferência precisa olhar — sem travar a pessoa."""
        self.ensure_one()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if self.t_uc and Vinculo.search_count([
                ("numero_identificacao", "=", self.t_uc), ("tipo_titularidade", "=", "titular"),
                ("convenio_id", "=", self.convenio_id.id), ("ativo", "=", True)]):
            self._gz_alertar(_("A UC %s já é usada por outro titular deste convênio.") % self.t_uc)

    def _gz_dados_do_contato(self):
        self.ensure_one()
        pais = self.env.ref("base.br", raise_if_not_found=False)
        estado = self.env["res.country.state"].sudo().search(
            [("code", "=", self.t_uf), ("country_id", "=", pais.id if pais else False)], limit=1)
        return {
            "phone": self._gz_celular_formatado(),
            "email": self.t_email or False,
            "zip": "%s-%s" % (self.t_cep[:5], self.t_cep[5:]) if self.t_cep else False,
            "street": "%s, %s" % (self.t_endereco, self.t_numero) if self.t_endereco else False,
            "street2": " · ".join(x for x in (self.t_complemento, self.t_bairro) if x) or False,
            "city": self.t_cidade or False, "state_id": estado.id or False,
            "country_id": pais.id if pais else False,
            "data_nascimento": self.t_nascimento or False, "sexo": self.t_sexo or False,
        }

    def _gz_cadastrar_titular(self):
        """Na hora do envio: o titular PENDENTE e o vínculo INATIVO (sem
        evento e sem taxa), e o termo de adesão da família."""
        self.ensure_one()
        registro = self.sudo()
        if not registro.t_nome:
            raise UserError(_("Complete os seus dados antes de continuar."))
        Partner = self.env["res.partner"].sudo()
        dados = registro._gz_dados_do_contato()
        # Já era paciente (sem ser titular) E provou pelo celular DO CADASTRO: reaproveita. Com
        # outro celular (ou sem celular no cadastro), `titular_id` fica vazio (A1): o termo sai
        # com os dados digitados, e o cadastro existente só entra na aprovação.
        titular = registro.titular_id
        registro._gz_alerta_duplicidade()
        if not titular:
            cpf = registro.cpf
            # Sem `image_1920` (LGPD R3, 15/10/2026): a selfie serve só à conferência; como
            # foto do contato, ela ia para listas, chatter e e-mails de todo usuário interno.
            titular = Partner.with_context(**{MARCA_PENDENTE: MARCA}).create(dict(
                dados, name=registro.t_nome, is_company=False, is_paciente=False,
                gz_cadastro_pendente=True,
                vat="%s.%s.%s-%s" % (cpf[:3], cpf[3:6], cpf[6:9], cpf[9:]))).with_env(Partner.env)
            registro.titular_criado = True
            if registro.cadastro_existente_id:
                registro._gz_alertar(_(
                    "Este CPF já tem cadastro na clínica (%s), e o celular confirmado não é o do "
                    "cadastro: confira o documento e a selfie. Até a aprovação, o pedido usa só os "
                    "dados digitados; na aprovação, passa para o cadastro existente.")
                    % registro.cadastro_existente_id.name)
        empresa = registro.convenio_id.convenio_company_id or self.env.company
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_company(empresa) \
            .with_context(gz_transferencia=MARCA).create({
                "paciente_id": titular.id, "convenio_id": registro.convenio_id.id,
                "tipo_titularidade": "titular", "numero_identificacao": registro.t_uc,
                "ativo": False, "aguardando_aprovacao": True})
        registro.write({"titular_id": titular.id, "titular_vinculo_id": vinculo.id})
        # O termo de ADESÃO da família (forçado: o cadastro sempre assina). A
        # inclusão dos dependentes, logo depois, ENTRA nele.
        with self.env.cr.savepoint():
            vinculo.with_company(empresa)._gz_termo_novo("adesao", forcar=True)
        registro._gz_avisar_multa_em_aberto()
        return vinculo

    # ── D5 (onda 2, O2D): readesão com multa de contrato anterior em aberto ──────────
    gz_multa_em_aberto = fields.Boolean(
        "Multa de contrato anterior em aberto", compute="_compute_gz_multa_em_aberto",
        compute_sudo=True,
        help="A pessoa deste pré-cadastro tem multa de contrato anterior em aberto neste "
             "convênio. Não muda a aprovação: o gestor registra se foi quitada, parcelada ou "
             "perdoada.")

    def _compute_gz_multa_em_aberto(self):
        for registro in self:
            registro.gz_multa_em_aberto = bool(registro.id) and bool(
                registro._gz_multas_em_aberto_do_pedido())

    def _gz_pessoa_do_pedido(self):
        """Quem é a pessoa do pré-cadastro: o cadastro que já existe com o CPF (o pedido usa
        um contato pendente até a aprovação, A1) ou o titular do pedido."""
        self.ensure_one()
        registro = self.sudo()
        if registro.titular_criado:
            return registro.cadastro_existente_id
        return registro.titular_id

    def _gz_multas_em_aberto_do_pedido(self):
        """As multas de contrato anterior em aberto da pessoa deste pré-cadastro no convênio
        (a regra é do `gz_clinica`, `gz_multas_em_aberto`). Inclusão: nada (não é readesão)."""
        self.ensure_one()
        registro = self.sudo()
        pessoa = registro._gz_pessoa_do_pedido()
        if registro.tipo != "cadastro" or not pessoa or not registro.convenio_id:
            return []
        return self.env["gz.clinica.paciente.convenio"].sudo().gz_multas_em_aberto(
            pessoa, registro.convenio_id)

    def _gz_avisar_multa_em_aberto(self):
        """No envio do pré-cadastro: a readesão com multa de contrato anterior em aberto. SÓ
        INFORMA (dono, 24/11 19:09: ninguém fica de fora esperando) — o alerta no pedido; a
        aprovação segue normal e, nela, a multa vai à fila "a conferir" do gestor (`gz_clinica`,
        `_gz_registrar_multa_em_aberto`). Nada é dito à pessoa na página."""
        self.ensure_one()
        registro = self.sudo()
        pendencias = registro._gz_multas_em_aberto_do_pedido()
        if not pendencias:
            return False
        registro._gz_alertar(_("Readesão: há uma multa do contrato anterior (%s). O gestor vai "
                               "tratar; a aprovação segue normalmente.")
                             % "; ".join(p["texto"] for p in pendencias))
        return True

    def action_gz_multa_em_aberto(self):
        """"Multa de contrato anterior" no pedido (gestor): o mesmo assistente do contrato
        encerrado, para a pessoa deste pré-cadastro."""
        self.ensure_one()
        # o papel e o acesso ao pedido ANTES do `sudo` (o registro em si é do gestor)
        if not self.env["gz.clinica.paciente.convenio"]._gz_pode_isentar():
            raise AccessError(_("Registrar a multa de contrato anterior é do gestor da unidade ou "
                                "do administrador."))
        self.check_access("read")
        registro = self.sudo()
        pessoa = registro._gz_pessoa_do_pedido()
        if not pessoa or not registro.convenio_id:
            raise UserError(_("Este pedido não é readesão de um cadastro existente."))
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", pessoa.id), ("convenio_id", "=", registro.convenio_id.id),
            ("tipo_titularidade", "=", "titular"), ("ativo", "=", False)],
            order="id desc", limit=1)
        if not vinculo:
            raise UserError(_("%s não tem contrato encerrado neste convênio.") % pessoa.name)
        return vinculo.with_env(self.env).action_gz_multa_em_aberto()

    def _gz_alerta_duplicidade(self):
        """Mesmo nome e nascimento de alguém já cadastrado, com OUTRO CPF:
        pode ser a mesma pessoa com o CPF digitado errado."""
        self.ensure_one()
        if not (self.t_nome and self.t_nascimento):
            return
        parecidos = self.env["res.partner"].sudo().search([
            ("name", "=ilike", self.t_nome), ("data_nascimento", "=", self.t_nascimento),
            ("id", "!=", self.titular_id.id or 0)], limit=3)
        for p in parecidos:
            if _digitos(p.vat) != self.cpf:
                self._gz_alertar(_("Possível duplicidade: %(n)s (nascido em %(d)s) já está "
                                   "cadastrado com outro CPF.") % {
                                       "n": p.name, "d": self.t_nascimento.strftime("%d/%m/%Y")})

    # ── Pedir documento (02/10/2026); vários links (F7) e aviso (F4), 15/10/2026 ──
    def _gz_docs_tokens_validos(self, agora=None):
        """As impressões dos links de documentos ainda no prazo, da mais antiga para a mais
        nova: [{"h": impressão HMAC, "e": vence em (UTC, "AAAA-MM-DD HH:MM:SS")}]. O texto da
        data se compara como data (formato fixo); entrada malformada é ignorada."""
        self.ensure_one()
        limite = fields.Datetime.to_string(agora or fields.Datetime.now())
        return [{"h": item["h"], "e": item["e"]} for item in (self.sudo().docs_tokens or [])
                if isinstance(item, dict) and isinstance(item.get("h"), str)
                and isinstance(item.get("e"), str) and item["e"] >= limite]

    def _gz_docs_vence(self, agora=None):
        """Até quando vale um link de documentos criado `agora` (UTC sem fuso; padrão: agora):
        o fim do `DOCS_DIAS`º dia na hora LOCAL da unidade do pedido — a mensagem diz "vale até
        dd/mm", e o link vale esse dia inteiro. Devolve UTC sem fuso."""
        self.ensure_one()
        fuso = self.sudo()._gz_empresa()._gz_fuso()
        local = pytz.utc.localize(agora or fields.Datetime.now()).astimezone(fuso)
        fim = fuso.localize(datetime.combine(local.date() + timedelta(days=DOCS_DIAS),
                                             time(23, 59, 59)))
        return fim.astimezone(pytz.utc).replace(tzinfo=None)

    def _gz_link_documentos(self, pedidos=None, desde=None):
        """Link para a pessoa enviar SÓ os documentos pedidos (`pedidos`: campos de FOTOS; sem
        a lista, os já pedidos ou, se nada foi pedido, os que faltam). Vale até
        `_gz_docs_vence(desde)` — `desde` (padrão: agora) é o instante da mensagem que leva o
        link, o mesmo da data que ela mostra.

        Vários links valem ao mesmo tempo (F7): o lembrete ou o pedido novo não mata o link da
        mensagem anterior — cada um tem os seus 7 dias, e valem no máximo 10 (o mais antigo
        sai). Só a impressão fica gravada; o link existe só aqui. O pedido de documentos é um
        só: a lista nova substitui a anterior, e qualquer link válido abre a página com ela."""
        self.ensure_one()
        registro = self.sudo()
        if pedidos is None:
            pedidos = registro._gz_docs_pedidos_lista() or registro._gz_fotos_faltando()
        agora = fields.Datetime.now()
        validos = registro._gz_docs_tokens_validos(agora)
        vals = {}
        if registro.docs_hash or registro.docs_expira:
            # O link de antes da versão (um só, em `docs_hash`) entra na lista com o prazo
            # que já tinha; vencido, só sai.
            if registro.docs_hash and registro.docs_expira and registro.docs_expira >= agora:
                validos.insert(0, {"h": registro.docs_hash,
                                   "e": fields.Datetime.to_string(registro.docs_expira)})
            vals.update(docs_hash=False, docs_expira=False)
        token = secrets.token_urlsafe(24)
        validos.append({"h": self._gz_hash("docs:" + token),
                        "e": fields.Datetime.to_string(registro._gz_docs_vence(desde or agora))})
        vals.update(docs_tokens=validos[-DOCS_LINKS_MAX:], docs_pedidos=",".join(pedidos),
                    documentos_pendentes=True)
        registro.write(vals)
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/adesao/documentos/%s/%s" % (base, self.id, token)

    def _gz_docs_token_ok(self, token):
        """O token abre a página de documentos? Qualquer link ainda no prazo (F7) — e o de
        antes da versão, até vencer —, só com o pedido em andamento."""
        self.ensure_one()
        registro = self.sudo()
        if not token or len(token) > 100 or registro.estado in ("concluida", "cancelada"):
            return False
        impressao = self._gz_hash("docs:" + token)
        agora = fields.Datetime.now()
        candidatos = [item["h"] for item in registro._gz_docs_tokens_validos(agora)]
        if registro.docs_hash and registro.docs_expira and registro.docs_expira >= agora:
            candidatos.append(registro.docs_hash)
        valido = False
        for candidato in candidatos:                 # todos comparados: tempo constante
            valido = hmac.compare_digest(candidato, impressao) or valido
        return valido

    def _gz_receber_documentos(self, token, arquivos, tipo_documento=None):
        """Grava os documentos que chegaram pelo link. {campo: base64}; `tipo_documento`: o tipo
        escolhido na página, quando o documento foi pedido."""
        self.ensure_one()
        if not self._gz_docs_token_ok(token):
            raise UserError(_("Este link venceu. Peça um novo à equipe."))
        pedidos = self._gz_docs_pedidos_lista()
        return self._gz_gravar_documentos(pedidos, arquivos, tipo_documento)

    @api.model
    def _gz_campos_da_pagina(self, pedidos):
        """Os campos que a página de documentos recebe para `pedidos`: o documento leva junto o
        verso (a pessoa escolhe RG na página e manda os dois de uma vez)."""
        campos = list(pedidos)
        if "foto_documento" in campos and "foto_documento_verso" not in campos:
            campos.append("foto_documento_verso")
        if self and len(self) == 1 and not self._gz_pedir_selfie():
            campos = [c for c in campos if c != "foto_selfie"]      # FM2: sem a chave, sem selfie
        return [campo for campo, _rotulo in self.FOTOS if campo in campos]

    #: o que a página de documentos mostra em cada campo (2010c): rótulo, o que o seletor de
    #: arquivo aceita e a câmera que o celular abre. Conta e documento aceitam PDF: sem `capture`,
    #: o celular oferece a câmera OU os arquivos (com `capture`, só a câmera — e o PDF não chega).
    PAGINA_CAMPOS = {
        "foto_conta": {"rotulo": "Foto ou PDF da conta de luz",
                       "aceita": "image/*,application/pdf", "camera": False},
        "foto_documento": {"rotulo": "Foto do documento, ou o PDF da CNH digital ou da identidade "
                                     "digital", "aceita": "image/*,application/pdf",
                           "camera": False},
        "foto_documento_verso": {"rotulo": "Foto do verso do RG", "aceita": "image/*",
                                 "camera": "environment"},
        "foto_selfie": {"rotulo": "Selfie (foto do seu rosto)", "aceita": "image/*",
                        "camera": "user"},
    }

    def _gz_itens_da_pagina(self, pedidos):
        """Os campos da página de documentos para `pedidos`, na ordem de FOTOS: [{campo, rotulo,
        aceita, camera, opcional}]. O verso que a equipe não pediu vem junto do documento, como
        opcional ("só se o documento for RG")."""
        self.ensure_one()
        itens = []
        for campo in self._gz_campos_da_pagina(pedidos):
            item = dict(self.PAGINA_CAMPOS[campo], campo=campo, opcional=campo not in pedidos)
            item["rotulo"] = _(item["rotulo"])
            if item["opcional"]:
                item["rotulo"] = _("%s (só se o documento for RG)") % item["rotulo"]
            itens.append(item)
        return itens

    def _gz_gravar_documentos(self, pedidos, arquivos, tipo_documento=None):
        """Grava as fotos de `pedidos` (campos de FOTOS) que chegaram em `arquivos` ({campo:
        base64}) — pelo link de documentos (os que a equipe pediu) ou pela página do bilhete da
        tela final (os que faltam no pedido) — e avisa a equipe. Continua pedido o que veio
        nesta página e não chegou, e o que a equipe pediu e não chegou (`docs_pedidos`). True
        quando não falta mais nada: aí nenhum link de documentos continua abrindo a página.

        2010c: com o documento pedido, a página manda o tipo (CNH, RG, CIN) e pode mandar o verso.
        RG sem verso continua pedido (o verso entra em `docs_pedidos`); o documento novo que não é
        RG tira o verso do que falta."""
        self.ensure_one()
        registro = self.sudo()
        registro._gz_travar_para_o_fato()        # FN5: a linha do pedido antes de tudo
        valores = {}
        aceitos = self._gz_campos_da_pagina(pedidos)
        tipo = self._gz_tipo_documento_valido(tipo_documento)
        for campo, rotulo in self.FOTOS:
            if campo in aceitos and arquivos.get(campo):
                valores.update(self._gz_valores_arquivo(campo, arquivos[campo], _(rotulo),
                                                        DOCS_MAX_BYTES))
        fotos = [campo for campo, _rotulo in self.FOTOS if campo in valores]
        if not fotos:
            raise UserError(_("Escolha as fotos pedidas antes de enviar."))
        if tipo and "foto_documento" in valores:
            valores["tipo_documento"] = tipo
        tipo_final = valores.get("tipo_documento") or registro.tipo_documento
        ainda_pedidos = [c for c in registro._gz_docs_pedidos_lista() if c not in valores]
        faltam = ainda_pedidos + [c for c in pedidos if c not in valores and c not in ainda_pedidos]
        verso = "foto_documento_verso"
        if tipo_final == "rg" and not (valores.get(verso) or registro[verso]):
            for lista in (ainda_pedidos, faltam):
                if verso not in lista:
                    lista.append(verso)
        elif "foto_documento" in valores and tipo_final != "rg":
            ainda_pedidos = [c for c in ainda_pedidos if c != verso]
            faltam = [c for c in faltam if c != verso]
        recebidos = ", ".join(_(r) for c, r in self.FOTOS if c in valores)
        valores.update({"docs_pedidos": ",".join(ainda_pedidos),
                        "documentos_pendentes": bool(faltam)})
        if not faltam:
            # Chegou tudo o que foi pedido: nenhum link precisa continuar abrindo a página.
            valores.update({"docs_tokens": False, "docs_hash": False, "docs_expira": False})
        registro.write(valores)
        if not faltam and registro.tipo == "cadastro" and not registro._gz_fotos_faltando():
            registro._gz_funil_marcar("documentos")       # FM2: a medição do funil
        registro._gz_alertar(_("Documentos recebidos pelo link: %s — conferir.") % recebidos)
        registro._gz_avisar_documentos_recebidos(
            recebidos, [_(r) for c, r in self.FOTOS if c in faltam])
        return not faltam

    def _gz_avisar_documentos_recebidos(self, recebidos, faltam):
        """F4: o documento que chegou pelo link avisa os responsáveis da unidade (notificação na
        caixa de entrada e a linha no chatter) e, com o pedido na conferência, o prazo recomeça
        a contar da chegada — sem atraso nem escalonamento pendurados no prazo velho, e com a
        atividade de conferir de cada responsável no dia novo. Antes da assinatura não há prazo
        correndo: só o aviso."""
        self.ensure_one()
        registro = self.sudo()
        responsaveis = registro._gz_empresa()._gz_adesao_responsaveis()
        quem = registro.t_nome or registro.titular_id.name or ""
        corpo = self.env._("📎 Documentos recebidos pelo link: %(d)s (%(p)s, %(n)s).",
                           d=recebidos, p=registro.name or "", n=quem)
        if faltam:
            corpo += " " + self.env._("Ainda falta: %s.", ", ".join(faltam))
        if registro.estado == "pendente":
            prazo = registro._gz_prazo(fields.Datetime.now())
            registro.write({"prazo_em": prazo, "atrasada": False, "escalada_em": False})
            corpo += " " + self.env._("O prazo para conferir recomeçou: até %s.",
                                      registro._gz_hora_local(prazo))
            tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
            dia = fields.Date.to_date(registro._gz_hora_local(prazo, "%Y-%m-%d"))
            for usuario in responsaveis:
                existente = registro.activity_ids.filtered(
                    lambda a, u=usuario: a.user_id == u
                    and (not tipo or a.activity_type_id == tipo))
                if existente:
                    existente.write({"date_deadline": dia})
                    continue
                registro.activity_schedule(
                    activity_type_id=tipo.id if tipo else False, user_id=usuario.id,
                    summary=self.env._("Conferir documentos: %s", quem or registro.name),
                    date_deadline=dia)
        registro.message_post(
            body=corpo, subject=self.env._("Documentos recebidos"),
            message_type="notification", subtype_xmlid="mail.mt_comment",
            partner_ids=responsaveis.partner_id.ids,
            author_id=self.env.ref("base.partner_root").id)

    def _gz_termo_do_titular(self):
        self.ensure_one()
        if not self.titular_vinculo_id:
            return self.env["gz.contrato"]
        return self.env["gz.contrato"].sudo().search([
            ("vinculo_id", "=", self.titular_vinculo_id.id),
            ("estado", "not in", ("cancelado", "recusado", "nao_aplica"))],
            order="id desc", limit=1)

    def _gz_ativar_titular(self):
        """Na aprovação: o contato vira paciente e o vínculo é ativado — e só
        AGORA corre a adesão (plano vigente, contrato começando hoje, taxa).

        Onda c1 (17/10/2026):
        * M6/A1 — o pedido nasceu com um contato pendente, mas há um PACIENTE ATIVO com o mesmo
          CPF (o cadastro que já existia e não foi provado pelo celular dele, ou um criado no
          balcão enquanto o pedido esperava): o pedido passa para esse cadastro
          (`_gz_usar_cadastro_existente`), em vez de travar na regra de CPF único;
        * A1 — nome digitado que não confere com o do cadastro: nada é gravado nele sem a
          confirmação explícita da equipe (`action_gz_confirmar_titular`)."""
        self.ensure_one()
        if self.titular_criado:
            existente = self._gz_paciente_do_cpf() or self._gz_cadastro_existente_arquivado()
            if existente:
                self._gz_conferir_nome(existente)
                self._gz_usar_cadastro_existente(existente)
        else:
            self._gz_conferir_nome(self.titular_id)
        titular = self.titular_id.sudo()
        if not self.titular_criado:
            # Paciente que já existia: os dados do cadastro só entram AGORA,
            # e só onde estavam vazios (auditoria de 02/10/2026: o envio
            # gravava no cadastro real — o celular de um impostor, por
            # exemplo — antes de qualquer conferência). Obra 0811 (ENG-CONTATO-4): o celular
            # e o e-mail NUNCA por aqui — só pelo método único do núcleo, com a prova do pedido
            # (`_gz_celular_na_aprovacao`).
            titular.write({k: v for k, v in self._gz_dados_do_contato().items()
                           if k not in ("phone", "email") and v and not titular[k]})
        if titular.gz_cadastro_pendente or not titular.is_paciente:
            titular.with_context(**{MARCA_PENDENTE: MARCA}).write(
                {"is_paciente": True, "gz_cadastro_pendente": False, "active": True})
        vinculo = self.titular_vinculo_id.sudo()
        if not vinculo.ativo:
            vinculo.with_context(gz_adesao_nova=MARCA, gz_termos_desligados=MARCA).write(
                {"ativo": True, "aguardando_aprovacao": False})
            # FP1 (gancho H8; N11): o termo de adesão foi assinado ANTES da aprovação, com o
            # vínculo ainda inativo, e o aceite foi gravado ali. Ativar o titular é a adesão nova
            # (`_gz_readesao` do gz_clinica), que REABRE o aceite — o contrato ficava "pendente"
            # e a multa de permanência, zero. Reaplica o efeito da adesão assinada deste pedido,
            # com o PDF assinado como prova. Daqui em diante; os aprovados antes não mudam (A5).
            self._gz_reaplicar_aceite_assinado()

    def _gz_reaplicar_aceite_assinado(self):
        """O aceite do titular de novo, pelo termo de ADESÃO assinado deste pedido (H8). Sem
        termo assinado, ou com o aceite já registrado, nada muda."""
        self.ensure_one()
        vinculo = self.titular_vinculo_id.sudo()
        if not vinculo or vinculo.aceite_estado == "aceito":
            return False
        assinados = self._gz_termos().filtered(
            lambda c: c.estado == "assinado" and c.vinculo_id == vinculo and c._gz_eh_adesao())
        for contrato in assinados.sorted("id", reverse=True)[:1]:
            contrato.sudo()._gz_efeito_adesao()
        return bool(assinados)

    # ── Retomada do cadastro (02/10/2026) ─────────────────────────────
    # A mensagem de quem parou no meio sai pela FILA (15/10/2026): momento
    # `retomada_cadastro` (captação: respeita o SAIR), registrado pelo
    # `_cron_recuperar`; a variável `{link}` chama `_gz_link_retomada` no envio.
    # O antigo `_gz_lembrar_cadastro`, que enviava na hora, saiu.
    def _gz_link_retomada(self):
        """Link de uso único, 3 dias: volta à MESMA solicitação, no ponto
        em que a pessoa parou. Só o hash fica guardado."""
        self.ensure_one()
        token = secrets.token_urlsafe(24)
        self.sudo().write({"retomada_hash": self._gz_hash("retomada:" + token),
                           "retomada_expira": fields.Datetime.now() + timedelta(days=RETOMADA_DIAS)})
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/adesao/r/%s/%s" % (base, self.id, token)

    def _gz_retomar(self, token):
        """Devolve o token de acesso da página, ou levanta UserError. O link
        de retomada se consome no uso."""
        self.ensure_one()
        registro = self.sudo()
        if (registro.estado != "identificada" or not registro.retomada_hash
                or not registro.retomada_expira or registro.retomada_expira < fields.Datetime.now()
                or not hmac.compare_digest(registro.retomada_hash,
                                           self._gz_hash("retomada:" + (token or "")))):
            raise UserError(_("Este link venceu ou já foi usado."))
        acesso = secrets.token_urlsafe(24)
        registro.write({"retomada_hash": False, "retomada_expira": False,
                        "acesso_hash": self._gz_hash(acesso)})
        return acesso

    # ── O canal da assinatura (02/10/2026) ────────────────────────────
    def _gz_canal_da_assinatura(self, contrato):
        """O termo vai pelo WhatsApp ao CELULAR CONFIRMADO desta solicitação.

        O termo copia o telefone do CADASTRO para a parte contratante; com o
        titular reaproveitado (paciente antigo) ou quem trocou de número, o
        link ia para o celular antigo. Aqui, antes do envio, a parte
        contratante recebe o celular provado por código — só neste contrato:
        o cadastro do paciente não muda (isso é da conferência)."""
        self.ensure_one()
        celular = self._gz_celular_formatado()
        if not celular or not contrato or not contrato.envio_pendente:
            return False
        partes = contrato.sudo().parte_ids.filtered(
            lambda p: p.papel == "contratante" and p.partner_id == self.titular_id)
        mudar = partes.filtered(lambda p: _digitos(p.telefone)[-11:] != _digitos(celular)[-11:])
        if mudar:
            mudar.write({"telefone": celular})
        return bool(mudar)

    def _gz_celular_na_aprovacao(self):
        """Na APROVAÇÃO: o celular e o e-mail provados por código NESTE pedido passam a ser os do
        cadastro — pelo método único do núcleo (`res.partner._gz_atualizar_contato`,
        `como="aprovacao"`, com a prova do pedido: o registro da troca e o aviso ao contato
        anterior são dele). O celular, quando difere do cadastro; o e-mail, só onde o cadastro não
        tinha (como sempre). Sem prova (`_gz_prova_do_celular`, `_gz_prova_do_email`), ou recusado
        pelo núcleo, o cadastro NÃO muda: a aprovação segue, com o alerta "use Atualizar contato"
        no pedido. Antes da aprovação, nunca (um número só provado não prova a pessoa).

        Obra 0811 (ENG-CONTATO-4, item 12): gravava o celular direto, sem registro nem aviso, com
        o número antigo inteiro na nota; e o e-mail não provado entrava no cadastro."""
        self.ensure_one()
        registro = self.sudo()
        titular = registro.titular_id.sudo()
        if not titular:
            return False
        celular = _digitos(registro.celular)[-11:]
        muda_celular = len(celular) == 11 and chave_celular(celular) != chave_celular(
            titular.phone or "")
        email = (registro.t_email or "").strip()
        muda_email = bool(email) and not (titular.email or "").strip()
        if not muda_celular and not muda_email:
            return False
        if registro._gz_nome_diverge(titular) and not gz_marca(self.env, "gz_titular_confirmado"):
            # A1: o contato de quem digitou outro nome não entra no cadastro de outra pessoa.
            registro.message_post(
                body=self.env._("Contato não atualizado no cadastro de %(c)s: o nome digitado "
                                "(%(d)s) não confere.", c=titular.name, d=registro.t_nome),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=self.env.ref("base.partner_root").id)
            return False
        prova_celular = registro._gz_prova_do_celular() if muda_celular else False
        prova_email = registro._gz_prova_do_email() if muda_email else False
        sem_prova = []
        if muda_celular and not prova_celular:
            sem_prova.append(self.env._("o celular do pedido (%s)",
                                        registro._gz_celular_formatado() or celular))
        if muda_email and not prova_email:
            sem_prova.append(self.env._("o e-mail do pedido (%s)", email))
        prova = prova_celular or prova_email
        if prova_celular and prova_email:
            prova = dict(prova_celular, email=prova_email["email"],
                         texto="%s; %s" % (prova_celular["texto"], prova_email["texto"]))
        if prova:
            try:
                with self.env.cr.savepoint():
                    titular._gz_atualizar_contato(
                        celular=prova.get("celular"), email=prova.get("email"),
                        autor=self.env.user, unidade=registro._gz_empresa(), como="aprovacao",
                        prova=prova)
            except UserError as recusa:
                registro._gz_alertar_contato_nao_atualizado(
                    titular, str(recusa.args[0] if recusa.args else recusa))
                return False
        if sem_prova:
            registro._gz_alertar_contato_nao_atualizado(titular, self.env._(
                "sem código confirmado neste pedido para %s", " e ".join(sem_prova)))
        return bool(prova)

    def _gz_alertar_contato_nao_atualizado(self, titular, motivo):
        """O contato do pedido que a aprovação não pôs no cadastro: o alerta da conferência e a
        nota, com o caminho ("Atualizar contato", com a pessoa presente)."""
        self.ensure_one()
        texto = self.env._(
            "Contato não atualizado no cadastro de %(c)s na aprovação: %(m)s. Se for da pessoa, "
            "use \"Atualizar contato\", com ela presente.", c=titular.name, m=motivo.rstrip("."))
        self._gz_alertar(texto)
        self.sudo().message_post(body=texto, message_type="notification",
                                 subtype_xmlid="mail.mt_note",
                                 author_id=self.env.ref("base.partner_root").id)
        return True

    # ── Troca de celular na inclusão (1710c, FC5; auditoria de segurança da c1, C1-1) ──────
    # Quem sabe o CPF de um titular e diz "Não tenho mais esse número" (ou o titular está sem
    # celular no cadastro, A6) prova só o PRÓPRIO celular, não que é o titular. Até a c1, o pedido
    # seguia como qualquer inclusão: a tela final e o WhatsApp diziam o nome do titular, o termo de
    # inclusão (nome completo e UC) saía para esse celular assinar — em nome do titular — antes de
    # qualquer conferência. Agora: nenhum termo e nenhum dado do cadastro até a equipe confirmar
    # a troca com o titular ("Troca de celular confirmada"); só então o celular entra no cadastro,
    # o termo nasce e o "assinar" vai pela fila ao celular novo. O Aprovar recusa antes disso.
    def _gz_troca_a_confirmar(self):
        """A inclusão foi feita com um celular que não é o do cadastro do titular, e a equipe ainda
        não confirmou a troca de número."""
        self.ensure_one()
        registro = self.sudo()
        if registro.tipo != "inclusao" or not registro.troca_celular or registro.troca_confirmada_em:
            return False
        celular = _digitos(registro.celular)[-11:]
        return bool(celular) and celular != _digitos(registro.titular_id.phone)[-11:]

    @api.depends("tipo", "troca_celular", "troca_confirmada_em", "celular", "titular_id.phone",
                 "estado")
    def _compute_gz_troca_a_confirmar(self):
        for rec in self:
            rec.gz_troca_a_confirmar = False
            if not isinstance(rec.id, int) or rec.estado in ("concluida", "cancelada") \
                    or not rec._gz_troca_a_confirmar():
                continue
            titular = rec.sudo().titular_id
            if titular.phone:
                cadastro = self.env._("o cadastro de %s tem outro número", titular.name)
            else:
                cadastro = self.env._("o cadastro de %s está sem celular", titular.name)
            rec.gz_troca_a_confirmar = self.env._(
                "o pedido foi feito com o celular %(c)s, e %(d)s. Ninguém do pedido viu os dados "
                "do cadastro, e o termo ainda não foi enviado.",
                c=rec._gz_celular_formatado() or rec.celular, d=cadastro)

    def action_gz_confirmar_troca(self):
        """Botão "Troca de celular confirmada": o TITULAR está presente, a equipe conferiu o
        documento original com foto e ele confirma que o celular novo do pedido (o que recebeu e
        confirmou o código) é dele. O celular entra no cadastro pelo método único do núcleo
        (`_gz_confirmar_troca`), a confirmação fica no histórico do pedido e do cadastro, o termo
        nasce e o "assinar" vai pela fila ao celular novo. Quem pode alterar o pedido (a secretária
        da unidade inclusive) — o acesso é conferido ANTES do `sudo`."""
        self.check_access("write")
        usuario = self.env.user
        for rec in self.sudo():
            rec._gz_confirmar_troca(usuario)
        return True

    def _gz_confirmar_troca(self, usuario):
        """Obra 0811 (ENG-CONTATO-4; Q2): a troca vai pelo método único do núcleo
        (`res.partner._gz_atualizar_contato`, `como="presente"`, documento conferido) com a prova
        do pedido — o código confirmado SÓ no celular novo (`_gz_prova_do_celular`). Sem prova (o
        WhatsApp não levou o código), o cadastro não muda: "use Atualizar contato". Nunca mais
        "pelo telefone do cadastro". O resto (termo, "assinar") é o gancho da troca
        (`_gz_contato_trocado` → `_gz_troca_de_celular_resolvida`)."""
        self.ensure_one()
        registro = self.sudo()
        self.env.cr.execute("SELECT id FROM gz_clinica_adesao WHERE id = %s FOR UPDATE",
                            (registro.id,))
        registro.invalidate_recordset()
        if registro.estado not in ("aguardando_assinatura", "pendente") \
                or not registro._gz_troca_a_confirmar():
            raise UserError(self.env._("Este pedido não tem troca de celular a confirmar."))
        titular = registro.titular_id.sudo()
        prova = registro._gz_prova_do_celular()
        if not prova:
            raise UserError(self.env._(
                "O celular deste pedido (%(c)s) não teve o código confirmado só nele, pelo "
                "WhatsApp: ele não entra no cadastro por aqui. Use \"Atualizar contato\" no "
                "cadastro de %(n)s, com a pessoa presente: o código vai ao celular novo.",
                c=registro._gz_celular_formatado() or registro.celular, n=titular.name))
        troca = titular.with_context(gz_contato_origem=self.env._(
            "Troca de celular do pedido %s", registro.name))._gz_atualizar_contato(
            celular=prova["celular"], autor=usuario, unidade=registro._gz_empresa(),
            como="presente", documento_conferido=True, prova=prova)
        registro.invalidate_recordset()
        if not registro.troca_confirmada_em:
            # O gancho já resolve a troca do pedido; aqui, só se ele não a viu (número noutro
            # formato no cadastro, por exemplo).
            registro._gz_troca_de_celular_resolvida(usuario, troca)
        return True

    def _gz_troca_de_celular_resolvida(self, usuario, troca):
        """A troca de celular da inclusão (C1-1) resolvida: o celular novo do pedido virou o do
        cadastro (`troca`, a troca de contato confirmada — pela "Troca de celular confirmada" ou
        pelo "Atualizar contato"). Registra quem confirmou, gera o termo e manda o "assinar" ao
        celular novo (ou, sem termo, segue na conferência). A nota NÃO leva o número anterior
        (Q13: só o administrador o vê, no registro da troca)."""
        self.ensure_one()
        registro = self.sudo()
        if registro.troca_confirmada_em or registro.estado not in ("aguardando_assinatura",
                                                                   "pendente"):
            return False
        titular = registro.titular_id.sudo()
        agora = fields.Datetime.now()
        nota = self.env._(
            "Troca de celular confirmada com o titular por %(u)s em %(q)s: o celular %(n)s, "
            "confirmado por código no pedido %(p)s, passou a ser o do cadastro (%(t)s).",
            u=usuario.name, q=registro._gz_hora_local(agora),
            n=registro._gz_celular_formatado() or registro.celular, p=registro.name,
            t=troca.sudo().name or "")
        raiz = self.env.ref("base.partner_root").id
        titular.message_post(body=nota, message_type="notification", subtype_xmlid="mail.mt_note",
                             author_id=raiz)
        registro.write({"troca_confirmada_em": agora, "troca_confirmada_por_id": usuario.id})
        ja_assinado = bool(registro._gz_termos().filtered(lambda c: c.estado == "assinado"))
        erro = registro._gz_refazer_termos()
        novos = registro._gz_termos_a_assinar()
        autor = registro.with_context(gz_autor_id=usuario.partner_id.id)
        if novos:
            autor._gz_voltar_a_assinatura(nota + " " + self.env._(
                "Termo enviado para assinar: %s.", ", ".join(novos.mapped("display_name"))))
            # 2611a: a confirmação é um clique da equipe — o "assinar" sai como envio manual
            registro._gz_avisar("assinar", chave="assinar:troca:%s" % novos.sorted("id")[-1].id,
                                manual=True)
            return True
        if erro:
            registro.motivo_pendencia = "\n".join(
                m for m in (registro.motivo_pendencia, erro) if m)
        registro.message_post(body=nota, message_type="notification",
                              subtype_xmlid="mail.mt_note", author_id=usuario.partner_id.id)
        if not ja_assinado:
            # Sem termo (o envio automático do termo de inclusão está desligado na clínica): o
            # pedido segue na conferência, como qualquer inclusão sem termo.
            registro._gz_avisar("em_aprovacao", chave="em_aprovacao:troca")
        return True

    def _gz_conferir_troca(self):
        """Na aprovação: a troca de celular da inclusão tem de estar confirmada (C1-1)."""
        self.ensure_one()
        if self._gz_troca_a_confirmar():
            # Obra 0811 (Q2): a troca se confirma com o titular PRESENTE e o documento conferido —
            # nunca pelo telefone.
            raise UserError(self.env._(
                "Troca de celular a confirmar: %s Antes de aprovar, o titular vem à recepção com "
                "o documento com foto. É dele: use \"Troca de celular confirmada\" — o termo vai "
                "para ele assinar e, assinado, o pedido volta para aprovar. Não é dele: encerre o "
                "pedido.", self.gz_troca_a_confirmar or ""))
        return True

    # ── Quem prova o celular DO CADASTRO passa por cima (1710c, C1-4) ───────────────────────
    @api.model
    def _gz_trocas_a_superar(self, cpf, celular_cadastro):
        """Os pedidos abertos do CPF `cpf` (fora este, se for um registro) feitos com OUTRO
        celular, sem a troca confirmada — o pedido de quem sabia o CPF e não tinha o celular do
        cadastro. Quem acabou de provar `celular_cadastro` (o celular DO CADASTRO) passa por cima
        deles."""
        alvo = _digitos(celular_cadastro)[-11:]
        cpf = _digitos(cpf)
        if len(alvo) != 11 or len(cpf) != 11:
            return self.browse()
        # Só o celular de um CADASTRO de verdade com este CPF prova o dono — nunca o do contato
        # pendente que um pré-cadastro criou (é o celular de quem digitou).
        self.env["res.partner"].flush_model(["vat", "phone", "active", "gz_cadastro_pendente"])
        self.env.cr.execute("""
            SELECT phone FROM res_partner
             WHERE active = TRUE AND vat IS NOT NULL AND phone IS NOT NULL
               AND COALESCE(gz_cadastro_pendente, FALSE) = FALSE
               AND regexp_replace(vat, '\\D', '', 'g') = %s""", (cpf,))
        if alvo not in {_digitos(linha[0])[-11:] for linha in self.env.cr.fetchall()}:
            return self.browse()
        return self.sudo().search([
            ("cpf", "=", cpf), ("estado", "in", ("aguardando_assinatura", "pendente")),
            ("troca_celular", "=", True), ("troca_confirmada_em", "=", False),
            ("id", "not in", [i for i in self.ids if isinstance(i, int)])],
            order="id").filtered(lambda p: _digitos(p.celular)[-11:] != alvo)

    @api.model
    def _gz_superar_trocas(self, cpf, celular_cadastro, quem):
        """Encerra, SEM mensagem a ninguém (o celular daquele pedido não é o do dono do CPF), os
        pedidos de `_gz_trocas_a_superar`, com a nota de quem passou por cima (`quem`: a página
        ou o convite que provou o celular do cadastro, em palavras). Devolve os encerrados."""
        trocas = self._gz_trocas_a_superar(cpf, celular_cadastro)
        if not trocas:
            return trocas
        final = _digitos(celular_cadastro)[-4:]
        motivo = self.env._(
            "Encerrado sozinho: o dono do CPF confirmou o código no celular do cadastro (final "
            "%(f)s) em %(q)s, %(w)s, e este pedido tinha sido feito com outro celular, sem a "
            "troca confirmada. Ninguém foi avisado pelo WhatsApp.", f=final,
            q=trocas[:1]._gz_hora_local(fields.Datetime.now()), w=quem)
        for pedido in trocas:
            pedido.with_user(SUPERUSER_ID).with_context(gz_crm_perda="equipe")._gz_encerrar(
                motivo, momento="cancelado", avisar=False)
        return trocas

    # ── O CPF que já tem cadastro (onda c1: A1 e M6, 17/10/2026) ────────
    def _gz_paciente_do_cpf(self, gravar=True):
        """O PACIENTE ativo com o CPF deste pedido que não é o titular do pedido (o cadastro que
        já existia, ou um criado no balcão depois), ou vazio. `gravar`: manda ao banco o que está
        pendente antes da consulta (falso só dentro de um compute)."""
        self.ensure_one()
        digitos = _digitos(self.cpf)
        if len(digitos) != 11:
            return self.env["res.partner"]
        if gravar:
            self.env["res.partner"].flush_model(["vat", "active", "is_paciente", "is_company"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE active = TRUE AND is_paciente = TRUE AND COALESCE(is_company, FALSE) = FALSE
               AND vat IS NOT NULL AND regexp_replace(vat, '\\D', '', 'g') = %s AND id != %s
             ORDER BY id LIMIT 1""", (digitos, self.titular_id.id or 0))
        linha = self.env.cr.fetchone()
        return self.env["res.partner"].sudo().browse(linha[0]) if linha else self.env["res.partner"]

    def _gz_cadastro_existente_arquivado(self):
        """O4B: o cadastro ARQUIVADO que o pedido da recepção achou pelo CPF (`_gz_pedido_novo`,
        o ex-associado que volta) — o pedido passa para ele na aprovação, como com o ativo (nada
        duplicado; a ativação do vínculo desarquiva). Vazio se não é o caso."""
        self.ensure_one()
        existente = self.sudo().cadastro_existente_id.with_context(active_test=False)
        if not existente or existente.active or existente == self.titular_id \
                or _digitos(existente.vat) != _digitos(self.cpf):
            return self.env["res.partner"]
        return existente

    def _gz_nome_diverge(self, cadastro):
        """O nome digitado no pedido (`t_nome`) NÃO parece o do `cadastro`? Pelo critério do
        gz_clinica para nomes (`nomes_batem`: dois nomes em comum, sem acento e sem "da/de"):
        abreviação não acusa; "Maria Luiza Zomer" × "Geovane Zomer" acusa. Sem nome digitado
        (inclusão), nada a comparar."""
        self.ensure_one()
        from odoo.addons.gz_clinica.models.uc import nomes_batem
        return bool(self.t_nome and cadastro and cadastro.name
                    and not nomes_batem(self.t_nome, cadastro.name))

    def _gz_cadastro_a_conferir(self):
        """O cadastro com que o nome digitado é comparado: o titular do pedido, se ele já existia;
        senão, o paciente ativo com o mesmo CPF (o pedido passa para ele na aprovação)."""
        self.ensure_one()
        if self.tipo != "cadastro":
            return self.env["res.partner"]
        if not self.titular_criado:
            return self.titular_id.sudo()
        return self._gz_paciente_do_cpf(gravar=False)

    @api.depends("t_nome", "titular_id", "titular_criado", "estado", "cpf")
    def _compute_gz_titular_divergente(self):
        for rec in self:
            rec.gz_titular_divergente = False
            if not isinstance(rec.id, int) or rec.estado in ("concluida", "cancelada"):
                continue
            cadastro = rec._gz_cadastro_a_conferir()
            if rec._gz_nome_diverge(cadastro):
                rec.gz_titular_divergente = rec._gz_texto_nome_diverge(cadastro)

    def _gz_cpf_formatado(self):
        self.ensure_one()
        cpf = _digitos(self.cpf)
        return "%s.%s.%s-%s" % (cpf[:3], cpf[3:6], cpf[6:9], cpf[9:]) if len(cpf) == 11 else cpf

    def _gz_texto_nome_diverge(self, cadastro):
        self.ensure_one()
        return self.env._(
            "O nome digitado no pré-cadastro é \"%(d)s\", mas o CPF %(c)s é do cadastro de "
            "\"%(n)s\".", d=self.t_nome, n=cadastro.name, c=self._gz_cpf_formatado())

    def _gz_conferir_nome(self, cadastro):
        """A1: na aprovação, o nome digitado não confere com o do cadastro → nada é gravado nele e
        o Aprovar para, dizendo os dois nomes e as duas saídas. Com a confirmação explícita
        (contexto `gz_titular_confirmado`, do botão "É a mesma pessoa — aprovar"), segue, e a
        confirmação fica no histórico do pedido e do cadastro."""
        self.ensure_one()
        if not self._gz_nome_diverge(cadastro):
            return True
        texto = self._gz_texto_nome_diverge(cadastro)
        if not gz_marca(self.env, "gz_titular_confirmado"):
            raise UserError(self.env._(
                "%s Confira o documento e a selfie. Se for outra pessoa (CPF digitado errado), "
                "encerre o pedido. Se for a mesma pessoa (o nome mudou), use \"É a mesma pessoa — "
                "aprovar\".", texto))
        nota = self.env._("%(t)s Confirmado por %(u)s na aprovação: é a mesma pessoa.",
                          t=texto, u=self.env.user.name)
        raiz = self.env.ref("base.partner_root").id
        self.sudo().message_post(body=nota, message_type="notification",
                                 subtype_xmlid="mail.mt_note", author_id=raiz)
        cadastro.sudo().message_post(body=nota, message_type="notification",
                                     subtype_xmlid="mail.mt_note", author_id=raiz)
        return True

    def action_gz_confirmar_titular(self):
        """Botão "É a mesma pessoa — aprovar" (A1): a equipe conferiu o documento e confirma que o
        CPF de um cadastro com outro nome é mesmo de quem fez o pré-cadastro (nome mudou). É o
        Aprovar de sempre (`action_aprovar`: mesma permissão, mesmas regras), com a confirmação
        registrada. Confere o acesso ANTES de qualquer `sudo`."""
        self.check_access("write")
        return self.with_context(gz_titular_confirmado=MARCA).action_aprovar()

    def _gz_usar_cadastro_existente(self, existente):
        """O pré-cadastro passa para o cadastro que já tem o CPF (A1/M6): o vínculo do titular e o
        dos dependentes vão para ele, as indicações também, e o contato pendente criado pelo
        pedido é arquivado — nota no pedido e no cadastro. Recusa (com o caminho certo) quando o
        cadastro é dependente de outra família ou já é titular ativo deste convênio."""
        self.ensure_one()
        registro = self.sudo()
        pendente = registro.titular_id
        vinculo = registro.titular_vinculo_id
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if existente.gz_titular_familia_id:
            # Obra 0811 (BUG-11; O9: só o titular assina a saída): os 2 passos, no lugar do beco.
            raise UserError(self.env._(
                "O CPF deste pré-cadastro é de %(n)s, que é DEPENDENTE de outra família. Para "
                "seguir: 1) o titular dessa família assina a saída de %(n)s (Exclusão ou "
                "cancelamento); 2) com a saída assinada, aprove este pedido de novo.",
                n=existente.name))
        if vinculo and Vinculo.search_count([
                ("paciente_id", "=", existente.id), ("convenio_id", "=", vinculo.convenio_id.id),
                ("ativo", "=", True)]):
            raise UserError(self.env._(
                "%(n)s já tem vínculo ativo com %(c)s. Encerre este pré-cadastro e inclua os "
                "dependentes pelo cadastro existente.", n=existente.name,
                c=vinculo.convenio_id.display_name))
        if vinculo:
            registro._gz_passar_vinculo_do_pedido(vinculo, pendente, existente)
        registro.vinculo_ids.filtered(lambda v: v.titular_id == pendente).write(
            {"titular_id": existente.id})
        self.env["gz.clinica.indicacao"].sudo().search(
            [("indicador_id", "=", pendente.id)]).write({"indicador_id": existente.id})
        registro.write({"titular_id": existente.id, "titular_criado": False,
                        "cadastro_existente_id": existente.id})
        if pendente:
            pendente.write({"active": False})
        nota = self.env._(
            "O CPF %(c)s já tinha cadastro (%(n)s): o pedido %(p)s passou para ele na aprovação, "
            "e o contato criado pelo pedido foi arquivado.", c=registro._gz_cpf_formatado(),
            n=existente.name,
            p=registro.name)
        raiz = self.env.ref("base.partner_root").id
        registro.message_post(body=nota, message_type="notification",
                              subtype_xmlid="mail.mt_note", author_id=raiz)
        existente.message_post(body=nota, message_type="notification",
                               subtype_xmlid="mail.mt_note", author_id=raiz)
        return existente

    def _gz_passar_vinculo_do_pedido(self, vinculo, pendente, existente):
        """O vínculo de TITULAR que o próprio pedido criou passa do contato pendente para o
        cadastro que já tem o CPF (1710c, FC5; N1 da reauditoria c1 — BLOQUEANTE).

        A assinatura do termo registra o evento "aceite" no vínculo (`gz_clinica`,
        `aceite_contrato.gz_registrar_aceite`), e o `write` do vínculo (`vinculo_contrato.py`) não
        troca a pessoa de vínculo com histórico: a troca comum recusava DEPOIS de assinado — o
        paciente antigo com outro celular e o M6 (balcão) travavam na aprovação. O caminho de
        gravação de sistema do `gz_clinica` é o contexto `gz_transferencia` (o mesmo com que o
        pedido CRIA este vínculo, `_gz_cadastrar_titular`): ele pula TODAS as regras do `write` do
        vínculo (retroativo, trava da pessoa/convênio/titularidade, entrada e saída: eventos,
        multa, readesão) e os termos automáticos (`gz_contratos_clinica`). Por isso só vale aqui,
        só para `paciente_id`, e só no vínculo que nasceu neste pedido, no contato pendente dele,
        nunca ativado e cujo histórico é só o aceite deste termo. Os eventos não mudam (histórico
        imutável): o aceite fica registrado como foi feito, no vínculo que segue para o cadastro."""
        self.ensure_one()
        registro = self.sudo()
        vinculo = vinculo.sudo()
        alheio = vinculo.evento_ids.filtered(lambda e: e.tipo != "aceite")
        if (vinculo != registro.titular_vinculo_id or not registro.titular_criado
                or vinculo.paciente_id != pendente or not pendente.gz_cadastro_pendente
                or vinculo.ativo or not vinculo.aguardando_aprovacao
                or vinculo.tipo_titularidade != "titular" or alheio):
            raise UserError(self.env._(
                "O vínculo deste pré-cadastro (%(p)s) já não é só do pedido (tem histórico próprio "
                "ou já esteve ativo): ele não passa sozinho para o cadastro de %(n)s. Encerre o "
                "pedido e faça a adesão pela recepção, na ficha do paciente.", p=registro.name,
                n=existente.name))
        vinculo.with_context(gz_transferencia=MARCA).write({"paciente_id": existente.id})
        return vinculo

    # ── O termo assinado, por e-mail à unidade (03/10/2026) ───────────
    termo_enviado_unidade_em = fields.Datetime(
        "Termo enviado à unidade em", readonly=True, copy=False)

    def _gz_termo_assinado_pdf(self):
        """(conteúdo em base64, nome do arquivo) do termo ASSINADO. O módulo
        de assinatura monta o PDF final ANTES de avisar o contrato, então,
        quando a assinatura chega aqui, ele já existe."""
        self.ensure_one()
        termo = self.contrato_id.sudo()
        if termo.assinatura_meio == "papel":
            # FR9: assinado em papel, o termo anexado (foto ou PDF).
            final = termo._gz_documento_final()
            return (final["conteudo"], final["nome"]) if final else (False, False)
        pedido = termo.request_id
        if not pedido or not pedido.documento_assinado:
            return False, False
        nome = pedido.documento_assinado_nome or "%s-assinado.pdf" % (
            self.contrato_id.name or self.name or "termo").replace("/", "-")
        return pedido.documento_assinado, nome

    # ── Campos para os templates de e-mail (03/10/2026) ────────────────
    # Simples e sem underline, para usar ao editar o template na tela:
    # {{ object.gz_email_titular }}, <t t-out="object.gz_email_dependentes"/>...
    gz_email_titular = fields.Char(compute="_compute_gz_email")
    gz_email_dependentes = fields.Char(compute="_compute_gz_email")
    gz_email_situacao = fields.Char(compute="_compute_gz_email")
    gz_email_tipo = fields.Char(compute="_compute_gz_email")
    gz_email_link = fields.Char(compute="_compute_gz_email")

    def _compute_gz_email(self):
        situacoes = dict(self._fields["estado"].selection)
        tipos = dict(self._fields["tipo"].selection)
        for rec in self:
            rec.gz_email_titular = rec.t_nome or rec.titular_id.name or ""
            # Sem quem foi removido do pedido (10/10/2026).
            linhas = rec.dependente_ids.filtered(lambda l: l.situacao != "removido")
            rec.gz_email_dependentes = ", ".join(linhas.mapped("nome")) or _("nenhum")
            rec.gz_email_situacao = situacoes.get(rec.estado, "")
            rec.gz_email_tipo = tipos.get(rec.tipo, "")
            rec.gz_email_link = rec._gz_link() if rec.id else ""
