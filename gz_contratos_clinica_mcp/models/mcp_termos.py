# -*- coding: utf-8 -*-
"""Ferramentas MCP dos TERMOS do convênio (26/09/2026).

Moradas na ponte `gz_contratos_clinica_mcp` desde o upgrade clínico (A4,
12/10/2026, decisão D17). Viviam no `gz_mcp_clinica`, que por causa delas
dependia do `gz_contratos_clinica`: quem tinha clínica e MCP era obrigado
a instalar o módulo de termos para ter a agenda no assistente. O código
veio sem mudança; os REGISTROS (`ai.tool`) mudaram de dono sem ser
recriados — ver `_gzt_adotar_ferramentas_termos` e o pre-10 do
`gz_mcp_clinica`.

Os textos moram nas versões dos modelos de contrato. A regra da tela vale
aqui também, e é o motivo de estas ferramentas existirem em vez do acesso
genérico:

* versão PUBLICADA nunca muda — os termos já enviados apontam para ela;
* muda-se por NOVA VERSÃO (copia texto e anexos), que nasce em rascunho;
* só vale depois de PUBLICAR, que confere o texto e registra a data.

Com o acesso genérico seria preciso recopiar texto e anexos à mão e forçar
a situação para "publicada", pulando a conferência. Aqui cada passo usa a
MESMA ação da tela. E o texto é conferido antes de salvar: um `{{` mal
fechado quebraria a geração de TODOS os termos daquele tipo — e só
apareceria quando uma família fosse gerar o seu.
"""
import ast
import difflib
import logging
import re

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext
from odoo.addons.gz_mcp.models.ai_tool_core import gz_mcp_tool
from odoo.addons.gz_contratos_clinica.models.termos import (
    PADRAO_AUTOMATICO, _parametro)

_logger = logging.getLogger(__name__)

TERMOS = {
    "adesao": "Termo de adesão",
    "inclusao": "Termo de inclusão",
    "exclusao": "Termo de exclusão",
    "cancelamento": "Termo de cancelamento",
}
#: xmlids das 3 ferramentas — os MESMOS que tinham no gz_mcp_clinica.
XMLIDS_TERMOS = ("tool_termos_ler", "tool_termo_nova_versao",
                 "tool_termo_publicar")
_EXPRESSAO = re.compile(r"\{\{(.*?)\}\}", re.S)
_CAMPO = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)")


def _campos(html):
    return sorted(set(_CAMPO.findall(str(html or ""))))


def _conferir_texto(html, onde):
    """Recusa texto que quebraria a geração dos termos."""
    texto = str(html or "")
    for expr in _EXPRESSAO.findall(texto):
        conteudo = expr.split("||")[0].strip()
        try:
            ast.parse(conteudo, mode="eval")
        except SyntaxError:
            raise UserError(_(
                "%(onde)s: o campo {{ %(expr)s }} não é válido. Use o formato "
                "{{ grupo.campo }}, por exemplo {{ titular.nome }}.") % {
                "onde": onde, "expr": expr.strip()})
    sobra = _EXPRESSAO.sub("", texto)
    if "{{" in sobra or "}}" in sobra:
        raise UserError(_(
            "%s: há '{{' ou '}}' sem par. Cada campo precisa abrir com {{ e "
            "fechar com }}.") % onde)


