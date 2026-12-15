# -*- coding: utf-8 -*-
"""O TERMO ADITIVO ao contrato de adesão (FR3, 22/10/2026; D-R4 e A4 da Gestão de Contratos).

"Editar contrato" (F15) de quem JÁ é associado: a recepção revisa dados do titular ou dos
dependentes ativos e o titular assina um aditivo de RETIFICAÇÃO (parecer 08 §8.1: o documento
assinado antes fica íntegro; o novo cita o anterior e diz o que muda, "demais condições mantidas").

* tipo de termo próprio (`tipo_termo_aditivo`, código TADIT, efeito `aditivo`), com o modelo e a
  versão semeados (`data/termo_aditivo_data.xml`) e o parâmetro `gz_termos.aditivo_modelo_id`
  (sem ele, o modelo semeado);
* o que muda vai no PRÓPRIO contrato: `gz_aditivo_dados` (os valores a aplicar, no formato do
  cadastro) e `gz_aditivo_resumo` (o "antes → depois" do Anexo I e das telas); o contrato
  original citado em `gz_aditivo_original_id`. Os três são do servidor (fora de `sudo`, nem a
  equipe os grava — a mesma regra de `CAMPOS_DO_FLUXO`);
* o efeito, AO ASSINAR, é do `gz_clinica` (`gz_aplicar_aditivo`): só os dados da lista fechada —
  plano, adesão, permanência, multa e aceite não mudam (A4). Até a assinatura, o contrato atual
  vale como está;
* o aditivo NÃO entra na junção dos termos da família (só adesão/inclusão entram) nem nos eventos
  automáticos (`EVENTOS`): nasce só por `_gz_termo_aditivo`, chamado no servidor.
"""
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_contratos.models.contrato import GzDados

from .termos import _parametro

#: os campos do aditivo que só o servidor grava
CAMPOS_DO_ADITIVO = ("gz_aditivo_dados", "gz_aditivo_resumo", "gz_aditivo_original_id")
XMLID_MODELO = "gz_contratos_clinica.modelo_termo_aditivo"
XMLID_TIPO = "gz_contratos_clinica.tipo_termo_aditivo"


