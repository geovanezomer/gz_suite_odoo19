# -*- coding: utf-8 -*-
"""Captura pelo balcão: os botões "Capturar" do pedido (2010c, FK3; prompt do dono, Fase 2, 2.4).

No formulário interno do pedido de cadastro novo, a recepção fotografa ali mesmo a conta de luz, o
documento (frente; o verso só com RG) e a selfie de quem está no balcão. Cada botão abre a câmera
guiada do `gz_clinica` (ação de cliente `gz_clinica.captura_foto`) no modo certo — `fatura` para a
conta, `documento` para a frente e o verso, `rosto` para a selfie — com `metodo` =
`gz_capturar_foto`: a ação NÃO grava o campo (eles são `readonly` e o pedido tem as regras de acesso
endurecidas); chama este método do servidor com `campo` e `dado` (o base64 do arquivo).

`gz_capturar_foto` é público (o JavaScript chama por RPC), por isso confere TUDO antes de gravar:

1. o pedido é da unidade de quem chama — `check_access("write")`: o ACL e a regra global por
   empresa do pedido (`security/regras.xml`, `regra_gz_adesao_empresa`), com as empresas marcadas
   no seletor (validadas pelo Odoo contra as Empresas permitidas);
2. o papel: recepção, gestor ou administrador (`GRUPOS_EQUIPE`). A secretária SÓ da conferência
   (`group_conferencia` sem papel da equipe) não captura: o fluxo dela é conferir e, faltando
   arquivo, "Pedir documento" — ela não grava campo nenhum do pedido (`conferencia.py`, `write`);
   a recepção que também confere tem o papel da recepção e captura;
3. o pedido: cadastro novo (o único que tem as fotos), ainda antes da aprovação
   (`ESTADOS_CAPTURA`: preenchendo, aguardando assinatura, pendente de conferência);
4. o campo, numa lista branca (as fotos do pedido, `FOTOS`); o verso só com o documento RG;
5. o arquivo, pela mesma validação da página (`_gz_arquivo_valido`, FJ2): foto de verdade, sem
   EXIF e na orientação certa; PDF só na conta e no documento.

Só depois grava, em `sudo` e com um contexto LIMPO (nada do contexto que veio do cliente entra na
gravação — idioma, fuso e as empresas já validadas, só), põe em dia o que ainda falta (a mesma
regra da página de documentos) e registra no histórico do pedido quem capturou e o quê (sem o
arquivo). Nenhuma marca de fluxo é lida nem posta aqui.

E fecha o atalho: fora de `sudo`, a equipe não grava as fotos (nem o tipo do arquivo ou do
documento) pelo `write` genérico — o ACL de escrita da recepção e do gestor deixava, por RPC, pôr
qualquer arquivo sem a validação e sem registro. Só o administrador continua podendo.
"""
import base64
import mimetypes

from odoo import _, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.mimetypes import guess_mimetype

from .cadastro import DOCS_MAX_BYTES, TIPOS_DOCUMENTO
from .conferencia import GRUPOS_EQUIPE

#: o pedido em que a recepção ainda captura: antes da aprovação (concluído, cancelado e o que ainda
#: espera o código ficam de fora)
ESTADOS_CAPTURA = ("identificada", "aguardando_assinatura", "pendente")
#: o modo da câmera guiada (`gz_clinica.captura_foto`) de cada campo
MODO_DO_CAMPO = {"foto_conta": "fatura", "foto_documento": "documento",
                 "foto_documento_verso": "documento", "foto_selfie": "rosto"}
#: o método que a ação chama para gravar (contrato da FK1: `orm.call(res_model, metodo, [res_id],
#: {campo, dado})`)
METODO_CAPTURA = "gz_capturar_foto"
#: o limite do arquivo: o da página de documentos — o "Enviar arquivo" da câmera manda o arquivo
#: original (a foto do celular, o PDF da CNH digital), sem redução no aparelho
CAPTURA_MAX_BYTES = DOCS_MAX_BYTES