class AiToolTermos(models.Model):
    _inherit = "ai.tool"

    @api.model
    def _gzt_adotar_ferramentas_termos(self):
        """Passa para esta ponte os xmlids das 3 ferramentas que ainda
        estiverem no `gz_mcp_clinica` — antes de o XML delas carregar.

        Chamado pelo `<function>` no topo de `data/termos_tools.xml`, em
        toda instalação e atualização da ponte. O pre-10 do
        `gz_mcp_clinica` (19.0.4.0.0) já faz a troca no upgrade da v83;
        isto cobre o banco em que o `gz_mcp_clinica` JÁ estava na 19.0.4
        quando as ferramentas saíram do XML dele (o pre-10 não roda de
        novo): sem a adoção, o Odoo apagaria os registros antigos no fim da
        atualização e esta ponte criaria outros — levando junto, em
        cascata, o consentimento (`ai.consent.tool_id`) e o histórico de
        execução (`ai.tool.log.tool_id`).

        SQL porque o ORM não troca o módulo de um xmlid. Só muda o que
        ainda é do `gz_mcp_clinica` e não tem par aqui (idempotente).
        """
        self.env.flush_all()
        self.env.cr.execute("""
            UPDATE ir_model_data d
               SET module = 'gz_contratos_clinica_mcp'
             WHERE d.module = 'gz_mcp_clinica'
               AND d.model = 'ai.tool'
               AND d.name IN %s
               AND NOT EXISTS (
                     SELECT 1 FROM ir_model_data o
                      WHERE o.module = 'gz_contratos_clinica_mcp'
                        AND o.name = d.name)
         RETURNING d.name, d.res_id
        """, (XMLIDS_TERMOS,))
        adotadas = self.env.cr.fetchall()
        if adotadas:
            self.env["ir.model.data"].invalidate_model(["module"])
            self.env.registry.clear_cache()
            _logger.info(
                "GZ termos MCP: xmlids adotados do gz_mcp_clinica (mesmo "
                "registro, consentimento preservado): %s",
                ", ".join("%s=%s" % linha for linha in sorted(adotadas)))
        return True

    def _gzt_modelo(self, termo):
        if termo not in TERMOS:
            raise UserError(_("termo deve ser um destes: %s.") % ", ".join(TERMOS))
        valor = self.env["ir.config_parameter"].sudo().get_param(
            "gz_termos.%s_modelo_id" % termo)
        modelo = self.env["gz.contrato.modelo"].browse(
            int(valor) if valor and str(valor).isdigit() else 0).exists()
        if not modelo:
            raise UserError(_("Nenhum modelo configurado para o %s "
                              "(Configurações → Termos).") % TERMOS[termo])
        return modelo

    def _gzt_versao(self, versao_id):
        versao = self.env["gz.contrato.modelo.versao"].browse(
            int(versao_id or 0)).exists()
        if not versao:
            raise UserError(_("Versão %s não encontrada.") % versao_id)
        return versao

    def _gzt_resumo(self, v, com_texto=True):
        dados = {
            "versao_id": v.id,
            "versao": v.numero,
            "situacao": dict(v._fields["estado"]._description_selection(
                self.env)).get(v.estado, v.estado),
            "publicada_em": v.publicada_em and v.publicada_em.strftime(
                "%d/%m/%Y %H:%M") or "",
            "termos_emitidos": v.contrato_count,
            "campos_usados": _campos(v.corpo),
            "anexos": [],
        }
        if com_texto:
            dados["corpo_html"] = str(v.corpo or "")
        for a in v.anexo_ids.sorted("sequence"):
            anexo = {"anexo_id": a.id, "titulo": a.titulo,
                     "tipo": "texto" if a.gerador == "texto"
                     else "gerado pelo sistema (não é editável)"}
            if com_texto and a.gerador == "texto":
                anexo["corpo_html"] = str(a.corpo or "")
            dados["anexos"].append(anexo)
        return dados

    # ── 1. Ler ─────────────────────────────────────────────────────────
    @gz_mcp_tool("termos_ler")
    def _gz_termos_ler(self, params):
        termos = [params["termo"]] if params.get("termo") else list(TERMOS)
        com_texto = params.get("incluir_texto", True) is not False
        saida = []
        for termo in termos:
            modelo = self._gzt_modelo(termo)
            atual = modelo.versao_atual_id
            rascunhos = modelo.versao_ids.filtered(
                lambda v: v.estado == "rascunho")
            saida.append({
                "termo": termo,
                "nome": TERMOS[termo],
                "modelo": modelo.name,
                # A MESMA leitura do módulo de termos, com o mesmo padrão.
                "envio_automatico": _parametro(
                    self.env, termo + "_auto",
                    str(PADRAO_AUTOMATICO[termo])) == "True",
                "versao_em_uso": self._gzt_resumo(atual, com_texto) if atual else None,
                "rascunhos": [self._gzt_resumo(r, False) for r in rascunhos],
            })
        return {"termos": saida,
                "como_mudar": "termo_nova_versao cria um rascunho com o texto "
                              "novo; termo_publicar o põe em uso."}

    # ── 2. Nova versão (rascunho) ──────────────────────────────────────
    @gz_mcp_tool("termo_nova_versao")
    def _gz_termo_nova_versao(self, params):
        """Rascunho com o texto alterado — nada muda para as famílias
        até publicar. Com `versao_id` de um rascunho, edita esse rascunho."""
        corpo = params.get("corpo_html")
        anexos = params.get("anexos") or []
        if corpo is None and not anexos:
            raise UserError(_("Informe corpo_html e/ou anexos a alterar."))
        # Confere ANTES de criar qualquer coisa.
        if corpo is not None:
            _conferir_texto(corpo, _("Texto principal"))
        for item in anexos:
            _conferir_texto(item.get("corpo_html"),
                            _("Anexo '%s'") % (item.get("titulo") or "?"))
        if params.get("versao_id"):
            versao = self._gzt_versao(params["versao_id"])
            if versao.estado != "rascunho":
                raise UserError(_("A versão %s está publicada e não muda. "
                                  "Chame sem versao_id para criar uma nova.")
                                % versao.numero)
            base = versao.modelo_id.versao_atual_id
        else:
            modelo = self._gzt_modelo(params.get("termo"))
            base = modelo.versao_atual_id
            if not base:
                raise UserError(_("O %s não tem versão publicada para servir "
                                  "de base.") % TERMOS[params.get("termo")])
            pendente = modelo.versao_ids.filtered(lambda v: v.estado == "rascunho")
            if pendente:
                raise UserError(_(
                    "Já existe o rascunho v%(n)s (versao_id %(id)s) deste termo. "
                    "Edite-o passando versao_id, ou descarte-o na tela, para não "
                    "haver dois textos concorrentes.") % {
                    "n": pendente[0].numero, "id": pendente[0].id})
            # Títulos de anexo conferidos na ORIGEM, antes de criar.
            titulos = {a.titulo.strip().lower(): a for a in base.anexo_ids}
            for item in anexos:
                a = titulos.get((item.get("titulo") or "").strip().lower())
                if not a:
                    raise UserError(_("Anexo '%(t)s' não existe. Anexos: %(l)s.") % {
                        "t": item.get("titulo"),
                        "l": ", ".join(base.anexo_ids.mapped("titulo"))})
                if a.gerador != "texto":
                    raise UserError(_("O anexo '%s' é gerado pelo sistema a "
                                      "partir do cadastro e não se edita.") % a.titulo)
            # A MESMA ação da tela: copia texto e anexos.
            base.action_nova_versao()
            versao = modelo.versao_ids.filtered(
                lambda v: v.estado == "rascunho").sorted("numero", reverse=True)[:1]

        por_titulo = {a.titulo.strip().lower(): a for a in versao.anexo_ids}
        mudancas_anexos = []
        for item in anexos:
            titulo = (item.get("titulo") or "").strip()
            anexo = por_titulo.get(titulo.lower())
            if not anexo:
                raise UserError(_("Anexo '%(t)s' não existe nesta versão. "
                                  "Anexos: %(lista)s.") % {
                    "t": titulo, "lista": ", ".join(versao.anexo_ids.mapped("titulo"))})
            if anexo.gerador != "texto":
                raise UserError(_("O anexo '%s' é gerado pelo sistema a partir "
                                  "do cadastro e não se edita.") % anexo.titulo)
            mudancas_anexos.append((anexo, item.get("corpo_html")))

        if corpo is not None:
            versao.corpo = corpo
        for anexo, novo in mudancas_anexos:
            anexo.corpo = novo

        antes = html2plaintext(str(base.corpo or "")).splitlines() if base else []
        depois = html2plaintext(str(versao.corpo or "")).splitlines()
        diferenca = "\n".join(difflib.unified_diff(
            antes, depois, "publicada", "rascunho", lineterm="", n=1))
        novos = sorted(set(_campos(versao.corpo)) - set(_campos(base.corpo if base else "")))
        return {
            "sucesso": True,
            "rascunho": self._gzt_resumo(versao, False),
            "diferenca_texto_principal": diferenca or "(sem mudança no texto principal)",
            "anexos_alterados": [a.titulo for a, _n in mudancas_anexos],
            "atencao": (_("Campos que a versão publicada não usava: %s. Confira "
                          "se não é erro de digitação — um campo inexistente sai "
                          "como '⟦campo ausente⟧' no termo.") % ", ".join(novos))
            if novos else "",
            "proximo_passo": "Nada mudou para as famílias. Para pôr em uso: "
                             "termo_publicar com este versao_id.",
        }

    # ── 3. Publicar (com consentimento) ────────────────────────────────
    @gz_mcp_tool("termo_publicar")
    def _gz_termo_publicar(self, params):
        versao = self._gzt_versao(params.get("versao_id"))
        if versao.estado != "rascunho":
            raise UserError(_("A versão %s já está publicada.") % versao.numero)
        _conferir_texto(versao.corpo, _("Texto principal"))
        for a in versao.anexo_ids.filtered(lambda x: x.gerador == "texto"):
            _conferir_texto(a.corpo, _("Anexo '%s'") % a.titulo)
        anterior = versao.modelo_id.versao_atual_id
        versao.action_publicar()           # a MESMA ação da tela
        versao.modelo_id.invalidate_recordset(["versao_atual_id"])
        return {
            "sucesso": True,
            "modelo": versao.modelo_id.name,
            "em_uso_agora": "v%s" % versao.numero,
            "substituiu": "v%s" % anterior.numero if anterior else "",
            "observacao": "Os termos já enviados continuam com o texto deles; "
                          "os novos saem com esta versão.",
        }
