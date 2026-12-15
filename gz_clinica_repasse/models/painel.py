# -*- coding: utf-8 -*-
"""Cartões do repasse no painel da clínica (tarefa B1, §4.7 G7 e P4).

Estende o gancho `gz.clinica.indicadores._gz_cartoes` (contrato §3.5 da
onda 0 do upgrade clínico):

* Gestão — `repasse_previsto_mes`, "Repasse do mês": Σ `valor_repasse` das
  linhas não canceladas da competência, nas empresas marcadas;
* Profissional — `meu_repasse_previsto`, "Meu repasse do mês": o mesmo, só
  as linhas do usuário (Q5: o médico que também é gestor vê, na aba dele,
  só o dele).

Sem `sudo` (§3.5): a soma sai do ambiente de quem olha, com as regras de
acesso das linhas (médico só o próprio, empresa do seletor). Quem não lê
linha de repasse não recebe o cartão. Sem cor de partida: o semáforo só
colore se o dono configurar o código no parâmetro `gz_clinica.semaforo`.
A competência é o mês do período (a linha normal é do mês da execução; o
ajuste, do mês em que foi gerado).
"""
from odoo import api, fields, models

#: perfil → (código, sequência). As sequências seguem a ordem do §4.7, de
#: 10 em 10: o repasse é o 7º cartão da Gestão e o 6º do Profissional.
CARTOES_REPASSE = {
    "gestao": ("repasse_previsto_mes", 70),
    "profissional": ("meu_repasse_previsto", 60),
}


class GzClinicaIndicadoresRepasse(models.AbstractModel):
    _inherit = "gz.clinica.indicadores"

    @api.model
    def _gz_cartoes(self, perfil, periodo, empresas):
        res = super()._gz_cartoes(perfil, periodo, empresas)
        cartao = self._gz_cartao_repasse(perfil, periodo, empresas)
        if cartao:
            res.append(cartao)
        return res

    @api.model
    def _gz_cartao_repasse(self, perfil, periodo, empresas):
        """O cartão do repasse do perfil, ou None (perfil sem cartão de
        repasse, ou usuário que não lê linha de repasse)."""
        if perfil not in CARTOES_REPASSE:
            return None
        Linha = self.env["gz.clinica.repasse.linha"]
        if not Linha.has_access("read"):
            return None
        codigo, sequencia = CARTOES_REPASSE[perfil]
        competencia = periodo["inicio"].replace(day=1)
        dominio = [
            ("competencia", "=", fields.Date.to_string(competencia)),
            ("estado", "!=", "cancelado"),
            ("company_id", "in", empresas.ids),
        ]
        mes = competencia.strftime("%m/%Y")
        if perfil == "profissional":
            dominio.append(("profissional_id.user_id", "=", self.env.uid))
            titulo = self.env._("Meu repasse do mês")
            formula = self.env._(
                "Soma das suas linhas de repasse da competência %(mes)s que "
                "não foram canceladas: previstas (aguardando a fatura do "
                "paciente), liberadas e apuradas, com os ajustes do mês. "
                "Sem regra de repasse, o valor é R$ 0,00.", mes=mes)
            acao = self.env["ir.actions.act_window"]._for_xml_id(
                "gz_clinica_repasse.action_meu_repasse")
        else:
            titulo = self.env._("Repasse do mês")
            formula = self.env._(
                "Soma do repasse dos profissionais na competência %(mes)s, "
                "nas unidades marcadas: linhas previstas, liberadas e "
                "apuradas, com os ajustes do mês; as canceladas não "
                "contam.", mes=mes)
            acao = self.env["ir.actions.act_window"]._for_xml_id(
                "gz_clinica_repasse.action_rel_repasses")
        [(total,)] = Linha._read_group(dominio, aggregates=["valor_repasse:sum"])
        valor = round(total or 0.0, 2)
        # O domínio do cartão já fixa a competência: sem o filtro padrão de
        # período da ação, que é o mês de hoje, não o do painel.
        acao.update({"domain": dominio, "context": {}})
        return {
            "codigo": codigo,
            "perfil": perfil,
            "sequencia": sequencia,
            "titulo": titulo,
            "valor": valor,
            "formato": "brl",
            "valor_texto": None,
            "comparacao": None,
            "formula": formula,
            "semaforo": self._gz_semaforo(codigo, valor),
            "acao": acao,
            "escopo": "empresa",
        }
