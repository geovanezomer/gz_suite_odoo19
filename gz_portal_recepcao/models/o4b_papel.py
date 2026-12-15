# -*- coding: utf-8 -*-
"""Onda 4 · O4B (C6/SEG-1, 25/11/2026): a PROVA DO PAPEL com código.

Antes, o papel assinado no balcão (termo de exclusão ou de cancelamento, e o termo do pedido em
papel — FR9, Plano B e "Editar contrato") era provado por QUALQUER foto ou PDF que a recepcionista
anexasse: nada ligava o papel ao termo (parecer 05, SEG-1).

Agora:

* a FOLHA DE ASSINATURA impressa pelo sistema traz um CÓDIGO curto (8 letras e números, "K7QM-3XP9")
  e um QR com o número do termo e o código (sem dado pessoal). O código nasce no servidor na primeira
  impressão (`_gz_rc_papel_codigo_garantir`) e fica no termo; os termos de um pedido impressos juntos
  (um PDF só) levam o MESMO código, porque o papel assinado deles é anexado num arquivo só;
* ao ANEXAR o papel, a recepção digita o código da folha e o servidor confere
  (`_gz_rc_papel_conferir`). Código errado (ou termo nunca impresso pelo sistema) = recusa, com o
  caminho certo; o efeito do termo (a cascata do cancelamento) continua NA HORA quando o código
  confere — o código só fortalece a prova, não cria espera para o associado;
* o termo guarda o resultado (`gz_rc_papel_codigo_estado`): "conferido" ou, para a folha impressa
  ANTES desta versão (parâmetro `gz_portal_recepcao.papel_codigo_desde`, gravado pela migração),
  "sem código" — aceita, para ninguém precisar voltar para assinar de novo;
* o GESTOR recebe toda semana a conferência "papéis anexados nesta semana": uma tarefa na unidade
  (contato da empresa) para os responsáveis, com a lista (número do termo, quem anexou, quando, se o
  código conferiu) e o atalho para a lista "Papéis anexados" no Odoo, onde ele marca "Conferi o
  papel" termo a termo.

Tentativas com código errado ficam no registro da área (`papel_codigo_errado`), com teto por hora.
"""
import hmac
import io
import logging
import re
import secrets
from datetime import timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR

_logger = logging.getLogger(__name__)

#: sem 0/O e 1/I (não se confundem na foto nem na digitação)
ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODIGO_TAMANHO = 8
#: a partir de quando a folha impressa traz o código (a migração grava a hora do -u); sem o
#: parâmetro (instalação nova), todo termo exige o código
PARAMETRO_DESDE = "gz_portal_recepcao.papel_codigo_desde"
ESTADOS_CODIGO = [("conferido", "Código da folha conferido"),
                  ("sem_codigo", "Sem código (folha impressa antes da atualização)")]
CAMPOS_DO_PAPEL = ("gz_rc_papel_codigo", "gz_rc_papel_codigo_estado",
                   "gz_rc_papel_conferido_por_id", "gz_rc_papel_conferido_em")
#: teto das tentativas com código errado, por recepcionista e por hora
ERRADOS_POR_HORA = 10
SEMANA_DIAS = 7
INTERVALO_MINIMO_DIAS = 6
LISTA_MAXIMA = 40

TEXTO_CODIGO_VAZIO = ("Digite o código da folha de assinatura (8 letras e números, no pé da folha, "
                      "ao lado do QR).")
TEXTO_CODIGO_ERRADO = ("O código digitado não é o da folha deste termo (%(t)s). Confira o código "
                       "impresso no pé da folha de assinatura e digite de novo. Se o papel é de "
                       "outro termo, anexe-o no termo certo.")
TEXTO_SEM_IMPRESSAO = ("Este termo ainda não foi impresso pelo sistema, então a folha não tem o "
                       "código. Use \"Imprimir PDF do termo\", colha a assinatura na folha impressa "
                       "e anexe o papel com o código dela.")
TEXTO_TETO = ("Muitas tentativas com o código errado nesta hora. Confira a folha e tente de novo "
              "mais tarde, ou fale com o gestor.")


def normalizar_codigo(texto):
    """Só letras e números, maiúsculas ("k7qm 3xp9" → "K7QM3XP9")."""
    return re.sub(r"[^0-9A-Z]", "", texto.upper()) if isinstance(texto, str) else ""


def codigo_formatado(codigo):
    """"K7QM3XP9" → "K7QM-3XP9" (como sai na folha)."""
    codigo = normalizar_codigo(codigo)
    return "%s-%s" % (codigo[:4], codigo[4:]) if len(codigo) == CODIGO_TAMANHO else codigo


def novo_codigo():
    return "".join(secrets.choice(ALFABETO) for _i in range(CODIGO_TAMANHO))


def desenhar_codigo(folha, termo_nome, codigo):
    """O bloco do código no pé da folha (reportlab `canvas`): o código grande, a frase de uso e o QR
    (número do termo + código; nada da pessoa)."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.units import mm

    x, y, lado = 22 * mm, 26 * mm, 26 * mm
    widget = qr.QrCodeWidget("CONVSUL TERMO %s CODIGO %s" % (termo_nome or "", codigo))
    limites = widget.getBounds()
    largura, altura = limites[2] - limites[0], limites[3] - limites[1]
    desenho = Drawing(lado, lado, transform=[lado / largura, 0, 0, lado / altura, 0, 0])
    desenho.add(widget)
    renderPDF.draw(desenho, folha, x, y)
    folha.setFont("Helvetica-Bold", 16)
    folha.drawString(x + lado + 6 * mm, y + 17 * mm, "Código desta folha: %s"
                     % codigo_formatado(codigo))
    folha.setFont("Helvetica", 9)
    folha.drawString(x + lado + 6 * mm, y + 11 * mm,
                     "Ao anexar a foto ou o PDF deste papel assinado, a recepção digita este código.")
    folha.drawString(x + lado + 6 * mm, y + 6 * mm,
                     "Ele liga o papel ao termo %s." % (termo_nome or ""))


class GzContratoPapelCodigo(models.Model):
    _inherit = "gz.contrato"

    gz_rc_papel_codigo = fields.Char(
        "Código da folha de assinatura", readonly=True, copy=False, index=True,
        groups="gz_clinica.group_gestor,base.group_system",
        help="Impresso na folha de assinatura pelo sistema (com o QR). Ao anexar o papel assinado, "
             "a recepção digita este código: liga o papel ao termo.")
    gz_rc_papel_codigo_estado = fields.Selection(
        ESTADOS_CODIGO, "Papel anexado na Gestão de Contratos", readonly=True, copy=False,
        index=True,
        help="Conferido: a recepção digitou o código da folha e ele confere. Sem código: a folha "
             "foi impressa antes desta versão (aceita sem o código).")
    gz_rc_papel_conferido_por_id = fields.Many2one(
        "res.users", "Papel conferido pelo gestor", readonly=True, copy=False)
    gz_rc_papel_conferido_em = fields.Datetime("Papel conferido em", readonly=True, copy=False)

    # ── só o servidor grava ────────────────────────────────────────────
    def _gz_rc_papel_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DO_PAPEL) & set(vals) for vals in vals_list):
            raise UserError(_("O código da folha e a conferência do papel são gravados só pelo "
                              "sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_rc_papel_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_rc_papel_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in CAMPOS_DO_PAPEL])

    # ── o código ───────────────────────────────────────────────────────
    @api.private
    def _gz_rc_papel_codigo_garantir(self):
        """O código da folha destes termos (impressos juntos): o que um deles já tem, ou um novo. Os
        que ainda não têm passam a ter o mesmo. Devolve o código (sem o hífen)."""
        termos = self.sudo()
        codigo = next((t.gz_rc_papel_codigo for t in termos.sorted("id") if t.gz_rc_papel_codigo),
                      "") or novo_codigo()
        faltam = termos.filtered(lambda t: not t.gz_rc_papel_codigo)
        if faltam:
            faltam.write({"gz_rc_papel_codigo": codigo})
        return codigo

    @api.private
    def _gz_rc_papel_antigo(self):
        """O termo nasceu antes desta versão e nunca foi impresso com o código? (a folha dele não
        tem código: aceita sem ele, marcada "sem código")."""
        self.ensure_one()
        termo = self.sudo()
        if termo.gz_rc_papel_codigo:
            return False
        desde = self.env["ir.config_parameter"].sudo().get_param(PARAMETRO_DESDE, "")
        if not desde:
            return False
        try:
            desde = fields.Datetime.to_datetime(desde)
        except ValueError:
            return False
        return bool(termo.create_date and termo.create_date < desde)

    @api.model
    def _gz_rc_papel_conferir(self, ator, termos, digitado):
        """"" (confere) ou a frase da recusa. `termos`: os termos que ESTE papel assina. Recusa e
        tentativa errada ficam no registro da área (com teto por hora)."""
        Log = self.env["gz.recepcao.log"]
        termos = termos.sudo()
        if not termos:
            return ""
        exigem = termos.filtered(lambda t: not t._gz_rc_papel_antigo())
        if not exigem:
            return ""
        if Log._gz_contar("papel_codigo_errado") >= ERRADOS_POR_HORA:
            return TEXTO_TETO
        if exigem.filtered(lambda t: not t.gz_rc_papel_codigo):
            return TEXTO_SEM_IMPRESSAO
        digitado = normalizar_codigo(digitado)
        if not digitado:
            return TEXTO_CODIGO_VAZIO
        if all(hmac.compare_digest(digitado.encode(), t.gz_rc_papel_codigo.encode())
               for t in exigem):
            return ""
        Log._gz_registrar("papel_codigo_errado", empresa=ator.unidade if ator else None,
                          campo=", ".join(termos.mapped("name"))[:120])
        return TEXTO_CODIGO_ERRADO % {"t": ", ".join(termos.mapped("name"))}

    @api.private
    def _gz_rc_papel_marcar(self):
        """Depois do papel anexado pela área: "conferido" (com código) ou "sem código" (antigo)."""
        for termo in self.sudo():
            if termo.estado != "assinado" or termo.assinatura_meio != "papel":
                continue
            termo.write({"gz_rc_papel_codigo_estado":
                         "conferido" if termo.gz_rc_papel_codigo else "sem_codigo"})

    # ── a conferência do gestor ────────────────────────────────────────
    def action_gz_rc_papel_conferido(self):
        """"Conferi o papel": o gestor olhou o papel anexado (o código, a assinatura, o documento)."""
        if not (self.env.user.has_group("gz_clinica.group_gestor")
                or self.env.user.has_group("base.group_system")):
            raise AccessError(_("A conferência dos papéis é do gestor da unidade ou do "
                                "administrador."))
        self.check_access("read")
        return self._gz_rc_papel_registrar_conferencia()

    @api.private
    def _gz_rc_papel_registrar_conferencia(self):
        """O registro da conferência (depois do papel e do `check_access` do botão)."""
        agora = fields.Datetime.now()
        for termo in self.sudo():
            if not termo.gz_rc_papel_codigo_estado:
                raise UserError(_("O termo %s não tem papel anexado na Gestão de Contratos.")
                                % termo.name)
            if termo.gz_rc_papel_conferido_em:
                continue
            termo.write({"gz_rc_papel_conferido_por_id": self.env.uid,
                         "gz_rc_papel_conferido_em": agora})
            termo.message_post(body=_("Papel assinado conferido por %s.") % self.env.user.name,
                               subtype_xmlid="mail.mt_note", author_id=self.env.user.partner_id.id)
        return True

    @api.model
    def _gz_rc_papeis_da_semana(self, unidade, inicio, fim):
        """Os termos com papel anexado pela área na unidade entre `inicio` e `fim` (UTC)."""
        return self.sudo().search([
            ("company_id", "=", unidade.id), ("gz_rc_papel_codigo_estado", "!=", False),
            ("papel_em", ">=", inicio), ("papel_em", "<=", fim)], order="papel_em asc, id asc")

    @api.model
    def _gz_rc_papeis_texto(self, unidade, termos):
        """A nota da tarefa semanal: uma linha por termo (sem dado do associado)."""
        fuso = pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")
        linhas = []
        for termo in termos[:LISTA_MAXIMA]:
            quando = pytz.utc.localize(termo.papel_em).astimezone(fuso).strftime("%d/%m %H:%M") \
                if termo.papel_em else ""
            linhas.append(_("%(t)s · %(tipo)s · anexado por %(q)s em %(d)s · %(c)s") % {
                "t": termo.name or "", "tipo": termo.tipo_id.name or "",
                "q": termo.papel_por_id.name or "", "d": quando,
                "c": dict(ESTADOS_CODIGO).get(termo.gz_rc_papel_codigo_estado, "")})
        if len(termos) > LISTA_MAXIMA:
            linhas.append(_("… e mais %s (veja a lista).") % (len(termos) - LISTA_MAXIMA))
        return linhas

    @api.model
    def _cron_gz_rc_papeis_semana(self, agora=None, forcar=False):
        """A conferência semanal: em cada unidade com a Gestão de Contratos ligada e papel anexado
        na semana, UMA tarefa para cada responsável (no contato da unidade). Não repete na mesma
        semana (`gz_rc_papeis_semana_em`). Devolve quantas unidades receberam."""
        agora = agora or fields.Datetime.now()
        enviadas = 0
        for unidade in self.env["res.company"].sudo().search([("gz_rc_ligada", "=", True)]):
            ultimo = unidade.gz_rc_papeis_semana_em
            if ultimo and not forcar and agora - ultimo < timedelta(days=INTERVALO_MINIMO_DIAS):
                continue
            inicio = agora - timedelta(days=SEMANA_DIAS)
            termos = self._gz_rc_papeis_da_semana(unidade, inicio, agora)
            unidade.gz_rc_papeis_semana_em = agora
            if not termos:
                continue
            a_conferir = termos.filtered(lambda t: not t.gz_rc_papel_conferido_em)
            linhas = self._gz_rc_papeis_texto(unidade, termos)
            nota = _("Papéis assinados anexados pela recepção nesta semana: %(n)s (%(c)s ainda sem "
                     "a sua conferência). Abra a lista \"Gestão de Contratos: papéis anexados\" "
                     "(/odoo/gestao-contratos-papeis), olhe o papel de cada termo e marque \"Conferi "
                     "o papel\".") % {"n": len(termos), "c": len(a_conferir)}
            corpo = nota + "<br/>" + "<br/>".join(linhas)
            for responsavel in unidade._gz_adesao_responsaveis():
                unidade.partner_id.activity_schedule(
                    TIPO_GESTOR, user_id=responsavel.id, note=corpo,
                    summary=_("Conferir os papéis anexados nesta semana (%s)") % len(termos))
            enviadas += 1
        return enviadas


class ResCompanyPapeisSemana(models.Model):
    _inherit = "res.company"

    gz_rc_papeis_semana_em = fields.Datetime(
        "Conferência semanal dos papéis enviada em", readonly=True, copy=False)


class GzRecepcaoLogPapel(models.Model):
    _inherit = "gz.recepcao.log"

    ato = fields.Selection(selection_add=[
        ("papel_codigo_errado", "Digitou o código errado da folha ao anexar o papel assinado"),
        # O4B: as duas portas novas a partir da pessoa
        ("voltar_buscou", "Voltar a ser associado: buscou o CPF"),
    ], ondelete={"papel_codigo_errado": "cascade", "voltar_buscou": "cascade"})


# ── as folhas de assinatura levam o código ─────────────────────────────
class GzRecepcaoSaidaPapelCodigo(models.AbstractModel):
    _inherit = "gz.recepcao.saida"

    @api.model
    def _gz_folha(self, unidade, termo):
        """A folha do termo de exclusão ou de cancelamento com o código e o QR no pé."""
        codigo = termo.sudo()._gz_rc_papel_codigo_garantir()
        return _carimbar(super()._gz_folha(unidade, termo), termo.sudo().name, codigo)

    @api.model
    def _gz_anexar(self, ator, termo, bruto, nome, codigo, print_bruto=b"", print_nome="",
                   codigo_folha=None):
        """O papel assinado só vale com o código da folha (C6). Termo que já não espera o papel:
        segue para a frase de sempre (e o "repetido" do duplo clique)."""
        alvo = termo.sudo()
        if alvo.estado in ("rascunho", "gerado"):
            recusa = self.env["gz.contrato"]._gz_rc_papel_conferir(ator, alvo, codigo_folha)
            if recusa:
                return {"ok": False, "repetido": False, "erro": recusa, "codigo_folha": True}
        resultado = super()._gz_anexar(ator, termo, bruto, nome, codigo, print_bruto=print_bruto,
                                       print_nome=print_nome)
        if resultado.get("ok") and not resultado.get("repetido"):
            alvo.invalidate_recordset()
            alvo._gz_rc_papel_marcar()
        return resultado


class GzRecepcaoContratoPapelCodigo(models.AbstractModel):
    _inherit = "gz.recepcao.contrato"

    @api.model
    def _gz_termo_papel_pdf(self, ator, pedido):
        """Os termos do pedido impressos juntos levam o MESMO código (um papel só, um anexo só)."""
        termos = pedido._gz_termos_a_assinar().sudo() if pedido._gz_rc_pode_papel() \
            else self.env["gz.contrato"]
        if termos:
            termos._gz_rc_papel_codigo_garantir()
        return super()._gz_termo_papel_pdf(ator, pedido)

    @api.model
    def _gz_folha_assinatura(self, pedido, termo):
        # o MESMO código para todos os termos do pedido que esperam o papel (um papel só, um anexo)
        grupo = (pedido._gz_termos_a_assinar() if pedido._gz_rc_pode_papel()
                 else self.env["gz.contrato"]).sudo() | termo.sudo()
        codigo = grupo._gz_rc_papel_codigo_garantir()
        return _carimbar(super()._gz_folha_assinatura(pedido, termo), termo.sudo().name, codigo)

    @api.model
    def _gz_anexar_papel(self, ator, pedido, bruto, nome, codigo, codigo_folha=None):
        termos = self._gz_termo_do_papel(pedido) and pedido._gz_termos_a_assinar().sudo()
        if termos:
            recusa = self.env["gz.contrato"]._gz_rc_papel_conferir(ator, termos, codigo_folha)
            if recusa:
                return {"ok": False, "repetido": False, "erro": recusa, "codigo_folha": True}
        resultado = super()._gz_anexar_papel(ator, pedido, bruto, nome, codigo)
        if resultado.get("ok") and not resultado.get("repetido") and termos:
            termos.invalidate_recordset()
            termos._gz_rc_papel_marcar()
        return resultado


def _carimbar(folha_pdf, termo_nome, codigo):
    """A folha (PDF de uma página) com o bloco do código por cima (a folha de cada módulo continua
    a mesma; o código entra por sobreposição)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from odoo.tools.pdf import PdfFileReader, PdfFileWriter

    camada = io.BytesIO()
    folha = canvas.Canvas(camada, pagesize=A4, pageCompression=0)
    desenhar_codigo(folha, termo_nome, codigo)
    folha.showPage()
    folha.save()
    try:
        base = PdfFileReader(io.BytesIO(folha_pdf))
        carimbo = PdfFileReader(io.BytesIO(camada.getvalue()))
        saida = PdfFileWriter()
        for indice in range(base.getNumPages()):
            pagina = base.getPage(indice)
            if indice == base.getNumPages() - 1:
                pagina.mergePage(carimbo.getPage(0))
            saida.addPage(pagina)
        resultado = io.BytesIO()
        saida.write(resultado)
        return resultado.getvalue()
    except Exception:  # noqa: BLE001  # sem-savepoint: só monta o PDF (não toca o banco); sem juntar, a folha do código vai como página a mais
        _logger.warning("GZ recepção: o código não entrou por cima da folha de %s", termo_nome,
                        exc_info=True)
        from odoo.tools.pdf import merge_pdf
        return merge_pdf([folha_pdf, camada.getvalue()])
