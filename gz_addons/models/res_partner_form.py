# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Enxuga o formulário do contato quando ele é pessoa física.

Um cadastro de PF não tem posição fiscal, condição de pagamento de
fornecedor nem extrato de conta corrente. Essas abas existem porque o
Odoo monta um formulário só para pessoa e empresa — e cada módulo
instalado empilha mais uma. Quem cadastra um paciente atravessa tudo
isso para preencher quatro campos.

Por que em Python e não em XML
------------------------------
As abas vêm de módulos que podem ou não estar instalados. Um <xpath>
fixo num arquivo XML derruba a carga do módulo inteiro com "Element
not found" se o alvo não existir. Aqui cada página só é alterada se
estiver no arch; o que faltar é ignorado — mas ANOTADO no log, que é a
diferença que importa (ver abaixo).

Por que o log de diagnóstico existe
-----------------------------------
A versão anterior deste código vivia no gz_clinica e listava
"partner_assign" e "geo_localization". Nenhum dos dois existe: o nome
real é "geo_location", do base_geolocalize. Como xpath sem
correspondência devolve lista vazia, o laço não iterava e nada
acontecia — sem erro, sem log, sem sintoma além da aba continuar lá.
O defeito sobreviveu porque falhava em silêncio.

Agora, um nome configurado que não casa com nada gera warning, e a
lista completa de páginas do formulário sai em debug. Se amanhã um
módulo renomear uma página, o log avisa em vez de a aba reaparecer
calada.

Onde este código mora
---------------------
No gz_addons, não no gz_clinica: a regra vale para todo indivíduo, seja
paciente ou não. É higiene de cadastro de contato.

Consequência assumida: numa instalação só com gz_clinica (sem
gz_addons) as abas voltam a aparecer. Não declaramos a dependência de
propósito — gz_addons puxa sale, website_sale, event_sale e portal, e
arrastar tudo isso para um módulo de clínica sairia caro por um ajuste
cosmético.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

#: Conjuntos de páginas ausentes já avisados neste processo. Ver
#: `_gz_diagnosticar_paginas` para a razão de a memória ser de processo.
_JA_AVISADO = set()

# Abas que nunca interessam neste negócio, PF ou PJ.
PAGINAS_OCULTAS_SEMPRE = {
    # base_geolocalize. O website_crm_partner_assign injeta os campos de
    # ativação/revisão de parceiro DENTRO dela — some tudo junto.
    "geo_location": "Atribuição de parceiro (base_geolocalize)",
}

# Abas que só fazem sentido para pessoa jurídica.
PAGINAS_SO_EMPRESA = {
    "accounting": "Faturamento (account)",
    "accounting_disabled": "Faturamento — variante de contato filho (account)",
    "customer_statement_page": "Extrato do Cliente (base_accounting_kit)",
    "supplier_statement": "Extrato do Fornecedor (base_accounting_kit)",
}

# Abas de empresa que precisam ABRIR em outra condição também.
#
# **Por que `sales_purchases` saiu da lista acima.** Ela guarda o
# `commission_id`, e a OCA de comissão o torna OBRIGATÓRIO quando o
# contato é marcado como representante (`view_partner_form_agent`).
#
# Com a aba escondida para pessoa física, marcar "Representante" numa PF
# tornava obrigatório um campo que a tela não mostrava. O Odoo recusava
# o salvamento com "Missing required fields" e não apontava nada — o
# campo inválido estava numa página invisível.
#
# Isso custou uma hora de investigação em 30/08/2026, e o pior é que o
# sintoma não sugere a causa: a pessoa marca "É Paciente", salva, e leva
# um erro sobre um campo de comissão que ela nem sabe que existe.
#
# **Esconder página não desliga validação.** Só tira do operador a
# chance de ver o que falta. Onde há campo obrigatório condicional, a
# condição de ocultar tem que incluir a condição que o torna
# obrigatório.
PAGINAS_ABREM_COM = {
    "sales_purchases": ("Vendas e Compras (base)", "agent"),
}

