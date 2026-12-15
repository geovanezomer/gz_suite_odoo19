# -*- coding: utf-8 -*-
"""
Download dos documentos fiscais das notas emitidas.

Existe porque o contador pede o mês fechado, e clicar anexo por anexo em
cada fatura é inviável. O ZIP em lote é o caso de uso real; os downloads
individuais são conveniência.
"""
import base64
import io
import logging
import zipfile

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMoveDownload(models.Model):
    _inherit = 'account.move'

    # ------------------------------------------------------------------
    # Individuais
    # ------------------------------------------------------------------
    def action_baixar_xml_fiscal(self):
        self.ensure_one()
        if not self.l10n_br_fiscal_xml_id:
            raise UserError(_(
                'Esta fatura não tem XML fiscal anexado. A nota pode não ter '
                'sido autorizada, ou o download falhou — use "Consultar '
                'Status Fiscal" para tentar de novo.'
            ))
        return self._url_download(self.l10n_br_fiscal_xml_id)

    def action_baixar_pdf_fiscal(self):
        self.ensure_one()
        if not self.l10n_br_fiscal_pdf_id:
            raise UserError(_(
                'Esta fatura não tem PDF fiscal anexado.'
            ))
        return self._url_download(self.l10n_br_fiscal_pdf_id)

    def _url_download(self, anexo):
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % anexo.id,
            'target': 'self',
        }

    # ------------------------------------------------------------------
    # ZIP — individual e em lote
    # ------------------------------------------------------------------
    def action_baixar_zip_fiscal(self):
        """Empacota XML e PDF das faturas selecionadas.

        Funciona com uma ou várias. O nome do arquivo indica o conteúdo,
        e faturas sem documento fiscal são ignoradas em silêncio — não faz
        sentido abortar o pacote inteiro porque uma nota não foi autorizada.
        """
        arquivos = []
        sem_documento = []

        for move in self:
            nome_base = (move.l10n_br_fiscal_number
                         or (move.name or str(move.id)).replace('/', '_'))
            tem_algo = False
            for anexo, sufixo in ((move.l10n_br_fiscal_xml_id, '.xml'),
                                  (move.l10n_br_fiscal_pdf_id, '.pdf')):
                if not anexo:
                    continue
                conteudo = self._conteudo_anexo(anexo)
                if conteudo:
                    arquivos.append(('NFSe_%s%s' % (nome_base, sufixo), conteudo))
                    tem_algo = True
            if not tem_algo:
                sem_documento.append(move.display_name)

        if not arquivos:
            raise UserError(_(
                'Nenhuma das faturas selecionadas tem documento fiscal '
                'anexado.'
            ))

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            for nome, conteudo in arquivos:
                zf.writestr(nome, conteudo)
            if sem_documento:
                # Registrar as ausências dentro do próprio pacote evita que
                # alguém receba o ZIP e presuma que está completo.
                zf.writestr('_faturas_sem_documento_fiscal.txt',
                            '\n'.join(sem_documento).encode('utf-8'))

        rotulo = (self[0].l10n_br_fiscal_number or 'notas') if len(self) == 1 \
            else 'notas_fiscais_%s' % len(self)
        anexo_zip = self.env['ir.attachment'].create({
            'name': 'NFSe_%s.zip' % rotulo,
            'raw': buffer.getvalue(),
            'mimetype': 'application/zip',
            # Sem res_model: é arquivo de conveniência, não documento da
            # fatura. Anexá-lo poluiria o chatter a cada download.
            'res_model': False,
            'res_id': False,
        })
        return self._url_download(anexo_zip)

    def _conteudo_anexo(self, anexo):
        """Bytes do anexo, seja qual for a forma de armazenamento."""
        try:
            if anexo.raw:
                return anexo.raw
            if anexo.datas:
                return base64.b64decode(anexo.datas)
        except Exception as exc:  # noqa: BLE001
            _logger.warning('Falha ao ler anexo %s: %s', anexo.id, exc)
        return None
