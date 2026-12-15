# -*- coding: utf-8 -*-
"""Ferramentas MCP do rastreamento do site.

Os TOKENS nunca voltam na leitura: aparecem como "configurado" ou
"vazio". A escrita confere o formato de cada ID antes de gravar e devolve
os avisos da configuração resultante — o mesmo que a tela mostra.
"""
import re
from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.addons.gz_mcp.models.ai_tool_core import gz_mcp_tool

#: Campo liberado → (tipo, validação).
CAMPOS = {
    "gz_trk_ativo": (bool, None),
    "gz_trk_meta_pixel_id": (str, r"^\d{8,20}$"),
    "gz_trk_meta_token": (str, None),
    "gz_trk_meta_test_code": (str, r"^[A-Za-z0-9]{4,40}$"),
    "gz_trk_meta_api_versao": (str, r"^v\d{2}\.\d$"),
    "gz_trk_meta_correspondencia": (bool, None),
    "gz_trk_meta_pageview_servidor": (bool, None),
    "gz_trk_gtm_id": (str, r"^GTM-[A-Z0-9]{4,12}$"),
    "gz_trk_ga4_id": (str, r"^G-[A-Z0-9]{4,15}$"),
    "gz_trk_ga4_api_secret": (str, None),
    "google_analytics_key": (str, r"^G-[A-Z0-9]{4,15}$"),
    "gz_trk_clarity_id": (str, r"^[a-z0-9]{6,20}$"),
    "gz_trk_exigir_consentimento": (bool, None),
    "gz_trk_ignorar_internos": (bool, None),
    "gz_trk_depuracao": (bool, None),
    "gz_trk_contato": (bool, None),
    "gz_trk_agendar_seletor": (str, None),
    "gz_trk_engajamento": (bool, None),
    "gz_trk_abandono_segundos": (int, None),
    "gz_trk_inscricao_lead": (bool, None),
    "cookies_bar": (bool, None),
}
SEGREDOS = {"gz_trk_meta_token", "gz_trk_ga4_api_secret"}


