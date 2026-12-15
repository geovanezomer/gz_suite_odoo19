# -*- coding: utf-8 -*-
"""Autoatendimento pelo MCP (27/09/2026).

CPF sempre mascarado: conversa não precisa do documento inteiro. Aprovar
NÃO existe aqui: o OK final de uma inclusão é sempre humano, no Odoo.
Cancelar exige consentimento, como as ferramentas de agenda.
"""
from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.addons.gz_mcp.models.ai_tool_core import gz_mcp_tool


def mascarar_cpf(cpf):
    digitos = "".join(c for c in (cpf or "") if c.isdigit())
    return "***.%s.%s-**" % (digitos[3:6], digitos[6:9]) if len(digitos) == 11 else ""


class AiToolAutoatendimento(models.Model):
    _inherit = "ai.tool"

    def _gza_resumo(self, a):
        return {
            "id": a.id, "solicitacao": a.name,
            "situacao": dict(a._fields["estado"].selection)[a.estado],
            "titular": a.titular_id.name, "cpf": mascarar_cpf(a.cpf),
            "convenio": a.convenio_id.display_name, "unidade": a.company_id.name,
            "enviada_em": fields.Datetime.to_string(a.enviada_em) if a.enviada_em else None,
            "parado_ha": a.parado_ha, "atrasada": a.atrasada,
            "conferir_ate": fields.Datetime.to_string(a.prazo_em) if a.prazo_em else None,
            "o_que_conferir": a.motivo_pendencia or None,
            "dependentes": [{"nome": d.nome, "parentesco": dict(d._fields["parentesco"].selection)[d.parentesco],
                             "situacao": dict(d._fields["situacao"].selection)[d.situacao],
                             "motivo": d.motivo or None} for d in a.dependente_ids],
            # A seleção do estado do contrato é CALCULADA (uma função): o
            # nome vem da descrição oficial do campo.
            "termo": dict(a.contrato_id.fields_get(["estado"])["estado"]["selection"]).get(
                a.contrato_estado) if a.contrato_id else None,
        }

    def _gza_buscar(self, adesao_id):
        adesao = self.env["gz.clinica.adesao"].browse(int(adesao_id or 0)).exists()
        if not adesao:
            raise UserError(_("Solicitação %s não encontrada.") % adesao_id)
        return adesao

    @gz_mcp_tool("autoatendimento_listar")
    def _gz_autoatendimento_listar(self, params):
        """Solicitações do autoatendimento, com o tempo parado e o motivo."""
        dominio = []
        situacao = params.get("situacao")
        if situacao:
            mapa = {"pendentes": ("estado", "=", "pendente"), "atrasadas": ("atrasada", "=", True),
                    "assinatura": ("estado", "=", "aguardando_assinatura"),
                    "concluidas": ("estado", "=", "concluida"), "canceladas": ("estado", "=", "cancelada")}
            if situacao not in mapa:
                raise UserError(_("situacao: %s.") % ", ".join(mapa))
            dominio.append(mapa[situacao])
        else:
            dominio.append(("estado", "not in", ("identificando", "identificada")))
        dias = min(max(int(params.get("dias") or 30), 1), 365)
        dominio.append(("create_date", ">=", fields.Datetime.now() - timedelta(days=dias)))
        if params.get("company_id"):
            dominio.append(("company_id", "=", int(params["company_id"])))
        registros = self.env["gz.clinica.adesao"].search(
            dominio, limit=min(int(params.get("limite") or 30), 100))
        return {"total": len(registros), "periodo_dias": dias,
                "solicitacoes": [self._gza_resumo(a) for a in registros]}

    @gz_mcp_tool("autoatendimento_detalhe")
    def _gz_autoatendimento_detalhe(self, params):
        adesao = self._gza_buscar(params.get("adesao_id"))
        dados = self._gza_resumo(adesao)
        dados["historico"] = [{"quando": fields.Datetime.to_string(m.date),
                               "texto": (m.preview or "")[:300]}
                              for m in adesao.message_ids[:15]]
        return dados

    # "autoatendimento_concluir" SAIU (28/09/2026): aprovar uma inclusão é o
    # OK final, e o OK final é sempre humano, no Odoo — nunca por assistente.

    @gz_mcp_tool("autoatendimento_cancelar")
    def _gz_autoatendimento_cancelar(self, params):
        adesao = self._gza_buscar(params.get("adesao_id"))
        motivo = (params.get("motivo") or "").strip()
        if len(motivo) < 5:
            raise UserError(_("Informe o motivo do cancelamento."))
        adesao.message_post(body=_("Cancelada pelo assistente: %s") % motivo)
        adesao.action_cancelar()
        return {"sucesso": True, "solicitacao": self._gza_resumo(adesao)}

    @gz_mcp_tool("interesse_cidades")
    def _gz_interesse_cidades(self, params):
        """A demanda por cidade ainda não atendida — para decidir expansão."""
        Interesse = self.env["gz.clinica.adesao.interesse"]
        dias = min(max(int(params.get("dias") or 365), 1), 3650)
        dominio = [("create_date", ">=", fields.Datetime.now() - timedelta(days=dias))]
        por_cidade = {}
        for registro in Interesse.search(dominio, order="create_date desc"):
            chave = registro.cidade.strip().title()
            item = por_cidade.setdefault(chave, {"cidade": chave, "interessados": 0, "ultimos": []})
            item["interessados"] += 1
            if params.get("com_contatos") and len(item["ultimos"]) < 20:
                item["ultimos"].append({"nome": registro.nome, "whatsapp": registro.telefone,
                                        "quando": fields.Datetime.to_string(registro.create_date)})
        return {"periodo_dias": dias,
                "cidades": sorted(por_cidade.values(), key=lambda c: -c["interessados"])}