class GzClinicaAdesaoCapturaBalcao(models.Model):
    _inherit = "gz.clinica.adesao"

    gz_admin_documentos = fields.Boolean(
        compute="_compute_gz_admin_documentos",
        help="2611e: o administrador pode trocar o tipo e os arquivos do documento deste cadastro "
             "já aprovado (os botões \"Capturar\" e o tipo editável no formulário).")

    def _compute_gz_admin_documentos(self):
        admin = self._gz_admin_troca_documento()
        for rec in self:
            rec.gz_admin_documentos = admin and rec.tipo == "cadastro" and rec.estado == "concluida"

    # ── Os documentos só pelo caminho que confere ─────────────────────
    def _gz_campos_dos_documentos(self):
        """As fotos do pedido, o tipo de cada arquivo e o tipo do documento: gravados só pelo
        servidor (página, link de documentos, captura do balcão — todos em `sudo`, depois da
        validação do arquivo)."""
        return set(dict(self.FOTOS)) | set(self.TIPO_DO_ARQUIVO.values()) | {"tipo_documento"}

    def write(self, vals):
        """Fora de `sudo`, ninguém da equipe grava as fotos do pedido direto (o `write`/`web_save`
        por RPC): os campos são `readonly` na tela, mas o ACL de escrita da recepção e do gestor
        deixava gravar por RPC um arquivo sem a validação (EXIF e GPS ficavam, PDF na selfie, HEIC)
        e sem o registro de quem pôs. O caminho é o botão "Capturar" (`gz_capturar_foto`). O
        administrador (`base.group_system`) continua podendo — é quem conserta dado à mão."""
        if (self and not self.env.su and self._gz_campos_dos_documentos() & set(vals)
                and not self.env.user.has_group("base.group_system")):
            raise AccessError(_("As fotos do pedido não se alteram direto: use o botão "
                                "\"Capturar\" do pedido (ele confere o arquivo e registra quem "
                                "capturou)."))
        if "tipo_documento" in vals and not self.env.su \
                and self.sudo().filtered(lambda r: r.estado == "concluida"):
            return self._gz_corrigir_tipo_documento(vals)
        return super().write(vals)

    def _gz_corrigir_tipo_documento(self, vals):
        """2611e: o administrador corrige o tipo do documento no formulário do pedido concluído (a
        secretária marcou CNH e a pessoa mandou o RG). Só um tipo válido, e fica no histórico — de
        quê para quê e quem. O verso passa a aparecer (RG) ou deixa de ser exigido (CNH, CIN);
        nada de termo, mensagem ou pendência."""
        novo = vals["tipo_documento"]
        if novo not in dict(TIPOS_DOCUMENTO):
            raise UserError(_("Escolha o tipo do documento: CNH, RG ou identidade nova (CIN)."))
        rotulos = dict(TIPOS_DOCUMENTO)
        antes = {rec.id: rec.tipo_documento for rec in self}
        res = super().write(vals)
        for rec in self.filtered(lambda r: antes[r.id] != novo):
            rec.sudo().message_post(
                body=_("📄 Tipo do documento corrigido de %(a)s para %(n)s por %(u)s. Sem termo "
                       "novo nem mensagem ao associado.%(v)s",
                       a=rotulos.get(antes[rec.id], _("não informado")), n=rotulos[novo],
                       u=self.env.user.name,
                       v=_(" Falta o verso do RG: use \"Capturar\" no quadro do verso.")
                       if novo == "rg" and not rec.foto_documento_verso else ""),
                subtype_xmlid="mail.mt_note")
        return res

    # ── Os botões "Capturar" (abrem a câmera guiada) ───────────────────
    def action_gz_capturar_conta(self):
        return self._gz_acao_captura("foto_conta")

    def action_gz_capturar_documento(self):
        return self._gz_acao_captura("foto_documento")

    def action_gz_capturar_verso(self):
        return self._gz_acao_captura("foto_documento_verso")

    def action_gz_capturar_selfie(self):
        return self._gz_acao_captura("foto_selfie")

    def _gz_acao_captura(self, campo):
        """A ação de cliente da câmera guiada para `campo`. Confere antes o mesmo que a gravação
        (`_gz_conferir_captura`): a câmera não abre para quem não poderia gravar."""
        self.ensure_one()
        self._gz_conferir_captura(campo)
        rotulo = self._gz_rotulo_captura(campo)
        return {
            "type": "ir.actions.client",
            "tag": "gz_clinica.captura_foto",
            "name": _("Capturar %(o)s — %(p)s", o=rotulo, p=self.name or ""),
            "target": "new",
            "params": {
                "res_model": self._name,
                "res_id": self.id,
                "field": campo,
                "modo": MODO_DO_CAMPO[campo],
                "metodo": METODO_CAPTURA,
                "record_name": self.name or "",
            },
            "context": {"dialog_size": "large", "footer": False},
        }

    # ── A gravação (o método que a câmera chama) ───────────────────────
    def gz_capturar_foto(self, campo, dado):
        """Grava em `campo` (uma foto do pedido) o arquivo `dado` (base64, com ou sem o prefixo
        `data:`) capturado no balcão. Público por RPC: confere unidade, papel, pedido, campo e
        arquivo ANTES de gravar em `sudo` (ver o topo do arquivo)."""
        self.ensure_one()
        self._gz_conferir_captura(campo)
        if not isinstance(dado, str) or not dado:
            raise UserError(_("A foto não chegou. Tire a foto de novo."))
        rotulo = self._gz_rotulo_captura(campo)
        valores = self._gz_valores_arquivo(campo, dado, rotulo, CAPTURA_MAX_BYTES)
        quem = self.env.user
        # Contexto limpo: só idioma, fuso e as empresas que o Odoo já validou. Nenhuma chave do
        # cliente (marcas, `tracking_disable`, `mail_*`…) chega à gravação nem ao histórico.
        limpo = {chave: self.env.context[chave] for chave in ("lang", "tz")
                 if chave in self.env.context}
        limpo["allowed_company_ids"] = self.env.companies.ids
        registro = self.with_context(limpo).sudo()
        registro._gz_travar_para_o_fato()        # FN5: a linha do pedido antes de gravar
        if registro.estado == "concluida":
            # 2611e: a troca depois da aprovação — a anterior vai para o histórico, e nada do
            # fluxo (pendências, links de documentos, funil) se mexe
            anterior = registro._gz_guardar_anterior(campo)
            registro.write(valores)
            registro.message_post(
                body=_("📄 %(o)s substituído(a) por %(u)s depois da aprovação%(a)s. Sem termo novo "
                       "nem mensagem ao associado.",
                       o=rotulo[:1].upper() + rotulo[1:], u=quem.name,
                       a=_(" (o arquivo anterior está anexado a esta nota)") if anterior else ""),
                attachments=anterior, subtype_xmlid="mail.mt_note")
            return True
        registro.write(valores)
        registro._gz_pendencias_depois_da_captura(campo)
        tipo = registro[self.TIPO_DO_ARQUIVO[campo]] if campo in self.TIPO_DO_ARQUIVO else False
        # Texto simples (o `message_post` escapa): quem capturou e o quê, nunca o arquivo.
        registro.message_post(
            body=_("📷 Capturado no balcão por %(u)s: %(o)s%(pdf)s.",
                   u=quem.name, o=rotulo, pdf=" (PDF)" if tipo == "pdf" else ""),
            subtype_xmlid="mail.mt_note")
        return True

    def _gz_conferir_captura(self, campo):
        """Unidade e papel de quem chama, o pedido e o campo — antes de qualquer `sudo`."""
        self.ensure_one()
        # 1. A unidade: o ACL e a regra por empresa do pedido (AccessError da regra).
        self.check_access("write")
        # 2. O papel: a equipe (recepção, gestor, administrador); a secretária só da conferência,
        #    não (o fluxo dela é "Pedir documento"). FP1 (H1): pelo gancho `_gz_pode_capturar`.
        if not self._gz_pode_capturar():
            raise AccessError(_("Só a recepção ou o gestor da unidade captura os documentos do "
                                "pedido. Para pedir um documento ao associado, use \"Pedir "
                                "documento\"."))
        # 3. O campo: só as fotos do pedido.
        if not isinstance(campo, str) or campo not in dict(self.FOTOS):
            raise UserError(_("Este campo não recebe captura."))
        registro = self.sudo()
        # 4. O pedido: cadastro novo, antes da aprovação.
        if registro.tipo != "cadastro":
            raise UserError(_("Só o pedido de cadastro novo tem os documentos do titular."))
        # 2611e (dono, 03/11): no pedido CONCLUÍDO, só o administrador troca o documento (o tipo
        # escolhido errado, a foto ruim ou vencida) — sem termo novo, sem mensagem, com a foto
        # anterior guardada no histórico (`_gz_guardar_anterior`). Cancelado: ninguém.
        if registro.estado == "concluida" and self._gz_admin_troca_documento():
            pass
        elif registro.estado in ("concluida", "cancelada"):
            raise UserError(_("Este pedido está encerrado (%s): os documentos não mudam mais.",
                              dict(registro._fields["estado"].selection)[registro.estado]))
        elif registro.estado not in ESTADOS_CAPTURA:
            raise UserError(_("Este pedido ainda não tem o código confirmado: capture depois."))
        # 5. O verso: só com o documento RG (CNH e identidade nova têm tudo na frente).
        if campo == "foto_documento_verso" and registro.tipo_documento != "rg":
            raise UserError(_("O verso só é pedido quando o documento é RG."))
        return True

    def _gz_pode_capturar(self):
        """O PAPEL de quem captura no balcão (FP1, gancho H1 da Gestão de Contratos): a equipe
        (`GRUPOS_EQUIPE`: recepção, gestor, administrador). Um módulo que chama a captura depois da
        PRÓPRIA porta (unidade e papel conferidos por ele) estende este método por herança — o
        `check_access("write")` de `_gz_conferir_captura` continua antes e barra o RPC de quem não
        tem acesso ao pedido (o portal por `call_kw` nunca chega aqui)."""
        return self.env.user.has_groups(",".join(GRUPOS_EQUIPE))

    def _gz_admin_troca_documento(self):
        """2611e: quem troca o documento do pedido JÁ APROVADO — só o administrador (decisão do
        dono, 03/11/2026). A recepção e o gestor seguem pelo fluxo antes da aprovação."""
        return self.env.user.has_group("base.group_system")

    def _gz_guardar_anterior(self, campo):
        """O arquivo que vai ser trocado, como anexo da nota do histórico: [(nome, bytes)] ou []
        (o dono decidiu guardar: é a prova do que se conferiu na aprovação)."""
        self.ensure_one()
        atual = self.sudo()[campo]
        if not atual:
            return []
        dado = base64.b64decode(atual)
        extensao = mimetypes.guess_extension(guess_mimetype(dado)) or ".bin"
        nome = "%s_anterior_%s%s" % (campo, fields.Datetime.now().strftime("%Y%m%d-%H%M"),
                                     ".jpg" if extensao == ".jpe" else extensao)
        return [(nome, dado)]

    def _gz_rotulo_captura(self, campo):
        return _(dict(self.FOTOS)[campo])

    def _gz_pendencias_depois_da_captura(self, campo):
        """O que ainda falta depois da captura — a mesma regra da página de documentos
        (`_gz_gravar_documentos`): o campo capturado sai da lista que a equipe pediu
        (`docs_pedidos`); sem mais nada pedido nem faltando, o pedido deixa de ter documentos
        pendentes e nenhum link de documentos continua abrindo a página. Pedido que não estava
        com documentos pendentes (ainda preenchendo, por exemplo) não muda: o envio da página
        decide."""
        self.ensure_one()
        if not (self.documentos_pendentes or self.docs_pedidos):
            return
        ainda_pedidos = [c for c in self._gz_docs_pedidos_lista() if c != campo]
        faltam = ainda_pedidos + [c for c in self._gz_fotos_faltando() if c not in ainda_pedidos]
        valores = {"docs_pedidos": ",".join(ainda_pedidos), "documentos_pendentes": bool(faltam)}
        if not faltam:
            valores.update({"docs_tokens": False, "docs_hash": False, "docs_expira": False})
        self.write(valores)
        if not faltam:
            self._gz_funil_marcar("documentos")           # FM2: a medição do funil