class AiToolRastreamento(models.Model):
    _inherit = "ai.tool"

    def _gzr_site(self, website_id):
        Site = self.env["website"].sudo()
        if website_id:
            site = Site.browse(int(website_id)).exists()
            if not site:
                raise UserError(_("Site %s não encontrado.") % website_id)
            return site
        sites = Site.search([])
        if len(sites) == 1:
            return sites
        raise UserError(_("Há %(n)s sites: informe website_id (%(lista)s).") % {
            "n": len(sites), "lista": ", ".join("%s=%s" % (s.id, s.name) for s in sites)})

    def _gzr_exigir_admin(self):
        if not self.env.user.has_group("base.group_system"):
            raise UserError(_("Configurar o rastreamento exige o grupo "
                              "'Configurações' (base.group_system)."))

    def _gzr_config(self, site):
        dados = {}
        for campo in CAMPOS:
            valor = site[campo]
            dados[campo] = ("configurado" if valor else "vazio") if campo in SEGREDOS else valor
        return dados

    @gz_mcp_tool("rastreamento_ler")
    def _gz_rastreamento_ler(self, params):
        """Configuração, avisos e saúde do rastreamento de um site (ou de
        todos, sem website_id)."""
        Site = self.env["website"].sudo()
        sites = Site.browse(int(params["website_id"])) if params.get("website_id") else Site.search([])
        Evento = self.env["gz.tracking.event"].sudo()
        desde = fields.Datetime.now() - timedelta(days=7)
        saida = []
        for site in sites.exists():
            por_evento = {}
            for nome, estado, n in Evento._read_group(
                    [("website_id", "=", site.id), ("create_date", ">=", desde)],
                    ["name", "estado"], ["__count"]):
                por_evento.setdefault(nome, {})[estado] = n
            saida.append({
                "website_id": site.id, "site": site.name, "dominio": site.domain or "",
                "configuracao": self._gzr_config(site),
                "avisos": site._gz_trk_avisos(),
                "ultimas_24h": Evento._gz_resumo(site),
                "eventos_7_dias_pelo_servidor": por_evento,
            })
        return {"sites": saida}

    @gz_mcp_tool("rastreamento_configurar")
    def _gz_rastreamento_configurar(self, params):
        """Grava a configuração de um site, conferindo cada formato antes."""
        self._gzr_exigir_admin()
        site = self._gzr_site(params.get("website_id"))
        valores = params.get("valores") or {}
        if not valores:
            raise UserError(_("Informe 'valores': um dicionário campo: valor. "
                              "Campos: %s.") % ", ".join(sorted(CAMPOS)))
        gravar = {}
        for campo, valor in valores.items():
            if campo not in CAMPOS:
                raise UserError(_("Campo '%(c)s' não é configurável por aqui. "
                                  "Campos: %(l)s.") % {"c": campo, "l": ", ".join(sorted(CAMPOS))})
            tipo, padrao = CAMPOS[campo]
            if valor in (None, "", False) and tipo is str:
                gravar[campo] = False
                continue
            if tipo is bool and isinstance(valor, str):
                # "false" em texto não pode virar True.
                if valor.strip().lower() not in ("true", "false", "1", "0", "sim", "nao", "não"):
                    raise UserError(_("'%s' deve ser verdadeiro ou falso.") % campo)
                valor = valor.strip().lower() in ("true", "1", "sim")
            try:
                valor = tipo(valor) if tipo is not bool else bool(valor)
            except (TypeError, ValueError):
                raise UserError(_("'%(c)s' deve ser %(t)s.") % {"c": campo, "t": tipo.__name__})
            if tipo is str:
                valor = valor.strip()
            if padrao and not re.match(padrao, valor):
                raise UserError(_("'%(c)s' com formato inválido: %(v)s") % {"c": campo, "v": valor})
            if campo == "gz_trk_abandono_segundos" and not 0 <= valor <= 3600:
                raise UserError(_("O abandono vai de 0 (desligado) a 3600 segundos."))
            gravar[campo] = valor
        site.write(gravar)
        return {"sucesso": True, "site": site.name,
                "alterados": sorted(gravar),
                "configuracao": self._gzr_config(site),
                "avisos": site._gz_trk_avisos()}

    @gz_mcp_tool("rastreamento_testar")
    def _gz_rastreamento_testar(self, params):
        """Envia UM evento de teste ao Meta, na hora, e devolve a resposta."""
        self._gzr_exigir_admin()
        site = self._gzr_site(params.get("website_id"))
        ok, resposta = self.env["gz.tracking.event"]._gz_testar_meta(site)
        return {"sucesso": ok, "resposta_do_meta": resposta,
                "onde_ver": "Gerenciador de Eventos → o Pixel → Testar eventos"}

    @gz_mcp_tool("rastreamento_eventos")
    def _gz_rastreamento_eventos(self, params):
        """Eventos enviados pelo servidor: resumo por evento e os últimos
        erros, para diagnóstico."""
        site = self._gzr_site(params.get("website_id"))
        dias = min(max(int(params.get("dias") or 1), 1), 60)
        dominio = [("website_id", "=", site.id),
                   ("create_date", ">=", fields.Datetime.now() - timedelta(days=dias))]
        if params.get("evento"):
            dominio.append(("name", "=", params["evento"]))
        Evento = self.env["gz.tracking.event"].sudo()
        resumo = {}
        for nome, destino, estado, n, valor in Evento._read_group(
                dominio, ["name", "destino", "estado"], ["__count", "valor:sum"]):
            chave = "%s (%s)" % (nome, destino)
            resumo.setdefault(chave, {"valor_total": 0.0})
            resumo[chave][estado] = n
            resumo[chave]["valor_total"] = round(resumo[chave]["valor_total"] + (valor or 0), 2)
        erros = Evento.search(dominio + [("estado", "in", ("erro", "descartado"))],
                              limit=min(int(params.get("limite") or 10), 50))
        return {"site": site.name, "periodo_dias": dias, "resumo": resumo,
                "ultimos_erros": [{"evento": e.name, "destino": e.destino,
                                   "quando": fields.Datetime.to_string(e.create_date),
                                   "tentativas": e.tentativas,
                                   "resposta": (e.resposta or "")[:300]} for e in erros]}

    @gz_mcp_tool("rastreamento_reenviar")
    def _gz_rastreamento_reenviar(self, params):
        """Devolve à fila os eventos com erro (depois de corrigir a causa)."""
        self._gzr_exigir_admin()
        site = self._gzr_site(params.get("website_id"))
        erros = self.env["gz.tracking.event"].sudo().search([
            ("website_id", "=", site.id), ("estado", "in", ("erro", "descartado"))])
        erros.action_reenviar()
        return {"sucesso": True, "reenviados": len(erros)}

    @gz_mcp_tool("rastreamento_crm")
    def _gz_rastreamento_crm(self, params):
        """Conversões do CRM → Meta: lê a configuração e as regras por
        estágio e, com `definir`, grava. Estágio pelo NOME ou pelo id."""
        if "gz.tracking.crm.regra" not in self.env:
            raise UserError(_("A ponte do CRM (gz_tracking_crm) não está instalada."))
        Regra = self.env["gz.tracking.crm.regra"].sudo().with_context(active_test=False)
        ICP = self.env["ir.config_parameter"].sudo()
        definir = params.get("definir") or {}
        if definir:
            self._gzr_exigir_admin()
            for chave, param in (("ativo", "ativo"), ("sem_origem", "sem_origem")):
                if chave in definir:
                    valor = definir[chave]
                    if isinstance(valor, str):
                        valor = valor.strip().lower() in ("true", "1", "sim")
                    ICP.set_param("gz_tracking.crm_%s" % param, "True" if valor else "False")
            if "site_padrao_id" in definir:
                site = self._gzr_site(definir["site_padrao_id"]) if definir["site_padrao_id"] else None
                ICP.set_param("gz_tracking.crm_site_padrao_id", site.id if site else False)
            if definir.get("nome_crm"):
                ICP.set_param("gz_tracking.crm_nome_crm", str(definir["nome_crm"])[:60])
            Regra._gz_sugerir()
            Estagio = self.env["crm.stage"].sudo()
            for item in definir.get("regras") or []:
                ref = item.get("estagio")
                estagio = (Estagio.browse(int(ref)).exists() if str(ref).isdigit()
                           else Estagio.search([("name", "=ilike", str(ref or "").strip())], limit=1))
                if not estagio:
                    raise UserError(_("Estágio '%(e)s' não encontrado. Estágios: %(l)s.") % {
                        "e": ref, "l": ", ".join(Estagio.search([]).mapped("name"))})
                regra = Regra.search([("stage_id", "=", estagio.id)], limit=1)
                vals = {k: item[k] for k in ("evento", "enviar_valor") if k in item}
                if "ativo" in item:
                    vals["active"] = bool(item["ativo"])
                if regra:
                    regra.write(vals)
                else:
                    Regra.create(dict(vals, stage_id=estagio.id,
                                      evento=vals.get("evento") or "Etapa%s" % estagio.id))
        config = self.env["crm.lead"]._gz_trk_crm_config()
        return {
            "ativo": config["ativo"],
            "leads_sem_site": config["sem_origem"],
            "site_padrao": config["site_padrao"].name if config["site_padrao"] else None,
            "nome_crm": config["nome_crm"],
            "regras": [{"estagio": r.stage_id.name, "estagio_id": r.stage_id.id,
                        "evento": r.evento, "enviar_valor": r.enviar_valor,
                        "ativo": r.active, "enviados_30d": r.enviados_30d}
                       for r in Regra.search([])],
        }