class GzContratoAditivo(models.Model):
    _inherit = "gz.contrato"

    gz_aditivo_dados = fields.Json(
        "O que o aditivo aplica", readonly=True, copy=False,
        help="Os dados que o aditivo grava no cadastro ao ser assinado (servidor).")
    gz_aditivo_resumo = fields.Json(
        "O que muda (antes → depois)", readonly=True, copy=False,
        help="[{quem, rotulo, antes, depois}] — o Anexo I do aditivo e as telas.")
    gz_aditivo_original_id = fields.Many2one(
        "gz.contrato", "Contrato que o aditivo retifica", readonly=True, copy=False,
        index="btree_not_null")

    def _gz_aditivo_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DO_ADITIVO) & set(vals) for vals in vals_list):
            raise UserError(_("O conteúdo do aditivo é gravado só pelo sistema — nunca à mão."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_aditivo_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_aditivo_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in CAMPOS_DO_ADITIVO])

    # ── o texto ──────────────────────────────────────────────────────────
    def _gz_dados_extras(self):
        dados = super()._gz_dados_extras()
        original = self.gz_aditivo_original_id.sudo()
        dados["aditivo"] = GzDados("aditivo", {
            "original_numero": original.name or "-",
            "original_data": (original.data_assinatura or original.create_date).strftime(
                "%d/%m/%Y") if original else "-",
        })
        return dados

    def _gz_precisa_convenio(self):
        self.ensure_one()
        return self.efeito == "aditivo" or super()._gz_precisa_convenio()

    def _gz_anexo_aditivo_mudancas(self):
        """O Anexo I do aditivo: quem, o dado, antes e depois."""
        linhas = [Markup("<tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>") % (
            _("Quem"), _("Dado"), _("Antes"), _("Depois"))]
        for item in self.gz_aditivo_resumo or []:
            if not isinstance(item, dict):
                continue
            linhas.append(Markup("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>") % (
                escape(item.get("quem") or ""), escape(item.get("rotulo") or ""),
                escape(item.get("antes") or "—"), escape(item.get("depois") or "—")))
        if len(linhas) == 1:
            raise UserError(_("O aditivo não tem o que mudar."))
        final = []
        uc = (self.gz_aditivo_dados or {}).get("uc") if isinstance(self.gz_aditivo_dados, dict) \
            else None
        if isinstance(uc, dict) and uc.get("para"):
            # R4b (decisão do dono): a troca de UC é aditivo com NOVA autorização de débito
            final.append(Markup("<p>%s</p>") % (_(
                "O titular autoriza o débito da mensalidade do programa na conta de energia da "
                "Unidade Consumidora %(para)s, no lugar da Unidade Consumidora %(de)s, a partir "
                "da próxima cobrança.") % {"para": uc.get("para"), "de": uc.get("de") or "-"}))
        # R4b: permanência, aceite e prazos contam do termo ORIGINAL (citado no corpo, nº e data)
        final.append(Markup("<p><strong>%s</strong></p>") % _(
            "Demais condições do termo original mantidas."))
        return Markup("<table class='ficha'>%s</table>") % Markup("").join(linhas) \
            + Markup("").join(final)

    # ── o efeito, ao assinar ────────────────────────────────────────────
    def _gz_validar_efeito_aditivo(self):
        vinculo = self.vinculo_id.sudo()
        if not vinculo or vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("O aditivo vale só para o titular ativo do convênio."))
        # FR4 (troca de UC): conferida de novo ao CRIAR o pedido de assinatura (o `gz_contratos`
        # chama esta validação em `action_criar_pedido_assinatura`) — a UC nova que já é de outra
        # família, ou a UC do contrato trocada no meio do caminho, não chegam ao celular do
        # titular. O efeito (`gz_aplicar_aditivo`) confere tudo de novo na assinatura: se algo
        # mudou entre o envio e a assinatura, o efeito falha e o gestor recebe a atividade
        # "efeito pendente" (o `gz_contratos`), sem gravar nada pela metade.
        uc = (self.sudo().gz_aditivo_dados or {}).get("uc")
        if uc:
            vinculo._gz_aditivo_conferir_uc(uc)

    def _gz_efeito_aditivo(self):
        self.vinculo_id.sudo().gz_aplicar_aditivo(
            self.gz_aditivo_dados or {},
            evidencia=_("Termo aditivo %s assinado eletronicamente") % self.name)


class PacienteConvenioAditivo(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_termo_aditivo(self, dados, resumo, original=None):
        """O termo aditivo deste titular, pronto para o envio (`envio_pendente`): o modelo do
        parâmetro (ou o semeado), a empresa do convênio, o contratante = o titular. Só o servidor
        chama (método privado). Devolve o contrato."""
        self.ensure_one()
        vinculo = self.sudo()
        if vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("O aditivo vale só para o titular ativo do convênio."))
        if not resumo:
            raise UserError(_("O aditivo não tem o que mudar."))
        tipo = self.env.ref(XMLID_TIPO, raise_if_not_found=False)
        Modelo = self.env["gz.contrato.modelo"].sudo()
        modelo = Modelo.browse(int(_parametro(self.env, "aditivo_modelo_id", "0") or 0)).exists() \
            or self.env.ref(XMLID_MODELO, raise_if_not_found=False)
        versao = modelo.sudo().versao_atual_id if modelo else False
        if not tipo or not versao:
            raise UserError(_("O modelo do termo aditivo não está configurado (Contratos › "
                              "Modelos)."))
        contrato = vinculo._gz_termo_criar(tipo, versao, vinculo, vinculo.browse())
        contrato.sudo().write({"gz_aditivo_dados": dados, "gz_aditivo_resumo": resumo,
                               "gz_aditivo_original_id": original.id if original else False})
        return contrato
