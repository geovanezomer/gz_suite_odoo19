# -*- coding: utf-8 -*-
"""Contrato: a instância assinável de um modelo versionado.

Fluxo — o mesmo desenho do "Criar fatura":

    rascunho ──Gerar documento──▶ gerado ──Criar para assinatura──▶
    em assinatura ──todos assinam──▶ assinado ──▶ EFEITO (se houver)

* O texto usa `{{ campo }}` e é renderizado pelo motor NATIVO de modelos
  do Odoo, em modo sistema (o gerente escreve o modelo; a recepção gera).
  Valores entram COM ESCAPE — o contrato é HTML.
* Campo inexistente não vira texto vazio: vira uma marca que BLOQUEIA a
  geração, com a lista do que falta. Contrato com lacuna não sai.
* O efeito ao concluir (incluir dependente, cancelar...) é despachado
  para quem o implementa (`_gz_efeito_<efeito>`) e roda isolado: se
  falhar, o contrato fica ASSINADO com o efeito pendente e o responsável
  recebe uma atividade — o documento assinado vale; só a execução espera.
"""
import base64
import logging
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_sign.isolamento import gz_sign_concorrencia

from .papel_pdf import termo_com_papel

_logger = logging.getLogger(__name__)

MARCA = "⟦campo ausente: %s⟧"
#: Nomes do motor de modelos do Odoo — não são substituídos por pacotes.
RESERVADOS = {"object", "ctx", "user", "format_date", "format_datetime",
              "format_time", "format_amount", "format_duration",
              "is_html_empty", "datetime", "dateutil", "relativedelta",
              "time", "len", "str", "int", "float"}
#: Nome usado em `{{ nome.campo }}` ou `{{ nome }}`.
NOME_NO_TEXTO = re.compile(r"\{\{\s*([A-Za-z_]\w*)(\.)?")
ORDEM_POR_PAPEL = {"contratante": 10, "interveniente": 15,
                   "testemunha": 20, "contratada": 30}
#: FR9: como o contrato foi assinado
MEIOS_DE_ASSINATURA = [("eletronica", "Eletrônica"), ("papel", "Em papel (termo anexado)")]
#: FR9: o que o termo em papel aceita (a foto do papel ou o PDF escaneado) e até que tamanho
PAPEL_TIPOS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}
PAPEL_MAX_BYTES = 15 * 1024 * 1024


class GzDados(dict):
    """Pacote de dados para o texto: `{{ empresa.cnpj }}`.

    Atributo desconhecido devolve a MARCA — a geração a encontra e
    recusa, em vez de o contrato sair com um buraco.
    """

    def __init__(self, nome, valores):
        super().__init__(valores)
        self._nome = nome

    def __getattr__(self, chave):
        if chave.startswith("_"):
            raise AttributeError(chave)
        if chave not in self:
            return Markup(MARCA % ("%s.%s" % (self._nome, chave)))
        valor = self[chave]
        if isinstance(valor, (GzDados, list, tuple, Markup)):
            return valor
        return escape("" if valor in (None, False) else valor)


def _documento_br(valor):
    """CPF ou CNPJ formatado, para o texto."""
    d = "".join(ch for ch in (valor or "") if ch.isalnum())
    if len(d) == 11:
        return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])
    if len(d) == 14:
        return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])
    return valor or ""


class GzContratoParte(models.Model):
    _name = "gz.contrato.parte"
    _description = "Parte do contrato"
    _order = "sequence, id"

    contrato_id = fields.Many2one("gz.contrato", required=True,
                                  ondelete="cascade", index=True,
                                  help="Contrato a que a parte pertence.")
    sequence = fields.Integer(
        string="Ordem",
        help="Ordem de assinatura, quando sequencial. Mesma ordem = assinam "
             "juntos.")
    papel = fields.Selection([
        ("contratante", "Contratante"), ("interveniente", "Interveniente"),
        ("testemunha", "Testemunha"), ("contratada", "Contratada"),
    ], required=True, default="contratante", help="Papel no contrato.")
    partner_id = fields.Many2one("res.partner", string="Contato",
                                 help="Preenche nome, documento e contatos.")
    nome = fields.Char(required=True, help="Como sai no contrato.")
    documento = fields.Char(string="CPF/CNPJ",
                            help="Validado pelo mesmo critério do cadastro "
                                 "de contatos.")
    email = fields.Char(string="E-mail", help="Recebe o link de assinatura.")
    telefone = fields.Char(help="WhatsApp, quando o envio por WhatsApp está "
                                "ligado.")

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        for parte in self.filtered("partner_id"):
            p = parte.partner_id
            parte.nome = p.name
            parte.documento = p.vat or parte.documento
            parte.email = p.email or parte.email
            parte.telefone = p.phone or parte.telefone

    @api.onchange("papel")
    def _onchange_papel(self):
        for parte in self:
            parte.sequence = ORDEM_POR_PAPEL.get(parte.papel, 10)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("sequence"):
                vals["sequence"] = ORDEM_POR_PAPEL.get(
                    vals.get("papel") or "contratante", 10)
        partes = super().create(vals_list)
        partes.mapped("contrato_id")._gz_conferir_editavel()
        return partes

    def write(self, vals):
        self.mapped("contrato_id")._gz_conferir_editavel()
        resultado = super().write(vals)
        self.mapped("contrato_id")._gz_invalidar_documento()
        return resultado

    def unlink(self):
        contratos = self.mapped("contrato_id")
        contratos._gz_conferir_editavel()
        resultado = super().unlink()
        contratos._gz_invalidar_documento()
        return resultado

    @api.constrains("documento")
    def _check_documento(self):
        Parceiro = self.env["res.partner"]
        for parte in self.filtered("documento"):
            limpo = "".join(ch for ch in parte.documento.upper()
                            if ch.isalnum())
            if not Parceiro.check_vat_br(limpo):
                raise ValidationError(_(
                    "CPF/CNPJ inválido para %(nome)s: %(doc)s.") % {
                    "nome": parte.nome or "", "doc": parte.documento})


class GzContrato(models.Model):
    _name = "gz.contrato"
    _description = "Contrato"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Número", readonly=True, copy=False,
                       default=lambda s: _("Novo"),
                       help="Numeração do tipo, atribuída na criação.")
    tipo_id = fields.Many2one("gz.contrato.tipo", required=True,
                              tracking=True, help="Define numeração, efeito, "
                              "testemunhas e ordem de assinatura.")
    versao_id = fields.Many2one(
        "gz.contrato.modelo.versao", string="Versão do modelo",
        domain="[('estado', '=', 'publicada'), "
               "('modelo_id.tipo_id', '=', tipo_id)]", tracking=True,
        help="Texto usado. Fica registrada no contrato mesmo que o modelo "
             "ganhe versões novas.")
    company_id = fields.Many2one("res.company", required=True,
                                 default=lambda s: s.env.company,
                                 help="Empresa contratada.")
    estado = fields.Selection([
        ("rascunho", "Rascunho"), ("gerado", "Documento gerado"),
        ("em_assinatura", "Em assinatura"), ("assinado", "Assinado"),
        ("recusado", "Recusado"), ("cancelado", "Cancelado"),
    ], default="rascunho", required=True, tracking=True, copy=False,
        help="Gerado: o PDF foi montado e pode ir para assinatura.")
    data_documento = fields.Date(default=fields.Date.context_today,
                                 help="Data que sai no contrato.")
    parte_ids = fields.One2many("gz.contrato.parte", "contrato_id",
                                string="Partes", copy=True,
                                help="Quem assina, com papel e ordem.")
    ordem = fields.Selection(related="tipo_id.ordem",
                             help="Ordem de assinatura do tipo.")
    exigir_testemunhas = fields.Boolean(related="tipo_id.exigir_testemunhas",
                                        help="Do tipo de contrato.")
    corpo_renderizado = fields.Html(readonly=True, sanitize=False, copy=False,
                                    help="Texto com os dados preenchidos.")
    anexos_renderizados = fields.Html(readonly=True, sanitize=False,
                                      copy=False,
                                      help="Anexos montados na geração.")
    pdf = fields.Binary(string="Documento", attachment=True, readonly=True,
                        copy=False, help="PDF que vai para assinatura.")
    pdf_nome = fields.Char(copy=False)
    request_id = fields.Many2one("gz.sign.request", string="Pedido de "
                                 "assinatura", readonly=True, copy=False,
                                 help="Pedido criado a partir deste contrato.")
    data_assinatura = fields.Datetime(readonly=True, copy=False,
                                      help="Quando todos assinaram.")
    efeito = fields.Selection(related="tipo_id.efeito",
                              help="O que acontece ao concluir.")
    efeito_estado = fields.Selection([
        ("nao_aplica", "Sem efeito"), ("pendente", "Pendente"),
        ("executado", "Executado"), ("falhou", "Falhou — ver motivo"),
    ], default="nao_aplica", readonly=True, copy=False, tracking=True,
        help="Situação do efeito ao concluir.")
    efeito_mensagem = fields.Text(readonly=True, copy=False,
                                  help="Motivo, quando o efeito falhou.")
    res_model = fields.Char(readonly=True, copy=False,
                            help="Registro de origem (vínculo, funcionário).")
    res_id = fields.Integer(readonly=True, copy=False)
    # FR9 (24/10/2026): a assinatura em papel (offline). O termo impresso e assinado à mão, com a
    # foto ou o PDF anexado, é a prova — nunca um certificado "eletrônico" do gz_sign.
    assinatura_meio = fields.Selection(
        MEIOS_DE_ASSINATURA, string="Meio da assinatura", default="eletronica", required=True,
        readonly=True, copy=False, tracking=True,
        help="Eletrônica: o pedido do gz_sign (código, trilha, PDF selado). Em papel: o termo "
             "impresso, assinado à mão, com o documento anexado por quem o recebeu.")
    papel_documento = fields.Binary(
        "Termo assinado em papel", attachment=True, readonly=True, copy=False,
        help="A foto ou o PDF do termo impresso e assinado à mão (a prova da assinatura em papel).")
    papel_nome = fields.Char("Arquivo do termo em papel", readonly=True, copy=False)
    papel_mimetype = fields.Char(readonly=True, copy=False)
    papel_por_id = fields.Many2one("res.users", "Termo em papel anexado por", readonly=True,
                                   copy=False)
    papel_em = fields.Datetime("Termo em papel anexado em", readonly=True, copy=False)
    # V5-PDF (10/11/2026): o termo em papel no formato do eletrônico — o termo inteiro e, no lugar
    # da folha de assinatura, o papel anexado (`_gz_papel_compor`). Montado ao anexar.
    papel_pdf = fields.Binary(
        "Termo completo assinado em papel (PDF)", attachment=True, readonly=True, copy=False,
        help="Todas as páginas do termo e, por último, o papel assinado à mão (a foto ou o PDF "
             "anexado) no lugar da folha de assinatura. É o PDF que sai na 2ª via e no pacote.")

    # ── criação e trava ──────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        Tipo = self.env["gz.contrato.tipo"]
        for vals in vals_list:
            tipo = Tipo.browse(vals.get("tipo_id"))
            if tipo:
                vals["name"] = tipo._gz_proximo_numero()
                if not vals.get("versao_id") and tipo.modelo_id:
                    vals["versao_id"] = tipo.modelo_id.versao_atual_id.id
        contratos = super().create(vals_list)
        if not self.env.su:
            contratos._gz_conferir_criados()
        for contrato in contratos:
            contrato._gz_partes_padrao()
        return contratos

    def _gz_conferir_criados(self):
        """FE3b (19/10/2026, E3-1): o contrato CRIADO fora do `sudo` nasce como rascunho de
        verdade — estado, PDF, pedido de assinatura e efeito são do fluxo — e numa empresa de quem
        cria. O `default_<campo>` do contexto (e o `ir.default`) entra depois de qualquer conferência
        do `vals`: `default_pdf` e `default_request_id` ficavam gravados num rascunho, e o
        `default_estado="assinado"` só caía por acaso (na gravação das partes padrão)."""
        padrao = {"estado": "rascunho", "efeito_estado": "nao_aplica",
                  "assinatura_meio": "eletronica"}
        for contrato in self.sudo().with_context(bin_size=True):
            fluxo = [c for c in self.CAMPOS_DO_FLUXO - {"name"}
                     if contrato[c] and contrato[c] != padrao.get(c)]
            if fluxo:
                raise UserError(_(
                    "Estado, documento e efeito do contrato são gravados pelo "
                    "próprio processo — nunca à mão."))
            if contrato.company_id and contrato.company_id not in self.env.user.company_ids:
                raise AccessError(_(
                    "Você não é da empresa %s: o contrato não pode ser dela.")
                    % contrato.company_id.name)

    @api.onchange("tipo_id")
    def _onchange_tipo_id(self):
        """A versão acompanha o tipo: a do modelo padrão, ou nenhuma."""
        for contrato in self:
            if contrato.versao_id.modelo_id.tipo_id != contrato.tipo_id:
                contrato.versao_id = contrato.tipo_id.modelo_id.versao_atual_id

    def _gz_partes_padrao(self):
        """Testemunhas padrão do tipo e quem assina pela EMPRESA DO CONTRATO (19/10/2026: o
        representante dela ou, sem ele, a própria empresa — antes, um representante só para as
        cinco)."""
        self.ensure_one()
        novos = []
        papeis = self.parte_ids.mapped("papel")
        if "testemunha" not in papeis:
            for t in self.tipo_id.testemunha_ids:
                novos.append({"papel": "testemunha", "partner_id": t.id,
                              "nome": t.name, "documento": t.vat or False,
                              "email": t.email, "telefone": t.phone})
        if "contratada" not in papeis and self.tipo_id.empresa_assina and self.company_id:
            novos.append(self._gz_vals_contratada())
        if novos:
            self._gz_interno().write(
                {"parte_ids": [(0, 0, v) for v in novos]})

    def _gz_vals_contratada(self):
        """A parte "Contratada" de quem assina pela empresa do contrato."""
        self.ensure_one()
        quem, _cargo = self.company_id._gz_contratos_quem_assina()
        documento = "".join(ch for ch in (quem.vat or "").upper() if ch.isalnum())
        # CNPJ/CPF fora do padrão no cadastro não impede o contrato de nascer (a parte valida o
        # documento): sai sem ele, e a empresa continua identificada pelo pacote `empresa`.
        if documento and not self.env["res.partner"].check_vat_br(documento):
            documento = ""
        return {"papel": "contratada", "partner_id": quem.id, "nome": quem.name,
                "documento": quem.vat if documento else False,
                "email": quem.email, "telefone": quem.phone}

    def _gz_trocar_contratada(self, antigo):
        """Contrato ainda não enviado (rascunho ou gerado) de tipo que exige a assinatura da
        empresa, cuja Contratada é `antigo` e não é quem assina pela empresa dele: a parte passa
        a quem assina pela empresa e o contrato volta a rascunho (o PDF muda). Enviado, assinado,
        recusado ou cancelado: não mexe. Devolve os contratos trocados."""
        trocados = self.browse()
        for contrato in self.filtered(lambda c: c.estado in ("rascunho", "gerado")
                                      and c.tipo_id.empresa_assina and c.company_id):
            quem, _cargo = contrato.company_id._gz_contratos_quem_assina()
            partes = contrato.parte_ids.filtered(
                lambda p: p.papel == "contratada" and p.partner_id == antigo)
            if not partes or antigo == quem:
                continue
            vals = contrato._gz_vals_contratada()
            vals.pop("papel")
            partes.sudo().with_context(gz_contrato_interno=True).write(vals)
            if contrato.estado == "gerado":
                contrato._gz_interno().write(
                    {"estado": "rascunho", "pdf": False})
            trocados |= contrato
        return trocados

    # ── o fluxo interno (FE2, E1-3) ──────────────────────────────────
    # A marca `gz_contrato_interno` liberava as travas do contrato (texto congelado, estado e PDF
    # só pelo fluxo) — e o cliente manda o contexto que quiser pelo RPC: com ela, um usuário levava
    # um contrato em assinatura para outra empresa, ou gravava "assinado" com um PDF fabricado.
    # Agora o caminho interno é reconhecível SÓ no servidor: `sudo` + a marca.
    def _gz_interno(self):
        """Os registros no caminho interno do fluxo (`sudo` + a marca)."""
        return self.sudo().with_context(gz_contrato_interno=True)

    def _gz_e_interno(self):
        return bool(self.env.su and self.env.context.get("gz_contrato_interno"))

    def _gz_conferir_editavel(self):
        if self._gz_e_interno():
            return
        travados = self.filtered(lambda c: c.estado in (
            "em_assinatura", "assinado", "recusado", "cancelado"))
        if travados:
            raise UserError(_(
                "O contrato %s já foi para assinatura e não muda. Cancele-o "
                "e crie outro.") % travados[0].name)

    def _gz_invalidar_documento(self):
        """Mudou o que vai no texto: o PDF gerado deixa de valer."""
        gerados = self.filtered(lambda c: c.estado == "gerado")
        if gerados:
            gerados._gz_interno().write(
                {"estado": "rascunho", "pdf": False})

    CAMPOS_DO_TEXTO = {"tipo_id", "versao_id", "company_id", "data_documento",
                       "parte_ids"}
    #: Só o próprio fluxo grava (auditoria 24/09/2026): pela tela, API ou
    #: importação, marcar "assinado" ou trocar o PDF fabricaria um contrato.
    CAMPOS_DO_FLUXO = {"estado", "efeito_estado", "efeito_mensagem", "pdf",
                       "pdf_nome", "request_id", "data_assinatura",
                       "corpo_renderizado", "anexos_renderizados", "name",
                       # FR9: a assinatura em papel (só `_gz_assinar_em_papel`)
                       "assinatura_meio", "papel_documento", "papel_nome", "papel_mimetype",
                       "papel_por_id", "papel_em", "papel_pdf"}

    def write(self, vals):
        if self.CAMPOS_DO_FLUXO & set(vals) and not self.env.su:
            raise UserError(_(
                "Estado, documento e efeito do contrato são gravados pelo "
                "próprio processo — nunca à mão."))
        if self.CAMPOS_DO_TEXTO & set(vals):
            self._gz_conferir_editavel()
        troca_empresa = "company_id" in vals and not self.env.su
        if troca_empresa:
            self._gz_empresa_de_destino_permitida(vals["company_id"])
        # Trocou a empresa: quem assina por ela também troca (19/10/2026).
        antes = {}
        if "company_id" in vals:
            antes = {c.id: c.company_id._gz_contratos_quem_assina()[0]
                     for c in self if c.company_id}
        resultado = super().write(vals)
        for contrato in self.filtered(lambda c: c.id in antes):
            contrato._gz_trocar_contratada(antes[contrato.id])
        if self.CAMPOS_DO_TEXTO & set(vals) and not self._gz_e_interno():
            self._gz_invalidar_documento()
        if troca_empresa:
            # A regra de empresa vale também DEPOIS (as regravações internas vão em `sudo`).
            self.check_access("write")
        return resultado

    def _gz_empresa_de_destino_permitida(self, empresa_id):
        """FE3 (19/10/2026, E2-3): fora do `sudo`, levar um contrato para outra empresa só quem é
        dela. Na e1, a regravação interna feita como o usuário caía na regra de empresa e desfazia
        a troca por acaso; desde a FE2 ela vai em `sudo`, e um usuário só da FOR deixava o contrato
        na ICA."""
        nova = self.env["res.company"].browse(empresa_id or [])
        if not nova or not self.filtered(lambda c: c.company_id != nova):
            return
        if nova not in self.env.user.company_ids:
            raise AccessError(_(
                "Você não é da empresa %s: o contrato não pode ir para ela.") % nova.name)

    def unlink(self):
        if self.filtered(lambda c: c.estado not in ("rascunho", "gerado")):
            raise UserError(_("Contrato que foi para assinatura não se "
                              "apaga — cancele-o."))
        return super().unlink()

    # ── dados para o texto ───────────────────────────────────────────
    def _gz_dados_parceiro(self, nome, parceiro, extra=None):
        p = parceiro
        numero = p.street_number if "street_number" in p._fields else ""
        valores = {
            "nome": p.name, "cpf": _documento_br(p.vat),
            "cnpj": _documento_br(p.vat), "email": p.email,
            "telefone": p.phone, "logradouro": p.street, "numero": numero,
            "complemento": p.street2 if not numero else "",
            "bairro": p.street2 if numero else "", "cidade": p.city,
            "uf": p.state_id.code, "cep": p.zip,
        }
        valores.update(extra or {})
        return GzDados(nome, valores)

    def _gz_dados(self):
        """Pacotes disponíveis no texto. Pontes acrescentam os seus em
        `_gz_dados_extras` (titular, plano, uc, cooperativa...)."""
        self.ensure_one()
        empresa = self.company_id
        contratante = self.parte_ids.filtered(
            lambda p: p.papel == "contratante")[:1]
        # 19/10/2026: o representante e o canal do encarregado são os DA EMPRESA DO CONTRATO
        # (antes, parâmetros únicos para as cinco). Sem canal no cadastro, a chave fica fora do
        # pacote: o texto que a usa não é gerado (`action_gerar_documento` diz o que preencher).
        rep, cargo = (empresa._gz_contratos_quem_assina() if empresa
                      else (self.env["res.partner"], ""))
        extra_empresa = {"razao_social": empresa.name}
        canal = empresa._gz_contratos_canal_encarregado() if empresa else ""
        if canal:
            extra_empresa["encarregado_contato"] = canal
        dados = {
            "empresa": self._gz_dados_parceiro("empresa", empresa.partner_id, extra_empresa),
            "representante": self._gz_dados_parceiro(
                "representante", rep, {"cargo": cargo}),
            "contrato": GzDados("contrato", {
                "numero": self.name, "tipo": self.tipo_id.name,
                "data_documento": self.data_documento and
                self.data_documento.strftime("%d/%m/%Y"),
                "versao": self.versao_id.display_name}),
            "data_documento": self.data_documento and
            self.data_documento.strftime("%d/%m/%Y") or "",
        }
        if contratante:
            base = contratante.partner_id and self._gz_dados_parceiro(
                "contratante", contratante.partner_id) or GzDados(
                "contratante", {})
            base.update({"nome": contratante.nome,
                         "cpf": _documento_br(contratante.documento),
                         "email": contratante.email,
                         "telefone": contratante.telefone})
            dados["contratante"] = base
        dados.update(self._gz_dados_extras())
        return dados

    def _gz_dados_extras(self):
        """Gancho das pontes."""
        return {}

    def _gz_dica_ausentes(self, faltam):
        """Gancho: o que fazer quando faltam campos (pontes explicam)."""
        return ""

    def _gz_renderizar(self, html):
        self.ensure_one()
        if not html:
            return ""
        dados = self._gz_dados()
        # GRUPO inexistente (ex.: `titular` num contrato sem convênio) vira
        # a mesma MARCA dos campos ausentes — antes, o erro técnico do
        # motor vazava para a tela com o texto inteiro (25/09/2026).
        for nome, ponto in set(NOME_NO_TEXTO.findall(str(html))):
            if nome in dados or nome in RESERVADOS:
                continue
            dados[nome] = GzDados(nome, {}) if ponto else Markup(MARCA % nome)
        # Modo sistema: o gerente escreve o modelo; quem gera é a recepção,
        # que o motor restringiria a campos simples.
        try:
            return self.env["mail.render.mixin"].sudo()._render_template(
                str(html), self._name, self.ids, engine="inline_template",
                add_context=dados)[self.id]
        except UserError as erro:
            detalhe = str(erro.args[0] if erro.args else erro)
            detalhe = detalhe.split("Error details:")[-1].strip()
            raise UserError(_(
                "O texto do modelo tem um trecho que o sistema não conseguiu "
                "interpretar. Confira as chaves {{ }} — cada campo precisa "
                "estar inteiro e sem formatação no meio.\n\nDetalhe: %s")
                % detalhe[:300]) from None

    # ── anexos gerados ───────────────────────────────────────────────
    def _gz_ficha(self, titulo, pares):
        linhas = "".join(
            "<tr><td class='rotulo'>%s</td><td>%s</td></tr>"
            % (escape(a), escape(b or "")) for a, b in pares)
        return Markup("<table class='ficha'><tr><th colspan='2'>%s</th></tr>"
                      "%s</table>") % (escape(titulo), Markup(linhas))

    def _gz_anexo_partes(self):
        rotulos = dict(self.env["gz.contrato.parte"]._fields[
            "papel"].selection)
        return Markup("").join(self._gz_ficha(rotulos[p.papel].upper(), [
            (_("Nome"), p.nome), (_("CPF/CNPJ"), _documento_br(p.documento)),
            (_("E-mail"), p.email), (_("Telefone"), p.telefone)])
            for p in self.parte_ids)

    def _gz_montar_anexos(self):
        partes = []
        for anexo in self.versao_id.anexo_ids:
            if anexo.gerador == "texto":
                conteudo = self._gz_renderizar(anexo.corpo)
            else:
                metodo = "_gz_anexo_%s" % anexo.gerador
                if not hasattr(self, metodo):
                    raise UserError(_(
                        "O anexo \"%s\" é gerado por um módulo que não está "
                        "instalado.") % anexo.titulo)
                conteudo = getattr(self, metodo)()
            partes.append(Markup("<div class='anexo'><h2>%s</h2>%s</div>") % (
                escape(anexo.titulo), Markup(conteudo)))
        return Markup("").join(partes)

    # ── gerar, enviar ────────────────────────────────────────────────
    def _gz_validar_partes(self):
        self.ensure_one()
        if not self.parte_ids.filtered(lambda p: p.papel == "contratante"):
            raise UserError(_("Informe o contratante."))
        if self.tipo_id.empresa_assina and not self.parte_ids.filtered(
                lambda p: p.papel == "contratada"):
            raise UserError(self.env._(
                "Falta quem assina pela empresa (a parte Contratada). Inclua o representante de "
                "%(e)s — definido em Empresas › %(e)s › Certificado Digital — ou a própria "
                "empresa.", e=self.company_id.name or ""))
        if self.tipo_id.exigir_testemunhas:
            n = len(self.parte_ids.filtered(lambda p: p.papel == "testemunha"))
            if n < self.tipo_id.qtd_testemunhas:
                raise UserError(_(
                    "Este tipo exige %(q)s testemunha(s); há %(n)s.") % {
                    "q": self.tipo_id.qtd_testemunhas, "n": n})

    def action_gerar_documento(self):
        # Botão: conferência ANTES do relatório em `sudo` (varredura de RPC da auditoria de
        # 16/10/2026 — o `call_kw` do Odoo 19 não confere acesso aos ids). Os termos da clínica
        # chamam em `sudo` e passam direto.
        self.check_access("write")
        for contrato in self:
            contrato._gz_conferir_editavel()
            if not contrato.versao_id or contrato.versao_id.estado != \
                    "publicada":
                raise UserError(_("Escolha uma versão PUBLICADA do modelo."))
            if contrato.versao_id.modelo_id.tipo_id != contrato.tipo_id:
                raise UserError(_(
                    "O texto escolhido (%(v)s) é de outro tipo de contrato "
                    "(%(t)s). Escolha uma versão de \"%(c)s\".") % {
                    "v": contrato.versao_id.display_name,
                    "t": contrato.versao_id.modelo_id.tipo_id.name,
                    "c": contrato.tipo_id.name})
            contrato._gz_validar_partes()
            corpo = contrato._gz_renderizar(contrato.versao_id.corpo)
            anexos = contrato._gz_montar_anexos()
            faltam = sorted(set(
                trecho.split("⟧")[0] for trecho in
                (str(corpo) + str(anexos)).split("⟦campo ausente: ")[1:]))
            if "empresa.encarregado_contato" in faltam:
                # 19/10/2026: o canal do encarregado é o telefone (ou o e-mail) do cadastro da
                # empresa do contrato — sem os dois, o texto que o cita não sai com um buraco.
                raise UserError(self.env._(
                    "A empresa %s não tem telefone nem e-mail no cadastro (é o canal do "
                    "encarregado de dados citado no contrato). Preencha em Empresas.",
                    contrato.company_id.name or ""))
            if faltam:
                raise UserError(_(
                    "O texto usa campos que não existem ou não se aplicam a "
                    "este contrato:\n\n%(f)s\n\n%(d)s") % {
                    "f": "\n".join(faltam),
                    "d": contrato._gz_dica_ausentes(faltam) or _(
                        "Corrija o modelo ou os dados antes de gerar.")})
            contrato._gz_interno().write({
                "corpo_renderizado": corpo, "anexos_renderizados": anexos})
            pdf, _tipo = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
                "gz_contratos.action_report_contrato", contrato.ids)
            contrato._gz_interno().write({
                "pdf": base64.b64encode(pdf),
                "pdf_nome": "%s.pdf" % contrato.name.replace("/", "-"),
                "estado": "gerado"})
        return True

    def action_criar_pedido_assinatura(self):
        """O "Criar fatura" do contrato: cria o pedido em RASCUNHO, para
        conferir e disparar na tela de Assinaturas."""
        self.ensure_one()
        self.check_access("write")       # antes da validação do efeito (pontes em `sudo`)
        if self.estado == "rascunho":
            self.action_gerar_documento()
        if self.estado != "gerado":
            raise UserError(_("Gere o documento antes."))
        self._gz_validar_efeito()
        pedido = self.env["gz.sign.servico"].gz_preparar(self)
        self._gz_interno().write(
            {"request_id": pedido.id, "estado": "em_assinatura"})
        self.message_post(body=_("Pedido de assinatura %s criado.")
                          % pedido.name)
        return {"type": "ir.actions.act_window", "res_model": pedido._name,
                "res_id": pedido.id, "view_mode": "form"}

    def action_ver_pedido(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model":
                "gz.sign.request", "res_id": self.request_id.id,
                "view_mode": "form"}

    def action_cancelar(self):
        # FE2 (E1-3): a gravação do estado é do caminho interno (`sudo`); o acesso de quem aperta
        # o botão é conferido antes — no contrato e no pedido.
        self.check_access("write")
        for contrato in self:
            if contrato.estado == "assinado":
                raise UserError(_(
                    "Contrato assinado não se cancela — o efeito contrário "
                    "é outro contrato (ex.: termo de cancelamento)."))
            pedido = contrato.request_id
            if pedido and pedido.state in ("rascunho", "enviado"):
                # O pedido avisaria o contrato de volta; aqui a iniciativa
                # é do contrato, que termina "cancelado". A marca só vale em `sudo`.
                pedido.check_access("write")
                pedido.sudo().with_context(gz_cancelado_pela_origem=True
                                           ).action_cancelar()
            contrato._gz_interno().estado = \
                "cancelado"

    # ── FR9: a assinatura em papel (offline) ─────────────────────────
    @api.private
    def _gz_assinar_em_papel(self, documento, nome_arquivo):
        """O termo impresso e assinado à mão: `documento` (bytes da foto ou do PDF do papel) passa
        a ser a prova e o contrato fica "assinado" com o meio "papel".

        Caminho INTERNO, só do servidor (`@api.private`: fora do RPC). Quem chama já conferiu quem
        pode anexar (a porta da área, a unidade); aqui, as regras do contrato: estado rascunho,
        gerado ou em assinatura (nunca um termo já assinado, recusado ou cancelado); o arquivo
        (PDF, JPEG ou PNG, até 15 MB). O pedido aberto do gz_sign é cancelado pela origem (o link
        deixa de valer, sem aviso ao signatário); o efeito vai pelo caminho de sempre
        (`_gz_aplicar_efeito`), que lê `assinatura_meio`. Grava quem anexou e quando."""
        self.ensure_one()
        from odoo.tools.mimetypes import guess_mimetype
        quem = self.env.user
        contrato = self._gz_interno()
        if contrato.estado not in ("rascunho", "gerado", "em_assinatura"):
            rotulos = dict(self._fields["estado"].selection)
            raise UserError(self.env._(
                "O termo %(n)s está \"%(e)s\": o termo em papel só se anexa a um termo ainda não "
                "assinado.", n=contrato.name, e=rotulos.get(contrato.estado, contrato.estado)))
        if not isinstance(documento, bytes) or not documento:
            raise UserError(self.env._("O arquivo do termo assinado não chegou. Envie de novo."))
        if len(documento) > PAPEL_MAX_BYTES:
            raise UserError(self.env._("O arquivo do termo assinado é grande demais (até 15 MB)."))
        mimetype = guess_mimetype(documento, default="")
        if mimetype not in PAPEL_TIPOS:
            raise UserError(self.env._("Envie o termo assinado como foto (JPEG ou PNG) ou PDF."))
        base = re.sub(r"[^A-Za-z0-9._-]+", "_", (nome_arquivo or "").rsplit(".", 1)[0])[:60]
        nome = "%s.%s" % (base or "%s-papel" % (contrato.name or "termo").replace("/", "-"),
                          PAPEL_TIPOS[mimetype])
        agora = fields.Datetime.now()
        pedido = contrato.request_id
        if pedido and pedido.state in ("rascunho", "enviado"):
            # O link do gz_sign deixa de valer: cancelado PELA ORIGEM (o contrato não volta a
            # "gerado") e sem o aviso de cancelamento ao signatário.
            pedido.sudo().with_context(
                gz_cancelado_pela_origem=True,
                gz_sign_motivo=self.env._("Assinado em papel (termo anexado)")).action_cancelar()
        contrato.write({
            "estado": "assinado", "data_assinatura": agora, "assinatura_meio": "papel",
            "papel_documento": base64.b64encode(documento), "papel_nome": nome,
            "papel_mimetype": mimetype, "papel_por_id": quem.id, "papel_em": agora})
        # V5-PDF: o termo completo com o papel no lugar da folha de assinatura, montado uma vez
        completo = contrato._gz_papel_compor()
        if completo:
            contrato.write({"papel_pdf": base64.b64encode(completo)})
        contrato.message_post(body=self.env._(
            "Termo assinado em papel: o documento (%(a)s) foi anexado por %(u)s em %(d)s. A prova "
            "é o papel assinado à mão — não há assinatura eletrônica deste termo.",
            a=nome, u=quem.name, d=fields.Datetime.context_timestamp(
                contrato.with_context(tz=quem.tz or "America/Sao_Paulo"), agora
            ).strftime("%d/%m/%Y %H:%M")), subtype_xmlid="mail.mt_note")
        contrato._gz_aplicar_efeito()
        return True

    def _gz_papel_compor(self):
        """V5-PDF: bytes do termo completo assinado em papel — as páginas do termo (`pdf`) e, no
        lugar da folha de assinatura, o papel anexado (a foto como última página; o PDF escaneado
        inteiro no fim) — ou None (sem o PDF do termo, ou arquivo que não se junta)."""
        self.ensure_one()
        contrato = self.sudo()
        if not contrato.pdf or not contrato.papel_documento:
            return None
        nome = contrato.name or ""
        quando = ""
        if contrato.papel_em:
            fuso = contrato.papel_por_id.tz or self.env.user.tz or "America/Sao_Paulo"
            quando = fields.Datetime.context_timestamp(
                contrato.with_context(tz=fuso), contrato.papel_em).strftime("%d/%m/%Y às %H:%M")
        titulo = "Termo %s — folha de assinatura (assinado em papel)" % nome
        rodape = ("Imagem do termo assinado à mão, anexada por %s em %s. As páginas anteriores são "
                  "o texto integral do termo %s." % (contrato.papel_por_id.name or "—",
                                                     quando or "—", nome))
        return termo_com_papel(base64.b64decode(contrato.pdf),
                               base64.b64decode(contrato.papel_documento),
                               contrato.papel_mimetype or "application/pdf", titulo, rodape)

    def _gz_documento_final(self):
        """O documento que prova a assinatura: {"conteudo" (base64), "nome", "mimetype", "meio"}
        — eletrônica, o PDF final do gz_sign (o termo + o comprovante); em papel (V5-PDF), o termo
        completo com o papel assinado no lugar da folha de assinatura (`papel_pdf`; o papel anexado
        antes do V5 é montado na hora) — e, quando não dá para montar, o papel como foi anexado.
        Sem ele: {}."""
        self.ensure_one()
        contrato = self.sudo()
        if contrato.estado != "assinado":
            return {}
        if contrato.assinatura_meio == "papel":
            if not contrato.papel_documento:
                return {}
            completo = contrato.papel_pdf
            if not completo:
                montado = contrato._gz_papel_compor()
                completo = base64.b64encode(montado) if montado else False
            if completo:
                return {"conteudo": completo, "nome": "%s-assinado-papel.pdf" % (
                    contrato.name or "termo").replace("/", "-"),
                        "mimetype": "application/pdf", "meio": "papel"}
            return {"conteudo": contrato.papel_documento, "nome": contrato.papel_nome
                    or "%s-papel.pdf" % (contrato.name or "termo").replace("/", "-"),
                    "mimetype": contrato.papel_mimetype or "application/pdf", "meio": "papel"}
        pedido = contrato.request_id
        if not pedido.documento_assinado:
            return {}
        return {"conteudo": pedido.documento_assinado,
                "nome": pedido.documento_assinado_nome
                or "%s-assinado.pdf" % (contrato.name or "termo").replace("/", "-"),
                "mimetype": "application/pdf", "meio": "eletronica"}

    # ── ganchos do gz_sign ───────────────────────────────────────────
    def _gz_sign_documento(self):
        self.ensure_one()
        return base64.b64decode(self.pdf), self.pdf_nome

    def _gz_sign_assunto(self):
        self.ensure_one()
        return "%s %s" % (self.tipo_id.name, self.name)

    def _gz_sign_ordem(self):
        return self.tipo_id.ordem

    def _gz_sign_signatarios(self):
        self.ensure_one()
        rotulos = dict(self.env["gz.contrato.parte"]._fields[
            "papel"].selection)
        return [{"nome": p.nome, "partner_id": p.partner_id.id or False,
                 "documento": p.documento or False, "email": p.email or False,
                 "telefone": p.telefone or False,
                 "papel": rotulos[p.papel], "sequence": p.sequence,
                 "funcao": "testemunha" if p.papel == "testemunha"
                 else "assinar"}
                for p in self.parte_ids]

    # FE3 (19/10/2026, E2-1): os ganchos só valem para o pedido DESTE contrato (`request_id`). O
    # `gz_sign` já não avisa a origem de um pedido que não é dela; aqui, a mesma regra no dono do
    # contrato — também para o pedido antigo (substituído) e para quem chamar o gancho direto.
    def _gz_pedido_do_contrato(self, pedido):
        """Os contratos (de `self`) cujo pedido de assinatura É `pedido`; os outros ficam de fora,
        com o motivo no log."""
        meus = self.filtered(lambda c: pedido and c.sudo().request_id == pedido)
        for contrato in self - meus:
            _logger.info("GZ Contratos: %s ignorou o pedido %s — não é o pedido de assinatura "
                         "dele.", contrato.name, pedido.display_name if pedido else "-")
        return meus

    def _gz_sign_concluido(self, pedido):
        meus = self._gz_pedido_do_contrato(pedido)
        meus._gz_interno().write({
            "estado": "assinado", "data_assinatura": pedido.data_conclusao})
        meus._gz_aplicar_efeito()

    def _gz_sign_cancelado(self, pedido):
        """Pedido cancelado na tela de Assinaturas: o contrato volta a
        "documento gerado", pronto para um novo pedido."""
        meus = self._gz_pedido_do_contrato(pedido)
        meus._gz_interno().write(
            {"estado": "gerado", "request_id": False})
        for contrato in meus:
            contrato.message_post(body=_(
                "O pedido de assinatura %s foi cancelado. O contrato voltou a "
                "\"Documento gerado\" e pode ser enviado de novo.") % pedido.name)

    def _gz_responsavel_atividade(self):
        """UM usuário (para quem precisa de um registro só): o primeiro de
        `_gz_responsaveis_atividade`, a regra única de quem recebe a tarefa
        do contrato. Obra 0512, correção 1 (Q58): as pontes estendem a
        lista, não este."""
        self.ensure_one()
        return self._gz_responsaveis_atividade()[:1]

    def _gz_responsaveis_atividade(self):
        """Quem recebe a atividade do contrato (assinatura vencida, efeito
        que falhou) — UMA tarefa para CADA usuário devolvido (obra 0512,
        correção 1, Q58). Padrão: o criador, se for usuário interno e
        ativo; senão o responsável do pedido de assinatura, na mesma
        condição; senão o administrador (`base.user_admin`).

        F5 (15/10/2026): no fluxo do site o termo nasce em `sudo()` na
        sessão do visitante — `create_uid` é o Usuário Público (arquivado,
        sem grupo interno) e o `responsavel_id` do pedido nasce com ele
        (padrão `env.user`). A atividade ia para quem ninguém vê. Pontes
        podem preferir outra pessoa (ex.: responsável da unidade) e cair
        neste com `super()`."""
        self.ensure_one()
        # sudo só para ESCOLHER a quem atribuir: quem reexecuta o efeito
        # (Contratos: usuário) pode não ter acesso ao pedido de assinatura.
        contrato = self.sudo()
        for usuario in (contrato.create_uid,
                        contrato.request_id.responsavel_id):
            if usuario and usuario.active and usuario._is_internal():
                return usuario.with_env(self.env)
        return self.env.ref("base.user_admin")

    def _gz_tipo_atividade(self):
        """O xmlid do tipo da atividade do contrato (assinatura vencida, efeito
        que falhou): o "A fazer" padrão. Gancho: a ponte da clínica põe a
        tarefa na caixa do gestor (obra 2811, F2.1)."""
        return "mail.mail_activity_data_todo"

    def _gz_sign_vencido(self, pedido):
        for contrato in self._gz_pedido_do_contrato(pedido):
            for usuario in contrato._gz_responsaveis_atividade():
                contrato.activity_schedule(
                    contrato._gz_tipo_atividade(),
                    user_id=usuario.id,
                    summary=_("Assinatura vencida"),
                    note=_("O pedido %s venceu sem todas as assinaturas. Prorrogue o "
                           "prazo no pedido e reenvie, ou cancele o contrato.")
                    % pedido.name)

    def _gz_sign_recusado(self, pedido):
        meus = self._gz_pedido_do_contrato(pedido)
        meus._gz_interno().estado = "recusado"
        for contrato in meus:
            contrato.message_post(body=_("Assinatura recusada no pedido %s.")
                                  % pedido.name)

    # ── efeito ao concluir ───────────────────────────────────────────
    def _gz_validar_efeito(self):
        """Antes de colher a assinatura: a regra ainda permite o efeito?
        (ex.: limite de dependentes). Pontes implementam
        `_gz_validar_efeito_<efeito>`."""
        metodo = "_gz_validar_efeito_%s" % self.efeito
        if self.efeito != "nenhum" and hasattr(self, metodo):
            getattr(self, metodo)()

    def _gz_aplicar_efeito(self):
        for contrato in self:
            if contrato.efeito == "nenhum" or \
                    contrato.efeito_estado == "executado":
                continue
            metodo = "_gz_efeito_%s" % contrato.efeito
            try:
                if not hasattr(contrato, metodo):
                    raise UserError(_("O efeito \"%s\" não está instalado.")
                                    % contrato.efeito)
                with self.env.cr.savepoint():
                    getattr(contrato, metodo)()
                contrato._gz_interno().write(
                    {"efeito_estado": "executado", "efeito_mensagem": False})
                # `efeito` é RELATED: no Odoo 19 a seleção de campo related é
                # uma FUNÇÃO, e dict() dela dava TypeError — que caía no
                # except e marcava "efeito falhou" em TODO contrato assinado,
                # com atividade falsa (auditoria de 28/09/2026).
                rotulos = dict(contrato._fields["efeito"]._description_selection(self.env))
                contrato.message_post(body=_("Efeito executado: %s.") % rotulos.get(
                    contrato.efeito, contrato.efeito))
            except Exception as erro:  # noqa: BLE001 — assinado continua
                # ODO-2 (obra ARQ F3, E3): a CONCORRÊNCIA (a família ocupada, a gravação de outro
                # que chegou antes) não é falha do efeito: sobe, e o Odoo repete a requisição
                # inteira com a fotografia nova (a regra única do `gz_sign`)
                if gz_sign_concorrencia(erro):
                    raise
                _logger.exception("GZ Contratos: efeito falhou em %s",
                                  contrato.name)
                contrato._gz_interno().write({
                    "efeito_estado": "falhou", "efeito_mensagem": str(erro)})
                for usuario in contrato._gz_responsaveis_atividade():
                    contrato.activity_schedule(
                        contrato._gz_tipo_atividade(),
                        user_id=usuario.id,
                        summary=_("Contrato assinado: efeito pendente"),
                        note=_("O contrato %(n)s foi assinado, mas o sistema não "
                               "conseguiu aplicar o efeito: %(m)s") % {
                            "n": contrato.name, "m": erro})

    def action_reexecutar_efeito(self):
        # O efeito das pontes roda em `sudo` (vínculos da família): acesso conferido antes.
        self.check_access("write")
        self.filtered(lambda c: c.estado == "assinado" and
                      c.efeito_estado == "falhou")._gz_aplicar_efeito()
