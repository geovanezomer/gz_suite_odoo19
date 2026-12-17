# -*- coding: utf-8 -*-
"""O que falta para a unidade emitir nota (B2 0811r).

Contribuição deste módulo ao ponto ``res.company._gz_pendencias()`` do gz_base. As verificações
moravam no gz_mcp (`mcp_configuracao.py`, ferramenta `configuracao_pendente`); a regra é de quem
emite a nota. Os textos, a gravidade e a ordem são os de antes — a ferramenta MCP devolve o mesmo
(gz_mcp/tests/test_configuracao_pendente_mesma_saida.py).
"""
from odoo import _, models

EMPRESA = "base.action_res_company_form"


class ResCompanyPendenciasFiscais(models.Model):
    _inherit = "res.company"

    def _gz_pendencias(self):
        return self._gz_pendencias_somar(
            super()._gz_pendencias(), self._gz_pendencias_fiscais,
            "verificações da empresa e da Focus (gz_emissao_notas_focus)")

    def _gz_pendencias_fiscais(self):
        self.ensure_one()
        empresa = self
        p = self._gz_pendencia
        itens = []

        # ── Empresa
        if not empresa.vat:
            itens.append(p("empresa.cnpj", "Empresa", "CNPJ não informado",
                           "Configurações → Empresas", acao=EMPRESA, sequencia=10))
        if not empresa.country_id:
            itens.append(p("empresa.pais", "Empresa", "País não informado",
                           "Configurações → Empresas", acao=EMPRESA, sequencia=10))
        if not empresa.street or not empresa.zip:
            itens.append(p("empresa.endereco", "Empresa",
                           "Endereço incompleto — a NFS-e exige logradouro e CEP do prestador",
                           "Configurações → Empresas", acao=EMPRESA, sequencia=10))

        # ── Fiscal (emissão de NFS-e)
        #
        # Nasceu de um levantamento em que QUATRO das cinco empresas não tinham token da Focus —
        # e nada no sistema dizia isso. A nota só falharia na hora de emitir, no balcão.
        if not empresa.l10n_br_fiscal_api_token:
            itens.append(p(
                "fiscal.focus_token", "Fiscal",
                "Sem token da Focus NFe — esta empresa NÃO emite nota. O token é por CNPJ, "
                "pegue no painel da Focus",
                "Configurações → Empresas → Token API Focus NFe", acao=EMPRESA, sequencia=20))
        # 26/09/2026: a pergunta certa é "o aviso está REGISTRADO na Focus?", e não "existe
        # token?". O campo é só do administrador: lido com sudo, como antes.
        if not empresa.sudo().l10n_br_focus_gatilho_id:
            itens.append(p(
                "fiscal.focus_aviso", "Fiscal",
                "Aviso da Focus não registrado — a nota é emitida, mas a autorização só chega "
                "pela consulta periódica, com atraso de até um ciclo",
                "Configurações → NF Focus → Registrar aviso na Focus (com a empresa ativa)",
                "atrapalha", acao=EMPRESA, sequencia=20))
        if not empresa.l10n_br_inscricao_municipal:
            itens.append(p(
                "fiscal.inscricao_municipal", "Fiscal",
                "Sem inscrição municipal — a maioria das prefeituras recusa a NFS-e sem ela",
                "Configurações → Empresas", acao=EMPRESA, sequencia=20))
        # ── Reforma Tributária 2027 (RT27 E8): só com o botão LIGADO — desligado, a lista é a
        # de antes. O dono das verificações é `_gz_rt_pendencias`.
        if empresa.sudo().gz_rt_ativo:
            for codigo, texto, impede in empresa._gz_rt_pendencias(ligada=True):
                itens.append(p(
                    codigo, "Fiscal", _("Reforma 2027: %s") % texto,
                    "Contabilidade → Configurações → Impostos → Reforma Tributária (IBS/CBS)",
                    "impede" if impede else "atrapalha", sequencia=25))
        return itens