# Nota sobre nomes ausentes desta lista:
#   - "gz_receita" já nasce com invisible="not is_company" no próprio XML.
#   - "internal_notes" ficou de fora de propósito: anotação interna serve
#     tanto para pessoa quanto para empresa, não é campo "de empresa".
#   - Repare que o base_accounting_kit nomeia uma página com sufixo
#     "_page" e a outra sem. Não há padrão a inferir; os nomes vieram da
#     leitura do módulo, não de convenção.


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _gz_ocultar_pagina(self, no, condicao):
        """Soma uma condição ao invisible que a página já tiver.

        Preserva o original com OR em vez de sobrescrever: a página
        "accounting" nativa já vem com invisible="not is_company and
        parent_id" e grupos de acesso. Trocar a expressão apagaria essa
        regra sem ninguém perceber.
        """
        existente = no.get("invisible")
        no.set("invisible",
               f"({existente}) or ({condicao})" if existente else condicao)

    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(
            view_id=view_id, view_type=view_type, **options)
        if view_type != "form":
            return arch, view

        # As páginas de PAGINAS_ABREM_COM só ficam ocultas quando NEM a
        # condição de empresa NEM a de abertura valem. O campo da
        # condição pode não existir — `agent` vem da OCA de comissão, que
        # é opcional —, então ele é conferido no `_fields` antes de
        # entrar na expressão. Sem isso, a view quebraria inteira numa
        # base sem os módulos de comissão.
        abrem = []
        for nome, (_desc, campo) in PAGINAS_ABREM_COM.items():
            if campo in self._fields:
                abrem.append((nome, "not is_company and not %s" % campo))
            else:
                abrem.append((nome, "not is_company"))

        encontradas = set()
        for nome, condicao in [
            *((n, "True") for n in PAGINAS_OCULTAS_SEMPRE),
            *((n, "not is_company") for n in PAGINAS_SO_EMPRESA),
            *abrem,
        ]:
            nos = arch.xpath(f"//page[@name='{nome}']")
            if not nos:
                continue
            encontradas.add(nome)
            for no in nos:
                self._gz_ocultar_pagina(no, condicao)

        self._gz_diagnosticar_paginas(arch, encontradas)
        return arch, view

    @api.model
    def _gz_diagnosticar_paginas(self, arch, encontradas):
        """Denuncia nome configurado que não existe no formulário.

        É a rede contra o modo de falha que originou este arquivo. Sai
        em warning porque uma aba que deveria sumir e não sumiu é um
        defeito, não um detalhe: o log é o único sintoma antes de
        alguém reparar na tela.

        **Só no formulário completo, e uma vez por conjunto.** O
        `res.partner` tem vários formulários — o simplificado, o de
        contato filho —, e nenhum deles tem estas páginas. Avisar em
        todos enchia o log com alarme falso a cada carga de tela, e o
        efeito era o previsível: o aviso VERDADEIRO se perdia no meio.
        Aviso que dispara sempre é aviso que ninguém lê.

        A memória é de processo e some no restart. É o certo aqui: o log
        de um worker novo deve trazer o diagnóstico de novo, senão um
        problema real ficaria invisível depois do primeiro reinício.
        """
        if not arch.xpath("//notebook"):
            return
        configuradas = (set(PAGINAS_OCULTAS_SEMPRE) | set(PAGINAS_SO_EMPRESA)
                        | set(PAGINAS_ABREM_COM))
        ausentes = configuradas - encontradas
        # Formulário parcial: se quase nada foi encontrado, é outra view
        # e não uma configuração obsoleta.
        if ausentes and not encontradas:
            return
        if ausentes and frozenset(ausentes) in _JA_AVISADO:
            return
        if ausentes:
            _JA_AVISADO.add(frozenset(ausentes))
            _logger.warning(
                "gz_addons: páginas configuradas para ocultar que não "
                "existem no formulário de res.partner: %s. O módulo que "
                "as fornecia pode ter sido desinstalado ou ter renomeado "
                "a página — a configuração está obsoleta.",
                ", ".join(sorted(ausentes)),
            )

        if _logger.isEnabledFor(logging.DEBUG):
            todas = [
                (p.get("name") or "—", p.get("string") or "—")
                for p in arch.xpath("//page")
            ]
            _logger.debug(
                "gz_addons: páginas presentes em res.partner (form): %s",
                "; ".join(f"{n} [{s}]" for n, s in todas),
            )
