# -*- coding: utf-8 -*-
"""
Auto-anexo de PDFs no chatter do paciente.

Sempre que qualquer documento clínico é impresso (receita, solicitação
de exame, atestado, odontograma, plano de tratamento), o PDF gerado é
automaticamente salvo como anexo E postado no chatter do PACIENTE.

Por que no chatter do paciente e não só no registro de origem:
  - O chatter do paciente é a "ficha" que todo mundo abre
  - Recepção consegue reimprimir sem procurar o registro original
  - Fica um histórico visual cronológico do que foi entregue
  - Atende à exigência de rastreabilidade documental (CFM 1.821/2007)

Implementação: sobrescrevemos `_render_qweb_pdf` — o ponto único por
onde TODO PDF do Odoo passa. Assim não precisamos duplicar lógica em
cada relatório.
"""
import base64
import logging

from odoo import _, models
from markupsafe import Markup

_logger = logging.getLogger(__name__)

# Relatórios do gz_clinica que devem ser anexados ao chatter do paciente.
# Mapeia: report_name → (campo que aponta pro paciente, rótulo amigável)
RELATORIOS_CLINICOS = {
    "gz_clinica.receita_medica_document":     ("paciente_id", "Receita Médica", "💊"),
    "gz_clinica.solicitacao_exame_document":  ("paciente_id", "Solicitação de Exame", "🔬"),
    "gz_clinica.atestado_document":           ("paciente_id", "Atestado", "📄"),
    "gz_clinica.odontograma_document":        ("paciente_id", "Odontograma", "🦷"),
    "gz_clinica.plano_tratamento_document":   ("paciente_id", "Plano de Tratamento", "📋"),
}


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        """Gera o PDF normalmente e, se for um documento clínico,
        anexa uma cópia ao chatter do paciente."""
        resultado = super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

        try:
            self._gz_anexar_pdf_no_paciente(report_ref, res_ids, resultado)
        except Exception as e:
            # NUNCA quebrar a impressão por causa do anexo — o documento
            # em mãos do paciente é mais importante que o log.
            _logger.warning(
                "gz_clinica: falha ao anexar PDF no chatter do paciente: %s", e
            )

        return resultado

    def _gz_anexar_pdf_no_paciente(self, report_ref, res_ids, resultado):
        """Cria o ir.attachment no paciente e posta no chatter."""
        if not res_ids:
            return

        # Descobrir o report_name a partir da referência recebida
        relatorio = None
        if hasattr(self, "_get_report"):
            relatorio = self._get_report(report_ref)
        elif isinstance(report_ref, str):
            relatorio = self.env.ref(report_ref, raise_if_not_found=False)
        if not relatorio:
            return
        report_name = relatorio.report_name
        config = RELATORIOS_CLINICOS.get(report_name)
        if not config:
            return  # não é documento clínico nosso — segue o baile

        campo_paciente, rotulo, emoji = config

        pdf_content = resultado[0] if isinstance(resultado, tuple) else resultado
        if not pdf_content:
            return

        registros = self.env[relatorio.model].browse(res_ids)
        for registro in registros:
            paciente = registro[campo_paciente]
            if not paciente:
                continue

            # Nome do arquivo — legível na lista de anexos
            identificador = getattr(registro, "name", False) or str(registro.id)
            data_doc = ""
            for campo_data in ("data", "data_emissao", "data_solicitacao"):
                if campo_data in registro._fields and registro[campo_data]:
                    valor = registro[campo_data]
                    data_doc = valor.strftime("%Y-%m-%d")
                    break
            partes_nome = [rotulo, identificador]
            if data_doc:
                partes_nome.append(data_doc)
            nome_arquivo = " - ".join(partes_nome).replace("/", "-") + ".pdf"

            anexo = self.env["ir.attachment"].sudo().create({
                "name": nome_arquivo,
                "type": "binary",
                "datas": base64.b64encode(pdf_content),
                "res_model": "res.partner",
                "res_id": paciente.id,
                "mimetype": "application/pdf",
            })

            # Postar no chatter do paciente com o anexo visível
            # Markup no TEMPLATE, interpolação depois. Invertido —
            # Markup(_("...", ident=valor)) — o valor entraria já
            # embutido e marcado como seguro: o nome do documento vira
            # vetor de injeção. Markup.__mod__ escapa cada valor.
            corpo = Markup(_(
                "%(emoji)s <b>%(rotulo)s emitido</b> — %(ident)s"
                "<br/>Documento arquivado nesta ficha."
            )) % {"emoji": emoji, "rotulo": rotulo, "ident": identificador}
            paciente.sudo().message_post(
                body=corpo,
                attachment_ids=[anexo.id],
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )
