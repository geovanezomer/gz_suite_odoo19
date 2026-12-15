# -*- coding: utf-8 -*-
"""Exportação do ponto fechado para a Domínio Sistemas.

O QUE SAI: um ZIP com duas pastas por competência —
  ARQUIVOS DOMINIO_MM_AAAA/   → um TXT posicional por empresa
  ESPELHOS ASSINADOS_MM_AAAA/ → os PDFs de espelho já assinados
e um RESUMO.txt na raiz contando o que entrou e o que ficou de fora
(fechamento aberto, espelho sem assinatura, funcionário sem código).

O LAYOUT DO TXT — registro 10 do manual "Importação de Lançamentos"
da Domínio. As posições foram DERIVADAS dos três exemplos do próprio
manual, e batem byte a byte nos três (há teste provando):

    1000000000882006050037110000033330000000011
    1000000000882006050040110000014660000000011
    1000000000882006058111110000166780000000011
    └┬┘└───┬────┘└──┬─┘└─┬┘└┬┘└───┬────┘└──┬───┘
    "10" func(10) AAAAMM rubr tipo valor(10) empresa(9)
                  (6)    (4)  (2)  ×1000

  - funcionário: código DELE NA DOMÍNIO (não o id do Odoo) — campo
    gz_codigo_dominio no cadastro
  - rubrica: 4 dígitos, plano do escritório contábil — configurável
  - tipo de processo: 11=Mensal, 41=Adiantamento, 42=Complementar,
    51=Adiantamento 13º (fixo 11 aqui; folha mensal)
  - valor: horas decimais × 1000 (33,33h → 0000033330)
  - empresa: código DA EMPRESA NA DOMÍNIO — configurável por empresa

  IMPORTANTE: leiautes da Domínio variam por versão. Antes do
  primeiro envio real, valide um arquivo gerado com a contabilidade.
"""
import io
import logging
import re
import zipfile
from datetime import datetime

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Rubricas exportáveis: (chave do parâmetro, campo no fechamento,
# rótulo humano). Só sai linha se a rubrica está configurada E o
# valor é maior que zero.
RUBRICAS = (
    ("gz_rh.dominio_rubrica_he50", "horas_extras_50", "Horas extras 50%"),
    ("gz_rh.dominio_rubrica_he100", "horas_extras_100", "Horas extras 100%"),
    ("gz_rh.dominio_rubrica_noturno", "horas_noturnas", "Adicional noturno"),
    ("gz_rh.dominio_rubrica_faltas", "horas_faltantes", "Faltas e atrasos"),
)

TIPO_MENSAL = "11"


def _limpo(nome):
    """Nome seguro para arquivo dentro do zip."""
    txt = re.sub(r"[^\w\s.-]", "", nome or "", flags=re.UNICODE)
    return re.sub(r"\s+", "_", txt.strip())[:60] or "sem_nome"


class GzPontoFechamentoDominio(models.Model):
    _inherit = "gz.ponto.fechamento"

    def _gz_linha_dominio(self, cod_func, competencia, rubrica, horas,
                          cod_empresa, tipo=TIPO_MENSAL):
        """Uma linha do registro 10 — ver anatomia no topo do arquivo."""
        cod_func = str(cod_func).strip()
        rubrica = str(rubrica).strip()
        cod_empresa = str(cod_empresa).strip()
        # AUDITORIA 07/09: zfill não corta. Código maior que o campo
        # produziria linha ≠ 43 bytes e a Domínio recusaria (ou pior,
        # leria deslocado) — em silêncio. Recusar aqui, com nome.
        for valor, limite, rotulo in ((cod_func, 10, "funcionário"),
                                      (rubrica, 4, "rubrica"),
                                      (cod_empresa, 9, "empresa")):
            if len(valor) > limite or not valor.isdigit():
                raise UserError(_(
                    "Código de %(r)s inválido para a Domínio: "
                    "\"%(v)s\" (máx. %(l)s dígitos, só números).") % {
                        "r": rotulo, "v": valor, "l": limite})
        return "10%s%s%s%s%s%s" % (
            cod_func.zfill(10),
            competencia.strftime("%Y%m"),
            rubrica.zfill(4),
            tipo,
            str(int(round(horas * 1000))).zfill(10),
            cod_empresa.zfill(9),
        )

    def action_gz_exportar_dominio(self):
        """Botão da lista: gera o ZIP estruturado dos selecionados."""
        if not self:
            raise UserError(_("Selecione pelo menos um fechamento."))

        Param = self.env["ir.config_parameter"].sudo()
        rubricas = [(Param.get_param(chave, "").strip(), campo, rotulo)
                    for chave, campo, rotulo in RUBRICAS]
        if not any(r[0] for r in rubricas):
            raise UserError(_(
                "Nenhuma rubrica da Domínio configurada.\n\n"
                "Abra Configuração > Configuração do Ponto e informe "
                "os códigos de rubrica que a contabilidade usa "
                "(HE 50%, HE 100%, adicional noturno, faltas)."))

        buf = io.BytesIO()
        avisos, contagem_txt, contagem_pdf = [], 0, 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            competencias = sorted({f.competencia.replace(day=1)
                                   for f in self})
            for comp in competencias:
                sufixo = comp.strftime("%m_%Y")
                do_mes = self.filtered(
                    lambda f: f.competencia.replace(day=1) == comp)

                # ---------- TXTs: um por empresa ----------
                for empresa in do_mes.mapped("company_id"):
                    cod_emp = Param.get_param(
                        "gz_rh.dominio_empresa_%s" % empresa.id, "").strip()
                    fechs = do_mes.filtered(
                        lambda f: f.company_id == empresa)
                    if not cod_emp:
                        avisos.append(_(
                            "%s: sem código da empresa na Domínio "
                            "(Configuração do Ponto) — %s fechamento(s) "
                            "fora do TXT.") % (empresa.name, len(fechs)))
                        continue
                    linhas = []
                    for f in fechs:
                        if f.state != "fechado":
                            avisos.append(_(
                                "%s · %s: fechamento ainda ABERTO — "
                                "fora do TXT (os números podem mudar).")
                                % (f.employee_id.name, sufixo))
                            continue
                        cod_func = getattr(
                            f.employee_id, "gz_codigo_dominio", "")
                        if not cod_func:
                            avisos.append(_(
                                "%s: sem código na Domínio no cadastro "
                                "do funcionário — fora do TXT.")
                                % f.employee_id.name)
                            continue
                        for cod_rubr, campo, rotulo in rubricas:
                            horas = getattr(f, campo, 0.0) or 0.0
                            if not cod_rubr or horas <= 0:
                                continue
                            linhas.append(self._gz_linha_dominio(
                                cod_func, comp, cod_rubr, horas, cod_emp))
                    if linhas:
                        nome = "ARQUIVOS DOMINIO_%s/LANCAMENTOS_%s_%s.txt" \
                            % (sufixo, _limpo(empresa.name), sufixo)
                        z.writestr(nome, "\r\n".join(linhas) + "\r\n")
                        contagem_txt += len(linhas)

                # ---------- PDFs assinados ----------
                for f in do_mes:
                    if f.gz_assinatura_status != "assinado" \
                            or not f.gz_doc_assinado:
                        if f.gz_assinatura_status == "pendente":
                            avisos.append(_(
                                "%s · %s: espelho enviado mas AINDA NÃO "
                                "assinado — fora da pasta de espelhos.")
                                % (f.employee_id.name, sufixo))
                        elif f.gz_assinatura_status == "nao_enviado":
                            avisos.append(_(
                                "%s · %s: espelho não enviado para "
                                "assinatura.") % (f.employee_id.name,
                                                  sufixo))
                        continue
                    import base64
                    nome = "ESPELHOS ASSINADOS_%s/ESPELHO_%s_%s.pdf" % (
                        sufixo, _limpo(f.employee_id.name), sufixo)
                    z.writestr(nome, base64.b64decode(f.gz_doc_assinado))
                    contagem_pdf += 1

            # ---------- RESUMO ----------
            resumo = [
                _("Exportação Ponto → Domínio Sistemas"),
                _("Gerado em: %s") % datetime.now().strftime(
                    "%d/%m/%Y %H:%M"),
                _("Linhas de lançamento (TXT): %s") % contagem_txt,
                _("Espelhos assinados (PDF): %s") % contagem_pdf,
                "",
                _("Importação na Domínio: Utilitários > Importação > "
                  "de Arquivo Texto > de Lançamentos. Horas em "
                  "DECIMAIS. Valide o primeiro arquivo com a "
                  "contabilidade."),
            ]
            if avisos:
                resumo += ["", _("=== FICOU DE FORA (%s) ===")
                           % len(avisos)] + [" - " + a for a in avisos]
            z.writestr("RESUMO.txt", "\r\n".join(resumo) + "\r\n")

        if not contagem_txt and not contagem_pdf:
            raise UserError(_(
                "Nada para exportar.\n\n%s") % "\n".join(avisos[:12]))

        import base64
        nome_zip = "PONTO_DOMINIO_%s.zip" % (
            competencias[0].strftime("%m_%Y") if len(competencias) == 1
            else "%s_a_%s" % (competencias[0].strftime("%m_%Y"),
                              competencias[-1].strftime("%m_%Y")))
        anexo = self.env["ir.attachment"].create({
            "name": nome_zip,
            "datas": base64.b64encode(buf.getvalue()),
            "res_model": self._name,
            "res_id": self[0].id,
            "mimetype": "application/zip",
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % anexo.id,
            "target": "self",
        }


class HrEmployeeDominio(models.Model):
    _inherit = "hr.employee"

    gz_codigo_dominio = fields.Char(
        string="Código na Domínio",
        groups="hr.group_hr_user",
        help="Código deste funcionário no sistema da contabilidade "
             "(Domínio). Sem ele, o funcionário fica fora do TXT de "
             "exportação do ponto.")
