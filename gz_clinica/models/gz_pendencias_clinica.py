# -*- coding: utf-8 -*-
"""O que falta configurar na clínica (B2 0811r).

Contribuição do gz_clinica ao ponto ``res.company._gz_pendencias()`` do gz_base: procedimentos,
especialidades, profissionais de saúde e o catálogo do programa de indicação. Moravam no gz_mcp
(ferramenta `configuracao_pendente`); textos, gravidade e ordem são os de antes — a ferramenta
devolve o mesmo (gz_mcp/tests/test_configuracao_pendente_mesma_saida.py).
"""
from odoo import models


class ResCompanyPendenciasClinica(models.Model):
    _inherit = "res.company"

    def _gz_pendencias(self):
        return self._gz_pendencias_somar(
            super()._gz_pendencias(), self._gz_pendencias_clinica,
            "verificações da clínica (gz_clinica)")

    def _gz_pendencias_clinica(self):
        self.ensure_one()
        itens = []

        def anotar(chave, area, o_que, onde, gravidade="impede", acao=None, sequencia=60):
            itens.append(self._gz_pendencia(chave, area, o_que, onde, gravidade, acao,
                                            sequencia))

        # ── Clínica. SEM filtro de empresa, de propósito: o procedimento é CATÁLOGO
        # COMPARTILHADO — não tem `company_id` (a versão antiga filtrava e a ferramenta inteira
        # morria com "Invalid field", justamente na implantação).
        Proc = self.env["gz.clinica.procedimento"].sudo()
        sem_produto = Proc.search_count([("product_id", "=", False)])
        if sem_produto:
            anotar("clinica.procedimento_sem_produto", "Clínica",
                   "%s procedimento(s) sem produto — não faturam" % sem_produto,
                   "Clínica → Configuração → Procedimentos", acao="gz_clinica.action_procedimento")
        if not Proc.search_count([]):
            anotar("clinica.sem_procedimento", "Clínica", "Nenhum procedimento cadastrado",
                   "Clínica → Configuração → Procedimentos", acao="gz_clinica.action_procedimento")
        if not self.env["gz.clinica.especialidade"].sudo().search_count([]):
            anotar("clinica.sem_especialidade", "Clínica", "Nenhuma especialidade cadastrada",
                   "Clínica → Configuração → Especialidades", "atrapalha",
                   "gz_clinica.action_especialidade")

        # ── Profissionais
        if not self.env["hr.employee"].sudo().search_count(
                [("is_profissional_saude", "=", True)]):
            anotar("profissionais.sem_profissional", "Profissionais",
                   "Nenhum profissional de saúde", "Funcionários",
                   acao="gz_clinica.action_profissional", sequencia=70)

        # ── Programa de indicação
        if self.gz_referral_ativo and not self.env["gz.clinica.recompensa"].sudo().search_count([]):
            anotar("indicacoes.catalogo_vazio", "Indicações",
                   "Programa ligado e catálogo de recompensas "
                   "VAZIO — o paciente não tem o que trocar",
                   "Clínica → Configuração → Catálogo", acao="gz_clinica.action_recompensa",
                   sequencia=90)
        return itens
