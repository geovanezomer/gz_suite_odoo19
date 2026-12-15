# -*- coding: utf-8 -*-
"""Revínculo de parceiro, produto padrão e prévia do lançamento.

Cinco melhorias nascidas do que apareceu em 08/09/2026 ao tentar
lançar 30 notas de uma vez.

1. REVÍNCULO DE PARCEIRO
   `partner_id` era resolvido UMA vez, na importação. Quem cadastrava
   o fornecedor depois ficava com todas as notas anteriores órfãs —
   para sempre. Foram encontradas 43 notas de três CNPJs recém
   cadastrados, todas sem parceiro.

   E não é cosmético: nota sem parceiro NÃO LANÇA e não entra na
   conferência do repasse PJ. O fornecedor existia, o trabalho estava
   feito, e o sistema continuava dizendo que não.

   Agora: criar um parceiro (ou dar CNPJ a um existente) revincula as
   notas órfãs daquele documento, e há ação em lote para o passado.

2. PRODUTO PADRÃO
   O lançamento montava a linha com descrição e valor, e buscava a
   conta numa cadeia própria. Mas os produtos de serviço PJ carregam
   conta E as quatro retenções (IRRF, PIS/COFINS/CSLL, INSS, ISS) —
   exatamente o que o lançamento remontava à mão.

   Usar o produto acerta a conta e as retenções de uma vez. Erro em
   retenção dói mais que erro em conta: a conta se corrige no
   lançamento, a retenção vira imposto pago a menor.

3. A MEMÓRIA APRENDE PRODUTO, não só conta
   Corrigiu para "odontológico sem cessão" numa nota daquele
   prestador? A próxima nasce assim.

4. PRÉVIA SEM GRAVAR
   Antes só se descobria a conta DEPOIS de criar a fatura. Em trinta
   notas, trinta rascunhos para conferir e possivelmente refazer.

5. TRAVA DE EMPRESA NO LOTE
   "Não importe notas de uma filial em outra" — vira recusa dura, não
   confiança em quem chama.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ResPartnerRevinculo(models.Model):
    _inherit = "res.partner"

    def _gz_revincular_notas(self):
        """Adota as notas órfãs com o CNPJ deste parceiro.

        Só toca em nota SEM parceiro: nota já vinculada pode ter sido
        apontada a outro parceiro de propósito (matriz x filial do
        prestador), e sobrescrever isso seria decidir por quem
        decidiu.
        """
        Nota = self.env.get("gz.nfe.recebida")
        if Nota is None:
            return 0
        total = 0
        for parceiro in self:
            doc = "".join(c for c in (parceiro.vat or "") if c.isdigit())
            if not doc:
                continue
            orfas = Nota.sudo().search([
                ("partner_id", "=", False),
                ("emitente_cnpj", "=", doc),
            ])
            if not orfas:
                continue
            orfas.write({"partner_id": parceiro.id})
            total += len(orfas)
            _logger.info(
                "GZ: %s nota(s) revinculada(s) a %s (%s).",
                len(orfas), parceiro.display_name, doc)
        return total

    @api.model_create_multi
    def create(self, vals_list):
        parceiros = super().create(vals_list)
        try:
            parceiros._gz_revincular_notas()
        except Exception as exc:  # noqa: BLE001
            # Revincular é conveniência: falhar aqui não pode impedir
            # o cadastro do fornecedor, que é o trabalho real.
            _logger.info("GZ: revínculo no create falhou (%s).", exc)
        return parceiros

    def write(self, vals):
        res = super().write(vals)
        if "vat" in vals:
            try:
                self._gz_revincular_notas()
            except Exception as exc:  # noqa: BLE001
                _logger.info("GZ: revínculo no write falhou (%s).", exc)
        return res


class ResCompanyProdutoNfse(models.Model):
    _inherit = "res.company"

    gz_produto_padrao_nfse_id = fields.Many2one(
        "product.product",
        string="Produto padrão para notas de entrada",
        domain="[('type', '=', 'service')]",
        help="Usado ao lançar uma NFS-e quando a memória não souber "
             "qual serviço é. O produto carrega a conta contábil E as "
             "retenções (IRRF, PIS/COFINS/CSLL, INSS, ISS) — acertar "
             "o produto acerta as duas coisas de uma vez.\n\n"
             "Erro em retenção dói mais que erro em conta: a conta se "
             "corrige no lançamento; a retenção vira imposto pago a "
             "menor.")


class ResConfigSettingsProdutoNfse(models.TransientModel):
    _inherit = "res.config.settings"

    gz_produto_padrao_nfse_id = fields.Many2one(
        related="company_id.gz_produto_padrao_nfse_id", readonly=False,
        string="Produto padrão para notas de entrada")


class GzNfeRecebidaPrevia(models.Model):
    _inherit = "gz.nfe.recebida"

    def action_gz_revincular_parceiro(self):
        """Botão: tenta achar o parceiro desta nota agora.

        Existe para o caso comum de cadastrar o fornecedor com a nota
        aberta na tela — sem isto, seria preciso reimportar.
        """
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_gz_revincular_parceiro", self.env.uid)
        adotadas = 0
        for nota in self:
            if nota.partner_id or not nota.emitente_cnpj:
                continue
            nota._gz_parceiro_do_prestador()
            if nota.partner_id:
                adotadas += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Revínculo"),
                "message": _("%s nota(s) vinculada(s).") % adotadas,
                "type": "success" if adotadas else "warning",
            },
        }

    def gz_previa_lancamento(self):
        """O que ACONTECERIA se esta nota fosse lançada. Não grava.

        Antes só se descobria a conta depois de criar a fatura — em
        trinta notas, trinta rascunhos para conferir e talvez refazer.
        A prévia inverte isso: confere primeiro, lança depois.

        Diz também DE ONDE veio a conta. "Memória" e "padrão" pedem
        atenções diferentes: a primeira já foi decidida por alguém, a
        segunda é chute do sistema.
        """
        self.ensure_one()
        empresa = self.company_id
        conta = origem = False
        origem_falha = ""
        produto = empresa.sudo().gz_produto_padrao_nfse_id

        Memoria = self.env.get("gz.conta.memoria")
        if Memoria is not None and self.partner_id:
            try:
                achado = Memoria.sudo().gz_sugerir(
                    self.partner_id,
                    descricao=self.servico_descricao,
                    company=empresa)
                if achado and achado.get("account_id"):
                    conta = self.env["account.account"].browse(
                        achado["account_id"]).exists()
                    origem = _("memória (%s ocorrência(s))") % (
                        achado.get("ocorrencias") or 0)
            except Exception as exc:  # noqa: BLE001
                # LOGA, não engole (auditoria 09/09/2026). A prévia diz
                # DE ONDE veio a conta; se a memória falhar por bug e
                # o código seguir em silêncio, ela dirá "conta padrão"
                # — plausível e falso. Quem lê o log descobre; quem lê
                # a prévia, não.
                _logger.warning(
                    "Prévia da nota %s: consulta à memória falhou (%s); "
                    "caindo para o mapa de código de serviço.",
                    self.id, exc)
                origem_falha = _("memória indisponível — ")
        if not conta:
            conta = self._gz_conta_do_codigo_servico()
            if conta:
                origem = origem_falha + (
                    _("conta padrão da empresa")
                    if conta == empresa.sudo().gz_conta_padrao_nfse_id
                    else _("mapa de código de serviço"))

        # Pela mesma fonte da fatura (09/09/2026): a prévia existe
        # para dizer o que VAI acontecer, e mostrar os campos crus
        # mostraria PIS e COFINS que o lançamento vai desprezar.
        csll_r, pis_r, cofins_r, composto = self._gz_retencao_pcc()
        retencoes = {
            "IRRF": self.retencao_irrf,
            "CSLL/PIS/COFINS (4,65%)" if composto else "CSLL": csll_r,
            "PIS": pis_r,
            "COFINS": cofins_r,
            "INSS": self.retencao_inss,
        }
        return {
            "nota_id": self.id,
            "numero": self.numero,
            "emitente": self.emitente_nome,
            "cnpj": self.emitente_cnpj,
            "empresa": empresa.display_name,
            "valor": self.valor_total,
            "servico": self.servico_descricao,
            "codigo_servico": self.codigo_servico,
            "parceiro": (self.partner_id.display_name
                         if self.partner_id else None),
            "parceiro_orfao": not bool(self.partner_id),
            "conta": conta.display_name if conta else None,
            "conta_origem": origem,
            "produto_padrao": (produto.display_name
                               if produto else None),
            "retencoes": {k: v for k, v in retencoes.items() if v},
            "pronta_para_lancar": bool(conta and self.partner_id),
            "impedimento": (
                None if (conta and self.partner_id)
                else (_("sem parceiro vinculado — cadastre o "
                        "fornecedor ou use o revínculo")
                      if not self.partner_id
                      else _("nenhuma conta pôde ser determinada — "
                             "configure a conta padrão da empresa"))),
        }
