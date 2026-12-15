# -*- coding: utf-8 -*-
"""Confirmação antes de gravar os dados da Receita.

De onde veio
------------
Estudando o ``l10n_br_crm_cnpj_search`` da OCA, que abre uma tela com os
dados consultados antes de tocar no cadastro. Nossa versão original
gravava direto e registrava as divergências no chatter depois.

Por que o deles é melhor
------------------------
A diferença aparece no caso ruim. Se a Receita traz endereço
desatualizado — e traz, porque a base pública nem sempre acompanha
mudança recente — no modelo anterior o cadastro já foi alterado e alguém
precisa descobrir e desfazer. Aqui nada foi tocado até alguém olhar.

Também muda quem decide sobre divergência. Antes, campo já preenchido era
preservado e a divergência ia para o chatter — decisão do sistema. Agora
o operador vê os dois valores lado a lado e escolhe.

O que **não** copiamos
----------------------
A OCA guarda CNAE e natureza jurídica como modelos relacionais
(``cnae_main_id``, ``legal_nature_id``), o que permite agrupar. É melhor
para relatório, e exigiria cadastrar a tabela CNAE inteira — mais de mil
registros para um campo que hoje só se lê. Ficou como texto.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.gz_cnpj_api import (
    CnpjIndisponivel,
    consultar,
    digitos,
    normalizar,
)

_logger = logging.getLogger(__name__)


class GzCnpjConfirmacao(models.TransientModel):
    _name = "gz.cnpj.confirmacao"
    _description = "Confirmação dos dados do CNPJ"

    partner_id = fields.Many2one(
        "res.partner", string="Parceiro", required=True, readonly=True)
    documento = fields.Char(string="CNPJ", readonly=True)

    aviso = fields.Html(
        string="Atenção", readonly=True,
        help="Situação cadastral irregular e outros pontos que merecem "
             "olhar antes de gravar.")
    situacao = fields.Char(string="Situação na Receita", readonly=True)
    situacao_risco = fields.Boolean(readonly=True)

    linha_ids = fields.One2many(
        "gz.cnpj.confirmacao.linha", "wizard_id", string="Campos")
    tem_divergencia = fields.Boolean(compute="_compute_contadores")
    quantidade_marcada = fields.Integer(compute="_compute_contadores")

    @api.depends("linha_ids.aplicar", "linha_ids.diverge")
    def _compute_contadores(self):
        for rec in self:
            rec.tem_divergencia = any(rec.linha_ids.mapped("diverge"))
            rec.quantidade_marcada = len(rec.linha_ids.filtered("aplicar"))

    # ------------------------------------------------------------------
    # Montagem
    # ------------------------------------------------------------------
    @api.model
    def gz_abrir(self, partner):
        """Consulta a Receita e monta o wizard — sem gravar nada."""
        documento = digitos(partner.vat)
        if len(documento) != 14:
            raise UserError(_(
                "Informe um CNPJ válido no campo de identificação fiscal "
                "antes de consultar.\n\n"
                "A consulta só existe para pessoa jurídica: CPF não tem "
                "base pública com estes dados."))

        try:
            dados = normalizar(consultar(documento))
        except CnpjIndisponivel as exc:
            raise UserError(_(
                "%s\n\nO cadastro continua editável normalmente — preencha "
                "à mão e siga."
            ) % exc)

        wizard = self.create({
            "partner_id": partner.id,
            "documento": documento,
            "situacao": dados["situacao_rotulo"],
            "situacao_risco": dados["situacao"] in (
                "cancelada", "suspensa", "inapta", "baixada", "nula"),
            "aviso": "<br/>".join(
                "• %s" % a for a in dados["avisos"]) or "",
        })
        wizard.linha_ids = wizard._gz_montar_linhas(partner, dados)
        wizard._gz_guardar_fiscal(dados)

        return {
            "type": "ir.actions.act_window",
            "name": _("Dados da Receita — %s") % partner.display_name,
            "res_model": self._name,
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def _gz_montar_linhas(self, partner, dados):
        """Uma linha por campo, com o valor atual e o da Receita.

        Pré-marca o que está vazio e **não** pré-marca divergência: o
        padrão continua sendo não sobrescrever o que alguém digitou. A
        diferença é que agora dá para mudar de ideia na hora.
        """
        # O l10n_br COMPÕE o `street` a partir de `street_name` e
        # `street_number` — escrever `street` direto é ignorado, e o campo
        # volta ao valor anterior na próxima recomposição.
        #
        # Descoberto ao rodar a suíte: o teste marcava tudo, aplicava, e o
        # endereço continuava o antigo com o número novo colado no fim.
        cadastro = dict(dados["cadastro"])
        if "street_name" in partner._fields and cadastro.get("street"):
            cadastro["street_name"] = cadastro.pop("street")

        linhas = []
        for campo, valor in cadastro.items():
            if not valor or campo not in partner._fields:
                continue
            atual = partner[campo]
            if isinstance(atual, models.BaseModel):
                continue
            atual_txt = "" if atual in (False, None) else str(atual)
            novo_txt = str(valor)
            if atual_txt.strip() == novo_txt.strip():
                continue
            diverge = bool(atual_txt.strip())
            linhas.append((0, 0, {
                "campo": campo,
                "rotulo": partner._fields[campo].string or campo,
                "valor_atual": atual_txt,
                "valor_receita": novo_txt,
                "diverge": diverge,
                "aplicar": not diverge,
            }))

        for campo, valor, rotulo in (
                ("street_number", dados["numero"], _("Número")),
                ("gz_bairro", dados["bairro"], _("Bairro"))):
            if not valor or campo not in partner._fields:
                continue
            atual = partner[campo] or ""
            if str(atual).strip() == str(valor).strip():
                continue
            diverge = bool(str(atual).strip())
            linhas.append((0, 0, {
                "campo": campo,
                "rotulo": rotulo,
                "valor_atual": str(atual),
                "valor_receita": str(valor),
                "diverge": diverge,
                "aplicar": not diverge,
            }))
        return linhas

    def _gz_guardar_fiscal(self, dados):
        """Situação, CNAE e regime ficam no wizard até a confirmação.

        Guardados em JSON no campo técnico porque não são escolha do
        operador — são o estado na Receita, e vão inteiros ou não vão.
        """
        import json
        self.dados_fiscais = json.dumps(dados["fiscal"], default=str)
        self.cep_receita = dados["cadastro"].get("zip") or ""

    dados_fiscais = fields.Text(readonly=True)
    cep_receita = fields.Char(readonly=True)

    # ------------------------------------------------------------------
    # Aplicação
    # ------------------------------------------------------------------
    def action_marcar_todas(self):
        self.ensure_one()
        self.linha_ids.aplicar = True
        return self._recarregar()

    def action_marcar_apenas_vazios(self):
        """Volta ao padrão: preenche o vazio, preserva o preenchido."""
        self.ensure_one()
        for linha in self.linha_ids:
            linha.aplicar = not linha.diverge
        return self._recarregar()

    def action_desmarcar_todas(self):
        self.ensure_one()
        self.linha_ids.aplicar = False
        return self._recarregar()

    def _recarregar(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_aplicar(self):
        """Grava o que foi marcado."""
        self.ensure_one()
        import json

        parceiro = self.partner_id
        vals = {}
        for linha in self.linha_ids.filtered("aplicar"):
            if linha.campo in parceiro._fields:
                vals[linha.campo] = linha.valor_receita

        # Estado e cidade pelo CEP, que é a fonte que a base já usa e traz
        # o city_id do l10n_br. A UF da Receita entra só como conferência.
        if self.cep_receita:
            endereco = parceiro._gz_lookup_cep(self.cep_receita)
            for campo in ("state_id", "country_id", "city_id"):
                if endereco.get(campo) and campo in parceiro._fields:
                    if not parceiro[campo]:
                        vals[campo] = endereco[campo]

        # Bloco fiscal: sempre atualizado, independente das marcações.
        # Situação cadastral e CNAE não são "dado que alguém digitou" —
        # são o estado na Receita naquele instante, e preservar o antigo
        # seria preservar informação vencida.
        if self.dados_fiscais:
            try:
                vals.update(json.loads(self.dados_fiscais))
            except ValueError:
                _logger.warning(
                    "GZ CNPJ: bloco fiscal inválido no wizard %s.", self.id)
        vals["gz_cnpj_consultado_em"] = fields.Datetime.now()

        parceiro.write(vals)
        parceiro._gz_registrar_consulta_wizard(self)

        aplicados = len(self.linha_ids.filtered("aplicar"))
        recusados = len(self.linha_ids.filtered(
            lambda l: l.diverge and not l.aplicar))
        partes = [_("%s campo(s) atualizado(s).") % aplicados]
        if recusados:
            partes.append(_(
                "%s divergência(s) mantida(s) como estavam.") % recusados)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Cadastro atualizado"),
                "message": " ".join(partes),
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class GzCnpjConfirmacaoLinha(models.TransientModel):
    _name = "gz.cnpj.confirmacao.linha"
    _description = "Campo da confirmação de CNPJ"
    _order = "diverge desc, rotulo"

    wizard_id = fields.Many2one(
        "gz.cnpj.confirmacao", required=True, ondelete="cascade")
    # 'campo' guarda o nome técnico (ex.: street) e 'rotulo' o legível
    # (ex.: Rua). Sem string explícita, o Odoo rotulava 'campo' como
    # "Campo" — igual ao rotulo, e o registry acusava a duplicidade.
    campo = fields.Char(string="Campo (técnico)", readonly=True)
    rotulo = fields.Char(string="Campo", readonly=True)
    valor_atual = fields.Char(string="No cadastro", readonly=True)
    valor_receita = fields.Char(string="Na Receita", readonly=True)
    diverge = fields.Boolean(
        string="Diverge", readonly=True,
        help="O campo já tem valor diferente. Marcar substitui o que está "
             "lá — e quem digitou pode ter tido um motivo.")
    aplicar = fields.Boolean(string="Aplicar")
